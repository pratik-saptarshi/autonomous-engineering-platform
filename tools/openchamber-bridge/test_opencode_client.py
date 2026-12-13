#!/usr/bin/env python3
"""Recorded-shape tests for opencode_client — no network, no service.

The shapes recorded here are the ones that bit callers in production:
  * message/session responses arrive wrapped: {"data": [...]}
  * assistant text lives in `content` items {type:"text"}; reasoning
    parts must be skipped, never read as the reply
  * the model is set in the CREATE body (a prompt-body model is ignored)
  * free-route quota failures surface as 429 / free-limit /
    FreeUsageLimitError strings
  * the model catalog is empty for ~30-45s after a service wake
    (cold-load), so list_models must wait through an empty response

Run: python3 -m unittest test_opencode_client -v
"""
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import opencode_client as client


def text_part(t):
    return {"type": "text", "text": t}


def reasoning_part(t):
    return {"type": "reasoning", "text": t}


def assistant_msg(parts, **kw):
    m = {"type": "assistant", "content": parts}
    m.update(kw)
    return m


class TestUnwrapping(unittest.TestCase):
    def test_get_messages_unwraps_data(self):
        payload = [{"id": "m1"}, {"id": "m2"}]
        with mock.patch.object(client, "api", return_value={"data": payload}) as m:
            self.assertEqual(client.get_messages("ses_x"), payload)
            m.assert_called_once_with("GET", "/api/session/ses_x/message")

    def test_session_info_unwraps_data(self):
        payload = {"id": "ses_x", "outcome": "succeeded"}
        with mock.patch.object(client, "api", return_value={"data": payload}) as m:
            self.assertEqual(client.session_info("ses_x"), payload)
            m.assert_called_once_with("GET", "/api/session/ses_x")


class TestFinalAssistantText(unittest.TestCase):
    def test_skips_reasoning_and_concatenates_text_parts(self):
        msgs = [assistant_msg([reasoning_part("thinking"),
                               text_part("Hello"), text_part("world")]),
                {"type": "user", "content": [text_part("hi")]}]
        self.assertEqual(client.final_assistant_text(msgs), "Hello\nworld")

    def test_falls_through_reasoning_only_message(self):
        msgs = [assistant_msg([reasoning_part("only thinking")]),
                assistant_msg([text_part("older answer")])]
        self.assertEqual(client.final_assistant_text(msgs), "older answer")

    def test_empty_when_no_assistant_text(self):
        self.assertEqual(client.final_assistant_text([]), "")
        self.assertEqual(
            client.final_assistant_text([{"type": "user", "content": []}]), "")


class TestCreateSession(unittest.TestCase):
    def test_model_sent_in_create_body(self):
        with mock.patch.object(
                client, "api",
                return_value={"data": {"id": "ses_123"}}) as m:
            sid = client.create_session("beam-contributor", "opencode-go",
                                        title="t", directory="/work")
        self.assertEqual(sid, "ses_123")
        args = m.call_args.args
        self.assertEqual(args[0:2], ("POST", "/api/session"))
        body = args[2]
        self.assertEqual(body["model"],
                         {"id": "beam-contributor", "providerID": "opencode-go"})
        self.assertEqual(body["location"], {"directory": "/work"})
        self.assertEqual(body["title"], "t")
        self.assertEqual(body["agent"], "build")

    def test_missing_id_raises(self):
        with mock.patch.object(client, "api", return_value={"data": {}}):
            with self.assertRaises(Exception):
                client.create_session("m", "p")


class TestQuotaClassification(unittest.TestCase):
    def test_matches_quota_shapes(self):
        for err in ("opencode api POST /api/session rc=429: Too Many Requests",
                    "provider.free-limit",
                    "FreeUsageLimitError: free tier exhausted",
                    {"type": "provider.free-limit", "message": "quota"}):
            self.assertTrue(client.is_quota_error(err), repr(err))

    def test_does_not_match_other_errors(self):
        for err in ("connection refused", "rc=500 Internal Server Error",
                    "model not found: foo", "", None):
            self.assertFalse(client.is_quota_error(err), repr(err))


class TestListModels(unittest.TestCase):
    def test_waits_through_empty_first_response(self):
        models = [{"id": "m1", "providerID": "opencode"}]
        with mock.patch.object(client, "api",
                               side_effect=[{"data": []},
                                            {"data": models}]) as m:
            self.assertEqual(client.list_models(wait_s=5, poll_s=0), models)
            self.assertEqual(m.call_count, 2)

    def test_returns_empty_after_wait_expires(self):
        with mock.patch.object(client, "api", return_value={"data": []}):
            self.assertEqual(client.list_models(wait_s=0, poll_s=0), [])


class TestWaitForCompletion(unittest.TestCase):
    def run_wait(self, info, messages, **kw):
        kw.setdefault("poll_s", 0)
        with mock.patch.object(client, "session_info", return_value=info), \
             mock.patch.object(client, "get_messages", return_value=messages):
            return client.wait_for_completion("ses_x", **kw)

    def test_completed_with_text(self):
        res = self.run_wait(
            {"outcome": "succeeded", "time": {"idle": 1}},
            [assistant_msg([text_part("done")])])
        self.assertEqual(res["status"], "completed")
        self.assertEqual(res["text"], "done")
        self.assertIsNone(res["error"])

    def test_completed_via_idle_message(self):
        now_ms = int(time.time() * 1000)
        res = self.run_wait(
            {},
            [{"type": "idle", "outcome": "succeeded",
              "time": {"created": now_ms}},
             assistant_msg([text_part("via idle")])])
        self.assertEqual(res["status"], "completed")
        self.assertEqual(res["text"], "via idle")

    def test_idle_before_final_outcome_uses_refetched_outcome(self):
        # The idle marker can appear before the session record exposes
        # its final outcome; the re-fetch after polling must decide, so
        # a final "failed" outcome is not reported as completed.
        now_ms = int(time.time() * 1000)
        messages = [{"type": "idle", "time": {"created": now_ms}},
                    assistant_msg([text_part("partial reply")])]
        infos = [{}, {"outcome": "failed", "time": {"idle": 1}}]
        with mock.patch.object(client, "session_info",
                               side_effect=infos), \
             mock.patch.object(client, "get_messages",
                               return_value=messages):
            res = client.wait_for_completion("ses_x", poll_s=0)
        self.assertEqual(res["status"], "failed")
        self.assertEqual(res["outcome"], "failed")

    def test_idle_without_text_is_distinct_state(self):
        res = self.run_wait(
            {"outcome": "succeeded", "time": {"idle": 1}},
            [assistant_msg([reasoning_part("thinking only")])])
        self.assertEqual(res["status"], "completed_no_text")
        self.assertEqual(res["text"], "")

    def test_quota_failure_classified(self):
        res = self.run_wait(
            {"outcome": "failed", "time": {"idle": 1}},
            [assistant_msg([], error={"type": "provider.free-limit",
                                      "message": "quota exhausted"})])
        self.assertEqual(res["status"], "failed")
        self.assertEqual(res["error_kind"], "quota")

    def test_other_failure_classified(self):
        res = self.run_wait(
            {"outcome": "failed", "time": {"idle": 1}},
            [assistant_msg([], error={"type": "provider_unavailable",
                                      "message": "boom"})])
        self.assertEqual(res["status"], "failed")
        self.assertEqual(res["error_kind"], "other")

    def test_timeout(self):
        res = self.run_wait({}, [], timeout_s=0.2, poll_s=0.05)
        self.assertEqual(res["status"], "timeout")


if __name__ == "__main__":
    unittest.main()
