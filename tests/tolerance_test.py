"""Independent checks for the finite-grid tolerance command."""
from pathlib import Path
import math
import sys
import tempfile
import unittest
from unittest.mock import patch

KIT = Path(__file__).resolve().parents[1]/"kit"
sys.path[:0] = [str(KIT/"tools"), str(KIT/"examples")]
import deviations
import tolerance as t


class Tolerance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)/"data"
        deviations.generate(cls.folder)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def card(self, key="combined"):
        return t.read_plan(self.folder/f"{key}.json")

    def check(self, card, status, limit=4096):
        result = t.analyse(card, self.folder, limit)
        self.assertEqual(result["status"], status, result["gaps"])
        self.assertFalse(result["continuous_proof"])
        return result

    def close(self, actual, expected):
        self.assertAlmostEqual(actual, expected, delta=1e-6)

    def test_combinations_against_formula(self):
        r = self.check(self.card(), "violation")
        self.assertEqual(r["coverage"]["checked"], 4)
        self.assertEqual(r["gaps"], [])
        self.assertEqual([x["status"] for x in r["cases"]], ["clear_samples"]*3+["violation"])
        for x in r["cases"]:
            a, b = x["values"]["a"], x["values"]["b"]
            signed = 1-a-b
            p = x["pairs"][0]
            self.close(x["poses"]["A"]["origin"][0], a)
            self.close(x["poses"]["B"]["origin"][0], 11-b)
            self.close(p["geometry"]["gap_mm"], max(0, signed))
            self.close(p["geometry"]["volume_mm3"], 8*max(0, -signed))
            self.close(p["margin_mm"], max(0, signed)-0.3)
            self.assertEqual(len(p["geometry"]["closest_mm"]), 2)
        hit = r["extrema"]["max_overlap_mm3"]
        self.assertEqual(hit["values"], dict(a=0.6, b=0.5))
        self.assertEqual(hit["ids"], ["A", "B"])
        self.close(hit["value"], 0.8)

    def test_allowed_table(self):
        r = self.check(self.card("interlock"), "clear_samples")
        self.assertEqual(r["coverage"], dict(product=4, permitted=3, excluded=1, checked=3, unchecked=0, limit=4096))
        self.close(r["extrema"]["min_margin_mm"]["value"], 0.1)
        self.assertEqual(r["extrema"]["min_margin_mm"]["values"], dict(a=0.6, b=0))

    def test_dependent_targets(self):
        c = self.card()
        c["factors"].pop()
        c["factors"][0]["effects"].append(deviations.shift("B"))
        c["factors"][0]["values"] = [5, 0, -3]
        r = self.check(c, "clear_samples")
        self.assertEqual(r["cases"][0]["values"]["a"], 0)
        for x in r["cases"]:
            self.close(x["pairs"][0]["geometry"]["gap_mm"], 1)
        c["factors"][0]["effects"][1]["gain"] = -1
        self.check(c, "violation")

    def test_budget_not_overlap(self):
        c = self.card()
        c["factors"].pop()
        c["factors"][0]["values"] = [0, 0.75]
        p = self.check(c, "violation")["cases"][1]["pairs"][0]
        self.assertEqual(p["findings"], ["budget_shortfall"])
        self.close(p["margin_mm"], -0.05)
        self.assertEqual(p["geometry"]["kind"], "free")
        self.assertEqual(p["geometry"]["volume_mm3"], 0)
        c["factors"][0]["values"] = [0, 0.7]
        self.check(c, "clear_samples")

    def test_touch_permission(self):
        c = self.card()
        c["factors"].pop()
        c["factors"][0]["values"] = [0, 1]
        rule = c["pairs"][0]
        rule.update(min_mm=0, allow_touch=True)
        rule["closure"]["mm"] = rule["uncertainty"]["mm"] = 0
        self.check(c, "clear_samples")
        rule["allow_touch"] = False
        self.check(c, "violation")
        rule["allow_touch"] = True
        c["factors"][0]["values"].append(1.05)
        self.check(c, "violation")

    def test_missing_data_and_finding_priority(self):
        for key in ["closure", "uncertainty"]:
            for bad in [None, {}, dict(id="x", source="test", mm=None), dict(mm=0.02, id="missing_source")]:
                c = self.card("interlock")
                c["pairs"][0][key] = bad
                r = self.check(c, "unverified")
                self.assertNotIn("min_margin_mm", r["extrema"])
                self.assertEqual(len(r["gaps"]), 3)
        c = self.card()
        del c["pairs"][0]["uncertainty"]
        r = self.check(c, "violation")
        self.assertEqual(len(r["gaps"]), 4)
        self.assertIn("max_overlap_mm3", r["extrema"])

    def test_reading_is_a_separate_budget(self):
        c = self.card("observed")
        r = self.check(c, "clear_samples")
        measured = r["extrema"]["min_observed_margin_mm"]
        self.assertEqual(measured["observation"], "bench-01")
        self.assertEqual(measured["values"], dict(a=0.6, b=0))
        self.close(measured["value"], 0.03)
        self.close(r["extrema"]["min_margin_mm"]["value"], 0.1)
        c["observations"][0]["gap_mm"] = 0.26
        r = self.check(c, "violation")
        self.close(r["extrema"]["min_observed_margin_mm"]["value"], -0.03)
        self.assertEqual(r["cases"][1]["pairs"][0]["findings"], ["observation_shortfall:bench-01"])
        c["observations"][0]["source"] = ""
        self.assertNotIn("min_observed_margin_mm", self.check(c, "unverified")["extrema"])
        for key in ["gap_mm", "uncertainty_mm", "source"]:
            c = self.card("observed")
            c["observations"][0][key] = ""
            self.check(c, "unverified")

    def test_limit_and_measurement_error(self):
        r = self.check(self.card(), "unverified", 3)
        self.assertEqual(r["coverage"]["unchecked"], 1)
        self.assertEqual(r["gaps"][0]["first_unchecked"], 3)
        r = self.check(self.card("observed"), "unverified", 1)
        self.assertEqual(r["gaps"][0]["observations"], ["bench-01"])
        with patch.object(t.m, "measure", side_effect=RuntimeError("kernel")):
            r = self.check(self.card(), "unverified")
            self.assertEqual(r["extrema"], {})
            self.assertIn("kernel", r["gaps"][0]["missing"][0])

    def test_hidden_rotation(self):
        self.check(self.card("ends"), "clear_samples")
        r = self.check(self.card("middle"), "violation")
        hit = r["extrema"]["max_overlap_mm3"]
        self.assertEqual(hit["values"], dict(angle=45))
        # Two concentric squares. Cut four right triangles, then multiply by height.
        self.close(hit["value"], 2*(4-2*(2-math.sqrt(2))**2))
        self.close(math.dist(*[p["origin"] for p in r["cases"][1]["poses"].values()]), 0)

    def test_multiple_pairs_and_distinct_worst_cases(self):
        c = self.card()
        c["parts"]["C"] = dict(c["parts"]["A"], origin=[-11, 0, 0])
        c["factors"][0]["values"].append(-0.75)
        for ids in (["C", "A"], ["C", "B"]):
            c["pairs"].append(dict(c["pairs"][0], ids=ids, min_mm=0.8))
        r = self.check(c, "violation")
        self.assertTrue(all(len(row["pairs"]) == 3 for row in r["cases"]))
        self.assertEqual(r["extrema"]["max_overlap_mm3"]["ids"], ["A", "B"])
        self.assertEqual(r["extrema"]["min_margin_mm"]["ids"], ["C", "A"])
        self.close(r["extrema"]["min_margin_mm"]["value"], -0.65)

    def test_shape_zero_and_mismatch(self):
        c = self.card("forms")
        r = self.check(c, "violation")
        self.close(r["variants"][0]["zero_difference_mm3"], 0)
        self.close(r["extrema"]["max_overlap_mm3"]["value"], 1.6)
        c["factors"][0]["effects"][0]["variants"].reverse()
        with self.assertRaisesRegex(ValueError, "Нулевая форма"):
            t.analyse(c, self.folder)

    def test_reject_invalid_cards(self):
        changes = [
            lambda c: c["pairs"][0]["closure"].update(id="a"),
            lambda c: c["pairs"][0]["uncertainty"].update(id="offset"),
            lambda c: c["pairs"][0]["closure"].update(mm=-1),
            lambda c: c["parts"]["A"].update(sha256="0"*64),
            lambda c: c["factors"][0].update(values=[0.6]),
            lambda c: c["factors"][0].update(values=[0, False]),
            lambda c: c["factors"][0].update(source=""),
            lambda c: c["factors"][0].update(id="b"),
            lambda c: c["factors"][0]["effects"].append(deviations.shift("A")),
            lambda c: c["factors"][0]["effects"][0].update(part="unknown"),
            lambda c: c["permitted"]["rows"].append(dict(a=0, b=0)),
            lambda c: c["permitted"]["rows"].pop(0),
            lambda c: c["permitted"]["rows"][1].update(a=1),
            lambda c: c["permitted"]["rows"][1].pop("a"),
            lambda c: c["permitted"].update(reason=""),
            lambda c: c["observations"][0].update(values=dict(a=0.6, b=0.5)),
            lambda c: c["observations"].append(c["observations"][0]),
            lambda c: c["observations"][0].update(uncertainty_mm=-0.1),
            lambda c: c["pairs"].pop(),
        ]
        for change in changes:
            c = self.card("observed")
            change(c)
            with self.subTest(line=change.__code__.co_firstlineno), self.assertRaises(ValueError):
                t.analyse(c, self.folder)
        with self.assertRaises(ValueError):
            t.analyse(self.card(), self.folder, 0)

    def test_html_escape_and_output_protection(self):
        c = self.card()
        c["name"] = "</script><script>1</script>"
        out = self.folder/"html"
        result = self.check(c, "violation")
        t.save(result, out)
        self.assertNotIn(c["name"], (out/"report.html").read_text("utf8"))
        with self.assertRaises(FileExistsError):
            t.save(result, out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
