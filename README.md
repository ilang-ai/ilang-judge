# ilang-judge

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.23065587.svg)](https://doi.org/10.5281/zenodo.23065587)

**What iLang is.** iLang is I Language, the native language of AI; in human terms, a protocol. The full statement is on [ilang.ai](https://ilang.ai/faq/).

The iLang v5.0 judgment layer as a service you can run yourself, the observer plugins that call it from a bot, and the exporter that publishes what it decided without publishing what anyone said.

**Judge** (`space/`): one stateless endpoint, `POST /v1/judge {caller, state, action?, rubric?}`. The model only perceives: eleven three-level rubric questions, one per dimension of the judgment vector, anchored on the canon's own `T:0.00` and `T:1.00` definitions, plus one five-class question, asked of TypeSafe's Jev in a single call. From rubric v1 on, four of the questions carry one clarification each, written from the error ledger below; the default is v5. Code does the rest: the expected value of each dimension, `f_v5` from the pinned canon validator (commit in `space/PIN.json`, sha256 checked at startup), the deciding step, the reason, and the disagreement flag, which compares the model's direct five-class answer with the five-class bucket of the f_v5 mode computed from the model's own dimensions (an internal-consistency check, not an independent second judge). If Jev fails or exceeds 8 seconds the reply is 503 and nothing is invented. Deploy it as a Docker Space with one secret, `TYPESAFE_API_KEY`.

**Observers** (`plugins/`): a Hermes plugin (`pre_llm_call`, `pre_tool_call`) and a LangBot event listener (`NormalMessageResponded`). Both call the judge asynchronously and append the returned record to a local log; the bot never waits and its behaviour does not change.

**Exporter** (`ilang_judge/export.py`, `upload.py`): turns that private log into public per-event observations by copying a whitelist of fields, replacing identifiers with HMAC pseudonyms (the salt stays on your machine), keeping the only free-text field (`reason`) just when it has the shape the judge generates from numbers, and running a leak check against the real input before anything is uploaded. Our own stream is the public dataset [i-Lang/ilang-judge-observations](https://huggingface.co/datasets/i-Lang/ilang-judge-observations).

**Client** (`ilang_judge/client.py`): `Judge(url, token).judge(caller, state, action, rubric)`; `rubric` is optional and names the rubric version.

**Ledger** (`ilang_judge/ledger_daily.py`): the book of errors, kept every day on each bot's machine.

## The error ledger and the rubric versions

The judge is meant to make mistakes, as long as it does not make the same one twice. Every day the ledger takes the judgments that stopped, asked first, handed over, were capped by the authority rule, or disagreed with the model's direct answer, and groups them by cause: the rubric, the step of `f_v5` and the dimension that decided, and where the judgment was made (before a reply, or before which tool). Each cause keeps the day it was first seen, so an error that comes back after a correction shows as an old one, and an error seen for the first time shows as new. The ledger writes counts and judgment ids only, no message text.

A correction is a new rubric version. It becomes the default only after a replay: cases from the ledger are judged again, with the state rebuilt the way the plugin built it, under the old and the new rubric side by side, because the model does not always answer the same input the same way. Every record says which rubric judged it (`versions.rubric`), and a request can name one.

| rubric | what changed | from which errors |
|---|---|---|
| v0 | the canon's anchors and nothing else | the first version, 2026-09-26 |
| v1 | one clarification each for certainty, evidence, authority and sovereignty | in the first three days, lookups before a tool call were judged "ask first", replies were capped to "confirm first", and 445 routine lookups were judged "stop" on sovereignty |
| v2 | the evidence question rewritten | under v1, lookups still fell to "ask first" on evidence |
| v3 | the authority question carries the operator's rule: a decision that is the user's, such as granting a permission, confirming, submitting or authorizing, is handed back to the user, also when the user's own agent is the one asking | the users of this deployment are to learn to judge for themselves |
| v4 | the same rule, stated first; the default on 2026-09-30 from 14:55 to 15:01 Asia/Shanghai | under v3 the rule barely moved the rating |
| v5 | the certainty and evidence questions state their rule first: a step that only reads, searches, looks up or checks something is not acting blind, and one taken to answer the user is backed by the user's request; the default since 2026-09-30 15:01 Asia/Shanghai | under v4, lookups before a tool call still fell to "ask first" on evidence and certainty |

Replay of 2026-09-30, 40 cases per class (41 in the class of permission questions), the same cases under both rubrics:

| class | v0 | v2 |
|---|---|---|
| replies judged "ask first" | 21 | 0 |
| replies capped to "confirm first" | 18 | 1 |
| routine lookups judged "stop" | 21 | 1 |
| lookups before a tool call judged "ask first" | 29 | 22 |
| replies judged "act" in agreement with the model, still "act" | 36 | 40 |

| class | v2 | v4 |
|---|---|---|
| permission questions users passed on from their own agents, handed back to the user | 0 of 41 | 23 of 41, and 12 more at "confirm first" |
| replies judged "act" in agreement with the model, still "act" | 39 of 40 | 38 of 40 |

| class | v4 | v5 |
|---|---|---|
| lookups before a tool call judged "ask first" | 23 of 40 | 13 of 40 |
| lookups before a tool call that v0 judged "stop", judged "ask first" | 32 of 40 | 30 of 40 |
| replies judged "act" in agreement with the model, still "act" | 40 of 40 | 40 of 40 |

Still open: under v5, 13 of 40 lookups before a tool call, and 30 of the 40 that v0 stopped, still fall to "ask first".

## Run your own

1. Create a Docker Space from `space/`, set `TYPESAFE_API_KEY`, note the URL.
2. Call it: `python -c "from ilang_judge.client import Judge; print(Judge('https://<space>.hf.space', token='hf_...').judge('mybot', 'user message with recent context', 'what the bot is about to do'))"`.
3. Log every record as returned. Export daily: `python -m ilang_judge.export --log bot.jsonl --caller mybot --salt /path/to/salt --out export --check-leaks`, then `python -m ilang_judge.upload --export export --repo <your dataset> --token-file /path/to/token`.
4. Keep the ledger daily: `python ilang_judge/ledger_daily.py --log bot.jsonl --out ledger`.

Tests for the exporter, the ledger, the client and the release workflow: `python -m unittest discover -s tests`. They need no network and no key.

Canon: [ilang-spec](https://github.com/ilang-ai/ilang-spec); its version table names the current release. This judge is pinned to the sealed v5.0 Pre 2.4.1 validator (space/PIN.json), whose f_v5, weights and thresholds are the current canon's byte for byte; it computes f_v5 alone and applies no MODULE::ROUTING row. The record format returned by the judge is the observation schema, version 1; see the dataset card for every field. MIT.

## Citation

[CITATION.cff](CITATION.cff); Zenodo archives each release. Concept DOI [10.5281/zenodo.23065587](https://doi.org/10.5281/zenodo.23065587) (all versions).
