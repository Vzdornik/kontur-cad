"""Kontur. Read-only STEP / STL preflight. Optional local slicer, no printer connection."""
import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

import numpy as np
from vtkmodules.vtkCommonCore import vtkPoints, vtkIdList, reference, vtkVersion
from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData, vtkStaticCellLocator, vtkTriangle
from OCP.BRepExtrema import BRepExtrema_DistShapeShape

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from engineering import mesh_issue, number, read_json
import stepdiff as sd

VERSION = "0.2.0"
PASS,FAIL,UNKNOWN="pass","fail","unverified"
CODES={PASS:0,FAIL:1,UNKNOWN:2}
UNITS={"mm":1., "cm":10., "inch":25.4, "m":1000.}
FACET=np.dtype([("normal","<f4",3),("xyz","<f4",(3,3)),("attr","<u2")])
require=sd.require


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read_card(file):
    return read_json(Path(file).read_bytes())


def validate(profile):
    p=profile
    require(set(p)=={"machine","bed_mm","nozzle_mm","material","density_g_cm3","line_mm",
                      "layer_mm","walls","infill_percent","wall_min_mm","overhang_deg",
                      "clearance_min_mm","bounds_mm","volume_relative","surface_mm"},
            "Проверьте поля профиля")
    require(isinstance(p["bed_mm"],list) and len(p["bed_mm"])==3 and
            all(number(v) and v>0 for v in p["bed_mm"]), "Некорректная область печати")
    require(all(number(v) and v>0 for k,v in p.items() if k not in ("machine","material","bed_mm"))
            and p["overhang_deg"]<90 and p["volume_relative"]<1 and type(p["walls"]) is int
            and p["infill_percent"]<=100, "Некорректные пороги или параметры печати")
    require(isinstance(p["machine"],str) and p["machine"].strip() and
            isinstance(p["material"],str) and re.fullmatch(r"[a-zA-Z0-9 +._-]+",p["material"]),
            "Нужны принтер и материал")


def parse(raw):
    if len(raw)>=84 and len(raw)==84+50*struct.unpack_from("<I",raw,80)[0]:
        rows=np.frombuffer(raw,offset=84,dtype=FACET)
        return rows["xyz"].astype(float),rows["normal"].astype(float),"binary"
    lines=iter(x.strip().split() for x in raw.decode("ascii").splitlines() if x.strip())
    def row(prefix,size):
        fields=next(lines,[])
        require(fields[:len(prefix)]==prefix and len(fields)==len(prefix)+size,"Повреждённая запись STL")
        return list(map(float,fields[len(prefix):]))
    require(next(lines,[])[:1]==["solid"],"Повреждённый или неподдерживаемый STL")
    xyz,normals=[],[]
    for fields in lines:
        if fields[0]=="endsolid":
            require(next(lines,None) is None,"Лишние данные после endsolid")
            return np.array(xyz),np.array(normals),"ascii"
        require(fields[:2]==["facet","normal"] and len(fields)==5,"Нужна нормаль грани")
        normals.append(list(map(float,fields[2:])))
        row(["outer","loop"],0)
        xyz.append([row(["vertex"],3) for _ in range(3)])
        row(["endloop"],0)
        row(["endfacet"],0)
    raise ValueError("Нет endsolid")


def locator(xyz):
    points=vtkPoints()
    points.SetDataTypeToDouble()
    cells=vtkCellArray()
    for triangle in xyz:
        cells.InsertNextCell(3)
        for v in triangle:
            cells.InsertCellPoint(points.InsertNextPoint(*v))
    poly=vtkPolyData()
    poly.SetPoints(points)
    poly.SetPolys(cells)
    index=vtkStaticCellLocator()
    index.SetDataSet(poly)
    index.BuildLocator()
    return index


def topology(xyz,normals):
    a,b,c=xyz.transpose(1,0,2)
    cross=np.cross(b-a,c-a)
    lengths=np.linalg.norm(cross,axis=1)
    vertices,idx=np.unique(xyz.reshape(-1,3),axis=0,return_inverse=True)
    ids=idx.reshape(-1,3).tolist()
    edges=defaultdict(list)
    fans=defaultdict(set)
    for i,(u,v,w) in enumerate(ids):
        for x,y in ((u,v),(v,w),(w,u)):
            edges[min(x,y),max(x,y)].append((i,x<y))
            fans[x].add(i)
    adj=[set() for _ in ids]
    for group in edges.values():
        for j,_ in group[1:]:
            adj[group[0][0]].add(j)
            adj[j].add(group[0][0])
    def groups(todo):
        todo=set(todo)
        n=0
        while todo:
            stack=[todo.pop()]
            n+=1
            while stack:
                found=adj[stack.pop()] & todo
                todo-=found
                stack.extend(found)
        return n
    center=vertices.mean(axis=0)
    volume=float(np.einsum("ij,ij->",a-center,np.cross(b-center,c-center))/6)
    errors=dict(degenerate=int((lengths<=1e-12).sum()),
                duplicate=len(ids)-len({tuple(sorted(t)) for t in ids}),
                boundary_edges=sum(len(e)==1 for e in edges.values()),
                nonmanifold_edges=sum(len(e)>2 for e in edges.values()),
                reversed_edges=sum(len(e)==2 and e[0][1]==e[1][1] for e in edges.values()),
                split_vertices=sum(groups(f)>1 for f in fans.values()),
                wrong_normals=int((np.einsum("ij,ij->i",normals,cross)<0).sum()))
    result=dict(vertices=len(vertices),triangles=len(ids),shells=groups(range(len(ids))),
                signed_volume_mm3=volume,errors=errors,zero_normals=int((np.linalg.norm(normals,axis=1)==0).sum()))
    if any(errors.values()) or result["shells"]!=1 or volume<=0:
        return result,None
    index=locator(xyz)
    # Check intersections between facets without shared vertices.
    nearby=vtkIdList()
    faces=[set(t) for t in ids]
    tests=0
    mins,maxs=xyz.min(axis=1).tolist(),xyz.max(axis=1).tolist()
    for i,(low,high) in enumerate(zip(mins,maxs)):
        index.FindCellsWithinBounds([x for pair in zip(low,high) for x in pair],nearby)
        for offset in range(nearby.GetNumberOfIds()):
            j=nearby.GetId(offset)
            if j<=i or not faces[i].isdisjoint(faces[j]):
                continue
            # VTK returns bucket neighbours too. Disjoint closed boxes cannot intersect.
            lo,hi=mins[j],maxs[j]
            if (lo[0]>high[0] or lo[1]>high[1] or lo[2]>high[2] or
                    low[0]>hi[0] or low[1]>hi[1] or low[2]>hi[2]):
                continue
            tests+=1
            if tests>3000000:
                result["limit"]="Превышен лимит проверки пересечений"
                return result,None
            if vtkTriangle.TrianglesIntersect(*xyz[i],*xyz[j]):
                result["intersecting_faces"]=[i+1,j+1]
                return result,None
    return result,index


def sample(tris,cap):
    # Include extreme vertices and interior positions, then subsample each family.
    for family in (tris.reshape(-1,3),(tris+np.roll(tris,1,axis=1)).reshape(-1,3)/2,
                   tris.mean(axis=1)):
        pts=np.unique(family,axis=0)
        yield from pts[np.linspace(0,len(pts)-1,min(len(pts),cap),dtype=int)]


def deviations(solid,xyz,index,tol,cap):
    surface=sd.cq.Compound.makeCompound(solid.Faces())
    def project(p):
        point=sd.cq.Vertex.makeVertex(*p)
        calc=BRepExtrema_DistShapeShape(point.wrapped,surface.wrapped)
        require(calc.IsDone() and calc.NbSolution()>0,"Сбой проекции на STEP")
        return calc.Value(),calc.PointOnShape2(1).Coord()
    def nearest(p):
        point=[0.,0.,0.]
        cell,sub,d2=reference(0),reference(0),reference(0.)
        index.FindClosestPoint(p,point,cell,sub,d2)
        require(int(cell)>=0 and float(d2)>=0,"Сбой поиска по STL")
        return math.sqrt(float(d2)),point
    def series(points,measure):
        n=0
        worst=[]
        above=0
        for p in points:
            dist,q=measure(p)
            require(math.isfinite(dist) and dist>=0,"Некорректное отклонение")
            n+=1
            above+=dist>tol
            if len(worst)<8 or dist>worst[-1]["distance_mm"]:
                worst.append(dict(distance_mm=dist,point_mm=list(p),nearest_mm=list(q)))
                worst.sort(key=lambda t:-t["distance_mm"])
                del worst[8:]
        require(n,"Нет замеров")
        return dict(samples=n,above=above,max_mm=worst[0]["distance_mm"],worst=worst)
    vs,faces=solid.tessellate(.005,.04)
    ref=np.array([v.toTuple() for v in vs])[np.asarray(faces)]
    # Project chord samples back to the exact B-rep before measuring the reverse direction.
    return dict(stl_step=series(sample(xyz,cap),project),
                step_stl=series((project(p)[1] for p in sample(ref,cap)),nearest))


def risks(xyz,solid,profile,probes,up):
    low,high=xyz.min(axis=(0,1)),xyz.max(axis=(0,1))
    dims=high-low
    a,b,c=xyz.transpose(1,0,2)
    normals=np.cross(b-a,c-a)
    lens=np.linalg.norm(normals,axis=1)
    nz=normals[:,2]/lens*(1 if up=="+Z" else -1)
    bottom=low[2] if up=="+Z" else high[2]
    base=np.max(np.abs(xyz[:,:,2]-bottom),axis=1)<1e-6
    mask=(nz<-math.sin(math.radians(profile["overhang_deg"]))) & ~base
    area=float(lens[mask].sum()/2)
    out=dict(orientation=up,size_mm=dims.tolist(),fits=bool(np.all(dims<=profile["bed_mm"])),
             bed_contact_mm2=float(lens[base].sum()/2),overhang_mm2=area,overhang_faces=int(mask.sum()),
             examples_mm=xyz[mask].mean(axis=1)[:5].tolist(),probes=[])
    for p in probes:
        try:
            require(set(p)==({"kind","point","axis","mate_mm"} if p["kind"]=="fit" else {"kind","point","axis"})
                    and p["kind"] in ("wall","fit") and p["axis"] in ("X","Y","Z") and
                    len(p["point"])==3 and all(number(x) for x in p["point"]), "Неверная проба")
            i="XYZ".index(p["axis"])
            u,v=list(p["point"]),list(p["point"])
            bb=sd.bounds(solid)
            u[i],v[i]=bb[i]-1,bb[i+3]+1
            cut=sd.cq.Edge.makeLine(tuple(u),tuple(v)).intersect(solid)
            spans=sorted((sd.bounds(e)[i],sd.bounds(e)[i+3]) for e in cut.Edges())
            if p["kind"]=="fit":
                require(number(p["mate_mm"]) and p["mate_mm"]>0,"Нужен размер ответной детали")
                spans=[(a[1],b[0]) for a,b in zip(spans,spans[1:])]
            hits=[(x,y) for x,y in spans if x+1e-6<p["point"][i]<y-1e-6]
            require(len(hits)==1,"Нет однозначного интервала в заданной точке")
            x,y=hits[0]
            value=y-x-p.get("mate_mm",0)
            threshold=profile["clearance_min_mm" if p["kind"]=="fit" else "wall_min_mm"]
            out["probes"].append(dict(**p,span_mm=[x,y],value_mm=value,limit_mm=threshold,
                                       status="review" if value<threshold else "within"))
        except (ValueError,TypeError,KeyError,RuntimeError) as exc:
            out["probes"].append(dict(status=UNKNOWN,reason=str(exc)))
    return out


def check(step,stl,profile,unit=None,probes=(),up="+Z",cap=2500):
    validate(profile)
    require(up in ("+Z","-Z") and type(cap) is int and cap>=1,"Проверьте ориентацию и размер выборки")
    result=dict(version=VERSION,python=sys.version.split()[0],cadquery=sd.cq.__version__,ocp=sd.OCP.__version__,
                numpy=np.__version__,vtk=vtkVersion.GetVTKVersion(),profile=profile,unit=unit,cap=cap,
                geometry=UNKNOWN,physical=UNKNOWN,checks=[],slicer=None,stl=dict(name=Path(stl).name))
    def row(name,ok,detail):
        result["checks"].append(dict(name=name,status=UNKNOWN if ok is None else PASS if ok else FAIL,detail=detail))
    try:
        solid,result["step"]=sd.read_step(step)
        row("STEP",True,"Одно замкнутое тело, мм")
        require(Path(stl).stat().st_size<=64*1024**2,"STL больше 64 МиБ")
        raw=Path(stl).read_bytes()
        result["stl"]["sha256"]=sha(raw)
        try:
            xyz,normals,fmt=parse(raw)
            require(len(xyz)>0 and np.isfinite(xyz).all() and np.isfinite(normals).all(),"Пустая сетка или NaN/Inf")
        except (ValueError,struct.error) as exc:
            row("STL",False,str(exc)[:150])
            result["geometry"]=FAIL
            return result
        result["stl"]["format"]=fmt
        require(len(xyz)<=100000,"Лимит 100 000 треугольников")
        if unit not in UNITS:
            row("Единицы STL",None,"Укажите масштаб явно. Единицы STEP не переносятся на STL.")
            return result
        xyz*=UNITS[unit]
        row("Единицы STL",True,f"{unit} → мм, множитель {UNITS[unit]}")
        mesh,index=topology(xyz,normals)
        result["mesh"]=mesh
        if index is None:
            row("Сетка",None if "limit" in mesh else False,
                mesh_issue(mesh))
            result["geometry"]=UNKNOWN if "limit" in mesh else FAIL
            return result
        row("Сетка",True,f"Одна оболочка, треугольников {len(xyz)}")
        box=np.r_[xyz.min(axis=(0,1)),xyz.max(axis=(0,1))]
        mesh["bounds_mm"]=box.tolist()
        err=float(np.abs(box-result["step"]["bounds_mm"]).max())
        mesh["bounds_error_mm"]=err
        row("Границы XYZ",err<=profile["bounds_mm"],f"Макс. {err:.6g} мм при пределе {profile['bounds_mm']} мм")
        delta=abs(mesh["signed_volume_mm3"]/result["step"]["volume_mm3"]-1)
        mesh["volume_relative"]=delta
        row("Объём",delta<=profile["volume_relative"],f"Ошибка {100*delta:.6g}% при пределе {100*profile['volume_relative']:.6g}%")
        tol=profile["surface_mm"]
        result["deviations"]=deviations(solid,xyz,index,tol,cap)
        for key,label in (("stl_step","STL → STEP"),("step_stl","STEP → STL")):
            d=result["deviations"][key]
            row(label,d["max_mm"]<=tol,f"Макс. {d['max_mm']:.6g} мм при пределе {tol} мм")
        result["geometry"]=FAIL if any(x["status"]==FAIL for x in result["checks"]) else PASS
        result["risks"]=risks(xyz,solid,profile,probes,up)
        fit=result["risks"]["fits"]
        row("Поле печати",fit,"В габаритах области" if fit else "Превышен габарит области")
    except Exception as exc:
        row("Измерения",None,str(exc)[:180])
        if any(x["status"]==FAIL for x in result["checks"]):
            result["geometry"]=FAIL
    return result


def decision(d):
    if any(c["status"]==FAIL for c in d["checks"]):
        return FAIL
    risk=d.get("risks")
    if (not risk or any(c["status"]==UNKNOWN for c in d["checks"]) or not risk["bed_contact_mm2"]
            or risk["overhang_faces"] or any(p["status"]!="within" for p in risk["probes"])):
        return UNKNOWN
    return PASS


def slice_model(result,file,exe,work):
    """Slice only validated, mm, upright input. Never load project G-code or send it."""
    require(result["geometry"]==PASS and result["unit"]=="mm" and result["risks"]["fits"]
            and result["risks"]["orientation"]=="+Z" and result["risks"]["bed_contact_mm2"]>0,
            "Нужны исправный STL в мм, +Z, контакт со столом и подходящие габариты")
    raw=Path(file).read_bytes()
    require(sha(raw)==result["stl"]["sha256"],"STL изменился")
    p=result["profile"]
    x,y,z=map(lambda v:f"{v:g}",p["bed_mm"])
    settings=dict(name="Kontur trial",type="machine",inherits="",version="2.5.2.0",
                  printable_area=["0x0",x+"x0",x+"x"+y,"0x"+y],printable_height=z,
                  nozzle_diameter=[str(p["nozzle_mm"])],filament_density=[str(p["density_g_cm3"])],
                  filament_type=[p["material"]],use_relative_e_distances="0",wall_loops=str(p["walls"]),
                  layer_height=str(p["layer_mm"]),line_width=str(p["line_mm"]),
                  sparse_infill_density=str(p["infill_percent"])+"%")
    settings["from"]="User"
    with tempfile.TemporaryDirectory(dir=work) as folder:
        root=Path(folder).resolve()
        (root/"model.stl").write_bytes(raw)
        (root/"config.json").write_text(json.dumps(settings),encoding="utf-8")
        cmd=[str(Path(exe).resolve()),"--datadir",str(root/"data"),"--outputdir",".","--export-settings",
             "effective.json","--slice","0","--load-settings","config.json","--arrange","1","model.stl"]
        run=subprocess.run(cmd,cwd=root,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE,timeout=120,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        require(run.returncode==0,"OrcaSlicer: "+str(run.returncode)+" "+run.stderr.decode("utf8","replace")[:200])
        effective=read_card(root/"effective.json")
        for key in set(settings)-{"name","type","from","version","inherits"}:
            require(effective.get(key)==settings[key],"OrcaSlicer изменил параметр "+key)
        require(not effective.get("post_process") and effective["enable_support"]=="0",
                "Неожиданные настройки обработки или поддержек")
        raw_code=(root/"plate_1.gcode").read_bytes()
        header=raw_code.decode("utf-8","replace")
        def field(pattern):
            found=re.findall("^; "+pattern+r"\s*$",header,re.M)
            require(len(found)==1,"Нет однозначной статистики OrcaSlicer")
            return found[0]
        return dict(version=field(r"generated by OrcaSlicer ([^ ]+) on .+"),
                    time=field(r"estimated printing time \(normal mode\) = ([^\r\n]+)").strip(),
                    grams=float(field(r"total filament used \[g\] = ([0-9.]+)")),
                    length_mm=float(field(r"filament used \[mm\] = ([0-9.]+)")),
                    layers=int(field(r"total layer number: (\d+)")),support=False,
                    effective_sha256=sha((root/"effective.json").read_bytes()),gcode_sha256=sha(raw_code),
                    input_sha256=sha(raw),settings=settings)


def save(d,stl,out):
    d["status"]=decision(d)
    payload=json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False)
    triangles=[]
    if "risks" in d and d["mesh"]["triangles"]<=12000:
        raw=Path(stl).read_bytes()
        require(sha(raw)==d["stl"]["sha256"],"Изменилась редакция STL")
        triangles=(parse(raw)[0]*UNITS[d["unit"]]).round(6).tolist()
    page=(HERE/"printcheck.html").read_text(encoding="utf-8")
    page=page.replace("__TRIS__",json.dumps(triangles,separators=(",",":"))).replace("__DATA__",payload.replace("<",r"\u003c"))
    out=Path(out)
    out.mkdir(parents=True,exist_ok=False)
    (out/"report.json").write_text(payload+"\n",encoding="utf-8")
    (out/"report.html").write_text(page,encoding="utf-8")


def main():
    parser=argparse.ArgumentParser(description="Контур · Подготовка к печати")
    parser.add_argument("step",type=Path)
    parser.add_argument("stl",type=Path)
    parser.add_argument("--profile",required=True,type=Path)
    parser.add_argument("--stl-unit",choices=UNITS)
    parser.add_argument("--up",choices=["+Z","-Z"],default="+Z")
    parser.add_argument("--probes",type=Path)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--orca",action="store_true",help="Пробная нарезка локальным OrcaSlicer без печати")
    args=parser.parse_args()
    try:
        require(not args.out.exists(),"Каталог результата уже существует")
        probes=read_card(args.probes) if args.probes else []
        require(isinstance(probes,list),"Ожидается список проб")
        d=check(args.step,args.stl,read_card(args.profile),args.stl_unit,probes,args.up)
        if args.orca:
            try:
                work=HERE.parent/"build"/"print01"
                work.mkdir(parents=True,exist_ok=True)
                exe=Path("C:/Program Files/OrcaSlicer/orca-slicer.exe")
                d["slicer"]=slice_model(d,args.stl,exe,work)
            except Exception as exc:
                d["checks"].append(dict(name="Нарезка",status=UNKNOWN,detail=str(exc)[:240]))
        save(d,args.stl,args.out)
        code = CODES[d["status"]]
        summary = dict(status=d["status"],report=str(args.out/"report.json"),
                       geometry=d["geometry"],physical=d["physical"],
                       time=d["slicer"]["time"] if d["slicer"] else None)
    except Exception as exc:
        code, summary = 3, dict(status="error",reason=str(exc))
    summary.update(scope="print_preflight",code=code,version=VERSION,
                   decision=("pass","finding","unverified","error")[code])
    print(json.dumps(summary,ensure_ascii=False))
    return code


if __name__=="__main__":
    sys.exit(main())
