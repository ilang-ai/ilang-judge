# ilang-judge

The iLang v5.0 judgment layer as a service you can run yourself, the observer plugins that call it from a bot, and the exporter that publishes what it decided without publishing what anyone said.

**Judge** (`space/`): one stateless endpoint, `POST /v1/judge {caller, state, action?}`. The model only perceives: eleven three-level rubric questions, one per dimension of the judgment vector, anchored on the canon's own `T:0.00` and `T:1.00` definitions (rubric v0), plus one five-class question, asked of TypeSafe's Jev in a single call. Code does the rest: the expected value of each dimension, `f_v5` from the pinned canon validator (commit in `space/PIN.json`, sha256 checked at startup), the deciding step, the reason, and the disagreement flag, which compares the model's direct five-class answer with the five-class bucket of the f_v5 mode computed from the model's own dimensions (an internal-consistency check, not an independent second judge). If Jev fails or exceeds 8 seconds the reply is 503 and nothing is invented. Deploy it as a Docker Space with one secret, `TYPESAFE_API_KEY`.

**Observers** (`plugins/`): a Hermes plugin (`pre_llm_call`, `pre_tool_call`) and a LangBot event listener (`NormalMessageResponded`). Both call the judge asynchronously and append the returned record to a local log; the bot never waits and its behaviour does not change.

**Exporter** (`ilang_judge/export.py`, `upload.py`): turns that private log into public per-event observations by copying a whitelist of fields, replacing identifiers with HMAC pseudonyms (the salt stays on your machine), keeping the only free-text field (`reason`) just when it has the shape the judge generates from numbers, and running a leak check against the real input before anything is uploaded. Our own stream is the public dataset [i-Lang/ilang-judge-observations](https://huggingface.co/datasets/i-Lang/ilang-judge-observations).

**Client** (`ilang_judge/client.py`): `Judge(url, token).judge(caller, state, action)`.

## Run your own

1. Create a Docker Space from `space/`, set `TYPESAFE_API_KEY`, note the URL.
2. Call it: `python -c "from ilang_judge.client import Judge; print(Judge('https://<space>.hf.space', token='hf_...').judge('mybot', 'user message with recent context', 'what the bot is about to do'))"`.
3. Log every record as returned. Export daily: `python -m ilang_judge.export --log bot.jsonl --caller mybot --salt /path/to/salt --out export --check-leaks`, then `python -m ilang_judge.upload --export export --repo <your dataset> --token-file /path/to/token`.

Canon: [ilang-spec](https://github.com/ilang-ai/ilang-spec), sealed v5.0 Pre 2.4.1. The record format returned by the judge is the observation schema, version 1; see the dataset card for every field. MIT.
