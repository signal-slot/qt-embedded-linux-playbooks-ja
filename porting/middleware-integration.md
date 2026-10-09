# Qtとmiddlewareをintegrationする

## 目的
既存middleware、protocol stack、vendor SDKのthread model、callback、ownership、error modelを実測で確認し、Qt event loopへのbridge方式を決めて、最小sampleで検証したうえで製品へ組み込む。

## 前提条件
- middlewareのheader、library、documentationを読める。sourceがない場合はbinary（`nm`、`readelf`）とdocumentationから判断し、実測で補う。
- 開発PCでの起動は`COMMON.md`の規則に従う。offscreenかvncを使い、`timeout`を付ける。middlewareがtarget上でしか動かない場合は、`COMMON-QT.md`の「target上の道具」と「製品binaryがtarget向けのとき」を先に確認する。
- middlewareをtarget環境またはhostで動かし、callbackを発生させられる。実機のdevice操作が必要な場合はuserの承認を得る。
- 対象Qt versionでsample applicationをbuildできる。
- LTTng（`GLOSSARY.md`）は任意で、GUI threadを待たせた相手（middlewareのdaemon、driver）を特定するときだけ使う。kernel側のmoduleとroot権限（または`tracing` group）が要り、Yoctoでは`tools-profile`で入る。無い場合は実行手順3の`strace`までで止め、待たせた相手を「未検証」とする。

## 入力
- middlewareの名前、version、提供形態（shared/static、C/C++ API）。
- 必要な機能（呼び出すAPI、受け取るevent）と、UIへ反映する頻度。
- `architecture/review-threading.md`を実行済みなら、applicationのthread構成。

## 実行手順
1. API/ABIを棚卸しする。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/middleware-integration"; mkdir -p "$EV"
   pkg-config --modversion <middleware>; pkg-config --cflags --libs <middleware>
   nm -DC lib<middleware>.so | grep ' T ' | head -50
   readelf -d lib<middleware>.so | grep -E 'NEEDED|SONAME'
   grep -nE 'typedef .*\(\*.*callback|_cb\)|register.*callback|set.*handler' <middleware>/*.h
   ```
   callback型、登録/解除関数、初期化/終了関数、blocking呼び出し（`wait`、`poll`、`recv`、`sync`を名前に含むもの）を`evidence.md`へ一覧にする。`NEEDED`に別のevent loop実装（glib、libevent、libuv）があれば、そのloopの駆動方法を確認する。
2. callbackが呼ばれるthreadを実測する。推測しない。sampleのsourceはrepository外の作業directory`$WORK/mw-sample-src`に置き、`$WORK/build-mw`へbuildする。
   ```cpp
   // sample: callback内で呼ぶ
   fprintf(stderr, "cb tid=%ld main=%d\n", (long)syscall(SYS_gettid), QThread::currentThread() == qApp->thread());
   ```
   ```bash
   timeout 60s "$WORK/build-mw/mw-sample" 2> "$EV/cb-tid.log"; echo "exit=$?" > "$EV/cb-tid.exit"
   grep '^cb tid' "$EV/cb-tid.log" | sort | uniq -c
   ```
   `cb tid`が0件ならcallbackが発生していないので未判定とし、callbackを起こす操作を確認する。
   `main=1`のみならmiddlewareは呼び出し元threadでcallbackを呼ぶ。`main=0`が出るならmiddleware内部threadで呼ばれる。tidが複数あるならthread poolであり、同一eventの順序保証をdocumentationで確認する。結果を`decision-log.md`へ書く。
3. blocking呼び出しの所要時間を、middleware APIの呼び出し単位で測る。sampleでmiddleware APIの呼び出しを次のmacroで囲む。
   ```cpp
   // 測定用。呼び出し前後をQElapsedTimerで測り、呼び出し元がGUI threadかを出す
   #define MW_TIMED(name, call) do { QElapsedTimer t_; t_.start(); call; \
       fprintf(stderr, "mw_call %s %lld us main=%d\n", name, (long long)(t_.nsecsElapsed() / 1000), \
               QThread::currentThread() == qApp->thread()); } while (0)
   // 例: MW_TIMED("mw_connect", rc = mw_connect(handle, addr));
   ```
   ```bash
   timeout 120s "$WORK/build-mw/mw-sample" 2> "$EV/mw-calls.log"; echo "exit=$?" > "$EV/mw-calls.exit"
   grep -c '^mw_call ' "$EV/mw-calls.log"                                    # 0なら未判定
   awk '$1=="mw_call"{n[$2]++; if ($3>m[$2]) m[$2]=$3; if ($5=="main=1" && $3>=10000) b[$2]++}
        END{for (k in n) printf "%s calls=%d max_us=%d main_over_10ms=%d\n", k, n[k], m[k], b[k]+0}' "$EV/mw-calls.log" | sort
   ```
   1回でも`main=1`で10 ms（10000 us）以上かかったAPIは、GUI threadから直接呼ばない（10 msは60 Hzの1 frame 16.7 msの中で描画に残す時間を見た経験則による仮置き。userと合意して`decision-log.md`に書く）。各APIの値を`measurements.csv`へ`metric=mw_call_<API名>,unit=us`で記録する。補助として`strace`を使う場合は、Qt event loopのidle待ち（`poll`、`ppoll`、`epoll_wait`）を除き、GUI thread（tidがpidと同じ行）だけを見る。`-f`は子process・threadも追い、`-T`は各system callの所要時間を行末の`<秒>`で出す（strace(1)）。`-o`と`-f`を併用し`-ff`を使わない場合、各行の先頭にpidが付くので、1行目の第1欄をmain threadのtidとして使える。
   ```bash
   timeout 120s strace -f -T -e trace=read,recvfrom,futex,connect -o "$EV/strace.log" "$WORK/build-mw/mw-sample"
   MAIN=$(awk 'NR==1{print $1}' "$EV/strace.log")
   awk -v m="$MAIN" '$1==m && match($0, /<[0-9.]+>$/) {t=substr($0, RSTART+1, RLENGTH-2); if (t+0 >= 0.010) print t, $0}' "$EV/strace.log" | sort -rn | head -20
   ```
   `strace`の行はどのmiddleware APIから呼ばれたかを示さないので、判定には`mw-calls.log`を使い、`strace`はblockの種類（network、lock）の特定に使う。
   blockの相手（middlewareのdaemon、他process、driverのirq thread）まで要るときは、targetでLTTngのkernel traceを取る。`lttng create`はroot（または`tracing` group）で実行し、承認対象である。system callは`strace`と同じ4つに絞り、`--syscall --all`にすると件数が多くなる。
   ```bash
   EV="${EVIDENCE_ROOT:?}/middleware-integration"; WORK="${SCRATCH:?}/middleware-integration"
   lttng create mw-trace --output="$EV/lttng-mw"
   lttng enable-event --kernel sched_switch,sched_wakeup,sched_waking
   lttng enable-event --kernel --syscall read,recvfrom,futex,connect
   lttng start
   timeout 120s "$WORK/build-mw/mw-sample" > "$EV/mw-sample-lttng.log" 2>&1; echo "exit=$?" > "$EV/mw-sample-lttng.exit"
   lttng stop; lttng destroy
   babeltrace2 "$EV/lttng-mw" > "$EV/lttng-all.txt"
   grep -c sched_switch "$EV/lttng-all.txt"                                   # 0なら未判定（moduleが無いか、権限不足）。moduleが無いと`lttng enable-event --kernel`が`Kernel tracer not available`で失敗する
   grep -E 'sched_switch.*prev_comm = "mw-sample"' "$EV/lttng-all.txt" | head -20 > "$EV/lttng-sched.txt"
   ```
   `lttng-sched.txt`の各行は、GUI thread（`prev_tid`がmain threadのtid）がCPUを手放した時刻と`prev_state`を示す。同じtidが`next_tid`に現れる行までの間隔がblockの長さで、その間にGUI threadのtidを`tid`に持つ`sched_wakeup`が出た`cpu_id`で直前に走っていたthread（同じ`cpu_id`の直前の`sched_switch`の`next_comm`）が待たせた相手である。10 ms以上のblockと相手を`evidence.md`に表で書き、`mw-calls.log`のAPI名と時刻で突き合わせる。`lttng-all.txt`はuser dataを含みうるので、`evidence.md`には抜粋だけを載せ、全文は`$SCRATCH`へ移す。
4. bridge方式を決め、`decision-log.md`へ理由と共に書く。

   | middlewareの性質 | bridge |
   |---|---|
   | 内部threadからcallback | callback内でdataをcopyし、寿命がapplicationと同じ（middlewareのcallback登録より長く生きる）bridge objectへ`QMetaObject::invokeMethod(bridge, [=]{ ... }, Qt::QueuedConnection)`（Qt 5.10以降、Qt 6）で渡す。または、mutexで保護したqueueへ積み、GUI thread側が取り出す。callback threadでは、寿命が変わる画面側のQObjectのpointerを持たない。bridgeから画面側へはsignalで配る |
   | file descriptorでeventを通知（`fd`を返すAPI） | `QSocketNotifier(fd, QSocketNotifier::Read)`で監視し、`activated`でmiddlewareのdispatch関数を呼ぶ |
   | 定期的なpoll関数の呼び出しが必要 | `QTimer`でpoll関数を呼ぶ。pollが10 ms以上blockするなら専用`QThread`へ移す |
   | blocking APIのみ | 専用`QThread`（worker QObjectを`moveToThread`）で呼び、結果をsignalで返す |
   | 独自event loop（glib等）を持つ | Qtのglib dispatcher（Linuxの既定、`QT_NO_GLIB=1`で無効）で共存できるか、別threadで回すかを実測で決める |

   禁止事項: callback内で`QEventLoop::exec()`や`QCoreApplication::processEvents()`を呼ぶこと（再入でmiddlewareのlockとQtのstateが壊れる）。callback threadから`QWidget`、`QQuickItem`、`QObject`の親子関係を変更すること。middlewareのbufferへのpointerをcopyせずにqueueへ渡すこと。
5. ownershipを確定する。callbackが渡すbufferの寿命（callbackの返却まで／明示的なrelease関数まで）、middlewareが返すhandleの解放関数、`QByteArray::fromRawData`を使う場合の寿命をdocumentationとsourceで確認し、`decision-log.md`に表で書く。不明な場合はcallback内でdeep copyする方針を採り、copy costを`measurements.csv`へ記録する。
6. error modelを確定する。戻り値/errno型か、callbackでのerror通知か、C++ exceptionかを確認する。C callback境界をexceptionが越えると未定義動作なので、callbackの実装は`noexcept`相当にし、exceptionはcallback内で捕まえてerror signalへ変換する。再接続・再初期化の手順と、途中状態（初期化済みだがcallback未登録等）の扱いを書く。
7. 最小sampleで検証する。`consulting/sample-program.md`に従い、middleware初期化→callback受信→Qt側のslot実行→表示更新→終了の1経路だけを持つsampleを作る。thread境界のwarningは`qInstallMessageHandler`で対象の文言だけを数える。`QT_FATAL_WARNINGS`の使い分けは`COMMON.md`の規則に従う。
   ```cpp
   // 測定用。main()の先頭で prevHandler = qInstallMessageHandler(countThreadWarnings);
   // 文言はQt 5.15と6.10で同じ（source位置は「証拠」節の「根拠」）。最後のものはmoveToThreadを、objectが今住むthread以外から呼んだとき
   static QtMessageHandler prevHandler = nullptr;
   static void countThreadWarnings(QtMsgType type, const QMessageLogContext &ctx, const QString &msg) {
       static const char *const patterns[] = {
           "Cannot create children for a parent that is in a different thread",
           "Timers cannot be started from another thread",
           "Socket notifiers cannot be enabled or disabled from another thread",
           "Cannot queue arguments of type",
           "is not the object's thread" };
       for (const char *p : patterns)
           if (msg.contains(QLatin1String(p)))
               fprintf(stderr, "mw_thread_warning %s\n", qPrintable(msg.left(200)));
       if (prevHandler) prevHandler(type, ctx, msg);
   }
   ```
   ```bash
   timeout 120s "$WORK/build-mw/mw-sample" 2> "$EV/sample.log"; echo "exit=$?" > "$EV/sample.exit"
   grep -c '^cb tid' "$EV/sample.log"                       # 1以上（経路が実行された）
   grep -c '^mw_thread_warning' "$EV/sample.log"            # 0であること
   ```
   `cb tid`が0件の場合は経路が動いていないので、warning 0件をpassにしない。`Cannot queue arguments of type '<T>'`が出た場合は`qRegisterMetaType<T>()`（Qt 5）またはQt 6での型のmeta-type登録を確認する。
8. data raceをsanitizerで確認する。TSANはinstrumentされていないlibrary内の同期を認識しないので、Qt本体とmiddlewareの両方がTSAN付きでbuildされている場合にだけ結果を判定に使う。
   ```bash
   cmake -S "$WORK/mw-sample-src" -B "$WORK/build-mw-tsan" -DCMAKE_PREFIX_PATH=<TSAN付きでbuildしたQt> -DCMAKE_CXX_FLAGS="-fsanitize=thread -g" \
     && cmake --build "$WORK/build-mw-tsan"
   timeout 300s env TSAN_OPTIONS="log_path=$EV/tsan" "$WORK/build-mw-tsan/mw-sample" 2> "$EV/tsan-run.log"; echo "exit=$?" > "$EV/tsan-run.exit"
   cat "$EV"/tsan.* 2>/dev/null | grep -c 'WARNING: ThreadSanitizer'
   ```
   Qt本体がTSAN付きでない場合、Qt内部（`QMutex`、`QAtomic*`、event dispatcher）の同期がfalse positiveの源になるので、件数で判定せず「未検証（Qtが非TSAN build）」とする。middlewareだけが非TSANの場合は、middlewareのsymbolを`race:`で列挙したsuppression file（`TSAN_OPTIONS="suppressions=<file>"`）を使い、suppressionの内容と理由を`evidence.md`に書いたうえで残りの件数が0であることを確認する。
9. 終了順序を検証する。callbackの解除→middlewareの終了→QObjectの破棄の順で終了し、10回（経験則による仮置き。userと合意して`decision-log.md`に書く）繰り返して各回の`exit=0`と`mw_thread_warning`が0件であることを確認する（`for i in $(seq 1 10); do timeout 120s "$WORK/build-mw/mw-sample" 2> "$EV/shutdown-$i.log"; echo "$i exit=$?" >> "$EV/shutdown.txt"; done`）。receiverの寿命は、この終了順序で保証する。receiverを破棄する前にmiddlewareのcallbackを解除し、実行中のcallbackが戻るまで待つ（middlewareのunregister APIが完了を待つかをdocumentationで確認し、待たない場合はbridge側のmutexとflagで待つ）。`QPointer`はthread-safeではなく、別threadでの破棄と、callback thread上での`QPointer`の確認から`invokeMethod`までの間にraceがあるため、callback threadからのreceiver保護には使わない。
10. 製品へ組み込む。sampleのbridge classをそのまま移し、製品のthread構成（`architecture/review-threading.md`）と矛盾がないか確認する。製品binaryでも測定用optionの下で`countThreadWarnings`と`MW_TIMED`を有効にし、step 3、7、9と同じ確認を行う。`QT_FATAL_WARNINGS`の使い分けは`COMMON.md`の規則に従う。

## 判定基準
- pass: callbackのthreadが実測で記録され、bridge方式が実行手順4の表のいずれかで理由付きに決まり、最小sampleと製品binaryの両方で経路が実行され（`cb tid`が1件以上）かつ`mw_thread_warning`が0件、TSANのWARNINGが0件（TSAN付きQtでの実行時。それ以外は未検証と明記）、終了10回がすべて`exit=0`。
- fail: `mw-calls.log`で`main=1`かつ10 ms以上の呼び出しがあるAPIをGUI threadから直接呼んでいる、またはcallback内で`processEvents`/`QEventLoop::exec`を呼んでいる。
- 未判定: middlewareを動かす実機やlicenseがなく、callback threadを実測できない。documentationの記述を「Strong hypothesis」として書き、実測を次の実験にする。
- 人が確認する3点:
  - （PMが確認できる点）`shutdown.txt`の終了試験10回がすべて`exit=0`で要約1行目と合い、vendorへ修正を依頼した場合に`decision-log.md`に依頼日と回答期限があるか。
  - `mw-calls.log`のawk集計で`main_over_10ms`が0でないAPIが、GUI threadから直接呼ばれていない（bridge設計の該当行がある）。
  - `sample.log`に`cb tid`が1件以上あり`mw_thread_warning`が0件で、`shutdown.txt`の10行がすべて`exit=0`。

## 証拠
- `<evidence-root>/middleware-integration/`に保存する。
- `environment.yaml`（必須）: middleware name/version、Qt version、glib dispatcherの有無、target。
- `evidence.md`（必須）: API一覧、tid実測結果、`mw-calls.log`、`strace.log`、`sample.log`、`shutdown.txt`、TSAN出力へのpath。LTTngを使った場合は`lttng-sched.txt`とblockの相手の表。
- `measurements.csv`（必須）: APIごとの呼び出し時間（`mw_call_<API名>`）。copy costやcallback頻度を測った場合はそれも書く。
- `decision-log.md`（必須）: bridge方式、ownership表、error model、終了順序。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-16、kernel 7.2.10（QEMU）、lttng-tools 2.14.3でkernel trace blockを実行）。
- `strace -o -f`で各行の先頭にpidが付く: strace 6.1 src/strace.c:835-843、:2947-2948。`-f`、`-T`: strace 6.1 strace(1)。
- LTTng: `lttng create --output`とsessionの既定の出力先（`$LTTNG_HOME/lttng-traces`）はlttng-create(1)、`--kernel`、`--syscall`、`--all`はlttng-enable-event(1)、`lttng view`が`babeltrace2`を呼ぶ点はlttng-view(1)（lttng-tools master doc/man、2026-10-15参照）。`sched_switch`の欄（`prev_comm`、`prev_tid`、`prev_state`、`next_comm`、`next_tid`）と`sched_wakeup`/`sched_waking`の欄（`comm`、`tid`）: lttng-modules include/instrumentation/events/sched.h（master、2026-10-15参照）。Yoctoの`tools-profile`が`lttng-tools`、`lttng-modules`、`babeltrace2`を入れる点: openembedded-core meta/recipes-core/packagegroups/packagegroup-core-tools-profile.bb（master、2026-10-15参照。arc、riscv32では除外）。手元での確認（2026-10-16）: kernel 7.2.10（x86_64、QEMU上で起動）、lttng-tools 2.14.3、lttng-modules git master（commit 3e65695、2026-04-21。`dmesg`に`LTTng: Loaded modules v2.17.0-pre`）、babeltrace2 2.1.2で、実行手順3のblockをrootで実行し、`lttng create`から`lttng destroy`までが上記の文言で通った。2 threadでmutexと`read`を約2秒繰り返す`mw-sample`に対して、`grep -c sched_switch`は7057、うち`prev_comm = "mw-sample"`が3485、`syscall_entry_futex`が13147件、`read`が2020件、`connect`が6件、`recvfrom`が0件、trace directoryは1.6 MBだった。rootで実行すると`lttng-sessiond`が`Warning: No tracing group detected`を出すが動作に影響しない。moduleが無いkernel（7.2.4）では`lttng enable-event --kernel`が`Kernel tracer not available`と`Kernel module loading failed`で失敗した。lttng-modules 2.14.7はkernel 7.2のsourceに対してbuildできず、masterを使った。署名鍵なしでinstallしたmoduleは`dmesg`に`module verification failed: signature and/or required key missing - tainting kernel`が出るが、`CONFIG_MODULE_SIG_FORCE`が無効なら読み込める。
- thread warningの文言（Qt 5.15 / 6.10）: children `qobject.cpp:894/892`、timer `qbasictimer.cpp:202/198`と`qobject.cpp:1767/1892`、socket notifier `qsocketnotifier.cpp:275/295`、queue arguments `qobject.cpp:112/94,122`、moveToThread `qobject.cpp:1588/1668`。

## 終了条件
- 完了: 判定基準のpassを満たし、sampleのbuild/run手順が`evidence.md`にある。
- 中断: middlewareの初期化に実機操作やcredentialが必要で承認が得られない。
- escalation: middlewareのthread modelがdocumentationと実測で食い違い、vendor情報なしに安全なbridgeを決められない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1〜3日（sampleでの実測、終了順序の10回確認、製品への組み込みを含む）、人の指示と確認 4〜8時間（bridge方式とownershipの確認）、承認待ちの暦日 1〜5日（middleware初期化に要る実機操作とcredentialの承認）。Qt本体とmiddlewareのTSAN付きbuildを用意する場合は1〜2日延びる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=bridge方式（middlewareとQtのつなぎ方）で製品へ組み込めたか、2行目=不具合の側（application／middleware／vendor SDK）の見立てと確度、3行目=終了順序やthreadの制約の回避策と、vendor SDKの修正待ちか、4行目=影響する機能と製品、5行目=残りの工数と暦日、vendor SDKの修正待ちの期限、6行目=risk上位3つ（終了時の異常、画面が止まる）、7行目=vendorへ修正を依頼するか、判断者と期限、8行目=担当、vendorの回答期限、次の報告日。
- integration sample（source、build/run手順）。
- thread/lifetime設計（callback thread、bridge方式、ownership表、終了順序）。
- 製品統合結果（warning件数、TSAN件数、終了試験回数）。

## 次のPlaybook
- 製品のthread構成と矛盾があるなら`architecture/review-threading.md`へ。bridge設計とtid実測を渡す。
- 組み込み後にUIが固まるなら`debugging/investigate-hang-or-ui-freeze.md`へ。`mw-calls.log`、`strace.log`とbridge設計を渡す。
- callback頻度が高くUIが追従しないなら`performance/performance-investigation.md`へ。`measurements.csv`を渡す。
- middlewareの配布（shared library、設定file）を含める段階で`deployment/qt-application-deployment.md`へ。`readelf`の`NEEDED`一覧を渡す。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
