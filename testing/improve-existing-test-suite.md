# 既存Qt test suiteを改善する

## 目的
遅い、flaky、重複、実装詳細に結合したtestを測定に基づいて特定し、検出力を落とさずに実行時間とfail率を下げる。

## 前提条件
- 対象projectをlocalでbuildし、`ctest`またはQtTest binaryで既存testを実行できる。
- `ctest --test-dir`はCMake 3.20以降、`--output-junit`は3.21以降が必要なので、`cmake --version`で確認する。無い場合は`Testing/Temporary/LastTest.log`から時間を取る。
- testの変更は対象repositoryの変更なので、userの依頼範囲内で行い、commitは承認を得る。
- 期待動作を変えない。testを通すために期待値を変える場合は、仕様の出典を示してuserの承認を得る。
- 新しいtestの追加はこのPlaybookでは行わない。追加は`testing/ai-test-generation-from-bug-history.md`などのtest作成Playbookへ回す。
- 検出力の確認に使うseeded defectは、対象working treeではなく`$SCRATCH`配下の`git worktree`で行う。用語（seeded defect、quarantine）は`GLOSSARY.md`のとおり。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるstepは無い。testがtarget向けのcross buildだけの場合は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従い、実行方法を`quality/test-automation-framework.md`の実行手順3で決める。

## 入力
- userから: 対象suite、改善の目標（実行時間、fail率）、変更してよい範囲、既知のflaky test。
- 前のPlaybookから: `testing/create-test-strategy.md`の`inventory-*.txt`、`testing/investigate-test-failures.md`の分類結果、`quality/test-automation-framework.md`の`quarantine.md`（あれば）、`environment.yaml`。

## 実行手順
1. 基準を測る。実行時間はctestのJUnit XMLから、fail率はN回の独立実行から取る。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/improve-existing-test-suite"; mkdir -p "$EV" "$EV/results"
   SRC="$(git rev-parse --show-toplevel)"; BUILD="${SCRATCH:?}/build-im"
   git -C "$SRC" status --short > "$EV/status-start.txt"
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=Debug && cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build-before.log"
   ctest --test-dir "$BUILD" -N | tee "$EV/ctest-n.txt" | grep 'Total Tests:'   # 1以上であること
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$BUILD" --output-on-failure \
     --output-junit "$EV/results/before.xml" 2>&1 | tee "$EV/results/before.log"
   sed -nE 's/.*<testcase name="([^"]+)"[^>]* time="([^"]+)".*/\2 \1/p' "$EV/results/before.xml" | sort -gr | head -20 | tee "$EV/results/before-slowest.txt"
   # ctest 4.3.5の--output-junitは<testcase name=".." classname=".." time="0.204305" status="run">を出す（手元で確認）
   N=20; for i in $(seq 1 "$N"); do
     QT_QPA_PLATFORM=offscreen ctest --test-dir "$BUILD" --output-junit "$EV/results/before-repeat-$i.xml" > /dev/null 2>&1; done
   cat "$EV/results"/before-repeat-*.xml | grep -oE '<testcase name="[^"]+"[^>]*status="fail"' \
     | sed -E 's/<testcase name="([^"]+)".*/\1/' | sort | uniq -c | sort -rn | tee "$EV/results/before-fail-counts.txt"
   ```
   test名、所要時間、test単位のfail数/Nを`measurements.csv`へ書く（`condition=before`）。N（既定20）とfail数の解釈は`quality/test-automation-framework.md`の実行手順8のとおり。
2. slow testを分類する。`before-slowest.txt`の上位20件について、時間の内訳が起動（`initTestCase`）、固定待ち、外部依存、data量のどれかをsourceから判定し、`$EV/findings.md`へ書く。
   ```bash
   set -o pipefail
   grep -rnE 'QTest::qWait\(|QTest::qSleep\(|QThread::sleep|QThread::msleep|usleep\(|sleep\(' "$SRC/tests" | tee "$EV/results/fixed-waits.txt" | wc -l
   ```
   Qt Quick Testでは`wait(`を同様に数える。関数単位の時間が要る場合は、QtTest binaryを`-o <file>,junitxml`で実行し、XMLの`<testcase`の`time`を見る。
3. flaky testを分類する。`before-fail-counts.txt`に載ったtestについて、同期（`qWait`固定待ち、`QSignalSpy::wait`のtimeout不足）、共有state（`QSettings`、temp file、port）、順序依存、環境差（font、DPI、locale）のどれかを判定する。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$BUILD" --schedule-random --output-on-failure 2>&1 | tee "$EV/results/random-order.log"
   ```
   `--schedule-random`が並べ替えるのはctestのtest（executable）単位だけで、1つのtest class内の関数の順序依存は検出できない（QtTestにはtest関数をshuffleするoptionが無い。実装の観察）。class内の順序依存は、関数を1つずつ`./tst_x <関数名>`で単独実行してpassするかで確認する。
4. 重複testを探す。対象関数と入力dataの組み合わせで比較する。関数名の一致だけでは重複と判断しない（別classの同名関数は重複ではない）。
   ```bash
   find "$BUILD/tests" -type f -perm -u+x -name 'tst_*' ! -path '*_autogen*' ! -path '*CMakeFiles*' | sort | while read -r t; do
     timeout 60s env QT_QPA_PLATFORM=offscreen "$t" -functions | sed -e 's/()$//' -e "s|^|$(basename "$t") |"; done > "$EV/results/test-functions.txt"
   grep -rnE 'QTest::(newRow|addRow)\(' "$SRC/tests" > "$EV/results/data-rows.txt"
   wc -l < "$EV/results/test-functions.txt"   # 1以上であること
   ```
   各test関数について、呼んでいるproduct側の関数（対象関数）と、`_data()`の行の入力値を読み、`$EV/duplicate-matrix.md`へ`test binary,test関数,対象関数,入力data,検証内容`の表にする。対象関数・入力data・検証内容の3つが一致する組だけを重複候補とし、どちらを残すかの理由を`findings.md`へ書く。
5. 実装詳細に結合したtestを探す。private memberへのaccess、`#define private public`、`friend class tst_`、内部signalの順序への依存を検索する。
   ```bash
   set -o pipefail
   grep -rnE '#define private public|friend class tst_|->d_func\(\)|QMetaObject::invokeMethod\([^)]*"[a-z_]+"' "$SRC/tests" "$SRC/src" | tee "$EV/results/coupling.txt" | head
   ```
   public behaviorで同じことを確認できるtestへ書き換える候補を`findings.md`へ書く。
6. 外部依存を隔離する。network、DB、file system、時刻、乱数へ直接依存するtestを探し、local stub（`QTcpServer`、SQLite `:memory:`、`QTemporaryDir`）または注入可能なclockへ置き換える候補を書く。
   ```bash
   set -o pipefail
   grep -rnE 'QNetworkAccessManager|QSqlDatabase::addDatabase|QDateTime::currentDateTime|qrand\(|QRandomGenerator::global' "$SRC/tests" | tee "$EV/results/external-deps.txt" | head
   ```
7. 改善を適用する（userの依頼範囲内）。優先順位は、flaky除去、固定待ちの`QTRY_COMPARE`/`QTRY_VERIFY`/`QSignalSpy::wait`への置換、fixtureの共通化（`init()`/`cleanup()`、`initTestCase()`の活用）、重複削除、slow testのdata縮小の順とする。Qt 6.4以降では`QCOMPARE_EQ`等で比較の意図を明示できる。flakyの原因と判明したproduct bugにregression testを足す場合は、このPlaybookでは書かず、`testing/ai-test-generation-from-bug-history.md`へ候補として渡す。
8. 削除・統合したtestがある場合、検出力が落ちていないことをseeded defectで確認する。削除したtestごとに、そのtestがfailするseedをscratch worktreeで作り、改善前のsuiteでは削除したtestが検出し、改善後のsuiteでは残ったtestが検出することを確認する。worktreeの準備、`git status`の比較、関数名の扱い（`-functions`の括弧を外す、`Unknown test function`の行を検出に数えない）は`testing/create-test-strategy.md`の実行手順8bと同じで、ここでは同じseedを改善前後の2つのsuiteに当てる点だけが違う。
   ```bash
   set -o pipefail
   n=001; WT="$SCRATCH/seed-$n"
   git -C "$SRC" status --short > "$EV/status-before-seed.txt"
   git -C "$SRC" worktree add --detach "$WT" HEAD                       # 改善前のsuite（HEAD）
   # ここでWT内のproduct sourceを1箇所だけ編集する
   git -C "$WT" diff > "$EV/seed-$n.patch"; test -s "$EV/seed-$n.patch"
   cmake -S "$WT" -B "$WT-build" -DCMAKE_BUILD_TYPE=Debug && cmake --build "$WT-build" -j"$(nproc)" 2>&1 | tee "$EV/results/seed-$n-before-build.log"
   QT_QPA_PLATFORM=offscreen "$WT-build/tests/tst_old" removedFunction -o "$EV/results/seed-$n-before.xml,junitxml" -o -,txt
   echo "before exit=$? failures=$(grep -c '<failure' "$EV/results/seed-$n-before.xml")" | tee "$EV/results/seed-$n.txt"
   git -C "$WT" checkout -q -- . && git -C "$SRC" diff --binary HEAD > "$EV/improvement.patch"
   git -C "$WT" apply "$EV/improvement.patch" && git -C "$WT" apply "$EV/seed-$n.patch"   # 改善後のsuite + 同じseed
   cmake --build "$WT-build" -j"$(nproc)" 2>&1 | tee "$EV/results/seed-$n-after-build.log"
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$WT-build" -R '^tst_new$' --output-on-failure \
     --output-junit "$EV/results/seed-$n-after.xml" 2>&1 | tee -a "$EV/results/seed-$n.txt"
   grep -c 'status="fail"' "$EV/results/seed-$n-after.xml" | sed 's/^/after failing tests=/' | tee -a "$EV/results/seed-$n.txt"
   git -C "$SRC" worktree remove --force "$WT"; rm -rf "$WT-build"
   git -C "$SRC" status --short | diff "$EV/status-before-seed.txt" - && echo "source tree unchanged"
   ```
   `before`で`failures≥1`、`after failing tests≥1`なら検出力は保たれている。`before`で検出しないseedは、削除したtestの検出対象を表していないので作り直す。改善で新規作成したfileがある場合は、`git -C "$SRC" ls-files --others --exclude-standard`のfileもworktreeへ写す。line coverageは重複testを削除しても下がらないので、検出力の根拠にしない。
9. 変更ごとに全体を再実行し、既存のpassがfailへ変わっていないことを確認する。すべての変更後に再buildし、手順1を`after`で再実行して記録する。
   ```bash
   set -o pipefail
   cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build-after.log"
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$BUILD" --output-on-failure \
     --output-junit "$EV/results/after.xml" 2>&1 | tee "$EV/results/after.log"
   ```
   N回実行とfail数の集計は手順1と同じcommandで`after-repeat-*.xml`、`after-fail-counts.txt`へ出す。

## 判定基準
- pass: `measurements.csv`にtest単位の実行時間とfail数/Nがbefore/afterでそろい、`after-fail-counts.txt`が空でquarantine 0件、固定待ちの件数がbeforeより減っているか残した理由が`findings.md`にあり、削除・統合したtestごとに手順8のseedで改善前後とも検出している。手順8の後で`git status --short`が`status-before-seed.txt`と一致する。既存のpassがfailへ変わっていない。
- fail: 変更後に既存testが新たにfailし、原因を特定できない。期待値を出典無しに変更した。削除したtestが検出していたseedを、残ったtestが検出しない。
- 未判定: `ctest -N`が0件。N回の実行でも再現しないflakyがCIでのみ出る（CI runnerでの再現は`quality/test-automation-framework.md`の範囲として報告する）。testを隔離して`after-fail-counts.txt`を空にした場合。
- 人が確認する3点:
  - （PMが確認できる点）要約1行目の実行時間とfail率の修正前後の値が`measurements.csv`と同じで、削除・統合したtestの数が`findings.md`と同じか。
  - `findings.md`で削除・統合したtestごとに、`results/seed-<n>.txt`の`before ... failures≥1`と`after failing tests≥1`の両方があるか。
  - `after-fail-counts.txt`が空で、それが隔離ではなく修正によるものか（`quarantine.md`に新しい行が無いか）。

## 証拠
- `<evidence-root>/improve-existing-test-suite/`に保存する。
  - `results/`（`before.xml`、`before-slowest.txt`、`before-repeat-*.xml`、`before-fail-counts.txt`、`random-order.log`、`after.xml`、`after-repeat-*.xml`、`after-fail-counts.txt`、`fixed-waits.txt`、`test-functions.txt`、`data-rows.txt`、`seed-*`）
  - `findings.md`（slow/flaky/重複/結合/外部依存の一覧と処置）、`duplicate-matrix.md`、`seed-*.patch`、`improvement.patch`、`status-*.txt`、変更のdiff要約
- 必須の共通file: `environment.yaml`、`evidence.md`、`measurements.csv`（`metric`はrun_time、repeat_fail_count、fixed_wait_count、seeded_defect_detected、`condition`はbefore/afterとN）、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- QtTestの`-help`にtest関数のshuffle optionが無い: v6.10.2 qtbase/src/testlib/qtestcase.cppの`qtest_qParseArgs()`が出す`-help`の一覧。
- `-functions`の出力と関数名不一致時の文言: `testing/create-test-strategy.md`の根拠節。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 変更範囲の承認が無い。期待値の変更が必要で出典が無い。commitの承認が必要になった。seed後に対象working treeの差分が開始前と一致しない。
- escalation: flakyの原因がQt本体のevent loopやplatform pluginにあると判断した。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1〜3日（変更前後のsuite全体のN回（既定20）実行と、削除したtestのseeded defectを含む）、人の指示と確認 4〜8時間（変更範囲と期待値の出典の確認）、承認待ちの暦日 1〜5日（変更範囲とcommitの承認）。suite 1回の実行時間で大きく変わる（前後でN回ずつ実行する）。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=実行時間とfail率が修正前後でどう変わったか、2行目=この作業が証明しないこと（検出力を落としていない根拠の範囲）、3行目=本番との環境差（CIの負荷）、4行目=影響するtestの数とCI、5行目=残る改善の工数、6行目=risk上位3つ（削除したtestで見逃すdefect）、7行目=変更を採用するか、判断者と期限、8行目=担当と次の報告日。
- 固有項目: 改善一覧（test名、分類、処置）、実行時間とfail率のbefore/after（Nとfail数）、固定待ちの件数の変化、削除したtestとseedによる検出力の確認結果、regression test候補として渡した項目。

## 次のPlaybook
- flakyなtestが1本だけで、原因がproduct bug / Qt bug / test bug / 環境差のどれか未確定 → `testing/investigate-test-failures.md`。複数のflakyはこのPlaybookで扱う。`before-fail-counts.txt`と`findings.md`を引き継ぐ。
- flakyの原因となったproduct bugにregression testを足す → `testing/ai-test-generation-from-bug-history.md`。`findings.md`の該当行を引き継ぐ。
- 削除や統合で薄くなった領域にtestを足す → `testing/ai-generated-unit-tests.md`。`findings.md`と`duplicate-matrix.md`を引き継ぐ。
- CIでのみ出るflakyを追う → `quality/test-automation-framework.md`。`measurements.csv`を引き継ぐ。
- flakyがQt本体のevent loopやplatform pluginに起因すると疑われ、`debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合 → `debugging/investigate-qt-framework-bug.md`。version条件は、同じLTS系列の最新patch release（商用を含む）で再現すること。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。再現手順と`environment.yaml`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
