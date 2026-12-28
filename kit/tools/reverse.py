"""Регистрация открытого STL и двустороннее сравнение с поверхностью одного STEP."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from vtkmodules.vtkCommonCore import reference

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import printcheck as pc
import stepdiff as sd
import proof_json

VERSION = "0.2.1"
CODES = {"consistent": 0, "difference": 1, "incomplete": 2, "unverified": 2}
CLASSES = ("background", "within", "borderline", "different", "unknown")
require = sd.require
norm = np.linalg.norm


def validate(card):
    fields = {"unit","fit","check","fit_limit_mm","noise_mm","tolerance_mm","reach_mm"}
    require(isinstance(card,dict) and set(card)==fields, "Нужны единицы, две группы точек и четыре порога")
    require(card["unit"] in pc.UNITS, "Укажите единицу STL явно")
    for key in fields - {"unit","fit","check"}:
        require(pc.number(card[key]) and card[key]>=0, "Неверный порог "+key)
    require(0 < card["fit_limit_mm"] and
            card["noise_mm"]+card["fit_limit_mm"] < card["tolerance_mm"] < card["reach_mm"],
            "Проверьте пороги совмещения, шума, допуска и поиска")
    pairs = []
    for key in ("fit","check"):
        a = np.asarray(card[key])
        require(a.ndim==3 and a.shape[1:]==(2,3) and 3<=len(a)<=100 and a.dtype.kind in "iuf"
                and np.isfinite(a).all(), "Нужны минимум три пары XYZ в "+key)
        a = a.astype(float)
        a[:,0] *= pc.UNITS[card["unit"]]
        for p in (a[:,0],a[:,1]):
            sv = np.linalg.svd(p-p.mean(0),compute_uv=False)
            require(sv[1] > max(1e-6,0.01*sv[0]), "Точки почти коллинеарны")
        pairs.append(a)
    for p in np.concatenate(pairs).transpose(1,0,2):
        require(len(np.unique(p,axis=0))==len(p), "Точки совмещения и контроля должны различаться")
        sv = np.linalg.svd(p-p.mean(0),compute_uv=False)
        require(sv[2]>0.001*sv[0], "Для контроля ориентации нужны точки вне одной плоскости")
    return pairs


def register(fit, check):
    # Row vectors internally. The exported matrix multiplies homogeneous column vectors.
    a,b = fit.transpose(1,0,2)
    u,_,vt = np.linalg.svd((a-a.mean(0)).T @ (b-b.mean(0)))
    r = u @ np.diag([1.,1.,np.sign(np.linalg.det(u @ vt))]) @ vt
    t = b.mean(0)-a.mean(0) @ r
    matrix = np.eye(4)
    matrix[:3,:3],matrix[:3,3] = r.T,t

    def stats(x):
        return dict(rms_mm=float(np.sqrt(np.mean(x*x))),max_mm=float(x.max()))

    def errors(p):
        return stats(norm(p[:,0] @ r + t - p[:,1],axis=1))

    return r,t,dict(scan_mm_to_step_mm=matrix.tolist(),rotation_deg=float(np.degrees(
                    np.arccos(np.clip((r.trace()-1)/2,-1.,1.)))),
                    before=stats(norm(check[:,0]-check[:,1],axis=1)),fit=errors(fit),check=errors(check))


def nearest(index, points):
    cell,sub,d2 = reference(0),reference(0),reference(0.)
    q = [0.,0.,0.]
    hit = np.empty_like(points)
    ids = np.empty(len(points),dtype=int)
    for i,p in enumerate(points):
        index.FindClosestPoint(p,q,cell,sub,d2)
        hit[i],ids[i] = q,int(cell)
    require((ids>=0).all() and np.isfinite(hit).all(), "Нет ближайшей грани")
    return hit,ids


class Mesh:
    def __init__(self, tri):
        require(tri.ndim==3 and tri.shape[1:]==(3,3) and 0<len(tri)<=500_000
                and np.isfinite(tri).all() and np.abs(tri).max()<1e7, "Пустая, слишком большая или повреждённая сетка")
        a,b,c = tri.transpose(1,0,2)
        cross = np.cross(b-a,c-a)
        size = norm(cross,axis=1)
        require((size>1e-12).all(), "Вырожденная грань")
        self.tri = tri
        self.normals = cross/size[:,None]
        self.area = size/2
        # Exact shared STL vertices. No welding or hole filling.
        _,inv = np.unique(tri.reshape(-1,3),axis=0,return_inverse=True)
        ids = inv.reshape(-1,3)
        require(len(np.unique(np.sort(ids,axis=1),axis=0))==len(ids), "Повтор треугольника")
        edges = np.stack((ids,np.roll(ids,-1,axis=1)),axis=2).reshape(-1,2)
        _,ix,count = np.unique(np.sort(edges,axis=1),axis=0,return_inverse=True,return_counts=True)
        require(count.max()<=2, "Более двух граней на ребре")
        self.open = (count[ix.ravel()]==1).reshape(-1,3)
        self.n_open = int(self.open.sum())
        self.ends = np.isin(ids,edges[self.open.ravel()])
        self.index = pc.locator(tri)

    def boundary(self, q, ids):
        if not self.n_open:
            return np.zeros(len(ids),bool)
        # A nearest point can hit the end of a boundary edge via an interior triangle.
        a = self.tri[ids]
        edge = np.roll(a,-1,axis=1)-a
        p = q[:,None,:]-a
        u = np.clip((p*edge).sum(2)/(edge*edge).sum(2),0,1)
        near_edge = norm(p-u[:,:,None]*edge,axis=2)<1e-6
        return ((near_edge & self.open[ids]) | ((norm(p,axis=2)<1e-6) & self.ends[ids])).any(1)

    def samples(self, n, seed):
        # Stratify the cumulative area. One equal weight per observation.
        rng = np.random.default_rng(seed)
        dist = self.area.cumsum()
        ids = np.searchsorted(dist,(np.arange(n)+rng.random(n))*dist[-1]/n)
        a,b,c = self.tri[ids].transpose(1,0,2)
        # A low-discrepancy sequence limits clumps inside large facets. A seeded
        # shift per facet breaks correlations between similarly meshed regions.
        alpha = 1.324717957244746
        offset = rng.random((len(self.tri),2))
        uv = (np.arange(n)[:,None]*[1/alpha,1/alpha**2]+offset[ids]) % 1
        r,h = uv[:,:1],uv[:,1:]
        return a+np.sqrt(r)*((b-a)*(1-h)+(c-a)*h),ids


def triangulate(solid, chord):
    mesh = BRepMesh_IncrementalMesh(solid.wrapped,chord,False,.04,False)
    require(mesh.IsDone(), "Не удалось построить сетку STEP")
    vertices,faces = solid.tessellate(chord,.04)
    tri = np.array([v.toTuple() for v in vertices])[np.asarray(faces)]
    result = Mesh(tri)
    require(abs(result.area.sum()/solid.Area()-1)<0.001, "Площадь сетки отличается от STEP")
    return result


def spotcheck(surface, points, distances, forward):
    # Recheck the largest sampled differences and a spread of ordinary points on exact faces.
    indices = np.unique(np.r_[np.argsort(distances)[-12:],np.linspace(0,len(points)-1,32,dtype=int)])
    actual = []
    for p in points[indices]:
        v = sd.cq.Vertex.makeVertex(*p)
        calc = BRepExtrema_DistShapeShape(v.wrapped,surface.wrapped)
        require(calc.IsDone() and calc.NbSolution()>0, "Сбой проекции на грани STEP")
        actual.append(calc.Value())
    delta = np.asarray(actual)-(distances[indices] if forward else 0.)
    return dict(count=len(indices),max_delta_mm=float(np.abs(delta).max()),
                max_exact_mm=float(max(actual)))


def series(src,dst,surface,card,n,forward,guard):
    p,source_ids = src.samples(n,57 if forward else 83)
    q,ids = nearest(dst.index,p)
    d = norm(p-q,axis=1)
    boundary = dst.boundary(q,ids)
    far = d>card["reach_mm"]
    # A missing side of a thin wall can otherwise match the opposite face.
    opposite = (d>guard) & ((src.normals[source_ids]*dst.normals[ids]).sum(1)<-.5)
    valid = ~(far|boundary|opposite)
    threshold = card["tolerance_mm"]
    category = np.select([~valid,d>threshold+guard,d>=threshold-guard,d>guard],[4,3,2,1],default=0)
    counts = np.bincount(category,minlength=5)
    summary = dict(samples=n,source_area_mm2=float(src.area.sum()),
                   counts=dict(zip(CLASSES,counts.tolist())),
                   area_mm2=dict(zip(CLASSES,(counts*src.area.sum()/n).tolist())),
                   coverage_pct=float(valid.mean()*100),boundary_hits=int(boundary.sum()),far=int(far.sum()),
                   opposite=int(opposite.sum()),
                   spotcheck=spotcheck(surface,p,d,forward))
    if valid.any():
        i = int(np.argmax(np.where(valid,d,-1)))
        summary.update(max_mm=float(d[i]),p95_mm=float(np.percentile(d[valid],95)),
                       median_mm=float(np.median(d[valid])),
                       worst=dict(source=p[i].tolist(),nearest=q[i].tolist()))
    return summary, (p,q,d,category)


def check_native(native, evidence, step_hash):
    """Bind the measurement to a previously reopened M3D and its STEP export (0.6)."""
    record = proof_json.load_object(evidence)
    saved = record["reopened"]
    require(isinstance(saved,dict) and saved.get("solid") is True and
            type(saved.get("bodies")) is int and saved["bodies"]==1,
            "Не подтверждено повторное открытие одного тела детали")
    digest = pc.sha(Path(native).read_bytes())
    require(digest==record["files"]["m3d"]["sha256"] and step_hash==record["files"]["step"]["sha256"],
            "M3D и STEP расходятся с протоколом экспорта")
    return dict(name=Path(native).name,sha256=digest,parameters=saved["parameters"])


def compare(step, stl, card, samples=40000, native=None):
    fit,check = validate(card)
    require(type(samples) is int and 1000<=samples<=500000, "Нужно от 1000 до 500000 замеров на сторону")
    require(Path(stl).stat().st_size<=100*1024**2, "STL превышает 100 МиБ")
    raw = Path(stl).read_bytes()
    tri,_,fmt = pc.parse(raw)
    tri *= pc.UNITS[card["unit"]]
    solid,info = sd.read_step(step)
    r,t,reg = register(fit,check)
    chord = min(.001,card["tolerance_mm"]/100)
    guard = card["noise_mm"]+card["fit_limit_mm"]+chord
    require(guard*2<card["tolerance_mm"] and card["tolerance_mm"]+guard<card["reach_mm"],
            "Недостаточно запаса между неопределённостью, допуском и границей поиска")
    result = dict(version=VERSION,step=info,scan=dict(name=Path(stl).name,sha256=pc.sha(raw),format=fmt),
                  settings=card,registration=reg,chord_mm=chord,guard_mm=guard,status="unverified",
                  versions=dict(cadquery=sd.cq.__version__,ocp=sd.OCP.__version__,
                                vtk=pc.vtkVersion.GetVTKVersion(),numpy=np.__version__,python=sys.version.split()[0]))
    if native:
        result["native"] = check_native(*native,info["sha256"])
    if max(reg[k]["max_mm"] for k in ("fit","check"))>card["fit_limit_mm"]:
        result["reason"]="Совмещение отклонено по опорным или независимым контрольным точкам"
        return result,{}
    model = triangulate(solid,chord)
    require(not model.n_open,"Незамкнутая триангуляция STEP")
    scan = Mesh(tri @ r+t)
    result["scan"].update(triangles=len(tri),open_edges=scan.n_open)
    for mesh,points,key in ((scan,np.vstack([fit[:,0],check[:,0]]) @ r+t,"scan"),
                            (model,np.vstack([fit[:,1],check[:,1]]),"model")):
        error = float(norm(nearest(mesh.index,points)[0]-points,axis=1).max())
        reg[key+"_anchor_gap_mm"] = error
        if error>guard:
            result["reason"]="Опорная точка вне поверхности "+key
            return result,{}
    surface = sd.cq.Compound.makeCompound(solid.Faces())
    maps = {}
    for key,src,dst in (("scan_model",scan,model),("model_scan",model,scan)):
        result[key],maps[key] = series(src,dst,surface,card,samples,key=="scan_model",guard)
    both = [result[k] for k in maps]
    if any(s["spotcheck"]["max_delta_mm"]>chord+1e-6 for s in both):
        result["reason"]="Превышено отклонение триангуляции от точных граней"
    elif any(s["counts"]["different"] for s in both):
        result["status"]="difference"
    elif scan.n_open or any(s["counts"]["unknown"] or s["counts"]["borderline"] for s in both):
        result["status"]="incomplete"
    else:
        result["status"]="consistent"
    return result,maps

def dumps(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2)+"\n"


def save(out,result,maps):
    out = Path(out)
    out.mkdir(parents=True,exist_ok=False)
    (out/"result.json").write_text(dumps(result),encoding="utf-8")
    if maps:
        # Fixed-point coordinates for the browser. The compressed arrays retain full precision.
        values,raw = {},{}
        for key,(p,q,d,c) in maps.items():
            raw.update({key+"_"+k:v for k,v in zip(("source","nearest","distance","class"),(p,q,d,c))})
            values[key] = np.column_stack((p*1000,d*10000,c)).round().astype(np.int64).ravel().tolist()
        np.savez_compressed(out/"samples.npz",**raw)
        page = (HERE/"reverse.html").read_text(encoding="utf-8")
        data = json.dumps([result,values],ensure_ascii=False,separators=(",",":"),allow_nan=False)
        (out/"report.html").write_text(page.replace("__MEASUREMENTS__",data.replace("<",r"\u003c")),encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step",type=Path)
    parser.add_argument("stl",type=Path)
    parser.add_argument("card",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--samples",type=int,default=40000)
    parser.add_argument("--native",type=Path,nargs=2,metavar=("M3D","PROTOCOL"))
    args = parser.parse_args()
    try:
        require(not args.out.exists(),"Нужна новая папка результата")
        try:
            result,maps = compare(args.step,args.stl,pc.read_card(args.card),args.samples,args.native)
        except (ValueError,KeyError,TypeError) as exc:
            result,maps = dict(status="unverified",reason=str(exc),version=VERSION),{}
        save(args.out,result,maps)
        code = CODES[result["status"]]
        summary = dict(status=result["status"],reason=result.get("reason"),report=str(args.out/"result.json"),
                       unknown={k:result[k]["counts"]["unknown"] for k in maps})
    except Exception as exc:
        code, summary = 3, dict(status="error",reason=str(exc))
    summary.update(scope="sampled_surface",code=code,version=VERSION,
                   decision=("pass","finding","unverified","error")[code])
    print(json.dumps(summary,ensure_ascii=False))
    return code


if __name__=="__main__":
    sys.exit(main())
