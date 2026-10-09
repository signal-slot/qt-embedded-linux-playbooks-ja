# Qt製品のtest automation基盤を作る

## 目的
unit、integration、GUI、hardware testをCIで同じ手順で実行し、結果、log、screenshot、core dumpを回収してfailureを診断できる基盤を作る。

## 前提条件
- 対象projectがCMake（ctest）またはqmakeでtestをbuildできる。
- `ctest --output-junit`はCMake 3.21以降、`ctest --test-dir`は3.20以降が必要なので、`cmake --version`で確認する。
- CI設定（`.gitlab-ci.yml`、`.github/workflows/*.yml`、Jenkinsfile等）の変更は、userの依頼範囲内で行う。
- 実機（hardware test）への接続は承認を得る。
- 回収経路の確認に使う意図的なfail（sourceを壊す実験）は、対象working treeではなく`$SCRATCH`配下の`git worktree`で行う。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるstepは、`hardware` labelのtestの実行だけである。用語（quarantine）は`GLOSSARY.md`のとおり。
- test binaryがtarget向けのcross buildだけの場合は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従い、実行手順3でtarget上の実行方法を決める。

## 入力
- userから: CIの種類、runnerのOS/display server、test種別ごとの実行要否、artifactの保存期間、実機の有無。
- 前のPlaybookから: `testing/create-test-strategy.md`のtest種別と責任範囲、`environment.yaml`。

## 実行手順
1. 変数を初期化し、現状のtest定義を棚卸しする。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/test-automation-framework"; mkdir -p "$EV" "$EV/results"
   SRC="$(git rev-parse --show-toplevel)"; BUILD="${SCRATCH:?}/build-ta"
   git -C "$SRC" status --short > "$EV/status-start.txt"
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=Debug && cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build.log"
   ctest --test-dir "$BUILD" -N | tee "$EV/test-inventory.txt" | grep 'Total Tests:'
   ctest --test-dir "$BUILD" --print-labels | tee "$EV/test-labels.txt"
   ```
   `Total Tests:`の数と、labelの有無を記録する。`Total Tests: 0`ならtestがctestへ登録されていないので、以降の判定は未判定とする。qmake projectでは`find "$SRC" -name 'tst_*.pro'`で列挙し、`make check`の有無を確認する。
2. test種別をlabelで分ける。`CMakeLists.txt`の`add_test`に`LABELS`、`TIMEOUT`、`QTEST_FUNCTION_TIMEOUT`を付ける（変更はuserの依頼範囲内）。test executableが無い場合は、Qt 6は`qt_add_executable(tst_parser tst_parser.cpp)`と`target_link_libraries(tst_parser PRIVATE Qt6::Test <対象>)`、QMLのQt Quick Testは`QUICK_TEST_MAIN`のexecutableと`add_test(NAME tst_qml COMMAND tst_qml -input <qml dir>)`、Qt 5は`add_executable`と`Qt5::Test`で作る（雛形は`testing/ai-generated-unit-tests.md`の手順6）。Qt本体の`qt_internal_add_test`はQtのbuild用で、利用側では使えない。
   ```cmake
   add_test(NAME tst_parser COMMAND tst_parser)
   set_tests_properties(tst_parser PROPERTIES LABELS "unit" TIMEOUT 120 ENVIRONMENT "QTEST_FUNCTION_TIMEOUT=60000")
   set_tests_properties(tst_mainwindow PROPERTIES LABELS "gui" TIMEOUT 600
                        ENVIRONMENT "QT_QPA_PLATFORM=offscreen;QTEST_FUNCTION_TIMEOUT=240000")
   ```
   実機が要るtestは`hardware` labelにし、既定の実行から`-LE hardware`で外す。変更後に`ctest --test-dir "$BUILD" -N -L <label>`の件数をlabelごとに記録し、label無しのtestが0件であることを確認する。
3. 標準の実行commandを決め、`run-tests.sh`にする。
   ```bash
   set -o pipefail
   touch "$EV/start.stamp"
   QT_QPA_PLATFORM=offscreen TEST_ARTIFACT_DIR="$EV/results/screenshots" \
     ctest --test-dir "$BUILD" -j"$(nproc)" --timeout 600 -LE hardware --output-on-failure \
     --output-junit "$EV/results/ctest.xml" 2>&1 | tee "$EV/results/ctest.log"
   ```
   `QTEST_FUNCTION_TIMEOUT`はQtTestの関数1つあたりのwatchdog（ms）で、未設定時は300000 ms、超えるとstack traceを出して`Test function timed out`で止まる（documented、実装の位置は証拠節）。ctestの`TIMEOUT`（unitの120秒等）や`--timeout 600`がこれより短いと、ctestが先にprocessをkillし、どの関数で止まったかとstackが残らない。そのため手順2のとおり、labelごとに`QTEST_FUNCTION_TIMEOUT`をctestのtimeoutより短く設定する（ctestのtimeoutはexecutable全体に掛かるので半分程度。半分は経験則による仮置きで、userと合意して`decision-log.md`に書く）。Qt 6.11.2とctest 4.3.5で、`TIMEOUT 20`と`QTEST_FUNCTION_TIMEOUT=5000`の組でhangした関数が`Test function timed out`とstack traceを残すことを確認した。GUI testを`-j`で並列にする場合、同じdisplayやfile pathを共有しないことを確認する。
   test binaryがtarget向けで開発PCで実行できない場合は、次の順で実行方法を決め、`decision-log.md`に書く。(1) 同じsourceをhost向けQtでbuildできるtest（hardware非依存のlibraryとtest）はhostで実行する（`build-<playbook名>-host`）。(2) 残りはtest binaryをtargetへcopyし、`ssh <target> 'cd /tmp/tests && timeout 600 ctest --output-junit ctest.xml'`で実行する。targetに`ctest`が無ければtest binaryを直接`-o <名前>.xml,junitxml`付きで実行し、XMLを持ち帰る。targetの`timeout`がbusyboxなら`COMMON-QT.md`の「target上の道具」の読み替えに従う。(3) targetが使えずCPU命令だけが違う場合は、`qemu-<arch> -L <sysroot>`（qemu-user）で実行してよいが、GPU、input、timingを含むtestは結果に使わない。targetへの接続とcopyは承認対象である。
4. QtTestのXML出力を併用する。ctestのJUnitはtest executable単位なので、関数単位の結果が要る場合はQtTest binaryへ直接optionを渡す。形式はQt 5.15とQt 6のどちらでも`junitxml`を使う。
   ```bash
   "$BUILD/tests/tst_parser" -o "$EV/results/tst_parser.xml,junitxml" -o -,txt
   # junitxmlはQt 5.15とQt 6の両方で受理。xunitxmlはQt 6.10で"WARNING: xunitxml is deprecated"（根拠は証拠節）
   ```
   `add_test`の`COMMAND`に上記optionを含めると、ctestとQtTestの両方の結果が残る。失敗時は`-v2`または`-vs`（signal dump）を付けて再実行できることを手順書に書く。
5. core dumpを回収できるようにする。回収の基準時刻は、手順3でtest実行前に作った`start.stamp`とする（test後に書かれる`ctest.xml`を基準にすると、test中に出たcoreが除外される）。
   ```bash
   set -o pipefail
   ulimit -c unlimited; cat /proc/sys/kernel/core_pattern | tee "$EV/results/core_pattern.txt"
   find "$BUILD" -name 'core*' -type f -newer "$EV/start.stamp" | tee "$EV/results/core-files.txt"
   ```
   `core_pattern`が`|/usr/lib/systemd/systemd-coredump`ならtest後に`coredumpctl list --since=-1h`と`coredumpctl dump <PID> -o "$EV/results/core.<PID>"`で取り出す。`core`または`core.%p`ならtest実行directoryに生成されるので、上の`find`で集める。container runnerでは`core_pattern`がhost側の設定なので、変更できない場合はその旨を`decision-log.md`へ書く。取り出したcoreは`gdb -batch -ex 'thread apply all bt' "$BUILD/tests/tst_x" "$EV/results/core.<PID>" > "$EV/results/bt-<PID>.txt"`でbacktraceを保存し、user dataをmaskする。
6. screenshotを回収できるようにする。失敗時の画面はtest内で取る方法に一本化する。test共通のhelperを作り、`cleanup()`で`QTest::currentTestFailed()`がtrueのとき、`QWidget::grab()`または`QQuickWindow::grabWindow()`の結果を、環境変数`TEST_ARTIFACT_DIR`配下へ`<test名>-<関数名>-<timestamp>.png`で`QImage::save()`する。Qt Quickでは`QT_QUICK_BACKEND=software`を設定するとGPU無しで描画できる（Qt 5.15、Qt 6共通）。`xvfb-run -a --server-args="-screen 0 1920x1080x24"`は、CI runnerで`QT_QPA_PLATFORM=xcb`が必要なtestにdisplayを与える目的にだけ使い、xvfb-runの終了後に画面を取らない（commandが終わるとXvfbも終わる）。開発PCでの起動は`COMMON.md`に従い、vncは目視用として自動testの既定にはしない。
7. 環境を記録するstepを加える。各CI jobの先頭で、`COMMON-QT.md`の「host上のQt tool」に従って`export PATH="${QT_PREFIX:?}/bin:$PATH"`を実行してから`qtpaths --query`（Qt 5.15は`qmake -query`。distroのpackageでは`qtpaths6`）、`c++ --version`、`echo $QT_QPA_PLATFORM`、`fc-list | wc -l`、`glxinfo -B`（GPUがある場合）を`$EV/results/environment.txt`（CIではartifact directory配下）へ出力する。
8. flaky検出とquarantineの共通手順。testing/*とquality/*の他のPlaybookはこのstepを参照し、判定回数と隔離方式を再定義しない。nightlyまたはPR前に固定回数N回（既定N=20）の独立実行を行い、test単位のfail数を数える。`--repeat until-fail`は最初のfailで止まるので、fail率には使わない。他のPlaybookでは`ctest`の`-L`と`-j`を対象に合わせて変え、`results/repeat-summary.txt`へ`runs=N failures=<数>`を書く。
   ```bash
   set -o pipefail
   N=20; for i in $(seq 1 "$N"); do
     ctest --test-dir "$BUILD" -L unit --output-junit "$EV/results/repeat-$i.xml" > /dev/null 2>&1; done
   cat "$EV/results"/repeat-*.xml | grep -oE '<testcase name="[^"]+"[^>]*status="fail"' \
     | sed -E 's/<testcase name="([^"]+)".*/\1/' | sort | uniq -c | sort -rn | tee "$EV/results/repeat-fail-counts.txt"
   ```
   N回fail 0回から言えるのは、flake率が95%信頼で約3/N未満であることだけである（N=20で約14%、N=50で約6%）。出典は二項分布の式で、fail率pのtestがN回すべてpassする確率`(1-p)^N`が0.05となるpは`1-0.05^(1/N)`、Nが大きいとき約3/N（"rule of three"）。既定N=20は、1回数秒のtestをnightlyで回せる回数として置いた経験則による仮置きで、userがより低いflake率を求める場合はNを増やし、`decision-log.md`に書く。1回でもfailしたtestは隔離し、`$EV/quarantine.md`へ`test,fail数/N,jobs,方式（label quarantine / QEXPECT_FAIL）,設定箇所file:line,解除手順,所有者,隔離期限,原因の仮説`を書く。隔離は、既存のlabelに`quarantine`を足す方式に統一する（例: `set_tests_properties(<test> PROPERTIES LABELS "<既存のlabel>;quarantine")`）。通常のjobは`ctest -LE quarantine`、nightly等の別jobは`ctest -L quarantine`で実行し続け、fail率の推移を記録する。関数単位で隔離する場合は、testを実行したまま`QEXPECT_FAIL("", "<bug ID>: <理由>", Continue)`を書く。`DISABLED` propertyはctestが実行しない（`status="disabled"`）のでfail率を追えず、build自体ができないtestに限る（`deployment/ci-cd-for-qt.md`の手順7）。`QTRY_*`のtimeout不足に見えるfailは、`QTRY_COMPARE_WITH_TIMEOUT`で延ばす前に、待つ条件が正しいかを確かめる。隔離したtestは`testing/investigate-test-failures.md`へ回す。ctest 4.3.5で、`DISABLED`のtestがJUnitに`status="disabled"`で残り実行されないこと、`-LE quarantine`/`-L quarantine`でlabelごとに分けて実行できることを確認した。
9. artifactの保存を設定する。`$EV/results/`に相当するCI上のdirectory（`ctest.xml`、QtTest XML、screenshot、core backtrace、`environment.txt`）と`$BUILD/Testing/Temporary/LastTest.log`を保存対象にする。GitLab CIなら`artifacts: paths:`と`artifacts: reports: junit:`、GitHub Actionsなら`actions/upload-artifact`を使う。保存前に`COMMON.md`の秘密情報maskを適用する。
10. 回収経路を、意図的なfailで2種類とも確認する。sourceを壊す実験なので、scratch worktreeで行う。
    ```bash
    set -o pipefail
    WT="$SCRATCH/probe"; git -C "$SRC" worktree add --detach "$WT" HEAD
    # WT内のtest 1本に次の2関数を追加する
    #   void probeScreenshot() { <windowを表示>; QVERIFY(false); }   // cleanup()でscreenshotが出ること
    #   void probeCore()       { abort(); }                           // core dumpが出ること
    git -C "$WT" diff > "$EV/probe.patch"; test -s "$EV/probe.patch"
    cmake -S "$WT" -B "$WT-build" -DCMAKE_BUILD_TYPE=Debug && cmake --build "$WT-build" -j"$(nproc)" 2>&1 | tee "$EV/results/probe-build.log"
    touch "$EV/probe.stamp"; ulimit -c unlimited
    (cd "$WT-build/tests" && TEST_ARTIFACT_DIR="$EV/results/probe" QT_QPA_PLATFORM=offscreen ./tst_x probeScreenshot); echo "screenshot-probe exit=$?"
    (cd "$WT-build/tests" && QT_QPA_PLATFORM=offscreen ./tst_x probeCore); echo "core-probe exit=$?"
    ls "$EV/results/probe"/*.png | wc -l
    find "$WT-build" -name 'core*' -type f -newer "$EV/probe.stamp" | wc -l   # systemd-coredumpならcoredumpctl list --since=-10min
    git -C "$SRC" worktree remove --force "$WT"; rm -rf "$WT-build"
    git -C "$SRC" status --short | diff "$EV/status-start.txt" - && echo "source tree unchanged"
    ```
    `screenshot-probe`はexit≠0でpngが1件以上、`core-probe`はexit≠0（SIGABRTで通常134）でcoreが1件以上、かつそのcoreから手順5のbacktraceが取れることを、それぞれ確認する。どちらか一方だけでは回収経路の確認にならない。
11. 手順3〜9をlocalで1回通し、同じcommandをCIで1回通す。両方の`ctest.xml`の`tests=`の値を比較し、test数が一致することを確認する。

## 判定基準
- pass: `ctest -N`の全testがlabel付きで（label無し0件、`Total Tests:`1以上）、標準commandがlocalとCIで同じtest数を実行し、`ctest.xml`がCIのtest reportとして認識され、手順10でscreenshotとcore backtraceの両方を回収でき、手順10の後で`git status --short`が`status-start.txt`と一致し、手順8でfail 0回かつquarantine 0件である。
- pass: 全labelで`QTEST_FUNCTION_TIMEOUT`（ms）がctestの`TIMEOUT`（秒）より短く設定されている。
- fail: CI runnerで`QT_QPA_PLATFORM=offscreen`でもGUI testが起動せず（`could not find or load the Qt platform plugin`）、Qt pluginの配置を直せない。
- 未判定: hardware testを実機無しで検証した場合、`hardware` labelの実行は未検証として報告する。quarantineが1件以上ある場合、flaky検出は未判定とする。`core_pattern`を変更できずcoreが出ない場合、core回収は未判定とする。
- 人が確認する3点:
  - `test-labels.txt`と`ctest -N -L <label>`の件数の合計が`test-inventory.txt`の`Total Tests:`と一致し、label無しが0件か。
  - `results/probe/`にpngがあり、`results/bt-<PID>.txt`に`probeCore`のframeがあるか（回収経路の実物）。
  - （PMが確認できる点）`test-inventory.txt`の`Total Tests:`が要約1行目のtest数と同じで、`results/repeat-fail-counts.txt`に載ったtestの数と`quarantine.md`（隔離したtest）の行数が合うか。

## 証拠
- `<evidence-root>/test-automation-framework/`に保存する。
  - `test-inventory.txt`、`test-labels.txt`、`start.stamp`、`results/`（`ctest.xml`、`ctest.log`、QtTest XML、`repeat-*.xml`、`repeat-fail-counts.txt`、`environment.txt`、`core_pattern.txt`、`core-files.txt`、screenshot、backtrace、`probe/`）
  - `quarantine.md`、`run-tests.sh`（標準実行script）、`probe.patch`、`status-start.txt`、CI設定のdiff
- 必須の共通file: `environment.yaml`、`evidence.md`、`measurements.csv`（`metric`はtest_count、pass_count、fail_count、run_time、repeat_fail_count）、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- `QTEST_FUNCTION_TIMEOUT`の既定300000 msと読み取り: v5.15.19、v6.10.2 qtbase/src/testlib/qtestcase.cppの`defaultTimeout()`。
- 判定に使う文言`Test function timed out`: 5.15.19 qtbase/src/testlib/qtestcase.cpp:1100、6.10.2 同:1258。
- `QTest::currentTestFailed()`: v5.15.19、v6.10.2 qtbase/src/testlib/qtestcase.h。
- `junitxml`の受理: v5.15.19、v6.10.2 qtbase/src/testlib/qtestcase.cppの`qtest_qParseArgs()`。判定に使う`xunitxml`の非推奨警告`WARNING: xunitxml is deprecated`: 6.10.2 同:761、:804。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: CI設定や`CMakeLists.txt`の変更が依頼範囲外。共用runnerへの接続承認が無い。`core_pattern`をrunnerで変更できず、core回収を諦める判断をuserに求める必要がある。
- escalation: 実機farmのprovisioning（電源制御、flash）が必要で、既存の仕組みが無い。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1〜2日（flaky判定のN回実行、意図的なfailによる回収経路の確認、localとCIでの1回ずつの実行を含む）、人の指示と確認 2〜6時間、承認待ちの暦日 1〜5日（CI設定、共用runnerへの接続、`core_pattern`の承認）。test suite 1回の実行時間とCI 1回の待ち時間で大きく変わる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=testがCIで同じ手順で走り、失敗時に記録（log、画面、core dump）を回収できるか、2行目=この作業が証明しないこと（実機で回していないhardware test等）、3行目=本番との環境差（CIと実機）、4行目=影響するtestの数と開発の流れ、5行目=構築と保守の工数、CI資源の費用、6行目=risk上位3つ、7行目=この基盤を採用するか、判断者と期限、8行目=担当と次の報告日。
- 固有項目: test種別とlabelの対応表、標準実行command、artifact一覧と保存先、core dump/screenshot回収の確認結果、quarantine一覧、未検証のplatform。

## 次のPlaybook
- repeat実行でflaky testが1本見つかった → `testing/investigate-test-failures.md`。複数見つかった → `testing/improve-existing-test-suite.md`。`repeat-fail-counts.txt`、`quarantine.md`を引き継ぐ。
- CI pipeline全体（build cache、cross compile、deploy）の整備が必要 → `deployment/ci-cd-for-qt.md`。`run-tests.sh`とCI設定のdiffを引き継ぐ。
- 基盤ができたのでcoverageを取る → `quality/code-coverage.md`。`run-tests.sh`を引き継ぐ。
- Squish suiteを基盤へ載せる → `quality/squish-test-automation.md`。artifact保存先を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
