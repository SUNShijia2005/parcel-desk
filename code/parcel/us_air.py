"""Parcel Desk's China → US air lines: air express (FedEx from Hong Kong) and an air dedicated line.

The simulated company's air prices follow a real forwarder's price list (data/parcel/us_air_company.json).
The list leaves a few weights open (express 20–23 kg, dedicated line 10–11 kg); how this project fills
those gaps is listed under "rules" and shown with each price.
"""
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path
import re

from .sea import goods_class, _round_up

ROOT = Path(__file__).resolve().parents[2]  # the repository root
US_AIR = json.loads((ROOT / "data/parcel/us_air_company.json").read_text())
CODES = {channel["code"] for channel in US_AIR["channels"]}
HALF = Decimal("0.5")
# By air, anything with a battery or electronics goes on the sensitive lines (the sea's 普货 still takes 内电).
ELECTRONIC = re.compile(r"内置电池|内电|自带电池|带电|电子|手机(?!壳)|电脑|笔记本|平板|耳机|手表|相机|充电器|电动|家电|吹风机|"
                        r"laptop|phone|tablet|headphone|earbud|camera|electronic", re.I)


def _money(value):
    return float(Decimal(value).quantize(Decimal("0.01"), ROUND_HALF_UP))


def air_goods_class(goods):
    """('refused' | 'sensitive' | 'general', the matching words, extra rule keys)."""
    kind, words = goods_class(goods)
    if kind == "refused": return kind, words, []
    applied = []
    if kind == "sensitive" and re.search(r"[，,、和及与+]|还有|以及", str(goods or "")): applied.append("mixed_sensitive")
    electronic = sorted({m.group(0) for m in ELECTRONIC.finditer(str(goods or ""))})
    if electronic:
        if kind == "general": applied.append("air_electronics")
        return "sensitive", sorted(set(words) | set(electronic)), applied
    return kind, words, applied


def _express(channel, billable):
    """Price per kg by weight band; under the minimum there is no listed price."""
    if billable < channel["min_kg"]:
        return None, ["express_under_6kg"]
    bands = channel["bands"]
    for band in bands[:-1]:
        if billable <= band["up_to_kg"]:
            per_kg = Decimal(str(band["per_kg"]))
            return {"charged_kg": billable, "per_kg": float(per_kg), "freight": billable * per_kg, "fee": Decimal(0),
                    "basis_zh": f"{band['per_kg']:g} 元/kg × {float(billable):g} kg", "basis_en": f"CNY {band['per_kg']:g}/kg × {float(billable):g} kg"}, []
    top = bands[-1]
    charged = max(billable, Decimal(str(top["min_charged_kg"])))
    per_kg, fee = Decimal(str(top["per_kg"])), Decimal(str(top["per_shipment"]))
    applied = ["express_20_23"] if billable < top["min_charged_kg"] else []
    return {"charged_kg": charged, "per_kg": float(per_kg), "freight": charged * per_kg, "fee": fee,
            "basis_zh": f"{top['per_kg']:g} 元/kg × {float(charged):g} kg + 操作费 {top['per_shipment']:g} 元/票",
            "basis_en": f"CNY {top['per_kg']:g}/kg × {float(charged):g} kg + CNY {top['per_shipment']:g} handling per shipment"}, applied


def _dedicated(channel, billable):
    """First 0.5 kg plus each further 0.5 kg up to 10 kg; above that a flat price per kg."""
    applied = []
    charged = billable
    if charged < channel["min_kg"]:
        charged = Decimal(str(channel["min_kg"])); applied.append("line_min_2kg")
    if charged <= channel["first_extra_up_to_kg"]:
        extra_halves = int(charged / HALF) - 1
        freight = Decimal(str(channel["first_half_kg"])) + extra_halves * Decimal(str(channel["extra_half_kg"]))
        return {"charged_kg": charged, "per_kg": None, "freight": freight, "fee": Decimal(0),
                "basis_zh": f"首重 0.5 kg {channel['first_half_kg']:g} 元 + 续重 {extra_halves} × {channel['extra_half_kg']:g} 元（计费 {float(charged):g} kg）",
                "basis_en": f"First 0.5 kg CNY {channel['first_half_kg']:g} + {extra_halves} × CNY {channel['extra_half_kg']:g} per extra 0.5 kg ({float(charged):g} kg)"}, applied
    if charged < channel["bulk_min_kg"]:
        charged = Decimal(str(channel["bulk_min_kg"])); applied.append("line_10_11")
    per_kg = Decimal(str(channel["bulk_per_kg"]))
    return {"charged_kg": charged, "per_kg": float(per_kg), "freight": charged * per_kg, "fee": Decimal(0),
            "basis_zh": f"{channel['bulk_per_kg']:g} 元/kg × {float(charged):g} kg", "basis_en": f"CNY {channel['bulk_per_kg']:g}/kg × {float(charged):g} kg"}, applied


def quote(fields):
    """Price every Parcel Desk China → US air line that fits this parcel, cheapest first, in CNY."""
    base = {"company": US_AIR["company"], "company_en": US_AIR["company_en"], "simulated": US_AIR["simulated"], "currency": "CNY",
            "service_zh": US_AIR["service"], "service_en": US_AIR["service_en"],
            "source": US_AIR["source"], "source_en": US_AIR["source_en"], "received_on": US_AIR["received_on"],
            "remote_zh": US_AIR["remote_zh"], "remote_en": US_AIR["remote_en"], "goods_rules": US_AIR["goods"]}
    needed = [key for key in ("weight_kg", "length_cm", "width_cm", "height_cm") if not fields.get(key)]
    if needed: return {**base, "status": "needs_input", "missing": needed, "options": [], "unavailable": []}
    kind, words, applied = air_goods_class(fields.get("goods"))
    if kind == "refused":
        return {**base, "status": "refused", "options": [], "unavailable": [], "goods_words": words,
                "message": "这类东西空运不收：" + US_AIR["goods"]["refused_zh"] + "。"}
    dims = sorted((float(fields[k]) for k in ("length_cm", "width_cm", "height_cm")), reverse=True)
    actual = float(fields["weight_kg"])
    volume_cm3 = dims[0] * dims[1] * dims[2]
    applied.append("round_half_kg")
    options, unavailable = [], []
    for channel in US_AIR["channels"]:
        if channel["goods"] != kind: continue
        volume = volume_cm3 / channel["volume_divisor"]
        billable = _round_up(max(actual, volume))
        price, rules = (_express if channel["line"] == "express" else _dedicated)(channel, billable)
        applied += rules
        if price is None:
            unavailable.append({"code": channel["code"], "zh": channel["zh"], "en": channel["en"],
                                "reason_zh": "6 kg 以下单独询价", "reason_en": "Under 6 kg is priced on request"})
            continue
        total = price["freight"] + price["fee"]
        compensation = US_AIR["compensation"][channel["line"]]
        options.append({"code": channel["code"], "line": channel["line"], "zh": channel["zh"], "en": channel["en"],
                        "per_kg": price["per_kg"], "charged_kg": float(price["charged_kg"]), "volume_kg": round(volume, 2),
                        "volume_divisor": channel["volume_divisor"], "freight": _money(price["freight"]), "fee": _money(price["fee"]),
                        "total": _money(total), "basis_zh": price["basis_zh"], "basis_en": price["basis_en"],
                        "transit_days": channel["transit_days"], "transit_zh": channel["transit_zh"], "transit_en": channel["transit_en"],
                        "duties_included": bool(channel.get("duties_included")),
                        "compensation_zh": compensation["zh"], "compensation_en": compensation["en"]})
    options.sort(key=lambda o: o["total"])
    keys = list(dict.fromkeys(applied))
    return {**base, "status": "estimated", "goods_class": kind, "goods_words": words, "actual_kg": actual,
            "options": options, "unavailable": unavailable, "rules_applied": keys,
            "rule_notes": [{"key": k, **US_AIR["rules"][k]} for k in keys if k in US_AIR["rules"]]}
