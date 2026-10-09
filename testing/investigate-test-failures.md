# Qt test failureを調査する

## 目的
失敗したtestを盲目的に直さず、再現と決定性の確認を経て、product bug、Qt bug、test bug、環境差のどれかに証拠付きで分類し、仕様が明確な場合に限り修正する。

## 前提条件
- 失敗したtestをlocalでbuild・実行できる。CIでのみ失敗する場合は、CIのlog、JUnit XML、`environment.txt`をuserから受け取る。
- `ctest --test-dir`はCMake 3.20以降、`--output-junit`は3.21以降が必要なので、`cmake --version`で確認する。
- 対象repositoryのgit historyを読める。`git bisect`と、testへの一時的なdebug codeの追加は、対象working treeではなく`$SCRATCH`配下の`git worktree`で行う。
- 修正は対象repositoryの変更なので、userの依頼範囲内で行い、commitは承認を得る。
- 対象はflakyなtest 1本、または決定的に失敗するtestである。flakyなtestが複数ある場合は`testing/improve-existing-test-suite.md`で扱う。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるstepは、targetでだけ失敗するtestの再現だけである。testがtarget向けのcross buildだけの場合は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従い、実行方法を`quality/test-automation-framework.md`の実行手順3で決める。用語（quarantine）は`GLOSSARY.md`のとおり。

## 入力
- userから: 失敗したtest名（ctestのtest名とQtTestの関数名）、失敗が出た環境（CI/local、OS、Qt version）、最初に失敗したcommitまたは日付、既知の変更。
- 前のPlaybookから: `quality/test-automation-framework.md`または`testing/improve-existing-test-suite.md`の`repeat.log`と`quarantine.md`、`testing/ai-*`の`results/`と`oracle.md`（あれば）、`environment.yaml`。

## 実行手順
1. 失敗を再現する。対象testの存在を先に確認し、0件なら未判定としてtest名を確かめ直す。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/investigate-test-failures"; mkdir -p "$EV" "$EV/results"
   SRC="$(git rev-parse --show-toplevel)"; BUILD="${SCRATCH:?}/build-tf"
   git -C "$SRC" status --short > "$EV/status-start.txt"
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=Debug 2>&1 | tee "$EV/configure.log"
   cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build.log"
   ctest --test-dir "$BUILD" -N -R '^tst_target$' | tee "$EV/ctest-n.txt" | grep 'Total Tests:'   # 1であること
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$BUILD" -R '^tst_target$' -V 2>&1 | tee "$EV/results/repro-verbose.log"
   ```
   QtTestの出力から`FAIL!  : tst_Target::function(datatag)`の行と`Loc: [file(line)]`を抜き出し、`$EV/failure.md`へ書く。関数単位ではbinaryを直接実行し、exit codeとXMLで判定する（QtTestのexit codeはfail数で、上限127。実装の観察）。
   ```bash
   timeout 300s env QT_QPA_PLATFORM=offscreen "$BUILD/tests/tst_target" -v2 \
     -o "$EV/results/repro-function.xml,junitxml" -o -,txt function:datatag 2>&1 | tee "$EV/results/repro-function.log"
   echo "exit=${PIPESTATUS[0]} failures=$(grep -c '<failure' "$EV/results/repro-function.xml")"
   # 引数の形式は"testfunction[:testdata]"。junitxmlはQt 5.15とQt 6で受理（根拠は証拠節）
   ```
   `-vs`を付けるとsignalの発行順が出る。localで再現しない場合は、CIの`environment.txt`と`environment.yaml`を比較し、差分（Qt version、QPA、font、locale、`-j`の並列度）を`failure.md`へ書く。
2. 決定性を確認する。N回の独立実行でfail回数を数える。`--repeat until-fail`は最初のfailで止まるので、fail率の測定に使わない。
   ```bash
   set -o pipefail
   N=20; fail=0; for i in $(seq 1 "$N"); do
     timeout 300s env QT_QPA_PLATFORM=offscreen "$BUILD/tests/tst_target" function >> "$EV/results/repeat.log" 2>&1 || fail=$((fail+1)); done
   printf 'runs=%s failures=%s\n' "$N" "$fail" | tee "$EV/results/repeat-summary.txt"
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$BUILD" --schedule-random -j4 --output-on-failure 2>&1 | tee "$EV/results/random-j4.log"
   ```
   fail数/Nを`measurements.csv`へ書く。N（既定20）と下の率は`quality/test-automation-framework.md`の実行手順8と同じ二項分布の式による。判断は次のとおりとする。
   - N回すべてfail: 決定的として扱う。N=20なら、95%信頼でfail率は約86%以上である（`0.05^(1/N)`）。
   - 一部fail: 非決定的。fail率の推定値はfail数/Nで、手順3のbisectの反復回数に使う。
   - N回fail 0回: flake率が95%信頼で約3/N未満（N=20で約14%、N=50で約6%）としか言えない。CIで出た頻度より低い率を除外したい場合はNを増やす。
   - 単独ではpassし、`-j4`やrandom orderでfailする: 共有stateまたは順序依存を疑う。`--schedule-random`が並べ替えるのはctestのtest（executable）単位で、class内のtest関数の順序依存は検出できない。
3. recent changeを見る。
   ```bash
   set -o pipefail
   git -C "$SRC" log --oneline -20 -- tests/tst_target.cpp src/target.cpp | tee "$EV/recent-changes.txt"
   git -C "$SRC" log --oneline --since="14 days ago" | head -30
   ```
   最初にfailしたcommitが不明なら、scratch worktreeで`git bisect`する。build失敗は`exit 125`（skip）にし、bad扱いにしない。反復回数`N`は、決定的なら1、非決定的なら手順2のfail率`p`から`N ≥ ln(0.01)/ln(1-p)`で決める（bad commitをN回連続passでgoodと誤判定する確率を1%以下にする。1%は経験則による仮置きで、userと合意して`decision-log.md`に書く。p=0.3でN=13、p=0.1でN=44、p=0.05でN=90）。1 commitあたりの所要時間×N×log2(commit数)が1時間を超える見込みなら、開始前に見積もりを示して承認を得る。
   ```bash
   set -o pipefail
   WT="$SCRATCH/bisect"; git -C "$SRC" worktree add --detach "$WT" <bad-sha>
   export WT EV N=13
   cat > "$SCRATCH/bisect-run.sh" <<'EOF'
   #!/bin/sh
   cmake -S "$WT" -B "$WT-build" -DCMAKE_BUILD_TYPE=Debug > /dev/null 2>&1 || exit 125
   cmake --build "$WT-build" -j"$(nproc)" > /dev/null 2>&1 || exit 125
   [ -x "$WT-build/tests/tst_target" ] || exit 125
   fail=0; i=0
   while [ "$i" -lt "$N" ]; do i=$((i+1))
     QT_QPA_PLATFORM=offscreen timeout 300 "$WT-build/tests/tst_target" function > /dev/null 2>&1 || fail=$((fail+1))
   done
   echo "$(git -C "$WT" rev-parse --short HEAD) runs=$N failures=$fail" >> "$EV/results/bisect-rates.txt"
   [ "$fail" -eq 0 ]
   EOF
   chmod +x "$SCRATCH/bisect-run.sh"
   git -C "$WT" bisect start <bad-sha> <good-sha>
   git -C "$WT" bisect run "$SCRATCH/bisect-run.sh" 2>&1 | tee "$EV/results/bisect.log"
   git -C "$WT" bisect reset; git -C "$SRC" worktree remove --force "$WT"; rm -rf "$WT-build"
   git -C "$SRC" status --short | diff "$EV/status-start.txt" - && echo "source tree unchanged"
   ```
   `git bisect run`は0をgood、125をskip、それ以外の1〜127をbadとして扱う。`bisect-rates.txt`で、good判定のcommitのfail数が0、bad判定のcommitのfail数が1以上であることを確認する。skipが多く範囲を絞れない場合は、その旨を`failure.md`へ書く。
4. 期待behaviorを確定する。testの期待値の出典（仕様書、documentation、既存test、testのcomment、`oracle.md`）を探し、出典が無ければuserへ質問する。Qt APIの期待値は対象versionのdocumentationとQt sourceで確認し、参照URLと日時を`evidence.md`へ書く。
5. 最初に不正になるstateを見つける。まずsourceを変えずに、`QT_LOGGING_RULES="qt.*=true"`やproject固有のlogging categoryを有効にして実行する。testへ`qDebug()`やQCOMPAREを追加する場合は、scratch worktree（`git -C "$SRC" worktree add --detach "$SCRATCH/debug" HEAD`）で行い、`git -C "$SCRATCH/debug" diff > "$EV/debug-changes.patch"`で変更を保存してからworktreeを削除する。raceが疑われる場合はsanitizer buildで再実行する。
   ```bash
   set -o pipefail
   cmake -S "$SRC" -B "$SCRATCH/build-tsan" -DCMAKE_BUILD_TYPE=Debug -DCMAKE_CXX_FLAGS="-fsanitize=thread" \
     -DCMAKE_EXE_LINKER_FLAGS="-fsanitize=thread" -DCMAKE_SHARED_LINKER_FLAGS="-fsanitize=thread"
   cmake --build "$SCRATCH/build-tsan" -j"$(nproc)" 2>&1 | tee "$EV/build-tsan.log"
   timeout 600s env QT_QPA_PLATFORM=offscreen TSAN_OPTIONS="log_path=$EV/results/tsan" "$SCRATCH/build-tsan/tests/tst_target" function 2>&1 | tee "$EV/results/tsan-run.log"
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   nm -D "$(qtpaths --query QT_INSTALL_LIBS 2>/dev/null || qmake -query QT_INSTALL_LIBS)"/libQt*Core.so* | grep -c '__tsan_'   # Qt 6はqtpaths、Qt 5はqmake
   ```
   最後の行が0なら、使っているQt本体はTSan buildではない。その場合、Qt内部の同期（QMutex、atomic、event queue）がTSanから見えないため、TSanの報告は誤検出を含みうる。報告はStrong hypothesisの根拠に留め、Confirmed root causeの根拠にしない。memory破壊が疑われる場合は`-fsanitize=address,undefined`で同様に行う。`ASAN_OPTIONS`は`debugging/investigate-crash.md`のstep 7と同じにする。warningの発生箇所を特定するには、Qt 6.3以降はscratch worktreeのtestで`init()`に`QTest::failOnWarning(<pattern>)`（6.8以降は引数なしで全warning）を足して実行する。warningがその関数のfailとして位置付きで記録され、junitxmlは途中で切れず、後続の関数も実行される。`QT_FATAL_WARNINGS=1`はprocessをabortさせるので、junitxmlが途中で切れ、後続の関数も走らない。使うのはQt 5.15と、core dumpが必要な場合に限る。`QTest::ignoreMessage`済みのwarningでも止まるので、その場合も使わない。`QT_FATAL_WARNINGS`の使い分けは`COMMON.md`の規則に従う。
6. 原因を分類する。次の4分類から1つに決め、根拠を`failure.md`へ書く。raceは独立した分類にせず、各分類の属性`race: yes/no`として書く。
   - product bug: 期待値の出典が正しく、実装がそれに反する。sanitizerやlogで実装側の不正を確認した。
   - test bug: 期待値が出典と食い違う、固定待ち（`QTest::qWait`）やtimeout不足、fixtureの共有、順序依存など、test側だけを直せば出典どおりの実装でpassする。
   - Qt bug: application codeを除外した最小reproducerでも再現し、Qt sourceの該当箇所、または同じ症状の`QTBUG`がある。別のQt version（Qt 5.15とQt 6、またはpatch release）で結果が変わる。
   - 環境差: 同じcommit、同じbuildで、環境（font、locale、DPI、QPA、GPU、`-j`）を変えると結果が変わる。差分を1つずつ戻して特定する。
   - 属性`race: yes`: 非決定的で、`QTRY_*`/`QSignalSpy::wait`への置換で消える、またはTSan build（Qt本体もTSan buildの場合に限る）の報告で同期の欠落が示される。
   Qt 5.15とQt 6の両方で動くprojectでは、片方だけfailする場合に、API挙動差（`QVariant`比較、`QString`のnull/empty、high-DPI既定値、`QProcess`のoverload、`QRegExp`から`QRegularExpression`）を先に疑う。分類の確度は`COMMON.md`の5区分（Confirmed root cause / Strong hypothesis / Ruled-out / Unknowns / Confidence）で書く。
7. 仕様が明確な場合だけ修正する（userの依頼範囲内）。product bugは実装を直し、test bugはtestを直す。期待値を変える修正は出典を示して承認を得る。修正後に再buildしてから手順2のN回実行とrandom orderを再実行し、`condition=after`で記録する。仕様が不明な場合は修正せず、`QEXPECT_FAIL`や`QSKIP`で一時的にmarkする案をuserへ提示する（適用は承認後）。
8. 分類がQt bugなら、最小reproducerを作る準備として、application codeへの依存を外した再現手順を`failure.md`へ書く。

## 判定基準
- pass: `failure.md`に、再現log、決定性（fail数/N）、recent changeまたはbisect結果、期待値の出典、最初に不正になるstate、分類とrace属性とその根拠がそろい、原因が`COMMON.md`の5区分で書かれている。bisectとdebug変更の後で`git status --short`が`status-start.txt`と一致する。修正した場合は再build後のN回実行でfail 0回、既存のpassがfailへ変わっていない。
- fail: 再現も決定性の測定もできず、CIの情報も無い。この場合は「再現不能」として、試した条件を一覧にして報告する。
- 未判定: 期待値の出典が無く、userから回答が得られない（分類は「product bugまたはtest bug」のままStrong hypothesisとして確度を付けて報告する）。`ctest -N -R`で対象testが0件。race属性の根拠がQt本体の非TSan buildでのTSan報告だけである。
- 人が確認する3点:
  - （PMが確認できる点）要約1行目の再現回数（失敗した回数／試した回数）が`results/repeat-summary.txt`の`runs`と`failures`と同じか。
  - `failure.md`の分類の根拠に、期待値の出典（文書名かURL）と、最初に不正になるstateのlog行があるか。
  - Qt bugと分類した場合、application codeを外した再現手順と、結果が変わる2つのQt versionが書かれているか。

## 証拠
- `<evidence-root>/investigate-test-failures/`に保存する。
  - `results/`（`repro-*.log`、`repro-function.xml`、`repeat.log`、`repeat-summary.txt`、`random-j4.log`、`bisect.log`、`bisect-rates.txt`、`tsan*`等）
  - `failure.md`（test、failure行、再現条件、決定性、bisect結果、分類、race属性、根拠）
  - `debug-changes.patch`（scratch worktreeでの一時的なdebug変更）、`status-start.txt`、`ctest-n.txt`
- 必須の共通file: `environment.yaml`（localとCIの両方）、`evidence.md`、`measurements.csv`（`metric`はrepeat_fail_count、`condition`はbefore/after、-j1/-j4、N）、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- QtTestのexit code（fail数、上限127）: v5.15.19、v6.10.2 qtbase/src/testlib/qtestcase.cppの`QTest::qRun()`（`qMin(QTestLog::failCount(), 127)`）。
- 引数の形式`testfunction[:testdata]`と`junitxml`の受理: v5.15.19、v6.10.2 同fileの`qtest_qParseArgs()`。
- `QTest::failOnWarning()`（引数なし版とpattern版）: v6.10.2 同file。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 修正に期待値の変更が必要で承認が無い。bisectの見積もりが1時間を超え、承認が無い。commitの承認が必要になった。同じ再現手段で3回失敗した。
- escalation: 分類がQt bugで、upstreamの挙動が意図的かbugか判断できない。raceがQtのevent loopやthread affinityの設計に関わる。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜8時間（bisectの見積もりが1時間を超える場合は、承認後にその時間を加える）、人の指示と確認 1〜3時間（期待behaviorと分類の確認）、承認待ちの暦日 0〜2日（1時間を超えるbisect、期待値の変更、commitの承認）。fail率pが低いと反復回数Nが増え（p=0.05でN=90）、bisectが大きく延びる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=失敗の原因が分類できたか（product bug／Qt bug／test bug／環境差）、直ったか、2行目=原因の側の見立てと確度、3行目=暫定策（testの隔離など）の有無と期限、4行目=影響する製品versionと再試験の範囲、5行目=修正の工数と暦日、6行目=risk上位3つ、7行目=直すか隔離するか、判断者と期限、8行目=担当と次の報告日。
- `COMMON.md`の報告8項目（原因はConfirmed root cause / Strong hypothesis / Ruled-out / Unknowns / Confidenceで書く）。
- 固有項目: failureの分類（product bug / Qt bug / test bug / 環境差）とrace属性と根拠、決定性の数値（fail数/N）、bisect結果と反復回数の根拠、修正の有無と再testの結果、未再現の場合は試した条件一覧。

## 次のPlaybook
- 分類がQt bugで、`debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合 → `debugging/investigate-qt-framework-bug.md`。version条件は、同じLTS系列の最新patch release（商用を含む）で再現すること。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。`failure.md`と再現手順を引き継ぐ。
- Qt bugと判断し、製品非依存のreproducerが要る → `upstream/prepare-minimal-reproducer.md`。`failure.md`を引き継ぐ。
- product bugがcrashを伴う → `debugging/investigate-crash.md`。core dumpまたはsanitizer logを引き継ぐ。
- product bugがhangやtimeout → `debugging/investigate-hang-or-ui-freeze.md`。`repro-verbose.log`を引き継ぐ。
- flakyなtestが複数ある、またはtest bug（race属性を含む）が複数のtestにある → `testing/improve-existing-test-suite.md`。flakyが1本ならこのPlaybookで完結させる。`failure.md`と`repeat.log`を引き継ぐ。
- 環境差でCIでのみ失敗する → `quality/test-automation-framework.md`。localとCIの`environment.yaml`の差分を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
