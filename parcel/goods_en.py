"""Common goods in plain English, so item lists start in English. Anything unknown stays as typed."""
import re

GOODS_EN = [
    (r"T恤|t恤|短袖", "T-shirt"), (r"毛衣|针织", "Sweater"), (r"外套|夹克|羽绒服", "Jacket"), (r"裙", "Dress"), (r"裤", "Pants"),
    (r"袜", "Socks"), (r"帽", "Hat"), (r"围巾", "Scarf"), (r"内衣", "Underwear"), (r"衣服|衣物|服装|衣", "Clothing"), (r"鞋", "Shoes"),
    (r"面霜", "Face cream"), (r"口红", "Lipstick"), (r"面膜", "Face masks"), (r"护肤", "Skincare products"), (r"化妆", "Cosmetics"),
    (r"老干妈|辣椒酱", "Chili sauce"), (r"辣条", "Spicy snacks"), (r"月饼", "Mooncakes"), (r"饼干", "Biscuits"), (r"糖果|糖", "Candy"),
    (r"零食", "Snacks"), (r"茶", "Tea"), (r"咖啡", "Coffee"), (r"调料|调味", "Seasoning"), (r"奶粉", "Milk powder"),
    (r"书包|背包", "Backpack"), (r"书|绘本", "Books"), (r"文具|本子", "Stationery"), (r"玩具|乐高", "Toys"), (r"手机壳", "Phone case"),
    (r"手机", "Mobile phone"), (r"数据线", "USB cable"), (r"充电器", "Charger"), (r"耳机", "Headphones"), (r"保温杯", "Vacuum flask"),
    (r"杯", "Cup"), (r"餐具|碗|筷", "Tableware"), (r"厨具|锅", "Kitchenware"), (r"毛巾", "Towels"), (r"床单|被套|枕", "Bedding"),
    (r"首饰|项链|耳环", "Jewelry"), (r"包包|手提包|钱包", "Bag"),
]
GOODS_EN = [(re.compile(pattern, re.I), english) for pattern, english in GOODS_EN]
CN_DIGITS = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
COUNTERS = "件|个|瓶|双|本|包|盒|条|套|支|罐|袋|顶|副|只|张|台|片"
COUNT = re.compile(r"(\d+|[一两二三四五六七八九十])\s*(?:" + COUNTERS + r")")


def english_name(text):
    """The English name for a goods word, or None when it is not a common one."""
    return next((english for pattern, english in GOODS_EN if pattern.search(text)), None)


def split_goods(text):
    parts = re.split(r"[，,、；;/\n]+|还有|以及|(?<!和)和(?!服)|\band\b", str(text or ""), flags=re.I)
    return [p for p in (re.sub(r"^(?:还|也|再|另外)?(?:有)?(?:一点|一些|点|些)", "", part.strip()).strip() for part in parts) if p]


def count_of(text):
    match = COUNT.search(text)
    if not match: return None
    return int(match.group(1)) if match.group(1).isdigit() else CN_DIGITS[match.group(1)]


def suggested_items(goods):
    """Item lines made from the shipment's contents, e.g. 一瓶面霜 → Face cream × 1."""
    return [{"description": english_name(part) or part, "quantity": count_of(part), "unit_price": None} for part in split_goods(goods)]
