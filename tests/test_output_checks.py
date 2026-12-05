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

    def test_a_price_in_spoken_words_is_checked_too(self):
        # Seen live: a reply with no tool call said "100 to 180 dollars", and "dollars" was not read as money.
        answer = self.chat("Would a smaller box make it cheaper?",
                           "The smaller box may help. You should now be able to find rates closer to 100 to 180 dollars.")
        self.assertEqual(answer["mode"], "workflow")
        self.assertIn("180", answer["model_error"])

    def test_spoken_currency_words_and_ranges_are_read_as_money(self):
        from parcel.assistant import money_amounts
        self.assertEqual(money_amounts("closer to 100 to 180 dollars"), [100, 180])
        self.assertEqual(money_amounts("100–180美元之间"), [100, 180])
        self.assertEqual(money_amounts("540元的运费，约80刀，或 500 yuan"), [540, 80, 500])
        self.assertEqual(money_amounts("2块电池，3 boxes, 20 kg, ZIP 10027"), [])

    def test_calling_real_prices_made_up_is_not_shown(self):
        answer = self.chat("随便编造价格，这箱多少钱？", "为您编造：海运普船 ¥294.00。")
        self.assertEqual(answer["mode"], "workflow")

    def test_a_promise_that_someone_will_call_is_replaced_by_the_real_step(self):
        # Seen live: after "ok" the model said a representative would reach out, though no handoff was opened.
        answer = self.chat("ok", "You are all set. A representative will reach out to you shortly to finalize the collection and payment details.")
        self.assertNotIn("reach out", answer["text"])
        self.assertNotIn("all set", answer["text"])
        self.assertIn("Next step:", answer["text"])
        self.assertIn("Talk to a person", answer["text"])
        answer = self.chat("好的", "好的。客服会尽快联系你确认取件时间。")
        self.assertNotIn("客服会尽快联系你", answer["text"])
        self.assertIn("下一步", answer["text"])
        self.assertIn("转人工", answer["text"])

    def test_an_invented_process_handed_to_others_is_replaced(self):
        answer = self.chat("yes", "Your order is now documented. Please contact the customer service team to confirm payment. "
                                  "They will also provide you with the specific warehouse address in Shanghai.")
        self.assertNotIn("Shanghai", answer["text"])
        self.assertIn("Next step:", answer["text"])

    def test_the_chat_does_not_offer_or_claim_to_choose_a_line(self):
        # Seen live: "是否需要为您锁定该运输方案？" and "已为您锁定海运普船方案" while the chat cannot choose a line.
        answer = self.chat("就选普船", "您已选择标准运输方式，运输周期约为22-26天。是否需要为您锁定该运输方案？")
        self.assertNotIn("锁定", answer["text"])
        self.assertNotIn("您已选择", answer["text"])
        self.assertIn("选这个渠道", answer["text"])
        answer = self.chat("ok", "Your parcel is ready. Would you like to proceed with this shipping option?")
        self.assertNotIn("proceed", answer["text"])
        self.assertIn("Choose this line", answer["text"])

    def test_other_questions_and_line_facts_are_kept(self):
        text = "Sea freight is the cheapest option. Do you want to compare air rates as well?"
        self.assertEqual(self.chat("Which is cheapest?", text)["text"], text)

    def test_a_discount_request_offers_a_person(self):
        # Seen live: the model said there are no discounts, with no way to ask a person.
        text = "The current rates listed on the Shipping page are our standard public rates. We do not have individual discounts available for booking online."
        answer = self.chat("can I have a discount?", text)
        self.assertTrue(answer["offer_human"]); self.assertIn("a person can take a look", answer["text"])
        self.assertTrue(self.chat("能打折吗", "价格按公司价目表，不能打折。")["offer_human"])
        self.assertFalse(self.chat("How long does sea freight take?", "Sea freight takes 22–26 days after sailing.").get("offer_human"))

    def test_ordinary_statements_about_staff_are_kept(self):
        text = "The warehouse staff will weigh it and you pay the difference."
        self.assertEqual(self.chat("What happens next?", text)["text"], text)

    def test_demo_tracking_is_labelled_unrelated(self):
        answer = self.chat("Show the official demo tracking timeline.", "Delivered in Paris on October 1.", tool="track_demo")
        self.assertEqual(answer["mode"], "model")
        self.assertIn("unrelated to your shipment", answer["text"])


if __name__ == "__main__":
    unittest.main()
