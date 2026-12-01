"""Source-grounded conversation with staged writes and read-only scenarios."""
from copy import deepcopy
import re
import time
from .domain import quote, document_check, shipment_check, clean_fields, destination_conflict, ValidationError
from .knowledge import retrieve, references
from .tracking import track, SAMPLE
from . import model
from . import handoff
from . import sea
from . import air
from . import fill
from .domain import sea_mode, company_kind
from .goods_en import english_name

FIELD_LABELS = {
    "origin_province": "起运地", "destination_country": "目的地国家", "destination_city": "目的地城市",
    "destination_state": "目的地州", "destination_zip": "目的地邮编", "goods": "货品",
    "weight_kg": "实际重量", "length_cm": "长度", "width_cm": "宽度", "height_cm": "高度",
    "budget_cny": "预算", "deadline": "期望送达日", "direction": "寄件方向",
    "declared_value_usd": "申报价值（美元）", "tax_category": "进口税类别",
    "recipient_name": "收件人姓名", "recipient_phone": "收件人电话", "recipient_address": "收件人地址",
    "sender_name": "寄件人姓名", "sender_phone": "寄件人电话", "sender_address": "寄件人地址",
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
CHANGE = re.compile(r"改成|改为|改到|修改|更新|更正|换成|换到|调整|设置|\b(?:change|update|set|correct|replace)\b", re.I)
QUOTE_INTENT = re.compile(r"报价|运费|多少钱|估算|便宜|费用|\b(?:quote|cost|price|estimate|cheaper)\b", re.I)
TRACKING_INTENT = re.compile(r"运单|单号|跟踪|签收|物流(?:查询|状态|进度|轨迹|节点)|(?:查|查询|查看|查一下).{0,12}物流|物流.{0,12}(?:到哪|在哪里|在哪|状态|进度)|\b(?:tracking|track|delivered|shipment status)\b", re.I)
DOCUMENT_INTENT = re.compile(r"发票|单证|装箱|\b(?:invoice|document|packing)\b", re.I)
CHECK_INTENT = re.compile(r"检查|核对|\b(?:check|validate)\b", re.I)
CHECK_REQUEST = re.compile(r"^(?:检查|核对)|(?:请|帮我|替我|现在|立即|重新|再).{0,10}(?:检查|核对)|\b(?:please|can you|could you|would you).{0,20}(?:check|validate)\b|^(?:check|validate)\b", re.I)
# A request for a person opens a handoff to the staff console instead of asking the model.
HUMAN_REQUEST = re.compile(r"转人工|人工客服|人工服务|找人工|真人客服|联系客服|找客服|客服在吗|投诉|\b(?:human agent|real person|talk to (?:a )?(?:human|person|agent)|live agent)\b", re.I)
SHIPPING_TOPIC = re.compile(r"寄件|寄送|包裹|快递|海运|集运|这箱|一箱|这票|起运|目的地|运费|运输|物流|体积重|计费重|重量|尺寸|预算|邮编|住宅|偏远|燃油|海关|清关|申报|税费|单证|发票|装箱|运单|HS\s*编码|\b(?:parcel|shipping|shipment|freight|dimensional|billable|budget|invoice|packing|customs|tracking|zip|fedex|ship24|IE|IP|IPE|fuel|surcharges?|residential|oda|remote area)\b", re.I)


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
    if re.fullmatch(r"谢谢(?:你|啦|啊)?|多谢|thanks(?: a lot)?|thank you", text):
        return "You're welcome!" if english else "不客气！"
    if re.search(r"你(?:是|叫)谁|你叫什么|who are you|what(?:'s| is) your name", text):
        return "I'm Parcel Desk, the assistant on this page. AI chat can be connected in the chat settings." if english else "我是 Parcel Desk，这个页面里的助手。接通 AI 对话后，我就可以回答更开放的问题。"
    if re.search(r"(?:刚才|之前|目前|现在|当前).{0,12}(?:需求|寄什么|多少|多重|重量|预算|目的地)|(?:还)?记得.{0,12}(?:寄|包裹|需求)|what did i|my (?:current|saved) shipment", text):
        f = task["fields"]
        if not f:
            return "You haven't added parcel details to this task yet." if english else "这个任务里还没填包裹信息。"
        route = (f.get("origin_province") or "待填起运地") + " → " + (f.get("destination_city") or "待填目的地")
        weight = str(f.get("weight_kg", "待填")) + " kg"
        return (f"Your current parcel: {f.get('goods') or 'goods not provided'}, {weight}, {route}." if english else f"你这次准备寄 {f.get('goods') or '待填写的货品'}，{weight}，路线是 {route}。")
    if re.search(r"你(?:能|可以)(?:做|帮)|有什么功能|what can you do|how can you help", text):
        return ("I can calculate reference shipping costs, compare parcel options and check invoice details. Connect AI chat here for open-ended conversation and writing help." if english else "我现在能算参考运费、比较寄件方案、核对发票和装箱单。接通 AI 对话后，也能自由聊天、解释问题和帮你写东西。")
    return None


def _target_text(message):
    """Prefer an explicit new value over the old value in '10kg 改成 8kg'."""
    target = re.search(r"(?:改成|改为|改到|换成|调整为|更正为|而是|\b(?:to|with)\b)\s*([^。；;!?？]+)", message, re.I)
    return target.group(1) if target else message


def extract_fields(message):
    """Extract candidates only; the intent gate decides whether they can be saved."""
    fields = {}
    text = message.lower()
    target = _target_text(text)
    for pattern, key in [
        (r"(?<![\d.])(-?\d+(?:\.\d+)?)\s*(?:kg|公斤|千克)", "weight_kg"),
        (r"(?:预算|budget)[^\d-]{0,12}(-?\d+(?:\.\d+)?)", "budget_cny"),
    ]:
        match = re.search(pattern, target) or re.search(pattern, text)
        if match:
            fields[key] = float(match.group(1))
    new_budget = re.search(r"(?:预算|budget).{0,25}?(?:改成|改为|调整为|\bto\b)\s*(-?\d+(?:\.\d+)?)", text)
    if new_budget:
        fields["budget_cny"] = float(new_budget.group(1))
    dims = re.search(r"(?<![\d.])(-?\d+(?:\.\d+)?)\s*[x×*]\s*(-?\d+(?:\.\d+)?)\s*[x×*]\s*(-?\d+(?:\.\d+)?)\s*(cm|厘米|inches?|英寸|mm|毫米|m|米)?", target)
    if dims and dims.group(4) in {None, "cm", "厘米"}:
        fields.update(dict(zip(["length_cm", "width_cm", "height_cm"], map(float, dims.groups()[:3]))))
    match = re.search(r"(?:邮编|zip(?:\s*code)?)[\s:：]*(\d{5}(?:-\d{4})?)", text)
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
    for words, city, state in CITIES:
        if any(word in target for word in words):
            fields.update(destination_city=city, destination_state=state, destination_country="US")
            break
    if "destination_city" not in fields:
        for words, city, state in CITIES:
            if any(word in text for word in words):
                fields.update(destination_city=city, destination_state=state, destination_country="US")
                break
    # "寄回国 / 从美国寄到上海 / from the US to China" means the parcel goes the other way.
    if re.search(r"寄回(?:国|中国|国内)|从(?:美国|洛杉矶|纽约|西雅图|旧金山|芝加哥|波士顿).{0,20}寄|美国寄(?:回|到|往)?(?:中国|国内)|(?:from|out of) the (?:us|u\.s\.|united states).{0,30}to (?:china|shanghai|beijing)|ship(?:ping)? (?:back )?to china", text):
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
    return fields


def update(task, fields):
    """Apply a validated patch, clearing dependent results and stale destinations."""
    fields = clean_fields(fields)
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
    if tracking:
        return {"intent": "tracking", "fields": {}, "can_update": False, "allow_demo": demo and not negated and not hypothetical}
    if DOCUMENT_INTENT.search(message) and CHECK_INTENT.search(message):
        procedural = bool(re.search(r"怎么|如何|怎样|哪些|什么|\b(?:how|what|which)\b", message, re.I))
        execute_check = not negated and not hypothetical and not procedural and bool(CHECK_REQUEST.search(message))
        return {"intent": "documents" if execute_check else "consultation", "fields": {}, "can_update": False, "allow_demo": False}
    measure = bool(re.search(r"\d\s*(?:kg|公斤|千克)|\d\s*[x×*]\s*\d", message, re.I))
    shipment_topic = bool(SHIPPING_TOPIC.search(message) or re.search(r"(?:我想|我要|准备|需要)寄|寄.{0,25}(?:到|往)|从.{0,25}寄|\b(?:ship|send a parcel)\b", message, re.I))
    if proposed and (hypothetical or (question and QUOTE_INTENT.search(message))) and (shipment_topic or measure):
        return {"intent": "scenario", "fields": proposed, "can_update": False, "allow_demo": False}
    if negated or question:
        return {"intent": "consultation", "fields": {}, "can_update": False, "allow_demo": False}
    declaration = bool(re.search(r"我想|我要|我需要|寄往|寄到|从.+寄|重量(?:是|为)|尺寸(?:是|为)|预算(?:是|为|[\s:：]*\d)|\b(?:i want|i need|send|ship|weight is|dimensions are|budget is)\b", message, re.I))
    can_update = bool(proposed and (follow_up or CHANGE.search(message) and (shipment_topic or measure) or declaration and shipment_topic))
    return {"intent": "update" if can_update else "consultation", "fields": proposed if can_update else {}, "can_update": can_update, "allow_demo": False}


def _transit_note(option, english):
    text = (option.get("transit") or {}).get("en" if english else "zh")
    return (" (" + text + ")" if english else "（" + text + "）") if text else ""


WAREHOUSE_QUESTION = re.compile(r"仓库|入库|收货地址|寄到你们|寄到哪|地址在哪|\bwarehouse\b", re.I)
# "What do I put in the courier-number box? I haven't sent it yet."
INBOUND_QUESTION = re.compile(r"(?:快递|国内)?单号.*(?:还没|没有|没寄|怎么填|填什么|不知道)|(?:还没|没有|没寄).*单号|courier number|tracking number.*(?:not|haven)", re.I)
GOODS_QUESTION = re.compile(r"(?:能|可以|可不可以|能不能|收不收|让不让|允许).{0,4}(?:寄|海运|运|发|走)|(?:can|may)\s+(?:i|you|we)\s+(?:ship|send)|\ballowed\b", re.I)


# "How does the settle-up after weighing work?" and "How do I book the pickup?"
SETTLE_QUESTION = re.compile(r"多退少补|补差价|差价|退回多付|称重后.{0,6}(?:怎么|多少|退|补)|(?:settle|difference).{0,30}weigh|weigh.{0,30}(?:settle|difference|refund)", re.I)
PICKUP_QUESTION = re.compile(r"上门取件|约取件|取件时间|怎么取件|\bpick ?up\b", re.I)


def settle_text(direction, english):
    where_zh, where_en = ("取件时", "at pickup") if direction == "us_cn" else ("仓库收到后", "once the warehouse receives it")
    return (f"You prepay the estimate from the website. The parcel is weighed and measured {where_en}, and the final charge uses that weight. "
            "If it costs more than you prepaid, the checklist page asks you to pay the difference; if it costs less, the extra goes back to the same WeChat Pay or Alipay account." if english else
            f"先按网页估算预付。{where_zh}会重新量重量和尺寸，按实际计费重量算最终运费：比预付多，准备清单页会提示你补差价；比预付少，多付的钱退回原来的微信或支付宝。")


FLOW_QUESTION = re.compile(r"流程|步骤|几步|怎么下单|如何下单|怎么操作|怎么开始|从哪开始|怎么用这个|"
                           r"what are the steps|how does (?:it|this) work|how do i (?:ship|book|start|send)", re.I)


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


def _company_rule_reply(message, english, direction=None, task_id=None):
    """Questions the company's rules settle are answered by the program, never left to the model to guess."""
    if FLOW_QUESTION.search(message) and not QUOTE_INTENT.search(message): return flow_text(direction, english)
    if SETTLE_QUESTION.search(message) and not QUOTE_INTENT.search(message): return settle_text(direction, english)
    if direction == "us_cn": return _air_rule_reply(message, english)
    if INBOUND_QUESTION.search(message) and not QUOTE_INTENT.search(message):
        return (f"Not sent yet? Leave the courier number blank; you can still save and check the page. First send the parcel to the warehouse: "
                f"{sea.warehouse_text(True)} Once it is on its way, add the courier number on the checklist page (separate several with commas)." if english else
                f"还没寄就先空着，不影响保存和检查。先用国内快递把包裹寄到仓库：{sea.warehouse_text()}寄出后把快递单号填在准备清单页，几个包裹用逗号分开。")
    if WAREHOUSE_QUESTION.search(message) and not QUOTE_INTENT.search(message):
        return (f"Send the parcel by domestic courier to {sea.warehouse_text(True)} Then add the courier number on the checklist page, right under the payment." if english else
                f"用国内快递寄到{sea.warehouse_text()}寄出后把快递单号填在准备清单页（付款下面）。")
    if not GOODS_QUESTION.search(message):
        return None
    rules = sea.SEA["goods"]
    kind, words = sea.goods_class(message)
    if kind == "refused":
        return (f"Sea freight does not carry {', '.join(words)}: loose or spare batteries, controlled knives, flammable or explosive goods are refused." if english else
                f"{'、'.join(words)}海运不收。公司规定不收：{rules['refused_zh']}。")
    first = {c["code"]: c["tiers"][0] for c in sea.SEA["channels"]}
    if kind == "sensitive":
        return (f"Yes. {', '.join(words)} counts as sensitive goods and goes on the sensitive lines (from CNY {first['STD-S']['west']}/kg for 12 kg+, by zone). Unsure items: ask an agent." if english else
                f"可以寄。{'、'.join(words)}属于敏货，要走敏货渠道，12 kg 以上每公斤 {first['STD-S']['west']}–{first['ZIM-S']['east']} 元（看寄到美国哪个区）。拿不准的东西可以点“转人工”问客服。")
    return ("Usually yes, as general goods (from CNY " + str(first['STD-G']['west']) + "/kg for 12 kg+). Food, cosmetics, liquids and similar items go as sensitive goods. Unsure: ask an agent." if english else
            f"一般可以，按普货寄，12 kg 以上每公斤 {first['STD-G']['west']}–{first['ZIM-G']['east']} 元（看寄到美国哪个区）。如果是食品、化妆品、液体这类，要按敏货寄。拿不准的可以点“转人工”问客服。")


def _air_rule_reply(message, english):
    """The same, for luggage going home by air: free pickup, and China's list of banned items."""
    rules = air.AIR
    if PICKUP_QUESTION.search(message) and not QUOTE_INTENT.search(message):
        return ("Pickup in the US is free. Prepay the estimate on the checklist page first, then tap \u201cTalk to a person\u201d and give a time that suits you; "
                "the parcel is weighed at pickup and the difference is settled afterwards." if english else
                "美国上门取件免费。先在准备清单页预付运费，再点“转人工”跟客服约一个方便的时间；取件时称重，之后多退少补。")
    if WAREHOUSE_QUESTION.search(message) and not QUOTE_INTENT.search(message):
        return ("Luggage home is picked up for free at your US address, so there is no warehouse to send it to. Tap \u201cTalk to a person\u201d to book a pickup." if english else
                "回国行李是美国免费上门取件，不用寄到仓库。点“转人工”约取件时间。")
    if not GOODS_QUESTION.search(message):
        return None
    words = air.goods_words(message)
    if words:
        return (f"{', '.join(words)} cannot go home in luggage. Banned: {rules['refused_en']}" if english else
                f"{'、'.join(words)}不能寄回国。禁止寄的有：{rules['refused_zh']}")
    return ("Usually yes, as personal belongings. Not allowed: " + rules["refused_en"] + " Unsure: ask an agent." if english else
            "一般可以，按个人行李寄。不能寄的有：" + rules["refused_zh"] + "拿不准的可以点“转人工”问客服。")


def _air_text(offer, english):
    """The company's luggage-by-air price for US → China, said before the FedEx reference."""
    if not offer or offer.get("status") == "needs_input": return ""
    name = offer["company_en"] + " luggage by air" if english else offer["company"] + "回国行李空运"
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
    name = (sea["company_en"] + " sea freight" + (" (duties included)" if sea.get("duties_included") else "")) if english else \
           (sea["company"] + "海运" + ("（包税）" if sea.get("duties_included") else ""))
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
        return f"{offer['company_en']} air: {rows}."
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
            text += (" Still to fix: " + str(len(issues)) + " item(s), marked on the form." if issues else " Everything needed is there; check it on the left.")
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
    answer = {"role": "assistant", "text": text, "mode": "local", "intent": "documents", "changes": changes, "scenario": None,
              "trace": [], "citations": [], "connection_required": False}
    task.setdefault("messages", []).extend([{"role": "user", "text": message}, answer])
    task["messages"] = task["messages"][-80:]
    return {key: answer[key] for key in ["text", "mode", "intent", "changes", "scenario", "trace", "citations"]} | {"model_error": None}


def chat(task, message):
    if not isinstance(message, str) or not message.strip() or len(message) > 6000:
        raise ValidationError("请输入 1–6000 字的问题。")
    message = message.strip()
    if handoff.is_open(task) or HUMAN_REQUEST.search(message):
        return _human_turn(task, message)
    if task.get("_page") == "documents":
        filled = _documents_turn(task, message)
        if filled: return filled
    original = deepcopy(task)
    working = deepcopy(task)
    decision = _classify(message, original)
    english = not bool(re.search(r"[\u4e00-\u9fff]", message))
    trace, citations = [], []
    scenario = None
    violation = False

    def execute(name, args):
        nonlocal violation
        started = time.perf_counter()
        if name == "update_shipment":
            approved = decision["fields"]
            patch = clean_fields(args)
            if not decision["can_update"] or any(key not in approved or value != approved[key] for key, value in patch.items()):
                violation = True
                raise ValidationError("本轮没有授权这些需求修改；请保留已保存信息。")
            result = update(working, patch)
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
            result = retrieve(str(args.get("query", "")))
            citations.extend(result)
        else:
            raise ValidationError("该工具不在可执行列表。")
        trace.append({"tool": name, "arguments": args, "duration_ms": round((time.perf_counter() - started) * 1000, 2), "result_status": result.get("status", "saved") if isinstance(result, dict) else "retrieved"})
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
        and bool(re.search(r"这箱|这个|这票|这件|这包|它|我的|寄|运|送到|多久", message))
    quote_requested = bool(QUOTE_INTENT.search(message)) and bool(saved_parcel or SHIPPING_TOPIC.search(message) or decision["fields"] or re.fullmatch(r"(?:多少[钱费用]?|费用是多少|报价|贵吗|便宜点吗|how much|quote|cost)[?？。.!！ ]*", message, re.I))
    # Warehouse and "can I ship X" questions follow the company's rules exactly, so the program answers them.
    rule_text = None if decision["can_update"] or quote_requested else _company_rule_reply(message, english, (working.get("fields") or {}).get("direction"), working.get("id"))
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
            force_tool = ("check_documents" if decision["intent"] == "documents" else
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
        if rule_text:
            text = rule_text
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
            text = (f"Document check: {len(result['issues'])} issues. Review the highlighted fields on Documents." if english else f"已核对单证，发现 {len(result['issues'])} 项待处理信息。请到单证页查看对应字段和货品行。")
        elif decision["can_update"] or quote_requested:
            result = execute("estimate_rates", {})
            text = _quote_text(result, english, ("Got it. " if english else "好的，") if decision["can_update"] else "")
        elif CHANGE.search(message) and not NEGATED.search(message) and not QUESTION.search(message):
            text = ("Which parcel detail would you like to change, and what should the new value be?" if english else "你想改哪一项、改成什么？可以直接说，比如“把重量改成8kg”。")
        else:
            text = _local_conversation(message, working, english)
            if not text and SHIPPING_TOPIC.search(message):
                docs = execute("search_rules", {"query": message})
                text = "\n\n".join((doc.get("text_en", doc["text"]) if english else doc["text"]) + " [" + doc["id"] + "]" for doc in docs[:2]) if docs else None
            if not text:
                connection_required = not use_model
                text = ("I can't answer that one yet. Try asking another way, or tap “Talk to an agent” to ask a person." if english else "这个问题我暂时答不上来。可以换个说法再问，或者点“转人工”问客服。") if not use_model else ("The AI assistant could not connect just now. Try again in a moment, or tap “Talk to an agent”." if english else "AI 暂时没连上，请稍后再试，或者点“转人工”问客服。")
    if decision["intent"] == "scenario":
        # Explicit invariant even if a future tool or model branch changes incidental state.
        for key in ["fields", "quote", "checks", "selected_service", "tracking"]:
            if key in original:
                working[key] = deepcopy(original[key])
            else:
                working.pop(key, None)
    changes = [{"field": key, "label": FIELD_LABELS.get(key, key), "before": original["fields"].get(key), "after": working["fields"].get(key)} for key in sorted(original["fields"].keys() | working["fields"].keys()) if original["fields"].get(key) != working["fields"].get(key)]
    unique = {doc["id"]: doc for doc in citations}
    answer = {"role": "assistant", "text": text, "mode": mode, "intent": decision["intent"], "changes": changes, "scenario": scenario, "trace": trace, "citations": list(unique.values()), "connection_required": connection_required, "model_error": model_error}
    working.setdefault("messages", []).extend([{"role": "user", "text": message}, answer])
    working["messages"] = working["messages"][-80:]
    task.clear()
    task.update(working)
    return {key: answer[key] for key in ["text", "mode", "intent", "changes", "scenario", "trace", "citations"]} | {"model_error": model_error}
