"""Independent dimensions and STEP geometry for the inspector example. Units are mm."""
from pathlib import Path
import hashlib
import json
import math
import sys
import cadquery as cq


def base(name="fixture", flip=False):
    c,s = math.cos(math.radians(40)), math.sin(math.radians(40))
    u,v = math.cos(math.radians(30)), math.sin(math.radians(30))
    rows = [[c,-s*u,s*v,100],[s,c*u,-c*v,-25],[0,v,u,30]]
    if flip:
        # Same physical plate. Other XY corner, +Z unchanged.
        rows = [[-x,-y,z,t+60*x+40*y] for x,y,z,t in rows]
    return dict(id=name, local_to_step=rows+[[0,0,0,1]])


def plate(x=18,y=14,depth=9,diameter=12,bottom=False,offset=0):
    part = cq.Solid.makeBox(60,40,12)
    for dx,d,cut in [(0,diameter,3),(offset,6,depth)]:
        z = -1 if bottom else 12-cut
        part = part.cut(cq.Solid.makeCylinder(d/2,cut+1,(x+dx,y,z)))
    return part.Solids()[0]


def placed(solid):
    return solid.rotate((0,0,0),(1,0,0),30).rotate((0,0,0),(0,0,1),40).translate((100,-25,30))


def card(x=18,y=14):
    return dict(name="Ступенчатое отверстие",units="mm",solids=1,dimensions=[60,40,12],
                volume=28800-162*math.pi,material="demo",bases=[base()],
                holes=[[x,y,12,"max",3],[x,y,6,"max",9]],
                sections=[dict(z=z,rectangles=[[0,0,60,40]],circles=[[x,y,d]] if d else [])
                          for z,d in [(10,12),(5,6),(1,0)]],
                tolerances=dict(dimensions=0.01,volume=0.01,bore_xy=0.01,bore_diameter=0.01,
                                bore_depth=0.01,section=0.01))


def generate(folder):
    folder.mkdir(exist_ok=False,parents=True)

    def save(name,data):
        (folder/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

    for name,part in (("plate",plate()),("deep",plate(depth=9.5)),("symmetric",plate(30,20))):
        path = folder/(name+".step")
        cq.exporters.export(placed(part),str(path))
        save(name+"-material",dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                                   material="demo",source="Учебная декларация"))
    save("spec",card())
    c = card(30,20)
    c["bases"].append(base("opposite",True))
    save("ambiguous",c)
    save("selected",dict(c,base_id="opposite"))


if __name__=="__main__":
    generate(Path(sys.argv[1]))
