# -*- coding: utf-8 -*-
"""Minimal client for an iLang judge endpoint (the Space in space/ of this repository).

  from ilang_judge.client import Judge
  j = Judge("https://<your-space>.hf.space", token="hf_...")      # the Space owner's token if the Space is private
  record = j.judge(caller="mybot", state="the user's message with recent context", action="what the bot is about to do")
  replay = j.judge(caller="mybot", state="...", action="...", rubric="v4")   # name a rubric; without one the service uses its default

The record is the full observation the endpoint returns (mode, class5, reason, vector,
probabilities, confidence, jev_class5, disagree, judge_block, versions, latency_ms). Write it to
your own log as it is; ilang_judge.export turns such logs into public observations."""
import json
import urllib.error
import urllib.request


class JudgeError(Exception):
    def __init__(self, status, body):
        super().__init__("judge returned %s: %s" % (status, body[:200]))
        self.status, self.body = status, body


class Judge:
    def __init__(self, base_url, token=None, timeout=15):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _headers(self):
        h = {"Content-Type": "application/json"}
        if self.token:
            h["Authorization"] = "Bearer " + self.token
        return h

    def judge(self, caller, state, action=None, rubric=None):
        payload = {"caller": caller, "state": state}
        if action is not None:
            payload["action"] = action
        if rubric is not None:
            payload["rubric"] = rubric
        req = urllib.request.Request(self.base_url + "/v1/judge", data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                     headers=self._headers(), method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise JudgeError(e.code, e.read().decode("utf-8", "replace"))

    def health(self):
        req = urllib.request.Request(self.base_url + "/healthz", headers=self._headers())
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read().decode("utf-8"))
