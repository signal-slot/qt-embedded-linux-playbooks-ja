#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
"""Fixtures for scripts/check_plugin_load.sh: per-candidate failure lines, stale plugins, Qt 5 vs Qt 6.4+.

Line formats are those of qguiapplication.cpp (Attempting/Could not load/Could not find/Successfully loaded),
qfactoryloader.cpp (looking at, Ignoring QPA plugin due to mismatching Qt versions) and qlibrary.cpp (loaded library)
for 5.15.19 and 6.10.2 (python3 -m unittest discover -s scripts/tests)."""
import subprocess, tempfile, unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "check_plugin_load.sh"

LOGS = {
    # Qt 6.10: first candidate fails after being found, expected plugin loads -> pass
    "fallback_then_expected": """qt.qpa.plugin: Attempting to load Qt platform plugin "wayland" with arguments QList()
qt.core.library: "/usr/lib64/qt6/plugins/platforms/libqwayland-generic.so" loaded library
qt.qpa.plugin: Could not load the Qt platform plugin "wayland" in "" even though it was found.
qt.qpa.plugin: Attempting to load Qt platform plugin "xcb" with arguments QList()
qt.core.library: "/usr/lib64/qt6/plugins/platforms/libqxcb.so" loaded library
qt.qpa.plugin: Successfully loaded Qt platform plugin "xcb"
""",
    # Qt 6.10: the expected plugin itself fails, a fallback loads -> fail
    "expected_fails_fallback_loads": """qt.qpa.plugin: Attempting to load Qt platform plugin "eglfs" with arguments QList()
qt.core.library: "/usr/lib64/qt6/plugins/platforms/libqeglfs.so" loaded library
qt.qpa.plugin: Could not load the Qt platform plugin "eglfs" in "" even though it was found.
qt.qpa.plugin: Successfully loaded Qt platform plugin "xcb"
""",
    # Qt 6.10: a stale plugin of another Qt minor in the directory, expected plugin loads -> pass
    "stale_other_plugin": """qt.core.plugin.factoryloader: looking at "/usr/lib64/qt6/plugins/platforms/libqold.so"
qt.core.plugin.factoryloader: Got keys from plugin meta data QList("old")
qt.core.plugin.factoryloader: Ignoring QPA plugin due to mismatching Qt versions 393216 327680
qt.core.plugin.factoryloader: looking at "/usr/lib64/qt6/plugins/platforms/libqeglfs.so"
qt.core.plugin.factoryloader: Got keys from plugin meta data QList("eglfs")
qt.core.library: "/usr/lib64/qt6/plugins/platforms/libqeglfs.so" loaded library
qt.qpa.plugin: Successfully loaded Qt platform plugin "eglfs"
""",
    # Qt 6.10: the expected plugin is the stale one -> fail mismatching-qt-version
    "stale_expected_plugin": """qt.core.plugin.factoryloader: looking at "/usr/lib64/qt6/plugins/platforms/libqeglfs.so"
qt.core.plugin.factoryloader: Got keys from plugin meta data QList("eglfs")
qt.core.plugin.factoryloader: Ignoring QPA plugin due to mismatching Qt versions 393216 327680
qt.qpa.plugin: Could not find the Qt platform plugin "eglfs" in ""
This application failed to start because no Qt platform plugin could be initialized.
""",
    # Qt 5.15: dlopen of the expected plugin and no fail line -> pass
    "qt5_dlopen": """QFactoryLoader::QFactoryLoader() looking at "/opt/qt5/plugins/platforms/libqeglfs.so"
Got keys from plugin meta data ("eglfs")
loaded library "/opt/qt5/plugins/platforms/libqeglfs.so"
""",
    # Qt 5.15: another candidate not found, expected plugin dlopen'ed -> pass
    "qt5_other_candidate_missing": """qt.qpa.plugin: Could not find the Qt platform plugin "wayland" in ""
loaded library "/opt/qt5/plugins/platforms/libqxcb.so"
""",
    "qt5_not_found": """qt.qpa.plugin: Could not find the Qt platform plugin "eglfs" in ""
This application failed to start because no Qt platform plugin could be initialized.
""",
    "other_plugin_loaded": """qt.qpa.plugin: Successfully loaded Qt platform plugin "xcb"
""",
    "empty": "",
    # Qt 6.10: only dlopen, no Successfully loaded line (qt.qpa.plugin rule missing) -> undetermined
    "qt6_dlopen_only": """qt.core.library: "/usr/lib64/qt6/plugins/platforms/libqeglfs.so" loaded library
""",
}

CASES = [  # (log, qpa, qt version, expected exit, expected reason)
    ("fallback_then_expected", "xcb", "6.10.2", 0, "successfully-loaded"),
    ("expected_fails_fallback_loads", "eglfs", "6.10.2", 1, "found-but-integration-failed"),
    ("stale_other_plugin", "eglfs", "6.10.2", 0, "successfully-loaded"),
    ("stale_expected_plugin", "eglfs", "6.10.2", 1, "mismatching-qt-version"),
    ("qt5_dlopen", "eglfs", "5.15.19", 0, "dlopen-and-no-fail-line"),
    ("qt5_other_candidate_missing", "xcb", "5.15.19", 0, "dlopen-and-no-fail-line"),
    ("qt5_not_found", "eglfs", "5.15.19", 1, "plugin-not-found"),
    ("other_plugin_loaded", "eglfs", "6.10.2", 1, "other-plugin-loaded"),
    ("empty", "eglfs", "6.10.2", 2, "no-matching-lines-check-rule-files"),
    ("qt6_dlopen_only", "eglfs", "6.10.2", 2, "dlopen-only-check-qt.qpa.plugin-rule"),
]


class CheckPluginLoad(unittest.TestCase):
    def test_fixtures(self):
        with tempfile.TemporaryDirectory() as d:
            for name, qpa, qtv, rc, reason in CASES:
                log = Path(d) / f"{name}.log"
                log.write_text(LOGS[name])
                r = subprocess.run(["sh", str(SCRIPT), str(log), qpa, qtv], capture_output=True, text=True)
                last = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
                with self.subTest(name=name):
                    self.assertEqual(r.returncode, rc, r.stdout)
                    self.assertIn(f"reason={reason}", last)

    def test_other_candidate_lines_are_reported_not_failed(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "x.log"; log.write_text(LOGS["fallback_then_expected"])
            r = subprocess.run(["sh", str(SCRIPT), str(log), "xcb", "6.10.2"], capture_output=True, text=True)
            self.assertIn("other-candidate: ", r.stdout); self.assertNotIn("\nfail: ", r.stdout)


if __name__ == "__main__":
    unittest.main()
