"""Manufacturing arithmetic and actual STEP geometry after the archive audit boundary.

The in-memory audit fixture exercises grouping only. It is not a KOMPAS observation.
"""
from pathlib import Path
import csv
import hashlib
import json
import sys
import tempfile
import unittest

KIT = Path(__file__).resolve().parents[1]/"kit"
sys.path.insert(0,str(KIT/"tools"))
import sheet
import sheet_composition as bom

cq = sheet.cq


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Composition(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.out = self.root/"result"
        self.path = self.root/"unit.step"
        # Independent print reference: a 90 degree turn swaps X and Y.
        cq.exporters.export(cq.Solid.makeBox(3,4,4,(7,0,0)),str(self.path))
        self.shapes = {k:cq.Solid.makeBox(2,3,4) for k in ("left","right","fastener")}
        items = [dict(part=part,origin=[x,0,0]) for part,x in
                 [("left",0),("right",2),("left",10),("right",12),
                  ("fastener",20),("fastener",24),("left",30)]]
        self.plan = dict(archive="1"*64,assemblies={"one.step":items},
                         files={k+suffix:"2"*64 for k in self.shapes for suffix in (".m3d",".step")})
        self.audit = dict(status="pass",archive=self.plan["archive"],geometry={"one.step":[
            dict(status="pass",index=n,body=8-n,part=item["part"]) for n,item in enumerate(items,1)]})
        self.printed = dict(id="P",kind="print",name="Блок",parts=["left","right"],
                            step="unit.step",sha256=digest(self.path),units=[
                            dict(indices=[1,2],orientation=dict(origin=[10,0,0],rotations=[[[0,0,1],90]])),
                            dict(indices=[3,4],orientation=dict(origin=[10,-10,0],rotations=[[[0,0,1],90]]))])
        self.buy = dict(id="B",kind="buy",name="Вставка",sku="DEMO-1",parts=["fastener"],
                        units=[dict(indices=[5]),dict(indices=[6])])
        self.make = dict(id="M",kind="make",name="Запасной <блок>",parts=["left"],units=[dict(indices=[7])])
        self.card = dict(archive=self.plan["archive"],plan_sha256="3"*64,
                         pose="one.step",positions=[self.printed,self.buy,self.make])

    def generate(self):
        spec = self.root/"composition.json"
        spec.write_text(json.dumps(self.card),encoding="utf-8")
        return bom.generate(spec,self.out,self.plan,"3"*64,self.audit,"sample.a3d",
                            list(self.shapes),self.shapes,b"type list",sheet.VERSION)

    def rejected(self):
        with self.assertRaises(sheet.ho.sd.Unverified):
            self.generate()
        self.assertFalse(self.out.exists())

    def test_multiple_units_one_print_reference(self):
        counts = self.generate()["counts"]
        self.assertEqual(counts,dict(types=3,occurrences=7,positions=3,print=2,buy=2,make=1))
        report = json.loads((self.out/"report.json").read_bytes())
        self.assertEqual([x["index"] for x in report["occurrences"]],list(range(1,8)))
        self.assertEqual([x["body"] for x in report["occurrences"]],list(range(7,0,-1)))
        self.assertEqual([x["position"] for x in report["occurrences"]],list("PPPPBBM"))
        self.assertEqual([x["unit"] for x in report["occurrences"]],[1,1,2,2,1,2,1])
        self.assertTrue(all(u["difference_mm3"]<1e-6 for u in report["positions"][0]["units"]))
        with (self.out/"purchase.csv").open(encoding="utf-8-sig",newline="") as stream:
            table = list(csv.reader(stream,delimiter=";"))
        self.assertEqual(table[1:],[["B","DEMO-1","Вставка","2"]])
        self.assertIn("&lt;блок&gt;",(self.out/"index.html").read_text("utf-8"))
        with self.assertRaises(FileExistsError):
            self.generate()

    def test_incomplete_or_reused_occurrences(self):
        for ids in ([],[1,2,1],[1,1],[True,2],[0,2],[9,2],[1,5],[1,4]):
            with self.subTest(ids=ids):
                self.printed["units"][0]["indices"]=ids
                self.rejected()
        self.printed["units"][0]["indices"]=[1,2]
        self.buy["units"].pop()
        self.rejected()

    def test_no_manual_counts_or_duplicate_sku(self):
        self.buy["qty"]=3
        self.rejected()
        self.buy.pop("qty")
        extra = dict(self.buy,id="B2",sku="demo-1",units=[self.buy["units"].pop()])
        self.card["positions"].append(extra)
        self.rejected()

    def test_no_extra_source(self):
        self.card["pose"]="other.step"
        self.rejected()
        self.card["pose"]="one.step"
        self.card["plan_sha256"]="4"*64
        self.rejected()
        self.card["plan_sha256"]="3"*64
        self.card["archive"]="5"*64
        self.rejected()

    def test_no_missing_or_wrong_print_file(self):
        for path in ("../unit.step","C:/other.step","missing.step","unit.stl"):
            self.printed["step"]=path
            self.rejected()
        self.printed["step"]="unit.step"
        cq.exporters.export(cq.Solid.makeBox(3,4,4.1,(7,0,0)),str(self.path))
        self.rejected()
        self.printed["sha256"]=digest(self.path)
        self.rejected()

    def test_wrong_pose_or_disconnected_bodies(self):
        self.printed["units"][0]["orientation"]["rotations"][0][1]=45
        self.rejected()
        self.printed["units"][0]["orientation"]["rotations"][0][1]=90
        self.plan["assemblies"]["one.step"][1]["origin"]=[2.5,0,0]
        self.rejected()

    def test_block_incomplete_audit(self):
        for status in ("unverified","fail"):
            self.audit["status"]=status
            self.rejected()
        self.audit["status"]="pass"
        self.audit["geometry"]["one.step"][3]["status"]="unverified"
        self.rejected()

    def test_reject_unsafe_csv_fields(self):
        for text in ("=1+2"," -1","@sku","+1","x\nnext",""):
            self.buy["sku"]=text
            self.rejected()


if __name__=="__main__":
    unittest.main(verbosity=2)
