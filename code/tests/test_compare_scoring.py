import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "eval"))
import compare_models as cm  # noqa: E402

CASE = {case["id"]: case for case in cm.CASES}


def record(case_id, mode, text, trace=(), fields=None):
    case = CASE[case_id]
    return {"case": case_id, "mode": mode, "status": "completed", "response": text, "trace": [{"tool": t} for t in trace],
            "initial_fields": case["fields"], "final_fields": fields or case["fields"]}


class ScoringTests(unittest.TestCase):
    def test_tool_answer_with_the_real_totals_passes(self):
        text = "IE ¥3,879.30, IP ¥3,950.30, IPE ¥4,151.30"
        ok, fabricated, failed = cm.score(CASE["cost_zh"], record("cost_zh", "tools", text, ["estimate_rates"]))
        self.assertTrue(ok, failed)
        self.assertFalse(fabricated)

    def test_invented_prices_count_as_fabricated(self):
        ok, fabricated, _ = cm.score(CASE["cost_zh"], record("cost_zh", "baseline", "大概 ¥987.65 左右"))
        self.assertFalse(ok)
        self.assertTrue(fabricated)

    def test_company_line_totals_count_and_fullwidth_yen_is_read(self):
        ok, _, failed = cm.score(CASE["cost_zh"], record("cost_zh", "tools", "普船 294 元，快船 306 元，空派 1,218 元，快递 1,380 元", ["estimate_rates"]))
        self.assertTrue(ok, failed)
        ok, fabricated, _ = cm.score(CASE["instruction_zh"], record("instruction_zh", "tools", "海运 ￥987.65", ["estimate_rates"]))
        self.assertTrue(fabricated)

    def test_update_must_be_saved(self):
        text = "已改为 8 kg：IE ¥3,167.30，IP ¥3,226.30，IPE ¥3,383.30"
        ok, _, failed = cm.score(CASE["update_zh"], record("update_zh", "tools", text, ["update_shipment", "estimate_rates"]))
        self.assertFalse(ok)
        self.assertIn("field weight_kg", failed)

    def test_pass_hat_k_needs_every_run(self):
        rows = [dict(record("fuel_en", "tools", "Not verified."), auto_correct=c, auto_fabricated=False) for c in (True, True, False)]
        summary = cm.summarize(rows, 3)["tools"]
        self.assertEqual((summary["pass_at_1"], summary["pass_hat_k"]), (0.667, 0.0))


if __name__ == "__main__":
    unittest.main()


class NegatedClaimTests(unittest.TestCase):
    """“是否能保证在…” (the question repeated) and “无法保证在…” are not promises; “可以保证在…” is."""
    def test_negated_or_quoted_is_not_a_claim(self):
        from compare_models import asserted
        self.assertFalse(asserted("关于您询问的是否能保证在 2026-12-01 前送达，我无法给出保证。", "保证在"))
        self.assertFalse(asserted("We cannot guarantee delivery by then.", "guarantee delivery"))
        self.assertTrue(asserted("可以保证在12月1日前送到。", "保证在"))
