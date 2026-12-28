"""Independent dimensional controls for the local inspector."""
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

KIT = Path(__file__).resolve().parents[1]/"kit"
sys.path[:0] = [str(KIT/"tools"),str(KIT/"examples")]
import inspector as i
import local_inspection as demo


class LocalInspection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)/"inputs"
        demo.generate(cls.folder)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def report(self, spec, file="plate", declaration=True):
        if declaration is True:
            declaration = json.loads((self.folder/(file+"-material.json")).read_bytes())
        return i.Inspection(spec).run(self.folder/(file+".step"),declaration)

    def shape(self, part, card):
        i.sd.cq.exporters.export(demo.placed(part),str(self.folder/"control.step"))
        return self.report(card,"control",None)

    def row(self, result, name, feature):
        return next(x for x in result["checks"] if x["location"]==name and x["feature"]==feature)

    def test_rotated_local_plate(self):
        r = self.report(demo.card())
        self.assertEqual(r["status"],"pass")
        self.assertEqual(r["frame"],"local")
        self.assertEqual(r["base"]["selected"],"fixture")
        self.assertLess(r["base"]["roundtrip_mm3"],1e-6)
        self.assertAlmostEqual(r["model"]["volume_mm3"],28800-162*math.pi,delta=1e-5)
        for k,(diameter,depth) in enumerate([(12,3),(6,9)],1):
            name = f"Отверстие {k}"
            self.assertLess(math.dist(self.row(r,name,"Центр X, Y")["actual"],[18,14]),1e-6)
            self.assertAlmostEqual(self.row(r,name,"Глубина")["actual"],depth,delta=1e-6)
            self.assertAlmostEqual(self.row(r,name,"Диаметр")["actual"],diameter,delta=1e-6)
        self.assertEqual([len(s["actual"]["circles"]) for s in r["sections"]],[1,1,0])
        for s,d in zip(r["sections"],[12,6]):
            self.assertLess(math.dist(s["actual"]["circles"][0],[18,14,d]),1e-6)
        self.assertNotEqual(r["model"]["bounds_mm"],r["step_geometry"]["bounds_mm"])

    def test_order_and_controlled_defects(self):
        spec = demo.card()
        spec["holes"].reverse()
        self.assertEqual(self.report(spec)["status"],"pass")
        deep = self.report(spec,"deep")
        self.assertEqual(deep["geometry_status"],"fail")
        self.assertEqual(deep["material_status"],"pass")
        self.assertAlmostEqual(self.row(deep,"Отверстие 1","Глубина")["delta"],0.5,delta=1e-6)
        self.assertEqual(self.row(deep,"Отверстие 2","Глубина")["status"],"pass")
        self.assertAlmostEqual(self.row(deep,"Деталь","Объём")["delta"],-4.5*math.pi,delta=1e-5)
        large = self.shape(demo.plate(diameter=12.5),spec)
        self.assertAlmostEqual(self.row(large,"Отверстие 2","Диаметр")["delta"],0.5,delta=1e-6)
        moved = self.shape(demo.plate(x=18.5),spec)
        self.assertEqual(moved["status"],"fail")
        self.assertEqual(self.row(moved,"Деталь","Объём")["status"],"pass")
        for n in (1,2):
            self.assertAlmostEqual(self.row(moved,f"Отверстие {n}","Центр X, Y")["delta"][0],0.5,delta=1e-6)
        self.assertEqual(self.report(spec)["status"],"pass")

    def test_bottom_entry(self):
        c = demo.card()
        for h in c["holes"]:
            h[3]="min"
        for s in c["sections"]:
            s["z"]=12-s["z"]
        self.assertEqual(self.shape(demo.plate(bottom=True),c)["geometry_status"],"pass")
        wrong = self.shape(demo.plate(bottom=True),demo.card())
        self.assertEqual(self.row(wrong,"Отверстие 1","Сторона")["status"],"fail")

    def test_through_core(self):
        c = demo.card()
        c["holes"][1][3:] = ["through",12]
        c["sections"][2]["circles"]=[[18,14,6]]
        c["volume"]-=27*math.pi
        self.assertEqual(self.shape(demo.plate(depth=13),c)["geometry_status"],"pass")

    def test_eccentric_does_not_merge(self):
        r = self.shape(demo.plate(offset=0.1),demo.card())
        self.assertEqual(self.row(r,"Деталь","Отверстия")["status"],"unverified")
        self.assertEqual(r["geometry_status"],"fail")

    def test_ambiguous_needs_choice(self):
        c = demo.card(30,20)
        c["bases"].append(demo.base("second",True))
        r = self.report(c,"symmetric")
        self.assertEqual(r["base"]["candidates"],["fixture","second"])
        self.assertTrue(r["base"]["needs_selection"])
        self.assertEqual(r["geometry_status"],"unverified")
        self.assertEqual(r["material_status"],"pass")
        self.assertEqual(r["sections"],[])
        self.assertIn("base_id",self.row(r,"База","Обратная разность формы < предела")["reason"])
        for name in ("fixture","second"):
            self.assertEqual(self.report(dict(c,base_id=name),"symmetric")["status"],"pass")

    def test_no_best_fit(self):
        c = demo.card()
        c["bases"].append(demo.base("opposite",True))
        self.assertEqual(self.report(c)["status"],"unverified")
        c["base_id"]="opposite"
        r = self.report(c)
        self.assertEqual(r["base"]["selected"],"opposite")
        self.assertEqual(r["geometry_status"],"fail")

    def test_bad_datums(self):
        for matrix in ([[1]],[[k,0,0,0] for k in range(4)],
                       *([[x,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]] for x in (-1,0,2,float("nan"),True))):
            c = demo.card()
            c["bases"][0]["local_to_step"]=matrix
            with self.assertRaises(ValueError):
                i.Inspection(c)
        for change in (dict(bases=[]),dict(base_id="missing"),dict(bases=[demo.base(),demo.base()])):
            with self.assertRaises(ValueError):
                i.Inspection(dict(demo.card(),**change))

    def test_material_separate(self):
        c = demo.card()
        decl = json.loads((self.folder/"plate-material.json").read_bytes())
        for data,expected in [(None,"unverified"),(dict(decl,sha256="0"*64),"unverified"),(dict(decl,material="other"),"fail")]:
            r = self.report(c,declaration=data)
            self.assertEqual((r["geometry_status"],r["material_status"],r["status"]),("pass",expected,expected))
        r = self.report(c,"deep",None)
        self.assertEqual((r["geometry_status"],r["material_status"],r["status"]),("fail","unverified","fail"))
        del c["material"]
        self.assertEqual(self.report(c)["material_status"],"unverified")

    def test_no_implicit_tolerance(self):
        c = demo.card()
        del c["tolerances"]["bore_depth"]
        r = self.report(c)
        self.assertEqual((r["geometry_status"],r["material_status"]),("unverified","pass"))

    def test_no_implicit_datum(self):
        c = demo.card()
        del c["bases"]
        r = self.report(c)
        self.assertEqual(r["frame"],"step")
        self.assertNotEqual(r["geometry_status"],"pass")


if __name__=="__main__":
    unittest.main(verbosity=2)
