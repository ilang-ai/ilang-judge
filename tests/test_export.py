# -*- coding: utf-8 -*-
"""The exporter's leak check (cross-repo-6 of the 2026-11-26 audit).

A failed check leaves nothing of its run in the export directory, so upload.py has nothing of it to
publish; and a message that is an ordinary word equal to a field name (`status`, `schema`, ...) is
not taken for a leak. No network, no key: the exporter runs in-process on a synthetic log.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from ilang_judge import export  # noqa: E402

# The exporter asks zoneinfo for Asia/Shanghai; a host without tzdata (Windows) has none, and the
# zone is not what is tested here, so the same fixed +08:00 zone stands in for it.
CST = timezone(timedelta(hours=8))
DAY, DAY2 = "2026-11-25", "2026-11-26"
CALLER = "wecom"


def judge_record(**kw):
    j = {"id": "j_20261125_a1b2c3", "mode": "M5", "class5_key": "ask", "reason": "STEP-2 cer=0.24<0.30",
         "vector": {d: 0.5 for d in export.DIMS},
         "probabilities": {d: {"0": 0.25, "0.5": 0.5, "1": 0.25} for d in export.DIMS},
         "confidence": {d: 0.8 for d in export.DIMS},
         "jev_class5_key": "ask", "jev_class5_probabilities": {"act": 0.1, "ask": 0.9}, "disagree": False,
         "latency_ms": 1200, "usage": {"prompt_tokens": 1000, "completion_tokens": 50},
         "versions": {"spec": "v5.0-pre-2.4.1", "spec_commit": "cad65e2", "core": "0.3.1", "rubric": "v5", "jev": "jev-latest"}}
    j.update(kw)
    return j


def log_record(state_head, day=DAY, n=1, **kw):
    rec = {"hook": "NormalMessageResponded", "ts": day + "T10:00:%02d+0800" % n, "caller": CALLER,
           "launcher_id": "group-%06d" % n, "sender_id": "user-%06d" % n, "state_sha1": "%012d" % n,
           "state_head": state_head, "action_head": "the reply the bot is about to send, number %d" % n,
           "status": "ok", "http": 200, "roundtrip_ms": 1500, "judge": judge_record()}
    rec.update(kw)
    return rec


def run_export(tmp, records, *args):
    """Run export.main() on a log of records; return (stdout lines, SystemExit message or None)."""
    log = os.path.join(tmp, "bot.jsonl")
    with io.open(log, "w", encoding="utf-8", newline="\n") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    salt = os.path.join(tmp, "salt")
    with io.open(salt, "w", encoding="utf-8", newline="\n") as f:
        f.write("a-test-salt-that-is-long-enough\n")
    argv = ["export", "--log", log, "--caller", CALLER, "--salt", salt, "--out", os.path.join(tmp, "export")] + list(args)
    out, failure = io.StringIO(), None
    with mock.patch.object(sys, "argv", argv), mock.patch.object(export, "ZoneInfo", lambda name: CST), \
            contextlib.redirect_stdout(out):
        try:
            export.main()
        except SystemExit as e:
            failure = str(e.code)
    return out.getvalue().splitlines(), failure


def files_under(path):
    found = []
    for root, _, names in os.walk(path):
        for n in names:
            found.append(os.path.relpath(os.path.join(root, n), path).replace(os.sep, "/"))
    return sorted(found)


class LeakCheck(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.out = os.path.join(self.tmp, "export")

    def tearDown(self):
        self._tmp.cleanup()

    def test_word_equal_to_a_field_name_is_not_a_leak(self):
        # messages that are a field name of the output, at the top level or inside versions, usage, probabilities
        words = ["status", "schema", "vector", "reason", "versions", "rubric", "spec_commit", "prompt_tokens",
                 "jev_class5_probabilities", "roundtrip_ms"]
        records = [log_record(w, n=i + 1) for i, w in enumerate(words)]
        lines, failure = run_export(self.tmp, records, "--date", DAY, "--check-leaks")
        self.assertIsNone(failure)
        result = json.loads(lines[-1])
        self.assertEqual(result["leak_check"]["leaked"], 0)
        self.assertEqual(result["written"], [{"day": DAY, "rows": len(words), "partial_today": False}])
        self.assertEqual(files_under(self.out), ["daily/%s/%s.json" % (CALLER, DAY), "data/%s/%s.jsonl" % (CALLER, DAY)])
        # every one of the words is in the files, as a field name: the check before 0.3.2 compared the whole
        # file text and would have reported each of them as a leak
        text = ""
        for rel in files_under(self.out):
            with io.open(os.path.join(self.out, rel), encoding="utf-8") as f:
                text += f.read()
        self.assertEqual([w for w in words if w not in text], [])
        with io.open(os.path.join(self.out, "data", CALLER, DAY + ".jsonl"), encoding="utf-8") as f:
            rows = [json.loads(l) for l in f]
        self.assertEqual(len(rows), len(words))
        for r in rows:
            self.assertNotIn(r["status"], words)        # the values are the exporter's own, not the messages

    def test_failed_check_leaves_nothing_of_the_run(self):
        # an earlier, passed run left one day in the export directory
        earlier = os.path.join(self.out, "data", CALLER, "2026-11-20.jsonl")
        os.makedirs(os.path.dirname(earlier))
        with io.open(earlier, "w", encoding="utf-8", newline="\n") as f:
            f.write('{"day": "2026-11-20"}\n')
        # this run: a clean day and a day on which a private string reaches an exported value. The tool name
        # is kept because it has the shape of an identifier; the same string is the start of the action text.
        leak = log_record("a clean message on the second day", day=DAY2, n=2, hook="pre_tool_call",
                          tool_name="deploy_customer_db", action_head="deploy_customer_db")
        records = [log_record("a clean message on the first day", n=1), leak]
        lines, failure = run_export(self.tmp, records, "--all-days", "--check-leaks")
        self.assertIsNotNone(failure)
        self.assertTrue(failure.startswith("LEAK: 1 private strings found in the export of %s, %s" % (DAY, DAY2)), failure)
        result = json.loads(lines[-1])
        self.assertEqual(result["leak_check"]["leaked"], 1)
        self.assertEqual(result["written"], [])
        # nothing of this run, neither the leaking day nor the clean one; the earlier file is as it was
        self.assertEqual(files_under(self.out), ["data/%s/2026-11-20.jsonl" % CALLER])
        with io.open(earlier, encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"day": "2026-11-20"}\n')

    def test_failed_check_creates_no_directory(self):
        leak = log_record("a clean message", hook="pre_tool_call", tool_name="deploy_customer_db",
                          action_head="deploy_customer_db")
        lines, failure = run_export(self.tmp, [leak], "--date", DAY, "--check-leaks")
        self.assertIsNotNone(failure)
        self.assertFalse(os.path.exists(self.out))

    def test_without_the_check_the_files_are_written_as_before(self):
        lines, failure = run_export(self.tmp, [log_record("status", n=1), log_record("hello there", n=2)], "--date", DAY)
        self.assertIsNone(failure)
        result = json.loads(lines[-1])
        self.assertNotIn("leak_check", result)
        self.assertEqual(files_under(self.out), ["daily/%s/%s.json" % (CALLER, DAY), "data/%s/%s.jsonl" % (CALLER, DAY)])
        with io.open(os.path.join(self.out, "data", CALLER, DAY + ".jsonl"), "rb") as f:
            data = f.read()
        self.assertNotIn(b"\r", data)                    # one LF-terminated JSON object per line
        self.assertEqual(len(data.decode("utf-8").splitlines()), 2)
        with io.open(os.path.join(self.out, "daily", CALLER, DAY + ".json"), encoding="utf-8") as f:
            summary = json.load(f)
        self.assertEqual((summary["records"], summary["ok"], summary["day"]), (2, 2, DAY))


if __name__ == "__main__":
    unittest.main()
