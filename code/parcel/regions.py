"""Place-name lookups: Chinese provinces and cities, US states, cities and ZIP prefixes.

Everything is local (data/parcel/regions.json); no address service is called. A city's ZIP code is
only a central code offered as a suggestion, never treated as the recipient's confirmed ZIP.
"""
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]  # the repository root
DATA = json.loads((ROOT / "data/parcel/regions.json").read_text())
PROVINCES = DATA["cn_provinces"]
STATES = {row["code"]: row for row in DATA["us_states"]}
CITIES = DATA["us_cities"]
WEST_STATES = {code for code, row in STATES.items() if row["zone"] == "1"}
# Origins priced from FedEx's separate Guangdong/Fujian export table (data/parcel/rates_south.json).
# The flag keeps its historical name "excluded" in API results.
EXCLUDED_ORIGINS = {"广东", "福建"}
ZIP_RE = re.compile(r"^\d{5}(?:-\d{4})?$")
# FedEx 2026 zone 1: these 5-digit ranges (eight western states). Every other US ZIP is zone 2.
WEST_ZIP_RANGES = [(80000, 81699, "CO"), (83200, 83999, "ID"), (84000, 84799, "UT"), (85000, 86599, "AZ"),
                   (89000, 89899, "NV"), (90000, 96699, "CA"), (97000, 97999, "OR"), (98000, 99499, "WA")]
# Cities whose name alone is unambiguous enough to flag a state or ZIP that contradicts it.
STRICT_CITIES = {"New York", "Brooklyn", "Queens", "Flushing", "Bronx", "Manhattan", "Los Angeles",
                 "San Francisco", "Seattle", "San Diego", "Chicago", "Las Vegas", "Honolulu", "Houston"}


def _key(text):
    return re.sub(r"[\s,.\-·]+", " ", str(text or "").strip().lower()).strip()


CITY_PINYIN = {
    "深圳": "Shenzhen", "广州": "Guangzhou", "东莞": "Dongguan", "佛山": "Foshan", "珠海": "Zhuhai", "中山": "Zhongshan",
    "汕头": "Shantou", "惠州": "Huizhou", "厦门": "Xiamen", "福州": "Fuzhou", "泉州": "Quanzhou", "杭州": "Hangzhou",
    "宁波": "Ningbo", "温州": "Wenzhou", "金华": "Jinhua", "苏州": "Suzhou", "南京": "Nanjing", "无锡": "Wuxi",
    "常州": "Changzhou", "青岛": "Qingdao", "济南": "Jinan", "成都": "Chengdu", "武汉": "Wuhan", "长沙": "Changsha",
    "郑州": "Zhengzhou", "西安": "Xi'an", "合肥": "Hefei", "昆明": "Kunming", "沈阳": "Shenyang", "大连": "Dalian",
    "哈尔滨": "Harbin", "南昌": "Nanchang", "南宁": "Nanning", "贵阳": "Guiyang", "石家庄": "Shijiazhuang", "太原": "Taiyuan",
    "唐山": "Tangshan", "保定": "Baoding", "廊坊": "Langfang", "秦皇岛": "Qinhuangdao", "邯郸": "Handan", "沧州": "Cangzhou",
    "大同": "Datong", "呼和浩特": "Hohhot", "包头": "Baotou", "鄂尔多斯": "Ordos", "鞍山": "Anshan", "长春": "Changchun",
    "大庆": "Daqing", "南通": "Nantong", "徐州": "Xuzhou", "扬州": "Yangzhou", "昆山": "Kunshan", "绍兴": "Shaoxing",
    "嘉兴": "Jiaxing", "义乌": "Yiwu", "台州": "Taizhou", "湖州": "Huzhou", "芜湖": "Wuhu", "赣州": "Ganzhou",
    "烟台": "Yantai", "潍坊": "Weifang", "临沂": "Linyi", "洛阳": "Luoyang", "宜昌": "Yichang", "襄阳": "Xiangyang",
    "株洲": "Zhuzhou", "桂林": "Guilin", "柳州": "Liuzhou", "海口": "Haikou", "三亚": "Sanya", "绵阳": "Mianyang",
    "大理": "Dali", "拉萨": "Lhasa", "咸阳": "Xianyang", "兰州": "Lanzhou", "西宁": "Xining", "银川": "Yinchuan",
    "乌鲁木齐": "Urumqi",
}


def _province_terms():
    terms = []
    for row in PROVINCES:
        for term in [row["full"], row["name"], row["en"]]:
            terms.append((term, row, None))
        for city in row["cities"]:
            terms.append((city + "市", row, city))
            terms.append((city, row, city))
    # Pinyin for common origin cities: people (and the chat assistant) write "Shenzhen" as often as 深圳.
    by_city = {city: row for row in PROVINCES for city in row["cities"]}
    for city, pinyin in CITY_PINYIN.items():
        if city in by_city:
            terms.append((pinyin, by_city[city], city))
    # Longest first so 内蒙古自治区 wins over 内蒙古, 苏州市 over 苏州.
    return sorted(terms, key=lambda t: -len(t[0]))


PROVINCE_TERMS = _province_terms()


def find_province(text):
    """Find the first Chinese province (or major city) named in text.

    Returns {"province", "full", "en", "city", "matched", "excluded"} or None.
    """
    raw = str(text or "")
    lowered = raw.lower()
    best = None
    for term, row, city in PROVINCE_TERMS:
        if re.fullmatch(r"[A-Za-z ]+", term):
            found = re.search(r"\b" + re.escape(term.lower()) + r"\b", lowered)
            start = found.start() if found else -1
        else:
            start = raw.find(term)
        if start < 0: continue
        if best is None or start < best[0]:
            best = (start, term, row, city)
    if not best: return None
    _, term, row, city = best
    return {"province": row["name"], "full": row["full"], "en": row["en"], "city": city,
            "matched": term, "excluded": row["name"] in EXCLUDED_ORIGINS}


def state_for_zip(zip_code):
    """State code for a ZIP code's 3-digit prefix, or None (unknown, military or malformed)."""
    zip_code = str(zip_code or "").strip()
    if not ZIP_RE.match(zip_code): return None
    prefix = int(zip_code[:3])
    for code, row in STATES.items():
        if any(lo <= prefix <= hi for lo, hi in row["zip_prefixes"]):
            return code
    return None


def _state_terms():
    terms = []
    for code, row in STATES.items():
        terms.append((row["name"].lower(), code))
        for name in row["zh"]:
            terms.append((name, code))
            if name.endswith("州") and len(name) > 2: terms.append((name[:-1], code))
            elif not name.endswith(("州", "区")): terms.append((name + "州", code))
    return sorted(terms, key=lambda t: -len(t[0]))


STATE_TERMS = _state_terms()


def find_state(text, allow_code=True):
    """Return a state code named in text (code, English or Chinese name), or None."""
    raw = str(text or "").strip()
    if not raw: return None
    if allow_code and re.fullmatch(r"[A-Za-z]{2}", raw) and raw.upper() in STATES:
        return raw.upper()
    lowered = raw.lower()
    for term, code in STATE_TERMS:
        if re.fullmatch(r"[a-z .]+", term):
            if re.search(r"\b" + re.escape(term) + r"\b", lowered): return code
        elif term in raw:
            return code
    return None


def _city_terms():
    terms = []
    for row in CITIES:
        for term in [row["name"]] + row["aliases"]:
            terms.append((term, row))
    return sorted(terms, key=lambda t: -len(t[0]))


CITY_TERMS = _city_terms()


def find_city(text, state=None):
    """Return the first listed US city named in text (optionally within a state), or None."""
    raw = str(text or "")
    lowered = raw.lower()
    hits = []
    for term, row in CITY_TERMS:
        if state and row["state"] != state: continue
        if re.fullmatch(r"[A-Za-z .]+", term):
            # Short codes (LA, SF, NYC) only count in upper case, so "la" in a street name does not.
            if len(term) <= 3:
                found = re.search(r"\b" + re.escape(term) + r"\b", raw)
            else:
                found = re.search(r"\b" + re.escape(term.lower()) + r"\b", lowered)
            if found: hits.append((found.start(), -len(term), row))
        elif term in raw:
            hits.append((raw.find(term), -len(term), row))
    if not hits: return None
    hits.sort(key=lambda h: (h[0], h[1]))
    return hits[0][2]


def zone_for(zip_code=None, state=None):
    """FedEx 2026 zone for a ZIP (preferred) or a state; None when neither is known."""
    zip_code = str(zip_code or "").strip()
    if ZIP_RE.match(zip_code):
        value = int(zip_code[:5])
        return "1" if any(lo <= value <= hi for lo, hi, _ in WEST_ZIP_RANGES) else "2"
    code = (state or "").upper()
    return STATES[code]["zone"] if code in STATES else None


def state_label(code):
    row = STATES.get((code or "").upper())
    return f"{row['zh'][0]} {row['code']}" if row else (code or "")


def resolve_destination(city=None, state=None, zip_code=None):
    """Combine whatever the user typed into one destination.

    Returns {"state", "city", "zone", "basis", "zip_suggestion", "conflict", "recognized"}. "basis" says
    what the zone came from ("zip", "state" or "city"); "conflict" explains parts that disagree.
    """
    typed_state = find_state(state) if state else None
    city_text = str(city or "").strip() or None
    city_row = None
    if city_text:
        city_row = find_city(city_text, typed_state) if typed_state else None
        if not city_row:
            candidate = find_city(city_text)
            # With a state given, another state's same-named city only counts when the name is unambiguous.
            if candidate and (not typed_state or candidate["name"] in STRICT_CITIES):
                city_row = candidate
        if not typed_state and not city_row:
            typed_state = find_state(city_text, allow_code=False)
    zip_code = str(zip_code or "").strip() or None
    zip_state = state_for_zip(zip_code)
    conflict = None
    if zip_state and typed_state and zip_state != typed_state:
        conflict = f"邮编 {zip_code} 属于 {state_label(zip_state)}，和填写的 {state_label(typed_state)} 对不上"
    elif city_row and typed_state and city_row["state"] != typed_state:
        conflict = f"{city_row['name']} 在 {state_label(city_row['state'])}，和填写的 {state_label(typed_state)} 对不上"
    elif city_row and zip_state and city_row["state"] != zip_state:
        if city_row["name"] in STRICT_CITIES:
            conflict = f"邮编 {zip_code} 属于 {state_label(zip_state)}，不在 {city_row['name']}"
        else:
            city_row = None  # a smaller same-named city elsewhere; trust the ZIP
    final_state = zip_state or typed_state or (city_row["state"] if city_row else None)
    if zip_state: basis = "zip"
    elif zip_code and ZIP_RE.match(zip_code): basis = "zip"
    elif typed_state and (state or not city_row): basis = "state"
    elif city_row: basis = "city"
    else: basis = None
    suggestion = city_row["zip"] if city_row and not zip_code and city_row["state"] == final_state else None
    return {"state": final_state, "city": city_row["name"] if city_row else city_text,
            "zone": zone_for(zip_code, final_state), "basis": basis, "zip_suggestion": suggestion,
            "conflict": conflict, "recognized": bool(final_state or (zip_code and ZIP_RE.match(zip_code))),
            "city_is_state": bool(city_text and not city_row and find_state(city_text, allow_code=False) and not state)}


def public_data():
    """Compact lists for the browser's suggestions."""
    return {
        "provinces": [{"name": p["name"], "full": p["full"], "en": p["en"], "cities": p["cities"],
                       "pinyin": {c: CITY_PINYIN[c] for c in p["cities"] if c in CITY_PINYIN},
                       "excluded": p["name"] in EXCLUDED_ORIGINS} for p in PROVINCES],
        "states": [{"code": s["code"], "name": s["name"], "zh": s["zh"][0], "zone": s["zone"],
                    "zip_prefixes": s["zip_prefixes"]} for s in STATES.values()],
        "cities": [{"name": c["name"], "zh": c["aliases"][0] if c["aliases"] else "", "aliases": c["aliases"],
                    "state": c["state"], "zip": c["zip"]} for c in CITIES],
    }
