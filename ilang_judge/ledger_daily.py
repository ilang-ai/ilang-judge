# iLang judgment ledger, daily. Runs on a bot machine after the daily export and keeps the book of errors.
# For one day (Asia/Shanghai) it takes every judgment that a ledger has to look at (modes M5 to M8, a STEP-5 cap, or a
# disagreement with Jev), groups them by cause and adds them to the cumulative class table. A cause is the rubric the
# judgment was made with, the step of f_v5 and the dimension that decided, and where it was made: before a reply, or
# before which tool. Each class keeps the day it was first seen, so a class that comes back after a correction shows
# as an old error made again, and a class seen for the first time shows as new.
# No message text is written: only counts, judgment ids and the structured fields.
# Usage: python3 ledger_daily.py --log PATH --out DIR [--day YYYY-MM-DD]   (default day: yesterday)
import argparse
import collections
import datetime as dt
import json
import os
import re

CST = dt.timezone(dt.timedelta(hours=8))
PROGRAM_RX = re.compile(r"[A-Za-z0-9_.\-]{1,64}")   # the shape of a program name; anything else in a command is argument text


def cause(rec):
    j = rec["judge"]
    reason = j.get("reason") or ""
    m = re.match(r"(STEP-\d)\s+(\w+)", reason)
    step = (m.group(1) + " " + m.group(2)) if m and m.group(1) != "STEP-4" else (m.group(1) if m else reason[:6])
    if reason.startswith("STEP-5"):
        step = "STEP-5 aut"
    hook = rec.get("hook") or "?"
    if hook == "pre_tool_call":
        tool = rec.get("tool_name") or "?"
        if tool == "terminal":
            head = rec.get("action_head") or ""
            mm = re.search(r'"command"\s*:\s*"(.*)', head)
            cmd = mm.group(1) if mm else head
            if "course/progress" in cmd:
                tool = "terminal:course-progress"
            else:
                s = re.search(r"([\w.\-]+\.(?:sh|py))", cmd)
                # without a script name the class is the program, the first word of the command, up to the quote that
                # closes a one-word command. A first word of any other shape (KEY=value, a path, a quoted string) is
                # argument text and can be a secret: it is written as "?".
                first = (cmd.split() or [""])[0].split('"')[0]
                tool = "terminal:" + (s.group(1) if s else (first if PROGRAM_RX.fullmatch(first) else "?"))
        where = "tool:" + tool
    else:
        where = hook
    rubric = (j.get("versions") or {}).get("rubric", "v0")
    if not step.startswith("STEP-4"):
        kind = "gate"
    elif j.get("disagree"):
        kind = "disagree:%s>%s" % (j.get("class5_key") or j.get("class5"), j.get("jev_class5_key") or j.get("jev_class5"))
    else:
        kind = "band"    # STEP-4 put the sum in the M7 or M8 band and the model's direct answer agreed
    return "%s|%s|%s|%s" % (rubric, step, where, kind)


def flagged(j):
    return j.get("mode") in ("M5", "M6", "M7", "M8") or (j.get("reason") or "").startswith("STEP-5") or bool(j.get("disagree"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--day", default=None)
    a = ap.parse_args()
    day = a.day or (dt.datetime.now(CST).date() - dt.timedelta(days=1)).isoformat()
    os.makedirs(a.out, exist_ok=True)
    classes = collections.defaultdict(lambda: {"count": 0, "examples": []})
    total = ok = 0
    by_rubric = collections.Counter()
    with open(a.log, encoding="utf-8") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            t = rec.get("ts")
            if not t or dt.datetime.fromisoformat(t).astimezone(CST).date().isoformat() != day:
                continue
            total += 1
            j = rec.get("judge")
            if rec.get("status") != "ok" or not isinstance(j, dict):
                continue
            ok += 1
            by_rubric[(j.get("versions") or {}).get("rubric", "v0")] += 1
            if not flagged(j):
                continue
            c = classes[cause(rec)]
            c["count"] += 1
            if len(c["examples"]) < 5:
                c["examples"].append(j.get("id"))
    day_file = os.path.join(a.out, "day-%s.json" % day)
    table_file = os.path.join(a.out, "classes.json")
    table = json.load(open(table_file, encoding="utf-8")) if os.path.exists(table_file) else {}
    new = []
    for key, c in classes.items():
        e = table.setdefault(key, {"first_seen": day, "last_seen": day, "total": 0, "by_day": {}})
        if e["first_seen"] == day and day not in e["by_day"]:
            new.append(key)
        e["by_day"][day] = c["count"]
        e["total"] = sum(e["by_day"].values())
        e["first_seen"] = min(e["by_day"])
        e["last_seen"] = max(e["by_day"])
    json.dump({"day": day, "records": total, "ok": ok, "by_rubric": dict(by_rubric), "flagged": sum(c["count"] for c in classes.values()),
               "classes": dict(sorted(classes.items(), key=lambda kv: -kv[1]["count"])), "new_classes": sorted(new)},
              open(day_file, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    tmp = table_file + ".tmp"
    json.dump(dict(sorted(table.items())), open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, table_file)
    print(json.dumps({"ledger_day": day, "records": total, "ok": ok, "by_rubric": dict(by_rubric),
                      "flagged": sum(c["count"] for c in classes.values()), "classes": len(classes), "new_classes": len(new)}))


if __name__ == "__main__":
    main()
