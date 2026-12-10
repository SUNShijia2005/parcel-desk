"""Parcel Desk: dependency-free local application. Run: python3 app.py"""
import argparse
import csv
import io
import json
import mimetypes
from pathlib import Path
import threading
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import urlsplit,parse_qs

CODE=Path(__file__).resolve().parent
ROOT=CODE.parent  # the repository root: data/, results/, var/ and .env.local
from parcel.config import load_local_config,model_settings,save_model_settings
CONFIG_PATH=ROOT/".env.local"
load_local_config(CONFIG_PATH)

from parcel.goods_en import suggested_items
from parcel.domain import shipment_status,company_weights,quote,document_check,shipment_check,company_steps,company_kind,document_html,summary_html,select_service,task_progress,billable_weight,ValidationError,RATES
from parcel.assistant import chat,update
from parcel.address import parse as parse_address
from parcel.regions import public_data as region_data,resolve_destination
from parcel import handoff
from parcel import payment
from parcel.sea import SEA
from parcel import sea as sea_lines,us_air as us_air_lines,air as home_lines
from parcel import eta
from parcel.us_air import US_AIR
from parcel.air import AIR
from parcel.knowledge import retrieve,DOCS
from parcel.storage import Store,TaskNotFound
from parcel.tracking import track,SAMPLE,configured as tracking_configured
from parcel.model import configured as model_configured

LOCK=threading.RLock()
STORE=None
RATE_COUNT=sum(len(service["rates"])*len(service["rates"][0]["zones"]) for service in RATES["services"])
PAGES={"/","/shipping","/tracking","/documents","/checklist","/help","/project"}
STATIC={"/agent":"agent.html","/agent.js":"agent.js","/app.js":"app.js","/drafts.js":"drafts.js","/style.css":"style.css","/dm-sans.ttf":"dm-sans.ttf",
        "/world-land.svg":"world-land.svg","/france-land.svg":"france-land.svg","/pacific-globe.svg":"pacific-globe.svg"}
HELP=json.loads((ROOT/"data/parcel/help.json").read_text())
REGIONS=region_data()
CSV_TEMPLATES={"invoice":"description,quantity,unit_price,hs_code\nCotton T-shirt,2,25,\n",
               "packing":"description,quantity\nCotton T-shirt,2\n"}


def payment_row(task):
    """What the warehouse needs to weigh one prepaid shipment."""
    f=task.get("fields") or {}
    route=" → ".join(str(x) for x in [f.get("origin_province"),f.get("destination_city") or f.get("destination_state")] if x)
    return {"id":task["id"],"route":route,"goods":f.get("goods"),"inbound_tracking":f.get("inbound_tracking"),
            "declared":{k:f.get(k) for k in ["weight_kg","length_cm","width_cm","height_cm"]},"payment":task.get("payment"),"updated_at":task.get("updated_at"),
            "kind":company_kind(task),"timeline":eta.timeline(task),"next_stage":eta.next_staff_stage(task)}


# A line's current name by its code: names saved with older shipments (for example before a line was renamed)
# are shown as the line is called now.
LINE_NAMES={c["code"]:(c["zh"],c["en"]) for c in SEA["channels"]+us_air_lines.US_AIR["channels"]+home_lines.AIR["channels"]}


def current_line(selected):
    if not isinstance(selected,dict) or selected.get("service") not in LINE_NAMES: return selected
    zh,en=LINE_NAMES[selected["service"]]
    return {**selected,"name":zh,"name_en":en}


def public_task(task):
    result=dict(task)
    result["selected_service"]=current_line(task.get("selected_service"))
    result.setdefault("is_demo",False)
    result["progress"]=task_progress(task)
    # Delivery windows count from today, so a saved quote gets fresh ones every time it is shown.
    if task.get("quote"):
        result["quote"]=json.loads(json.dumps(task["quote"]))
        for key,kind,by_air in [("sea","sea",False),("us_air","sea",True),("air","air",False)]:
            if result["quote"].get(key): eta.add_windows(result["quote"][key],kind,by_air)
        # A quote saved earlier keeps its prices; the goods rules it shows are always the current ones (with English).
        for key,rules in [("sea",SEA["goods"]),("us_air",us_air_lines.US_AIR["goods"])]:
            if isinstance(result["quote"].get(key),dict) and "goods_rules" in result["quote"][key]: result["quote"][key]["goods_rules"]=rules
    result["status"]=shipment_status(task)
    if company_kind(task):
        result["company_steps"]=company_steps(task)
        # The journey with its real and estimated dates, once there is a chosen line to plan it from.
        if (task.get("selected_service") or {}).get("service"): result["timeline"]=eta.timeline(task)
    # Item lines made from the contents: the starting item list, and the "use shipment contents" button.
    result["suggested_items"]=suggested_items((task.get("fields") or {}).get("goods"))
    return result


def import_csv(fields,text,kind):
    """Merge CSV quantities into the item list by description, keeping the existing row order.

    Rows present in only one document get quantity 0 for the other, so the document
    check reports the mismatch instead of silently copying a value.
    """
    if kind not in {"invoice","packing"}: raise ValidationError("导入类型无效。")
    if not isinstance(text,str) or len(text)>100000: raise ValidationError("CSV 文件过大。")
    reader=csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    columns=reader.fieldnames or []
    if len(set(columns))!=len(columns): raise ValidationError("CSV 列名不能重复。")
    if not {"description","quantity"}.issubset(columns):
        raise ValidationError("CSV 需要 description、quantity 列；发票还需要 unit_price 列。")
    if kind=="invoice" and "unit_price" not in columns: raise ValidationError("发票 CSV 缺少 unit_price 列。")
    rows=list(reader)
    if not rows or len(rows)>100: raise ValidationError("CSV 需要 1–100 行货品。")
    incoming={}
    for row in rows:
        # Extra cells appear under the key None; missing cells appear as None values.
        if None in row or None in row.values(): raise ValidationError("CSV 数据列数与表头不一致。")
        name=row["description"].strip(); key=name.casefold()
        if not name or key in incoming: raise ValidationError("CSV 货品描述不能为空或重复，请先合并同名货品。")
        incoming[key]=row
    old_rows=[r for r in (fields.get("items") or []) if isinstance(r,dict)]
    old_keys=[str(r.get("description") or "").strip().casefold() for r in old_rows]
    named=[k for k in old_keys if k]
    if len(set(named))!=len(named): raise ValidationError("现有明细含同名货品，请先合并后再导入 CSV。")
    own="quantity" if kind=="invoice" else "packing_quantity"
    items=[]
    for key,old in zip(old_keys,old_rows):
        item=dict(old); row=incoming.pop(key,None) if key else None
        if row:
            item["description"]=row["description"].strip()
            item[own]=row["quantity"]
            if kind=="invoice": item["unit_price"]=row["unit_price"]; item["hs_code"]=row.get("hs_code") or item.get("hs_code") or ""
        elif key: item[own]=0
        items.append(item)
    for row in incoming.values():
        item={"description":row["description"].strip(),own:row["quantity"]}
        if kind=="invoice": item.update(unit_price=row["unit_price"],hs_code=row.get("hs_code") or "")
        items.append(item)
    return items


class Handler(BaseHTTPRequestHandler):
    server_version="ParcelDesk/0.1"
    def log_message(self,format,*args):
        pass

    def send(self,data,status=200,ctype="application/json; charset=utf-8",download=None):
        body=(json.dumps(data,ensure_ascii=False,allow_nan=False).encode() if ctype.startswith("application/json") else data.encode() if isinstance(data,str) else data)
        self.send_response(status)
        self.send_header("Content-Type",ctype); self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store"); self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        printable = urlsplit(self.path).path in {"/api/document", "/api/export/summary"} and ctype.startswith("text/html")
        ancestors = "'self'" if printable else "'none'"
        self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors "+ancestors+"; base-uri 'none'")
        if download: self.send_header("Content-Disposition",f'attachment; filename="{download}"')
        self.end_headers(); self.wfile.write(body)

    def valid_host(self):
        return self.headers.get("Host","") in {f"localhost:{self.server.server_port}",f"127.0.0.1:{self.server.server_port}"}

    def do_GET(self):
        try:
            if not self.valid_host(): return self.send({"error":"Invalid local host"},403)
            url=urlsplit(self.path); params=parse_qs(url.query); path=url.path
            if path=="/api/health":
                settings=model_settings()
                return self.send({"status":"ok","model_configured":model_configured(),"model":settings["model"],"api_style":settings["api_style"],
                                  "tracking_configured":tracking_configured(),"mode":"model" if model_configured() else "workflow",
                                  "rate_count":RATE_COUNT,"document_count":len(DOCS),"database":"local SQLite"})
            if path=="/api/model/settings": return self.send(model_settings())
            if path=="/api/tasks": return self.send({"tasks":[{**STORE.history_row(t),"status":shipment_status(t),"line":line_summary(t)} for t in STORE.recent(30)]})
            if path=="/api/track/sample": return self.send(track(SAMPLE))
            if path=="/api/task": return self.send(public_task(STORE.get(params.get("id",[""])[0])))
            if path=="/api/help": return self.send(HELP)
            if path=="/api/regions": return self.send(REGIONS)
            if path=="/api/prices":
                # The simulated company's price lists, for the rates table on the home page.
                return self.send({"sea":SEA["channels"],"sea_size_fee":SEA["size_surcharges"][0]["fee"],"air":US_AIR["channels"],
                                  "home":AIR["channels"],"home_box_fee":AIR["box"]["fee"]})
            if path=="/api/agent/conversations":
                handoff.agent_seen()
                return self.send({"conversations":[{**handoff.summary(t),"messages":t.get("messages",[])[-60:],"fields":t.get("fields",{}),
                                                    "quote_status":(t.get("quote") or {}).get("status")} for t in STORE.handoffs()]})
            if path=="/api/agent/payments":
                # Prepaid shipments for the warehouse to weigh, and those weighed recently.
                return self.send({"shipments":[payment_row(t) for t in STORE.recent() if (t.get("payment") or {}).get("deposit")]})
            if path=="/api/sources": return self.send({"documents":DOCS,"rates_metadata":{k:v for k,v in RATES.items() if k!="services"}})
            if path=="/api/evaluation":
                p=ROOT/"results/evaluation.json"; comparison=ROOT/"results/model_comparison/summary.json"
                result=json.loads(p.read_text()) if p.exists() else {"status":"not_run","cases":[]}
                if comparison.exists(): result["model_comparison"]=json.loads(comparison.read_text())
                return self.send(result)
            if path=="/api/document":
                task=STORE.get(params.get("id",[""])[0]); kind=params.get("kind",["invoice"])[0]
                if kind not in {"invoice","packing"}: raise ValidationError("文件类型无效。")
                return self.send(document_html(task["fields"],kind),ctype="text/html; charset=utf-8")
            if path=="/api/export/task":
                return self.send(public_task(STORE.get(params.get("id",[""])[0])),download="parcel-task.json")
            if path=="/api/export/summary":
                task=STORE.get(params.get("id",[""])[0])
                return self.send(summary_html(task,english=params.get("lang",[""])[0]=="en"),ctype="text/html; charset=utf-8")
            if path=="/api/csv-template":
                kind=params.get("kind",["invoice"])[0]
                if kind not in CSV_TEMPLATES: raise ValidationError("模板类型无效。")
                return self.send(CSV_TEMPLATES[kind],ctype="text/csv; charset=utf-8",download=kind+"-template.csv")
            asset="index.html" if path in PAGES else STATIC.get(path)
            if asset:
                f=CODE/"static"/asset
                mime=mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                return self.send(f.read_bytes(),ctype=mime+("; charset=utf-8" if mime.startswith("text/") else ""))
            self.send({"error":"Not found"},404)
        except TaskNotFound: self.send({"error":"运输任务不存在。"},404)
        except (ValidationError,ValueError) as error: self.send({"error":str(error)},400)
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception: self.send({"error":"本地服务处理失败，请检查运行终端。"},500)

    def do_POST(self):
        try:
            if not self.valid_host(): return self.send({"error":"Invalid local host"},403)
            origin=self.headers.get("Origin")
            if origin and origin not in {f"http://localhost:{self.server.server_port}",f"http://127.0.0.1:{self.server.server_port}"}:
                return self.send({"error":"Cross-origin requests are not accepted"},403)
            if not self.headers.get("Content-Type","").startswith("application/json"): return self.send({"error":"JSON required"},415)
            length=int(self.headers.get("Content-Length","0"))
            if length<=0 or length>512000: return self.send({"error":"请求大小无效。"},413)
            body=json.loads(self.rfile.read(length))
            if not isinstance(body,dict): raise ValidationError("请求必须为对象。")
            path=urlsplit(self.path).path
            if path=="/api/model/settings":
                with LOCK:
                    return self.send(save_model_settings(CONFIG_PATH,body))
            if path=="/api/tasks": return self.send(public_task(STORE.create(demo=body.get("demo") is True)),201)
            if path=="/api/search": return self.send({"results":retrieve(body.get("query",""),body.get("method","hybrid"))})
            if path=="/api/weight":
                result=billable_weight(body.get("weight_kg"),body.get("length_cm"),body.get("width_cm"),body.get("height_cm"))
                result.pop("volumetric_exact")
                result["company"]=company_weights(body.get("weight_kg"),body.get("length_cm"),body.get("width_cm"),body.get("height_cm"))
                return self.send(result)
            if path=="/api/estimate":
                # Home-page calculator: prices every line for a weight and box size without creating a shipment.
                size={k:body.get(k) for k in ["weight_kg","length_cm","width_cm","height_cm"]}
                if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not 0<v<=1000 for v in size.values()):
                    raise ValidationError("请填写重量和长宽高，都要大于 0。")
                if body.get("direction")=="us_cn": return self.send({"home":eta.add_windows(home_lines.quote(size),"air")})
                # A ZIP in the chosen region and a typical item of the chosen class stand in for a real address and item list.
                zip_code={"east":"10001","central":"60601","west":"98101"}.get(body.get("zone"),"10001")
                goods="零食" if body.get("goods_kind")=="sensitive" else "衣服"
                fields={**size,"destination_zip":zip_code,"goods":goods}
                return self.send({"sea":eta.add_windows(sea_lines.quote(fields),"sea"),"air":eta.add_windows(us_air_lines.quote(fields),"sea",by_air=True)})
            if path=="/api/parse-address":
                kind=body.get("kind")
                if kind not in {"cn","us"}: raise ValidationError("地址类型应为 cn 或 us。")
                return self.send(parse_address(body.get("text"),kind))
            if path=="/api/destination":
                values=[body.get(k) for k in ["city","state","zip"]]
                if any(v is not None and (not isinstance(v,str) or len(v)>200) for v in values): raise ValidationError("目的地格式无效。")
                return self.send(resolve_destination(*values))
            if path=="/api/agent/weigh":
                with LOCK:
                    task=STORE.get(body.get("id",""))
                    payment.weigh(task,body.get("weight_kg"),body.get("length_cm"),body.get("width_cm"),body.get("height_cm"))
                    STORE.save(task)  # version unchanged: the customer's form edits never conflict with the warehouse
                    return self.send({"shipment":payment_row(task)})
            if path=="/api/agent/ship":
                # Staff record each step of the journey after the payment is settled: shipped, arrived, (cleared), out for delivery, delivered.
                with LOCK:
                    task=STORE.get(body.get("id",""))
                    eta.advance(task,body.get("stage"))
                    STORE.save(task)
                    return self.send({"shipment":payment_row(task)})
            if path in {"/api/agent/reply","/api/agent/close"}:
                text=body.get("text"); agent=body.get("agent") or "客服"
                if not isinstance(agent,str) or len(agent)>30: raise ValidationError("客服名字太长。")
                with LOCK:
                    task=STORE.get(body.get("id",""))
                    if path=="/api/agent/reply":
                        if not isinstance(text,str) or not text.strip() or len(text)>4000: raise ValidationError("请输入 1–4000 字的回复。")
                        handoff.agent_reply(task,text.strip(),agent.strip() or "客服")
                    else: handoff.close(task,"agent")
                    task["messages"]=task["messages"][-80:]
                    STORE.save(task)  # version unchanged: the customer's form edits never conflict with chat
                    handoff.agent_seen()
                    return self.send({"conversation":{**handoff.summary(task),"messages":task["messages"][-60:]}})
            if path not in {"/api/task","/api/chat","/api/quote","/api/documents/check","/api/track","/api/import","/api/select","/api/unselect","/api/handoff/end","/api/pay"}: return self.send({"error":"Not found"},404)
            with LOCK:
                task=STORE.get(body.get("id",""))
                if body.get("version")!=task["version"]: return self.send({"error":"任务已在其他请求中更新，请刷新后重试。","task":public_task(task)},409)
                if "fields" in body: update(task,body["fields"])
                output={}
                if path=="/api/chat":
                    # The page the customer asks from is context for this turn only; it is never stored.
                    task["_page"]=body.get("page") if body.get("page") in {"rates","documents","summary","tracking"} else None
                    # The customer's other shipments, so "where is my order from last week?" can be answered.
                    task["_orders"]=order_rows(task["id"])
                    try: output=chat(task,body.get("message",""))
                    finally: task.pop("_page",None); task.pop("_orders",None)
                elif path=="/api/quote": task["quote"]=quote(task["fields"])
                elif path=="/api/documents/check": task["checks"]=shipment_check(task)
                elif path=="/api/track": task["tracking"]=track(body.get("number",""),body.get("allow_live") is True)
                elif path=="/api/import": update(task,{"items":import_csv(task["fields"],body.get("text",""),body.get("kind"))})
                elif path=="/api/select": output=select_service(task,body.get("service"))
                elif path=="/api/unselect":
                    # Taking a shipment out of the cart cancels the chosen line; it stays in the order list.
                    if task.get("payment"): raise ValidationError("这单已经付款，不能移出购物车。")
                    task["selected_service"]=None
                elif path=="/api/handoff/end": handoff.close(task,"customer")
                elif path=="/api/pay":
                    output=(payment.pay_balance if body.get("kind")=="balance" else payment.pay_deposit)(task,body.get("method"))
                task["version"]+=1; STORE.save(task)
                self.send({"task":public_task(task),"output":output})
        except TaskNotFound: self.send({"error":"运输任务不存在。"},404)
        except (ValidationError,ValueError,TypeError) as error: self.send({"error":str(error)},400)
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception: self.send({"error":"本地服务处理失败，请检查配置和输入。"},500)


def line_summary(task):
    """The chosen line and the amount for the cart and the order list: the final charge once weighed,
    the prepaid amount once paid, otherwise the estimate shown when the line was chosen."""
    selected=current_line(task.get("selected_service")) or {}
    if not selected.get("service"): return None
    pay=task.get("payment") or {}
    weighed,deposit=pay.get("weighed") or {},pay.get("deposit") or {}
    amount=weighed.get("total") if weighed.get("total") is not None else deposit.get("amount") if deposit.get("amount") is not None else selected.get("known_subtotal")
    return {"service":selected.get("service"),"kind":selected.get("kind"),"name":selected.get("name"),"name_en":selected.get("name_en"),
            "amount":amount,"amount_kind":"final" if weighed.get("total") is not None else "prepaid" if deposit.get("amount") is not None else "estimate",
            "paid":bool(deposit)}


def order_rows(exclude):
    """Other shipments with a chosen company line, newest first, for the assistant."""
    rows=[]
    for other in STORE.recent(30):
        selected=(other.get("selected_service") or {}).get("service")
        if other["id"]==exclude or other.get("is_demo") or not selected or selected in {"IE","IP","IPE"}: continue
        f=other.get("fields") or {}
        sides=[f.get("origin_province"),f.get("destination_city") or f.get("destination_zip")]
        if f.get("direction")=="us_cn": sides.reverse()
        label=" · ".join(str(x) for x in [f.get("goods")," → ".join(str(s) for s in sides if s)] if x)
        status=shipment_status(other)
        rows.append({"label":label or "寄件","status_zh":status["zh"],"status_en":status["en"],"eta_from":status.get("eta_from"),
                     "eta_to":status.get("eta_to"),"delivered":status.get("delivered")})
    return rows


def main():
    global STORE
    parser=argparse.ArgumentParser(); parser.add_argument("--port",type=int,default=8765); parser.add_argument("--database",type=Path,default=ROOT/"var/parcel.sqlite3")
    args=parser.parse_args(); STORE=Store(args.database)
    server=ThreadingHTTPServer(("127.0.0.1",args.port),Handler)
    print(f"Parcel Desk ready: http://127.0.0.1:{args.port}",flush=True)
    print("Mode: "+("model + tools" if model_configured() else "local workflow + tools"),flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()


if __name__=="__main__": main()
