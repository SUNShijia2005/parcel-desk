"""Simulated payment: prepay the estimate, weigh at the warehouse, then pay the difference or get it back."""
import unittest

from parcel import payment
from parcel.domain import ValidationError, quote, select_service, shipment_check, company_steps

BOX = {"origin_province": "上海", "destination_city": "Boston", "destination_state": "MA", "destination_zip": "02110",
       "goods": "衣服", "weight_kg": 15, "length_cm": 50, "width_cm": 40, "height_cm": 30}
PEOPLE = {"sender_name": "张三", "sender_phone": "+86 13800000000", "sender_address": "上海市浦东新区示例路 88 号", "recipient_name": "John Smith", "recipient_phone": "+1 617-555-0100", "recipient_address": "1 Main St, Boston, MA 02110",
          "items": [{"description": "T恤", "quantity": 5, "unit_price": 8}]}


def ready_task(line="STD-G", **changes):
    fields = {**BOX, **changes}
    task = {"id": "pay-flow", "fields": fields, "quote": quote(fields), "checks": None, "selected_service": None}
    select_service(task, line)
    task["fields"].update(PEOPLE)
    task["checks"] = shipment_check(task)
    return task


class PaymentTests(unittest.TestCase):
    def test_prepay_then_pay_the_difference(self):
        task = ready_task()
        deposit = payment.pay_deposit(task, "wechat")["deposit"]
        self.assertEqual((deposit["amount"], deposit["method_zh"]), (15 * 27, "微信支付"))
        result = payment.weigh(task, 17.2, 50, 40, 30)  # heavier than declared: 17.5 kg charged
        self.assertEqual((result["status"], result["weighed"]["total"], result["difference"]), ("balance_due", 17.5 * 27, 2.5 * 27))
        self.assertEqual(payment.pay_balance(task, "alipay")["status"], "settled")
        self.assertTrue(next(step for step in company_steps(task) if step["id"] == "weigh")["done"])

    def test_lighter_parcel_gets_money_back(self):
        task = ready_task()
        payment.pay_deposit(task, "alipay")
        result = payment.weigh(task, 13, 50, 40, 30)
        self.assertEqual((result["status"], result["refund"]["amount"], result["refund"]["method_zh"]), ("settled", 2 * 27, "支付宝"))
        with self.assertRaises(ValidationError): payment.pay_balance(task, "wechat")

    def test_air_line_is_priced_by_its_own_rules(self):
        task = ready_task("AIR-LINE-G")
        self.assertEqual(payment.pay_deposit(task, "wechat")["deposit"]["amount"], 15 * 96)
        self.assertEqual(payment.weigh(task, 16, 50, 40, 30)["weighed"]["total"], 16 * 96)

    def test_a_bank_card_is_a_payment_method(self):
        task = ready_task()
        deposit = payment.pay_deposit(task, "card")["deposit"]
        self.assertEqual((deposit["method"], deposit["method_en"]), ("card", "Bank card"))

    def test_cannot_pay_too_early_twice_or_without_a_method(self):
        task = ready_task()
        with self.assertRaises(ValidationError): payment.pay_deposit(task, "visa")
        early = {**task, "checks": None}
        with self.assertRaises(ValidationError): payment.pay_deposit(early, "wechat")
        payment.pay_deposit(task, "wechat")
        with self.assertRaises(ValidationError): payment.pay_deposit(task, "wechat")
        with self.assertRaises(ValidationError): payment.weigh(task, 0, 50, 40, 30)


class ShipmentStatusTests(unittest.TestCase):
    def test_each_stage_names_the_next_step(self):
        from parcel.domain import shipment_status
        blank = {"id": "s", "fields": {}, "quote": None, "checks": None, "selected_service": None}
        self.assertEqual(shipment_status(blank)["key"], "draft")
        task = ready_task()
        self.assertEqual((shipment_status(task)["key"], shipment_status(task)["view"]), ("pay", "summary"))
        payment.pay_deposit(task, "wechat")
        self.assertEqual(shipment_status(task)["key"], "weighing")
        payment.weigh(task, 17.2, 50, 40, 30)
        self.assertEqual(shipment_status(task)["key"], "balance_due")
        payment.pay_balance(task, "alipay")
        self.assertTrue(shipment_status(task)["done"])


if __name__ == "__main__":
    unittest.main()
