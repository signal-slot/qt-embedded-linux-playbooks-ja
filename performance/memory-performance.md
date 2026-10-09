# Qtのmemory footprintを削減する

## 目的
RSS/PSS/USS、heap、QML object、image/texture、GPU memoryを同条件でbaseline/peak/finalとして測り、支配的なconsumerを特定して、挙動を変えずに削減する。

## 前提条件
- target環境で`/proc/<pid>/smaps_rollup`、`/proc/<pid>/status`を読める（Linux 4.14以降）。`smaps_rollup`がない場合は`/proc/<pid>/smaps`を合計する。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるのは、採否に使う測定（実行手順2、9）、image/texture（実行手順6）、GPU memory（実行手順7）である。開発PCのoffscreenでは、heapの内訳（実行手順4）とscriptの動作確認を行える。
- 実行手順2の測定用option（例: `--mem-run`）をapplicationへ追加できる。このoptionは`READY`と`mem_phase <名前>`をstderrへ出し、workloadを自動で実行して終了する。さらに`--malloc-trim`が付いたときは、`collectGarbage()`の後、`mem_phase final`の前に`malloc_trim(0)`（glibc、`<malloc.h>`）を呼ぶ。追加できない場合は手動操作の時刻を`decision-log.md`に記録してphaseを後から付け、その不確かさを報告に書く。
- `heaptrack`または`valgrind --tool=massif`を使える。使えない場合はRSS/PSSの推移とQML側の計測で代替し、allocation単位の内訳を取れないことを報告に書く。
- GPU memoryは`/sys/kernel/debug/dri`（root権限）または`/proc/<pid>/fdinfo`のdriver出力に依存する。取れない場合は「未検証」とする。
- 同じ操作を繰り返すworkload（測定用optionまたは入力script）がある。入力注入はuserの承認を得る。
- QML object数を見るGammaRay（KDAB、`GLOSSARY.md`）は任意である。無い場合は、対象の`Loader`、`Repeater`、`ListView`に測定用optionの下で`Component.onCompleted`/`Component.onDestruction`のlog（`console.log("obj+ <名前>")`等）を置き、`mem_phase final`時点の生存数を数えて代替する。
- 指標の定義とrun単位の集約値は`performance/performance-investigation.md`の実行手順2、run数の2段階、baselineの取り直し、採否の規則は`performance/measurement-harness.md`の実行手順3、5〜8に従う。memoryの指標は単一指標の使い方で判定し、1段目（各5〜29 run）は`--stage1`を付ける。`compare.py`は`cp "${PLAYBOOKS:?}/scripts/compare_runs.py" "$EV/compare.py"`で置く。
- 所要時間: 1 run ≈ 起動 + baseline idle 10秒 + workload + final idle 10秒で、約25秒以上かかる。1段目（warm-up 3 + 10 run）で1条件約5.5分、baseline、`trim`、`arena2`、変更1つで4条件、約22分になる。差が小さく30 runへ増やすと1条件約14分になる。見積もりを`decision-log.md`に書き、承認を得てから始める。

## 入力
- 削減目標（kB単位）と対象指標（RSS/PSS/USSのどれか）。user指定がなければPSSを主指標にする。
- workload（起動→操作→idle復帰の手順）。
- `debugging/investigate-memory-leak.md`を先に実行していれば、そのleak判定とretention path。

## 実行手順
1. 指標を定義し、`decision-log.md`へ書く。RSS: 常駐page合計（共有libraryを含み、process間で二重計上される）。PSS: 共有pageを共有process数で割った按分値（複数processの合計に使える）。USS: private pageのみ（`Private_Clean + Private_Dirty`。このprocessを終了すると解放される量）。比較はいずれも同じ指標で行う。
2. baseline/peak/finalをphase付きで取る。1 run = 1回のworkload（起動→baseline→workload→final→終了）とし、run単位の集約値は次の3つとする。`run_baseline`: `mem_phase baseline`中のPSS sampleの中央値。`run_peak`: `mem_phase workload`中のPSS sampleの最大値。`run_final`: `mem_phase final`中のPSS sampleの中央値。applicationは測定用optionで次の順にphaseを出す: `READY`→`mem_phase baseline`（idle 10秒）→`mem_phase workload`（workloadを実行）→`QQmlEngine::collectGarbage()`を呼ぶ→`mem_phase final`（idle 10秒）→終了。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/memory-performance"; mkdir -p "$EV" "$EV/raw"
   [ -f "$EV/measurements.csv" ] || echo 'metric,unit,run,value,condition,stat,timestamp' > "$EV/measurements.csv"
   cat > "$EV/mem-run.sh" <<'SH'
   #!/bin/bash
   # 使い方: mem-run.sh <run> <condition>   1回の呼び出しで1 run
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/memory-performance"; run=$1; cond=$2
   log="$EV/raw/mem-$cond-$run.log"; smp="$EV/raw/mem-$cond-$run.csv"
   echo 'run,phase,timestamp,pss_kb,rss_kb,uss_kb,vmhwm_kb' > "$smp"
   timeout 300s "${APP:?}" --mem-run ${MEM_ARGS:-} 2> "$log" & TPID=$!
   for n in $(seq 1 150); do grep -q '^READY' "$log" 2>/dev/null && break; sleep 0.2; done
   PID=$(pgrep -P "$TPID")
   while [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; do
     ph=$(grep '^mem_phase ' "$log" | tail -1 | awk '{print $2}')
     { awk '/^(Rss|Pss|Private_Clean|Private_Dirty):/{v[$1]=$2} END{printf "%s,%s,%s,", v["Pss:"], v["Rss:"], v["Private_Clean:"]+v["Private_Dirty:"]}' "/proc/$PID/smaps_rollup" \
       && awk '/^VmHWM:/{print $2}' "/proc/$PID/status"; } 2>/dev/null \
       | sed "s/^/$run,${ph:-none},$(date -u +%Y-%m-%dT%H:%M:%SZ),/" >> "$smp"
     sleep 1
   done
   wait "$TPID"; echo "$cond,$run,exit=$?" >> "$EV/run-exit.txt"
   grep -q '^mem_phase final' "$log" || { echo "$cond run $run: final phaseなし" >> "$EV/run-failures.txt"; exit 3; }
   ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
   for ph in baseline workload final; do
     awk -F, -v p="$ph" 'NR>1 && $2==p && $4!=""{print $4}' "$smp" | sort -n \
       | awk -v p="$ph" -v r="$run" -v c="$cond" -v ts="$ts" '{a[NR]=$1} END{if (NR==0) exit;
           if (p=="workload") printf "pss,kB,%s,%s,%s,run_peak,%s\n", r, a[NR], c, ts;
           else printf "pss,kB,%s,%s,%s,run_%s,%s\n", r, a[int(NR*0.5+0.5)], c, p, ts}' >> "$EV/measurements.csv"
   done
   SH
   chmod +x "$EV/mem-run.sh"; export APP
   for i in 1 2 3; do "$EV/mem-run.sh" "$i" warmup; done
   for i in $(seq 1 10); do "$EV/mem-run.sh" "$i" baseline; done     # 1段目。比較で「差が小さい」と出たら11〜30を追加する
   awk -F, '$1=="pss" && $5=="baseline"{print $6}' "$EV/measurements.csv" | sort | uniq -c    # run_baseline/run_peak/run_finalが各10以上
   ```
   各runの生sampleは`raw/mem-*.csv`に残す。phaseの値が`none`のsampleは`READY`前なので集約に使わない。`run_baseline`のCV（標準偏差/平均）が0.05（経験則による仮置き。userと合意して`decision-log.md`に書く）を超える場合は、起動後の待ち時間や前回のcacheが揃っていないので条件を見直す。全runの要約（p50、max）を`run=all`の行として書く。
3. 補助toolで内訳を取る。実行手順2と同じ方法でapplicationをbackgroundで起動し、`mem_phase final`が出た後に取る。
   ```bash
   timeout 300s "$APP" --mem-run 2> "$EV/raw/mem-breakdown.log" & TPID=$!
   for n in $(seq 1 600); do grep -q '^mem_phase final' "$EV/raw/mem-breakdown.log" 2>/dev/null && break; sleep 0.5; done
   PID=$(pgrep -P "$TPID")
   pmap -x "$PID" | sort -k3 -n | tail -20 > "$EV/pmap.txt"            # RSS上位のmapping
   smem -P "$(basename "$APP")" -c "pid command rss pss uss" > "$EV/smem.txt"
   wait "$TPID"
   ```
   `pmap -x`のRSS上位が`[anon]`ならheap/QML/画像、`.so`ならlibrary code、`/dev/dri`や`/dev/shm`ならGPU/compositor関連のbufferと分類する。
4. heapの内訳を取る。
   ```bash
   # --record-onlyが無いと、記録後にheaptrack_guiを自動で開いて戻らない
   timeout 600s heaptrack --record-only -o "$EV/heaptrack" "$APP" --mem-run; echo "exit=$?" > "$EV/heaptrack.exit"
   ls "$EV"/heaptrack*            # 出力file名（.zst または .gz）を確認する
   heaptrack_print "$EV/<上のlsで確認したfile名>" > "$EV/heaptrack-summary.txt"
   # heaptrackが使えない場合
   timeout 600s valgrind --tool=massif --massif-out-file="$EV/massif.out" "$APP" --mem-run; ms_print "$EV/massif.out" | head -60 > "$EV/massif-summary.txt"
   ```
   `heaptrack --analyze`はGUIを起動しうるので使わず、textの集計は`heaptrack_print`で取る。`heaptrack-summary.txt`の「peak heap memory consumption」と「MOST CALLS TO ALLOCATION FUNCTIONS」「PEAK MEMORY CONSUMERS」の上位10件を`evidence.md`へ書く。
   次に、malloc側の保持をleakやretentionと区別する。この比較はleak判定（`debugging/investigate-memory-leak.md`への移行）の前に必ず行う。glibcはfreeしたpageをOSへ返さずに保持することがあり、そのとき`run_final`はbaselineへ戻らない。
   ```bash
   set -o pipefail
   for i in $(seq 1 10); do MEM_ARGS=--malloc-trim "$EV/mem-run.sh" "$i" trim; done          # final前にmalloc_trim(0)
   for i in $(seq 1 10); do MALLOC_ARENA_MAX=2 "$EV/mem-run.sh" "$i" arena2; done            # arena数を2に制限
   [ -f "$EV/compare.py" ] || cp "${PLAYBOOKS:?}/scripts/compare_runs.py" "$EV/compare.py"
   python3 -I "$EV/compare.py" "$EV/measurements.csv" pss run_final baseline trim --stage1 | tee -a "$EV/compare.txt"     # 未判定（差が小さい）なら各30 runへ
   python3 -I "$EV/compare.py" "$EV/measurements.csv" pss run_final baseline arena2 --stage1 | tee -a "$EV/compare.txt"
   awk -F, '$1=="pss" && $5=="trim" && ($6=="run_baseline" || $6=="run_final"){v[$6]=v[$6] " " $4} END{print "trim baseline:" v["run_baseline"]; print "trim final:" v["run_final"]}' "$EV/measurements.csv" > "$EV/trim-values.txt"
   ```
   `trim`が`採用可`（finalが小さい）なら、baselineとfinalの差の少なくとも一部はmallocの保持であり、leakではない。leakを疑うのは、`trim`の条件でも`run_final`が`run_baseline`へ戻らない場合に限る。`trim`の`run_final`と`run_baseline`の差を`decision-log.md`に書く。applicationに`malloc_info(0, stderr)`を呼ぶdebug hookを置ける場合、`<heap nr="N">`の数と`<system type="current" size="...">`で各arenaの保持量を確認する。
5. QML object数とJavaScript heapを取る。JavaScript heapの判定の一次指標は、QML Profilerの「Memory Usage」（`QT_QML_DEBUG`付きbuild。取得方法は`performance/qml-performance.md`の実行手順3）と、heaptrackで`QV4::MemoryManager`配下に記録されたallocationである。`qt.qml.gc.*`のlogは出力形式が定められていないので、判定基準にせず補助として読む。
   ```bash
   # QML Profiler: performance/qml-performance.md の実行手順3と同じ方法で --mem-run のtraceを取る
   export PATH="${QT_PREFIX:?}/bin:$PATH"          # COMMON-QT.mdの「host上のQt tool」
   timeout 600s qmlprofiler --output "$EV/mem-profile.qtd" "$APP" --mem-run; echo "exit=$?" > "$EV/mem-profile.exit"
   # heaptrack: step 4の出力から QV4::MemoryManager 配下の行を抜き出す
   grep -n 'QV4::MemoryManager' "$EV/heaptrack-summary.txt" | head -40 > "$EV/heaptrack-v4mm.txt"
   # 補助: GC単位の行は category "qt.qml.gc.allocatorStats" で出る（"========== GC =========="、"Used memory after GC:"）
   #   "qt.qml.gc.statistics" はMemoryManager破棄時の要約だけでGC単位の行は出ない
   timeout 300s env QT_LOGGING_RULES="qt.qml.gc.allocatorStats=true" "$APP" --mem-run 2> "$EV/qml-gc.log"; echo "exit=$?" > "$EV/qml-gc.exit"
   grep -E 'mem_phase|Used memory after GC:' "$EV/qml-gc.log" | tail -20
   # GammaRayがある場合だけ: Object Inspector / Quick Scenesでobject数を見る。無ければ前提条件のlogで数える
   command -v gammaray && QT_QPA_PLATFORM=vnc:port=5901 timeout 600s gammaray "$APP" --mem-run
   ```
   QML Profilerの「Memory Usage」で、`mem_phase final`直前の`collectGarbage()`後のJavaScript heapの使用量を、`mem_phase baseline`の時点と比べてretentionを判定する。heaptrackの`QV4::MemoryManager`配下は、Qtが`V4_USE_HEAPTRACK`付きでbuildされている場合に限りJavaScript heapのchunkを含む。それ以外のbuildではJavaScript heap（`GLOSSARY.md`）のchunkは`mmap`で確保されheaptrackに出ないので、heaptrackの値をJavaScript heapの量として報告しない。`qt.qml.gc.allocatorStats`の`Used memory after GC:`は、Qt 6.8以降のincremental GCでは`runGC()`がstate machineを1 stepだけ進めるので、cycle途中の値になりうる。PSSはV4のmemory managerやmallocが解放したpageをOSへ返さない場合に下がらないので、GC前後のPSSの差をretentionやgarbageの量として扱わない。QML Profilerを使えない（`QT_FEATURE_qml_debug`が無い、または`QT_QML_DEBUG`付きbuildを作れない）場合は、JavaScript heapの判定を未判定とする。GammaRay（または代替のlog）で`Loader`、`Repeater`、`ListView`のdelegate数が画面に必要な数の2倍（経験則による仮置き）を超えていれば、`cacheBuffer`または`Loader.active`を見直す候補にする。
6. image/textureを確認する。
   ```bash
   # Qt 6 "rhi texture atlas dimensions"、Qt 5.15 OpenGL直接 "opengl texture atlas dimensions"
   timeout 60s env QSG_INFO=1 "$APP" --mem-run 2> "$EV/qsg-info.log"
   grep -E 'texture atlas dimensions' "$EV/qsg-info.log" | head
   ```
   `Image`で`sourceSize`が未指定かつ元画像が表示sizeより大きいものを列挙する。`visible: false`の`Image`はpixmapとtextureを保持し続けるので、非表示時の解放は`source`を空にする変更か、`Loader.active: false`にする変更として、step 2の`run_final`で確認する。`Image.cache: false`が制御するのは`QQuickPixmapCache`で共有するかどうかだけなので、非表示時の解放手段としては評価せず、「大きな画像を共有cacheに残さない」効果として別の`condition`で評価する。削減手段は、`sourceSize`、表示しない`Image`の`source`を空にすること、`QQuickImageProvider`/`QQuickTextureFactory`での明示的な管理に限る。`QSG_TRANSIENT_IMAGES`はdocumentationに無い内部switchで、最初のtexture生成の直後にCPU側の`QImage`を捨てるため、scene graphの作り直し（非persistentなwindowのhide、device loss、2つ目のwindow、layerの再生成）で2回目のtexture生成が起きると空白を表示する。production設定の候補にしない。CJKのfontを使う画面では、distance fieldのglyph cache（`Text.QtRendering`の既定）が表示した文字の種類に比例して増える（経験則）。`Text.renderType`と表示したglyphの数を記録し、`performance/startup-performance.md`の実行手順5の候補（`Text.NativeRendering`、6.7以降の`Text.CurveRendering`、`distancefieldgenerator`での事前生成）を`pss`の`run_peak`で比べる。
7. GPU memoryを確認する（driver依存）。最初にroot権限が要らない`fdinfo`を使う。
   ```bash
   timeout 300s "$APP" --mem-run 2> "$EV/raw/mem-gpu.log" & TPID=$!
   for n in $(seq 1 600); do grep -q '^mem_phase final' "$EV/raw/mem-gpu.log" 2>/dev/null && break; sleep 0.5; done
   PID=$(pgrep -P "$TPID")
   for fd in /proc/$PID/fd/*; do readlink "$fd" | grep -q '/dev/dri' && grep -E '^drm-(memory|total|resident)' "/proc/$PID/fdinfo/$(basename "$fd")"; done > "$EV/gpu-fdinfo.txt"
   wait "$TPID"
   ```
   `gpu-fdinfo.txt`が空なら、driverがこの行を出さない。共通helperの`drm_show_memory_stats`はLinux 6.5で入り、Linux 7.3-rc7でこのhelperまたは`drm_print_memory_stats`を呼ぶのはamdgpu、etnaviv、i915、msm、panfrost、panthor、v3d、xeである。`drm-memory-<region>`はamdgpuだけが出す旧keyで、`drm-resident-<region>`と同じ意味である。その場合は`/sys/kernel/debug/dri`を使うが、root権限とdebugfsが必要なので承認を得てから実行する。
   ```bash
   # 承認を得てから実行する（root権限、debugfs）
   sudo ls /sys/kernel/debug/dri/0/
   sudo cat /sys/kernel/debug/dri/0/clients
   ```
   `clients`にapplicationのpidがあることを確認する。どちらも取れない場合はvendor tool（`intel_gpu_top`、`radeontop`、`nvidia-smi`）を使い、使ったtoolと値の意味を`evidence.md`へ書く。
8. 支配的consumerを決め、1つずつ削減する。候補: duplicate asset（同じ画像を別pathで複数回load）、image scaling（`sourceSize`）、model duplication（C++ modelとQML側のcopy）、object lifetime（非表示画面の`Loader.active: false`化。`Loader`はitemを`deleteLater()`で破棄し、compile済みのcomponentはengineのcacheに残るので、`final` phaseの前に`QQmlEngine::trimComponentCache()`を呼ぶ条件と呼ばない条件を別の`condition`で測り、component cacheの寄与を分ける）、cache（`QPixmapCache::setCacheLimit`、`QNetworkDiskCache`）、QVariant tree（大きなJSONを`QVariantMap`で保持）。変更ごとにstep 2を`performance/measurement-harness.md`の実行手順5のrun数で再測定し、`condition=after-<変更名>`で追記する。採用した変更を残して次の変更を測るときは、同手順6のとおりbaselineを取り直す（`baseline-2`等）。
9. 採用基準で判定する。次の2つを満たす変更だけを採用する。
   - `python3 -I "$EV/compare.py" "$EV/measurements.csv" pss run_final <baseline名> after-<変更名> --k <試行した変更の数> --stage1`が`採用可`。
   - frame timeと起動時間が悪化していない。frame timeは`performance/measurement-harness.md`の実行手順7の`frame headroom`の比較で`[frame非劣性]`が`悪化なし`で、headroomの行に`増加`が無い（`sourceSize`を小さくするとdecodeが減り、`source`を空にする変更は再表示時のdecodeとuploadが増える）。起動時間は`performance/startup-performance.md`の実行手順1（`startup_total`）を変更前後で測り、`compare.py`が`悪化`を出さない。見た目が変わる変更（`sourceSize`、`renderType`）は同手順8のscreenshotとdesignerの承認を書く。`悪化`の場合は採用せず、trade-off（再decode cost、再生成cost）と数値を`decision-log.md`へ書いてuserの判断を得る。

## 判定基準
- pass: `run_baseline`、`run_peak`、`run_final`がPSS（または指定指標）でbaselineとafterの`performance/measurement-harness.md`のrun数以上`measurements.csv`にあり、支配的consumerが`heaptrack-summary.txt`、`pmap.txt`、QML Profilerの「Memory Usage」（`mem-profile.qtd`）、GammaRayまたは代替のlogのいずれかの数値で特定され、採用した変更に`run_final`の`採用可`とframe time/起動時間の`悪化`なしの出力がある。
- fail: RSSとPSSを混ぜて比較した、GC前後のPSS差をretentionやgarbageの量として報告した、またはphaseの付いていないsampleからbaseline/peak/finalを決めた。
- 未判定: heap profilerとGPU memoryの両方が取れず、`[anon]`の内訳を分解できない。その場合はRSS/PSSの推移と候補を報告し、内訳を「未検証」とする。QML Profilerの「Memory Usage」を取れない場合、JavaScript heapの判定を未判定とする。`qml-gc.log`の行数はこの判定に使わない。`trim`の条件を測れない（glibc以外のlibc、`--malloc-trim`を追加できない）場合、leakかmallocの保持かを未判定とする。
- 人が確認する3点:
  - `measurements.csv`の`stat`列: baselineとafterで同じ指標（`pss`）の`run_final`同士を比べている（RSSと混ぜていない）。
  - `compare.txt`の`baseline`→`trim`の行と`trim-values.txt`: leakと報告する前に、`trim`でもfinalがbaselineへ戻らないことが示されている。
  - （PMが確認できる点）要約1行目の修正前後の値（MB）と測定回数が`compare.txt`の値と同じか。目標値に合意した人と日付が`decision-log.md`にあるか。

## 証拠
- `<evidence-root>/memory-performance/`に保存する。
- `environment.yaml`（必須）: Qt version、glibc version、`MALLOC_ARENA_MAX`、GPU/driver、kernel version。
- `measurements.csv`（必須）: `run_baseline`/`run_peak`/`run_final`と各変更後の値。`raw/mem-*.csv`は生sampleとして保存する。
- `evidence.md`（必須）: `heaptrack-summary.txt`、`heaptrack-v4mm.txt`、`mem-profile.qtd`、`pmap.txt`、`smem.txt`、`qml-gc.log`（補助）、`gpu-fdinfo.txt`、GammaRayのscreenshot、`run-exit.txt`、`run-failures.txt`へのpath。
- `decision-log.md`（必須）: 指標の定義、所要時間の見積もり、`trim`と`arena2`の比較結果、支配的consumer、試した変更の数、採用/却下した変更とtrade-off、`compare.py`の出力。
- `compare.txt`、`trim-values.txt`。

### 根拠（source位置）
- 検証状況: source照合済み。
判定に使う文言だけに行番号を付け、それ以外はversionとfile、関数名で示す。
- heaptrack: `-o`の出力名はheaptrack src/track/heaptrack.sh.cmake。`--record-only`はheaptrack 1.6.80の`heaptrack --help`（"Only record and interpret the data, do not attempt to analyze it."）。`heaptrack_print`の見出し"peak heap memory consumption"、"MOST CALLS TO ALLOCATION FUNCTIONS"、"PEAK MEMORY CONSUMERS": src/analyze/print/heaptrack_print.cpp:716、730、778。
- smem 1.5の`-P`、`-c`と列名: smem（selenic.com/repo/smem tip）。`valgrind --massif-out-file`: valgrind 3.27.1の`--help`。`malloc_trim`、`MALLOC_ARENA_MAX`: glibcのmalloc_trim(3)、mallopt(3)。
- `qt.qml.gc.allocatorStats`: qtdeclarative src/qml/memory/qv4mm.cppのcategory定義（v5.15.19、v6.5.3〜v6.10.2）。"========== GC ==========": 同file v5.15.19:1064、v6.5.3:1039、v6.8.3:1303、v6.9.3:1299、v6.10.2:1341。"Used memory after GC:": v5.15.19:1112、v6.5.3:1087、v6.8.3:1348、v6.9.3:1344、v6.10.2:1386。incremental GCで`runGC()`が1 stepだけ進む処理と`dumpStats()`: v6.10.2 同file。
- `V4_USE_HEAPTRACK`: v6.10.2 qtdeclarative src/qml/CMakeLists.txtとqv4mm.cpp。JavaScript heapのchunkは`PageReservation::reserve()`（qv4mm.cpp）で`mmap`する。
- "texture atlas dimensions": v6.10.2 qsgrhiatlastexture.cpp:54、v5.15.19 qsgopenglatlastexture.cpp:102。`Image.cache`: v6.10.2 src/quick/items/qquickimage.cppのdocumentation。`QSG_TRANSIENT_IMAGES`: v6.10.2 src/quick/util/qquickpixmapcache.cpp。`Loader`の`deleteLater()`: v6.10.2 src/quick/items/qquickloader.cpp `QQuickLoaderPrivate::clear()`。`QQmlEngine::trimComponentCache()`: v6.10.2 src/qml/qml/qqmlengine.cpp。
- distance fieldと`Text.renderType`: `performance/startup-performance.md`の「根拠（source位置）」。
- DRM fdinfo: `drm_show_memory_stats`はLinux v6.4のdrivers/gpu/drm/drm_file.cに無くv6.5に有る。keyはLinux 7.3-rc7 Documentation/gpu/drm-usage-stats.rst。

## 終了条件
- 完了: 判定基準のpassを満たし、削減目標に達したか、候補が尽きて残り候補を報告した。
- 中断: workloadを再現する手段（測定用option、入力注入の承認、手順）がなく、peak/finalを同条件で取れない。
- escalation: GPU memoryが支配的でdriverの割り当て挙動を検証できない、または削減にarchitecture変更（modelの持ち方）が必要でtrade-offが大きい。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 3〜10時間（測定は前提条件のとおり4条件で約22分、30 runへ増やすと1条件約14分。heap、QML、GPU memoryの内訳の取得と変更の試行を含む）、人の指示と確認 1〜3時間、承認待ちの暦日 0〜2日（測定開始と入力注入の承認）。試す変更の数と、heap解析toolの実行時間で大きく変わる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=memory使用量の目標に達したか、修正前後の値（MB）、2行目=支配的な消費元（画像、画面部品、heap、GPU memory）の見立てと確度、3行目=暫定策（設定変更で減るか）、4行目=影響する画面と見た目の変化、5行目=残る削減の工数と暦日、6行目=risk上位3つ（副作用: 表示の速さ、起動時間、見た目を含む）、7行目=採用するか戻すか、判断者と期限、8行目=担当と次の報告日。
- baseline/peak/final表（指標、run数、p50、max、各変更後）。
- 主要consumerの一覧（分類、量、根拠）。
- 採用した変更とtrade-off、却下した変更と数値。

## 次のPlaybook
- `trim`の条件でも`run_final`がbaselineへ戻らず、QML Profilerの「Memory Usage」のJavaScript heapもrunごとに増え続けるなら`debugging/investigate-memory-leak.md`へ。`raw/mem-*.csv`、`compare.txt`（`trim`、`arena2`）、`mem-profile.qtd`、`heaptrack-summary.txt`を渡す。JavaScript heapの報告にGCのlog（`qt.qml.gc.*`）を根拠として使わない。
- texture/pixmapの解放（`source`を空にする、`Loader.active: false`）が描画costや再表示時間に影響するなら`performance/rendering-performance.md`へ。その比較値を渡す。
- 起動時の確保量が支配的なら`performance/startup-performance.md`へ。`heaptrack-summary.txt`を渡す。
- Qt runtimeのlibrary分（`.so`のRSS）が支配的なら`deployment/build-custom-qt-runtime.md`へ。`pmap.txt`を渡す。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
