"""The model may save values the program did not recognise, but only values found in the customer's own message."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "eval"))
import simulate_users as sim  # noqa: E402
from parcel.assistant import chat  # noqa: E402


def model_saves(task, message, values):
    """Run one turn in which the (mocked) model calls update_shipment with these values."""
    seen = {}
    def respond(message, model_task, execute, **options):
        try: seen["result"] = execute("update_shipment", values)
        except Exception as error: seen["error"] = str(error)
        execute("estimate_rates", {})  # as the real model must when the turn asks for a price
        return "OK."
    with patch("parcel.assistant.model.configured", return_value=True), patch("parcel.assistant.model.respond", side_effect=respond):
        answer = chat(task, message)
    return answer, seen


class GroundedWriteTests(unittest.TestCase):
    def test_a_correction_the_program_missed_is_saved(self):
        task = sim.blank(sim.LA)
        model_saves(task, "不对，是12公斤", {"weight_kg": 12})
        self.assertEqual(task["fields"]["weight_kg"], 12)

    def test_a_value_not_in_the_message_is_not_saved(self):
        task = sim.blank(sim.LA)
        answer, seen = model_saves(task, "不对，是12公斤", {"weight_kg": 15})
        self.assertEqual(task["fields"]["weight_kg"], 10)
        self.assertIn("找不到", seen["error"])

    def test_units_are_converted_before_checking(self):
        task = sim.blank(sim.LA)
        model_saves(task, "I re-weighed it, 22 pounds", {"weight_kg": 9.98})
        self.assertAlmostEqual(task["fields"]["weight_kg"], 9.98)
        model_saves(task, "it's 16 by 12 by 8 inches", {"length_cm": 40.64, "width_cm": 30.48, "height_cm": 20.32})
        self.assertAlmostEqual(task["fields"]["length_cm"], 40.64)

    def test_only_grounded_values_of_a_mixed_call_are_saved(self):
        task = sim.blank(sim.LA)
        answer, seen = model_saves(task, "Sorry, it's actually 12 kg", {"weight_kg": 12, "destination_zip": "10001"})
        self.assertEqual(task["fields"]["weight_kg"], 12)
        self.assertNotEqual(task["fields"].get("destination_zip"), "10001")
        self.assertEqual(seen["result"]["not_saved"], ["destination_zip"])

    def test_a_question_describing_the_shipment_is_saved(self):
        task = sim.blank()
        model_saves(task, "长沙发一箱化妆品到波士顿多少钱", {"origin_province": "长沙", "destination_city": "Boston", "goods": "化妆品"})
        self.assertEqual((task["fields"]["origin_province"], task["fields"]["destination_city"], task["fields"]["goods"]), ("长沙", "Boston", "化妆品"))

    def test_a_general_question_saves_nothing(self):
        task = sim.blank(sim.LA)
        model_saves(task, "休斯顿能寄吗？", {"destination_city": "Houston"})
        self.assertEqual(task["fields"]["destination_city"], "Los Angeles")

    def test_what_ifs_and_negations_save_nothing(self):
        for message in ["如果是15公斤要多少钱？", "不要把重量改成15公斤", "What if it were 15 kg?"]:
            with self.subTest(message=message):
                task = sim.blank(sim.LA)
                model_saves(task, message, {"weight_kg": 15})
                self.assertEqual(task["fields"]["weight_kg"], 10)


if __name__ == "__main__":
    unittest.main()
