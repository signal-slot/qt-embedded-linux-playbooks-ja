#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
"""Static checks for the Qt playbook corpus.

This intentionally checks safety and mechanically detectable correctness only;
it does not claim that a shell command is valid for every Qt version.
"""

from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {"README.md", "COMMON.md", "COMMON-QT.md", "COMMON-ORG.md", "GLOSSARY.md", "INDEX.md", "SERVICE-COVERAGE.md", "START-HERE.md", "LICENSE.md", "PLAYBOOK-TEMPLATE.md"}
SECTIONS = ["目的", "前提条件", "入力", "実行手順", "判定基準", "証拠", "終了条件", "成果物", "次のPlaybook"]
FOOTER = "このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。"
TRADEMARK = "QtはThe Qt Company Ltd.およびその子会社の登録商標です。"
# Log strings that exist only in one Qt major/minor line; using them as the sole pass
# criterion for the other line is a known defect class. Key: pattern, value: note.
VERSION_BOUND_STRINGS = {
    r"Using QRhi with backend": "Qt 5.15 (QSG_RHI=1) and Qt 6.0-6.4 only; Qt 6.5+ prints 'Creating QRhi with backend'",
    r"Frame rendered with '": "Qt 5.15 only; Qt 6.10 prints 'frame rendered in'",
    r"QQmlImports\(": "Qt 5.15 only; Qt 6 uses category qt.qml.import",
    r"QFactoryLoader::QFactoryLoader\(\)": "Qt 5.15 only; Qt 6 uses category qt.core.plugin.factoryloader",
    r"xunitxml": "deprecated; use junitxml on Qt 5.15 and Qt 6",
    r"libqwayland-(generic|egl)\.so": "Qt <= 6.9 only; Qt 6.10 ships libqwayland.so",
    r"VK_KHR_display_surface": "no such extension; use VK_KHR_display",
    r"Could not find QML module": "string does not exist in Qt source",
}


def playbooks():
    return sorted(
        p for p in ROOT.rglob("*.md")
        if p.name not in EXCLUDED
        and not str(p.relative_to(ROOT)).startswith("review-")
        and not str(p.relative_to(ROOT)).startswith("scripts/")
        and not str(p.relative_to(ROOT)).startswith("docs/")
    )


def main():
    errors = []
    warnings = []
    index = (ROOT / "INDEX.md").read_text()
    indexed = dict(re.findall(r"\[([^\]]+)\]\(([^)]+\.md)\)", index))
    indexed = {path: title for title, path in indexed.items()}

    for path in playbooks():
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text()
        lines = text.splitlines()

        # H1 must match INDEX title
        h1 = lines[0][2:].strip() if lines and lines[0].startswith("# ") else ""
        if rel in indexed and indexed[rel] != h1:
            errors.append(f"{rel}: H1 '{h1}' != INDEX '{indexed[rel]}'")

        # Section order
        found = [m.group(1) for m in re.finditer(r"^## (.+)$", text, re.M)]
        if found != SECTIONS:
            errors.append(f"{rel}: sections {found} != expected order")

        if FOOTER not in text:
            errors.append(f"{rel}: footer missing or altered")
        if TRADEMARK not in text:
            errors.append(f"{rel}: trademark notice missing")
        # Section bodies (text between "## X" and the next "## ")
        sections = {}
        for m in re.finditer(r"^## (.+?)\n(.*?)(?=^## |\Z)", text, re.M | re.S):
            sections[m.group(1).strip()] = m.group(2)

        # 終了条件: 所要の目安 with the three parts (agent / 人 / 承認待ち)
        end = sections.get("終了条件", "")
        if "所要の目安" not in end:
            errors.append(f"{rel}: 終了条件 lacks 所要の目安")
        elif not all(k in end for k in ("agentの実行時間", "人の指示と確認", "承認待ち")):
            errors.append(f"{rel}: 所要の目安 lacks one of agentの実行時間 / 人の指示と確認 / 承認待ち")

        # 判定基準: 人が確認する3点 with exactly three sub-items, one marked for PM
        judge = sections.get("判定基準", "")
        m = re.search(r"^- 人が確認する3点[^\n]*\n((?:  (?:-|\d+\.) [^\n]*\n?)+)", judge, re.M)
        if not m:
            errors.append(f"{rel}: 判定基準 lacks 人が確認する3点")
        else:
            items = re.findall(r"^  (?:-|\d+\.) ", m.group(1), re.M)
            if len(items) != 3:
                errors.append(f"{rel}: 人が確認する3点 has {len(items)} items")
            if "（PMが確認できる点）" not in m.group(1):
                warnings.append(f"{rel}: 人が確認する3点 has no （PMが確認できる点） item")

        # 成果物: 顧客向け要約の読み替え 1〜8
        deliv = sections.get("成果物", "")
        if "読み替え" not in deliv:
            errors.append(f"{rel}: 成果物 lacks 顧客向け要約の読み替え")
        else:
            nums = set(int(n) for n in re.findall(r"(?:^\s*|[、。:：]\s*|\s)([1-8])(?:\.|行目)", deliv, re.M))
            if not {1, 2, 3, 4, 5, 6, 7, 8} <= nums:
                errors.append(f"{rel}: 読み替え does not cover lines 1-8 (found {sorted(nums)})")

        # 証拠: 根拠（source位置） sub-heading
        if "### 根拠（source位置）" not in sections.get("証拠", ""):
            errors.append(f"{rel}: 証拠 lacks '### 根拠（source位置）'")
        else:
            konkyo = sections["証拠"].split("### 根拠（source位置）", 1)[1].strip().splitlines()
            first = konkyo[0] if konkyo else ""
            m = re.match(r"- 検証状況: (scenario実行済み|command実行済み|source照合済み|未検証)", first)
            if not m:
                errors.append(f"{rel}: 根拠 does not start with '- 検証状況: <区分>'")
            else:
                idx_label = re.search(r"\]\(" + re.escape(rel) + r"\)（検証状況: ([^）]+)）", index)
                if not idx_label or idx_label.group(1) != m.group(1):
                    errors.append(f"{rel}: INDEX 検証状況 '{idx_label.group(1) if idx_label else None}' != {m.group(1)}")

        # Evidence must not be written relative to cwd
        if re.search(r"(?:^|[\s>])(?:tee|>+)\s+evidence/", text):
            errors.append(f"{rel}: repository-relative evidence output")
        if re.search(r"\$EV\b", text) and not re.search(r"(?:^|;)\s*(?:export\s+)?EV=", text, re.M):
            errors.append(f"{rel}: uses $EV without defining EV=")
        if re.search(r"EV=", text) and not re.search(r'mkdir -p "\$EV"', text):
            warnings.append(f"{rel}: EV defined but no mkdir -p \"$EV\"")

        # Every block that pipes into tee must keep the real command's exit code
        # (each block is meant to run on its own, so the rule in COMMON.md is not enough)
        for bm in re.finditer(r"```(?:bash|sh)\n(.*?)```", text, re.S):
            block = bm.group(1)
            if re.search(r"\|\s*tee\b", block) and "pipefail" not in block and "PIPESTATUS" not in block:
                errors.append(f"{rel}:{text[:bm.start()].count(chr(10)) + 1}: '| tee' block without set -o pipefail or PIPESTATUS")

        # Privileged / persistent operations need an approval note somewhere in the file
        if re.search(r"\b(?:sudo|mount\s+-t\s+debugfs|renderdoccmd\s+vulkanlayer\s+--register|devtool\s+modify|pip\s+install|aqt\s+install|apt(?:-get)?\s+install|dnf\s+install)\b", text):
            if "承認" not in text:
                errors.append(f"{rel}: privileged or persistent operation lacks approval note")

        # Flaky-rate measurement with until-fail is impossible
        if re.search(r"ctest[^\n]*--repeat\s+until-fail", text) and "fail率" in text:
            errors.append(f"{rel}: until-fail cannot measure failure rate")

        # GUI app launched in a pipeline without timeout (heuristic)
        for i, ln in enumerate(lines, 1):
            if re.search(r"(?:^|\s)\./(?:build[^/\s]*/|install/bin/|tree-[^/\s]+/bin/)?(?:app|poc|sample|<app>|repro\w*)\b[^|\n]*\|\s*(?:tee|grep|head|sort)", ln) and "timeout" not in ln:
                errors.append(f"{rel}:{i}: application launched into a pipeline without timeout")

        # Version-bound log strings used without any version qualifier nearby
        for pat, note in VERSION_BOUND_STRINGS.items():
            for m in re.finditer(pat, text):
                ctx = text[max(0, m.start() - 400): m.end() + 400]
                if not re.search(r"5\.15|QSG_RHI=1|6\.\d+|Qt 5|version", ctx):
                    warnings.append(f"{rel}: '{m.group(0)}' used without version qualifier ({note})")

        # Lowercase-only grep on qmllint/compiler output
        if re.search(r"grep\s+-c(?:E)?\s+[\"'][^\"']*\b(?:warning|error)\b[^\"']*[\"']", text):
            warnings.append(f"{rel}: 'grep -c' on lowercase warning/error; qmllint prints 'Warning:'/'Error:' (use -i or ^(Warning|Error):)")

        # Count-based checks need a non-zero precondition
        if re.search(r"grep\s+-c[^\n]*(warning|error)|grep\s+-c[^\n]*QRhi", text) and "0件" not in text:
            warnings.append(f"{rel}: count-based diagnostic check requires non-zero precondition/version guard")

        # Root-cause taxonomy should appear in pass criteria for investigation playbooks
        if rel.startswith(("debugging/", "testing/investigate", "upstream/investigate")) and "Strong hypothesis" not in text:
            warnings.append(f"{rel}: investigation playbook does not reference COMMON root-cause taxonomy")

    files = {p.relative_to(ROOT).as_posix() for p in playbooks()}
    missing = sorted(files - set(indexed))
    if missing:
        errors.append("INDEX.md missing: " + ", ".join(missing))

    for item in errors:
        print("ERROR", item)
    for item in warnings:
        print("WARN ", item)
    print(f"checked={len(files)} errors={len(errors)} warnings={len(warnings)}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
