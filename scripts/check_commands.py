#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
"""Syntax-check every ```bash / ```sh block in the playbooks.

Placeholders written as <name> are replaced by PLACEHOLDER before the check, so
`bash -n` sees valid shell.  When shellcheck is on PATH (or SHELLCHECK points to
it) each block is also passed through `shellcheck -s bash`; findings at or above
--shellcheck-severity (default: error) are errors, others are not reported.
This is a syntax and static check only: it does not run the commands and does
not know whether a flag exists in a given Qt version.
Exit status: 1 if any error, else 0.
"""
import argparse, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDE_PREFIX = ("review", "docs/", "scripts/", "samples/")
PLACEHOLDER = re.compile(r"(?<!<)<[^<>\s$\"'|;&`][^<>\n$\"|;&`]*>")   # <app>, <base commit or branch>; not `sort < in > out`, not <<'EOF'


def blocks(text):
    for m in re.finditer(r"^( *)```(bash|sh)\n(.*?)^\1```", text, re.M | re.S):
        ind = m.group(1)
        body = "".join(l[len(ind):] if l.startswith(ind) else l for l in m.group(3).splitlines(True))
        yield text[: m.start()].count("\n") + 2, m.group(2), body


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--shellcheck-severity", choices=["error", "warning", "info", "style"], default="error")
    ap.add_argument("--require-shellcheck", action="store_true", help="shellcheckが無ければerror（bash -nだけの結果を合格にしない）")
    ap.add_argument("files", nargs="*")
    o = ap.parse_args(argv)
    sc = os.environ.get("SHELLCHECK") or shutil.which("shellcheck")
    if o.require_shellcheck and not sc:
        print("blocks=0 errors=1 shellcheck=not found: install shellcheck or set SHELLCHECK=<path> (ALLOW_NO_SHELLCHECK=1 in check_all.sh skips this)")
        return 1
    files = [Path(f) for f in o.files] if o.files else sorted(
        p for p in ROOT.rglob("*.md") if not p.relative_to(ROOT).as_posix().startswith(EXCLUDE_PREFIX))
    errors, n = [], 0
    for p in files:
        rel = p.resolve().relative_to(ROOT).as_posix() if p.resolve().is_relative_to(ROOT) else str(p)
        for line, lang, body in blocks(p.read_text()):
            n += 1
            src = PLACEHOLDER.sub("PLACEHOLDER", body)
            with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as f:
                f.write(src); fn = f.name
            try:
                r = subprocess.run(["bash", "-n", fn], capture_output=True, text=True)
                if r.returncode:
                    msg = r.stderr.strip().splitlines()[0].replace(fn, "block")
                    errors.append(f"{rel}:{line}: bash -n: {msg}")
                    continue
                if sc:
                    r = subprocess.run([sc, "-s", "bash", "-S", o.shellcheck_severity, "-f", "gcc", fn], capture_output=True, text=True)
                    for ln in r.stdout.splitlines():
                        errors.append(f"{rel}:{line}: shellcheck: " + ln.replace(fn + ":", "block line "))
            finally:
                os.unlink(fn)
    for e in errors:
        print("ERROR", e)
    print(f"blocks={n} errors={len(errors)} shellcheck={'yes' if sc else 'not found (bash -n only)'}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
