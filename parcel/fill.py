"""Fill the recipient and items page from what the customer types in chat (no model needed).

Only values that are in the customer's own message are written: an address the address parser
recognises, item lines with a count or a price, and courier numbers next to the word 单号."""
import re

from . import address
from .goods_en import COUNT, suggested_items

# Luggage home is declared in RMB: 30元, 30块, ¥30.
PRICE_CNY = re.compile(r"(?:¥|￥|RMB\s*|CNY\s*)(\d+(?:\.\d{1,2})?)|(\d+(?:\.\d{1,2})?)\s*(?:元|块|人民币|rmb\b|cny\b)", re.I)
PRICE = re.compile(r"(?:US\s*\$|\$)\s*(\d+(?:\.\d{1,2})?)|(\d+(?:\.\d{1,2})?)\s*(?:美元|美金|刀|usd\b|dollars?\b)", re.I)
FILLER = re.compile(r"再加|加上|另外|还要|每[件个瓶双本包盒条套支罐袋顶副只张台片]?|单价|价值|一共|总共|大概|左右|差不多|我有|我要寄|要寄|寄|有|是|的|各|"
                    r"\b(?:each|at|for|per|apiece|a piece|worth|valued|costing|about|around|i have|i'm sending|plus|and|also|pcs?|pieces?|units?)\b|@|[:：=（）()]", re.I)
STREET_WORD = re.compile(r"\b(?:st|street|ave|avenue|rd|road|blvd|boulevard|dr|drive|ln|lane|way|ct|court|pl|place|pkwy|hwy|ter|cir|sq)\b\.?", re.I)
# English counts: "2 T-shirts", "T-shirts x2", "2 x T-shirt" (a number right before or after the item's words, not a price).
EN_COUNT = re.compile(r"(?:^|\s)(\d{1,3})\s*(?:x|×)?\s*(?=[A-Za-z])|(?<=[A-Za-z])\s*(?:x|×)\s*(\d{1,3})\b", re.I)
TRACKING_WORDS = re.compile(r"单号|快递号|运单|tracking", re.I)
TRACKING = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{1,4}\d{8,20}|\d{12,20})(?![A-Za-z0-9])")
NAME_LABEL = re.compile(r"(?:收件人|收货人|寄件人|名字|姓名|name)\s*(?:是|叫|为|:|：)?\s*([A-Za-z][A-Za-z .'-]{1,58}[A-Za-z.])", re.I)
SEGMENTS = re.compile(r"[，,；;。\n]+|还有|以及|(?<!和)和(?!服)")


# Who the US party is: the recipient for parcels to the US, the pickup sender for luggage home.
# "收件人改成 Wang Lei", "the recipient is Li Hua", "change the recipient to Li Hua" all name the US party.
US_LABEL = {"recipient": re.compile(r"(?:收件人|收货人|名字|姓名|\brecipient)(?:'s name)?\s*(?:name\s*)?(?:是|叫|为|改成|改为|换成|更正为|:|：|\bis\b|\bto\b|should be|will be)?\s*([A-Za-z][A-Za-z .'-]{1,58}[A-Za-z.])", re.I),
            "sender": re.compile(r"(?:寄件人|取件人|发件人|名字|姓名|\bsender|\bmy name)(?:'s name)?\s*(?:name\s*)?(?:是|叫|为|改成|改为|换成|更正为|:|：|\bis\b|\bto\b|should be|will be)?\s*([A-Za-z][A-Za-z .'-]{1,58}[A-Za-z.])", re.I)}


def _us_party(task, message, role="recipient"):
    """A US name, phone and street address in the message; a labelled name and a phone on their own also count."""
    label = US_LABEL[role]
    # A full stop or other Chinese punctuation ends the sentence; it is not part of the address.
    message = re.sub(r"[。！？；]+", " ", message).strip()
    # "Li Hua. Address: …": a full stop before the next capitalised part separates fields like a comma.
    message = re.sub(r"\.\s+(?=[A-Z])", ", ", message)
    if not (address.STREET.search(message) and address.US_ZIP.search(message)):
        # "收件人叫 Li Hua，电话 213-555-0100": the address can come in a later message.
        labelled = label.search(message)
        phone = address.US_PHONE.search(message) if not address.CN_PHONE.search(message) else None
        if not (labelled or phone and re.search(r"电话|手机|号码|phone|tel|mobile", message, re.I)): return {}
        parsed = address.parse(message, "us") if phone else {}
        out = {}
        if labelled and not address.STREET.search(labelled.group(1)): out["name"] = labelled.group(1).strip()
        if parsed.get("phone"): out["phone"] = parsed["phone"]
        return out
    # Label words ("address 123 Main St", "phone 213-…") are not part of the address.
    parsed = address.parse(re.sub(r"\b(?:address|addr|phone|tel|telephone|mobile|cell)\b\s*(?:is|:)?\s*", "", message, flags=re.I), "us")
    if not parsed.get("address") or not parsed.get("street"): return {}
    # "地址是 123 Main St, ..." : the words before the house number are not part of the address.
    out = {"address": re.sub(r"^[^A-Za-z0-9]+", "", parsed["address"])}
    labelled = label.search(message)
    name = labelled.group(1).strip() if labelled else re.sub(r"^[^A-Za-z]+", "", parsed.get("name") or "").strip()
    if name and re.fullmatch(r"[A-Za-z][A-Za-z .'-]{1,59}", name) and not address.STREET.search(name): out["name"] = name
    if parsed.get("phone"): out["phone"] = parsed["phone"]
    return out


def _cn_party(message):
    """A Chinese name, phone and address (the China-side party of a FedEx shipment)."""
    if not address.CN_PHONE.search(message): return {}
    parsed = address.parse(message, "cn")
    if not parsed.get("address"): return {}
    return {key: parsed[key] for key in ("name", "phone", "address") if parsed.get(key)}


def _item_lines(message, price_pattern=PRICE):
    rows = []
    for segment in SEGMENTS.split(message):
        price = price_pattern.search(segment)
        count = COUNT.search(segment)
        if not count and not STREET_WORD.search(segment) and not address.US_PHONE.search(segment):
            # In English the count stands before the item; leave the price's own digits out of the search.
            english = EN_COUNT.search(segment.replace(price.group(0), " ") if price else segment)
            count = english
        if not (count or price) or address.US_ZIP.search(segment) and not price: continue
        name = segment
        for match in (count, price):
            if match: name = name.replace(match.group(0), " ")
        name = re.sub(r"\s+", " ", FILLER.sub(" ", name)).strip(" ,.-")
        if TRACKING_WORDS.search(segment) or len(name) > 40: continue
        if not name:
            # "保温杯2个，每个15刀": a price (or count) on its own belongs to the item just before it.
            if rows and price and rows[-1]["unit_price"] is None: rows[-1]["unit_price"] = float(price.group(1) or price.group(2))
            elif rows and count and rows[-1]["quantity"] is None: rows[-1]["quantity"] = _count_value(count)
            continue
        rows.append({"description": name,
                     "quantity": _count_value(count) if count else None,
                     "unit_price": float(price.group(1) or price.group(2)) if price else None})
    return rows


def _count_value(match):
    value = next(g for g in match.groups() if g)
    return int(value) if value.isdigit() else COUNT_DIGITS[value]


COUNT_DIGITS = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _merge_items(existing, lines):
    items = [dict(row) for row in existing]
    for line in lines:
        same = next((row for row in items if str(row.get("description") or "").lower() == line["description"].lower()), None)
        if not same:
            same = next((row for row in items if not row.get("description")), None)
            if same is None: same = {}; items.append(same)
            same["description"] = line["description"]
        for key in ("quantity", "unit_price"):
            if line[key] is not None: same[key] = line[key]
    return [row for row in items if row.get("description")]


def document_fill(message, task, kind):
    """A field patch for the documents page, plus what was filled, or None when nothing applies.

    kind is the company's line ("sea", "air") or None for a FedEx invoice."""
    sea_mode = kind == "sea"
    fields = task.get("fields") or {}
    us_cn = fields.get("direction") == "us_cn"
    patch = {}
    us_party = "sender" if us_cn else "recipient"
    for key, value in _us_party(task, message, us_party).items():
        patch[us_party + "_" + key] = value
    if kind == "air" or not patch:  # the China-side party: the sender for parcels to the US, the recipient for luggage home
        cn_party = "recipient" if us_cn else "sender"
        for key, value in _cn_party(message).items():
            patch[cn_party + "_" + key] = value
    if sea_mode and TRACKING_WORDS.search(message):
        numbers = [n for n in TRACKING.findall(message) if not address.US_ZIP.fullmatch(n)]
        if numbers:
            known = [n for n in re.split(r"[\s,，、;；/]+", str(fields.get("inbound_tracking") or "")) if n]
            patch["inbound_tracking"] = ", ".join(dict.fromkeys(known + numbers))
    lines = _item_lines(message, PRICE_CNY if kind == "air" else PRICE)
    if lines:
        base = fields.get("items") or [{key: row[key] for key in ("description", "quantity", "unit_price")} for row in suggested_items(fields.get("goods"))]
        merged = _merge_items(base, lines)
        # The starting row made from the contents ("Cotton clothing", no count or price) gives way once the
        # customer lists their own items.
        starting = {row["description"] for row in suggested_items(fields.get("goods"))}
        listed = {line["description"] for line in lines}
        patch["items"] = [row for row in merged if not (row.get("description") in starting and row.get("description") not in listed
                                                        and row.get("quantity") is None and row.get("unit_price") is None)] or merged
    patch = {key: value for key, value in patch.items() if fields.get(key) != value}
    if not patch: return None
    # The page shows an item list made from the contents; save it too, so the check sees what the customer sees.
    if "items" not in patch and not fields.get("items") and fields.get("goods"):
        patch["items"] = [{key: row[key] for key in ("description", "quantity", "unit_price")} for row in suggested_items(fields.get("goods"))]
    return {"patch": patch, "item_lines": lines}
