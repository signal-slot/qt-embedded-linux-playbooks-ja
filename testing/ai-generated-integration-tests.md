# AIでintegration testを作る

## 目的
QML↔C++、backend↔DB、network、GStreamer、IPC、hardware abstractionといったcomponent境界で、失敗時影響の大きいworkflowを、再現可能なfixtureと出典のある期待値でtestする。このPlaybookの実行者はcoding agentであり、AI固有の安全策は判定基準の「AI生成testに共通の条件」にある。

## 前提条件
- 対象projectをlocalでbuildし、既存testを`ctest`（`--output-junit`はCMake 3.21以降）で実行できる。
- 境界の相手側（DB、server、device）をlocalで代替できる手段がある。SQLiteのin-memory DB、`QTcpServer`/`QLocalServer`によるlocal stub、`dbus-run-session`、GStreamerの`videotestsrc`/`fakesink`、hardware abstractionのfake実装のいずれか。
- 実機や外部serviceへの接続は承認を得る。接続が無い場合、そのworkflowは「未検証」として扱う。
- testの追加は対象repositoryの変更なので、userの依頼範囲内で行い、commitは承認を得る。
- product sourceを壊す実験（seeded defect）は、対象working treeでは行わず、`$SCRATCH`配下の`git worktree`で行う。手順は`testing/create-test-strategy.md`の実行手順8に従う。用語（test oracle、seeded defect、quarantine）は`GLOSSARY.md`のとおり。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるstepは、実機を境界の相手にするworkflowだけである。testがtarget向けのcross buildだけの場合は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従い、実行方法を`quality/test-automation-framework.md`の実行手順3で決める。

## 入力
- userから: 対象の境界、優先workflow、仕様書やprotocol定義の場所、fixtureに使ってよいdataの条件、CIで使えるserviceの範囲、期待値を承認する人。
- 前のPlaybookから: `testing/create-test-strategy.md`の境界一覧、`quality/code-coverage.md`の`uncovered-critical.md`、`architecture/review-qml-cpp-boundary.md`の指摘（あれば）、`environment.yaml`。

## 実行手順
1. 変数を初期化し、追加前の結果を記録する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/ai-generated-integration-tests"; mkdir -p "$EV" "$EV/results"
   SRC="$(git rev-parse --show-toplevel)"; BUILD="${SCRATCH:?}/build-it"
   git -C "$SRC" status --short > "$EV/status-start.txt"
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=Debug && cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build-before.log"
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$BUILD" --output-on-failure \
     --output-junit "$EV/results/ctest-before.xml" 2>&1 | tee "$EV/ctest-before.log"
   ```
2. 境界を列挙する。sourceから次を検索し、`$EV/boundaries.md`へ境界、関与するclass、同期手段（signal、callback、polling）を書く。
   ```bash
   set -o pipefail
   grep -rlE 'qmlRegisterType|QML_ELEMENT|setContextProperty|QQmlEngine' "$SRC/src" | tee "$EV/boundary-qml.txt" | wc -l
   grep -rlE 'QSqlDatabase|QNetworkAccessManager|QTcpSocket|QLocalSocket|QDBusConnection|QProcess|QSerialPort|gst_' "$SRC/src" | tee "$EV/boundary-io.txt" | wc -l
   ```
   両方0件なら、source directoryの指定が誤っていないかを確認してから「境界なし」と判断する。
3. workflowを選ぶ。各境界について、失敗時にdata loss、起動不能、通信断、誤表示のいずれかになるworkflowを優先し、userと合意した順位を`decision-log.md`へ書く。
4. 期待値と出典を`$EV/oracle.md`へ書く。列、「要確認」、重複checkの扱いは`testing/create-test-strategy.md`の実行手順8dに従い、種別固有の列は`境界,workflow,入力`とする。出典はprotocol仕様、schema、API documentation、既存test、userの回答のいずれかとする。重複は同じ境界の同じ対象関数・同じ入力dataで判断する。
5. fixtureを合成dataで作る。
   - DB: `QSqlDatabase::addDatabase("QSQLITE")`に`setDatabaseName(":memory:")`、schemaはtest内で作る。
   - network: `QTcpServer`をport 0でlistenし、`serverPort()`を対象へ渡す。外部hostへ接続しない。
   - IPC: `QLocalServer`はtest毎に`QTemporaryDir`配下の一意なname、D-Busは`dbus-run-session -- ./tst_ipc`でsession busを隔離する。
   - GStreamer: `GST_DEBUG=2`、pipelineは`videotestsrc num-buffers=30 ! fakesink`のような合成source。Qt 6のQt Multimediaでbackendを固定するなら`QT_MEDIA_BACKEND=gstreamer`を使う。この変数はQt 6.4以降にあり、6.2と6.3ではbackendがbuild時に1つに決まる。Qt 5.15のQt Multimediaにも無い（実装の観察。位置は証拠節）。
   - hardware: interface classのfake実装をtest側に置き、実機のlogから作ったdataは個体識別子をmaskする。
   fixtureに顧客data、個人情報、credentialを入れない。確認は手順11のscanで行う。
6. testを書く。同期は観測可能な条件で行い、任意のsleepを使わない。
   ```cpp
   QSignalSpy spy(&client, &Client::replyReceived);
   client.send(request);
   QVERIFY(spy.wait(5000));
   QCOMPARE(spy.first().at(0).toString(), expected);
   QTRY_COMPARE(model.rowCount(), 3);
   ```
   QML↔C++境界は`QQmlEngine`と`QQmlComponent`をtest内で作り、`QQmlComponent::create()`後に`QTRY_VERIFY`でpropertyを確認する。Qt 6で`qt_add_qml_module`を使うmoduleは`engine.addImportPath()`にbuild directoryのimport pathを渡す。`QProcess`はprogramと引数を分けて`start(program, arguments)`で起動する。1つのcommand文字列で起動する場合は、Qt 6では`startCommand()`を使う。test binaryは`QTEST_GUILESS_MAIN`を既定とし、QMLがwindowを要する場合のみ`QTEST_MAIN`と`QT_QPA_PLATFORM=offscreen`にする。生成元のheader、各関数の`oracle.md`行id、承認前の`QSKIP`は`testing/create-test-strategy.md`の実行手順8dに従う（`<playbook名>`は`ai-generated-integration-tests`）。
7. `CMakeLists.txt`に`LABELS`と`TIMEOUT`を付け（変更はuserの依頼範囲内）、対象testの件数を確認する。
   ```cmake
   set_tests_properties(tst_boundary PROPERTIES LABELS "integration;ai-generated" TIMEOUT 300 ENVIRONMENT "QTEST_FUNCTION_TIMEOUT=120000")   # add_testの後に置く。executableの作り方はai-generated-unit-tests.mdの手順6
   # QTEST_FUNCTION_TIMEOUTはQtTestの関数1つあたりのwatchdog（ms）。TIMEOUT（秒）より短くする（quality/test-automation-framework.mdの手順3）
   ```
   ```bash
   set -o pipefail
   cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build-new.log"
   ctest --test-dir "$BUILD" -N -L integration | tee "$EV/ctest-n-integration.txt" | grep 'Total Tests:'   # 1以上であること
   ```
8. 期待値の承認を`testing/create-test-strategy.md`の実行手順8eで得る。
9. 承認済みのtestを`testing/create-test-strategy.md`の実行手順8aと8fで、`TST=tests/tst_boundary`として関数単位で実行する。結果は`results/tst_boundary.xml`と`results/tst_boundary-exit.txt`に出る。
10. 有効性を確認する（seeded defect）。承認済みのtestだけを対象に、`testing/create-test-strategy.md`の実行手順8bを`TST=tests/tst_boundary`で実行する。このPlaybook固有のdefectは、境界実装への応答の取り違え、error pathのsignal未発行、schemaの列欠落のいずれかで、境界ごとに1件以上入れる。検出しないtestは書き直し、手順8からやり直す。
11. secret混入を`testing/create-test-strategy.md`の実行手順8cで確認する。
12. flaky判定を`testing/create-test-strategy.md`の実行手順8gで、`SEL='-L integration'`、`JOBS=4`、`TAG=repeat`として行う。integration testはtimingに依存しやすいので並列実行で測る。failの原因がport競合やfile pathの共有なら、fixtureを一意にして隔離を解除し、再測定する。
13. 既存test全体を再実行し、手順1の`ctest-before.xml`と比べて新たにfailしたtestが無いことを確認する（`--output-junit "$EV/results/ctest-after.xml"`、比較方法は`testing/ai-generated-unit-tests.md`の手順12と同じ）。

## 判定基準
- pass: 各testの`oracle.md`の行に出典と`decision-log.md`の承認行idがある。fixtureが合成dataのみで外部hostへ接続しない。手順9で`exit=0`かつ`<failure`が0件。scratch worktreeのseeded defectで各境界につき1件以上、`failures≥1`の検出がある。手順10の後で`git status --short`が`status-before-seed.txt`と一致する。N回（既定20回、`-j4`）fail 0回かつquarantine 0件。既存testで新たにfailしたものが無い。
- fail: `sleep`/`QTest::qWait`の固定待ちだけで同期しているtestが残る。seeded defectで検出しないtestが残る。承認行の無い期待値がQSKIP無しでsuiteに入っている。seed後に対象working treeの差分が変わった。
- 未判定: 境界の相手側を代替できず、実機や外部serviceへの承認も無い（該当workflowは「未検証」として報告する）。`ctest -N -L integration`が0件。quarantineが1件以上ある。
- AI生成testに共通の条件: `testing/create-test-strategy.md`の実行手順8の「AI生成testに共通の条件」を満たす。
- 人が確認する3点:
  - `boundaries.md`の各境界に、`oracle.md`の行と`seeded-defects.md`の検出行が1つ以上あるか。
  - fixtureの説明に、外部hostへの接続が無く合成dataだけであることが書かれ、`secret-scan-files.txt`が空か理由付きか。
  - （PMが確認できる点）`results/repeat-summary.txt`が`jobs=4 runs=20 failures=0`で、`boundaries.md`の境界の数のうちtestを作った数・作らなかった数が要約1行目と合うか。

## 証拠
- `<evidence-root>/ai-generated-integration-tests/`に保存する。
  - `boundaries.md`、`boundary-*.txt`、`oracle.md`、`seeded-defects.md`、`seed-*.patch`、`tests-under-review.patch`、`status-*.txt`
  - `results/`（QtTest XML、`seed-*-summary.txt`、`repeat.log`、`repeat-summary.txt`、`ctest-before.xml`、`ctest-after.xml`）、`ctest-n-integration.txt`
  - `scanned-files.txt`、`secret-scan-files.txt`、`findings.md`、`quarantine.md`
  - fixtureの説明（合成dataの生成方法）
- 必須の共通file: `environment.yaml`（代替serviceのversion、`GST_DEBUG`等の環境変数）、`evidence.md`、`measurements.csv`（`metric`はtest_count_added、seeded_defect_detected、repeat_fail_count、run_time）、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- `QT_MEDIA_BACKEND`: qtmultimedia/src/multimedia/platform/qplatformmediaintegration.cppの環境変数の読み取り。v6.4.3、v6.5.3、v6.8.3、v6.9.3、v6.10.2にあり、v6.2.4とv6.3.2の同fileには無く、backendは`using PlatformIntegration`で1つに決まる。
- `QProcess::start(program, arguments)`、`start(OpenMode)`、`startCommand()`: v6.10.2 qtbase/src/corelib/io/qprocess.h。
- 8d〜8gの共通手順: `testing/create-test-strategy.md`の根拠節。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 期待値の承認待ちが残り、userから回答が得られない（承認済みの分だけで報告し、残りは`pending`として未判定に数える）。外部serviceや実機への接続承認が無い。commitの承認が必要になった。seed後に対象working treeの差分が開始前と一致しない。
- escalation: 境界のprotocolやschemaが文書化されておらず、実装の挙動を仕様とみなしてよいかをuserが判断できない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜12時間（fixture作成、seeded defect、flaky判定のN回実行を含む）、人の指示と確認 2〜4時間（期待値の承認）、承認待ちの暦日 1〜5日（期待値、外部serviceや実機への接続、commitの承認）。境界の数と、外部serviceや実機への接続が要るかどうかで大きく変わる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=部品間のつなぎ目のtestを何本作り、安定して通るか、2行目=この作業が証明しないこと（外部serverや実機を使っていない）、3行目=本番との環境差（合成dataと実data）、4行目=対象の境界の数とCIへの影響、5行目=保守の工数、6行目=risk上位3つ、7行目=このtestを採用するか、判断者と期限、8行目=担当と次の報告日。
- 固有項目: 境界とworkflowの一覧、fixtureの構成、seeded defectの検出結果、repeat結果（Nとfail数）、quarantine一覧、未検証のworkflowとその理由、見つかったbugと曖昧仕様。

## 次のPlaybook
- testがfailし、product bug / Qt bug / test bug / 環境差を切り分ける → `testing/investigate-test-failures.md`。`results/`と`findings.md`を引き継ぐ。
- QML↔C++境界の設計上の問題（ownership、thread affinity）が見つかった → `architecture/review-qml-cpp-boundary.md`。`boundaries.md`を引き継ぐ。
- GStreamer pipelineの挙動が原因と疑われる → `embedded/gstreamer-qt-debugging.md`。fixtureのpipeline定義と`GST_DEBUG` logを引き継ぐ。
- 単体で閉じる未coverage領域が残る → `testing/ai-generated-unit-tests.md`。`oracle.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
