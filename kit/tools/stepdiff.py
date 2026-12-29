"""Kontur STEP comparison. Geometry in original world coordinates, mm only."""
import argparse
from collections import Counter
import hashlib
import io
import json
import math
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engineering import require, Unverified

import cadquery as cq
import OCP
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Common
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader
from OCP.TColStd import TColStd_SequenceOfAsciiString as Strings
from OCP.TopTools import TopTools_ListOfShape

VERSION = "0.2.0"
TOL = 0.001  # Strict upper bound on the SUM of the two differences, mm³.
EPS = 1e-6   # mm, candidate location matching only


def bounds(shape):
    b = shape.BoundingBox()
    return [b.xmin, b.ymin, b.zmin, b.xmax, b.ymax, b.zmax]


def describe(solid):
    v = solid.Volume()
    require(solid.isValid() and math.isfinite(v) and v > 0 and
            all(BRep_Tool.IsClosed_s(s.wrapped) for s in solid.Shells()),
            "Тело невалидно, не замкнуто или имеет некорректный объём")
    return dict(volume_mm3=v, bounds_mm=bounds(solid), centroid_mm=list(solid.Center().toTuple()))


def validate_document(raw):
    """One Part 21 document in mm. Ignore tokens in strings and valid comments."""
    def mask(m):
        return b" " if m[0].startswith(b"/*") else b"''"
    text = re.sub(rb"/\*.*?\*/|'(?:''|[^'])*'", mask, raw, flags=re.S)
    require(b"/*" not in text and b"*/" not in text and b"\0" not in text,
            "Незавершённый комментарий или нулевой байт STEP")
    text = re.sub(rb"\s+", b"", text.upper())
    require(text.startswith(b"ISO-10303-21;HEADER;") and text.count(b"ISO-10303-21;")==2 and
            text.endswith(b"ENDSEC;END-ISO-10303-21;") and text.count(b"END-ISO-10303-21;") == 1,
            "[STEP_DOCUMENT] Неполный или повреждённый STEP Part 21")
    length = [s for s in text.split(b";") if b"LENGTH_UNIT(" in s]
    require(length and all(b"SI_UNIT(.MILLI.,.METRE.)" in s and b"CONVERSION_BASED_UNIT" not in s
                           for s in length), "[STEP_UNIT] Требуются явные единицы длины STEP в мм")
    unit_ids = {s.partition(b"=")[0] for s in length}
    contexts = re.findall(rb"GLOBAL_UNIT_ASSIGNED_CONTEXT\(\(([^)]*)\)\)", text)
    require(contexts and all(len(set(ids.split(b",")) & unit_ids) == 1 for ids in contexts),
            "[STEP_UNIT] В контексте STEP отсутствует однозначная ссылка на мм")


def read_shape(file):
    path = Path(file)
    raw = path.read_bytes()
    validate_document(raw)
    reader = STEPControl_Reader()
    require(reader.ReadStream("part.step", io.BytesIO(raw)) == IFSelect_RetDone,
            "Ошибка чтения STEP")
    model = reader.Model()
    require(not model.GlobalCheck().NbFails(), "Ошибка структуры STEP")
    warnings = Counter()
    for i in range(1, model.NbEntities()+1):
        if model.IsErrorEntity(i):
            kind = model.Value(i).DynamicType().Name()
            # Some KOMPAS exports have invalid fill style metadata, unrelated to B-rep.
            require(kind.startswith("StepVisual_"), "Повреждённая сущность STEP " + kind)
            warnings[kind] += 1
    units = Strings()
    reader.FileUnits(units, Strings(), Strings())
    require({units.Value(j+1).ToCString().lower() for j in range(units.Length())} == {"millimetre"},
            "Единицы модели не подтверждены как мм")
    reader.SetSystemLengthUnit(1.0)
    require(reader.NbRootsForTransfer() == 1 and reader.TransferRoots() == 1 and
            reader.NbShapes() == 1, "Ожидается один корень STEP")
    loaded = cq.Shape.cast(reader.OneShape())
    while loaded.ShapeType() == "Compound" and len(list(loaded)) == 1:
        loaded = next(iter(loaded))
    return loaded, dict(name=path.name, sha256=hashlib.sha256(raw).hexdigest(),
                        bytes=len(raw), style_issues=dict(warnings))


def read_step(file):
    loaded, info = read_shape(file)
    require(loaded.ShapeType() == "Solid", "Ожидается одна твердотельная деталь без дополнительных объектов")
    info.update(describe(loaded))
    return loaded, info


def boolean(left, right, operation):
    algo = operation()
    args, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
    args.Append(left.wrapped)
    tools.Append(right.wrapped)
    algo.SetArguments(args)
    algo.SetTools(tools)
    algo.SetNonDestructive(True)
    algo.Build()
    require(algo.IsDone() and not algo.Shape().IsNull(), "Сбой булевой операции")
    shape = cq.Shape.cast(algo.Shape())
    require(shape.isValid(), "Невалидный результат булевой операции")
    solids = shape.Solids()
    parts = [describe(s) for s in solids]
    return solids, dict(volume_mm3=math.fsum(p["volume_mm3"] for p in parts), regions=parts)


def differences(a, b):
    removed, minus = boolean(a, b, BRepAlgoAPI_Cut)
    added, plus = boolean(b, a, BRepAlgoAPI_Cut)
    _, shared = boolean(a, b, BRepAlgoAPI_Common)
    common = shared["volume_mm3"]
    v_add, v_sub = plus["volume_mm3"], minus["volume_mm3"]
    residual = max(abs(a.Volume()-common-v_sub), abs(b.Volume()-common-v_add),
                   abs(b.Volume()-a.Volume()-v_add+v_sub))
    require(residual <= TOL, "Не сходится баланс объёмов")
    stats = dict(added=plus, removed=minus, common_mm3=common, balance_error_mm3=residual,
                 symmetric_mm3=v_add+v_sub, equal_within_tolerance=v_add+v_sub < TOL,
                 equality_rule=dict(metric="symmetric_mm3", operator="<", limit=TOL))
    return stats, {"added": added, "removed": removed}


def z_holes(solid):
    """Conservative hints for complete cylindrical through walls normal to XY."""
    box = bounds(solid)
    for face in solid.Faces():
        if face.geomType() != "CYLINDER":
            continue
        surface = BRepAdaptor_Surface(face.wrapped)
        cyl = surface.Cylinder()
        if abs(cyl.Axis().Direction().Z()) < 1-1e-10:
            continue
        x, y = cyl.Location().X(), cyl.Location().Y()
        r = cyl.Radius()
        normal, point = face.normalAt(surface.FirstUParameter(), surface.FirstVParameter())
        if normal.x*(point.x-x) + normal.y*(point.y-y) >= 0:
            continue
        bb = bounds(face)
        if max(abs(bb[i]-box[i]) for i in (2, 5)) > EPS:
            continue
        if abs(face.Area()-2*math.pi*r*(box[5]-box[2])) > 1e-5:
            continue
        yield tuple(round(v, 6) for v in (x, y, 2*r))


def hole_hint(a, b):
    before, after = Counter(z_holes(a)), Counter(z_holes(b))
    left, right = list((before-after).elements()), list((after-before).elements())
    if len(left) == len(right) == 1 and left[0][2] == right[0][2]:
        x, y, d = left[0]
        u, v, _ = right[0]
        return dict(diameter_mm=d, from_xy_mm=[x, y], to_xy_mm=[u, v],
                    delta_xy_mm=[u-x, v-y])


def compare(a, b):
    """Return numerical evidence plus solids for rendering. Never align the primary result."""
    first, second = describe(a), describe(b)
    result, changes = differences(a, b)
    result.update(status="same" if result["equal_within_tolerance"] else "different",
                  translation_check=None, hole_shift_candidate=None)
    if result["status"] == "different":
        aa, bb = first["bounds_mm"], second["bounds_mm"]
        delta = [y-x for x, y in zip(aa, bb)]
        if (max(map(abs, delta[:3])) > EPS and
                all(abs(d-e) <= EPS for d, e in zip(delta[:3], delta[3:]))):
            # A pure translation must map the two bounding boxes. Test that sole
            # candidate separately and retain the original coordinate differences.
            residual, _ = differences(a.translate(tuple(delta[:3])), b)
            result["translation_check"] = dict(vector_mm=delta[:3],
                added_mm3=residual["added"]["volume_mm3"],
                removed_mm3=residual["removed"]["volume_mm3"],
                confirmed=residual["equal_within_tolerance"])
            if residual["equal_within_tolerance"]:
                result["status"] = "translated"
        if max(map(abs, delta)) <= EPS:
            result["hole_shift_candidate"] = hole_hint(a, b)
    return result, changes


def coords(point):
    return [round(v, 6) for v in point.toTuple()]


def visual(solid, z):
    # Tessellation and outline sampling are for display only.
    section = cq.Workplane("XY").add(solid).section(z).val()
    loops = [[coords(p)[:2] for p in wire.sample(0.002)[0]] for wire in section.Wires()]
    vertices, triangles = solid.tessellate(0.01, 0.12)
    return dict(loops=loops, vertices=[coords(p) for p in vertices], triangles=triangles)


def make_report(result, bodies, changes, z):
    solids = changes["added"] + changes["removed"]
    if z is None:
        focus = max(solids, key=lambda s: s.Volume()) if solids else bodies[0]
        z = focus.Center().z
    require(math.isfinite(z), "Некорректное значение Z")
    groups = {"a": [bodies[0]], "b": [bodies[1]], **changes}
    scene = {key: [visual(s, z) for s in shapes] for key, shapes in groups.items()}
    require(any(m["loops"] for meshes in scene.values() for m in meshes),
            "Сечение не пересекает модели, выберите другой Z")
    result["section_z_mm"] = z
    template = Path(__file__).with_name("stepdiff.html").read_text(encoding="utf-8")
    payload = json.dumps([result, scene], ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return template.replace("/*DATA*/", payload.replace("<", r"\u003c"))


def run(a, b, out, z=None, *, json_only=False):
    if json_only and z is not None:
        raise ValueError("--section-z requires HTML")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    result = dict(version=VERSION, cadquery=cq.__version__, ocp=OCP.__version__,
                  tolerance_mm3=TOL, required_units="mm")
    stage = "A"
    try:
        first, result["a"] = read_step(a)
        stage = "B"
        second, result["b"] = read_step(b)
        stage = "comparison"
        result["units"] = "mm"
        diff, changes = compare(first, second)
        result.update(diff)
    except Exception as exc:
        result.update(status="unverified", stage=stage, reason=str(exc) or type(exc).__name__)
    if json_only:
        result["json_only"] = True
    elif result["status"] != "unverified":
        try:
            html = make_report(result, (first, second), changes, z)
            (out/"report.html").write_text(html, encoding="utf-8")
        except Exception as exc:
            result["display_error"] = str(exc) or type(exc).__name__
    (out/"result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False,
                                               allow_nan=False)+"\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description="Сравнить две однокорпусные детали STEP в мм")
    parser.add_argument("a", type=Path)
    parser.add_argument("b", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="Новая папка отчёта")
    parser.add_argument("--section-z", type=float, help="Высота сечения XY, мм")
    parser.add_argument("--json-only", action="store_true", help="Только result.json без сечения и HTML")
    args = parser.parse_args()
    try:
        result = run(args.a, args.b, args.out, args.section_z, json_only=args.json_only)
        code = 3 if "display_error" in result else {"same":0,"translated":1,"different":1,"unverified":2}[result["status"]]
    except Exception as exc:
        code, result = 3, dict(status="error", reason=str(exc))
    summary = {k:result[k] for k in ("status","reason","display_error","symmetric_mm3","equality_rule") if k in result}
    summary.update(scope="shape_comparison",code=code,version=VERSION,
                   decision=("pass","finding","unverified","error")[code])
    print(json.dumps(summary,ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
