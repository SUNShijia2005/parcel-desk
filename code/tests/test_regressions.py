"""Regression tests for fixes made during the November 2026 code cleanup."""
import copy
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from parcel import model
from parcel.assistant import _classify, chat
from parcel.domain import document_check
from parcel.net import NoRedirect
from parcel.storage import Store, TaskNotFound
from parcel.tracking import track
from parcel.domain import ValidationError


def empty_task():
    return {"id": "regression", "version": 0, "fields": {}, "messages": [], "quote": None,
            "checks": None, "tracking": None, "selected_service": None}


class EnglishStatementTests(unittest.TestCase):
    def test_statements_with_is_are_saved(self):
        for message in ["My parcel weight is 8kg",
                        "Ship 10kg clothes from Shanghai to Los Angeles, the budget is 3000"]:
            with self.subTest(message=message):
                self.assertEqual(_classify(message, empty_task())["intent"], "update")

    def test_english_questions_still_do_not_write(self):
        for message in ["Is 8kg cheaper?", "what is billable weight", "How much for 8kg"]:
            with self.subTest(message=message):
                self.assertFalse(_classify(message, empty_task())["can_update"])


class ChatRateErrorTests(unittest.TestCase):
    def test_inconsistent_destination_is_answered_and_saved(self):
        t = empty_task()
        with patch.dict("os.environ", {"LLM_API_KEY": "", "LLM_MODEL": ""}):
            result = chat(t, "我要从上海寄10kg衣服到洛杉矶，邮编10001，尺寸30x20x10")
        self.assertIn("邮编", result["text"])
        self.assertEqual(t["fields"]["destination_zip"], "10001")
        self.assertEqual(t["quote"]["status"], "needs_correction")
        self.assertEqual(t["messages"][-2]["text"], "我要从上海寄10kg衣服到洛杉矶，邮编10001，尺寸30x20x10")


class CsvImportTests(unittest.TestCase):
    def test_existing_order_and_blank_rows_are_kept(self):
        fields = {"items": [{"description": "Zeta mug", "quantity": 3, "unit_price": 5},
                            {"description": "", "quantity": 1},
                            {"description": "Alpha book", "quantity": 2, "unit_price": 10}]}
        items = app.import_csv(fields, "description,quantity\nAlpha book,2\nNew cap,1\n", "packing")
        self.assertEqual([i["description"] for i in items], ["Zeta mug", "", "Alpha book", "New cap"])
        self.assertEqual(items[0]["packing_quantity"], 0)
        self.assertEqual(items[2]["packing_quantity"], "2")

    def test_short_row_is_rejected(self):
        with self.assertRaises(ValidationError):
            app.import_csv({}, "description,quantity,unit_price\nBook,2\n", "invoice")

    def test_invoice_import_keeps_existing_hs_code_when_column_absent(self):
        fields = {"items": [{"description": "Book", "hs_code": "4901.99"}]}
        items = app.import_csv(fields, "description,quantity,unit_price\nBook,2,10\n", "invoice")
        self.assertEqual(items[0]["hs_code"], "4901.99")


class DocumentTotalTests(unittest.TestCase):
    def test_no_total_mismatch_while_rows_are_invalid(self):
        result = document_check({"invoice_total": 50, "items": [
            {"description": "Shirt", "quantity": 2, "packing_quantity": 2, "unit_price": 25},
            {"description": "Cap", "quantity": None, "packing_quantity": 1, "unit_price": 5}]})
        codes = {issue["code"] for issue in result["issues"]}
        self.assertIn("invalid_item", codes)
        self.assertNotIn("total_mismatch", codes)


class StorageTests(unittest.TestCase):
    def test_unknown_task_and_connection_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / "tasks.sqlite3")
            with self.assertRaises(TaskNotFound):
                store.get("missing")
            with self.assertRaises(TaskNotFound):
                store.get(None)
            with store.connect() as conn:
                pass
            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")


class NetworkErrorTests(unittest.TestCase):
    def test_model_connection_reset_becomes_readable_error(self):
        env = {"LLM_API_KEY": "test-only", "LLM_MODEL": "test-model",
               "LLM_BASE_URL": "https://example.invalid/v1", "LLM_API_STYLE": "responses"}
        with patch.dict("os.environ", env), patch("parcel.model.opener") as opener:
            opener.return_value.open.side_effect = ConnectionResetError("detail")
            with self.assertRaisesRegex(RuntimeError, "连接不上模型"):
                model.respond("hello", empty_task(), lambda *args: None)

    def test_tracking_connection_reset_becomes_validation_error(self):
        with patch.dict("os.environ", {"SHIP24_API_KEY": "test-only"}), patch("parcel.tracking.opener") as opener:
            opener.return_value.open.side_effect = ConnectionResetError("detail")
            with self.assertRaisesRegex(ValidationError, "暂时查不到物流信息"):
                track("TEST12345", allow_live=True)

    def test_redirects_are_refused(self):
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.invalid"))


class ForcedToolTests(unittest.TestCase):
    def test_price_question_forces_rate_tool_in_first_round(self):
        seen = {}

        def reply(message, task, execute, **options):
            seen.update(options)
            execute(options["force_tool"], {})
            return "IE 参考小计 3,879.30 元。"
        t = empty_task()
        t["fields"] = {"origin_province": "Shanghai", "destination_country": "US", "destination_zip": "90001",
                       "goods": "Cotton T-shirts", "weight_kg": 10, "length_cm": 30, "width_cm": 20, "height_cm": 10}
        with patch("parcel.assistant.model.configured", return_value=True), patch("parcel.assistant.model.respond", side_effect=reply):
            result = chat(t, "请比较三种服务的已知参考费用，给出计费重量。")
        self.assertEqual(seen["force_tool"], "estimate_rates")
        self.assertEqual(result["mode"], "model")

    def test_forced_tool_is_sent_only_in_first_round(self):
        payloads = []

        class Response:
            def __init__(self, body): self.body = body
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, *args): return self.body

        replies = [
            {"choices": [{"finish_reason": "tool_calls", "message": {"content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "estimate_rates", "arguments": "{}"}}]}}]},
            {"choices": [{"finish_reason": "stop", "message": {"content": "done"}}]},
        ]

        class Opener:
            def open(self, request, timeout):
                import json
                payloads.append(json.loads(request.data))
                return Response(json.dumps(replies[len(payloads) - 1]).encode())
        env = {"LLM_API_KEY": "test-only", "LLM_MODEL": "test-model",
               "LLM_BASE_URL": "https://example.invalid/v1", "LLM_API_STYLE": "chat_completions"}
        with patch.dict("os.environ", env), patch("parcel.model.opener", return_value=Opener()):
            text = model.respond("price?", empty_task(), lambda *args: {"status": "estimated"}, force_tool="estimate_rates")
        self.assertEqual(text, "done")
        self.assertEqual(payloads[0]["tool_choice"], {"type": "function", "function": {"name": "estimate_rates"}})
        self.assertNotIn("tool_choice", payloads[1])


class StaleDestinationTests(unittest.TestCase):
    def test_new_zip_clears_contradicting_hidden_city_and_state(self):
        from parcel.assistant import update
        t = empty_task()
        t["fields"] = {"origin_province": "Shanghai", "destination_city": "Los Angeles", "destination_state": "CA",
                       "goods": "Cotton", "weight_kg": 10, "length_cm": 10, "width_cm": 20, "height_cm": 5}
        update(t, {"destination_zip": "10027"})
        self.assertIsNone(t["fields"]["destination_state"])
        self.assertIsNone(t["fields"]["destination_city"])
        from parcel.domain import quote
        self.assertEqual(quote(t["fields"])["status"], "estimated")

    def test_consistent_city_is_kept_and_conflicts_name_the_values(self):
        from parcel.assistant import update
        from parcel.domain import destination_conflict
        t = empty_task()
        t["fields"] = {"destination_city": "Los Angeles", "destination_state": "CA"}
        update(t, {"destination_zip": "90012"})
        self.assertEqual(t["fields"]["destination_state"], "CA")
        message = destination_conflict("10027", "CA", "Los Angeles")
        self.assertIn("10027", message)
        self.assertIn("寄到哪里", message)

if __name__ == "__main__":
    unittest.main()


class UserTestingFixTests(unittest.TestCase):
    """Problems found by using the site as an ordinary customer (November 26, 2026)."""

    def _run_model(self, replies):
        payloads = []

        class Response:
            def __init__(self, body): self.body = body
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, *args): return self.body

        class Opener:
            def open(self, request, timeout):
                import json
                payloads.append(json.loads(request.data))
                return Response(json.dumps(replies[min(len(payloads), len(replies)) - 1]).encode())
        env = {"LLM_API_KEY": "test-only", "LLM_MODEL": "test-model",
               "LLM_BASE_URL": "https://example.invalid/v1", "LLM_API_STYLE": "chat_completions"}
        with patch.dict("os.environ", env), patch("parcel.model.opener", return_value=Opener()):
            text = model.respond("price?", empty_task(), lambda *args: {"status": "needs_review"})
        return text, payloads

    def test_a_model_that_keeps_calling_tools_still_answers(self):
        call = {"choices": [{"finish_reason": "tool_calls", "message": {"content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "estimate_rates", "arguments": "{}"}}]}}]}
        answer = {"choices": [{"finish_reason": "stop", "message": {"content": "广东出发暂时算不了。"}}]}
        text, payloads = self._run_model([call] * model.TOOL_ROUNDS + [answer])
        self.assertEqual(text, "广东出发暂时算不了。")
        self.assertEqual(payloads[-1]["tool_choice"], "none")
        self.assertTrue(all(p.get("tool_choice") != "none" for p in payloads[:-1]))

    def test_each_question_carries_the_plain_text_reminder(self):
        answer = {"choices": [{"finish_reason": "stop", "message": {"content": "ok"}}]}
        _, payloads = self._run_model([answer])
        contents = [m["content"] for m in payloads[0]["messages"]]
        self.assertEqual(contents[-1], "price?")
        self.assertEqual(contents[-2], model.next_step_note(empty_task()))
        self.assertEqual(contents[-3], model.reply_language("price?"))
        self.assertEqual(contents[-4], model.STYLE_REMINDER)

    def test_the_model_is_told_the_shipments_real_next_step(self):
        # Seen live: after "yes" the model invented a label, a payment call and a Shanghai warehouse.
        note = model.next_step_note(empty_task())
        self.assertIn("next step on this site", note)
        self.assertIn("Never describe steps the site does not have", note)
        self.assertIn("Never offer to choose or lock a line", note)

    def test_a_shipped_parcel_has_no_next_step_for_the_model(self):
        # Seen live: "The next step for you on this site is: On its way; see the progress."
        from unittest.mock import patch
        with patch("parcel.domain.shipment_status", return_value={"key": "in_transit", "en": "In transit", "next_en": "On its way; see the progress",
                                                                  "view": "summary", "done": True}):
            note = model.next_step_note(empty_task())
        self.assertIn("nothing left to do", note); self.assertNotIn("On its way; see the progress", note)

    def test_the_model_is_told_which_page_the_customer_is_on(self):
        # Seen live: on Recipient and items, "I don't know how much my clothes is" was answered about weight.
        task = dict(empty_task(), _page="documents")
        note = model.next_step_note(task)
        self.assertIn("on the Recipient and items page right now", note)
        self.assertIn("value per item", note)
        self.assertNotIn("right now", model.next_step_note(empty_task()))

    def test_the_reply_language_is_stated_to_the_model(self):
        # Seen live: "Shanghai, New York, 15kg, 50,40,40" got a Chinese reply from Chinese tool results.
        self.assertIn("English", model.reply_language("Shanghai, New York, 15kg, 50,40,40"))
        self.assertIn("中文", model.reply_language("上海寄纽约 15kg"))

    def test_markdown_and_emoji_are_removed_from_replies(self):
        raw = "### 1. 要求\n* **成分审查：** 看 `MSDS`\n---\n### 💡 关于您的寄件：\n可以寄。"
        self.assertEqual(model.plain_reply(raw), "1. 要求\n- 成分审查： 看 MSDS\n关于您的寄件：\n可以寄。")

    def test_comparison_runs_keep_the_original_loop(self):
        call = {"choices": [{"finish_reason": "tool_calls", "message": {"content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "estimate_rates", "arguments": "{}"}}]}}]}
        with patch.object(model, "FINAL_ANSWER_ROUND", False), patch.object(model, "REPLY_STYLE", ""):
            with self.assertRaises(RuntimeError):
                self._run_model([call] * 10)

    def test_a_tracking_number_in_the_chat_gets_a_track_button(self):
        # Seen live: "VHNV217DV6ZFNS" in the chat got "I can't answer that one yet".
        from parcel.assistant import chat
        answer = chat(empty_task(), "VHNV217DV6ZFNS")
        self.assertEqual((answer["intent"], answer["track_number"], answer["mode"]), ("tracking", "VHNV217DV6ZFNS", "local"))
        self.assertEqual(chat(empty_task(), "我的单号是 1z999aa10123456784")["track_number"], "1Z999AA10123456784")

    def test_numbers_that_are_not_tracking_numbers_are_left_alone(self):
        from parcel.assistant import _tracking_number_turn
        for message, page in [("13800000000", None), ("10027", None), ("50x40x40cm", None), ("794644790138", None), ("SF1234567890", "documents")]:
            task = dict(empty_task(), _page=page)
            self.assertIsNone(_tracking_number_turn(task, message), message)
        self.assertIsNotNone(_tracking_number_turn(dict(empty_task(), _page="summary"), "track SF1234567890"))
        # Once the parcel has left the warehouse, a number sent from the checklist is one to track.
        from unittest.mock import patch
        with patch("parcel.assistant.company_kind", return_value="sea"), patch("parcel.assistant.shipment_status", return_value={"key": "in_transit"}):
            self.assertIsNotNone(_tracking_number_turn(dict(empty_task(), _page="summary"), "VHNV217DV6ZFNS"))
        with patch("parcel.assistant.company_kind", return_value="sea"), patch("parcel.assistant.shipment_status", return_value={"key": "weighing"}):
            self.assertIsNone(_tracking_number_turn(dict(empty_task(), _page="summary"), "SF1234567890"))

    def test_not_receiving_a_parcel_gets_the_company_rules_and_a_person(self):
        # Seen live: "I don't receive it" was answered with the unpaid shipment's next step.
        from parcel.assistant import chat
        # The customer may mean another of their orders: a short reply and a Talk to a person button, no rules list.
        answer = chat(empty_task(), "I don't receive it")
        self.assertTrue(answer["offer_human"]); self.assertNotIn("CNY", answer["text"]); self.assertIn("talk to one", answer["text"])
        self.assertTrue(chat(empty_task(), "我还没收到包裹")["offer_human"])
        self.assertFalse(chat(empty_task(), "I have not received the quote email").get("offer_human"))
        self.assertIn("CNY 20/kg", chat(empty_task(), "What happens if my parcel is lost?")["text"])

    def test_a_lost_parcel_gets_only_its_own_lines_rule_with_its_condition(self):
        from parcel.assistant import _lost_text
        sea_line = {"service": "STD-G", "name_en": "Standard ship, general goods", "name": "海运普船普货"}
        text = _lost_text("What if it is lost?", True, "cn_us", sea_line)
        self.assertIn("before pickup in the US", text); self.assertIn("CNY 20/kg", text); self.assertNotIn("Hong Kong", text)
        self.assertIn("在美国提取前", _lost_text("丢了", False, "cn_us", sea_line))
        express = _lost_text("lost", True, "cn_us", {"service": "AIR-EXP-G", "name_en": "Air express, general goods"})
        self.assertIn("before the Hong Kong scan", express); self.assertNotIn("20/kg", express)
        self.assertIn("air dedicated line", _lost_text("lost", True, "cn_us"))

    def test_the_model_sees_the_parcel_tracked_on_the_tracking_page(self):
        task = dict(empty_task(), tracking={"tracking_number": "VHNV217DV6ZFNS", "status": "delivered", "data_type": "live_api",
                                            "events": [{"status": "Delivered", "occurrenceDatetime": "2026-12-04T10:00:00Z"}]})
        context = model.shipment_context(task)["parcel_looked_up_on_tracking_page"]
        self.assertEqual((context["tracking_number"], context["status"]), ("VHNV217DV6ZFNS", "delivered"))
        self.assertNotIn("parcel_looked_up_on_tracking_page", model.shipment_context(dict(task, tracking=dict(task["tracking"], data_type="official_synthetic_sample"))))

    def test_no_company_name_reaches_customers_or_the_model(self):
        # The simulated company is the site itself; no other company name appears anywhere customers or the model see.
        import re
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        files = [root / "static" / "index.html", root / "static" / "app.js", root / "parcel" / "model.py", root / "parcel" / "assistant.py",
                 root / "parcel" / "domain.py"] + sorted((root.parent / "data" / "parcel").glob("*.json"))
        for path in files:
            self.assertIsNone(re.search(r"蓝海|BlueWave", path.read_text()), path.name)
        self.assertIn("Do not list every line", model.REPLY_STYLE)

    def test_usa_is_the_same_country_as_us(self):
        # Seen live: the model saved the box size with destination_country "USA", and the saved New York was cleared.
        from parcel.assistant import update
        task = dict(empty_task(), fields={"destination_country": "US", "destination_city": "New York", "destination_state": "NY"})
        update(task, {"destination_country": "USA", "length_cm": 50, "width_cm": 40, "height_cm": 40})
        self.assertEqual((task["fields"]["destination_city"], task["fields"]["destination_state"], task["fields"]["destination_country"]), ("New York", "NY", "US"))
        update(task, {"destination_country": "CA"})
        self.assertIsNone(task["fields"]["destination_city"])

    def test_page_script_has_no_two_functions_of_one_name(self):
        # Seen live: a second etaText replaced the tracking one, and tracking a parcel failed with "from.slice".
        import re
        from collections import Counter
        from pathlib import Path
        source = (Path(__file__).resolve().parents[1] / "static" / "app.js").read_text()
        names = Counter(re.findall(r"^(?:async )?function (\w+)\(", source, re.M))
        self.assertEqual([name for name, count in names.items() if count > 1], [])

    def test_documents_show_rounded_measurements(self):
        from parcel.domain import measure
        self.assertEqual(measure("3.175"), "3.17")
        self.assertEqual(measure("33.02"), "33.02")
        self.assertEqual(measure("10"), "10")
        self.assertEqual(measure(None), None)


class DocumentLanguageTests(unittest.TestCase):
    def _fields(self, **changes):
        fields = {"invoice_number": "INV-1", "ship_date": "2026-11-26", "sender_name": "张三", "sender_address": "上海市浦东新区",
                  "sender_phone": "13800000000", "recipient_name": "Wang Xiaoming", "recipient_address": "245 E 21st St, New York, NY 10010",
                  "recipient_phone": "+1 917-555-0123", "currency": "USD", "country_of_origin": "CN",
                  "items": [{"description": "Cotton T-shirt", "quantity": 2, "packing_quantity": 2, "unit_price": 10}]}
        fields.update(changes)
        return fields

    def codes(self, **changes):
        return [row["code"] for row in document_check(self._fields(**changes))["issues"]]

    def test_english_invoice_passes(self):
        self.assertEqual(self.codes(), [])

    def test_us_recipient_needs_english_letters(self):
        self.assertIn("chinese_us_party", self.codes(recipient_name="王小明"))

    def test_china_side_names_may_be_chinese(self):
        self.assertNotIn("chinese_us_party", self.codes(direction="us_cn", sender_name="John Smith",
                                                         sender_address="1 Main St, Boston, MA", recipient_name="王小明"))

    def test_chinese_descriptions_ask_for_english_and_one_kind_per_line(self):
        issues = document_check(self._fields(items=[{"description": "几件衣服，还有点零食", "quantity": 1, "packing_quantity": 1, "unit_price": 10}]))["issues"]
        message = next(row["message"] for row in issues if row["code"] == "non_english_description")
        self.assertIn("每种东西写一行", message)


class GuangdongFujianRateTests(unittest.TestCase):
    """FedEx's separate 2026 Guangdong/Fujian export table (fedex-rates-exp-en-cns-2026.pdf)."""

    def fields(self, origin, zip_code):
        return {"origin_province": origin, "destination_country": "US", "destination_zip": zip_code,
                "goods": "Cotton T-shirts", "weight_kg": 6, "length_cm": 30, "width_cm": 20, "height_cm": 10}

    def test_shenzhen_uses_the_south_table_and_shanghai_does_not(self):
        from parcel.domain import quote, RATES_SOUTH
        self.assertEqual(sum(len(s["rates"]) * 10 for s in RATES_SOUTH["services"]), 1230)
        shenzhen = {o["service"]: o["base_charge"] for o in quote(self.fields("深圳南山区", "10010"))["options"]}
        shanghai = {o["service"]: o["base_charge"] for o in quote(self.fields("上海", "10010"))["options"]}
        # IP, 6 kg, zone 2 (US outside the western states): CNY 2,413 on page 2 of the PDF.
        self.assertEqual(shenzhen["IP"], 2413.0)
        self.assertNotEqual(shenzhen, shanghai)

    def test_xiamen_to_california_is_zone_1(self):
        from parcel.domain import quote
        result = quote(self.fields("厦门", "90012"))
        self.assertEqual((result["zone"], result["rate_table"]), ("1", "guangdong_fujian"))
        self.assertEqual({o["service"]: o["base_charge"] for o in result["options"]}["IP"], 2387.0)


class PinyinOriginTests(unittest.TestCase):
    def test_pinyin_city_names_are_recognised(self):
        from parcel.regions import find_province
        self.assertEqual(find_province("Shenzhen")["province"], "广东")
        self.assertEqual(find_province("Xiamen")["province"], "福建")
        self.assertFalse(find_province("Hangzhou")["excluded"])


class TransitTests(unittest.TestCase):
    def test_quotes_carry_fedex_typical_transit(self):
        from parcel.domain import quote
        from parcel.assistant import _quote_text
        china = quote({"origin_province": "杭州", "destination_country": "US", "destination_zip": "98101", "goods": "Cotton T-shirt",
                       "weight_kg": 2, "length_cm": 30, "width_cm": 20, "height_cm": 10})
        self.assertEqual({o["service"]: o["transit"]["zh"] for o in china["options"]}["IP"], "FedEx 称通常 1–2 个工作日，当天下班前送到")
        self.assertIn("通常 4–5 个工作日", _quote_text(china, False))
        us = quote({"direction": "us_cn", "origin_province": "成都", "destination_country": "US", "destination_city": "Boston",
                    "goods": "Books", "weight_kg": 2, "length_cm": 30, "width_cm": 20, "height_cm": 10, "declared_value_usd": 50})
        self.assertEqual({o["service"]: o["transit"]["en"] for o in us["options"]}["IE"], "FedEx says usually 4–6 business days")


class SameShipmentScenarioTests(unittest.TestCase):
    def test_asking_about_the_saved_shipment_shows_no_zero_comparison(self):
        t = empty_task()
        t["fields"] = {"origin_province": "上海", "destination_country": "US", "destination_city": "Boston", "destination_state": "MA",
                       "goods": "Cotton T-shirts", "weight_kg": 3, "length_cm": 30, "width_cm": 20, "height_cm": 15}
        with patch("parcel.assistant.model.configured", return_value=False):
            result = chat(t, "这个包裹寄到波士顿多少钱，几天能到？")
        self.assertNotIn("¥0.00", result["text"])
        self.assertIn("通常 4–5 个工作日", result["text"])
        self.assertFalse((result.get("scenario") or {}).get("differences"))


class CurrencyTests(unittest.TestCase):
    def test_china_quotes_carry_usd_at_the_stated_rate(self):
        from parcel.domain import quote
        from parcel.assistant import _quote_text
        result = quote({"origin_province": "杭州", "destination_country": "US", "destination_zip": "98101", "goods": "Cotton T-shirt",
                        "weight_kg": 2, "length_cm": 30, "width_cm": 20, "height_cm": 10})
        rate = result["exchange"]["usd_cny"]
        for option in result["options"]:
            self.assertAlmostEqual(option["approx_usd"], option["known_subtotal"] / rate, places=2)
        english = _quote_text(result, True)
        self.assertIn("$", english.split("costs:")[1].split("¥")[0])
        self.assertNotIn("$", _quote_text(result, False))


class CourierHintTests(unittest.TestCase):
    """FedEx Ground Economy numbers look like USPS ones; Ship24 needs to be told where to look."""

    def test_shared_format_numbers_carry_courier_hints(self):
        import json
        from parcel import tracking
        sent = []

        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, *args):
                return json.dumps({"data": {"trackings": [{"tracker": {"trackingNumber": "9261290359835176276221", "courierCode": ["fedex"]},
                    "shipment": {"statusMilestone": "in_transit"},
                    "events": [{"status": "On the way", "statusMilestone": "in_transit", "courierCode": "fedex",
                                "occurrenceDatetime": "2026-11-27T16:28:53-05:00", "location": "WILLIAMSPORT, MD"}]}]}}).encode()

        class Opener:
            def open(self, request, timeout):
                sent.append(json.loads(request.data)); return Response()
        with patch.object(tracking, "read_key", return_value="test-key"), patch("parcel.tracking.opener", return_value=Opener()):
            result = tracking.track("9261290359835176276221", allow_live=True)
            tracking.track("1Z999AA10123456784", allow_live=True)
        self.assertEqual(sent[0]["courierCode"], ["fedex", "us-post", "ups-mail-innovations"])
        self.assertNotIn("courierCode", sent[1])
        self.assertEqual((result["couriers"], len(result["events"])), (["fedex"], 1))


class TrackerConflictTests(unittest.TestCase):
    """A number Ship24 already tracks with other parameters is read back instead of failing with HTTP 400."""

    def test_conflict_reads_existing_trackers_and_keeps_the_one_with_scans(self):
        import io, json
        from urllib.error import HTTPError
        from parcel import tracking
        calls = []
        empty = {"tracker": {"trackingNumber": "9261290359835176276221"}, "shipment": {"statusMilestone": "pending"}, "events": []}
        fedex = {"tracker": {"trackingNumber": "9261290359835176276221", "courierCode": ["fedex"]}, "shipment": {"statusMilestone": "in_transit"},
                 "events": [{"status": "On the way", "statusMilestone": "in_transit", "courierCode": "fedex",
                             "occurrenceDatetime": "2026-11-27T16:28:53-05:00", "location": "WILLIAMSPORT, MD"}]}

        class Response:
            def __init__(self, body): self.body = body
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, *args): return json.dumps(self.body).encode()

        class Opener:
            def open(self, request, timeout):
                calls.append((request.get_method(), request.full_url))
                if request.get_method() == "POST":
                    body = {"message": "A Tracker with similar conflicting parameters already exists.",
                            "errors": [{"code": "tracker_conflict", "message": "A Tracker with similar conflicting parameters already exists."}]}
                    raise HTTPError(request.full_url, 400, "Bad Request", {}, io.BytesIO(json.dumps(body).encode()))
                return Response({"data": {"trackings": [empty, fedex]}})
        with patch.object(tracking, "read_key", return_value="test-key"), patch("parcel.tracking.opener", return_value=Opener()):
            result = tracking.track("9261290359835176276221", allow_live=True)
        self.assertEqual(calls[1], ("GET", "https://api.ship24.com/public/v1/trackers/search/9261290359835176276221/results"))
        self.assertEqual((result["status"], result["couriers"], len(result["events"])), ("in_transit", ["fedex"], 1))

    def test_other_rejections_log_ship24_reason_and_show_a_plain_message(self):
        import io, json
        from urllib.error import HTTPError
        from parcel import tracking

        class Opener:
            def open(self, request, timeout):
                raise HTTPError(request.full_url, 400, "Bad Request", {}, io.BytesIO(json.dumps({"errors": [{"code": "x", "message": "Invalid courier code"}]}).encode()))
        log = io.StringIO()
        with patch.object(tracking, "read_key", return_value="test-key"), patch("parcel.tracking.opener", return_value=Opener()), patch("sys.stderr", log):
            with self.assertRaises(ValidationError) as caught:
                tracking.track("1Z999AA10123456784", allow_live=True)
        # The customer sees a plain message; the reason is in the server log.
        self.assertEqual(str(caught.exception), tracking.UNAVAILABLE)
        self.assertNotIn("Ship24", str(caught.exception))
        self.assertIn("Invalid courier code", log.getvalue())

    def test_a_missing_key_is_not_shown_to_customers(self):
        import io
        from parcel import tracking
        with patch.object(tracking, "read_key", return_value=""), patch("sys.stderr", io.StringIO()):
            with self.assertRaises(ValidationError) as caught:
                tracking.track("1Z999AA10123456784", allow_live=True)
        self.assertNotIn("Key", str(caught.exception)); self.assertNotIn("Ship24", str(caught.exception))
