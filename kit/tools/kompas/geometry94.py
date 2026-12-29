"""Shared STEP measurements. All linear dimensions are mm. No product defaults."""
from itertools import combinations
import math
import re
from pathlib import Path

import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Surface
from verify06 import bounds, near, require, sha


def read_step(file, count):
    path = Path(file)
    units = re.findall(rb'LENGTH_UNIT\(\).*?SI_UNIT\(([^)]*)\)', path.read_bytes())
    require(units and set(units) == {b'.MILLI.,.METRE.'}, 'STEP units')
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from stepdiff import validate_document
    validate_document(path.read_bytes())
    solids = cq.importers.importStep(str(path)).solids().vals()
    require(len(solids) == count > 0 and all(s.isValid() and s.Volume() > 0 for s in solids),
            'STEP solid count or validity')
    return solids


def volume(shape):
    return sum(s.Volume() for s in shape.Solids())


def difference(a, b):
    return volume(a.cut(b)) + volume(b.cut(a))


def section(solid, z):
    """Measure closed, axis-aligned rectangular and circular contours in local XY."""
    loops = cq.Workplane('XY').add(solid).section(z).wires().vals()
    require(loops, 'empty section')
    rectangles, circles = [], []
    for wire in loops:
        require(wire.IsClosed(), 'open section')
        a, b, _, c, d, _ = bounds(wire)
        edges = wire.Edges()
        area = cq.Face.makeFromWires(wire).Area()
        if len(edges) == 4 and all(e.geomType() == 'LINE' for e in edges):
            require(abs(area-(c-a)*(d-b)) < .001, 'non-rectangular section')
            rectangles.append([a, b, c, d])
        else:
            require(all(e.geomType() == 'CIRCLE' for e in edges) and abs(c-a-(d-b)) < .001 and
                    abs(area-math.pi*((c-a)/2)**2) < .001, 'non-circular section')
            circles.append([(a+c)/2, (b+d)/2, c-a])
    return dict(z=z, rectangles=sorted(rectangles), circles=sorted(circles))


def check_rows(actual, expected, label):
    require(len(actual) == len(expected) and all(near(a,b,.001) for a,b in
            zip(sorted(actual),sorted(expected))), label)


def drilling(solid):
    """Only rectangular plates, full cylindrical walls and flat bottoms normal to Z."""
    x0,y0,z0,x1,y1,z1 = bounds(solid)
    holes = []
    for f in solid.Faces():
        if f.geomType() == 'PLANE':
            continue
        require(f.geomType() == 'CYLINDER', 'unsupported panel face')
        cyl = BRepAdaptor_Surface(f.wrapped).Cylinder()
        require(abs(cyl.Axis().Direction().Z()) > 1-1e-9, 'tilted bore')
        a,b,lo,c,d,hi = bounds(f)
        dia = 2*cyl.Radius()
        require(abs(f.Area()-math.pi*dia*(hi-lo)) < .001, 'partial bore')
        bottom,top = abs(lo-z0) < .001,abs(hi-z1) < .001
        require(bottom or top, 'internal cavity')
        side = 'through' if bottom and top else ('min' if bottom else 'max')
        holes.append([round((a+c)/2,6),round((b+d)/2,6),round(dia,6),side,round(hi-lo,6)])
    return sorted(holes)


def panel(solid, box, expected):
    holes = drilling(solid)
    require(len(holes)==len(expected), 'bore count')
    a,b,lo,c,d,hi = box
    ref = cq.Solid.makeBox(c-a,d-b,hi-lo,(a,b,lo))
    for measured, planned in zip(holes,sorted(expected)):
        x,y,dia,side,depth = planned
        require(near(measured[:3],planned[:3],.001), 'bore centre or diameter')
        require(measured[3]==side, 'drilling side')
        require(abs(measured[4]-depth) < .001, 'drilling depth')
        origin = hi-depth if side=='max' else lo
        ref = ref.cut(cq.Solid.makeCylinder(dia/2,depth,(x,y,origin)))
    require(difference(solid,ref) < .001, 'panel material or outline')
    return holes


def measure_part(path, expected):
    solid, = read_step(path,1)
    box = bounds(solid)
    require(near(box,expected['bounds'],.001), 'part bounds')
    result = dict(sha256=sha(Path(path)), bounds_mm=box, volume_mm3=solid.Volume(), sections=[])
    if 'bores' in expected:
        result['bores'] = panel(solid,expected['bounds'],expected['bores'])
    require(abs(solid.Volume()-expected['volume']) < .001, 'part volume')
    for spec in expected.get('sections',[]):
        actual = section(solid,spec['z'])
        for key in ('rectangles','circles'):
            check_rows(actual[key],spec.get(key,[]),'section '+key)
        result['sections'].append(actual)
    return solid,result


def placed(solid, item):
    shape = solid
    for axis, degrees in item.get('rotations',[]):
        shape = shape.rotate((0,0,0),axis,degrees)
    return shape.translate(item['origin'])


def collisions(solids):
    boxes = list(map(bounds,solids))
    hits = []
    for i,j in combinations(range(len(solids)),2):
        a,b = boxes[i],boxes[j]
        if all(min(a[k+3],b[k+3])-max(a[k],b[k]) > 1e-6 for k in range(3)):
            v = volume(solids[i].intersect(solids[j]))
            if v > .0001:
                hits.append([i,j,round(v,6)])
    return hits


def measure_assembly(path, parts, instances):
    """Return solids in plan order. A match needs both placement and actual material."""
    remaining = read_step(path,len(instances))
    ordered, deltas = [], []
    for item in instances:
        ref = placed(parts[item['part']],item)
        candidates = [(i,difference(obj,ref)) for i,obj in enumerate(remaining)
                      if near(bounds(obj),bounds(ref),.001)]
        matches = [(i,d) for i,d in candidates if d < .001]
        require(len(matches)==1,'assembly geometry or ambiguity: '+item['part'])
        i,delta = matches[0]
        ordered.append(remaining.pop(i))
        deltas.append(delta)
    return ordered,dict(sha256=sha(Path(path)),instances=len(ordered),
                        differences_mm3=deltas,hits=collisions(ordered))
