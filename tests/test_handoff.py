"""Handing a chat to a person: customer side through chat, agent side through the staff console API."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import app
from parcel import handoff
from parcel.assistant import chat
from parcel.storage import Store


def empty_task():
    return {"id": "t", "version": 0, "fields": {}, "messages": [], "quote": None, "checks": None, "tracking": None, "selected_service": None}


class HandoffChatTests(unittest.TestCase):
    def setUp(self):
        handoff._last_agent_seen = 0.0

    def test_request_opens_handoff_without_the_model(self):
        task = empty_task()
        with patch("parcel.model.configured", return_value=True), patch("parcel.model.respond", side_effect=AssertionError("model called")):
            reply = chat(task, "转人工")
            self.assertEqual((reply["mode"], task["handoff"]["status"]), ("human", "waiting"))
            self.assertEqual([m["role"] for m in task["messages"]], ["user", "system"])
            self.assertIn("不在线", task["messages"][-1]["text"])  # nobody has opened the console
            chat(task, "我想问食品能不能寄，电话 13800000000")
        self.assertEqual(task["messages"][-1]["role"], "user")
        self.assertEqual(task["handoff"]["agent_unread"], 1)

    def test_online_agent_changes_the_waiting_message(self):
        handoff.agent_seen()
        task = empty_task()
        chat(task, "人工客服")
        self.assertEqual(task["messages"][-1]["text"], "已为你转接人工客服，请稍候…")

    def test_agent_reply_and_back_to_ai(self):
        task = empty_task()
        chat(task, "转人工")
        handoff.agent_reply(task, "你好，我来帮你看一下这票包裹", "小王")
        self.assertEqual((task["handoff"]["status"], task["messages"][-1]["agent"]), ("active", "小王"))
        chat(task, "回到AI助手")
        self.assertEqual(task["handoff"]["status"], "closed")
        with self.assertRaises(ValueError):
            handoff.agent_reply(task, "还在吗", "小王")
        reply = chat(task, "你好")
        self.assertEqual(reply["mode"], "workflow")  # the AI side answers again


class HandoffHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(); cls.previous = app.STORE
        app.STORE = Store(Path(cls.temp.name) / "handoff.sqlite3")
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True); cls.thread.start()
        cls.base = "http://127.0.0.1:" + str(cls.server.server_port)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join()
        app.STORE = cls.previous; cls.temp.cleanup()

    def request(self, path, body=None, raw=False):
        headers = {"Content-Type": "application/json", "Host": "127.0.0.1:" + str(self.server.server_port)}
        response = urlopen(Request(self.base + path, data=json.dumps(body).encode() if body is not None else None, headers=headers), timeout=5)
        return response.read() if raw else json.load(response)

    def test_full_handoff_round_trip(self):
        self.assertIn(b"agent.js", self.request("/agent", raw=True))
        task = self.request("/api/tasks", {})
        task = self.request("/api/chat", {"id": task["id"], "version": task["version"], "message": "转人工"})["task"]
        self.assertEqual(task["handoff"]["status"], "waiting")
        rows = self.request("/api/agent/conversations")["conversations"]
        self.assertEqual([r["id"] for r in rows], [task["id"]])
        reply = self.request("/api/agent/reply", {"id": task["id"], "text": "你好，我是小王", "agent": "小王"})["conversation"]
        self.assertEqual((reply["status"], reply["agent"]), ("active", "小王"))
        # The agent's reply does not bump the version, so the customer's next save still goes through.
        saved = self.request("/api/task", {"id": task["id"], "version": task["version"], "fields": {"goods": "Books"}})["task"]
        self.assertEqual(saved["messages"][-1]["text"], "你好，我是小王")
        self.request("/api/agent/close", {"id": task["id"]})
        latest = self.request("/api/task?id=" + task["id"])
        self.assertEqual(latest["handoff"]["status"], "closed")
        with self.assertRaises(HTTPError) as error:
            self.request("/api/agent/reply", {"id": task["id"], "text": "还在吗"})
        self.assertEqual(error.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
