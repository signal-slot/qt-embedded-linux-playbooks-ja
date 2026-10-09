# AIでQt GUI testを作る

## 目的
壊れやすいcritical user workflowを自動化し、object識別と同期が安定したGUI testを作る。このPlaybookの実行者はcoding agentであり、AI固有の安全策は判定基準の「AI生成testに共通の条件」にある。

## 前提条件
- 対象applicationをlocalでbuildし、`QT_QPA_PLATFORM=offscreen`で起動できる。開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるstepは無いが、offscreenで再現できないworkflowは未判定の条件にある。applicationがtarget向けのcross buildだけの場合は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従う。
- test frameworkが決まっている。Qt Widgetsなら`QTest`のevent simulation、Qt Quickなら`Qt Quick Test`（`qmltestrunner`またはC++の`QUICK_TEST_MAIN`）、外部toolならSquish（`quality/squish-test-automation.md`）。
- testの追加は対象repositoryの変更なので、userの依頼範囲内で行い、commitは承認を得る。sourceへ`objectName`を追加する場合も同じ。
- product sourceを壊す実験（seeded defect）は、対象working treeでは行わず、`$SCRATCH`配下の`git worktree`で行う。手順は`testing/create-test-strategy.md`の実行手順8に従う。用語（test oracle、seeded defect、quarantine）は`GLOSSARY.md`のとおり。
- 期待値の出典（画面仕様、design file、既存test、userの回答）にアクセスできる。

## 入力
- userから: 対象application、優先workflow（startup、navigation、主要操作、destructive action、dialog、state transition、keyboard/touch、error recovery）、使用framework、画面仕様の場所、main windowのtitle、期待値を承認する人。
- 前のPlaybookから: `testing/create-test-strategy.md`のworkflow一覧、`design/ui-ux-implementation-review.md`の指摘（あれば）、`environment.yaml`。

## 実行手順
1. 変数を初期化し、buildして起動を確認する。`timeout`のexit 124は「指定時間内に終わらなかった」ことしか示さず、hangやerror dialogでの停止も124になるので、起動完了は別に確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/ai-generated-gui-tests"; mkdir -p "$EV" "$EV/results"
   SRC="$(git rev-parse --show-toplevel)"; BUILD="${SCRATCH:?}/build-gui"
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # qmltestrunner用。COMMON-QT.mdの「host上のQt tool」
   git -C "$SRC" status --short > "$EV/status-start.txt"
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=Debug && cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build-before.log"
   QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software timeout 20 "$BUILD/bin/myapp" > "$EV/app-start.log" 2>&1
   echo "exit=$?" | tee "$EV/app-start-exit.txt"
   grep -c '<起動完了を示すlog行>' "$EV/app-start.log"
   ```
   applicationが起動完了時に出すlog行（project固有の`qCInfo`等）があれば、その行が1件以上あることを起動完了とする。そのlog行が無い場合は、手順5で「main windowを作って`QVERIFY(QTest::qWaitForWindowExposed(...))`する」起動testを最初に書き、手順8でそのtestがpassしたことを起動完了とする（offscreen pluginはwindowを表示するとexpose eventを送る。実装の観察）。どちらも無ければ起動確認は未判定とする。`could not find or load the Qt platform plugin`ならplugin pathを`QT_DEBUG_PLUGINS=1`で調べる。
2. workflowを選び、`$EV/workflows.md`へ書く。各workflowに、開始state、操作列、終了stateの観測方法（property、signal、window title、model row数）、失敗時の影響を書く。functional test、visual regression test、performance testを分け、このPlaybookではfunctional testだけを扱う。visualは`testing/ai-visual-regression-tests.md`へ回す。
3. 期待値と出典を`$EV/oracle.md`へ書く。列、「要確認」、重複checkの扱いは`testing/create-test-strategy.md`の実行手順8dに従い、種別固有の列は`workflow,操作`とする。重複checkの対象には既存のGUI testとSquish suiteを含め、同じworkflowの同じ操作列・同じ入力で判断する。
4. 既存のautomation hookを優先する。`objectName`の設定状況を確認し、未設定のwidget/itemは承認を得て追加する。
   ```bash
   set -o pipefail
   grep -rn 'setObjectName\|objectName:' "$SRC/src" | tee "$EV/objectnames.txt" | wc -l
   ```
   test側からは`findChild<QPushButton*>("okButton")`（Widgets）または`findChild<QObject*>("okButton")`（Quick）で取得し、座標や表示文字列で探さない。
5. testを書く。
   - Widgets: `QTEST_MAIN`、`QVERIFY(QTest::qWaitForWindowExposed(&w));`の後に`QTest::mouseClick`、`QTest::keyClick`、`QTest::keyClicks`で操作し、`QTRY_COMPARE`で結果を待つ。`qWaitForWindowExposed`の戻り値は捨てない（Qt 6は`[[nodiscard]]`、Qt 5.15は`Q_REQUIRED_RESULT`）。dialogは`QDialog::open()`で表示すると呼び出しがblockしないので、そのままtestから操作できる。`open()`はdialogをwindow modalにする（documented）ので、親windowへの入力はdialogを閉じるまで届かない。`exec()`を使うcodeは`QTimer::singleShot`でdialog表示後に操作する。
   - Qt Quick（C++）: `QQuickView`または`QQmlApplicationEngine`を作り、`QVERIFY(QTest::qWaitForWindowExposed(window));`の後に`QTest::mouseClick(window, Qt::LeftButton, Qt::NoModifier, item->mapToScene(center).toPoint())`で操作する。座標やsizeを使う操作の前に、layoutとpositionerのpolishが終わるのを待つ。Qt 6は`QVERIFY(QQuickTest::qWaitForPolish(item));`または`qWaitForPolish(window)`（Qt 6.4以降。`#include <QtQuickTest/quicktest.h>`と`Qt6::QuickTest`のlink）、Qt 5.15は`QVERIFY(QQuickTest::qWaitForItemPolished(item));`を使う（Qt 6.5.3以降のheaderでは非推奨）。touchはQt 6で`QTest::touchEvent(window, QPointingDevice*)`、Qt 5.15で`QTest::touchEvent(window, QTouchDevice*)`と型が異なる。
   - Qt Quick Test（QML）: `TestCase { when: windowShown; function test_x() { mouseClick(button); tryCompare(label, "text", "Saved"); } }`を書き、`qmltestrunner -input tests/qml`で実行する。`wait(ms)`の固定待ちは使わず`tryCompare`/`tryVerify`を使う。座標やsizeを使う操作の前に`verify(waitForPolish(item))`（Qt 6.5以降。Qt 5.15とQt 6.4以前は`verify(waitForItemPolished(item))`）を入れる。各testのobjectは`createTemporaryObject(component, testCase)`で作り、test関数の終了時に破棄されるようにして、test間で状態を持ち越さない。
   - 失敗時の画面: test classの`cleanup()`で`if (QTest::currentTestFailed())`のとき、`QWidget::grab()`または`QQuickWindow::grabWindow()`の結果を、環境変数`TEST_ARTIFACT_DIR`配下へ`<test名>-<関数名>.png`で保存する。画面の取得はこの方法だけにする。
   - 共通: 同期は`QTRY_*`、`QSignalSpy::wait`、`tryCompare`で行い、`QTest::qWait`は`QTRY_*`で表現できない場合に限り、理由をcommentに書く。keyboard操作はfocusの確認（`QTRY_VERIFY(w->hasFocus())`）を先に入れる。生成元のheader、各関数の`oracle.md`行id、承認前の`QSKIP`は`testing/create-test-strategy.md`の実行手順8dに従う（`<playbook名>`は`ai-generated-gui-tests`）。
6. 環境とlabelを固定する。`CMakeLists.txt`で`LABELS`と`ENVIRONMENT`を設定する（変更はuserの依頼範囲内）。animationの完了は`running`propertyを`QTRY_COMPARE`で待つ。
   ```cmake
   set_tests_properties(tst_mainwindow PROPERTIES LABELS "gui;ai-generated" TIMEOUT 600
     ENVIRONMENT "QT_QPA_PLATFORM=offscreen;QT_QUICK_BACKEND=software;QT_SCALE_FACTOR=1;LANG=C.UTF-8;TZ=UTC;QTEST_FUNCTION_TIMEOUT=240000")
   ```
   test executableの作り方（Qt 6は`qt_add_executable`と`Qt6::Test`、Widgetsを操作するなら`Qt6::Widgets`も、QMLのQt Quick Testは`QUICK_TEST_MAIN`と`add_test(... -input <qml dir>)`、Qt 5は`add_executable`と`Qt5::Test`）は`testing/ai-generated-unit-tests.md`の手順6の雛形に従う。`set_tests_properties`は`add_test`の後に置く。`QTEST_FUNCTION_TIMEOUT`（QtTestの関数1つあたりのwatchdog、ms。`quality/test-automation-framework.md`の実行手順3）は`TIMEOUT`（秒）より短くし、hangしたときにQtTestのwatchdogが先にstack traceを出すようにする（`deployment/ci-cd-for-qt.md`の手順6）。
   ```bash
   set -o pipefail
   cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build-new.log"
   ctest --test-dir "$BUILD" -N -L gui | tee "$EV/ctest-n-gui.txt" | grep 'Total Tests:'   # 1以上であること。0件の-L指定は実行してもexit 0（ctest 4.3.5で確認）
   ```
7. 期待値の承認を`testing/create-test-strategy.md`の実行手順8eで得る。
8. 承認済みのtestを`testing/create-test-strategy.md`の実行手順8aと8fで、`TST=tests/tst_mainwindow`として関数単位で実行する。結果は`results/tst_mainwindow.xml`と`results/tst_mainwindow-exit.txt`に出る。failしたら、`results/`のscreenshotを見て、test、実装、仕様のどれが誤りかを判定する。
9. 有効性を確認する（seeded defect）。承認済みのtestだけを対象に、`testing/create-test-strategy.md`の実行手順8bを`TST=tests/tst_mainwindow`で実行する。このPlaybook固有のdefectは、slot接続を1本外す、state transitionの条件を反転する、dialogの既定buttonを変える、のいずれかで、workflowごとに1件以上入れる。検出時にscreenshotが`results/seed-<n>/`に残ることも確認する。検出しないtestは書き直し、手順7からやり直す。
10. secret混入を`testing/create-test-strategy.md`の実行手順8cで確認する。画面に表示する名前や住所も合成dataにする。
11. flaky判定を`testing/create-test-strategy.md`の実行手順8gで、`SEL='-L gui'`とし、`JOBS=1 TAG=repeat-j1`と`JOBS=4 TAG=repeat-j4`の2回行う。GUI testは並列実行で壊れやすいので両方で測る。`quarantine.md`の`jobs`列に1か4を書く。failした場合は、隔離の前に次を確認する。
    - 座標やsizeを読む操作の前に`qWaitForPolish`（QMLは`waitForPolish`、Qt 5.15は`qWaitForItemPolished`/`waitForItemPolished`）があるか。無い場合、polish前の座標を読んでいる可能性がある。
    - QMLのtestが前のtestのobjectを使っていないか。`createTemporaryObject`以外（`Component.createObject`、TestCase直下の静的なitem）で作ったobjectがあれば、test間で状態が漏れている可能性がある。
    - `-j4`だけでfailするなら、file path、設定（`QSettings`）、display共有のいずれかを疑い、fixtureを一意にしてから隔離を解除して再測定する。
12. 既存test全体を再実行し、手順1の後に取った`ctest-before.xml`と比べて新たにfailしたtestが無いことを確認する（`--output-junit "$EV/results/ctest-after.xml"`、比較方法は`testing/ai-generated-unit-tests.md`の手順12と同じ）。

## 判定基準
- pass: 手順1の起動完了のlog行、または手順8の起動test（`qWaitForWindowExposed`）のpassがある。各testの`oracle.md`の行に出典と`decision-log.md`の承認行idがある。object識別が`objectName`またはfindChildで、座標・表示文字列に依存しない。手順8で`exit=0`かつ`<failure`が0件。scratch worktreeのseeded defectで各workflowにつき1件以上、`failures≥1`の検出があり、そのscreenshotが残る。手順9の後で`git status --short`が`status-before-seed.txt`と一致する。N回（既定20回）が`-j1`と`-j4`でfail 0回かつquarantine 0件。
- fail: `QTest::qWait`/`wait(ms)`の固定待ちだけで同期しているtestが残る。seeded defectで検出しないtestが残る。承認行の無い期待値がQSKIP無しでsuiteに入っている。seed後に対象working treeの差分が変わった。
- 未判定: 起動完了をlog行でも起動testでも確認できない。offscreenで再現できないworkflow（native dialog、system tray、drag and drop）があり、userが許可した実displayでの実行手段が無い（該当workflowは「未検証」として報告する）。`ctest -N -L gui`が0件。quarantineが1件以上ある。
- AI生成testに共通の条件: `testing/create-test-strategy.md`の実行手順8の「AI生成testに共通の条件」を満たす。
- 人が確認する3点:
  - `results/seed-<n>/`のscreenshotを開き、seedを入れたworkflowの画面で止まっているか。
  - test sourceを`grep -n 'qWait\|wait('`し、残った固定待ちにcommentで理由があるか。
  - （PMが確認できる点）`results/repeat-j1-summary.txt`と`repeat-j4-summary.txt`がともに`runs=20 failures=0`を含み、自動化したworkflowの数と自動化しなかった数が要約に書かれているか。

## 証拠
- `<evidence-root>/ai-generated-gui-tests/`に保存する。
  - `app-start.log`、`app-start-exit.txt`、`workflows.md`、`oracle.md`、`objectnames.txt`
  - `seeded-defects.md`、`seed-*.patch`、`tests-under-review.patch`、`status-*.txt`
  - `results/`（QtTest XML、失敗時のscreenshot、`seed-*-summary.txt`、`repeat-j1.log`、`repeat-j4.log`、`repeat-j*-summary.txt`、`ctest-before.xml`、`ctest-after.xml`）、`ctest-n-gui.txt`
  - `scanned-files.txt`、`secret-scan-files.txt`、`findings.md`、`quarantine.md`
- 必須の共通file: `environment.yaml`（QPA、`QT_QUICK_BACKEND`、display server、DPI、font）、`evidence.md`、`measurements.csv`（`metric`はtest_count_added、seeded_defect_detected、repeat_fail_count、run_time）、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- offscreen pluginのexpose event: `QOffscreenWindow::setVisible()`と`setGeometryImpl()`が`QWindowSystemInterface::handleExposeEvent()`を呼ぶ（v5.15.19、v6.10.2 qtbase/src/plugins/platforms/offscreen/qoffscreenwindow.cpp）。
- `qWaitForWindowExposed`の`[[nodiscard]]`: v6.10.2 qtbase/src/gui/kernel/qtestsupport_gui.h、qtbase/src/widgets/kernel/qtestsupport_widgets.h。`Q_REQUIRED_RESULT`: v5.15.19 同2file。
- `QDialog::open()`のwindow modal: v5.15.19、v6.10.2 qtbase/src/widgets/dialogs/qdialog.cppの`QDialog::open()`。
- `QTest::currentTestFailed()`: v5.15.19、v6.10.2 qtbase/src/testlib/qtestcase.h。
- `QQuickTest::qWaitForPolish(const QQuickItem *)`と`qWaitForPolish(const QQuickWindow *)`: v6.4.0 qtdeclarative/src/qmltest/quicktest.h:80-81、v6.5.3、v6.10.2 同quicktest.h（v6.10.2 quicktest.cppのdocumentationでは`\since 6.4`）。`qWaitForItemPolished()`: v5.15.19 同quicktest.h、v6.4.0以降の同headerでは`QT_DEPRECATED_X("Use qWaitForPolish(QQuickItem *) instead")`付き。
- QMLの`TestCase.waitForPolish(windowOrItem, timeout)`: v6.5.3、v6.8.3、v6.10.2 qtdeclarative/src/qmltest/TestCase.qml（documentationは`\since 6.5`）。v5.15.19 qtdeclarative/src/imports/testlib/TestCase.qmlには無く、`waitForItemPolished(item, timeout)`（`\since 5.13`）だけがある。
- QMLの`TestCase.createTemporaryObject(component, parent, properties)`: v5.15.19 qtdeclarative/src/imports/testlib/TestCase.qml、v6.5.3、v6.10.2 qtdeclarative/src/qmltest/TestCase.qml（documentationは`\since 5.9`、各testの終了後に破棄すると記載）。
- 8d〜8gの共通手順: `testing/create-test-strategy.md`の根拠節。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: `objectName`追加の承認が得られない。期待値の承認待ちが残り、userから回答が得られない（承認済みの分だけで報告し、残りは`pending`として未判定に数える）。commitの承認が必要になった。seed後に対象working treeの差分が開始前と一致しない。
- escalation: offscreenとreal displayで挙動が異なり、platform pluginまたはcompositorの問題が疑われる。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜12時間（seeded defectとflaky判定のN回実行を含む）、人の指示と確認 2〜4時間（期待値の承認）、承認待ちの暦日 1〜5日（期待値、`objectName`追加、commitの承認）。対象workflowの数と、期待値の承認待ちで大きく変わる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=重要な操作の流れ（workflow）のGUI testが安定して通るか（20回中のfailの数）、2行目=この作業が証明しないこと（自動化していない操作）、3行目=本番との環境差（testの画面環境と実機）、4行目=対象のworkflowの数とCIへの影響、5行目=保守の工数、6行目=risk上位3つ、7行目=このtestを採用するか、判断者と期限、8行目=担当と次の報告日。
- 固有項目: 自動化したworkflow一覧、object識別方法、起動確認の方法と結果、seeded defectの検出結果、repeat結果（`-j1`/`-j4`、Nとfail数）、quarantine一覧、未検証のworkflow。

## 次のPlaybook
- 画面の見た目のregressionも検出したい → `testing/ai-visual-regression-tests.md`。`workflows.md`と固定した環境変数を引き継ぐ。
- Squishを使う → `quality/squish-test-automation.md`。`workflows.md`と`objectName`一覧を引き継ぐ。
- testがfailし、product bug / Qt bug / test bug / 環境差を切り分ける → `testing/investigate-test-failures.md`。`results/`と`quarantine.md`を引き継ぐ。
- CIで実行し、screenshotとcore dumpを回収する → `quality/test-automation-framework.md`。実行commandと環境変数を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
