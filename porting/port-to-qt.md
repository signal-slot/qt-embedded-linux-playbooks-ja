# 他frameworkのapplicationをQtへ移植する

## 目的
既存framework（GTK、wxWidgets、MFC、Java Swing、Web等）のapplicationを、既存behaviorとassetを保ちながらQtへ段階移行するために、porting map、vertical slice、behavior比較testを作る。

## 前提条件
- 現行applicationのsourceをbuildし、実行できる。実行できない場合はbehavior比較ができないので、その事実を記録し、仕様書とscreenshotを比較基準にする。
- 開発PCでの起動は`COMMON.md`の規則に従う。offscreenかvncを使い、`timeout`を付ける。
- target Qt version（Qt 5.15またはQt 6）が決まっている。未決定なら`consulting/technical-discovery.md`で決める。
- 現行applicationの出力（file、画面）を取得できる。

## 入力
- 現行frameworkとversion、対象platform。
- 移植範囲（全機能か一部か）、保つべきbehavior（互換file形式、shortcut、操作手順）。
- userが最初に必要とするworkflow。

## 実行手順
1. 現行applicationを棚卸しし、`evidence.md`へ件数と一覧を書く。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/port-to-qt"; mkdir -p "$EV"
   cloc --by-file-by-lang "$SRC/src"/ | tail -30          # --by-file-by-lang はfile別と言語別の両方を出す
   grep -rlE '#include <(gtk/|wx/|afx|juce|SDL|GL/glut)' --include=*.cpp --include=*.h --include=*.c "$SRC/src"/ | wc -l
   grep -rhoE '\b(gtk_[a-z_]+|wx[A-Z][A-Za-z]+|C(Dialog|Wnd|View|Frame)[A-Za-z]*)\b' --include=*.cpp --include=*.h "$SRC/src"/ | sort | uniq -c | sort -rn | head -40
   grep -rnE '\b(pthread_create|std::thread|CreateThread|g_thread_new|wxThread)\b' --include=*.cpp "$SRC/src"/ | wc -l
   grep -rnE '\b(fopen|ifstream|ofstream|sqlite3_open|socket\(|curl_easy)' --include=*.cpp "$SRC/src"/ | wc -l
   ```
   UI（screen/dialog一覧）、data model、thread、I/O（file、DB、network）、graphics（独自描画、OpenGL）、platform integration（tray、notification、file association）の6分類で数を出す。framework headerをincludeするfileの割合がframework couplingの指標になる。
2. assetを棚卸しする。画像、icon、font、翻訳、設定fileの形式と数を記録する。
   ```bash
   find "$SRC/assets" -type f | sed -E 's/.*\.//' | sort | uniq -c | sort -rn
   ```
   Qt側ではresource（`qt_add_resources`、Qt 5は`.qrc`）、翻訳は`.ts`/`.qm`（`lupdate`/`lrelease`。Qt 6.2以降はCMakeの`qt_add_translations`）へ対応付ける。既存の翻訳fileが`.po`等なら`lconvert -i app.po -o app.ts`で変換できることを1 fileで確認する。
3. porting mapを作る。`decision-log.md`に表で書く。

   | 現行framework | Qt対応 | 判断 |
   |---|---|---|
   | widget tree（dialog、menu、toolbar） | Qt Widgets（既存のdesktop UIを保つ場合）またはQt Quick（touch/HMI、再設計する場合） | どちらを選ぶかは`decision-log.md`に理由を書く |
   | event handler / signal | signal/slot、`QEvent` | handlerごとに1対1で対応付ける |
   | data model（list/tree） | `QAbstractItemModel`派生（`QAbstractListModel`、`QAbstractTableModel`） | modelの変更通知（`beginInsertRows`等）の完全性をtestで確認する |
   | thread / worker | `QThread`+worker QObject、`QtConcurrent`、`QFuture` | GUI threadへの反映は`Qt::QueuedConnection` |
   | file / settings / network | `QFile`、`QSettings`（`IniFormat`で互換形式を保つか判断）、`QNetworkAccessManager`、`QTcpSocket` | 既存file形式はbyte互換を保つ |
   | 独自描画 / OpenGL | `QPainter`、`QOpenGLWidget`（Widgets）、`QQuickFramebufferObject`（Qt 5）/`QQuickRhiItem`（Qt 6.7以降）または`QQuickWindow::beforeRendering` | GL contextの所有とthreadを確認する |
   | platform integration | `QSystemTrayIcon`、`QDesktopServices`、`QFileDialog`、native層の分離 | `porting/cross-platform-port.md`の分類に従う |
4. 再利用可能codeとrewrite対象を分ける。framework headerに依存しないfile（step 1の逆集合）をlibraryとして切り出し、Qt側からそのままlinkできるかを確認する。
   ```bash
   cmake -S "$SRC/core" -B "$WORK/build-port-core" && cmake --build "$WORK/build-port-core" 2>&1 | tee "$EV/build-core.log"; echo "exit=${PIPESTATUS[0]}" > "$EV/build-core.exit"
   grep -E 'error:' "$EV/build-core.log" | wc -l
   ```
   `build-core.exit`が`exit=0`でbuildできる範囲を「再利用」とし（error行の0件だけでは判定しない）、framework型（文字列、container、event）を引数に持つ関数は境界でQt型（`QString`、`QList`）へ変換するadapterを置く。adapterの数を`decision-log.md`へ書く。
5. vertical sliceを選ぶ。選択基準は、（a）userが最初に必要とするworkflow、（b）porting mapの6分類のうち4つ以上を通る、（c）現行applicationで出力（file、画面）を取得できる。選んだsliceと理由を`decision-log.md`へ書く。
6. vertical sliceをQtで実装し、standaloneでbuildする。
   ```bash
   cmake -S "$SRC/qt-app" -B "$WORK/build-port-qt" -DCMAKE_PREFIX_PATH=<qt> && cmake --build "$WORK/build-port-qt" 2>&1 | tee "$EV/build-slice.log"; echo "exit=${PIPESTATUS[0]}" > "$EV/build-slice.exit"
   timeout 120s env QT_QPA_PLATFORM=offscreen "$WORK/build-port-qt/app" --selftest > "$EV/selftest.log" 2>&1; echo "exit=$?" > "$EV/selftest.exit"
   ```
   `$SRC`は対象repositoryの絶対path、`$WORK`はrepository外の作業directoryである。`selftest.exit`が`exit=0`であること（`exit=124`はtimeoutであり成功と扱わない）。既存architectureのうち、sliceに不要な層は持ち込まない。現行applicationと並行して動かす必要がある場合（strangler方式）は、埋め込みの向きごとにAPIを使い分け、sampleで確認して結果を`evidence.md`へ書く。
   - Qtのwindowを既存のnative windowの中へ入れる: `QWindow::fromWinId(<native window id>)`で得たQWindowを、Qt側のwindowの`setParent()`に渡す。
   - 既存のnative windowをQt Widgetsの画面の中へ入れる: `QWidget::createWindowContainer(QWindow::fromWinId(<native window id>))`で得たQWidgetをlayoutへ置く。
   - `QWindow::fromWinId()`はQPAが`ForeignWindows`に対応しない場合に`QWindow::fromWinId(): platform plugin does not support foreign windows.`を出してnullptrを返す。Qt 5.15と6.5〜6.10では、windows、cocoa、xcbのpluginだけが対応し、Waylandのpluginには対応が無いので、Waylandではstrangler方式の埋め込みを使えない。
7. behavior比較testを作り、移植中も実行する。比較は3種類に分ける。
   ```bash
   # （a）file出力: 同じ入力で両applicationを実行し、出力をbyte比較
   timeout 300s "$OLD_APP" --export "$SRC/testdata/in.dat" "$EV/out-old.dat"; timeout 300s "$WORK/build-port-qt/app" --export "$SRC/testdata/in.dat" "$EV/out-qt.dat"
   cmp "$EV/out-old.dat" "$EV/out-qt.dat"; echo "cmp=$?" > "$EV/compare-a.txt"
   # （b）画面: 同じ状態のscreenshotを比較（resolutionとDPIを揃える）。AE（差分画素数）はstderrへ出る（ImageMagick 7.1.2で確認）
   compare -metric AE "$EV/shot-old.png" "$EV/shot-qt.png" "$EV/shot-diff.png" 2> "$EV/compare-b.txt"; echo "exit=$?" >> "$EV/compare-b.txt"
   # （c）操作列: QtTestで入力列を再生し、modelの最終状態を比較
   ctest --test-dir "$WORK/build-port-qt" -N | tail -1          # "Total Tests: N" のNが1以上であること
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$WORK/build-port-qt" --timeout 300 --output-on-failure 2>&1 | tee "$EV/ctest.log"; echo "exit=${PIPESTATUS[0]}" > "$EV/ctest.exit"
   ```
   （a）は`out-*.dat`が両方存在して`cmp=0`、（b）はAEが`decision-log.md`に書いた閾値以下、（c）はsliceに属するtestが1件以上あり、`ctest.exit`が`exit=0`で`100% tests passed`であることを基準にする。比較の期待値は現行applicationの出力であり、AIや推測で作らない。差分が仕様変更として許容される場合は、その判断をuserが行い`decision-log.md`に書く。
8. 段階移行計画を書く。各段階について、移植する機能、依存する再利用library、比較test、rollback条件（比較testがfailしたら前段階へ戻す）を表にし、`decision-log.md`へ書く。各段階の工数見積もりは`consulting/estimate-qt-work.md`で行う。
9. 進捗を`measurements.csv`へ記録する（`metric=screens_ported|tests_passed|compare_failures`、`condition=stage-<n>`）。

## 判定基準
- pass: 6分類の棚卸しが件数付きであり、porting mapが全分類を含み、vertical sliceがstandaloneでbuild・実行でき（`selftest.exit`が`exit=0`）、behavior比較test（a/b/cの少なくとも2種類）がsliceでpassし、段階移行計画にrollback条件がある。
- fail: 比較の期待値を現行applicationから取らずに作った、または再利用可能codeを切り出さずに全体をrewriteの対象にした。
- 未判定: 現行applicationを実行できず比較基準が仕様書とscreenshotしかない。その場合は（b）の結果だけを報告し、（a）（c）を「未検証」とする。（b）がpassでも比較が1種類しかないのでpassにはせず、「未判定（比較基準不足）」として報告する。
- 人が確認する3点:
  - （PMが確認できる点）`decision-log.md`のporting mapで6分類の件数の和が全件数と合い、未対応として残した件数が要約4行目と同じか。
  - `selftest.exit`が`exit=0`（124ではない）で、`build-core.exit`が`exit=0`である。
  - `compare-a.txt`の`cmp=0`、`compare-b.txt`のAEと`decision-log.md`の閾値、`ctest.exit`の`exit=0`のうち2つ以上がそろっている。

## 証拠
- `<evidence-root>/port-to-qt/`に保存する。
- `environment.yaml`（必須）: 現行framework/version、target Qt version、Widgets/Quickの選択、platform。
- `evidence.md`（必須）: 棚卸しのgrep/cloc結果、`build-*.log`、`ctest.log`、比較出力（`out-*.dat`、`shot-*.png`）へのpath。
- `measurements.csv`（必須）: 段階ごとの進捗値。
- `decision-log.md`（必須）: porting map、再利用/rewriteの境界、sliceの選択理由、閾値、段階移行計画。

### 根拠（source位置）
- 検証状況: source照合済み。
- cloc `--by-file-by-lang`: cloc 2.10 cloc-2.10.pl:1988-1989のusage。
- `QWindow::fromWinId()`のwarning: Qt 6.10 qwindow.cpp:3159-3161、5.15.19 同:2799、6.5.3 同:2895、6.8.3 同:3064、6.9.3 同:3144。
- `ForeignWindows`の対応: Qt 6.10 qwindowsintegration.cpp:275、qcocoaintegration.mm:242、qxcbintegration.cpp:320。5.15.19 :315、:274、:326。6.5.3 :318、:241、:308。6.8.3 :276、:240、:315。6.9.3 :275、:242、:316（windows、cocoa、xcbの順）。qtwayland/srcに`ForeignWindows`の記述は無い（各versionでgrep 0件）。

## 終了条件
- 完了: 判定基準のpassを満たし、段階移行計画がuserに提示されている。
- 中断: 現行applicationのsourceまたは実行環境へアクセスできず、棚卸しと比較のどちらもできない。
- escalation: Widgets/Quickの選択や再利用境界にarchitecture上の大きなtrade-offがあり、userの業務要件なしに決められない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜5日（棚卸し、vertical sliceの実装、behavior比較testまで。移行全体の工数は`consulting/estimate-qt-work.md`で別に出す）、人の指示と確認 1〜3日、承認待ちの暦日 2〜5日（sliceの選択と段階移行計画の承認）。選んだvertical sliceの大きさで大きく変わる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=vertical slice（1機能の端から端まで）で既存の動作を保てたか、2行目=この作業が証明しないこと（slice以外の機能）、3行目=段階移行の各段階で旧版へ戻せるか、4行目=残る未対応機能と、それが出荷を止めるか、5行目=移行全体の工数と暦日、6行目=risk上位3つ、7行目=段階移行で進めるか、判断者と期限、8行目=担当と次の報告日。
- porting map（6分類、Qt対応、件数）。
- vertical slice（source、build/run手順、比較test結果）。
- 段階移行計画（段階、機能、test、rollback条件）。

## 次のPlaybook
- 各段階の工数を見積もるなら`consulting/estimate-qt-work.md`へ。棚卸し件数とsliceの実績を渡す。
- 技術的に実現性が不明な部分があれば`consulting/feasibility-poc.md`へ。porting mapの該当行を渡す。
- 比較testの体系を作るなら`testing/create-test-strategy.md`または`testing/ai-visual-regression-tests.md`へ。比較test（a）（b）（c）の結果と閾値を渡す。
- platform依存の分離が必要なら`porting/cross-platform-port.md`へ。porting mapのplatform integration行を渡す。
- 移植後にQML/C++境界の設計を見直すなら`architecture/review-qml-cpp-boundary.md`へ。model対応表を渡す。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
