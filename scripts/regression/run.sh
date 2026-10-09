#!/bin/bash
# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
# Execution-level regression of representative playbook command chains against samples/.
#   bash scripts/regression/run.sh [all|perf|modernize|plugin] [--runs N] [--qpa offscreen|vncgl] [--work DIR] [--strict]
# Exit status: 0 = no case failed and at least one passed, 1 = a case failed, 4 = nothing passed (every selected
# case was skipped), 5 = --strict and a case was skipped. A skipped case is not a pass: use --strict in CI and
# whenever the result is quoted as "the regression passed".
# The source tree is not written to: the samples are copied to the work directory before generating or fixing files.
# Environment: CMAKE_PREFIX_PATH (Qt prefix for cmake), QT_PREFIX (Qt prefix whose bin/ holds qml; else
# qtpaths/qmake on PATH or /usr/lib64/qt6/bin are tried), SHELLCHECK is not used here.
# What is verified (the blocks are extracted from the playbooks, not copied):
#   perf      performance/measurement-harness.md 実行手順2の measure.sh と scripts/compare_runs.py で、samples/perf-listview の
#             欠陥あり(baseline)と --fixed(after-fixed) を各N run測り、[frame非劣性] が 悪化なし、gui_frame_ms の中央値が
#             1/2以下になること。N>=30 なら最後の行が 採用可、N<30 なら 採用可 か 未判定（差が小さい）であること。
#   modernize migration/legacy-qt-modernization.md 実行手順8の modernize count block を samples/legacy-qt に対して実行し、
#             指摘が合計8件（sort -u 後）、clang-tidy の処理errorが0件、-fix 後に再buildが通り再集計が0件になること。
#   plugin    scripts/check_plugin_load.sh が offscreen で pass、存在しないQPAで fail を返すこと。
set -o pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
WHAT=all; RUNS=10; QPA=offscreen; WORK=""; STRICT=0
while [ $# -gt 0 ]; do case $1 in all|perf|modernize|plugin) WHAT=$1;; --runs) RUNS=$2; shift;; --qpa) QPA=$2; shift;; --work) WORK=$2; shift;; --strict) STRICT=1;; *) echo "unknown arg $1" >&2; exit 3;; esac; shift; done
# --work DIR is only a parent: every run gets its own new directory under it, so the rm -rf below never
# touches files that were already there
if [ -n "$WORK" ]; then mkdir -p "$WORK" && WORK=$(mktemp -d "$WORK/run.XXXXXX") || { echo "cannot create a run directory under --work" >&2; exit 3; }
else WORK=$(mktemp -d "${TMPDIR:-/tmp}/playbook-regression.XXXXXX") || exit 3; fi
: > "$WORK/results.tsv"   # status<TAB>case<TAB>detail, one line per case
echo "work=$WORK runs=$RUNS qpa=$QPA"
PASS=(); FAIL=(); SKIP=()
ok() { PASS+=("$1"); echo "PASS $1"; printf 'PASS\t%s\t%s\n' "${1%% *}" "$1" >> "$WORK/results.tsv"; }
ng() { FAIL+=("$1: $2"); echo "FAIL $1: $2"; printf 'FAIL\t%s\t%s\n' "$1" "$2" >> "$WORK/results.tsv"; }
skip() { SKIP+=("$1: $2"); echo "SKIP $1: $2"; printf 'SKIP\t%s\t%s\n' "$1" "$2" >> "$WORK/results.tsv"; }

qt_bin() {   # print the directory holding qml
  if [ -n "${QT_PREFIX:-}" ] && [ -x "$QT_PREFIX/bin/qml" ]; then echo "$QT_PREFIX/bin"; return; fi
  for q in qtpaths6 qtpaths qmake6 qmake; do
    if command -v "$q" >/dev/null 2>&1; then d=$("$q" -query QT_INSTALL_BINS 2>/dev/null) && [ -x "$d/qml" ] && { echo "$d"; return; }; fi
  done
  [ -x /usr/lib64/qt6/bin/qml ] && { echo /usr/lib64/qt6/bin; return; }
  return 1
}

run_perf() {
  local s=$WORK/perf-src b=$WORK/perf-build EV
  # 生成物（assets/photo.jpg）をsource treeに書かないよう、sampleをwork directoryへcopyしてから生成する
  rm -rf "$s"; mkdir -p "$s"; (cd "$ROOT/samples/perf-listview" && cp CMakeLists.txt ./*.qml ./*.cpp ./*.py "$s"/) || { ng perf "sample could not be copied to $s"; return; }
  python3 -I "$s/gen-photo.py" > "$WORK/gen-photo.log" 2>&1 || { skip perf "assets/photo.jpg could not be generated (Pillow required): $(tail -1 "$WORK/gen-photo.log")"; return; }
  cmake -S "$s" -B "$b" -DCMAKE_BUILD_TYPE=Release > "$WORK/perf-configure.log" 2>&1 || { ng perf "cmake configure failed (see $WORK/perf-configure.log)"; return; }
  cmake --build "$b" > "$WORK/perf-build.log" 2>&1 || { ng perf "build failed (see $WORK/perf-build.log)"; return; }
  export EVIDENCE_ROOT=$WORK/ev PLAYBOOK_NAME=performance-investigation APP=$b/vetapp QT_QPA_PLATFORM=$QPA QT_VNC_PORT=${QT_VNC_PORT:-5917}
  EV=$EVIDENCE_ROOT/$PLAYBOOK_NAME; rm -rf "$EV"; mkdir -p "$EV"
  echo 'metric,unit,run,value,condition,stat,timestamp' > "$EV/measurements.csv"
  awk '/cat > "\$EV\/measure.sh" <<.SH.$/{f=1;next} /^   SH$/{f=0} f{sub(/^   /,""); print}' "$ROOT/performance/measurement-harness.md" > "$EV/measure.sh"
  [ "$(head -1 "$EV/measure.sh")" = "#!/bin/bash" ] || { ng perf "measure.sh could not be extracted from performance/measurement-harness.md"; return; }
  chmod +x "$EV/measure.sh"; cp "$ROOT/scripts/compare_runs.py" "$EV/compare.py"
  local i
  : > "$EV/run-failures.txt"; : > "$EV/warmup-failures.txt"
  for i in 1 2 3; do "$EV/measure.sh" frame_time "$i" warmup > /dev/null 2>&1 || echo "warmup $i rc=$?" >> "$EV/warmup-failures.txt"; done
  for i in $(seq 1 "$RUNS"); do "$EV/measure.sh" frame_time "$i" baseline > /dev/null 2>&1 || echo "baseline $i rc=$?" >> "$EV/run-failures.txt"; done
  for i in 1 2 3; do PERF_ARGS=--fixed "$EV/measure.sh" frame_time "$i" warmup-fixed > /dev/null 2>&1 || echo "warmup-fixed $i rc=$?" >> "$EV/warmup-failures.txt"; done
  for i in $(seq 1 "$RUNS"); do PERF_ARGS=--fixed "$EV/measure.sh" frame_time "$i" after-fixed > /dev/null 2>&1 || echo "after-fixed $i rc=$?" >> "$EV/run-failures.txt"; done
  # 要求したrun数と成功したrun数が一致しなければ比較しない（失敗runを欠測として黙って除外しない）
  local nfail nb na; nfail=$(wc -l < "$EV/run-failures.txt")
  nb=$(grep -c '^frame_time,[^,]*,[^,]*,[^,]*,baseline,run_over15,' "$EV/measurements.csv"); na=$(grep -c '^frame_time,[^,]*,[^,]*,[^,]*,after-fixed,run_over15,' "$EV/measurements.csv")
  if [ "$nfail" -ne 0 ] || [ "$nb" -ne "$RUNS" ] || [ "$na" -ne "$RUNS" ]; then
    ng perf "runs requested=$RUNS, measured baseline=$nb after-fixed=$na, failed=$nfail (run-failures.txt: rc=2 READYなし, 3 op_endなし, 4 sample 0件, 5 計装の誤り, 6 異常終了); not comparing"; return
  fi
  python3 -I "$EV/compare.py" "$EV/measurements.csv" frame headroom baseline after-fixed --k 1 > "$EV/compare.txt" 2>&1; cat "$EV/compare.txt"
  local last; last=$(tail -1 "$EV/compare.txt")
  grep -qE '^\[frame非劣性\].*-> 悪化なし$' "$EV/compare.txt" || { ng perf "[frame非劣性] is not 悪化なし"; return; }
  local ratio; ratio=$(grep -E '^\[headroom\] gui_frame_ms' "$EV/compare.txt" | sed -E 's/.*median ([0-9.]+)->([0-9.]+).*/\1 \2/' | awk '{printf "%.2f", $1/$2}')
  [ -n "$ratio" ] && awk -v r="$ratio" 'BEGIN{exit !(r>=2)}' || { ng perf "gui_frame_ms median ratio baseline/after-fixed=$ratio (<2)"; return; }
  if [ "$RUNS" -ge 30 ]; then [ "$last" = "採用可" ] || { ng perf "verdict '$last' != 採用可 with $RUNS runs"; return; }
  else case $last in 採用可|未判定) ;; *) ng perf "verdict '$last' with $RUNS runs (expected 採用可 or 未判定)"; return;; esac; fi
  ok "perf (ratio gui_frame_ms=$ratio, verdict=$last, runs=$RUNS/$RUNS per condition, warmup failures=$(wc -l < "$EV/warmup-failures.txt"), qpa=$QPA)"
}

run_modernize() {
  command -v run-clang-tidy >/dev/null 2>&1 || { skip modernize "run-clang-tidy not on PATH"; return; }
  command -v clang++ >/dev/null 2>&1 || { skip modernize "clang++ not on PATH (compile DB must come from clang, quality/static-analysis.md)"; return; }
  export SRC=$WORK/legacy-src BUILD=$WORK/legacy-build EVIDENCE_ROOT=$WORK/ev
  rm -rf "$SRC"; cp -r "$ROOT/samples/legacy-qt" "$SRC"
  cmake -S "$SRC" -B "$BUILD" -DCMAKE_EXPORT_COMPILE_COMMANDS=ON -DCMAKE_CXX_COMPILER=clang++ > "$WORK/legacy-configure.log" 2>&1 || { ng modernize "cmake configure failed (see $WORK/legacy-configure.log)"; return; }
  cmake --build "$BUILD" > "$WORK/legacy-build.log" 2>&1 || { ng modernize "build failed"; return; }
  mkdir -p "$EVIDENCE_ROOT/legacy-qt-modernization"
  awk '/EV="\$\{EVIDENCE_ROOT:\?\}\/legacy-qt-modernization"; SRC=/{f=1} f&&/^ *```/{exit} f{sub(/^ {0,6}/,""); print}' "$ROOT/migration/legacy-qt-modernization.md" > "$WORK/modernize-block.sh"
  grep -q run-clang-tidy "$WORK/modernize-block.sh" || { ng modernize "count block could not be extracted from migration/legacy-qt-modernization.md"; return; }
  bash "$WORK/modernize-block.sh" > "$WORK/modernize-block.out" 2>&1
  local EV=$EVIDENCE_ROOT/legacy-qt-modernization total errs
  total=$(awk '{s+=$1} END{print s+0}' "$EV/modernize-count.txt"); errs=$(tail -1 "$WORK/modernize-block.out")
  cat "$EV/modernize-count.txt"
  [ "$total" = 8 ] || { ng modernize "modernize count total=$total (expected 8)"; return; }
  [ "$errs" = 0 ] || { ng modernize "clang-tidy processing errors=$errs (expected 0)"; return; }
  (cd "$SRC" && run-clang-tidy -p "$BUILD" -quiet -fix -checks='-*,modernize-use-nullptr,modernize-use-override,modernize-use-using,modernize-loop-convert,modernize-use-equals-default' -header-filter='.*/(src|lib)/.*' 'src/.*\.cpp$') > "$WORK/modernize-fix.log" 2>&1
  cmake --build "$BUILD" > "$WORK/legacy-rebuild.log" 2>&1 || { ng modernize "rebuild after -fix failed"; return; }
  bash "$WORK/modernize-block.sh" > "$WORK/modernize-block2.out" 2>&1
  local after; after=$(awk '{s+=$1} END{print s+0}' "$EV/modernize-count.txt")
  [ "$after" = 0 ] || { ng modernize "count after -fix=$after (expected 0)"; return; }
  ok "modernize (8 findings, 0 errors, 0 after -fix)"
}

run_plugin() {
  local bin; bin=$(qt_bin) || { skip plugin "qml not found (set QT_PREFIX)"; return; }
  local ver; ver=$("$bin/qmake" -query QT_VERSION 2>/dev/null || "$bin/qtpaths" --qt-version 2>/dev/null)
  printf 'import QtQuick\nWindow { visible: true; width: 100; height: 100 }\n' > "$WORK/plugin.qml"
  local env=(QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 'QT_LOGGING_RULES=qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.plugin.debug=true')
  bash -c 'env "$@" > "$0" 2>&1' "$WORK/plugin-ok.log" "${env[@]}" QT_QPA_PLATFORM=offscreen timeout 5s "$bin/qml" "$WORK/plugin.qml" 2>/dev/null
  sh "$ROOT/scripts/check_plugin_load.sh" "$WORK/plugin-ok.log" offscreen "$ver" > "$WORK/plugin-ok.txt" 2>&1; local r1=$?
  bash -c 'env "$@" > "$0" 2>&1' "$WORK/plugin-ng.log" "${env[@]}" QT_QPA_PLATFORM=nosuchqpa timeout 5s "$bin/qml" "$WORK/plugin.qml" 2>/dev/null   # qmlはabortする（期待どおり）。shellの"中止"表示を抑える
  sh "$ROOT/scripts/check_plugin_load.sh" "$WORK/plugin-ng.log" nosuchqpa "$ver" > "$WORK/plugin-ng.txt" 2>&1; local r2=$?
  tail -1 "$WORK/plugin-ok.txt"; tail -1 "$WORK/plugin-ng.txt"
  [ $r1 = 0 ] || { ng plugin "offscreen: exit $r1 (expected 0 pass)"; return; }
  [ $r2 = 1 ] || { ng plugin "nosuchqpa: exit $r2 (expected 1 fail)"; return; }
  ok "plugin (Qt $ver: offscreen pass, nosuchqpa fail)"
}

case $WHAT in perf) run_perf;; modernize) run_modernize;; plugin) run_plugin;; all) run_plugin; run_modernize; run_perf;; esac
echo "== summary: pass=${#PASS[@]} fail=${#FAIL[@]} skip=${#SKIP[@]} (work: $WORK)"
for f in "${FAIL[@]}"; do echo "  FAIL $f"; done; for s in "${SKIP[@]}"; do echo "  SKIP $s"; done
[ ${#FAIL[@]} = 0 ] || exit 1
[ ${#PASS[@]} -gt 0 ] || { echo "== no case passed (all skipped): this is not a pass"; exit 4; }
if [ "$STRICT" = 1 ] && [ ${#SKIP[@]} -gt 0 ]; then echo "== --strict: ${#SKIP[@]} case(s) skipped: this is not a pass"; exit 5; fi
exit 0
