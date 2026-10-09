#!/bin/bash
# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
# usage: [RUN_START=<n>] measure-startup.sh <binary> <ready-marker> <runs> <measurements.csv> <condition> [app args...]
# 起動から <ready-marker> がstdout/stderrに出るまでの時間(ms)を、measurements.csvの列
# metric,unit,run,value,condition,stat,timestamp で追記する。metric名は startup_total（stat raw）で、
# performance/performance-investigation.mdの実行手順2の表と同じ名前にする（外から測るので区間の内訳は無い）。
# run番号は RUN_START（既定1）から runs 個。その直前に1回、warm-upとして捨てるrunを置く。
# 1段目（各10 run）の後に2段目（各30 run）へ足すときは RUN_START=11 で20 runを足す。
# 各runは timeout 30s で止め、markerが出ずに終わったrunは NA にする（起動成功に数えない）。
# host上で実行する（coprocを使うのでbashが要る）。QT_QPA_PLATFORMは呼び出し側で決める。
set -u
[ $# -ge 5 ] || { echo "usage: $0 <binary> <ready-marker> <runs> <measurements.csv> <condition> [app args...]" >&2; exit 2; }
bin=$1; marker=$2; runs=$3; out=$4; cond=$5; shift 5
start=${RUN_START:-1}
for i in $(seq $((start - 1)) $((start + runs - 1))); do
  t0=$(date +%s%N)
  coproc APP { exec timeout 30s "$bin" "$@" 2>&1; }
  if grep -m1 -qF -- "$marker" <&"${APP[0]}"; then ms=$(( ($(date +%s%N) - t0) / 1000000 )); else ms=NA; fi
  kill "$APP_PID" 2>/dev/null; wait "$APP_PID" 2>/dev/null
  [ "$i" -eq $((start - 1)) ] && continue
  printf 'startup_total,ms,%s,%s,%s,raw,%s\n' "$i" "$ms" "$cond" "$(date -Is)" >> "$out"
done
