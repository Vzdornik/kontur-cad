"""Synthetic fixtures with closed-form checks. No CAD or external data."""
from copy import deepcopy
from pathlib import Path
import hashlib
import json
import math
import sys
import cadquery as cq


def shift(part, gain=1):
    return dict(part=part, gain=gain, axis=[1, 0, 0], pivot=[0, 0, 0])


def generate(folder):
    folder.mkdir(exist_ok=False, parents=True)
    for name, dims in (("bar", (10, 4, 2)), ("extended", (12.4, 4, 2)), ("cube", (2, 2, 2))):
        cq.exporters.export(cq.Workplane("XY").box(*dims), str(folder/(name+".step")))

    def model(name):
        p = folder/(name+".step")
        return dict(step=p.name, sha256=hashlib.sha256(p.read_bytes()).hexdigest())

    def write(key, name, card):
        card["name"] = name
        (folder/f"{key}.json").write_text(json.dumps(card, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")

    rule = dict(ids=["A", "B"], min_mm=0.2, allow_touch=False,
                closure=dict(id="offset", mm=0.05, source="Стенд · неучтённое сближение"),
                uncertainty=dict(id="error", mm=0.05, source="Стенд · остаточная погрешность"))
    base = dict(frame="world", parts={"A": dict(**model("bar"), origin=[0, 0, 0]),
                                    "B": dict(**model("bar"), origin=[11, 0, 0])},
                factors=[dict(id="a", unit="mm", values=[0, 0.6], effects=[shift("A")], source="Люфт каретки A"),
                         dict(id="b", unit="mm", values=[0, 0.5], effects=[shift("B", -1)], source="Люфт опоры B")],
                pairs=[rule])
    write("combined", "Каретка и опора · встречные смещения", base)
    safe = deepcopy(base)
    safe["permitted"] = dict(reason="Блокировка допускает смещение только одной опоры",
                             rows=[dict(a=0, b=0), dict(a=0.6, b=0), dict(a=0, b=0.5)])
    write("interlock", "Каретка и опора · блокировка", safe)
    safe["observations"] = [dict(id="bench-01", values=dict(a=0.6, b=0), ids=["A", "B"],
                                 gap_mm=0.32, uncertainty_mm=0.04, source="Синтетический замер")]
    write("observed", "Контрольный замер", safe)
    safe["observations"][0]["uncertainty_mm"] = None
    write("missing", "Неполный замер", safe)
    form = deepcopy(base)
    form["factors"] = [dict(id="form", unit="state", values=[0, 1], source="Заданные формы стенда",
                            effects=[dict(part="A", variants=[model("bar"), model("extended")])])]
    write("forms", "Изменение заданной формы", form)
    turn = deepcopy(base)
    turn["parts"] = {"A": dict(**model("cube"), origin=[10, 0, 0]),
                     "B": dict(**model("cube"), origin=[math.sqrt(50), math.sqrt(50), 0])}
    turn["factors"] = [dict(id="angle", unit="deg", values=[0, 90], source="Две крайние позы",
                            effects=[dict(shift("A"), axis=[0, 0, 1])])]
    write("ends", "Поворот · только концы", turn)
    turn["factors"][0].update(values=[0, 45, 90], source="Крайние и средняя позы")
    write("middle", "Поворот · добавлена середина", turn)


if __name__ == "__main__":
    generate(Path(sys.argv[1]))
