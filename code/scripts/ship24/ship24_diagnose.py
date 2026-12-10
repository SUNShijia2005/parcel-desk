"""Why does a real tracking number come back empty? Run on your own computer:

    python3 code/scripts/ship24/ship24_diagnose.py                      # courier codes only (no tracker, no quota)
    python3 code/scripts/ship24/ship24_diagnose.py NUMBER               # also track NUMBER once (uses quota)
    python3 code/scripts/ship24/ship24_diagnose.py NUMBER fedex us-post # track NUMBER, telling Ship24 which couriers to try

The key is read locally as the app does and is never printed.
"""
import json
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from parcel.net import opener
from parcel.tracking import read_key


def call(method, path, key, body=None):
    request = Request("https://api.ship24.com/public/v1" + path, method=method,
                      data=json.dumps(body).encode() if body is not None else None,
                      headers={"Authorization": "Bearer " + key, "Accept": "application/json", "Content-Type": "application/json"})
    with opener().open(request, timeout=70) as response:
        return json.load(response)


def main(args):
    key = read_key()
    if not key:
        print("没有找到 Ship24 Key（SHIP24_API_KEY 或 ship24_key.txt）。")
        return 2
    try:
        couriers = call("GET", "/couriers", key)["data"]["couriers"]
        wanted = [c for c in couriers if any(w in (c.get("courierName", "") + " " + c.get("courierCode", "")).lower() for w in ("fedex", "usps", "us-post", "ups"))]
        print("Ship24 快递代号（与 FedEx / USPS / UPS 有关）：")
        for c in wanted[:25]:
            print(f"  {c.get('courierCode')}: {c.get('courierName')}")
        if not args:
            return 0
        number, codes = args[0].replace(" ", ""), args[1:]
        body = {"trackingNumber": number, **({"courierCode": codes} if codes else {})}
        print(f"\n查询 {number}" + (f"，指定快递：{', '.join(codes)}" if codes else "（不指定快递）") + " …")
        rows = call("POST", "/trackers/track", key, body).get("data", {}).get("trackings", [])
        if not rows:
            print("Ship24 没有返回 trackings。")
            return 1
        row = rows[0]
        tracker, shipment, events = row.get("tracker") or {}, row.get("shipment") or {}, row.get("events") or []
        print("Ship24 认定的快递：", tracker.get("courierCode") or "（未写）")
        print("状态：", shipment.get("statusMilestone"), "| 物流记录条数：", len(events))
        for e in events[:5]:
            print("  ", e.get("occurrenceDatetime"), "|", e.get("courierCode"), "|", e.get("location"), "|", e.get("status"))
        return 0
    except HTTPError as error:
        print("Ship24 返回 HTTP", error.code, error.read()[:300].decode("utf-8", "replace"))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
