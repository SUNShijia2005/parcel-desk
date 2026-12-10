"""Questions the company data answers (where it ships, lost parcels, duties) and parcel details stated in new ways."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "eval"))
import simulate_users as sim  # noqa: E402
from parcel import assistant, model  # noqa: E402


def ask(message, fields=None):
    task = sim.blank(fields if fields is not None else {})
    task["_orders"] = []
    with patch.object(model, "configured", return_value=False):
        answer = assistant.chat(task, message)
    return answer, task


class CompanyAnswerTests(unittest.TestCase):
    def test_other_countries(self):
        for message in ("Do you ship to Canada?", "能寄到加拿大吗", "Can I send it to Japan?"):
            answer, _ = ask(message)
            self.assertRegex(answer["text"], r"only ship between China and the US|只做中美之间", message)
            self.assertIn("where_we_ship", str(answer.get("trace")), message)  # the trace names the guideline

    def test_alaska_hawaii_puerto_rico_by_sea(self):
        answer, _ = ask("Do you deliver to Hawaii?")
        self.assertIn("No delivery to Alaska, Hawaii or Puerto Rico", answer["text"])
        answer, _ = ask("能寄到夏威夷吗")
        self.assertIn("不送阿拉斯加、夏威夷、波多黎各", answer["text"])

    def test_lost_parcel_and_insurance_come_from_the_compensation_rules(self):
        answer, _ = ask("My package was lost, what do I do?")
        self.assertIn("CNY 20/kg", answer["text"]); self.assertIn("Talk to a person", answer["text"])
        self.assertNotIn("Four steps", answer["text"])
        answer, _ = ask("包裹丢了怎么办")
        self.assertIn("20 元/kg", answer["text"])
        answer, _ = ask("Can I add insurance?", dict(sim.LA, direction="us_cn"))
        self.assertIn("CNY 80 insurance", answer["text"])

    def test_duties(self):
        answer, _ = ask("Do I pay duties?", sim.LA)
        self.assertIn("Sea freight includes duties", answer["text"]); self.assertIn("rules don't say", answer["text"])
        answer, _ = ask("包含关税吗", sim.LA)
        self.assertIn("海运包税", answer["text"])

    def test_price_questions_still_get_prices(self):
        answer, _ = ask("How much including duties?", sim.LA)
        self.assertNotIn("Sea freight includes duties, and so does", answer["text"])


class NewWaysToStateDetailsTests(unittest.TestCase):
    def test_a_unit_after_every_number(self):
        _, task = ask("42cm x 32cm x 22cm", {k: v for k, v in sim.LA.items() if k not in ("length_cm", "width_cm", "height_cm")})
        self.assertEqual((task["fields"]["length_cm"], task["fields"]["width_cm"], task["fields"]["height_cm"]), (42, 32, 22))

    def test_a_bare_measurement_does_not_overwrite(self):
        _, task = ask("42cm x 32cm x 22cm", sim.LA)
        self.assertEqual(task["fields"]["length_cm"], sim.LA["length_cm"])

    def test_place_changes(self):
        for message, city in (("Make it go to New York instead", "New York"), ("改寄西雅图", "Seattle")):
            _, task = ask(message, sim.LA)
            self.assertEqual(task["fields"]["destination_city"], city, message)
        for message in ("Is New York cheaper instead?", "What if it went to New York instead?"):
            _, task = ask(message, sim.LA)
            self.assertEqual(task["fields"]["destination_city"], sim.LA["destination_city"], message)

    def test_corrections_and_body_weight(self):
        _, task = ask("My weight is wrong, it should be 9 kg", sim.LA)
        self.assertEqual(task["fields"]["weight_kg"], 9)
        for message in ("Is 9 kg wrong?", "Update: I lost 8 kg this year", "I weigh 60 kg"):
            _, task = ask(message, sim.LA)
            self.assertEqual(task["fields"]["weight_kg"], sim.LA["weight_kg"], message)


if __name__ == "__main__":
    unittest.main()
