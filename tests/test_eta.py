import unittest
from datetime import date, timedelta

from parcel import eta
from parcel.domain import ValidationError, quote, shipment_status


def settled_task(direction="cn_us", service="STD-G", kind="sea", by_air=False):
    """A shipment that has been prepaid, weighed and paid in full: ready to leave."""
    return {"id": "t1", "fields": {"direction": direction},
            "selected_service": {"service": service, "kind": kind, "by_air": by_air},
            "payment": {"status": "settled", "deposit": {"paid_at": "2026-12-01T17:00:00+00:00"},
                        "weighed": {"at": "2026-12-04T17:00:00+00:00"}}}


class WindowTests(unittest.TestCase):
    def test_sea_window_adds_every_stage(self):
        start = date(2026, 12, 1)
        # weighed 3–5, weekly sailing 2–7, transit 22–26, to the courier 1–2, delivered 1–3
        self.assertEqual(eta.window("sea", False, (22, 26), start), ((start + timedelta(days=29)).isoformat(), (start + timedelta(days=43)).isoformat()))

    def test_air_lines_wait_for_a_flight_not_a_sailing(self):
        start = date(2026, 12, 1)
        self.assertEqual(eta.window("sea", True, (5, 7), start), ((start + timedelta(days=11)).isoformat(), (start + timedelta(days=19)).isoformat()))

    def test_luggage_home_includes_customs(self):
        start = date(2026, 12, 1)
        self.assertEqual(eta.window("air", start=start), ((start + timedelta(days=13)).isoformat(), (start + timedelta(days=25)).isoformat()))

    def test_quote_options_carry_a_window(self):
        result = quote({"direction": "cn_us", "origin_province": "上海", "destination_zip": "98101", "goods": "衣服",
                        "weight_kg": 8, "length_cm": 40, "width_cm": 30, "height_cm": 30})
        for key in ("sea", "us_air"):
            for option in result[key]["options"]:
                self.assertLessEqual(option["eta_from"], option["eta_to"])


class TimelineTests(unittest.TestCase):
    def test_real_dates_then_estimates_from_the_last_one(self):
        line = eta.timeline(settled_task(), today=date(2026, 12, 4))
        self.assertEqual([s["key"] for s in line["stages"]], ["paid", "weighed", "departed", "arrived", "out_for_delivery", "delivered"])
        self.assertEqual(line["current"], "weighed")
        departed = line["stages"][2]
        self.assertFalse(departed["done"])
        weighed = eta._local_date("2026-12-04T17:00:00+00:00")  # the calendar day on this computer's clock
        self.assertEqual((departed["from"], departed["to"]), ((weighed + timedelta(days=2)).isoformat(), (weighed + timedelta(days=7)).isoformat()))

    def test_late_stages_are_never_estimated_in_the_past(self):
        line = eta.timeline(settled_task(), today=date(2027, 3, 1))
        self.assertTrue(all(s["from"] >= "2027-03-01" for s in line["stages"] if not s["done"]))

    def test_home_line_has_a_customs_stage(self):
        line = eta.timeline(settled_task("us_cn", "AIR-2", "air"), today=date(2026, 12, 4))
        self.assertIn("cleared", [s["key"] for s in line["stages"]])


class StaffStageTests(unittest.TestCase):
    def test_stages_go_in_order_and_end_delivered(self):
        task = settled_task()
        with self.assertRaises(ValidationError): eta.advance(task, "arrived")
        for stage in ["departed", "arrived", "out_for_delivery"]:
            eta.advance(task, stage)
        self.assertEqual(shipment_status(task)["key"], "out_for_delivery")
        eta.advance(task, "delivered")
        status = shipment_status(task)
        self.assertEqual((status["key"], status["delivered"]), ("delivered", True))
        self.assertIsNone(eta.next_staff_stage(task))
        with self.assertRaises(ValidationError): eta.advance(task, "delivered")

    def test_nothing_ships_before_the_difference_is_paid(self):
        task = settled_task()
        task["payment"]["status"] = "balance_due"
        with self.assertRaises(ValidationError): eta.advance(task, "departed")

    def test_in_transit_status_after_departure(self):
        task = settled_task()
        eta.advance(task, "departed")
        self.assertEqual(shipment_status(task)["key"], "in_transit")


if __name__ == "__main__":
    unittest.main()
