# QtでHMI concept prototypeを作る

## 目的
information hierarchy、interaction flow、技術実現性を確認できる実行可能なHMI prototypeを作り、normal/degraded/error stateとtarget class hardwareでのframe時間を証拠付きで示す。

## 前提条件
- 対象Qt version（5.15または6.x）の開発PC環境がある。
- target class hardware（同等のSoC、display、OS）がある。なければ開発PCで測り、target未検証と報告する。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるstepは6（frame時間）である。開発PCのoffscreen/vncで得た`warning_latency`とframe時間はsoftware adaptation（`GLOSSARY.md`）の値なので、target未検証として扱う。
- 手順6のframe時間は、`performance/measurement-harness.md`（計装、`measure.sh`、`compare.py`、環境の固定、run数）で測る。prototypeには、そのPlaybookの実行手順1の計装と、simulated dataを一定時間流して自分で終了する測定用option（`--perf-run`）を入れる。操作をcodeから駆動する方法は`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従う。
- backendが未完成でもよい。simulated dataで代替する。
- prototypeは`$SCRATCH/proto`に作り、build directoryは`$SCRATCH/build-proto`にする。既存製品repositoryの中にprototypeを置く場合は、置き場所を示してuserの承認を得てから作る。

## 入力
- 主要state（normal/degraded/error）、user task、入力手段（touch、hardware key、rotary）、critical warningの一覧。
- data update rate（Hz）、display（解像度、DPI、向き、refresh rate）、hardware制約（CPU/GPU、memory、QPA）。
- 性能要件（frame rate、warning表示までの許容時間）。未指定なら60 Hz（1 frame 16.7 ms）と200 msを置く。どちらも経験則による仮置きなので、userと合意して`decision-log.md`に書く。
- 既存のdesign asset（`design/figma-to-qml.md`を先に実行した場合は`component-plan.md`）。

## 実行手順
1. 証拠の出力先を初期化し、要件を`requirements.md`に表で書く。列は`項目,値,出典（user/推定）`とし、推定値は「推定」と明記する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/hmi-concept-prototype"; mkdir -p "$EV"
   SCRATCH="${SCRATCH:?}"; PROTO="$SCRATCH/proto"; BUILD="$SCRATCH/build-proto"; mkdir -p "$PROTO"
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   ```
2. projectの骨格を作り、buildできることを確認する。
   Qt 6:
   ```bash
   set -o pipefail
   cmake -S "$PROTO" -B "$BUILD" -DCMAKE_PREFIX_PATH=<Qt prefix> 2>&1 | tee "$EV/configure.log"
   cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build.log"
   ```
   `qt_add_executable`と`qt_add_qml_module(URI Proto VERSION 1.0 QML_FILES ...)`を使う。
   Qt 5.15（shadow build）:
   ```bash
   set -o pipefail
   mkdir -p "$BUILD" && (cd "$BUILD" && qmake "$PROTO/proto.pro" && make -j"$(nproc)") 2>&1 | tee "$EV/build.log"
   ```
   QML fileは`.qrc`に入れ、`import QtQuick 2.15`のようにversion付きでimportする。
3. simulated dataを作る。C++で`DataSource`（`Q_PROPERTY`と`NOTIFY` signal）を定義し、`QTimer`で要求されたupdate rateの値を生成する。QMLは`DataSource`のpropertyだけを参照し、simulated実装の型名を直接書かない。
   ```bash
   find "$PROTO" -name '*.qml' | wc -l            # QML fileが1件以上あることを先に確認する
   grep -rn --include='*.qml' -E 'Simulated|Fake|Mock' "$PROTO"
   ```
   1行目が1以上で、2行目の出力が0行であることを確認する。1行目が0ならQMLが無いので未判定とする。
4. stateを実装する。normal/degraded/errorをQMLの`states`と`State`で切り替えるか、state数が多ければstate machineを使う。
   - Qt 5.15: QMLから使う場合は`import QtQml.StateMachine 1.15`（qtdeclarativeに同梱）。C++の場合は`QtCore`の`QStateMachine`。
   - Qt 6: `find_package(Qt6 COMPONENTS StateMachine)`と、QMLでは`import QtQml.StateMachine`（Qt SCXML moduleに移動）。
   開発中の切り替え用に、hardware keyの代わりとなるkey（例: F1/F2/F3）を`Keys.onPressed`で割り当て、`requirements.md`に書く。
5. critical warningの表示時間を測る。測るのは、警告eventを発生させた時刻から、警告Itemの`visible`が`true`になった後の最初の`QQuickWindow::frameSwapped`までである。`visible`の変化時刻だけでは描画とswapの時間が抜け、過小評価になる。prototypeの`main.cpp`へ次のprobeを入れる。
   ```cpp
   // visible変更後のsyncを通過したframeのswapだけを数える（threaded render loopで前のframeを拾わないため）。
   static QElapsedTimer g_clock;                 // main()でg_clock.start()する
   static std::atomic<qint64> g_eventNs{-1};
   static std::atomic<int> g_stage{0};           // 0: idle, 1: visible set, 2: synced
   void markWarningEvent() { g_eventNs = g_clock.nsecsElapsed(); }   // DataSourceが警告を出す箇所で呼ぶ
   void installWarningLatencyProbe(QQuickWindow *w, QQuickItem *warning)
   {
       QObject::connect(warning, &QQuickItem::visibleChanged, warning, [warning] {
           if (warning->isVisible() && g_eventNs >= 0) g_stage = 1;
       });
       QObject::connect(w, &QQuickWindow::afterSynchronizing, w, [] {
           int one = 1; g_stage.compare_exchange_strong(one, 2);
       }, Qt::DirectConnection);
       QObject::connect(w, &QQuickWindow::frameSwapped, w, [] {
           int two = 2;
           if (g_stage.compare_exchange_strong(two, 0)) {
               const qint64 ns = g_clock.nsecsElapsed() - g_eventNs.exchange(-1);
               std::fprintf(stderr, "warning_latency_ms=%.3f\n", ns / 1e6);
           }
       }, Qt::DirectConnection);
   }
   // 実行確認: Qt 6.10.2 gcc_64、xcb、10回の表示で warning_latency_ms=9.848, 2.463, ... が出力された。
   ```
   開発PCでは`QT_QPA_PLATFORM=offscreen timeout 60s "$BUILD/proto" 2> "$EV/warning-latency.log"`で実行する（offscreenでも`frameSwapped`が出て`warning_latency_ms=`が出力されることを6.10.2で確認した）。画面を見ながら操作する場合は`QT_QPA_PLATFORM=vnc:size=<W>x<H>:port=5901`にし、userがVNC viewerで操作する。
   警告Itemには`objectName`を付け、`findChild<QQuickItem *>`で取得する。各警告を30回以上（`COMMON-QT.md`の「修正の採否の2段階」の2段目のrun数にそろえる）発生させ、出力の`warning_latency_ms=`を`measurements.csv`へraw sampleとして書く（`metric=warning_latency,unit=ms,stat=raw`）。p95は30 sample以上のときだけ計算する。`frameSwapped`はswapの完了で、compositorを経由した実表示までの時間は含まない。実表示まで要る場合はcameraや光sensorでの測定をescalationする。
6. target class hardwareでframe時間を測る。target上でtargetのQPA（eglfs等）を使い、開発PCのoffscreen/vncの値は判定に使わない。測定の手順は`performance/measurement-harness.md`に従い、このPlaybookに固有なのは次の3点である。
   - `--perf-run`は、critical warningを含む代表画面を表示し、simulated dataを要件のupdate rateで流しながら`perfTargetAnimation`を一定時間動かして終了する。
   - update rateは要件の値と、その2倍の2条件で測り、`condition`を`<rate>Hz`にする。
   - pass条件はframeSwapped間隔（`frame_time`のraw）のp95 ≤ 1.5×refresh間隔、かつ`run_over15`のrun中央値が0である（判定基準）。
   ```bash
   # target上で実行する。QT_QPA_PLATFORMはtargetの既定に任せる。
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/hmi-concept-prototype"; mkdir -p "$EV"
   export EVIDENCE_ROOT PLAYBOOK_NAME=hmi-concept-prototype APP="${BUILD:?}/proto"
   # measure.shは、performance/measurement-harness.mdの実行手順2のheredocを、EVをこのdirectoryにして実行して置く。
   test -x "$EV/measure.sh" || echo "measure.sh無し: measurement-harnessの実行手順2を先に実行する"
   [ -f "$EV/measurements.csv" ] || echo 'metric,unit,run,value,condition,stat,timestamp' > "$EV/measurements.csv"
   RATE=<rate>   # 要件のupdate rate（Hz）。2倍の値でも同じblockを実行する
   # run数とwarm-upはmeasurement-harnessの実行手順5に従う（ここでは30 runの例）。
   for i in $(seq 1 30); do PROTO_RATE_HZ=$RATE "$EV/measure.sh" frame_time "$i" "${RATE}Hz" || echo "${RATE}Hz run $i rc=$?" >> "$EV/run-failures.txt"; done
   hz=$(awk '$1=="refresh_hz"{print $2; exit}' "$EV/raw/frame_time-${RATE}Hz-1.log")
   awk -F, -v c="${RATE}Hz" '$1=="frame_time" && $5==c && $6=="raw"{print $4}' "$EV/measurements.csv" | sort -n \
     | awk -v hz="$hz" '{a[NR]=$1} END{if(NR<60||hz+0<=0){print "n="NR" hz="hz": 未判定"; exit 1} printf "raw n=%d p95=%s limit(1.5x)=%.3f\n", NR, a[int(NR*0.95+0.5)], 1.5*1000/hz}' | tee "$EV/frame-summary-${RATE}Hz.txt"
   awk -F, -v c="${RATE}Hz" '$1=="frame_time" && $5==c && $6=="run_over15"{print $4}' "$EV/measurements.csv" | sort -n \
     | awk '{a[NR]=$1} END{if(NR==0){print "run_over15 n=0: 未判定"; exit 1} printf "run_over15 runs=%d median=%s max=%s\n", NR, a[int(NR*0.5+0.5)], a[NR]}' | tee -a "$EV/frame-summary-${RATE}Hz.txt"
   ```
   `PROTO_RATE_HZ`はprototypeの`DataSource`がupdate rateを読む環境変数の例で、名前はprototypeに合わせる。`refresh_hz`が0（screenがrefresh rateを報告しない）なら、displayの仕様値をuserに確認して`decision-log.md`に書き、その値で`limit`を計算する。
   条件を満たさない場合は、`performance/performance-investigation.md`の実行手順5（`QSG_RENDER_TIMING`の段階logと`QSG_NO_VSYNC=1`のrunの比較）を、`EV`をこのdirectoryにし、比較結果を`sync-vsync-compare-${RATE}Hz.txt`として保存して実行する。`sync+render`はswapとGPUの実行時間を含まないので、分類にだけ使う。分類はその実行手順5の表に従い、`sync-vsync-compare-${RATE}Hz.txt`の2行と判断を平易に書いた1段落を`decision-log.md`に貼る。`QSG_INFO=1`の出力でbackendとQPAを`environment.yaml`に記録する。
7. 各user taskをprototype上で実行し、画面遷移の列（state、画面、入力）を`flows.md`に書く。遷移できないtaskは「未実装」と書く。
8. stakeholderとのreviewで出た判断と未決定事項を`decision-log.md`に書く。

## 判定基準
- pass: normal/degraded/errorの3 stateが切り替わり、`flows.md`の全user taskに遷移列がある。
- pass: 全critical warningの`warning_latency`が30 sample以上あり、p95が要件以下である。
- pass: target class hardwareで、要求update rateの`frame-summary-<rate>Hz.txt`が、frameSwapped間隔（`frame_time`のraw）のp95 ≤ 1.5×refresh間隔、かつ`run_over15`のrun中央値が0である。1.5倍は`GLOSSARY.md`の`run_over15`の定義に合わせた値、中央値0は経験則による仮置きで、userと合意して`decision-log.md`に書く。`sync+render`はpass/failに使わず、分類にだけ使う。
- fail: いずれかのstateが実装されていない、またはwarningが表示されない（`warning_latency_ms=`が出ない）caseがある。
- fail: `warning_latency` p95が要件を超える。
- fail: target class hardwareで上のframe時間の条件を満たさない。p95がrefresh間隔の2倍以下なら最適化の対象として、手順6の分類に従い`performance/rendering-performance.md`または`performance/qml-performance.md`へ移る。2倍を超える場合はescalationする（2倍は経験則による仮置き。userと合意して`decision-log.md`に書く）。
- 未判定: target class hardwareがない。開発PC（offscreen/vnc、software backend）の値で報告し、hardware未検証と書く。
- 未判定: frame時間のsampleが60未満、`run_over15`の行が無い、またはwarning latencyのsampleが30未満。
- 人が確認する3点:
  - `frame-summary-<rate>Hz.txt`の`p95`が`limit(1.5x)`以下で、`run_over15`の`median`が0か。
  - `measurements.csv`の`warning_latency`のraw行が警告ごとに30行以上あり、`decision-log.md`のp95が要件以下か。
  - （PMが確認できる点）要約1行目の数値（警告が出るまでの時間、描画の遅れ）と測定回数が`decision-log.md`の値と同じか。通常、機能低下、異常の各状態を画面で確かめた人の名前と日付が`decision-log.md`にあるか。

## 証拠
- `<evidence-root>/hmi-concept-prototype/environment.yaml`: Qt version、QPA、backend、hardware、display、refresh rate。
- `evidence.md`: build command、実行command、分類で取った段階logへのpath、screenshot、prototypeのsource path。
- `measurements.csv`: `warning_latency`のraw sample、`frame_time`のraw、`run_p95`、`run_over15`（`condition=<rate>Hz`）。
- `decision-log.md`: 推定した要件、整数msの分解能、review結果、未決定事項。
- `requirements.md`、`flows.md`、`raw/`、`frame-summary-*.txt`、`sync-vsync-compare-*.txt`（分類を行った場合）、`build.log`。
- 必須: `environment.yaml`、`evidence.md`、`measurements.csv`、`decision-log.md`、`requirements.md`、`flows.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
判定に使うlog・warningの文言だけをfile:lineで書き、それ以外はfile名と関数名で書く。frame時間の計装と段階logの文言の根拠は、`performance/measurement-harness.md`と`performance/performance-investigation.md`にある。
- `warning_latency_ms=`はこのPlaybookのprobeが出す文言で、Qtの文言ではない。
- `vnc`の`port=`と`size=`: 6.10.2 qtbase/src/plugins/platforms/vnc/qvncintegration.cppの`QVncIntegration::QVncIntegration()`と、qvncscreen.cppの`QVncScreen::initialize()`。
- `QtQml.StateMachine`: 5.15.19 qtdeclarative/src/imports/statemachine/qmldir、6.10.2 qtscxml/src/statemachineqml/CMakeLists.txt。
- `QQuickWindow::frameSwapped`と`QQuickWindow::afterSynchronizing`: 5.15.19と6.10.2のqtdeclarative/src/quick/items/qquickwindow.h。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 要件のうちstate一覧とdisplay仕様がuserから得られない。
- 中断: target class hardwareでQt applicationが起動しない。`embedded/bring-up-new-board.md`へ移る。
- escalation: frameSwapped間隔のp95がrefresh間隔の2倍を超え、design変更（effect削減、更新頻度の低減）にproduct側の判断を要する。
- escalation: 機能安全上の要件（warningの保証時間等）に責任を伴うreviewが必要、または実表示までの時間の測定が必要。安全に関わる表示を分離する方式（例: Qt Safe Renderer。Qt for Device Creation Enterpriseで提供。`GLOSSARY.md`の「商用のみのtool・module」）を使うか、他の方式にするかは安全担当者が決める。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜10時間（警告ごと30回以上の測定とframe測定を含む）、人の指示と確認 2〜4時間、承認待ちの暦日 1〜3日（conceptの確認待ち）。作る画面と警告の種類の数に比例して延びる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=prototypeで情報の優先順位と操作の流れを確かめられたか、目標の描画速度と警告表示の速さに達したか、2行目=prototypeが証明しないこと（量産品質、作っていない状態や画面）、3行目=本番との環境差（試した機器が量産機と同等か）、4行目=製品開発へ引き継げる部分と作り直す部分、5行目=製品化の工数の概算と暦日、外部費用の要否、6行目=risk上位3つ（性能不足、仕様の手戻り、機器の制約）、7行目=このconceptで製品開発へ進むか、判断者と期限、8行目=担当と次の報告日。
- 実行可能HMI prototype（`$SCRATCH/proto`のsource path、build command、起動command）。
- 前提と検証結果（`requirements.md`の推定項目、`measurements.csv`の要約、未検証項目）。

## 次のPlaybook
- 実装に進む場合は`design/figma-to-qml.md`へ。`requirements.md`とprototypeのcomponentを引き継ぐ。
- frame時間の条件を満たさない場合は、手順6の分類に従い`performance/rendering-performance.md`（render、sync、GPU）か`performance/qml-performance.md`（polish、animations）へ。`measurements.csv`、`measure.sh`、`sync-vsync-compare-*.txt`と、performance-investigationの実行手順5の段階logを引き継ぐ。
- target hardwareでQtが起動しない場合は`embedded/bring-up-new-board.md`へ。`environment.yaml`を引き継ぐ。
- 実現性の判断自体が目的なら`consulting/feasibility-poc.md`へ。`decision-log.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
