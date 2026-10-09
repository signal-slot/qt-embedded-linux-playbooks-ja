# 過去bugからAIでregression testを作る

## 目的
issue tracker、commit history、support noteに残る過去のdefectから再発可能性の高いものを選び、修正前のcodeでfailし修正後にpassするregression testへ変換する。このPlaybookの実行者はcoding agentであり、AI固有の安全策は判定基準の「AI生成testに共通の条件」にある。

## 前提条件
- 対象repositoryのgit historyを読める。
- issue trackerのdataは、userがmask済みのexport（CSV/JSON）として渡す。顧客名、個人名、mail address、添付log内のhostname、IP address、個体識別子がmaskされていることをuserが確認済みである。未maskのexportやissue trackerへの直接accessしか無い場合は、dataを読まずに中断し、userへmaskを依頼する。
- 修正commitを特定できる。修正前の状態は、対象working treeではなく`$SCRATCH`配下の`git worktree`で再現する。
- testの追加は対象repositoryの変更なので、userの依頼範囲内で行い、commitは承認を得る。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるstepは無い。testがtarget向けのcross buildだけの場合は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従い、実行方法を`quality/test-automation-framework.md`の実行手順3で決める。用語（test oracle、seeded defect、quarantine）は`GLOSSARY.md`のとおり。

## 入力
- userから: 対象期間、mask済みのissue export、優先するcomponent、既知の「再発したbug」の一覧、testの置き場所、期待値を承認する人。
- 前のPlaybookから: `testing/create-test-strategy.md`の優先領域、`support/triage-qt-support-request.md`の記録（あれば）、`testing/improve-existing-test-suite.md`から回されたregression test候補（あれば）、`environment.yaml`。

## 実行手順
1. 変数を初期化し、exportがmask済みであることを確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/ai-test-generation-from-bug-history"; mkdir -p "$EV" "$EV/results"
   SRC="$(git rev-parse --show-toplevel)"; BUILD="${SCRATCH:?}/build-rg"
   git -C "$SRC" status --short > "$EV/status-start.txt"
   ```
   userの「mask済み」という発言を引用して`decision-log.md`へ書く。確認が無いexportは開かない。
2. bug候補を集める。bug commitだけを対象にfileを集計する。
   ```bash
   git -C "$SRC" log --since="24 months ago" -i --grep='fix\|bug\|regress' --format='%h%x09%ad%x09%s' --date=short > "$EV/bug-commits.tsv"
   wc -l < "$EV/bug-commits.tsv"
   git -C "$SRC" log --since="24 months ago" -i --grep='fix\|bug\|regress' --name-only --format= -- src/ \
     | sed '/^$/d' | sort | uniq -c | sort -rn > "$EV/bug-files.txt"
   head -20 "$EV/bug-files.txt"
   ```
   `bug-commits.tsv`が0行なら、grepの語（project固有の`BUG:`、`Fixes:`等）を見直してから「候補なし」と判断する。mask済みexportは、status=closed、resolution=fixedで絞り、issue ID、title、component、修正commit、再発の有無を`$EV/bugs.csv`へ書く。Qt本体のbugへの対処（`QTBUG-xxxxx`参照）はworkaround codeの有無も記録する。
3. 優先順位を付ける。次の条件に当てはまるものを上位にする。
   - 同じfileがbug commitで2回以上修正されている（`bug-files.txt`の件数）。
   - crash、data loss、起動不能、通信断につながった。
   - 修正commitにtestが含まれていない（`git -C "$SRC" show --name-only --format= <sha> | grep -c '^tests/'`が0）。
   - Qt version upgradeやplatform差で再発した。
   上位N件（userと合意、既定10件）を`decision-log.md`へ書く。
4. 各bugのfailure conditionを再構成する。修正commitのdiffを読み、入力、state、timing、環境の条件を`$EV/oracle.md`へ書く。列と「要確認」の扱いは`testing/create-test-strategy.md`の実行手順8dに従い、種別固有の列は`issue ID,修正commit,failure condition`とする。期待値の出典は、issueの再現手順、修正commitのmessage、修正後のtest、仕様書のいずれかとする。
   ```bash
   git -C "$SRC" show --stat <fix-sha>; git -C "$SRC" show <fix-sha> -- src/ | head -200
   ```
5. 重複を確認する。修正commitに含まれるtestや、その後に追加されたtestが同じ対象関数・同じ入力dataを検証していれば追加しない。
   ```bash
   set -o pipefail
   grep -rn '<issue-id>\|<function-name>' "$SRC/tests" | tee -a "$EV/duplicate-check.txt"
   ```
6. testを書く。最小の入力で、failure conditionだけを再現する。QtTestの規約（`QCOMPARE`、`QVERIFY`、`QSignalSpy`、`QTRY_*`、`QFETCH`、固定待ち禁止、非GUIは`QTEST_GUILESS_MAIN`）に従う。test関数名にissue IDを含め（例: `regression_qtbug_12345`、`regression_issue_678`）、先頭commentに`oracle.md`の行idと修正commitのhashを書く。fixtureは合成dataで作り、issue添付のdataをそのまま使わない。生成元のheader、各関数の`oracle.md`行id、承認前の`QSKIP`は`testing/create-test-strategy.md`の実行手順8dに従う（`<playbook名>`は`ai-test-generation-from-bug-history`）。`CMakeLists.txt`に`set_tests_properties(tst_regression PROPERTIES LABELS "regression;ai-generated")`を付ける（変更はuserの依頼範囲内）。test executableと`add_test`が無い場合は`testing/ai-generated-unit-tests.md`の手順6の雛形（`qt_add_executable`と`Qt6::Test`、Qt 5は`add_executable`と`Qt5::Test`）で作り、`set_tests_properties`はその後に置く。`ENVIRONMENT`に`QTEST_FUNCTION_TIMEOUT`（QtTestの関数1つあたりのwatchdog、ms。`quality/test-automation-framework.md`の実行手順3）をctestの`TIMEOUT`より短く設定する。
7. 期待値の承認を`testing/create-test-strategy.md`の実行手順8eで得る。
8. 修正後のcodeでpassすることを、test binaryを関数指定で直接実行して確認する。`ctest -R`はctestのtest名（executable名）に対するregexで、QtTestの関数名を渡すと0件のままexit 0になる。
   ```bash
   set -o pipefail
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=Debug && cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build.log"
   ctest --test-dir "$BUILD" -N -L regression | tee "$EV/ctest-n-regression.txt" | grep 'Total Tests:'   # 1以上であること
   timeout 300s env QT_QPA_PLATFORM=offscreen "$BUILD/tests/tst_regression" regression_issue_678 \
     -o "$EV/results/fixed-regression_issue_678.xml,junitxml" -o -,txt
   echo "exit=$? failures=$(grep -c '<failure' "$EV/results/fixed-regression_issue_678.xml")" | tee "$EV/results/fixed-regression_issue_678.txt"
   # ctest 4.3.5で確認: 一致しない-Rは"No tests were found!!!"でexit 0
   ```
   passは`exit=0 failures=0`で、XMLの`<testcase`に関数名が現れること。
9. 旧behaviorでfailすることを、scratch worktreeで修正commitのproduct部分だけを逆適用して確認する。手順は`testing/create-test-strategy.md`の実行手順8bを、次の3点を変えて実行する: `n=old-<issue番号>`、`TST=tests/tst_regression`、`FUNCS`は対象の関数1つ（例: `regression_issue_678`）だけを書いたfile。defectの入れ方は、修正commitのproduct部分の逆適用である。
   ```bash
   set -o pipefail
   n=old-678; echo regression_issue_678 > "$EV/funcs-$n.txt"; FUNCS="$EV/funcs-$n.txt"; TST=tests/tst_regression
   git -C "$SRC" diff <fix-sha>^ <fix-sha> -- src/ > "$EV/revert-$n.patch"; test -s "$EV/revert-$n.patch"
   # 8bの「defectを1箇所だけ入れる」行の代わりに次を実行する。okが出なければbuild以降を実行しない
   git -C "$WT" apply -R "$EV/revert-$n.patch" && echo "apply-R ok" | tee "$EV/results/$n.txt"
   ```
   8bの判定（`exit≠0`かつ`failures≥1`で、logに`Unknown test function`が無い）を満たせば旧behaviorでのfailを確認できたとする。逆適用が失敗する（`apply-R ok`が出ない。修正後にsourceが変わっている）場合は、同じworktree内で修正箇所に相当するdefectを手で入れて同じ確認をする。どちらも不可能なら「旧behaviorでの確認未実施」と`oracle.md`へ書く。結果を`$EV/old-behavior-check.md`へ記録する。
10. secret混入を`testing/create-test-strategy.md`の実行手順8cで確認する。
11. flaky判定を`testing/create-test-strategy.md`の実行手順8gで、`SEL='-L regression'`、`JOBS=1`、`TAG=repeat`として行う。timing起因のbug（race）のregression testは、旧behaviorでの再現率（N回中のfail数）を`measurements.csv`に書き、再現率が100%でないものは条件を狭めるか、`QTRY_*`で観測条件を明確にする。
12. bugとtestの対応表`$EV/bug-test-map.md`を作る。列はissue ID、修正commit、test関数、出典、承認行id、旧behaviorでのfail確認、repeat結果とする。

## 判定基準
- pass: 対応表の各testが、修正後で`exit=0 failures=0`、旧behavior（scratch worktreeでの逆適用またはseeded defect）で`exit≠0`かつ`failures≥1`、N回（既定20回）の独立実行でfail 0回、`decision-log.md`の承認行idを参照する出典を持つ。手順9の後で`git status --short`が`status-before-seed.txt`と一致する。quarantine 0件。重複checkの記録がある。
- fail: 旧behaviorでもpassするtestが残る（bugを再現できていない）。承認行の無い期待値がQSKIP無しでsuiteに入っている。fixtureにissue添付のdataやsecretが含まれる。旧behaviorの確認後に対象working treeの差分が変わった。
- 未判定: 修正commitが特定できない、または逆適用もseeded defectも作れないbug（対応表に「未検証」と書いて報告する）。`ctest -N -L regression`が0件。quarantineが1件以上ある。
- AI生成testに共通の条件: `testing/create-test-strategy.md`の実行手順8の「AI生成testに共通の条件」を満たし、未maskのissue dataを読んでいない。
- 人が確認する3点:
  - （PMが確認できる点）`bug-test-map.md`の行数が要約1行目のtest数と同じで、各行に修正前にfail（`results/seed-old-*-summary.txt`の`exit≠0 failures≥1`）・修正後にpass（`results/fixed-*.txt`の`exit=0 failures=0`）の対がそろっているか。
  - `revert-*.patch`が修正commitのproduct部分（`src/`）だけで、test fileを含まないか。
  - `decision-log.md`にexportがmask済みであるというuserの発言の引用があるか。

## 証拠
- `<evidence-root>/ai-test-generation-from-bug-history/`に保存する。
  - `bug-commits.tsv`、`bug-files.txt`、`bugs.csv`（user mask済みのexportから作ったもの）、`oracle.md`、`bug-test-map.md`、`duplicate-check.txt`
  - `old-behavior-check.md`、`revert-*.patch`、`seed-*.patch`、`funcs-*.txt`、`tests-under-review.patch`、`status-*.txt`
  - `results/`（QtTest XML、`fixed-*.txt`、`old-*.txt`（`apply-R ok`）、`seed-old-*-summary.txt`、`seed-old-*-*.log`、`repeat.log`、`repeat-summary.txt`）、`ctest-n-regression.txt`、`quarantine.md`、`scanned-files.txt`、`secret-scan-files.txt`
- 必須の共通file: `environment.yaml`、`evidence.md`（参照したissue IDと参照日時）、`measurements.csv`（`metric`はtest_count_added、old_behavior_fail_confirmed、repeat_fail_count、reproduction_rate）、`decision-log.md`（maskの確認、優先順位の根拠、承認行）。

### 根拠（source位置）
- 検証状況: command実行済み（ctest 4.3.5の`-R`一致0件の文言とexit codeを確認）。
- QtTestの関数指定実行、`-o <file>,junitxml`、`<failure`の出力: v5.15.19、v6.10.2 qtbase/src/testlib/qtestcase.cpp。関数名の不一致時の文言と、8b〜8gの共通手順は`testing/create-test-strategy.md`の根拠節。
- ctestの`-R`と`-L`が一致0件のとき`No tests were found!!!`でexit 0になること: ctest 4.3.5で確認した。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: mask済みのexportが無い、または未maskのdataしか無い。期待値の承認待ちが残り、userから回答が得られない（承認済みの分だけで報告し、残りは`pending`として未判定に数える）。commitの承認が必要になった。旧behaviorの確認後に対象working treeの差分が開始前と一致しない。
- escalation: 旧behaviorの再現にQt本体の旧versionが必要で、環境を用意できない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜12時間（旧behaviorでのfail確認のbuildとflaky判定を含む）、人の指示と確認 2〜4時間（期待値の承認）、承認待ちの暦日 1〜5日（mask済みexportの用意、期待値とcommitの承認）。対象にするbugの数に比例して延びる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=過去のbugから再発防止のtestを何本作れたか、2行目=この作業が証明しないこと（testにできなかったbugとその理由）、3行目=本番との環境差、4行目=対象のbugの数とCIへの影響、5行目=保守の工数、6行目=risk上位3つ、7行目=このtestを採用するか、判断者と期限、8行目=担当と次の報告日。
- 固有項目: bugとtestの対応表、優先順位の根拠、旧behaviorでの確認結果、未検証のbugとその理由、bug commitで繰り返し修正されているfile一覧。

## 次のPlaybook
- 旧behaviorで再現せず、bugの理解が間違っている可能性がある → `testing/investigate-test-failures.md`。`oracle.md`と`old-behavior-check.md`を引き継ぐ。
- 対象bugがQt本体のbugかを判定する必要があり、`debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合 → `debugging/investigate-qt-framework-bug.md`。version条件は、同じLTS系列の最新patch release（商用を含む）で再現すること。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。issue IDと`QTBUG`番号を引き継ぐ。workaroundの有効性はこのPlaybookのtest（修正前にfail、修正後にpass）で確かめ、そのためにframework-bugへは移らない。
- 繰り返し修正されているfileに対して一般のunit testを足す → `testing/ai-generated-unit-tests.md`。`bug-files.txt`を引き継ぐ。
- 旧Qt versionを保守している製品へ同じtestを入れる → `support/backport-qt-fix.md`。`bug-test-map.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
