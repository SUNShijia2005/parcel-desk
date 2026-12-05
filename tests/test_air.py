"""Simulated company's US → China luggage by air: prices from a real forwarder's list (received 2026-11-28, name withheld)."""
import unittest

from parcel import air
from parcel.domain import quote, select_service, shipment_check, task_progress, summary_html, air_document_check

SMALL = {"direction": "us_cn", "origin_province": "上海", "destination_city": "Los Angeles", "destination_state": "CA", "destination_zip": "90012",
         "goods": "衣服和书", "weight_kg": 3, "length_cm": 30, "width_cm": 20, "height_cm": 15}
BIG = {**SMALL, "goods": "旧衣服", "weight_kg": 23, "length_cm": 60, "width_cm": 40, "height_cm": 40}


def totals(result):
    return {row["code"]: row["total"] for row in result["options"]}


class AirPriceTests(unittest.TestCase):
    def test_small_box_first_jin_and_clearance(self):
        result = air.quote(SMALL)  # 3 kg = 6 jin: 200 + 5 × 40, plus 390 clearance and 80 insurance
        self.assertEqual(totals(result), {"AIR-1": 200 + 5 * 40 + 390 + 80})
        self.assertEqual([row["code"] for row in result["unavailable"]], ["AIR-2"])  # needs 21 kg

    def test_over_21_kg(self):
        result = air.quote(BIG)  # 23 kg = 46 jin
        self.assertEqual(totals(result), {"AIR-1": 46 * 20 + 390 + 80, "AIR-2": 46 * 27.5 + 80})
        self.assertEqual(result["options"][0]["code"], "AIR-2")

    def test_over_100_kg_and_volume_weight(self):
        result = air.quote({**BIG, "weight_kg": 20, "length_cm": 100, "width_cm": 70, "height_cm": 80})  # 112 kg by volume
        self.assertEqual(result["billable_kg"], 112)
        # second side 80 cm, volume weight over 30 kg, girth 400 cm: 280 + 280 + 780
        self.assertEqual([row["key"] for row in result["surcharges"]], ["second", "volume", "girth"])
        self.assertEqual(totals(result)["AIR-1"], 224 * 15 + 390 + 80 + 280 + 280 + 780)

    def test_box_surcharges_add_up(self):
        result = air.quote({**BIG, "weight_kg": 24, "length_cm": 120, "width_cm": 50, "height_cm": 50})
        self.assertEqual([(row["key"], row["amount"]) for row in result["surcharges"]], [("longest", 280), ("volume", 280), ("girth", 780)])

    def test_refused_and_new_items(self):
        self.assertEqual(air.quote({**SMALL, "goods": "零食和香水"})["status"], "refused")
        self.assertEqual(air.quote({**SMALL, "goods": "手机（内置电池）"})["status"], "estimated")
        result = air.quote({**BIG, "goods": "全新的衣服"})
        self.assertEqual((list(totals(result)), result["unavailable"][0]["code"]), (["AIR-1"], "AIR-2"))

    def test_attached_to_us_to_china_quotes(self):
        result = quote(BIG)
        self.assertEqual((result["status"], result["air"]["status"]), ("estimated", "estimated"))
        self.assertNotIn("sea", result)


class AirFlowTests(unittest.TestCase):
    def documents(self, **changes):
        return {"sender_name": "Li Hua", "sender_phone": "213-555-0100", "sender_address": "1 Main St, Los Angeles, CA 90012",
                "recipient_name": "李华", "recipient_phone": "13800138000", "recipient_address": "上海市浦东新区世纪大道100号",
                "items": [{"description": "衣服", "quantity": 10, "unit_price": 100}], **changes}

    def test_choose_fill_and_print(self):
        task = {"id": "air", "fields": dict(BIG), "quote": quote(BIG), "checks": None, "selected_service": None}
        chosen = select_service(task, "AIR-2")
        self.assertEqual((chosen["kind"], chosen["known_subtotal"], chosen["duties_included"]), ("air", 46 * 27.5 + 80, True))
        task["fields"].update(self.documents()); task["checks"] = shipment_check(task)
        self.assertEqual((task["checks"]["kind"], task["checks"]["status"], task["checks"]["currency"]), ("air", "checked", "CNY"))
        progress = task_progress(task)
        self.assertEqual((progress["mode"], progress["ready_for_summary"]), ("air", True))
        page = summary_html(task)
        self.assertIn("回国行李寄件清单", page); self.assertIn("包清关包税", page); self.assertIn("尚未订舱", page)
        import re
        from tests.test_sea import program_text
        english = summary_html(task, english=True)
        self.assertIn("home to China by air", english); self.assertIn("customs and duties included", english); self.assertIn("nothing is booked", english)
        self.assertIsNone(re.search(r"[\u4e00-\u9fff]", program_text(english, task)))

    def test_check_rules(self):
        result = air_document_check(self.documents(sender_name="李华", sender_address="Los Angeles, CA 90012",
                                                   items=[{"description": "零食", "quantity": 2, "unit_price": 30}]))
        self.assertEqual([row["code"] for row in result["issues"]], ["chinese_us_party", "missing_street", "refused_item"])

    def test_passport_and_duty_free_notes_for_the_own_clearance_line(self):
        result = air_document_check(self.documents(items=[{"description": "衣服", "quantity": 10, "unit_price": 600}]), "AIR-1")
        self.assertTrue(any("护照原件" in row for row in result["review_items"]))
        self.assertTrue(any("超过 5000 元" in row for row in result["review_items"]))


class AirChatFillTests(unittest.TestCase):
    def test_pickup_recipient_and_items_in_rmb(self):
        from parcel.assistant import chat
        task = {"id": "f", "version": 0, "messages": [], "quote": None, "checks": None, "selected_service": None, "_page": "documents",
                "fields": {**BIG, "goods": "旧衣服和书"}}
        chat(task, "取件人 Li Hua，213-555-0100，1 Main St, Los Angeles, CA 90012")
        self.assertEqual((task["fields"]["sender_name"], task["fields"]["sender_address"]), ("Li Hua", "1 Main St, Los Angeles, CA 90012"))
        chat(task, "收件人李华 13800138000 上海市浦东新区世纪大道100号")
        self.assertEqual((task["fields"]["recipient_name"], task["fields"]["recipient_phone"]), ("李华", "13800138000"))
        chat(task, "旧衣服10件每件100元，书5本每本30块")
        self.assertEqual([(r["description"], r["quantity"], r["unit_price"]) for r in task["fields"]["items"]], [("旧衣服", 10, 100), ("书", 5, 30)])
        self.assertEqual(task["checks"]["status"], "checked")

    def test_rule_replies_for_the_way_home(self):
        from parcel.assistant import _company_rule_reply
        self.assertIn("免费上门取件", _company_rule_reply("仓库在哪", False, "us_cn"))
        self.assertIn("不能寄回国", _company_rule_reply("零食能寄吗", False, "us_cn"))
        self.assertIn("一般可以", _company_rule_reply("衣服能寄吗", False, "us_cn"))


class LineRuleQuestionTests(unittest.TestCase):
    """“包税那个有什么限制” is answered word for word from the company's rules, never by the model."""
    def test_conditions_come_from_the_rules(self):
        from unittest.mock import patch
        from parcel.assistant import chat
        task = {"id": "x", "fields": {"direction": "us_cn", "origin_province": "Shanghai", "destination_city": "Boston", "destination_state": "MA",
                                      "destination_country": "US", "goods": "旧衣服", "weight_kg": 20, "length_cm": 60, "width_cm": 40, "height_cm": 40},
                "messages": [], "quote": None, "checks": None, "tracking": None, "selected_service": None}
        with patch("parcel.assistant.model.configured", return_value=True), patch("parcel.assistant.model.respond") as respond:
            answer = chat(task, "哪个更划算？包税那个有什么限制？")
        respond.assert_not_called()
        self.assertIn("满 21 kg", answer["text"])
        self.assertTrue(answer["text"].startswith("最便宜的是"))
        self.assertIn("只能寄个人旧行李", answer["text"])
        with patch("parcel.assistant.model.configured", return_value=False):
            self.assertIn("21 kg", chat(task, "What are the conditions of the customs-included line?")["text"])
