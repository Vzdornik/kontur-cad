"""Independent measurements on re-imported STEP solids, assembly and printable meshes."""
import itertools
import math
from pathlib import Path
import sys

import cadquery as cq
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Surface

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE/"kompas")]
import stepdiff as sd
import printcheck as pc
import proof_json
from verify06 import mesh

require=sd.require
TOL=1e-5
SURFACE_MM=.02  # Mesh approximation budget for exports of this generator.


def close(measured,expected,label,tol=TOL):
    require(abs(measured-expected)<=tol,f"{label} · {measured:g} вместо {expected:g}")


def cylinders(part):
    values=[]
    for f in part.Faces():
        if f.geomType()=="PLANE":
            continue
        require(f.geomType()=="CYLINDER","Непредусмотренная поверхность")
        c=BRepAdaptor_Surface(f.wrapped).Cylinder()
        require(abs(c.Axis().Direction().Z())>1-1e-10,"Наклонная ось")
        location=c.Location()
        z=[v.Z for v in f.Vertices()]
        lo,hi=min(z),max(z)
        close(f.Area(),2*math.pi*c.Radius()*(hi-lo),"Неполная стенка",.0001)
        values.append([location.X(),location.Y(),2*c.Radius(),lo,hi])
    return values


def at(rows,xy,d,lo,hi):
    candidates=[v for v in rows if math.dist(v[:2],xy)<TOL and abs(v[2]-d)<TOL]
    require(len(candidates)==1,f"Нет однозначной поверхности Ø{d:g} в {xy}")
    v=candidates[0]
    close(v[3],lo,"Нижняя граница")
    close(v[4],hi,"Верхняя граница")
    return v


def overlap(a,b):
    x,y=sd.bounds(a),sd.bounds(b)
    if any(min(x[k+3],y[k+3])-max(x[k],y[k])<-TOL for k in range(3)):
        return 0.
    return sd.boolean(a,b,sd.BRepAlgoAPI_Common)[1]["volume_mm3"]


def clear(tool,obstacles,label):
    for obj in obstacles:
        require(overlap(tool,obj)<1e-7,label)


def read(folder,name):
    body,meta=sd.read_step(folder/(name+".step"))
    path=folder/(name+".stl")
    stl=mesh(path,meta["bounds_mm"],meta["volume_mm3"])
    raw=path.read_bytes()
    require(pc.sha(raw)==stl["sha256"],"Изменилась сетка "+name)
    xyz,normals,_=pc.parse(raw)
    require(len(xyz)<=100000 and np.isfinite(normals).all(),"Некорректная сетка "+name)
    topology,index=pc.topology(xyz,normals)
    if index is None:
        raise sd.Unverified(pc.mesh_issue(topology)+" · "+name)
    require(stl["accepted"],"Не совпала сетка "+name)
    # Tessellate a copy so triangulation cannot inflate later exact bounds.
    deviations=pc.deviations(body.copy(),xyz,index,SURFACE_MM,2500)
    for direction,result in deviations.items():
        require(result["max_mm"]<=SURFACE_MM,
                f"{name}.stl · {direction} · отклонение поверхности {result['max_mm']:.6g} мм > {SURFACE_MM:g} мм")
    stl.update(surface_mm=SURFACE_MM,deviations=deviations)
    return body,dict(step=meta,stl=stl)


def coupon_checks(foot,top,p):
    pitch=max(16.,p["boss_mm"]+5)
    h=p["depth_mm"]+3
    holes,upper=cylinders(foot),cylinders(top)
    require(len(holes)==6 and len(upper)==3,"Состав калибра")
    values=[]
    for i,d in enumerate([4.,4.1,4.2]):
        xy=[pitch*i+pitch/2,pitch/2]
        bore=at(holes,xy,d,3,h)
        at(holes,xy,p["boss_mm"],3,h)
        through=at(upper,xy,p["through_mm"],0,p["lid_mm"])
        close(math.dist(through[:2],bore[:2]),0,"Соосность калибра")
        values.append(dict(xy_mm=xy,diameter_mm=bore[2],depth_mm=bore[4]-bore[3],floor_mm=bore[3]))
    placed=top.translate((0,0,h))
    clear(placed,[foot],"Пересечение образца и планки")
    close(placed.distance(foot),0,"Касание калибра")
    return values


def inspect_geometry(base,lid,assembly,p):
    x,y,h=p["size_mm"]
    w,t,l=p["wall_mm"],p["lid_mm"],p["plug_mm"]
    dx,dy=p["inset_mm"]
    b=p["boss_mm"]
    d=4+p["compensation_mm"]
    relief=b+2*p["relief_gap_mm"]
    seat=p["depth_mm"]
    thru=p["through_mm"]
    top=h+t
    cap=lid.rotate((0,0,0),(1,0,0),180).translate((0,y,top))
    for obj,zmax in [(base,h),(lid,t+l)]:
        for v,ref in zip(sd.bounds(obj),[0,0,0,x,y,zmax]):
            close(v,ref,"Габариты")
    lower=cylinders(base)
    upper=cylinders(cap)
    require(len(lower)==len(upper)==8,"Ожидалось четыре пары поверхностей на деталь")
    # Independent material balances. Four disks of diameter D have total area pi D².
    v=x*y*h-(x-2*w)*(y-2*w)*(h-w)+math.pi*(b*b*(h-w)-d*d*seat)
    close(base.Volume(),v,"Объём основания",.001)
    border=w+p["side_gap_mm"]
    u=x*y*t+(x-2*border)*(y-2*border)*l-math.pi*(thru**2*t+relief**2*l)
    close(lid.Volume(),u,"Объём крышки",.001)
    close(base.distance(cap),0,"Опора крышки")
    clear(cap,[base],"Пересечение крышки с основанием")
    # At full insertion, side faces of the vertical plug must clear the cavity walls.
    sides=[f for f in cap.Faces() if f.geomType()=="PLANE" and
           abs(sd.bounds(f)[2]-(h-l))<TOL and abs(sd.bounds(f)[5]-h)<TOL]
    require(len(sides)==4,"Нет боковых плоскостей выступа")
    gaps=sorted(min(abs(f.Center().x-w),abs(f.Center().x-(x-w))) if abs(f.normalAt().x)>.9
                else min(abs(f.Center().y-w),abs(f.Center().y-(y-w))) for f in sides)
    for gap in gaps:
        close(gap,p["side_gap_mm"],"Зазор к стенке")
    require(len(assembly)==10,"Ожидаются 10 тел")
    fitted,placed=sorted(assembly,key=lambda s:sd.bounds(s)[3]-sd.bounds(s)[0],reverse=True)[:2]
    fitted,placed=sorted((fitted,placed),key=lambda s:sd.bounds(s)[2])
    require(sd.differences(cap,placed)[0]["equal_within_tolerance"],"Иная крышка в сборке")
    rings=[s for s in assembly if abs(sd.bounds(s)[5]-h)<TOL and abs(sd.bounds(s)[2]-h+5.7)<TOL]
    screws=[s for s in assembly if abs(sd.bounds(s)[5]-top-3)<TOL]
    require(len(rings)==len(screws)==4,"Неполный крепёж")
    pairs=list(itertools.combinations(assembly,2))
    hits=[vol for a,b in pairs if (vol:=overlap(a,b))>1e-7]
    require(not hits,"Пересечение тел после установки")
    observations=[]
    # Measure each axis in the base, cap, installed insert and screw, ignoring STEP order.
    for X,Y in itertools.product((dx,x-dx),(dy,y-dy)):
        xy=[X,Y]
        boss=at(lower,xy,b,w,h)
        hole=at(lower,xy,d,h-seat,h)
        opening=at(upper,xy,thru,h,top)
        recess=at(upper,xy,relief,h-l,h)
        ring=min(rings,key=lambda s:math.dist(sd.bounds(s)[:2],(X-2.3,Y-2.3)))
        screw=min(screws,key=lambda s:math.dist(sd.bounds(s)[:2],(X-2.75,Y-2.75)))
        insert=at(cylinders(ring),xy,4.6,h-5.7,h)
        inner=at(cylinders(ring),xy,3,h-5.7,h)
        head=at(cylinders(screw),xy,5.5,top,top+3)
        shank=at(cylinders(screw),xy,3,top-8,top)
        close(ring.Volume(),math.pi*(2.3**2-1.5**2)*5.7,"Объём вставки",.0001)
        close(screw.Volume(),math.pi*(2.75**2*3+1.5**2*8)-math.sqrt(3)/2*2.5**2*1.5,
              "Объём винта",.0001)
        error=max(math.dist(hole[:2],r[:2]) for r in (boss,opening,recess,insert,inner,head,shank))
        close(error,0,"Смещение оси")
        close(placed.distance(screw),0,"Прилегание головки")
        close(placed.distance(ring),0,"Торец вставки")
        close(ring.distance(fitted),0,"Посадка вставки")
        # Raw overlap is intentional knurl stock. Remove only the ring envelopes, then compare.
        raw=overlap(base,ring)
        close(raw,math.pi*(2.3**2-(d/2)**2)*5.7,"Припуск под накатку",.0001)
        depth=hole[4]-hole[3]
        engagement=insert[4]-shank[3]
        radial=(boss[2]-insert[2])/2
        require(depth>=6.7-TOL and hole[3]>=w-TOL and radial>=1.6-TOL,"Мала глубина или остаток")
        require(engagement>=3.5-TOL and shank[3]-insert[3]>=.5-TOL,"Винт выходит из рабочего диапазона")
        require((recess[2]-boss[2])/2>=.3-TOL and opening[2]-shank[2]>=.3-TOL,"Недостаточный проход")
        # Vertical swept envelopes. During setting there is no lid. The tip bears on the insert.
        tool=cq.Solid.makeCylinder(p["installer_mm"]/2,35,(X,Y,h))
        clear(tool,[base],"Помеха над гнездом")
        keepout=min(X-w,x-w-X,Y-w,y-w-Y,x-2*dx-b/2,y-2*dy-b/2)-p["installer_mm"]/2
        require(keepout>=.5-TOL,"Инструмент близок к стенке или соседней стойке")
        # Model bit reaches 1 mm into a 1.5 mm socket. Test surrounding holder and other heads.
        bit=cq.Workplane("XY",origin=(X,Y,top+2)).polygon(6,4.9/math.sqrt(3)).extrude(30).val()
        clear(bit,assembly,"Ключ не входит в головку")
        sleeve=cq.Solid.makeCylinder(p["driver_mm"]/2,30,(X,Y,top+.5))
        obstacles=[s for s in assembly if s is not screw]
        clear(sleeve,obstacles,"Нет доступа к головке")
        approach=cq.Solid.makeCylinder(1.5,8+30,(X,Y,top-8))
        clear(approach,obstacles,"Помеха при подводе винта")
        observations.append(dict(xy_mm=xy,axis_error_mm=error,bore_mm=hole[2],depth_mm=depth,
                                 bottom_mm=hole[3],radial_wall_mm=radial,
                                 below_insert_mm=insert[3]-hole[3],engagement_mm=engagement,
                                 screw_to_insert_end_mm=shank[3]-insert[3],screw_to_floor_mm=shank[3]-hole[3],
                                 radial_relief_mm=(recess[2]-boss[2])/2,
                                 radial_screw_gap_mm=(opening[2]-shank[2])/2,
                                 installer_margin_mm=keepout,tool_access=True,stock_overlap_mm3=raw))
    reference=base.cut(*rings)
    comparison=sd.differences(fitted,reference)[0]
    diff=comparison["symmetric_mm3"]
    require(comparison["equal_within_tolerance"],"Изменение основания вне гнёзд")
    return dict(stations=observations,side_gaps_mm=gaps,solids=len(assembly),pairs=len(pairs),
                collisions=len(hits),base_residual_mm3=diff,base_volume_mm3=v,lid_volume_mm3=u)


def check(folder,p,reference=proof_json.OMITTED):
    folder=Path(folder)
    if reference is not proof_json.OMITTED:
        require(isinstance(reference,dict) and reference.get("status")=="pass"
                and proof_json.same_document(reference.get("card"),p)
                and isinstance(reference.get("files"),dict)
                and isinstance(reference.get("assembly"),dict),
                "Неполный исходный отчёт или другая карта")
        for name in ("base","lid","coupon","coupon-lid"):
            pair=reference["files"].get(name)
            require(isinstance(pair,dict) and all(isinstance(pair.get(ext),dict) for ext in ("step","stl")),
                    "Нет исходной пары STEP/STL для "+name)
    bodies,files={},{}
    for name in ("base","lid","coupon","coupon-lid"):
        bodies[name],files[name]=read(folder,name)
    loaded,info=sd.read_shape(folder/"assembly.step")
    require(loaded.isValid() and all(item.ShapeType()=="Solid" for item in loaded),"Некорректная сборка")
    assembly=loaded.Solids()
    for obj in assembly:
        sd.describe(obj)
    fit=inspect_geometry(bodies["base"],bodies["lid"],assembly,p)
    strip=coupon_checks(bodies["coupon"],bodies["coupon-lid"],p)
    if reference is not proof_json.OMITTED:
        for name,pair in files.items():
            for ext,record in pair.items():
                require(reference["files"][name][ext].get("sha256")==record["sha256"],
                        f"Другая редакция {name}.{ext}")
        require(reference["assembly"].get("sha256")==info["sha256"],"Другая редакция assembly.step")
    return dict(status="pass",files=files,assembly=info,fit=fit,coupon=strip)
