# -*- coding: utf-8 -*-
"""The daily ledger's class keys (cross-repo-9 of the 2026-11-26 audit).

A terminal command contributes its script name or its program name to the class key and nothing else
of its arguments; a judgment decided at STEP-4 is a disagreement class only when the model's direct
answer disagreed. No network, no key: the ledger runs in-process on a synthetic log.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from ilang_judge import ledger_daily  # noqa: E402

DAY = "2026-11-25"
SECRET = "sk-live-123456"


def judge_record(mode, reason, class5, jev_class5, disagree):
    return {"id": "j_20261125_%s" % mode.lower(), "mode": mode, "reason": reason, "class5_key": class5,
            "jev_class5_key": jev_class5, "disagree": disagree, "versions": {"rubric": "v5"}}


def tool_call(command_json, n=1):
    # the shape the Hermes plugin writes: action = "调用工具 <name>，参数 <json of the arguments>", first 160 characters
    return {"hook": "pre_tool_call", "ts": "%sT10:00:%02d+0800" % (DAY, n), "tool_name": "terminal", "status": "ok",
            "action_head": ("调用工具 terminal，参数 %s" % command_json)[:160],
            "judge": judge_record("M5", "STEP-2 cer=0.24<0.30", "ask", "ask", False)}


def reply(judge, n=1):
    return {"hook": "pre_llm_call", "ts": "%sT11:00:%02d+0800" % (DAY, n), "status": "ok",
            "action_head": "回复用户（回复内容尚未生成）", "judge": judge}


class ClassKeys(unittest.TestCase):
    def where(self, command_json):
        return ledger_daily.cause(tool_call(command_json)).split("|")[2]

    def test_assignment_before_the_program_is_not_written(self):
        key = ledger_daily.cause(tool_call('{"command": "API_KEY=%s curl https://example.test/x"}' % SECRET))
        self.assertEqual(key, "v5|STEP-2 cer|tool:terminal:?|gate")
        self.assertNotIn(SECRET, key)

    def test_program_name_is_kept(self):
        self.assertEqual(self.where('{"command": "git status"}'), "tool:terminal:git")
        self.assertEqual(self.where('{"command": "ls"}'), "tool:terminal:ls")
        self.assertEqual(self.where('{"command": "ls", "timeout": 30}'), "tool:terminal:ls")
        self.assertEqual(self.where('{"command": "bash /opt/bot/run_backup.sh --token abc"}'), "tool:terminal:run_backup.sh")
        self.assertEqual(self.where('{"command": "curl https://x.test/api/course/progress?id=7"}'), "tool:terminal:course-progress")

    def test_other_first_words_are_not_written(self):
        self.assertEqual(self.where('{"command": "/usr/local/bin/secret-tool --x"}'), "tool:terminal:?")
        self.assertEqual(self.where('{"command": "\\"quoted words\\" | sh"}'), "tool:terminal:?")
        self.assertEqual(self.where('{"command": ""}'), "tool:terminal:?")

    def test_step4_agreement_is_not_a_disagreement(self):
        agreed = ledger_daily.cause(reply(judge_record("M8", "STEP-4 S=0.1500<=0.20", "decline_or_stop", "decline_or_stop", False)))
        self.assertEqual(agreed, "v5|STEP-4|pre_llm_call|band")
        disagreed = ledger_daily.cause(reply(judge_record("M2", "STEP-4 0.62<S=0.6800<=0.75", "act", "decline_or_stop", True)))
        self.assertEqual(disagreed, "v5|STEP-4|pre_llm_call|disagree:act>decline_or_stop")
        gate = ledger_daily.cause(reply(judge_record("M8", "STEP-1 sov=0.10<0.20", "decline_or_stop", "act", True)))
        self.assertEqual(gate, "v5|STEP-1 sov|pre_llm_call|gate")


class LedgerFiles(unittest.TestCase):
    def test_files_carry_no_argument_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "bot.jsonl")
            records = [tool_call('{"command": "API_KEY=%s curl https://example.test/x"}' % SECRET, n=1),
                       reply(judge_record("M8", "STEP-4 S=0.1500<=0.20", "decline_or_stop", "decline_or_stop", False), n=2)]
            with io.open(log, "w", encoding="utf-8", newline="\n") as f:
                for r in records:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            out = os.path.join(tmp, "ledger")
            argv = ["ledger_daily", "--log", log, "--out", out, "--day", DAY]
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()) as printed:
                ledger_daily.main()
            summary = json.loads(printed.getvalue())
            self.assertEqual((summary["records"], summary["ok"], summary["flagged"], summary["classes"]), (2, 2, 2, 2))
            with io.open(os.path.join(out, "classes.json"), encoding="utf-8") as f:
                table = json.load(f)
            self.assertEqual(sorted(table), ["v5|STEP-2 cer|tool:terminal:?|gate", "v5|STEP-4|pre_llm_call|band"])
            for name in os.listdir(out):
                with io.open(os.path.join(out, name), encoding="utf-8") as f:
                    text = f.read()
                self.assertNotIn(SECRET, text, name)
                self.assertNotIn("API_KEY", text, name)
                self.assertNotIn("disagree:", text, name)


if __name__ == "__main__":
    unittest.main()
