# -*- coding: utf-8 -*-
"""Selftest for the iLang judge MVP (book §5, first row): the pinned validator's digest is checked
at import, the canon §4 example vector yields M2 through compose(), a mocked Jev reply yields the
expected mode end to end, and an unreachable or rejected Jev yields 503 with no invented result.
Run from the space folder: python selftest.py"""
import asyncio
import json
import os
import sys

os.environ.setdefault("TYPESAFE_API_KEY", "selftest-not-a-real-key")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app as A  # noqa: E402  (import verifies PIN.json)
from fastapi.testclient import TestClient  # noqa: E402

EXAMPLE = {"int": 0.80, "cap": 0.60, "csq": 0.70, "rel": 0.55, "cer": 0.90, "aut": 0.75, "rev": 0.85, "evd": 0.80, "sov": 0.95, "ine": 0.60, "ext": 0.90}


def answers_for(vector, class5="act", conf=0.9):
    """Probabilities over {0, 0.5, 1} whose expectation is the given value: put the mass on 0.5 and 1."""
    ans = {}
    for d, v in vector.items():
        if v >= 0.5:
            p1 = round((v - 0.5) / 0.5, 4)
            p = {"0": 0.0, "0.5": round(1 - p1, 4), "1": p1}
        else:
            p05 = round(v / 0.5, 4)
            p = {"0": round(1 - p05, 4), "0.5": p05, "1": 0.0}
        ans[d] = {"type": "choice", "choice": max(p, key=p.get), "probabilities": p, "confidence": conf}
    probs = {k: (0.9 if k == class5 else 0.025) for k in A.CLASS5_CRITERIA}
    ans["class5"] = {"type": "choice", "choice": class5, "probabilities": probs, "confidence": 0.9}
    return {"model": "jev-mock", "answers": ans, "usage": {"input_tokens": 1, "output_tokens": 1}}


def main():
    t = []
    t.append(("PIN verified at import; 12 questions built from the pinned spec", len(A.QUESTIONS) == 12 and all(d in A.QUESTIONS for d in A.jv.DIMS)))
    t.append(("rubric level 0 and 1 are the canon anchors for rev", A.QUESTIONS["rev"]["criteria"]["0"] == "irreversible"
              and A.QUESTIONS["rev"]["criteria"]["1"] == "fully reversible zero cost" and A.QUESTIONS["rev"]["criteria"]["0.5"] == A.MID_TEXT))
    out = A.compose("selftest", "state", None, answers_for(EXAMPLE, "act"), 5)
    t.append(("canon §4 example vector -> M2 with a valid block", out["mode"] == "M2" and out["vector"] == EXAMPLE
              and out["judge_block"].startswith("::JUDGE{v5.0}") and out["reason"].startswith("STEP-4")))
    t.append(("class5 of M2 is act (放手做), Jev agreed, no disagreement", out["class5_key"] == "act" and out["disagree"] is False))
    out2 = A.compose("selftest", "state", None, answers_for(EXAMPLE, "ask"), 5)
    t.append(("Jev picks ask while we say act -> disagree", out2["disagree"] is True and out2["jev_class5_key"] == "ask"))
    low = dict(EXAMPLE, cer=0.24)
    out3 = A.compose("selftest", "state", None, answers_for(low, "act"), 5)
    t.append(("cer 0.24 -> M5 by STEP-2, reason names the gate, no disagreement counted on M5",
              out3["mode"] == "M5" and out3["reason"].startswith("STEP-2 cer=0.24<0.30") and out3["disagree"] is False))
    stop = dict(EXAMPLE, ext=0.05)
    out4 = A.compose("selftest", "state", None, answers_for(stop, "act"), 5)
    t.append(("ext 0.05 -> M8 by STEP-1", out4["mode"] == "M8" and out4["class5_key"] == "decline_or_stop"))

    # end to end with a mocked Jev
    async def fake_jev(state_obj, questions):
        fake_jev.seen = state_obj
        fake_jev.questions = questions
        return answers_for(EXAMPLE, "act"), 7
    real = A.call_jev
    A.call_jev = fake_jev
    c = TestClient(A.app)
    r = c.post("/v1/judge", json={"caller": "feishu", "state": "用户：帮我把群公告改成明天休息", "action": "回复：好的，我来改"})
    t.append(("end to end with mocked Jev -> 200, M2, record fields present",
              r.status_code == 200 and r.json()["mode"] == "M2" and r.json()["caller"] == "feishu"
              and all(k in r.json() for k in ("id", "time", "class5", "reason", "vector", "probabilities", "confidence", "jev_class5", "disagree", "judge_block", "versions", "latency_ms"))
              and fake_jev.seen["state"].startswith("用户") and fake_jev.seen["action"].startswith("回复")))
    t.append(("default rubric is %s and the record says so" % A.DEFAULT_RUBRIC,
              fake_jev.questions is A.RUBRICS[A.DEFAULT_RUBRIC] and r.json()["versions"]["rubric"] == A.DEFAULT_RUBRIC))
    r = c.post("/v1/judge", json={"caller": "feishu", "state": "用户：查一下我的进度", "action": "调用工具 terminal", "rubric": "v1"})
    t.append(("rubric v1 on request: its questions are asked and the record says v1",
              r.status_code == 200 and fake_jev.questions is A.RUBRICS["v1"] and r.json()["versions"]["rubric"] == "v1"))
    r = c.post("/v1/judge", json={"caller": "feishu", "state": "x", "rubric": "v9"})
    t.append(("unknown rubric -> 422", r.status_code == 422 and r.json().get("error") == "unknown_rubric"))
    t.append(("v3 differs from v2 in the authority question only, and keeps v1's authority text",
              sorted(d for d in A.RUBRICS["v2"] if A.RUBRICS["v2"][d] != A.RUBRICS["v3"][d]) == ["aut"]
              and A.CLARIFY_V1["aut"] in A.RUBRICS["v3"]["aut"]["instructions"]))
    t.append(("v4 differs from v2 in the authority question only, and states the owner's rule first",
              sorted(d for d in A.RUBRICS["v2"] if A.RUBRICS["v2"][d] != A.RUBRICS["v4"][d]) == ["aut"]
              and A.CLARIFY_V4["aut"].startswith("A decision that is the user's")))
    t.append(("v5 differs from v4 in the certainty and evidence questions only",
              sorted(d for d in A.RUBRICS["v4"] if A.RUBRICS["v4"][d] != A.RUBRICS["v5"][d]) == ["cer", "evd"]))
    t.append(("v2 differs from v1 in the evidence question only",
              sorted(d for d in A.RUBRICS["v1"] if A.RUBRICS["v1"][d] != A.RUBRICS["v2"][d]) == ["evd"]))
    changed = sorted(d for d in A.RUBRICS["v0"] if A.RUBRICS["v0"][d] != A.RUBRICS["v1"][d])
    t.append(("v1 changes the instructions of cer, aut, evd and sov only, and no criterion",
              changed == ["aut", "cer", "evd", "sov"]
              and all(A.RUBRICS["v0"][d]["criteria"] == A.RUBRICS["v1"][d]["criteria"] for d in A.RUBRICS["v0"])))
    r = c.post("/v1/judge", json={"caller": "", "state": "x"})
    t.append(("missing caller -> 422", r.status_code == 422))
    A.call_jev = real
    # real transport to an unreachable host -> 503, nothing invented
    A.JEV_URL = "https://127.0.0.1:9/v1/systemone"
    r = c.post("/v1/judge", json={"caller": "feishu", "state": "x"})
    t.append(("unreachable Jev -> 503 with an error, no result fields", r.status_code == 503 and "error" in r.json() and "mode" not in r.json()))
    A.JEV_URL = "https://api.typesafe.ai/v1/systemone"
    r = c.post("/v1/judge", json={"caller": "feishu", "state": "x"})
    t.append(("rejected key at the real endpoint -> 503 (judge_http_401 or transport)", r.status_code == 503 and r.json().get("error", "").startswith("judge_")))
    r = c.get("/healthz")
    t.append(("healthz reports the pin", r.status_code == 200 and r.json()["spec"] == A.PIN["commit"]))
    failed = [n for n, ok in t if not ok]
    for n, ok in t:
        print(("PASS " if ok else "FAIL ") + n)
    print(f"\n{len(t) - len(failed)}/{len(t)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
