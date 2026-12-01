"""Simulated company's China → US air lines: prices read off a real forwarder's air price list (received 2026-11-30, name withheld)."""
import unittest

from parcel import us_air
from parcel.domain import quote

BOX = {"destination_city": "Boston", "destination_state": "MA", "goods": "衣服", "weight_kg": 15,
       "length_cm": 50, "width_cm": 40, "height_cm": 30}


def prices(result):
    return {o["code"]: o["total"] for o in result["options"]}


class UsAirPriceTests(unittest.TestCase):
    def test_express_bands(self):
        self.assertEqual(prices(us_air.quote({**BOX, "weight_kg": 8, "length_cm": 30, "width_cm": 30, "height_cm": 20}))["AIR-EXP-G"], 8 * 138)
        self.assertEqual(prices(us_air.quote(BOX))["AIR-EXP-G"], 15 * 126)
        self.assertEqual(prices(us_air.quote({**BOX, "weight_kg": 30}))["AIR-EXP-G"], 30 * 88 + 150)
        self.assertEqual(prices(us_air.quote({**BOX, "goods": "零食", "weight_kg": 30}))["AIR-EXP-S"], 30 * 98 + 150)

    def test_express_gap_between_20_and_23_kg_charges_23(self):
        result = us_air.quote({**BOX, "weight_kg": 21})
        row = next(o for o in result["options"] if o["code"] == "AIR-EXP-G")
        self.assertEqual((row["charged_kg"], row["total"]), (23, 23 * 88 + 150))
        self.assertIn("express_20_23", result["rules_applied"])

    def test_express_under_6kg_is_priced_on_request(self):
        result = us_air.quote({**BOX, "weight_kg": 3, "length_cm": 30, "width_cm": 20, "height_cm": 10})
        self.assertNotIn("AIR-EXP-G", prices(result))
        self.assertEqual([row["code"] for row in result["unavailable"]], ["AIR-EXP-G"])

    def test_dedicated_line_first_and_extra_half_kilos(self):
        small = {**BOX, "length_cm": 30, "width_cm": 20, "height_cm": 10}
        self.assertEqual(prices(us_air.quote({**small, "weight_kg": 3}))["AIR-LINE-G"], 268 + 5 * 50)
        self.assertEqual(prices(us_air.quote({**small, "weight_kg": 1}))["AIR-LINE-G"], 268 + 3 * 50)  # under 2 kg pays 2 kg
        self.assertEqual(prices(us_air.quote({**small, "weight_kg": 10, "goods": "面霜"}))["AIR-LINE-S"], 288 + 19 * 60)

    def test_dedicated_line_per_kg_from_11kg(self):
        self.assertEqual(prices(us_air.quote(BOX))["AIR-LINE-G"], 15 * 96)
        result = us_air.quote({**BOX, "weight_kg": 10.3, "length_cm": 30, "width_cm": 30, "height_cm": 30})
        self.assertEqual(prices(result)["AIR-LINE-G"], 11 * 96)
        self.assertIn("line_10_11", result["rules_applied"])

    def test_volume_divisors_differ_by_line(self):
        result = us_air.quote({**BOX, "weight_kg": 5, "length_cm": 60, "width_cm": 50, "height_cm": 40})
        rows = {o["code"]: o["charged_kg"] for o in result["options"]}
        self.assertEqual(rows, {"AIR-EXP-G": 24.0, "AIR-LINE-G": 20.0})

    def test_electronics_fly_as_sensitive_goods(self):
        result = us_air.quote({**BOX, "goods": "手机"})
        self.assertEqual((result["goods_class"], set(prices(result))), ("sensitive", {"AIR-EXP-S", "AIR-LINE-S"}))
        self.assertEqual(us_air.quote({**BOX, "goods": "电池"})["status"], "refused")

    def test_rates_show_sea_and_air_together(self):
        result = quote({**BOX, "origin_province": "上海", "destination_zip": "02110"})
        self.assertEqual(result["sea"]["status"], "estimated")
        self.assertEqual(set(prices(result["us_air"])), {"AIR-EXP-G", "AIR-LINE-G"})
        self.assertNotIn("us_air", quote({**BOX, "direction": "us_cn", "origin_province": "上海"}))


class UsAirFlowTests(unittest.TestCase):
    def task(self, **changes):
        fields = {**BOX, "origin_province": "上海", "destination_zip": "02110", **changes}
        return {"id": "air-flow", "fields": fields, "quote": quote(fields), "checks": None, "selected_service": None}

    def test_choose_an_air_line_and_print_the_checklist(self):
        from parcel.domain import select_service, shipment_check, task_progress, summary_html, company_steps
        task = self.task()
        chosen = select_service(task, "AIR-LINE-G")
        self.assertEqual((chosen["kind"], chosen["known_subtotal"], chosen["by_air"], chosen["charged_kg"]), ("sea", 15 * 96, True, 15))
        self.assertEqual(task_progress(task)["steps"][1]["status"], "complete")
        task["fields"].update({"sender_name": "张三", "sender_phone": "+86 13800000000", "sender_address": "上海市浦东新区示例路 88 号", "recipient_name": "John Smith", "recipient_phone": "617-555-0100", "recipient_address": "1 Main St, Boston, MA 02110",
                               "items": [{"description": "Cotton T-shirt", "quantity": 5, "unit_price": 8}]})
        task["checks"] = shipment_check(task)
        self.assertTrue(task_progress(task)["ready_for_summary"])
        page = summary_html(task)
        self.assertIn("空运寄件清单", page); self.assertIn("空派专线普货", page); self.assertNotIn("海运寄件清单", page)
        self.assertIn("空运发出", company_steps(task)[-1]["zh"])

    def test_air_line_must_be_in_the_current_quote(self):
        from parcel.domain import select_service, ValidationError
        with self.assertRaises(ValidationError): select_service(self.task(), "AIR-EXP-S")  # clothes are general goods


if __name__ == "__main__":
    unittest.main()
