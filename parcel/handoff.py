"""Hand a chat over to a human agent, who answers from the staff console (/agent).

While a handoff is open, customer messages go to the agent queue instead of the AI. Agent replies and
closing do not change the task version, so they never make the customer's form edits conflict.
"""
from datetime import datetime, timezone
import time

OPEN = {"waiting", "active"}
END_REQUEST = r"回到\s*AI|结束人工|退出人工|不用人工了|\b(?:back to (?:the )?(?:ai|assistant)|end (?:the )?chat with (?:the )?agent)\b"
_last_agent_seen = 0.0
AGENT_ONLINE_SECONDS = 45


def now():
    return datetime.now(timezone.utc).isoformat()


def agent_seen():
    """Called whenever the staff console polls; it counts as an agent being online."""
    global _last_agent_seen
    _last_agent_seen = time.monotonic()


def agent_online():
    return _last_agent_seen and time.monotonic() - _last_agent_seen < AGENT_ONLINE_SECONDS


def is_open(task):
    return (task.get("handoff") or {}).get("status") in OPEN


def _system(task, zh, en):
    task.setdefault("messages", []).append({"role": "system", "text": zh, "text_en": en, "at": now()})


def request(task, english=False):
    """Open (or keep) a handoff and tell the customer what happens next."""
    if is_open(task):
        return
    online = agent_online()
    task["handoff"] = {"status": "waiting", "requested_at": now(), "updated_at": now(), "agent": None, "agent_unread": 0}
    if online:
        _system(task, "已为你转接人工客服，请稍候…", "Connecting you to a person. Please wait…")
    else:
        _system(task, "已为你转接人工客服。现在客服不在线，可以先把问题和电话或微信留在这里，客服上线后会在这里回复你。",
                "You're in the queue for a person. No one is online right now; leave your question and a phone number or WeChat here and an agent will reply in this chat.")


def customer_message(task, text):
    task.setdefault("messages", []).append({"role": "user", "text": text, "at": now()})
    handoff = task["handoff"]
    handoff["updated_at"] = now()
    handoff["agent_unread"] = handoff.get("agent_unread", 0) + 1


def agent_reply(task, text, agent):
    if not is_open(task):
        raise ValueError("这段对话没有在等人工客服，或已经结束。")
    handoff = task["handoff"]
    handoff.update(status="active", agent=agent, updated_at=now(), agent_unread=0)
    task.setdefault("messages", []).append({"role": "agent", "agent": agent, "text": text, "at": now()})


def close(task, by="customer"):
    if not is_open(task):
        return
    task["handoff"].update(status="closed", closed_at=now(), closed_by=by, updated_at=now(), agent_unread=0)
    if by == "agent":
        _system(task, "人工客服已结束这次对话，之后由 AI 助手继续为你解答。", "The agent ended the chat; the AI assistant will take it from here.")
    else:
        _system(task, "已结束人工客服，回到 AI 助手。", "Chat with the agent ended; you're back with the AI assistant.")


def summary(task):
    """One row for the staff console's list."""
    fields = task.get("fields") or {}
    handoff = task.get("handoff") or {}
    us_side = fields.get("destination_city") or fields.get("destination_state")
    sides = [fields.get("origin_province"), us_side]
    route = " → ".join(x for x in (sides[::-1] if fields.get("direction") == "us_cn" else sides) if x)
    last = next((m for m in reversed(task.get("messages", [])) if m.get("role") in {"user", "agent"}), None)
    return {"id": task["id"], "status": handoff.get("status"), "agent": handoff.get("agent"),
            "requested_at": handoff.get("requested_at"), "updated_at": handoff.get("updated_at"),
            "agent_unread": handoff.get("agent_unread", 0), "route": route, "goods": fields.get("goods"),
            "weight_kg": fields.get("weight_kg"), "last_text": (last or {}).get("text", "")[:120],
            "last_role": (last or {}).get("role")}
