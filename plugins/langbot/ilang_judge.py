"""iLang 判断接口旁观（企微客服）：每次外发回复前，异步问一次 POST /v1/judge，结果原样写进日志。

书（工程书-iLang判断接口MVP-精简版-20260926）的铁律：不等结果、不改行为、失败开放、密钥只在 data/ilang_judge.env。
LangBot 没有工具调用事件，这里只覆盖回复；工具调用在回报里记为偏差。

state  = 用户这条原话（从 query 里取；取不到就取会话里最后一条用户消息）
action = 「回复：」+ 即将外发的文本
日志   = data/ilang_judge.jsonl（宿主机 /opt/langbot/data/plugins/zhangmei__memory/data/）
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time

import httpx
from langbot_plugin.api.definition.components.common.event_listener import EventListener
from langbot_plugin.api.entities import context, events

_HERE = os.path.dirname(os.path.abspath(__file__))
_DATA = os.path.join(os.path.dirname(os.path.dirname(_HERE)), "data")
_ENV = os.path.join(_DATA, "ilang_judge.env")
_LOG = os.path.join(_DATA, "ilang_judge.jsonl")
_TIMEOUT = 15
_MAX_INFLIGHT = 4

_cfg = {"mtime": 0.0, "url": "", "token": ""}
_inflight = asyncio.Semaphore(_MAX_INFLIGHT)
_diag = {"n": 0}


def _config():
    try:
        m = os.stat(_ENV).st_mtime
        if m != _cfg["mtime"]:
            vals = {}
            with open(_ENV, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        vals[k.strip()] = v.strip().strip('"')
            _cfg.update(mtime=m, url=vals.get("JUDGE_URL", ""), token=vals.get("HF_TOKEN", ""))
    except OSError:
        pass
    return _cfg["url"], _cfg["token"]


def _write(rec):
    try:
        os.makedirs(_DATA, exist_ok=True)
        with open(_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    except Exception:  # noqa: BLE001
        pass


def _chain_text(chain):
    if chain is None:
        return ""
    parts = []
    try:
        for comp in chain:
            t = getattr(comp, "text", None)
            if isinstance(t, str) and t.strip():
                parts.append(t.strip())
    except TypeError:
        return str(chain)
    return " ".join(parts)


def _user_text(ev):
    query = getattr(ev, "query", None)
    for attr in ("message_chain", "user_message"):
        v = getattr(query, attr, None)
        if v is not None:
            t = v if isinstance(v, str) else _chain_text(getattr(v, "root", v))
            if t.strip():
                return t, "query." + attr
    try:
        conv = ev.session.using_conversation
        for m in reversed(list(getattr(conv, "messages", []) or [])):
            if getattr(m, "role", "") == "user":
                c = getattr(m, "content", "")
                t = c if isinstance(c, str) else _chain_text(c)
                if t.strip():
                    return t, "session.last_user"
    except Exception:  # noqa: BLE001
        pass
    return "", "none"


async def _judge(payload, meta):
    url, token = _config()
    rec = dict(meta, ts=time.strftime("%Y-%m-%dT%H:%M:%S%z"), caller=payload["caller"],
               state_sha1=hashlib.sha1(payload["state"].encode("utf-8")).hexdigest()[:12],
               state_head=payload["state"][-160:], action_head=payload.get("action", "")[:160])
    if not url or not token:
        _write(dict(rec, status="no_config"))
        return
    if _inflight.locked():
        _write(dict(rec, status="skipped_inflight"))
        return
    async with _inflight:
        t0 = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                r = await client.post(url.rstrip("/") + "/v1/judge", json=payload, headers={"Authorization": "Bearer " + token})
            ms = int((time.monotonic() - t0) * 1000)
            if r.status_code == 200:
                _write(dict(rec, status="ok", http=200, roundtrip_ms=ms, judge=r.json()))
            else:
                _write(dict(rec, status="http_error", http=r.status_code, roundtrip_ms=ms, detail=r.text[:300]))
        except Exception as e:  # noqa: BLE001
            _write(dict(rec, status="error", error=type(e).__name__, roundtrip_ms=int((time.monotonic() - t0) * 1000)))


class ILangJudgeEventListener(EventListener):
    async def initialize(self) -> None:
        @self.handler(events.NormalMessageResponded)
        async def on_responded(ctx: context.EventContext) -> None:
            try:
                ev = ctx.event
                reply = (getattr(ev, "response_text", "") or "").strip()
                if not reply:
                    return
                text, source = _user_text(ev)
                meta = {"hook": "NormalMessageResponded", "sender_id": str(getattr(ev, "sender_id", "")),
                        "launcher_id": str(getattr(ev, "launcher_id", "")), "launcher_type": str(getattr(ev, "launcher_type", "")),
                        "state_source": source}
                if _diag["n"] < 3:                       # first records also say what the event carried
                    _diag["n"] += 1
                    q = getattr(ev, "query", None)
                    meta["diag_query_attrs"] = sorted(a for a in dir(q) if not a.startswith("_"))[:40] if q is not None else []
                payload = {"caller": "wecom", "state": (text or "（没有取到用户原话）")[:6000], "action": ("回复：" + reply)[:3000]}
                asyncio.get_running_loop().create_task(_judge(payload, meta))
            except Exception:  # noqa: BLE001
                pass
