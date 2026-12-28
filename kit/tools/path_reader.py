"""Read a planar, single-extruder subset of Orca-style text. Never execute it."""
from decimal import Decimal
import re

NUM = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"
WORD = re.compile(r"([A-Z])\s*("+NUM+r")")
PASSIVE = {"M73", "M84", "M104", "M106", "M107", "M109", "M140", "M190", "M201",
           "M203", "M204", "M205", "M400", "G4"}
ROLES = {
    "wall": {"outer wall", "inner wall", "overhang wall", "external perimeter", "perimeter"},
    "support": {"support", "support interface", "support material", "support material interface"},
    "bridge": {"bridge", "internal bridge", "bridge infill", "internal bridge infill"},
    "fill": {"sparse infill", "internal solid infill", "top surface", "bottom surface",
             "solid infill", "gap infill", "gap fill", "infill", "top solid infill"},
    "aux": {"skirt", "brim", "skirt/brim", "prime tower", "wipe tower"}
}


def family(role):
    return next((k for k, labels in ROLES.items() if role.lower() in labels), "unknown")


def words(text, allowed):
    result = {}
    while text:
        m = WORD.match(text)
        if not m or m[1] not in allowed or m[1] in result:
            raise ValueError("Нераспознанный аргумент "+text[:36])
        if len(m[2]) > 24 or abs(float(m[2])) > 1e10:
            raise ValueError("Число вне диапазона")
        result[m[1]] = Decimal(m[2])
        text = text[m.end():].lstrip()
    return result


class Reader:
    def __init__(self):
        self.xyz = [None]*3
        self.offset = [Decimal(0)]*3
        self.e = self.debt = Decimal(0)
        self.relative = False
        self.relative_e = None
        self.height = self.width = self.z = None
        self.role = ""
        self.layers, self.segments = [], []
        self.pending = False
        self.retractions = self.recovered_moves = self.positive_xy = 0

    def layer(self):
        self.pending = False
        self.layers.append(dict(layer=len(self.layers)+1, z_mm=self.z, height_mm=self.height, count=0))

    def comment(self, text):
        if text == "LAYER_CHANGE":
            if self.pending:
                raise ValueError("Слой без Z")
            self.pending = True
            self.z = None
        key, sep, value = text.partition(":")
        if not sep:
            return
        value = value.strip()
        if key == "TYPE":
            self.role = value
        elif key in ("Z", "HEIGHT", "WIDTH"):
            if not re.fullmatch(NUM, value) or not 0 < float(value) <= 1e6:
                raise ValueError("Некорректная метка "+key)
            if key == "Z":
                self.z = float(value)
                if self.layers and self.z <= self.layers[-1]["z_mm"]:
                    raise ValueError("Повторный или убывающий Z слоя")
                self.layer()
            elif key == "HEIGHT":
                self.height = float(value)
                if self.layers and not self.pending and not self.layers[-1]["count"]:
                    self.layers[-1]["height_mm"] = self.height
            else:
                self.width = float(value)

    def motion(self, args, line):
        old = self.xyz
        self.xyz = old.copy()
        for i, axis in enumerate("XYZ"):
            if axis in args:
                if self.relative and old[i] is None:
                    raise ValueError("Не задана начальная координата "+axis)
                self.xyz[i] = old[i]+args[axis] if self.relative else args[axis]+self.offset[i]
        if "E" not in args:
            return
        if self.relative_e is None:
            raise ValueError("Задайте M82 или M83 после переключения режима XYZ")
        delta = args["E"] if self.relative_e else args["E"]-self.e
        self.e += delta
        if delta < 0:
            self.debt -= delta
            self.retractions += 1
        if delta <= 0:
            return
        restoring = min(delta, self.debt)
        self.debt -= restoring
        if restoring:
            self.recovered_moves += 1
        if old[:2] == self.xyz[:2]:
            return
        self.positive_xy += 1
        if delta == restoring:
            return
        if None in old or None in self.xyz or self.z is None:
            raise ValueError("Неизвестны начало отрезка или Z слоя")
        if old[2] != self.xyz[2] or abs(float(old[2])-self.z) > 1e-6:
            raise ValueError("Неплоский ход или Z не совпадает с меткой слоя")
        start = [float(a+(b-a)*restoring/delta) for a,b in zip(old[:2], self.xyz[:2])]
        end = [float(x) for x in self.xyz[:2]]
        row = dict(line=line, layer=len(self.layers), z_mm=self.z, height_mm=self.height,
                   width_mm=self.width, role=self.role, family=family(self.role),
                   start=start, end=end, delta_e=float(delta), restored_e=float(restoring),
                   feed_e=float(delta-restoring))
        self.segments.append(row)
        self.layers[-1]["count"] += 1

    def command(self, raw, line):
        code, _, comment = raw.partition(";")
        code = code.strip().upper()
        if not code:
            self.comment(comment.strip())
            return
        m = re.match(r"([GM])(\d+)", code)
        if not m:
            raise ValueError("Неизвестная команда "+code[:30])
        op, params = m[1]+str(int(m[2])), code[m.end():].strip()
        if op in PASSIVE:
            words(params, "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        elif op in ("G0", "G1"):
            self.motion(words(params, "XYZEF"), line)
        elif op == "G92":
            args = words(params, "XYZE")
            if not args:
                raise ValueError("G92 без координат")
            # A coordinate reset neither moves the tool nor recovers a retraction.
            self.e = args.get("E", self.e)
            for i,axis in enumerate("XYZ"):
                if axis in args:
                    if self.xyz[i] is None:
                        raise ValueError("Неизвестная позиция перед G92 "+axis)
                    self.offset[i] = self.xyz[i]-args[axis]
        elif op == "G28":
            axes = words(params, "XYZ") if params else "XYZ"
            for i, axis in enumerate("XYZ"):
                if axis in axes:
                    self.xyz[i] = None
                    self.offset[i] = Decimal(0)
        elif op in ("G90", "G91") and not params:
            self.relative = op == "G91"
            self.relative_e = None
        elif op in ("M82", "M83") and not params:
            self.relative_e = op == "M83"
        elif op != "G21" or params:
            raise ValueError("Команда вне поддержанного диалекта "+op)

    def parse(self, lines):
        issues = []
        last = 0
        for last, text in enumerate(lines, 1):
            try:
                self.command(text, last)
            except ValueError as exc:
                issues.append(dict(line=last, reason=str(exc)))
                break  # Neither position nor extrusion state can be trusted after this point.
        if self.pending:
            issues.append(dict(line=last, reason="Не завершена разметка слоя"))
        if not self.segments:
            issues.append(dict(line=last, reason="Нет подтверждённых дорожек"))
        return dict(layers=self.layers, issues=issues, segments=self.segments,
                    counts=dict(lines_read=last, positive_xy=self.positive_xy,
                                deposited=len(self.segments), retractions=self.retractions,
                                recovery_moves=self.recovered_moves, debt_e=float(self.debt)))
