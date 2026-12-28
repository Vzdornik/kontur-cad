"""Two neutral mechanisms. Create new synthetic STEP and JSON files only."""
from pathlib import Path
import hashlib
import itertools
import json
import sys
import cadquery as cq

X, Z = [1, 0, 0], [0, 0, 1]


def phase(name, kind, axis, end, pivot=(0, 0, 0)):
    return dict(id=name, group="drive", kind=kind, axis=axis, pivot=list(pivot),
                start=0, end=end, step=abs(end), resolution=0.05, budget=256)


def slide(name, axis, end):
    return phase(name, "translation", axis, end)


def turn(name, end, pivot):
    return phase(name, "rotation", Z, end, pivot)


def card(name, parts, moving, phases):
    pairs = [dict(ids=list(ids), min_mm=0.5, allow_touch=False)
             for ids in itertools.combinations(parts, 2)]
    return dict(name=name, units=dict(length="mm", angle="deg"), frame="world",
                parts=parts, groups={"drive": moving}, pairs=pairs, phases=phases)


def generate(folder):
    folder.mkdir(parents=True, exist_ok=False)
    for name, dims in (("cube", (2, 2, 2)), ("arm", (4, 1, 2))):
        cq.exporters.export(cq.Workplane("XY").box(*dims), str(folder/(name+".step")))

    def part(x, y, shape="cube"):
        file = folder/(shape+".step")
        return dict(step=file.name, sha256=hashlib.sha256(file.read_bytes()).hexdigest(), origin=[x, y, 0])

    parts = dict(lead=part(0, 0), shoe=part(0, 4), frame=part(10, 4))
    drive = ["lead", "shoe"]
    pivot = [20, 0, 6]
    cards = {
        "carriage": card("Каретка · прямой ход", parts, drive, [slide("cross", X, 20)]),
        "return": card("Каретка · обход и возврат", parts, drive, [
            slide("shift", X, 2), slide("lift", Z, 6), slide("pass", X, 18),
            turn("swing", 90, pivot), turn("undo", -90, pivot),
            slide("lower", Z, -6), slide("return", X, -20)]),
        "stop": card("Откидной упор", dict(arm=part(4, 1, "arm"), tip=part(7, 1), wall=part(1, 10)),
                     ["arm", "tip"], [turn("open", 90, [1, 1, 0]), turn("close", -90, [1, 1, 0])])
    }
    # The arm ends at X=6, the tip begins at X=6. Only this joint may touch.
    cards["stop"]["pairs"][0].update(min_mm=0, allow_touch=True)
    for key, data in cards.items():
        (folder/f"{key}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    generate(Path(sys.argv[1]))
