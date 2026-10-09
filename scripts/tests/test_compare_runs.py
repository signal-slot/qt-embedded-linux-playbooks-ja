#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
"""Unit tests for scripts/compare_runs.py (python3 -m unittest discover -s scripts/tests)."""
import io, random, subprocess, sys, tempfile, unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "compare_runs.py"


def csv_text():
    random.seed(7)
    g = random.gauss
    out = ["metric,unit,run,value,condition,stat,timestamp"]

    def rows(metric, stat, cond, vals, unit="ms"):
        for i, v in enumerate(vals, 1):
            out.append(f"{metric},{unit},{i},{v},{cond},{stat},t")
    rows("frame_time", "run_over15", "baseA", [0] * 30, "count"); rows("frame_time", "run_over15", "afterA", [0] * 30, "count")
    rows("gui_frame_ms", "run_mean", "baseA", [g(4.5, 0.2) for _ in range(30)]); rows("gui_frame_ms", "run_mean", "afterA", [g(1.5, 0.1) for _ in range(30)])
    rows("frame_time", "run_over15", "baseC", [random.randint(0, 1) for _ in range(30)], "count"); rows("frame_time", "run_over15", "afterC", [random.randint(3, 6) for _ in range(30)], "count")
    rows("gui_frame_ms", "run_mean", "baseC", [g(4.5, 0.2) for _ in range(30)]); rows("gui_frame_ms", "run_mean", "afterC", [g(1.5, 0.1) for _ in range(30)])
    rows("frame_time", "run_over15", "baseG", [random.randint(4, 6) for _ in range(30)], "count"); rows("frame_time", "run_over15", "afterG", [0] * 30, "count")
    rows("gui_frame_ms", "run_mean", "baseG", [g(4.5, 0.2) for _ in range(30)]); rows("gui_frame_ms", "run_mean", "afterG", [g(4.5, 0.2) for _ in range(30)])
    rows("startup_total", "run", "baseD", [g(1000, 20) for _ in range(30)]); rows("startup_total", "run", "afterD", [g(1050, 20) for _ in range(30)])
    rows("startup_total", "run", "baseE", [g(1000, 20) for _ in range(30)]); rows("startup_total", "run", "afterE", [g(1200, 20) for _ in range(30)])
    rows("startup_total", "run", "baseF", [900, 950, 1000, 1050, 1100, 1200]); rows("startup_total", "run", "afterF", [950, 1000, 1050, 1100, 1150, 1300])
    rows("startup_total", "run", "baseH", [g(1000, 20) for _ in range(30)]); rows("startup_total", "run", "afterH", [g(800, 20) for _ in range(30)])
    rows("startup_total", "run", "baseI", [g(1000, 20) for _ in range(30)]); rows("startup_total", "run", "afterI", [g(975, 20) for _ in range(30)])
    rows("startup_total", "run", "baseJ", [g(1000, 20) for _ in range(30)]); rows("startup_total", "run", "afterJ", [g(800, 20) for _ in range(29)] + ["inf"])
    rows("frame_time", "run_over15", "baseK", [0] * 30, "count"); rows("frame_time", "run_over15", "afterK", [0] * 30, "count")
    rows("gui_frame_ms", "run_mean", "baseK", [g(4.5, 0.05) for _ in range(30)]); rows("gui_frame_ms", "run_mean", "afterK", [g(4.4, 0.05) for _ in range(30)])
    return "\n".join(out) + "\n"


class CompareRuns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False)
        cls.tmp.write(csv_text()); cls.tmp.close()

    def run_cmp(self, *args):
        r = subprocess.run([sys.executable, "-I", str(SCRIPT), self.tmp.name, *args], capture_output=True, text=True)
        return r.returncode, r.stdout.strip().splitlines()

    def test_frame_noninferior_and_headroom_decrease(self):
        rc, out = self.run_cmp("frame", "headroom", "baseA", "afterA", "--k", "1")
        self.assertEqual(out[-1], "採用可"); self.assertEqual(rc, 0)
        self.assertTrue(out[0].endswith("-> 悪化なし"), out[0])
        self.assertIn("[判定の種類] 正式", "\n".join(out))

    def test_frame_worse_beyond_margin(self):
        rc, out = self.run_cmp("frame", "headroom", "baseC", "afterC", "--k", "1")
        self.assertEqual(out[-1], "悪化"); self.assertTrue(out[0].endswith("-> 悪化"), out[0])

    def test_frame_improved(self):
        rc, out = self.run_cmp("frame", "headroom", "baseG", "afterG", "--k", "1")
        self.assertTrue(out[0].endswith("-> 改善"), out[0]); self.assertEqual(out[-1], "採用可")

    def test_single_worse_inside_margin_is_not_adopted_but_not_worse(self):
        rc, out = self.run_cmp("startup_total", "run", "baseD", "afterD", "--k", "1")
        self.assertEqual(out[-1], "採用不可"); self.assertIn("-> 悪化なし", out[1])

    def test_single_worse_beyond_margin(self):
        rc, out = self.run_cmp("startup_total", "run", "baseE", "afterE", "--k", "1")
        self.assertEqual(out[-1], "悪化"); self.assertEqual(rc, 0)

    def test_single_inconclusive_suggests_runs(self):
        rc, out = self.run_cmp("startup_total", "run", "baseF", "afterF", "--k", "1", "--stage1")
        self.assertEqual(out[-1], "未判定"); self.assertEqual(rc, 2)
        self.assertIn("run以上で再判定の目安", out[1]); self.assertIn("探索的", "\n".join(out))

    def test_single_improved(self):
        rc, out = self.run_cmp("startup_total", "run", "baseH", "afterH", "--k", "1")
        self.assertEqual(out[-1], "採用可")

    def test_single_significant_but_small_improvement_is_not_adopted(self):
        rc, out = self.run_cmp("startup_total", "run", "baseI", "afterI", "--k", "1")
        self.assertEqual(out[-1], "採用不可"); self.assertIn("[最小効果量]", "\n".join(out)); self.assertIn("-> 未満", "\n".join(out))
        rc, out = self.run_cmp("startup_total", "run", "baseI", "afterI", "--k", "1", "--margin", "1.01")
        self.assertEqual(out[-1], "採用可")

    def test_inf_run_is_a_failure_not_a_value(self):
        rc, out = self.run_cmp("startup_total", "run", "baseJ", "afterJ", "--k", "1")
        self.assertEqual(rc, 2); self.assertEqual(out[-1], "未判定"); self.assertTrue(out[0].startswith("[失敗run]"), out[0])
        self.assertIn("after=1", out[0])

    def test_frame_headroom_small_decrease_is_not_adopted(self):
        rc, out = self.run_cmp("frame", "headroom", "baseK", "afterK", "--k", "1")
        self.assertEqual(out[-1], "採用不可"); self.assertIn("改善幅", "\n".join(out))

    def test_margin_option_changes_verdict(self):
        rc, out = self.run_cmp("startup_total", "run", "baseD", "afterD", "--k", "1", "--margin", "1.02")
        self.assertEqual(out[-1], "悪化")

    def test_frame_improvement_alpha_is_divided_by_k_and_family(self):
        # baseA/afterA has one headroom metric: family = frame_time/run_over15 + gui_frame_ms = 2 tests
        rc, out = self.run_cmp("frame", "headroom", "baseG", "afterG", "--k", "3")
        self.assertIn("alpha=0.008333", out[0]); self.assertIn("判定(k=3, alpha=0.008333)", "\n".join(out))

    def test_p95_is_nearest_rank_and_matches_measure_sh(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("compare_runs", SCRIPT); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        harness = (SCRIPT.parents[1] / "performance" / "measurement-harness.md").read_text()
        self.assertIn("a[int((NR*95+99)/100)]", harness)   # the awk in measure.sh must use the same rank
        for n in list(range(1, 41)) + [59, 60, 61, 100, 101, 1000]:
            xs = [float(i) for i in range(n, 0, -1)]
            vals = "\n".join(str(x) for x in sorted(xs)) + "\n"
            awk = subprocess.run(["awk", "{a[NR]=$1} END{print a[int((NR*95+99)/100)]}"], input=vals, capture_output=True, text=True).stdout.strip()
            self.assertEqual(float(awk), mod.p95(xs), n)
            self.assertEqual(mod.p95(xs), float(-(-95 * n // 100)), n)   # ceil(0.95 n)-th smallest of 1..n
        self.assertEqual(mod.p95([float(i) for i in range(1, 12)]), 11.0)   # n=11: rank 11 (int(n*0.95+0.5) would give 10)

    def test_missing_rows_is_undetermined(self):
        rc, out = self.run_cmp("nothing", "run", "baseA", "afterA")
        self.assertEqual(rc, 2); self.assertTrue(out[-1].startswith("未判定"))


if __name__ == "__main__":
    unittest.main()
