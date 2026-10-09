# AIで価値のあるunit testを増やす

## 目的
実装詳細の写経ではなく、外から見えるbehaviorと過去に壊れた箇所を守るQtTest unit testを、出典のある期待値と有効性の確認付きで追加する。このPlaybookの実行者はcoding agentであり、AI固有の安全策は判定基準の「AI生成testに共通の条件」にある。

## 前提条件
- 対象projectをlocalでbuildし、既存testを`ctest`（`--output-junit`はCMake 3.21以降）またはQtTest binaryで実行できる。
- 既存のtest framework（QtTest、Google Test、Catch2）とdirectory構成が分かる。既存frameworkを使い、新しいframeworkを持ち込まない。
- testの追加は対象repositoryの変更なので、userが依頼した対象（class、module、directory）に限る。commitは承認を得る。
- product sourceを壊す実験（seeded defect）は、対象working treeでは行わず、`$SCRATCH`配下の`git worktree`で行う。手順は`testing/create-test-strategy.md`の実行手順8に従う。用語（test oracle、seeded defect、quarantine）は`GLOSSARY.md`のとおり。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるstepは無い。testがtarget向けのcross buildだけでhostで実行できない場合は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従い、実行方法を`quality/test-automation-framework.md`の実行手順3で決める。
- 期待値の出典（仕様書、API documentation、既存test、userの回答）にアクセスできる。出典が無い期待値はsuiteへ入れない。

## 入力
- userから: 対象class/module、優先するbehavior、仕様書やdocumentationの場所、testの置き場所と命名規則、CIでの実行方法、期待値を承認する人。
- 前のPlaybookから: `quality/code-coverage.md`の`uncovered-critical.md`、`testing/create-test-strategy.md`の優先領域、`testing/ai-test-generation-from-bug-history.md`のbug一覧（あれば）、`environment.yaml`。

## 実行手順
1. 変数を初期化し、既存testの構成と結果を記録する。build directoryはrepository外の`$SCRATCH`に作る。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/ai-generated-unit-tests"; mkdir -p "$EV" "$EV/results"
   SRC="$(git rev-parse --show-toplevel)"; BUILD="${SCRATCH:?}/build-ut"
   git -C "$SRC" status --short > "$EV/status-start.txt"
   find "$SRC" -path "$SRC/.git" -prune -o \( -name 'tst_*.cpp' -o -name '*_test.cpp' \) -print > "$EV/test-files.txt"
   grep -rlE 'QTEST_MAIN|QTEST_GUILESS_MAIN|QTEST_APPLESS_MAIN' "$SRC/tests" | wc -l
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=Debug 2>&1 | tee "$EV/configure.log"
   cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build-before.log"
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$BUILD" --output-on-failure \
     --output-junit "$EV/results/ctest-before.xml" 2>&1 | tee "$EV/ctest-before.log"
   ```
   `ctest-before.log`の`tests passed`の行と、`ctest-before.xml`の`status="fail"`のtest名を基準として記録する。
2. 対象の期待behaviorを、source、call site、documentation、既存testから集める。public header、`Q_PROPERTY`、signal、`Q_INVOKABLE`、`QDataStream`/JSONのserialization、error path、thread affinityに関わる関数を一覧にし、各関数の期待値と出典を`$EV/oracle.md`へ書く。列と「要確認」の扱いは`testing/create-test-strategy.md`の実行手順8dに従い、種別固有の列は`関数,入力`とする。
3. 重複を防ぐ。追加候補ごとに既存testをgrepし、同じ対象関数・同じ入力dataのtestがあれば追加しない。
   ```bash
   set -o pipefail
   grep -rn 'targetFunctionName' "$SRC/tests" | tee -a "$EV/duplicate-check.txt"
   ```
   検索結果と判断を`oracle.md`の`重複check`列に残す。
4. secretと実dataを除外する。fixtureは合成dataだけで作り、顧客data、個人情報、credential、本番の設定fileをpromptにもfixtureにも入れない。既存fixtureを流用する場合も手順10のscanの対象に含める。
5. testを書く。QtTestの規約に従う。
   - 非GUIのclassは`QTEST_GUILESS_MAIN`、widgetやwindowを使うなら`QTEST_MAIN`と`QT_QPA_PLATFORM=offscreen`。
   - 比較は`QCOMPARE`、条件は`QVERIFY`/`QVERIFY2`。Qt 6.4以降では`QCOMPARE_EQ`、`QCOMPARE_LT`等も使える。Qt 5.15には無い。
   - signalは`QSignalSpy spy(&obj, &Cls::changed);`で数と引数を確認する。Qt 5.15ではpointer-to-member形式が使えるので文字列形式（`SIGNAL(changed())`）を新規に書かない。
   - 非同期の完了待ちは`QTRY_COMPARE`/`QTRY_VERIFY`（既定timeout 5000 ms）または`spy.wait(timeout)`を使い、`QTest::qWait`や`QTest::qSleep`を固定待ちに使わない。
   - 入力の組み合わせは`_data()`関数と`QFETCH`でdata-driven testにする。
   - 一時fileは`QTemporaryDir`、test dataは`QFINDTESTDATA`で参照する。
   - 期待されるwarningは`QTest::ignoreMessage`で宣言する。想定外のwarningをfailにするには、`init()`で`QTest::failOnWarning(<pattern>)`を呼ぶ（pattern版は6.3以降、引数なしで全warningを対象にする版は6.8以降）。
   - getterの往復だけのtest、`QObject`の基本動作だけを確認するtest、mockが主役で対象codeを通らないtestは書かない。
   生成元のheader、各関数の`oracle.md`行id、承認前の`QSKIP`は`testing/create-test-strategy.md`の実行手順8dに従う（`<playbook名>`は`ai-generated-unit-tests`）。
6. `CMakeLists.txt`にtest executableを作ってctestに登録し、labelを付ける（変更はuserの依頼範囲内）。`set_tests_properties`は`add_test(NAME tst_target ...)`が既にあることを前提にする。Qt本体のtestが使う`qt_internal_add_test`はQtのbuild用の関数で、installされたQt6Testのpackageには無いので、利用側のprojectでは使わない。labelが無いと`ctest -L`が0件のままexit 0になるので、件数を先に確認する。
   ```cmake
   # top-levelのCMakeLists.txtに enable_testing() が無ければ足す
   # Qt 6（C++のQtTest）
   find_package(Qt6 REQUIRED COMPONENTS Test)
   qt_add_executable(tst_target tst_target.cpp)
   target_link_libraries(tst_target PRIVATE Qt6::Test <対象のlibrary target>)
   add_test(NAME tst_target COMMAND tst_target)
   set_tests_properties(tst_target PROPERTIES LABELS "unit;ai-generated" TIMEOUT 120 ENVIRONMENT "QTEST_FUNCTION_TIMEOUT=60000")
   # Qt 6（QMLのQt Quick Test）: tst_qml.cpp は #include <QtQuickTest> と QUICK_TEST_MAIN(qml) だけを持つ
   find_package(Qt6 REQUIRED COMPONENTS QuickTest)
   qt_add_executable(tst_qml tst_qml.cpp)
   target_link_libraries(tst_qml PRIVATE Qt6::QuickTest)
   add_test(NAME tst_qml COMMAND tst_qml -input ${CMAKE_CURRENT_SOURCE_DIR}/qml)   # qml/ の tst_*.qml を実行する
   # Qt 5: set(CMAKE_AUTOMOC ON)、find_package(Qt5 REQUIRED COMPONENTS Test)、add_executable(tst_target tst_target.cpp)、
   #       target_link_libraries(tst_target PRIVATE Qt5::Test <対象>)、add_test は同じ
   ```
   `QUICK_TEST_MAIN`と`-input`は5.15と6.xで同じ使い方である。`QTEST_FUNCTION_TIMEOUT`はQtTestの関数1つあたりのwatchdog（ms、`quality/test-automation-framework.md`の実行手順3）で、ctestの`TIMEOUT`（秒）より短くし、hangしたときにQtTestのwatchdogがstack traceを出して止まるようにする（`deployment/ci-cd-for-qt.md`の手順6）。Qt 6.11.2とctest 4.3.5で、この雛形のC++ testとQML test（`-input`）がlabel付きで実行されることを確認した。
   ```bash
   set -o pipefail
   cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build-new.log"
   ctest --test-dir "$BUILD" -N -L ai-generated | tee "$EV/ctest-n-ai.txt" | grep 'Total Tests:'
   # ctest 4.3.5で確認: labelの一致が0件だと`-N`は"Total Tests: 0"、実行は"No tests were found!!!"でexit 0
   ```
   `Total Tests:`が1以上でなければ以降の判定は未判定とし、登録を直す。
7. 期待値の承認を`testing/create-test-strategy.md`の実行手順8eで得る。
8. 承認済みのtestを`testing/create-test-strategy.md`の実行手順8aと8fで、`TST=tests/tst_target`として関数単位で実行する。結果は`results/tst_target.xml`と`results/tst_target-exit.txt`に出る。
9. 有効性を確認する（seeded defect）。承認済みのtestだけを対象に、`testing/create-test-strategy.md`の実行手順8bを`TST=tests/tst_target`で実行する。このPlaybook固有のdefectは、条件反転、境界値のoff-by-one、signal emitの削除の3種のうち少なくとも1種で、対象関数ごとに1件以上入れる。検出しないtestは書き直し、手順7の承認からやり直す。
10. secret混入を`testing/create-test-strategy.md`の実行手順8cで確認する。
11. flaky判定を`testing/create-test-strategy.md`の実行手順8gで、`SEL='-R ^tst_target$'`、`JOBS=1`、`TAG=repeat`として行う。隔離するときのlabel例は`LABELS "unit;ai-generated;quarantine"`。
12. 既存testを含めて全体を再実行し、手順1の基準と比較する。
    ```bash
    set -o pipefail
    QT_QPA_PLATFORM=offscreen ctest --test-dir "$BUILD" --output-on-failure \
      --output-junit "$EV/results/ctest-after.xml" 2>&1 | tee "$EV/ctest-after.log"
    for f in before after; do grep -oE '<testcase name="[^"]+"[^>]*status="fail"' "$EV/results/ctest-$f.xml" | sed -E 's/<testcase name="([^"]+)".*/\1/' | sort > "$EV/results/failed-$f.txt"; done
    comm -13 "$EV/results/failed-before.txt" "$EV/results/failed-after.txt"   # 新たにfailしたtest。空であること
    # ctest 4.3.5の--output-junitは<testcase name=".." ... status="run|fail|disabled">を出す（手元で確認）
    ```

## 判定基準
- pass: 追加した各testの`oracle.md`の行に出典と`decision-log.md`の承認行idがある。手順8で`exit=0`かつ`<failure`が0件。scratch worktreeのseeded defectで各対象関数につき1件以上、`failures≥1`の検出がある。手順9の後で`git status --short`が`status-before-seed.txt`と一致する。手順11でN回（既定20回）fail 0回かつquarantine 0件。手順12で新たにfailしたtestが無い。
- fail: seeded defectを入れても検出しないtestが残る。承認行の無い期待値を含むtestがQSKIP無しでsuiteに入っている。fixtureに実dataやsecretが含まれる。seed後に対象working treeの`git status --short`が変わった。
- 未判定: 対象関数の期待値の出典が無く、userから回答が得られない（該当testは`pending`のまま報告する）。`ctest -N`で対象testが0件。quarantineが1件以上ある。`scanned-files.txt`が0行。
- AI生成testに共通の条件: `testing/create-test-strategy.md`の実行手順8の「AI生成testに共通の条件」を満たす。
- 人が確認する3点:
  - `oracle.md`の各行の`承認`列のidが`decision-log.md`にあり、その行にuserの発言の引用があるか（agentが書いた`approved`ではないか）。
  - `results/seed-*-summary.txt`で各対象関数に`exit≠0 failures≥1`の行があり、`results/seed-*-<関数名>.log`に`Unknown test function`が無いか。
  - （PMが確認できる点）`results/repeat-summary.txt`が`runs=20 failures=0`で`quarantine.md`が空か。追加したtestの数と、期待値をuserが承認した数が要約1行目と同じか。

## 証拠
- `<evidence-root>/ai-generated-unit-tests/`に保存する。
  - `oracle.md`（関数、入力、期待値、出典、承認行id、重複check結果）、`duplicate-check.txt`
  - `seeded-defects.md`、`seed-*.patch`、`tests-under-review.patch`、`status-start.txt`、`status-before-seed.txt`
  - `results/`（QtTest XML、`seed-*-summary.txt`、`repeat.log`、`repeat-summary.txt`、`ctest-before.xml`、`ctest-after.xml`）、`ctest-before.log`、`ctest-after.log`、`ctest-n-ai.txt`
  - `scanned-files.txt`、`secret-scan-files.txt`、`findings.md`（testで見つかった実装のbugと曖昧な仕様。列は`COMMON.md`のとおり）、`quarantine.md`
- 必須の共通file: `environment.yaml`、`evidence.md`、`measurements.csv`（`metric`はtest_count_added、seeded_defect_detected、repeat_fail_count、`condition`にN）、`decision-log.md`（承認行と外部codeの申告）。

### 根拠（source位置）
- 検証状況: command実行済み（Qt 6.11.2に`qt_internal_add_test`が無いことを確認）。
- `QTest::failOnWarning()`（引数なし版とpattern版）: v6.10.2 qtbase/src/testlib/qtestcase.cpp。
- `QSKIP(statement, ...)`: v5.15.19、v6.10.2 qtbase/src/testlib/qtestcase.h。
- `qt_internal_add_test`はQtのbuild用: v6.10.2 qtbase/cmake/QtTestHelpers.cmakeの`qt_internal_add_test()`。Qt 6.11.2の`/usr/lib64/cmake/Qt6Test/`に無いことを確認した。
- `QUICK_TEST_MAIN`: v6.10.2 qtdeclarative/src/qmltest/quicktest.h。`-input`: 同 quicktest.cppの`quick_test_main_with_setup()`。
- `-functions`の出力、関数名不一致時の挙動、8d〜8gの共通手順: `testing/create-test-strategy.md`の根拠節。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 期待値の承認待ちが残り、userから回答が得られない（承認済みの分だけで報告し、残りは`pending`として未判定に数える）。testがfailし、実装のbugか仕様の誤りかをuserの判断なしに決められない。commitの承認が必要になった。seed後に対象working treeの差分が開始前と一致しない。
- escalation: 期待値がQt本体の挙動に依存し、documentationと実装が食い違う。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜8時間（seeded defectとflaky判定のN回実行を含む）、人の指示と確認 1〜3時間（期待値の承認）、承認待ちの暦日 1〜3日（期待値とcommitの承認）。対象関数の数と、期待値の出典がdocumentationで決まるかどうかで大きく変わる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=守るべき動作のunit testを何本足し、安定して通るか、2行目=この作業が証明しないこと（testしていない関数）、3行目=本番との環境差、4行目=対象の関数の数とCIへの影響、5行目=保守の工数、6行目=risk上位3つ、7行目=このtestを採用するか、判断者と期限、8行目=担当と次の報告日。
- 固有項目: 追加したtestの一覧（file、関数、出典、承認行id）、seeded defectの検出結果、repeat結果（Nとfail数、そこから言えるflake率の上限）、quarantine一覧、見つかったbugと曖昧仕様、重複として追加しなかった候補。

## 次のPlaybook
- testがfailし、product bug / Qt bug / test bugの切り分けが必要 → `testing/investigate-test-failures.md`。`results/`と`findings.md`を引き継ぐ。
- 追加後のcoverageを測り、次の対象を決める → `quality/code-coverage.md`。`oracle.md`を引き継ぐ。
- 対象がcomponent境界（DB、network、IPC、QML↔C++）に及ぶ → `testing/ai-generated-integration-tests.md`。`oracle.md`の未着手行を引き継ぐ。
- 見つかった実装のbugがcrashを伴う → `debugging/investigate-crash.md`。`findings.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
