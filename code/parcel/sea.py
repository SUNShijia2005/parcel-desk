"""Parcel Desk's US sea freight: the simulated consolidation company this assistant answers for.

Prices follow a real forwarder's price list (data/parcel/sea_company.json); the simulated company's own
extra rules (12 kg minimum, rounding, mixed boxes, coverage, size limit, remote ZIPs) are listed under "rules".
"""
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
import json
from pathlib import Path
import re

from .regions import resolve_destination, STATES

ROOT = Path(__file__).resolve().parents[2]  # the repository root
SEA = json.loads((ROOT / "data/parcel/sea_company.json").read_text())
MIN_KG = 12
NOT_SERVED = {"AK", "HI", "PR"}
# Words that make a box "sensitive goods" (敏货) or that the company does not carry at all.
SENSITIVE = re.compile(r"食|零食|吃|茶|糖|饼干|坚果|辣条|火锅|调料|酱|干货|奶粉|老干妈|辣椒|腊肉|香肠|肉|蛋|月饼|粽子|小吃|特产|饮料|咖啡|麦片|方便面|螺蛳粉|榨菜|化妆|护肤|面霜|乳液|口红|香水|精油|液体|粉|膏|保健|药|维生素|"
                       r"酒|刀|F\s*牌|名牌|品牌|洗手液|湿巾|湿纸巾|"
                       r"food|snack|tea|candy|cosmetic|skincare|cream|lotion|lipstick|perfume|liquid|powder|medicine|supplement|vitamin|wine|liquor|knife", re.I)
# 内置电池/内电 (built-in batteries) are carried; loose, spare or pure batteries are not.
REFUSED = re.compile(r"纯电|配套电池|(?<!内置)(?<!内)(?<!自带)电池|充电宝|移动电源|管制刀具|易燃|易爆|打火机|烟花|火药|"
                     r"power\s*bank|spare batter|loose batter|(?<!built-in )(?<!built in )(?<!internal )\bbatter(?:y|ies)\b|lighter|firework|explosive|flammable", re.I)


def _zone_from_digit(digit):
    return next((key for key, row in SEA["zones"].items() if digit in row["digits"]), None)


def _state_digit(code):
    """The ZIP first digit covering most of a state's ZIP prefixes."""
    counts = {}
    for low, high in STATES.get(code, {}).get("zip_prefixes", []):
        for prefix in range(low, high + 1):
            counts[prefix // 100] = counts.get(prefix // 100, 0) + 1
    return max(counts, key=counts.get) if counts else None


def destination_zone(fields):
    """(zone key, state, basis) for the US address; basis says whether a ZIP or a city/state decided it."""
    place = resolve_destination(fields.get("destination_city"), fields.get("destination_state"), fields.get("destination_zip"))
    zip_code = str(fields.get("destination_zip") or "").strip()
    if re.fullmatch(r"\d{5}(?:-\d{4})?", zip_code):
        return _zone_from_digit(int(zip_code[0])), place["state"], "zip"
    if place.get("zip_suggestion"):
        return _zone_from_digit(int(str(place["zip_suggestion"])[0])), place["state"], "city"
    if place.get("state"):
        return _zone_from_digit(_state_digit(place["state"])), place["state"], "state"
    return None, None, None


def goods_class(goods):
    """('refused' | 'sensitive' | 'general', the matching words)."""
    text = str(goods or "")
    refused = sorted({m.group(0) for m in REFUSED.finditer(text)})
    if refused: return "refused", refused
    sensitive = sorted({m.group(0) for m in SENSITIVE.finditer(text)})
    return ("sensitive", sensitive) if sensitive else ("general", [])


def _round_up(value, step=Decimal("0.5")):
    return (Decimal(str(value)) / step).to_integral_value(ROUND_CEILING) * step


def quote(fields):
    """Price every Parcel Desk sea channel; see _quote."""
    return _with_notes(_quote(fields))


def _quote(fields):
    """Price every Parcel Desk sea channel that fits this parcel, cheapest first, in CNY (duties included)."""
    needed = [key for key in ("weight_kg", "length_cm", "width_cm", "height_cm") if not fields.get(key)]
    zone, state, basis = destination_zone(fields)
    if not zone: needed.append("destination")
    base = {"company": SEA["company"], "company_en": SEA["company_en"], "simulated": SEA.get("simulated", False),
            "currency": "CNY", "duties_included": SEA["duties_included"],
            "source": SEA["source"], "source_en": SEA["source_en"], "received_on": SEA["received_on"]}
    if needed: return {**base, "status": "needs_input", "missing": needed, "options": []}
    applied = []
    if state in NOT_SERVED:
        applied.append("no_ak_hi_pr")
        return {**base, "status": "not_served", "options": [], "state": state, "rules_applied": applied,
                "message": "海运不送阿拉斯加、夏威夷、波多黎各。"}
    kind, words = goods_class(fields.get("goods"))
    if kind == "refused":
        return {**base, "status": "refused", "options": [], "goods_words": words,
                "message": "这类东西海运不收：" + SEA["goods"]["refused_zh"] + "。"}
    if kind == "sensitive" and re.search(r"[，,、和及与+]|还有|以及", str(fields.get("goods") or "")):
        applied.append("mixed_sensitive")
    dims = sorted((float(fields[k]) for k in ("length_cm", "width_cm", "height_cm")), reverse=True)
    actual = float(fields["weight_kg"])
    volume = dims[0] * dims[1] * dims[2] / SEA["volume_divisor"]
    billable = _round_up(max(actual, volume)); applied.append("round_half_kg")
    charged = billable
    if charged < MIN_KG:
        charged = Decimal(MIN_KG); applied.append("min_12kg")
    girth = dims[0] + 2 * (dims[1] + dims[2])
    if dims[0] >= 240 or girth >= 320:
        applied.append("oversize")
        return {**base, "status": "ask", "options": [], "rules_applied": applied,
                "message": "箱子最长边 240 cm 以上或围长 320 cm 以上，海运不收。"}
    surcharges = [{"key": row["key"], "zh": row["zh"], "en": row["en"], "amount": row["fee"]} for row in SEA["size_surcharges"]
                  if (row["key"] == "longest" and dims[0] > 120) or (row["key"] == "second" and dims[1] > 76) or (row["key"] == "girth" and girth >= 260)]
    options = []
    for channel in SEA["channels"]:
        if channel["goods"] != kind: continue
        tier = next(t for t in reversed(channel["tiers"]) if charged >= t["from_kg"])
        per_kg = Decimal(str(tier[zone]))
        freight = charged * per_kg
        total = freight + sum(Decimal(s["amount"]) for s in surcharges)
        options.append({"code": channel["code"], "zh": channel["zh"], "en": channel["en"], "per_kg": float(per_kg),
                        "tier_from_kg": tier["from_kg"], "freight": float(freight.quantize(Decimal("0.01"), ROUND_HALF_UP)),
                        "total": float(total.quantize(Decimal("0.01"), ROUND_HALF_UP)), "transit_days": channel["transit_days"],
                        "transit_zh": channel["transit_zh"], "transit_en": channel["transit_en"]})
    options.sort(key=lambda o: o["total"])
    return {**base, "status": "estimated", "zone": zone, "zone_zh": SEA["zones"][zone]["zh"], "zone_en": SEA["zones"][zone]["en"],
            "zone_basis": basis, "state": state, "goods_class": kind, "goods_words": words,
            "actual_kg": actual, "volume_kg": round(volume, 2), "billable_kg": float(billable), "charged_kg": float(charged),
            "surcharges": surcharges, "options": options, "compensation_zh": SEA["compensation_zh"],
            "compensation_en": SEA["compensation_en"], "rules_applied": list(dict.fromkeys(applied))}


def _with_notes(result):
    """Spell out each company rule that shaped this price, for the page and the assistant."""
    keys = result.get("rules_applied") or []
    return {**result, "rule_notes": [{"key": k, **SEA["rules"][k]} for k in keys if k in SEA["rules"]],
            "goods_rules": SEA["goods"]}


def rule_text(key, english=False):
    row = SEA["rules"].get(key) or {}
    return row.get("en" if english else "zh", key)


WAREHOUSE = SEA["warehouse"]


def warehouse_text(english=False):
    """Where to send the parcel in China (a simulated address)."""
    w = WAREHOUSE
    if english:
        return f"{w['name_en']}, {w['address_en']}. Recipient: {w['recipient']}, phone {w['phone']}."
    return f"{w['name_zh']}，{w['address_zh']}，收件人写“{w['recipient']}”，电话 {w['phone']}。"
