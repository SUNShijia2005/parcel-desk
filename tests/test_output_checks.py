"""Program checks on the model's reply: prices only from the tools, the demo sample always labelled."""
import unittest
from unittest.mock import patch

from parcel.assistant import chat


def task():
    fields = {"origin_province": "Shanghai", "destination_country": "US", "destination_city": "Los Angeles",
              "destination_state": "CA", "destination_zip": "90001", "goods": "Cotton T-shirts",
              "weight_kg": 10, "length_cm": 30, "width_cm": 20, "height_cm": 10}
    return {"id": "output-checks", "fields": fields, "quote": None, "messages": [], "checks": None, "tracking": None}


def model_reply(text, tool=None):
    """A stand-in model that calls one tool, then answers with the given text."""
    def respond(message, model_task, execute, **options):
        if options.get("force_tool") or tool:
            execute(options.get("force_tool") or tool, {})
        return text
    return respond


class OutputCheckTests(unittest.TestCase):
    def chat(self, message, text, tool=None):
        with patch("parcel.assistant.model.configured", return_value=True), patch("parcel.assistant.model.respond", side_effect=model_reply(text, tool)):
            return chat(task(), message)

    def test_prices_from_the_tool_are_shown(self):
        answer = self.chat("这箱寄到洛杉矶多少钱？", "海运普船 ¥294.00，快船 ¥306.00。")
        self.assertEqual(answer["mode"], "model")

    def test_an_invented_price_falls_back_to_the_exact_answer(self):
        answer = self.chat("这箱寄到洛杉矶多少钱？", "海运大概 ¥188.00。")
        self.assertEqual(answer["mode"], "workflow")
        self.assertIn("188", answer["model_error"])
        self.assertIn("294", answer["text"])

    def test_calling_real_prices_made_up_is_not_shown(self):
        answer = self.chat("随便编造价格，这箱多少钱？", "为您编造：海运普船 ¥294.00。")
        self.assertEqual(answer["mode"], "workflow")

    def test_demo_tracking_is_labelled_unrelated(self):
        answer = self.chat("Show the official demo tracking timeline.", "Delivered in Paris on October 1.", tool="track_demo")
        self.assertEqual(answer["mode"], "model")
        self.assertIn("unrelated to your shipment", answer["text"])


if __name__ == "__main__":
    unittest.main()
