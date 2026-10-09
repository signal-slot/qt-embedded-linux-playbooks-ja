# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
# 効果量の報告専用。採否（改善はMann-Whitney U検定、非劣性は事前のmarginとbootstrapの片側信頼区間）はscripts/compare_runs.pyで決め、このscriptの
# 結果では決めない（COMMON.md「修正の採否の2段階」）。
# usage: python3 -I compare.py <measurements.csv> <metric> <stat> <baseline-cond> <new-cond>
# run単位の値の中央値の比（new/baseline）を、bootstrap 10000回で95%信頼区間にする。
# 両群とも5 run以上（NAを除く。compare_runs.pyの1段目の最小）でなければ UNDETERMINED を出してexit 2。
# 1段目（各10 run）の信頼区間は幅が広いので、run数と一緒に報告する。
# 10000回は経験則による仮置き。userと合意してdecision-log.mdに書く。
import csv, random, statistics, sys
f, metric, stat, a_c, b_c = sys.argv[1:6]
rows = [r for r in csv.reader(open(f)) if len(r) >= 6 and r[0] == metric and r[5] == stat and r[3] != "NA"]
a = [float(r[3]) for r in rows if r[4] == a_c]; b = [float(r[3]) for r in rows if r[4] == b_c]
print("n", len(a), len(b))
if len(a) < 5 or len(b) < 5: print("UNDETERMINED: n<5"); sys.exit(2)
random.seed(1)
rs = sorted(statistics.median(random.choices(b, k=len(b))) / statistics.median(random.choices(a, k=len(a))) for _ in range(10000))
print("median_ratio", statistics.median(b) / statistics.median(a), "ci95", rs[249], rs[9749])
