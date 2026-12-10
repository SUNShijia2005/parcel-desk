"""Help page content and the charged-weight calculator."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import app
from parcel.domain import billable_weight, quote, ValidationError
from parcel.knowledge import DOCS
from parcel.storage import Store

ROOT = Path(__file__).resolve().parents[2]  # the repository root


class HelpContentTests(unittest.TestCase):
    def test_every_item_is_bilingual_and_cites_known_passages(self):
        help_data = json.loads((ROOT / "data/parcel/help.json").read_text())
        known = {doc["id"] for doc in DOCS}
        cited, ids = set(), []
        for group in help_data["groups"]:
            self.assertTrue(group["title_zh"] and group["title_en"])
            for item in group["items"]:
                with self.subTest(item=item["id"]):
                    for key in ["q", "a"]:
                        self.assertTrue(item[key + "_zh"] and item[key + "_en"])
                    for key in ["example", "details"]:
                        self.assertEqual(key + "_zh" in item, key + "_en" in item)
                    if "details_zh" in item:
                        self.assertEqual(len(item["details_zh"]), len(item["details_en"]))
                    self.assertTrue(set(item["sources"]) <= known)
                    for link in item.get("links", []):
                        self.assertTrue(link["url"].startswith("https://"))
                        self.assertTrue(link["title_zh"] and link["title_en"])
                    if item.get("links"):
                        self.assertRegex(item["checked"], r"^\d{4}-\d{2}-\d{2}$")
                    cited |= set(item["sources"])
                    ids.append(item["id"])
        self.assertEqual(cited, known)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 50)


class BillableWeightTests(unittest.TestCase):
    def test_volumetric_and_actual_weight(self):
        large = billable_weight(10, 50, 40, 30)
        self.assertEqual((large["billable_kg"], large["volumetric_kg"], large["charged_by"]), (12.0, 12.0, "volume"))
        heavy = billable_weight(10.2, 30, 20, 10)
        self.assertEqual((heavy["billable_kg"], heavy["charged_by"]), (10.5, "actual"))

    def test_limits_are_reported(self):
        result = billable_weight(5, 130, 40, 30)
        self.assertTrue(result["nonstandard"])
        self.assertEqual(result["nonstandard_reasons"], ["longest_side", "length_girth"])
        self.assertFalse(result["within_rate_table"])
        self.assertFalse(billable_weight(25, 30, 20, 10)["within_rate_table"])

    def test_invalid_input(self):
        for args in [(0, 10, 10, 10), (10, -1, 10, 10), (10, "abc", 10, 10), (10, True, 10, 10)]:
            with self.subTest(args=args), self.assertRaises(ValidationError):
                billable_weight(*args)

    def test_quote_uses_the_same_weight(self):
        fields = {"origin_province": "Shanghai", "destination_country": "US", "destination_zip": "90001",
                  "goods": "Cotton T-shirts", "weight_kg": 10, "length_cm": 50, "width_cm": 40, "height_cm": 30}
        estimate = quote(fields)
        self.assertEqual((estimate["billable_kg"], estimate["volumetric_kg"]), (12.0, 12.0))


class HelpHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(); cls.previous = app.STORE
        app.STORE = Store(Path(cls.temp.name) / "help.sqlite3")
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True); cls.thread.start()
        cls.base = "http://127.0.0.1:" + str(cls.server.server_port)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join()
        app.STORE = cls.previous; cls.temp.cleanup()

    def request(self, path, body=None):
        headers = {"Content-Type": "application/json", "Host": "127.0.0.1:" + str(self.server.server_port)}
        request = Request(self.base + path, data=json.dumps(body).encode() if body is not None else None, headers=headers)
        return json.load(urlopen(request, timeout=5))

    def test_help_and_weight_endpoints(self):
        self.assertEqual(len(self.request("/api/help")["groups"]), 8)
        result = self.request("/api/weight", {"weight_kg": 10, "length_cm": 50, "width_cm": 40, "height_cm": 30})
        self.assertEqual(result["billable_kg"], 12.0)
        self.assertNotIn("volumetric_exact", result)
        with self.assertRaises(HTTPError) as error:
            self.request("/api/weight", {"weight_kg": -1, "length_cm": 50, "width_cm": 40, "height_cm": 30})
        self.assertEqual(error.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
