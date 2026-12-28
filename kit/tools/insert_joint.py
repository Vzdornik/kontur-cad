"""Kontur. Four coordinated insert stations, matching lid and a three-hole coupon."""
import argparse
import json
import math
from pathlib import Path
import sys
import tempfile

import cadquery as cq
import OCP

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import stepdiff as sd
import joint_check as verify
import proof_json

VERSION="0.2.1"
FIELDS=set("""insert screw size_mm wall_mm lid_mm plug_mm inset_mm boss_mm depth_mm
           compensation_mm side_gap_mm relief_gap_mm through_mm installer_mm driver_mm""".split())
INSERT="TC-M3x5.7"
SCREW="ISO 4762 M3x8"
OD,LENGTH,BORE=4.6,5.7,4.0
HEAD,HEAD_HEIGHT,SHANK,UNDER_HEAD=5.5,3.,3.,8.
require=sd.require


def read_card(file):
    def unique(pairs):
        require(len(dict(pairs))==len(pairs),"Повтор поля карты")
        return dict(pairs)
    p=json.loads(Path(file).read_text(encoding="utf-8-sig"),object_pairs_hook=unique)
    validate(p)
    return p


def validate(p):
    require(isinstance(p,dict) and set(p)==FIELDS,"Проверьте поля карты")
    require(p["insert"]==INSERT and p["screw"]==SCREW,"Неизвестный комплект крепежа")
    def positive(v):
        return type(v) in (float,int) and math.isfinite(v) and v>0
    for name,n in (("size_mm",3),("inset_mm",2)):
        require(isinstance(p[name],list) and len(p[name])==n and all(map(positive,p[name])),"Неверно задано "+name)
    require(all(positive(v) for k,v in p.items() if k not in
                ("size_mm","inset_mm","insert","screw","compensation_mm")),"Недопустимый размер")
    delta=p["compensation_mm"]
    require(type(delta) in (float,int) and 0<=delta<=.2,"Поправка по диаметру вне серии 0…0,20 мм")
    x,y,h=p["size_mm"]
    i,j=p["inset_mm"]
    w,r=p["wall_mm"],p["boss_mm"]/2
    relief=r+p["relief_gap_mm"]
    require(w>=1.6 and r-OD/2>=1.6-1e-9,"Остаток стенки меньше 1,6 мм")
    require(p["depth_mm"]>=LENGTH+1,"Гнездо должно быть не мельче 6,7 мм")
    require(h-p["depth_mm"]>=w and h-w-p["plug_mm"]>=.5,"Недостаточный остаток под гнездом или выступом")
    require(3.3<=p["through_mm"]<=3.6,"Недостаточный проход винта или опора головки")
    require(3.5<=UNDER_HEAD-p["lid_mm"]<=LENGTH-.5+1e-9,"Неверное заглубление M3×8")
    require(p["side_gap_mm"]>=.2 and p["relief_gap_mm"]>=.3,"Малый сборочный зазор")
    require(min(i,j)-w-p["side_gap_mm"]-relief>=1.2-1e-9,"Слишком тонкая перемычка выступа")
    span=min(x-2*i,y-2*j)
    require(span-2*relief>=1.2,"Площадки перекрываются или слишком близки")
    require(p["installer_mm"]>=OD and p["driver_mm"]>=HEAD,"Недопустимый габарит инструмента")
    require(min(min(i,j)-w,span-r)-p["installer_mm"]/2>=.5,
            "Нет резерва для установочного инструмента")
    require(span-HEAD/2-p["driver_mm"]/2>=.5,"Отвёртка задевает соседнюю головку")
    return [(i,j),(x-i,j),(x-i,y-j),(i,y-j)]


def box(x,y,z,at=(0,0,0)):
    return cq.Solid.makeBox(x,y,z,at)


def cylinder(d,h,xy,z):
    return cq.Solid.makeCylinder(d/2,h,(*xy,z))


def one(shape):
    solids=shape.Solids()
    require(len(solids)==1 and solids[0].isValid(),"Ожидалось одно цельное тело")
    return solids[0]


def housing(p,points):
    x,y,h=p["size_mm"]
    w,t,l=p["wall_mm"],p["lid_mm"],p["plug_mm"]
    b=w+p["side_gap_mm"]
    d=p["boss_mm"]
    # Base upright. The removable lid is modelled upside down for a flat print.
    base=box(x,y,h).cut(box(x-2*w,y-2*w,h,(w,w,w)))
    lid=box(x,y,t).fuse(box(x-2*b,y-2*b,l,(b,b,t)))
    for xy in points:
        base=base.fuse(cylinder(d,h-w,xy,w))
        base=base.cut(cylinder(BORE+p["compensation_mm"],p["depth_mm"]+1,xy,h-p["depth_mm"]))
        local=(xy[0],y-xy[1])
        lid=lid.cut(cylinder(d+2*p["relief_gap_mm"],l+1,local,t))
        lid=lid.cut(cylinder(p["through_mm"],t+2,local,-1))
    return one(base.clean()),one(lid.clean())


def fitted(p,base,lid,points):
    _,y,h=p["size_mm"]
    top=h+p["lid_mm"]
    cap=lid.rotate((0,0,0),(1,0,0),180).translate((0,y,top))
    inserts=[]
    screws=[]
    for xy in points:
        # Simplified occupied volume after setting. This relieved base is never exported for printing.
        outer=cylinder(OD,LENGTH,xy,h-LENGTH)
        base=base.cut(outer)
        inserts.append(one(outer.cut(cylinder(SHANK,LENGTH+2,xy,h-LENGTH-1))))
        screw=cylinder(SHANK,UNDER_HEAD,xy,top-UNDER_HEAD).fuse(cylinder(HEAD,HEAD_HEIGHT,xy,top))
        # Hex across flats 2.5. Socket depth is a modelling assumption.
        key=cq.Workplane("XY",origin=(*xy,top+HEAD_HEIGHT-1.5)).polygon(6,5/math.sqrt(3)).extrude(2).val()
        screws.append(one(screw.cut(key)))
    return [one(base),cap,*inserts,*screws]


def coupon(p):
    # Three posts on a shared foot. Increasing size along X, origin identified by clipped corner.
    depth=p["depth_mm"]
    r=p["boss_mm"]/2
    pitch=max(16.,2*r+5.)
    w=3.
    t=p["lid_mm"]
    foot=box(3*pitch,pitch,w)
    cap=box(3*pitch,pitch,t)
    notch=cq.Workplane("XY").polyline([(0,0),(3,0),(0,3)]).close().extrude(max(w,t)+1).val()
    foot=foot.cut(notch)
    cap=cap.cut(notch)
    for i,d in enumerate((4.,4.1,4.2)):
        xy=((i+.5)*pitch,pitch/2)
        foot=foot.fuse(cylinder(2*r,depth,xy,w)).cut(cylinder(d,depth+1,xy,w))
        cap=cap.cut(cylinder(p["through_mm"],t+2,xy,-1))
    return one(foot.clean()),one(cap.clean())


def write_pair(folder,name,shape):
    cq.exporters.export(shape,str(folder/(name+".step")))
    require(shape.exportStl(str(folder/(name+".stl")),tolerance=.005,angularTolerance=.05,
                            relative=False,parallel=False),"Сбой STL "+name)


def generate(p,out):
    points=validate(p)
    out=Path(out).resolve()
    require(not out.exists(),"Каталог результата уже существует")
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        folder=Path(tmp)/"kit"
        folder.mkdir()
        base,lid=housing(p,points)
        parts=fitted(p,base,lid,points)
        sample,strip=coupon(p)
        for key,shape in (("base",base),("lid",lid),("coupon",sample),("coupon-lid",strip)):
            write_pair(folder,key,shape)
        cq.exporters.export(cq.Compound.makeCompound(parts),str(folder/"assembly.step"))
        report=verify.check(folder,p)
        report.update(version=VERSION,cadquery=cq.__version__,ocp=OCP.__version__,
                      python=sys.version.split()[0],card=p,physical="unverified")
        text=json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False)
        (folder/"report.json").write_text(text+"\n",encoding="utf-8")
        page=(HERE/"insert_joint.html").read_text(encoding="utf-8").replace("__DATA__",text.replace("<",r"\u003c"))
        (folder/"report.html").write_text(page,encoding="utf-8")
        folder.rename(out)
    return report


def main():
    parser=argparse.ArgumentParser(description="Контур · Узел крышки с термовставками")
    parser.add_argument("card",type=Path)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out",type=Path)
    mode.add_argument("--verify",type=Path,help="Повторно измерить готовый комплект")
    parser.add_argument("--reference",type=Path,help="Доверенный отчёт исходной выдачи")
    args=parser.parse_args()
    try:
        if args.reference and not args.verify:
            raise ValueError("--reference применяется только с --verify")
        p=read_card(args.card)
        if args.verify:
            reference=proof_json.load_object(args.reference) if args.reference is not None else proof_json.OMITTED
            result=verify.check(args.verify,p,reference)
        else:
            result=generate(p,args.out)
        peaks={name:max(row["max_mm"] for row in pair["stl"]["deviations"].values())
               for name,pair in result["files"].items()}
        code=0
        summary=dict(status=result["status"],max_mm=peaks,surface_mm=verify.SURFACE_MM,
                     reference="matched" if args.reference else "not_supplied")
        if args.out:
            summary["report"]=str(args.out/"report.json")
    except sd.Unverified as exc:
        code,summary=1,dict(status="rejected",reason=str(exc))
    except Exception as exc:
        code,summary=3,dict(status="error",reason=str(exc))
    summary["physical"]="unverified"
    summary.update(scope="joint_geometry",code=code,version=VERSION,
                   decision=("pass","finding","unverified","error")[code])
    print(json.dumps(summary,ensure_ascii=False))
    return code


if __name__=="__main__":
    sys.exit(main())
