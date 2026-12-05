"""Simulated company's US sea freight: prices read off a real forwarder's price list (received 2026-11-27, name withheld)."""
import unittest

from parcel import sea
from parcel.domain import quote

BOX = {"destination_city": "Boston", "destination_state": "MA", "goods": "衣服", "weight_kg": 15,
       "length_cm": 50, "width_cm": 40, "height_cm": 30}


def prices(result):
    return {o["code"]: o["total"] for o in result["options"]}



def program_text(page, task):
    """The page with every value the customer typed taken out, so only the program's own words are left."""
    fields = task["fields"]
    typed = [str(v) for v in fields.values() if isinstance(v, (str, int, float))] + [str(i.get("description")) for i in fields.get("items") or []]
    for value in sorted(typed, key=len, reverse=True):
        if value: page = page.replace(value, "")
    return page

class SeaPriceTests(unittest.TestCase):
    def test_price_list_cells(self):
        rows = {c["code"]: c["tiers"] for c in sea.SEA["channels"]}
        self.assertEqual((rows["ZIM-G"][0]["east"], rows["ZIM-S"][2]["west"], rows["STD-G"][1]["central"], rows["STD-S"][0]["east"]),
                         (28, 28.5, 25, 35.5))

    def test_general_goods_to_boston(self):
        result = sea.quote(BOX)
        self.assertEqual((result["zone"], result["goods_class"]), ("east", "general"))
        self.assertEqual(prices(result), {"STD-G": 15 * 27, "ZIM-G": 15 * 28})

    def test_snacks_make_the_box_sensitive(self):
        result = sea.quote({**BOX, "goods": "几件衣服，还有点零食和一瓶面霜"})
        self.assertEqual(prices(result), {"STD-S": 15 * 35.5, "ZIM-S": 15 * 37.5})
        self.assertIn("mixed_sensitive", result["rules_applied"])

    def test_small_parcels_pay_twelve_kilos(self):
        result = sea.quote({**BOX, "weight_kg": 3, "length_cm": 30, "width_cm": 20, "height_cm": 15})
        self.assertEqual((result["charged_kg"], prices(result)["STD-G"]), (12, 12 * 27))
        self.assertIn("min_12kg", result["rules_applied"])

    def test_zones_and_tiers(self):
        west = sea.quote({**BOX, "destination_city": "Los Angeles", "destination_state": "CA", "destination_zip": "90012"})
        self.assertEqual(prices(west)["STD-G"], 15 * 24.5)
        chicago = sea.quote({**BOX, "destination_city": "Chicago", "destination_state": "IL", "weight_kg": 25})
        self.assertEqual((chicago["zone"], prices(chicago)["ZIM-G"]), ("central", 25 * 26))
        heavy = sea.quote({**BOX, "weight_kg": 120, "length_cm": 60, "width_cm": 50, "height_cm": 40})
        self.assertEqual(prices(heavy)["STD-G"], 120 * 25)

    def test_volume_weight_and_size_surcharges(self):
        long_box = sea.quote({**BOX, "length_cm": 130, "width_cm": 40, "height_cm": 30})  # 26 kg by volume
        self.assertEqual(long_box["charged_kg"], 26)
        self.assertEqual([s["key"] for s in long_box["surcharges"]], ["longest", "girth"])
        self.assertEqual(prices(long_box)["STD-G"], 26 * 26 + 360)

    def test_refused_unserved_and_oversize(self):
        self.assertEqual(sea.quote({**BOX, "goods": "充电宝"})["status"], "refused")
        self.assertEqual(sea.quote({**BOX, "goods": "手机（内置电池）"})["status"], "estimated")
        self.assertEqual(sea.quote({**BOX, "destination_city": "Honolulu", "destination_state": "HI"})["status"], "not_served")
        self.assertEqual(sea.quote({**BOX, "length_cm": 250})["status"], "ask")

    def test_rates_lead_with_sea_and_keep_fedex(self):
        result = quote({**BOX, "origin_province": "上海", "destination_country": "US"})
        self.assertEqual(result["sea"]["status"], "estimated")
        self.assertEqual(result["status"], "estimated")  # FedEx reference still priced

    def test_us_to_china_has_no_sea(self):
        result = quote({**BOX, "direction": "us_cn", "origin_province": "成都", "declared_value_usd": 50})
        self.assertNotIn("sea", result)


if __name__ == "__main__":
    unittest.main()


class SeaAnswerTests(unittest.TestCase):
    def test_plain_answer_leads_with_sea(self):
        from parcel.assistant import _quote_text
        result = quote({**BOX, "origin_province": "上海", "destination_country": "US", "weight_kg": 3, "length_cm": 30, "width_cm": 20, "height_cm": 15})
        text = _quote_text(result, False)
        self.assertTrue(text.startswith("蓝海集运海运（包税）"))
        self.assertIn("海运普船普货 ¥324.00", text)
        self.assertIn("不足 12 kg 按 12 kg 收", text)
        self.assertIn("FedEx 参考价", text)


class ParcelQuestionTests(unittest.TestCase):
    def test_this_box_price_question_prices_the_saved_parcel(self):
        from unittest.mock import patch
        from parcel.assistant import chat
        task = {"id": "t", "version": 0, "messages": [], "quote": None, "checks": None, "tracking": None, "selected_service": None,
                "fields": {**BOX, "origin_province": "上海", "destination_country": "US"}}
        seen = {}
        def respond(message, model_task, execute, force_tool=None, **kwargs):
            seen["force_tool"] = force_tool
            execute("estimate_rates", {})
            return "ok"
        with patch("parcel.assistant.model.configured", return_value=True), patch("parcel.assistant.model.respond", side_effect=respond):
            chat(task, "这箱多少钱？多久能到？")
        self.assertEqual(seen["force_tool"], "estimate_rates")


class CompanyRuleReplyTests(unittest.TestCase):
    """Warehouse and "can I ship X" questions are answered from the company's rules, not by the model."""

    def reply(self, message):
        from parcel.assistant import _company_rule_reply
        return _company_rule_reply(message, False)

    def test_warehouse_address_comes_from_the_price_list(self):
        answer = self.reply("你们仓库地址在哪？")
        self.assertIn(sea.WAREHOUSE["address_zh"], answer); self.assertIn("快递单号", answer)

    def test_process_question_gets_the_sites_real_steps(self):
        from unittest.mock import patch
        from parcel.assistant import chat
        task = {"id": "t", "version": 0, "messages": [], "fields": {}, "quote": None, "checks": None, "tracking": None, "selected_service": None}
        with patch("parcel.assistant.model.configured", return_value=True), patch("parcel.assistant.model.respond") as respond:
            answer = chat(task, "我要寄东西流程是什么")
        respond.assert_not_called()
        self.assertTrue(answer["text"].startswith("寄美国一共 4 步")); self.assertNotIn("生成单号", answer["text"])
        self.assertIn("转人工", self.reply_home("寄回国流程是什么"))

    def reply_home(self, message):
        from parcel.assistant import _company_rule_reply
        return _company_rule_reply(message, False, "us_cn")

    def test_courier_number_before_sending(self):
        from parcel.assistant import _company_rule_reply
        answer = _company_rule_reply("寄往仓库的国内快递单号。 我这个还没有怎么填呀", False)
        self.assertTrue(answer.startswith("还没寄就先空着")); self.assertIn("收件人写“Parcel Desk”", answer)

    def test_goods_questions_follow_the_price_list(self):
        self.assertTrue(self.reply("充电宝可以海运吗？").startswith("充电宝海运不收"))
        self.assertIn("敏货", self.reply("老干妈能寄吗"))
        self.assertIn("按普货寄", self.reply("衣服可以寄吗"))
        self.assertIsNone(self.reply("超市的牛奶多少钱？"))

    def test_the_model_is_not_asked(self):
        from unittest.mock import patch
        from parcel.assistant import chat
        task = {"id": "t", "version": 0, "messages": [], "fields": {}, "quote": None, "checks": None, "tracking": None, "selected_service": None}
        with patch("parcel.assistant.model.configured", return_value=True), patch("parcel.assistant.model.respond") as respond:
            answer = chat(task, "你们仓库地址在哪？")
        respond.assert_not_called()
        self.assertIn(sea.WAREHOUSE["address_zh"], answer["text"])


class KnownFieldTests(unittest.TestCase):
    """The assistant must not ask for the weight or box size the saved parcel already has."""

    def test_requests_for_known_details_are_removed(self):
        from parcel.assistant import _drop_known_field_requests as drop
        self.assertEqual(drop("具体费用受偏远地区附加费影响，建议提供详细尺寸以获取最终报价。", BOX), "具体费用受偏远地区附加费影响。")
        self.assertEqual(drop("海运普船 ¥405。请告诉我包裹的重量和尺寸，我帮你算得更准。", BOX), "海运普船 ¥405。")
        self.assertEqual(drop("Sea ¥405. Please share the box dimensions for a final quote. Duties are included.", BOX),
                         "Sea ¥405. Duties are included.")

    def test_kept_when_the_detail_is_really_missing(self):
        from parcel.assistant import _drop_known_field_requests as drop
        self.assertEqual(drop("请提供尺寸。", {"weight_kg": 3}), "请提供尺寸。")

    def test_model_answers_are_cleaned(self):
        from unittest.mock import patch
        from parcel.assistant import chat
        task = {"id": "t", "version": 0, "messages": [], "quote": None, "checks": None, "tracking": None, "selected_service": None,
                "fields": {**BOX, "origin_province": "上海", "destination_country": "US"}}
        def respond(message, model_task, execute, force_tool=None, **kwargs):
            execute("estimate_rates", {})
            return "海运普船 ¥405（开船后 22–26 天提取）。建议提供详细尺寸以获取最终报价。"
        with patch("parcel.assistant.model.configured", return_value=True), patch("parcel.assistant.model.respond", side_effect=respond):
            answer = chat(task, "这箱多少钱？")
        self.assertEqual(answer["text"], "海运普船 ¥405（开船后 22–26 天提取）。")


class SeaShippingFlowTests(unittest.TestCase):
    """China → US: choose a sea line, give the US recipient and items, then print the sea checklist."""
    def task(self, **changes):
        from parcel.domain import quote as full_quote
        fields = {**BOX, "origin_province": "上海", "destination_zip": "02110", **changes}
        return {"id": "sea-flow", "fields": fields, "quote": full_quote(fields), "checks": None, "selected_service": None}

    def documents(self, **changes):
        return {"sender_name": "张三", "sender_phone": "+86 13800000000", "sender_address": "上海市浦东新区示例路 88 号", "recipient_name": "John Smith", "recipient_phone": "617-555-0100",
                "recipient_address": "1 Main St, Boston, MA 02110",
                "items": [{"description": "Cotton T-shirt", "quantity": 5, "unit_price": 8}], **changes}

    def test_choose_a_sea_line(self):
        from parcel.domain import select_service, task_progress
        task = self.task()
        self.assertEqual(task_progress(task)["mode"], "sea")
        chosen = select_service(task, "STD-G")
        self.assertEqual((chosen["kind"], chosen["known_subtotal"], chosen["currency"]), ("sea", 15 * 27, "CNY"))
        progress = task_progress(task)
        self.assertEqual((progress["steps"][1]["status"], progress["next_view"]), ("complete", "documents"))

    def test_line_must_be_in_the_current_quote(self):
        from parcel.domain import select_service, ValidationError
        with self.assertRaises(ValidationError): select_service(self.task(), "ZIM-S")  # clothes are general goods
        with self.assertRaises(ValidationError): select_service(self.task(goods="电池"), "STD-G")  # refused goods have no lines

    def test_sender_in_china_is_required_and_can_be_chinese(self):
        from parcel.domain import sea_document_check
        codes = [row["code"] for row in sea_document_check(self.documents(sender_name="", sender_phone=""))["issues"]]
        self.assertEqual(codes, ["missing_sender_name", "missing_sender_phone"])
        self.assertEqual(sea_document_check(self.documents())["issues"], [])  # 张三 and a Chinese address are fine

    def test_assistant_fills_the_sender_in_china(self):
        from parcel.fill import document_fill
        task = {"fields": {**BOX, "origin_province": "上海"}}
        patch = document_fill("寄件人张三，13800000000，上海市浦东新区示例路 88 号", task, "sea")["patch"]
        self.assertEqual((patch["sender_name"], patch["sender_phone"]), ("张三", "13800000000"))
        self.assertNotIn("recipient_name", patch)

    def test_sea_check_needs_sender_recipient_and_items(self):
        from parcel.domain import sea_document_check
        result = sea_document_check(self.documents())
        self.assertEqual((result["status"], result["calculated_total"], result["currency"]), ("checked", 40, "USD"))
        self.assertIn("寄出后填上国内快递单号", result["review_items"])
        result = sea_document_check(self.documents(recipient_name="约翰", items=[{"description": "T恤", "quantity": 1.5, "unit_price": 8}]))
        self.assertEqual([row["code"] for row in result["issues"]], ["chinese_us_party", "invalid_item"])  # items can be in Chinese

    def test_customs_names_are_the_companys_job(self):
        from parcel.domain import sea_document_check
        result = sea_document_check(self.documents(items=[{"description": "T恤", "quantity": 2, "unit_price": 8},
                                                          {"description": "螺蛳粉", "quantity": 3, "unit_price": 4}]))
        self.assertEqual(result["status"], "checked")
        self.assertEqual([row["description_en"] for row in result["lines"]], ["T-shirt", None])
        self.assertIn("客服会确认这些东西的英文报关品名：螺蛳粉", result["review_items"])

    def test_address_zip_must_match_the_priced_zip(self):
        from parcel.domain import sea_document_check
        result = sea_document_check({**self.documents(recipient_address="9 Elm St, Austin, TX 78701"), "destination_zip": "02110"})
        self.assertEqual([row["code"] for row in result["issues"]], ["zip_mismatch"])

    def test_courier_numbers_are_listed(self):
        from parcel.domain import sea_document_check, sea_steps
        result = sea_document_check(self.documents(inbound_tracking="SF123, YT456"))
        self.assertEqual(result["inbound_tracking"], ["SF123", "YT456"])
        self.assertNotIn("寄出后填上国内快递单号", result["review_items"])
        self.assertTrue(sea_steps({"fields": {"inbound_tracking": "SF123"}})[1]["done"])

    def test_ready_and_printable(self):
        from parcel.domain import select_service, shipment_check, task_progress, summary_html
        task = self.task(); select_service(task, "ZIM-G")
        task["fields"].update(self.documents()); task["checks"] = shipment_check(task)
        self.assertTrue(task_progress(task)["ready_for_summary"])
        page = summary_html(task)
        self.assertIn("海运寄件清单", page); self.assertIn("海运快船普货", page); self.assertIn(sea.WAREHOUSE["address_zh"], page)
        self.assertNotIn("FedEx", page)

    def test_emails_are_optional_but_checked_and_printed(self):
        from parcel.domain import sea_document_check, select_service, shipment_check, summary_html, issue_text_en, clean_fields
        self.assertFalse([i for i in sea_document_check(self.documents())["issues"] if "email" in i["code"]])
        issues = [i for i in sea_document_check(self.documents(recipient_email="john@", sender_email="zhang@example.com"))["issues"] if i["code"] == "invalid_email"]
        self.assertEqual([i["field"] for i in issues], ["recipient_email"])
        self.assertIn("recipient email", issue_text_en(issues[0]))
        self.assertEqual(clean_fields({"sender_email": "zhang@example.com"})["sender_email"], "zhang@example.com")
        task = self.task(); select_service(task, "ZIM-G")
        task["fields"].update(self.documents(recipient_email="john@example.com")); task["checks"] = shipment_check(task)
        self.assertIn("john@example.com", summary_html(task, english=True))

    def test_the_english_checklist_has_no_chinese_of_its_own(self):
        import re
        from parcel.domain import select_service, shipment_check, summary_html
        task = self.task(); select_service(task, "ZIM-G")
        task["fields"].update(self.documents()); task["checks"] = shipment_check(task)
        page = summary_html(task, english=True)
        self.assertIn("Shipping checklist: sea to the US", page); import html; self.assertIn(html.escape(sea.WAREHOUSE["address_en"]), page)
        self.assertIn("bank card", page)
        self.assertIsNone(re.search(r"[\u4e00-\u9fff]", program_text(page, task)))
        # Unfinished: what is still needed is in English too.
        unfinished = self.task(); select_service(unfinished, "ZIM-G")
        unfinished["fields"].update(self.documents(recipient_name="", items=[])); unfinished["checks"] = shipment_check(unfinished)
        page = summary_html(unfinished, english=True)
        self.assertIn("Still needed", page); self.assertIn("Missing recipient name.", page)
        self.assertIsNone(re.search(r"[\u4e00-\u9fff]", program_text(page, unfinished)))

    def test_fedex_invoice_check_is_not_accepted_for_sea(self):
        from parcel.domain import select_service, document_check, task_progress
        task = self.task(); select_service(task, "STD-G")
        task["fields"].update(self.documents()); task["checks"] = document_check(task["fields"])
        self.assertFalse(task_progress(task)["ready_for_summary"])

    def test_us_to_china_goes_by_the_air_line_and_fedex_keeps_the_invoice(self):
        from parcel.domain import shipment_check, task_progress
        task = {"fields": {"direction": "us_cn"}, "quote": None, "checks": None, "selected_service": None}
        self.assertEqual((task_progress(task)["mode"], shipment_check(task)["kind"]), ("air", "air"))
        task["selected_service"] = {"service": "IE", "known_subtotal": 1}
        self.assertNotIn("mode", task_progress(task))
        self.assertNotIn("kind", shipment_check(task))


class DocumentsPageTests(unittest.TestCase):
    def test_prefilled_place_still_needs_a_street(self):
        from parcel.domain import sea_document_check
        fields = {"sender_name": "张三", "sender_phone": "+86 13800000000", "sender_address": "上海市浦东新区示例路 88 号",
                  "recipient_name": "John Smith", "recipient_phone": "617-555-0100", "recipient_address": "Boston, MA 02110",
                  "destination_zip": "02110", "items": [{"description": "Clothing", "quantity": 2, "unit_price": 10}]}
        self.assertEqual([row["code"] for row in sea_document_check(fields)["issues"]], ["missing_street"])
        fields["recipient_address"] = "1 Main St, Boston, MA 02110"
        self.assertEqual(sea_document_check(fields)["issues"], [])

    def test_model_knows_the_page_but_it_is_not_stored(self):
        from parcel.model import shipment_context
        task = {"fields": {"goods": "衣服"}, "_page": "documents",
                "checks": {"status": "needs_correction", "issues": [{"code": "non_english_description", "message": "第 1 行 T恤", "field": "description", "item_index": 0}]}}
        context = shipment_context(task)
        self.assertIn("收件人与货品页（寄美国）", context["customer_is_on_page"])
        self.assertEqual(context["document_check"]["issues"], [{"code": "non_english_description", "field": "description", "item_index": 0}])
        self.assertNotIn("customer_is_on_page", shipment_context({"fields": {}}))
        self.assertIn("回国行李空运", shipment_context({"fields": {"direction": "us_cn"}, "_page": "documents"})["customer_is_on_page"])
        self.assertIn("FedEx", shipment_context({"fields": {"direction": "us_cn"}, "selected_service": {"service": "IE"}, "_page": "documents"})["customer_is_on_page"])


class ChatFillsDocumentsTests(unittest.TestCase):
    """On the recipient and items page, what the customer types in chat goes into the form."""
    def task(self, **fields):
        return {"id": "fill", "version": 0, "messages": [], "quote": None, "checks": None, "selected_service": None,
                "fields": {"direction": "cn_us", "goods": "几件衣服，还有点零食和一瓶面霜", "destination_zip": "02110", **fields}, "_page": "documents"}

    def test_recipient_from_chat(self):
        from parcel.assistant import chat
        task = self.task()
        out = chat(task, "收件人是 John Smith，电话 617-555-0100，地址 1 Main St, Boston, MA 02110")
        self.assertEqual((task["fields"]["recipient_name"], task["fields"]["recipient_address"]), ("John Smith", "1 Main St, Boston, MA 02110"))
        self.assertEqual(out["mode"], "local"); self.assertIn("收件人姓名", out["text"])
        self.assertEqual(task["checks"]["kind"], "sea")

    def test_items_from_chat_start_from_the_contents(self):
        from parcel.assistant import chat
        task = self.task()
        chat(task, "衣服2件每件12美元，零食3包每包5美元，面霜20美元")
        self.assertEqual([(row["description"], row["quantity"], row["unit_price"]) for row in task["fields"]["items"]],
                         [("衣服", 2, 12), ("零食", 3, 5), ("面霜", 1, 20)])
        chat(task, "再加保温杯2个，每个15刀")
        self.assertEqual(task["fields"]["items"][-1], {"description": "保温杯", "quantity": 2, "unit_price": 15})

    def test_any_item_name_is_fine(self):
        from parcel.assistant import chat
        task = self.task()
        chat(task, "螺蛳粉 3 包，每包 4 美元")
        self.assertIn({"description": "螺蛳粉", "quantity": 3, "unit_price": 4}, task["fields"]["items"])

    def test_courier_number_and_english_name(self):
        from parcel.assistant import chat
        task = self.task()
        chat(task, "国内快递单号 SF1234567890123")
        self.assertEqual(task["fields"]["inbound_tracking"], "SF1234567890123")
        self.assertIn("Vacuum flask", chat(task, "保温杯英文怎么写")["text"])

    def test_only_on_the_documents_page(self):
        from parcel.fill import document_fill
        self.assertIsNone(document_fill("体积重怎么算？", self.task(), "sea"))
        from parcel.goods_en import suggested_items
        self.assertEqual(suggested_items("几件衣服，还有点零食和一瓶面霜"),
                         [{"description": "衣服", "description_en": "Clothing", "quantity": None, "unit_price": None},
                          {"description": "零食", "description_en": "Snacks", "quantity": None, "unit_price": None},
                          {"description": "面霜", "description_en": "Face cream", "quantity": 1, "unit_price": None}])


class FillThenCheckTests(unittest.TestCase):
    def test_recipient_fill_saves_the_starting_item_list(self):
        from parcel.assistant import chat
        task = ChatFillsDocumentsTests.task(None)
        out = chat(task, "收件人是 John Smith，电话 617-555-0100，地址 1 Main St, Boston, MA 02110")
        self.assertEqual([row["description"] for row in task["fields"]["items"]], ["衣服", "零食", "面霜"])
        self.assertNotIn("请添加货品清单", out["text"])
        self.assertIn("第 1 行（衣服）还没填数量。", [row["message"] for row in task["checks"]["issues"]])
        self.assertEqual([c["field"] for c in out["changes"]], ["recipient_address", "recipient_name", "recipient_phone"])


class EnglishBatteryTests(unittest.TestCase):
    def test_loose_batteries_in_english_are_refused(self):
        self.assertEqual(sea.goods_class("Lithium battery")[0], "refused")
        self.assertEqual(sea.goods_class("AA batteries")[0], "refused")

    def test_built_in_batteries_in_english_are_carried(self):
        self.assertNotEqual(sea.goods_class("Phone with built-in battery")[0], "refused")
