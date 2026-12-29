"""Kontur. Sample a single move or an ordered sequence of rigid group moves."""
import argparse
import itertools
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from engineering import number, read_json
import stepdiff as sd
import motion_phases as phases
from OCP.BRepExtrema import BRepExtrema_DistShapeShape

VERSION = "0.2.0"
EPS = 1e-6  # mm, numerical contact band
CODES = {"clear_samples":0, "violation":1, "unverified":2}
require = sd.require


def vector(x):
    return isinstance(x,list) and len(x)==3 and all(number(t) for t in x)


def direction(v):
    require(vector(v) and math.hypot(*v)>0, "Ожидается ненулевой вектор оси")
    return [x/math.hypot(*v) for x in v]


def validate_single(plan):
    require(set(plan)=={"name","parts","pairs","motion"} and isinstance(plan["name"],str)
            and plan["name"].strip(), "Проверьте состав карты")
    parts=plan["parts"]
    require(isinstance(parts,dict) and len(parts)>=2, "Нужно хотя бы два компонента")
    for key,p in parts.items():
        require(isinstance(key,str) and key.strip() and isinstance(p["step"],str) and p["step"]
                and set(p)<={"step","origin","rotations","sha256"} and vector(p["origin"]),
                "Некорректный компонент")
        for axis,angle in p.get("rotations",[]):
            direction(axis)
            require(number(angle),"Некорректный угол")
    m=plan["motion"]
    require(set(m)=={"kind","moving","axis","pivot","start","end","step","resolution"}
            and m["kind"] in ("rotation","translation") and m["moving"] in parts
            and vector(m["pivot"]), "Проверьте закон движения")
    direction(m["axis"])
    require(all(number(m[k]) for k in ("start","end","step","resolution"))
            and m["start"]!=m["end"] and 0<m["resolution"]<m["step"] and
            m["resolution"] < abs(m["start"]-m["end"]) and
            abs(m["start"]-m["end"])/m["step"]<=10000 and
            m["resolution"]>=max(1e-9,8*math.ulp(max(abs(m["start"]),abs(m["end"])))),
            "Некорректный ход, шаг или разрешение")
    remaining={frozenset(c) for c in itertools.combinations(parts,2)}
    for rule in plan["pairs"]:
        ids=rule["ids"]
        require(set(rule)=={"ids","min_mm","allow_touch"} and isinstance(ids,list) and len(ids)==2
                and frozenset(ids) in remaining, "Неизвестная или повторная пара")
        require(number(rule["min_mm"]) and rule["min_mm"]>=0 and type(rule["allow_touch"]) is bool
                and not (rule["min_mm"] and rule["allow_touch"]), "Уточните зазор и допустимость касания")
        remaining.remove(frozenset(ids))
    require(not remaining, "Нужны правила для всех пар")


def validate(plan):
    if "phases" in plan:
        phases.validate(plan, validate_single)
    else:
        validate_single(plan)


def read_plan(file):
    plan=read_json(Path(file).read_bytes())
    validate(plan)
    return plan


def parts_at_zero(plan, folder):
    cache, shapes, info = {}, {}, {}
    for key, row in plan["parts"].items():
        file=Path(folder)/row["step"]
        if file not in cache:
            cache[file]=sd.read_step(file)
        shape,meta=cache[file]
        if "sha256" in row:
            require(meta["sha256"]==row["sha256"], "Другая редакция STEP для "+key)
        for axis,degrees in row.get("rotations",[]):
            shape=shape.rotate((0,0,0),tuple(axis),degrees)
        shapes[key]=shape.translate(tuple(row["origin"]))
        info[key]=meta
    return shapes,info


def move(shape,m,q):
    unit=direction(m["axis"])
    if m["kind"]=="translation":
        return shape.translate(tuple(q*t for t in unit))
    p=m["pivot"]
    return shape.rotate(tuple(p),tuple(x+t for x,t in zip(p,unit)),q)


def _pair(a,b,rule,roundoff_mm,check_volume=False):
    """Both arguments must be individual solids."""
    calc=BRepExtrema_DistShapeShape(a.wrapped,b.wrapped)
    require(calc.IsDone() and calc.NbSolution()>0, "Не удалось измерить расстояние")
    gap=calc.Value()
    require(math.isfinite(gap) and gap>=0, "Некорректное расстояние")
    volume=0.
    points=[calc.PointOnShape1(1).Coord(),calc.PointOnShape2(1).Coord()]
    if gap<=EPS or check_volume:
        pieces,common=sd.boolean(a,b,sd.BRepAlgoAPI_Common)
        volume=common["volume_mm3"]
        if volume>0:
            gap=0.
            p=pieces[0].Vertices()[0].Center().toTuple()
            points=[p,p]
    kind=("overlap" if volume>0 else "touch" if gap<=EPS else
          "low" if rule["min_mm"]-gap>roundoff_mm else "free")
    bad=kind in ("low","overlap") or (kind=="touch" and not rule["allow_touch"])
    return dict(gap_mm=gap,volume_mm3=volume,kind=kind,bad=bad,
                closest_mm=points)


def _lower(a,b):
    # Box separation is only a lower bound. Overlapping boxes prove nothing.
    return max(0.,*(max(a[i]-b[i+3],b[i]-a[i+3])-EPS for i in range(3)))


def _members(shape):
    solids=shape.Solids()
    require(solids,"Участник без твёрдых тел")
    members=[(s,sd.bounds(s)) for s in solids]
    for (a,box_a),(b,box_b) in itertools.combinations(members,2):
        if not _lower(box_a,box_b):
            _,common=sd.boolean(a,b,sd.BRepAlgoAPI_Common)
            require(common["volume_mm3"]==0,"Тела одной позиции пересекаются. Объём неоднозначен")
    return members


def measure(a,b,rule,roundoff_mm=0.):
    """Distance to a compound boundary can be positive inside its material."""
    if a.ShapeType()==b.ShapeType()=="Solid":
        return _pair(a,b,rule,roundoff_mm)
    left,right=_members(a),_members(b)
    best=None
    volumes=[]
    for (x,xb),(y,yb) in itertools.product(left,right):
        lower=_lower(xb,yb)
        if best and lower>best["gap_mm"]:
            continue
        row=_pair(x,y,rule,roundoff_mm,check_volume=lower==0)
        if row["volume_mm3"]>0:
            volumes.append(row["volume_mm3"])
        if best is None or (row["gap_mm"],-row["volume_mm3"])<(best["gap_mm"],-best["volume_mm3"]):
            best=row
    return dict(best,volume_mm3=math.fsum(volumes))


def limits(a,b,m):
    """Distance is Lipschitz. Either body can be held fixed in relative motion."""
    axis=direction(m["axis"])
    boxes=[sd.bounds(s) for s in (a,b)]
    floor=0
    for i,c in enumerate(axis):
        if (m["kind"]=="rotation" and all(x==0 for j,x in enumerate(axis) if j!=i)) or (
                m["kind"]=="translation" and c==0):
            x,y=boxes
            floor=max(floor,x[i]-y[i+3],y[i]-x[i+3])
    if m["kind"]=="translation":
        return 1.,floor
    def radius(box):
        far=0
        for corner in itertools.product(*zip(box[:3],box[3:])):
            u=[x-y for x,y in zip(corner,m["pivot"])]
            dot=sum(x*t for x,t in zip(u,axis))
            far=max(far,math.hypot(*(x-dot*t for x,t in zip(u,axis))))
        return far
    return math.radians(min(map(radius,boxes))),floor


def transitions(rows,key,resolution):
    result=[]
    for a,b in zip(rows,rows[1:]):
        if key(a)!=key(b):
            fine=abs(a["q"]-b["q"])<=resolution
            result.append(dict(event="enter" if key(b) else "exit",before=a["q"],after=b["q"],
                               estimate=(a["q"]+b["q"])/2 if fine else None))
    return result


def runs(rows):
    result=[]
    for state,grp in itertools.groupby(rows,lambda r:r["kind"]):
        samples=list(grp)
        result.append(dict(kind=state,first=samples[0]["q"],last=samples[-1]["q"],count=len(samples)))
    return result


def inspect_pair(shapes,rule,m,budget,intervals=None,roundoff_mm=0.):
    u,v=rule["ids"]
    a,b=shapes[u],shapes[v]
    active=m["moving"] in (u,v)
    speed,floor=limits(a,b,m) if active else (0.,0.)
    start,end=m["start"],m["end"]
    sign=1 if end>start else -1
    cache,uncertain={},[]
    def sample(q):
        if q not in cache:
            if len(cache)>=budget:
                return None
            left=move(a,m,q) if u==m["moving"] else a
            right=move(b,m,q) if v==m["moving"] else b
            cache[q]=dict(q=q,**measure(left,right,rule,roundoff_mm))
        return cache[q]
    count=math.ceil(abs(end-start)/m["step"])
    grid=[start+sign*i*m["step"] for i in range(count) if i*m["step"]<abs(end-start)]+[end]
    if not active:
        grid=[start]
    if intervals is not None and len(grid)>budget:
        # Preserve both ends even if the requested coarse grid cannot fit.
        grid=[start,end]
        uncertain.append([start,end,"coarse_budget"])
    require(len(grid)<=budget, "Лимит меньше числа исходных точек")
    for q in grid:
        sample(q)
    def record(x,y,state,**data):
        if intervals is not None:
            intervals.append(dict(start=x,end=y,state=state,**data))
    if not active:
        record(start,end,"rigid_relative",kind=cache[start]["kind"])
    def refine(x,y):
        left,right=cache[x],cache[y]
        length=abs(x-y)
        # Focus on first loss of gap/contact. A sampled overlap run may hide a release.
        if left["kind"]==right["kind"]=="overlap":
            record(x,y,"sampled_overlap")
            return
        if left["kind"]==right["kind"] and left["kind"] in ("free","low"):
            target=rule["min_mm"] if left["kind"]=="free" else 0
            # Sum the two endpoint bounds. The two travel lengths add up to length.
            total=left["gap_mm"]+right["gap_mm"]
            lower=max(floor,(total-speed*length)/2)
            upper=(total+speed*length)/2
            if lower>target+EPS and (left["kind"]=="free" or upper<rule["min_mm"]-EPS):
                record(x,y,"bounded_"+left["kind"],lower_mm=lower,upper_mm=upper)
                return
        if length<=m["resolution"]:
            if left["kind"]==right["kind"]:
                uncertain.append([x,y,"resolution"])
                record(x,y,"resolution")
            else:
                record(x,y,"transition")
            return
        middle=(x+y)/2
        if sample(middle) is None:
            uncertain.append([x,y,"budget"])
            record(x,y,"budget")
            return
        refine(x,middle)
        refine(middle,y)
    for x,y in zip(grid,grid[1:]):
        refine(x,y)
    rows=sorted(cache.values(),key=lambda r:sign*r["q"])
    status="violation" if any(r["bad"] for r in rows) else "unverified" if uncertain else "clear_samples"
    contact=lambda r:r["gap_mm"]<=EPS
    return dict(**rule,active=active,status=status,samples=rows,coarse=grid,unresolved=uncertain,
                min_measured_mm=min(r["gap_mm"] for r in rows),max_measured_mm=max(r["gap_mm"] for r in rows),
                max_measured_mm3=max(r["volume_mm3"] for r in rows),runs=runs(rows),
                contact=transitions(rows,contact,m["resolution"]),
                violation=transitions(rows,lambda r:r["bad"],m["resolution"]),
                starts_in_contact=contact(rows[0]),starts_in_violation=rows[0]["bad"])


def analyse(plan,folder,budget=4096):
    validate(plan)
    shapes,info=parts_at_zero(plan,folder)
    if "phases" in plan:
        return phases.analyse(plan,shapes,info,budget,move,inspect_pair,EPS,sd)
    pairs=[]
    for rule in plan["pairs"]:
        try:
            pair=inspect_pair(shapes,rule,plan["motion"],budget)
        except Exception as exc:
            pair=dict(**rule,status="unverified",error=str(exc),samples=[])
        pairs.append(pair)
    status=next(s for s in ("violation","unverified","clear_samples") if any(p["status"]==s for p in pairs))
    return dict(version=VERSION,python=sys.version.split()[0],cadquery=sd.cq.__version__,ocp=sd.OCP.__version__,
                status=status,plan=plan,inputs=info,contact_band_mm=EPS,budget_per_pair=budget,
                continuous_proof=False,pairs=pairs)


def save(result,out):
    payload=json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2)
    template=(HERE/("motion_phases.html" if "phases" in result else "motion.html")).read_text(encoding="utf-8")
    page=template.replace("__DATA__",json.dumps(result,ensure_ascii=False,allow_nan=False).replace("<",r"\u003c"))
    out=Path(out)
    out.mkdir(parents=True,exist_ok=False)
    (out/"report.json").write_text(payload+"\n",encoding="utf-8")
    (out/"report.html").write_text(page,encoding="utf-8")


def main():
    parser=argparse.ArgumentParser(description="Контур · Механизмы")
    parser.add_argument("plan",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--budget",type=int,default=4096)
    args=parser.parse_args()
    version=VERSION
    try:
        plan=read_plan(args.plan)
        if "phases" in plan:
            version=phases.VERSION
        result=analyse(plan,args.plan.parent,args.budget)
        save(result,args.out)
        code = CODES[result["status"]]
        summary = dict(status=result["status"],report=str(args.out/"report.json"),
                       continuous_proof=result["continuous_proof"])
    except Exception as exc:
        code, summary = 3, dict(status="error",reason=str(exc))
    summary.update(scope="sampled_motion",code=code,version=version,
                   decision=("pass","finding","unverified","error")[code])
    print(json.dumps(summary,ensure_ascii=False))
    return code


if __name__=="__main__":
    sys.exit(main())
