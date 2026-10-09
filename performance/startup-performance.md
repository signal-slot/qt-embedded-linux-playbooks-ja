# Qt applicationの起動時間を改善する

## 目的
process起動から操作可能になるまでをtimeline（process start→`main`→QGuiApplication→QML engine→QML load→first frame→操作可能）に分解し、各区間の支配要因（shared library load、plugin discovery、font、QML compile、同期I/O、image decode、hardware init）を特定して短縮する。

## 前提条件
- 対象applicationをReleaseまたはRelWithDebInfoでbuildし、target環境で実行できる。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるのは、採否に使う測定（実行手順1、6、7、11）と電源投入からの区間（実行手順1の前）である。開発PCのoffscreenではfirst frameまでの区間がtargetの値にならないので、markerとscriptの動作確認だけを行う。
- 実行手順1の測定用marker（`startup_main_epoch_ms`、`startup_mark`）と、操作可能になった後に自分で終了する測定用option（例: `--exit-after-ready`）をapplicationへ追加できる。追加できない場合は外部から`startup_total`だけを測り、区間の内訳を「未検証」とする。
- `strace`、`perf`、`LD_DEBUG`をtarget環境で使える。`strace`が使えない場合は`QT_DEBUG_PLUGINS=1`と`QT_LOGGING_RULES`で代替し、file I/Oの時間を直接取れないことを報告に書く。LTTng（`GLOSSARY.md`）は任意で、起動中にGUI threadが他のprocessやdriverに待たされた相手を特定するときだけ使う。
- 測定の間はpage cacheの状態を揃える。cold start（reboot直後、またはpage cacheの破棄）とwarm start（直前に1回起動済み）を区別して記録する。page cacheの破棄とrebootはroot権限が必要で、userの承認を得てから行う。
- 指標の定義は`performance/performance-investigation.md`の実行手順2、測定環境の固定、run数の2段階、変更の当て方、採否の規則は`performance/measurement-harness.md`の実行手順4〜8に従う。起動時間は1 run 1値の指標なので、`compare.py`の単一指標の使い方で判定し、1段目（各5〜29 run）は`--stage1`を付ける。所要時間は1条件 ≈ (起動からreadyまで + 終了) × run数で、cold startは各runにcache破棄（またはreboot）の時間が加わる。見積もりを`decision-log.md`に書く。

## 入力
- 「起動が遅い」と判断された状況（cold/warm、電源投入直後か、再起動か）。
- 「操作可能」の定義。user指定がなければ「最初の画面のinput handlerが応答する時刻」とし、applicationにmarkerを置く。
- Qt version、QML module構成（`qt_add_qml_module`の有無、`qmlcachegen`の有無）、static/shared link。

## 実行手順
実行手順1の前に、電源投入からprocess開始までを分ける。組込み製品の「起動が遅い」は電源投入から画面表示までを指すことが多く、このPlaybookが扱うのはprocessのexec以降だけである。targetで次を実行する（systemdのimageに限る）。
```bash
set -o pipefail; EV="${EVIDENCE_ROOT:?}/startup-performance"; mkdir -p "$EV"
systemd-analyze > "$EV/boot-time.txt" 2>&1                                   # firmware、loader、kernel、userspaceの内訳
systemd-analyze critical-chain "${APP_UNIT:?}" > "$EV/boot-critical-chain.txt" 2>&1   # unitの開始時刻（@）と、前に待ったunit
```
`boot-critical-chain.txt`の`APP_UNIT`の行の`@`（電源投入からunit開始まで）が、実行手順1の`startup_total`より大きければ、支配区間はQtの外（kernel、systemdの依存、splash）にある。その場合はQt以外の問題（BSP、systemdのunit依存、splash）として`boot-*.txt`を添えてuserへ報告し、このPlaybookの残りはprocess以降の区間に限って続けるかをuserに確認する。systemdでないimage（busybox init）では`dmesg`の時刻とapplicationの`startup_main_epoch_ms`から概算し、区間の内訳を未判定とする。
1. timelineの測定点を決め、baselineを測る。applicationに次のmarkerを測定用optionの下で置く。1 run = 1回の起動であり、各区間の値はrawをそのままrun値に使う。
   ```cpp
   // 測定用。production buildでは無効にする。main()の先頭で:
   //   fprintf(stderr, "startup_main_epoch_ms %lld\n", (long long)QDateTime::currentMSecsSinceEpoch());  // process start→mainの区間用（CLOCK_REALTIME）
   //   static QElapsedTimer t; t.start(); fprintf(stderr, "startup_mark main 0\n");
   // 以降の各点で fprintf(stderr, "startup_mark <名前> %.3f\n", t.nsecsElapsed() / 1e6);
   //   guiapp（QGuiApplication構築直後）、engine（QQmlApplicationEngine構築直後）、loaded（load()直後）、
   //   first_frame（QQuickWindow::frameSwappedの初回。Qt::DirectConnectionで1回だけ受ける）、ready（操作可能marker）
   // readyの後、--exit-after-readyならQCoreApplication::quit()する
   ```
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/startup-performance"; mkdir -p "$EV" "$EV/raw"
   [ -f "$EV/measurements.csv" ] || echo 'metric,unit,run,value,condition,stat,timestamp' > "$EV/measurements.csv"
   MODE=warm       # cold startを測る場合はcold。条件名に入れて混ぜない
   N=13            # warm-up 3 + 1段目10 run。compare.pyが「差が小さい」で未判定なら33（warm-up 3 + 30）で取り直す
   for i in $(seq 1 $N); do
     if [ "$i" -le 3 ]; then cond=warmup; run=$i; else cond=baseline-$MODE; run=$((i-3)); fi
     log="$EV/raw/startup-$cond-$run.log"
     s=$(date +%s%3N)
     timeout 60s "$APP" --exit-after-ready 2> "$log"; rc=$?
     echo "$cond,$run,exit=$rc" >> "$EV/run-exit.txt"
     grep -q '^startup_mark ready ' "$log" || { echo "$cond run $run: ready markerなし rc=$rc" >> "$EV/run-failures.txt"; continue; }
     ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
     awk -v s="$s" -v r="$run" -v c="$cond" -v ts="$ts" '
       $1=="startup_main_epoch_ms" {m=$2-s; printf "startup_exec_to_main,ms,%s,%d,%s,raw,%s\n", r, m, c, ts}
       $1=="startup_mark" {t[$2]=$3; o[++n]=$2}
       END {
         for (i=2; i<=n; i++) printf "startup_%s_to_%s,ms,%s,%.3f,%s,raw,%s\n", o[i-1], o[i], r, t[o[i]]-t[o[i-1]], c, ts
         printf "startup_total,ms,%s,%.3f,%s,raw,%s\n", r, m+t["ready"], c, ts
       }' "$log" >> "$EV/measurements.csv"
   done
   awk -F, '$5=="baseline-'"$MODE"'" && $6=="raw"{print $1}' "$EV/measurements.csv" | sort | uniq -c   # 各区間がN-3以上あることを確認する
   ```
   cold startを測る場合は`MODE=cold`とし、warm-up runは行わない（loopを`seq 4 $N`にする）。各runの直前に、承認を得てから`sync; echo 3 | sudo tee /proc/sys/vm/drop_caches`を実行する（root権限）。`startup_exec_to_main`は`date`と`QDateTime`がともに`CLOCK_REALTIME`なので同じclockで引き算できるが、測定中にNTPで時刻が補正されると誤差になる。その他の区間はprocess内のQElapsedTimer（`CLOCK_MONOTONIC`）の差である。各区間のp50/p95を`decision-log.md`へ書く。
2. shared library loadの時間を取る。
   ```bash
   timeout 60s env LD_DEBUG=statistics "$APP" --exit-after-ready 2> "$EV/ld-stats.log"; echo "exit=$?" > "$EV/ld-stats.exit"
   grep -E 'total startup time in dynamic loader|time needed for relocation|time needed to load objects|number of relocations' "$EV/ld-stats.log"
   ldd "$APP" | wc -l          # lddが無いtargetでは: LD_TRACE_LOADED_OBJECTS=1 "$APP" | wc -l（COMMON-QT.mdの「target上の道具」）
   ```
   glibcの出力は`total startup time in dynamic loader: <N> cycles`で、x86ではTSCの値であり現在のCPU周波数で割ってもmsにならない。msへ換算せず、`time needed for relocation: <N> cycles (<割合>%)`と`time needed to load objects`の割合、およびbefore/afterでのcycle数の比だけを比較する。`ldd`の行数が多い（50以上。経験則による仮置きで、userと合意して`decision-log.md`に書く）場合、不要なQt module（例: 使っていないQt Multimedia、Qt WebEngine）のlinkを候補にする。
3. file openのtimelineを取る。`-tt`で絶対時刻、`-T`で各syscall自体の所要時間を付ける。
   ```bash
   timeout 120s strace -f -tt -T -e trace=openat,read -o "$EV/strace-openat.log" "$APP" --exit-after-ready; echo "exit=$?" > "$EV/strace.exit"
   MAIN=$(awk 'NR==1{print $1}' "$EV/strace-openat.log")
   awk -v m="$MAIN" '$1==m && match($0, /<[0-9.]+>$/) {d=substr($0, RSTART+1, RLENGTH-2); if (d+0 >= 0.005) print d, $0}' "$EV/strace-openat.log" | sort -rn | head -20
   grep -c '\.so' "$EV/strace-openat.log"; grep -c 'fonts' "$EV/strace-openat.log"; grep -c 'qmlcache' "$EV/strace-openat.log"
   ```
   `<秒>`がsyscall自体の時間であり、5 ms以上（経験則による仮置き）の`openat`/`read`をGUI thread（tidがpidと同じ行）から抜き出す。行間の`-tt`の時刻差にはsyscall間のCPU処理が含まれるので、syscallの所要時間としては扱わない。library、plugin、font、qmlcache、application dataの件数を`evidence.md`へ書く。
   長い`read`や`connect`の相手がdaemon（D-Bus、設定service）やdriverで、`strace`の行だけでは待たせた相手が分からない場合は、LTTng（`GLOSSARY.md`）で`sched_switch`と`sched_wakeup`を取る。commandは`porting/middleware-integration.md`の実行手順3のkernel traceと同じで、対象を`"$APP" --exit-after-ready`に変える。`babeltrace2`の出力で、GUI threadのtidが`prev_tid`に出る`sched_switch`から、同じtidが`next_tid`に出る行までの間隔をblockの長さとし、その間にGUI threadのtidを`tid`に持つ`sched_wakeup`が出た`cpu_id`で直前に走っていたthread（同じ`cpu_id`の直前の`sched_switch`の`next_comm`）を待たせた相手として`evidence.md`に書く。
4. plugin discoveryを確認する。
   ```bash
   timeout 60s env QT_DEBUG_PLUGINS=1 "$APP" --exit-after-ready 2> "$EV/plugins.log"; echo "exit=$?" > "$EV/plugins.exit"
   # Qt 5.15: "QFactoryLoader::QFactoryLoader() checking directory path"、Qt 6: "qt.core.plugin.factoryloader: checking directory path"
   grep -c 'checking directory path' "$EV/plugins.log"
   # Qt 5.15〜6.3: loaded library "<path>"、Qt 6.4以降: "<path>" loaded library（Qt 6はcategory qt.core.library）
   grep -cE '(^|[^n])loaded library' "$EV/plugins.log"   # unloaded libraryを数えない
   ```
   `checking directory path`の行数がplugin directoryの走査回数で、`loaded library`が実際にloadしたlibrary数。どちらも0件なら`QT_DEBUG_PLUGINS`が効いていないので未判定とする。2つの文言は6.5.3、6.8.3、6.9.3、6.10.2で同じで、Qt 6では`QT_DEBUG_PLUGINS`がcategoryの環境変数overrideとして効く（`Q_LOGGING_CATEGORY_WITH_ENV_OVERRIDE`）。走査directoryに不要なpluginが多い場合は`deployment/qt-application-deployment.md`でplugin構成を絞る。`QT_PLUGIN_PATH`に重複pathがあれば走査が増える。
5. fontの初期化時間を確認する。
   ```bash
   timeout 60s env QT_LOGGING_RULES="qt.qpa.fonts=true" "$APP" --exit-after-ready 2> "$EV/fonts.log"; echo "exit=$?" > "$EV/fonts.exit"
   fc-list | wc -l
   ls -la ~/.cache/fontconfig/ /var/cache/fontconfig/ 2>/dev/null
   ```
   fontconfig cacheがない、またはfont数が1000を超える（経験則による仮置き）環境では、`QGuiApplication`構築後の初回text描画までの区間が伸びる。cache生成（`fc-cache`）はsystem変更なのでuser承認を得る。font directoryを絞る方法はbuild構成で異なる。fontconfigを使うbuildでは`fonts.conf`の`<dir>`で絞る。`QT_QPA_FONTDIR`を読むのは`QFreeTypeFontDatabase`だけなので、fontconfigなしでbuildしたQtに限り有効である。
   CJKのfontを使う製品では、最初の画面で描くglyphの数と`Text.renderType`を`decision-log.md`に書く。既定の`Text.QtRendering`はglyphごとにdistance fieldを作るので、日本語のように種類の多い文字を最初の画面に多く出すと、first frameとmemoryが増える（経験則）。候補は、`Text.NativeRendering`（glyphをbitmapで持ち、拡大縮小に弱い）、6.7以降の`Text.CurveRendering`（distance fieldを作らずcurveで描く）、qttoolsの`distancefieldgenerator`で事前に作ったdistance fieldをfont fileに埋め込む方法である。変更ごとに`startup_loaded_to_first_frame`と`performance/memory-performance.md`の`pss`を比べ、見た目の変化はdesignerに確認する。
6. QML compile cacheと事前compileを確認する。compileはcomponentのload時に起きるので、比較する指標は`startup_engine_to_loaded`（と、対象画面を`Loader`で読む場合はその`loaded`までの区間）にする。
   ```bash
   # QML_DISABLE_DISK_CACHE: Qt 5、Qt 6共通。QML_DISK_CACHE: Qt 6.6以降（AOT、qmlc、disk cacheは GLOSSARY.md）
   run_cond() {  # run_cond <condition> <env...>
     cond=$1; shift
     for i in $(seq 1 10); do   # 1段目。差が小さければ30
       s=$(date +%s%3N); timeout 60s env "$@" "$APP" --exit-after-ready 2> "$EV/raw/startup-$cond-$i.log"
       awk -v s="$s" -v r="$i" -v c="$cond" -v ts="$(date -u +%Y-%m-%dT%H:%M:%SZ)" '$1=="startup_main_epoch_ms"{m=$2-s} $1=="startup_mark"{t[$2]=$3; o[++n]=$2}
         END{if (!("ready" in t)) exit; for (i=2; i<=n; i++) printf "startup_%s_to_%s,ms,%s,%.3f,%s,raw,%s\n", o[i-1], o[i], r, t[o[i]]-t[o[i-1]], c, ts
             printf "startup_total,ms,%s,%.3f,%s,raw,%s\n", r, m+t["ready"], c, ts}' "$EV/raw/startup-$cond-$i.log" >> "$EV/measurements.csv"
     done
   }
   run_cond nocache-$MODE QML_DISABLE_DISK_CACHE=1
   run_cond cache-aot-$MODE QML_DISK_CACHE=aot        # 6.6以降のみ。AOT（native、bytecode）だけを使う
   run_cond cache-qmlc-$MODE QML_DISK_CACHE=qmlc      # 6.6以降のみ。host file systemのqmlcだけを使う
   [ -f "$EV/compare.py" ] || cp "${PLAYBOOKS:?}/scripts/compare_runs.py" "$EV/compare.py"   # performance/measurement-harness.mdの実行手順3
   python3 -I "$EV/compare.py" "$EV/measurements.csv" startup_engine_to_loaded raw nocache-$MODE baseline-$MODE --stage1
   ls ~/.cache/<org>/<app>/qmlcache/ 2>/dev/null | wc -l
   ```
   `nocache`と`baseline`で`startup_engine_to_loaded`の差が`採用可`（cache有効のほうが速い）なら、compile時間が支配している。6.6以降は`cache-aot`と`cache-qmlc`の結果も並べ、どの層（AOT、qmlc）が効いているかを`decision-log.md`に書く。Qt 6では`qt_add_qml_module(... QML_FILES ...)`で列挙したfileがbuild時に`qmlcachegen`でcompileされる（`grep -rl qmlcachegen "$BUILD/build.ninja" "$BUILD/CMakeFiles" 2>/dev/null | head`で確認）。ただしAOTのcodeが使われるのはQML documentをresource file systemから読む場合だけである（documented）。`main()`のload呼び出しが`QQmlApplicationEngine::loadFromModule()`（6.5以降）か`qrc:`のURLであることもsourceで確認する。`QUrl::fromLocalFile()`やfile systemのimport pathから読む構成では、buildに`qmlcachegen`があっても実行時にcompileされる。Qt 5ではqmakeの`CONFIG += qtquickcompiler`（5.11以降のOSSで利用可）で同等になる。cache directoryがread-onlyのtargetでは、実行時cacheが毎回無効になるので事前compileが必須。商用licenseでQt Quick Compiler Extensions（qmlsc）が使える場合は、qmlscの有無も条件として測る。OSSでは使えない（`GLOSSARY.md`の「商用のみのtool・module」）。
7. shader/pipeline cacheを確認する。first frameの前のshader compileとpipeline作成は、組込みGPUでは`startup_loaded_to_first_frame`の大きな区間になる（経験則）。Qt 6.5以降は自動pipeline cacheが既定で有効で、`QStandardPaths::CacheLocation`の下の`qtpipelinecache-<abi>/`へ書き、次回の起動で読む（RHIのbackendとdriverが対応する場合）。Qt 5.15のOpenGL直接描画は`QOpenGLProgramBinaryCache`が`CacheLocation`の`qtshadercache-<abi>/`へprogram binaryを書く。cache directoryに書けないtarget（read-only rootfs、電源断で消えるtmpfsのHOME）では、起動のたびにcompileし直す。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/startup-performance"; SCRATCH="${SCRATCH:?}"; mkdir -p "$EV/raw" "$SCRATCH"
   grep -cE 'qtpipelinecache|qtshadercache' "$EV/strace-openat.log"                  # 0なら、backendがcacheを使わないか文言の変更（未判定）
   grep -E '(qtpipelinecache|qtshadercache).*= -1 ' "$EV/strace-openat.log" | head   # EROFS、EACCES、ENOENTなら書けない・読めない
   # Qt 6.5以降: 環境変数で指定したfileは自動cacheより優先する。cold = 毎回新しい保存先だけを指定（読み込み無し）、warm = targetで事前に作ったfileを読む
   timeout 60s env QSG_RHI_PIPELINE_CACHE_SAVE="$SCRATCH/pcache.bin" "$APP" --exit-after-ready 2> /dev/null; ls -l "$SCRATCH/pcache.bin"
   for i in $(seq 1 10); do
     timeout 60s env QSG_RHI_PIPELINE_CACHE_SAVE="$SCRATCH/pcache-cold-$i.bin" "$APP" --exit-after-ready 2> "$EV/raw/startup-pcache-cold-$i.log"
     timeout 60s env QSG_RHI_PIPELINE_CACHE_LOAD="$SCRATCH/pcache.bin" "$APP" --exit-after-ready 2> "$EV/raw/startup-pcache-warm-$i.log"
   done
   for c in cold warm; do for i in $(seq 1 10); do
     awk -v r="$i" -v c="pcache-$c" -v ts="$(date -u +%Y-%m-%dT%H:%M:%SZ)" '$1=="startup_mark"{t[$2]=$3} END{if (("loaded" in t) && ("first_frame" in t)) printf "startup_loaded_to_first_frame,ms,%s,%.3f,%s,raw,%s\n", r, t["first_frame"]-t["loaded"], c, ts}' "$EV/raw/startup-pcache-$c-$i.log"
   done; done >> "$EV/measurements.csv"
   python3 -I "$EV/compare.py" "$EV/measurements.csv" startup_loaded_to_first_frame raw pcache-cold pcache-warm --stage1 | tee -a "$EV/compare.txt"
   ```
   `pcache.bin`はtargetのGPUとdriverで作る。device、driverのversionが違うcacheはQtが読み飛ばす（documented）ので、開発PCで作ったfileを製品に入れない。`採用可`（warmが速い）なら、量産imageにtargetで作った`pcache.bin`を入れて`QQuickGraphicsConfiguration::setPipelineCacheLoadFile()`（6.5以降）で読む案と、書込みできる永続領域へ`CacheLocation`を向ける案（`XDG_CACHE_HOME`。QML disk cacheの場所も一緒に変わる）を`decision-log.md`に並べる。image buildとflashは承認対象である。Qt 5.15では、program binary cacheの書込み先に書けるかを同じstraceで確かめ、書けなければ永続領域を用意する案を書く。差が小さく`未判定`なら各30 runへ増やす。
8. CPU hot pathを取る。frame pointerなしでbuildされたQtでは`-g`のcall graphが壊れるので`--call-graph dwarf`を使う。
   ```bash
   timeout 120s perf record --call-graph dwarf -o "$EV/perf-startup.data" -- "$APP" --exit-after-ready; echo "exit=$?" > "$EV/perf.exit"
   perf report -i "$EV/perf-startup.data" --no-children -g none --sort dso,sym | grep -v '^#' | head -40 > "$EV/perf-startup.txt"
   ```
   `perf-startup.txt`で上位symbolのcallerまで追うときは、Hotspot（`GLOSSARY.md`）で`perf-startup.data`を開いてもよい（`performance/performance-investigation.md`の実行手順6と同じ扱い。targetのdataは`--sysroot`と`--kallsyms`を渡す）。
   上位が`ld-linux`なら library load、`libQt5Qml`/`libQt6Qml`の`QV4::Compiler`ならQML compile、application binary内の`QmlCacheGeneratedCode::`ならAOT compile済みのQML（binding、関数）の実行、`libfontconfig`ならfont、`libQt5Gui`/`libQt6Gui`のimage読み込み（`QImageReader`）ならimage decodeと分類する。
9. 各処理を「first frame前必須」「操作前必須」「遅延可能」に分類し、`decision-log.md`に表で書く。遅延可能なもの（network接続、DB open、設定以外のfile読み込み、非表示画面のload）は、初回の`QQuickWindow::frameSwapped`に1回だけ接続したslot（接続後に自分で`disconnect`する、またはQt 6では`Qt::SingleShotConnection`）から開始するか、`Loader { asynchronous: true }`でfirst frame後へ移す候補にする。`QTimer::singleShot(0, ...)`は次のevent loop反復で走り、最初の`frameSwapped`より前に実行されうるので、first frame後への移動には使わない。
10. static linkの効果を評価する場合は、Qtをstatic buildした環境が必要であり、license（LGPL）への影響をuserへ確認する。評価のみならstep 2の`ld-stats.log`の`time needed to load objects`の割合から dynamic loaderの比率の上限として見積もる。
11. 改善を1つずつ適用し、step 1と同条件（cold/warmを一致させる）で`condition=after-<変更名>-<MODE>`を追記する。run数、baselineの取り直し（既定は採用のたびに`baseline-2-<MODE>`等を測り直す）は`performance/measurement-harness.md`の実行手順5、6に従う。`python3 -I "$EV/compare.py" "$EV/measurements.csv" startup_total raw baseline-$MODE after-<変更名>-$MODE --k <試行した変更の数> --stage1`の出力が`採用可`の変更だけを残し、`未判定`（差が小さい）なら各30 runへ増やす。採用前に同手順8の副作用（`pss`の`run_peak`、遅延したloadで最初の画面の見た目が変わらないかのscreenshot）を確かめ、frame timeを悪化させないことを`performance/measurement-harness.md`の実行手順7の`frame headroom`の比較で確かめる。

## 判定基準
- pass: timelineの各区間（`startup_exec_to_main`、`startup_*_to_*`、`startup_total`）がbaselineとafterで`performance/measurement-harness.md`のrun数（1段目は各5 run以上（既定10）、差が小さい場合は各30 run）以上`measurements.csv`にあり、支配区間と原因が`strace-openat.log`、`ld-stats.log`、`plugins.log`、`perf-startup.txt`のいずれかで裏付けられ、採用した変更に`startup_total`の`compare.py`の`採用可`の出力がある。
- fail: cold startとwarm startを混ぜて比較した、または測定用optionをproduction buildに残した。
- 未判定: target環境で`strace`と`perf`の両方が使えず、区間の内訳を取れない。その場合はtimelineの区間値だけを報告し、原因特定を「未検証」とする。markerを置けない場合も区間の内訳を未判定とする。
- 人が確認する3点:
  - `boot-critical-chain.txt`: `APP_UNIT`の`@`の値と`startup_total`のp50を比べ、`decision-log.md`が支配区間をQtの内か外か正しく書いている。
  - `measurements.csv`の`condition`列: baselineとafterが同じ`-warm`または`-cold`で終わっている（混ぜていない）。
  - （PMが確認できる点）要約1行目の修正前後の起動時間と測定回数が`decision-log.md`の`compare.py`の出力と同じでその行が`採用可`か、電源投入直後か2回目以降かが書かれているか。

## 証拠
- `<evidence-root>/startup-performance/`に保存する。
- `environment.yaml`（必須）: Qt version、static/shared、cold/warm、filesystem（read-onlyか）、font数、fontconfigの有無、plugin path。
- `measurements.csv`（必須）: `startup_total`と各区間の値（warm-upは`condition=warmup`）。
- `evidence.md`（必須）: `boot-time.txt`、`boot-critical-chain.txt`、`raw/startup-*.log`、`run-exit.txt`、`run-failures.txt`、`ld-stats.log`、`strace-openat.log`、`plugins.log`、`fonts.log`、`perf-startup.txt`へのpath。
- `decision-log.md`（必須）: 電源投入からprocess開始までの区間と判断、処理の3分類表、試した変更の数、採用/却下した変更と`compare.py`の出力。

### 根拠（source位置）
- 検証状況: source照合済み（HotspotとLTTngの手元の実行は参照先の根拠にある）。
判定に使う文言だけに行番号を付け、それ以外はtagとfile、関数名で示す。
- strace: `-f -o`のPID、`-tt`、`-T`はstrace(1)。`systemd-analyze critical-chain`: systemd-analyze(1)。
- LTTngの`sched_switch`（`prev_comm`、`prev_tid`、`next_comm`、`next_tid`）と`sched_wakeup`（`comm`、`tid`）の欄: lttng-modules include/instrumentation/events/sched.h（master、2026-10-15参照）。Hotspot: `hotspot --help`（1.6.0）とhttps://github.com/KDAB/hotspot のREADME（2026-10-15参照）。Hotspotの手元での確認は`performance/performance-investigation.md`の「根拠」、LTTngの手元での確認は`porting/middleware-integration.md`の「根拠」と同じ。
- "checking directory path": qtbase src/corelib/plugin/qfactoryloader.cpp v5.15.19:206、v6.5.3:123,152、v6.8.3:275,304、v6.9.3:276,305、v6.10.2:242,268。"loaded library": qlibrary.cpp v5.15.19:587、v6.5.3:524-526、v6.8.3〜v6.10.2:538-540。`QT_DEBUG_PLUGINS`のenv override: qlibrary.cppの`Q_LOGGING_CATEGORY_WITH_ENV_OVERRIDE`（v6.5.3〜v6.10.2）。
- `QT_QPA_FONTDIR`: qtbase src/gui/text/qplatformfontdatabase.cpp `QPlatformFontDatabase::fontDir()`（v5.15.19、v6.10.2）、読む側はv6.10.2 src/gui/text/freetype/qfreetypefontdatabase.cpp。
- disk cache: qtdeclarative src/qml/doc/src/qmldiskcache.qdoc（v6.10.2。`QML_DISABLE_DISK_CACHE`、`QML_DISK_CACHE`、AOTはresourceから読む場合だけ）、`QML_DISK_CACHE`の実装はv6.6.0 qtdeclarative/src/qml/jsruntime/qv4engine.cpp にあり、v6.5.3に無い。`QQmlApplicationEngine::loadFromModule()`: src/qml/qml/qqmlapplicationengine.h（v6.5.3、v6.10.2）。
- 自動pipeline cache: qtdeclarative src/quick/scenegraph/qsgrhisupport.cpp `automaticPipelineCacheDir()`（`QStandardPaths::CacheLocation` + `qtpipelinecache-<buildAbi>/`、v6.5.3、v6.10.2）と`QSGRhiSupport::preparePipelineCache()`。`QQuickGraphicsConfiguration::setAutomaticPipelineCache()`、`setPipelineCacheSaveFile()`、`setPipelineCacheLoadFile()`（\since 6.5）と、device、driverが合わないcacheを読み飛ばす旨: src/quick/items/qquickgraphicsconfiguration.cppのdocumentation（v6.5.3、v6.10.2）。`QSG_RHI_PIPELINE_CACHE_SAVE`/`LOAD`を読む処理: 同file v6.5.3:799,802、v6.8.3:843,846、v6.10.2:848,851。
- Qt 5.15のprogram binary cache: v5.15.19 qtbase src/gui/opengl/qopenglprogrambinarycache.cpp `QOpenGLProgramBinaryCache`（`CacheLocation`と`GenericCacheLocation`の`qtshadercache-<buildAbi>/`）。
- `Text.renderType`: `Text.CurveRendering`は\since 6.7（v6.10.2 src/quick/items/qquicktext.cpp）で、v6.5.3のqquicktext_p.hに無い。`distancefieldgenerator`: v5.15.19とv6.10.2のqttools src/distancefieldgenerator。

## 終了条件
- 完了: 判定基準のpassを満たし、「操作可能」の定義がuserと一致している。
- 中断: cold startの測定に必要なcache drop権限またはrebootの承認が得られず、userの症状（cold start）を再現できない。
- escalation: static linkやQt runtimeの再構成が必要で、licenseまたはdeployment構成の判断を伴う。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜12時間（warm startの測定。strace、perf等の内訳取得を含む）、人の指示と確認 1〜3時間（「操作可能」の定義の合意）、承認待ちの暦日 0〜2日（cache drop権限とrebootの承認）。cold startでrebootを伴う場合は1 runごとにrebootの時間が加わり、数倍に延びる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=目標の起動時間に達したか、修正前後の値（電源投入直後の起動か2回目以降の起動か）、2行目=支配区間（OSの起動、libraryの読み込み、font、画面定義の読み込み、hardwareの初期化）と、それがQtの内か外かの見立てと確度、3行目=暫定策（設定変更で縮むか）、4行目=影響する機種と、起動画面や見た目の変化、5行目=残る短縮の工数と暦日、6行目=risk上位3つ（副作用: imageの大きさ、memory、build時間を含む）、7行目=採用するか戻すか、判断者と期限、8行目=担当と次の報告日。
- startup timeline表（区間、baseline p50/p95、after p50/p95）。
- 処理の3分類表（first frame前必須 / 操作前必須 / 遅延可能）。
- 支配要因と根拠。

## 次のPlaybook
- plugin構成やQt moduleの削減が必要なら`deployment/qt-application-deployment.md`または`deployment/build-custom-qt-runtime.md`へ。`plugins.log`と`ldd`の出力を渡す。
- QML load後のfirst frame描画が遅いなら`performance/rendering-performance.md`へ。timelineと`perf-startup.txt`を渡す。
- QML compileや初回bindingが支配要因なら`performance/qml-performance.md`へ。step 6の比較値（`nocache`、6.6以降は`cache-aot`、`cache-qmlc`）とload呼び出しの確認結果を渡す。
- 起動時のmemory確保が支配要因なら`performance/memory-performance.md`へ。`perf-startup.txt`を渡す。
- 電源投入からprocess開始までが支配するなら、Qtの範囲外としてuserへ報告し、BSPとsystemd unitの担当者へ`boot-time.txt`と`boot-critical-chain.txt`を渡す。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
