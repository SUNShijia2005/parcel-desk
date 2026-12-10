"""Cached official example plus explicit opt-in live tracking."""
from datetime import datetime,timezone
import json
import os
from pathlib import Path
from urllib.request import Request
from urllib.error import HTTPError
import re
from .net import NETWORK_ERRORS, opener
from .domain import ValidationError
import sys

# What a customer sees when live tracking cannot run. The reason (missing key, HTTP status, Ship24's own message)
# is for whoever runs the site, so it goes to the server log instead.
UNAVAILABLE="暂时查不到物流信息，请稍后再试。"


def _unavailable(reason):
    print("[tracking] "+reason,file=sys.stderr,flush=True)
    return ValidationError(UNAVAILABLE)

ROOT=Path(__file__).resolve().parents[2]  # the repository root
SAMPLE="SHIP24_SAMPLE_DELIVERED_000"
# 20–22 digit numbers starting 92–95 follow the USPS barcode format that FedEx Ground Economy and
# UPS Mail Innovations also use; Ship24 cannot tell them apart and returns nothing until told where to
# look (checked 2026-11-27 with a real FedEx Ground Economy number: 0 events, then 7 with "fedex").
SHARED_USPS_FORMAT=re.compile(r"9[2-5]\d{18,20}")
SHARED_FORMAT_COURIERS=["fedex","us-post","ups-mail-innovations"]


def courier_hints(number):
    """Ship24 courier codes to try first for numbers it cannot place on its own (at most three)."""
    return SHARED_FORMAT_COURIERS if SHARED_USPS_FORMAT.fullmatch(number) else []


def key_path():
    candidates=[ROOT/"ship24_key.txt",ROOT.parent.parent/"ship24_key.txt"]
    return next((p for p in candidates if p.is_file()),None)


def read_key():
    """Environment variable first, then the ignored local key file."""
    key=os.environ.get("SHIP24_API_KEY","").strip()
    if not key:
        path=key_path()
        if path: key=path.read_text(encoding="utf-8-sig").strip()
    return "" if key=="PASTE_YOUR_SHIP24_API_KEY_HERE" else key


def configured():
    return bool(read_key())


def summarize(result,data_type,queried_at):
    rows=result.get("data",{}).get("trackings",[])
    if not rows: raise ValidationError("尚未取得物流事件。")
    t=rows[0]; shipment=t.get("shipment") or {}; tracker=t.get("tracker") or {}
    events=[{k:e.get(k) for k in ["status","statusMilestone","occurrenceDatetime","location"]} for e in t.get("events",[])]
    def event_time(event):
        try:
            value=datetime.fromisoformat((event.get("occurrenceDatetime") or "").replace("Z","+00:00"))
            return value.replace(tzinfo=value.tzinfo or timezone.utc).timestamp()
        except (ValueError,TypeError): return float("-inf")
    events.sort(key=event_time,reverse=True)
    delivery=shipment.get("delivery") or {}
    recipient=shipment.get("recipient") or {}
    couriers=tracker.get("courierCode") or sorted({e.get("courierCode") for e in t.get("events",[]) if e.get("courierCode")})
    return {"tracking_number":tracker.get("trackingNumber"),"status":shipment.get("statusMilestone"),"events":events,
            "couriers":couriers if isinstance(couriers,list) else [couriers],
            "origin_country":shipment.get("originCountryCode"),"destination_country":shipment.get("destinationCountryCode"),
            "destination_city":recipient.get("city"),"service":delivery.get("service"),
            "estimated_delivery":delivery.get("courierEstimatedDeliveryDate") or delivery.get("estimatedDeliveryDate"),
            "data_type":data_type,"queried_at":queried_at,"source_url":"https://docs.ship24.com/status"}


class _Ship24Error(Exception):
    def __init__(self,text,code=""):
        super().__init__(text); self.text=text; self.code=code


def _ship24(method,path,key,body=None):
    """One Ship24 call; a rejected request becomes _Ship24Error with Ship24's own error code and message."""
    req=Request("https://api.ship24.com/public/v1"+path,data=json.dumps(body).encode() if body is not None else None,
                headers={"Authorization":"Bearer "+key,"Content-Type":"application/json","Accept":"application/json"},method=method)
    try:
        with opener().open(req,timeout=60) as response: return json.load(response)
    except HTTPError as error:
        raw=(error.read() or b"")[:4000].decode("utf-8","replace")
        try: payload=json.loads(raw)
        except ValueError: payload={}
        payload=payload if isinstance(payload,dict) else {}
        first=(payload.get("errors") or [{}])[0] if isinstance(payload.get("errors"),list) else {}
        detail=payload.get("message") or (first.get("message","") if isinstance(first,dict) else "")
        code=(first.get("code","") if isinstance(first,dict) else "") or ("tracker_conflict" if "tracker_conflict" in raw else "")
        raise _Ship24Error("Ship24 查询未成功（HTTP "+str(error.code)+"）"+("："+str(detail)[:200] if detail else "")+"。",code)
    except NETWORK_ERRORS: raise _Ship24Error("物流服务暂时不可用，请稍后重试。")


def track(number=SAMPLE,allow_live=False):
    if not isinstance(number,str) or not re.fullmatch(r"[A-Za-z0-9_-]{5,100}",number): raise ValidationError("运单号格式无效。")
    if number==SAMPLE:
        d=json.loads((ROOT/"data/ship24/official_sample_delivered.json").read_text())
        return summarize(d["api_response"],"official_synthetic_sample",d["queried_at_utc"])
    if not allow_live: raise ValidationError("请在“追踪”页查询这个单号。")
    key=read_key()
    if not key: raise _unavailable("no Ship24 key is configured")
    if not key.isascii() or any(c.isspace() for c in key): raise _unavailable("the Ship24 key has spaces or non-ASCII characters")
    hints=courier_hints(number)
    try:
        data=_ship24("POST","/trackers/track",key,{"trackingNumber":number,**({"courierCode":hints} if hints else {})})
    except _Ship24Error as error:
        if error.code!="tracker_conflict": raise _unavailable(error.text)
        # Ship24 already tracks this number with other parameters (e.g. an earlier query without courier
        # codes); read those existing trackers instead of creating another one.
        try: data=_ship24("GET","/trackers/search/"+number+"/results",key)
        except _Ship24Error as again: raise _unavailable(again.text)
        rows=data.get("data",{}).get("trackings",[]) or []
        rows.sort(key=lambda row:len(row.get("events") or []),reverse=True)
        data={"data":{"trackings":rows}}
    return summarize(data,"live_api",datetime.now(timezone.utc).isoformat())
