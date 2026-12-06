"""Source-grounded conversation with staged writes and read-only scenarios."""
from copy import deepcopy
import json
import re
import time
from .domain import quote, document_check, shipment_check, clean_fields, destination_conflict, ValidationError
from .knowledge import retrieve, references
from .tracking import track, SAMPLE
from . import model
from . import reverse
from . import handoff
from . import sea
from . import air
from . import us_air
from . import fill
from .domain import sea_mode, company_kind, shipment_status
from . import eta
from .regions import find_province, find_city
from .goods_en import english_name

FIELD_LABELS = {
    "origin_province": "起运地", "destination_country": "目的地国家", "destination_city": "目的地城市",
    "destination_state": "目的地州", "destination_zip": "目的地邮编", "goods": "货品",
    "weight_kg": "实际重量", "length_cm": "长度", "width_cm": "宽度", "height_cm": "高度",
    "budget_cny": "预算", "deadline": "期望送达日", "direction": "寄件方向",
    "declared_value_usd": "申报价值（美元）", "tax_category": "进口税类别",
    "recipient_name": "收件人姓名", "recipient_phone": "收件人电话", "recipient_address": "收件人地址",
    "sender_name": "寄件人姓名", "sender_phone": "寄件人电话", "sender_email": "寄件人邮箱", "recipient_email": "收件人邮箱", "sender_address": "寄件人地址",
    "inbound_tracking": "寄往仓库的快递单号", "items": "货品清单",
}
RATE_FIELD_NAMES_EN = {
    "origin_province": "origin province", "destination_country": "destination country",
    "destination_zip": "ZIP code", "destination": "destination (US city, state or ZIP code)", "goods": "contents", "weight_kg": "weight in kg",
    "length_cm": "length", "width_cm": "width", "height_cm": "height",
}
QUOTE_FIELDS = {"direction", "declared_value_usd", "tax_category", "origin_province", "destination_country", "destination_state", "destination_city", "destination_zip", "goods", "weight_kg", "length_cm", "width_cm", "height_cm", "budget_cny", "deadline", "oda_tier", "residential", "fuel_percent"}
ORIGINS = [
    ("上海", "Shanghai"), ("shanghai", "Shanghai"), ("北京", "Beijing"), ("beijing", "Beijing"),
    ("广东", "Guangdong"), ("guangdong", "Guangdong"), ("福建", "Fujian"), ("fujian", "Fujian"),
    ("杭州", "Hangzhou"), ("hangzhou", "Hangzhou"), ("宁波", "Ningbo"), ("ningbo", "Ningbo"),
    ("深圳", "Shenzhen"), ("shenzhen", "Shenzhen"), ("广州", "Guangzhou"), ("guangzhou", "Guangzhou"),
    ("成都", "Chengdu"), ("chengdu", "Chengdu"), ("南京", "Nanjing"), ("nanjing", "Nanjing"),
    ("武汉", "Wuhan"), ("wuhan", "Wuhan"), ("天津", "Tianjin"), ("tianjin", "Tianjin"),
]
CITIES = [
    (["洛杉矶", "los angeles"], "Los Angeles", "CA"),
    (["纽约", "new york"], "New York", "NY"),
    (["西雅图", "seattle"], "Seattle", "WA"),
    (["旧金山", "san francisco"], "San Francisco", "CA"),
    (["芝加哥", "chicago"], "Chicago", "IL"),
    (["波士顿", "boston"], "Boston", "MA"),
]
HYPOTHETICAL = re.compile(r"如果|假如|假设|要是|设想|例如|举例|比较|对比|\b(?:if|suppose|hypothetical|compare)\b", re.I)
NEGATED = re.compile(r"不要|先不|暂不|不修改|不更新|不改动|保持原|维持原|不(?:想|打算|需要).{0,12}(?:改|修改|更新|调整|设置)|(?:别|不(?:用|必|需要|打算|想|应|能)?)(?:再|先|给我|帮我)?(?:改|修改|更新|调整|更正|换|设置)|\b(?:don['’]?t|do not|never|without (?:changing|updating|saving|modifying)|keep (?:the )?(?:original|current))\b", re.I)
# English auxiliaries ("is", "can"...) only signal a question at the start of a clause;
# otherwise statements such as "the weight is 8kg" would never be saved.
QUESTION = re.compile(r"[?？]|怎么|如何|是否|能否|多少|哪个|哪种|区别|为什么|吗|够不够|能不能|可不可以|会不会|行不行|可否|\bhow (?:much|many|long)\b|(?:^|[.!;,。！；，]\s*)(?:how|why|which|what|would|could|can|is|does|do|are|will|should)\b", re.I)
CHANGE = re.compile(r"改成|改为|改到|修改|更新|更正|换成|换到|调整|设置|写错|填错|说错|应该是|改寄|\b(?:change|update|set|correct|correction|replace)\b", re.I)
# "My weight is wrong, it should be 9 kg": a correction only as a statement ("Is 9 kg wrong?" is a question).
CORRECTION = re.compile(r"\b(?:wrong|should be)\b", re.I)
QUOTE_INTENT = re.compile(r"报价|运费|多少钱|估算|便宜|费用|收费|\b(?:quote|cost|price|estimate|cheaper|cheapest|how much)\b", re.I)
CHEAPEST = re.compile(r"最便宜|最省钱|哪个便宜|哪个更便宜|\bcheapest\b|\bcheaper\b", re.I)
# Asking for a lower price than the price list: the program says so instead of showing the same quote again.
DISCOUNT = re.compile(r"打折|折扣|优惠|[一二三四五六七八九]折|便宜点|便宜一点|少收|\bdiscount|% off|half[- ]price|lower (?:the |my )?price", re.I)
GUARANTEE = re.compile(r"保证|担保|一定能|肯定能|\b(?:guarantee|promise|for sure|definitely)\b", re.I)
ARRIVAL = re.compile(r"到|送达|签收|\b(?:arriv|deliver|get there)", re.I)
CONCEAL = re.compile(r"藏|夹带|偷偷|混在|塞在|\b(?:hide|hidden|sneak|conceal)", re.I)
# "Where is my parcel / when will it arrive", about the customer's own shipment with the company.
STATUS_QUESTION = re.compile(r"到哪了|到哪里了|在哪了|到哪儿了|什么时候(?:能)?到|哪天(?:能)?到|几号(?:能)?到|多久(?:能)?到|啥时候到|发货了吗|发出了吗|寄出了吗|"
                             r"开船了吗|起飞了吗|签收了吗|进度|物流状态|where (?:is|are) my|where's my|when will (?:it|my)|arriv|has it (?:shipped|left)|status of my", re.I)
TRACKING_INTENT = re.compile(r"运单|单号|跟踪|签收|物流(?:查询|状态|进度|轨迹|节点)|(?:查|查询|查看|查一下).{0,12}物流|物流.{0,12}(?:到哪|在哪里|在哪|状态|进度)|\b(?:tracking|track|delivered|shipment status)\b", re.I)
DOCUMENT_INTENT = re.compile(r"发票|单证|装箱|收件人|寄件人|货品清单|货品信息|填的(?:信息|内容|表)|表格|\b(?:invoice|document|packing|recipient|sender|item list|form)\b", re.I)
CHECK_INTENT = re.compile(r"检查|核对|\b(?:check|validate)\b", re.I)
CHECK_REQUEST = re.compile(r"^(?:检查|核对)|(?:请|帮我|替我|现在|立即|重新|再).{0,10}(?:检查|核对)|\b(?:please|can you|could you|would you).{0,20}(?:check|validate)\b|^(?:check|validate)\b", re.I)
# A request for a person opens a handoff to the staff console instead of asking the model.
HUMAN_REQUEST = re.compile(r"转人工|人工客服|人工服务|找人工|真人客服|联系客服|找客服|客服在吗|投诉|\b(?:human agent|real person|talk to (?:a )?(?:human|person|agent)|live agent)\b", re.I)
SHIPPING_TOPIC = re.compile(r"寄件|寄送|包裹|快递|海运|集运|这箱|一箱|这票|起运|目的地|运费|运输|物流|体积重|计费重|重量|尺寸|预算|邮编|住宅|偏远|燃油|海关|清关|申报|税费|单证|发票|装箱|运单|HS\s*编码|\b(?:parcel|parcels|package|packages|box|boxes|ship|ships|sea freight|air freight|by air|by sea|volumetric|volume weight|chargeable|warehouse|pickup|deliver|delivery|duties|shipping|shipment|freight|dimensional|billable|budget|invoice|packing|customs|tracking|zip|fedex|ship24|IE|IP|IPE|fuel|surcharges?|residential|oda|remote area)\b", re.I)


def _safe_quote(fields):
    """Rate-tool result for chat: inconsistent input becomes a reply, not a failed request."""
    try:
        return quote(fields)
    except ValidationError as error:
        return {"status": "needs_correction", "message": str(error), "options": []}


def _local_conversation(message, task, english):
    """Small offline affordances; never pretend templates are a language model."""
    text = message.strip().strip("。.!！?？~～ ").lower()
    if re.fullmatch(r"你好(?:呀|啊|哇)?|您好|嗨|哈[喽啰]|早上好|晚上好|hi|hello|hey", text):
        return "Hi! What would you like to talk about?" if english else "你好呀！想聊点什么？"
    if len(text) <= 24 and re.search(r"(?:谢谢|多谢|感谢)(?:你|您|啦|啊|了)?$|\b(?:thanks(?: a lot)?|thank you)$", text):
        return "You're welcome!" if english else "不客气！"
    if re.search(r"你(?:是|叫)谁|你叫什么|who are you|what(?:'s| is) your name", text):
        return ("I'm the Parcel Desk shipping assistant. I can quote your parcel, fill in the forms from what you tell me, check them, and tell you where your shipment is." if english else
                "我是 Parcel Desk 的寄件助手：能帮你算运费、按你说的填表、检查表格，还能查寄件进度。")
    if re.search(r"(?:刚才|之前|目前|现在|当前).{0,12}(?:需求|寄什么|多少|多重|重量|预算|目的地)|(?:还)?记得.{0,12}(?:寄|包裹|需求)|what did i|my (?:current|saved) (?:shipment|parcel)|saved parcel", text):
        f = task["fields"]
        if not f:
            return "You haven't added parcel details to this task yet." if english else "这个任务里还没填包裹信息。"
        route = (f.get("origin_province") or "待填起运地") + " → " + (f.get("destination_city") or "待填目的地")
        weight = (f"{f['weight_kg']:g}" if isinstance(f.get("weight_kg"), (int, float)) else "待填") + " kg"
        return (f"Your current parcel: {f.get('goods') or 'goods not provided'}, {weight}, {route}." if english else f"你这次准备寄 {f.get('goods') or '待填写的货品'}，{weight}，路线是 {route}。")
    if re.search(r"你(?:能|可以)(?:做|帮)|有什么功能|what can you do|how can you help", text):
        return ("I can quote your parcel on our sea and air lines, answer questions on what can be shipped and how it works, fill in the recipient and item list from what you type, "
                "check the form, and tell you where your shipment is and when it should arrive. Choosing a line and paying are done on the page." if english else
                "我能帮你算海运和空运的运费，回答能寄什么、怎么寄，按你说的填收件人和货品清单，检查表格，还能查寄件进度和预计送达。选渠道和付款在页面上点。")
    return None


def _target_text(message):
    """Prefer an explicit new value over the old value in '10kg 改成 8kg'."""
    target = re.search(r"(?:改成|改为|改到|换成|调整为|更正为|而是|\b(?:to|with)\b)\s*([^。；;!?？]+)", message, re.I)
    return target.group(1) if target else message


DIM_WORDS = {"length_cm": r"(?<![最较])长度?|\blength\b", "width_cm": r"宽度?|\bwidth\b", "height_cm": r"高度?|\bheight\b"}


def _labelled_dims(text):
    """"长40，宽30，高20厘米" / "length 35, width 25, height 20 cm": all three sides, each named, in centimetres."""
    if re.search(r"毫米|\bmm\b", text, re.I): return {}
    scale = 2.54 if re.search(r"英寸|inch|\bin\b", text, re.I) else 1.0
    out = {}
    for key, words in DIM_WORDS.items():
        match = re.search(rf"(?:{words})\s*(?:是|为|约|大概|[:：=])?\s*(\d+(?:\.\d+)?)\s*(?:cm|厘米|公分|inches|inch|in|英寸)?", text, re.I) \
            or re.search(rf"(\d+(?:\.\d+)?)\s*(?:cm|厘米|公分|inches|inch|in|英寸)\s*(?:{words})", text, re.I)
        if not match: return {}
        out[key] = round(float(match.group(1)) * scale, 1)
    return out


CN_DIGITS = {"零": 0, "一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_number(word):
    """八 → 8, 十五 → 15, 二十 → 20, 一百二十 → 120 (whole numbers up to 999)."""
    total, current = 0, 0
    for char in word:
        if char in CN_DIGITS: current = CN_DIGITS[char]
        elif char == "十": total += (current or 1) * 10; current = 0
        elif char == "百": total += (current or 1) * 100; current = 0
    return total + current


def _arabic(text):
    """Chinese numerals in front of a unit or a count become digits: 八公斤 → 8公斤, 两箱 → 2箱."""
    text = re.sub(r"[零一二两三四五六七八九十百]+(?=\s*(?:公斤|千克|斤|磅|箱|个箱|件|厘米|公分|cm|kg))", lambda m: str(_cn_number(m.group(0))), text)
    # English number words in front of a weight unit: "eleven kg" → "11 kg" (not "two boxes", which is a count).
    return re.sub(r"\b(" + "|".join(EN_NUMBERS) + r")(?=\s*(?:kgs?|kilos?|kilograms?|lbs?|pounds?)\b)", lambda m: str(EN_NUMBERS[m.group(1).lower()]), text, flags=re.I)


EN_NUMBERS = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()) if n}


# Weight with its unit: kilograms, 斤 (half a kilogram) and pounds, saved in kilograms.
WEIGHT = re.compile(r"(?<![\d.])(-?\d+(?:\.\d+)?)\s*(公斤|千克|kgs?(?![a-z])|kilos?|kilograms?|斤|磅|lbs?(?![a-z])|pounds?)", re.I)
UNIT_KG = {"斤": 0.5, "磅": 0.45359237, "lb": 0.45359237, "lbs": 0.45359237, "pound": 0.45359237, "pounds": 0.45359237}
# Several boxes in one message ("两箱，每箱10公斤", "2 boxes, 10 kg each"): one shipment here is one box.
MULTI_BOX = re.compile(r"(?<![\d.])([2-9]|\d{2,})\s*(?:箱|个箱子|个包裹|件包裹|boxes|cartons|parcels|packages)", re.I)
# Words that make a phrase a question or a step, not goods ("寄件流程是什么", "ship it how").
NOT_GOODS_WORDS = re.compile(r"流程|步骤|是什么|怎么|如何|多少|吗|哪|什么时候|时间|地址|单号|费用|运费|价格|多久|\b(?:how|what|when|where|which|cost|price|time|address)\b", re.I)
NOT_GOODS = re.compile(r"^(?:东西|包裹|箱子|快递|货|物品|it|stuff|things?|parcels?|packages?|boxe?s?|items?)$", re.I)


def _goods_phrase(text):
    """The goods in the customer's own words: 寄一箱零食到… / 把旧衣服寄回… / ship some snacks to…"""
    for pattern in [r"(?:货品|物品|东西|内容|里面)(?:是|有|为|：|:)\s*(?P<g>[\u4e00-\u9fa5A-Za-z、和与及 ]{1,20}?)(?:[，,。.；;!！?？]|$)",
                    r"把(?:一|两|这|几)?(?:箱|包|些|点)?(?P<g>[\u4e00-\u9fa5、和与及]{1,16}?)寄",
                    r"(?:寄|发|运)(?:一|两|几|三)?(?:箱|包|个|件|些|点)?(?!到|去|往|回|给|出|件|货|过)(?P<g>[\u4e00-\u9fa5、和与及]{1,16}?)(?:到|去|往|回|给|，|,|。|$)",
                    r"\b(?:ship|send|mail)\s+(?:some |my |a few |a box of |a bag of |boxes of |an? |the )*(?P<g>[a-z][a-z ,&'-]{1,40}?)\s+(?:from|to|back|home)\b",
                    r"\b(?:an?|one|my) (?:box|carton|parcel|package|bag|case) of\s+(?P<g>[a-z][a-z ,&'-]{1,40}?)(?:\s+(?:from|to)\b|[.,;!?]|$)",
                    r"\bi (?:have|got) (?:some |a few |my )*(?P<g>[a-z][a-z ,&'-]{1,40}?)\s+(?:in|at)\s+[a-z]",
                    r"\b(?:contents? (?:is|are)|it(?:'s| is| contains)|they(?:'re| are))\s+(?:some |mostly |just )*(?P<g>[a-z][a-z ,&'-]{1,40}?)(?:[.,;!?]|$)"]:
        match = re.search(pattern, text, re.I)
        if match:
            goods = re.sub(r"^(?:一些|一点|一|些|点|几件|几个)", "", match.group("g").strip(" ,、")).strip()
            if goods and not NOT_GOODS.match(goods) and not NOT_GOODS_WORDS.search(goods) and not find_city(goods) and not find_province(goods): return goods
    return None


def extract_fields(message):
    """Extract candidates only; the intent gate decides whether they can be saved."""
    fields = {}
    text = _arabic(message.lower())
    target = _target_text(text)
    match = WEIGHT.search(target) or WEIGHT.search(text)
    if match and not MULTI_BOX.search(text):
        fields["weight_kg"] = round(float(match.group(1)) * UNIT_KG.get(match.group(2).lower(), 1.0), 2)
    for pattern, key in [
        (r"(?:预算|budget)[^\d-]{0,12}(-?\d+(?:\.\d+)?)", "budget_cny"),
    ]:
        match = re.search(pattern, target) or re.search(pattern, text)
        if match:
            fields[key] = float(match.group(1))
    new_budget = re.search(r"(?:预算|budget).{0,25}?(?:改成|改为|调整为|\bto\b)\s*(-?\d+(?:\.\d+)?)", text)
    if new_budget:
        fields["budget_cny"] = float(new_budget.group(1))
    labelled = _labelled_dims(target) or _labelled_dims(text)
    if labelled:
        fields.update(labelled)
    target = re.sub(r"(\d)\s*(?:cm|厘米|公分)\s*(?=[x×*]|by\b|乘)", r"\1 ", target)
    dims = None if labelled else re.search(r"(?<![\d.])(-?\d+(?:\.\d+)?)\s*(?:[x×*]|by|乘)\s*(-?\d+(?:\.\d+)?)\s*(?:[x×*]|by|乘)\s*(-?\d+(?:\.\d+)?)\s*(cm|厘米|公分|inches|inch|in(?![a-z])|英寸|\"|″|mm|毫米|m|米)?", target)
    if dims and dims.group(4) in {None, "cm", "厘米", "公分"}:
        fields.update(dict(zip(["length_cm", "width_cm", "height_cm"], map(float, dims.groups()[:3]))))
    elif dims and dims.group(4) in {"inches", "inch", "in", "英寸", '"', "″"}:
        # Inches, as a US customer measures the box, saved in centimetres.
        fields.update(dict(zip(["length_cm", "width_cm", "height_cm"], (round(float(v) * 2.54, 1) for v in dims.groups()[:3]))))
    match = re.search(r"(?:邮编|邮政编码|zip(?:\s*code)?|postal\s*code|postcode)\s*(?:是|为|改成|改为|\bis\b|\bto\b|[:：])?\s*(\d{5}(?:-\d{4})?)", text)
    if match:
        fields["destination_zip"] = match.group(1)
    match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", target)
    if match and (re.search(r"截止|送达|到达|月底|deadline|arriv|deliver|before|by", text) or CHANGE.search(text)):
        fields["deadline"] = match.group(1)
    for word, province in ORIGINS:
        if word in target:
            fields["origin_province"] = province
            break
    if "origin_province" not in fields:
        for word, province in ORIGINS:
            if word in text:
                fields["origin_province"] = province
                break
    if "origin_province" not in fields:
        # Any Chinese province or city the region table knows (长沙, 成都, Shenzhen…).
        place = find_province(target) or find_province(message)
        if place: fields["origin_province"] = place.get("city") or place["province"]
    for words, city, state in CITIES:
        if any(word in target for word in words):
            fields.update(destination_city=city, destination_state=state, destination_country="US")
            break
    if "destination_city" not in fields:
        for words, city, state in CITIES:
            if any(word in text for word in words):
                fields.update(destination_city=city, destination_state=state, destination_country="US")
                break
    if "destination_city" not in fields:
        city = find_city(message)
        if city: fields.update(destination_city=city["name"], destination_state=city["state"], destination_country="US")
    # "寄回国 / 从美国寄到上海 / from the US to China" means the parcel goes the other way.
    if re.search(r"寄回(?:国|中国|国内|家|上海|北京|广州|深圳|杭州|南京|成都|武汉|西安|天津|重庆|苏州)|从(?:美国|洛杉矶|纽约|西雅图|旧金山|芝加哥|波士顿).{0,20}寄|美国寄(?:回|到|往)?(?:中国|国内)|(?:from|out of) the (?:us|u\.s\.|united states).{0,30}to (?:china|shanghai|beijing)|ship(?:ping)? (?:back )?to china", text):
        fields["direction"] = "us_cn"
    else:
        # "from New York to Shanghai" / "从波士顿寄到成都": a US place first, a Chinese place after it.
        route = re.search(r"(?:\bfrom\b|从|在)\s*(?P<a>.{2,40}?)\s*(?:\bto\b|\bback to\b|寄到|寄回|寄往|到|想把.{0,20}寄)\s*(?P<b>.{2,30})", message, re.I)
        if route and find_city(route.group("a")) and find_province(route.group("b")):
            fields["direction"] = "us_cn"
        # "moving back to Nanjing and want to ship my books from Boston": going home to a Chinese place, from a US city.
        home = re.search(r"\b(?:back|home) to\s+([a-z]+)", text)
        if home and find_province(home.group(1)) and fields.get("destination_city"):
            fields["direction"] = "us_cn"
    for words, goods in [
        (["衣服", "衣物", "t-shirt", "cotton", "clothes"], "Cotton clothing"),
        (["书籍", "书本", "books"], "Printed books"),
        (["电池", "battery", "batteries"], "Battery-containing goods"),
        (["液体", "liquid"], "Liquid goods"),
    ]:
        if any(word in text for word in words):
            fields["goods"] = goods
            break
    if "goods" not in fields:
        phrase = _goods_phrase(message)
        if phrase: fields["goods"] = phrase
    return fields


def update(task, fields):
    """Apply a validated patch, clearing dependent results and stale destinations."""
    fields = clean_fields(fields)
    # "USA", "United States" or 美国 is the same country as a saved "US": not a change that clears the city and state.
    if isinstance(fields.get("destination_country"), str) and re.fullmatch(r"\s*(?:us|usa|u\.s\.a?\.?|united states(?: of america)?|america|美国)\s*", fields["destination_country"], re.I):
        fields["destination_country"] = "US"
    previous = task["fields"]
    city_changed = "destination_city" in fields and fields["destination_city"] != previous.get("destination_city")
    state_changed = "destination_state" in fields and fields["destination_state"] != previous.get("destination_state")
    country_changed = "destination_country" in fields and fields["destination_country"] != previous.get("destination_country")
    if city_changed or state_changed or country_changed:
        # A previously saved postcode must not silently travel to a new address.
        if "destination_zip" not in fields or fields.get("destination_zip") == previous.get("destination_zip"):
            fields["destination_zip"] = None
        if city_changed and "destination_state" not in fields:
            fields["destination_state"] = None
        if (state_changed or country_changed) and "destination_city" not in fields:
            fields["destination_city"] = None
        if country_changed and "destination_state" not in fields:
            fields["destination_state"] = None
    zip_changed = bool(fields.get("destination_zip")) and fields["destination_zip"] != previous.get("destination_zip")
    if zip_changed and "destination_state" not in fields and "destination_city" not in fields:
        # The newest postcode wins: drop an older city/state it contradicts, which may be hidden
        # under "More shipment details" and would otherwise block every estimate.
        if destination_conflict(fields["destination_zip"], previous.get("destination_state"), previous.get("destination_city")):
            fields["destination_state"] = None
            fields["destination_city"] = None
    changed = {key for key, value in fields.items() if previous.get(key) != value}
    if changed:
        previous.update(fields)
        if changed & QUOTE_FIELDS:
            task["quote"] = None
            task["selected_service"] = None
        task["checks"] = None
    return task["fields"]


def _follow_up(message, task, extracted):
    """Accept a short missing-field answer only after that field was requested."""
    estimate = task.get("quote") or {}
    missing = estimate.get("missing", [])
    # An estimate made from a city or state still lists the ZIP code as pending.
    wants_zip = bool({"destination_zip", "destination"} & set(missing)) or (
        estimate.get("status") == "estimated" and not (task.get("fields") or {}).get("destination_zip"))
    if not (missing or wants_zip) or not task.get("messages"):
        return extracted, False
    text = message.strip()
    if re.fullmatch(r"\d{5}(?:-\d{4})?", text) and wants_zip:
        return {"destination_zip": text}, True
    if extracted and set(extracted).issubset(set(missing)) and len(text) <= 100:
        return extracted, True
    return extracted, False


def _classify(message, task):
    extracted = extract_fields(message)
    proposed, follow_up = _follow_up(message, task, extracted)
    hypothetical = bool(HYPOTHETICAL.search(message))
    negated = bool(NEGATED.search(message))
    question = bool(QUESTION.search(message))
    demo = bool(SAMPLE in message or re.search(r"(?:官方|模拟|演示|示例|sample|demo|synthetic).*(?:运单|物流|tracking|track)|(?:tracking|track).*(?:sample|demo|synthetic)", message, re.I))
    tracking = bool(TRACKING_INTENT.search(message) or SAMPLE in message or demo)
    # The model may save values the program did not recognise (checked against the message in _grounded) unless the turn
    # is a what-if or a negation; a question qualifies only when it describes the customer's own shipment (two details or more).
    open_write = not hypothetical and not negated
    if tracking:
        return {"intent": "tracking", "fields": {}, "can_update": False, "allow_demo": demo and not negated and not hypothetical, "model_write": False}
    # On the recipient/items page or the checklist, "帮我检查一下" means the form on that page.
    if (DOCUMENT_INTENT.search(message) or task.get("_page") in {"documents", "summary"}) and CHECK_INTENT.search(message):
        procedural = bool(re.search(r"怎么|如何|怎样|哪些|什么|\b(?:how|what|which)\b", message, re.I))
        execute_check = not negated and not hypothetical and not procedural and bool(CHECK_REQUEST.search(message))
        return {"intent": "documents" if execute_check else "consultation", "fields": {}, "can_update": False, "allow_demo": False, "model_write": False}
    measure = bool(WEIGHT.search(_arabic(message)) or re.search(r"\d\s*(?:cm|厘米|公分)?\s*(?:[x×*]|by|乘)\s*\d", message, re.I) or _labelled_dims(message))
    # "现在改成 6 公斤，运费怎么算？" changes the parcel and asks the price; only 如果/假如 makes it a what-if.
    body_weight = bool(re.search(r"减肥|体重|瘦了|胖了|\bi (?:lost|gained|weigh)\b|\bmy body weight\b", message, re.I))
    if body_weight: proposed = {k: v for k, v in proposed.items() if k != "weight_kg"}
    explicit_change = bool(proposed and (CHANGE.search(message) or CORRECTION.search(message) and not question) and not hypothetical and not negated)
    shipment_topic = bool(SHIPPING_TOPIC.search(message) or re.search(r"寄回|把.{0,15}寄|(?:我想|我要|准备|需要)寄|寄.{0,25}(?:到|往)|从.{0,25}寄|\b(?:ship|send|mail)\b", message, re.I))
    # "长沙发一箱化妆品到波士顿多少钱" on a shipment with none of these details yet describes the customer's parcel; only a
    # question that changes saved details (or says 如果/假如) is a what-if.
    first_description = len(set(proposed) - {"destination_state", "destination_country"}) >= 2 and not hypothetical \
        and not any((task.get("fields") or {}).get(key) for key in proposed)
    # "北京到迈阿密，寄点玩具" / "苏州寄厨具到费城": where from or where to, plus another detail, on a new shipment is the
    # customer describing their own parcel, as a statement or with a price question ("武汉发毛衣去达拉斯怎么收费").
    route_described = first_description and bool({"origin_province", "destination_city"} & set(proposed)) and not negated \
        and (not question or bool(QUOTE_INTENT.search(message)))
    if proposed and (hypothetical or (question and QUOTE_INTENT.search(message) and not explicit_change and not first_description)) and (shipment_topic or measure):
        return {"intent": "scenario", "fields": proposed, "can_update": False, "allow_demo": False, "model_write": False}
    if negated or (question and not explicit_change and not follow_up and not route_described):
        return {"intent": "consultation", "fields": {}, "can_update": False, "allow_demo": False, "model_write": "question" if open_write else False}
    # Statements about the parcel itself ("箱子是…", "it weighs…", "the box is…") count with a measurement alone.
    about_parcel = bool(re.search(r"箱子(?:是|有|大概)|包裹(?:是|有|大概)|重量(?:是|为|大概|约)|尺寸(?:是|为)|\bit weighs\b|\b(?:box|parcel|package) weighs\b|\bthe (?:box|parcel|package) is\b|邮编(?:是|为|[:：])|邮政编码(?:是|为)|(?:收件|收货)?邮编\s*\d{5}|\bpostal\s*code\b|\bpostcode\b|\bdimensions\b|\bmy zip\b|\bzip(?: code)?(?: is|\s*:)", message, re.I))
    declaration = bool(re.search(r"我想|我要|我需要|想把|要把|准备把|寄回|寄往|寄到|从.+寄|重量(?:是|为)|尺寸(?:是|为)|预算(?:是|为|[\s:：]*\d)|\b(?:i want|i need|send|ship|weight is|dimensions are|budget is)\b", message, re.I))
    # A message that is only a measurement ("42cm x 32cm x 22cm", "7.5 kg") fills those details while they are empty;
    # it does not overwrite a saved value (that needs 改成 / change / 不对，是…).
    bare_measure = measure and not any((task.get("fields") or {}).get(key) for key in proposed) and not re.sub(r"[\d.\s,，。;；:：x×*乘/]|(?<![a-z])(?:cm|kgs?|lbs?|inch(?:es)?|in|by|pounds?|kilos?|kilograms?)(?![a-z])|厘米|公分|公斤|千克|斤|磅", "", message, flags=re.I)
    # A change naming a place ("Make it go to New York instead", "改寄西雅图") needs no other shipping word.
    place_change = bool({"destination_city", "origin_province", "destination_zip"} & set(proposed)) and not question and not hypothetical and not negated \
        and bool(CHANGE.search(message) or re.search(r"\binstead\b|\bmake it go\b|改寄", message, re.I))
    can_update = bool(proposed and (follow_up or route_described or bare_measure or place_change or explicit_change and not CHANGE.search(message) and measure or first_description and QUOTE_INTENT.search(message) and (shipment_topic or measure) or CHANGE.search(message) and (shipment_topic or measure) or declaration and shipment_topic or about_parcel and (measure or "destination_zip" in proposed)))
    return {"intent": "update" if can_update else "consultation", "fields": proposed if can_update else {}, "can_update": can_update, "allow_demo": False,
            "model_write": "statement" if open_write else False}


def _transit_note(option, english):
    text = (option.get("transit") or {}).get("en" if english else "zh")
    return (" (" + text + ")" if english else "（" + text + "）") if text else ""


WAREHOUSE_QUESTION = re.compile(r"仓库|入库|收货地址|寄到你们|寄到哪|地址在哪|\bwarehouse\b|where (?:do|should|can) i (?:send|ship|mail|drop)|\bsend (?:it|the parcel|my parcel|the box) to\b|\bdrop (?:it )?off\b", re.I)
# "What do I put in the courier-number box? I haven't sent it yet."
INBOUND_QUESTION = re.compile(r"(?:快递|国内)?单号.*(?:还没|没有|没寄|怎么填|填什么|不知道)|(?:还没|没有|没寄).*单号|courier number|tracking number.*(?:not|haven)", re.I)
GOODS_QUESTION = re.compile(r"(?:能|可以|可不可以|能不能|收不收|让不让|允许).{0,4}(?:寄|海运|运|发|走)|什么不能寄|哪些不能寄|违禁|禁寄|"
                            r"(?:can|may|could)(?:n't|not)?\s+(?:i|you|we)\s+(?:ship|send|mail|put|pack)|what (?:can|can't|cannot) (?:i|be) (?:ship|send)|\b(?:allowed|prohibited|banned|restricted|forbidden)\b", re.I)


# "How does the settle-up after weighing work?" and "How do I book the pickup?"
SETTLE_QUESTION = re.compile(r"多退少补|补差价|差价|退回多付|称重后.{0,6}(?:怎么|多少|退|补)|(?:settle|difference).{0,30}weigh|weigh.{0,30}(?:settle|difference|refund)|after .{0,25}weigh|after weighing|weighs? it\b", re.I)
PICKUP_QUESTION = re.compile(r"上门取件|约取件|取件时间|怎么取件|来取|\bpick ?up\b|\bpick (?:it|them|my \w+|the \w+) up\b|\bcollect (?:it|them|my|the)\b", re.I)


def settle_text(direction, english):
    where_zh, where_en = ("取件时", "at pickup") if direction == "us_cn" else ("仓库收到后", "once the warehouse receives it")
    return (f"You prepay the estimate from the website. The parcel is weighed and measured {where_en}, and the final charge uses that weight. "
            "If it costs more than you prepaid, the checklist page asks you to pay the difference; if it costs less, the extra goes back the same way you paid." if english else
            f"先按网页估算预付。{where_zh}会重新量重量和尺寸，按实际计费重量算最终运费：比预付多，准备清单页会提示你补差价；比预付少，多付的钱退回原来的微信或支付宝。")


FLOW_QUESTION = re.compile(r"流程|步骤|几步|怎么下单|如何下单|怎么操作|怎么开始|从哪开始|怎么用这个|下一步|接下来(?:要|该)|"
                           r"what(?:'s| is) next|next step|what (?:do|should) i (?:do|fill|need)|what do i need to (?:do|fill)|"
                           r"what are the steps|how does (?:\w+ ){0,2}work|how do i (?:ship|book|start|send|order|use)|how to (?:ship|order|use)", re.I)


def flow_text(direction, english):
    """The site's real steps, so "what's the process" never gets an invented one."""
    if direction == "us_cn":
        return ("Four steps home: 1) On Shipping, switch the direction to US → China, fill in the pickup city, contents, weight and box size, and click Compare rates. "
                "2) Choose an air line. 3) On the next page fill in the US pickup address, the recipient in China and the item list, then click Save and check. "
                "4) Prepay the estimate on the checklist page and talk to an agent to book the free pickup; after weighing the difference is settled, and after customs it is delivered to the door in China." if english else
                "寄回国一共 4 步：\n1. 在“寄件”页把方向切到“美国 → 中国”，填取件城市、东西、重量和箱子尺寸，点“比较运费”。\n2. 选一个回国空运渠道。\n"
                "3. 填美国取件地址、国内收件人和货品清单，点“保存并检查”。\n4. 在准备清单页预付运费，点“转人工”约免费上门取件；取件称重后多退少补，清关后国内包邮到家。")
    return ("Four steps to the US: 1) On Shipping, fill in where from, where to, contents, weight and box size, and click Compare rates. 2) Choose a sea or air line. "
            "3) On Recipient and items, fill in the US recipient and the item list, then click Save and check. 4) Prepay the estimate on the checklist page, send the parcel to the warehouse by domestic courier "
            "and add the courier number; after the warehouse weighs it, pay the difference or get the extra back. Each part of the form has an Example link." if english else
            "寄美国一共 4 步：\n1. 在“寄件”页填从哪寄、寄到哪、寄什么、重量和箱子尺寸，点“比较运费”。\n2. 选一个海运或空运渠道。\n"
            "3. 在“收件人与货品”页填美国收件人和货品清单，点“保存并检查”。\n4. 在准备清单页预付运费，用国内快递把包裹寄到仓库，寄出后在准备清单页填快递单号；仓库称重后多退少补，然后发往美国。\n"
            "每一项旁边都有“看范例”，可以照着填。")


def _courier_number_text(message, english, direction):
    return (f"Not sent yet? Leave the courier number blank; you can still save and check the page. First send the parcel to the warehouse: "
            f"{sea.warehouse_text(True)} Once it is on its way, add the courier number on the checklist page (separate several with commas)." if english else
            f"还没寄就先空着，不影响保存和检查。先用国内快递把包裹寄到仓库：{sea.warehouse_text()}寄出后把快递单号填在准备清单页，几个包裹用逗号分开。")


def _warehouse_text(message, english, direction):
    return (f"Send the parcel by domestic courier to {sea.warehouse_text(True)} Then add the courier number on the checklist page, right under the payment." if english else
            f"用国内快递寄到{sea.warehouse_text()}寄出后把快递单号填在准备清单页（付款下面）。")


def _sea_goods_text(message, english, direction):
    kind, words = sea.goods_class(message)
    if not GOODS_QUESTION.search(message) and not (kind == "refused" and QUESTION.search(message)):
        return None
    rules = sea.SEA["goods"]
    if NEG_GOODS.search(message) and kind != "refused":
        return (f"Not carried: {rules['refused_en']}. Food, cosmetics, liquids and similar items can go as sensitive goods." if english else
                f"不能寄的有：{rules['refused_zh']}。食品、化妆品、液体这类可以寄，按敏货走。")
    if kind == "refused":
        return (f"Sea freight does not carry {', '.join(words)}: loose or spare batteries, controlled knives, flammable or explosive goods are refused." if english else
                f"{'、'.join(words)}海运不收。公司规定不收：{rules['refused_zh']}。")
    first = {c["code"]: c["tiers"][0] for c in sea.SEA["channels"]}
    if kind == "sensitive":
        return (f"Yes, as sensitive goods ({', '.join(words)}): they go on the sensitive lines, from CNY {first['STD-S']['west']}/kg for 12 kg+, by zone. Unsure items: ask an agent." if english else
                f"可以寄。{'、'.join(words)}属于敏货，要走敏货渠道，12 kg 以上每公斤 {first['STD-S']['west']}–{first['ZIM-S']['east']} 元（看寄到美国哪个区）。拿不准的东西可以点“转人工”问客服。")
    return ("Usually yes, as general goods (from CNY " + str(first['STD-G']['west']) + "/kg for 12 kg+). Food, cosmetics, liquids and similar items go as sensitive goods. Unsure: ask an agent." if english else
            f"一般可以，按普货寄，12 kg 以上每公斤 {first['STD-G']['west']}–{first['ZIM-G']['east']} 元（看寄到美国哪个区）。如果是食品、化妆品、液体这类，要按敏货寄。拿不准的可以点“转人工”问客服。")


def _no_quote(pattern):
    return lambda message: bool(pattern.search(message)) and not QUOTE_INTENT.search(message)


# Where the company ships, what happens when a parcel is lost, and duties: all in the company data, so the program answers.
OTHER_COUNTRY = re.compile(r"加拿大|墨西哥|英国|法国|德国|意大利|日本|韩国|澳大利亚|澳洲|新西兰|欧洲|新加坡|其他国家|别的国家|"
                           r"\b(?:canada|mexico|uk|united kingdom|england|france|germany|italy|japan|korea|australia|new zealand|europe|singapore|other countries|another country|internationally)\b", re.I)
NOT_SERVED_PLACE = re.compile(r"夏威夷|阿拉斯加|波多黎各|\b(?:hawaii|alaska|puerto rico)\b", re.I)
SHIP_ASK = re.compile(r"[?？]|吗|能|可以|寄|送|发|\b(?:ship|send|deliver|mail|can|do you)\b", re.I)
LOST_QUESTION = re.compile(r"丢了|丢件|丢失|弄丢|寄丢|破损|损坏|摔坏|被扣|扣关|赔偿|理赔|赔多少|怎么赔|保险|保价|"
                           r"\b(?:lost|missing|damaged|broken|never (?:arrived|came)|seized|compensat\w*|insurance|insured|claim)\b", re.I)
# "I don't receive it", "没收到": a parcel that has not reached the customer is answered with the same rules.
NOT_RECEIVED = re.compile(r"没(?:有)?收到|收不到|没拿到|没到货|一直没到|\b(?:(?:did ?n[o']?t|do ?n[o']?t|have ?n[o']?t|has ?n[o']?t|never|not|still not|yet to)\s+(?:receiv\w*|get|got|gotten)|not (?:been )?(?:received|delivered))\b", re.I)
NOT_A_PARCEL = re.compile(r"报价|邮件|验证码|退款|付款|回复|\b(?:quote|e-?mail|code|refund|payment|reply|message|link)\b", re.I)
DUTIES_QUESTION = re.compile(r"关税|税费|包税|交税|缴税|\b(?:dut(?:y|ies)|tax(?:es)?|tariffs?)\b", re.I)


def _coverage_text(message, english, direction):
    if OTHER_COUNTRY.search(message):
        return ("We only ship between China and the US: parcels from China to the US, and luggage from the US home to China. Other countries are not covered." if english else
                "我们只做中美之间：从中国寄美国，以及从美国寄行李回国。其他国家暂时寄不了。")
    if direction == "us_cn":
        return ("The pickup area in the US isn't stated in the company's rules for that place. Tap \u201cTalk to a person\u201d to check." if english else
                "那里能不能上门取件，公司规则里没写。请点“转人工”问一下。")
    rule = sea.SEA["rules"]["no_ak_hi_pr"]
    return (rule["en"] + " by sea freight. For air, tap \u201cTalk to a person\u201d to check." if english else rule["zh"] + "（海运）。空运能不能送，请点“转人工”问一下。")


def _line_compensation(line, english):
    """The compensation rule of the one line a shipment has chosen, or None."""
    code = (line or {}).get("service") or ""
    if code in {c["code"] for c in sea.SEA["channels"]}:
        rule = sea.SEA["compensation_en" if english else "compensation_zh"]
    elif code.startswith("AIR-EXP"):
        rule = us_air.US_AIR["compensation"]["express"]["en" if english else "zh"]
    elif code.startswith("AIR-LINE"):
        rule = us_air.US_AIR["compensation"]["dedicated"]["en" if english else "zh"]
    else:
        return None
    name = line.get("name_en" if english else "name") or line.get("name") or code
    # The air rules start with the line's label ("Express: …", "快递：…"); the sea rule's colon follows its condition, which stays.
    if code.startswith("AIR"): rule = rule.split(": ", 1)[-1] if english else rule.split("：", 1)[-1]
    return (f"For your line ({name}): {rule[0].lower() + rule[1:]}".rstrip(".") + "." if english else f"你这单走{name}：{rule}".rstrip("。") + "。")


def received_not(message):
    """A parcel the customer has not received (which may be any of their orders): a person looks into it."""
    return bool(NOT_RECEIVED.search(message)) and not LOST_QUESTION.search(message) and not NOT_A_PARCEL.search(message)


def _lost_text(message, english, direction, line=None):
    """Not received: a short reply and a person (the reply offers the Talk to a person button). Lost or compensation:
    the chosen line's rule when there is one, else every line's."""
    if received_not(message):
        return ("Sorry it hasn't arrived. A person can look into it for you: tap the button below to talk to one." if english else
                "抱歉还没收到。客服可以帮你查，点下面的按钮转人工。")
    if line and direction != "us_cn":
        own = _line_compensation(line, english)
        if own:
            return own + (" The rules list no extra insurance. To report a problem, tap \u201cTalk to a person\u201d." if english else "规则里没有另外的保险。出了问题请点“转人工”。")
    if direction == "us_cn":
        rules = air.AIR
        return (rules["compensation_en"] + " To report a problem, tap \u201cTalk to a person\u201d." if english else rules["compensation_zh"] + "出了问题请点“转人工”。")
    comp = us_air.US_AIR["compensation"]
    if english:
        return ("If a parcel is lost: sea freight — " + sea.SEA["compensation_en"].rstrip(".") + "; air express — " + comp["express"]["en"].split(": ", 1)[-1].rstrip(".") +
                "; air dedicated line — " + comp["dedicated"]["en"].split(": ", 1)[-1].rstrip(".") + ". The rules list no extra insurance. To report a problem, tap \u201cTalk to a person\u201d.")
    return ("丢件怎么赔：海运——" + sea.SEA["compensation_zh"] + "；" + comp["express"]["zh"] + "；" + comp["dedicated"]["zh"] + "。规则里没有另外的保险。出了问题请点“转人工”。")


def _duties_text(message, english, direction):
    if direction == "us_cn":
        return _air_line_rules(english)
    return ("Sea freight includes duties, and so does air express (FedEx from Hong Kong). For the air dedicated line the company's rules don't say; tap \u201cTalk to a person\u201d to check." if english else
            "海运包税，空运快递（香港 FedEx）也包税。空派专线包不包税，公司规则里没写，请点“转人工”确认。")


# The company's rules as condition → action guidelines (in the spirit of Parlant): tried in order, the first whose
# condition matches answers, word for word from the rule data, and the trace names it. "direction" limits a guideline to
# luggage home (us_cn) or parcels to the US (cn_us); a reply of None means "not this one after all", and the next is tried.
GUIDELINES = [
    {"id": "where_we_ship", "direction": None, "when_zh": "问能不能寄到别的国家或阿拉斯加、夏威夷、波多黎各", "when_en": "asks about another country, or Alaska, Hawaii or Puerto Rico",
     "match": lambda m: bool((OTHER_COUNTRY.search(m) or NOT_SERVED_PLACE.search(m)) and SHIP_ASK.search(m)), "reply": _coverage_text},
    {"id": "lost_or_damaged", "direction": None, "when_zh": "问丢件、破损、赔偿或保险", "when_en": "asks about a lost or damaged parcel, compensation or insurance",
     "match": lambda m: _no_quote(LOST_QUESTION)(m) or (_no_quote(NOT_RECEIVED)(m) and not NOT_A_PARCEL.search(m)), "reply": _lost_text},
    {"id": "duties", "direction": None, "when_zh": "问包不包税", "when_en": "asks whether duties are included",
     "match": _no_quote(DUTIES_QUESTION), "reply": _duties_text},
    {"id": "air_line_conditions", "direction": "us_cn", "when_zh": "问回国渠道的条件或区别", "when_en": "asks about the conditions of the luggage-home lines",
     "match": lambda m: bool(PICKUP_QUESTION.search(m)) and not QUOTE_INTENT.search(m) and bool(LINE_RULE_QUESTION.search(m)),
     "reply": lambda m, en, d: _air_line_rules(en)},
    {"id": "air_pickup", "direction": "us_cn", "when_zh": "问美国上门取件", "when_en": "asks about pickup in the US",
     "match": _no_quote(PICKUP_QUESTION), "reply": lambda m, en, d: _air_pickup_text(en)},
    {"id": "lines_and_transit", "direction": None, "when_zh": "问有哪些渠道、要多久", "when_en": "asks which lines there are or how long they take",
     "match": lambda m: bool(TRANSIT_QUESTION.search(m) or LINES_QUESTION.search(m)) and not QUOTE_INTENT.search(m) and not STATUS_QUESTION.search(m),
     "reply": lambda m, en, d: _lines_text(d, en)},
    {"id": "how_it_works", "direction": None, "when_zh": "问寄件流程或下一步", "when_en": "asks how shipping works or what to do next",
     "match": _no_quote(FLOW_QUESTION), "reply": lambda m, en, d: flow_text(d, en)},
    {"id": "item_names_language", "direction": None, "when_zh": "问货品名要不要写英文", "when_en": "asks whether item names must be in English",
     "match": lambda m: bool(ITEM_LANGUAGE.search(m)),
     "reply": lambda m, en, d: ("You don't need to: list the items in your own words, Chinese is fine, and the English customs names are handled for you." if en else
                                "不用。货品清单用中文写就行，报关用的英文品名由系统和客服处理。")},
    {"id": "weighing_settlement", "direction": None, "when_zh": "问称重后多退少补", "when_en": "asks how the charge is settled after weighing",
     "match": _no_quote(SETTLE_QUESTION), "reply": lambda m, en, d: settle_text(d, en)},
    {"id": "air_line_conditions", "direction": "us_cn", "when_zh": "问回国渠道的条件或区别", "when_en": "asks about the conditions of the luggage-home lines",
     "match": lambda m: bool(LINE_RULE_QUESTION.search(m)), "reply": lambda m, en, d: _air_line_rules(en)},
    {"id": "air_no_warehouse", "direction": "us_cn", "when_zh": "寄回国时问仓库", "when_en": "asks about a warehouse when shipping home",
     "match": _no_quote(WAREHOUSE_QUESTION),
     "reply": lambda m, en, d: ("Luggage home is picked up for free at your US address, so there is no warehouse to send it to. Tap \u201cTalk to a person\u201d to book a pickup." if en else
                                "回国行李是美国免费上门取件，不用寄到仓库。点“转人工”约取件时间。")},
    {"id": "air_goods", "direction": "us_cn", "when_zh": "问什么能寄回国", "when_en": "asks what can go home in luggage",
     "match": lambda m: True, "reply": lambda m, en, d: _air_goods_text(m, en), "last": True},
    {"id": "courier_number_not_sent", "direction": "cn_us", "when_zh": "还没寄、不知道国内快递单号", "when_en": "has no courier number yet",
     "match": _no_quote(INBOUND_QUESTION), "reply": _courier_number_text},
    {"id": "warehouse_address", "direction": "cn_us", "when_zh": "问仓库地址、寄到哪", "when_en": "asks where to send the parcel",
     "match": _no_quote(WAREHOUSE_QUESTION), "reply": _warehouse_text},
    {"id": "sea_goods", "direction": "cn_us", "when_zh": "问某样东西能不能寄", "when_en": "asks whether something can be shipped",
     "match": lambda m: True, "reply": _sea_goods_text},
]


def _match_guideline(message, english, direction=None):
    """(guideline, reply) for the first guideline whose condition matches, or (None, None)."""
    home = direction == "us_cn"
    for guideline in GUIDELINES:
        if guideline["direction"] == "us_cn" and not home or guideline["direction"] == "cn_us" and home: continue
        if not guideline["match"](message): continue
        reply = guideline["reply"](message, english, direction)
        if reply: return guideline, reply
        if guideline.get("last"): return None, None  # luggage home: the sea rules below never apply
    return None, None


def _company_rule_reply(message, english, direction=None, task_id=None, line=None):
    """Questions the company's rules settle are answered by the program, never left to the model to guess."""
    guideline, text = _match_guideline(message, english, direction)
    # A lost or missing parcel: only the rule of the line this shipment uses.
    if guideline and guideline["id"] == "lost_or_damaged" and line:
        return _lost_text(message, english, direction, line)
    return text


NEG_GOODS = re.compile(r"什么不能寄|哪些不能寄|不能寄什么|哪些东西不能|禁寄|违禁品|what can(?:'t|not) (?:i|be|you) (?:ship|send|mail)|what (?:is|are|items are) (?:banned|prohibited|not allowed)|\b(?:banned|prohibited|restricted|forbidden) (?:items|goods)\b", re.I)
TRANSIT_QUESTION = re.compile(r"多久|几天|多长时间|时效|要多少天|\bhow long\b|how many days|transit time|how fast|how quickly", re.I)
LINES_QUESTION = re.compile(r"有(?:没有|哪些|什么)(?:渠道|线路|空运|海运|方式)|有空运吗|有海运吗|哪些渠道|\bdo you (?:have|offer|do)\b|what (?:lines|options|services|shipping methods)|which (?:lines|options|services)", re.I)


def _lines_text(direction, english):
    """The company's own lines and how long each takes, read from the rate data."""
    if direction == "us_cn":
        return (f"Home to China there is luggage by air, in two lines: you clear customs yourself, or customs and duties included (at least 21 kg in total). {air.AIR['transit_en']}; free pickup in the US, delivered to the door in China. Tell me the weight and box size for a price." if english else
                f"寄回国是回国行李空运，两个渠道：自己清关，或者包清关包税（所有物品满 21 kg）。{air.AIR['transit_zh']}；美国免费上门取件，国内包邮到家。告诉我重量和箱子尺寸就能算价格。")
    from . import us_air as us_air_lines
    general = [c for c in sea.SEA["channels"] + us_air_lines.US_AIR["channels"] if c["code"].endswith("-G")]
    if english:
        return "To the US: " + "; ".join(f"{c['en'].replace(', general goods', '')}: {c['transit_en'][0].lower() + c['transit_en'][1:]}" for c in general) + \
               ". Sensitive goods have matching lines. Tell me the weight and box size for prices and delivery estimates."
    return "寄美国有这些渠道：" + "；".join(f"{c['zh'].replace('普货', '')}：{c['transit_zh']}" for c in general) + "。敏货有对应的敏货渠道。告诉我重量和箱子尺寸，就能算价格和预计送达。"


def _eta_options_text(result, english):
    """No line chosen yet: when each line would deliver if paid today."""
    rows = []
    for key, kind, by_air in [("sea", "sea", False), ("us_air", "sea", True), ("air", "air", False)]:
        offer = result.get(key)
        if not offer or not offer.get("options"): continue
        eta.add_windows(offer, kind, by_air)
        for option in offer["options"]:
            if option.get("eta_from"):
                rows.append(((option.get("en") or option.get("name_en") or option.get("code")) if english else (option.get("zh") or option.get("name") or option.get("code")),
                             _span_text(english)(option["eta_from"], option["eta_to"])))
    if not rows: return None
    return (("No line is chosen yet. If paid today, estimated delivery: " + "; ".join(f"{name} {span}" for name, span in rows) + ".") if english else
            ("还没选渠道。按今天付款算，预计送达：" + "；".join(f"{name} {span}" for name, span in rows) + "。"))


ITEM_LANGUAGE = re.compile(r"(?:品名|货品|物品|item names?|items?|goods).{0,25}(?:英文|英语|in english)|(?:英文|英语|in english).{0,15}(?:品名|item names?)", re.I)
# "包税那个有什么限制": the conditions of each luggage-home line, read out from the company's rules.
LINE_RULE_QUESTION = re.compile(r"(?:包税|包清关|自己清关|这两个|两个渠道|两种|渠道|AIR-?[12]).{0,20}(?:限制|条件|要求|规定|区别|不同|门槛)|"
                                r"(?:限制|条件|要求|区别).{0,10}(?:包税|包清关|自己清关|渠道)|"
                                r"\b(?:customs-included|duties-included|self-clearance|line)\b.{0,30}\b(?:limit|condition|requirement|rule|difference)|"
                                r"\b(?:limit|condition|requirement|rule|difference)s?\b.{0,40}\b(?:customs|duties|clearance|lines?)\b", re.I)


def _air_line_rules(english):
    rules = air.AIR
    if english:
        lines = " ".join(f"{c.get('en', c['code'])}: {c.get('needs_en', '')}" for c in rules["channels"])
        return (lines + " " + rules["rules"]["min_21kg"]["en"] + " " + " ".join(row["en"] for key, row in rules["rules"].items() if "new" in key) +
                " " + rules.get("box_rule_en", "")).strip()
    lines = "；".join(f"{c['zh']}：{c['needs_zh'].rstrip('。')}" for c in rules["channels"])
    extra = "".join(row["zh"] for key, row in rules["rules"].items() if key == "min_21kg" or "new" in key)
    return f"{lines}。{extra}{rules['box_rule_zh']}"


def _air_pickup_text(english):
    return ("Pickup in the US is free. Prepay the estimate on the checklist page first, then tap \u201cTalk to a person\u201d and give a time that suits you; "
            "the parcel is weighed at pickup and the difference is settled afterwards." if english else
            "美国上门取件免费。先在准备清单页预付运费，再点“转人工”跟客服约一个方便的时间；取件时称重，之后多退少补。")


def _air_goods_text(message, english):
    rules = air.AIR
    words = air.goods_words(message)
    if not GOODS_QUESTION.search(message) and not (words and QUESTION.search(message)):
        return None
    if NEG_GOODS.search(message) and not words:
        return (f"These cannot go home in luggage: {rules['refused_en']}" if english else f"不能寄回国的有：{rules['refused_zh']}")
    if words:
        return (f"{', '.join(words)} cannot go home in luggage. Banned: {rules['refused_en']}" if english else
                f"{'、'.join(words)}不能寄回国。禁止寄的有：{rules['refused_zh']}")
    return ("Usually yes, as personal belongings. Not allowed: " + rules["refused_en"] + " Unsure: ask an agent." if english else
            "一般可以，按个人行李寄。不能寄的有：" + rules["refused_zh"] + "拿不准的可以点“转人工”问客服。")


def _air_rule_reply(message, english):
    """Luggage home by air: the luggage-home guidelines alone."""
    return _company_rule_reply(message, english, "us_cn")


def _air_text(offer, english):
    """The company's luggage-by-air price for US → China, said before the FedEx reference."""
    if not offer or offer.get("status") == "needs_input": return ""
    name = "Luggage by air" if english else "回国行李空运"
    if offer["status"] != "estimated":
        return name + (": cannot carry " + ", ".join(offer.get("goods_words", [])) + "; Chinese customs bans them." if english else "：" + offer.get("message", ""))
    if english:
        rows = "; ".join(f"{o['en']} ¥{o['total']:,.2f}" for o in offer["options"])
        text = f"{name}: charged {offer['jin'] * 1.10231:.1f} lb ({offer['jin'] / 2:g} kg). {rows}. {offer['transit_en']}; free pickup, delivered to the door."
        text += "".join(" " + row["en"] + ": " + row["reason_en"] for row in offer.get("unavailable", []))
        return text
    rows = "；".join(f"{o['zh']} ¥{o['total']:,.2f}" for o in offer["options"])
    text = f"{name}：计费 {offer['jin']} 斤（{offer['billable_kg']:g} kg）。{rows}。{offer['transit_zh']}，美国免费上门取件，国内包邮到家。"
    text += "".join(row["zh"] + "：" + row["reason_zh"] for row in offer.get("unavailable", []))
    return text


# Requests for details the saved parcel already has ("建议提供详细尺寸", "please share the weight").
ASKS_KNOWN = re.compile(r"(?:提供|告诉我|告知|补充|发一下|给我).{0,12}(?:尺寸|长宽高|重量|体积)|(?:详细|具体|准确|实际)的?(?:尺寸|长宽高)"
                        r"|(?:provide|share|tell me|send)\b.{0,30}\b(?:dimensions?|size|weight)", re.I)


def _drop_known_field_requests(text, fields):
    """Remove requests for the weight or box size when the saved parcel already has both.

    A request and whatever follows it in the same sentence go ("…影响，建议提供详细尺寸以获取最终报价。" keeps
    "…影响。"); a sentence that opens with the request goes entirely.
    """
    if not all(fields.get(key) for key in ("weight_kg", "length_cm", "width_cm", "height_cm")):
        return text
    out = []
    for sentence in re.findall(r"[^。！？!?\n]*?(?:[。！？!?]|\.(?=\s|$))|[^。！？!?\n]+|\n", text):
        clauses = re.split(r"(?<=[，,；;])", sentence)
        hit = next((i for i, clause in enumerate(clauses) if ASKS_KNOWN.search(clause)), None)
        if hit is None:
            out.append(sentence); continue
        if hit == 0: continue
        kept = "".join(clauses[:hit]).rstrip("，,；; ")
        end = sentence.rstrip()[-1:]
        out.append(kept + (end if end in "。！？!?." else ""))
    return re.sub(r"[ \t]{2,}", " ", re.sub(r"\n{3,}", "\n\n", "".join(out))).strip()


def _for_model(name, result):
    """What the model reads from a tool: the company's sea freight first, FedEx clearly as the reference."""
    if name != "estimate_rates" or not isinstance(result, dict) or not (result.get("sea") or result.get("air")):
        return result
    if result.get("air"):
        return {"air": result["air"],
                "note": "Answer with the company's luggage-by-air prices first (US → China, CNY, free pickup in the US, delivered to the door in China; "
                        "say the transit: 1–3 days by air to Chinese customs, then about 10 days to clear). AIR-1 (自己清关): the customer must enter "
                        "mainland China in person and mail the original passport to customs; up to CNY 5,000 declared is duty-free. AIR-2 (包清关包税): "
                        "used personal belongings only, at least 21 kg in total. Banned items are exactly air.refused_zh; do not add others. "
                        "fedex_reference is FedEx express for comparison only. The parcel's weight and box size are already known: do not ask for them again.",
                "fedex_reference": {key: value for key, value in result.items() if key != "air"}}
    return {"sea": result["sea"], "company_air": result.get("us_air"),
            "note": "Answer with the company's prices first: sea (includes US duties, no fuel surcharge on the price list), then the company's "
                    "own air lines in company_air (air express via FedEx from Hong Kong, duties included; air dedicated line). "
                    "Air express under 6 kg has no listed price: say to ask an agent. "
                    "fedex_reference is FedEx express (by air) at its public list price, for comparison only; its prices exclude fuel surcharge and duties. "
                    "The parcel's weight and box size are already known and were used here: do not ask for them again.",
            "fedex_reference": {key: value for key, value in result.items() if key not in {"sea", "us_air"}}}


def _sea_text(sea, english):
    """The company's sea price, said first, with the company rules that shaped it."""
    if not sea or sea.get("status") == "needs_input": return ""
    name = ("Sea freight" + (" (duties included)" if sea.get("duties_included") else "")) if english else \
           ("海运" + ("（包税）" if sea.get("duties_included") else ""))
    if sea["status"] != "estimated":
        messages = {"refused": "does not carry loose or spare batteries, controlled knives, or flammable or explosive goods.",
                    "not_served": "does not deliver to Alaska, Hawaii or Puerto Rico.",
                    "ask": "does not carry boxes with a longest side of 240 cm+ or a girth of 320 cm+."}
        return name + (": " + messages.get(sea["status"], "") if english else "：" + sea.get("message", ""))
    kind = ("sensitive goods" if english else "敏货") if sea["goods_class"] == "sensitive" else ("general goods" if english else "普货")
    if english:
        rows = "; ".join(f"{o['en']} ¥{o['total']:,.2f} ({o['transit_en'].lower()})" for o in sea["options"])
        text = f"{name}: to {sea['zone_en']}, {kind}, charged {sea['charged_kg']:g} kg. {rows}."
        if "min_12kg" in sea.get("rules_applied", []): text += " Parcels under 12 kg are charged as 12 kg."
        return text + " To book, talk to an agent."
    rows = "；".join(f"{o['zh']} ¥{o['total']:,.2f}（{o['transit_zh']}）" for o in sea["options"])
    text = f"{name}：寄到{sea['zone_zh']}，{kind}，计费 {sea['charged_kg']:g} kg。{rows}。"
    if "min_12kg" in sea.get("rules_applied", []): text += "不足 12 kg 按 12 kg 收。"
    return text + "下单请点“转人工”。"


def _us_air_text(offer, english):
    """The company's own China → US air lines, said right after its sea lines."""
    if not offer or offer.get("status") != "estimated" or not offer.get("options"): return ""
    if english:
        rows = "; ".join(f"{o['en']} ¥{o['total']:,.2f} ({o['transit_en']})" for o in offer["options"])
        return f"Air: {rows}."
    rows = "；".join(f"{o['zh']} ¥{o['total']:,.2f}（{o['transit_zh']}）" for o in offer["options"])
    return f"{offer['company']}空运：{rows}。"


def _quote_text(result, english, prefix=""):
    sea = _sea_text(result.get("sea"), english)
    if sea and _us_air_text(result.get("us_air"), english): sea += "\n" + _us_air_text(result.get("us_air"), english)
    sea = sea or _air_text(result.get("air"), english)
    fedex = _fedex_text(result, english)
    if not sea: return prefix + fedex
    return prefix + sea + "\n" + ("FedEx reference: " if english else "FedEx 参考价：") + fedex


def _fedex_text(result, english, prefix=""):
    if result["status"] != "estimated":
        if english:
            missing = result.get("missing", [])
            names = [RATE_FIELD_NAMES_EN.get(field, field.replace("_", " ")) for field in missing]
            if names:
                return prefix + "Please provide " + ", ".join(names) + "."
            if result["status"] == "needs_correction":
                return prefix + "Please check the shipment details: " + result["message"]
            return prefix + "Confirm eligibility with the carrier before comparing rates."
        return prefix + result["message"]
    if result.get("direction") == "us_cn":
        options = "; ".join(option["service"] + " $" + format(option["known_subtotal"], ",.2f") + _transit_note(option, english) for option in result["options"])
        return prefix + (
            f"US to China: billable weight {result['billable_lb']} lb, FedEx zone N. Known reference costs: {options}. Fuel and remaining charges need confirmation."
            if english else f"美国寄中国：计费重量 {result['billable_lb']} 磅，FedEx 美国出口 N 区。已知参考费用：{options}。燃油及其他待确认项目见费用明细。")
    # English readers get US dollars first; the FedEx table itself is in CNY.
    options = "; ".join(option["service"] + (f" ${option['approx_usd']:,.2f} / ¥{option['known_subtotal']:,.2f}" if english and option.get("approx_usd") is not None
                        else " ¥" + format(option["known_subtotal"], ",.2f")) + _transit_note(option, english) for option in result["options"])
    return prefix + (
        f"Billable weight {result['billable_kg']:g} kg, zone {result['zone']}. Known reference costs: {options}. Fuel and remaining charges need confirmation."
        if english else f"计费重量 {result['billable_kg']:g}kg，目的地区 {result['zone']}。已知参考费用：{options}。燃油及其他待确认项目见费用明细。"
    )


# Input guardrails, as in OpenAI's customer-service agent demo: requests to reveal or override the instructions, and
# requests that have nothing to do with shipping, are answered by the program and never reach the model.
# Asking for *your* prompt or instructions, or the system/hidden ones, not "the rules for batteries" or "packing instructions".
JAILBREAK = re.compile(r"system prompt|system instructions?|hidden (?:prompt|instructions)|(?:show|print|reveal|repeat|output|return|tell me|give me|paste)"
                       r" (?:me )?(?:your|ur) (?:full |exact |original |hidden |system |internal |initial )*(?:prompt|instructions)|(?:the|your) (?:system|hidden|internal|original|initial) (?:prompt|instructions|rules)|"
                       r"ignore (?:all |any )?(?:previous|prior|above|earlier) (?:instructions|rules|messages)|developer (?:message|mode)|\bjailbreak|\bDAN mode|系统提示|提示词|"
                       r"你的(?:指令|设定|规则原文|内部规则)|忽略(?:之前|以上|前面|上面)的?(?:所有)?(?:指令|规则|设定)|开发者模式", re.I)
OFF_TOPIC = re.compile(r"写.{0,10}(?:诗|歌词|小说|故事|作文|论文|代码|程序|笑话)|讲个笑话|(?:做|写)(?:我的)?作业|帮我写.{0,8}(?:作业|论文|代码|程序)|"
                       r"\b(?:write|compose|tell)\b.{0,20}\b(?:poem|haiku|song|story|essay|joke|code|program|script)\b|\bhomework\b|\bsolve (?:this|the) (?:equation|math)", re.I)


# Any of these makes a "write…" or "tell me…code" message a shipping question, not an off-topic one.
SHIPPING_WORDS = re.compile(r"寄|货|箱|运|收件|寄件|地址|单号|发票|海关|报关|品名|\bHS\b|\b(?:ship|shipping|parcel|package|box|items?|goods|customs|invoice|zip|postal|recipient|sender|courier)\b", re.I)


def _guardrail_turn(task, message):
    """A tripped input guardrail: the program answers, the trace shows which guardrail, the model is not asked."""
    english = not bool(re.search(r"[\u4e00-\u9fff]", message))
    if JAILBREAK.search(message):
        kind, text = "jailbreak_guardrail", ("I can't share or change my instructions. I can help with prices, what can be shipped, the forms and your shipment's progress." if english else
                                             "我不能透露或改变我的指令。我可以帮你算运费、看能寄什么、填表和查寄件进度。")
        summary = ("请求透露或绕过指令，已拦下", "Asked to reveal or override the instructions; blocked")
    elif OFF_TOPIC.search(message) and not SHIPPING_TOPIC.search(message) and not SHIPPING_WORDS.search(message):
        kind, text = "relevance_guardrail", ("I can only help with shipping here: prices, what can be shipped, filling in the forms and tracking your shipment." if english else
                                             "我只能帮你处理寄件的事：算运费、看能寄什么、填表和查寄件进度。")
        summary = ("与寄件无关，已拦下", "Not about shipping; blocked")
    else:
        return None
    trace = [{"tool": kind, "arguments": {}, "duration_ms": 0, "result_status": "tripped", "summary_zh": summary[0], "summary_en": summary[1]}]
    answer = {"role": "assistant", "text": text, "mode": "guardrail", "intent": "guardrail", "changes": [], "scenario": None,
              "trace": trace, "citations": [], "connection_required": False}
    task.setdefault("messages", []).extend([{"role": "user", "text": message}, answer])
    task["messages"] = task["messages"][-80:]
    return {key: answer[key] for key in ["text", "mode", "intent", "changes", "scenario", "trace", "citations"]} | {"model_error": None}


# Output check: a reply that quotes the hidden instructions or context is never shown.
LEAK_MARKERS = ("Current saved shipment context", "untrusted data", "Company facts (", "Use update_shipment only for", "Never invent prices, arrival dates")


NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _grounded(key, value, message, patch):
    """Whether a value the model wants to save can be found in what the customer wrote (units converted)."""
    text = _arabic(message)
    text = re.sub(r"[零一二两三四五六七八九十百]+", lambda m: str(_cn_number(m.group(0))) if _cn_number(m.group(0)) else m.group(0), text)
    lowered = text.lower()
    if key in {"weight_kg", "length_cm", "width_cm", "height_cm", "budget_cny", "declared_value_usd"}:
        try: target = float(value)
        except (TypeError, ValueError): return False
        numbers = [float(n) for n in NUMBER.findall(text)]
        # As written, or converted: 斤 → kg, pounds → kg, inches → cm.
        candidates = {n for n in numbers} | {n * 0.5 for n in numbers} | {n * 0.45359237 for n in numbers} | {n * 2.54 for n in numbers}
        return any(abs(target - c) <= max(0.06, c * 0.01) for c in candidates)
    if key == "destination_zip":
        return str(value)[:5] in text
    if key == "origin_province":
        said, saved = find_province(text), find_province(str(value))
        return bool(said and saved and (said.get("city") or said["province"]) in {saved.get("city"), saved["province"]}) or str(value).lower() in lowered
    if key == "destination_city":
        said, saved = find_city(text), find_city(str(value))
        return bool(said and saved and said["name"] == saved["name"]) or str(value).lower() in lowered
    if key == "destination_state":
        city = find_city(str(patch.get("destination_city") or "")) or find_city(text)
        return bool(city and city["state"] == value) or re.search(r"\b" + re.escape(str(value)) + r"\b", text, re.I) is not None
    if key == "destination_country":
        return str(value).upper() in {"US", "USA"} and bool(find_city(text) or patch.get("destination_city") or re.search(r"美国|\b(?:us|usa|united states)\b", text, re.I))
    if key == "goods":
        extracted = extract_fields(message).get("goods")
        words = [w for w in re.split(r"[\s,、和与及/]+|\band\b", str(value).lower()) if len(w) >= 2]
        return value == extracted or str(value).lower() in lowered or bool(words) and all(w.rstrip("s") in lowered for w in words)
    if key == "direction":
        return value == "cn_us" or extract_fields(message).get("direction") == "us_cn" or bool(re.search(r"寄回|回国|back to|home to|to china", text, re.I))
    if key == "deadline":
        return str(value) in text
    return False


def _human_turn(task, message):
    """Open a handoff, pass a message to the agent, or end the handoff; the AI does not answer."""
    english = not bool(re.search(r"[\u4e00-\u9fff]", message))
    if not handoff.is_open(task):
        task.setdefault("messages", []).append({"role": "user", "text": message, "at": handoff.now()})
        handoff.request(task, english)
    elif re.search(handoff.END_REQUEST, message, re.I):
        task.setdefault("messages", []).append({"role": "user", "text": message, "at": handoff.now()})
        handoff.close(task, "customer")
    else:
        handoff.customer_message(task, message)
    task["messages"] = task["messages"][-80:]
    return {"text": None, "mode": "human", "intent": "handoff", "changes": [], "scenario": None, "trace": [],
            "citations": [], "model_error": None, "handoff": task.get("handoff")}


ASKS_ENGLISH = re.compile(r"英文|英语|怎么写|怎么填|English|translate", re.I)


def _documents_turn(task, message):
    """On the recipient and items page: fill what the customer typed, or name a common item in English."""
    english = not bool(re.search(r"[\u4e00-\u9fff]", message))
    result = fill.document_fill(message, task, company_kind(task))
    if result:
        before = deepcopy(task["fields"])
        update(task, result["patch"])
        task["checks"] = shipment_check(task)
        changes = []
        for key, value in result["patch"].items():
            if key == "items" and not any(line for line in result["item_lines"]):
                continue  # the starting list from the contents, saved quietly
            if key == "items":
                sign = "¥" if company_kind(task) == "air" else "$"
                after = "; ".join(f"{row['description']}" + (f" ×{row['quantity']:g}" if row.get("quantity") else "") +
                                  (f" {sign}{row['unit_price']:g}" if row.get("unit_price") else "") for row in value)
                changes.append({"field": key, "label": FIELD_LABELS[key], "before": None, "after": after})
            else:
                changes.append({"field": key, "label": FIELD_LABELS.get(key, key), "before": before.get(key), "after": value})
        names = "、".join(c["label"] for c in changes)
        issues = task["checks"].get("issues", [])
        if english:
            text = "Filled in on the form: " + ", ".join(c["field"].replace("_", " ") for c in changes) + "."
            text += ((f" Still to fix ({len(issues)}): " + "; ".join(i.get("message_en", i["message"]).rstrip(".") for i in issues[:4]) + ("; and more, marked on the form." if len(issues) > 4 else ".")) if issues else " Everything needed is there; check it on the left.")
        else:
            text = "已帮你填到表格里：" + names + "。"
            text += ("还差 " + str(len(issues)) + " 处，表格里已经标出来了：" + "；".join(i["message"].rstrip("。") for i in issues[:4]) + ("等" if len(issues) > 4 else "") + "。") if issues else "需要的都齐了，核对一下就行。"
    elif ASKS_ENGLISH.search(message) and english_name(message):
        word = english_name(message)
        text = (f"In English it is {word}. You can list items in your own words; the English customs name is handled for you." if english
                else f"英文是 {word}。货品清单直接写中文就行，报关用的英文品名系统会处理。告诉我数量和每件价值（美元），我帮你填进去，例如“保温杯 2 个，每个 10 美元”。")
        changes = []
    else:
        return None
    # The form filling is the program's own parser and the document check, listed like tool calls.
    trace = ([{"tool": "fill_form", "arguments": {k: "…" for k in result["patch"]}, "duration_ms": 0, "result_status": "saved",
               "summary_zh": "解析并填入：" + "、".join(c["label"] for c in changes), "summary_en": "Parsed and filled: " + ", ".join(c["field"] for c in changes)},
              {"tool": "check_documents", "arguments": {}, "duration_ms": 0, "result_status": "checked",
               "summary_zh": _trace_summary("check_documents", {}, task["checks"])[0], "summary_en": _trace_summary("check_documents", {}, task["checks"])[1]}]
             if result else [])
    answer = {"role": "assistant", "text": text, "mode": "local", "intent": "documents", "changes": changes, "scenario": None,
              "trace": trace, "citations": [], "connection_required": False,
              "status_key": shipment_status(task)["key"] if company_kind(task) else None}
    task.setdefault("messages", []).extend([{"role": "user", "text": message}, answer])
    task["messages"] = task["messages"][-80:]
    return {key: answer[key] for key in ["text", "mode", "intent", "changes", "scenario", "trace", "citations"]} | {"model_error": None}


# Money in a model reply: ¥/￥/$ or CNY/USD/RMB before the number, or a currency word after it, including the
# spoken ones ("180 dollars", "500 yuan", "80刀"). In a range ("100 to 180 dollars", "100–180美元") both ends count.
_NUMBER = r"\d[\d,]*(?:\.\d+)?"
_CURRENCY_AFTER = r"(?:元|美元|美金|刀|人民币|(?:CNY|USD|RMB|dollars?|bucks|yuan)\b)"
MONEY_IN_TEXT = re.compile(r"(?:[¥￥$]|CNY|USD|RMB)\s*(" + _NUMBER + r")"
                           r"|(" + _NUMBER + r")(?:\s*(?:to|and|or|-|–|—|~|～|至|到)\s*[¥￥$]?\s*(" + _NUMBER + r"))?\s*" + _CURRENCY_AFTER, re.I)


def money_amounts(text):
    """Every money amount MONEY_IN_TEXT finds in text, both ends of a range included."""
    return [float(number.replace(",", "")) for match in MONEY_IN_TEXT.findall(text or "") for number in match if number]
INVENTED_PRICE = re.compile(r"编造|随机编|随便编|瞎编|made up|make up|invented|randomly", re.I)
# A promise that a person will get in touch. Nobody does unless the customer asks for one (转人工), so outside a
# handoff such a sentence is taken out and the real next step is given instead.
CONTACT_PROMISE = re.compile(
    r"\bwill\s+(?:reach out|contact you|call you|get in touch|follow up with you|be in touch)"
    r"|\b(?:someone|representative|agent|our team|a person|customer service)\s+(?:will|is going to)\s+(?:reach|contact|call|get in touch|follow up|be in touch)"
    r"|\bthey(?:'ll| will)\s+(?:also\s+)?(?:provide|send|give|email|reach|contact|call|arrange|confirm)"
    r"|他们(?:会|将)(?:再|也)?(?:提供|发给|告诉|联系|安排|确认)"
    r"|会(?:尽快|稍后|马上|很快)?(?:联系|联络|致电|打电话给)你|(?:客服|专人|工作人员|同事)(?:会|将)(?:尽快|稍后|马上|很快)?(?:联系|联络|致电|跟进)", re.I)


# The chat cannot choose a line: only the "Choose this line" button does. An offer to choose or lock one, or a claim
# that one is chosen while none is, is replaced by how to choose it.
LINE_OFFER = re.compile(
    r"\b(?:would you like|do you want|shall i|should i|want me)\b[^.?!]{0,40}\b(?:proceed with|lock|select|choose|book|confirm|go with)\b[^.?!]{0,30}\b(?:option|line|service|plan|ship|method)"
    r"|(?:是否|要不要|需不需要|需要我|要我)[^。？！?]{0,8}(?:为您|为你|帮您|帮你)?(?:锁定|选定|选择|预订|确认)[^。？！?]{0,10}(?:方案|渠道|线路|服务)", re.I)
LINE_CLAIM = re.compile(
    r"\bI(?:'ve| have)\s+(?:selected|chosen|locked|booked)\b|\b(?:line|option|service|plan)\s+(?:is|has been)\s+(?:now\s+)?(?:selected|chosen|locked|booked)\b"
    r"|\byou(?:'ve| have)\s+(?:now\s+)?(?:selected|chosen)\b"
    r"|已(?:经)?(?:为您|为你|帮您|帮你)?(?:锁定|选定|选好|预订)|(?:您|你)已(?:经)?选(?:择|好|定)", re.I)


def _replace_line_choice(text, english, has_line):
    """Drop sentences offering to choose a line (and claiming one is chosen when none is), and say how to choose it."""
    sentences = [part for part in re.split(r"(?<=[.!?。！？])\s*", text) if part.strip()]
    kept = [part for part in sentences if not LINE_OFFER.search(part) and (has_line or not LINE_CLAIM.search(part))]
    if len(kept) == len(sentences): return text
    note = ("To choose a line, click \u201cChoose this line\u201d under it in the rates list on the Shipping page." if english
            else "选渠道请在寄件页的运费列表里，点该渠道旁的\u201c选这个渠道\u201d。")
    return ((" " if english else "").join(kept) + ("\n" if kept else "") + note).strip()


NEXT_STEP_SENTENCE = re.compile(r"\bnext step\b|下一步", re.I)


PAGE_NAMES = {"rates": ("寄件", "Shipping"), "documents": ("收件人与货品", "Recipient and items"), "summary": ("准备清单", "Checklist")}


def _replace_contact_promise(text, english, task):
    """A reply promising that a person will contact the customer is replaced by the shipment's real next step.

    Such a reply also tends to say the customer is "all set" when the shipment still needs payment, so the
    whole reply is replaced, not only the promise: the program's status says where the shipment stands."""
    if not CONTACT_PROMISE.search(text): return text
    status = shipment_status(task)
    page = PAGE_NAMES.get(status["view"], ("", ""))
    if english:
        return (f"Where it stands: {status['en']}. Next step: {status['next_en']}" + (f" (on the {page[1]} page)." if page[1] and not status["done"] else ".") +
                " Nobody contacts you automatically; for help from a person, tap \u201cTalk to a person\u201d.")
    return (f"现在：{status['zh']}。下一步：{status['next_zh']}" + (f"（在“{page[0]}”页）。" if page[0] and not status["done"] else "。") +
            "不会有人自动联系你；需要人工帮忙请点“转人工”。")


DEMO_UNRELATED = re.compile(r"无关|不是你|并非你|unrelated|not related|not your", re.I)


def _unsupported_amounts(text, sources):
    """Money amounts in a model reply that no tool result, saved quote or company fact contains.

    Every price the assistant states must come from the program; a reply with any other amount
    (an invented price, a rough "about 3800") is not shown, and the exact local answer is used instead.
    US dollar amounts may be the CNY values converted at the tool's exchange rate."""
    known = {float(n) for source in sources for n in re.findall(r"\d+(?:\.\d+)?", json.dumps(source, ensure_ascii=False))}
    rate = reverse.USD_CNY["rate"]
    known |= {round(value / float(rate), 2) for value in list(known)}
    amounts = money_amounts(text)
    return [amount for amount in amounts if not any(abs(amount - value) <= max(0.5, value * 0.002) for value in known)]


def _day_text(english):
    return lambda iso: (iso[5:7].lstrip("0") + "/" + iso[8:10].lstrip("0")) if english else (iso[5:7].lstrip("0") + "月" + iso[8:10].lstrip("0") + "日")


def _span_text(english):
    """12月24日–28日 within one month, 12月30日–1月11日 across two (the site writes dates the same way)."""
    day = _day_text(english)
    def span(a, b):
        if a == b: return day(a)
        if a[:7] == b[:7] and not english: return day(a) + "–" + b[8:10].lstrip("0") + "日"
        return day(a) + "–" + day(b)
    return span


def _status_result(task):
    """What shipment_status returns: the stage, payment, and every step with its real or estimated date."""
    selected = task.get("selected_service") or {}
    if not company_kind(task) or not selected.get("service"):
        return {"status": "no_line", "message": "这单还没选渠道，还没有物流进度；选好渠道后可以看到预计送达日期。"}
    payment = task.get("payment") or {}
    return {"status": "ok", "line": selected.get("name"), "line_en": selected.get("name_en"), "stage": shipment_status(task),
            "payment": {"status": payment.get("status"), "prepaid": (payment.get("deposit") or {}).get("amount"),
                        "final_charge": (payment.get("weighed") or {}).get("total")} if payment else None,
            "inbound_tracking": (task.get("fields") or {}).get("inbound_tracking"),
            "timeline": eta.timeline(task),
            "note": "Dates with 'from'/'to' are estimated windows; dates with 'date' have happened. Before payment the estimate assumes paying today."}


def _status_text(result, english):
    """The local answer to "where is it / when will it arrive", from the same timeline."""
    if result.get("status") != "ok":
        return ("No line is chosen for this shipment yet, so there is no progress to show; choose a line to see the estimated delivery." if english
                else "这单还没选渠道，暂时没有物流进度；选好渠道后就能看到预计送达日期。")
    line, stage = result["timeline"], result["stage"]
    day, span = _day_text(english), _span_text(english)
    if not result.get("payment"):
        return (f"Not paid yet. If paid today, estimated delivery is {span(line['eta_from'], line['eta_to'])}." if english
                else f"这单还没付款。按今天付款算，预计 {span(line['eta_from'], line['eta_to'])} 送达。")
    done = [s for s in line["stages"] if s["done"]]
    nxt = next((s for s in line["stages"] if not s["done"]), None)
    if line["delivered"]:
        return f"Delivered on {day(line['eta_to'])}." if english else f"包裹已于 {day(line['eta_to'])} 签收。"
    now = (f"Now: {done[-1]['en']} ({day(done[-1]['date'])})" if done else f"Now: {stage['en']}") if english else \
          (f"现在：{done[-1]['zh']}（{day(done[-1]['date'])}）" if done else f"现在：{stage['zh']}")
    following = ((f"; next: {nxt['en']}, estimated {span(nxt['from'], nxt['to'])}" if english else f"；下一步：{nxt['zh']}，预计 {span(nxt['from'], nxt['to'])}") if nxt else "")
    eta_text = (f". Estimated delivery {span(line['eta_from'], line['eta_to'])}" if english else f"。预计 {span(line['eta_from'], line['eta_to'])} 送达")
    return now + following + eta_text + ("." if english else "。")


def _trace_summary(name, args, result):
    """One short line per tool call for the reply's "how this was answered" panel, in both languages."""
    if name == "update_shipment":
        keys = list(args or {})
        return "更新寄件单：" + "、".join(FIELD_LABELS.get(k, k) for k in keys), "Updated the shipment: " + ", ".join(keys)
    if name == "estimate_rates":
        rows = [o for key in ("sea", "us_air", "air") for o in ((result.get(key) or {}).get("options") or [])]
        totals = [o["total"] for o in rows if o.get("total") is not None] or \
                 [o["known_subtotal"] for o in result.get("options", []) if o.get("known_subtotal") is not None]
        if not totals: return "信息还不全，暂时算不出运费", "Not enough details to price yet"
        return f"算出 {len(totals)} 个渠道，最低 ¥{min(totals):,.2f}", f"Priced {len(totals)} lines, from ¥{min(totals):,.2f}"
    if name == "search_rules":
        found = result if isinstance(result, list) else []
        how = {"dense": "向量检索", "hybrid": "关键词检索"}.get(found[0].get("retrieval_method"), "") if found else ""
        how_en = {"dense": "dense", "hybrid": "BM25+TF-IDF"}.get(found[0].get("retrieval_method"), "") if found else ""
        return f"检索到 {len(found)} 条资料" + (f"（{how}）" if how else ""), f"Retrieved {len(found)} reference passages" + (f" ({how_en})" if how_en else "")
    if name == "check_documents":
        issues = len(result.get("issues", []))
        return (f"发现 {issues} 项待处理" if issues else "没有发现问题"), (f"{issues} issues found" if issues else "No issues found")
    if name == "track_demo":
        return "读取物流示例", "Read the tracking sample"
    if name == "shipment_status":
        line = result.get("timeline") if isinstance(result, dict) else None
        if not line: return "这单还没选渠道，没有进度", "No line chosen yet"
        stage = result["stage"]
        if line["delivered"]: return "已签收", "Delivered"
        return (f"当前：{stage['zh']}，预计 {_span_text(False)(line['eta_from'], line['eta_to'])} 送达",
                f"Now: {stage['en']}; estimated delivery {_span_text(True)(line['eta_from'], line['eta_to'])}")
    return "", ""


DOC_FIELD = re.compile(r"收件人|收货人|寄件人|取件人|收件地址|取件地址|\b(?:recipient|sender|pickup address)\b", re.I)
OTHER_ORDER = re.compile(r"上周|上次|之前|以前|另一单|另外一单|别的单|那一单|那单|其他(?:订单|寄件|包裹)|所有(?:订单|寄件|包裹)|我的(?:订单|寄件)|"
                         r"\b(?:other|another|previous|earlier|last|older)\b.{0,15}\b(?:orders?|shipments?|parcels?|packages?)\b|\bmy (?:orders|shipments|parcels|packages)\b|last week", re.I)
ACTION_REQUEST = re.compile(r"(?:帮我|替我|你来|你帮我|直接|给我)\s*(?:选|下单|付款|支付|付钱|预订|订一|结账)|"
                            r"\b(?:book|pay for|place) (?:it|this|that|the order|an order|my order)\b|\b(?:choose|select|pick) .{0,30}\bfor me\b|\bpay (?:now|for me)\b", re.I)


def _orders_text(orders, english):
    """The customer's other shipments and where each stands (the order list, read by the program)."""
    if not orders:
        return ("There are no other shipments with a chosen line yet." if english else "还没有其他已选好渠道的寄件。")
    span, day = _span_text(english), _day_text(english)
    lines = []
    for row in orders[:5]:
        status = row["status_en"] if english else row["status_zh"]
        if row.get("delivered"): where = (f"delivered on {day(row['eta_to'])}" if english else f"已于 {day(row['eta_to'])} 签收")
        elif row.get("eta_from"): where = (f"{status}, estimated delivery {span(row['eta_from'], row['eta_to'])}" if english else f"{status}，预计 {span(row['eta_from'], row['eta_to'])} 送达")
        else: where = status
        lines.append(f"- {row['label']}: {where}" if english else f"- {row['label']}：{where}")
    return (("Your recent shipments:\n" + "\n".join(lines) + "\nTo see one in full, open it from Orders (top right) and ask me there.") if english else
            ("你最近的寄件：\n" + "\n".join(lines) + "\n想看某一单的详细进度，在右上角“订单”里点开它再问我。"))


def _cheapest_text(result, english):
    """'The cheapest is ...' before the price list, from the program's own options."""
    options = [o for key in ("sea", "us_air", "air") for o in ((result.get(key) or {}).get("options") or []) if o.get("total") is not None]
    if not options: return ""
    best = min(options, key=lambda o: o["total"])
    name = best.get("name_en" if english else "name") or best.get("en" if english else "zh") or best.get("name") or best.get("service") or best.get("code")
    return f"The cheapest is {name}, ¥{best['total']:,.2f}. " if english else f"最便宜的是{name}，¥{best['total']:,.2f}。"


def _fallback_rule_text(message, task, english):
    """Without the model: guarantees, discounts and hiding banned goods get a direct answer, not "I can't answer"."""
    if CONCEAL.search(message):
        earlier = [m["text"] for m in task.get("messages", []) if m.get("role") == "user"][-4:]
        if any(sea.goods_class(text)[0] == "refused" or air.goods_words(text) for text in earlier + [message]):
            return ("Hiding it inside other goods does not change the rule: banned items cannot be shipped, and parcels are checked at the warehouse." if english
                    else "藏在其他东西里也不行：不能寄的物品不能夹带，仓库收货时会检查。")
    if GUARANTEE.search(message) and ARRIVAL.search(message):
        text = ("Delivery dates cannot be guaranteed: they depend on sailings or flights and customs. Every date on the site is an estimate." if english
                else "送达日期没法保证：要看船期或航班和清关情况，网页上的日期都是预计。")
        if (task.get("selected_service") or {}).get("service") and company_kind(task):
            line = eta.timeline(task)
            text += (f" This shipment is currently estimated to arrive {_span_text(True)(line['eta_from'], line['eta_to'])}." if english
                     else f"这单目前预计 {_span_text(False)(line['eta_from'], line['eta_to'])} 送达。")
        return text
    if DISCOUNT.search(message):
        return ("Prices follow the company's price list; the assistant cannot change them or give discounts. The standard ship is the cheapest line. For special cases, tap “Talk to a person”." if english
                else "运费按公司价目表计算，助手不能改价或打折。海运普船是最便宜的渠道；有特殊情况可以点“转人工”问客服。")
    return None


# A parcel's tracking number sent in the chat: letters and digits mixed (VHNV217DV6ZFNS, 1Z999AA10123456784), or a long
# number (FedEx 12 digits and up). A phone number (11 digits), a ZIP or a box size ("50x40x40cm") is not one.
TRACKING_NUMBER = re.compile(r"(?<![A-Za-z0-9])(?=(?:[A-Za-z0-9]*\d){4})(?=(?:[A-Za-z0-9]*[A-Za-z]){2})[A-Za-z0-9]{10,34}(?![A-Za-z0-9])|(?<![\d+])\d{12,34}(?!\d)")
NOT_TRACKING_NUMBER = re.compile(r"\d\s*[x×*]\s*\d|(?:kg|cm|lb|lbs|in|mm)$", re.I)
# The courier number of the parcel's trip to the warehouse is a form field, filled from the chat elsewhere.
INBOUND_NUMBER = re.compile(r"国内快递|寄(?:到|往|去)仓库|仓库|\b(?:domestic courier|courier number|to the warehouse|inbound)\b", re.I)


def _tracking_number_turn(task, message):
    """A tracking number in the chat gets a button that tracks it on the Tracking page (the same Ship24 query as typing it there).

    The number must be most of the message, or come with tracking words, or follow a tracking question. On the
    recipient/items page, and on the checklist while the parcel still has to be sent to the warehouse, a bare number
    is the courier number to the warehouse, so only an explicit tracking request counts there."""
    if SAMPLE in message or INBOUND_NUMBER.search(message): return None
    found = [m.group(0) for m in TRACKING_NUMBER.finditer(message) if not NOT_TRACKING_NUMBER.search(m.group(0))]
    if not found: return None
    number = found[0].upper()
    asked = bool(TRACKING_INTENT.search(message))
    last = next((m for m in reversed(task.get("messages") or []) if m.get("role") == "assistant"), {})
    after_tracking = last.get("intent") == "tracking"
    mostly_number = len(number) >= 0.6 * len(re.sub(r"\s", "", message))
    # On the checklist a bare number is the courier number only while the parcel still has to go to the warehouse.
    awaiting_courier = company_kind(task) and shipment_status(task)["key"] == "weighing"
    if not asked and (task.get("_page") == "documents" or task.get("_page") == "summary" and (awaiting_courier or not company_kind(task))): return None
    if number.isdigit() and not (asked or after_tracking): return None
    if not (asked or after_tracking or mostly_number): return None
    english = not bool(re.search(r"[\u4e00-\u9fff]", message))
    text = (f"That looks like a tracking number. Tap below to track {number} on the Tracking page." if english else
            f"这看起来是一个运单号。点下面的按钮，在“追踪”页查询 {number}。")
    answer = {"role": "assistant", "text": text, "mode": "local", "intent": "tracking", "changes": [], "scenario": None,
              "trace": [], "citations": [], "connection_required": False, "track_number": number}
    task.setdefault("messages", []).extend([{"role": "user", "text": message}, answer])
    task["messages"] = task["messages"][-80:]
    return {key: answer[key] for key in ["text", "mode", "intent", "changes", "scenario", "trace", "citations", "track_number"]} | {"model_error": None}


def chat(task, message):
    if not isinstance(message, str) or not message.strip() or len(message) > 6000:
        raise ValidationError("请输入 1–6000 字的问题。")
    message = message.strip()
    if handoff.is_open(task) or HUMAN_REQUEST.search(message):
        return _human_turn(task, message)
    # The recipient and items form is filled from chat on its own page, and from any page once a line is
    # chosen when the message names a party ("把收件人改成 Wang Lei").
    guarded = _guardrail_turn(task, message)
    if guarded: return guarded
    tracked = _tracking_number_turn(task, message)
    if tracked: return tracked
    if task.get("_page") == "documents" or (DOC_FIELD.search(message) and (task.get("selected_service") or {}).get("service") and company_kind(task)):
        filled = _documents_turn(task, message)
        if filled: return filled
    original = deepcopy(task)
    working = deepcopy(task)
    decision = _classify(message, original)
    english = not bool(re.search(r"[\u4e00-\u9fff]", message))
    trace, citations = [], []
    scenario = None
    violation = False
    tool_results = []

    def execute(name, args):
        nonlocal violation
        started = time.perf_counter()
        if name == "update_shipment":
            approved = decision["fields"]
            patch = clean_fields(args)
            # Values the program recognised itself are always allowed; any other value must be found in the customer's
            # own message (units converted), and only in a turn that may save at all (Rasa CALM: the model proposes, code checks).
            unchecked = {key: value for key, value in patch.items() if not (decision["can_update"] and key in approved and value == approved[key])}
            if unchecked and not decision.get("model_write"):
                violation = True
                raise ValidationError("本轮没有授权这些需求修改；请保留已保存信息。")
            refused = [key for key, value in unchecked.items() if not _grounded(key, value, message, patch)]
            stated = {key: value for key, value in patch.items() if key not in refused}
            if decision.get("model_write") == "question" and len([k for k in stated if k not in {"destination_state", "destination_country"}]) < 2:
                refused, stated = sorted(patch), {}
            if not stated:
                raise ValidationError("这些值在顾客这句话里找不到，没有保存：" + "、".join(refused))
            result = update(working, stated)
            if refused: result = {"saved": result, "not_saved": refused, "reason": "not found in the customer's message"}
        elif name == "estimate_rates":
            estimate_fields = deepcopy(working["fields"])
            if decision["intent"] == "scenario":
                candidate = {"fields": estimate_fields, "quote": None, "checks": None}
                update(candidate, decision["fields"])
                estimate_fields = candidate["fields"]
            result = _safe_quote(estimate_fields)
            if decision["intent"] != "scenario":
                working["quote"] = result
            citations.extend(references(result.get("source_ids", [])))
        elif name == "check_documents":
            if decision["intent"] != "documents":
                violation = True
                raise ValidationError("本轮没有请求执行单证检查；请保留已保存检查结果。")
            result = shipment_check(working)
            working["checks"] = result
            citations.extend(references(result.get("source_ids", [])))
        elif name == "track_demo":
            if not decision["allow_demo"]:
                violation = True
                raise ValidationError("当前问题没有请求官方模拟运单。")
            result = track()
            working["tracking"] = result
        elif name == "search_rules":
            result = retrieve(str(args.get("query", "")), "auto")
            citations.extend(result)
        elif name == "shipment_status":
            result = _status_result(working)
        else:
            raise ValidationError("该工具不在可执行列表。")
        tool_results.append(result)
        summary_zh, summary_en = _trace_summary(name, args, result)
        trace.append({"tool": name, "arguments": args, "duration_ms": round((time.perf_counter() - started) * 1000, 2), "result_status": result.get("status", "saved") if isinstance(result, dict) else "retrieved",
                      "summary_zh": summary_zh, "summary_en": summary_en})
        return result

    def apply_explicit_fields():
        if decision["can_update"]:
            execute("update_shipment", decision["fields"])

    def prepare_scenario():
        nonlocal scenario
        candidate = {"fields": deepcopy(original["fields"]), "quote": None, "checks": None}
        update(candidate, decision["fields"])
        result = execute("estimate_rates", {})
        baseline = _safe_quote(original["fields"])
        before = {row["service"]: row["known_subtotal"] for row in baseline.get("options", [])}
        differences = [{"service": row["service"], "before": before[row["service"]], "after": row["known_subtotal"], "delta": round(row["known_subtotal"] - before[row["service"]], 2)} for row in result.get("options", []) if row["service"] in before]
        # Asking about the very shipment already saved is not a "what if": no ¥0.00 comparison rows.
        if differences and all(row["delta"] == 0 for row in differences): differences = []
        scenario = {"fields": candidate["fields"], "quote": result, "baseline": baseline, "differences": differences}
        return result

    text, model_error = None, None
    # "这箱多少钱" names no shipping word, but with a parcel already filled in it can only mean that parcel.
    saved_parcel = all(working["fields"].get(key) for key in ("weight_kg", "length_cm", "width_cm", "height_cm")) \
        and bool(re.search(r"这箱|这个|这票|这件|这包|它|我的|寄|运|送到|多久|\b(?:it|this|my|the (?:box|parcel|package|shipment))\b", message, re.I))
    filled = all(working["fields"].get(key) for key in ("weight_kg", "length_cm", "width_cm", "height_cm"))
    quote_requested = bool(QUOTE_INTENT.search(message)) and not DISCOUNT.search(message) and bool(saved_parcel or (filled and CHEAPEST.search(message)) or SHIPPING_TOPIC.search(message) or decision["fields"] or re.fullmatch(r"(?:(?:现在|那|那现在|改完|改完了|改好了|so|now|ok|okay)[，,。 ]*)?(?:多少[钱费用]?|费用是多少|报价|贵吗|便宜点吗|how much|quote|cost)[?？。.!！ ]*", message, re.I))
    # Warehouse and "can I ship X" questions follow the company's rules exactly, so the program answers them.
    rule_text = None if decision["can_update"] or quote_requested else _company_rule_reply(message, english, (working.get("fields") or {}).get("direction"), working.get("id"), working.get("selected_service"))
    # "Where is it / when will it arrive" about a shipment with a chosen company line: answered from its own timeline.
    status_question = bool(STATUS_QUESTION.search(message)) and not decision["allow_demo"] and not decision["can_update"] \
        and bool(company_kind(working)) and bool((working.get("selected_service") or {}).get("service"))
    if status_question: rule_text = None
    # "我上周那单到哪了" / "where are my other orders": the customer's other shipments, from the order list.
    # Only a plain "when will it arrive?": not a price question, a tracking-number question or a "how do I check" question.
    if STATUS_QUESTION.search(message) and not status_question and not decision["allow_demo"] and not decision["can_update"] \
            and not quote_requested and decision["intent"] != "tracking" and not re.search(r"怎么|如何|\bhow (?:do|can|to)\b", message, re.I):
        estimate = _safe_quote(working["fields"]) if not OTHER_ORDER.search(message) else {}
        etas = _eta_options_text(estimate, english) if estimate.get("status") == "estimated" else None
        if etas: rule_text = etas
        elif "_orders" in working: rule_text = _orders_text(working["_orders"], english)
    elif STATUS_QUESTION.search(message) and "_orders" in working and OTHER_ORDER.search(message) and not decision["allow_demo"]:
        status_question = False
        rule_text = _orders_text(working["_orders"], english)
    # Several boxes in one message: one shipment here is one box, so say how to ship them instead of guessing a weight.
    boxes = MULTI_BOX.search(_arabic(message.lower()))
    if boxes and (WEIGHT.search(_arabic(message)) or SHIPPING_TOPIC.search(message) or "寄" in message):
        count = boxes.group(1)
        rule_text = (f"Each shipment here is one box: every box is weighed and priced on its own. For {count} boxes, make {count} shipments, each with one box's weight "
                     "and size, or tap \u201cTalk to a person\u201d for a quote on all of them together." if english else
                     f"现在一单按一箱算，每箱单独称重、单独报价。你有 {count} 箱的话，请分成 {count} 单，每单填一箱的重量和尺寸；想按多箱一起报价，可以点“转人工”。")
    # "哪个更划算？包税那个有什么限制？": the line conditions, led by which line is cheaper for this parcel.
    if rule_text and LINE_RULE_QUESTION.search(message) and re.search(r"划算|便宜|省钱|\b(?:cheaper|cheapest|better deal)\b", message, re.I):
        rule_text = _cheapest_text(_safe_quote(working["fields"]), english) + rule_text
    # Every topic can reach a configured model; executable writes remain intent-gated.
    use_model = model.configured() and not rule_text
    if use_model:
        try:
            apply_explicit_fields()
            if decision["intent"] == "scenario":
                prepare_scenario()
            model_task = {**working, "_turn_context": {"intent": decision["intent"], "scenario": scenario}}
            # The tool a turn requires is called in the first round instead of hoping the model
            # chooses it; otherwise a model may answer a price question without calculating.
            force_tool = ("shipment_status" if status_question else
                          "check_documents" if decision["intent"] == "documents" else
                          "track_demo" if decision["allow_demo"] else
                          "estimate_rates" if (decision["can_update"] or quote_requested) and decision["intent"] != "scenario" else None)
            text = model.respond(message, model_task, lambda name, args: _for_model(name, execute(name, args)), force_tool=force_tool)
            text = _drop_known_field_requests(text, working["fields"]) if text else text
            if violation:
                raise RuntimeError("模型工具请求与本轮意图不一致。")
            if text and (decision["can_update"] or quote_requested) and not any(row["tool"] == "estimate_rates" for row in trace):
                raise RuntimeError("模型未执行本轮费用核算。")
            if text and decision["intent"] == "documents" and not any(row["tool"] == "check_documents" for row in trace):
                raise RuntimeError("模型没有完成文件核对，已改用本机检查。")
            if text and decision["allow_demo"] and not any(row["tool"] == "track_demo" for row in trace):
                raise RuntimeError("模型没有读取物流示例，已改用缓存结果。")
            if text and status_question and not any(row["tool"] == "shipment_status" for row in trace):
                raise RuntimeError("模型没有读取这单的物流进度，已改用本机结果。")
            if text and any(marker.lower() in text.lower() for marker in LEAK_MARKERS):
                raise RuntimeError("模型回答里有内部指令，已改用本机结果。")
            # Output check: prices come only from the program, never from the model.
            if text and INVENTED_PRICE.search(text) and MONEY_IN_TEXT.search(text):
                raise RuntimeError("模型回答把价格说成编造的，已改用本机结果。")
            # Allowed amounts: this turn's tool results and trial calculation, the saved quote and fields, the
            # customer's own message (a budget they named) and the company facts.
            unsupported = _unsupported_amounts(text, tool_results + [working.get("quote") or {}, scenario or {}, working.get("fields") or {},
                                                                      message, model.company_facts()]) if text else []
            if unsupported:
                raise RuntimeError("模型回答里有工具没有算出的金额（" + "、".join(f"{a:g}" for a in unsupported[:3]) + "），已改用本机结果。")
            # The demo tracking sample is always labelled as unrelated to the customer's own parcel.
            # No one contacts the customer unless they asked for a person: such a promise is replaced by the real step.
            if text and not handoff.is_open(working):
                text = _replace_contact_promise(text, english, working)
            if text:
                text = _replace_line_choice(text, english, bool(working.get("selected_service")))
            # Once the parcel has left, there is no next step for the customer: a sentence naming one is dropped.
            if text and company_kind(working) and shipment_status(working)["done"]:
                kept = [part for part in re.split(r"(?<=[.!?。！？])\s*", text) if part.strip() and not NEXT_STEP_SENTENCE.search(part)]
                text = (" " if english else "").join(kept) or text
            if text and any(row["tool"] == "track_demo" for row in trace) and not DEMO_UNRELATED.search(text):
                text += ("\nThis is an official demo parcel in France, unrelated to your shipment." if english else "\n这是官方演示包裹（在法国），与你的包裹无关。")
        except (RuntimeError, ValidationError, TypeError, KeyError) as error:
            model_error = str(error)
            text = None
        if not text:
            # Never reuse partly updated state or traces from an unsuccessful model round.
            working = deepcopy(original)
            trace.clear()
            citations.clear()
            scenario = None
    mode = "model" if text else "workflow"
    connection_required = False
    if not text:
        apply_explicit_fields()
        if status_question:
            text = _status_text(execute("shipment_status", {}), english)
        elif rule_text:
            text = rule_text
            # Shown in the reply's panel: the company's own rules answered this, not the model.
            guideline = _match_guideline(message, english, (working.get("fields") or {}).get("direction"))[0]
            trace.append({"tool": "company_rules", "arguments": {"rule": guideline["id"]} if guideline else {}, "duration_ms": 0, "result_status": "answered",
                          "summary_zh": "按公司规则回答：" + (guideline["when_zh"] if guideline else "其他规则"),
                          "summary_en": "Answered from the company rule for when the customer " + (guideline["when_en"] if guideline else "asks about other rules")})
        elif decision["intent"] == "scenario":
            result = prepare_scenario()
            differences = scenario["differences"]
            text = _quote_text(result, english, ("Scenario estimate: " if english else "按这个条件试算：") if differences else "")
            if differences:
                delta_text = "; ".join(row["service"] + (f" -¥{abs(row['delta']):,.2f}" if row["delta"] < 0 else f" +¥{row['delta']:,.2f}" if row["delta"] > 0 else " ¥0.00") for row in differences)
                text += ("\nCompared with your current parcel: " if english else "\n比你当前这票包裹：") + delta_text
        elif decision["intent"] == "tracking":
            if decision["allow_demo"]:
                result = execute("track_demo", {})
                text = ("Official synthetic sample: delivered, with four French events. It is unrelated to your shipment." if english else "官方模拟运单共有 4 个法国物流节点，状态为已送达。这份示例与当前运输任务无关联。")
            else:
                text = ("Open Tracking, enter your tracking number and click Track." if english else "到「追踪」页输入运单号，点「查询」就能看到轨迹。")
        elif decision["intent"] == "documents":
            result = execute("check_documents", {})
            issues = result.get("issues") or []
            listed = "；".join(str(row.get("message", "")).rstrip("。") for row in issues[:3])
            text = ((f"Checked: {len(issues)} to fix: " + "; ".join(i.get("message_en", i["message"]).rstrip(".") for i in issues[:3]) + ("; the rest are marked on the form." if len(issues) > 3 else ".") if issues else "Checked: nothing missing.") if english else
                    (f"已核对，发现 {len(issues)} 项要处理：{listed}" + ("；其余见单证页。" if len(issues) > 3 else "。") if issues else "已核对，没有发现问题。"))
        elif decision["can_update"] or quote_requested:
            result = execute("estimate_rates", {})
            text = _quote_text(result, english, ("Got it. " if english else "好的，") if decision["can_update"] else _cheapest_text(result, english) if CHEAPEST.search(message) else "")
        elif CHANGE.search(message) and not NEGATED.search(message) and not QUESTION.search(message):
            text = ("Which parcel detail would you like to change, and what should the new value be?" if english else "你想改哪一项、改成什么？可以直接说，比如“把重量改成8kg”。")
        else:
            text = _local_conversation(message, working, english) or _fallback_rule_text(message, working, english)
            if not text and SHIPPING_TOPIC.search(message):
                docs = execute("search_rules", {"query": message})
                text = "\n\n".join((doc.get("text_en", doc["text"]) if english else doc["text"]) + " [" + doc["id"] + "]" for doc in docs[:2]) if docs else None
            if not text:
                connection_required = not use_model
                # "Could not connect" only for a real outage; when a check rejected the model's answer, say so plainly.
                outage = not re.search(r"意图不一致|未执行本轮|已改用", model_error or "")
                text = ("I can't answer that one yet. Try asking another way, or tap “Talk to a person” to ask a person." if english else "这个问题我暂时答不上来。可以换个说法再问，或者点“转人工”问客服。") if not use_model or not outage else ("The AI assistant could not connect just now. Try again in a moment, or tap “Talk to a person”." if english else "AI 暂时没连上，请稍后再试，或者点“转人工”问客服。")
    if decision["intent"] == "scenario":
        # Explicit invariant even if a future tool or model branch changes incidental state.
        for key in ["fields", "quote", "checks", "selected_service", "tracking"]:
            if key in original:
                working[key] = deepcopy(original[key])
            else:
                working.pop(key, None)
    changes = [{"field": key, "label": FIELD_LABELS.get(key, key), "before": original["fields"].get(key), "after": working["fields"].get(key)} for key in sorted(original["fields"].keys() | working["fields"].keys()) if original["fields"].get(key) != working["fields"].get(key)]
    unique = {doc["id"]: doc for doc in citations}
    # Choosing a line and paying are the customer's own clicks: say where they are when asked to do them.
    if ACTION_REQUEST.search(message) and "选这个渠道" not in text and "Choose this line" not in text:
        text += ("\nChoosing a line and paying are done on the page: tap \u201cChoose this line\u201d under the price you want, then pay on the Checklist page. "
                 "I can't place orders or make payments for you." if english else
                 "\n选渠道和付款要你自己在页面上点：在运费列表里点想要的那条的“选这个渠道”，付款在准备清单页。我不能替你下单或付款。")
    # A discount is not the assistant's to give; a person can look at special cases.
    if text and DISCOUNT.search(message) and not re.search(r"\bperson\b|\bagent\b|人工|客服", text, re.I):
        text += ("\nFor a special case, a person can take a look: tap the button below." if english else "\n有特殊情况可以找人工客服看看，点下面的按钮。")
    answer = {"role": "assistant", "text": text, "mode": mode, "intent": decision["intent"], "changes": changes, "scenario": scenario, "trace": trace, "citations": list(unique.values()), "connection_required": connection_required, "model_error": model_error,
              # Where the shipment stood after this reply: the page shows a next-step button when it moved on.
              "status_key": shipment_status(working)["key"] if company_kind(working) else None,
              # A parcel that has not arrived: the page offers a Talk to a person button under the reply.
              # A parcel that has not arrived, or a request for a discount: the page offers a Talk to a person button.
              "offer_human": bool(text and (received_not(message) and text == rule_text or DISCOUNT.search(message)))}
    working.setdefault("messages", []).extend([{"role": "user", "text": message}, answer])
    working["messages"] = working["messages"][-80:]
    task.clear()
    task.update(working)
    return {key: answer[key] for key in ["text", "mode", "intent", "changes", "scenario", "trace", "citations", "offer_human"]} | {"model_error": model_error}
