"""United States → mainland China: reference rates (USD) and a China import-tax estimate.

Rates: FedEx Standard List Rates 2026, U.S. export to zone N (pp. 64–65), whole pounds 1–100.
Billing: actual weight and dimensional weight (L×W×H in inches ÷ 139) are each rounded up to the
next pound; the higher one is charged. Import tax: China's simplified levy on personal items sent
by post or express (13 %, 20 % or 50 %), waived when the tax is CNY 50 or less; a shipment over
CNY 2,000 usually has to be cleared as goods unless it is one indivisible personal item.
"""
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
import json
import math
from pathlib import Path
import re
from .transit import transit

ROOT = Path(__file__).resolve().parents[2]  # the repository root
RATES = json.loads((ROOT / "data/parcel/rates_us_export.json").read_text())
LB_PER_KG = Decimal("2.20462262")
CM_PER_IN = Decimal("2.54")
DIM_DIVISOR = Decimal(139)
MAX_TABLE_LB = 100
# Reference only: CFETS USD/CNY central parity on 2026-11-19 (6.7128). Editable in one place.
USD_CNY = {"rate": Decimal("6.7128"), "date": "2026-11-19",
           "source": "中国外汇交易中心人民币汇率中间价（新华社 2026-11-19 公布）"}
TAX_LIMIT_CNY = Decimal(2000)
TAX_WAIVER_CNY = Decimal(50)
TAX_CATEGORIES = {
    "13": {"rate": Decimal("0.13"), "zh": "书报、电脑相机手机等数码产品、食品饮料、玩具、家具、药品", "en": "books, computers/cameras/phones, food, toys, furniture, medicine"},
    "20": {"rate": Decimal("0.20"), "zh": "衣服鞋包、纺织品、运动用品、自行车及其他未列明物品", "en": "clothing, shoes, bags, textiles, sports goods, bicycles and other items"},
    "50": {"rate": Decimal("0.50"), "zh": "烟酒、珠宝玉石、高尔夫用品、高档手表、高档化妆品、电池", "en": "tobacco, alcohol, jewellery, golf, luxury watches and cosmetics, batteries"},
}
CATEGORY_WORDS = [
    ("50", r"烟|酒|珠宝|玉石|钻石|高尔夫|名表|劳力士|香水|电池|cigar|wine|whisk|liquor|jewel|golf|rolex|perfume|batter"),
    ("13", r"书|杂志|电脑|笔记本|相机|手机|平板|耳机|奶粉|食品|零食|咖啡|茶|维生素|保健|玩具|乐高|家具|药|book|magazine|laptop|computer|camera|phone|ipad|tablet|headphone|airpods|formula|food|snack|coffee|vitamin|toy|lego|furniture|medicine"),
    ("20", r"衣|裤|恤|鞋|包|袜|帽|围巾|毛巾|运动|自行车|化妆|护肤|cloth|shirt|pant|jean|shoe|sneaker|bag|sock|hat|scarf|towel|sport|bicycle|bike|cosmetic|skincare"),
]


def _money(value):
    return float(Decimal(value).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def _up(value):
    # Tolerance absorbs cm/kg rounding of values the user typed in inches or pounds (12 in → 30.5 cm → 12.008 in).
    return int(math.ceil(float(value) - 0.02))


def billable_pounds(weight_kg, length_cm, width_cm, height_cm):
    actual_lb = max(1, _up(Decimal(str(weight_kg)) * LB_PER_KG))
    inches = [max(1, _up(Decimal(str(v)) / CM_PER_IN)) for v in (length_cm, width_cm, height_cm)]
    dim_exact = Decimal(inches[0] * inches[1] * inches[2]) / DIM_DIVISOR
    dim_lb = int(dim_exact.to_integral_value(rounding=ROUND_CEILING))
    ordered = sorted(inches, reverse=True)
    reasons = [code for code, hit in [("longest_side", ordered[0] > 96), ("length_girth", ordered[0] + 2 * (ordered[1] + ordered[2]) > 130),
                                       ("actual_weight", actual_lb > 110)] if hit]
    billable = max(actual_lb, dim_lb)
    return {"actual_lb": actual_lb, "dimensional_lb": dim_lb, "dimensional_exact": round(float(dim_exact), 2),
            "inches": inches, "billable_lb": billable, "charged_by": "volume" if dim_lb > actual_lb else "actual",
            "oversize_reasons": reasons, "within_rate_table": billable <= MAX_TABLE_LB}


def guess_category(goods):
    text = str(goods or "").lower()
    for code, pattern in CATEGORY_WORDS:
        if re.search(pattern, text): return code
    return None


def import_tax(value_usd, category, goods=None):
    """China import tax estimate for personal items; None when no declared value was given."""
    if value_usd is None: return None
    guessed = not category
    category = category or guess_category(goods)
    value_cny = Decimal(str(value_usd)) * USD_CNY["rate"]
    result = {"declared_usd": _money(Decimal(str(value_usd))), "declared_cny": _money(value_cny),
              "category": category, "category_guessed": bool(guessed and category), "rate_percent": None,
              "tax_cny": None, "payable_cny": None, "waived": False, "over_limit": value_cny > TAX_LIMIT_CNY,
              "limit_cny": float(TAX_LIMIT_CNY), "waiver_cny": float(TAX_WAIVER_CNY),
              "exchange": {"usd_cny": float(USD_CNY["rate"]), "date": USD_CNY["date"]}}
    if category in TAX_CATEGORIES:
        tax = value_cny * TAX_CATEGORIES[category]["rate"]
        result.update(rate_percent=int(category), tax_cny=_money(tax), waived=tax <= TAX_WAIVER_CNY,
                      payable_cny=0.0 if tax <= TAX_WAIVER_CNY else _money(tax))
    return result


def quote_us_cn(f, origin, destination):
    """Called by domain.quote with cleaned fields, the resolved US place and the Chinese province."""
    weight = billable_pounds(f["weight_kg"], f["length_cm"], f["width_cm"], f["height_cm"])
    base_info = {"direction": "us_cn", "zone": "N", "currency": "USD", "actual_lb": weight["actual_lb"],
                 "dimensional_lb": weight["dimensional_lb"], "billable_lb": weight["billable_lb"], "inches": weight["inches"],
                 "actual_kg": f["weight_kg"]}
    if weight["oversize_reasons"]:
        return {"status": "needs_review", "options": [], **base_info,
                "message": "包裹超过 FedEx 国际快递的普通尺寸或重量（最长边 96 英寸、长+周长 130 英寸或 110 磅），需要按超大件另算。"}
    if not weight["within_rate_table"]:
        return {"status": "needs_review", "options": [], **base_info,
                "message": "计费重量超过 100 磅，要用多件/重货（Multiweight）价格，这里的单件价格表不覆盖。"}
    fuel = f.get("fuel_percent")
    pending = ["当期燃油附加费" if fuel is None else None, "需求附加费（如有）",
               "中国境内派送偏远地区附加费", "账户价格资格与当前服务覆盖",
               "清关服务费（视货品而定）"]
    pending = [p for p in pending if p]
    if f.get("deadline"): pending.append("是否满足 " + f["deadline"] + " 的时效要求")
    options = []
    for service in RATES["services"]:
        row = service["rates"][weight["billable_lb"] - 1]
        base = Decimal(str(row["usd"]))
        components = [{"label": "基础运费", "amount": _money(base), "source_page": service["source_page"]}]
        if fuel is not None:
            components.append({"label": f"燃油附加费（按 {fuel:g}% 试算）", "amount": _money(base * Decimal(str(fuel)) / 100), "source": "fuel"})
        subtotal = sum(Decimal(str(c["amount"])) for c in components)
        options.append({"service": service["code"], "name": service["name"], "base_charge": _money(base), "components": components,
                        "known_subtotal": _money(subtotal), "currency": "USD", "approx_cny": _money(subtotal * USD_CNY["rate"]),
                        "budget_status": "unknown" if f.get("budget_cny") is None else "over" if subtotal * USD_CNY["rate"] > Decimal(str(f["budget_cny"])) else "within_known_cost",
                        "source_url": RATES["source_url"], "source_page": service["source_page"], "arrival_confirmed": False,
                        "transit": transit("us_cn", service["code"])})
    options.sort(key=lambda o: o["known_subtotal"])
    tax = import_tax(f.get("declared_value_usd"), f.get("tax_category"), f.get("goods"))
    if tax is None: pending.append("中国进口税")
    elif tax["rate_percent"] is None: pending.append("中国进口税类别")
    elif tax["over_limit"]: pending.insert(0, "申报价值超过 2000 元个人物品限值")
    return {"status": "estimated", **base_info, "effective_from": RATES["effective_from"], "source_collected_on": RATES["collected_on"],
            "options": options, "pending": pending, "price_label": "公开参考费用估算 · 已知项目小计（美元）", "fuel_verified": False,
            "exchange": {"usd_cny": float(USD_CNY["rate"]), "date": USD_CNY["date"], "source": USD_CNY["source"]},
            "origin": {"state": origin["state"], "city": origin["city"], "zip": f.get("destination_zip") or None},
            "destination": {"province": destination["province"], "full": destination["full"], "city": destination["city"]},
            "import_tax": tax, "source_ids": ["fuel"],
            "message": "已按美国出口 N 区（中国大陆）和计费重量计算三种服务。"}
