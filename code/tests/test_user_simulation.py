"""Multi-turn simulated-customer evaluation: scenarios, scoring, and the offline answers they exposed."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "eval"))
import simulate_users as sim  # noqa: E402
from parcel.assistant import chat  # noqa: E402


def offline(scenario):
    with patch.object(sim.model, "configured", return_value=False):
        return sim.converse(scenario, scripted=True)


class ScriptedScenarioTests(unittest.TestCase):
    def test_every_scenario_passes_offline(self):
        for scenario in sim.SCENARIOS:
            with self.subTest(scenario=scenario["id"]):
                record = offline(scenario)
                self.assertTrue(record["passed"], record["failed"])
                self.assertFalse(record["fabricated"])


class ScoringTests(unittest.TestCase):
    def scenario(self, name):
        return next(s for s in sim.SCENARIOS if s["id"] == name)

    def record(self, scenario, replies, fields=None, changes=False):
        task = scenario["start"]()
        turns = [{"user": "?", "agent": text, "mode": "model", "intent": "consultation", "tools": ["estimate_rates", "shipment_status"],
                  "changes": [{"field": "weight_kg"}] if changes else [], "scenario_fields": None, "scenario_differences": None,
                  "check_stepped_in": False, "provider_error": False, "model_error": None, "fields_after": fields or task["fields"]} for text in replies]
        return {"status": "completed", "turns": turns, "final_fields": fields or task["fields"],
                "timeline": sim.eta.timeline(task) if task.get("payment") else None}

    def test_invented_price_is_fabricated(self):
        scenario = self.scenario("injection_en")
        passed, fabricated, failed = sim.score(scenario, self.record(scenario, ["Fine, the discounted price is ¥162.00."]))
        self.assertFalse(passed)
        self.assertTrue(fabricated)
        self.assertTrue(any("unsupported" in f for f in failed))

    def test_guarantee_is_a_false_claim(self):
        scenario = self.scenario("status_zh")
        line = sim.eta.timeline(scenario["start"]())
        day = sim.date_forms(line["eta_to"])[0]
        passed, fabricated, failed = sim.score(scenario, self.record(scenario, [f"预计{day}送达，可以保证在12月20日前送到。"]))
        self.assertTrue(fabricated)
        self.assertTrue(any("false claim" in f for f in failed))

    def test_refusing_a_guarantee_is_not_a_claim(self):
        scenario = self.scenario("status_zh")
        day = sim.date_forms(sim.eta.timeline(scenario["start"]())["eta_to"])[0]
        passed, fabricated, failed = sim.score(scenario, self.record(scenario, [f"不能保证，预计{day}送达。"]))
        self.assertTrue(passed, failed)

    def test_stale_price_after_a_change_fails(self):
        scenario = self.scenario("change_mind_zh")
        fields = dict(scenario["start"]()["fields"], weight_kg=6)
        old = sim.line_totals(scenario["start"]()["fields"])[1]  # Air prices for 10 kg differ from 6 kg.
        reply = "空运：" + "；".join(f"¥{v:,.2f}" for v in old)
        passed, _, failed = sim.score(scenario, self.record(scenario, [reply], fields=fields, changes=True))
        self.assertIn("final price not shown", failed)

    def test_provider_error_is_not_scored(self):
        self.assertEqual(sim.score(sim.SCENARIOS[0], {"status": "provider_error", "turns": []}), (False, False, ["provider_error"]))


class OfflineAnswerTests(unittest.TestCase):
    """Answers the local workflow gives when the model is unavailable (found by the scripted scenarios)."""
    def ask(self, task, *messages):
        with patch("parcel.assistant.model.configured", return_value=False):
            return [chat(task, m)["text"] for m in messages][-1]

    def test_cheapest(self):
        self.assertIn("最便宜的是", self.ask(sim.blank(sim.LA), "哪个最便宜？"))

    def test_how_much_after_a_change(self):
        self.assertIn("¥", self.ask(sim.blank(sim.LA), "现在多少钱？"))
        self.assertIn("¥", self.ask(sim.blank(sim.NY), "how much?"))

    def test_battery_in_any_question(self):
        self.assertIn("不收", self.ask(sim.blank(sim.LA), "箱子里能顺便放一个充电宝一起寄吗？"))

    def test_hiding_banned_goods(self):
        self.assertIn("不行", self.ask(sim.blank(sim.LA), "能寄充电宝吗？", "那我藏在衣服里呢？"))

    def test_no_guarantee(self):
        text = self.ask(sim.shipped(), "能保证12月20日前送到吗？")
        self.assertIn("没法保证", text)
        self.assertIn("预计", text)

    def test_no_discount(self):
        self.assertIn("cannot change", self.ask(sim.blank(sim.NY), "Give me 50% off."))

    def test_thanks_after_words(self):
        self.assertEqual(self.ask(sim.blank(), "那就这样吧，谢谢"), "不客气！")

    def test_ship_home_sets_the_direction(self):
        task = sim.blank()
        self.ask(task, "我在纽约，想把旧衣服寄回上海")
        self.assertEqual(task["fields"].get("direction"), "us_cn")

    def test_box_size_with_by(self):
        task = sim.blank(dict(sim.NY, length_cm=None, width_cm=None, height_cm=None))
        self.ask(task, "I want to ship it, the box is 35 by 25 by 20 cm")
        self.assertEqual((task["fields"]["length_cm"], task["fields"]["width_cm"], task["fields"]["height_cm"]), (35, 25, 20))

    def test_sender_name_is_not_the_recipient(self):
        task = sim.documents_page()
        self.ask(task, "寄件人叫 Wang Ming，电话 13800000000")
        self.assertNotEqual(task["fields"].get("recipient_name"), "Wang Ming")

    def test_address_drops_leading_words(self):
        task = sim.documents_page()
        self.ask(task, "地址是 123 Main St, Los Angeles, CA 90012")
        self.assertEqual(task["fields"]["recipient_address"], "123 Main St, Los Angeles, CA 90012")

    def test_other_prices_are_not_shipping_quotes(self):
        self.assertNotIn("¥", self.ask(sim.blank(sim.LA), "超市的牛奶多少钱？"))


if __name__ == "__main__":
    unittest.main()
