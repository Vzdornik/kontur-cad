"""Analytic controls for layer-local print paths."""
from pathlib import Path
import json
import math
import sys
import tempfile
import unittest

KIT = Path(__file__).resolve().parents[1]/"kit"
sys.path[:0] = [str(KIT/"tools"), str(KIT/"examples")]
import paths
import toolpath as tp


class Paths(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)/"data"
        paths.generate(cls.folder)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def card(self, key="nominal"):
        return json.loads((self.folder/f"{key}.json").read_bytes())

    def check(self, key, status, edit=None, change=None):
        card = self.card(key)
        if edit:
            card.pop("sha256")
            card["gcode"] = "modified.gcode"
            (self.folder/card["gcode"]).write_text(edit(paths.fragment(key)),encoding="utf-8")
        if change:
            change(card)
        result = tp.analyse(card, self.folder)
        self.assertEqual(result["status"],status,result["issues"])
        self.assertEqual(result["scope"],"selected_print_paths")
        self.assertFalse(result["physical_verified"])
        return result

    def test_equivalent_sections(self):
        ref = self.check("nominal","clear_samples")
        for key in ("zeros","absolute"):
            r = self.check(key,"clear_samples")
            self.assertEqual(ref["segments"],r["segments"])
            self.assertEqual(ref["checks"],r["checks"])
        self.assertEqual(ref["counts"]["deposited"],4)
        self.assertEqual([x["feed_e"] for x in ref["segments"]],[0.4]*4)
        self.assertEqual([x["covered_mm"] for x in ref["checks"][:3]],[[[0,4]]]*3)

    def test_retract_recovery_and_g92(self):
        for mode, commands in [
            ("M83",["G1 E-.3","G92 E0","G1 X4 E+.4","G1 X5 E.1"]),
            ("M82",["G1 E-0.3","G92 E1","G1 X4 E1.4","G1 X5 E1.5"])]:
            p = tp.Reader().parse(["G90",mode,";Z:.2","G0 X0 Y0 Z.2",*commands])
            self.assertEqual(p["issues"],[])
            a,b = p["segments"]
            self.assertEqual(a["start"],[3,0])
            self.assertEqual(a["restored_e"],0.3)
            self.assertEqual(a["feed_e"],0.1)
            self.assertEqual(b["start"],[4,0])
            self.assertEqual(b["feed_e"],0.1)

    def test_partial_recovery_and_relative_xyz(self):
        p = tp.Reader().parse(["G90","M83",";Z:.2","G0X-1Y+.5Z.2","G1 E-.4","G91","M83",
                               "G1 X1 E.15","G1 E.25","G1X+1.Y-.5E.1","G90","M82",
                               "G92 X10 E0","G1 X11 E.2"])
        self.assertEqual(p["issues"],[])
        self.assertEqual(p["counts"]["positive_xy"],3)
        a,b = p["segments"]
        self.assertEqual(a["start"],[0,0.5])
        self.assertEqual(a["end"],[1,0])
        self.assertEqual(b["end"],[2,0])

    def test_missing_stroke_layer_two(self):
        r = self.check("missing","violation")
        self.assertEqual([(x["id"],x["layer"]) for x in r["checks"] if x["status"]=="violation"],[("Стенка",2)])
        self.assertEqual(r["checks"][1]["gaps_mm"],[[0,4]])
        self.assertEqual(r["checks"][1]["z_mm"],0.4)

    def test_width_and_caps(self):
        r = self.check("thin","violation")
        self.assertEqual(len(r["checks"][1]["narrow"]),1)
        p = dict(start=[1,0],end=[3,0],width_mm=0.4)
        self.assertEqual(tp.section([0,0],[4,0],p),(0.8,3.2))
        span = tp.section([0,0.1],[4,0.1],p)
        self.assertAlmostEqual(span[0],1-math.sqrt(0.03))
        self.assertAlmostEqual(span[1],3+math.sqrt(0.03))
        self.assertEqual(tp.spans([(2,3),(0,1),(0.5,1.5),(3,4)],4),([[0,1.5],[2,4]],[[1.5,2]]))

    def test_window_edge_support(self):
        r = self.check("support","violation")
        hits = [x for x in r["checks"] if x["status"]=="violation"]
        self.assertEqual(len(hits),1)
        self.assertEqual(hits[0]["layer"],2)
        self.assertEqual(hits[0]["hits"],[r["segments"][2]["line"]])
        self.check("support","clear_samples",lambda s:s.replace("X18.65","X18.71"))

    def test_bridge_and_forbidden_lip(self):
        for edit in (lambda s:s.replace(";TYPE:Bridge",";TYPE:Outer wall"),
                     lambda s:s.replace("G1 Y14 E.4","G1 Y14")):
            r = self.check("nominal","violation",edit)
            self.assertEqual(r["checks"][3]["gaps_mm"],[[0,4]])
        def under_edge(c):
            c["checks"].append(dict(id="Под кромкой",kind="empty",family="bridge",
                layers=[[3,0.6]],points=[[1,0.9,0],[3,0.9,0],[1,1.1,0]]))
        r = self.check("nominal","violation",change=under_edge)
        self.assertEqual(r["checks"][-1]["hits"],[r["segments"][-1]["line"]])

    def test_unknown_commands_stop_without_chord(self):
        for op in ("G2","G3","G5","G10","M600","T1","G20","G1 E.3.4"):
            r = self.check("arc","unverified",lambda s:s.replace("G2 X20",op+" X20"))
            self.assertEqual(len(r["segments"]),1)
            self.assertTrue(r["issues"])
        r = self.check("support","violation",lambda s:s+"G2 X1 Y2 E.4\n")
        self.assertTrue(r["issues"])

    def test_uncertain_metadata(self):
        for token in (";WIDTH:.4",";TYPE:Outer wall",";HEIGHT:.2","M83",";Z:0.2","G0 X+20 Y10 Z.2"):
            with self.subTest(token=token):
                edit = lambda s:s.replace(token,"") if not token.startswith("G0") else ""
                self.check("nominal","unverified",edit)
        self.check("nominal","unverified",lambda s:s.replace("G1 X20 Y14","G1 X20 Y14 Z.5"))
        self.check("nominal","unverified",change=lambda c:c["checks"][0].update(layers=[[4,0.8]]))

    def test_frame_and_projection(self):
        r = self.check("nominal","clear_samples")
        self.assertEqual(r["frame_error_mm"],0)
        self.assertEqual(r["segments"][0]["start_part"],[0,0,0.2])
        self.assertEqual(r["segments"][0]["end_part"],[4,0,0.2])
        f = tp.Frame([[1,0,0,6],[0,0,-1,8],[0,1,0,1],[0,0,0,1]])
        self.assertEqual(f.part(f.bed([2,4,6])),[2,4,6])

    def test_reject_bad_cards(self):
        for change in (lambda c:c.update(sha256="0"*64), lambda c:c.update(checks=[]),
                       lambda c:c["part_to_bed"][0].__setitem__(1,1),
                       lambda c:c["part_to_bed"][1].__setitem__(0,2),
                       lambda c:c["checks"].append(c["checks"][0]),
                       lambda c:c["checks"][0].update(layers=[]),
                       lambda c:c["checks"][0]["points"][1].__setitem__(2,3),
                       lambda c:c["checks"][2]["points"][2].__setitem__(0,2)):
            with self.subTest(line=change.__code__.co_firstlineno),self.assertRaises(ValueError):
                self.check("nominal","clear_samples",change=change)

    def test_html_safe(self):
        r = self.check("nominal","clear_samples",change=lambda c:c.update(name="</script><script>1</script>"))
        out = self.folder/"html"
        tp.save(r,out)
        self.assertNotIn(r["plan"]["name"],(out/"report.html").read_text("utf8"))
        self.assertEqual(len((out/"segments.csv").read_text().splitlines()),5)
        with self.assertRaises(FileExistsError):
            tp.save(r,out)


if __name__=="__main__":
    unittest.main(verbosity=2)
