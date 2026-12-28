"""Synthetic neutral products. No proprietary inputs or live CAD application."""
from pathlib import Path
import copy
import json
import sys
import tempfile
import unittest
import zipfile
import numpy as np
import cadquery as cq

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"kit/tools"))
import product as lib
from product_io import I, rigid, apply, model3mf, step
from product_mesh import compare, shells

ROT = '0 1 0 -1 0 0 0 0 1 10 5 0'
MOVE = '1 0 0 0 1 0 0 0 1 2 0 0'
ID = 'plate.3mf#1/1/1'


def package(folder,count=1,cycle=False):
    tri = lib.pc.parse((folder/'tile.stl').read_bytes())[0]
    points,ids = np.unique(tri.reshape(-1,3),axis=0,return_inverse=True)
    verts = ''.join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x,y,z in points)
    faces = ''.join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a,b,c in ids.reshape(-1,3))
    items = ''.join(f'<item objectid="3" transform="{ROT if not i else MOVE}"/>' for i in range(count))
    model = f"""<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" unit="millimeter">
    <resources><object id="1" name="tile"><mesh><vertices>{verts}</vertices><triangles>{faces}</triangles></mesh></object>
    <object id="2" name="nested"><components><component objectid="{3 if cycle else 1}" transform="{MOVE}"/></components></object>
    <object id="3" name="unit"><components><component objectid="2"/></components></object>
    </resources><build>{items}</build></model>"""
    with zipfile.ZipFile(folder/'plate.3mf','w') as archive:
        archive.writestr('_rels/.rels','<Relationships><Relationship Target="/3D/a.model" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        archive.writestr('3D/a.model',model)


def demo(folder):
    folder.mkdir()
    tile = cq.Workplane("XY").box(4,2,1,centered=False).val()
    part = cq.Assembly(name="nested").add(tile,name="tile")
    root = cq.Assembly(name="root").add(part,loc=cq.Location((7,0,0)))
    root.export(str(folder/'assembly.step'))
    tile.exportStl(str(folder/'tile.stl'))
    package(folder)
    tr = I.copy()
    tr[0,3] = -7
    return dict(source="drawing-r1",stl_unit="mm",expected=[ID],
                bindings=[dict(id=ID,name="tile",material="PLA",step_to_mesh=tr.tolist())],
                windows=[dict(id="base",target=ID,feature="section",frame="mesh",kind="cover",
                              family="model",points=[[1,1,0],[3,1,0]],layers=[[1,.2,.1]])])


class Product(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)/'product'
        self.spec = demo(self.folder)

    def report(self):
        return lib.analyse(self.folder,json.dumps(self.spec).encode())[0]

    def test_nested_and_rotated(self):
        r = self.report()
        self.assertEqual(r["status"],"pass",r["issues"])
        self.assertEqual(r["counts"]["matched_steps"],1)
        self.assertEqual(r["components"][0]["parents"],["root","nested"])
        self.assertEqual(r["windows"][0]["bed_xy"],[[9,8],[9,10]])
        self.assertFalse(r["native_verified"])
        self.assertFalse(r["physical_verified"])

    def test_repeat_and_confirm(self):
        package(self.folder,2)
        r=self.report()
        self.assertEqual(r["status"],"finding")
        self.assertEqual(r["counts"]["items"],2)
        self.assertTrue(all(not o["stl"] for o in r["occurrences"]))
        other = ID.replace("#1","#2")
        self.spec["expected"].append(other)
        self.spec["bindings"][0].update(stl="tile.stl",step=r["components"][0]["id"])
        self.spec["bindings"].append(dict(id=other,stl="tile.stl",material="PLA",role="gauge"))
        r=self.report()
        self.assertEqual(r["status"],"pass",r["issues"])
        self.assertEqual(r["counts"]["gauges"],1)
        self.assertNotEqual(*[row["mesh_to_bed"] for row in r["occurrences"]])
        self.spec["bindings"][1].update(role="part",step=r["components"][0]["id"])
        self.assertEqual(self.report()["status"],"finding")
        package(self.folder)
        self.assertTrue(any("Потеряно" in p["reason"] for p in self.report()["issues"]))

    def test_ambiguous_stl(self):
        (self.folder/"other").mkdir()
        (self.folder/"other/tile.stl").write_bytes((self.folder/"tile.stl").read_bytes())
        self.assertEqual(self.report()["status"],"unverified")
        self.spec["bindings"][0]["stl"]="tile.stl"
        self.assertEqual(self.report()["status"],"unverified")  # unused copy remains visible

    def test_material_unit_and_purchase(self):
        del self.spec["bindings"][0]["material"]
        self.assertFalse(self.report()["material_complete"])
        self.assertEqual(self.report()["status"],"unverified")
        self.spec["bindings"][0]["material"]="PLA"
        self.spec["required"]=[dict(name="clip",source="guide",quantity=2)]
        self.assertEqual(self.report()["status"],"unverified")
        self.spec["purchase"]=copy.deepcopy(self.spec["required"])
        self.assertEqual(self.report()["status"],"pass")
        del self.spec["stl_unit"]
        self.assertEqual(self.report()["status"],"unverified")

    def test_wrong_axis_and_shift(self):
        tr=self.spec["bindings"][0]["step_to_mesh"]
        tr[1][3]=.25
        self.assertEqual(self.report()["status"],"finding")
        tr[1][3]=0
        win=self.spec["windows"][0]
        win.update(kind="empty",points=[[1,.5,0],[3,.5,0],[1,1,0]])
        self.assertEqual(self.report()["status"],"finding")
        win["origin"]=[[1,0,0,0],[0,0,-1,0],[0,1,0,0],[0,0,0,1]]
        with self.assertRaises(ValueError):
            self.report()

    def test_invalid_and_immutable(self):
        self.spec["files"]={}
        self.assertEqual(self.report()["status"],"finding")
        self.spec["bindings"].append(self.spec["bindings"][0])
        with self.assertRaises(ValueError):
            self.report()
        with self.assertRaises(ValueError):
            rigid(np.diag([-1,1,1,1]))
        package(self.folder,cycle=True)
        with self.assertRaises(ValueError):
            model3mf((self.folder/"plate.3mf").read_bytes(),"test")

    def test_different_triangulation(self):
        xyz=lib.pc.parse((self.folder/"tile.stl").read_bytes())[0]
        a,b,c=xyz[0]
        p=(a+b+c)/3
        alt=np.concatenate((xyz[1:],[[a,b,p],[b,c,p],[c,a,p]]))
        self.assertEqual(len(shells(alt)),1)
        self.assertFalse(compare(alt,xyz,lib.DEFAULTS)["exceeded"])
        alt[-3:,2]+=.1
        self.assertIn("surface_mm",compare(alt,xyz,lib.DEFAULTS)["exceeded"])
        with self.assertRaises(ValueError):
            shells(xyz[:-1])


if __name__=="__main__":
    if len(sys.argv)==2 and not sys.argv[1].startswith("-"):
        dest=Path(sys.argv[1])
        result=demo(dest)
        (dest/'plan.json').write_text(json.dumps(result),encoding="utf-8")
    else:
        unittest.main(verbosity=2)
