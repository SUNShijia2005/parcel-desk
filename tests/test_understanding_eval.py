"""The understanding test set: generated cases, scored by what was saved. The local program must never save a wrong value."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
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

    def test_scoring(self):
        self.assertTrue(ev.same("origin_province", "上海", "Shanghai"))
        self.assertTrue(ev.same("destination_city", "洛杉矶", "Los Angeles"))
        self.assertTrue(ev.same("weight_kg", 6.8, 6.8))
        self.assertFalse(ev.same("weight_kg", 8, 6))


if __name__ == "__main__":
    unittest.main()
