"""End-to-end Telegram tests for dashboard_alt.

Runs against the real Flask app (``app.create_app()``) with a local mock
Telegram Bot API: no real network, no real bot token, no external packages
beyond Flask and the standard library.

Run:  python tests/test_telegram_mock.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TOKEN_A = "111111:AAH_mock_token_alpha_OKEN"
TOKEN_B = "222222:BBB_mock_token_beta_OKEN"
USERNAME_A = "se3_diag_bot"
USERNAME_B = "se3_diag_bot_two"
CHAT_ONCALL = -1001234567890
CHAT_TECH = 555000111

from unittest.mock import patch
from app import create_app


class MockBot(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _, bot, method = self.path.split("/")
        state = self.server
        status, result = 200, True
        if bot[3:] not in (TOKEN_A, TOKEN_B):
            status = 401
        elif method == "getMe":
            result = {"username": USERNAME_A if bot[3:] == TOKEN_A else USERNAME_B}
        elif method == "getChat":
            if body["chat_id"] != CHAT_ONCALL:
                status = 400
            result = {"id": CHAT_ONCALL, "title": "On call"}
        elif method == "getUpdates":
            state.offsets.append(body["offset"])
            result = [u for u in state.updates if u["update_id"] >= body["offset"]]
        elif method == "sendMessage":
            state.gate.wait(3)
            status = state.send_status
            if status == 429:
                state.send_status = 200
            state.messages.append(body)
        else:
            status = 404
        data = {"ok": True, "result": result} if status == 200 else {
            "ok": False, "description": "Mock failure", "error_code": status,
            "parameters": {"retry_after": 0.02},
        }
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())


class TelegramFlow(unittest.TestCase):
    def setUp(self):
        srv = self.srv = ThreadingHTTPServer(("127.0.0.1", 0), MockBot)
        srv.updates, srv.messages, srv.offsets = [], [], []
        srv.send_status = 200
        srv.gate = threading.Event()
        srv.gate.set()
        threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Path(tmp.name) / "telegram.json"
        env = patch.dict(os.environ, TELEGRAM_CONFIG=str(self.cfg),
                         TELEGRAM_API_BASE="http://127.0.0.1:%s" % srv.server_port,
                         NO_PROXY="127.0.0.1", CONSOLE_URL="")
        env.start()
        self.addCleanup(env.stop)
        self.start_app()

    def start_app(self):
        application = create_app()
        self.svc = application.config["TELEGRAM"]
        self.client = application.test_client()
        self.addCleanup(self.svc.stop)

    def post(self, path, expected=200, **body):
        response = self.client.post("/api/" + path, json=body)
        self.assertEqual(response.status_code, expected, response.data)
        self.assertNotIn(TOKEN_A.encode(), response.data)
        return response.get_json()

    def wait_for(self, check):
        end = time.monotonic() + 5
        while not check():
            if time.monotonic() > end:
                self.fail("Timed out waiting for mock bot")
            time.sleep(0.025)

    def command(self, command, chat=CHAT_TECH):
        n = len(self.srv.messages)
        self.srv.updates.append({"update_id": len(self.srv.updates)+1,
            "message": {"chat": {"id": chat, "first_name": "Tech"}, "text": command}})
        self.wait_for(lambda: len(self.srv.messages) > n)
        return self.srv.messages[-1]["text"]

    def connect(self):
        state = self.post("telegram/config", bot_token=TOKEN_A)["telegram"]
        self.assertEqual(state["bot_username"], USERNAME_A)
        self.assertIn("OKEN", state["token_hint"])
        self.wait_for(lambda: self.svc.status()["last_ok_at"])
        self.assertTrue(self.svc.status()["polling"])

    def test_commands_and_restart(self):
        self.post("telegram/config", 400, bot_token="bad")
        self.assertFalse(self.cfg.exists())
        self.connect()
        self.assertIn(str(CHAT_TECH), self.command("/start"))
        self.assertIn("/bind", self.command("/help"))
        self.assertIn("/bind", self.command("/status"))
        code = self.post("telegram/bind-code")["bind"]["code"]
        self.assertRegex(code, "^[A-Z2-9]{6}$")
        self.assertIn("Invalid", self.command("/bind invalid"))
        self.assertIn("bound", self.command("/bind " + code))
        self.assertIn("Invalid", self.command("/start " + code, CHAT_ONCALL))
        self.assertIn(USERNAME_A, self.command("/status"))
        self.assertIn("Test", self.command("/test"))
        self.svc.stop()
        self.srv.offsets.clear()
        self.start_app()
        self.wait_for(lambda: self.srv.offsets)
        self.assertEqual(self.srv.offsets[0], len(self.srv.updates)+1)
        self.assertEqual(self.svc.status()["chats"][0]["chat_id"], CHAT_TECH)
        self.command("/unbind")
        self.assertFalse(self.svc.status()["chats"])

    def test_reports_and_delivery(self):
        self.connect()
        self.post("telegram/test", 400)
        self.post("telegram/chats", 400, chat_id=123)
        self.post("telegram/chats", chat_id=str(CHAT_ONCALL))
        self.srv.gate.clear()
        start = time.monotonic()
        self.post("demo/seed")
        self.assertLess(time.monotonic()-start, 1.5)
        self.srv.gate.set()
        self.assertTrue(self.svc.wait_for_idle())
        messages = self.srv.messages
        self.assertEqual(len(messages), 2)
        report = next(m["text"] for m in messages if "C-04" in m["text"])
        for text in ["Subang Jaya", "Authorised electrician", "Do not reset", "site_voltage"]:
            self.assertIn(text, report)
        alert = self.client.get("/api/state").json["alerts"][0]
        route = "alerts/" + alert["id"]
        for _ in range(2):
            self.post(route + "/ack", by="console")
        charger = "chargers/" + alert["charger_id"] + "/state"
        self.post(charger, 201, fault={"class": alert["fault_class"]})
        self.post(charger, 201, **{"status":"available"})
        self.assertTrue(self.svc.wait_for_idle())
        self.assertEqual(len(messages), 4)
        self.assertIn("Acknowledged", messages[2]["text"])
        self.assertIn("Resolved", messages[3]["text"])
        self.assertEqual(self.post(route + "/telegram")["sent"], 1)
        self.srv.send_status = 429
        self.assertEqual(self.post("telegram/test")["sent"], 1)
        self.assertEqual(len(messages), 7)
        self.srv.send_status = 503
        self.post("demo/seed")
        self.assertTrue(self.svc.wait_for_idle())
        self.assertIn("failure", self.svc.status()["last_error"])
        self.assertTrue(any(e["kind"]=="telegram" and "failed" in e["message"]
                            for e in self.client.get("/api/state").json["events"]))
        self.post("telegram/bind-code")
        new = self.post("telegram/config", bot_token=TOKEN_B)["telegram"]
        self.assertFalse(new["chats"])
        self.assertIsNone(new["bind_code"])
        self.assertEqual(new["bot_username"], USERNAME_B)
        off = self.client.delete("/api/telegram/config").json["telegram"]
        self.assertFalse(off["configured"] or off["listener_running"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

# MARKER:APPEND
