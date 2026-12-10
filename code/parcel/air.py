"""Parcel Desk's US → China luggage by air, the simulated company's line for the way home.

Prices and box limits follow a real forwarder's luggage price list (data/parcel/air_return.json); rules the
list leaves open (rounding to the jin, combined weight, one clearance fee, brand-new items) are the simulated
company's own and are listed under "rules".
"""
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]  # the repository root
AIR = json.loads((ROOT / "data/parcel/air_return.json").read_text())
JIN = Decimal(str(AIR["jin_kg"]))
# Chinese customs bans these in returning luggage; the whole shipment is destroyed if one turns up.
REFUSED = re.compile(r"纯电|(?<!内置)(?<!内)(?<!自带)电池|充电宝|移动电源|黄金|金饰|金条|银饰|银器|珠宝|首饰|磁铁|"
                     r"食品|食物|零食|吃的|奶粉|糖果|巧克力|饼干|坚果|肉|茶叶|咖啡|保健品|维生素|鱼油|蛋白粉|药|"
                     r"刀|香薰|香水|粉末|燕窝|樟脑丸|喷雾|香烟|烟|贝壳|汽车零件|车零件|现金|钥匙|拉炮|仿|盗版|"
                     r"种子|植物|动物|皮毛|易燃|易爆|枪|武器|弹药|气体|"
                     r"batter|power\s*bank|gold|silver|jewel|magnet|food|snack|candy|chocolate|cookie|nut|meat|coffee|"
                     r"vitamin|supplement|medicine|knife|perfume|spray|cigarette|cash|keys?\b|seed|plant|weapon|gun", re.I)
NEW_ITEMS = re.compile(r"全新|新买|没用过|未拆|brand[\s-]*new|\bnew\b", re.I)


def goods_words(goods):
    return sorted({m.group(0) for m in REFUSED.finditer(str(goods or ""))})


def _money(value):
    return float(Decimal(value).quantize(Decimal("0.01"), ROUND_HALF_UP))


def box_surcharges(dims, actual, volume):
    box = AIR["box"]
    rows = []
    if dims[0] >= box["longest_cm"]: rows.append(("longest", f"最长边 {dims[0]:g} cm，超过 118 cm", f"Longest side {dims[0]:g} cm, over 118 cm", box["fee"]))
    if dims[1] >= box["second_cm"]: rows.append(("second", f"第二长边 {dims[1]:g} cm，超过 74 cm", f"Second side {dims[1]:g} cm, over 74 cm", box["fee"]))
    if actual > box["actual_kg"]: rows.append(("actual", f"实重 {actual:g} kg，超过 25 kg", f"Actual weight {actual:g} kg, over 25 kg", box["fee"]))
    if volume > box["volume_kg"]: rows.append(("volume", f"体积重 {volume:.1f} kg，超过 30 kg", f"Volume weight {volume:.1f} kg, over 30 kg", box["fee"]))
    girth = (dims[1] + dims[2]) * 2 + dims[0]
    if girth > box["girth_big_cm"]: rows.append(("girth", f"围长 {girth:g} cm，超过 300 cm", f"Girth {girth:g} cm, over 300 cm", box["girth_big_fee"]))
    elif girth > box["girth_cm"]: rows.append(("girth", f"围长 {girth:g} cm，超过 260 cm", f"Girth {girth:g} cm, over 260 cm", box["girth_fee"]))
    return [{"key": key, "zh": zh, "en": en, "amount": fee} for key, zh, en, fee in rows]


def quote(fields):
    base = {"company": AIR["company"], "company_en": AIR["company_en"], "simulated": AIR["simulated"], "currency": "CNY",
            "service_zh": AIR["service"], "service_en": AIR["service_en"], "source": AIR["source"], "source_en": AIR["source_en"],
            "transit_zh": AIR["transit_zh"], "transit_en": AIR["transit_en"], "pickup_zh": AIR["pickup_zh"], "pickup_en": AIR["pickup_en"],
            "delivery_zh": AIR["delivery_zh"], "delivery_en": AIR["delivery_en"], "refused_zh": AIR["refused_zh"], "refused_en": AIR["refused_en"],
            "compensation_zh": AIR["compensation_zh"], "compensation_en": AIR["compensation_en"],
            "box_rule_zh": AIR["box_rule_zh"], "box_rule_en": AIR["box_rule_en"]}
    needed = [key for key in ("weight_kg", "length_cm", "width_cm", "height_cm") if not fields.get(key)]
    if needed: return _with_notes({**base, "status": "needs_input", "missing": needed, "options": []})
    words = goods_words(fields.get("goods"))
    if words:
        return _with_notes({**base, "status": "refused", "options": [], "goods_words": words,
                            "message": "这些东西不能寄回国（海关会销毁整批）：" + "、".join(words) + "。"})
    applied = ["round_jin", "insurance"]
    dims = sorted((float(fields[k]) for k in ("length_cm", "width_cm", "height_cm")), reverse=True)
    actual = float(fields["weight_kg"])
    volume = dims[0] * dims[1] * dims[2] / AIR["volume_divisor"]
    billable = Decimal(str(max(actual, volume)))
    jin = (billable / JIN).to_integral_value(ROUND_CEILING)
    surcharges = box_surcharges(dims, actual, volume)
    if surcharges: applied.append("box_limits")
    extra = sum(Decimal(row["amount"]) for row in surcharges) + AIR["insurance_per_box"]
    new_items = bool(NEW_ITEMS.search(str(fields.get("goods") or "")))
    options, unavailable = [], []
    for channel in AIR["channels"]:
        tier = next((t for t in reversed(channel["tiers"]) if billable >= t["from_kg"]), None)
        reason = None
        if channel.get("min_kg") and billable < channel["min_kg"]:
            reason = ("所有物品加起来满 21 kg 才能走这个渠道。", "Needs at least 21 kg in total."); applied.append("min_21kg")
        elif channel["duties_included"] and new_items:
            reason = ("全新物品不包税，请选自己清关的渠道。", "Brand-new items are not covered; choose the line where you clear customs."); applied.append("new_items")
        if reason:
            unavailable.append({"code": channel["code"], "zh": channel["zh"], "en": channel["en"], "reason_zh": reason[0], "reason_en": reason[1]})
            continue
        if tier.get("first_jin"):
            freight = Decimal(tier["first_jin"]) + Decimal(str(tier["per_jin"])) * (jin - 1)
            basis_zh, basis_en = f"首斤 {tier['first_jin']} 元 + {tier['per_jin']:g} 元/斤 × {jin - 1} 斤", f"CNY {tier['first_jin']} for the first 1.1 lb + CNY {tier['per_jin']:g} × {jin - 1} more 1.1 lb steps"
        else:
            freight = Decimal(str(tier["per_jin"])) * jin
            basis_zh, basis_en = f"{tier['per_jin']:g} 元/斤 × {jin} 斤", f"CNY {tier['per_jin']:g} × {jin} steps of 1.1 lb"
        if channel["clearance_fee"]: applied.append("clearance_once")
        total = freight + Decimal(channel["clearance_fee"]) + extra
        options.append({"code": channel["code"], "zh": channel["zh"], "en": channel["en"], "per_jin": tier["per_jin"], "jin": int(jin),
                        "freight": _money(freight), "clearance_fee": channel["clearance_fee"], "insurance": AIR["insurance_per_box"],
                        "total": _money(total), "basis_zh": basis_zh, "basis_en": basis_en, "duties_included": channel["duties_included"],
                        "transit_zh": AIR["transit_zh"], "transit_en": AIR["transit_en"], "needs_zh": channel["needs_zh"], "needs_en": channel["needs_en"],
                        "storage_zh": channel.get("storage_zh"), "storage_en": channel.get("storage_en")})
    options.sort(key=lambda row: row["total"])
    return _with_notes({**base, "status": "estimated", "actual_kg": actual, "volume_kg": round(volume, 2), "billable_kg": float(billable),
                        "jin": int(jin), "surcharges": surcharges, "options": options, "unavailable": unavailable,
                        "new_items": new_items, "rules_applied": list(dict.fromkeys(applied))})


def _with_notes(result):
    keys = result.get("rules_applied") or []
    return {**result, "rule_notes": [{"key": k, **AIR["rules"][k]} for k in keys if k in AIR["rules"]]}
