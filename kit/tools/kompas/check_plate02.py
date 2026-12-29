"""Independent STEP check of the three direct-COM probe outputs. Requires CadQuery."""
from pathlib import Path
import sys
import re
import hashlib
import json
import cadquery as cq
from importlib.metadata import version


def check(folder, index, length):
    base = folder / f"plate_{index}_{length}"
    step = base.with_suffix(".step")
    data = step.read_bytes()
    units = re.findall(rb"LENGTH_UNIT\(\).*?SI_UNIT\(([^)]*)\)", data)
    if units != [b".MILLI.,.METRE."]:
        raise ValueError(f"{base.name}: ambiguous length units {units}")
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from stepdiff import validate_document
    validate_document(step.read_bytes())
    model = cq.importers.importStep(str(step))
    solids = model.solids().vals()
    if len(solids) != 1 or not solids[0].isValid():
        raise ValueError(f"{base.name}: invalid solid count or topology")
    solid = solids[0]
    box = solid.BoundingBox()
    bounds = [box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax]
    if any(not abs(x-y) <= 0.01 for x, y in zip(bounds, [0, 0, 0, length, 40, 10])):
        raise ValueError(f"{base.name}: bounds {bounds}")
    section = cq.Workplane("XY").add(solid).section(5).wires().vals()
    if len(section) != 1 or not section[0].IsClosed():
        raise ValueError(f"{base.name}: expected a single closed contour")
    area = cq.Face.makeFromWires(section[0]).Area()
    volume = solid.Volume()
    for value, expected in [(volume, length*400), (area, length*40)]:
        if not abs(value-expected) <= expected*0.0001:
            raise ValueError(f"{base.name}: {value} vs {expected}")
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
              for p in (base.with_suffix(".m3d"), step)}
    return dict(length_mm=length, valid_solids=1, bounds_mm=bounds,
                volume_mm3=volume, section_z5_mm2=area, sha256=hashes)


if __name__ == "__main__":
    records = [check(Path(sys.argv[1]), i, x) for i, x in enumerate([80, 100, 80], 1)]
    print(json.dumps(dict(cadquery=cq.__version__, ocp=version("cadquery-ocp"),
                          python=sys.version.split()[0], records=records), indent=2))
