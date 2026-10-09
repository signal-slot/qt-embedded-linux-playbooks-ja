# Qt threading設計をreviewする

## 目的
threadの構成、QObjectのthread affinity、cross-thread通信、GUI threadのblocking、threadとobjectのlifetimeをsourceと実行で確認し、race・deadlock・freeze・use-after-freeのriskを証拠付きで特定する。

## 前提条件
- 対象repositoryのsourceを読め、対象のQt versionでbuildできる。buildできない場合はstep 2〜7、10、11のstatic checkのみ行い、runtime checkは「未検証」として報告する。
- TSan（`-fsanitize=thread`）かHelgrindのどちらかを使える。どちらも使えない場合はstep 9を省略し、理由を`decision-log.md`に書く。TSan付きでbuildしたQtが無い場合、TSanのreportは判定根拠にならず、application側のthread関連の指摘はStrong hypothesisで止まる。これは通常の結果である。Qt本体の問題を疑う場合は、TSan付きQtの代わりに、Qt source上の非同期accessの特定とdocumentationのthread-safety記述の引用でも`debugging/investigate-qt-framework-bug.md`の入口条件1を満たせる（TSan付きQtは確度を上げる手段）。TSan付きQtは対象versionのQt sourceを`configure -sanitize thread -developer-build`でbuildして作る（qtbaseとqtdeclarativeで数時間、disk 50 GB以上が目安で、`COMMON.md`の停止条件により開始前に見積もりと承認が要る）。
- gdbで対象processのstackを取れる。`ptrace_scope`が1以上で起動済みprocessへのattachが失敗する場合は、`debugging/investigate-hang-or-ui-freeze.md`のstep 3のとおり、appをgdbの子processとして起動する。`ptrace_scope`の変更は`sudo`が要るので承認対象である。
- 対象repositoryは変更しない。通常buildとsanitizer buildは、自分が作る`$SCRATCH/build-review-threading`と`$SCRATCH/build-review-threading-tsan`で行う。`SCRATCH`の既定は`COMMON.md`に従う。
- 再現済みのfreezeの原因究明は`debugging/investigate-hang-or-ui-freeze.md`で行い、このPlaybookでは設計上のriskの特定までを扱う。

## 入力
- 対象repositoryのpathと、reviewする範囲。
- 既知の症状（freeze、断続的なcrash、warning文言、再現頻度）と、症状が出る操作手順。
- 対象のQt version、Qt prefix（`QT_PREFIX`）、target platform、QPA plugin、CPU core数。
- 起動したappが起動完了したと判断できるlog文言。無い場合はstep 8の`QSG_INFO`（Qt Quick app）を使う。
- 前のPlaybook（`architecture/review-qt-architecture.md`、`architecture/review-qml-cpp-boundary.md`）から引き継ぐ`architecture-map.md`、`findings.md`。

## 実行手順
1. 変数を定義し、環境を記録する。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/review-threading"; mkdir -p "$EV"
   SRC="${SRC:?}"                             # 対象repositoryの絶対path
   BUILD="${SCRATCH:?}/build-review-threading"
   export PATH="${QT_PREFIX:?}/bin:$PATH"
   export QT_QPA_PLATFORM=offscreen           # COMMON.mdの規則。描画を見る場合はvnc:port=5901
   QMAKE="$QT_PREFIX/bin/qmake"; test -x "$QMAKE" || QMAKE=qmake6
   "$QMAKE" -query QT_VERSION > "$EV/qt-version.txt" || echo "未判定: qmakeが無い" >> "$EV/qt-version.txt"
   nproc >> "$EV/qt-version.txt"
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCMAKE_PREFIX_PATH="$QT_PREFIX" > "$EV/build.log" 2>&1 && cmake --build "$BUILD" >> "$EV/build.log" 2>&1; echo "exit=$?" > "$EV/build.exit"
   ```
   offscreenとvncではQt Quickは必ずsoftware adaptationで描き（`COMMON.md`）、`QRhi with backend`の行は出ない。render threadは動かないので、step 11のrender threadとの競合はこの構成では再現しない。render threadに関わるruntimeの確認は、target機器か、userが許可したhostの画面で行い、できない場合は「未検証」とする。
   出力を`environment.yaml`へ書く。以降の各blockは先頭で`EV`、`SRC`、`BUILD`を定義し直し、`cd`に依存しない。
2. threadの生成箇所と同期手段を列挙し、`thread-map.md`を作る。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-threading"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-threading"
   grep -rnE 'class [A-Za-z_]+\s*:\s*public QThread' --include='*.h' "$SRC" > "$EV/qthread-subclass.txt"
   grep -rnE 'moveToThread|QThread::create|new QThread|QtConcurrent::run|QThreadPool|QRunnable|std::thread|std::async' --include='*.cpp' --include='*.h' "$SRC" > "$EV/thread-create.txt"
   grep -rnE 'QMutex|QRecursiveMutex|QReadWriteLock|QWaitCondition|QSemaphore|QAtomic|std::mutex|std::atomic' --include='*.cpp' --include='*.h' "$SRC" > "$EV/sync.txt"
   grep -rnE 'Qt::DirectConnection|Qt::BlockingQueuedConnection|Qt::QueuedConnection|QMetaObject::invokeMethod' --include='*.cpp' "$SRC" > "$EV/conn-types.txt"
   grep -rnE 'QSqlDatabase::(addDatabase|database|cloneDatabase|removeDatabase)|QSqlQuery|QSqlTableModel|QSqlQueryModel' --include='*.cpp' --include='*.h' "$SRC" > "$EV/sql-connections.txt"
   wc -l "$EV"/qthread-subclass.txt "$EV"/thread-create.txt
   ```
   表の列は、thread名、生成者、起動と終了の方法、そのthreadに住むQObject、他threadとの通信手段（queued signal、BlockingQueued、mutex、atomic）、使うDB connection名とする。
   `sql-connections.txt`の各connectionについて、`addDatabase`（または`cloneDatabase`）を呼ぶthreadと、`QSqlDatabase::database(<名前>)`、`QSqlQuery`、SQL modelを使うthreadが同じかを`thread-map.md`から求める。違う場合は問題とする（connectionは作ったthreadでしか使えない。「Threads and the SQL Module」）。runtimeでは`QSqlDatabasePrivate::database: requested database does not belong to the calling thread.`のwarningが出る。最小修正は、worker threadごとに別名のconnectionを`addDatabase`（同じ設定なら`cloneDatabase`）で作り、そのthreadの中だけで使うことである。Qt 6.8以降は`QSqlDatabase::moveToThread()`で移すこともできる。複数のworkerがsqliteの同じfileへ書く場合は、driver側の制約（同時書込みのlock）も`decision-log.md`に書く。
   `qthread-subclass.txt`と`thread-create.txt`が両方0行の場合、Qt以外のthread APIや第三者libraryのthreadを使っていないかを`pthread_create`、`CreateThread`、libraryのcallback登録でgrepし、それでも0件ならthread構成を「GUI threadのみ」と記録し、step 3〜6と10を「対象なし」とする。
3. QThread subclassの使い方を確認する。
   clazyを使う場合は、先に`clazy-standalone --help`でcheck一覧を出すoptionを確認し、その一覧を`$EV/clazy-checks.txt`へ保存する。`thread-with-slots`が一覧にある場合だけ、`qthread-subclass.txt`に出たclassの`.cpp`を対象に`clazy-standalone -p "$BUILD" -checks=thread-with-slots <対象.cpp>`を実行し、`$EV/clazy.txt`へ保存する。対象`.cpp`が0件ならclazyは実行しない。
   QThread subclassにslotがあり、そのslotが`run()`内のdataを触る場合、slotはQThread object自体が住むthread（通常は生成した側）で実行されるので問題とする。
   `run()`内で`this`をparentにしてQObjectを生成している場合、`QObject: Cannot create children for a parent that is in a different thread.`になるので問題とする。
4. moveToThreadとparentの関係を確認する。
   step 2の`moveToThread`ごとに、移動するobjectにparentがあるかを確認する。parentがある場合は`QObject::moveToThread: Cannot move objects with a parent`が出て移動されないので問題とする。
   移動するobjectの子である`QTimer`や`QSocketNotifier`は、子も一緒に移動される（Qt内部の`moveToThread_helper`）ので問題にしない。
   移動するobjectの子でない`QTimer`を、移動前のthreadで生成して移動先threadから`start()`する場合は、`QObject::startTimer: Timers cannot be started from another thread`になるので問題とする。
5. cross-thread connectionの種別を確認する。
   step 2の`Qt::DirectConnection`ごとに、senderとreceiverのthreadを`thread-map.md`から求め、異なる場合はreceiverのslotがsender threadで走るので問題とする。
   `Qt::BlockingQueuedConnection`をGUI threadからemitし、receiverがGUI threadへ再度BlockingQueuedで戻る経路があればdeadlockとして問題とする。
   `Qt::AutoConnection`はemit時にreceiverの`thread()`で判定されるので、connect後の`moveToThread`自体は問題にしない。
6. queued connectionで渡す型の登録を確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-threading"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-threading"
   grep -rnE 'Q_DECLARE_METATYPE|qRegisterMetaType' --include='*.cpp' --include='*.h' "$SRC" > "$EV/metatype.txt"
   ```
   Qt 5では、signalの引数にcustom型を使い、最初のqueued emitより前に`qRegisterMetaType<T>()`を呼んでいない場合、runtimeに`QObject::connect: Cannot queue arguments of type 'T'`が出て配送されないので問題とする。
   Qt 6でも同じ文言が出る。Qt 6のmocはsignal signatureの型を登録するが、moc対象headerでその型が完全型でない（前方宣言だけの）場合は登録できないので、この警告が出たらその型の宣言を確認する。
7. GUI threadのblockingを静的に探す。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-threading"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-threading"
   grep -rnE '\.wait\(|->wait\(|waitForFinished|waitForDone|waitForReadyRead|waitForConnected|waitForStarted|waitForBytesWritten|QThread::(sleep|msleep|usleep)|\.result\(\)|->result\(\)|processEvents' --include='*.cpp' "$SRC" > "$EV/blocking.txt"
   ```
   該当箇所がGUI threadで実行される経路（widget、QML公開type、main）にある場合を問題とする。
   最小修正は、`QFutureWatcher`（Qt 5/6）か`QFuture::then()`（Qt 6.0以降）、またはsignalで結果を受け取る形にする。
8. runtimeでthreading関連のwarningを取得する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-threading"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-threading"
   test -x "$BUILD/<app>" || echo "app未build: 未判定"
   QSG_INFO=1 QT_MESSAGE_PATTERN="%{time} %{type} %{function} %{message}" \
     timeout 60s "$BUILD/<app>" > "$EV/runtime.log" 2>&1
   echo "exit=$?" > "$EV/runtime.exit"     # 124はtimeoutによる終了で、起動成功を意味しない
   # 起動完了の確認（Qt Quick app）。offscreen/vncでは "Loading backend software" だけが出る
   grep -c 'Loading backend software' "$EV/runtime.log"
   # target QPAでの起動完了: Qt 5.15は "Using QRhi with backend"（QSG_RHI=1）か "GL_RENDERER:"、Qt 6.0〜6.4は "Using QRhi with backend"、Qt 6.5以降は "Creating QRhi with backend"
   grep -cE 'QRhi with backend|GL_RENDERER:' "$EV/runtime.log"
   # threading関連のwarning（前方部分一致。5.15.19、6.5.3、6.8.3、6.9.3、6.10.2で文言を確認した。位置は「根拠」）
   #   "QObject: Cannot create children for a parent that is in a different thread"
   #   "QObject::moveToThread: Cannot move objects with a parent"
   #   "QObject::moveToThread: Current thread (%p) is not the object's thread (%p)."（objectが今住むthread以外から呼ぶと移動しない）
   #   "QObject::startTimer: Timers cannot be started from another thread"
   #   "QObject::connect: Cannot queue arguments of type"
   #   "QPixmap: It is not safe to use pixmaps outside the GUI thread"（6.5.3以降は" on this platform"が続く）
   #   "QThread: Destroyed while thread"（qFatal。6.9.3以降は"thread '<objectName>' is still running"、6.8.3までは"thread is still running"）
   #   "QSqlDatabasePrivate::database: requested database does not belong to the calling thread."（5.15.19、6.10.2で確認）
   grep -nE 'Cannot create children for a parent|Cannot move objects with a parent|is not the object.s thread|Timers cannot be started from another thread|Cannot queue arguments of type|It is not safe to use pixmaps outside the GUI thread|QThread: Destroyed while thread|database does not belong to the calling thread' "$EV/runtime.log" > "$EV/runtime-warnings.txt"
   ```
   Qt Quick以外のappや、userから起動完了の文言を受け取っている場合はその文言で起動を確認する。log文言は補助の証拠で、versionで変わる。可能なら、appかsampleに`QGuiApplication::platformName()`と`QQuickWindow::graphicsApi()`（Qt 6）を1回出力させ、起動とbackendをpublic APIで確認する。起動完了の文言もprobeの出力も0件の場合は、warningの件数を「未判定」とする。
   QPixmapのwarningは、platform pluginが`ThreadedPixmaps`を宣言していると出ない（xcb、eglfs、offscreen等）。この項目は出力の有無ではなく、step 2の生成箇所とsourceの読解で判定する。
   warningが1件以上出た場合は、発生箇所のbacktraceを取る。`QT_FATAL_WARNINGS`の使い分けは`COMMON.md`の規則に従う。`QT_FATAL_WARNINGS=1`で起動直後にexit 134で落ちたら下の`QT_FATAL_WARNINGS=<N>`に切り替える。abortさせない方法として、`QT_MESSAGE_PATTERN`の`%{backtrace}`で、warningごとにstackを出す。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-threading"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-threading"
   QT_MESSAGE_PATTERN="%{time} %{type} %{threadid} %{function} %{message}%{if-warning} %{backtrace depth=20}%{endif}" \
     timeout 120s "$BUILD/<app>" > "$EV/warning-backtrace.txt" 2>&1
   grep -nE 'Cannot create children for a parent|is not the object.s thread|Timers cannot be started from another thread|Cannot queue arguments of type' "$EV/warning-backtrace.txt"
   ```
   `%{function}`は、`qWarning`を呼んだcodeがdebug build（`QT_NO_DEBUG`無し）か`QT_MESSAGELOGCONTEXT`を定義してbuildされた場合だけ出る。threadingのwarningはQt内部が出すので、release buildのQtでは`unknown`になる。`%{backtrace}`の`?app?`や`???`はsymbolが無い状態である。この場合は、gdbで`QMessageLogger::warning`にbreakpointを置き、各stopで`bt`を取って`continue`する。`qt_message_output`には置かない（`qWarning("...")`の形は通らないので1回も止まらない）。scriptは`debugging/investigate-crash.md`のstep 5（`set breakpoint pending on`と`break QMessageLogger::warning`）をそのまま使い、appを`"$BUILD/<app>"`に替える。warningでabortさせる必要がある場合は、`QT_FATAL_WARNINGS=<N>`（N番目のwarningで終了）を、`runtime.log`で対象warningが何番目かを数えてから使い、abortした文言を`evidence.md`に記録する。
   freezeが起きる場合は、appをbackgroundで起動し、appのPIDを取ってからattachする。`timeout`の子processがappなので、`pgrep -P`でPIDを取る。操作は`COMMON-QT.md`の「製品binaryがtarget向けのとき」（GUI操作で起きる症状をoffscreenで再現する項）に従ってcodeから駆動する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-threading"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-threading"
   timeout 300s "$BUILD/<app>" > "$EV/freeze-run.log" 2>&1 &
   TO_PID=$!
   for i in $(seq 1 10); do APP_PID=$(pgrep -P "$TO_PID") && break; sleep 1; done
   echo "app_pid=$APP_PID" > "$EV/freeze-pid.txt"
   # userの操作手順でfreezeを起こしてから実行する
   LC_ALL=C gdb -p "$APP_PID" -batch -ex 'thread apply all bt' > "$EV/freeze-backtrace.txt" 2>&1
   grep -q '^Thread 1 (' "$EV/freeze-backtrace.txt" || echo "未判定: stackを取れない（ptrace: の行があればattach失敗）"
   kill "$TO_PID"
   ```
   gdbはattachに失敗しても（`ptrace: Operation not permitted`、日本語localeでは`ptrace: 許可されていない操作です`）exit 0で終わる。`freeze-backtrace.txt`に`Thread 1 (`で始まる行が無ければ未判定とし、`debugging/investigate-hang-or-ui-freeze.md`のstep 3のgdb起動（appをgdbの子processとして起動し、`kill -INT`でstackを取る）に切り替える。
   thread 1（GUI thread）のbacktraceに`wait`、`lock`、`sleep`、`waitFor*`、`QEventLoop::exec`が含まれていれば、その呼び出し元をfindingに加える。原因の究明は`debugging/investigate-hang-or-ui-freeze.md`へ委譲する。
9. sanitizerで競合を検出する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-threading"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-threading"
   BUILD_TSAN="$SCRATCH/build-review-threading-tsan"
   cmake -S "$SRC" -B "$BUILD_TSAN" -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCMAKE_PREFIX_PATH="${QT_PREFIX:?}" -DCMAKE_CXX_FLAGS="-fsanitize=thread" -DCMAKE_EXE_LINKER_FLAGS="-fsanitize=thread"
   cmake --build "$BUILD_TSAN" > "$EV/tsan-build.log" 2>&1; echo "exit=$?" > "$EV/tsan-build.exit"
   TSAN_OPTIONS="log_path=$EV/tsan" timeout 300s "$BUILD_TSAN/<app>" > "$EV/tsan-run.log" 2>&1
   echo "exit=$?" > "$EV/tsan-run.exit"
   ls "$EV"/tsan.* 2>/dev/null
   ```
   reportは`$EV/tsan.<pid>`に出る。
   Qt本体もTSan付きでbuildしている場合だけ、report（両側のstackにapplication frameを含むもの）をruntimeの判定根拠にできる。
   Qt本体をTSan無しでbuildしている場合、queued connectionやQMutexによる同期をTSanが見られない。このため、queued connectionで受け渡したapp dataへのreportが両側ともapplication frameの形で偽陽性として出る。この場合のreportは`evidence`列を`static`相当として扱い、Strong hypothesisに留め、Confirmedにしない。
   どちらの場合も、Qtのbuild設定（TSan有無）を`environment.yaml`に書く。
   TSanが使えない場合は`EV="${EVIDENCE_ROOT:?}/review-threading"; timeout 1800s valgrind --tool=helgrind "$BUILD/<app>" > "$EV/helgrind.log" 2>&1`で代替し、実行速度が大きく落ちることと、Qt本体の同期を同様に追えないことを記録する。
   `tsan.*`が0件の場合は、appが対象経路を通ったことを`tsan-run.log`で確認するまで「競合なし」とせず「未判定」とする。
   step 10のlifetime（他threadからの`delete`、`QThreadPool`のtaskが持つ生ポインタ）をruntimeで確かめる場合は、TSanとは別のbuild directoryでASan（`-fsanitize=address -fno-omit-frame-pointer`）を使い、`ASAN_OPTIONS=detect_leaks=0:fast_unwind_on_malloc=0`で実行する。`fast_unwind_on_malloc=0`が無いと、`freed by thread`のstackがframe pointer無しのQtの中で切れてapplication側の破棄が見えない。帰属はaccessしたstackとその削除がdocumentation上許されているかの組で決め（`debugging/investigate-crash.md`のstep 7）、accessがQtの中なら`valgrind --tool=memcheck`でも確かめる。
10. threadとobjectのlifetimeを確認する。
    ```bash
    set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-threading"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-threading"
    grep -rnE 'quit\(\);|->wait\(|deleteLater' --include='*.cpp' "$SRC" > "$EV/lifetime.txt"
    ```
    worker threadに住むobjectを他threadから`delete`している場合を問題とする。最小修正は`QThread::finished`に`deleteLater()`を接続する。
    QThreadを破棄するdestructorで、threadが`Running`のまま破棄される経路がある場合、終了時に`QThread: Destroyed while thread`で始まるqFatalになるので問題とする（severity high）。停止方法はthreadの作りで変わる。
    - event loopを回すthread（`run()`をoverrideしない、または`run()`内で`exec()`を呼ぶ）は、`quit()`の後に`wait()`する。
    - `run()`をoverrideしてevent loopを回さないthreadでは、`quit()`は何もしないので`wait()`が戻らない。`requestInterruption()`を呼び、`run()`のloopで`isInterruptionRequested()`を確認して抜けるか、独自の終了条件を書く。この形で`quit()`だけを呼んでいる場合を問題とする。
    - どちらも`wait()`にはdeadline（`wait(QDeadlineTimer(5000))`）を付け、戻り値がfalseのときの扱い（logとterminateしない方針）を書く。
    `QThreadPool`に投入したtaskが`QObject`の生ポインタを持ち、投入後にそのobjectを破棄できる場合を問題とする。
11. Qt Quickのrender threadとの境界を確認する。
    ```bash
    set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-threading"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-threading"
    grep -rnE 'updatePaintNode|QQuickFramebufferObject|QSGRenderNode|beforeRendering|afterRendering' --include='*.cpp' --include='*.h' "$SRC" > "$EV/render-thread.txt"
    ```
    `updatePaintNode()`やrender signal handlerからGUI thread側のmemberを同期なしに読む場合を問題とする。
    `QSG_RENDER_LOOP=threaded`と`QSG_RENDER_LOOP=basic`で挙動が変わる場合、render threadとの競合をStrong hypothesisとする。この環境変数はQt 5とQt 6の両方で有効である。Qt 6のoffscreen/vncではsoftware adaptationになりrender threadが動かないので、この比較はtarget機器か、userが許可したhostの画面で行う。
12. 各問題を`findings.md`に書く。
    列は`COMMON.md`の`id,severity,file:line,failure mode,evidence,最小修正`とし、severityは`COMMON.md`の尺度（high/medium/low）を使う。型による既定値は、影響（24時間稼働、安全、頻度）で引き上げてよく、引き上げた理由を`decision-log.md`に書く（`COMMON.md`の「severityの尺度」）。
    `evidence`列は、grepと読解だけなら`static`、step 8のwarningやbacktrace、Qt本体もTSan付きのstep 9のreport、ASan（`fast_unwind_on_malloc=0`）のreportで確認したら`runtime`と書く。
    Qt 5とQt 6で修正方法が異なる項目は両方の書き方を書く。
    - `QMutex(QMutex::Recursive)`はQt 6で削除されたので、Qt 6では`QRecursiveMutex`（5.14以降）を使う。
    - `QtConcurrent::run(QThreadPool *pool, ...)`は5.4以降で使える。
    - member関数を渡す場合、Qt 5は`QtConcurrent::run(&obj, &Class::method, args...)`、Qt 6は`QtConcurrent::run(&Class::method, &obj, args...)`の順に書く。

## 判定基準
- pass: `thread-map.md`がstep 2で列挙した全threadを含み、step 3〜7、10、11の各項目に「問題なし／問題あり／未判定／対象なし」が記録されている。
- pass: step 8と9を実行した場合はlogとreportが保存され、実行しなかった場合はその理由（build不能、sanitizer不可、起動完了を確認できない等）が`decision-log.md`に書かれている。
- pass: `findings.md`の全行が`COMMON.md`の6列を持ち、`evidence`列が`static`の行と、TSan無しのQtで得たTSan reportだけを根拠にする行がConfirmed root causeに入っていない。
- fail: threadの生成者とそこに住むobjectを特定できないものが残り、cross-thread accessの判定ができない。
- 未判定: buildできずstep 8、9を実行できない。static checkの結果だけで報告し、実行していないruntime項目には「未検証」の札を付ける。「未検証」は手順を実行していない項目の札で、pass/failを決められない「未判定」とは分けて数える。
- 未判定: grepやTSanの結果が0件で、対象の存在や対象経路の実行を別の手段で確認していない項目は、passに数えない。
- 未判定: `freeze-backtrace.txt`に`Thread 1 (`の行が無い（attach失敗を含む）。fileが保存されていることだけではpassにしない。
- 人が確認する3点:
  - `findings.md`の`evidence`列を見て、`runtime`の行が`runtime-warnings.txt`、`warning-backtrace.txt`、Qt本体もTSan付きの`tsan.<pid>`のどれかを指していることを確かめる。`environment.yaml`のQtのTSan有無が「無し」なら、Confirmedの行は無いはずである。
  - `runtime.log`に起動完了の行（offscreenなら`Loading backend software`）があることを見る。0件ならwarning 0件は「問題なし」ではない。
  - （PMが確認できる点）要約1行目の件数が`findings.md`の行数と一致し、そのうちConfirmed（実行で確かめた）とそれ以外の数の和がその件数と合うか。

## 証拠
- `<evidence-root>/review-threading/thread-map.md`: thread一覧。
- `<evidence-root>/review-threading/findings.md`: `COMMON.md`の列に従う問題一覧。
- `<evidence-root>/review-threading/`配下のgrep出力、`runtime.log`、`runtime.exit`、`runtime-warnings.txt`、`warning-backtrace.txt`、`freeze-backtrace.txt`、`tsan.<pid>`、clazy出力。
- 必須の共通file: `environment.yaml`（QtのTSan有無を含む）、`evidence.md`、`decision-log.md`。`measurements.csv`は不要。

### 根拠（source位置）
- 検証状況: command実行済み（Qt 6.11.2、`ptrace_scope=1`の環境でgdb attachの挙動を確認）。
- vnc portの指定: 5.15.19 qvncintegration.cpp:65、6.10.2 同:30。offscreen/vncの`RhiBasedRendering`: 6.10.2 qtbase/src/plugins/platforms/offscreen/qoffscreenintegration.cpp:324、vnc/qvncintegration.cpp:73（6.5.3も同じ）。software adaptationの選択: 6.10.2 qtdeclarative/src/quick/scenegraph/qsgcontextplugin.cpp:116-119。`Loading backend software`: 6.10.2 同:127、6.5.3 同:129。
- 起動完了の行: `Using QRhi with backend`は5.15.19 qsgrhisupport.cpp:197、`GL_RENDERER:`は5.15.19 qsgdefaultcontext.cpp:169、`Creating QRhi with backend`は6.5.3 qsgrhisupport.cpp:1103、6.8.3 同:1130、6.9.3/6.10.2 同:1134。
- warning文言の位置（5.15.19 / 6.5.3 / 6.8.3 / 6.9.3 / 6.10.2）: `Cannot create children for a parent that is in a different thread` qobject.cpp:894 / 930 / 908 / 911 / 892。`Cannot move objects with a parent` qobject.cpp:1573 / 1664 / 1652 / 1668 / 1649。`is not the object's thread` qobject.cpp:1588 / 1683 / 1671 / 1687 / 1668。`Timers cannot be started from another thread` qobject.cpp:1767 / 1877 / 1890 / 1906 / 1892。`Cannot queue arguments of type` qobject.cpp:112 / 93 / 92 / 93 / 94。`It is not safe to use pixmaps outside the GUI thread` qpixmap.cpp:87 / 58 / 58 / 58 / 58。`QThread: Destroyed while thread` qthread.cpp:456 / 466 / 470 / 464 / 473。
- `moveToThread_helper`の子の移動: 5.15.19 qobject.cpp:1625-1632、6.10.2 qobject.cpp:1715-1723。`ThreadedPixmaps`: 5.15.19 qxcbintegration.cpp:323、6.10.2 qeglfsintegration.cpp:223、qoffscreenintegration.cpp:322。
- offscreenの`propagateSizeHints()`: 6.10.2 qtbase/src/gui/kernel/qplatformwindow.cpp:367。`%{backtrace}`: 6.10.2 qtbase/src/corelib/global/qlogging.cpp:1308-1319。`QT_FATAL_WARNINGS=<N>`: 6.10.2 qlogging.cpp:2579-2583。gdbのbreakpointを`QMessageLogger::warning`に置く理由は`debugging/investigate-crash.md`の「根拠」（6.10.2 qlogging.cpp:408-412）。`%{function}`の条件: 6.10.2 qtbase/src/corelib/global/qlogging.h:150-156。Qt 6.11.2のrelease buildで`%{function}`が`unknown`、`%{backtrace}`が`?app?`になることを確認した。
- `QFuture::then()`: 6.10.2 qfuture.qdoc:1214。`isInterruptionRequested()`: 6.10.2 qthread.cpp:1150、:1155。`wait(QDeadlineTimer)`: 6.10.2 qthread.cpp:963。`QtConcurrent::run(QThreadPool *, ...)`: 5.15.19 qtconcurrentrun.cpp:154。引数順の変更: 6.10.2 qtconcurrent/doc/src/qt6-changes.qdoc:41-47。
- `QSqlDatabase`のthread: 「Threads and the SQL Module」は5.15.19 qtdoc/doc/src/frameworks-technologies/threads.qdoc:751-754（「A connection can only be used from within the thread that created it.」）、6.10.2 同:731-735（`QSqlDatabase::moveToThread()`に言及）。`QSqlDatabase::moveToThread`の`\since 6.8`は6.10.2 qtbase/src/sql/kernel/qsqldatabase.cpp:1348、:1363。warning `requested database does not belong to the calling thread.`は5.15.19 qsqldatabase.cpp:235、6.10.2 同:187。
- `fast_unwind_on_malloc=0`の必要性: `debugging/investigate-crash.md`の「根拠」（Qt 6.11.2で確認、2026-10-14）。
- `-sanitize thread`: 6.10.2 qtbase/config_help.txt:134。gdb attachの失敗でexit 0になることは、Qt 6.11.2、`ptrace_scope=1`、日本語localeで確認した。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: sanitizer buildが同じerrorで3回失敗した。freezeやcrashをuserが指定した条件で再現できず、userから追加の再現条件を得られない。gdb attachに`ptrace_scope`の変更が必要で、承認を得られない。
- escalation: threadingの作り直し（worker模型の変更、event loop構成の変更）を伴う修正しか残らない場合。upstreamの挙動が意図的かbugか判断できない場合。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 3〜8時間（TSan付きQt本体のbuildを含む場合は+1〜4時間）、人の指示と確認 1〜3時間、承認待ちの暦日 0〜2日（sanitizer buildとsudoの承認）。間欠的な競合は再現に要するrun数に比例して延びる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=画面が固まる・異常終了する・dataが壊れるriskが何件見つかったか（重さ別）と確度、2行目=実行で確かめた指摘と推定の指摘の数。Qt本体に検査機能（TSan）付きのbuildが無い場合は確定できないこと、3行目=暫定策の有無と検証済みか、4行目=影響する操作と画面、製品version、再試験の範囲、5行目=修正の工数と暦日、6行目=risk上位3つ（画面が止まる時間、起きる頻度、戻せるか）、7行目=どの指摘を出荷前に直すか、判断者と期限、8行目=担当と次の報告日。
- `COMMON.md`の報告8項目。原因の判定はConfirmed root cause（`runtime`の指摘）とStrong hypothesis（`static`の指摘、TSan無しのQtでのreport）に分けて書く。
- thread map。
- `findings.md`。各行にid、severity、file:line、failure mode、evidence、最小修正を含む。
- 最小修正案。Qt 5.15とQt 6で書き方が異なる場合は両方。

## 次のPlaybook
- freezeをruntimeで再現できた場合は`debugging/investigate-hang-or-ui-freeze.md`へ移る。`freeze-backtrace.txt`と再現手順を引き継ぐ。
- TSanかASanでcrashやuse-after-freeを確認した場合は`debugging/investigate-crash.md`へ移る。sanitizer reportを引き継ぐ。
- QML公開objectのthread affinityが問題の場合は`architecture/review-qml-cpp-boundary.md`へ移る。`thread-map.md`を引き継ぐ。
- 修正の実装が依頼範囲に含まれる場合は、変更後に`consulting/code-review.md`で差分をreviewする。`findings.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
