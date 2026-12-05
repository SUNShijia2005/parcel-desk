"""Place recognition, pasted-address parsing and estimates without a ZIP code."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import app
from parcel.address import parse_cn, parse_us
from parcel.domain import quote, task_progress, ValidationError
from parcel.regions import find_province, resolve_destination, state_for_zip, zone_for
from parcel.storage import Store

SHIPMENT = dict(origin_province="Shanghai", goods="Cotton T-shirts", weight_kg=10, length_cm=30, width_cm=20, height_cm=10)


class RegionTests(unittest.TestCase):
    def test_provinces_cities_and_excluded_origins(self):
        self.assertEqual(find_province("杭州")["province"], "浙江")
        self.assertEqual(find_province("Inner Mongolia")["province"], "内蒙古")
        self.assertTrue(find_province("广东省深圳市南山区")["excluded"])
        self.assertTrue(find_province("厦门")["excluded"])
        self.assertIsNone(find_province("Tokyo"))

    def test_zip_prefix_and_zone_match_the_zone_chart(self):
        self.assertEqual(state_for_zip("10027"), "NY")
        self.assertEqual(state_for_zip("02139"), "MA")
        for zip_code, zone in [("90001", "1"), ("96210", "1"), ("99499", "1"), ("99501", "2"), ("10001", "2")]:
            self.assertEqual(zone_for(zip_code), zone, zip_code)
        self.assertEqual(zone_for(state="WA"), "1")
        self.assertEqual(zone_for(state="TX"), "2")

    def test_destination_from_city_state_or_chinese_names(self):
        self.assertEqual(resolve_destination("洛杉矶")["state"], "CA")
        self.assertEqual(resolve_destination("洛杉矶")["zip_suggestion"], "90012")
        self.assertEqual(resolve_destination("德州")["zone"], "2")
        self.assertTrue(resolve_destination("加州")["city_is_state"])
        self.assertFalse(resolve_destination("blah")["recognized"])

    def test_conflicts_only_for_clear_contradictions(self):
        self.assertIn("10027", resolve_destination("Los Angeles", "CA", "10027")["conflict"])
        self.assertIsNotNone(resolve_destination("Los Angeles", "NY", "10001")["conflict"])
        # Same-named smaller cities elsewhere are not contradictions.
        self.assertIsNone(resolve_destination("Portland", "ME", "04101")["conflict"])
        self.assertIsNone(resolve_destination("Portland", None, "04101")["conflict"])
        self.assertIsNone(resolve_destination("Springfield", "IL")["conflict"])


    def test_every_suggested_city_has_an_english_name_that_resolves_back(self):
        # The English page suggests these names, so each must exist and be read as the same city.
        from parcel.regions import public_data
        for province in public_data()["provinces"]:
            self.assertTrue(province["en"].isascii(), province["name"])
            self.assertEqual(find_province(province["en"])["province"], province["name"])
            for city in province["cities"]:
                english = province["pinyin"].get(city)
                self.assertTrue(english and english.replace("'", "").replace(" ", "").isascii(), city)
                self.assertEqual(find_province(english)["city"], city)

    def test_english_state_names_resolve(self):
        self.assertEqual(resolve_destination(city="Texas")["state"], "TX")
        self.assertEqual(resolve_destination(city="New York")["state"], "NY")


class AddressParsingTests(unittest.TestCase):
    def test_an_email_in_a_pasted_address_is_its_own_field(self):
        us = parse_us("John Smith, 123 Main St, Los Angeles, CA 90012, (213) 555-0198, john.smith@gmail.com")
        self.assertEqual((us["email"], us["name"], us["address"]), ("john.smith@gmail.com", "John Smith", "123 Main St, Los Angeles, CA 90012"))
        cn = parse_cn("李华 13800138000 lihua@qq.com 上海市浦东新区世纪大道100号")
        self.assertEqual((cn["email"], cn["name"]), ("lihua@qq.com", "李华"))
        self.assertIsNone(parse_us("John Smith, 123 Main St, Los Angeles, CA 90012")["email"])

    def test_taobao_style_lines(self):
        result = parse_cn("收货人: 李四\n手机号码: 139 1234 5678\n所在地区: 上海上海市浦东新区\n详细地址: 世纪大道100号 25楼")
        self.assertEqual((result["name"], result["phone"], result["province"], result["district"]), ("李四", "13912345678", "上海", "浦东新区"))
        self.assertEqual(result["origin"], "上海")
        self.assertEqual(result["address"], "上海市浦东新区世纪大道100号25楼")

    def test_one_line_with_postcode_and_name_last(self):
        result = parse_cn("浙江省 杭州市 西湖区 文三路 123号 张三 13812345678 310000")
        self.assertEqual((result["name"], result["city"], result["postcode"], result["origin"]), ("张三", "杭州市", "310000", "浙江 杭州"))
        self.assertEqual(result["detail"], "文三路123号")
        self.assertEqual(result["warnings"], [])

    def test_guangdong_sender_is_flagged(self):
        result = parse_cn("陈七 13000000000 广东省深圳市南山区科技园")
        self.assertTrue(result["excluded"])
        # Guangdong/Fujian now have their own FedEx table, so pasting such an address raises no rate warning.
        self.assertFalse(any("费率表" in row["zh"] for row in result["warnings"]))

    def test_us_address_lines(self):
        result = parse_us("Jane Doe\n500 W 120th St\nNew York, NY 10027\nPhone: 212-555-0100")
        self.assertEqual((result["name"], result["street"], result["city"], result["state"], result["zip"]),
                         ("Jane Doe", "500 W 120th St", "New York", "NY", "10027"))
        self.assertEqual(result["phone"], "+1 212-555-0100")
        self.assertEqual(result["address"], "500 W 120th St, New York, NY 10027")

    def test_us_address_without_zip_suggests_one(self):
        result = parse_us("Emily Chen, 1600 Amphitheatre Pkwy, Mountain View, California")
        self.assertEqual((result["state"], result["zip"], result["zip_suggestion"], result["zone"]), ("CA", None, "94041", "1"))
        self.assertTrue(result["warnings"])

    def test_us_address_on_one_line(self):
        result = parse_us("Bob Lee 742 Evergreen Terrace Seattle WA")
        self.assertEqual((result["name"], result["street"], result["city"], result["state"]), ("Bob Lee", "742 Evergreen Terrace", "Seattle", "WA"))


class EstimateWithoutZipTests(unittest.TestCase):
    def test_city_or_state_is_enough_and_zip_stays_pending(self):
        for destination, zone, basis in [({"destination_city": "洛杉矶"}, "1", "city"), ({"destination_state": "NY"}, "2", "state")]:
            result = quote({**SHIPMENT, **destination})
            self.assertEqual((result["status"], result["zone"], result["destination"]["zone_basis"]), ("estimated", zone, basis))
            self.assertTrue(result["pending"][0].startswith("收件邮编"))

    def test_same_price_as_with_a_zip_in_that_zone(self):
        by_state = quote({**SHIPMENT, "destination_state": "CA"})
        by_zip = quote({**SHIPMENT, "destination_zip": "90001"})
        self.assertEqual([o["known_subtotal"] for o in by_state["options"]], [o["known_subtotal"] for o in by_zip["options"]])

    def test_missing_or_unknown_destination(self):
        self.assertEqual(quote(SHIPMENT)["missing"], ["destination"])
        unknown = quote({**SHIPMENT, "destination_city": "Atlantis"})
        self.assertEqual((unknown["status"], unknown["missing"]), ("needs_input", ["destination"]))
        with self.assertRaises(ValidationError):
            quote({**SHIPMENT, "destination_city": "Los Angeles", "destination_zip": "10027"})

    def test_progress_accepts_a_state_as_destination(self):
        fields = {**SHIPMENT, "destination_state": "TX"}
        progress = task_progress({"fields": fields, "quote": quote(fields)})
        self.assertEqual(progress["steps"][0]["status"], "complete")
        self.assertEqual(progress["missing_fields"], [])


class AddressHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(); cls.previous = app.STORE
        app.STORE = Store(Path(cls.temp.name) / "addresses.sqlite3")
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

    def test_regions_destination_and_parse_endpoints(self):
        regions = self.request("/api/regions")
        self.assertEqual((len(regions["provinces"]), len(regions["states"])), (31, 51))
        self.assertEqual(self.request("/api/destination", {"city": "Seattle"})["zone"], "1")
        parsed = self.request("/api/parse-address", {"kind": "us", "text": "A B, 1 Market St, San Francisco, CA 94105"})
        self.assertEqual(parsed["zip"], "94105")
        for body in [{"kind": "jp", "text": "x"}, {"kind": "cn", "text": ""}, {"kind": "us", "text": "x" * 1001}, {"city": 5}]:
            with self.subTest(body=body), self.assertRaises(HTTPError) as error:
                self.request("/api/destination" if "city" in body else "/api/parse-address", body)
            self.assertEqual(error.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
