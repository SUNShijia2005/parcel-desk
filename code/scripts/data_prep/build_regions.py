"""Write data/parcel/regions.json: place names used to recognise origins, destinations and pasted addresses.

Run: python3 code/scripts/data_prep/build_regions.py
Sources: administrative names of mainland China (provinces and major cities); USPS state codes and
3-digit ZIP prefix ranges; one central ZIP code per listed US city, offered only as a suggestion to check.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # the repository root

# name, full name, English, major cities
CN = [
    ("北京", "北京市", "Beijing", []), ("天津", "天津市", "Tianjin", []), ("上海", "上海市", "Shanghai", []),
    ("重庆", "重庆市", "Chongqing", []),
    ("河北", "河北省", "Hebei", ["石家庄", "唐山", "保定", "廊坊", "秦皇岛", "邯郸", "沧州"]),
    ("山西", "山西省", "Shanxi", ["太原", "大同"]),
    ("内蒙古", "内蒙古自治区", "Inner Mongolia", ["呼和浩特", "包头", "鄂尔多斯"]),
    ("辽宁", "辽宁省", "Liaoning", ["沈阳", "大连", "鞍山"]),
    ("吉林", "吉林省", "Jilin", ["长春"]),
    ("黑龙江", "黑龙江省", "Heilongjiang", ["哈尔滨", "大庆"]),
    ("江苏", "江苏省", "Jiangsu", ["南京", "苏州", "无锡", "常州", "南通", "徐州", "扬州", "昆山"]),
    ("浙江", "浙江省", "Zhejiang", ["杭州", "宁波", "温州", "绍兴", "嘉兴", "金华", "义乌", "台州", "湖州"]),
    ("安徽", "安徽省", "Anhui", ["合肥", "芜湖"]),
    ("福建", "福建省", "Fujian", ["福州", "厦门", "泉州"]),
    ("江西", "江西省", "Jiangxi", ["南昌", "赣州"]),
    ("山东", "山东省", "Shandong", ["济南", "青岛", "烟台", "潍坊", "临沂"]),
    ("河南", "河南省", "Henan", ["郑州", "洛阳"]),
    ("湖北", "湖北省", "Hubei", ["武汉", "宜昌", "襄阳"]),
    ("湖南", "湖南省", "Hunan", ["长沙", "株洲"]),
    ("广东", "广东省", "Guangdong", ["广州", "深圳", "东莞", "佛山", "珠海", "中山", "汕头", "惠州"]),
    ("广西", "广西壮族自治区", "Guangxi", ["南宁", "桂林", "柳州"]),
    ("海南", "海南省", "Hainan", ["海口", "三亚"]),
    ("四川", "四川省", "Sichuan", ["成都", "绵阳"]),
    ("贵州", "贵州省", "Guizhou", ["贵阳"]),
    ("云南", "云南省", "Yunnan", ["昆明", "大理"]),
    ("西藏", "西藏自治区", "Tibet", ["拉萨"]),
    ("陕西", "陕西省", "Shaanxi", ["西安", "咸阳"]),
    ("甘肃", "甘肃省", "Gansu", ["兰州"]),
    ("青海", "青海省", "Qinghai", ["西宁"]),
    ("宁夏", "宁夏回族自治区", "Ningxia", ["银川"]),
    ("新疆", "新疆维吾尔自治区", "Xinjiang", ["乌鲁木齐"]),
]

# code, English, Chinese names, 3-digit ZIP prefix ranges
US = [
    ("AL", "Alabama", ["阿拉巴马"], [(350, 369)]), ("AK", "Alaska", ["阿拉斯加"], [(995, 999)]),
    ("AZ", "Arizona", ["亚利桑那"], [(850, 865)]), ("AR", "Arkansas", ["阿肯色"], [(716, 729)]),
    ("CA", "California", ["加州", "加利福尼亚"], [(900, 961)]), ("CO", "Colorado", ["科罗拉多"], [(800, 816)]),
    ("CT", "Connecticut", ["康涅狄格"], [(60, 69)]), ("DE", "Delaware", ["特拉华"], [(197, 199)]),
    ("DC", "District of Columbia", ["华盛顿特区", "哥伦比亚特区"], [(200, 205)]),
    ("FL", "Florida", ["佛罗里达"], [(320, 349)]), ("GA", "Georgia", ["佐治亚"], [(300, 319), (398, 399)]),
    ("HI", "Hawaii", ["夏威夷"], [(967, 968)]), ("ID", "Idaho", ["爱达荷"], [(832, 838)]),
    ("IL", "Illinois", ["伊利诺伊"], [(600, 629)]), ("IN", "Indiana", ["印第安纳"], [(460, 479)]),
    ("IA", "Iowa", ["艾奥瓦", "爱荷华"], [(500, 528)]), ("KS", "Kansas", ["堪萨斯"], [(660, 679)]),
    ("KY", "Kentucky", ["肯塔基"], [(400, 427)]), ("LA", "Louisiana", ["路易斯安那"], [(700, 714)]),
    ("ME", "Maine", ["缅因"], [(39, 49)]), ("MD", "Maryland", ["马里兰"], [(206, 219)]),
    ("MA", "Massachusetts", ["麻省", "马萨诸塞"], [(10, 27)]), ("MI", "Michigan", ["密歇根"], [(480, 499)]),
    ("MN", "Minnesota", ["明尼苏达"], [(550, 567)]), ("MS", "Mississippi", ["密西西比"], [(386, 397)]),
    ("MO", "Missouri", ["密苏里"], [(630, 658)]), ("MT", "Montana", ["蒙大拿"], [(590, 599)]),
    ("NE", "Nebraska", ["内布拉斯加"], [(680, 693)]), ("NV", "Nevada", ["内华达"], [(889, 898)]),
    ("NH", "New Hampshire", ["新罕布什尔"], [(30, 38)]), ("NJ", "New Jersey", ["新泽西"], [(70, 89)]),
    ("NM", "New Mexico", ["新墨西哥"], [(870, 884)]), ("NY", "New York", ["纽约州"], [(100, 149), (5, 5)]),
    ("NC", "North Carolina", ["北卡罗来纳", "北卡"], [(270, 289)]), ("ND", "North Dakota", ["北达科他"], [(580, 588)]),
    ("OH", "Ohio", ["俄亥俄"], [(430, 459)]), ("OK", "Oklahoma", ["俄克拉何马", "俄克拉荷马"], [(730, 749)]),
    ("OR", "Oregon", ["俄勒冈"], [(970, 979)]), ("PA", "Pennsylvania", ["宾州", "宾夕法尼亚"], [(150, 196)]),
    ("RI", "Rhode Island", ["罗得岛", "罗德岛"], [(28, 29)]), ("SC", "South Carolina", ["南卡罗来纳", "南卡"], [(290, 299)]),
    ("SD", "South Dakota", ["南达科他"], [(570, 577)]), ("TN", "Tennessee", ["田纳西"], [(370, 385)]),
    ("TX", "Texas", ["德州", "得克萨斯", "德克萨斯"], [(750, 799), (885, 885)]), ("UT", "Utah", ["犹他"], [(840, 847)]),
    ("VT", "Vermont", ["佛蒙特"], [(50, 59)]), ("VA", "Virginia", ["弗吉尼亚"], [(220, 246), (201, 201)]),
    ("WA", "Washington", ["华盛顿州"], [(980, 994)]), ("WV", "West Virginia", ["西弗吉尼亚"], [(247, 268)]),
    ("WI", "Wisconsin", ["威斯康星"], [(530, 549)]), ("WY", "Wyoming", ["怀俄明"], [(820, 831)]),
]
WEST = {"CO", "ID", "UT", "AZ", "NV", "CA", "OR", "WA"}

# English name, Chinese names / aliases, state, central ZIP (a suggestion only)
CITIES = [
    ("New York", ["纽约", "纽约市", "NYC", "Manhattan", "曼哈顿"], "NY", "10001"),
    ("Brooklyn", ["布鲁克林"], "NY", "11201"), ("Queens", ["皇后区"], "NY", "11101"),
    ("Flushing", ["法拉盛"], "NY", "11354"), ("Bronx", ["布朗克斯"], "NY", "10451"),
    ("Staten Island", ["史泰登岛"], "NY", "10301"), ("Long Island City", ["长岛市"], "NY", "11101"),
    ("Buffalo", ["布法罗"], "NY", "14202"), ("Rochester", ["罗切斯特"], "NY", "14604"),
    ("Albany", ["奥尔巴尼"], "NY", "12207"), ("Ithaca", ["伊萨卡"], "NY", "14850"), ("Syracuse", ["雪城"], "NY", "13202"),
    ("Los Angeles", ["洛杉矶", "LA"], "CA", "90012"), ("San Francisco", ["旧金山", "三藩市", "SF"], "CA", "94102"),
    ("San Diego", ["圣地亚哥"], "CA", "92101"), ("San Jose", ["圣何塞"], "CA", "95113"),
    ("Oakland", ["奥克兰"], "CA", "94612"), ("Berkeley", ["伯克利"], "CA", "94704"),
    ("Palo Alto", ["帕洛阿尔托"], "CA", "94301"), ("Mountain View", ["山景城"], "CA", "94041"),
    ("Sunnyvale", ["森尼韦尔"], "CA", "94086"), ("Cupertino", ["库比蒂诺"], "CA", "95014"),
    ("Santa Clara", ["圣克拉拉"], "CA", "95050"), ("Fremont", ["弗里蒙特"], "CA", "94538"),
    ("Irvine", ["尔湾"], "CA", "92614"), ("Pasadena", ["帕萨迪纳"], "CA", "91101"),
    ("Arcadia", ["阿凯迪亚"], "CA", "91006"), ("Alhambra", ["阿罕布拉"], "CA", "91801"),
    ("Long Beach", ["长滩"], "CA", "90802"), ("Santa Monica", ["圣莫尼卡"], "CA", "90401"),
    ("Torrance", ["托伦斯"], "CA", "90503"), ("Anaheim", ["阿纳海姆"], "CA", "92805"),
    ("Riverside", ["河滨"], "CA", "92501"), ("Sacramento", ["萨克拉门托"], "CA", "95814"),
    ("Fresno", ["弗雷斯诺"], "CA", "93721"),
    ("Seattle", ["西雅图"], "WA", "98101"), ("Bellevue", ["贝尔维尤"], "WA", "98004"),
    ("Redmond", ["雷德蒙德"], "WA", "98052"), ("Spokane", ["斯波坎"], "WA", "99201"),
    ("Portland", ["波特兰"], "OR", "97204"), ("Las Vegas", ["拉斯维加斯"], "NV", "89101"),
    ("Reno", ["里诺"], "NV", "89501"), ("Phoenix", ["凤凰城"], "AZ", "85004"), ("Tucson", ["图森"], "AZ", "85701"),
    ("Denver", ["丹佛"], "CO", "80202"), ("Salt Lake City", ["盐湖城"], "UT", "84101"), ("Boise", ["博伊西"], "ID", "83702"),
    ("Chicago", ["芝加哥"], "IL", "60601"), ("Boston", ["波士顿"], "MA", "02108"),
    ("Cambridge", ["剑桥"], "MA", "02139"), ("Houston", ["休斯顿", "休斯敦"], "TX", "77002"),
    ("Dallas", ["达拉斯"], "TX", "75201"), ("Austin", ["奥斯汀"], "TX", "78701"),
    ("San Antonio", ["圣安东尼奥"], "TX", "78205"), ("Fort Worth", ["沃斯堡"], "TX", "76102"),
    ("El Paso", ["埃尔帕索"], "TX", "79901"), ("Miami", ["迈阿密"], "FL", "33131"),
    ("Orlando", ["奥兰多"], "FL", "32801"), ("Tampa", ["坦帕"], "FL", "33602"), ("Atlanta", ["亚特兰大"], "GA", "30303"),
    ("Philadelphia", ["费城"], "PA", "19103"), ("Pittsburgh", ["匹兹堡"], "PA", "15222"),
    ("Washington", ["华盛顿", "华盛顿特区"], "DC", "20001"), ("Baltimore", ["巴尔的摩"], "MD", "21202"),
    ("Richmond", ["里士满"], "VA", "23219"), ("Charlotte", ["夏洛特"], "NC", "28202"),
    ("Raleigh", ["罗利"], "NC", "27601"), ("Durham", ["达勒姆"], "NC", "27701"),
    ("Nashville", ["纳什维尔"], "TN", "37203"), ("Memphis", ["孟菲斯"], "TN", "38103"),
    ("Detroit", ["底特律"], "MI", "48226"), ("Ann Arbor", ["安娜堡"], "MI", "48104"),
    ("Minneapolis", ["明尼阿波利斯"], "MN", "55401"), ("Columbus", ["哥伦布"], "OH", "43215"),
    ("Cleveland", ["克利夫兰"], "OH", "44114"), ("Cincinnati", ["辛辛那提"], "OH", "45202"),
    ("Indianapolis", ["印第安纳波利斯"], "IN", "46204"), ("Milwaukee", ["密尔沃基"], "WI", "53202"),
    ("Madison", ["麦迪逊"], "WI", "53703"), ("St. Louis", ["圣路易斯"], "MO", "63101"),
    ("Kansas City", ["堪萨斯城"], "MO", "64106"), ("New Orleans", ["新奥尔良"], "LA", "70112"),
    ("Oklahoma City", ["俄克拉何马城"], "OK", "73102"), ("Omaha", ["奥马哈"], "NE", "68102"),
    ("Albuquerque", ["阿尔伯克基"], "NM", "87102"), ("Louisville", ["路易斯维尔"], "KY", "40202"),
    ("Honolulu", ["檀香山", "火奴鲁鲁"], "HI", "96813"), ("Anchorage", ["安克雷奇"], "AK", "99501"),
    ("Jersey City", ["泽西城"], "NJ", "07302"), ("Newark", ["纽瓦克"], "NJ", "07102"),
    ("Princeton", ["普林斯顿"], "NJ", "08540"), ("New Haven", ["纽黑文"], "CT", "06510"),
    ("Providence", ["普罗维登斯"], "RI", "02903"),
]


def main():
    data = {
        "note": "Place names for recognising origins, destinations and pasted addresses. ZIP prefix ranges follow USPS 3-digit prefixes; a city's zip is one central ZIP code, offered only as a suggestion. Zone 1 follows the FedEx 2026 zone chart (eight western states).",
        "cn_provinces": [{"name": n, "full": f, "en": e, "cities": c} for n, f, e, c in CN],
        "us_states": [{"code": c, "name": n, "zh": z, "zip_prefixes": [list(r) for r in rs], "zone": "1" if c in WEST else "2"} for c, n, z, rs in US],
        "us_cities": [{"name": n, "aliases": a, "state": s, "zip": z} for n, a, s, z in CITIES],
    }
    path = ROOT / "data/parcel/regions.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    print("Wrote", path, len(CN), "provinces,", len(US), "states,", len(CITIES), "cities")


if __name__ == "__main__":
    main()
