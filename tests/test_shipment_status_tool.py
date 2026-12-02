"""The agent's shipment_status tool: where the customer's own parcel is and when it should arrive."""
import unittest
from unittest.mock import patch

from parcel import eta
from parcel.assistant import chat


def shipment(paid=True, shipped=False, line=True):
    task = {"id": "status-tool", "fields": {"direction": "cn_us", "origin_province": "杭州", "destination_city": "Seattle", "goods": "衣服",
                                             "weight_kg": 8, "length_cm": 40, "width_cm": 30, "height_cm": 30},
            "messages": [], "quote": None, "checks": None, "tracking": None,
            "selected_service": {"service": "STD-G", "kind": "sea", "name": "海运普船普货", "name_en": "Standard ship, general goods",
                                 "by_air": False, "known_subtotal": 294.0} if line else None}
    if paid:
        task["payment"] = {"status": "settled", "deposit": {"amount": 294.0, "paid_at": "2026-12-01T17:00:00+00:00"},
                           "weighed": {"total": 294.0, "at": "2026-12-03T17:00:00+00:00"}}
    if shipped: eta.advance(task, "departed")
    return task


class ShipmentStatusToolTests(unittest.TestCase):
    def ask(self, task, message):
        with patch("parcel.assistant.model.configured", return_value=False):
            return chat(task, message)

    def test_where_is_it_answers_from_the_timeline(self):
        answer = self.ask(shipment(shipped=True), "我的包裹到哪了？")
        self.assertEqual([row["tool"] for row in answer["trace"]], ["shipment_status"])
        self.assertIn("装船发出", answer["text"])
        self.assertIn("预计", answer["text"])

    def test_before_payment_the_estimate_counts_from_today(self):
        task = shipment(paid=False)
        answer = self.ask(task, "什么时候能到？")
        self.assertIn("按今天付款算", answer["text"])
        self.assertIn("还没付款", answer["text"])

    def test_without_a_line_it_says_so(self):
        answer = self.ask(shipment(paid=False, line=False), "什么时候能到？")
        self.assertNotIn("shipment_status", [row["tool"] for row in answer["trace"]])

    def test_english_question(self):
        answer = self.ask(shipment(shipped=True), "When will my parcel arrive?")
        self.assertIn("Estimated delivery", answer["text"])

    def test_model_must_read_the_status(self):
        with patch("parcel.assistant.model.configured", return_value=True), \
             patch("parcel.assistant.model.respond", side_effect=lambda message, task, execute, **o: (execute(o["force_tool"], {}), "已经装船发出了。")[1]):
            answer = chat(shipment(shipped=True), "我的包裹到哪了？")
        self.assertEqual(answer["mode"], "model")
        self.assertEqual(answer["trace"][0]["tool"], "shipment_status")


if __name__ == "__main__":
    unittest.main()
