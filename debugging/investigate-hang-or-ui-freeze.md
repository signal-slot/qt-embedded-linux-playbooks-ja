# Qtのhang / UI freezeを調査する

## 目的
GUI threadが応答しない原因を、deadlock（永久に戻らない）と遅延（時間が経てば戻る）に分けて特定し、止めている呼び出しのsource位置を証拠付きで示す。

## 前提条件
- freeze中のprocessのstackを取れる。`gdb`、`eu-stack`（elfutils）、`pstack`のいずれか。Yocto imageに無い場合は`COMMON-QT.md`の「target上の道具」（`tools-debug`/`tools-profile`/`dbg-pkgs`）に従う。
- 起動済みprocessへのattachには`ptrace`の許可が要る。`cat /proc/sys/kernel/yama/ptrace_scope`が`1`以上だと同一userでもattachが`ptrace: Operation not permitted`（日本語localeでは`ptrace: 許可されていない操作です`）で失敗し、gdbのexit codeは0のままである。sudoを使わない代替は、applicationをgdbの子processとして起動してsignalでstackを取る方法（step 3）である。`ptrace_scope`の変更とsudoは承認対象である。
- debug symbolがある。無い場合は`debugging/investigate-crash.md`のstep 3と同じ方法で用意する。
- `perf`は遅延の計測に使う。`perf record -g`はCPU上で走っている間のsampleしか取らないので、mutex、sleep、I/Oで止まっている待ち（off-CPU）は`perf sched record`（`sched:sched_switch`のtrace。`/sys/kernel/tracing`へのaccessが要り、多くの環境でroot権限なので承認対象）か、stack sampling（step 3b）で見る。
- core dumpはuser dataを含むため、evidence外の`$SCRATCH`（`COMMON.md`の既定）配下に置く。
- `$APP`がtarget向けのbinaryなら、step 2〜7をtargetで行うことを既定にする（`START-HERE.md`の「Playbook選択ルール」（GPU、render thread、eMMC、CPU周波数に依存しうる症状はtargetでの測定を先にする項）規則）。組込みHMIのfreezeは、GPU driver、eMMC、CPU周波数、thermalの影響でtargetでしか出ないことが多い（経験則）。開発PCは、host buildできるharness（step 2）とheartbeatの論理的な確認に限る。targetでの実行は`COMMON-QT.md`の「製品binaryがtarget向けのとき」と「target上の道具」に従い、承認を得る。
- 開発PCでの起動は`COMMON.md`の規則に従う。threaded render loop、render thread、GPU driverでのfreezeはoffscreen/vncでは再現しない（step 1）。
- 調査の時間上限（例: 2日。経験則による仮置き）を、作業開始前にuserと決めて`decision-log.md`に書く。上限の50%と100%で途中報告し（`COMMON.md`の「停止条件」）、上限に達したら、確定したこと、仮説、次に要る作業と時間を報告して止める。延長するかはuser（予算を持つPM）が決める。

## 入力
- freezeの症状（完全停止か、数秒後に戻るか）、発生操作、頻度、環境。
- freeze中に取得済みのstack、log、screenshotがあればそのfile。
- 対象のthreading構成（worker thread、render thread、QThreadPoolの使用有無）。
- 変更の許可範囲（instrumentationの追加を含むか）。
- Qt prefix（`QT_PREFIX`）。
- 修正のpassの目標（顧客と合意する合格基準。止まる時間の上限。例: 修正後のp95が100 ms以下）。顧客の要求か仕様書から取り、無ければPMが顧客と合意する。合意まではPlaybookの値を仮置きとして使い、仮置きの値を顧客へ出す前にPMの確認を取る。出典を`decision-log.md`に書く。

## 実行手順
1. 変数を初期化し、環境を`environment.yaml`へ記録する。Qt version、QPA、render loop、threadの数、`QT_QPA_PLATFORM`/`WAYLAND_DISPLAY`/`XDG_SESSION_TYPE`/`DISPLAY`の値を含める。実際に使われたQPAとgraphics APIは、public APIのprobe（`QGuiApplication::platformName()`、`QQuickWindow::graphicsApi()`（Qt 6）または`window->rendererInterface()->graphicsApi()`）をapplicationかreproducerに1回出力させて確認し、render loopのlog文言は補助の証拠にする。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/investigate-hang-or-ui-freeze"; mkdir -p "$EV"
   DUMPS="${SCRATCH:?}/investigate-hang-dumps"; mkdir -p "$DUMPS"
   export PATH="${QT_PREFIX:?}/bin:$PATH"
   SRC=/abs/path/to/repo
   APP=/abs/path/to/app
   export QT_QPA_PLATFORM=offscreen         # COMMON.mdの規則。描画を見るstepだけ vnc:port=5901
   timeout 30s env QSG_INFO=1 "$APP" > "$EV/sg-info.log" 2>&1; echo "$?" > "$EV/sg-info-exit-code.txt"
   grep -E "threaded render loop|basic render loop|windows render loop|Loading backend software" "$EV/sg-info.log" || echo "未判定: render loopを確認できない（Qt Quick以外）"
   ```

   `START-HERE.md`の「症状別の初動（最初の5分）」のcrashの行の道具も試し、結果を`evidence.md`に書く。hangでの使いどころは次の2つである。
   - `QML_IMPORT_TRACE=1`（Qt 6.2以降は`QT_LOGGING_RULES=qt.qml.import=true`と同じcategoryを有効にする。6.10.2で確認）: 画面遷移で止まる場合に、遷移先のQML moduleの探索とplugin読み込みに時間を使っていないか（同じpathを何度も探していないか）を時刻付きで見る。
   - `strace -f -tt -e trace=openat,fsync,fdatasync <app>`: freezeの時刻に、fontconfigのcache（`fontconfig`配下）、画像、設定fileのopenや`fsync`が並んでいないか、数百ms以上の空白の前後の呼び出しを見る。

   上のcommand blockの`QT_QPA_PLATFORM=offscreen`は、開発PCでhost buildを動かす場合だけに使う。targetでは製品のQPA（eglfs、wayland）のまま実行する。offscreenとvncではQt Quickは必ずsoftware adaptationで描き（`COMMON.md`）、`Loading backend software`だけが出てrender loopの行は0件になる。この構成での起動確認は`Loading backend software`かprobeの`graphicsApi()`が`Software`であることで行う。threaded render loop、render thread、GPU driverでのfreezeはこの構成では再現しないため、step 6はhostの画面（userの許可が必要）かtarget機器で行い、どちらかを`environment.yaml`に書く。
2. freezeを再現する手段を決め、freeze時間の測り方を用意する。
   - 操作で起きるfreezeは、`COMMON-QT.md`の「製品binaryがtarget向けのとき」（GUI操作で起きる症状をoffscreenで再現する項）に従い、操作をcodeから駆動する。例: 製品のQMLを`QQuickView`で読み、`QTest::qWaitForWindowExposed(&view)`の後に`QTest::mouseClick(&view, Qt::LeftButton, {}, QPoint(100, 200))`で「保存」ボタンの座標を押し、`QTest::qWait(500)`を挟んでN回繰り返す小さなharness（`repro_driver`、`Qt::Test`をlinkする）をscratchのworktreeに置く。`$APP --your-repro-args`はこのharnessの起動commandに読み替える。
   - freeze時間は、GUI threadの`QTimer` heartbeatの欠落幅で測る。承認を得て、applicationかharnessに次を一時的に入れる。

     ```cpp
     // GUI threadで16 msごとにtimestampを出す。freeze中は出ないので、間隔の最大値がfreeze時間になる
     auto *hb = new QTimer(qApp); hb->setTimerType(Qt::PreciseTimer); hb->setInterval(16);
     QObject::connect(hb, &QTimer::timeout, [] { fprintf(stderr, "hb %lld\n", (long long)QDateTime::currentMSecsSinceEpoch()); });
     hb->start();
     ```

     ```bash
     EV="${EVIDENCE_ROOT:?}/investigate-hang-or-ui-freeze"
     awk -v run=1 -v ts="$(date -Is)" '$1=="hb"{ if (p) { d=$2-p; if (d>max) max=d } p=$2 } END { printf "freeze_duration,ms,%d,%d,repro-v1,raw,%s\n", run, max, ts }' "$EV/run-1.log" >> "$EV/measurements.csv"
     ```

     1 runの`freeze_duration`は、heartbeat間隔の最大値（ms）である。戻らないrunは`value`を`inf`とする。修正の採否に使う場合のrun数は、`COMMON-QT.md`の「修正の採否の2段階」に従う（差が大きければ各5〜10 run、小さいときだけ各30 run以上とMann-Whitney U）。
   - 戻るまでの時間で分岐する。戻らない、または10秒以上止まる（5秒間隔で3回のstackを取れる長さとして置いた経験則の値）ならstep 3a、数秒以内に戻るならstep 3bへ進む。
3. freeze中のstackを取る。

   3a. 戻らないfreeze: 全threadのstackを3回、5秒以上間隔を空けて取る。applicationは`timeout`付きで背景起動し、PIDを確定してから取る。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-hang-or-ui-freeze"; DUMPS="${SCRATCH:?}/investigate-hang-dumps"; APP=/abs/path/to/app
   timeout 1800s "$APP" > "$EV/run.log" 2>&1 &
   sleep 5; PID=$(pgrep -n -f "^$APP"); test -n "$PID" || echo "未判定: PIDを取れない"
   # ここでfreezeを再現させる
   for n in 1 2 3; do LC_ALL=C gdb -batch -p "$PID" -ex "thread apply all bt" > "$EV/stacks-$n.txt" 2>&1; sleep 5; done
   grep -l 'ptrace: ' "$EV"/stacks-*.txt && echo "未判定: attachできない（ptrace_scope）。下のgdb起動に切り替える"
   eu-stack -p "$PID" > "$EV/stacks-eu.txt" 2>&1          # gdbが無い場合
   ps -L -o tid,stat,comm -p "$PID" > "$EV/thread-states.txt"
   gcore -o "$DUMPS/core-hang" "$PID"                      # 後で bt full を取るためのcore。evidence外に保管
   ```

   attachできない場合は、applicationをgdbの子processとして起動し、freeze中に`SIGINT`を3回送る。gdbは`SIGINT`で止まってstackを出し、applicationへはsignalを渡さない。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-hang-or-ui-freeze"; APP=/abs/path/to/app
   printf '%s\n' 'set pagination off' 'set confirm off' 'run' \
     'thread apply all bt' 'continue' 'thread apply all bt' 'continue' 'thread apply all bt' 'kill' > "$SCRATCH/hang3.gdb"
   timeout 1800s gdb -batch -x "$SCRATCH/hang3.gdb" --args "$APP" > "$EV/stacks-gdb.txt" 2>&1 &
   sleep 5; PID=$(pgrep -n -f "^$APP")      # gdb自身のcommand lineは "gdb" で始まるので一致しない
   # ここでfreezeを再現させる
   for n in 1 2 3; do kill -INT "$PID"; sleep 5; done; wait
   ```

   3回とも同じframeで止まっていればdeadlockまたは永久待ち、frameが進んでいれば遅延と分類する。`thread-states.txt`の`STAT`列（`S`=sleep、`R`=running、`D`=uninterruptible）を`thread-map.md`へ転記する。
   - 自分で起動したのではないprocess（user、顧客機、実機で動いているもの）からsignalでcoreを取る`kill -ABRT <PID>`はprocessを終了させ、freeze状態を失う。承認を得てから実行する。

   3b. 数秒で戻るfreeze: 人の操作に合わせてstackを取ることはできないので、操作の前からsampleを取り続け、freeze区間（step 2のheartbeatが欠けた時刻の範囲）のsampleだけを数える。attachできる環境では`eu-stack`を200 ms間隔で回す。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-hang-or-ui-freeze"; APP=/abs/path/to/app
   timeout 600s "$APP" > "$EV/run-1.log" 2>&1 &
   sleep 3; PID=$(pgrep -n -f "^$APP")
   while kill -0 "$PID" 2>/dev/null; do echo "@ $(date +%s%3N)"; eu-stack -1 -p "$PID" 2>&1; sleep 0.2; done > "$EV/samples-eu.txt" &
   # ここで操作を再生する（step 2のharness）。終わったらapplicationを終了させる
   ```

   `perf`が使える環境（targetでは`tools-profile`）では、stack samplingより先に、操作の前から`perf record -g`（on-CPU）と`perf sched record`（off-CPU、承認対象）を回す（step 7）。SIGINTやptraceでprocessを200 msごとに止めるsamplingは、targetでは処理のtimingを大きく乱し、再現率30%程度の間欠的なstallが消えることがある。stack samplingを使った場合は、samplingの有無で再現率が変わらないかを`measurements.csv`の`condition`（`sampling-gdb`、`no-sampling`）で分けて記録する。

   attachできず`perf`も無い環境では、3aのgdb起動を使い、GUI thread（thread 1）のstackを200 ms間隔で取る。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-hang-or-ui-freeze"; APP=/abs/path/to/app
   printf '%s\n' 'set pagination off' 'set confirm off' 'handle SIGINT stop print nopass' 'run' \
     'while 1' '  thread apply 1 bt 30' '  continue' 'end' > "$SCRATCH/sample.gdb"
   timeout 600s gdb -batch -x "$SCRATCH/sample.gdb" --args "$APP" > "$EV/samples-gdb.txt" 2>&1 &
   sleep 1; PID=$(pgrep -n -f "^$APP")
   while kill -INT "$PID" 2>/dev/null; do sleep 0.2; done; wait   # applicationが終わるまで200 msごとに止めてstackを取る
   ```

   gdbの下ではapplicationの標準errorも`samples-gdb.txt`に入るので、heartbeatの行とsampleの順序で区間を対応付ける。freeze区間のsampleで最も多い最上位application frameと、その直下のQt frameを`thread-map.md`に件数付きで書く。freeze区間のsampleが3件未満なら未判定として、間隔を100 msに縮めて取り直す。
4. GUI threadを特定する。`thread apply all bt`で`QCoreApplication::exec`または`main`を含むthreadがGUI threadである。そのthreadの最上位application frameと、その直下のQt frameを`evidence.md`へ書く。
5. GUI thread上のblocking呼び出しを分類する。次のframeが`#0`〜`#10`に出るかで判定する。
   frame名のうちpublic APIでないものは非公開の実装関数で、名前と分割はversionで予告なく変わる。使う前に対象versionのsourceで定義を確認する（確認済みの位置は「証拠」の「根拠（source位置）」）。

   | symbol | 意味 |
   |---|---|
   | `QBasicMutex::lockInternal` | mutex待ち |
   | `QSGThreadedRenderLoop::polishAndSync` | render threadとの同期待ち（`GLOSSARY.md`のsync） |

   - 同期待ち: `QThread::wait`、`QWaitCondition::wait`、`QSemaphore::acquire`、`QFuture::waitForFinished`、`QFutureWatcher`なしの`QFuture::result`。mutexは、Qt 5では`QMutex::lock`、Qt 6では`QMutex::lock`がinlineのため`QBasicMutex::lockInternal`と、その下の`syscall`/futex待ちのframeで判定する。相手threadのstackも同じfileから引き、どちらが何を待っているかの対を`decision-log.md`に書く。
   - 同期I/O: `QProcess::waitForFinished`、`QNetworkReply`を`QEventLoop::exec`で待つ構造、`QFile::readAll`、`QImage::load`、`QSqlQuery::exec`、`QDBusInterface::call`（`QDBus::Block`）。
   - nested event loop: `QEventLoop::exec`、`QDialog::exec`、`QMessageBox::exec`、`QMenu::exec`がGUI thread stackに2段以上ある。再入によりslotが二重実行されていないか、`bt`の重複frameで確認する。
   - BlockingQueuedConnection: 送信threadが`QMetaObject::activate`→`QSemaphore::acquire`で止まり、受信threadがGUI threadでかつGUI threadも何かを待っている。`grep -rn "BlockingQueuedConnection" "$SRC/src"`で接続箇所を列挙する。同じthreadへのBlockingQueuedConnectionはQtが検出してwarningを出すため、`run.log`を次で検索する。

     ```bash
     EV="${EVIDENCE_ROOT:?}/investigate-hang-or-ui-freeze"
     grep -n "Dead lock detected while activating a BlockingQueuedConnection" "$EV/run.log"
     ```

     1件以上あれば、そのconnectionをdeadlockの原因として記録する。0件は「同一threadへのBlockingQueuedConnectionは無い」ことだけを示し、別thread間の相互待ちは除外しない。
   - 長いmodel更新: `QAbstractItemModel::beginResetModel`〜`endResetModel`の間、または`QSortFilterProxyModel::invalidate`内で止まる。

   画面遷移時や初回操作時に一回だけ起きるstall（数百ms〜数秒、再現率が低い）は、次の型が典型である（経験則）。確認方法の結果を`thread-map.md`に書く。

   | 型 | stackに出るframe、確認方法 | 暫定策の例 |
   |---|---|---|
   | JavaScriptのGC | `QV4::MemoryManager::runGC`。`QT_LOGGING_RULES="qt.qml.gc.allocatorStats=true"`の`========== GC ==========`の時刻とheartbeatの欠落を対応付ける（logの形式は補助。判定はstackとheartbeat） | 遷移の外で`gc()`/`QQmlEngine::collectGarbage()`を呼ぶ、JavaScriptでの一時objectの生成を減らす |
   | QMLのcompileとobject生成 | `QQmlTypeLoader`、`QQmlComponent::create`、`QQmlObjectCreator::create` | `qt_add_qml_module`でのahead-of-time compile（qmlcachegen）、遷移先を`Loader { asynchronous: true }`で先に読む |
   | 同期の画像decode | `QImageReader::read`、`QImage::load`がGUI threadにある。`Image`の`asynchronous: false`（local fileの既定）で大きな画像 | `asynchronous: true`、`sourceSize`で縮小decode |
   | 初回のshaderとpipelineのcompile | render thread（basic loopではGUI thread）に`glLinkProgram`、`glCompileShader`、`vkCreateGraphicsPipelines`、driverのcompiler | `QQuickGraphicsConfiguration::setPipelineCacheSaveFile`/`setPipelineCacheLoadFile`（環境変数は`QSG_RHI_PIPELINE_CACHE_SAVE`/`QSG_RHI_PIPELINE_CACHE_LOAD`）。read-only rootfsでは書ける場所にcacheを置く |
   | fontconfigのcache生成 | `QFontconfigDatabase::populateFontDatabase`、`FcFontList`の下。初回起動だけ遅い。step 1の`strace`でfontconfigのcache fileへの書込み | imageの作成時に`fc-cache`を実行しておく |
   | eMMCのfsync | `fdatasync`/`fsync`が`QSaveFile::commit`（`QSettings::sync`を含む）の下にある。`/proc/<pid>/status`の`State: D`、`ps -L -o tid,stat`の`D` | 書込みをworker threadへ移す、書込みの回数を減らす |
   | 名前解決 | `QHostInfo::fromName`、`getaddrinfo`がGUI threadにある | `QHostInfo::lookupHost`（非同期）へ置き換える |
   | system全体 | stackはGUI thread以外の理由を示さない。同じ時刻に他processの負荷、`D`状態、CPU governorとthermalによる周波数低下がある。`journalctl -o short-precise`、`dmesg -T`、`cat /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor`、`/sys/class/thermal/thermal_zone*/temp`、`perf sched timehist`をfreezeの時刻と並べる | 製品側の設定（governor、他serviceの起動順）をuserとBSPの担当者へ渡す |
6. render threadを確認する。`QSGRenderThread`という名前のthread（`info threads`で表示）が`eglSwapBuffers`、`glFinish`、`vkWaitForFences`、`QSGRenderThread::sync`で止まり、GUI threadが`QSGThreadedRenderLoop::polishAndSync`で待っていれば、render threadまたはGPU driverの待ちである。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-hang-or-ui-freeze"; APP=/abs/path/to/app
   timeout 300s env QSG_RENDER_LOOP=basic "$APP" > "$EV/run-basic.log" 2>&1   # Qt 5 / Qt 6共通。basicで再現しなければthreaded loop固有の問題
   ```

   Qt 6は`QSG_RHI_BACKEND=opengl`（または`vulkan`）でbackendを切り替えて再現を比較する。Qt 5.15の既定はOpenGL直接である。`QSG_RHI=1`でRHI経路を試せるが、tech previewであり製品の経路と異なるため、比較結果は参考扱いとして表に残す。
7. 遅延（戻る）の場合はprofileで支配要因を取る。数秒で戻るfreezeでは、操作を再生する前から`perf record`を回し、freeze区間を含めて記録する。perfのflagは対象環境で`perf record --help`で確認する。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-hang-or-ui-freeze"; DUMPS="${SCRATCH:?}/investigate-hang-dumps"; APP=/abs/path/to/app
   PID=$(pgrep -n -f "^$APP"); test -n "$PID" || echo "未判定: PIDを取れない"
   timeout 60s perf record -g -o "$DUMPS/perf.data" -p "$PID" > "$EV/perf-record.txt" 2>&1 &   # 操作の前に開始し、60秒で止まる
   # ここで操作を再生する
   wait
   perf report -i "$DUMPS/perf.data" --no-children --stdio > "$EV/perf-report.txt"
   ```

   CPUを使わない待ち（mutex、sleep、I/O）は、承認を得て`perf sched record`でoff-CPUの時間を取る。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-hang-or-ui-freeze"; DUMPS="${SCRATCH:?}/investigate-hang-dumps"; APP=/abs/path/to/app
   PID=$(pgrep -n -f "^$APP"); test -n "$PID" || echo "未判定: PIDを取れない"
   timeout 60s perf sched record -g -o "$DUMPS/sched.data" -p "$PID" > "$EV/perf-sched-record.txt" 2>&1 &   # tracefsの権限が要る（承認対象）
   # ここで操作を再生する
   wait
   perf sched timehist -i "$DUMPS/sched.data" --state -g > "$EV/perf-sched-timehist.txt" 2>&1
   ```

   `perf report`の上位5 symbolと、それを呼ぶapplication frameを`evidence.md`へ書く。`perf-sched-timehist.txt`では、GUI threadの`wait time`がfreeze時間に近い行と、そのときのstate（`S`、`D`）とcall chainを書く。perfのsampleが少なくfreeze区間の支配frameが出ず、`perf sched`も使えない場合は、step 3bのsampleで判断する。
   on-CPUとoff-CPUを1つのtimelineで見たいときは、Hotspot（`GLOSSARY.md`）のREADMEにあるoff-CPU用のflag（`perf record -e cycles -e sched:sched_switch --switch-events --sample-cpu -m 8M --aio -z --call-graph dwarf`）で取り直し、Hotspotで`perf.data`を開く。`--aio`と`-z`の有無も`perf record --help`で確認する。`perf sched`が無くLTTng（`GLOSSARY.md`）がある環境では、`porting/middleware-integration.md`の実行手順3のkernel traceで`sched_switch`を取り、GUI threadのtidが`prev_tid`の行から`next_tid`になる行までの間隔をfreeze時間と比べる。
8. 原因箇所が絞れない場合、または証明が必要な場合、userの許可を得てinstrumentationを追加する。追加先はGUI threadのevent処理である。

   ```cpp
   // QCoreApplication::notify を override するか、対象slotの入口と出口で計測する
   QElapsedTimer t; t.start();
   // ... 既存処理 ...
   if (t.elapsed() > 50) qWarning("slow: %s took %lld ms", Q_FUNC_INFO, t.elapsed());
   ```

   閾値（例: 50 ms。経験則による仮置きで、userと合意して`decision-log.md`に書く）と測定したslotを`measurements.csv`に`slot_duration,ms,<run>,<value>,<slot名>,raw,<timestamp>`の形で最低10回分記録する。QML側のslotが疑われる場合も、QMLから呼ばれるC++ slotの入口で同じ計測を行う。
9. 修正がuserの依頼範囲にある場合のみ、最小の変更（同期待ちをsignal/slot化、処理をworker threadへ移動、nested loopの除去）を加え、step 2と同じ条件で再測定する。採否は`COMMON-QT.md`の「修正の採否の2段階」で決める。修正前後の範囲が重ならず中央値の差が10倍以上（例: 2秒のfreezeが20 ms）なら、各5〜10 runの値と範囲を`decision-log.md`に書いて採用する。差が小さい場合だけ各30 run以上を取り、次のcommandで判定して出力2行を`decision-log.md`にそのまま貼る。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/investigate-hang-or-ui-freeze"
   python3 -I "${PLAYBOOKS:?}/scripts/compare_runs.py" "$EV/measurements.csv" freeze_duration raw repro-v1 after-<変更名> --boot-stat p95 | tee -a "$EV/compare.txt"
   ```

   `PLAYBOOKS`はこのPlaybook集のroot directory（`scripts/`がある場所）である。worker threadへ移動した場合は、移動した処理がQWidget/QQuickItemへaccessしないことを次のどちらかで示す。TSanはthreadの所属違反を検出しないため、この確認には使わない。
   - 移動した関数から呼ばれる関数を呼び出しgraphとして列挙し、GUI object（QWidget、QQuickItem、QQuickWindow、それらを保持するmember）への参照が無いことをsource位置付きで`decision-log.md`に表で示す。
   - 承認を得て、GUI objectへaccessする関数の入口に`Q_ASSERT(QThread::isMainThread())`（Qt 6.8以降。それ以前は`Q_ASSERT(QThread::currentThread() == qApp->thread())`）を一時的に入れ、debug buildで修正後のworkloadを実行してabortしないことを確認する。確認後に外す。
10. 原因をCOMMON.mdの5分類（Confirmed root cause / Strong hypothesis / Ruled-out causes / Unknowns / Confidence）で`decision-log.md`へ書く。

## 判定基準
- pass: 次をすべて満たす。
  - stackが取れている。3aでは`stacks-1.txt`〜`stacks-3.txt`のそれぞれ（gdb起動の場合は`stacks-gdb.txt`）に`Thread 1 (`で始まる行がある（gdb起動では3回分）。3bでは`samples-eu.txt`か`samples-gdb.txt`のfreeze区間に3件以上のsampleがある。fileが保存されていることだけではpassにしない。
  - deadlockか遅延かの分類と、GUI threadを止めている呼び出しのsource位置（file:line）が記録され、原因をCOMMON.mdの5分類で記録している。
  - 遅延の場合は`measurements.csv`にheartbeatで測った`freeze_duration`（最低10 run）と、そのp50/p95がある。
  - 修正を行った場合、deadlockでは修正前と同じ条件・同じrun数でdeadlockが0回である。遅延では、差が大きい場合は各5〜10 runの範囲が重ならず中央値の差が10倍以上であること、差が小さい場合は`compare.txt`に`採用可`の行があることを満たし、修正後のp95（5〜10 runではmax）が目標値（入力の「修正のpassの目標」。顧客の要求か仕様書に無ければPMが顧客と合意する。合意までは100 msを経験則による仮置きとし、仮置きの値を顧客へ出す前にPMの確認を取る。出典を`decision-log.md`に書く）以下である。
- fail: 修正後もdeadlockが1回以上再現する。または、遅延の修正前後とも30 run以上あり（差が小さい場合）、`compare.txt`が`採用不可`か`悪化`であるか、`採用可`でも修正後のp95が目標値を超える。
- 未判定: stackを一度も取れない。`stacks-<n>.txt`に`ptrace: `の行があり`Thread 1 (`の行が無い場合は、attach失敗として未判定にし、gdb起動の手順に切り替える。それもできない、または再現しない場合はroot cause「なし」とし、attachに必要な権限または再現手順をuserへ求めて停止する。差が小さい場合に`compare_runs.py`が`未判定`を出した（run数がどちらか30未満）場合も未判定である。
- 顧客から指摘された画面停止は出荷判断に関わるので、`COMMON.md`の「severityの尺度」に従い、既定のmediumからの引き上げを検討し、判断と理由を`decision-log.md`に書く。
- 人が確認する3点:
  - `stacks-*.txt`か`samples-*.txt`を開き、`Thread 1 (`の行と、その下にapplicationのfile:lineがあることを見る。`ptrace: `の行だけなら、agentの分類は根拠が無い。
  - （PMが確認できる点）要約に書かれた修正前後の止まる時間と再現の回数が、`measurements.csv`の`freeze_duration`の値と行数（run数）に一致し、人の体感と桁が合うこと。目標値の出典（顧客の要求、仕様書、PMと顧客の合意、仮置き）が`decision-log.md`にあること。
  - `decision-log.md`の採否の記録を見る。5〜10 runで採用した場合は修正前後の値の範囲が重なっていないこと、30 runの場合は貼られた`compare_runs.py`の出力2行が`採用可`であることを確かめる。

## 証拠
- `<evidence-root>/investigate-hang-or-ui-freeze/`に次を保存する。
  - `sg-info.log`、`run.log`、`run-<n>.log`（heartbeat）、`stacks-1.txt`〜`stacks-3.txt`または`stacks-gdb.txt`、`samples-eu.txt`または`samples-gdb.txt`、`stacks-eu.txt`、`thread-states.txt`。
  - `perf-report.txt`、`compare.txt`。`perf.data`とcore dumpはevidenceに置かず、`$DUMPS`のpathを`evidence.md`に書く。core dumpから取った`bt full`はmaskしたtextだけを`backtrace-full.txt`として置く。
  - `thread-map.md`: thread名、役割、freeze中の状態、待っている相手、freeze区間のsample件数。
- 必須の共通file: `environment.yaml`、`evidence.md`、`measurements.csv`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Qt 6.11.2、perf 7.2。Hotspotは2026-10-16）。
- render loopの文言: Qt 5.15 `threaded render loop` / `windows render loop` / `QSG: basic render loop`（5.15.19 qsgrenderloop.cpp:301,306,310）。Qt 6.10 `threaded render loop` / `basic render loop`（6.10.2 qsgrenderloop.cpp:239,244）。`Loading backend software`は6.10.2 qtdeclarative/src/quick/scenegraph/qsgcontextplugin.cpp:127、6.5.3 同:129。offscreen/vncの`RhiBasedRendering`は6.10.2 qtbase/src/plugins/platforms/offscreen/qoffscreenintegration.cpp:324、vnc/qvncintegration.cpp:73、software adaptationの選択は6.10.2 qsgcontextplugin.cpp:116-119。
- `QBasicMutex::lockInternal`: 5.15.19 qmutex_linux.cpp:156（Linux）、qmutex.cpp:559。6.5.3 qmutex.cpp:605。6.10.2 qmutex.cpp:630。Qt 6の`QMutex::lock`のinlineは6.10.2 qmutex.h:41-45。
- `QSGThreadedRenderLoop::polishAndSync`: 5.15.19 qsgthreadedrenderloop.cpp:1554、6.5.3 同:1486、6.10.2 同:1565。
- `Dead lock detected while activating a BlockingQueuedConnection`: 5.15.19 qobject.cpp:3893、6.10.2 qobject.cpp:4235。
- `QSG_RHI`（Qt 5.15）: 5.15.19 qsgrhisupport.cpp:147。`QThread::isMainThread()`の`\since 6.8`: 6.10.2 qthread.cpp:405。
- harness: `QTest::mouseClick(QWindow *, ...)`は6.10.2 qtbase/src/testlib/qtestmouse.h:139、`QTest::qWaitForWindowExposed(QWindow *)`は6.10.2 qtbase/src/gui/kernel/qtestsupport_gui.h:35。`Qt::PreciseTimer`は6.10.2 qtbase/src/corelib/global/qnamespace.h:1705。
- `QML_IMPORT_TRACE`: 5.15.19 qtdeclarative/src/qml/qml/qqmlimport.cpp:67、6.10.2 同:34（Qt 6.2以降は`qt.qml.import` categoryを有効にする。v6.2.0 同:77、6.10.2 同:41-46）。
- `qt.qml.gc.allocatorStats`: 5.15.19 qtdeclarative/src/qml/memory/qv4mm.cpp:99、6.10.2 同:61。`QV4::MemoryManager::runGC`: 5.15.19 同:1037、6.10.2 同:1317。
- `QQmlComponent::create`: 6.10.2 qtdeclarative/src/qml/qml/qqmlcomponent.cpp:935。`QQmlObjectCreator::create`: 6.10.2 qqmlobjectcreator.cpp:138。
- `QSG_RHI_PIPELINE_CACHE_SAVE`/`LOAD`と`setPipelineCacheSaveFile`: 6.10.2 qtdeclarative/src/quick/items/qquickgraphicsconfiguration.cpp:723、:775、:848。
- `QFontconfigDatabase::populateFontDatabase`（`FcFontList`）: 6.10.2 qtbase/src/gui/text/unix/qfontconfigdatabase.cpp:603、:635。
- `QSaveFile::commit`の`syncToDisk`: 6.10.2 qtbase/src/corelib/io/qsavefile.cpp:297。`fdatasync`/`fsync`: 6.10.2 qfsfileengine_unix.cpp:164、:166。`QHostInfo::fromName`: 6.10.2 qtbase/src/network/kernel/qhostinfo.cpp:336。
- Hotspotのoff-CPU用の`perf record` flagはhttps://github.com/KDAB/hotspot のREADME（2026-10-15参照）、`--sysroot`、`--kallsyms`は`hotspot --help`（1.6.0）。手元での起動と`perf.data`の解析の確認は`performance/performance-investigation.md`の「根拠」と同じ。
- `perf sched record`は`sched:sched_switch`のtrace eventを使い、tracefsの読み取り権限が無いと`No permissions to read /sys/kernel/tracing//events/sched/sched_switch`で失敗する（perf 7.2、一般user、2026-10-14）。
- attach失敗とgdb起動の手順、heartbeatによるfreeze時間（1.5秒のfreezeで最大間隔1500 ms、200 ms間隔のsampleで12件中7件がfreeze区間）は、Qt 6.11.2、`ptrace_scope=1`、日本語localeで確認した（2026-10-14）。

## 終了条件
- 完了: 判定基準のpassを満たす。root causeが未確定でも、3回分のstack（3bではfreeze区間のsample）とthread-mapがあり、Strong hypothesisと次の実験が書かれていれば報告してよい。
- 中断: attachに`sudo`やtarget機器への接続、`kill -ABRT`が必要で承認が無く、gdb起動もできない。instrumentation追加の許可が無く、stackだけでは位置を絞れない。step 2のN回で0回再現する。
- escalation: GUI threadとrender threadの両方がGPU driver内（`libGL`、`libEGL`、vendor driver）で止まり、driver側の待ちしか残らない。QtのBlockingQueuedConnectionがQt内部同士で成立している。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 3〜8時間、人の指示と確認 1〜3時間、承認待ちの暦日 0〜2日（実機操作とsudoの承認）。入力で決めた調査の時間上限を超える場合は上限の規則に従って止める。freezeの発生頻度が低いほど、再現と採否のrun数（各5〜10 run、差が小さければ30 run以上）に比例して延びる。

## 成果物
- `COMMON.md`の「顧客向け要約」8行。暫定策（workaround）の欄には、step 5の表の暫定策のうちreproducerかtargetで効果を確かめたものと、未検証のものを分けて書く。root causeの調査より先に、暫定策の候補を報告する。
  このPlaybookでの読み替え:
  1. 結論: 直ったか、直るか、暫定策で回避できるか。確度は顧客向けに「高（再現と修正で確認済み）」「中（再現済み、修正は未確認）」「低（推定）」と言い換える。
  2. 原因の側: 現時点の見立てとして確度付きで書く。社外へ出す前に帰属の書き方は組織の承認を取る（`COMMON.md`の「作業終了時の報告」）。
  3. 暫定策: 暫定策の候補を、検証済み（reproducerかtargetで効果を確認）と未検証に分けて書く。
  4. 影響範囲: 症状が出るversion、製品、条件と、修正をOTAで配れるか、image再buildが要るか。顧客から指摘された画面停止なら、severityの引き上げの判断も書く。
  5. いつといくら: 調査の時間上限と使った時間。「直る時期」が未確定なら「＿月＿日までに見通しを出す」と日付で書き、「未確定」だけにしない。
  6. risk上位3: 起きた場合に顧客に起きること（例: 画面が止まる、dataが消える）で書く。
  7. 決めてほしいこと: 暫定策で出荷するか恒久策を待つか、調査を延長するか、修正の目標値（仮置きの場合）。判断者の役割と期限。
  8. 体制と次の報告日: 担当、承認者、vendorや顧客への依頼と回答期限、次の報告日（日付）。
- 直さずに出荷する（known limitationにする）場合は、`deployment/release-readiness.md`の`known-defects.md`の形（症状、顧客向け説明文、回避策、修正予定）で引き継ぐ。再現条件、影響範囲、暫定策をまとめたものとして、顧客と契約担当へ渡す材料になる。
- `COMMON.md`の報告8項目。判定を決めた証拠の抜粋（GUI threadのstackの3行、修正前後の`freeze_duration`）は本文に直接載せる。
- 分類: deadlock（待ちの対とsource位置）か遅延（支配frameとp50/p95）か。
- GUI threadを止めた呼び出しのsource位置と、その呼び出しが置かれた理由（historyから分かる範囲）。
- 修正した場合はdiffの要約、修正前後の`measurements.csv`、`compare.txt`の出力。

## 次のPlaybook
- Qt内部同士のdeadlockで、`debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合 → `debugging/investigate-qt-framework-bug.md`。このPlaybookでの条件は次のとおり。application codeを除外したQt標準のclass/Itemだけの最小reproducerでも再現する。Qt本体もTSanで計装したQtでTSanがcleanか、TSanが示すraceがQt内部同士である。TSan付きQtが無ければ、Qt source上の非同期accessの特定とdocumentationのthread-safety記述の引用で代える（framework-bugの入口条件1）。documentedな制約（例: 同じthreadへの`BlockingQueuedConnection`、GUI objectの別threadからの操作）に該当しない。同じLTS系列の最新patch release（商用を含む）で再現する（未検証ならframework-bugのstep 6で確認する。公開trackerへ出すには最新releaseかdevでの再現も要る）。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。引き継ぐ証拠: `stacks-*.txt`、`thread-map.md`、reproducer。
- 遅延の支配要因がQML bindingやdelegate生成 → `performance/qml-performance.md`。連続animationのかくつきでなく、画面遷移時の一回のstallなら、qml-performanceのstep 3（QML Profiler）とstep 9（`loader_loaded_ms`）、または`performance/startup-performance.md`のstep 6（`startup_engine_to_loaded`）だけを使い、frame timeの指標と「200 ms以上ならhangへ」の戻りは使わない。引き継ぐ証拠: `perf-report.txt`、`samples-*.txt`、`measurements.csv`。
- 画面遷移時の一回のstallで、step 5の表のJavaScriptのGCが疑われる → `performance/memory-performance.md`の実行手順5（QML Profilerの「Memory Usage」と`qt.qml.gc.allocatorStats`）。GCの時刻とheartbeatの欠落を対応付けた`run-<n>.log`と`qml-gc.log`を渡す。
- 遅延の支配要因がrender threadやGPU wait → `performance/rendering-performance.md`。driverのframeが最上位なら`embedded/gpu-driver-investigation.md`。
- threading設計そのものの見直しが必要 → `architecture/review-threading.md`。引き継ぐ証拠: `thread-map.md`。
- 同じ構造が入力反応の遅さとして現れている → `performance/input-latency.md`。
- 修正した（再発防止） → `testing/ai-test-generation-from-bug-history.md`でfreeze条件のregression test（heartbeatの最大間隔を検査するtest）を足し、`quality/static-analysis.md`でGUI threadの同期待ち（`waitFor*`、`QEventLoop::exec`）を検出するcheckをCIに入れる。引き継ぐ証拠: 修正のdiff、`measurements.csv`、`thread-map.md`。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
