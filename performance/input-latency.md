# Qtのinput latencyを調査する

## 目的
入力deviceのeventから画面反映までの遅延を、device→Qt delivery→application handler→scene graph→presentation→displayの区間ごとに同じclockで測り、支配区間を特定する。

## 前提条件
- target環境で対象applicationを実行でき、stderrを取得できる。
- 開発PCでの起動は`COMMON.md`の規則に従う。input latencyはoffscreen/vncでは対象環境の値にならないので、このPlaybookは実行手順1の確認を除き、すべてtargetで行う。開発PCでは計装とscriptの動作確認だけを行う。
- 実行手順4〜5の計装（handler、`afterSynchronizing`、`frameSwapped`で時刻を出すcode）を測定用optionの下でapplicationへ追加できる。追加できない場合は区間を分けられないので、display区間のcamera測定だけを行い、内訳を「未検証」とする。
- device区間を測るには`/dev/input/event*`を読む権限が要る。通常は`input` groupかrootであり、root権限での実行は承認を得てから行う。権限がない場合、Qt 6のlibinput touchに限り`qt.qpa.input.events`の受信logをQt受信時刻の代替にする（実行手順3）。それ以外の構成ではdevice→Qt区間を「未検証」とする。
- display区間まで測る場合は、240 fps以上のslow-motion撮影ができるcameraまたはphotodiodeを使える。使えない場合はpresentation（`frameSwapped`）までを測定範囲とし、display区間を「未検証」とする。
- 実機への入力注入（`evemu-play`等）はuserの承認を得てから行う。
- 指標とrun単位の集約値は`performance/performance-investigation.md`の実行手順2、測定環境の固定、run数の2段階、baselineの取り直し、採否の規則は`performance/measurement-harness.md`の実行手順3〜8に従う。1段目は各10 event（既定。最低5 event）で`--stage1`を付けて判定し、差が小さく`未判定`なら各30 event以上とMann-Whitney Uにする。eventは1回0.5秒程度で取れるので、最初から各30 event以上を取ってもよい。所要時間は1条件 ≈ (tap間隔0.5秒以上 × 33 event) + 起動と終了で数分だが、tapを人が行う場合はその人の時間を、camera測定（実行手順7）は撮影と映像のframe数えの時間を見積もりに含め、`decision-log.md`に書く。

## 入力
- 遅いと感じる操作（tap、drag、key）と画面。
- QPA（`QT_QPA_PLATFORM`）、入力plugin（evdev、libinput）、render loop、backend、display refresh rate。
- `performance/performance-investigation.md`からの`measurements.csv`、`compare.py`、`qsg-timing.log`があれば引き継ぐ。

## 実行手順
1. 経路ごとのtimestamp取得位置とclockを確定し、`environment.yaml`へ表で書く。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/input-latency"; mkdir -p "$EV"
   # QInputEvent::timestamp()の由来（eglfs/linuxfbのevdev、libinput plugin。「根拠（source位置）」）:
   #   evdev touch/mouse、libinputはQWindowSystemInterfaceにtimestampを渡さないので、
   #   値は QGuiApplication初期化時にstartするQt内部timerの経過ms（kernel時刻を含まない）
   ```

   | 区間 | 取得位置 | clock | 備考 |
   |---|---|---|---|
   | device | 実行手順2の自前reader（`EVIOCSCLOCKID`で`CLOCK_MONOTONIC`に設定）の`SYN_REPORT`時刻 | `CLOCK_MONOTONIC` | kernelがIRQ処理時に付けるsoftware timestamp。touch controllerの内部scan周期は含まれない。`evtest`の既定は`CLOCK_REALTIME`で、他の区間と引き算できない |
   | Qt delivery | `QInputEvent::timestamp()`（ms） | eglfs/linuxfbのevdev/libinputでは、QGuiApplication初期化からのQt内部timerの経過ms。kernel時刻を含まない。Waylandは`wl_pointer`/`wl_touch`のtime（compositor定義）、xcbはX server time | 他の区間と引き算しない。「QPAがeventをqueueに入れた時刻」の目安にのみ使う |
   | application handler | handler内の`QElapsedTimer`。絶対値は`msecsSinceReference() + nsecsElapsed()/1e6` | `CLOCK_MONOTONIC`（Linux。`QElapsedTimer::clockType()`で確認） | 基準clock。`msecsSinceReference()`はms単位なので1 ms未満の差は判別しない |
   | scene graph | `QSG_RENDER_TIMING=1`の`sync=`、`render=`、`swap=` | process内の相対値（整数ms） | 文言は5.15と6で異なり、6.5.3〜6.10.2では同じ。`performance/performance-investigation.md`の実行手順5を参照 |
   | presentation | `QQuickWindow::frameSwapped`（`Qt::DirectConnection`）で取るQElapsedTimer | `CLOCK_MONOTONIC` | swapはscanoutの完了ではない |
   | display | 外部camera / photodiode | cameraのframe番号 | 唯一end-to-endを含む。最終手段 |

   同一host上のprocess間は`CLOCK_MONOTONIC`を共有できるが、別device（camera、別machine）とのclock同期はできないので、同じ映像frameに写る物理event（LED点灯、指の接触）を基準にする。
2. device区間を測る自前readerを用意する。readerはdeviceをgrab（`EVIOCGRAB`）しないので、applicationと同時に同じdeviceを読める。
   ```bash
   cat > "$EV/evclock.c" <<'C'
   #include <fcntl.h>
   #include <linux/input.h>
   #include <stdio.h>
   #include <sys/ioctl.h>
   #include <time.h>
   #include <unistd.h>
   int main(int argc, char **argv) {
       int fd = open(argv[1], O_RDONLY), clk = CLOCK_MONOTONIC;
       if (fd < 0 || ioctl(fd, EVIOCSCLOCKID, &clk) != 0) { perror(argv[1]); return 1; }
       struct input_event e;
       while (read(fd, &e, sizeof e) == sizeof e)
           if (e.type == EV_SYN && e.code == SYN_REPORT) {
               printf("syn_report_ms %.3f\n", e.input_event_sec * 1e3 + e.input_event_usec / 1e3);
               fflush(stdout);
           }
       return 0;
   }
   C
   cc -O2 -o "$EV/evclock" "$EV/evclock.c"     # target向けにはcross compilerでbuildする
   ls -l /dev/input/by-path/ /dev/input/by-id/ 2>/dev/null
   timeout 30s "$EV/evclock" /dev/input/event<N> > "$EV/evclock-drag.log"   # 30秒間、指をdragし続ける
   awk '{t=$2} NR>1 && t-p<100 {print t-p} {p=t}' "$EV/evclock-drag.log" | sort -n \
     | awk '{a[NR]=$1} END{if (NR==0) {print "n=0 未判定"; exit} printf "n=%d report_period_p50=%.3f ms\n", NR, a[int(NR*0.5+0.5)]}'
   ```
   `/dev/input/event<N>`を読めない場合、root権限での実行は承認を得てから行う。`evtest`を使う場合も承認を得てから`timeout 30s evtest /dev/input/event<N> | grep SYN_REPORT`で絞り、その時刻は`CLOCK_REALTIME`なのでreport周期の算出だけに使う。drag中の連続する`SYN_REPORT`間隔のp50がtouch controllerのreport周期（例: 100 Hzなら10 ms）であり、この周期分（最大1周期）はsoftwareでは測れない遅延として報告に書く。
3. Qt delivery区間の扱いを決める。`QInputEvent::timestamp()`はeglfs/linuxfbではkernel時刻を含まないので、device→Qtの遅延にはしない。代わりにdevice→handler区間を、実行手順2のreaderの`syn_report_ms`と、handlerが出す`CLOCK_MONOTONIC`の時刻で測る（実行手順4）。readerを動かせない場合は、Qt 6のlibinput touchに限り次で「libinput受信→handler」区間を取る。
   ```bash
   # category "qt.qpa.input.events"の"touch down"、"touch move"、"touch up"（Qt 6.5.3〜6.10.2で同じ文言）
   # Qt 5.15のlibinputはdevice登録のlogだけでevent単位のlogを出さない（qt.qpa.input.eventsが無い）
   timeout 60s env QT_QPA_PLATFORM=eglfs QT_LOGGING_RULES="qt.qpa.input.events=true" \
     QT_MESSAGE_PATTERN="%{time process} %{category}: %{message}" "$APP" --latency-run 2> "$EV/qpa-input.log"
   grep -c 'touch down' "$EV/qpa-input.log"
   ```
   件数が0なら代替不可として「未検証」にする。`%{time process}`はprocess開始からの秒であり`CLOCK_MONOTONIC`ではないので、handler側も同じ`QT_MESSAGE_PATTERN`を通る`qDebug`で時刻を出した場合にだけ差を取る。evdev plugin、libinputのpointer/keyboard、Qt 5.15ではこの代替は使えない。
4. handler→presentationをevent単位で測る。applicationに次の計装を測定用option（例: `--latency-run`）の下で置き、1つの入力eventについて全区間の時刻を同じ行またはevent番号付きの行で出す。
   ```cpp
   // 測定用。production buildでは無効にする。clkはmain()の先頭でclk.start()する
   static QElapsedTimer clk;
   static std::atomic<int> inputSeq{0}, syncedSeq{0};
   static std::atomic<qint64> inputNs{0};
   static int reportedSeq = 0;                      // render threadだけが触る
   static double monoMs() { return clk.msecsSinceReference() + clk.nsecsElapsed() / 1e6; }
   // 入力handler（mousePressEvent、touchEvent、QMLのonPressedから呼ぶC++関数）の先頭:
   //   inputNs = clk.nsecsElapsed(); int s = ++inputSeq; fprintf(stderr, "handler %d %.3f\n", s, monoMs());
   // afterSynchronizingはrender threadでGUI threadがblockされている間に呼ばれるので、ここでcounterをsnapshotする
   QObject::connect(window, &QQuickWindow::afterSynchronizing, window,
                    [] { syncedSeq = inputSeq.load(); }, Qt::DirectConnection);
   QObject::connect(window, &QQuickWindow::frameSwapped, window, [] {
       const int s = syncedSeq.load();
       if (s > reportedSeq) {
           reportedSeq = s;
           fprintf(stderr, "swap %d %.3f input_to_swap %.3f\n", s, monoMs(), (clk.nsecsElapsed() - inputNs.load()) / 1e6);
       }
   }, Qt::DirectConnection);
   ```
   tapは500 ms以上の間隔で行い、1回のsyncに複数の入力が入らないようにする。readerとapplicationを同時に動かし、1回のtapの最初の`SYN_REPORT`（直前の`SYN_REPORT`から200 ms以上空いたもの。500 msのtap間隔より短く、1回のtap中のreport周期より十分長い値として置いた）をN番目の`handler`行と対応付け、event単位の表`events.csv`（`event,device_ms,handler_ms,swap_ms`）を作る。
   ```bash
   timeout 120s "$EV/evclock" /dev/input/event<N> > "$EV/evclock-baseline.log" & RPID=$!
   timeout 90s env QSG_RENDER_TIMING=1 "$APP" --latency-run 2> "$EV/latency-baseline.log"; echo "exit=$?" > "$EV/latency-baseline.exit"
   kill "$RPID" 2>/dev/null; wait "$RPID" 2>/dev/null
   awk '{t=$2} NR==1 || t-p>=200 {print t} {p=t}' "$EV/evclock-baseline.log" > "$EV/down-baseline.txt"
   grep '^handler ' "$EV/latency-baseline.log" | awk '{print $2, $3}' > "$EV/handler-baseline.txt"
   grep '^swap ' "$EV/latency-baseline.log" | awk '{print $2, $3}' > "$EV/swap-baseline.txt"
   paste -d' ' "$EV/down-baseline.txt" "$EV/handler-baseline.txt" \
     | awk 'NR==FNR{sw[$1]=$2; next} {printf "%d,%.3f,%.3f,%s\n", $2, $1, $3, ($2 in sw ? sw[$2] : "")}' "$EV/swap-baseline.txt" - \
     | sed '1i event,device_ms,handler_ms,swap_ms' > "$EV/events-baseline.csv"
   awk -F, 'NR>1 && $4!=""{n++} END{print "events with swap:", n+0}' "$EV/events-baseline.csv"
   ```
   `down-baseline.txt`と`handler-baseline.txt`の行数が一致しない場合は対応付けが崩れているので、その試行を捨てて再測定する。最初の3 eventを`condition=warmup`、続く30 event以上を`condition=baseline`とし、各eventの`device_to_handler`（`handler_ms - device_ms`）、`handler_to_swap`（`swap_ms - handler_ms`）、`input_to_swap`（`swap_ms - device_ms`）を`measurements.csv`へ`stat=raw`で書く。1 run = 1回のtapなので、raw値をそのままrun値として使う。`QSG_RENDER_TIMING`の`sync=`、`render=`、`swap=`は同じ時刻帯の行を読み、handler→sync待ち、render、swap待ちの内訳の参考にする。`sync=`には`beginFrame()`の待ちが入るので（`performance/performance-investigation.md`の実行手順5）、`sync=`が大きいことだけをsync処理の遅れとせず、step 5の`QSG_NO_VSYNC=1`のrunで`sync=`が縮むかを見てvsync待ちと区別する。
5. render loopとvsyncの影響を分離する。各設定で実行手順4と同じ測定を行い、`condition`を設定名にする。tearingを許容する設定はproductionに入れず、測定のための実験としてのみ使う。
   ```bash
   timeout 90s env QSG_RENDER_LOOP=basic "$APP" --latency-run 2> "$EV/latency-basic.log"          # Qt 5、Qt 6共通
   timeout 90s env QSG_RENDER_LOOP=threaded "$APP" --latency-run 2> "$EV/latency-threaded.log"
   # QSG_NO_VSYNC=1はQt 6.4以降（performance/performance-investigation.mdの実行手順5）。Qt 6.0〜6.3とQt 5.15は、
   # 測定用optionとしてQSurfaceFormat::setSwapInterval(0)を使う
   timeout 90s env QSG_NO_VSYNC=1 "$APP" --latency-run 2> "$EV/latency-novsync.log"
   # EGLを使うQPA（eglfs等）: QT_QPA_EGLFS_SWAPINTERVALは共通のQEGLPlatformContextが読む
   timeout 90s env QT_QPA_EGLFS_SWAPINTERVAL=0 "$APP" --latency-run 2> "$EV/latency-swapinterval0.log"
   timeout 90s env vblank_mode=0 "$APP" --latency-run 2> "$EV/latency-novsync-mesa.log"     # Mesa（xcb/wayland上のGL）のみ
   ```
   applicationのcodeで変える場合は`QSurfaceFormat::setSwapInterval(0)`を`QSurfaceFormat::setDefaultFormat()`で window作成前に設定する。vsync有効時、presentationはrefresh周期（60 Hzで16.7 ms）に量子化され、入力の到着位相によって0〜1周期の待ちが加わる。swap intervalを0にして`input_to_swap`のp50が1周期分減るなら、vsync待ちが支配区間。render loopによる差は、vsyncの位相、backendの`beginFrame()`の挙動、animation driverに依存するので量を仮定せず、`basic`と`threaded`で測った`input_to_swap`の差をそのまま`decision-log.md`へ書く。各runで`QSG_INFO=1`の`basic render loop`/`threaded render loop`の行が設定どおりであることを確認し、どちらも出ない（software adaptation）場合はrender loopの比較を対象外とする。
6. compositor区間を取る（Wayland）。
   ```bash
   timeout 60s env WAYLAND_DEBUG=1 "$APP" --latency-run 2> "$EV/wayland.log"
   grep -E 'wl_surface@[0-9]+\.commit|wl_callback@[0-9]+\.done' "$EV/wayland.log" | head -20
   ```
   `[<ms>] -> wl_surface@N.commit()`から`[<ms>] wl_callback@N.done(<compositor ms>)`までが、compositorが次のrepaintに取り込むまでの待ち時間。`[<ms>]`はlibwayland-clientが出すprocess側の時刻、`done`の引数はcompositorが付けた時刻で、clock baseが異なるので引き算しない。Qt Wayland clientは`wp_presentation`を要求しない。正確なpresentation時刻が必要な場合は、`QNativeInterface::QWaylandApplication::display()`で得た`wl_display`から`wp_presentation_feedback`を要求する測定用codeがapplication側に必要であり、その追加はuserの承認を得てから行う。westonで実行している場合は`weston --debug`で起動し、`weston-debug --list`で利用できるscopeを確認したうえで、表示されたscopeのみを使う。
7. display区間を測る（最終手段）。cameraでtouch面（またはLED付きのtrigger）と画面を同じframeに収め、240 fpsで撮影する。接触またはLED点灯のframeから画面変化のframeまでのframe数×（1000/fps）msをend-to-end latencyとし、同じ操作を30回以上撮って`metric=input_to_photon`で保存する（30回は`COMMON-QT.md`の「修正の採否の2段階」の2段目の数。変更前後の分布が重ならず中央値の比が10倍以上なら、1段目として各10回で判定してよい）。分解能（240 fpsで4.2 ms）を`decision-log.md`へ書く。panelの応答時間とscanout位置（画面上部と下部で最大1周期差）はこの値に含まれ、softwareでは分解できない。
8. 区間の内訳をまとめ、支配区間を決める。区間の比較はevent単位で行い、別々のrunから取ったpercentileを足し合わせない。`events-baseline.csv`の各eventで`device_to_handler + handler_to_swap = input_to_swap`となることを確認し、区間ごとのp50/p95と、`input_to_swap`に占める各区間の割合のp50を出す。step 7の`input_to_photon`のp50と`input_to_swap`のp50の差を「未計測区間（touch controller、compositor、panel、scanout）」として報告する。
9. 支配区間に応じて変更を決める。handler処理→`performance/qml-performance.md`。render→`performance/rendering-performance.md`。compositor→`embedded/wayland-debugging.md`。device周期→driver/firmware設定でありuserへ報告する。vsync待ち→設定（render loop、swap interval）のtrade-offを`decision-log.md`に書き、userの判断を得る。
10. 変更を1つずつ適用し、再測定する。変更ごとに実行手順4と同じ手順でwarm-up 3 eventを`condition=warmup`で捨て、1段目は10 event以上、2段目は30 event以上を`condition=after-<変更名>`で`measurements.csv`へ追記する。`performance/measurement-harness.md`の実行手順3で置く`compare.py`で`python3 -I "$EV/compare.py" "$EV/measurements.csv" input_to_swap raw <baseline名> after-<変更名> --k <試行した変更の数>`を実行し（1段目は`--stage1`を付ける）、`未判定`（差が小さい）なら各30 event以上に増やして判定し直し、`採用可`以外の変更は戻す。採用した変更を残して次の変更を測るときは、同手順6のとおりbaselineを取り直す（`baseline-2`等）。render loopやswap intervalの変更は`frame_time`も変えるので、同手順7の`frame headroom`の比較でframe間隔が`悪化`しないことも確かめる。

## 判定基準
- pass: `input_to_swap`がbaselineとafterで1段目は各5 event以上（既定10）、2段目は各30 event以上`measurements.csv`にあり、区間ごとのclockと取得位置が`environment.yaml`に表で書かれ、支配区間がevent単位の内訳の数値で特定され、採用した変更に`compare.py`の`採用可`の出力がある。
- fail: clock baseの異なるtimestamp同士（`QInputEvent::timestamp()`とkernel時刻、`evtest`の`CLOCK_REALTIME`と`QElapsedTimer`、`%{time process}`と`CLOCK_MONOTONIC`）を引き算して遅延としている、別runのpercentileを足して内訳としている、または平均値だけで判断している。
- 未判定: display区間を測る手段がなく、userの体感がpresentation以後の区間に起因する可能性を排除できない。その場合はpresentationまでの内訳を報告し、display区間を「未検証」とする。device readerも`qt.qpa.input.events`も使えない構成では、device→handler区間を「未検証」とする。
- 人が確認する3点:
  - `environment.yaml`の区間ごとのclock表: 引き算した2つの時刻が同じclock（`CLOCK_MONOTONIC`）である。
  - （PMが確認できる点）要約1行目の修正前後の遅延と測定回数が`decision-log.md`の`compare.py`の出力と同じで、目標値に合意した人と日付が`decision-log.md`にあるか。
  - `decision-log.md`の`compare.py`の出力: 採用した変更の`input_to_swap`の行が`採用可`で、未計測区間（touch controller、compositor、panel）が書かれている。

## 証拠
- `<evidence-root>/input-latency/`に保存する。
- `environment.yaml`（必須）: QPA、入力plugin、render loop、backend、refresh rate、swap interval、入力device名とreport周期、区間ごとのclock表。
- `measurements.csv`（必須）: `device_to_handler`、`handler_to_swap`、`input_to_swap`、`input_to_photon`のevent単位の値。
- `evidence.md`（必須）: `evclock.c`、`evclock-*.log`、`events-*.csv`、`qpa-input.log`、`latency-*.log`、`wayland.log`、camera映像へのpath。
- `decision-log.md`（必須）: 支配区間、vsync/render loopのtrade-off、未計測区間、試した変更の数、`compare.py`の出力。

### 根拠（source位置）
- 検証状況: source照合済み。
判定に使う文言だけに行番号を付け、それ以外はtagとfile、関数名で示す。
- `QInputEvent::timestamp()`の由来: evdev touchはqtbase src/platformsupport/input/evdevtouch/qevdevtouchhandler.cpp `QEvdevTouchScreenData::reportPoints()`と`QEvdevTouchScreenHandlerThread::filterAndSendTouchPoints()`、evdev mouseはevdevmouse/qevdevmousemanager.cpp `QEvdevMouseManager::handleMouseEvent()`、libinputはlibinput/qlibinputpointer.cppとqlibinputtouch.cpp `QLibInputTouch::processTouchFrame()`（v5.15.19、v6.10.2）。どれもtimestampを渡さず、src/gui/kernel/qwindowsysteminterface.cppの`handleMouseEvent()`等が`QWindowSystemInterfacePrivate::eventTime.elapsed()`を使う。`eventTime`の開始はsrc/gui/kernel/qguiapplication.cpp `QGuiApplicationPrivate::init()`。
- `qt.qpa.input.events`: qtbase src/platformsupport/input/libinput/qlibinputtouch.cppのcategory定義。"touch down"、"touch move"、"touch up": 同file v6.8.3〜v6.10.2:146、166、183、v6.5.3:117、137、154。v5.15.19はdevice登録のlog（同:98）だけ。
- `QT_QPA_EGLFS_SWAPINTERVAL`: qtbase src/gui/opengl/platform/egl/qeglplatformcontext.cpp `QEGLPlatformContext::makeCurrent()`（v6.10.2）、v5.15.19 src/platformsupport/eglconvenience/qeglplatformcontext.cpp。`QSG_NO_VSYNC`: `performance/performance-investigation.md`の「根拠（source位置）」。render loopの文言: 同じ。
- `wp_presentation`: v6.10.2のqtwaylandではcompositor側（src/compositor/extensions/qwaylandpresentationtime.cpp）だけが実装し、client側（src/client、src/plugins）には参照が無い。`QNativeInterface::QWaylandApplication::display()`: v6.10.2 qtbase src/gui/kernel/qguiapplication_platform.h。

## 終了条件
- 完了: 判定基準のpassを満たし、未計測区間が明示されている。
- 中断: `/dev/input`の読み取り権限も入力注入の承認も得られず、同じ操作を再現できない。
- escalation: touch controllerのfirmware、panelの応答、compositorの内部schedulingが支配区間で、vendor情報なしに改善できない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜12時間（1条件の測定は数分。render loop別と変更ごとの再測定を含む）、人の指示と確認 1〜4時間（tapを人が行う場合とcamera測定は、その人の時間を加える）、承認待ちの暦日 0〜2日（`/dev/input`の読み取り権限と入力注入の承認）。camera測定（実行手順7）を行うかどうかで、撮影とframe数えの時間が加わり大きく変わる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=目標の遅延（例: 100 ms）に達したか、修正前後の値、2行目=支配区間（入力device／Qtへの配送／applicationの処理／描画／表示）の見立てと確度、測っていない区間、3行目=暫定策（設定変更で改善するか）、4行目=影響する画面と操作、見た目の変化、5行目=残る改善の工数と暦日、6行目=risk上位3つ（副作用: CPU負荷、消費電力、見た目を含む）、7行目=採用するか戻すか、目標値の合意者、判断者と期限、8行目=担当と次の報告日。
- latency breakdown表（区間、clock、event数、p50、p95、`input_to_swap`に占める割合のp50）。
- 支配区間と根拠。
- 未計測区間と、それを測るのに必要な手段。
- 採用/却下した変更と`compare.py`の出力。

## 次のPlaybook
- handler処理が支配区間なら`performance/qml-performance.md`へ。`events-*.csv`と`latency-*.log`を渡す。
- render / swapが支配区間なら`performance/rendering-performance.md`へ。render loop比較の数値を渡す。
- compositor区間が支配なら`embedded/wayland-debugging.md`へ。`wayland.log`を渡す。
- eglfsでvsync/swap intervalの挙動が不明なら`embedded/eglfs-debugging.md`へ。`latency-swapinterval0.log`を渡す。
- Qtのevent delivery内部に遅延があると疑われる: `debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合は`debugging/investigate-qt-framework-bug.md`へ。このPlaybookでの条件は、`architecture/review-qml-cpp-boundary.md`の該当stepを通したこと、Qt標準のItemだけの最小QMLで再現することである。version条件は、同じLTS系列の最新patch release（商用を含む）で再現すること。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。`events-*.csv`、`qpa-input.log`、`QSG_NO_VSYNC=1`との比較、再現手順を渡す。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
