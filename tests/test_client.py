# -*- coding: utf-8 -*-
"""The client can name a rubric (cross-repo-15 of the 2026-11-26 audit).

No network, no key: urlopen is replaced by a stand-in that records the request, and the base URL is
under the reserved .invalid domain, so no judge endpoint is called.
"""
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from ilang_judge import client  # noqa: E402

BASE = "https://judge.invalid"


class _Reply:
    def __init__(self, body):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class RubricInRequest(unittest.TestCase):
    def call(self, *args, **kwargs):
        sent = []

        def urlopen(req, timeout=None):
            sent.append(req)
            return _Reply(b'{"id": "j_test", "versions": {"rubric": "v4"}}')

        with mock.patch.object(client.urllib.request, "urlopen", urlopen):
            record = client.Judge(BASE, token="not-a-real-token").judge(*args, **kwargs)
        self.assertEqual(len(sent), 1)
        req = sent[0]
        self.assertEqual((req.full_url, req.get_method()), (BASE + "/v1/judge", "POST"))
        return json.loads(req.data.decode("utf-8")), record

    def test_named_rubric_is_sent(self):
        payload, record = self.call("mybot", "the user's message", "the reply", rubric="v4")
        self.assertEqual(payload, {"caller": "mybot", "state": "the user's message", "action": "the reply", "rubric": "v4"})
        self.assertEqual(record["versions"]["rubric"], "v4")

    def test_rubric_without_action(self):
        payload, _ = self.call("mybot", "the user's message", rubric="v0")
        self.assertEqual(payload, {"caller": "mybot", "state": "the user's message", "rubric": "v0"})

    def test_no_rubric_leaves_the_service_default(self):
        payload, _ = self.call("mybot", "the user's message", "the reply")
        self.assertEqual(payload, {"caller": "mybot", "state": "the user's message", "action": "the reply"})
        payload, _ = self.call("mybot", "the user's message")
        self.assertEqual(payload, {"caller": "mybot", "state": "the user's message"})


if __name__ == "__main__":
    unittest.main()
