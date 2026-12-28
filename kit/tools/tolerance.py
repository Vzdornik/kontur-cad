"""Check a finite set of deviation combinations on STEP solids. No continuum claim."""
import argparse
import itertools
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import motion as m
import motion_phases as poses
from stepdiff import require

VERSION = "1.0.0"
EPS = poses.GAP_ROUNDOFF_MM


def named(s):
    return isinstance(s, str) and bool(s.strip())


def read_plan(path):
    def unique(items):
        require(len(dict(items)) == len(items), "Повтор ключа в задании")
        return dict(items)
    return json.loads(Path(path).read_text("utf-8-sig"), object_pairs_hook=unique)


def validate_parts(parts):
    require(isinstance(parts, dict) and len(parts) >= 2, "Нужны хотя бы два вхождения")
    for key, part in parts.items():
        require(named(key) and set(part) <= {"step", "origin", "sha256", "rotations"}
                and named(part["step"]) and m.vector(part["origin"])
                and isinstance(part.get("rotations", []), list), "Некорректное вхождение")
        for axis, angle in part.get("rotations", []):
            require(m.vector(axis) and 0 < math.hypot(*axis) < math.inf and m.number(angle),
                    "Ошибка исходного поворота")


def validate_factors(factors, parts):
    require(isinstance(factors, list) and factors, "Нужен список факторов")
    domains, variable_shapes = {}, set()
    for f in factors:
        key, unit, values = f["id"], f["unit"], f["values"]
        require(set(f) == {"id", "unit", "values", "source", "effects"} and named(key)
                and key not in domains and named(f["source"]) and unit in ("mm", "deg", "state"),
                "Проверьте ID, единицы и источник фактора")
        require(isinstance(values, list) and values and all(map(m.number, values))
                and 0 in values and len(set(values)) == len(values), f"{key}: нужны уникальные значения с нулём")
        domains[key] = [0] + [v for v in values if v != 0]
        effects = f["effects"]
        require(isinstance(effects, list) and effects, f"{key}: не задано действие")
        targets = set()
        for effect in effects:
            k = effect["part"]
            require(k in parts and k not in targets, f"{key}: неизвестное или повторное вхождение")
            targets.add(k)
            if unit == "state":
                require(set(effect) == {"part", "variants"} and k not in variable_shapes,
                        "Два независимых состояния одной детали")
                variable_shapes.add(k)
                variants = effect["variants"]
                require(isinstance(variants, list) and len(variants) == len(values)
                        and all(set(v) in ({"step"}, {"step", "sha256"}) and named(v["step"])
                                for v in variants), "Каждому состоянию нужен STEP")
            else:
                require(set(effect) == {"part", "gain", "axis", "pivot"} and m.number(effect["gain"])
                        and effect["gain"] != 0 and m.vector(effect["pivot"]) and m.vector(effect["axis"])
                        and 0 < math.hypot(*effect["axis"]) < math.inf
                        and all(m.number(q*effect["gain"]) for q in values), f"{key}: проверьте действие")
    return domains


def key_for(values, domains):
    require(isinstance(values, dict) and values.keys() == domains.keys()
            and all(m.number(values[k]) and values[k] in domain for k, domain in domains.items()),
            "Сочетание должно задавать все факторы в пределах сетки")
    return tuple(values[k] for k in domains)


def grid(plan, domains):
    size = math.prod(map(len, domains.values()))
    if "permitted" not in plan:
        return size, size, itertools.product(*domains.values()), None
    table = plan["permitted"]
    require(set(table) == {"reason", "rows"} and named(table["reason"]) and isinstance(table["rows"], list),
            "Нужны основание и таблица допустимых сочетаний")
    rows = [key_for(v, domains) for v in table["rows"]]
    nominal = (0,)*len(domains)
    require(nominal in rows and len(set(rows)) == len(rows), "Включите номинал и уберите повтор сочетания")
    rows.remove(nominal)
    rows.insert(0, nominal)
    return size, len(rows), iter(rows), set(rows)


def optional_mm(value, label):
    if value is None or value == "":
        return None
    require(m.number(value) and value >= 0, f"{label}: нужно неотрицательное число в мм")
    return value


def validate_pairs(plan, domains):
    remaining = set(map(frozenset, itertools.combinations(plan["parts"], 2)))
    rules = poses.rules_by_pair(plan["pairs"])
    for key, rule in rules.items():
        require(key in remaining and "exclude" not in rule and
                set(rule) <= {"ids", "min_mm", "allow_touch", "closure", "uncertainty"},
                "Неизвестная пара или поле правила")
        remaining.remove(key)
        require(m.number(rule["min_mm"]) and rule["min_mm"] >= 0 and type(rule["allow_touch"]) is bool
                and not (rule["min_mm"] and rule["allow_touch"]), "Проверьте минимум и касание")
        seen = set(domains)
        for label in ("closure", "uncertainty"):
            term = rule.get(label)
            if term is None:
                continue
            require(isinstance(term, dict) and set(term) <= {"id", "mm", "source"}, "Ошибка бюджета")
            if "id" in term:
                require(named(term["id"]) and term["id"] not in seen, "Повторный учёт одного допуска")
                seen.add(term["id"])
            optional_mm(term.get("mm"), label)
    require(not remaining, "Не хватает правила для пары")
    return rules


def observations(plan, domains, permitted, rules):
    result, seen = {}, set()
    items = plan.get("observations", [])
    require(isinstance(items, list), "Нужен список опытов")
    for o in items:
        require(set(o) <= {"id", "ids", "values", "gap_mm", "uncertainty_mm", "source"}
                and named(o["id"]) and o["id"] not in seen, "Проверьте ID опыта")
        seen.add(o["id"])
        k = key_for(o["values"], domains)
        pair = frozenset(o["ids"])
        require(isinstance(o["ids"], list) and len(o["ids"]) == 2 and pair in rules
                and (permitted is None or k in permitted), "Опыт вне таблицы или неверная пара")
        for label in ("gap_mm", "uncertainty_mm"):
            optional_mm(o.get(label), label)
        result.setdefault((k, pair), []).append(o)
    return result


def variants(factors, parts, shapes, folder):
    bank, audit = {}, []
    for f in factors:
        if f["unit"] != "state":
            continue
        for effect in f["effects"]:
            k = effect["part"]
            for q, model in zip(f["values"], effect["variants"]):
                part = {**parts[k], **model}
                if "sha256" not in model:
                    part.pop("sha256", None)
                bodies, meta = m.parts_at_zero({"parts": {k: part}}, folder)
                row = dict(factor=f["id"], part=k, value=q, sha256=meta[k]["sha256"])
                if q == 0:
                    diff, _ = m.sd.differences(shapes[k], bodies[k])
                    require(diff["equal_within_tolerance"], "Нулевая форма отличается от исходной для "+k)
                    row["zero_difference_mm3"] = diff["symmetric_mm3"]
                bank[k, q] = bodies[k]
                audit.append(row)
    return bank, audit


def place(plan, initial, bank, values):
    bodies = initial.copy()
    frames = {k: poses.initial(p) for k, p in plan["parts"].items()}
    actions = []
    for f in plan["factors"]:
        if f["unit"] == "state":
            for effect in f["effects"]:
                k = effect["part"]
                bodies[k] = bank[k, values[f["id"]]]
                frames[k]["state"] = values[f["id"]]
    for f in plan["factors"]:
        if f["unit"] == "state":
            continue
        for effect in f["effects"]:
            k = effect["part"]
            law = dict(kind="translation" if f["unit"] == "mm" else "rotation",
                       pivot=effect["pivot"], axis=effect["axis"])
            q = values[f["id"]]*effect["gain"]
            actions.append(dict(factor=f["id"], part=k, q=q, unit=f["unit"], **law))
            if q:
                bodies[k] = m.move(bodies[k], law, q)
                frame = frames[k]
                frame.update(poses.advance(frame, law, q))
    return bodies, frames, actions


def allowance(rule, label):
    term = rule.get(label) or {}
    if named(term.get("id")) and named(term.get("source")):
        return optional_mm(term.get("mm"), label)
    return None


def balance(gap, closure, uncertainty, rule):
    if None in (gap, closure, uncertainty):
        return None, None
    lower = math.fsum([gap, -closure, -uncertainty])
    return lower, lower-rule["min_mm"]


def insufficient(lower, margin, rule):
    return lower is not None and (margin < -EPS or (not rule["allow_touch"] and lower <= m.EPS))


def evaluate(bodies, rule, readings):
    a, b = rule["ids"]
    closure = allowance(rule, "closure")
    error = allowance(rule, "uncertainty")
    missing = [k for k, v in (("closure", closure), ("uncertainty", error)) if v is None]
    findings, observed = [], []
    try:
        g = m.measure(bodies[a], bodies[b], rule, EPS)
    except Exception as exc:
        missing.append("geometry: "+str(exc))
        g = dict(kind="unknown", gap_mm=None, volume_mm3=None, closest_mm=None, bad=False)
    lower, margin = balance(g["gap_mm"], closure, error, rule)
    if g["bad"]:
        findings.append(g["kind"])
    elif insufficient(lower, margin, rule):
        findings.append("budget_shortfall")
    for reading in readings:
        gap = optional_mm(reading.get("gap_mm"), "gap_mm")
        u = optional_mm(reading.get("uncertainty_mm"), "uncertainty_mm")
        if not named(reading.get("source")):
            missing.append(reading["id"]+".source")
        for key, value in (("gap_mm", gap), ("uncertainty_mm", u)):
            if value is None:
                missing.append(reading["id"]+"."+key)
        lo, residual = balance(gap, closure, u, rule) if named(reading.get("source")) else (None, None)
        if insufficient(lo, residual, rule):
            findings.append("observation_shortfall:"+reading["id"])
        observed.append(dict(**reading, lower_mm=lo, margin_mm=residual))
    status = "violation" if findings else "unverified" if missing else "clear_samples"
    return dict(ids=rule["ids"], status=status, geometry=g, min_mm=rule["min_mm"],
                closure_mm=closure, uncertainty_mm=error, lower_mm=lower, margin_mm=margin,
                observations=observed, findings=findings, missing=missing)


def analyse(plan, folder, limit=4096):
    require(set(plan) - {"observations", "permitted"} ==
            {"name", "frame", "parts", "factors", "pairs"} and named(plan["name"])
            and plan["frame"] == "world", "Проверьте поля и мировую систему координат")
    require(type(limit) is int and limit > 0, "Лимит должен быть положительным")
    validate_parts(plan["parts"])
    domains = validate_factors(plan["factors"], plan["parts"])
    total, allowed, combinations, permitted = grid(plan, domains)
    rules = validate_pairs(plan, domains)
    readings = observations(plan, domains, permitted, rules)
    shapes, info = m.parts_at_zero(plan, folder)
    bank, audit = variants(plan["factors"], plan["parts"], shapes, folder)
    rows, gaps = [], []
    for index, key in enumerate(itertools.islice(combinations, limit)):
        values = dict(zip(domains, key))
        bodies, frames, actions = place(plan, shapes, bank, values)
        pairs = []
        for pair, rule in rules.items():
            entry = evaluate(bodies, rule, readings.pop((key, pair), []))
            if entry["missing"]:
                gaps.append(dict(index=index, ids=entry["ids"], missing=entry["missing"]))
            pairs.append(entry)
        rows.append(dict(index=index, values=values, poses=frames, actions=actions,
                         pairs=pairs, status=poses.verdict(pairs)))
    if len(rows) < allowed:
        gaps.append(dict(reason="limit", first_unchecked=len(rows), count=allowed-len(rows),
                         observations=[o["id"] for items in readings.values() for o in items]))
    status = "violation" if any(row["status"] == "violation" for row in rows) else (
        "unverified" if gaps else "clear_samples")
    return dict(version=VERSION, python=sys.version.split()[0], cadquery=m.sd.cq.__version__,
                ocp=m.sd.OCP.__version__, status=status, plan=plan, inputs=info, variants=audit,
                scope="discrete_combinations", continuous_proof=False,
                coverage=dict(product=total, permitted=allowed, checked=len(rows),
                              excluded=total-allowed, unchecked=allowed-len(rows), limit=limit),
                contact_band_mm=m.EPS, gap_roundoff_mm=EPS, gaps=gaps,
                extrema=extrema(rows), cases=rows)


def extrema(rows):
    chosen = {}
    def consider(label, value, row, pair, observation=None):
        if value is None:
            return
        old = chosen.get(label)
        if old is None or (value > old["value"] if label == "max_overlap_mm3" else value < old["value"]):
            chosen[label] = dict(value=value, index=row["index"], ids=pair["ids"],
                                 values=row["values"], observation=observation)
    for row in rows:
        for pair in row["pairs"]:
            g = pair["geometry"]
            consider("min_gap_mm", g["gap_mm"], row, pair)
            if g["volume_mm3"]:
                consider("max_overlap_mm3", g["volume_mm3"], row, pair)
            consider("min_margin_mm", pair["margin_mm"], row, pair)
            for o in pair["observations"]:
                consider("min_observed_margin_mm", o["margin_mm"], row, pair, o["id"])
    return chosen


def save(report, out):
    payload = json.dumps(report, ensure_ascii=False, allow_nan=False)
    page = (HERE/"tolerance.html").read_text("utf-8").replace("__DATA__", payload.replace("<", r"\u003c"))
    out.mkdir(parents=True, exist_ok=False)
    (out/"report.json").write_text(payload+"\n", encoding="utf-8")
    (out/"report.html").write_text(page, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Контур · Сочетания отклонений")
    parser.add_argument("plan", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=4096)
    args = parser.parse_args()
    try:
        result = analyse(read_plan(args.plan), args.plan.parent, args.limit)
        save(result, args.out)
        code = m.CODES[result["status"]]
        summary = dict(status=result["status"], report=str(args.out/"report.json"), coverage=result["coverage"])
    except Exception as exc:
        code, summary = 3, dict(status="error", reason=str(exc))
    summary.update(scope="discrete_combinations", continuous_proof=False, version=VERSION,
                   code=code, decision=("pass", "finding", "unverified", "error")[code])
    print(json.dumps(summary, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
