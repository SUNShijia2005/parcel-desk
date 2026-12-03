"""Cart and order list: the chosen line and amount for each shipment, and taking a shipment out of the cart."""
import unittest

import app


def shipment(payment=None):
    return {"id": "c", "fields": {}, "selected_service": {"service": "STD-G", "kind": "sea", "name": "海运普船普货", "name_en": "Standard ship, general goods",
                                                         "known_subtotal": 294.0}, "payment": payment}


class LineSummaryTests(unittest.TestCase):
    def test_estimate_before_payment(self):
        line = app.line_summary(shipment())
        self.assertEqual((line["amount"], line["amount_kind"], line["paid"]), (294.0, "estimate", False))

    def test_prepaid_then_final(self):
        self.assertEqual(app.line_summary(shipment({"status": "deposit_paid", "deposit": {"amount": 300.0}}))["amount_kind"], "prepaid")
        line = app.line_summary(shipment({"status": "settled", "deposit": {"amount": 300.0}, "weighed": {"total": 315.0}}))
        self.assertEqual((line["amount"], line["amount_kind"], line["paid"]), (315.0, "final", True))

    def test_no_line_no_summary(self):
        self.assertIsNone(app.line_summary({"fields": {}, "selected_service": None}))


if __name__ == "__main__":
    unittest.main()


class CurrentNameTests(unittest.TestCase):
    def test_old_saved_name_shows_as_the_line_is_called_now(self):
        old = {"service": "ZIM-G", "kind": "sea", "name": "海运以星普货", "name_en": "ZIM, general goods", "known_subtotal": 420.0}
        line = app.line_summary({"fields": {}, "selected_service": old, "payment": None})
        self.assertEqual((line["name"], line["name_en"]), ("海运快船普货", "Fast ship, general goods"))
        self.assertEqual(app.public_task({"id": "x", "fields": {}, "selected_service": old, "messages": []})["selected_service"]["name"], "海运快船普货")
