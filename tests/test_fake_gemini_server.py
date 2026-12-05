"""Runs the REAL google-genai SDK against a local fake Gemini server, so error classes,
status codes, JSON parsing and timeouts are exercised for real (not hand-built mocks)."""

import json
import os
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from google import genai
from google.genai import types

from services import ai_responses
from services.ai_responses import AIResponseService, GeneratedResponse

REPLIES = {
    "ok": (200, {"candidates": [{"content": {"role": "model", "parts": [{"text": json.dumps({"text": "hi from fake"})}]}, "finishReason": "STOP"}]}),
    "summary": (200, {"candidates": [{"content": {"role": "model", "parts": [{"text": json.dumps({"summary": "Likes tea and chess."})}]}, "finishReason": "STOP"}]}),
    "empty": (200, {"candidates": [{"content": {"role": "model", "parts": [{"text": "not json"}]}, "finishReason": "STOP"}]}),
    "429_daily": (429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded: GenerateRequestsPerDayPerProjectPerModel-FreeTier"}}),
    "429_minute": (429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded: GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "23s"}]}}),
    "503": (503, {"error": {"code": 503, "status": "UNAVAILABLE", "message": "overloaded"}}),
    "403": (403, {"error": {"code": 403, "status": "PERMISSION_DENIED", "message": "API key not valid"}}),
    "404": (404, {"error": {"code": 404, "status": "NOT_FOUND", "message": "model not found"}}),
}


class Handler(BaseHTTPRequestHandler):
    script: list[str] = []
    paths: list[str] = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("content-length", 0)))
        type(self).paths.append(self.path)
        kind = type(self).script.pop(0) if type(self).script else "ok"
        if kind == "hang":
            time.sleep(2)
            return
        code, body = REPLIES[kind]
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class FakeGeminiTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.server_thread.join(timeout=2)

    def make_service(self, *script, timeout_ms=3000):
        Handler.script = list(script)
        Handler.paths = []
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            service = AIResponseService()
        service.client = genai.Client(
            api_key="k" * 39,
            http_options=types.HttpOptions(
                base_url=f"http://127.0.0.1:{self.port}",
                timeout=timeout_ms,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
        self.addAsyncCleanup(service.client.aio.aclose)
        return service

    async def call(self, service):
        return await service.generate_structured("hi", GeneratedResponse, "be nice")

    async def test_success_is_parsed(self):
        service = self.make_service("ok")
        result = await self.call(service)
        self.assertEqual(result.text, "hi from fake")

    async def test_primary_503_retries_then_uses_fallback(self):
        service = self.make_service("503", "503", "ok")
        with patch.object(ai_responses, "SERVER_RETRY_DELAY", 0):
            with self.assertLogs("bot.responses", level="WARNING"):
                result = await self.call(service)
        self.assertEqual(result.text, "hi from fake")
        self.assertIn("gemini-3.5-flash-lite:generateContent", Handler.paths[0])
        self.assertIn("gemini-3.5-flash-lite:generateContent", Handler.paths[1])
        self.assertIn("gemini-3.1-flash-lite:generateContent", Handler.paths[2])

    async def test_daily_quota_pauses_for_15_minutes_and_stops_calling(self):
        service = self.make_service("429_daily")
        with self.assertLogs("bot.responses", level="WARNING") as logs:
            self.assertIsNone(await self.call(service))
        self.assertIn("daily limit", "\n".join(logs.output))
        self.assertAlmostEqual(service.paused_seconds_remaining(), ai_responses.DAILY_QUOTA_COOLDOWN, delta=5)
        self.assertIsNone(await self.call(service))
        self.assertEqual(len(Handler.paths), 1)

    async def test_per_minute_limit_uses_googles_retry_delay(self):
        service = self.make_service("429_minute")
        with self.assertLogs("bot.responses", level="WARNING") as logs:
            self.assertIsNone(await self.call(service))
        self.assertIn("per-minute", "\n".join(logs.output))
        self.assertAlmostEqual(service.paused_seconds_remaining(), 23, delta=3)

    async def test_503_is_retried_once_on_the_same_model(self):
        service = self.make_service("503", "ok")
        with patch.object(ai_responses, "SERVER_RETRY_DELAY", 0):
            with self.assertLogs("bot.responses", level="WARNING"):
                result = await self.call(service)
        self.assertEqual(result.text, "hi from fake")
        self.assertEqual(len(Handler.paths), 2)

    async def test_primary_and_fallback_503s_give_up_without_pausing(self):
        service = self.make_service("503", "503", "503")
        with patch.object(ai_responses, "SERVER_RETRY_DELAY", 0):
            with self.assertLogs("bot.responses", level="WARNING"):
                self.assertIsNone(await self.call(service))
        self.assertEqual(len(Handler.paths), 3)
        self.assertIn("gemini-3.1-flash-lite:generateContent", Handler.paths[2])
        self.assertEqual(service.paused_seconds_remaining(), 0)

    async def test_bad_key_and_missing_model_are_logged_clearly(self):
        service = self.make_service("403")
        with self.assertLogs("bot.responses", level="ERROR") as logs:
            self.assertIsNone(await self.call(service))
        self.assertIn("API key", "\n".join(logs.output))
        self.assertEqual(len(Handler.paths), 1)

        service = self.make_service("404", "ok")
        with self.assertLogs("bot.responses", level="WARNING") as logs:
            result = await self.call(service)
        self.assertEqual(result.text, "hi from fake")
        self.assertIn("trying fallback", "\n".join(logs.output))
        self.assertIn("gemini-3.5-flash-lite:generateContent", Handler.paths[0])
        self.assertIn("gemini-3.1-flash-lite:generateContent", Handler.paths[1])

    async def test_timeout_falls_back_and_logs(self):
        service = self.make_service("hang", timeout_ms=300)
        started = time.monotonic()
        with self.assertLogs("bot.responses", level="WARNING") as logs:
            result = await self.call(service)
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(result.text, "hi from fake")
        self.assertIn("trying fallback", "\n".join(logs.output))
        self.assertEqual(len(Handler.paths), 2)
        self.assertIn("gemini-3.1-flash-lite:generateContent", Handler.paths[1])

    async def test_unparsable_model_output_returns_none(self):
        service = self.make_service("empty")
        with self.assertLogs("bot.responses", level="WARNING"):
            self.assertIsNone(await self.call(service))

    async def test_summarize_memory_end_to_end_with_real_sdk(self):
        service = self.make_service("summary")
        summary = await service.summarize_memory("", ["User: hi | UJ: hey"], 500)
        self.assertEqual(summary, "Likes tea and chess.")
        self.assertIsNone(await service.summarize_memory("x", [], 500))


if __name__ == "__main__":
    unittest.main()
