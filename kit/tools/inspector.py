"""Inspect a STEP part against an explicit project card. No CAD session."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "kompas")]
import stepdiff as sd
import geometry94 as geo
import inspector_bases as bases

VERSION = "0.3.0"
CODES = {"pass": 0, "fail": 1, "unverified": 2}
SIDES = ("min", "max", "through")
TOLS = {"dimensions", "volume", "bore_xy", "bore_diameter", "bore_depth", "section"}


def number(n):
    return type(n) in (float, int) and math.isfinite(n)


def string(s):
    return isinstance(s, str) and bool(s.strip())


def vector(v, length):
    return isinstance(v, list) and len(v) == length and all(map(number, v))


def check_spec(s):
    check = sd.require
    check(isinstance(s, dict) and string(s.get("name")) and s.get("units") == "mm",
          "Нужны имя карты и единицы mm")
    check(set(s) <= {"name", "units", "solids", "dimensions", "volume", "holes",
                     "sections", "material", "tolerances", "bases", "base_id"}, "Неизвестный параметр карты")
    check("base_id" not in s or "bases" in s, "Для base_id нужен список bases")
    if "bases" in s:
        bases.selection(s)
    check(type(s.get("solids")) is int and s["solids"] == 1, "Карта рассчитана на одно тело")
    check(vector(s.get("dimensions"), 3) and min(s["dimensions"]) > 0, "Нужны три габарита")
    check(number(s.get("volume")) and s["volume"] > 0, "Нужен положительный объём")
    tol = s.get("tolerances", {})
    check(isinstance(tol, dict) and set(tol) <= TOLS and
          all(v is None or number(v) and v >= 0 for v in tol.values()), "Некорректные допуски")
    check(s.get("material") is None or string(s["material"]), "Некорректный материал")
    check(isinstance(s.get("holes"), list), "Нужен список отверстий")
    for h in s["holes"]:
        check(isinstance(h, list) and len(h) == 5 and vector(h[:3], 3) and h[2] > 0 and
              h[3] in SIDES and number(h[4]) and h[4] > 0, "Некорректное отверстие")
    check(isinstance(s.get("sections"), list) and s["sections"], "Нужно хотя бы одно сечение")
    for item in s["sections"]:
        check(isinstance(item, dict) and set(item) == {"z", "rectangles", "circles"} and
              number(item["z"]) and isinstance(item["rectangles"], list) and
              isinstance(item["circles"], list) and (item["rectangles"] or item["circles"]) and
              all(vector(r, 4) and r[2] > r[0] and r[3] > r[1] for r in item["rectangles"]) and
              all(vector(c, 3) and c[2] > 0 for c in item["circles"]), "Некорректное сечение")


def measured_holes(solid, box, stepped=False):
    # Confirm the complete stock and all cuts. Neither bounding box padding nor
    # a depth tolerance establishes whether the wall actually opens on a face.
    levels = [v.Z for v in solid.Vertices()]
    lo, hi = min(levels), max(levels)
    holes = []
    for face in solid.Faces():
        if face.geomType() == "PLANE":
            continue
        sd.require(face.geomType() == "CYLINDER", "Сложная поверхность")
        surf = geo.BRepAdaptor_Surface(face.wrapped)
        cyl = surf.Cylinder()
        axis = cyl.Axis().Direction()
        sd.require(math.hypot(axis.X(), axis.Y()) < 1e-10, "Наклонная ось")
        p = cyl.Location()
        n, q = face.normalAt(surf.FirstUParameter(), surf.FirstVParameter())
        sd.require(n.x*(q.x-p.X()) + n.y*(q.y-p.Y()) < 0, "Наружный цилиндр")
        zs = [v.Z for v in face.Vertices()]
        z0, z1 = min(zs), max(zs)
        bottom, top = abs(z0-lo) < 1e-9, abs(z1-hi) < 1e-9
        sd.require(stepped or bottom or top, "Внутренняя полость")
        side = "through" if bottom and top else ("min" if bottom else "max")
        diameter = 2*cyl.Radius()
        sd.require(abs(face.Area()-math.pi*diameter*(z1-z0)) < .001, "Неполная стенка")
        holes.append([p.X(), p.Y(), diameter, z0, z1] if stepped else
                     [p.X(), p.Y(), diameter, side, z1-z0])
    if stepped:
        holes = bases.recover(holes,lo,hi)
    a, b, _, c, d, _ = box
    ref = sd.cq.Solid.makeBox(c-a, d-b, hi-lo, (a, b, lo))
    for x, y, diameter, side, depth in holes:
        z = hi-depth if side == "max" else lo
        ref = ref.cut(sd.cq.Solid.makeCylinder(diameter/2, depth, (x, y, z)))
    stats, _ = sd.differences(solid, ref)
    sd.require(stats["equal_within_tolerance"], "Остаток после восстановления пластины")
    return sorted(holes)


def pair_indices(plan, actual):
    """Match only mutual unique nearest positions. Never rely on STEP face order."""
    def nearest(p, rows):
        d = sorted((math.dist(p[:2], q[:2]), i) for i, q in enumerate(rows))
        if len(d) > 1 and d[1][0] - d[0][0] <= sd.EPS:
            return None
        return d[0][1]
    result = [nearest(p, actual) for p in plan]
    if any(j is None or nearest(actual[j], plan) != i for i, j in enumerate(result)):
        return None
    return result


class Inspection:
    def __init__(self, spec):
        check_spec(spec)
        self.spec = spec
        self.rows = []
        self.data = dict(version=VERSION, python=sys.version.split()[0], cadquery=sd.cq.__version__,
                         ocp=sd.OCP.__version__, spec=spec, checks=self.rows, sections=[])

    def row(self, location, feature, expected, actual=None, *, key=None, unit="", reason="", upper_bound=False):
        tol = self.spec.get("tolerances", {}).get(key)
        delta = None
        status = "unverified"
        if not reason and upper_bound:
            status = "pass" if actual < expected else "fail"
        elif not reason and key:
            unit = "мм³" if key == "volume" else "мм"
            a = actual if isinstance(actual, list) else [actual]
            b = expected if isinstance(expected, list) else [expected]
            delta = [x-y for x, y in zip(a, b)]
            worst = max(map(abs, delta))
            if len(delta) == 1:
                delta = delta[0]
            if tol is None:
                reason = "В карте отсутствует допуск " + key
            else:
                status = "pass" if worst <= tol or math.isclose(worst, tol, rel_tol=1e-12) else "fail"
        elif not reason:
            status = "pass" if actual == expected else "fail"
        self.rows.append(dict(location=location, feature=feature, expected=expected, actual=actual,
                              unit=unit, tolerance=tol, delta=delta, status=status, reason=reason))

    def material(self, declaration, error):
        target = self.spec.get("material")
        grade = None
        if not target:
            error = "Не задан материал в карте проекта"
        elif not error:
            if not isinstance(declaration, dict) or not string(declaration.get("source")) or \
                    not string(declaration.get("material")):
                error = "Нет декларации с маркой и источником"
            elif declaration.get("sha256") != self.data["model"].get("sha256") or not declaration.get("sha256"):
                error = "Декларация не привязана к этому STEP по SHA-256"
            else:
                self.data["source"] = declaration["source"]
                grade = declaration["material"]
        self.row("Документы", "Материал по декларации", target, grade, reason=error)

    def compare_group(self, where, label, expected, actual, holes=False):
        self.row(where, label + " · количество", len(expected), len(actual), unit="шт.")
        if len(expected) != len(actual):
            self.row(where, label, expected, actual, reason="Разное количество, соответствие не установлено")
            return
        if holes and "bases" in self.spec:
            try:
                indices = bases.match(expected, actual, pair_indices)
            except ValueError as exc:
                self.row(where,label,expected,actual,reason=str(exc))
                return
        else:
            indices = pair_indices(expected, actual)
        if indices is None:
            self.row(where, label, expected, actual, reason="Неоднозначное соответствие по XY")
            return
        for i, j in enumerate(indices):
            p, a = expected[i], actual[j]
            name = f"{label} {i+1}"
            if holes:
                self.row(name, "Центр X, Y", p[:2], a[:2], key="bore_xy")
                self.row(name, "Диаметр", p[2], a[2], key="bore_diameter")
                self.row(name, "Сторона", p[3], a[3])
                self.row(name, "Глубина", p[4], a[4], key="bore_depth")
            else:
                axes = " · X, Y, Ø" if len(p) == 3 else " · X₀, Y₀, X₁, Y₁"
                self.row(where, name + axes, p, a, key="section")

    def geometry(self, solid, issue):
        spec = self.spec
        info = self.data["model"]
        box = info.get("bounds_mm")
        for i, axis in enumerate("XYZ"):
            self.row("Габариты", axis, spec["dimensions"][i], box[i+3]-box[i] if box else None,
                     key="dimensions", reason=issue, unit="мм")
        self.row("Деталь", "Объём", spec["volume"], info.get("volume_mm3"), key="volume",
                 reason=issue, unit="мм³")
        if not issue:
            try:
                holes = measured_holes(solid, box, stepped="bases" in spec)
            except Exception as exc:
                reason = f"Не подтверждена пластина с отверстиями вдоль оси Z ({exc})"
                self.row("Деталь", "Отверстия", spec["holes"], reason=reason)
            else:
                info["holes"] = holes
                self.compare_group("Деталь", "Отверстие", spec["holes"], holes, holes=True)
        else:
            self.row("Деталь", "Отверстия", spec["holes"], reason=issue)
        for ref in spec["sections"]:
            z = ref["z"]
            where = f"Сечение Z = {z} мм"
            reason = issue
            if not reason:
                try:
                    sd.require(box[2]+sd.EPS < z < box[5]-sd.EPS, "Плоскость вне тела или на границе")
                    sd.require(all(abs(v.Z-z) > sd.EPS for v in solid.Vertices()),
                               "Плоскость проходит через вершину")
                    section = geo.section(solid, z)
                except Exception as exc:
                    reason = f"Не удалось подтвердить сечение ({exc})"
            if reason:
                self.row(where, "Контуры", ref, reason=reason)
                continue
            self.data["sections"].append(dict(expected=ref, actual=section))
            for key, label in (("rectangles", "Прямоугольник"), ("circles", "Окружность")):
                self.compare_group(where, label, ref[key], section[key])

    def run(self, file, declaration=None, error=""):
        self.data["model"] = dict(name=Path(file).name)
        solid, count, issue = None, None, ""
        try:
            solid, info = sd.read_shape(file)
            self.data["model"] = info
            count = len(solid.Solids())
        except Exception as exc:
            issue = f"STEP не прочитан ({exc})"
        self.row("Деталь", "Число тел", self.spec["solids"], count, unit="шт.", reason=issue)
        if not issue:
            try:
                sd.require(solid.ShapeType() == "Solid", "Требуется одно тело без дополнительных объектов")
                info.update(sd.describe(solid))
            except Exception as exc:
                issue = f"Геометрия не подтверждена ({exc})"
        self.data["frame"] = "step"
        if "bases" in self.spec:
            base = self.data["base"] = bases.selection(self.spec)
            self.data["frame"] = "unresolved"
            if not issue:
                try:
                    local = bases.localize(solid,self.spec,base)
                    local_info = sd.describe(local)
                    self.data["step_geometry"] = {k:info[k] for k in local_info}
                    info.update(local_info)
                    self.data["frame"] = "local"
                    solid = local
                except Exception as exc:
                    issue = str(exc)
            self.row("База", "Обратная разность формы < предела", sd.TOL, base.get("roundtrip_mm3"),
                     reason=issue, unit="мм³", upper_bound=True)
        self.geometry(solid, issue)
        self.data["geometry_status"] = next(k for k in ("fail","unverified","pass")
                                            if any(r["status"]==k for r in self.rows))
        self.material(declaration, error)
        self.data["material_status"] = self.rows[-1]["status"]
        counts = Counter(r["status"] for r in self.rows)
        self.data["counts"] = {key: counts[key] for key in CODES}
        self.data["status"] = next(k for k in ("fail", "unverified", "pass") if counts[k])
        return self.data


def read_card(file):
    def unique(pairs):
        sd.require(len(dict(pairs)) == len(pairs), "Повтор ключа в JSON")
        return dict(pairs)
    raw = Path(file).read_bytes()
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique), hashlib.sha256(raw).hexdigest()


def inspect_file(file, spec, out, material=None):
    card, digest = read_card(spec)
    declaration, error = None, ""
    inspector = Inspection(card)
    inspector.data["spec_sha256"] = digest
    if material:
        try:
            declaration, inspector.data["declaration_sha256"] = read_card(material)
        except (OSError, ValueError) as exc:
            error = f"Не удалось прочитать декларацию ({exc})"
    result = inspector.run(file, declaration, error)
    payload = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
    template = (HERE / "inspector.html").read_text(encoding="utf-8")
    html = template.replace("__DATA__", payload.replace("<", r"\u003c"))
    dest = Path(out)
    dest.mkdir(parents=True, exist_ok=False)
    (dest/"report.json").write_text(payload+"\n", encoding="utf-8")
    (dest/"report.html").write_text(html, encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description="Контур · Инженерный инспектор")
    parser.add_argument("file", type=Path)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--material", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = inspect_file(**vars(args))
        code = CODES[result["status"]]
        summary = dict(status=result["status"],report=str(args.out/"report.json"),
                       counts=result["counts"],geometry_status=result["geometry_status"],
                       material_status=result["material_status"])
    except Exception as exc:
        code, summary = 3, dict(status="error",reason=str(exc))
    summary.update(scope="requirements",code=code,version=VERSION,
                   decision=("pass","finding","unverified","error")[code])
    print(json.dumps(summary,ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
