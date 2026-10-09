#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
"""Unit tests for scripts/check_links.py: every spelling of a section reference must be parsed."""
import importlib.util, unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "check_links.py"
spec = importlib.util.spec_from_file_location("check_links", SCRIPT)
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)


class SectionRefs(unittest.TestCase):
    def refs(self, text):
        return list(mod.section_refs(text))

    def test_backticked_form(self):
        self.assertEqual(self.refs("`COMMON-QT.md`の「target上の道具」に従う"), [("COMMON-QT.md", "target上の道具")])

    def test_consecutive_sections_are_all_taken(self):
        # the 3rd section used to be skipped: it was in COMMON-ORG.md, not COMMON.md
        self.assertEqual(self.refs("`COMMON.md`の「承認が必要な操作」「判断と合意の記録」「契約形態と納品物」に従います"),
                         [("COMMON.md", "承認が必要な操作"), ("COMMON.md", "判断と合意の記録"), ("COMMON.md", "契約形態と納品物")])

    def test_code_comment_forms_without_backticks(self):
        self.assertEqual(self.refs("# lddが無ければCOMMON.md「target上の道具」の代替を使う"), [("COMMON.md", "target上の道具")])
        self.assertEqual(self.refs("# COMMON.mdの「host上のQt tool」"), [("COMMON.md", "host上のQt tool")])

    def test_known_wrong_references_are_reported_against_the_real_headings(self):
        heads = {f: mod.headings(f) for f in ("COMMON.md", "COMMON-QT.md", "COMMON-ORG.md")}
        for f, sec, home in [("COMMON.md", "target上の道具", "COMMON-QT.md"), ("COMMON.md", "host上のQt tool", "COMMON-QT.md"),
                             ("COMMON.md", "plugin loadの判定", "COMMON-QT.md"), ("COMMON.md", "契約形態と納品物", "COMMON-ORG.md")]:
            self.assertNotIn(sec, heads[f]); self.assertIn(sec, heads[home])


if __name__ == "__main__":
    unittest.main()
