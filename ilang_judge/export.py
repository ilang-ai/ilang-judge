# -*- coding: utf-8 -*-
"""ilang-judge exporter: turn a bot's private observer log into public per-event observations.

Privacy is enforced by construction, not by deletion:
  * only the fields named in FIELDS are copied (a whitelist; nothing else can leak);
  * every identifier (session, sender, launcher, task, turn) is replaced by an HMAC pseudonym
    computed with a salt that never leaves the host, so events of one session stay linkable
    while nobody can recover the id;
  * the only free-text field kept is `reason`, and it is accepted only if it matches the shape
    the judge generates from numbers (REASON_RX); anything else is dropped;
  * tool names are kept only if they look like identifiers.
The exporter never reads the message text fields (state_head, action_head, state_sha1, detail).

Usage:
  python -m ilang_judge.export --log /root/.hermes/state/ilang-judge.jsonl --caller feishu \
      --salt /root/.ilang-judge-salt --out ./export [--date 2026-09-26] [--tz Asia/Shanghai]
Produces export/data/<caller>/<date>.jsonl and export/daily/<caller>/<date>.json.
Upload is a separate step (upload.py) so that this module has no network access at all.
"""
import argparse
import hashlib
import hmac
import json
import os
import re
import statistics
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

SCHEMA_VERSION = 1
FIELDS_JUDGE = ("id", "mode", "class5_key", "reason", "vector", "probabilities", "confidence",
                "jev_class5_key", "jev_class5_probabilities", "disagree", "latency_ms", "versions", "usage")
REASON_RX = re.compile(r"^STEP-[1-5] [A-Za-z0-9 .<>=()&-]{0,160}$")
TOOL_RX = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
HOOKS = {"pre_llm_call", "pre_tool_call", "NormalMessageResponded"}
DIMS = ["int", "cap", "csq", "rel", "cer", "aut", "rev", "evd", "sov", "ine", "ext"]


def pseudonym(salt, value):
    if not value:
        return None
    return hmac.new(salt, str(value).encode("utf-8"), hashlib.sha256).hexdigest()[:16]


def local_date(ts_str, tz):
    """The log writes %Y-%m-%dT%H:%M:%S%z; return (utc iso second, local date)."""
    dt = datetime.strptime(ts_str, "%Y-%m-%dT%H:%M:%S%z")
    utc = dt.astimezone(timezone.utc)
    loc = dt.astimezone(tz) if tz else utc
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ"), loc.strftime("%Y-%m-%d")


def observation(rec, caller, salt, tz):
    """One public observation from one private log line, or None."""
    hook = rec.get("hook")
    if hook not in HOOKS:
        return None
    ts_utc, day = local_date(rec["ts"], tz)
    out = {"schema": SCHEMA_VERSION, "caller": caller, "hook": hook, "ts": ts_utc, "day": day,
           "status": rec.get("status"), "http": rec.get("http"), "roundtrip_ms": rec.get("roundtrip_ms"),
           "session": pseudonym(salt, rec.get("session_id") or (str(rec.get("launcher_id", "")) + "|" + str(rec.get("sender_id", "")))),
           "sender": pseudonym(salt, rec.get("sender_id")),
           "tool_name": rec.get("tool_name") if TOOL_RX.match(str(rec.get("tool_name") or "")) else None,
           "error": (rec.get("error") if re.fullmatch(r"[A-Za-z]{1,40}", str(rec.get("error") or "")) else None)}
    j = rec.get("judge")
    if rec.get("status") == "ok" and isinstance(j, dict):
        for k in FIELDS_JUDGE:
            out[k] = j.get(k)
        if not (isinstance(out.get("reason"), str) and REASON_RX.match(out["reason"])):
            out["reason"] = None
        v = out.get("vector")
        if not (isinstance(v, dict) and set(v) == set(DIMS)):
            out["vector"] = None
    else:
        for k in FIELDS_JUDGE:
            out[k] = None
    return out


def daily_summary(rows, caller, day):
    ok = [r for r in rows if r["status"] == "ok" and r.get("mode")]
    lat = sorted(r["latency_ms"] for r in ok if isinstance(r.get("latency_ms"), int))
    rt = sorted(r["roundtrip_ms"] for r in rows if isinstance(r.get("roundtrip_ms"), int))

    def pct(xs, p):
        return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))] if xs else None

    def hist(key):
        h = {}
        for r in ok:
            h[str(r.get(key))] = h.get(str(r.get(key)), 0) + 1
        return dict(sorted(h.items()))
    return {"schema": SCHEMA_VERSION, "caller": caller, "day": day, "records": len(rows), "ok": len(ok),
            "errors": sum(1 for r in rows if r["status"] != "ok"),
            "hooks": {h: sum(1 for r in rows if r["hook"] == h) for h in sorted({r["hook"] for r in rows})},
            "modes": hist("mode"), "class5": hist("class5_key"), "jev_class5": hist("jev_class5_key"),
            "disagree": sum(1 for r in ok if r.get("disagree")),
            "disagree_rate": round(sum(1 for r in ok if r.get("disagree")) / len(ok), 4) if ok else None,
            "jev_latency_ms": {"p50": pct(lat, 0.5), "p95": pct(lat, 0.95), "n": len(lat)},
            "roundtrip_ms": {"p50": pct(rt, 0.5), "p95": pct(rt, 0.95), "n": len(rt)},
            "sessions": len({r["session"] for r in rows if r.get("session")}),
            "versions": sorted({json.dumps(r.get("versions"), sort_keys=True) for r in ok if r.get("versions")})}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True)
    ap.add_argument("--caller", required=True)
    ap.add_argument("--salt", required=True, help="file holding the private HMAC salt (mode 600)")
    ap.add_argument("--out", default="export")
    ap.add_argument("--date", default=None, help="local day to export (default: yesterday in --tz)")
    ap.add_argument("--all-days", action="store_true", help="export every day present in the log")
    ap.add_argument("--tz", default="Asia/Shanghai")
    ap.add_argument("--check-leaks", action="store_true",
                    help="after writing, verify that no private string of the input (text fields, raw ids) occurs in the output")
    a = ap.parse_args()
    tz = ZoneInfo(a.tz) if ZoneInfo else None
    salt = open(a.salt, "rb").read().strip()
    if len(salt) < 16:
        raise SystemExit("salt too short")
    by_day = {}
    with open(a.log, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                obs = observation(rec, a.caller, salt, tz)
            except (ValueError, KeyError):
                continue
            if obs:
                by_day.setdefault(obs["day"], []).append(obs)
    today = datetime.now(tz).strftime("%Y-%m-%d") if tz else datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if a.all_days:
        days = sorted(by_day)
    else:
        days = [a.date or (datetime.now(tz) - timedelta(days=1)).strftime("%Y-%m-%d")]
    written = []
    for day in days:
        rows = by_day.get(day, [])
        if not rows:
            continue
        os.makedirs(os.path.join(a.out, "data", a.caller), exist_ok=True)
        os.makedirs(os.path.join(a.out, "daily", a.caller), exist_ok=True)
        with open(os.path.join(a.out, "data", a.caller, day + ".jsonl"), "w", encoding="utf-8", newline="\n") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
        json.dump(daily_summary(rows, a.caller, day), open(os.path.join(a.out, "daily", a.caller, day + ".json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1, sort_keys=True)
        written.append((day, len(rows), day == today))
    result = {"caller": a.caller, "written": [{"day": d, "rows": n, "partial_today": p} for d, n, p in written]}
    if a.check_leaks:
        # the leak check uses the real input: every private string of at least six characters
        # must be absent from every file written for the exported days
        private = set()
        with open(a.log, encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                for k in ("state_head", "action_head", "state_sha1", "session_id", "sender_id", "launcher_id",
                          "task_id", "turn_id", "tool_call_id", "detail"):
                    v = rec.get(k)
                    if v and len(str(v)) >= 6:
                        private.add(str(v))
        blob = ""
        for d, _, _ in written:
            for sub, ext in (("data", ".jsonl"), ("daily", ".json")):
                blob += open(os.path.join(a.out, sub, a.caller, d + ext), encoding="utf-8").read()
        leaked = sorted(s for s in private if s in blob)
        result["leak_check"] = {"private_strings": len(private), "leaked": len(leaked)}
        if leaked:
            print(json.dumps(result, ensure_ascii=False))
            raise SystemExit("LEAK: %d private strings found in the output; nothing should be uploaded" % len(leaked))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
