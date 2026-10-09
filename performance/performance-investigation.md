# Qt applicationの性能を調査し改善する

## 目的
症状を1回動かして見て仮説を立て、その仮説に関係する指標を環境を固定したbaselineで測り、支配要因（GUI thread CPU、render thread、GPU、scene graph sync、I/O、memory）を特定する。改善は`COMMON-QT.md`の「修正の採否の2段階」と`performance/measurement-harness.md`の採否の規則（frame間隔の非劣性とheadroomの減少の2本）で`採用可`になったものだけを残す。

## 前提条件
- 対象applicationをRelease または RelWithDebInfo でbuildし、target環境で実行できる。Debug buildしかない場合は測定値を最終判断に使わず、その事実を`decision-log.md`へ書く。
- 開発PCでの起動は`COMMON.md`の規則に従う。offscreenとvncはsoftware adaptationで描く（`GLOSSARY.md`）ので、このPlaybookでtarget限定になるstepは、採否に使う測定（実行手順4、7、8）と`QSG_RENDER_TIMING`の分類（実行手順5）である。開発PCでは手順と計装の動作確認だけを行う。
- 計測の方法は3つに分かれ、applicationへの変更が要るのは3つ目だけである。どこまで進めるかを入力の段階でuserと決め、`decision-log.md`に書く。
  | 方法 | applicationの変更 | 用途 | このPlaybookの手順 |
  |---|---|---|---|
  | 外部観測（`perf`、`top -H`、`/proc`、`QSG_INFO`、GammaRay、`strace`） | 不要 | 初期調査、支配要因の絞り込み | 実行手順0、1、3、5、6 |
  | Qtの診断機能（QML Profiler、`QSG_RENDER_TIMING`、`QSG_VISUALIZE`、`qt.scenegraph.*`） | buildの構成による（`QT_QML_DEBUG`、`QT_FEATURE_qml_debug`） | QMLと描画経路の詳細調査 | 実行手順0、5 |
  | 専用harness（`performance/measurement-harness.md`の計装と`measure.sh`） | 必要（計装と`--perf-run`のような測定用option） | 定量比較、採否判定、回帰試験 | 実行手順2、4、7、8 |
- 専用harnessの計装（`performance/measurement-harness.md`の実行手順1）と、操作をcodeから駆動して操作後に自分で終了する測定用optionをapplicationへ追加できる。追加できない場合は外部観測とQtの診断機能で支配要因の絞り込みまでを行い、採用判定を「未判定」とする（既存のapplicationを渡しただけでは採否判定まで進めない）。
- 判定の一次指標は、application側の計装（`QQuickWindow::frameSwapped`、`QQuickWindow::afterAnimating`）と、QML Profilerのtrace、`QQuickGraphicsConfiguration::setTimestamps()`（Qt 6.6以降）で有効にした`QRhiCommandBuffer::lastCompletedGpuTime()`のようなdocumentedな手段に置く。`QSG_RENDER_TIMING`、`QSG_RENDERER_DEBUG`、`qt.scenegraph.*`の文言は形式が定められておらずpatch releaseでも変わりうるので、分類の補助に限り、0件は「version差の可能性」として扱う。
- target環境のshellで`/proc`と`/sys`を読める。読めない場合は環境固定の項目を「未検証」として記録する。
- `perf`を使える。使えない場合は`top -H`と`QT_LOGGING_RULES`の段階logで代替し、分解能が落ちることを報告に書く。
- `python3`をhostで使える（実行手順8の判定script）。QML Profiler（実行手順0）の前提は`performance/qml-performance.md`の前提条件に従う。
- CPU governorの変更とbackground processの停止はuserの承認を得てから行う。
- 所要時間の式は`performance/measurement-harness.md`の前提条件に従う。実行手順0は数分で終わり、baselineは1段目の各10 runから始める。見積もりを`decision-log.md`に書き、1時間を超えるなら`COMMON.md`の停止条件に従って承認を得る。

## 入力
- userからの症状（「重い」「カクつく」「起動が遅い」等）と、再現する操作手順。
- 目標値。user指定がなければbaselineからの改善幅を目標とし、`decision-log.md`に書く。
- 対象のQt version、build type、QPA、backend、resolution。不明なら実行手順1で取得する。
- 前のPlaybookがあれば、その報告8項目と`evidence.md`。

## 実行手順
0. 1回動かして見る。baselineを取る前に次を1回ずつ行い、分かったことと仮説（例:「`Card.qml:31`のbindingがTimerから毎frame全delegateで再評価される」）を`decision-log.md`に書く。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/performance-investigation"; mkdir -p "$EV"
   export PATH="${QT_PREFIX:?}/bin:$PATH"          # COMMON-QT.mdの「host上のQt tool」
   timeout 30s env QSG_INFO=1 "$APP" --perf-run > "$EV/qsg-info.log" 2>&1; echo "exit=$?" > "$EV/qsg-info.exit"
   grep -cE 'threaded render loop|basic render loop' "$EV/qsg-info.log"     # 0ならsoftware adaptation（GPU経路の手順は対象外）
   # QML Profiler 1 run。QT_QML_DEBUG付きbuildの$APP_QMLDBGで行う（前提はperformance/qml-performance.mdの前提条件）
   timeout 120s qmlprofiler --output "$EV/profile-first.qtd" "$APP_QMLDBG" --perf-run; echo "exit=$?" > "$EV/qmlprofiler-first.exit"
   # GPU経路（targetのQPA、または開発PCのvncgl）だけ: 1 runずつscreenshotを取る（--grabはperformance/rendering-performance.mdの実行手順4）
   for v in batches overdraw changes; do timeout 60s env QSG_VISUALIZE=$v "$APP" --perf-run --grab "$EV/visualize-$v.png"; echo "$v exit=$?" >> "$EV/visualize.exit"; done
   ```
   `profile-first.qtd`の上位は`performance/qml-performance.md`の実行手順3のscriptで出す。Binding、JavaScript、Signal Handling、Creatingのrangeが上位を占めればCPU側（QML）の仮説として`performance/qml-performance.md`へ、`QSG_VISUALIZE=batches`の斜線（unmerged batch）、`overdraw`の大きなtranslucent層、`changes`で毎frame点滅するlayerが目立てばGPU側の仮説として`performance/rendering-performance.md`へ進む見込みを書く。両方に当たる場合は両方を書く。この段では採否を決めず、実行手順2で仮説に関係する指標だけを選び、実行手順4でその指標だけのbaselineを取る。`QT_QML_DEBUG`付きbuildが無い場合はProfilerの段を未実施として記録し、`QSG_INFO`と`QSG_VISUALIZE`だけで仮説を書く。
1. 環境を記録し、`environment.yaml`へ書く。applicationは`timeout`付きで起動し、起動完了は計装の`READY`行で確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/performance-investigation"; mkdir -p "$EV"
   export PATH="${QT_PREFIX:?}/bin:$PATH"          # COMMON-QT.mdの「host上のQt tool」
   qtpaths --qt-version 2>/dev/null || qmake -query QT_VERSION   # Qt 6 / Qt 5
   cmake -LA -N "$BUILD" | grep -E 'CMAKE_BUILD_TYPE|Qt6_DIR|Qt5_DIR'
   file "$APP"
   [ -f "$EV/qsg-info.log" ] || { timeout 30s env QSG_INFO=1 "$APP" --perf-run > "$EV/qsg-info.log" 2>&1; echo "exit=$?" > "$EV/qsg-info.exit"; }   # 実行手順0で取ったもの
   grep -c '^READY' "$EV/qsg-info.log"            # 1以上でなければ起動未確認
   grep -E 'qt\.(scenegraph|rhi)\.general' "$EV/qsg-info.log" | head -20
   # render loop: Qt 6 "threaded render loop"/"basic render loop"、Qt 5.15 "threaded render loop"/"windows render loop"/"QSG: basic render loop"
   # backend:     Qt 6.5以降 "Creating QRhi with backend"、Qt 6.0〜6.4 "Using QRhi with backend"、Qt 5.15はQSG_RHI=1時のみ"Using QRhi with backend"
   grep -E '(Creating|Using) QRhi with backend' "$EV/qsg-info.log"
   ```
   `$BUILD`は対象のbuild directory、`$APP`は対象binaryの絶対path（例: `"$BUILD/app"`）である。`CMAKE_BUILD_TYPE`が`Release`または`RelWithDebInfo`であることを確認する。`READY`が0件、または`exit=124`で`READY`も無い場合は起動未確認として扱い、測定へ進まない。render loopとbackendの文言はQt 6.5.3、6.8.3、6.9.3、6.10.2で同じである（「根拠（source位置）」）。backendの文言はQt 6.5以降が`Creating QRhi with backend`、Qt 6.0〜6.4とQt 5.15（`QSG_RHI=1`のとき）が`Using QRhi with backend`である。qmake projectでは`CONFIG(debug, debug|release)`の分岐と`.pro`の`CONFIG`を確認する。
2. 症状を指標に変換し、`decision-log.md`へ書く。指標は次の表のいずれかに限定し、「重い」のまま先へ進まない。全performance Playbookはこの表の定義を使う。

   | metric | 1 runの定義 | raw sample（`stat=raw`） | run単位の集約値 |
   |---|---|---|---|
   | `frame_time`（ms） | applicationを1回起動し、`op_begin`〜`op_end`の1回の操作を行って終了するまで。操作は連続animation（scroll、transition、animationの再生）に限る | 対象animationの実行中に出た`frame_interval_ns`をmsにした値（`frameSwapped`間隔） | 一次指標は`stat=run_over15`（1.5×refresh間隔を超えたframeの数）。補助に`stat=run_p95`（そのrunのframe間隔のp95） |
   | `input_to_swap`、`input_to_photon`（ms） | 1回の入力操作（tap、key 1回） | 1値 | rawをそのままrun値に使う |
   | `startup_total`、startup区間（ms） | 1回の起動 | 1値 | rawをそのままrun値に使う |
   | `pss`、`rss`、`uss`（kB） | 1回のworkload（起動→操作→idle復帰） | 1秒ごとのsample | `stat=run_baseline`、`run_peak`、`run_final` |
   | `cpu_main`、`cpu_render`（%） | 1回の操作 | `top -H`の1秒ごとの値 | `stat=run_mean` |
   | `gui_frame_ms`、`render_frame_ms`（ms） | `frame_time`と同じrun | 無し | `stat=run_mean`（操作中のthread CPU時間をrefresh間隔1つあたりに換算したheadroom。定義は`performance/measurement-harness.md`の実行手順2） |

   fpsとframe間隔の換算、p95がvsyncで量子化されて動かない範囲があることは`GLOSSARY.md`の「測定と統計」を見る。このため`frame_time`の一次指標は`run_over15`とし、`run_p95`は補助にする。frame間隔がvsyncや表示経路で頭打ちになっても負荷の減少が見えるよう、`frame_time`を測るときはheadroomの`gui_frame_ms`と`render_frame_ms`を同じrunで記録する。`run_over15`は数なので、操作の長さ（`op_begin`〜`op_end`）を条件間で同じにする。1.5×refresh間隔は「1 frame以上落ちた」を数えるための境界で、60 Hzでは25 msになる。
   Qt Quickはupdate要求があるときだけ描くので、animationの停止、data待ち、入力待ちの間の`frameSwapped`間隔はframe dropではない。そのため`frame_time`のsampleは、対象animationの実行中に出たframeだけにする。停止中を含む操作（tap、画面遷移の待ち）の遅さは`input_to_swap`か`startup`区間で測る。
   `measurements.csv`の列は`metric,unit,run,value,condition,stat,timestamp`とし、warm-upは`condition=warmup`、baselineは`condition=baseline`、変更後は`condition=after-<変更名>`で記録する。全runをまとめた要約（`stat=p50|p95|p99|max`）は`run=all`として別行に書き、raw sampleと混ぜない。
3. 測定環境を固定する。手順は`performance/measurement-harness.md`の実行手順4に従い、環境の安定性は同じappの軽い基準画面（`--perf-reference`）の`run_p95`のCVで判定する。問題の画面のCVは症状の性質として報告に書き、環境の判定に使わない。governor、thermal、load averageの値を`environment.yaml`へ書く。
4. 計装を入れ、baselineを測る。計装、`measure.sh`、`compare.py`、run数、初回sampleの扱いは`performance/measurement-harness.md`の実行手順1〜3、5に従い、`PLAYBOOK_NAME=performance-investigation`で実行する。測る指標は実行手順0で書いた仮説に関係するものに限る（frame dropなら`frame_time`とheadroomの`gui_frame_ms`、`render_frame_ms`）。1段目は各10 run（既定。最低5 run）で、`compare.py`が「差が小さい」で`未判定`を出した場合だけ30 runへ増やす。`baseline-summary.txt`の要約値（n、p50、p95、max、`run_over15`の合計、初回frameのjankのrun数、headroomのp50）を`decision-log.md`へ書く。
5. 支配要因を切り分ける。thread別CPUとscene graphの段階時間を取る。`top`はapplicationをbackgroundで起動し、`READY`を確認してから実行する。
   ```bash
   set -o pipefail
   timeout 60s "$APP" --perf-run 2> "$EV/top-run.log" & TPID=$!
   for n in $(seq 1 150); do grep -q '^READY' "$EV/top-run.log" 2>/dev/null && break; sleep 0.2; done
   # top -bは既定の幅でCOMMAND列を切る（"QSGRend+"）。-w 512で全名を出す。topが無いtargetはps -Lで代替する（commは15文字で"QSGRenderThread"が入る）
   APID=$(pgrep -P "$TPID"); [ -n "$APID" ] && { top -H -p "$APID" -b -w 512 -n 5 -d 1 > "$EV/top-threads.txt" 2>&1 || ps -L -o tid,comm,pcpu -p "$APID" > "$EV/top-threads.txt"; }
   wait "$TPID"; echo "exit=$?" >> "$EV/top-run.exit"
   grep -cE 'QSGRenderThread|QThread' "$EV/top-threads.txt"     # 0なら未判定（basic loop、software adaptation、または名前の切り詰め）
   grep -E 'QSGRenderThread|QThread' "$EV/top-threads.txt" | head -20
   timeout 60s env QSG_RENDER_TIMING=1 "$APP" --perf-run 2> "$EV/qsg-timing.log"; echo "exit=$?" > "$EV/qsg-timing.exit"
   # 同じ条件でvsyncによるblockを外したrun。QSG_NO_VSYNC=1はQt 6.4以降。Qt 6.0〜6.3とQt 5.15は、
   # 測定用optionとしてQSurfaceFormat::setSwapInterval(0)を既定formatに設定する。
   timeout 60s env QSG_RENDER_TIMING=1 QSG_NO_VSYNC=1 "$APP" --perf-run 2> "$EV/qsg-timing-novsync.log"; echo "exit=$?" > "$EV/qsg-timing-novsync.exit"
   for f in qsg-timing qsg-timing-novsync; do
     grep -Eo 'sync=[0-9]+' "$EV/$f.log" | cut -d= -f2 | sort -n \
       | awk -v f="$f" '{a[NR]=$1} END{if (NR==0) {print f, "sync n=0 未判定"; exit} printf "%s sync n=%d p50=%s p95=%s\n", f, NR, a[int(NR*0.5+0.5)], a[int(NR*0.95+0.5)]}'
   done | tee "$EV/sync-vsync-compare.txt"
   # render thread側: Qt 6 "syncAndRender: frame rendered in %dms, sync=%d, render=%d, swap=%d"
   #                 Qt 5.15 "Frame rendered with 'threaded' renderloop in %dms, sync=..."、basicは"Frame rendered with 'basic' renderloop in %dms"
   # gui thread側:   Qt 6 "Frame prepared, polish=%d ms, lock=%d ms, blockedForSync=%d ms, animations=%d ms"
   #                 Qt 5.15 "Frame prepared with 'threaded' renderloop, polish=..."
   grep -Eci '(frame rendered in|renderloop in:?) *[0-9]+ *ms' "$EV/qsg-timing.log"
   grep -c 'Frame prepared' "$EV/qsg-timing.log"
   ```
   render thread側の件数が0なら「未判定」とする。文言は形式が定められていないので、0件は次の3つの可能性として記録する: software adaptationで動いている（`QSG_RENDER_TIMING`がcategoryを有効にするのは`QSGDefaultContext`だけ）、frameを描画していない、対象versionで文言が変わった。basic render loopでは`frame rendered`行がGUI thread側から出る。`sync=`、`render=`、`swap=`（render thread側）と、`Frame prepared`行の`polish=`、`blockedForSync=`、`animations=`（GUI thread側）、`qt.scenegraph.time.renderer`の`preprocess=`、`updates=`、`rendering=`を読む。値は整数msであり、1 ms未満の差は判別できない。
   **`beginFrame()`の待ちと`QSG_NO_VSYNC`**（他のPlaybookはこの段落を参照する）: render threadはsyncの前に`QRhi::beginFrame()`を呼び、swapchain imageのacquire、frame slotのfence、vsyncをそこで待つ。この待ちは`sync=`と`blockedForSync=`の時間に入り、blockが`beginFrame()`と`endFrame()`のどちらで起きるかはsourceのcommentでも保証されていない。そのため`sync=`の大きさだけではsync処理の重さとvsync throttling（`GLOSSARY.md`）を区別できない。`sync+render`も、Vulkan、Metal、Direct3Dではvsync待ちを含みうる。また`render=`はGPU命令の発行時間で、GPUの実行時間ではない。`QSG_NO_VSYNC=1`（Qt 6.4以降。Qt 6.0〜6.3とQt 5.15は、測定用optionとして`QSurfaceFormat::setSwapInterval(0)`を使う）は既定formatのswap intervalを0にし、RHIのswapchainにNoVSyncを要求するので、待ちが原因かを切り分けられる。ただしこのrunはanimationをvsyncではなくsystem timerで進めるので、分類にだけ使い、frame timeの採否には使わない。
   分類の根拠として、`decision-log.md`に次の3つを貼る: 分類に使った生の行（`qsg-timing.log`と`top-threads.txt`から各5行。`top-threads.txt`のthread名の行が0件なら、その根拠は未判定と書く）、`sync-vsync-compare.txt`の2行、分類を平易に述べた1段落。人が確かめる1点は「`QSG_NO_VSYNC=1`で`sync=`のp50が縮んだか」である。分類は次のとおり。
   - 1回のstall（1つの`frame_interval_ns`、またはhandler 1回）が200 ms以上で再現する: 性能問題ではなくfreezeとして`debugging/investigate-hang-or-ui-freeze.md`へ。200 msは経験則による仮置きで、user指定の閾値があればそれを使い、`decision-log.md`に書く。各runの最初のsampleだけが200 ms以上の場合は、`first-sample.txt`で`op_wait_ms`の半分を超えていないかを見る。超えていれば計装の誤り（`performance/measurement-harness.md`の実行手順2）であり、超えていなければanimation開始直後の実際に重いframeとして扱う。
   - GUI threadのCPUが高く、`polish=`や`animations=`が大きい: QML/application logic bound。`performance/qml-performance.md`へ。
   - render threadの`render=`が大きくCPUは低い、または`swap=`が大きい: GPU bound またはvsync待ち。`performance/rendering-performance.md`へ。
   - `sync=`（またはGUI thread側の`blockedForSync=`）が大きい: `sync-vsync-compare.txt`で`QSG_NO_VSYNC=1`のrunと比べる。`sync=`のp50が`QSG_NO_VSYNC=1`で縮むならvsync throttling（swapchainの待ち）であり、sync boundではない。縮まないならscene graphのsync処理と判定し、担当は`performance/rendering-performance.md`の実行手順3である。sync処理の内訳はQML Profilerの「Scene Graph」行で確認する。ここでは分類だけ行う。
   - `QSG_NO_VSYNC=1`がbackendやdriverで効かず（frame間隔がrefresh間隔のまま）比較できない場合は、sync boundかthrottlingかを「未判定」として記録する。
   - 症状が起動時のみ: `performance/startup-performance.md`へ。
   - 入力から画面反映までの遅れ: `performance/input-latency.md`へ。
   - RSS/PSSの増加または不足: `performance/memory-performance.md`へ。
6. CPU boundの場合はhot pathを取る。`-g`はframe pointerを辿るので、frame pointerなしでbuildされたQtではcallerが壊れる。その場合は`--call-graph dwarf`を使う。
   ```bash
   # 起動を含めないため、READYの後に操作中のprocessへattachする。OPSECは操作時間（op_begin〜op_end）＋1秒
   timeout 120s "$APP" --perf-run 2> "$EV/perf-run.log" & TPID=$!
   for n in $(seq 1 150); do grep -q '^READY' "$EV/perf-run.log" 2>/dev/null && break; sleep 0.2; done
   APID=$(pgrep -P "$TPID")
   timeout 60s perf record --call-graph dwarf -o "$EV/perf-dwarf.data" -p "$APID" -- sleep "${OPSEC:?}"; echo "exit=$?" > "$EV/perf.exit"
   wait "$TPID"
   perf report -i "$EV/perf-dwarf.data" --no-children -g none --sort comm,dso,sym | grep -v '^#' | head -40 > "$EV/perf-report.txt"
   perf report -i "$EV/perf-dwarf.data" --no-children --sort comm,dso,sym > "$EV/perf-report-callgraph.txt"
   ```
   Qtがframe pointer付きでbuildされていれば`--call-graph dwarf`の代わりに`-g`でもよい。`perf-report.txt`は`-g none`のflatな表なので上位40 symbolが残る。callerは`perf-report-callgraph.txt`で見る。callerの連なりを表で追いにくいときは、Hotspot（`GLOSSARY.md`）で`perf-dwarf.data`を開いてflame graphで見てよい。HotspotはQt applicationなので、開発PCでの起動は`COMMON.md`の規則に従う。targetで取った`perf.data`はsymbol解決に実行fileとlibraryが要るので、`hotspot --sysroot <targetのsysroot> --kallsyms <targetからcopyしたkallsyms> "$EV/perf-dwarf.data"`のようにtargetのsysrootを渡す。判定は`perf-report.txt`で行い、Hotspotの画面はscreenshotを`evidence.md`に添える閲覧用に限る。`perf-run.log`に`op_end`が無い、またはattach前に操作が終わった場合は、操作を長くしてやり直す。
   上位symbolが`libQt5Qml`/`libQt6Qml`ならQML、`libQt5Quick`/`libQt6Quick`ならscene graph、`libGL`/`libEGL`/driver libraryならGPU driver、application binaryならapplication logicと分類する。ただし、Qt 6の`qt_add_qml_module`ではqmlcachegenがbindingと関数をC++として生成してapplication targetへcompileするので、application binary内の`QmlCacheGeneratedCode::`で始まるsymbolはQMLに分類する。JITされたJavaScriptは`[unknown]`になるので、`QV4_PROFILE_WRITE_PERF_MAP=1`を付けて`perf record`を取り直し、perfに`/tmp/perf-<pid>.map`から名前を解決させる（documented）。解析後に`/tmp/perf-<pid>.map`を`$EV`へ移す。symbolが`[unknown]`ばかりならRelWithDebInfoで再buildし、debug infoの有無を`file "$APP"`で確認する。
7. 改善を1つずつ適用する。当て方、baselineの取り直し（既定は採用のたびに`baseline-2`等を測り直す）、最後の`final`と`baseline`の30 runの比較は`performance/measurement-harness.md`の実行手順6に従う。どの方法にしたかを`decision-log.md`に書く。
8. 採否を判定する。frame間隔の指標は`performance/measurement-harness.md`の実行手順7のとおり、`python3 -I "$EV/compare.py" "$EV/measurements.csv" frame headroom <baseline名> after-<変更名> --k "$K"`で、frame間隔の非劣性とheadroomの減少の2本で決める。frame間隔だけで`採用不可`にしない。frame間隔以外の指標（`startup_total`、`input_to_swap`、`pss`）は同じscriptの単一指標の使い方で、1段目は`--stage1`を付ける。`採用可`の変更は、採用する前に同手順8の副作用3点（memoryの`run_peak`、screenshotの比較、見た目が変わる変更のdesignerの承認）を確かめる。試した変更の数K、各変更の`compare.txt`の行、比べたbaselineの名前を`decision-log.md`に書く。他のperformance Playbookも同じ規則で判定する。
9. 目標値に達したか、改善候補が尽きたら止める。候補が尽きた場合は支配要因と残り候補を報告する。

## 判定基準
- pass: 実行手順0の仮説が`decision-log.md`にあり、`measurements.csv`にbaselineと各変更後の`frame_time`（`run_over15`、`run_p95`、`run_first`）とheadroom（`gui_frame_ms`、threaded loopでは`render_frame_ms`）が`performance/measurement-harness.md`の判定基準のrun数（1段目は各5 run以上（既定10）、2段目は各30 run）以上あり、基準画面のCVが0.1以下で、支配要因が実行手順5の分類のいずれかに`qsg-timing.log`、`top-threads.txt`、`perf-report.txt`の該当行で決まり、その根拠3点が`decision-log.md`にあり、採用した変更に`compare.txt`の`採用可`の行と副作用3点の記録がある。
- fail: 問題の画面のCVで環境の安定性を判定した、frame間隔だけで採否を決めた、採用した変更を残したまま次の変更を最初のbaselineと比べて効果を帰属させた、またはRelease buildで再現しない症状をDebug buildの測定だけで判断した。
- 未判定: target環境で`/proc`、`/sys`、`perf`のいずれも使えず分類できない、計装を入れられない、render thread側の`QSG_RENDER_TIMING`行が0件、または`top-threads.txt`のthread名の行が0件（分類の根拠のうちthread別CPUを未判定とする）。その場合は取得できた指標だけで報告し、未取得項目を「未検証」と書く。
- 人が確認する3点:
  - `compare.txt`: 採用した変更の最後の行が`採用可`で、`[frame非劣性]`の行が`悪化なし`か`改善`、`[headroom]`の行のどれかが`減少`、`k=`が`decision-log.md`に書いた試行数と一致する。
  - `first-sample.txt`と`baseline-summary.txt`: 「計装の誤り」の行が無いか、そのrunが追加し直されており、初回frameのjankのrun数が報告に書かれている。
  - （PMが確認できる点）要約1行目の修正前後の数値（落ちたframe等）と測定回数が`compare.txt`の`final`と`baseline`の値と同じで、見た目が変わる変更に`decision-log.md`でdesignerの承認（名前と日付）があるか。

## 証拠
- `<evidence-root>/performance-investigation/`に保存する。
- `environment.yaml`（必須）: Qt version、build type、QPA、backend、resolution、governor、thermal、load average、render loop。
- `measurements.csv`（必須）: 全runのraw sampleとrun単位の集約値。`condition`列でwarmup/reference/baseline/baseline-N/after-*/finalを区別し、`stat`列でraw/run_p95/run_over15/run_first/run_mean/要約値を区別する。
- `evidence.md`（必須）: 実行command、`qsg-info.log`、`profile-first.qtd`、`visualize-*.png`、`measure.sh`、`compare.py`、`raw/`、`reference-cv.txt`、`baseline-summary.txt`、`qsg-timing.log`、`qsg-timing-novsync.log`、`sync-vsync-compare.txt`、`top-threads.txt`、`perf-report.txt`、`run-exit.txt`、`run-failures.txt`へのpath。
- `decision-log.md`（必須）: 実行手順0の仮説、指標の定義、目標値、所要時間の見積もり、warm-upの方針、帰属の方法（baselineの取り直しか独立適用か）、分類結果とその根拠3点、試した変更の数k、採用/却下した変更と`compare.txt`の出力、副作用3点。
- `first-sample.txt`、`perf-report-callgraph.txt`。

### 根拠（source位置）
- 検証状況: scenario実行済み（2026-10-14、Qt 6.11.2、offscreenとvncgl各30 run。Hotspotは2026-10-16）。
判定に使う文言だけに行番号を付け、それ以外はtagとfile、関数名で示す。文言はpatch releaseでも変わりうるので、0件は未判定とする。
- render loopの文言（"threaded render loop"、"basic render loop"）: qtdeclarative src/quick/scenegraph/qsgrenderloop.cpp `QSGRenderLoop::instance()`、v6.5.3:236,241、v6.8.3〜v6.10.2:239,244、v5.15.19:301,306,310。
- backendの文言（"Creating QRhi with backend"）: qsgrhisupport.cpp `QSGRhiSupport::createRhi()`、v6.5.3:1103、v6.8.3:1130、v6.9.3とv6.10.2:1134。v5.15.19の"Using QRhi with backend"は同:197。
- render thread側の文言（"frame rendered in"）: qsgthreadedrenderloop.cpp `QSGRenderThread::syncAndRender()`、v6.5.3:794、v6.8.3:824、v6.9.3とv6.10.2:841、v5.15.19:906。basic loopはqsgrenderloop.cpp `QSGGuiThreadRenderLoop::renderWindow()`、v6.5.3:701、v6.8.3とv6.9.3:743、v6.10.2:734、v5.15.19:818。GUI thread側（"Frame prepared"）: qsgthreadedrenderloop.cpp `QSGThreadedRenderLoop::polishAndSync()`、v6.5.3:1652、v6.8.3:1733、v6.9.3:1753、v6.10.2:1759、v5.15.19:1636。
- `QQuickWindow::frameSwapped()`、`afterAnimating()`、`Flickable::flick()`、`ItemView::positionViewAtIndex()`、`Animation.start()`: v5.15.19とv6.10.2のqtdeclarative src/quick/items/qquickwindow.h、qquickflickable_p.h、qquickitemview_p.h、src/quick/util/qquickanimation_p.h。計装の詳細は`performance/measurement-harness.md`。
- `QSG_NO_VSYNC`: qsgdefaultcontext.cpp `QSGDefaultContext::defaultSurfaceFormat()`でswap intervalを0にする（v6.5.3、v6.8.3〜v6.10.2）、qsgthreadedrenderloop.cppでswapchainへ`NoVSync`を要求する（v6.10.2）。system timerで進む点はsrc/quick/doc/src/concepts/visualcanvas/scenegraph.qdoc（v6.10.2、render loopの節）。
- `QSG_RENDER_TIMING`がcategoryを有効にするのは`QSGDefaultContext`だけ: v6.10.2 qsgdefaultcontext.cpp。
- `beginFrame()`の待ち: v6.10.2 qsgthreadedrenderloop.cpp `QSGRenderThread::syncAndRender()`で、timer開始→`QRhi::beginFrame()`→`syncTime`の順に測り、blockが`beginFrame()`と`endFrame()`のどちらで起きるかは保証しない旨のcommentがある。basic loopは qsgrenderloop.cpp `renderWindow()`。Scene Graph行は同関数の`Q_QUICK_SG_PROFILE_RECORD`。
- `QmlCacheGeneratedCode::`: qtdeclarative src/qmlcompiler/qqmljscompiler.cpp `qSaveQmlJSUnitAsCpp()`（v6.5.3、v6.10.2）。`QV4_PROFILE_WRITE_PERF_MAP`: src/qml/doc/src/javascript/finetuning.qdoc（v6.10.2）、実装 src/qml/jsruntime/qv4functiontable_unix.cpp（v5.15.19、v6.5.3、v6.10.2）。
- Hotspotの`--sysroot`、`--kallsyms`、`--appPath`、`--extraLibPaths`、`--debugPaths`、`--exportTo`は`hotspot --help`（1.6.0）にあり、targetで取った`perf.data`をhostで開く手順はhttps://github.com/KDAB/hotspot のREADME（2026-10-15参照）。Hotspot 1.6.0（2026-10-16、Qt 6.11.2のappを`perf record --call-graph dwarf`で取った365 sampleの`perf.data`）で確認: `QT_QPA_PLATFORM=offscreen hotspot --exportTo <file>.perfparser perf.data`はexit 0で`.perfparser`を書き、`QT_QPA_PLATFORM=vnc:port=5901 hotspot --sysroot / --kallsyms <copy> perf.data`はhostの画面を使わずに起動してport 5901で待ち受けた。一般userがcopyした`/proc/kallsyms`はaddressが0なので`PerfUnwind::InvalidKallsyms ... Mapping is empty`になり、kernel symbolを解決するにはrootでcopyする。
- `top -b -w`: procps-ng top(1)の`-w`（batch modeの出力幅。既定では`QSGRenderThread`が`QSGRend+`に切られ、`-w 512`で全名が出ることを2026-10-14にQt 6.11.2のappで確認）。`ps -o comm`はkernelの`TASK_COMM_LEN`（16、終端を含む）までなので`QSGRenderThread`（15文字）が入る。
- 手元で通した結果（2026-10-14、Qt 6.11.2 /usr/lib64/qt6、22 core、governor powersave、load average約3）: 欠陥5つ（16 msのTimerから全delegateへのbinding fan-out、delegateごとの`layer.enabled`と`MultiEffect`の影、`sourceSize`なしの2400×1600画像、`reuseItems`なし、型注釈なしのJS関数）を入れた2000行のListViewと、5つを直した版を`performance/measurement-harness.md`の計装、`measure.sh`、`compare.py`で測った。offscreen（software adaptation）の各30 runで、`run_over15`は両方とも全runで0、`run_p95`のmedianは11.7→16.9 msで、frame間隔だけの判定は`採用不可`だった。`frame headroom`の判定は`[frame非劣性] 悪化なし`、`gui_frame_ms`のmedian 4.51→1.53 ms（Mann-Whitney U p=2.9e-11）で`採用可`だった。基準画面の`run_p95`のCVは0.0026だった。非劣性をmarginと片側信頼区間で判定する版の`compare.py`（2026-10-16）で同じdataを判定し直すと、offscreen、vncglとも`[frame非劣性]`は`差(after-base)=0.000 片側95%上限=0.000 margin=1.000 -> 悪化なし`、`[判定の種類] 正式`で、判定は変わらず`採用可`だった。vncgl（OpenGL ES 3.2、Mesa、threaded render loop。VNC viewerは接続しない）の各30 runでも、`run_over15`は両方とも0（p=0.56）で、frame間隔だけの判定は`採用不可`だった。`frame headroom`の判定は`悪化なし`、`gui_frame_ms`のmedian 5.76→0.54 ms、`render_frame_ms`のmedian 6.05→2.65 ms（どちらもp=2.9e-11）で`採用可`だった。最初の10 runだけで判定すると、`gui_frame_ms`が分布の重なり無し、中央値の比9.9で1段目の`採用可`になり、offscreenは比3.0で`未判定`（30 runへ）になった。全runが終了時にsegfault（exit 139）したが、`READY`と`op_end`があるので測定値として使った。「計装の誤り」の初回sampleは0件、25 msを超える初回frameのjankも0件だった。実行手順0は`QT_QML_DEBUG`付きbuildのQML Profiler 1 run（offscreen、約5秒）で、`performance/qml-performance.md`の実行手順3のscriptの上位にBinding `Card.qml:31`（432 ms、n=1950）、JavaScript `Card.qml:10 score`（414 ms）、Signal Handling `Main.qml:8`（345 ms、n=238）が出て、`qmllint --compiler warning`の`Card.qml:10`と一致した。

## 終了条件
- 完了: 判定基準のpassを満たし、採用した変更ごとにbefore/afterの分布と判定scriptの出力がある。
- 中断: governor固定やprocess停止の承認が得られず、基準画面のCVが0.1を超えたまま残る。環境固定を依頼して止める。
- escalation: hot pathがGPU driverまたはQt内部で、Qt sourceを読んでも原因を説明できない。`debugging/investigate-qt-framework-bug.md`の前に人間の専門家へ相談する。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜16時間（実行手順0は数分。測定の見積もりが1時間を超える場合は承認後に加算する）、人の指示と確認 1〜4時間（指標と目標値の合意、副作用の確認）、承認待ちの暦日 0〜2日（governor固定、process停止、1時間を超える測定の承認）。支配要因がGPU driverやQt内部に及ぶと延びる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=目標（60 fps等）に達したか。`final`と`baseline`の比較の数値で書く、2行目=支配要因（GUI threadのCPU／render thread／GPU／画面の同期（sync）／I/O／memory）の見立てと確度、3行目=暫定策（設定変更で改善するか）、4行目=他の画面に効くか、見た目の変更があるか、designerの承認、5行目=残る改善の工数と暦日、6行目=risk上位3つ（副作用: memory、起動時間、見た目を含む）、7行目=採用するか戻すか、判断者と期限、8行目=担当と次の報告日。1行目の例:「3秒のscrollで落ちたframe 23→2。変更はCard.qmlの3点。memoryと起動時間は悪化なし。Cardを使う4画面に効く。影の見た目が変わるのでdesignerの承認を得た」。p値と信頼区間は付録に回す。
- `COMMON.md`の報告8項目。
- before/after表（指標、条件、run数、`run_over15`の合計と`run_p95`のp50/p95、`gui_frame_ms`と`render_frame_ms`のp50、`compare.txt`の判定、bootstrapの95%信頼区間、比べたbaselineの名前）。
- 支配要因の分類と、その根拠（`qsg-timing.log`、`perf-report.txt`の該当行）、実行手順0の仮説との一致。
- 採用前の副作用3点の記録と、却下した変更と数値。

## 次のPlaybook
- 支配要因がQML/application logicなら`performance/qml-performance.md`へ。`measurements.csv`、`measure.sh`、`qsg-timing.log`、`perf-report.txt`を渡す。
- 支配要因がGPU、sync、batchingなら`performance/rendering-performance.md`へ。同じ証拠を渡す。
- 症状が起動時に限るなら`performance/startup-performance.md`へ。`environment.yaml`を渡す。
- 入力遅延なら`performance/input-latency.md`へ。render loopとbackendの記録を渡す。
- memoryなら`performance/memory-performance.md`へ。RSS/PSSのbaselineを渡す。
- 1回のstallが200 ms以上なら`debugging/investigate-hang-or-ui-freeze.md`へ。該当runの`raw/*.log`と`qsg-timing.log`を渡す。`debugging/investigate-hang-or-ui-freeze.md`から画面遷移の一回のstallとして来た場合は適用しない。
- Qt内部のhot pathがbugと疑われる: `debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合は`debugging/investigate-qt-framework-bug.md`へ。このPlaybookでの条件は、`architecture/review-qml-cpp-boundary.md`の該当step（ownership、thread、binding loop）を通したこと、Qt標準のItemだけの固定内容のsceneで再現することである。version条件は、同じLTS系列の最新patch release（商用を含む）で再現すること。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。`perf-report.txt`、再現手順、`QSG_NO_VSYNC=1`との比較（`sync-vsync-compare.txt`）、QML Profilerのtrace（`.qtd`）、比較した2つのQt versionとbackendを渡す。添付logは`qt.scenegraph.general`、`qt.rhi.*`、`qt.qpa.*`（platform依存の場合）、`qt.scenegraph.time.renderloop`に絞り、`QSG_RENDERER_DEBUG`のdumpは「batch数N、うちopaque M」のような要約にする。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
