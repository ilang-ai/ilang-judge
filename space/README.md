---
title: iLang Judge MVP
emoji: ⚖️
colorFrom: gray
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
---

# iLang judgment interface 0.3.1

The judge core is 0.3.1; the repository release is 0.3.2 (exporter changes only).

One endpoint, stateless: `POST /v1/judge` with `{"caller": "feishu", "state": "...", "action": "...", "rubric": "v5"}`;
`rubric` is optional and defaults to v5.

The model (TypeSafe Jev, `jev-latest`) only perceives: eleven three-level rubric questions, one per
dimension of the iLang v5.0 judgment vector (the level texts are the `T:0.00` and `T:1.00` anchors of
Part II §1 of the pinned canon, the middle level is "between the two, or unclear"; from rubric v1 on,
four questions carry one clarification each, written from the error ledger), plus one five-class question. Code does the rest: the expected value of each dimension, `f_v5` from the pinned
`ilang_judge_validator.py` (commit in `PIN.json`, sha256 checked at startup), the deciding step, the
reason, the disagreement flag (our five-class ≠ Jev's five-class, unless our mode is M5).

Nothing is stored here. The caller writes the returned record into its own log. If Jev times out
(8 s) or fails, the reply is 503 and nothing is invented.

`GET /healthz` reports the pin, the default rubric, the rubrics on offer and whether the key is present;
`GET /v1/rubric` returns every rubric and its clarifications. The only secret is `TYPESAFE_API_KEY`.
