# -*- coding: utf-8 -*-
"""The release workflow refuses to tag when .zenodo.json and CITATION.cff disagree (cross-repo-13 of
the 2026-11-26 audit).

The step "Read the version from CITATION.cff" is taken out of .github/workflows/release-on-version-change.yml
as it stands and run with bash in a scratch directory, the way GitHub runs a step (bash -e). No network,
no key; nothing is tagged, because the step that tags is not run. Skipped where no bash with sed is found.
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "release-on-version-change.yml")
STEP = "Read the version from CITATION.cff"


def step_script(path, name):
    with io.open(path, encoding="utf-8", newline="") as f:
        lines = f.read().split("\n")
    i = next(k for k, l in enumerate(lines) if l.strip() == "- name: " + name)
    j = next(k for k in range(i + 1, len(lines)) if lines[k].strip() == "run: |")
    indent, body = None, []
    for l in lines[j + 1:]:
        if not l.strip():
            body.append("")
            continue
        n = len(l) - len(l.lstrip(" "))
        if indent is None:
            indent = n
        if n < indent:
            break
        body.append(l[indent:])
    return "\n".join(body).rstrip("\n") + "\n"


def find_bash():
    candidates = [shutil.which("bash")]
    if os.name == "nt":
        # Git for Windows first: a bash.exe under WindowsApps or System32 is the WSL launcher, which does not
        # hand this process's environment (GITHUB_OUTPUT) to the step
        candidates.insert(0, os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Git", "bin", "bash.exe"))
    for c in candidates:
        if not c or not os.path.exists(c):
            continue
        if os.name == "nt" and os.path.basename(os.path.dirname(c)).lower() in ("windowsapps", "system32"):
            continue
        try:
            p = subprocess.run([c, "--noprofile", "--norc", "-c", "echo ab | sed -n 's/a/x/p'"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        except (OSError, subprocess.SubprocessError):
            continue
        if p.returncode == 0 and p.stdout.strip() == "xb":
            return c
    return None


BASH = find_bash()


@unittest.skipIf(BASH is None, "no bash with sed on this machine")
class ZenodoGuard(unittest.TestCase):
    def run_step(self, cff_version, zenodo=None, cff_text=None):
        """Run the step in a scratch directory; return (exit code, stderr, the step's outputs)."""
        with tempfile.TemporaryDirectory() as tmp:
            with io.open(os.path.join(tmp, "CITATION.cff"), "w", encoding="utf-8", newline="\n") as f:
                f.write(cff_text if cff_text is not None else 'cff-version: 1.2.0\ntitle: "x"\nversion: "%s"\n' % cff_version)
            if zenodo is not None:
                with io.open(os.path.join(tmp, ".zenodo.json"), "w", encoding="utf-8", newline="\n") as f:
                    f.write(zenodo if isinstance(zenodo, str) else json.dumps(zenodo, indent=2) + "\n")
            with io.open(os.path.join(tmp, "step.sh"), "w", encoding="utf-8", newline="\n") as f:
                f.write(step_script(WORKFLOW, STEP))
            env = dict(os.environ, GITHUB_OUTPUT="github_output.txt",
                       GIT_CEILING_DIRECTORIES=os.path.dirname(os.path.abspath(tmp)))
            p = subprocess.run([BASH, "--noprofile", "--norc", "-e", "step.sh"], cwd=tmp, env=env,
                               capture_output=True, text=True, timeout=60)
            outputs = ""
            out_path = os.path.join(tmp, "github_output.txt")
            if os.path.exists(out_path):
                with io.open(out_path, encoding="utf-8") as f:
                    outputs = f.read()
            return p.returncode, p.stderr, outputs

    def test_agreeing_versions_pass(self):
        code, err, outputs = self.run_step("2.3.2", {"title": "t", "description": "<p>a long text</p>", "version": "2.3.2",
                                                     "upload_type": "software"})
        self.assertEqual(code, 0, err)
        self.assertIn("version=2.3.2\n", outputs)
        self.assertIn("tagged=false\n", outputs)

    def test_disagreeing_versions_stop_before_any_output(self):
        # the case of ilang-dict 2.3.0: CITATION.cff moved on, .zenodo.json stayed behind
        code, err, outputs = self.run_step("2.3.0", {"title": "t", "version": "2.2.2"})
        self.assertEqual(code, 1)
        self.assertIn(".zenodo.json says 2.2.2, CITATION.cff says 2.3.0", err)
        self.assertNotIn("version=", outputs)       # the tag step reads this output; it never gets a version

    def test_no_zenodo_file_or_no_version_in_it_passes(self):
        code, err, outputs = self.run_step("0.3.2")
        self.assertEqual(code, 0, err)
        self.assertIn("version=0.3.2\n", outputs)
        code, err, outputs = self.run_step("0.3.2", {"title": "t", "upload_type": "software"})
        self.assertEqual(code, 0, err)
        self.assertIn("version=0.3.2\n", outputs)

    def test_this_repository_as_it_stands(self):
        with io.open(os.path.join(ROOT, "CITATION.cff"), encoding="utf-8", newline="") as f:
            cff = f.read()
        version = next(l.split(":", 1)[1].strip().strip('"') for l in cff.split("\n") if l.startswith("version:"))
        zenodo, zen_path = None, os.path.join(ROOT, ".zenodo.json")
        if os.path.exists(zen_path):
            with io.open(zen_path, encoding="utf-8", newline="") as f:
                zenodo = f.read()
        code, err, outputs = self.run_step(None, zenodo, cff_text=cff)
        self.assertEqual(code, 0, err)
        self.assertIn("version=%s\n" % version, outputs)


if __name__ == "__main__":
    unittest.main()
