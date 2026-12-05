"""Split a pasted address (e.g. copied from Taobao or a US order page) into form fields.

Rules only, no outside service: phone numbers, postcodes and place names are recognised with
regular expressions and the local region list. The result is a suggestion the user reviews.
"""
import re
from .regions import find_province, find_state, find_city, state_for_zip, resolve_destination, STATES, state_label

CN_LABELS = re.compile(r"(?:收货人|收件人|寄件人|发件人|联系人|姓名|名字|手机号码|手机号|手机|联系电话|电话|固话|所在地区|所在地|地区|省市区|详细地址|收货地址|地址|邮政编码|邮编)\s*[:：]?")
CN_PHONE = re.compile(r"(?<!\d)(?:\+?86[\s-]?)?(1[3-9]\d[\s-]?\d{4}[\s-]?\d{4})(?!\d)|(?<!\d)(0\d{2,3}-?\d{7,8})(?!\d)")
CN_POSTCODE = re.compile(r"(?<!\d)(\d{6})(?!\d)")
ADDRESS_WORDS = re.compile(r"[省市区县旗镇乡村路街道巷弄号楼栋幢室单元座层园苑府城庄厦里坊院]|\d")
US_LABELS = re.compile(r"(?i)\b(?:name|recipient|consignee|ship to|phone|tel|mobile|address(?: line \d)?|zip(?: code)?|postal code)\s*[:：]|(?:收件人|收货人|姓名|电话|手机|地址|邮编)\s*[:：]?")
US_PHONE = re.compile(r"(?<![\d-])(?:\+?1[\s.-]?)?\(?(\d{3})\)?[\s.-]?(\d{3})[\s.-]?(\d{4})(?![\d-])")
US_ZIP = re.compile(r"(?<![\d-])(\d{5}(?:-\d{4})?)(?![\d-])")
US_COUNTRY = re.compile(r"(?i)\b(?:united states(?: of america)?|u\.s\.a\.?|usa)\b|美国")
UNIT = re.compile(r"(?i)^(?:apt|apartment|unit|suite|ste|fl|floor|rm|room|bldg|building|#)\b\.?\s*\S*")
STREET = re.compile(r"(?i)^\d+[a-z]?\s+\S|\b(?:st|street|ave|avenue|rd|road|blvd|boulevard|dr|drive|ln|lane|way|ct|court|pl|place|pkwy|parkway|hwy|highway|ter|terrace|cir|circle|sq|square|po box)\b\.?")


def _w(zh, en):
    return {"zh": zh, "en": en}


def _cn_chunks(text):
    return [c for c in re.split(r"[\n\r\t,，;；|/、]+|\s+", text) if c.strip()]


EMAIL_IN_TEXT = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _take_email(raw):
    """An email in a pasted address, and the text without it (so it is not read as part of the name or street)."""
    found = EMAIL_IN_TEXT.search(raw)
    if not found: return None, raw
    return found.group(0), (raw[:found.start()] + " " + raw[found.end():]).strip()


def parse_cn(text):
    """Chinese sender address → name, phone, province, city, district, detail, postcode."""
    raw = str(text or "")[:1000]
    email, raw = _take_email(raw)
    warnings = []
    phone = None
    found = CN_PHONE.search(raw)
    if found:
        phone = re.sub(r"[\s-]", "", found.group(1)) if found.group(1) else found.group(2)
        raw = raw[:found.start()] + " " + raw[found.end():]
    postcode = None
    found = CN_POSTCODE.search(raw)
    if found:
        postcode = found.group(1)
        raw = raw[:found.start()] + " " + raw[found.end():]
    raw = CN_LABELS.sub(" ", raw)
    name, parts = None, []
    for chunk in _cn_chunks(raw):
        chunk = chunk.strip()
        looks_like_name = (re.fullmatch(r"[一-龥·]{2,5}", chunk) or re.fullmatch(r"[A-Za-z][A-Za-z.' -]{1,30}", chunk)) \
            and not ADDRESS_WORDS.search(chunk) and not find_province(chunk)
        if looks_like_name and not name:
            name = chunk
        else:
            parts.append(chunk)
    address = ""
    for part in parts:
        if address and re.search(r"[A-Za-z0-9]$", address) and re.match(r"[A-Za-z0-9]", part):
            address += " "
        address += part
    province = find_province(address)
    city = district = None
    detail = address
    if province:
        rest = address[address.find(province["matched"]):] if province["matched"] in address else address
        if province["matched"] in rest:
            rest = rest[len(province["matched"]):] if rest.startswith(province["matched"]) else rest
        municipality = province["province"] in {"北京", "上海", "天津", "重庆"}
        if municipality:
            city = province["province"] + "市"
            rest = re.sub(r"^" + province["province"] + r"市?", "", rest)
        elif province["city"]:
            city = province["city"] + "市"
            rest = re.sub(r"^" + province["city"] + r"市?", "", rest)
        else:
            match = re.match(r"([一-龥]{2,9}?(?:自治州|地区|盟|市))", rest)
            if match:
                city, rest = match.group(1), rest[match.end():]
        match = re.match(r"([一-龥]{1,8}?(?:新区|区|县|旗|市))", rest)
        if match:
            district, rest = match.group(1), rest[match.end():]
        detail = rest.strip()
    else:
        warnings.append(_w("没认出省份，请检查起运地。", "Province not recognised; check the origin."))
    if not phone: warnings.append(_w("没找到手机号。", "No phone number found."))
    if not name: warnings.append(_w("没找到姓名。", "No name found."))
    region = "".join(x for x in [province["full"] if province else None,
                                 None if province and province["province"] in {"北京", "上海", "天津", "重庆"} else city,
                                 district] if x)
    full_address = region + detail if province else address
    return {"kind": "cn", "name": name, "phone": phone, "email": email, "province": province["province"] if province else None,
            "province_en": province["en"] if province else None, "city": city, "district": district,
            "detail": detail or None, "postcode": postcode, "address": full_address or None,
            "origin": (province["province"] + (" " + city.rstrip("市") if city and province["province"] + "市" != city else "")) if province else None,
            "excluded": bool(province and province["excluded"]), "warnings": warnings}


def _strip_state(chunk):
    """('Los Angeles', 'CA') from 'Los Angeles CA' / 'Los Angeles, California'; None when no state."""
    chunk = chunk.strip()
    match = re.search(r"(?:^|\s)([A-Z]{2})\.?$", chunk)
    if match and match.group(1) in STATES:
        return chunk[:match.start()].strip(" ,"), match.group(1)
    for row in STATES.values():
        for name in [row["name"]] + row["zh"]:
            if re.search(r"(?:^|\s)" + re.escape(name) + r"$", chunk, re.I) or (not name.isascii() and chunk.endswith(name)):
                return chunk[: len(chunk) - len(name)].strip(" ,"), row["code"]
    return None


def parse_us(text):
    """US recipient address → name, phone, street, city, state, ZIP (suggested from the city if absent)."""
    raw = str(text or "")[:1000]
    email, raw = _take_email(raw)
    warnings = []
    phone = None
    found = US_PHONE.search(raw)
    if found:
        phone = f"+1 {found.group(1)}-{found.group(2)}-{found.group(3)}"
        raw = raw[:found.start()] + " " + raw[found.end():]
    zip_code = None
    zips = list(US_ZIP.finditer(raw))
    if zips:
        found = zips[-1]
        zip_code = found.group(1)
        raw = raw[:found.start()] + " " + raw[found.end():]
    raw = US_COUNTRY.sub(" ", US_LABELS.sub("\n", raw))
    chunks = [c.strip(" .") for c in re.split(r"[\n\r,，;；]+", raw) if c.strip(" .")]
    if len(chunks) == 1:
        chunks = _split_one_line(chunks[0])
    state = city = street = name = None
    used = set()
    for index in range(len(chunks) - 1, -1, -1):
        stripped = _strip_state(chunks[index])
        if stripped:
            rest, state = stripped
            used.add(index)
            if rest:
                city = rest
            elif index > 0 and not STREET.search(chunks[index - 1]) and not UNIT.match(chunks[index - 1]):
                city = chunks[index - 1]
                used.add(index - 1)
            break
    for index, chunk in enumerate(chunks):
        if index in used: continue
        if street is None and STREET.search(chunk):
            street = chunk
            used.add(index)
        elif street is not None and UNIT.match(chunk):
            street += ", " + chunk
            used.add(index)
    if not city:
        for index, chunk in enumerate(chunks):
            if index not in used and find_city(chunk, state):
                city = chunk
                used.add(index)
                break
    for index, chunk in enumerate(chunks):
        if index not in used and not re.search(r"\d", chunk):
            name = chunk
            used.add(index)
            break
    leftovers = [chunks[i] for i in range(len(chunks)) if i not in used]
    if leftovers and street:
        street += ", " + ", ".join(leftovers)
    elif leftovers and not street:
        street = ", ".join(leftovers)
    if not state and zip_code:
        state = state_for_zip(zip_code)
    resolved = resolve_destination(city, state, zip_code)
    if resolved["city"] and resolved["city"] != city and city and find_city(city):
        city = resolved["city"]
    state = state or resolved["state"]
    suggestion = resolved["zip_suggestion"] if not zip_code else None
    if not zip_code:
        warnings.append(_w("地址里没有邮编" + (f"，可先用 {city} 的常见邮编 {suggestion} 估算，寄件前请查准。" if suggestion else "，请用 USPS 查询后补上。"),
                           "No ZIP code in the address" + (f"; {city}'s common ZIP {suggestion} works for an estimate, but check it before shipping." if suggestion else "; look it up on USPS.")))
    if not state: warnings.append(_w("没认出州。", "State not recognised."))
    if not street: warnings.append(_w("没认出街道地址。", "Street address not recognised."))
    if not name: warnings.append(_w("没找到收件人姓名。", "No recipient name found."))
    if resolved["conflict"]: warnings.append(_w(resolved["conflict"] + "。", "The ZIP code, state and city disagree; check them."))
    line2 = ", ".join(x for x in [city, " ".join(x for x in [state, zip_code or ""] if x)] if x)
    return {"kind": "us", "name": name, "phone": phone, "email": email, "street": street, "city": city, "state": state,
            "state_label": state_label(state) if state else None, "zip": zip_code, "zip_suggestion": suggestion,
            "zone": resolved["zone"], "conflict": resolved["conflict"],
            "address": ", ".join(x for x in [street, line2] if x) or None, "warnings": warnings}


def _split_one_line(text):
    """Best effort for 'John Smith 123 Main St Los Angeles CA': name | street | city state."""
    text = text.strip()
    tail = None
    match = re.search(r"\s([A-Z]{2})$", text)
    if match and match.group(1) in STATES:
        tail, text = match.group(1), text[:match.start()].strip()
    city_row = find_city(text, tail)
    city_text = None
    if city_row:
        for term in sorted([city_row["name"]] + city_row["aliases"], key=len, reverse=True):
            position = text.lower().rfind(term.lower())
            if position > 0:
                city_text, text = text[position:position + len(term)], text[:position].strip()
                break
    pieces = []
    number = re.search(r"\d", text)
    if number and number.start() > 0:
        pieces += [text[:number.start()].strip(), text[number.start():].strip()]
    elif text:
        pieces.append(text)
    if city_text or tail:
        pieces.append(" ".join(x for x in [city_text, tail] if x))
    return [p for p in pieces if p]


def parse(text, kind):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("请先粘贴一段地址。")
    if len(text) > 1000:
        raise ValueError("地址太长了，请只粘贴一个地址。")
    return parse_cn(text) if kind == "cn" else parse_us(text)
