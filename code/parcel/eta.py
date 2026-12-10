"""Estimated delivery dates and each shipment's progress, the way shopping sites show a parcel's journey.

The company is simulated, so the time each stage takes is the company's own planning figure (shortest–longest
days, below), plus each line's published transit time. Stages that have happened carry their real date (payment
and weighing from the payment record, the rest from the staff console); every stage after the last real one is
estimated forward from it. Before payment the estimate starts today. Nothing here is promised to the customer:
the page always says "estimated".
"""
from datetime import date, datetime, timedelta, timezone

from . import sea, us_air

# Planning figures (days, shortest–longest) for the stages around the line's own transit time.
TO_US = {
    "weighed": (3, 5),            # domestic courier to the warehouse 2–3 days, then 1–2 days to receive and weigh
    "departed_sea": (2, 7),       # the next weekly sailing
    "departed_air": (1, 2),       # the next flight
    "out_for_delivery": (1, 2),   # handed to the US courier after arrival
    "delivered": (1, 3),
}
HOME = {
    "weighed": (1, 3),            # booking the free pickup
    "departed": (1, 2),
    "arrived": (1, 3),            # 1–3 days by air to Chinese customs
    "cleared": (8, 12),           # about 10 days to clear
    "out_for_delivery": (1, 2),
    "delivered": (1, 3),
}
LABELS = {
    "paid": ("已付款", "Paid"),
    "weighed": ("仓库收货称重", "Weighed at the warehouse"),
    "weighed_home": ("上门取件称重", "Picked up and weighed"),
    "departed_sea": ("装船发出", "Shipped"),
    "departed_air": ("空运起飞", "Flown out"),
    "arrived": ("到达美国", "Arrived in the US"),
    "arrived_home": ("到达国内海关", "Arrived at Chinese customs"),
    "cleared": ("清关完成", "Cleared customs"),
    "out_for_delivery": ("派送中", "Out for delivery"),
    "delivered": ("已签收", "Delivered"),
}
# What the staff console may record, in order, after the payment is settled.
STAFF_STAGES = {"sea": ["departed", "arrived", "out_for_delivery", "delivered"],
                "air": ["departed", "arrived", "cleared", "out_for_delivery", "delivered"]}
DEFAULT_TRANSIT = (22, 26)


def transit_days(code):
    """The published transit time of one China → US line, by its code."""
    for channel in sea.SEA["channels"] + us_air.US_AIR["channels"]:
        if channel["code"] == code: return tuple(channel["transit_days"])
    return DEFAULT_TRANSIT


def plan(kind, by_air=False, transit=None):
    """The stages of one shipment as (key, label key, (shortest, longest) days after the previous stage)."""
    if kind == "air":
        return [("paid", "paid", (0, 0)), ("weighed", "weighed_home", HOME["weighed"]), ("departed", "departed_air", HOME["departed"]),
                ("arrived", "arrived_home", HOME["arrived"]), ("cleared", "cleared", HOME["cleared"]),
                ("out_for_delivery", "out_for_delivery", HOME["out_for_delivery"]), ("delivered", "delivered", HOME["delivered"])]
    transit = tuple(transit or DEFAULT_TRANSIT)
    return [("paid", "paid", (0, 0)), ("weighed", "weighed", TO_US["weighed"]),
            ("departed", "departed_air" if by_air else "departed_sea", TO_US["departed_air" if by_air else "departed_sea"]),
            ("arrived", "arrived", transit), ("out_for_delivery", "out_for_delivery", TO_US["out_for_delivery"]),
            ("delivered", "delivered", TO_US["delivered"])]


def _local_date(value):
    """The calendar day of a stored UTC time, on this computer's clock."""
    return datetime.fromisoformat(value).astimezone().date()


def _today():
    return datetime.now(timezone.utc).astimezone().date()


def window(kind, by_air=False, transit=None, start=None):
    """Earliest and latest delivery day if paid on `start` (today by default)."""
    start = start or _today()
    low = high = 0
    for _, _, (shortest, longest) in plan(kind, by_air, transit):
        low += shortest; high += longest
    return (start + timedelta(days=low)).isoformat(), (start + timedelta(days=high)).isoformat()


def add_windows(offer, kind, by_air=False):
    """Give every priced option of a quote its estimated delivery window (when paid today)."""
    for option in (offer or {}).get("options", []):
        transit = option.get("transit_days") if kind == "sea" else None
        option["eta_from"], option["eta_to"] = window(kind, by_air, transit)
    return offer


def happened(task):
    """The day each stage actually took place, from the payment record and the staff console."""
    payment = task.get("payment") or {}
    done = {}
    if (payment.get("deposit") or {}).get("paid_at"): done["paid"] = payment["deposit"]["paid_at"]
    if (payment.get("weighed") or {}).get("at"): done["weighed"] = payment["weighed"]["at"]
    done.update((task.get("shipping") or {}).get("events") or {})
    return done


def timeline(task, today=None):
    """Every stage with its real date or its estimated window, the current stage, and the delivery estimate."""
    from .domain import company_kind
    kind = company_kind(task)
    if not kind: return None
    selected = task.get("selected_service") or {}
    by_air = bool(selected.get("by_air"))
    transit = selected.get("transit_days") or (transit_days(selected.get("service")) if kind == "sea" else None)
    today = today or _today()
    done = happened(task)
    low = high = today
    stages, current = [], None
    for key, label, (shortest, longest) in plan(kind, by_air, transit):
        zh, en = LABELS[label]
        if key in done:
            day = _local_date(done[key])
            low = high = day
            current = key
            stages.append({"key": key, "zh": zh, "en": en, "done": True, "date": day.isoformat()})
        else:
            low += timedelta(days=shortest); high += timedelta(days=longest)
            # A late stage is never estimated in the past: it can happen today at the earliest.
            low, high = max(low, today), max(high, today)
            stages.append({"key": key, "zh": zh, "en": en, "done": False, "from": low.isoformat(), "to": high.isoformat()})
    last = stages[-1]
    return {"stages": stages, "current": current, "delivered": last["done"],
            "eta_from": last.get("date") or last["from"], "eta_to": last.get("date") or last["to"]}


def next_staff_stage(task):
    """The stage the staff console can record next, or None (not settled yet, or already delivered)."""
    from .domain import company_kind
    kind = company_kind(task)
    if not kind or (task.get("payment") or {}).get("status") != "settled": return None
    done = happened(task)
    return next((key for key in STAFF_STAGES[kind] if key not in done), None)


def advance(task, stage):
    """Record that the shipment reached `stage` now; stages go strictly in order, after the payment is settled."""
    from .domain import ValidationError
    expected = next_staff_stage(task)
    if expected is None:
        raise ValidationError("运费结清以后才能更新物流，已签收的寄件也不能再改。")
    if stage != expected:
        raise ValidationError("物流要按顺序更新。")
    task.setdefault("shipping", {}).setdefault("events", {})[stage] = datetime.now(timezone.utc).isoformat()
    return timeline(task)
