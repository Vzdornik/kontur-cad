"""Synthetic analysis fragments only. No machine setup or printer connection."""
from pathlib import Path
import hashlib
import json
import re
import sys

FRAME = [[0,-1,0,20],[1,0,0,10],[0,0,1,0],[0,0,0,1]]
LAYERS = [[1,0.2],[2,0.4],[3,0.6]]
WALL = dict(id="Стенка",family="wall",kind="cover",layers=LAYERS,
            points=[[0,0,0],[4,0,0]],min_width_mm=0.35)
BRIDGE = dict(id="Мост",family="bridge",kind="cover",layers=[LAYERS[2]],
              points=[[0,1,0],[4,1,0]])
WINDOW = dict(id="Окно под краем",family="support",kind="empty",layers=LAYERS,
              points=[[1,1.5,0],[3,1.5,0],[1,2.5,0]])


def fragment(case):
    lines = ["; ANALYSIS ONLY", "G21","G90","M82" if case=="absolute" else "M83",
             "G92 E0","G0 X+20 Y10 Z.2"]
    for n,z in LAYERS:
        lines.extend([";LAYER_CHANGE",f";Z:{z}",";HEIGHT:.2",";TYPE:Outer wall",
                      ";WIDTH:.2" if case=="thin" and n==2 else ";WIDTH:.4",
                      f"G0 X20 Y10 Z{z}", "G92 E0","G1 E-.3","G92 E0","G1 E+.3"])
        if case=="arc" and n==2:
            lines.append("G2 X20 Y14 I0 J2 E.4")
        elif case!="missing" or n!=2:
            lines.append("G1 X20 Y14 E.7" if case=="absolute" else "G1 X20 Y14 E.4")
        if case=="support" and n==2:
            lines.extend([";TYPE:Support interface","G0 X18.65 Y11","G1 Y13 E.2"])
        if n==3:
            lines.extend([";TYPE:Bridge",";WIDTH:.4","G0 X19 Y10",
                          "G1 Y14 E1.1" if case=="absolute" else "G1 Y14 E.4"])
    text = "\n".join(lines)+"\n"
    if case=="zeros":
        text = re.sub(r"(?<!\d)\.(?=\d)", "0.", text)
    return text


def generate(folder):
    folder.mkdir(parents=True,exist_ok=False)
    for case in ("nominal","zeros","absolute","missing","thin","support","arc"):
        path = folder/(case+".gcode")
        path.write_bytes(fragment(case).encode())
        plan = dict(name="Контрольный образец · "+case, gcode=path.name, part_to_bed=FRAME,
                    sha256=hashlib.sha256(path.read_bytes()).hexdigest(), checks=[WALL,BRIDGE,WINDOW])
        (folder/(case+".json")).write_text(json.dumps(plan,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


if __name__=="__main__":
    generate(Path(sys.argv[1]))
