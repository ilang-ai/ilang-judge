# -*- coding: utf-8 -*-
"""Upload an export directory to the public observations dataset.

  python -m ilang_judge.upload --export ./export --repo i-Lang/ilang-judge-observations --token-file /root/.ilang-judge-hf-token

The token file holds one Hugging Face fine-grained token whose only permission is write access
to that dataset repository. Files are uploaded path for path (data/<caller>/<day>.jsonl,
daily/<caller>/<day>.json); a day already present is replaced, so re-running for the same day
is idempotent and a partial day is completed by the next run."""
import argparse
import os
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--export", default="export")
    ap.add_argument("--repo", default="i-Lang/ilang-judge-observations")
    ap.add_argument("--token-file", required=True)
    ap.add_argument("--message", default=None)
    a = ap.parse_args()
    token = open(a.token_file, encoding="utf-8").read().strip()
    if not token:
        sys.exit("empty token file")
    from huggingface_hub import CommitOperationAdd, HfApi
    files = []
    for root, _, names in os.walk(a.export):
        for n in names:
            if n.endswith((".jsonl", ".json")):
                p = os.path.join(root, n)
                files.append((p, os.path.relpath(p, a.export).replace(os.sep, "/")))
    if not files:
        sys.exit("nothing to upload")
    ops = [CommitOperationAdd(path_in_repo=rel, path_or_fileobj=p) for p, rel in files]
    msg = a.message or ("observations: " + ", ".join(sorted(rel for _, rel in files if rel.startswith("data/")))[:200])
    info = HfApi(token=token).create_commit(repo_id=a.repo, repo_type="dataset", operations=ops, commit_message=msg)
    print("uploaded", len(files), "files;", str(getattr(info, "oid", info))[:12])


if __name__ == "__main__":
    main()
