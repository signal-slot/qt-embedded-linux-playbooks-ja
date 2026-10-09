#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
"""Run the measure.sh of performance/measurement-harness.md against a fake app: a run is a measurement
only when the app printed READY and op_end, produced samples and exited 0."""
import os, re, stat, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FAKE = """#!/bin/bash
[ "$FAKE_MODE" = noready ] || echo READY >&2
{ echo "refresh_hz 60.000"; echo "op_wait_ms 500"; echo op_begin; } >&2
[ "$FAKE_MODE" = nosample ] || for i in 1 2 3 4 5 6 7 8 9 10 11; do echo "frame_interval_ns ${i}000000" >&2; done
echo "headroom op_ns 3000000000 gui_cpu_ns 300000000 render_cpu_ns -1 frames 11" >&2
[ "$FAKE_MODE" = noend ] || echo op_end >&2
[ "$FAKE_MODE" = abort ] && kill -ABRT $$
exit "${FAKE_RC:-0}"
"""


def measure_sh():
    lines, on = [], False
    for line in (ROOT / "performance" / "measurement-harness.md").read_text().splitlines():
        if re.search(r"cat > \"\$EV/measure\.sh\" <<'SH'$", line):
            on = True
        elif line == "   SH":
            on = False
        elif on:
            lines.append(line[3:])
    return "\n".join(lines) + "\n"


class MeasureSh(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(); d = Path(self.dir.name)
        for name, text in (("measure.sh", measure_sh()), ("fakeapp", FAKE)):
            (d / name).write_text(text); (d / name).chmod(stat.S_IRWXU)
        self.assertTrue((d / "measure.sh").read_text().startswith("#!/bin/bash"))
        self.ev = d / "ev" / "t"

    def tearDown(self):
        self.dir.cleanup()

    def run_one(self, cond, **env):
        d = Path(self.dir.name)
        e = dict(os.environ, EVIDENCE_ROOT=str(d / "ev"), PLAYBOOK_NAME="t", APP=str(d / "fakeapp"), **env)
        r = subprocess.run([str(d / "measure.sh"), "frame_time", "1", cond], env=e, capture_output=True, text=True)
        csv = (self.ev / "measurements.csv").read_text() if (self.ev / "measurements.csv").exists() else ""
        return r.returncode, [l for l in csv.splitlines() if f",{cond}," in l]

    def test_normal_exit_is_measured_with_nearest_rank_p95(self):
        rc, rows = self.run_one("ok")
        self.assertEqual(rc, 0); self.assertIn("frame_time,ms,1,11.000,ok,run_p95", "\n".join(rows))   # n=11: rank 11

    def test_missing_ready_op_end_and_samples(self):
        for mode, code in (("noready", 2), ("noend", 3), ("nosample", 4)):
            rc, rows = self.run_one(mode, FAKE_MODE=mode)
            self.assertEqual(rc, code, mode); self.assertEqual(rows, [], mode)

    def test_abnormal_exit_after_op_end_is_not_a_measurement(self):
        for cond, env in (("abort", {"FAKE_MODE": "abort"}), ("timeout", {"FAKE_RC": "124"}), ("nonzero", {"FAKE_RC": "1"})):
            rc, rows = self.run_one(cond, **env)
            self.assertEqual(rc, 6, cond); self.assertEqual(rows, [], cond)
        self.assertIn("exit=134", (self.ev / "run-exit.txt").read_text())

    def test_abnormal_exit_can_be_allowed_explicitly(self):
        rc, rows = self.run_one("allowed", FAKE_MODE="abort", ALLOW_ABNORMAL_EXIT="1")
        self.assertEqual(rc, 0); self.assertTrue(rows)


if __name__ == "__main__":
    unittest.main()
