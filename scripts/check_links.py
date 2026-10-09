#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
"""Check cross-references inside the corpus.

- [text](path.md) links and `dir/file.md` code spans must point to an existing file.
- `COMMON.md`の「節」 (also COMMON-QT, COMMON-ORG, START-HERE, README, PLAYBOOK-TEMPLATE)
  must name a ## or ### heading of that file. Consecutive 「節」「節」 are all checked, and so are
  the forms without backticks or の that appear in code comments (COMMON.md「節」).
- `GLOSSARY.md`の「用語」 must name a bold term defined in GLOSSARY.md.
- `scripts/...` and `samples/...` code spans must exist.
Exit status: 1 if any broken reference, else 0.
"""
import re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDE_PREFIX = ("review", "docs/", "scripts/", "samples/")
SECTION_FILES = ["COMMON.md", "COMMON-QT.md", "COMMON-ORG.md", "START-HERE.md", "README.md", "PLAYBOOK-TEMPLATE.md", "INDEX.md"]
TEMPLATE_PLACEHOLDERS = {"節名", "X", "…", "<節名>"}
TOP_DIRS = {d.name for d in ROOT.iterdir() if d.is_dir() and not d.name.startswith(".")}


def headings(path):
    t = (ROOT / path).read_text()
    return {m.group(1).strip() for m in re.finditer(r"^#{2,3} (.+)$", t, re.M)}


def glossary_terms():
    t = (ROOT / "GLOSSARY.md").read_text()
    terms = set()
    for m in re.finditer(r"^- \*\*(.+?)\*\*", t, re.M):
        name = m.group(1)
        terms.add(name)
        terms.add(re.sub(r"[（(].*$", "", name).strip())
        for part in re.split(r"\s*/\s*|、", re.sub(r"[（(].*$", "", name)):
            terms.add(part.strip())
    for m in re.finditer(r"^#{2,3} (.+)$", t, re.M):
        terms.add(m.group(1).strip())
    return terms


def section_refs(text):
    """Yield (file, section) for `COMMON.md`の「節」「節」…, COMMON.md「節」 and COMMON.mdの「節」."""
    for m in re.finditer(r"`?([A-Z][A-Z-]*\.md)`?の?((?:「[^」]+」)+)", text):
        for sec in re.findall(r"「([^」]+)」", m.group(2)):
            yield m.group(1), sec


def main():
    heads = {f: headings(f) for f in SECTION_FILES if (ROOT / f).exists()}
    gterms = glossary_terms()
    errors = []
    files = sorted(p for p in ROOT.rglob("*.md") if not p.relative_to(ROOT).as_posix().startswith(EXCLUDE_PREFIX))
    for p in files:
        rel = p.relative_to(ROOT).as_posix()
        t = p.read_text()
        for m in re.finditer(r"\[[^\]]*\]\(([^)\s]+\.md)(?:#[^)]*)?\)", t):
            target = m.group(1)
            if target.startswith("http"):
                continue
            if not ((ROOT / target).exists() or (p.parent / target).exists()):
                errors.append(f"{rel}: link to missing file {target}")
        for m in re.finditer(r"`((?:[a-z]+/)+[A-Za-z0-9_.-]+\.(?:md|py|sh))`", t):
            if m.group(1).split("/")[0] not in TOP_DIRS:
                continue   # paths inside the user's project or generated files (materials/..., qtbase/...)
            if not (ROOT / m.group(1)).exists():
                errors.append(f"{rel}: reference to missing file {m.group(1)}")
        # `COMMON.md`の「節」「節」…, and the forms used in code comments: COMMON.md「節」, COMMON.mdの「節」
        for f, sec in section_refs(t):
            if sec in TEMPLATE_PLACEHOLDERS:
                continue
            if f == "GLOSSARY.md":
                if sec not in gterms:
                    errors.append(f"{rel}: GLOSSARY.md has no term 「{sec}」")
            elif f in heads and sec not in heads[f]:
                where = [g for g in heads if sec in heads[g]]
                errors.append(f"{rel}: {f} has no heading 「{sec}」" + (f" (it is in {', '.join(where)})" if where else ""))
    for e in errors:
        print("ERROR", e)
    print(f"files={len(files)} errors={len(errors)}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
