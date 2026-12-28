"""World-frame increments. Each phase inherits every pose from its predecessor."""
import math
import sys
from stepdiff import require

VERSION = "2.0.0"
GAP_ROUNDOFF_MM = 1e-12  # Round-trip transforms can move an exact limit by a few ulps.
ORDER = ("violation", "unverified", "clear_samples")
ZERO = [0, 0, 0]
BASIS = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]


def rules_by_pair(rules):
    require(isinstance(rules, list), "Ожидается список пар")
    result = {}
    for rule in rules:
        ids = rule["ids"]
        require(isinstance(ids, list) and len(ids) == 2 and len(set(ids)) == 2
                and frozenset(ids) not in result, "Повтор или неверный состав пары")
        if "exclude" in rule:
            require(set(rule) == {"ids", "exclude"} and isinstance(rule["exclude"], str)
                    and rule["exclude"].strip(), "Для исключения нужна причина")
        result[frozenset(ids)] = rule
    return result


def law(phase, moving):
    return dict(moving=moving, **{key: phase[key] for key in
                ("kind", "axis", "pivot", "start", "end", "step", "resolution")})


def validate(plan, validate_single):
    require(set(plan) == {"name", "frame", "units", "groups", "parts", "phases", "pairs"}
            and plan["frame"] == "world" and plan["units"] == {"length": "mm", "angle": "deg"},
            "Требуются общая база world, мм, градусы и полная карта")
    groups, parts = plan["groups"], plan["parts"]
    for part in parts.values():
        require(isinstance(part.get("rotations", []), list), "Нужен список исходных поворотов")
        for axis, _ in part.get("rotations", []):
            require(math.isfinite(math.hypot(*axis)), "Некорректная исходная ось")
    require(isinstance(groups, dict) and isinstance(plan["phases"], list) and plan["phases"],
            "Нужны группы и список фаз")
    assigned = set()
    for name, members in groups.items():
        require(name.strip() and isinstance(members, list) and members, "Пустая группа")
        for member in members:
            require(member in parts and member not in assigned, f"Неизвестное или повторное вхождение {member}")
            assigned.add(member)
    base = rules_by_pair(plan["pairs"])
    seen = set()
    for phase in plan["phases"]:
        pid = phase["id"]
        require(isinstance(pid, str) and pid.strip() and pid not in seen and phase["group"] in groups
                and set(phase) - {"overrides"} == {"id", "group", "kind", "axis", "pivot",
                    "start", "end", "step", "resolution", "budget"}, f"Проверьте фазу {pid}")
        seen.add(pid)
        require(phase["start"] == 0, f"{pid}: разрыв хода, приращение начинается с нуля")
        require(type(phase["budget"]) is int and phase["budget"] >= 2, f"{pid}: нужны оба конца хода")
        overrides = rules_by_pair(phase.get("overrides", []))
        require(overrides.keys() <= base.keys(), f"{pid}: неизвестная пара в переопределении")
        # Validate even a base rule masked in every phase. An exclusion still
        # consumes one slot in the complete, unordered set of pairs.
        for rules in ((base, base | overrides) if overrides else (base,)):
            checked = [dict(ids=r["ids"], min_mm=0, allow_touch=False) if "exclude" in r else r
                       for r in rules.values()]
            validate_single(dict(name=plan["name"], parts=parts, pairs=checked,
                                 motion=law(phase, groups[phase["group"]][0])))
        require(math.isfinite(math.hypot(*phase["axis"])), f"{pid}: неверная ось")


def plus(a, b, scale=1):
    return [x + scale*y for x, y in zip(a, b)]


def rotate(v, axis, degrees):
    x, y, z = axis
    a, b, c = v
    cross = [y*c-z*b, z*a-x*c, x*b-y*a]
    dot = x*a+y*b+z*c
    t = math.radians(degrees)
    return plus(plus(plus(ZERO, v, math.cos(t)), cross, math.sin(t)), axis, dot*(1-math.cos(t)))


def advance(pose, phase, q):
    unit = [x/math.hypot(*phase["axis"]) for x in phase["axis"]]
    if phase["kind"] == "translation":
        return dict(origin=plus(pose["origin"], unit, q), axes=pose["axes"])
    pivot = phase["pivot"]
    offset = plus(pose["origin"], pivot, -1)
    return dict(origin=plus(pivot, rotate(offset, unit, q)),
                axes=[rotate(v, unit, q) for v in pose["axes"]])


def initial(part):
    pose = dict(origin=ZERO, axes=BASIS)
    for axis, degrees in part.get("rotations", []):
        pose = advance(pose, dict(kind="rotation", axis=axis, pivot=ZERO), degrees)
    return dict(origin=part["origin"], axes=pose["axes"])


def verdict(rows):
    return next(s for s in ORDER if any(r["status"] == s for r in rows))


def inspect(shapes, poses, phase, group, rule, budget, inspect_pair):
    # The common transform of two co-moving solids cannot change their gap.
    relative = group.intersection(rule["ids"])
    moving = next(iter(relative)) if len(relative) == 1 else None
    if "exclude" in rule:
        return dict(**rule, status="unverified", samples=[], intervals=[],
                    unresolved=[[0, phase["end"], "excluded"]])
    intervals = []
    try:
        row = inspect_pair(shapes, rule, law(phase, moving), budget, intervals, GAP_ROUNDOFF_MM)
        samples = row["samples"]
        minimum = min(samples, key=lambda s: (s["gap_mm"], -s["volume_mm3"]))
        for key, sample in (("minimum", minimum), ("first_bad", next((s for s in samples if s["bad"]), None))):
            if sample is not None:
                row[key] = dict(**sample, poses={
                    k: advance(poses[k], phase, sample["q"]) if k in group else poses[k]
                    for k in rule["ids"]})
        row.update(intervals=intervals, relative_mover=moving)
        return row
    except Exception as exc:
        return dict(**rule, status="unverified", error=str(exc), samples=[], intervals=[],
                    unresolved=[[0, phase["end"], "measurement_error"]])


def analyse(plan, shapes, info, budget, move, inspect_pair, eps, sd):
    require(type(budget) is int and budget >= 2, "Лимит должен позволять проверить оба конца")
    poses = {k: initial(p) for k, p in plan["parts"].items()}
    base = rules_by_pair(plan["pairs"])
    phases, gaps = [], []
    for phase in plan["phases"]:
        group = set(plan["groups"][phase["group"]])
        cap = min(phase["budget"], budget)
        overrides = rules_by_pair(phase.get("overrides", []))
        pairs = []
        for key, rule in (base | overrides).items():
            pair = inspect(shapes, poses, phase, group, rule, cap, inspect_pair)
            pair["scope"] = "phase" if key in overrides else "default"
            pairs.append(pair)
            for x, y, reason in pair["unresolved"]:
                gaps.append(dict(phase=phase["id"], ids=rule["ids"], start=x, end=y, reason=reason,
                                 detail=pair.get("exclude", pair.get("error"))))
        start = poses.copy()
        for k in group:
            shapes[k] = move(shapes[k], phase, phase["end"])
            poses[k] = advance(poses[k], phase, phase["end"])
        phases.append(dict(id=phase["id"], group=phase["group"], moving=sorted(group),
                           fixed=sorted(shapes.keys()-group), start=start, end=poses.copy(),
                           status=verdict(pairs), budget_per_pair=cap, pairs=pairs))
    return dict(version=VERSION, python=sys.version.split()[0], cadquery=sd.cq.__version__,
                ocp=sd.OCP.__version__, status=verdict(phases), plan=plan, inputs=info,
                contact_band_mm=eps, gap_roundoff_mm=GAP_ROUNDOFF_MM,
                continuous_proof=False, phases=phases, gaps=gaps)
