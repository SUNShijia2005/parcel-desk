"""The understanding test set: generated cases, scored by what was saved. The local program must never save a wrong value."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "eval"))
import eval_understanding as ev  # noqa: E402


class UnderstandingEvalTests(unittest.TestCase):
    def test_cases_are_generated_the_same_way_every_time(self):
        self.assertEqual([c["message"] for c in ev.generate()], [c["message"] for c in ev.generate()])
        self.assertGreater(len(ev.generate()), 100)

    def test_the_program_alone_never_writes_a_wrong_value(self):
        rows = []
        for case in ev.generate():
            with patch.object(ev.model, "configured", return_value=False):
                rows.append({**case, **ev.run_case(case)})
        summary = ev.summarize(rows)["all"]
        self.assertEqual(summary["wrong_write"], 0, [r["message"] for r in rows if r["outcome"] == "wrong_write"])
        self.assertGreaterEqual(summary["correct"], 0.8)

    def test_held_out_messages_are_new(self):
        held = ev.held_out(ev.TEST1_ROWS) + ev.held_out()
        self.assertEqual(len({c["id"] for c in held}), len(held))
        self.assertEqual(len({c["message"] for c in held}), len(held))
        self.assertFalse({c["message"] for c in held} & {c["message"] for c in ev.generate()})
        for c in held: self.assertTrue(set(c["expected"]) <= set(ev.TRACKED), c["message"])

    def test_the_program_alone_never_writes_a_wrong_value_on_held_out_messages(self):
        with patch.object(ev.model, "configured", return_value=False):
            rows = [ev.run_case(c) for c in ev.held_out(ev.TEST1_ROWS)]
            current = [ev.run_case(c) for c in ev.held_out()]
        self.assertEqual([r for r in rows if r["outcome"] in ("wrong_write", "error")], [])
        # TEST2 is a measurement, not a target: it must run, but its score is reported rather than asserted.
        self.assertEqual([r for r in current if r["outcome"] == "error"], [])

    def test_scoring(self):
        self.assertTrue(ev.same("origin_province", "上海", "Shanghai"))
        self.assertTrue(ev.same("destination_city", "洛杉矶", "Los Angeles"))
        self.assertTrue(ev.same("weight_kg", 6.8, 6.8))
        self.assertFalse(ev.same("weight_kg", 8, 6))


if __name__ == "__main__":
    unittest.main()
