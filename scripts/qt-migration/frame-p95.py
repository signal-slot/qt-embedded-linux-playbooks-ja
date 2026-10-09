# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
# usage: python3 -I frame-p95.py <log-dir> <condition> <last-run> [first-run]  -> measurements.csvの行をstdoutへ
# 入力: <log-dir>/renderloop-<condition>-<i>.log（i=first-run..last-run、first-runの既定は1。
#       QT_LOGGING_RULES="qt.scenegraph.time.renderloop=true"の出力）
# 出力のmetric名は renderloop_p95_ms（stat p95、runごとに1行）。frame_time（performance/measurement-harness.mdの
# frameSwapped間隔）とは別の指標なので、同じ名前にしない。この値はversion差の比較の補助指標で、
# 採否の一次指標は起動時間と、計装できる場合はmeasurement-harnessのframe_timeである。
# 各runの先頭30 frameを捨て（起動とanimation開始前を除く）、残りが20 frame未満ならNA。
# 30と20は経験則による仮置き。userと合意してdecision-log.mdに書く。
# 抽出する文言（Qt sourceで照合した位置）:
#   Qt 6.5〜6.10: "syncAndRender: frame rendered in %dms"
#     6.10.2 qtdeclarative/src/quick/scenegraph/qsgthreadedrenderloop.cpp:841、qsgrenderloop.cpp:734
#     6.9.3 同:841 / :743、6.8.3 同:824 / :743、6.5.3 同:794 / :701
#   Qt 5.15: "Frame rendered with 'threaded' renderloop in %dms"（5.15.19 qsgthreadedrenderloop.cpp:906）、
#            'basic'（qsgrenderloop.cpp:818）、"Frame rendered with 'windows' renderloop in: N ms"（qsgwindowsrenderloop.cpp:530）
#   Qt 5.6〜5.14: 5.15と同じ"Frame rendered with 'threaded'|'basic' renderloop in %dms"
#     5.14.2 qsgthreadedrenderloop.cpp:867 / qsgrenderloop.cpp:776、5.12.12 同:674 / :465、5.9.9 同:673 / :458、5.6.3 同:652 / :426
#   software adaptation（offscreen/vnc、QT_QUICK_BACKEND=software）: "Frame rendered with 'software' renderloop in %dms"
#     6.10.2 qtdeclarative/src/quick/scenegraph/adaptations/software/qsgsoftwarerenderloop.cpp:180。
#     この値はGPU経路のframe時間ではないので、frame timeのgateには使わない（Playbookの前提条件）。
import re, sys, math, datetime
d, cond, last = sys.argv[1], sys.argv[2], int(sys.argv[3])
first = int(sys.argv[4]) if len(sys.argv) > 4 else 1
pat = re.compile(r"(?:frame rendered in|renderloop in:?)\s*(\d+)\s*ms")
for i in range(first, last + 1):
    v = [int(m.group(1)) for line in open(f"{d}/renderloop-{cond}-{i}.log", errors="replace") for m in [pat.search(line)] if m][30:]
    ts = datetime.datetime.now().isoformat()
    if len(v) < 20:
        print(f"renderloop_p95_ms,ms,{i},NA,{cond},p95,{ts}"); continue
    v.sort(); print(f"renderloop_p95_ms,ms,{i},{v[math.ceil(0.95 * len(v)) - 1]},{cond},p95,{ts}")
