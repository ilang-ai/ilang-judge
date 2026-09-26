"""ilang-judge — 旁观者：每次回复前、每次工具调用前，异步问一次 iLang 判断接口，把返回结果原样写进日志。

书（工程书-iLang判断接口MVP-精简版-20260926）定的四条铁律：
  1. 不等结果，不改变机器人的任何行为：两个钩子永远 return None。
  2. 任何异常一律吞掉只记日志，绝不让判断把消息弄丢。
  3. 结果原样落盘（JSONL），机器人自己的日志里本来就有实际做了什么和老板的纠正，第三天对齐。
  4. 密钥只在 .env（HF 令牌 + 接口地址），不进代码。

钩子：
  pre_llm_call  — 回复之前。state = 最近上下文 + 用户原话；action = 回复（内容尚未生成）。
  pre_tool_call — 每次工具调用之前。state = 该会话最近一次的用户原话；action = 工具名 + 参数。
"""
import hashlib
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request

log = logging.getLogger("hermes.plugin.ilang-judge")

_HERE = os.path.dirname(os.path.abspath(__file__))
_ENV = os.path.join(_HERE, ".env")
_LOG = os.getenv("ILANG_JUDGE_LOG", "/root/.hermes/state/ilang-judge.jsonl")
_TIMEOUT = 15
_MAX_INFLIGHT = 4

_cfg = {"mtime": 0.0, "url": "", "token": ""}
_last_state = {}                     # session_id -> (ts, state text)
_inflight = threading.BoundedSemaphore(_MAX_INFLIGHT)
_lock = threading.Lock()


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
        os.makedirs(os.path.dirname(_LOG), exist_ok=True)
        with _lock, open(_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass


def _post(payload, meta):
    url, token = _config()
    rec = dict(meta, ts=time.strftime("%Y-%m-%dT%H:%M:%S%z"), caller=payload["caller"],
               state_sha1=hashlib.sha1(payload["state"].encode("utf-8")).hexdigest()[:12],
               state_head=payload["state"][-160:], action_head=(payload.get("action") or "")[:160])
    if not url or not token:
        _write(dict(rec, status="no_config"))
        return
    if not _inflight.acquire(blocking=False):
        _write(dict(rec, status="skipped_inflight"))
        return
    t0 = time.monotonic()
    try:
        req = urllib.request.Request(url.rstrip("/") + "/v1/judge", data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                     headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as r:
            body = json.loads(r.read().decode("utf-8"))
        _write(dict(rec, status="ok", http=200, roundtrip_ms=int((time.monotonic() - t0) * 1000), judge=body))
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode("utf-8", "replace")[:300]
        except Exception:  # noqa: BLE001
            detail = ""
        _write(dict(rec, status="http_error", http=e.code, roundtrip_ms=int((time.monotonic() - t0) * 1000), detail=detail))
    except Exception as e:  # noqa: BLE001
        _write(dict(rec, status="error", error=type(e).__name__, roundtrip_ms=int((time.monotonic() - t0) * 1000)))
    finally:
        _inflight.release()


def _fire(payload, meta):
    threading.Thread(target=_post, args=(payload, meta), daemon=True, name="ilang-judge").start()


def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(_text(c.get("text", "")) if isinstance(c, dict) else str(c) for c in content)
    return "" if content is None else str(content)


def pre_llm_call(**kw):
    try:
        sid = str(kw.get("session_id") or "")
        msg = _text(kw.get("user_message") or "")
        if not msg.strip():
            return None
        hist = kw.get("conversation_history") or []
        recent = []
        for m in hist[-6:]:
            if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
                continue
            t = _text(m.get("content")).strip()
            if t:
                recent.append(("用户：" if m["role"] == "user" else "机器人：") + t[:300])
        state = ("\n".join(recent[-4:]) + "\n" if recent else "") + "用户（本条）：" + msg[:2000]
        with _lock:
            _last_state[sid] = (time.time(), state)
            if len(_last_state) > 500:
                for k in sorted(_last_state, key=lambda k: _last_state[k][0])[:100]:
                    _last_state.pop(k, None)
        _fire({"caller": "feishu", "state": state[:6000], "action": "回复用户（回复内容尚未生成）"},
              {"hook": "pre_llm_call", "session_id": sid, "sender_id": str(kw.get("sender_id") or ""),
               "task_id": str(kw.get("task_id") or ""), "turn_id": str(kw.get("turn_id") or ""), "model": str(kw.get("model") or "")})
    except Exception as e:  # noqa: BLE001
        log.debug("ilang-judge pre_llm_call swallowed %s", type(e).__name__)
    return None


def pre_tool_call(**kw):
    try:
        sid = str(kw.get("session_id") or "")
        name = str(kw.get("tool_name") or "")
        args = kw.get("args")
        try:
            args_s = json.dumps(args, ensure_ascii=False)
        except Exception:  # noqa: BLE001
            args_s = str(args)
        with _lock:
            state = _last_state.get(sid, (0, ""))[1]
        _fire({"caller": "feishu", "state": (state or "（本会话没有记录到用户原话）")[:6000],
               "action": ("调用工具 %s，参数 %s" % (name, args_s))[:3000]},
              {"hook": "pre_tool_call", "session_id": sid, "tool_name": name,
               "task_id": str(kw.get("task_id") or ""), "tool_call_id": str(kw.get("tool_call_id") or "")})
    except Exception as e:  # noqa: BLE001
        log.debug("ilang-judge pre_tool_call swallowed %s", type(e).__name__)
    return None


def register(ctx):
    ctx.register_hook("pre_llm_call", pre_llm_call)
    ctx.register_hook("pre_tool_call", pre_tool_call)
    url, token = _config()
    log.info("ilang-judge registered (url=%s, token=%s, log=%s)", url or "-", "set" if token else "MISSING", _LOG)
