"""Simulated payment for the company's own lines: prepay the estimate, then settle the difference after weighing.

Nothing is charged: "paying" only records the method and time. Every amount comes from the server's own
prices (the chosen line's estimate, then the same line priced at the warehouse's measured weight and size),
never from the browser.
"""
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from .domain import ValidationError, company_kind, quote, task_progress

METHODS = {"wechat": ("微信支付", "WeChat Pay"), "alipay": ("支付宝", "Alipay"), "card": ("银行卡", "Bank card")}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _money(value):
    return float(Decimal(str(value)).quantize(Decimal("0.01"), ROUND_HALF_UP))


def _method(method):
    if method not in METHODS: raise ValidationError("请选择付款方式。")
    zh, en = METHODS[method]
    return {"method": method, "method_zh": zh, "method_en": en}


def pay_deposit(task, method):
    """Prepay the chosen line's estimate once everything online is filled in."""
    if (task.get("payment") or {}).get("deposit"): raise ValidationError("已经预付过了。")
    selected = task.get("selected_service") or {}
    if not company_kind(task) or not selected.get("service"):
        raise ValidationError("请先选一个渠道。")
    if not task_progress(task).get("ready_for_summary"):
        raise ValidationError("收件人和货品填好、检查通过后才能付款。")
    task["payment"] = {"service": selected["service"], "name": selected.get("name"), "name_en": selected.get("name_en"),
                       "kind": company_kind(task), "status": "deposit_paid",
                       "deposit": {"amount": _money(selected["known_subtotal"]), "charged_kg": selected.get("charged_kg"), "paid_at": _now(), **_method(method)}}
    return task["payment"]


def _priced(fields, code):
    """The same line priced for the given parcel, or None if it no longer carries it."""
    result = quote(fields)
    for key in ("sea", "us_air", "air"):
        offer = result.get(key) or {}
        for option in offer.get("options", []):
            if option.get("code") == code:
                return option, offer
    return None, None


def weigh(task, weight_kg, length_cm, width_cm, height_cm):
    """The warehouse (or pickup) records what it measured; the difference to the prepayment is worked out here."""
    payment = task.get("payment") or {}
    if payment.get("status") != "deposit_paid": raise ValidationError("这票还没有预付，或者已经称过重了。")
    try:
        measured = {"weight_kg": float(weight_kg), "length_cm": float(length_cm), "width_cm": float(width_cm), "height_cm": float(height_cm)}
    except (TypeError, ValueError):
        raise ValidationError("请填写称出的重量和箱子尺寸。")
    if any(value <= 0 or value > 1000 for value in measured.values()): raise ValidationError("重量和尺寸要大于 0。")
    option, offer = _priced({**(task.get("fields") or {}), **measured}, payment["service"])
    if not option: raise ValidationError("按称出的重量和尺寸，这个渠道不收这箱货，请转人工处理。")
    total = _money(option["total"])
    diff = _money(Decimal(str(total)) - Decimal(str(payment["deposit"]["amount"])))
    charged = option.get("charged_kg") or offer.get("charged_kg") or offer.get("billable_kg")
    payment["weighed"] = {**measured, "charged_kg": charged, "total": total, "at": _now()}
    payment["difference"] = diff
    if diff > 0:
        payment["status"] = "balance_due"
    elif diff < 0:
        payment["status"] = "settled"
        payment["refund"] = {"amount": -diff, "at": _now(), "method": payment["deposit"]["method"],
                             "method_zh": payment["deposit"]["method_zh"], "method_en": payment["deposit"]["method_en"]}
    else:
        payment["status"] = "settled"
    return payment


def pay_balance(task, method):
    payment = task.get("payment") or {}
    if payment.get("status") != "balance_due": raise ValidationError("现在没有需要补的差价。")
    payment["balance"] = {"amount": payment["difference"], "paid_at": _now(), **_method(method)}
    payment["status"] = "settled"
    return payment
