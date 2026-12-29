"""Offline checks of selected layer sections and keep-out windows, in mm."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engineering import rigid_rows, number, read_json, unique
from path_reader import Reader, ORCA
import print_job

VERSION = "1.1.0"
SCOPE = "selected_print_paths"
EPS = 1e-8


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def dot(a, b):
    return sum(x*y for x,y in zip(a,b))


def sub(a, b):
    return [x-y for x,y in zip(a,b)]


def plus(a, b):
    return [x+y for x,y in zip(a,b)]


def unit(a):
    n = math.hypot(*a)
    require(n > EPS, "Нулевая длина щупа")
    return [x/n for x in a]


def perpendicular(v):
    return [-v[1], v[0]]


class Frame:
    def __init__(self, matrix):
        self.rot = rigid_rows(matrix, source='toolpath')
        self.offset = [row[3] for row in matrix[:3]]

    def bed(self, p):
        require(isinstance(p,list) and len(p)==3 and all(map(number,p)), "Точка XYZ в мм")
        return plus([dot(p,v) for v in self.rot],self.offset)

    def part(self, p):
        return [dot(sub(p,self.offset),v) for v in zip(*self.rot)]


def band(interval, start, slope, lo, hi):
    if abs(slope)<1e-14:
        return interval if lo-EPS<=start<=hi+EPS else None
    a,b = sorted(((lo-start)/slope,(hi-start)/slope))
    return max(a,interval[0]),min(b,interval[1])


def section(a, b, stroke):
    """Intersection of a probe with the capsule of a stroke. Return distances from a."""
    u,v = stroke["start"],stroke["end"]
    radius = stroke["width_mm"]/2
    length = math.dist(a,b)
    axis, side = unit(sub(b,a)),unit(sub(v,u))
    normal = perpendicular(side)
    # Rectangle between the end caps, clipped to the finite probe.
    box = band((0,length),dot(sub(a,u),side),dot(axis,side),0,math.dist(u,v))
    if box:
        box = band(box,dot(sub(a,u),normal),dot(axis,normal),-radius,radius)
    intervals = [box] if box and box[0]<=box[1]+EPS else []
    for center in (u,v):
        delta = sub(center,a)
        along, across = dot(delta,axis),dot(delta,perpendicular(axis))
        if abs(across)<=radius+EPS:
            reach = math.sqrt(max(0,radius**2-across**2))
            left,right = max(0,along-reach),min(length,along+reach)
            if left<=right+EPS:
                intervals.append((left,right))
    if intervals:
        return max(0,min(i[0] for i in intervals)), min(length,max(i[1] for i in intervals))


def window(points, stroke):
    o,a,b = points
    d = plus(a,sub(b,o))
    axes = [sub(p,o) for p in (a,b)]
    if all(-EPS <= dot(sub(stroke["start"],o),v) <= dot(v,v)+EPS for v in axes):
        return True
    return any(section(p,q,stroke) for p,q in ((o,a),(a,d),(d,b),(b,o)))


def penetration(points, stroke):
    """Shortest translation that removes overlap of a stroke capsule and a rectangle."""
    o, a, b = points
    corners = [o, a, b, plus(a, sub(b,o))]
    ends = [stroke["start"], stroke["end"]]
    radius = stroke["width_mm"]/2
    # Faces of the Minkowski difference, plus directions of rounded corners.
    axes = [sub(a,o), sub(b,o), perpendicular(sub(*ends))]
    axes.extend(sub(c,p) for c in corners for p in ends)
    depths = []
    for axis in axes:
        if math.hypot(*axis) <= EPS:
            continue
        axis = unit(axis)
        rect = [dot(axis,c) for c in corners]
        line = [dot(axis,p) for p in ends]
        depths.append(radius + min(max(rect)-min(line), max(line)-min(rect)))
    return max(0, min(depths))


def spans(intervals, length):
    covered, gaps = [], []
    for a,b in sorted(intervals):
        if covered and a <= covered[-1][1]+EPS:
            covered[-1][1] = max(b,covered[-1][1])
        else:
            covered.append([a,b])
    end = 0
    for a,b in covered:
        if a>end+EPS:
            gaps.append([end,a])
        end = b
    if end<length-EPS:
        gaps.append([end,length])
    return covered,gaps


def probe(check, frame):
    require(set(check)-{"min_width_mm"}=={"id","family","layers","kind","points"} and
            check["kind"] in ("cover","empty") and
            check["family"] in ("wall","model","support","bridge","fill","any","aux"),
            "Проверьте вид щупа и назначение дорожек")
    points = [frame.bed(x) for x in check["points"]]
    require(len(points)==(2 if check["kind"]=="cover" else 3) and
            all(abs(p[2]-points[0][2])<EPS for p in points), "Щуп должен быть параллелен столу")
    xy = [p[:2] for p in points]
    axes = [unit(sub(p,xy[0])) for p in xy[1:]]
    if len(axes)==2:
        require(abs(dot(*axes))<EPS and "min_width_mm" not in check, "Нужно прямоугольное окно")
    minimum = check.get("min_width_mm",0)
    require(number(minimum) and minimum>=0, "Проверьте минимальную ширину")
    layers = check["layers"]
    require(isinstance(layers,list) and layers and all(isinstance(p,list) and len(p)==2 and
            type(p[0]) is int and p[0]>0 and number(p[1]) and p[1]>0 for p in layers)
            and len({p[0] for p in layers})==len(layers), "Укажите уникальные пары номер слоя, Z")
    return xy


def inspect(check, xy, layer, z, strokes, issues):
    # Bound arc approximation from both sides. A threshold inside the band is inconclusive.
    if not any(s.get("arc_error_mm") for s in strokes):
        return evaluate(check,xy,layer,z,strokes,issues,0)
    small=evaluate(check,xy,layer,z,strokes,issues,-1)
    large=evaluate(check,xy,layer,z,strokes,issues,1)
    small["arc_band_mm"]=max(s.get("arc_error_mm",0) for s in strokes)
    if small["status"]!=large["status"]:
        small["status"]="unverified"
        small["missing"].append("Граница проверки в пределах погрешности дуги")
        small.pop("finding",None)
        small["complete"]=False
    return small


def evaluate(check, xy, layer, z, strokes, issues, side):
    kind, family = check["kind"],check["family"]
    row = dict(id=check["id"], kind=kind, family=family, layer=layer, z_mm=z, bed_xy=xy,
               hits=[], narrow=[], missing=[], status="unverified")
    if issues:
        row["missing"].extend(issues)
    intervals = []
    if kind=="empty":
        row["overlaps"] = []
    for s in strokes:
        if s["family"]=="unknown" and family!="any":
            row["missing"].append(f"Строка {s['line']} — неизвестная роль")
            continue
        if not (family=="any" or family==s["family"] or
                (family=="model" and s["family"] in ("fill","wall","bridge"))):
            continue
        if s["width_mm"] is None or s["height_mm"] is None:
            row["missing"].append(f"Строка {s['line']} — нет ширины или высоты")
            continue
        nominal=s["width_mm"]
        if side and "arc_error_mm" in s:
            width=nominal+side*2*s["arc_error_mm"]
            if width<=0:
                row["missing"].append("Ширина меньше погрешности дуги")
                continue
            s=dict(s,width_mm=width)
        if kind=="empty":
            if window(xy,s):
                row["hits"].append(s["line"])
                row["overlaps"].append(dict(line=s["line"], role=s["role"],
                                             depth_mm=penetration(xy,s)))
        else:
            span = section(*xy,s)
            if span is not None:
                if nominal+EPS < check.get("min_width_mm",0):
                    row["narrow"].append(s["line"])
                else:
                    intervals.append(span)
                    row["hits"].append(s["line"])
    if kind=="cover":
        covered,gaps = spans(intervals,math.dist(*xy))
        row.update(covered_mm=covered,gaps_mm=gaps,missing_length_mm=sum(b-a for a,b in gaps))
        if not row["missing"]:
            row["status"] = "violation" if gaps else "clear_samples"
    elif row["hits"] or not row["missing"]:
        row["status"] = "violation" if row["hits"] else "clear_samples"
        if row["hits"]:
            row["finding"] = "Дорожка касается окна или заходит в него. Сплошное перекрытие не проверялось."
    return row


def analyse(plan, folder):
    require(set(plan)-{"sha256","z_profile","plate","product_link"}=={"name","gcode","part_to_bed","checks"} and
            all(isinstance(plan[k],str) and plan[k].strip() for k in ("name","gcode"))
            and isinstance(plan["checks"],list) and plan["checks"], "Нужна полная карта траекторий")
    frame = Frame(plan["part_to_bed"])
    path = Path(folder)/plan["gcode"]
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    require("sha256" not in plan or digest==plan["sha256"], "Другая редакция G-кода")
    require("z_profile" not in plan or (plan["z_profile"]==ORCA and "sha256" in plan),
            "Для фрагмента нужен известный профиль Z и SHA-256")
    require("plate" not in plan or type(plan["plate"]) is int and plan["plate"]>0,"Нужен положительный номер стола")
    body,selected=print_job.select(raw,plan.get("plate"))
    require(selected is None or "sha256" in plan,"Для 3MF закрепите SHA-256 всего файла")
    parsed = Reader(plan.get("z_profile")).parse(body.decode("utf-8-sig").splitlines())
    parsed["selected"]=selected
    layers = {l["layer"]:l for l in parsed["layers"]}
    by_layer = {n:[] for n in layers}
    error = 0
    for stroke in parsed["segments"]:
        by_layer[stroke["layer"]].append(stroke)
        for key in ("start","end"):
            p = stroke[key]+[stroke["z_mm"]]
            local = frame.part(p)
            error = max(error,math.dist(p,frame.bed(local)))
            stroke[key+"_part"] = local
    require(error<=1e-6, "Не сходится обратное преобразование")
    checks, names = [],set()
    for c in plan["checks"]:
        require(isinstance(c["id"],str) and c["id"].strip() and c["id"] not in names,"Нужен уникальный ID")
        names.add(c["id"])
        xy = probe(c,frame)
        for n,z in c["layers"]:
            known = n in layers and (layers[n]["z_mm"]==z if "rounding" in layers[n]
                                     else abs(layers[n]["z_mm"]-z)<=1e-6)
            issues = [] if known else ["Нет слоя с указанными номером и высотой Z"]
            # A missing required wall on a closed intermediate layer is a finding.
            # Absence of strokes never proves an empty window on that layer.
            if parsed["issues"]:
                missing_cover=(known and c["kind"]=="cover" and not by_layer[n]
                    and any(l["count"] for l in parsed["layers"][n:])
                    and all(i.get("kind")=="no_deposition" for i in parsed["issues"]))
                if not missing_cover:
                    issues.append("Разбор программы неполный")
            if known and not layers[n]["height_mm"]:
                issues.append("Нет высоты слоя")
            row = inspect(c,xy,n,z,by_layer[n] if known else [],issues)
            if parsed["source"]["offset_unresolved"]:
                row["status"]="unverified"
                row.pop("finding",None)
            row["complete"] = not row["missing"]
            checks.append(row)
    status = next(s for s in ("violation","unverified","clear_samples") if any(c["status"]==s for c in checks))
    return dict(version=VERSION, scope=SCOPE, python=sys.version.split()[0], status=status, plan=plan,
                gcode_sha256=digest, frame_error_mm=error, physical_verified=False,
                checks=checks, checks_total=len(checks), checks_complete=sum(c["complete"] for c in checks),
                violations=sum(c["status"]=="violation" for c in checks), **parsed)


def save(result, out):
    strokes = result["segments"]
    summary = {k:v for k,v in result.items() if k!="segments"}
    selected = {c["layer"] for c in summary["checks"]}
    display = dict(summary,segments=[s for s in strokes if s["layer"] in selected])
    page = (HERE/"toolpath.html").read_text("utf-8").replace("__DATA__",
            json.dumps(display,ensure_ascii=False,allow_nan=False).replace("<",r"\u003c"))
    payload = json.dumps(summary,ensure_ascii=False,allow_nan=False,indent=2)
    out.mkdir(parents=True,exist_ok=False)
    (out/"report.json").write_text(payload+"\n",encoding="utf-8")
    (out/"report.html").write_text(page,encoding="utf-8")
    with (out/"segments.csv").open("w",encoding="utf-8",newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow("line layer z_mm height_mm width_mm role family x1 y1 x2 y2 part_x1 part_y1 part_z1 part_x2 part_y2 part_z2 delta_e restored_e feed_e".split())
        for s in strokes:
            role = s["role"]
            if role.startswith(("=","+","-","@")):
                role = "'"+role
            writer.writerow([s["line"],s["layer"],s["z_mm"],s["height_mm"],s["width_mm"],role,s["family"],
                             *s["start"],*s["end"],*s["start_part"],*s["end_part"],
                             s["delta_e"],s["restored_e"],s["feed_e"]])


def main():
    parser = argparse.ArgumentParser(description="Контур · проверка траекторий печати")
    parser.add_argument("plan",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    try:
        plan = read_json(args.plan.read_bytes())
        report = analyse(plan,args.plan.parent)
        save(report,args.out)
        code = ("clear_samples","violation","unverified").index(report["status"])
        summary = dict(status=report["status"],report=str(args.out/"report.json"),counts=report["counts"])
        for field in ("parse_complete","rounded_layers","checks_total","checks_complete","violations"):
            summary[field] = report[field]
    except Exception as exc:
        code,summary = 3,dict(status="error",reason=str(exc))
    summary.update(scope=SCOPE,physical_verified=False,version=VERSION,code=code,
                   decision=("pass","finding","unverified","error")[code])
    print(json.dumps(summary,ensure_ascii=False))
    return code


if __name__=="__main__":
    sys.exit(main())
