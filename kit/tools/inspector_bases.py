"""Explicit right-handed datums and complete stepped axial bores on a rectangular plate."""
import math
from OCP.gp import gp_Trsf
import stepdiff as sd

require = sd.require
EPS = 1e-8


def transform(matrix):
    require(isinstance(matrix,list) and len(matrix)==4 and
            all(isinstance(row,list) and len(row)==4 and
                all(type(x) in (float,int) and math.isfinite(x) for x in row) for row in matrix)
            and matrix[3]==[0,0,0,1], "Нужна однородная матрица 4×4")
    # SetValues can orthogonalize a bad matrix. Reject distortions before calling it.
    r = [row[:3] for row in matrix[:3]]
    a,b,c = r
    cross = [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]
    require(math.dist(cross,c)<1e-10 and
            all(abs(sum(x*y for x,y in zip(u,v))-(i==j))<1e-10
                for i,u in enumerate(r) for j,v in enumerate(r)),
            "База должна задавать поворот и перенос без отражения, масштаба или сдвига осей")
    result = gp_Trsf()
    result.SetValues(*(x for row in matrix[:3] for x in row))
    return result


def selection(spec):
    choices = spec["bases"]
    require(isinstance(choices,list) and choices,"Нужна хотя бы одна база")
    ids = []
    for item in choices:
        require(isinstance(item,dict) and set(item)=={"id","local_to_step"} and
                isinstance(item["id"],str) and item["id"].strip() and item["id"] not in ids,
                "Нужен уникальный ID базы")
        transform(item["local_to_step"])
        ids.append(item["id"])
    selected = spec.get("base_id", ids[0] if len(ids)==1 else None)
    require(selected in ids or ("base_id" not in spec and selected is None), "Неизвестный base_id")
    return dict(candidates=ids, selected=selected, needs_selection=selected is None)


def localize(solid, spec, record):
    require(not record["needs_selection"], "Уточните base_id. Кандидаты — "+", ".join(record["candidates"]))
    matrix = next(c["local_to_step"] for c in spec["bases"] if c["id"]==record["selected"])
    forward = transform(matrix)
    inverse = forward.Inverted()
    local = solid.transformShape(sd.cq.Matrix(inverse))
    restored = local.transformShape(sd.cq.Matrix(forward))
    stats,_ = sd.differences(solid,restored)
    record.update(local_to_step=matrix,step_to_local=[
        [inverse.Value(i,j) for j in range(1,5)] for i in range(1,4)]+[[0,0,0,1]],
        roundtrip_mm3=stats["symmetric_mm3"])
    require(stats["equal_within_tolerance"], "Обратное преобразование не воспроизводит исходную форму")
    return local


def groups(rows):
    clusters = []
    for h in sorted(rows):
        matches = [g for g in clusters if any(math.dist(h[:2],p[:2])<=EPS for p in g)]
        require(len(matches)<=1,"Неоднозначная ось ступеней")
        if matches:
            require(all(math.dist(h[:2],p[:2])<=EPS for p in matches[0]),"Несоосные ступени")
            matches[0].append(h)
        else:
            clusters.append([h])
    return clusters


def match(plan, actual, pair_indices):
    """Match centers independently of diameter. Pair steps by descending diameter on each axis."""
    want, found = groups(plan), groups(actual)
    if len(want)!=len(found):
        return None
    ids = pair_indices([g[0] for g in want],[g[0] for g in found])
    if ids is None:
        return None
    by_id = {}
    for g,j in zip(want,ids):
        other = found[j]
        if len(g)!=len(other):
            return None
        a,b = [sorted(rows,key=lambda h:-h[2]) for rows in (g,other)]
        if any(abs(u[2]-v[2])<=EPS for rows in (a,b) for u,v in zip(rows,rows[1:])):
            return None
        for expected,observed in zip(a,b):
            by_id[id(expected)] = actual.index(observed)
    return [by_id[id(h)] for h in plan]


def steps(walls, lo, hi):
    """Depth is cumulative from the entry plane, not the height of the exposed cylinder."""
    walls = sorted(walls,key=lambda h:-h[2])
    if len(walls)==1 and abs(walls[0][3]-lo)<=EPS and abs(walls[0][4]-hi)<=EPS:
        return [[*walls[0][:3],"through",hi-lo]]
    bottom = abs(walls[0][3]-lo)<=EPS
    top = abs(walls[0][4]-hi)<=EPS
    require(bottom!=top,"Не определена сторона входа ступеней")
    result = []
    previous,diameter = (lo if bottom else hi),math.inf
    for x,y,d,z0,z1 in walls:
        entry,end = (z0,z1) if bottom else (z1,z0)
        require(abs(entry-previous)<=EPS and diameter-d>EPS,
                "Разрыв, поднутрение или встречные отверстия на одной оси")
        through = abs(end-(hi if bottom else lo))<=EPS
        side = "through" if through else ("min" if bottom else "max")
        result.append([x,y,d,side,end-lo if bottom else hi-end])
        previous,diameter = end,d
    return result


def recover(walls, lo, hi):
    return [h for cluster in groups(walls) for h in steps(cluster,lo,hi)]
