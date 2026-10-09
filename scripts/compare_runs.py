#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
"""Compare two conditions in a playbook measurements.csv.

Usage:
  python3 -I scripts/compare_runs.py MEASUREMENTS.csv METRIC STAT BASE AFTER [K]
      [--k K] [--stage1] [--ratio R] [--boot-stat median|p95] [--min-n 30] [--seed 1]
  python3 -I scripts/compare_runs.py MEASUREMENTS.csv frame headroom BASE AFTER [K]

The CSV has the columns defined in COMMON.md:
  metric,unit,run,value,condition,stat,timestamp
Rows with metric == METRIC and stat == STAT are taken; condition selects the
group (BASE or AFTER).  Smaller values are assumed to be better (time, memory,
counts).  K is the number of changes tried against BASE (Bonferroni: alpha =
0.05/K); it can be given as the 6th positional argument or with --k.

Non-inferiority (悪化していないこと) is never concluded from the absence of a
significant worsening.  It needs a margin fixed before measuring and a
one-sided confidence bound (COMMON-QT.md "修正の採否の2段階"):
  margin M = max(--margin-abs, (--margin - 1) * median(base))
    --margin is a ratio (default 1.10: up to 10% worse than the baseline
    median is accepted); --margin-abs is an absolute amount in the metric's
    unit (default 1 for frame_time/run_over15, i.e. one more frame over
    1.5x the refresh interval per run; 0 otherwise).  Both are 経験則による
    仮置き: agree them with the user and write them in decision-log.md.
  bootstrap: 10000 resamples of each group; d = stat(after) - stat(base);
    L = 5th percentile, U = 95th percentile of d (one-sided 95% bounds).
  悪化なし (non-inferior) when U <= M; 悪化 when L > M (the worsening exceeds
  the margin even at the lower bound); otherwise 未判定, with the number of
  runs per group that would be needed if the spread stayed the same:
  n * ((U - d_hat) / (M - d_hat))^2 (d_hat = point estimate; when d_hat >= M
  no number of runs will make the change non-inferior).
  Rule of thumb printed as 目安; it is not a power calculation.

Single metric (last line is the verdict):
  n=<n1>,<n2> median <base>-><after> ...            (improvement test)
  [非劣性] ... -> 悪化なし | 悪化 | 未判定
  [最小効果量] 改善幅(base-after)=... margin=... -> 以上 | 未満   (only when the
    improvement test says 採用可)
  [判定の種類] 探索的 | 正式
  採用可 | 採用不可 | 悪化 | 未判定
  - 採用可 needs all three: (1) the improvement is significant: n >= --min-n
    (30) in both groups: two-sided Mann-Whitney U, alpha = 0.05/K (stage 2);
    5 <= n < --min-n with --stage1: the distributions do not overlap
    (max(after) < min(base)) and median(base)/median(after) >= R (stage 1;
    R defaults to 5 for headroom metrics, 10 otherwise); (2) the
    non-inferiority bound says 悪化なし; (3) minimum effect: the improvement
    stat(base) - stat(after) is at least the margin M (a significant but
    smaller improvement is 採用不可: no reason to keep the change).
  - 悪化: the non-inferiority bound says 悪化 (L > M).
  - 採用不可: non-inferior (U <= M) but not significantly better, or better
    by less than M.  A significant worsening that stays inside the margin is
    採用不可, not 悪化.
  - 未判定 (exit status 2): fewer than 5 runs in a group, or the
    non-inferiority bound is inconclusive (U > M >= L), even when the
    improvement test is significant: add runs.
  - [失敗run] base=<n> after=<n> then 未判定: a group contains inf (a run that
    never returned).  Failures are not measurements and are never compared.

frame headroom mode (one line per metric, last line is the verdict):
  1. [frame非劣性]: frame_time/run_over15 judged with the margin and the
     one-sided bound above (run_p95 is shown as an auxiliary line).  改善 when
     run_over15 is significantly smaller (Mann-Whitney U at the alpha of 2.
     for n >= 30, non-overlapping distributions for 5 <= n < 30).
  2. [headroom]: gui_frame_ms, render_frame_ms, qsg_gui_ms, qsg_render_ms,
     renderers_per_frame (stat run_mean), whichever exist for both conditions.
     Each is judged as in single-metric improvement test with stage 1 enabled
     and alpha = 0.05/(K*(m+1)), m = number of headroom metrics present (the
     verdict 採用可 can come from the frame-interval improvement of 1. or from
     any of the m headroom metrics, so these m+1 tests are one family); 減少 also
     needs the median improvement to be at least the margin (minimum effect);
     増加 is a significant increase.
  Verdict: 未判定 (after a [失敗run] line) if either condition has an inf
  value; 未判定 if a group has fewer than 5 runs or the frame-interval
  non-inferiority is inconclusive; 悪化 if the frame interval is worse beyond
  the margin, or a headroom metric increased and none decreased; 要判断 if one
  headroom metric decreased and another increased; 採用可 if the frame interval
  is non-inferior and either it improved or a headroom metric decreased; 未判定
  if only stage-1 "small difference" results are left; else 採用不可.
  [判定の種類] 探索的 (a group has fewer than --min-n runs: a decision made
  while developing; confirm with the final-vs-baseline 30-run comparison) or
  正式 (both groups have at least --min-n runs).

Bootstrap: the same 10000 resamples also give the two-sided 95% percentile
interval of d, reported as the effect size; stat is the median by default or
the 95th percentile (nearest-rank) with --boot-stat p95.
Values of inf (e.g. a freeze that never returned) are failures: they are
counted in [失敗run] and make the verdict 未判定 instead of entering the
statistics.  NaN rows and rows whose value is not a number (e.g. NA for a run
that never became ready) are skipped; count those runs in run-failures.txt.
Exit status: 0 when judged, 2 when 未判定.
Only the Python standard library is used.
"""

import argparse
import csv
import math
import random
import statistics
import sys

HEADROOM = ("gui_frame_ms", "render_frame_ms", "qsg_gui_ms", "qsg_render_ms", "renderers_per_frame")
STAGE1_MIN = 5


def p95(xs):
    """Nearest-rank 95th percentile: the ceil(0.95*n)-th smallest value, in integer arithmetic.
    measure.sh (performance/measurement-harness.md) uses the same rank: int((n*95+99)/100)."""
    s = sorted(xs)
    return s[max(0, (95 * len(s) + 99) // 100 - 1)]


def mann_whitney(a, b):
    """Return (p, u).  u > n1*n2/2 means the base values rank higher (after is smaller)."""
    n1, n2 = len(a), len(b)
    s = sorted([(x, 0) for x in a] + [(x, 1) for x in b])
    ranks, ties, i = [0.0] * len(s), 0.0, 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and s[j + 1][0] == s[i][0]:
            j += 1
        for k in range(i, j + 1):
            ranks[k] = (i + j) / 2 + 1
        t = j - i + 1
        ties += t ** 3 - t
        i = j + 1
    u = sum(r for r, (_, g) in zip(ranks, s) if g == 0) - n1 * (n1 + 1) / 2
    n = n1 + n2
    sd = math.sqrt(n1 * n2 / 12 * ((n + 1) - ties / (n * (n - 1))))
    p = math.erfc(abs(u - n1 * n2 / 2) / sd / math.sqrt(2)) if sd else 1.0
    return p, u


def load(path):
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            try:
                x = float(r["value"])
            except (ValueError, KeyError, TypeError):
                continue
            if not math.isnan(x):
                rows.append((r.get("metric"), r.get("stat"), r.get("condition"), x))   # infは最大値として残す
    return rows


def values(rows, metric, stat, cond):
    return [x for m, s, c, x in rows if m == metric and s == stat and c == cond]


def bootstrap(a, b, f, seed):
    """Sorted bootstrap distribution (10000) of f(after) - f(base)."""
    rnd = random.Random(seed)
    d = []
    for _ in range(10000):
        x = f(rnd.choices(b, k=len(b))) - f(rnd.choices(a, k=len(a)))
        d.append(x)   # infはsingle()/frame()が先に[失敗run]として除くので、ここには来ない
    d.sort()
    return d


def noninferior(a, b, f, seed, margin, margin_abs):
    """Non-inferiority of after (b) against base (a) with a margin.

    Returns (verdict, detail, d).  verdict: 悪化なし | 悪化 | 未判定.
    M = max(margin_abs, (margin - 1) * median(a)); one-sided 95% bounds L (5th
    percentile) and U (95th percentile) of the bootstrap distribution of
    f(b) - f(a).  悪化なし when U <= M, 悪化 when L > M, otherwise 未判定 with a
    rule-of-thumb number of runs per group.
    """
    ma = statistics.median(a) if a else float("nan")
    m = max(margin_abs, (margin - 1.0) * ma if math.isfinite(ma) and ma > 0 else 0.0)
    if len(a) < STAGE1_MIN or len(b) < STAGE1_MIN:
        return "未判定", f"n={len(a)},{len(b)}（各{STAGE1_MIN}以上が必要）", None, m
    d = bootstrap(a, b, f, seed)
    lo, hi = d[499], d[9499]
    point = f(b) - f(a)
    detail = f"差(after-base)={point:.3f} 片側95%下限={lo:.3f} 上限={hi:.3f} margin={m:.3f}"
    if hi <= m:
        return "悪化なし", detail, d, m
    if lo > m:
        return "悪化", detail + " marginを超える悪化", d, m
    n = min(len(a), len(b))
    if point < m and hi > point:
        need = math.ceil(n * ((hi - point) / (m - point)) ** 2)
        return "未判定", detail + f" 非劣性が未確立: 各{max(need, n + 1)} run以上で再判定の目安（ばらつきが同じ場合）", d, m
    return "未判定", detail + " 点推定がmarginを超える: runを足しても非劣性にならない見込み。変更を戻すか、marginをuserと再合意する", d, m


def nonfinite(xs):
    """Number of inf values: runs that never returned (freeze, timeout).  They are failures, not measurements."""
    return sum(1 for x in xs if not math.isfinite(x))


def judge(a, b, alpha, min_n, stage1, ratio):
    """Return (verdict, detail).  verdict: 採用可 | 悪化 | 採用不可 | 未判定 | 未判定-小差"""
    n1, n2 = len(a), len(b)
    ma, mb = statistics.median(a) if a else float("nan"), statistics.median(b) if b else float("nan")
    if n1 >= min_n and n2 >= min_n:
        p, u = mann_whitney(a, b)
        detail = f"stage2 MannWhitney p={p:.4g} alpha={alpha:.4g}"
        if p < alpha and u > n1 * n2 / 2:
            return "採用可", detail
        if p < alpha and u < n1 * n2 / 2:
            return "悪化", detail
        return "採用不可", detail
    if stage1 and n1 >= STAGE1_MIN and n2 >= STAGE1_MIN:
        r = (ma / mb) if mb > 0 else (math.inf if ma > 0 else 1.0)
        detail = f"stage1 range base=[{min(a):.3f},{max(a):.3f}] after=[{min(b):.3f},{max(b):.3f}] ratio(base/after)={r:.3g} need>={ratio:g}"
        if max(b) < min(a) and r >= ratio:
            return "採用可", detail
        if min(b) > max(a):
            return "悪化", detail
        return "未判定-小差", detail + " 差が小さい: 各30 run以上で再判定"
    return "未判定", f"n={n1},{n2}（stage1は各{STAGE1_MIN}以上、stage2は各{min_n}以上が必要）"


def single(o, rows):
    a = values(rows, o.metric, o.stat, o.base)
    b = values(rows, o.metric, o.stat, o.after)
    alpha = 0.05 / max(o.k, 1)
    ratio = o.ratio if o.ratio else (5.0 if o.metric in HEADROOM else 10.0)
    v, detail = judge(a, b, alpha, o.min_n, o.stage1, ratio)
    if not a or not b:
        print(f"未判定: n={len(a)},{len(b)}（{o.metric} {o.stat}の行が無い）")
        return 2
    if nonfinite(a) or nonfinite(b):
        print(f"[失敗run] {o.metric} {o.stat} base={nonfinite(a)} after={nonfinite(b)}（inf: 戻らなかったrun。測定値として比較しない。"
              "freeze、timeout、crashを分けて記録し、原因を直してから測り直す）")
        print("未判定")
        return 2
    f = statistics.median if o.boot_stat == "median" else p95
    nv, nd, d, m = noninferior(a, b, f, o.seed, o.margin, o.margin_abs if o.margin_abs is not None else 0.0)
    d = d if d is not None else bootstrap(a, b, f, o.seed)
    lo, hi = d[249], d[9749]
    print(f"n={len(a)},{len(b)} median {statistics.median(a):.3f}->{statistics.median(b):.3f} {detail} (k={o.k}) "
          f"bootstrap95%CI(after-base{'' if o.boot_stat == 'median' else ',p95'})=[{lo:.3f},{hi:.3f}]")
    print(f"[非劣性] {o.metric} {o.stat} {nd} -> {nv}")
    imp = f(a) - f(b)                      # 改善幅（base - after）。採用には非劣性marginと同じ幅以上が要る（最小効果量）
    eff_ok = imp >= m
    if v == "採用可":
        print(f"[最小効果量] 改善幅(base-after)={imp:.3f} margin={m:.3f} -> {'以上' if eff_ok else '未満'}")
    formal = len(a) >= o.min_n and len(b) >= o.min_n
    print(f"[判定の種類] {'正式（各' + str(o.min_n) + ' run以上）' if formal else '探索的（各' + str(o.min_n) + ' run未満。正式な採用と出荷判定には使わない）'}")
    if v == "採用可" and nv == "悪化なし":
        final = "採用可" if eff_ok else "採用不可"   # 有意だがmargin未満の改善は、変更を残す根拠にしない
    elif nv == "悪化":
        final = "悪化"
    elif nv == "悪化なし":
        final = "採用不可"   # 改善は有意でなく、悪化はmargin内（有意な悪化でもmargin内なら採用不可）
    else:
        final = "未判定"     # 非劣性が未確立なら、改善が有意でも採用可にしない
    print(final)
    return 2 if final == "未判定" else 0


def frame(o, rows):
    k = max(o.k, 1)
    out = []
    fa, fb = values(rows, "frame_time", "run_over15", o.base), values(rows, "frame_time", "run_over15", o.after)
    fail_a = sum(1 for _, _, c, x in rows if c == o.base and not math.isfinite(x))
    fail_b = sum(1 for _, _, c, x in rows if c == o.after and not math.isfinite(x))
    if fail_a or fail_b:
        print(f"[失敗run] base={fail_a} after={fail_b}（inf: 戻らなかったrun。測定値として比較しない。freeze、timeout、crashを分けて記録し、原因を直してから測り直す）")
        print("未判定")
        return 2
    present = [m for m in HEADROOM if values(rows, m, "run_mean", o.base) and values(rows, m, "run_mean", o.after)]
    # 採用可は「frame間隔の改善」か「headroom指標のどれかの減少」で出るので、この m+1 個の検定を1つの族としてαを割る
    alpha = 0.05 / (k * (len(present) + 1))
    fv, fd = judge(fa, fb, alpha, o.min_n, True, 1.0)   # 改善の検出。stage1は分布の重なりだけで見る
    nv, nd, _, fm = noninferior(fa, fb, statistics.median, o.seed, o.margin, o.margin_abs if o.margin_abs is not None else 1.0)
    frame_bad = nv == "悪化"
    frame_better = fv == "採用可" and nv == "悪化なし" and fa and fb and statistics.median(fa) - statistics.median(fb) >= fm   # 最小効果量: margin以上
    frame_known = nv != "未判定"
    fmed = f"median {statistics.median(fa):.3f}->{statistics.median(fb):.3f}" if fa and fb else ""
    out.append(f"[frame非劣性] frame_time run_over15 n={len(fa)},{len(fb)} {fmed} {nd} 改善の検定: {fd} -> "
               + ("悪化" if frame_bad else ("改善" if frame_better else ("悪化なし" if frame_known else "未判定"))))
    pa, pb = values(rows, "frame_time", "run_p95", o.base), values(rows, "frame_time", "run_p95", o.after)
    if pa and pb:
        out.append(f"[補助] frame_time run_p95 n={len(pa)},{len(pb)} median {statistics.median(pa):.3f}->{statistics.median(pb):.3f}")
    dec, inc, small = [], [], []
    for m in present:
        a, b = values(rows, m, "run_mean", o.base), values(rows, m, "run_mean", o.after)
        v, d = judge(a, b, alpha, o.min_n, True, o.ratio if o.ratio else 5.0)
        hm = max(o.margin_abs if o.margin_abs is not None else 0.0, (o.margin - 1.0) * statistics.median(a))
        if v == "採用可" and statistics.median(a) - statistics.median(b) < hm:
            v, d = "採用不可", d + f" 改善幅{statistics.median(a) - statistics.median(b):.3f}<margin{hm:.3f}"   # 最小効果量
        word = {"採用可": "減少", "悪化": "増加", "採用不可": "差なし", "未判定-小差": "未判定(差が小さい)"}.get(v, "未判定")
        (dec if word == "減少" else inc if word == "増加" else small if v == "未判定-小差" else []).append(m)
        out.append(f"[headroom] {m} run_mean n={len(a)},{len(b)} median {statistics.median(a):.3f}->{statistics.median(b):.3f} {d} -> {word}")
    if not present:
        out.append("[headroom] 指標が無い（measure.shのheadroom行を確認する）")
    formal = len(fa) >= o.min_n and len(fb) >= o.min_n
    out.append(f"[判定の種類] {'正式（各' + str(o.min_n) + ' run以上）' if formal else '探索的（各' + str(o.min_n) + ' run未満。正式な採用と出荷判定には使わない。finalとbaselineの30 runで確かめ直す）'}")
    if not frame_known:
        verdict = "未判定"
    elif frame_bad:
        verdict = "悪化"
    elif dec and inc:
        verdict = "要判断"
    elif inc:
        verdict = "悪化"
    elif frame_better or dec:
        verdict = "採用可"
    elif small:
        verdict = "未判定"
    else:
        verdict = "採用不可"
    out.append(f"判定(k={k}, alpha={alpha:.4g}): " + (
        f"frame間隔{'改善' if frame_better else '悪化なし'}、headroom減少: {','.join(dec) or 'なし'}" if verdict == "採用可" else
        f"headroom減少: {','.join(dec)}、増加: {','.join(inc)}" if verdict == "要判断" else
        "frame間隔が悪化" if verdict == "悪化" and frame_bad else
        f"headroom増加: {','.join(inc)}" if verdict == "悪化" else
        ("frame間隔の非劣性が未確立（[frame非劣性]の行の目安までrunを足す）" if nv == "未判定" else "差が小さい: 各30 run以上で再判定") if verdict == "未判定" else
        "frame間隔もheadroomも有意に動かない"))
    out.append(verdict)
    print("\n".join(out))
    return 2 if verdict == "未判定" else 0


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("csv")
    ap.add_argument("metric")
    ap.add_argument("stat")
    ap.add_argument("base")
    ap.add_argument("after")
    ap.add_argument("k_pos", nargs="?", type=int, help="試した変更の数（--kと同じ）")
    ap.add_argument("--boot-stat", choices=["median", "p95"], default="median")
    ap.add_argument("--min-n", type=int, default=30)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--k", type=int, default=None, help="試した変更の数。alpha=0.05/k（Bonferroni）")
    ap.add_argument("--stage1", action="store_true", help="5〜(min-n − 1) runで大差の判定（COMMON-QT.mdの2段階の1段目）を行う")
    ap.add_argument("--ratio", type=float, default=0.0, help="stage1で要る中央値の比。既定はheadroom指標5、その他10")
    ap.add_argument("--margin", type=float, default=1.10, help="非劣性margin（比）。既定1.10: baseline中央値の10%%までの悪化を許す（経験則による仮置き）")
    ap.add_argument("--margin-abs", type=float, default=None, help="非劣性margin（絶対値、指標の単位）。既定はrun_over15で1、その他0。比との大きい方を使う")
    o = ap.parse_args(argv)
    o.k = o.k if o.k is not None else (o.k_pos if o.k_pos is not None else 1)
    rows = load(o.csv)
    if o.metric == "frame":
        return frame(o, rows)
    return single(o, rows)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
