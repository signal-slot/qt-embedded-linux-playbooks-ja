# Qt applicationのcrashを調査する

## 目的
crashの発生位置と再現条件を証拠付きで確定し、root causeをConfirmed / Strong hypothesisのどちらかとして報告する。修正はuserの依頼範囲に限り、最小で可逆的に行う。

## 前提条件
- 対象applicationをlocalまたはtargetで実行でき、crash時のcore dumpかdebuggerを使える。
- gdbまたはlldbが使える。どちらも無い場合は、`dmesg`とapplication logだけで位置を絞り、debuggerが無いことを報告へ書く。
- debug symbol付きで再buildできる。できない場合は、release binaryと同じcommitのsourceを手元に置き、addressからの逆引きだけ行う。Yocto imageでgdbやdebug symbolが無い場合は`COMMON-QT.md`の「target上の道具」（`tools-debug`/`dbg-pkgs`）に従う。
- sanitizer buildは、compilerがclangまたはGCC 7以降であること。target boardで動かない場合はhost buildで代替し、未検証条件として記録する。
- core dumpはuser dataを含み、mask手段が無いため、evidence directoryには置かない。evidence外の`$SCRATCH`（`COMMON.md`の既定）配下を使う。
- `$APP`がtarget向けのbinaryなら、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従う。host向けbuildを作れない製品では、hardware非依存のlibraryとtestだけをhost buildの対象にし、残りはtargetで行う。
- 開発PCでの起動は`COMMON.md`の規則に従う。症状がxcb/wayland/GPU経路に依存する場合は、userの許可を得たhostの画面かtarget機器で再現する。
- 調査の時間上限（例: 2日。経験則による仮置き）を、作業開始前にuserと決めて`decision-log.md`に書く。上限の50%と100%で途中報告し（`COMMON.md`の「停止条件」）、上限に達したら、確定したこと、仮説、次に要る作業と時間を報告して止める。延長するかはuser（予算を持つPM）が決める。

## 入力
- crashの症状、発生頻度、直前の操作、発生環境（OS、Qt version、QPA、GPU）。
- 既存のcore dump、crash log、screenshot、CI artifact。
- `environment/reproduce-customer-environment.md`から引き継ぐ場合は、その`environment.yaml`、`environment-diff.md`、`run-scenario.sh`。
- userが許可した変更範囲（調査のみ、修正まで、regression testまで）。
- Qt prefix（`QT_PREFIX`）。
- 修正のpassの目標（顧客と合意する合格基準。例: 同じ条件でN回試して0回。Nは再現率から決める）。顧客の要求か仕様書から取り、無ければPMが顧客と合意する。合意まではPlaybookの値を仮置きとして使い、仮置きの値を顧客へ出す前にPMの確認を取る。出典を`decision-log.md`に書く。

## 実行手順
1. 変数を初期化し、Qt versionと環境を`environment.yaml`へ記録する。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/investigate-crash"; mkdir -p "$EV"
   DUMPS="${SCRATCH:?}/investigate-crash-dumps"; mkdir -p "$DUMPS"   # core等のlocal保管先。evidence外
   export PATH="${QT_PREFIX:?}/bin:$PATH"
   SRC=/abs/path/to/repo
   BUILD="$(dirname "$SRC")/build-investigate-crash"
   APP=/abs/path/to/app                     # crashを報告されたbinary
   export QT_QPA_PLATFORM=offscreen         # COMMON.mdの規則。描画を見るstepだけ vnc:port=5901
   QMAKE="$QT_PREFIX/bin/qmake"; test -x "$QMAKE" || QMAKE=qmake6   # distroのQt 6はqmake6
   "$QMAKE" -query QT_VERSION > "$EV/qt-version.txt" || echo "未判定: qmakeが無い" >> "$EV/qt-version.txt"
   ldd "$APP" | grep -i qt > "$EV/ldd.txt"   # targetにlddが無ければCOMMON.mdの代替
   echo "QPA=$QT_QPA_PLATFORM RENDER_LOOP=$QSG_RENDER_LOOP WAYLAND_DISPLAY=${WAYLAND_DISPLAY-unset} XDG_SESSION_TYPE=${XDG_SESSION_TYPE-unset} DISPLAY=${DISPLAY-unset} QT_QPA_EGLFS_INTEGRATION=${QT_QPA_EGLFS_INTEGRATION-unset}" >> "$EV/qt-version.txt"
   env | grep -E '^QT_FATAL_(WARNINGS|CRITICALS)=' >> "$EV/qt-version.txt" || echo "QT_FATAL_*: unset" >> "$EV/qt-version.txt"
   ```

   Qtのbuild stringも保存する: `strings -a "$("$QMAKE" -query QT_INSTALL_LIBS)/libQt6Core.so.6" | grep -m1 "build; by" >> "$EV/qt-version.txt"`（Qt 5は`libQt5Core.so.5`）。

   step 2へ進む前に、`START-HERE.md`の「症状別の初動（最初の5分）」のcrashの行の道具を試し、結果を`evidence.md`に書く。crashでの使いどころは次の2つである。
   - `QML_IMPORT_TRACE=1`（Qt 6.2以降は`QT_LOGGING_RULES=qt.qml.import=true`と同じcategoryを有効にする。6.10.2で確認）: 起動直後のcrashやnullのcontext objectが、QML moduleの読み込み失敗（別versionのpluginを読んだ）から来ていないかを見る。
   - `strace -f -e trace=openat <app>`: crashしたprocessが読んだQt library、plugin、`qt.conf`のpathを見て、想定と別のQtを混ぜていないかを確かめる。
2. core dumpを取得できる状態にする。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-crash"; DUMPS="${SCRATCH:?}/investigate-crash-dumps"; APP=/abs/path/to/app
   cat /proc/sys/kernel/core_pattern      # "|/usr/lib/systemd/systemd-coredump ..." ならcoredumpctlを使う
   ulimit -c unlimited                    # core_patternがfile名の場合。このshellだけに効く
   coredumpctl list "$APP"                # 既存のcoreを探す
   coredumpctl info <PID> > "$EV/coredumpctl-info.txt"   # "Signal: 11 (SEGV)" や "Stack trace of thread" を確認
   coredumpctl dump <PID> -o "$DUMPS/core.app"            # evidence外に保管
   ```

   `coredumpctl list`が0件なら「coreなし」と記録し、step 6の再現で取得する。`dmesg | grep -E "segfault|traps"`の`ip`と`in <library>`も`evidence.md`へ写す。macOSは`~/Library/Logs/DiagnosticReports/*.ips`をmaskしてから保存する。
3. debug symbolを確認し、無ければ付ける。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/investigate-crash"; SRC=/abs/path/to/repo; BUILD="$(dirname "$SRC")/build-investigate-crash"; APP=/abs/path/to/app
   file "$APP"                            # "with debug_info, not stripped" を確認
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCMAKE_EXPORT_COMPILE_COMMANDS=ON -DCMAKE_PREFIX_PATH="${QT_PREFIX:?}" 2>&1 | tee "$EV/configure.log"
   cmake --build "$BUILD" 2>&1 | tee "$EV/build.log"; echo "$?" > "$EV/build-exit-code.txt"
   ```

   `-DCMAKE_EXPORT_COMPILE_COMMANDS=ON`は、step 9の`clazy-standalone -p "$BUILD"`が読む`compile_commands.json`を作るために要る。無いとclazyは`'QGuiApplication' file not found`で失敗する。qmake projectでは`bear -- make`等で作るか、clazyを`QMAKE_CXX=clazy`でbuildに組み込む。

   stripした配布物は`objcopy --only-keep-debug app app.debug`と`objcopy --add-gnu-debuglink=app.debug app`で分離fileを作り、gdbの`info sharedlibrary`で`(*)`（symbol無し）が付くlibraryを列挙する。Qt側のsymbolは、Qt installerの「Qt Debug Information Files」、distroのdebuginfo package、または`DEBUGINFOD_URLS`のいずれかで用意する。debuginfo packageのinstallとdebuginfodからのdownloadは承認を得てから実行する（例: `dnf debuginfo-install qt6-qtbase`）。source buildのQtは`configure -force-debug-info`（Qt 5 / Qt 6共通）または`-separate-debug-info`で作る。Yoctoでは`COMMON-QT.md`の「target上の道具」に従い、`dbg-pkgs`を入れたimageを使う（image buildとflashは承認対象）。
4. 全threadのbacktraceを取り、`backtrace-full.txt`へ保存する。`bt full`はlocal変数の値を含むため、保存前にuser data、path中のuser名、hostnameをmaskする。gdbに渡すbinaryは、coreを作ったbinaryと同じものにする。既存のcore（step 2）には報告された`$APP`（stripされていればstep 3で分離したdebug file）を使い、step 3で再buildした`$BUILD/app`はstep 6で再現して得たcoreにだけ使う。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-crash"; DUMPS="${SCRATCH:?}/investigate-crash-dumps"; APP=/abs/path/to/app
   LC_ALL=C gdb -batch -ex "thread apply all bt full" "$APP" "$DUMPS/core.app" > "$EV/backtrace-full.txt" 2>&1
   grep -n 'core file may not match' "$EV/backtrace-full.txt" && echo "未判定: coreとbinaryが一致しない"
   coredumpctl gdb <PID>                                    # 対話的に見る場合
   lldb -c "$DUMPS/core.app" "$APP" -o "thread backtrace all" -o quit > "$EV/backtrace-full.txt" 2>&1   # lldb / macOS
   ```

   `backtrace-full.txt`に`core file may not match specified executable file`が出たら、binaryの取り違えなので、そのstackを使わず未判定とする。

   backtraceに`Backtrace stopped: previous frame inner to this frame (corrupt stack?)`、`?? ()`が連続する、`#0`のaddressがどのlibraryにも属さない、のいずれかがあればstackが不自然と判定し、step 7へ進む。

   「application frameが無い」と判定する前に、次の2つを済ませる。最適化buildでは、lambdaやslotの最後の呼び出しがtail callになり、`QCallableObject::impl`とapplicationのframeがstackから消える。distroのQtにsymbolが無いと`doActivate`も`???`になり、stackは`QTimer::start`→`???`→`QTimer::timerEvent`→…→`main`のように、application frameが`main`だけに見える。
   - Qt frameが`???`なら、step 3のQt側debug symbol（debuginfo package、debuginfod）を先に揃えて取り直す。
   - applicationを`-O0 -g`（`-DCMAKE_BUILD_TYPE=Debug`）か、`-DCMAKE_CXX_FLAGS=-fno-optimize-sibling-calls`を足したRelWithDebInfoでbuildし直し、step 6で再現してstackを取り直す。両方のstackを`backtrace-full.txt`に残し、どちらで判定したかを`decision-log.md`に書く。
5. Qtのwarningの発生位置とlogを集める。GUI applicationは`timeout`を付けて起動する。起動完了をplatform pluginの生成成功で確認するのは、crashが起動の前後（最初のwindowが出る前）で起きる場合に限る。それ以外は、exit codeとstep 4のbacktraceで足りる。warningの位置は`QT_MESSAGE_PATTERN`の`%{backtrace}`で取る。
   `QT_FATAL_WARNINGS`の使い分けは`COMMON.md`の規則に従う。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-crash"; SRC=/abs/path/to/repo; BUILD="$(dirname "$SRC")/build-investigate-crash"
   timeout 30s env QT_LOGGING_RULES="qt.qpa.plugin.debug=true" \
     QT_MESSAGE_PATTERN="[%{time process}] %{category} %{type} %{threadid} %{function}: %{message}%{if-warning} %{backtrace depth=20}%{endif}" \
     "$BUILD/app" > "$EV/run.log" 2>&1
   echo "$?" > "$EV/run-exit-code.txt"     # 124はtimeout、134はabort、139はSIGSEGV。134の扱いはstep 6
   # 起動確認。Qt 6.4以降: qt.qpa.plugin の 'Successfully loaded Qt platform plugin "<name>"'
   grep -E 'Successfully loaded Qt platform plugin' "$EV/run.log" || echo "未判定: platform integrationの生成を確認できない"
   # 失敗の文言。'even though it was found' はpluginのdlopenには成功したがintegrationの生成に失敗したときのqCInfo
   grep -E 'Could not find the Qt platform plugin|even though it was found|This application failed to start' "$EV/run.log"
   ```

   - 以下の起動確認は、crashが起動の前後で起きる場合に行う。platform pluginのloadは`scripts/check_plugin_load.sh`の`result=pass`で判定する。logはscriptの冒頭commentにある環境変数（`QT_DEBUG_PLUGINS=1`、`QT_LOGGING_DEBUG=1`、`QT_LOGGING_RULES`）で取り直す。scriptは、Qt 6.4以降は`Successfully loaded Qt platform plugin`で、Qt 5.15〜6.3は`loaded library`の行があり失敗の文言が無いことでpassにする。`loaded library`の行はdlopenの成功を示すだけで、platform integrationの生成成功は示さない。
   - logに出たplatform plugin名は補助の証拠にとどめる。可能なら、applicationかreproducerに`QGuiApplication::platformName()`を1回出力させ、実際に使われたQPAをpublic APIで記録する。
   - step 1で`QT_QPA_PLATFORM=offscreen`をexportしているため、選ばれるpluginは`offscreen`になる。crashがxcb、wayland、GPU経路でだけ起きる場合は、offscreenで再現しないことを記録し、hostの画面を使う許可をuserに求めるかtarget機器で再現する。起動確認が0件の場合はcrashの再現結果として扱わず、起動前の失敗として記録する。

   次のwarningが出たら、`run.log`の`%{backtrace}`部分を保存する。`%{function}`が`unknown`になる、symbolが`?app?`や`???`になる、またはより深いstackが要る場合は、gdbで`QMessageLogger::warning`（criticalも見るなら`QMessageLogger::critical`）にbreakpointを置き、止まったときのstackを取る。`qt_message_output`には置かない。`qWarning("...")`の形は`QMessageLogger::warning`から`qt_message_print`へ直接進み、`qt_message_output`を通らないので、breakpointに1回も止まらず「warning無し」と誤って報告することになる。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-crash"; SRC=/abs/path/to/repo; BUILD="$(dirname "$SRC")/build-investigate-crash"
   cat > "${SCRATCH:?}/warn-bt.gdb" <<'GDB'
   set pagination off
   set breakpoint pending on
   break QMessageLogger::warning
   break QMessageLogger::critical
   commands 1-2
     silent
     bt 30
     continue
   end
   run
   GDB
   timeout 300s env LC_ALL=C gdb -batch -x "$SCRATCH/warn-bt.gdb" --args "$BUILD/app" > "$EV/warning-backtrace.txt" 2>&1
   grep -c '^#0 .*QMessageLogger::' "$EV/warning-backtrace.txt" || echo "0件: run.logにwarning行が有るのに0件なら、breakpointの設定失敗として未判定"
   ```

   `set breakpoint pending on`は、libQt6Coreがまだloadされていない時点のbreakpointを保留にするために要る。無いとbatch modeでは`break`の行で失敗する。1つのwarningで、application binaryのPLT stubとlibQt6Core内の2回止まることがある。各stopの`#1`以下が`qWarning`を呼んだ関数であり、`run.log`のwarning行と出現順で対応付けて、次の文言に一致するものだけを採用する。

   ```text
   # 5.15.19 / 6.10.2 で確認済み（位置は「証拠」の「根拠（source位置）」）
   # "QObject: Cannot create children for a parent that is in a different thread"
   # "QObject::killTimer: Timers cannot be stopped from another thread"
   # "QSocketNotifier: Socket notifiers cannot be enabled or disabled from another thread"
   # "QObject::connect: Cannot queue arguments of type"
   # "QObject::moveToThread: Current thread (%p) is not the object's thread (%p)."
   # model系（applicationのmodelの通知の誤り。step 9の「model/view」の行）
   # "QSortFilterProxyModel: invalid inserted rows reported by source model"
   ```

   warningでabortさせて位置を取りたい場合は、target QPAか、propagateSizeHintsのwarningが出ない構成で`QT_FATAL_WARNINGS=1`、出る構成では`QT_FATAL_WARNINGS=<N>`を使う。`<N>`は、先に`QT_FATAL_WARNINGS`なしで取った`run.log`で、対象warningが何番目のwarningかを数えて決める（N番目のwarningで終了する）。abortした場合は、abort直前のwarningの文言を`evidence.md`に必ず記録し、それが対象warningであることを確認してから使う。この方法で得たexit 134はcrashの再現率に数えない。

   QML applicationで、stackの`#0`付近がどのlibraryにも属さない無名のmmap領域（JITが生成したcode）で止まる場合に限り、`QV4_FORCE_INTERPRETER=1`でも実行し、QMLのJavaScript engine（`GLOSSARY.md`のV4）のJITの有無で挙動が変わるか記録する。
6. 再現率を計測する。同じ入力でN回（最低10回、間欠なら30回。経験則による仮置きで、userと合意して`decision-log.md`に書く）実行し、終了codeを`measurements.csv`へ書く。timeoutは再現操作の所要時間に合わせて決め、値を`decision-log.md`へ書く。
   GUI操作で起きるcrashは、`COMMON-QT.md`の「製品binaryがtarget向けのとき」（GUI操作で起きる症状をoffscreenで再現する項）に従い、操作をcodeから駆動する。例: 製品のQMLを`QQuickView`で読み、`QTest::qWaitForWindowExposed(&view)`の後に`QTest::mouseClick(&view, Qt::LeftButton, {}, QPoint(100, 200))`と`QTest::qWait(500)`で操作列を再生する小さなharness（`Qt::Test`をlinkする）をscratchのworktreeに置く。下の`"$BUILD/app" --your-repro-args`は、このharnessの起動command（例: `"$BUILD-driver/repro_driver" /abs/path/Main.qml`）か、applicationが持つ再現用のcommand line optionに置き換える。駆動できない場合は`vnc`で人が操作してNを10に下げ、それもできなければtarget機器での手動再現を未判定の条件として記録する。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-crash"; SRC=/abs/path/to/repo; BUILD="$(dirname "$SRC")/build-investigate-crash"
   N=30
   for i in $(seq 1 "$N"); do
     timeout 120s "$BUILD/app" --your-repro-args >/dev/null 2>"$EV/run-$i.err"; rc=$?
     echo "crash_exit_code,code,$i,$rc,repro-v1,raw,$(date -Is)" >> "$EV/measurements.csv"
   done
   ```

   終了code 139はSIGSEGV、134はSIGABRT、124はtimeout（crashせず、再現なし）である。134は無条件にcrashとして数えない。abortの直前に出た文言を`2>`で取ったlogから確認し、次のように分類して`measurements.csv`の`condition`に書く。
   - `QT_FATAL_WARNINGS`や`QT_FATAL_CRITICALS`による終了: crashではない。このloopではこれらの変数を設定しない（`env | grep QT_FATAL`で確認して記録する）。
   - `ASSERT: `または`ASSERT failure in `: assertion。fileがQtのpublic headerならapplication側の前提条件違反として扱う。
   - eglfsの初期化の`qFatal`（`Could not open egl display`、`Could not initialize egl display`）や`EGLFS: OpenGL windows cannot be mixed with others.`: 初期化失敗またはdocumentedな制約であり、crashの再現率に数えない。`embedded/eglfs-debugging.md`へ回す。
   - 上記以外の`qFatal`、`std::terminate`、application自身の`abort()`: crashとして数え、文言を記録する。

   各runの標準errorは`$EV/run-$i.err`へ保存して分類に使う。再現率は`crash_rate,percent,all,<値>,repro-v1,ratio,<timestamp>`として1行追加する。N回で0回の場合は終了条件の中断に該当する。
7. sanitizerで一段前の破壊を探す。次のいずれかに該当する場合は必須である。stackが不自然な場合、step 4の位置が壊れたdataへのaccessに見える場合、application frameを含まずQt内部で止まるstackの場合。最後の場合、queued call、deferred delete、timer、paint eventを経由したapplication objectのuse-after-freeでも構造上同じstackになるため、sanitizerなしでQt側と判断しない。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/investigate-crash"; SRC=/abs/path/to/repo; BUILD="$(dirname "$SRC")/build-investigate-crash"
   cmake -S "$SRC" -B "$BUILD-asan" -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCMAKE_PREFIX_PATH="${QT_PREFIX:?}" \
     -DCMAKE_CXX_FLAGS="-fsanitize=address,undefined -fno-omit-frame-pointer" \
     -DCMAKE_EXE_LINKER_FLAGS="-fsanitize=address,undefined" -DCMAKE_SHARED_LINKER_FLAGS="-fsanitize=address,undefined"
   cmake --build "$BUILD-asan" 2>&1 | tee "$EV/build-asan.log"
   timeout 120s env ASAN_OPTIONS=abort_on_error=1:halt_on_error=1:detect_leaks=0:fast_unwind_on_malloc=0 UBSAN_OPTIONS=print_stacktrace=1 \
     "$BUILD-asan/app" > "$EV/asan.log" 2>&1; echo "$?" > "$EV/asan-exit-code.txt"
   ```

   `ERROR: AddressSanitizer: heap-use-after-free`等の最初の報告と、access（報告の先頭のstack）、`freed by thread`、`previously allocated by thread`の3つのstackを保存する。`fast_unwind_on_malloc=0`は省かない。既定の高速unwinderはframe pointer無しでbuildされたdistroのQtを越えられず、`freed by thread`が`operator delete`→`QObjectPrivate::deleteChildren`の2段で切れて、application側の`~<Class>()`が出ない（手元で確認。「根拠」）。報告が0件で終了codeが124なら「再現せず」であり、「sanitizerで問題なし」とは書かない。

   帰属は、次の2つの組で決める。`freed by thread`のstackは、どのobjectを誰が消したか（所有者）を特定する材料にとどめ、application frameの有無だけで帰属を決めない。
   - accessしたstack: 破棄済みのobjectに触ったのは誰か。application frame（lambda、slot、application classのmethod）から触っていれば、application側のlifetime bugとして扱う。
   - その削除がQtのdocumentation上許されているか: accessがQtの中で起きている場合、削除したobject（所有者）と削除の方法・時点が、対象classのdocumentationの規則（parentによる子の破棄、`deleteLater`、「signalの発行中に削除しない」等の`\warning`）の範囲内かを読む。範囲内で、Qtが古いpointerを持ち続けてaccessしたのであれば、`freed by thread`にapplication frameがあってもQt本体の候補として`debugging/investigate-qt-framework-bug.md`へ進む。範囲外（documentationが禁じる削除）ならapplication側とする。どちらも、documentationのURLと該当文を`decision-log.md`に書く。

   ASanは計装していないcodeの中のload/storeを検査しない。applicationだけをASanでbuildした場合、accessがQtの中で起きるuse-after-freeは報告されず「clean」に見えうる。step 4のstackやvalgrindでaccessがQtの中と分かっている場合は、`valgrind --tool=memcheck`（下記。Qtの中も検査される）か、`configure -sanitize address`でbuildしたQtで確かめてから「clean」と書く。
   - TSanを判定根拠に使えるのは、Qt本体も`-fsanitize=thread`でbuildした場合だけである。計装していないQtと組み合わせたTSan報告は、Qt内部のatomicによる同期が見えないため、application frame同士の報告であっても偽陽性を含む。この場合の報告は参考扱いにし、Strong hypothesis（確度: 低）にだけ使う。TSan付きQtが無い職場では、Qt標準classだけのreproducerでの再現、Qt source上の同期されていない共有状態の特定、そのAPIをthread-safeまたはreentrantとするdocumentationの引用の3つが揃えば、Qt本体の候補として扱える（`debugging/investigate-qt-framework-bug.md`の入口条件1）。TSan付きQtは確度を上げる手段である。作る場合は対象versionのQt sourceを`configure -sanitize thread -developer-build`でbuildする（qtbaseとqtdeclarativeで数時間、disk 50 GB以上（`debugging/investigate-qt-framework-bug.md`と同じ目安）。`COMMON.md`の停止条件により開始前に見積もりと承認が要る）。
   - sanitizerが使えない環境、またはaccessがQtの中で起きる場合は`EV="${EVIDENCE_ROOT:?}/investigate-crash"; timeout 600s valgrind --tool=memcheck --track-origins=yes --num-callers=50 "$BUILD/app" > "$EV/valgrind.log" 2>&1`を使う。`Invalid read`/`Invalid write`のうち、step 4のcrashの`#0`と同じ関数を含む報告を採用し、その`Address ... free'd`のstackを`freed by thread`と同じ扱いにする。最初の報告がcrashと別の経路（例: D-Busのplugin初期化）なら別件として記録する。valgrind下ではfreeした領域が再利用されないため、crashせずexit 0で終わることがある。exit codeでなく報告の有無で判定する。
   - memory corruptionがuntrusted入力（file、network、IPC）から起きる場合は、`COMMON-QT.md`の「security案件の扱い」に従い、公開の場へ書かない。
8. `rr`が使える場合（Linux x86_64、`rr record`がperf counterの不足で失敗しない場合）、crash直前へ逆行する。flagは対象環境で`rr --help`で確認する。trace directoryはcoreと同じくuser dataを含むため、`$DUMPS`配下に置く。

   ```bash
   DUMPS="${SCRATCH:?}/investigate-crash-dumps"; SRC=/abs/path/to/repo; BUILD="$(dirname "$SRC")/build-investigate-crash"
   _RR_TRACE_DIR="$DUMPS/rr" rr record "$BUILD/app"
   _RR_TRACE_DIR="$DUMPS/rr" rr replay       # (rr) continue → crash後に watch -l <壊れた変数> → reverse-continue
   ```

   破壊した書き込み元のframeを`evidence.md`へ書く。
9. stackの最上位application frameを特定し、Qt内部で止まるstackを分類する。step 4の取り直し（Qtのsymbol、`-O0 -g`か`-fno-optimize-sibling-calls`）の後でもapplication frameが1つも無い場合は、`QMetaObject::activate`、`QCoreApplication::notifyInternal2`、`QObjectPrivate::deleteChildren`、`QQmlEngine`系のいずれで止まるかで次の仮説を立てる。これらは非公開の実装関数で、名前と分割はversionで予告なく変わる。使う前に対象versionのsourceで定義を確認し、「根拠（source位置）」に無いversionは`grep -n`で確かめてから使う。

   | symbol | 意味 |
   |---|---|
   | `QCoreApplication::notifyInternal2` | event配送中 |
   | `QObjectPrivate::deleteChildren` | parentの破棄で子を消している最中 |
   | `QMetaObject::activate`（実体は`doActivate`） | signal発行中 |
   | `exit`、`__run_exit_handlers`、`__cxa_finalize` | process終了時。`main()`から戻った後のstatic/global objectの破棄中 |
   | `QSortFilterProxyModel`、`QQmlDelegateModel`、`QAbstractItemView`のmethod | model/viewの更新中 |

   - `QMetaObject::activate`経由でreceiverの`this`が壊れている: receiverが同じthreadで正しく破棄されていれば、そのobject宛てのposted eventは削除され（`~QObject`の`removePostedEvents`）、connectionもdestructorで切られるので、queued/direct callは届かない。crashするのは次の3つの場合である。
     - context object無しのfunctor（lambda）がraw pointerをcaptureしている（`connect(sender, &S::sig, [this]{...})`、`connect(sender, &S::sig, [p]{ p->f(); })`）。
     - receiverを、receiverが住むthreadとは別のthreadから`delete`している（破棄とsignalの配送のrace）。
     - `connect`の第3引数のcontext objectと、lambdaがcaptureしたobjectが別である（contextは生きているがcaptureしたobjectは破棄済み）。
     clazyがあれば`connect-3arg-lambda` checkを使う（例: `clazy-standalone -checks=connect-3arg-lambda -p "$BUILD" <file>`。flagは`clazy-standalone --help`で確認する）。clazyが無い場合は`grep -rn -A3 "connect(" "$SRC/src"`の候補をfileごとに目視で確認し、「file:line、第3引数がcontext objectか、captureしたobjectと同じか、判定」の表を`decision-log.md`に残す。grepの結果だけで「該当なし」としない。
   - `deleteLater`後のaccess: deferred deleteは、`deleteLater`を呼んだときのevent loopのlevelより内側のloopでは処理されない（`QObject::deleteLater`のdocumentation「entering and leaving a new event loop ... will not perform the deferred deletion」、https://doc.qt.io/qt-6/qobject.html#deleteLater ）。そのため、外側のloopで`deleteLater`したobjectが`QDialog::exec()`等のnested loopの中で消えることはない。危険なのは逆の場合である。nested loopの中で`deleteLater`されたobjectは、そのnested loopが終了した時点で削除される。`dialog->exec()`が戻った後に`dialog`や、exec中に`deleteLater`されたobjectへaccessするcodeがcrashする。gdbで`break QObject::deleteLater`と対象classのdestructor（`~QObject`ではなく対象classの`~<Class>`、無ければ`QObject::~QObject`に`if this == <address>`の条件）の2点にbreakpointを置き、`deleteLater`の呼び出し元のloop、削除された時点のstack、crash時のaddressを突き合わせる。
   - process終了時: stackに`exit`/`__run_exit_handlers`があれば、`main()`の中の宣言順と、global/static領域のQObject、`Q_GLOBAL_STATIC`、function-local staticを読む。これらは`QCoreApplication`（`QGuiApplication`、`QApplication`）の破棄後に、逆順で破棄される。`QCoreApplication`より後まで生きるQObject、`QQmlEngine`、QObjectを持つ`Q_GLOBAL_STATIC`が、破棄済みのapplication objectやQtの内部状態に触っていないかを見る。`QCoreApplication::aboutToQuit`で先に破棄するか、`main()`の中のlocal変数にして`QCoreApplication`より後に宣言する（先に破棄される）のが最小修正である。
   - model/view: applicationのmodelが`beginInsertRows`/`endInsertRows`等の通知と実際の行数を食い違わせると、proxyやdelegate modelが範囲外を参照して止まる。Qtの版によってはcrashせず、step 5の`QSortFilterProxyModel: invalid inserted rows reported by source model`のwarningだけになる。applicationのmodelに`QAbstractItemModelTester`（`Qt::Test`をlinkする。5.11以降）を付けて再現させ、testerが`qFatal`/`QFAIL`で止めた位置を通知の誤りの位置として記録する。例: `new QAbstractItemModelTester(model, QAbstractItemModelTester::FailureReportingMode::Fatal, model);`。
   - cross-thread access: step 5のwarning、または`thread apply all bt`で同じQObject addressが2つのthreadに現れる。`QObject::thread()`と呼び出しthreadを`gdb`の`info threads`で確認する。
   - Qt内部で止まり、上記に当てはまらず、step 7のsanitizerでclean（accessがQtの中ならvalgrindかASan付きQtでも確認済み）の場合に限り、`debugging/investigate-qt-framework-bug.md`の入口条件を確認する（次のPlaybookを参照）。sanitizerが報告した場合は、step 7の「accessしたstack」と「削除がdocumentation上許されているか」の組で帰属を決める。
10. 修正がuserの依頼範囲にある場合のみ、最小の変更を加えて再buildし、step 6と同じ条件・同じNで再現率を再測定する。regression testの追加は、既存のtest frameworkに合わせ、crash条件を再現するtestが修正前にfailし修正後にpassすることを示す。
11. 原因をCOMMON.mdの5分類（Confirmed root cause / Strong hypothesis / Ruled-out causes / Unknowns / Confidence）で`decision-log.md`へ書く。

## 判定基準
- pass: `backtrace-full.txt`に全threadのstackがmask後に保存され、crash位置（file:line）と再現率（N回中の回数）が記録され、原因をCOMMON.mdの5分類で記録している。修正を行った場合は、同条件・同じNで0回であること。
- fail: 修正後も同条件でcrashが1回以上残る。または修正により別のcrashや新しいwarningが出る。新しいwarningの判定は、修正前後の`run.log`のwarning行（`%{type}`がwarning）の差分で行い、`QT_FATAL_WARNINGS`のabortでは判定しない。
- 未判定: 再現率が0/Nで、core dumpも無い。この場合はroot cause欄を「なし」、Unknownsに「再現せず」と書き、userから追加のcore dumpまたは再現手順を求めて停止する。`backtrace-full.txt`に`core file may not match`がある場合も未判定とする。
- 人が確認する3点:
  - `backtrace-full.txt`の先頭で、gdbに渡したbinaryのpathと`core file may not match`が無いことを見て、crash位置のframe（`#0`〜最上位application frame）のfile:lineを読む。
  - （PMが確認できる点）要約に書かれた修正前後の再現回数（N回中の回数）が、`measurements.csv`の`crash_exit_code`の行数（N）と一致し、修正後が0回であること。未検証の条件（target機器、他のQt version）の件数と担当が報告に書かれていること。
  - `decision-log.md`の5分類で、Confirmedに書かれたものに`asan.log`（または`valgrind.log`）のaccessのstackと`freed by thread`のstack、削除が許されるかのdocumentationの該当文、修正前後の再現率が添えられているかを見る。

## 証拠
- `<evidence-root>/investigate-crash/`に次を保存する。
  - `backtrace-full.txt`: `thread apply all bt full`の全出力（mask後）。
  - `coredumpctl-info.txt`。core dump本体とrr traceはevidenceに置かず、`$DUMPS`のpathだけを`evidence.md`に書く。
  - `run.log`、`run-exit-code.txt`、`asan.log`、`valgrind.log`、rrの逆行結果のtext。
  - `repro-steps.md`: 再現操作、入力data、環境変数、操作を駆動したharnessのsource。
- 必須の共通file: `environment.yaml`、`evidence.md`、`measurements.csv`（再現率）、`decision-log.md`（却下した仮説と根拠）。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Qt 6.11.2、GCC 16.2のASan、valgrind、offscreen）。
- URLの参照日は2026-10-14。
- build string: 5.15.19 qlibraryinfo.cpp:356、6.10.2 qlibraryinfo.cpp:220。
- vnc portの指定: 5.15.19 qvncintegration.cpp:65、6.10.2 qvncintegration.cpp:30。offscreenの`propagateSizeHints()`のwarning: 6.10.2 qtbase/src/gui/kernel/qplatformwindow.cpp:367。Qt 6.11.2のoffscreenで`QT_FATAL_WARNINGS=1`を付けると、`QQuickView`だけのapplicationと、size hintを設定しないlayout無しの`QWidget`はexit 0、layoutを持つ`QWidget`、`QMainWindow`、表示後に`setMinimumSize`した`QWidget`と`QQuickView`は`This plugin does not support propagateSizeHints()`でexit 134だった（2026-10-14）。platform windowの作成後にsize hintが変わると出る。
- `%{backtrace}`: 6.10.2 qtbase/src/corelib/global/qlogging.cpp:1140、:1308-1319。`QT_FATAL_WARNINGS=<N>`: 6.10.2 同:152-181、:2579-2583。
- warningの経路: printf形式の`QMessageLogger::warning`は`qt_message`から`qt_message_print`を直接呼ぶ（6.10.2 qlogging.cpp:408-412、5.15.19 同:382-386）。`qt_message_output`（6.10.2 同:2172、5.15.19 同:1935）を呼ぶのは`qErrnoWarning`（6.10.2 同:2192、:2206、5.15.19 同:1955、:1969）と、stream形式（`qWarning() << ...`）の`~QDebug`（6.10.2 qdebug.cpp:179、5.15.19 同:154）である。`QMessageLogger::warning`の定義は6.10.2 qlogging.cpp:646-735、`critical`は:748以降。`break QMessageLogger::warning`でapplication側のframe（`main.cpp`の呼び出し行）まで取れることを、Qt 6.11.2で確認した（2026-10-14）。
- platform pluginの起動確認: `Successfully loaded Qt platform plugin`は6.10.2 qtbase/src/gui/kernel/qguiapplication.cpp:1326、6.5.3 同:1264。`even though it was found`は6.10.2 同:1317-1319、5.15.19 同:1226-1228。Qt 5.15の`loaded library`は5.15.19 qtbase/src/corelib/plugin/qlibrary.cpp:587。
- warning文言（5.15.19 / 6.10.2）: `Cannot create children for a parent that is in a different thread` qobject.cpp:894 / :892。`killTimer: Timers cannot be stopped from another thread` qobject.cpp:1829 / :1925。`Socket notifiers cannot be enabled or disabled from another thread` qsocketnotifier.cpp:275 / :295。`Cannot queue arguments of type` qobject.cpp:112 / :94。`moveToThread: Current thread (%p) is not the object's thread` qobject.cpp:1588 / :1668。
- `QV4_FORCE_INTERPRETER`: 5.15.19 qv4engine.cpp:352、6.10.2 qv4engine.cpp:342。
- abortの文言: `ASSERT: `/`ASSERT failure in `は6.10.2 qtbase/src/corelib/global/qassert.cpp:113、:122。eglfsの`Could not open egl display`/`Could not initialize egl display`は6.10.2 qtbase/src/plugins/platforms/eglfs/api/qeglfsintegration.cpp:93、:97、`EGLFS: OpenGL windows cannot be mixed with others.`は6.10.2 qeglfswindow.cpp:78。
- 内部symbol（5.15.19 / 6.5.3 / 6.10.2）: `QCoreApplication::notifyInternal2` qcoreapplication.cpp:1041 / :1095 / :1081。`QObjectPrivate::deleteChildren` qobject.cpp:2127 / :2211 / :2202。`QMetaObject::activate` qobject.cpp:4008 / :4116 / :4352（`doActivate` :3808 / :3916 / :4150）。
- `~QObject`の`removePostedEvents`: 6.10.2 qtbase/src/corelib/kernel/qobject.cpp:205。deferred deleteのlevel比較: 6.10.2 qcoreapplication.cpp:1848-1863、documentationはqobject.cpp:2419-2424。
- `-sanitize thread`: 6.10.2 qtbase/config_help.txt:134。`-sanitize address`も同じ`-sanitize <type>`の値。
- `fast_unwind_on_malloc`: ASanの共通flag（https://github.com/google/sanitizers/wiki/AddressSanitizerFlags ）。Qt 6.11.2（distro package、frame pointer無し）とGCC 16.2のASanで、context object無しのlambdaが子の`QTimer`のraw pointerを使うsampleを動かし、既定では`freed by thread`が`operator delete`→`QObjectPrivate::deleteChildren`で切れ、`fast_unwind_on_malloc=0`で`QObject::~QObject`→`Popup::~Popup()`まで出ることを確認した。同じsampleをASan無しでvalgrind 3.x memcheckにかけ、`QTimer::start`の中の`Invalid read`と、free側の`~Popup (popup.h:15)`を取れた（exit 0。最初の`Invalid read`はD-Bus plugin初期化の別経路だった）。2026-10-14。
- 最適化buildでのframe消失: 同じsampleを`RelWithDebInfo`でbuildすると`#0 QTimer::start`、`#1`/`#2`が`???`で、application frameは`main`だけだった。`-DCMAKE_BUILD_TYPE=Debug`と`-fno-optimize-sibling-calls`のどちらでも`#1 Popup::Popup(...)::{lambda()#1}::operator()`が出た。`-DCMAKE_EXPORT_COMPILE_COMMANDS=ON`を足すと`clazy-standalone -checks=connect-3arg-lambda -p <build>`が`Pass a context object as 3rd connect parameter`を出した。Qt 6.11.2、2026-10-14。
- `QSortFilterProxyModel: invalid inserted rows reported by source model`: `QSortFilterProxyModelPrivate::source_items_inserted`、5.15.19 qtbase/src/corelib/itemmodels/qsortfilterproxymodel.cpp:1003、6.10.2 同:984。`QAbstractItemModelTester`: 6.10.2 qtbase/src/testlib/qabstractitemmodeltester.cpp（`\since 5.11`）。
- `QML_IMPORT_TRACE`: 5.15.19 qtdeclarative/src/qml/qml/qqmlimport.cpp:67、6.10.2 同:34（Qt 6.2以降は`qt.qml.import` categoryを有効にする。v6.2.0 同:77、6.10.2 同:41-46）。

## 終了条件
- 完了: 判定基準のpassを満たす。root causeが未確定でも、再現率が計測され、最小reproducerが作れたか作れない理由が記録されていれば、Strong hypothesisとして報告してよい。
- 中断: core dumpの取得や再buildに承認が必要な操作（package install、target機器への接続）が含まれる。step 6のN回で0回再現し、core dumpも無い。
- escalation: ASan/valgrindの報告がQt内部とGPU driverだけで構成され、application frameを含まない。vendor patch付きQtで、vendor sourceを入手できない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜8時間（ASan/TSan付きQt本体のbuildを含む場合は+1〜4時間）、人の指示と確認 1〜3時間、承認待ちの暦日 0〜2日。入力で決めた調査の時間上限を超える場合は上限の規則に従って止める。再現率が低い症状では再現回数（最低10回、間欠なら30回）に比例して延びる。

## 成果物
- `COMMON.md`の「顧客向け要約」8行。例: 「application側の不具合です。popup.h:21のconnectに第3引数を足す1行で直り、30回の再現試験で0回になりました。同じ型をCIのclazy（connect-3arg-lambda）で検出するようにします。」の形で、結論、原因の側、暫定策、影響範囲、工数と時期を書く。
  このPlaybookでの読み替え:
  1. 結論: 直ったか、直るか、暫定策で回避できるか。確度は顧客向けに「高（再現と修正で確認済み）」「中（再現済み、修正は未確認）」「低（推定）」と言い換える。
  2. 原因の側: 現時点の見立てとして確度付きで書く。社外へ出す前に帰属の書き方は組織の承認を取る（`COMMON.md`の「作業終了時の報告」）。
  3. 暫定策: crashを避ける回避策（操作の制限、設定の変更）があれば、検証済みか未検証かを分けて書く。無ければ「無し」と書く。
  4. 影響範囲: 症状が出るversion、製品、条件と、修正をOTAで配れるか、image再buildが要るか。
  5. いつといくら: 調査の時間上限と使った時間。「直る時期」が未確定なら「＿月＿日までに見通しを出す」と日付で書き、「未確定」だけにしない。
  6. risk上位3: 起きた場合に顧客に起きること（例: 画面が止まる、dataが消える）で書く。
  7. 決めてほしいこと: 暫定策で出荷するか恒久策を待つか、調査を延長するか、修正の目標値（仮置きの場合）。判断者の役割と期限。
  8. 体制と次の報告日: 担当、承認者、vendorや顧客への依頼と回答期限、次の報告日（日付）。
- 直さずに出荷する（known limitationにする）場合は、`deployment/release-readiness.md`の`known-defects.md`の形（症状、顧客向け説明文、回避策、修正予定）で引き継ぐ。再現条件、影響範囲、暫定策をまとめたものとして、顧客と契約担当へ渡す材料になる。
- `COMMON.md`の報告8項目。判定を決めたstackの3行（crashの`#0`、最上位application frame、accessと`freed by thread`の要点）は本文に直接載せる。
- crash位置（file:line、signal、thread）、再現率、分類（application / Qt（module名またはQPA plugin名） / compositor / EGL/GPU driver）。QPA pluginはQt本体の一部として分類する。
- QObject lifetime起因と判断した場合は、objectの生成・delete・accessの3点のsource位置とthread。
- 修正した場合はdiffの要約と、修正前後の再現率。

## 次のPlaybook
- `debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合 → `debugging/investigate-qt-framework-bug.md`。このPlaybookでの条件は次のとおり。application codeを除外した最小reproducerでも再現する。ASan/UBSan（`fast_unwind_on_malloc=0`。accessがQtの中ならvalgrindかASan付きQtでも）でclean、またはaccessがQtの中でその削除がdocumentation上許されている（step 7）。thread関連は、TSan付きQtでのclean、またはsource上の非同期accessの特定とdocumentationのthread-safety記述の引用がある（framework-bugの入口条件1）。Qt標準のclass/Itemだけで再現する。documentedな制約に該当しない。同じLTS系列の最新patch release（商用を含む）で再現する（未検証ならframework-bugのstep 6で確認する。公開trackerへ出すには最新releaseかdevでの再現も要る）。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合や最小reproducerがまだ無い場合は、先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。引き継ぐ証拠: `backtrace-full.txt`、`asan.log`、`environment.yaml`、`measurements.csv`、`repro-steps.md`、reproducer。
- crashではなくhangや応答停止だと分かった → `debugging/investigate-hang-or-ui-freeze.md`。
- 顧客環境でのみ再現する → `environment/reproduce-customer-environment.md`。引き継ぐ証拠: `environment.yaml`。
- 描画直後のcrashでGPU driver内のframeが最上位 → `embedded/gpu-driver-investigation.md`。
- 修正した（再発防止） → `testing/ai-test-generation-from-bug-history.md`でcrash条件のregression testを足し、`quality/static-analysis.md`で同じ型のcheckをCIに入れる。context object無しのlambda captureなら`connect-3arg-lambda`、model通知の誤りなら`QAbstractItemModelTester`を使うtestを入れる。引き継ぐ証拠: 修正のdiff、`repro-steps.md`、修正前後の`measurements.csv`、clazyの出力。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
