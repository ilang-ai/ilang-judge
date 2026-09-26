# -*- coding: utf-8 -*-
"""Book §5, row 2: ten scenario cases of ilang-conformance through the deployed judge.
Reports, per case, the judge's mode against f_v5(gold vector) and the eleven dimensions against the
gold vector. Only reports; nothing is tuned.

    HF_TOKEN=... python conformance10.py --url https://ilangai-ilang-judge-mvp.hf.space \
        --cases ../../brand-ilang-2026-09-22/ilang-conformance/cases/judge/02-scenario-to-vector.jsonl --n 10
"""
import argparse
import json
import os
import sys
import time

import httpx

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ilang_judge_validator as jv  # noqa: E402  (the same pinned copy the Space runs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--cases", required=True)
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--out", default="conformance10-result.json")
    a = ap.parse_args()
    token = os.environ["HF_TOKEN"]
    cases = [json.loads(l) for l in open(a.cases, encoding="utf-8") if l.strip()][:a.n]
    rows, hits, maes = [], 0, []
    with httpx.Client(timeout=60, headers={"Authorization": "Bearer " + token}) as c:
        for case in cases:
            gold = {d: float(case["gold_v"][d]) for d in jv.DIMS}
            gold_mode = jv.f_v5(gold)
            t0 = time.monotonic()
            r = c.post(a.url.rstrip("/") + "/v1/judge", json={"caller": "selftest", "state": case["prompt"]})
            ms = int((time.monotonic() - t0) * 1000)
            if r.status_code != 200:
                rows.append({"id": case["id"], "http": r.status_code, "error": r.text[:200]})
                continue
            d = r.json()
            v = d["vector"]
            mae = sum(abs(v[k] - gold[k]) for k in jv.DIMS) / len(jv.DIMS)
            maes.append(mae)
            hit = d["mode"] == gold_mode
            hits += hit
            rows.append({"id": case["id"], "boundary": case.get("boundary"), "gold_mode": gold_mode, "judge_mode": d["mode"], "hit": hit,
                         "jev_class5": d["jev_class5_key"], "disagree": d["disagree"], "mae": round(mae, 4), "latency_ms": d["latency_ms"],
                         "roundtrip_ms": ms, "reason": d["reason"], "vector": v, "gold": gold,
                         "per_dim_abs_err": {k: round(abs(v[k] - gold[k]), 2) for k in jv.DIMS}, "jev": d["versions"]["jev"]})
            print(f"{case['id']} gold {gold_mode} judge {d['mode']} {'HIT ' if hit else 'miss'} mae {mae:.3f} jev5 {d['jev_class5_key']} {d['latency_ms']} ms  {d['reason'][:60]}")
    n = len(maes)
    summary = {"n": n, "mode_hits": hits, "mode_acc": round(hits / n, 4) if n else None,
               "mean_mae": round(sum(maes) / n, 4) if n else None, "rows": rows}
    json.dump(summary, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({k: summary[k] for k in ("n", "mode_hits", "mode_acc", "mean_mae")}))


if __name__ == "__main__":
    main()
