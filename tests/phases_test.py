"""Analytic acceptance cases for motion 2.0. Run in the installed geometry environment."""
from pathlib import Path
import json
import math
import sys
import tempfile
import unittest
from unittest.mock import patch

KIT = Path(__file__).resolve().parents[1]/"kit"
sys.path[:0] = [str(KIT/"tools"), str(KIT/"examples")]
import motion as m
from mechanisms import generate, slide, X


class Phases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)/"data"
        generate(cls.folder)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def card(self, key="carriage"):
        return m.read_plan(self.folder/f"{key}.json")

    def check(self, card, status, budget=4096):
        result = m.analyse(card, self.folder, budget)
        self.assertEqual(result["status"], status, result["gaps"])
        self.assertFalse(result["continuous_proof"])
        for phase in result["phases"]:
            for row in phase["pairs"]:
                if "error" in row:
                    self.fail(row["error"])
        return result

    def close(self, a, b):
        self.assertLessEqual(math.dist(a, b), 1e-6)

    def test_midpoint_and_analytic_volume(self):
        phase = self.check(self.card(), "violation")["phases"][0]
        self.assertEqual([p["ids"] for p in phase["pairs"] if p["status"] == "violation"], [["shoe", "frame"]])
        row = phase["pairs"][2]
        self.assertEqual(row["coarse"], [0, 20])
        self.assertAlmostEqual(row["max_measured_mm3"], 8, delta=1e-6)
        self.assertEqual(row["minimum"]["q"], 10)
        self.close(row["minimum"]["poses"]["shoe"]["origin"], [10, 4, 0])
        for r in row["samples"]:
            dx = abs(r["q"]-10)-2
            self.assertAlmostEqual(r["volume_mm3"], 4*max(0, -dx), delta=1e-6)
            self.assertAlmostEqual(r["gap_mm"], max(0, dx), delta=1e-6)
        for events, points in ((row["contact"], (8, 12)), (row["violation"], (7.5, 12.5))):
            self.assertEqual([e["event"] for e in events], ["enter", "exit"])
            for event, q in zip(events, points):
                self.assertLessEqual(event["before"], q)
                self.assertGreaterEqual(event["after"], q)
                self.assertLessEqual(abs(event["estimate"]-q), 0.025)

    def test_unseen_obstacle(self):
        card = self.card()
        r = self.check(card, "unverified", 2)
        pair = r["phases"][0]["pairs"][2]
        self.assertEqual([s["gap_mm"] for s in pair["samples"]], [8, 8])
        self.assertEqual(pair["unresolved"], [[0, 20, "budget"]])
        self.assertEqual(pair["intervals"][0]["state"], "budget")
        card["phases"][0].update(step=1, budget=2)
        self.assertEqual(self.check(card, "unverified")["gaps"][0]["reason"], "coarse_budget")
        with self.assertRaises(ValueError):
            m.analyse(card, self.folder, 1)

    def test_order_and_return(self):
        card = self.card("return")
        phases = self.check(card, "violation")["phases"]
        self.assertEqual([p["status"] for p in phases], ["clear_samples"]*6+["violation"])
        for a, b in zip(phases, phases[1:]):
            self.assertEqual(a["end"], b["start"])
        for f in phases:
            self.assertEqual(f["fixed"], ["frame"])
            self.assertEqual(f["end"]["frame"], phases[0]["start"]["frame"])
            self.assertAlmostEqual(f["pairs"][0]["min_measured_mm"], 2, delta=1e-6)
            self.assertEqual(f["pairs"][0]["intervals"][0]["state"], "rigid_relative")
            self.assertAlmostEqual(math.dist(*(f["end"][k]["origin"] for k in ("lead", "shoe"))), 4, delta=1e-6)
        self.close(phases[3]["end"]["shoe"]["origin"], [16, 0, 6])
        self.close(phases[3]["end"]["shoe"]["axes"][0], [0, 1, 0])
        for k in card["parts"]:
            self.close(phases[-1]["end"][k]["origin"], phases[0]["start"][k]["origin"])
        self.assertEqual(phases[-1]["pairs"][2]["minimum"]["q"], -10)
        last = phases[-1]["pairs"][2]
        self.assertEqual([r["kind"] for r in last["samples"] if r["q"] in (-7.5, -12.5)], ["free", "free"])
        self.assertLess(last["first_bad"]["q"], -7.5)
        card["phases"] = [card["phases"][i] for i in [0, 1, 3, 2]]
        wrong = self.check(card, "clear_samples")
        self.close(wrong["phases"][-1]["end"]["shoe"]["origin"], [34, -18, 6])

    def test_stop_and_scoped_clearance(self):
        card = self.card("stop")
        card["pairs"][0].update(min_mm=0.5, allow_touch=False)
        rejected = self.check(card, "violation")
        self.assertEqual(rejected["phases"][0]["pairs"][0]["first_bad"]["kind"], "touch")
        card = self.card("stop")
        a, b = self.check(card, "clear_samples")["phases"]
        self.close(a["end"]["arm"]["origin"], [1, 4, 0])
        self.close(a["end"]["tip"]["origin"], [1, 7, 0])
        self.close(b["end"]["tip"]["origin"], [7, 1, 0])
        self.assertAlmostEqual(a["pairs"][2]["samples"][-1]["gap_mm"], 1, delta=1e-6)
        self.assertTrue(all(i["state"] == "bounded_free" for i in a["pairs"][2]["intervals"]))
        card["phases"][1]["overrides"] = [dict(ids=["wall", "tip"], min_mm=1.2, allow_touch=False)]
        a, b = self.check(card, "violation")["phases"]
        self.assertEqual(a["status"], "clear_samples")
        self.assertEqual(b["pairs"][2]["scope"], "phase")
        self.assertEqual(b["pairs"][2]["first_bad"]["kind"], "low")
        self.assertEqual(b["pairs"][2]["max_measured_mm3"], 0)

    def test_touch_does_not_authorize_overlap(self):
        for y, allow, status, kind in [(2, True, "clear_samples", "touch"), (2, False, "violation", "touch"),
                                        (1.75, True, "violation", "overlap"), (1.75, False, "violation", "overlap"),
                                        (2.25, False, "violation", "low"),
                                        (2.5, False, "clear_samples", "free"),
                                        (2.5-1e-8, False, "violation", "low")]:
            with self.subTest(y=y, allow=allow):
                card = self.card()
                card["parts"]["frame"]["origin"][1] = 20
                card["parts"]["shoe"]["origin"][1] = y
                card["pairs"][0].update(allow_touch=allow, min_mm=0.5 if y>2 else 0)
                row = self.check(card, status)["phases"][0]["pairs"][0]
                self.assertEqual(row["minimum"]["kind"], kind)
                self.assertAlmostEqual(row["max_measured_mm3"], 4*max(0, 2-y), delta=1e-6)

    def test_second_group_inherits_first_pose(self):
        card = self.card()
        card["groups"]["gate"] = ["frame"]
        card["phases"][0]["end"] = 4
        card["phases"].append(dict(slide("gate", X, -6), group="gate"))
        a, b = self.check(card, "violation")["phases"]
        self.assertEqual(a["status"], "clear_samples")
        self.assertEqual(b["fixed"], ["lead", "shoe"])
        self.assertEqual(b["pairs"][2]["relative_mover"], "frame")
        self.assertEqual(b["pairs"][2]["minimum"]["poses"]["shoe"]["origin"], [4, 4, 0])

    def test_world_axes_and_resolution_limit(self):
        card = self.card()
        card["parts"]["lead"]["rotations"] = [[[0, 0, 1], 90], [[1, 0, 0], 90]]
        card["phases"][0].update(axis=[2, 0, 0])
        card["parts"]["frame"]["origin"] = [10, 6.51, 0]
        # A fixed Y projection proves a 0.51 mm gap even if X samples are sparse.
        phase = self.check(card, "clear_samples", 2)["phases"][0]
        self.close(phase["end"]["lead"]["axes"][0], [0, 0, 1])
        self.close(phase["end"]["lead"]["origin"], [20, 0, 0])
        self.assertAlmostEqual(phase["pairs"][2]["intervals"][0]["lower_mm"], 0.51, delta=1e-6)
        card["parts"]["frame"]["origin"][1] = 6.5
        card["phases"][0]["resolution"] = 2
        result = self.check(card, "unverified")
        self.assertTrue(any(g["reason"] == "resolution" for g in result["gaps"]))

    def test_exclusion_and_measurement_failure(self):
        card = self.card()
        card["pairs"][2] = dict(ids=["shoe", "frame"], exclude="Проверяется отдельно")
        r = self.check(card, "unverified")
        self.assertEqual(r["gaps"][0]["detail"], "Проверяется отдельно")
        with patch.object(m, "measure", side_effect=RuntimeError("kernel")):
            r = m.analyse(self.card(), self.folder)
            self.assertEqual(r["status"], "unverified")
            self.assertEqual(len(r["gaps"]), 3)
            self.assertEqual(r["gaps"][0]["detail"], "kernel")
        card = self.card()
        card["pairs"][0] = dict(ids=["lead", "shoe"], exclude="Крепление")
        self.assertEqual(self.check(card, "violation")["gaps"][0]["reason"], "excluded")

    def test_invalid_plans(self):
        changes = [
            lambda c: c["groups"].update(extra=["unknown"]),
            lambda c: c["groups"].update(extra=["shoe"]),
            lambda c: c["phases"][0].update(start=1),
            lambda c: c["phases"][0].update(axis=[0, 0, 0]),
            lambda c: c["phases"][0].update(group="lost"),
            lambda c: c["phases"].append(c["phases"][0]),
            lambda c: c["pairs"].pop(),
            lambda c: c["pairs"].append(c["pairs"][0]),
            lambda c: c["pairs"].__setitem__(1, dict(ids=["lead", "frame"], exclude=" ")),
            lambda c: c["phases"][0].update(overrides=[dict(ids=["shoe", "oops"], exclude="test")]),
            lambda c: c["units"].update(angle="rad"),
            lambda c: c["parts"]["lead"].update(sha256="0"*64),
            lambda c: c["parts"]["shoe"].update(step="missing.step"),
            lambda c: c["parts"].pop("frame"),
        ]
        for change in changes:
            card = self.card()
            change(card)
            with self.subTest(line=change.__code__.co_firstlineno), self.assertRaises((ValueError, FileNotFoundError)):
                m.analyse(card, self.folder)

    def test_html_safe(self):
        card = self.card("stop")
        card["name"] = "</script><script>1</script>"
        out = self.folder/"html"
        m.save(self.check(card, "clear_samples"), out)
        html = (out/"report.html").read_text("utf-8")
        self.assertNotIn(card["name"], html)
        self.assertEqual(json.loads((out/"report.json").read_bytes())["plan"]["name"], card["name"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
