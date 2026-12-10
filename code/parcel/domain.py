"""Deterministic parcel estimates and document consistency checks."""
from datetime import date
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP, InvalidOperation
import html
import json
from pathlib import Path
import re
from .regions import find_province, resolve_destination
from . import reverse
from . import sea
from . import air
from . import us_air
from . import eta
from .transit import transit
from .goods_en import suggested_items, customs_name

ROOT = Path(__file__).resolve().parents[2]  # the repository root
RATES = json.loads((ROOT / "data/parcel/rates.json").read_text())
# FedEx publishes a separate China export table for shipments leaving Guangdong and Fujian.
RATES_SOUTH = json.loads((ROOT / "data/parcel/rates_south.json").read_text())
NUMERIC = {"weight_kg","length_cm","width_cm","height_cm","budget_cny","fuel_percent","invoice_total","declared_value_usd"}
TEXT = {"origin_province","destination_country","destination_state","destination_city","destination_zip",
        "goods","deadline","oda_tier","sender_name","sender_address","sender_phone","sender_email","recipient_name",
        "recipient_address","recipient_phone","recipient_email","currency","country_of_origin","invoice_number","ship_date",
        # direction: "cn_us" (default) or "us_cn". origin_province is always the China-side place and
        # destination_* the US-side place; direction says which way the parcel travels.
        "direction","tax_category",
        # Sea freight: the domestic courier numbers of the parcels sent to the company's warehouse.
        "inbound_tracking"}
ALLOWED = TEXT | NUMERIC | {"residential","items"}
US_CN_LABELS = {"origin_province":"目的地（中国省市）","destination":"从哪里寄（美国城市、州或邮编）"}
LABELS = {"declared_value_usd":"申报价值","weight_kg":"实际重量","length_cm":"长度","width_cm":"宽度","height_cm":"高度","destination_zip":"美国邮编",
          "destination":"目的地（城市、州或邮编）","origin_province":"起运省市","goods":"货品描述","inbound_tracking":"寄往仓库的国内快递单号"}
ITEM_TEXT = {"description", "hs_code"}
ITEM_NUMERIC = {"quantity", "packing_quantity", "unit_price"}
# "destination" is satisfied by any of ZIP, state or city; the ZIP itself can come later.
SHIPMENT_REQUIRED = ["origin_province", "destination", "goods", "weight_kg", "length_cm", "width_cm", "height_cm"]

CJK = re.compile(r"[\u4e00-\u9fff]")


def measure(value):
    """A stored kg/cm value as people read it: at most two decimals, no trailing zeros."""
    try: return format(round(float(value), 2), "g")
    except (TypeError, ValueError): return value
DESTINATION_FIELDS = ("destination_zip", "destination_state", "destination_city")


def missing_shipment_fields(fields):
    return [k for k in SHIPMENT_REQUIRED
            if not (any(fields.get(d) for d in DESTINATION_FIELDS) if k == "destination" else fields.get(k))]


class ValidationError(ValueError):
    pass


def number(value, name="数值", positive=True):
    try:
        if isinstance(value, bool): raise InvalidOperation
        value = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError(name + "需要填写有效数字。")
    if not value.is_finite() or (value <= 0 if positive else value < 0):
        raise ValidationError(name + ("必须大于零。" if positive else "不能小于零。"))
    if value > Decimal("1000000000"): raise ValidationError(name + "超出支持范围。")
    return value


def money(value):
    return float(Decimal(value).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def clean_fields(fields):
    if not isinstance(fields, dict): raise ValidationError("需求应为字段对象。")
    result = {}
    for key, value in fields.items():
        if key not in ALLOWED: raise ValidationError("不支持的字段：" + str(key))
        if value is None or value == "": result[key] = None
        elif key in NUMERIC:
            result[key] = float(number(value, LABELS.get(key,key), positive=key not in {"fuel_percent","budget_cny","invoice_total","declared_value_usd"}))
        elif key == "residential":
            if not isinstance(value,bool): raise ValidationError("住宅选项应为是、否或未知。")
            result[key] = value
        elif key == "items":
            if not isinstance(value,list) or len(value)>100: raise ValidationError("最多支持 100 行货品。")
            result[key] = []
            for index, item in enumerate(value, 1):
                if not isinstance(item, dict) or set(item) - (ITEM_TEXT | ITEM_NUMERIC):
                    raise ValidationError(f"第 {index} 行货品字段格式无效。")
                cleaned = {}
                for field, content in item.items():
                    if content is None or content == "": cleaned[field] = None
                    elif field in ITEM_NUMERIC:
                        # Incomplete drafts and zero quantities can be saved and located by
                        # document checks. Nested objects and non-finite values cannot persist.
                        cleaned[field] = float(number(content, f"第 {index} 行 {field}", positive=False))
                    elif not isinstance(content, str) or len(content) > 2000:
                        raise ValidationError(f"第 {index} 行 {field} 需要有效文本。")
                    else: cleaned[field] = content.strip()
                result[key].append(cleaned)
        else:
            if not isinstance(value,str) or len(value)>2000: raise ValidationError("文本字段过长或格式错误。")
            result[key] = value.strip()
    if result.get("fuel_percent") is not None and result["fuel_percent"]>100:
        raise ValidationError("燃油附加费百分比应在 0–100 之间。")
    if result.get("direction") not in {None,"cn_us","us_cn"}:
        raise ValidationError("寄件方向无效。")
    if result.get("tax_category") not in {None,"13","20","50"}:
        raise ValidationError("进口税类别无效。")
    if result.get("oda_tier") not in {None,"unknown","none","A","B","C"}:
        raise ValidationError("偏远地区档位无效。")
    for key in ["deadline","ship_date"]:
        if result.get(key):
            try: date.fromisoformat(result[key])
            except ValueError: raise ValidationError("日期应为 YYYY-MM-DD。")
    return result


def destination_conflict(zip_code, state=None, city=None):
    """Explain a ZIP/state/city contradiction, or return None (also for a malformed ZIP)."""
    if not re.fullmatch(r"\d{5}(?:-\d{4})?", str(zip_code or "")): return None
    conflict = resolve_destination(city, state, zip_code)["conflict"]
    return conflict + "（可以在“寄到哪里”里修改城市、州或邮编）。" if conflict else None


MAX_TABLE_KG = Decimal("20.5")


def company_weights(weight_kg, length_cm, width_cm, height_cm):
    """Charged weight on the company's two lines, for the help-page calculator."""
    actual, dims = float(weight_kg), sorted((float(length_cm), float(width_cm), float(height_cm)), reverse=True)
    volume_sea = dims[0] * dims[1] * dims[2] / sea.SEA["volume_divisor"]
    billable_sea = float(sea._round_up(max(actual, volume_sea)))
    volume_air = dims[0] * dims[1] * dims[2] / air.AIR["volume_divisor"]
    billable_air = max(actual, volume_air)
    jin = int((Decimal(str(billable_air)) / air.JIN).to_integral_value(ROUND_CEILING))
    return {"sea": {"volume_kg": round(volume_sea, 2), "billable_kg": billable_sea, "charged_kg": max(billable_sea, float(sea.MIN_KG)),
                    "divisor": sea.SEA["volume_divisor"], "minimum_kg": sea.MIN_KG},
            "air": {"volume_kg": round(volume_air, 2), "billable_kg": round(billable_air, 2), "jin": jin, "divisor": air.AIR["volume_divisor"]}}


def billable_weight(weight_kg, length_cm, width_cm, height_cm):
    """Charged weight for one parcel: the higher of actual and L×W×H/5000, rounded up to 0.5 kg.

    Also reports which non-standard size limits are exceeded. Used by quotes and the help calculator.
    """
    dims = [number(value, label) for value, label in [(length_cm, "长度"), (width_cm, "宽度"), (height_cm, "高度")]]
    actual = number(weight_kg, "实际重量")
    ordered = sorted(dims, reverse=True); volume = dims[0]*dims[1]*dims[2]
    reasons = [code for code, exceeded in [
        ("longest_side", ordered[0] > 121), ("second_side", ordered[1] > 76),
        ("length_girth", ordered[0] + 2*(ordered[1] + ordered[2]) > 266), ("volume", volume > 169901)] if exceeded]
    volumetric = volume/Decimal(5000)
    billable = (max(actual, volumetric)*2).to_integral_value(rounding=ROUND_CEILING)/2
    return {"actual_kg": float(actual), "volumetric_kg": round(float(volumetric), 2), "volumetric_exact": str(volumetric),
            "billable_kg": float(billable), "charged_by": "volume" if volumetric > actual else "actual",
            "nonstandard": bool(reasons), "nonstandard_reasons": reasons, "within_rate_table": billable <= MAX_TABLE_KG}


def quote(fields):
    """Rates for a shipment: the company's own line (sea to the US, air luggage back to China) plus FedEx as the reference price."""
    result = _fedex_quote(fields)
    f = clean_fields(fields)
    kind, offer = ("air", air.quote(f)) if f.get("direction") == "us_cn" else ("sea", sea.quote(f))
    if offer["status"] != "needs_input" or result.get("status") == "estimated":
        result = {**result, kind: eta.add_windows(offer, kind)}
        # China → US: the company also flies (air express and an air dedicated line), next to its sea lines.
        if kind == "sea": result["us_air"] = eta.add_windows(us_air.quote(f), "sea", by_air=True)
        if "exchange" not in result:
            result["exchange"] = {"usd_cny": float(reverse.USD_CNY["rate"]), "date": reverse.USD_CNY["date"], "source": reverse.USD_CNY["source"]}
    return result


def _fedex_quote(fields):
    f = clean_fields(fields)
    us_cn = f.get("direction") == "us_cn"
    missing = missing_shipment_fields(f)
    if missing:
        names = {**LABELS, **US_CN_LABELS} if us_cn else LABELS
        return {"status":"needs_input","missing":missing,"message":"请补充："+"、".join(names.get(k,k) for k in missing),"options":[]}
    if (f.get("destination_country") or "US").upper() != "US":
        return {"status":"needs_review","message":"当前核算范围为中国出口至美国。","options":[]}
    origin = find_province(f["origin_province"])
    if us_cn: return _quote_us_cn(f, origin)
    if not origin:
        return {"status":"needs_review","options":[],
                "message":f"没认出“{f['origin_province']}”是哪个省或城市。请写中国大陆的省份或城市，例如 上海、浙江、杭州。"}
    if re.search(r"电池|液体|危险品|battery|batteries|liquid|dangerous",f.get("goods", ""),re.I):
        return {"status":"needs_review","message":"该货品需要先核对类别、包装与承运条件，再提供服务方案。","options":[],"source_ids":["dangerous"]}
    zip_code = str(f.get("destination_zip") or "")
    if zip_code and (not re.fullmatch(r"\d{5}(?:-\d{4})?",zip_code) or zip_code[:5]=="00000"):
        raise ValidationError("美国邮编应为 5 位，可附加 4 位扩展码。")
    place = resolve_destination(f.get("destination_city"), f.get("destination_state"), zip_code or None)
    if place["conflict"]:
        raise ValidationError(place["conflict"] + "（可以在“寄到哪里”里修改城市、州或邮编）。")
    if not place["zone"]:
        typed = f.get("destination_city") or f.get("destination_state")
        return {"status":"needs_input","missing":["destination"],"options":[],
                "message":f"没认出目的地“{typed}”。请写美国的州（如 CA、加州）或城市（如 Los Angeles），也可以直接填邮编。"}
    zone = place["zone"]
    weight = billable_weight(f["weight_kg"], f["length_cm"], f["width_cm"], f["height_cm"])
    if weight["nonstandard"]:
        return {"status":"needs_review","message":"尺寸触发非标准小包条件，需要额外操作费与最低计费重量核算。","options":[]}
    actual, volumetric, billable = (Decimal(str(weight[k])) for k in ["actual_kg","volumetric_exact","billable_kg"])
    if not weight["within_rate_table"]:
        return {"status":"needs_review","message":"计费重量超过已提取的 20.5kg 普通小包档位。","billable_kg":float(billable),"options":[]}
    pending = ["税费、清关服务费及其他特殊费用","取件偏远地区资格","账户价格资格与当前服务覆盖"]
    if not zip_code: pending.insert(0,"收件邮编")
    fees = [{"label":"美国入境处理费","amount":19.30,"source":"inbound"}]
    tier = f.get("oda_tier") or "unknown"
    if tier in {"A","B","C"}:
        amount = Decimal(23) if tier=="A" else max(Decimal(171 if tier=="B" else 222),billable*Decimal("3.9" if tier=="B" else "5.1"))
        fees.append({"label":"偏远地区派送费 "+tier+" 档","amount":money(amount),"source":"remote"})
    elif tier=="none":
        if f.get("residential") is True: fees.append({"label":"美国住宅派送费","amount":24,"source":"remote"})
        elif f.get("residential") is None: pending.append("住宅地址属性")
    else: pending.append("派送偏远地区档位及住宅费适用性")
    fuel = f.get("fuel_percent")
    if fuel is None: pending.append("当期燃油附加费")
    if f.get("deadline"): pending.append("是否满足 "+f["deadline"]+" 的时效要求")
    options=[]
    table = RATES_SOUTH if origin["excluded"] else RATES
    for service in table["services"]:
        row = next(r for r in service["rates"] if r["weight_kg"]==float(billable))
        base = Decimal(str(row["zones"][zone]))
        components = [{"label":"基础运费","amount":money(base),"source_page":service["source_page"]}] + fees.copy()
        if fuel is not None:
            components.append({"label":f"燃油附加费（按 {fuel:g}% 试算）","amount":money(base*Decimal(str(fuel))/100),"source":"fuel"})
        subtotal = sum(Decimal(str(c["amount"])) for c in components)
        options.append({"service":service["code"],"name":service["name"],"base_charge":money(base),"components":components,
                        "known_subtotal":money(subtotal),"budget_status":"unknown" if f.get("budget_cny") is None else "over" if subtotal>Decimal(str(f["budget_cny"])) else "within_known_cost",
                        "source_url":table["source_url"],"source_page":service["source_page"],"arrival_confirmed":False,
                        "approx_usd":money(subtotal/reverse.USD_CNY["rate"]),
                        "transit":transit("cn_us",service["code"])})
    options.sort(key=lambda o:o["known_subtotal"])
    return {"status":"estimated","zone":zone,"actual_kg":float(actual),"volumetric_kg":round(float(volumetric),4),
            "rate_table":"guangdong_fujian" if table is RATES_SOUTH else "other_provinces",
            "exchange":{"usd_cny":float(reverse.USD_CNY["rate"]),"date":reverse.USD_CNY["date"],"source":reverse.USD_CNY["source"]},
            "billable_kg":float(billable),"currency":"CNY","effective_from":table["effective_from"],"source_collected_on":table["collected_on"],
            "options":options,"pending":pending,"price_label":"公开参考费用估算 · 已知项目小计","fuel_verified":False,
            "destination":{"state":place["state"],"city":place["city"],"zip":zip_code or None,"zone_basis":place["basis"],"zip_suggestion":place["zip_suggestion"]},
            "source_ids":["rate-scope","weight","us-zone","inbound","remote","fuel"],
            "message":"已按分区与计费重量计算三种服务。" if zip_code else "还没填邮编，先按"+("州" if place["basis"]=="state" else "城市")+"估算了分区；补上邮编后可以再确认偏远地区和住宅费。"}


def _quote_us_cn(f, province):
    """United States → mainland China. Every Chinese province is in FedEx U.S. export zone N."""
    if not province:
        return {"status":"needs_input","missing":["origin_province"],"options":[],"direction":"us_cn",
                "message":f"没认出中国的目的地“{f['origin_province']}”。请写省份或城市，例如 上海、浙江、杭州（港澳台不在中国大陆分区）。"}
    if re.search(r"电池|液体|危险品|battery|batteries|liquid|dangerous",f.get("goods", ""),re.I):
        return {"status":"needs_review","message":"该货品需要先核对类别、包装与承运条件，再提供服务方案。","options":[],"source_ids":["dangerous"],"direction":"us_cn"}
    zip_code = str(f.get("destination_zip") or "")
    if zip_code and (not re.fullmatch(r"\d{5}(?:-\d{4})?",zip_code) or zip_code[:5]=="00000"):
        raise ValidationError("美国邮编应为 5 位，可附加 4 位扩展码。")
    place = resolve_destination(f.get("destination_city"), f.get("destination_state"), zip_code or None)
    if place["conflict"]:
        raise ValidationError(place["conflict"] + "（可以在“从哪里寄”里修改城市、州或邮编）。")
    if not place["recognized"]:
        typed = f.get("destination_city") or f.get("destination_state")
        return {"status":"needs_input","missing":["destination"],"options":[],"direction":"us_cn",
                "message":f"没认出寄出地“{typed}”。请写美国的州（如 CA、加州）或城市（如 Los Angeles），也可以直接填邮编。"}
    return reverse.quote_us_cn(f, place, province)


def document_check(fields):
    f=clean_fields(fields); issues=[]
    def issue(code,message,field=None,item_index=None,related_fields=None):
        row={"code":code,"message":message}
        if field is not None: row["field"]=field
        if item_index is not None: row["item_index"]=item_index
        if related_fields: row["related_fields"]=related_fields
        issues.append(row)
    for key,label in [("invoice_number","发票编号"),("ship_date","寄件日期"),("sender_name","寄件人姓名"),("sender_address","寄件人地址"),("sender_phone","寄件人电话"),
                      ("recipient_name","收件人姓名"),("recipient_address","收件人地址"),("recipient_phone","收件人电话"),("currency","申报币种"),("country_of_origin","货品原产地")]:
        if not f.get(key): issue("missing_"+key,"缺少"+label,key)
    # The US-side party is read by US staff and systems, so it has to be in English letters.
    us_party = "sender" if f.get("direction") == "us_cn" else "recipient"
    us_label = "寄件人" if us_party == "sender" else "收件人"
    for key in [us_party+"_name", us_party+"_address"]:
        if CJK.search(str(f.get(key) or "")):
            issue("chinese_us_party",f"{us_label}在美国，姓名和地址请用英文或拼音填写，例如 Wang Xiaoming。",key)
    items=f.get("items") or []
    if not items: issue("missing_items","请添加货品明细。","items")
    total=Decimal(0); lines=[]
    for index,item in enumerate(items,1):
        name=str(item.get("description") or "").strip()
        if not name: issue("missing_description",f"第 {index} 行缺少货品描述。","description",index-1)
        elif name.lower() in {"gift","gifts","parts","礼物","配件"}: issue("vague_description",f"第 {index} 行描述过于笼统，请补充材质与用途。","description",index-1)
        elif CJK.search(name):
            several = re.search(r"[，,、；;]|和|还有|以及", name)
            issue("non_english_description",
                  f"第 {index} 行写了好几样东西，请每种东西写一行，并用英文写，例如 Cotton T-shirt。" if several else
                  f"第 {index} 行请用英文写货品描述（海关看英文），例如 Cotton T-shirt。","description",index-1)
        parsed={}
        for field,label in [("quantity","发票数量"),("packing_quantity","装箱数量"),("unit_price","单价")]:
            try:
                parsed[field]=number(item.get(field),f"第 {index} 行{label}",positive=field!="unit_price")
                if field!="unit_price" and parsed[field]!=parsed[field].to_integral_value():
                    raise ValidationError(f"第 {index} 行{label}需要是整数。")
                if field=="unit_price" and parsed[field] != parsed[field].quantize(Decimal(".01")):
                    raise ValidationError(f"第 {index} 行单价最多保留两位小数。")
                if field=="unit_price" and parsed[field]==0:
                    issue("zero_value",f"第 {index} 行单价为零，请填写有效申报价值或先核对。",field,index-1)
            except ValidationError as error:
                parsed.pop(field,None)
                issue("invalid_item",str(error),field,index-1)
        if len(parsed)!=3: continue
        qty,pack,price=(parsed[k] for k in ["quantity","packing_quantity","unit_price"])
        line=Decimal(str(money(qty*price))); total+=line
        if qty!=pack:
            issue("quantity_mismatch",f"第 {index} 行 {name}：发票 {qty} 件，装箱单 {pack} 件。","packing_quantity",index-1,["quantity","packing_quantity"])
        lines.append({"description":name,"quantity":int(qty),"packing_quantity":int(pack),"unit_price":money(price),"line_total":money(line),"hs_code":str(item.get("hs_code") or "")})
    if f.get("invoice_total") is not None:
        declared=Decimal(str(f["invoice_total"]))
        if declared != declared.quantize(Decimal(".01")):
            issue("invalid_total_precision","发票合计最多保留两位小数。","invoice_total")
        elif declared!=total and len(lines)==len(items):
            # A partial sum would report a misleading mismatch while row errors remain.
            issue("total_mismatch",f"填写合计与逐行计算结果 {money(total):.2f} 不一致。","invoice_total")
    return {"status":"needs_correction" if issues else "checked","issues":issues,"calculated_total":money(total),"currency":f.get("currency"),"lines":lines,
            "review_items":["进口人信息与适用文件要求","HS 编码、签字与最终申报信息"],"source_ids":["invoice","description","packing"]}


def document_html(fields,kind="invoice"):
    f=clean_fields(fields); checked=document_check(f); esc=lambda x:html.escape(str(x or "待填写"))
    title="COMMERCIAL INVOICE" if kind=="invoice" else "PACKING LIST"
    rows="".join("<tr><td>"+esc(row["description"])+"</td><td>"+esc(row["hs_code"])+"</td><td>"+str(row["quantity"] if kind=="invoice" else row["packing_quantity"])+"</td>"+(f"<td>{row['unit_price']:.2f}</td><td>{row['line_total']:.2f}</td>" if kind=="invoice" else "")+"</tr>" for row in checked["lines"])
    issues="".join("<li>"+esc(i["message"])+"</li>" for i in checked["issues"])
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>{title} · draft</title><style>
body{{font:14px/1.6 Arial,sans-serif;color:#182b35;max-width:850px;margin:40px auto;padding:30px}}h1{{font-size:29px;letter-spacing:2px}}.draft{{color:#876027}}.parties{{display:grid;grid-template-columns:1fr 1fr;gap:40px}}table{{width:100%;border-collapse:collapse;margin:24px 0}}th,td{{border:1px solid #ccd4d7;padding:12px;text-align:left}}th{{background:#f0f4f4}}button{{padding:10px 20px}}@media print{{button{{display:none}}body{{margin:0;max-width:none}}}}</style>
<button onclick="window.print()">打印 / 另存为 PDF</button><p class="draft">DRAFT · 待客户与承运人核对的文件草稿</p><h1>{title}</h1>
<p>Reference: {esc(f.get('invoice_number'))}　Date: {esc(f.get('ship_date'))}</p><div class="parties"><section><h3>SHIPPER / EXPORTER</h3><p>{esc(f.get('sender_name'))}<br>{esc(f.get('sender_address'))}<br>{esc(f.get('sender_phone'))}</p></section><section><h3>CONSIGNEE</h3><p>{esc(f.get('recipient_name'))}<br>{esc(f.get('recipient_address'))}<br>{esc(f.get('recipient_phone'))}</p></section></div>
<p>Country of origin: {esc(f.get('country_of_origin'))}　Currency: {esc(f.get('currency'))}</p><p>Packages: 1 · Gross weight: {esc(measure(f.get('weight_kg')))} kg · Dimensions: {esc(measure(f.get('length_cm')))} × {esc(measure(f.get('width_cm')))} × {esc(measure(f.get('height_cm')))} cm</p><table><thead><tr><th>Description</th><th>HS code (review)</th><th>Quantity</th>{'<th>Unit price</th><th>Amount</th>' if kind=='invoice' else ''}</tr></thead><tbody>{rows}</tbody></table>
{'<h3>Total: '+format(checked['calculated_total'],'.2f')+' '+esc(f.get('currency'))+'</h3>' if kind=='invoice' else ''}
<p>Importer / HS codes / signature: review before use.</p>{'<h3>待补充与修正</h3><ul>'+issues+'</ul>' if issues else '<p>基础字段、金额和数量一致性检查已通过。</p>'}<p>Prepared by Parcel Desk · Document draft, subject to final review.</p></html>'''


def select_service(task, service):
    """Select an existing estimate; callers cannot supply a price or a service object."""
    if isinstance(service, str) and service in SEA_CODES: return _select_company(task, service, "sea")
    if isinstance(service, str) and service in us_air.CODES: return _select_company(task, service, "sea", "us_air")
    if isinstance(service, str) and service in AIR_CODES: return _select_company(task, service, "air")
    if not isinstance(service, str) or service not in {'IE', 'IP', 'IPE'}:
        raise ValidationError('请选择有效的运输服务。')
    estimate = task.get('quote') or {}
    if estimate.get('status') != 'estimated':
        raise ValidationError('请先保存包裹需求并计算参考费用，再选择方案。')
    option = next((row for row in estimate.get('options', []) if row.get('service') == service), None)
    if not option:
        raise ValidationError('该方案不在当前估算中，请重新计算。')
    task['selected_service'] = json.loads(json.dumps(option))
    return task['selected_service']


SEA_CODES = {option["code"] for option in sea.SEA["channels"]}
# What is left after the online part: send the parcel to the (simulated) warehouse, then add the courier number.
SEA_REVIEW = ["用国内快递寄到仓库", "寄出后填上国内快递单号", "仓库称重后多退少补"]
ZIP_IN_ADDRESS = re.compile(r"\b(\d{5})(?:-\d{4})?\b")


AIR_CODES = {option["code"] for option in air.AIR["channels"]}


def company_kind(task):
    """The company's own line for this shipment: "sea" (China → US) or "air" (luggage back to China).

    FedEx stays a reference price; a FedEx service chosen earlier (older tasks, the API) keeps the
    FedEx invoice flow, and then this is None."""
    selected = task.get("selected_service") or {}
    if selected: return selected.get("kind") if selected.get("kind") in {"sea", "air"} else None
    return "air" if (task.get("fields") or {}).get("direction") == "us_cn" else "sea"


def sea_mode(task):
    return company_kind(task) == "sea"


def shipment_check(task):
    kind, fields = company_kind(task), task.get("fields") or {}
    if kind == "sea": result = sea_document_check(fields)
    elif kind == "air": result = air_document_check(fields, (task.get("selected_service") or {}).get("service"))
    else: result = document_check(fields)
    for row in result.get("issues", []): row["message_en"] = issue_english(row, kind)
    return result


ISSUE_FIELDS_EN = {"invoice_number": "invoice number", "ship_date": "ship date", "currency": "declared currency", "country_of_origin": "country of origin",
                   "sender_name": "sender name", "sender_phone": "sender phone", "sender_address": "sender address",
                   "recipient_name": "recipient name", "recipient_phone": "recipient phone", "recipient_address": "recipient address",
                   "quantity": "quantity", "unit_price": "unit value", "packing_quantity": "packing quantity", "description": "item name"}


def issue_english(row, kind):
    """The English line for a check issue, built from its code and the numbers in the Chinese one."""
    code, field, zh = row["code"], row.get("field"), row.get("message", "")
    line = f"Line {row['item_index'] + 1}" if row.get("item_index") is not None else ""
    name = (re.search(r"（(.+?)）", zh) or re.search(r"行 (.+?)：", zh))
    named = f"{line} ({name.group(1)})" if name else line
    fields = dict(ISSUE_FIELDS_EN)
    if kind == "air":
        fields.update(sender_name="US pickup contact name", sender_phone="US pickup phone", sender_address="US pickup address",
                      recipient_name="recipient name in China", recipient_phone="recipient phone in China", recipient_address="recipient address in China")
    numbers = re.findall(r"\d+(?:\.\d+)?", zh)
    if code in {"missing_quantity", "missing_unit_price"}: return f"{named}: add the {fields[field]}."
    if code.startswith("missing_") and code not in {"missing_items", "missing_description", "missing_street"}: return f"Missing {fields.get(field, field or 'field')}."
    party = "US pickup contact" if (kind == "air" or field and field.startswith("sender")) else "US recipient"
    return {
        "chinese_us_party": f"The {party}'s name and address must be in English letters or pinyin, e.g. Wang Xiaoming.",
        "missing_items": "Add the item list.",
        "missing_description": f"{line}: add the item name.",
        "vague_description": f"{line}: the item name is too vague; say what it is, e.g. T-shirt or snacks.",
        "non_english_description": f"{line}: describe the item in English for the invoice.",
        "zero_value": f"{line}: the unit value is zero; enter the declared value.",
        "invalid_item": f"{line}: check the {fields.get(field, 'value')} (whole numbers for quantity, at most two decimals for value).",
        "quantity_mismatch": f"{named}: the invoice says {numbers[1] if len(numbers) > 2 else '?'} and the packing list {numbers[-1] if numbers else '?'}.",
        "invalid_total_precision": "The invoice total can have at most two decimal places.",
        "total_mismatch": f"The total entered does not match the line-by-line total {numbers[-1] if numbers else ''}.",
        "missing_street": "The address needs the house number and street first, e.g. 1 Main St, Boston, MA 02110.",
        "zip_mismatch": f"The ZIP in the address is {numbers[0] if numbers else '?'}, but the price used {numbers[1] if len(numbers) > 1 else '?'}; the price depends on the ZIP, please check.",
        "refused_item": f"{named} cannot go home in luggage: customs destroys the whole shipment if it is found. Take it out.",
    }.get(code, zh)


# Email is optional for both parties; when given it must look like an address.
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


def _email_issues(f, issue, who_labels):
    for key, label in who_labels:
        value = str(f.get(key) or "").strip()
        if value and not EMAIL.match(value):
            issue("invalid_email", label + "格式不对，请写成 name@example.com 这样。", key)


def inbound_numbers(value):
    return [part for part in re.split(r"[\s,，、;；/]+", str(value or "")) if part]


def sea_document_check(fields):
    """What the sea consolidation needs from the customer: a US recipient in English and an item list in their own words."""
    f = clean_fields(fields); issues = []
    def issue(code, message, field=None, item_index=None):
        row = {"code": code, "message": message}
        if field is not None: row["field"] = field
        if item_index is not None: row["item_index"] = item_index
        issues.append(row)
    # The sender in China (Chinese is fine): who the warehouse contacts about the parcel, and where it goes back to.
    for key, label in [("sender_name", "寄件人姓名"), ("sender_phone", "寄件人电话"), ("sender_address", "寄件人地址"),
                       ("recipient_name", "收件人姓名"), ("recipient_phone", "收件人电话"), ("recipient_address", "收件人地址")]:
        if not f.get(key): issue("missing_" + key, "缺少" + label, key)
    for key in ["recipient_name", "recipient_address"]:
        if CJK.search(str(f.get(key) or "")):
            issue("chinese_us_party", "收件人在美国，姓名和地址请用英文或拼音填写，例如 Wang Xiaoming。", key)
    _email_issues(f, issue, [("sender_email", "寄件人邮箱"), ("recipient_email", "收件人邮箱")])
    # The address starts out as "City, ST ZIP" from the shipment; the street still has to go in front.
    address = str(f.get("recipient_address") or "")
    if address and not re.search(r"\d", ZIP_IN_ADDRESS.sub("", address)):
        issue("missing_street", "收件地址还缺门牌号和街道，请写在最前面，例如 1 Main St, Boston, MA 02110。", "recipient_address")
    # The price depends on the ZIP, so an address in another ZIP would change the price.
    typed = ZIP_IN_ADDRESS.findall(str(f.get("recipient_address") or ""))
    quoted = str(f.get("destination_zip") or "")[:5]
    if typed and quoted and typed[-1] != quoted:
        issue("zip_mismatch", f"收件地址里的邮编是 {typed[-1]}，算运费用的是 {quoted}。运费按邮编算，请核对。", "recipient_address")
    items = f.get("items") or []
    if not items: issue("missing_items", "请添加货品清单。", "items")
    total = Decimal(0); lines = []
    for index, item in enumerate(items, 1):
        name = str(item.get("description") or "").strip()
        if not name: issue("missing_description", f"第 {index} 行缺少品名。", "description", index - 1)
        elif name.lower() in {"gift", "gifts", "parts", "stuff", "礼物", "配件", "东西", "物品", "杂物", "日用品"}:
            issue("vague_description", f"第 {index} 行品名太笼统，请写清是什么，例如 T恤、零食。", "description", index - 1)
        parsed = {}
        for field, label in [("quantity", "数量"), ("unit_price", "单价")]:
            if item.get(field) is None or item.get(field) == "":
                issue("missing_" + field, f"第 {index} 行" + (f"（{name}）" if name else "") + f"还没填{label}。", field, index - 1)
                continue
            try:
                value = number(item.get(field), f"第 {index} 行{label}")
                if field == "quantity" and value != value.to_integral_value():
                    raise ValidationError(f"第 {index} 行数量需要是整数。")
                if field == "unit_price" and value != value.quantize(Decimal(".01")):
                    raise ValidationError(f"第 {index} 行单价最多保留两位小数。")
                parsed[field] = value
            except ValidationError as error:
                issue("invalid_item", str(error), field, index - 1)
        if len(parsed) != 2: continue
        line = Decimal(str(money(parsed["quantity"] * parsed["unit_price"]))); total += line
        # Customers list items in their own words; the English customs name is the company's job.
        lines.append({"description": name, "description_en": customs_name(name), "quantity": int(parsed["quantity"]),
                      "unit_price": money(parsed["unit_price"]), "line_total": money(line)})
    inbound = inbound_numbers(f.get("inbound_tracking"))
    review = [item for item in SEA_REVIEW if not (inbound and item.startswith("寄出后"))]
    untranslated = [row["description"] for row in lines if not row["description_en"]]
    if untranslated: review.append("客服会确认这些东西的英文报关品名：" + "、".join(untranslated))
    return {"status": "needs_correction" if issues else "checked", "kind": "sea", "issues": issues, "calculated_total": money(total),
            "currency": "USD", "lines": lines, "inbound_tracking": inbound, "review_items": review, "source_ids": ["description"]}


AIR_REVIEW = ["转人工约上门取件时间（免费）", "按单箱尺寸和重量要求用纸箱打包", "取件后称重，按实际计费重量付款"]
DUTY_FREE_CNY = 5000


def air_document_check(fields, channel=None):
    """Luggage home by air: who it is picked up from in the US (English), who receives it in China, and an item list in CNY."""
    f = clean_fields(fields); issues = []
    def issue(code, message, field=None, item_index=None):
        row = {"code": code, "message": message}
        if field is not None: row["field"] = field
        if item_index is not None: row["item_index"] = item_index
        issues.append(row)
    for key, label in [("sender_name", "美国取件人姓名"), ("sender_phone", "美国取件人电话"), ("sender_address", "美国取件地址"),
                       ("recipient_name", "国内收件人姓名"), ("recipient_phone", "国内收件人电话"), ("recipient_address", "国内收件地址")]:
        if not f.get(key): issue("missing_" + key, "缺少" + label, key)
    _email_issues(f, issue, [("sender_email", "美国取件人邮箱"), ("recipient_email", "国内收件人邮箱")])
    for key in ["sender_name", "sender_address"]:
        if CJK.search(str(f.get(key) or "")):
            issue("chinese_us_party", "美国取件人的姓名和地址请用英文或拼音填写，例如 Wang Xiaoming。", key)
    pickup = str(f.get("sender_address") or "")
    if pickup and not re.search(r"\d", ZIP_IN_ADDRESS.sub("", pickup)):
        issue("missing_street", "美国取件地址还缺门牌号和街道，请写在最前面，例如 1 Main St, Los Angeles, CA 90012。", "sender_address")
    items = f.get("items") or []
    if not items: issue("missing_items", "请添加货品清单。", "items")
    total = Decimal(0); lines = []
    for index, item in enumerate(items, 1):
        name = str(item.get("description") or "").strip()
        if not name: issue("missing_description", f"第 {index} 行缺少品名。", "description", index - 1)
        elif name.lower() in {"gift", "gifts", "parts", "stuff", "礼物", "配件", "东西", "物品", "杂物", "日用品"}:
            issue("vague_description", f"第 {index} 行品名太笼统，请写清是什么，例如 衣服、书。", "description", index - 1)
        elif air.goods_words(name):
            issue("refused_item", f"第 {index} 行（{name}）不能寄回国，海关发现会销毁整批，请拿出来。", "description", index - 1)
        parsed = {}
        for field, label in [("quantity", "数量"), ("unit_price", "价值")]:
            if item.get(field) is None or item.get(field) == "":
                issue("missing_" + field, f"第 {index} 行" + (f"（{name}）" if name else "") + f"还没填{label}。", field, index - 1)
                continue
            try:
                value = number(item.get(field), f"第 {index} 行{label}")
                if field == "quantity" and value != value.to_integral_value():
                    raise ValidationError(f"第 {index} 行数量需要是整数。")
                parsed[field] = value
            except ValidationError as error:
                issue("invalid_item", str(error), field, index - 1)
        if len(parsed) != 2: continue
        line = Decimal(str(money(parsed["quantity"] * parsed["unit_price"]))); total += line
        lines.append({"description": name, "quantity": int(parsed["quantity"]), "unit_price": money(parsed["unit_price"]), "line_total": money(line)})
    review = list(AIR_REVIEW)
    if channel == "AIR-1":
        review.append("入境中国大陆，把护照原件寄给海关，落地在机场拿行李申报单")
        if total > DUTY_FREE_CNY: review.append(f"申报总值 {money(total):,.0f} 元，超过 5000 元免税额，可能要交税（可以按折旧申报）")
    return {"status": "needs_correction" if issues else "checked", "kind": "air", "issues": issues, "calculated_total": money(total),
            "currency": "CNY", "lines": lines, "review_items": review, "source_ids": ["description"]}


def task_progress(task):
    """Progress means preparation, never a booking or verified carrier acceptance."""
    if company_kind(task): return _company_progress(task, company_kind(task))
    fields = task.get('fields') or {}
    estimate = task.get('quote') or {}
    selected = task.get('selected_service') or {}
    checks = task.get('checks') or {}
    missing = missing_shipment_fields(fields)
    details_done = not missing and estimate.get('status') == 'estimated'
    selected_done = details_done and any(
        row.get('service') == selected.get('service') and
        row.get('known_subtotal') == selected.get('known_subtotal')
        for row in estimate.get('options', [])
    )
    documents_done = checks.get('status') == 'checked'
    ready = bool(details_done and selected_done and documents_done)
    done = [details_done, selected_done, documents_done, ready]
    descriptions = [
        '包裹信息与计费重量已核对' if details_done else estimate.get('message') or ('请补充：' + '、'.join(LABELS.get(key, key) for key in missing) if missing else '保存需求并计算参考费用'),
        '已选择 ' + str(selected.get('service')) if selected_done else '比较费用与适用条件，再选定参考服务',
        '基本字段、金额与数量一致性已通过' if documents_done else ('发现 ' + str(len(checks.get('issues', []))) + ' 项需要修正' if checks else '补充收寄件人与货品明细，并检查一致性'),
        '可导出准备清单，继续核对承运条件' if ready else '完成需求、方案选择与单证检查后生成清单',
    ]
    first_pending = next((index for index, complete in enumerate(done) if not complete), None)
    steps = [
        {'id': step_id, 'title': title,
         'status': 'complete' if complete else 'current' if index == first_pending else 'pending',
         'description': descriptions[index]}
        for index, (step_id, title, complete) in enumerate(zip(
            ['details', 'service', 'documents', 'summary'],
            ['补齐需求', '选择方案', '核对单证', '准备清单'], done))
    ]
    next_view = 'rates' if not selected_done else 'documents' if not documents_done else 'summary'
    return {'steps': steps, 'next_view': next_view, 'ready_for_summary': ready,
            'missing_fields': missing, 'document_issue_count': len(checks.get('issues', [])) if checks else None}


def _select_company(task, code, kind, offer_key=None):
    """Pick one of the company's lines. China → US air lines (offer_key "us_air") follow the same warehouse flow as sea."""
    estimate = task.get("quote") or {}
    offer = estimate.get(offer_key or kind) or {}
    if offer.get("status") != "estimated":
        raise ValidationError("请先保存包裹信息、看到运费，再选渠道。")
    option = next((row for row in offer.get("options", []) if row.get("code") == code), None)
    if not option:
        raise ValidationError("这个渠道不在当前报价里，请重新比较。")
    rate = (estimate.get("exchange") or {}).get("usd_cny")
    task["selected_service"] = {"service": code, "kind": kind, "name": option["zh"], "name_en": option["en"],
        "known_subtotal": option["total"], "currency": "CNY", "approx_usd": round(option["total"] / rate, 2) if rate else None,
        "per_kg": option.get("per_kg"), "per_jin": option.get("per_jin"), "charged_kg": option.get("charged_kg") or offer.get("charged_kg") or offer.get("billable_kg"),
        "by_air": offer_key == "us_air", "transit_days": option.get("transit_days"),
        "transit_zh": option["transit_zh"], "transit_en": option["transit_en"],
        "duties_included": bool(option.get("duties_included", offer.get("duties_included")))}
    return task["selected_service"]


def _company_progress(task, kind):
    fields = task.get("fields") or {}
    estimate = task.get("quote") or {}
    offer = estimate.get(kind) or {}
    air_line = kind == "air"
    selected = task.get("selected_service") or {}
    checks = task.get("checks") or {}
    missing = missing_shipment_fields(fields)
    flights = (estimate.get("us_air") or {}) if kind == "sea" else {}
    details_done = not missing and (offer.get("status") == "estimated" or flights.get("status") == "estimated")
    selected_done = details_done and selected.get("kind") == kind and any(
        row.get("code") == selected.get("service") and row.get("total") == selected.get("known_subtotal")
        for row in offer.get("options", []) + flights.get("options", []))
    sea_checks = checks if checks.get("kind") == kind else {}
    documents_done = sea_checks.get("status") == "checked"
    ready = bool(details_done and selected_done and documents_done)
    done = [details_done, selected_done, documents_done, ready]
    descriptions = [
        ("包裹信息已填好，可以比较" + ("回国空运" if air_line else "海运、空运") + "渠道") if details_done else offer.get("message") or estimate.get("message") or
            ("请补充：" + "、".join(({**LABELS, **US_CN_LABELS} if air_line else LABELS).get(key, key) for key in missing) if missing else "保存包裹信息并比较运费"),
        "已选 " + str(selected.get("name")) if selected_done else "比较" + ("回国空运" if air_line else "海运、空运") + "渠道，选一个",
        ("寄件人、收件人和货品清单已填好" if air_line else "收件人和货品清单已填好") if documents_done else
            ("发现 " + str(len(sea_checks.get("issues", []))) + " 项需要修正" if sea_checks else
             ("填写美国取件地址、国内收件人和货品清单" if air_line else "填写美国收件人和货品清单")),
        ("可以打印清单，转人工约上门取件" if air_line else "可以打印清单，把包裹寄到仓库") if ready else "选好渠道、填好" + ("寄件人、收件人" if air_line else "收件人") + "和货品后生成清单",
    ]
    first_pending = next((index for index, complete in enumerate(done) if not complete), None)
    steps = [{"id": step_id, "title": title, "status": "complete" if complete else "current" if index == first_pending else "pending",
              "description": descriptions[index]}
             for index, (step_id, title, complete) in enumerate(zip(["details", "service", "documents", "summary"],
                                                                   ["补齐需求", "选择渠道", "寄件人、收件人与货品" if air_line else "收件人与货品", "准备清单"], done))]
    next_view = "rates" if not selected_done else "documents" if not documents_done else "summary"
    return {"mode": kind, "steps": steps, "next_view": next_view, "ready_for_summary": ready, "missing_fields": missing,
            "document_issue_count": len(sea_checks.get("issues", [])) if sea_checks else None}


def company_steps(task):
    """The offline steps after the checklist for the company's line, with whether each one is already done."""
    if company_kind(task) == "air": return air_steps(task)
    return sea_steps(task)


def air_steps(task):
    channel = (task.get("selected_service") or {}).get("service")
    customs = ({"zh": "入境中国并向海关寄送护照原件", "en": "Enter China and mail your passport to customs",
                "detail_zh": "入境时在机场领取行李申报单，申报价值 5000 元以内免税。行李到达海关第 4 个工作日起按 0.5 元/kg/天收取仓储费，由海关出具账单。",
                "detail_en": "Pick up a baggage declaration at the airport; up to CNY 5,000 is duty-free. Storage of CNY 0.5/kg/day starts on the 4th working day, billed by customs."}
               if channel == "AIR-1" else
               {"zh": "包清关包税", "en": "Customs and duties included",
                "detail_zh": "仅限个人旧行李，全新物品不在包税范围内。", "detail_en": "Used personal belongings only; brand-new items are not covered."})
    return [
        {"id": "pay", "zh": "预付运费", "en": "Prepay the estimate",
         "detail_zh": "按估算运费预付，支持微信支付和支付宝。", "detail_en": "Prepay the estimated cost by bank card, WeChat Pay or Alipay.",
         "done": bool((task.get("payment") or {}).get("deposit"))},
        {"id": "pickup", "zh": "转人工约上门取件", "en": "Book a free pickup with an agent",
         "detail_zh": "美国境内免费上门取件，具体时间由客服与你确认。", "detail_en": "Pickup in the US is free; an agent arranges the time.",
         "done": bool((task.get("payment") or {}).get("weighed"))},
        {"id": "pack", "zh": "使用纸箱包装", "en": "Pack in cartons",
         "detail_zh": "单箱最长边小于 118 cm、次长边小于 74 cm，实重不超过 25 kg、体积重不超过 30 kg；每超出一项加收 280 元。",
         "detail_en": "Longest side under 118 cm, second under 74 cm, at most 25 kg actual and 30 kg volume weight per box; each limit exceeded adds CNY 280.", "done": False},
        {"id": "weigh", "zh": "取件称重，多退少补", "en": "Weighed at pickup; the difference is settled",
         "detail_zh": "按取件时实测的重量和尺寸计算实际运费，与预付金额多退少补。", "detail_en": "The final charge uses the weight and size measured at pickup: pay the difference, or get the extra back.",
         "done": (task.get("payment") or {}).get("status") == "settled"},
        {"id": "customs", **customs, "done": "cleared" in eta.happened(task)},
        {"id": "home", "zh": "清关后配送到家", "en": "Delivered to your door in China",
         "detail_zh": "空运 1–3 天抵达海关，清关约 10 天，之后由国内快递配送到家，可在“追踪”页查询物流。",
         "detail_en": "1–3 days by air, about 10 days for customs, then a domestic courier delivers it; track the number on the Track page.",
         "done": "delivered" in eta.happened(task)},
    ]


def sea_steps(task):
    """The offline steps after the checklist, with whether each one is already done."""
    fields = task.get("fields") or {}
    inbound = inbound_numbers(fields.get("inbound_tracking"))
    by_air = bool((task.get("selected_service") or {}).get("by_air"))
    paid = task.get("payment") or {}
    return [
        {"id": "pay", "zh": "预付运费", "en": "Prepay the estimate",
         "detail_zh": "按估算运费预付，支持微信支付和支付宝。", "detail_en": "Prepay the estimated cost by bank card, WeChat Pay or Alipay.", "done": bool(paid.get("deposit"))},
        {"id": "warehouse", "zh": "用国内快递寄到仓库", "en": "Send the parcel to the warehouse by domestic courier",
         "detail_zh": sea.warehouse_text(), "detail_en": sea.warehouse_text(english=True), "done": bool(inbound)},
        {"id": "inbound", "zh": "填写国内快递单号", "en": "Add the courier number once sent",
         "detail_zh": ("已填：" + "、".join(inbound)) if inbound else "寄出后在本页填写，仓库将据此识别你的包裹。",
         "detail_en": ("Added: " + ", ".join(inbound)) if inbound else "Once sent, add it on this page; the warehouse uses it to recognise your parcel.",
         "done": bool(inbound)},
        {"id": "weigh", "zh": "仓库称重，多退少补", "en": "The warehouse weighs it; the difference is settled",
         "detail_zh": "按仓库实测的重量和尺寸计算实际运费，与预付金额多退少补。", "detail_en": "The final charge uses the warehouse's measured weight and size: pay the difference, or get the extra back.",
         "done": paid.get("status") == "settled"},
        {"id": "ship", **({"zh": "空运发出，凭尾程单号查询物流", "en": "It flies; track it with the US tracking number"} if by_air else
                          {"zh": "装船发出，凭尾程单号查询物流", "en": "It ships; track it with the US tracking number"}),
         "detail_zh": "到达美国后提供尾程快递单号，可在“追踪”页查询。", "detail_en": "Once in the US you get a last-mile tracking number to use on the Track page.",
         "done": "departed" in eta.happened(task)},
    ]


# Field names in English, for the printable checklist's list of what is still missing.
FIELD_NAMES_EN = {"declared_value_usd": "declared value", "weight_kg": "weight", "length_cm": "length", "width_cm": "width", "height_cm": "height",
                  "destination_zip": "US ZIP code", "destination": "destination (city, state or ZIP)", "origin_province": "province or city in China",
                  "goods": "contents", "inbound_tracking": "courier number to the warehouse", "sender_name": "sender name", "sender_phone": "sender phone",
                  "sender_email": "sender email", "recipient_email": "recipient email",
                  "sender_address": "sender address", "recipient_name": "recipient name", "recipient_phone": "recipient phone",
                  "recipient_address": "recipient address", "items": "item list", "description": "description", "quantity": "quantity", "unit_price": "unit price"}


def issue_text_en(issue):
    """An item-list or address issue in English (the same wording as the page's own translation)."""
    if issue.get("message_en"): return issue["message_en"]
    code = issue.get("code") or ""
    line = f"Line {issue['item_index'] + 1}: " if issue.get("item_index") is not None else ""
    fixed = {"chinese_us_party": "The US side's name and address must be in English letters, e.g. Wang Xiaoming.",
             "missing_street": "Add the house number and street at the front, e.g. 1 Main St, Boston, MA 02110.",
             "missing_items": "Add the item list.", "missing_description": line + "say what the item is.",
             "vague_description": line + "too vague; say what it is, e.g. T-shirt or snacks.",
             "refused_item": line + "this cannot go home; customs destroys the whole shipment if found. Take it out.",
             "non_english_description": line + "write the description in English.", "zero_value": line + "the unit price is zero; enter its value.",
             "quantity_mismatch": line + "the invoice and packed quantities differ.", "invalid_item": line + "check the quantity and price."}
    if code in fixed: return fixed[code]
    if code == "zip_mismatch":
        zips = re.findall(r"\d{5}", issue.get("message") or "") + ["", ""]
        return f"The address ZIP code {zips[0]} differs from the ZIP used for the price, {zips[1]}; please check."
    if code == "invalid_email":
        return "The " + FIELD_NAMES_EN.get(issue.get("field"), "email") + " doesn't look right; write it like name@example.com."
    if code.startswith("missing_"):
        name = FIELD_NAMES_EN.get(issue.get("field") or code[8:], code[8:])
        return line + "add the " + name + "." if line else "Add the " + name + "."
    return issue.get("message") or ""


STEP_TEXT_EN = {"details": "Fill in the parcel details and compare rates", "service": "Choose a line"}

SUMMARY_STYLE = """<style>
body{font:15px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#17323b;max-width:850px;margin:32px auto;padding:30px}h1{font-size:28px}h2{font-size:20px;margin-top:28px}table{width:100%;border-collapse:collapse}th,td{border:1px solid #dfe5e0;padding:8px;text-align:left}th{width:30%;background:#f5f7f4}button{padding:8px 14px}@media print{button{display:none}}</style>"""


def _pending(task, checks, progress, english, home):
    """What is still missing, in the checklist's language."""
    if english:
        pending = [issue_text_en(issue) for issue in (checks or {}).get("issues", [])]
        pending += ["Add the " + FIELD_NAMES_EN.get(key, key) for key in progress["missing_fields"]]
        documents = "Fill in the pickup address, the recipient in China and the items" if home else "Fill in the sender, the US recipient and the items"
        pending += [{**STEP_TEXT_EN, "documents": documents}.get(step["id"], step["description"]) for step in progress["steps"][:3] if step["status"] != "complete"]
    else:
        pending = [issue["message"] for issue in (checks or {}).get("issues", [])]
        pending += ["补充" + ({**LABELS, **US_CN_LABELS} if home else LABELS).get(key, key) for key in progress["missing_fields"]]
        pending += [step["description"] for step in progress["steps"][:3] if step["status"] != "complete"]
    return list(dict.fromkeys(pending))


def _company_summary_html(task, kind, english):
    """The printable checklist for the company's sea/air line to the US (kind "sea") or home by air (kind "air")."""
    home = kind == "air"
    t = (lambda zh, en: en) if english else (lambda zh, en: zh)
    esc = lambda value: html.escape(str(value if value is not None and value != "" else t("待填写", "to be filled in")))
    fields = task.get("fields") or {}
    progress = task_progress(task)
    offer = (task.get("quote") or {}).get(kind) or {}
    selected = task.get("selected_service") or {}
    checks = task.get("checks") if (task.get("checks") or {}).get("kind") == kind else {}
    us_side = esc(fields.get("destination_city") or fields.get("destination_state") or "US") + (" " + esc(fields.get("destination_zip")) if fields.get("destination_zip") else "")
    route = (us_side + " → " + esc(fields.get("origin_province"))) if home else (esc(fields.get("origin_province")) + " → " + us_side)
    if home:
        title = t("回国行李寄件清单", "Shipping checklist: home to China by air")
        line_head, company, weigh = t("回国空运渠道", "Air line home"), esc(air.AIR["company_en" if english else "company"]), t("取件称重", "the pickup weighing")
    else:
        by_air = bool(selected.get("by_air"))
        title = t(("空运" if by_air else "海运") + "寄件清单", "Shipping checklist: " + ("air" if by_air else "sea") + " to the US")
        line_head, company, weigh = t(("空运" if by_air else "海运") + "渠道", ("Air" if by_air else "Sea") + " line"), esc(sea.SEA["company_en" if english else "company"]), t("仓库称重", "the warehouse weighing")
    join = lambda keys: " · ".join(str(fields.get(key)) for key in keys if fields.get(key)) or None
    size = " × ".join(str(measure(fields.get(key)) or t("待填写", "?")) for key in ["length_cm", "width_cm", "height_cm"])
    facts = [(t("货品", "Contents"), fields.get("goods")), (t("实际重量（kg）", "Actual weight (kg)"), measure(fields.get("weight_kg"))), (t("尺寸（cm）", "Size (cm)"), size)]
    if home:
        facts += [(t("美国取件", "US pickup"), join(["sender_name", "sender_phone", "sender_email", "sender_address"])),
                  (t("国内收件", "Recipient in China"), join(["recipient_name", "recipient_phone", "recipient_email", "recipient_address"]))]
    else:
        facts += [(t("寄件人", "Sender"), join(["sender_name", "sender_phone", "sender_email", "sender_address"])),
                  (t("收件人", "Recipient"), join(["recipient_name", "recipient_phone", "recipient_email"])), (t("收件地址", "Recipient address"), fields.get("recipient_address"))]
    rows = "".join("<tr><th>" + esc(label) + "</th><td>" + esc(value) + "</td></tr>" for label, value in facts)
    if progress["steps"][1]["status"] == "complete":
        name = selected.get("name_en") if english and selected.get("name_en") else selected.get("name")
        transit = selected.get("transit_en") if english and selected.get("transit_en") else selected.get("transit_zh")
        usd = selected.get("approx_usd")
        if home:
            terms = t("，计费 " + esc(offer.get("jin")) + " 斤，含每箱 80 元保险" + ("，包清关包税" if selected.get("duties_included") else "，含清关费 390 元"),
                      ", charged on " + esc(offer.get("jin")) + " jin, including CNY 80 insurance per box" + (", customs and duties included" if selected.get("duties_included") else ", including the CNY 390 clearance fee"))
        else:
            terms = t("，计费 " + esc(measure(selected.get("charged_kg") or offer.get("charged_kg"))) + " kg" + ("，包税" if selected.get("duties_included") else ""),
                      ", charged on " + esc(measure(selected.get("charged_kg") or offer.get("charged_kg"))) + " kg" + (", duties included" if selected.get("duties_included") else ""))
        amount = format(selected["known_subtotal"], ",.2f")
        cost = ("<p><strong>" + esc(name) + "</strong>" + t("（", " (") + esc(transit) + t("）", ")") + "</p><p>" +
                t("估算运费：<strong>人民币 " + amount + " 元</strong>" + ("（约 USD " + format(usd, ",.2f") + "）" if usd else ""),
                  "Estimated cost: <strong>CNY " + amount + "</strong>" + (" (about USD " + format(usd, ",.2f") + ")" if usd else "")) + terms + t("", ".") + "</p>")
    else:
        cost = "<p>" + t("还没选回国空运渠道。" if home else "还没选渠道。", "No line chosen yet.") + "</p>"
    lines = (checks or {}).get("lines") or []
    price_head = t("每件价值（元）", "Value each (CNY)") if home else t("单价（USD）", "Unit price (USD)")
    total = (t("申报合计：人民币 " + format(checks["calculated_total"], ",.2f") + " 元", "Declared total: CNY " + format(checks["calculated_total"], ",.2f")) if home else
             t("申报合计：USD ", "Declared total: USD ") + format(checks["calculated_total"], ",.2f")) if lines else ""
    items = ("<table><tr><th>" + t("品名", "Item") + "</th><th>" + t("数量", "Quantity") + "</th><th>" + price_head + "</th></tr>" + "".join(
        "<tr><td>" + esc(row["description"]) + "</td><td>" + str(row["quantity"]) + "</td><td>" + format(row["unit_price"], ".2f") + "</td></tr>" for row in lines) +
        "</table><p>" + total + "</p>") if lines else "<p>" + t("货品清单待填写。", "The item list is still to be filled in.") + "</p>"
    steps = air_steps(task) if home else sea_steps(task)
    todo = "".join("<li><strong>" + esc(step["en" if english else "zh"]) + "</strong>" + (t("（已完成）", " (done)") if step.get("done") and not home else "") + t("：", ": ") +
                   esc(step["detail_en" if english else "detail_zh"]) + "</li>" for step in steps)
    pending = _pending(task, checks, progress, english, home)
    missing = ("<h2>" + t("还缺什么", "Still needed") + "</h2><ul>" + "".join("<li>" + esc(item) + "</li>" for item in pending) + "</ul>") if pending else \
        "<p>" + t("寄件信息已填写完整。", "All shipping details are filled in.") + "</p>"
    refused = ("<p>" + t("禁止寄的东西：", "Not allowed: ") + esc(air.AIR["refused_en" if english else "refused_zh"]) + "</p>") if home else ""
    closing = t("这份清单不是订单，尚未订舱。运费是按你填的重量尺寸估算的，最终以" + weigh + "为准。",
                "This checklist is not an order and nothing is booked yet. The cost is estimated from the weight and size you entered; the final charge follows " + weigh + ".")
    return ("<!doctype html><html lang=\"" + t("zh-CN", "en") + "\"><meta charset=\"utf-8\"><title>" + title + " · Parcel Desk</title>" + SUMMARY_STYLE +
            "<button onclick=\"window.print()\">" + t("打印 / 另存为 PDF", "Print / Save as PDF") + "</button><h1>" + title + "</h1><p>" + company +
            t("（模拟公司）", " (simulated company)") + " · " + route + "</p><p>" + t("任务：", "Shipment: ") + esc(task.get("id")) + t(" · 更新时间：", " · Updated: ") +
            esc(task.get("updated_at")) + "</p><table>" + rows + "</table><h2>" + line_head + "</h2>" + cost + "<h2>" + t("货品清单", "Item list") + "</h2>" + items +
            missing + "<h2>" + t("接下来怎么寄", "What happens next") + "</h2><ol>" + todo + "</ol>" + refused + "<p>" + closing + " Prepared by Parcel Desk.</p>")


def summary_html(task, english=False):
    """Original printable preparation checklist, with all user-controlled text escaped; English when the page is in English."""
    if company_kind(task) in {"sea", "air"}: return _company_summary_html(task, company_kind(task), english)
    esc = lambda value: html.escape(str(value if value is not None and value != '' else '待填写'))
    fields = task.get('fields') or {}
    progress = task_progress(task)
    estimate = task.get('quote') or {}
    selected = task.get('selected_service') or {}
    checks = task.get('checks') or {}
    selected_valid = progress['steps'][1]['status'] == 'complete'
    us_side = esc(fields.get('destination_city') or fields.get('destination_state') or fields.get('destination_country') or 'US')
    route = (us_side + ' → ' + esc(fields.get('origin_province'))) if fields.get('direction') == 'us_cn' else (esc(fields.get('origin_province')) + ' → ' + us_side)
    facts = [('货品', fields.get('goods')), ('美国邮编', fields.get('destination_zip')),
             ('实际重量（kg）', measure(fields.get('weight_kg'))),
             ('尺寸（cm）', ' × '.join(str(measure(fields.get(key)) or '待填写') for key in ['length_cm','width_cm','height_cm'])),
             ('预算（CNY）', fields.get('budget_cny')), ('期望送达日期', fields.get('deadline'))]
    rows = ''.join('<tr><th>' + esc(label) + '</th><td>' + esc(value) + '</td></tr>' for label, value in facts)
    steps = ''.join('<li><strong>' + esc(step['title']) + '</strong>：' + esc(step['description']) + '</li>' for step in progress['steps'])
    if selected_valid:
        currency = selected.get('currency') or 'CNY'
        cost = '<p><strong>' + esc(selected.get('service')) + ' · ' + esc(selected.get('name')) + '</strong></p><p>已知参考费用小计：<strong>' + currency + ' ' + format(selected['known_subtotal'], ',.2f') + '</strong>' + ('（约人民币 ' + format(selected['approx_cny'], ',.2f') + '）' if selected.get('approx_cny') else '') + '</p>'
        cost += ('<p>计费重量：' + esc(estimate.get('billable_lb')) + ' lb；美国出口分区：N（中国大陆）</p>' if estimate.get('direction') == 'us_cn'
                 else '<p>计费重量：' + esc(estimate.get('billable_kg')) + ' kg；美国分区：' + esc(estimate.get('zone')) + '</p>')
        tax = estimate.get('import_tax') or {}
        if tax.get('rate_percent') is not None:
            cost += '<p>中国进口税估算：' + ('免征（税额 ' + format(tax['tax_cny'], ',.2f') + ' 元，不超过 50 元）' if tax['waived'] else '约人民币 ' + format(tax['payable_cny'], ',.2f') + ' 元') + '</p>'
    else: cost = '<p>尚未选定当前有效的参考运输方案。</p>'
    pending = list(estimate.get('pending') or [])
    pending.extend(issue['message'] for issue in checks.get('issues', []))
    pending.extend(checks.get('review_items') or ['进口人、HS 编码、签字及最终申报信息'])
    pending.extend('补充' + LABELS.get(key, key) for key in progress['missing_fields'])
    pending = list(dict.fromkeys(pending))
    outstanding = ''.join('<li>' + esc(item) + '</li>' for item in pending)
    document_status = '基础一致性检查通过' if checks.get('status') == 'checked' else '需修正或尚未检查'
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>寄件准备清单 · Parcel Desk</title><style>
body{font:15px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#17323b;max-width:850px;margin:32px auto;padding:30px}h1{font-size:28px}h2{font-size:20px;margin-top:28px}table{width:100%;border-collapse:collapse}th,td{border:1px solid #dfe5e0;padding:10px;text-align:left}th{width:32%;background:#f4f6f3}li{margin:7px 0}.note{padding:14px;background:#f3f6ef}button{padding:10px 16px}@media print{button{display:none}body{margin:0;padding:15px;max-width:none}}</style>
<button onclick="window.print()">打印 / 另存为 PDF</button><h1>寄件准备清单</h1><p>''' + route + '</p><p>任务：' + esc(task.get('id')) + ' · 更新时间：' + esc(task.get('updated_at')) + '</p><table>' + rows + '</table><h2>任务进度</h2><ol>' + steps + '</ol><h2>已选参考方案</h2>' + cost + '<h2>单证检查</h2><p>' + document_status + '</p><h2>继续核对</h2><ul>' + outstanding + '</ul><p class="note">这是寄件准备资料，尚未订舱、付款或提交海关文件。参考费用不等于当期账户最终报价；承运覆盖、实际附加费和送达日期仍需承运人确认。</p><p>Parcel Desk · Preparation checklist</p></html>'


STATUS = {
    "draft": ("填写中", "Filling in", "接着填包裹信息", "Finish the parcel details", "rates"),
    "choose": ("待选渠道", "Choose a line", "比较运费，选一个渠道", "Compare rates and choose a line", "rates"),
    "documents": ("待填收件人", "Add recipient", "填寄件人、收件人和货品", "Add the sender, recipient and items", "documents"),
    "documents_home": ("待填取件和收件人", "Add pickup and recipient", "填美国取件地址、国内收件人和货品", "Add the pickup address, recipient in China and items", "documents"),
    "pay": ("待付款", "Ready to pay", "预付运费", "Prepay the estimate", "summary"),
    "ready": ("清单已备好", "Checklist ready", "查看并打印准备清单", "Review and print the checklist", "summary"),
    "weighing": ("待寄到仓库", "Send to warehouse", "寄到仓库并填快递单号", "Send it to the warehouse and add the courier number", "summary"),
    "weighing_sent": ("待仓库称重", "Awaiting weighing", "等仓库收货称重", "Waiting for the warehouse to weigh it", "summary"),
    "weighing_home": ("待取件称重", "Awaiting pickup", "转人工约上门取件，取件时称重", "Book the pickup; it is weighed then", "summary"),
    "balance_due": ("待补差价", "Difference to pay", "补交称重后的差价", "Pay the difference after weighing", "summary"),
    "settled": ("已结清", "Paid in full", "运费已结清，等待发出", "Paid in full; on its way soon", "summary"),
    "in_transit": ("运输中", "In transit", "包裹运输中，可查看物流进度", "On its way; see the progress", "summary"),
    "out_for_delivery": ("派送中", "Out for delivery", "包裹正在派送", "Your parcel is out for delivery", "summary"),
    "delivered": ("已签收", "Delivered", "包裹已签收", "Your parcel has been delivered", "summary"),
}


def shipment_status(task):
    """Where one shipment stands and what the customer does next, for the home card and the recent list."""
    kind, pay = company_kind(task), task.get("payment") or {}
    progress = task_progress(task)
    steps = {step["id"]: step["status"] for step in progress.get("steps", [])}
    home = (task.get("fields") or {}).get("direction") == "us_cn"
    events = eta.happened(task)
    if pay.get("status") == "settled":
        key = ("delivered" if "delivered" in events else "out_for_delivery" if "out_for_delivery" in events
               else "in_transit" if "departed" in events else "settled")
    elif pay.get("status") == "balance_due": key = "balance_due"
    elif pay.get("status") == "deposit_paid": key = "weighing_home" if home else "weighing"
    elif progress.get("ready_for_summary"): key = "pay" if kind else "ready"
    elif steps.get("service") == "complete": key = "documents_home" if home else "documents"
    elif steps.get("details") == "complete": key = "choose"
    else: key = "draft"
    if key == "weighing" and inbound_numbers((task.get("fields") or {}).get("inbound_tracking")): key = "weighing_sent"
    zh, en, next_zh, next_en, view = STATUS[key]
    result = {"key": key.replace("_home", "").replace("_sent", ""), "zh": zh, "en": en, "next_zh": next_zh, "next_en": next_en, "view": view,
              "done": key in {"settled", "in_transit", "out_for_delivery", "delivered"}}
    # Once paid, the estimated delivery window (or the delivery day) goes with the status.
    if pay.get("deposit") and kind:
        line = eta.timeline(task)
        if line: result.update(eta_from=line["eta_from"], eta_to=line["eta_to"], delivered=line["delivered"])
    return result
