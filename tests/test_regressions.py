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
            with self.assertRaisesRegex(ValidationError, "暂时不可用"):
                track("TEST12345", allow_live=True)

    def test_redirects_are_refused(self):
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.invalid"))


if __name__ == "__main__":
    unittest.main()
