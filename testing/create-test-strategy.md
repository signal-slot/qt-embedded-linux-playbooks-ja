# Qt製品のtest戦略を作る

## 目的
test数ではなく、重要なdefectを早く見つけるために、何をunit、integration、GUI、hardware、manualのどれで確認するかを、既存testの実態とcodeのriskから決める。

## 前提条件
- 対象repositoryのsource、build設定、CI設定、既存testを読める。
- 対象projectをlocalでbuildし、既存testを1回実行できる。実行できない場合は、CIの直近の結果（JUnit XMLやlog）をuserから受け取る。
- 戦略の作成は対象repositoryを変更しない。build directoryは`$SCRATCH`配下に、出力は`$EV`配下に作る。test追加は後続のPlaybookで行う。
- 製品やtestがtarget向けのcross buildだけでhostで実行できない場合は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従う。host向けbuildが作れなければ、targetでの実行方法（`ssh`で`ctest`、`ctest`が無ければtest binaryを直接、`qemu-user`）を`quality/test-automation-framework.md`の実行手順3で決め、`strategy.md`に書く。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるstepは無い（hardware testの実行はtest種別として決めるだけで、ここでは実行しない）。用語（test oracle、seeded defect、quarantine）は`GLOSSARY.md`のとおり。

## 入力
- userから: 製品の用途と失敗時の影響（安全、金銭、data loss、UX）、releaseの頻度、CIの制約（実行時間、実機の有無）、既知の弱点。
- 前のPlaybookから: `quality/code-coverage.md`の`measurements.csv`と`uncovered-critical.md`、`consulting/technical-discovery.md`の調査結果、`maintenance/triage-qt-technical-debt.md`の一覧（あれば）、`environment.yaml`。

## 実行手順
1. 既存testを棚卸しする。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/create-test-strategy"; mkdir -p "$EV" "$EV/results"
   SRC="$(git rev-parse --show-toplevel)"; BUILD="${SCRATCH:?}/build-ts"
   git -C "$SRC" status --short > "$EV/status-start.txt"
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=Debug && cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build.log"
   ctest --test-dir "$BUILD" -N > "$EV/inventory-ctest.txt"; ctest --test-dir "$BUILD" --print-labels > "$EV/inventory-labels.txt"
   find "$SRC" -path "$SRC/.git" -prune -o \( -name 'tst_*' -o -name '*_test.cpp' -o -name 'tst_*.qml' \) -print > "$EV/inventory-files.txt"
   grep -rlE 'QTEST_MAIN|QTEST_GUILESS_MAIN|QUICK_TEST_MAIN|TestCase \{' "$SRC/tests" 2>/dev/null | wc -l
   ```
   `inventory-ctest.txt`の`Total Tests:`が0で、`inventory-files.txt`にtest fileがある場合は、testがctestへ登録されていないので「CIで走らないtest」として記録する。
   Squishや外部toolのsuite（`suite.conf`）、manual test手順書（`docs/`配下）もinventoryへ加える。CI設定からtestを実行しているjobと、実行していないtest（定義はあるがCIで走らない）を区別する。
2. 既存testを1回実行し、実行時間とfail状況を記録する。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$BUILD" --output-on-failure \
     --output-junit "$EV/results/ctest.xml" 2>&1 | tee "$EV/results/ctest.log"
   grep -E 'Total Test time|tests passed' "$EV/results/ctest.log"
   sed -nE 's/.*<testcase name="([^"]+)"[^>]* time="([^"]+)".*/\2 \1/p' "$EV/results/ctest.xml" | sort -gr | head -20
   # ctest 4.3.5の--output-junitは<testcase name=".." time=".." status="run|fail|disabled">を出す（手元で確認）
   ```
   CMake 3.21未満で`--output-junit`が無い場合は`$BUILD/Testing/Temporary/LastTest.log`を`$EV/results/`へcopyする。
3. codeをriskとtestabilityで分類する。moduleまたはdirectory単位で、次を表にして`risk-matrix.md`へ書く。
   - business risk: 失敗時の影響（高/中/低）とuserの回答。
   - 変更頻度: `git -C "$SRC" log --since="12 months ago" --name-only --format= -- src/ | sed 's|/[^/]*$||' | sort | uniq -c | sort -rn | head -20`
   - 過去のbug密度: `git -C "$SRC" log --since="12 months ago" -i --grep='fix' --name-only --format= -- src/ | sed '/^$/d' | sort | uniq -c | sort -rn | head -20`
   - testability: 境界がinterfaceで切れているか、QObjectのparent/thread affinityに依存するか、実機が必要か。
   - 現在のtest有無とcoverage（`quality/code-coverage.md`の結果があれば）。
4. 優先する領域を決める。critical workflow、過去のregression、hardware boundary、serialization（`QDataStream`、JSON、設定file）、protocol、business logicを、risk高×test無しの順に並べる。
5. test種別の責任範囲を決め、`strategy.md`へ書く。
   - unit: 純粋なC++ logic、serialization、state machine、modelの通知完全性。`QTEST_GUILESS_MAIN`で、GPUもdisplayも要らない。
   - integration: QML↔C++境界、DB、network、IPC、GStreamer、hardware abstractionのfake。`QTEST_GUILESS_MAIN`または`offscreen`。
   - GUI: critical user workflowのfunctional確認。`QTest`のevent simulation、Qt Quick Test、またはSquish。
   - visual: 固定条件での画面差分。対象stateを限定する。
   - hardware: 実機でのみ確認できるdriver、timing、電源。CIの既定から外し、nightlyまたはrelease前に実行する。
   - manual: 自動化のcostが効果を上回るもの。手順書と実施記録の場所を決める。
   - 社内のtest levelとの対応: `strategy.md`に、test種別（unit、integration、GUI、visual、hardware、manual）と社内のtest level（単体・結合・総合・受入）、社内の成果物名（test仕様書、成績書）の対応表を置く。対応は品質保証の担当者が決め、決まらない行は「未決定」と書く。
   Qt 6のQML moduleは`qt_add_qml_module`の`all_qmllint` targetをstatic checkとして加える。Qt 5.15のqmllintも`-U`（`--check-unqualified`）と`-I <qmltypes dir>`で未修飾accessと未知importを警告できる（Qt 5.15だけのoption。Qt 6のqmllintには`-U`が無い）ので、`qmllint -U -I <qmltypes dir> <file>.qml`をstatic checkとして加え、それで捕まらない型errorはQt Quick Testまたは起動testで補う。
6. CIでの実行方針を決める。PR時に走らせるlabel（`unit`、`integration`）、nightlyのlabel（`gui`、`visual`、`hardware`）、各段階の時間上限を`strategy.md`へ書く。flaky testの判定回数（既定N=20）、fail率から言えること、quarantineの方式と`quarantine.md`の列は`quality/test-automation-framework.md`の実行手順8に従い、ここでは再定義しない。
7. test gapを優先順位付きで`test-gaps.md`へ書く。各gapに、対象、risk、推奨するtest種別、期待値の出典候補、見積もり（test数の目安）を付ける。
8. AI生成testとseeded defectの共通手順を`strategy.md`から参照できるようにする。この手順は、後続の`testing/ai-generated-unit-tests.md`、`ai-generated-integration-tests.md`、`ai-generated-gui-tests.md`、`ai-test-generation-from-bug-history.md`、`ai-visual-regression-tests.md`、`improve-existing-test-suite.md`が実行する。このPlaybookでは実行せず、`strategy.md`に「AI支援でtestを追加するときは、`testing/create-test-strategy.md`の実行手順8（8a〜8gと「AI生成testに共通の条件」）に従う」と書く。呼び出し側は`SRC`、`BUILD`、`EV`、`SCRATCH`と、test binaryのbuild directory相対path`TST`（例: `tests/tst_target`）を設定しておく。各Playbookには、種別固有の列、defectの種類、実行条件の差分だけを書く。
   - 8a. 関数名の一覧を取る。QtTestの`-functions`は関数名を`clamp()`のように括弧付きで出す（実装の観察。根拠は証拠節）。括弧付きのまま引数に渡すと`Unknown test function`になる。そのときQt 5.15はXMLに`<failure`を出さずexit 1で終わり、Qt 6は`Function not found`の`<failure`をXMLに書く（実装の観察）。どちらもseedの検出と見分けにくいので、括弧を外して保存する。
     ```bash
     timeout 60s env QT_QPA_PLATFORM=offscreen "$BUILD/$TST" -functions | sed 's/()$//' > "$EV/functions-all.txt"
     ```
     `functions-all.txt`から追加した関数だけを`$EV/new-functions.txt`へ残す。Qt Quick Test（`QUICK_TEST_MAIN`）の`-functions`は出力の形式が違うので、関数名を目で確かめてから使う。
   - 8b. seeded defectで検出力を確かめる。scratch worktreeにreview中のtestを写し、product sourceへdefectを1箇所入れて、`new-functions.txt`の関数を1つずつ実行する。defectの種類は各Playbookで決める。
     ```bash
     set -o pipefail
     n=001; WT="$SCRATCH/seed-$n"; FUNCS="${FUNCS:-$EV/new-functions.txt}"
     git -C "$SRC" status --short > "$EV/status-before-seed.txt"
     git -C "$SRC" worktree add --detach "$WT" HEAD
     git -C "$SRC" diff --binary HEAD > "$EV/tests-under-review.patch"     # 追跡済みfileの変更（CMakeLists.txt等）
     [ -s "$EV/tests-under-review.patch" ] && git -C "$WT" apply "$EV/tests-under-review.patch"
     git -C "$SRC" ls-files --others --exclude-standard -- tests/ | while read -r f; do
       mkdir -p "$WT/$(dirname "$f")"; cp "$SRC/$f" "$WT/$f"; done          # 未追跡の新規test file
     git -C "$WT" add -A && git -C "$WT" -c user.name=seed -c user.email=seed@localhost commit -qm "tests under review"   # scratch worktree内のlocal commitは承認不要
     # ここでWT内のproduct sourceへdefectを1箇所だけ入れる（入れ方は各Playbookで決める）
     git -C "$WT" diff > "$EV/seed-$n.patch"; test -s "$EV/seed-$n.patch"
     cmake -S "$WT" -B "$WT-build" -DCMAKE_BUILD_TYPE=Debug && cmake --build "$WT-build" -j"$(nproc)" 2>&1 | tee "$EV/results/seed-$n-build.log"
     mkdir -p "$EV/results/seed-$n"
     while read -r fn; do
       timeout 300s env TEST_ARTIFACT_DIR="$EV/results/seed-$n" QT_QPA_PLATFORM=offscreen "$WT-build/$TST" "$fn" \
         -o "$EV/results/seed-$n-$fn.xml,junitxml" -o -,txt > "$EV/results/seed-$n-$fn.log" 2>&1
       echo "$fn exit=$? failures=$(grep -c '<failure' "$EV/results/seed-$n-$fn.xml")"
     done < "$FUNCS" | tee "$EV/results/seed-$n-summary.txt"
     grep -l 'Unknown test function' "$EV/results/seed-$n-"*.log    # 1件でもあれば関数名の誤り。その行は未判定
     git -C "$SRC" worktree remove --force "$WT"; rm -rf "$WT-build"
     git -C "$SRC" status --short | diff "$EV/status-before-seed.txt" - && echo "source tree unchanged"
     ```
     `exit≠0`かつ`failures≥1`で、`seed-<n>-<関数名>.log`に`Unknown test function`が無い行を検出とする。関数名の誤りでもexitは0以外になり、Qt 6では`failures`も1になるので、`grep -l`に出たfileの行は検出に数えず未判定にする。未検出の行があれば、書き直す前に、`functions-all.txt`と`new-functions.txt`の関数名が一致し（括弧が残っていない）、`seed-<n>-<関数名>.log`に`Unknown test function`が無いことを確かめる。seedごとに、patch、seedを入れた関数、検出したtest関数を`$EV/seeded-defects.md`へ書く。最後の`diff`が差分を出したら、対象working treeが変わっているので中断する。mutation testing tool（mull等）がinstall済みならそれを使ってよい。installはしない。
   - 8c. secret混入を確かめる。追加・変更したtest fileとfixtureを走査し、該当file名だけを記録する（値をevidenceへ写さない）。
     ```bash
     { git -C "$SRC" diff --name-only HEAD -- tests/; git -C "$SRC" ls-files --others --exclude-standard -- tests/; } | sort -u > "$EV/scanned-files.txt"
     wc -l < "$EV/scanned-files.txt"
     (cd "$SRC" && xargs -r grep -lIiE 'password|passwd|secret|token|api[_-]?key|BEGIN [A-Z ]*PRIVATE KEY|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}' < "$EV/scanned-files.txt") > "$EV/secret-scan-files.txt"
     wc -l < "$EV/secret-scan-files.txt"
     ```
     `scanned-files.txt`が0行なら未判定とする。`secret-scan-files.txt`に載ったfileは中身を確認し、合成dataに置き換えるか、誤検出の理由を`decision-log.md`へ書く。
   - 8d. 期待値表と生成元を書く。`$EV/oracle.md`の列は`id,要件ID（仕様書名と節）,<種別固有の列>,期待値,出典,承認（decision-log.mdの行id）,重複check`とし、出典の無い行は「要確認」としてuserへ質問する。要件IDは顧客か社内の要件定義書の識別子で、対応する要件が無い行は「要件なし」と書き、要件とtestの双方向の追跡に使う。既存testをgrepし、同じ対象・同じ入力dataのtestがあれば追加せず、検索結果と判断を`重複check`列に残す。各test fileのheaderに次の3行を置き、各test関数の先頭commentに`oracle.md`の行idを書く。生成元はfile headerに固定し、commit messageには頼らない（agentは承認なしにcommitしないため）。
     ```cpp
     // Provenance: generated with AI assistance by <agent名>/<model名> on <日付>.
     // Oracle: <evidence-root>/<playbook名>/oracle.md, approval: decision-log.md <行id>
     // External code referenced: <なし | 出典URLとlicense>（userへ申告済み: decision-log.md <行id>）
     ```
     承認前の関数は先頭に`QSKIP("pending oracle approval");`を入れてsuiteから外す。
   - 8e. 期待値の承認を得る。承認者は依頼者（user）と別の人（reviewerか品質担当）にできる。社内版では依頼者と別の人を必須にする。`oracle.md`の「要確認」以外の行を承認者へ提示し、承認ごとに`decision-log.md`へ`id,承認者,日時,userの発言の引用,対象oracle行`を1行書き、`oracle.md`の`承認`列にその`id`を書く。agentが自分で書いた`approved`は承認として数えない。承認された関数だけ`QSKIP`を外す。
   - 8f. 承認済みのtestをbuildし、関数単位の結果を取る。関数名の一覧は8aで取り、追加した関数だけを`$EV/new-functions.txt`へ残す。
     ```bash
     set -o pipefail
     cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build-approved.log"
     B="$(basename "$TST")"
     timeout 600s env TEST_ARTIFACT_DIR="$EV/results" QT_QPA_PLATFORM=offscreen "$BUILD/$TST" \
       -o "$EV/results/$B.xml,junitxml" -o -,txt
     echo "exit=$?" | tee "$EV/results/$B-exit.txt"
     ```
     passは`exit=0`、XMLの`<failure`が0件、XMLの`<testcase`に`new-functions.txt`の全関数が現れること。agentのpass判定の後に人が受入を判定し、受入判定者（氏名か社員ID）と日付を`decision-log.md`に書く。failしたら、test、実装、仕様のどれが誤りかを`oracle.md`の出典と突き合わせて判定し、実装のbugなら修正せずに`$EV/findings.md`へ記録する（修正はuserの依頼範囲に従う）。
   - 8g. flaky判定をする。`quality/test-automation-framework.md`の実行手順8に従い、N回（既定20回）の独立実行を行う。runごとに`--output-junit`で結果を出し、手順8の集計commandでtest単位のfail数を`$TAG-fail-counts.txt`へ数える。`SEL`はctestの選択option（例: `SEL='-L unit'`、`SEL='-R ^tst_target$'`）で、word分割させるため引用符で囲まずに渡す。`JOBS`は並列度、`TAG`は出力file名である。
     ```bash
     set -o pipefail
     N="${N:-20}"; JOBS="${JOBS:-1}"; TAG="${TAG:-repeat}"; fail=0
     ctest --test-dir "$BUILD" -N ${SEL:?} | grep 'Total Tests:'   # 1以上であること
     for i in $(seq 1 "$N"); do
       QT_QPA_PLATFORM=offscreen ctest --test-dir "$BUILD" $SEL -j"$JOBS" --output-on-failure \
         --output-junit "$EV/results/$TAG-$i.xml" >> "$EV/results/$TAG.log" 2>&1 || fail=$((fail+1)); done
     printf 'jobs=%s runs=%s failures=%s\n' "$JOBS" "$N" "$fail" | tee "$EV/results/$TAG-summary.txt"
     # test単位のfail数（quality/test-automation-framework.mdの実行手順8の集計command）
     cat "$EV/results"/"$TAG"-[0-9]*.xml | grep -oE '<testcase name="[^"]+"[^>]*status="fail"' \
       | sed -E 's/<testcase name="([^"]+)".*/\1/' | sort | uniq -c | sort -rn | tee "$EV/results/$TAG-fail-counts.txt"
     ```
     `$TAG-summary.txt`の`failures`はfailしたrunの数で、隔離するtestは`$TAG-fail-counts.txt`のtest単位のfail数で決める。fail数の解釈、隔離の方式（label `quarantine`、`QEXPECT_FAIL`）、`quarantine.md`の列は`quality/test-automation-framework.md`の実行手順8のとおりで、ここでは再定義しない。failした場合は、原因の確認点（固定待ち、共有fixture、順序依存）を`findings.md`へ書き、種別固有の確認点は各Playbookに従う。
   - AI生成testに共通の条件（各test作成Playbookの判定基準から参照する）: 各test fileのheaderに生成元と承認行idがある。受入判定者と日付が`decision-log.md`にある。`secret-scan-files.txt`が0件か、全件に誤検出の理由が記録されている。重複checkの記録が`oracle.md`にある。参照した外部code（OSS test等）の有無をagentがuserへ申告した記録が`decision-log.md`にある（丸写しが無いことはagentの申告に依存するので、license判断はuserへ回す）。
9. 戦略案をuserへ提示し、業務上の優先順位を反映して確定する。戦略の承認者は依頼者と別の人（品質担当かPM）にできる。社内版では依頼者と別の人を必須にする。合意内容と却下した案を`decision-log.md`へ書き、合意の行には`承認者（氏名か社員ID）,日時,承認者の発言の引用`を含める。

## 判定基準
- pass: `inventory-*.txt`、`risk-matrix.md`、`strategy.md`、`test-gaps.md`がそろい、`strategy.md`に各test種別の責任範囲とCI実行方針があり、`test-gaps.md`の上位項目にrisk、種別、出典候補が付いている。戦略の承認の記録（承認者、日時、発言の引用）が`decision-log.md`にあり、承認者が依頼者と別の人か（社内版では必須）が分かる。`strategy.md`に社内のtest levelとの対応表（または「未決定」）がある。`git -C "$SRC" status --short`が`status-start.txt`と一致する。
- fail: 既存testを1回も実行できず、CIの結果も入手できない。この場合、戦略は「既存testの実態が未確認」と明記した暫定版として報告する。
- 未判定: business riskについてuserの回答が無く、影響度を決められないmoduleがある。該当moduleは「risk未評価」として一覧に残す。
- 人が確認する3点:
  - `inventory-ctest.txt`の`Total Tests:`と`inventory-files.txt`の件数を見比べ、ctestに登録されていないtestが`strategy.md`に「CIで走らないtest」として書かれているか。
  - `risk-matrix.md`のbusiness riskの列が、agentの推測ではなくuserの回答（`decision-log.md`の引用）に基づいているか。
  - （PMが確認できる点）`test-gaps.md`の上位5件が要約に載り、各件に推奨するtestの種類があるか。`inventory-ctest.txt`の`Total Tests:`が要約の既存test数と同じか。

## 証拠
- `<evidence-root>/create-test-strategy/`に保存する。
  - `inventory-ctest.txt`、`inventory-labels.txt`、`inventory-files.txt`、`status-start.txt`、`build.log`、`results/`（`ctest.xml`、`ctest.log`）
  - `risk-matrix.md`、`strategy.md`、`test-gaps.md`
- 必須の共通file: `environment.yaml`、`evidence.md`、`measurements.csv`（`metric`はtest_count、run_time、coverage値があればline_coverage）、`decision-log.md`。

### 根拠（source位置）
- 検証状況: command実行済み（Qt 6.11.2のQtTestで`Function not found`のXMLを確認）。
- Qt 5.15のqmllintの`-U`（`--check-unqualified`）と`-I`: v5.15.19 qtdeclarative/tools/qmllint/main.cppの`QCommandLineOption`定義。
- `-functions`が関数名を括弧付きで出す: `qPrintTestSlots()`が`QMetaMethod::methodSignature()`をそのまま出力する（v5.15.19、v6.10.2 qtbase/src/testlib/qtestcase.cpp）。
- 関数名が一致しないとき（判定に使う文言）: `Unknown test function`は5.15.19 qtbase/src/testlib/qtestcase.cpp:1953（出してexit 1）、6.5.3 同:2346、6.10.2 同:1964。`Function not found`のfailureは6.5.3 同:2350、6.10.2 同:1968。Qt 6.11.2で`clamp()`を渡すと`<failure type="fail" message="Function not found: clamp()"/>`がXMLに出ることを確認した。
- 8dの`QSKIP`、8fの`junitxml`、8gの隔離に使う`QEXPECT_FAIL`: v5.15.19、v6.10.2 qtbase/src/testlib/qtestcase.h（macro定義）とqtestcase.cppの`-o`の形式解析。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: userとの優先順位の合意が取れない。既存testのbuildが通らず、原因究明が`debugging/investigate-build-failure.md`の範囲になる。
- escalation: 機能安全や規制対応でtestの証跡要件（trace、独立検証）がある製品。target上の回収経路が無い場合や規格がMC/DC等のcoverageを求める場合は、商用tool（例: Coco。target対応、MC/DC）も候補として人へ回す（`quality/code-coverage.md`の終了条件、`GLOSSARY.md`の「Qt Group製品（商用）とその公式page」）。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 半日〜1日（既存testの棚卸し、1回の実行、risk matrix）、人の指示と確認 1〜2人日（business riskの回答、戦略のreview）、承認待ちの暦日 数日〜1週間（優先順位と戦略の承認）。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=test戦略ができたか、重要なdefectを見逃しやすい上位の穴、2行目=この作業が証明しないこと、3行目=本番との環境差（CIで走らないtest）、4行目=影響する製品とtestの種類、5行目=穴を埋める工数と暦日、6行目=risk上位3つ、7行目=どの穴から埋めるか、business riskの判断者と期限、8行目=担当と次の報告日。
- 固有項目: test inventoryの要約（種別ごとの数、CIで走っていないtest）、risk matrix、test種別の責任範囲と社内のtest levelとの対応、CI実行方針、優先順位付きtest gap、AI支援test追加で参照するPlaybook。

## 次のPlaybook
- gapがunit単位で閉じる → `testing/ai-generated-unit-tests.md`。`test-gaps.md`の該当行を引き継ぐ。
- gapがcomponent境界にある → `testing/ai-generated-integration-tests.md`。`test-gaps.md`と`risk-matrix.md`を引き継ぐ。
- gapがcritical user workflowにある → `testing/ai-generated-gui-tests.md`。`strategy.md`のworkflow一覧を引き継ぐ。
- 過去bugの再発防止を優先する → `testing/ai-test-generation-from-bug-history.md`。bug密度の表を引き継ぐ。
- flakyなtestが1本だけ → `testing/investigate-test-failures.md`。複数あるか、遅い・重複している → `testing/improve-existing-test-suite.md`。`inventory-*.txt`と`results/`を引き継ぐ。
- 実測coverageが無い → `quality/code-coverage.md`。優先領域を引き継ぐ。
- CIでの実行基盤が無い → このPlaybookで`strategy.md`を確定した後に`quality/test-automation-framework.md`へ進み、基盤を作ってからtest作成Playbookへ進む。`strategy.md`のCI実行方針を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
