"""United States → mainland China: rate table, pound billing, import tax and the chat direction."""
import json
from pathlib import Path
import unittest

from parcel.assistant import chat
from parcel.domain import quote, select_service, summary_html, ValidationError, clean_fields
from parcel.reverse import RATES, billable_pounds, import_tax

ROOT = Path(__file__).resolve().parents[1]
SHIPMENT = dict(direction="us_cn", origin_province="上海", destination_state="CA", goods="Cotton T-shirts",
                weight_kg=4.54, length_cm=30.5, width_cm=25.4, height_cm=15.2)


class RateTableTests(unittest.TestCase):
    def test_table_is_complete_and_matches_printed_page(self):
        self.assertEqual(RATES["zone"], "N")
        self.assertEqual([s["code"] for s in RATES["services"]], ["IPE", "IP", "IE"])
        for service in RATES["services"]:
            self.assertEqual([r["weight_lb"] for r in service["rates"]], list(range(1, 101)))
        # Spot checks against p. 64–65 of FedEx Standard List Rates 2026 (zone N).
        rate = {s["code"]: {r["weight_lb"]: r["usd"] for r in s["rates"]} for s in RATES["services"]}
        self.assertEqual((rate["IPE"][1], rate["IP"][10], rate["IE"][44], rate["IP"][100]), (170.14, 360.21, 1139.55, 2234.00))
        self.assertEqual(RATES["source_sha256"][:12], "1540c626aa09")


class PoundBillingTests(unittest.TestCase):
    def test_actual_weight_rounds_up_to_the_pound(self):
        self.assertEqual(billable_pounds(4.54, 10, 10, 10)["billable_lb"], 10)  # 10 lb typed as 4.54 kg
        self.assertEqual(billable_pounds(4.6, 10, 10, 10)["billable_lb"], 11)

    def test_dimensional_weight_uses_inches_and_139(self):
        result = billable_pounds(1, 50.8, 40.6, 30.5)  # 20 × 16 × 12 in = 3840 in³ → 27.6 → 28 lb
        self.assertEqual((result["inches"], result["dimensional_lb"], result["charged_by"]), ([20, 16, 12], 28, "volume"))

    def test_oversize_and_heavy_parcels_go_to_review(self):
        self.assertEqual(quote({**SHIPMENT, "length_cm": 250})["status"], "needs_review")
        self.assertEqual(quote({**SHIPMENT, "weight_kg": 46})["status"], "needs_review")  # 102 lb


class UsToChinaQuoteTests(unittest.TestCase):
    def test_estimate_in_usd_with_cny_reference(self):
        result = quote(SHIPMENT)
        self.assertEqual((result["status"], result["direction"], result["currency"], result["zone"], result["billable_lb"]),
                         ("estimated", "us_cn", "USD", "N", 10))
        self.assertEqual([o["known_subtotal"] for o in result["options"]], [344.27, 360.21, 378.58])
        self.assertAlmostEqual(result["options"][0]["approx_cny"], round(344.27 * 6.7128, 2), places=2)

    def test_guangdong_destination_is_fine_but_unknown_places_are_not(self):
        self.assertEqual(quote({**SHIPMENT, "origin_province": "广州"})["status"], "estimated")
        unknown = quote({**SHIPMENT, "origin_province": "Tokyo"})
        self.assertEqual((unknown["status"], unknown["missing"]), ("needs_input", ["origin_province"]))
        self.assertEqual(quote({**SHIPMENT, "destination_state": None})["missing"], ["destination"])
        with self.assertRaises(ValidationError):
            quote({**SHIPMENT, "destination_city": "Los Angeles", "destination_state": "NY"})

    def test_fuel_scenario_and_selection_keep_usd(self):
        task = {"fields": {**SHIPMENT, "fuel_percent": 10}, "quote": None, "selected_service": None, "checks": None}
        task["quote"] = quote(task["fields"])
        self.assertEqual(task["quote"]["options"][0]["known_subtotal"], round(344.27 * 1.1, 2))
        select_service(task, "IE")
        self.assertIn("USD 378.70", summary_html(task))
        self.assertIn("→ 上海", summary_html(task))

    def test_direction_is_validated(self):
        with self.assertRaises(ValidationError):
            clean_fields({"direction": "sideways"})
        with self.assertRaises(ValidationError):
            clean_fields({"tax_category": "7"})


class ImportTaxTests(unittest.TestCase):
    def test_rates_by_category_and_guessing(self):
        self.assertEqual(import_tax(100, None, "iPhone 16")["rate_percent"], 13)
        self.assertEqual(import_tax(100, None, "sneakers")["rate_percent"], 20)
        self.assertEqual(import_tax(100, None, "red wine")["rate_percent"], 50)
        self.assertIsNone(import_tax(100, None, "widget")["rate_percent"])
        self.assertIsNone(import_tax(None, "20", "shoes"))

    def test_small_tax_is_waived_and_limit_is_flagged(self):
        small = import_tax(30, "20")  # ¥201.38 × 20% = ¥40.28 ≤ ¥50
        self.assertTrue(small["waived"]); self.assertEqual(small["payable_cny"], 0.0)
        large = import_tax(400, "13")  # ¥2,685 > ¥2,000
        self.assertTrue(large["over_limit"]); self.assertFalse(large["waived"])
        result = quote({**SHIPMENT, "declared_value_usd": 400, "tax_category": "13"})
        self.assertTrue(result["pending"][0].startswith("申报价值超过"))


class ChatDirectionTests(unittest.TestCase):
    def test_us_to_china_request_sets_direction(self):
        task = {"fields": {}, "messages": [], "quote": None, "checks": None, "tracking": None, "selected_service": None}
        reply = chat(task, "我想从洛杉矶寄衣物到上海，5公斤，30x25x15cm")
        self.assertEqual(task["fields"]["direction"], "us_cn")
        self.assertEqual(task["quote"]["currency"], "USD")
        self.assertIn("美国寄中国", reply["text"])


if __name__ == "__main__":
    unittest.main()
