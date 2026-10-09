# 社内向けQt研修をcodebaseから作る

## 目的
対象製品で実際に使うQt技術だけを題材に、複数人向けのcurriculum（module、learning objective、実例、演習、判定、review checklist）を作り、dry-runで所要時間と合格率を測る。

## 前提条件
- 対象repositoryをbuildし、testを実行できる。製品がtarget向けのcross buildしかできない場合は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従い、hardware非依存のlibraryとtestだけをhost buildの対象にする。題材と演習はその範囲から選び、対象外にしたmoduleを`decision-log.md`に書く。
- 受講者の人数、経験、研修時間がuserから提示されている。
- 受講者のQtの基礎が足りない場合の事前学習（例: Qt Academyの無料course、KDAB等の第三者trainingやbook。`GLOSSARY.md`の「Qt Group製品（商用）とその公式page」）をuserと決め、`decision-log.md`に書く。製品codeを使わない一般論は外部教材に任せてよい。
- 個人向けの教材は`training/qt-introduction.md`、`training/qt-for-cpp-engineers.md`、`training/qml-qt-quick-onboarding.md`、`training/project-onboarding.md`で作る。このPlaybookはそれらを複数人向けに編成し、評価を付ける。
- 4本の研修Playbookが共通で使う手順は、このPlaybookに置く。対象は、技術inventoryの抽出（step 2）、code例の検証（step 5）、演習patchの作成と判定（step 6、7）、worktreeの削除と差分無しの確認（step 14）である。他の4本はこれらのstepを参照する。
- 教材作成は対象repositoryの追跡fileを変更しない。build directoryと演習用worktreeは`$SCRATCH`配下に作り、成果物は`$EV`配下に置く。
- 演習用worktreeは`git worktree add --detach`で作る。branchを作らないので、COMMON.mdの承認対象（branch作成・削除、対象repositoryへのcommit）に当たらない。worktree内のlocal commitはCOMMON.mdの例外（scratch内の`git worktree`でのlocal commit）に当たる。
- 学習者は演習をagent無しで解く。学習者が業務でagentを使う場合は、`COMMON-ORG.md`の「役割ごとの必要な経験」の育成mode（先に仮説と手順を`decision-log.md`に書き、agentの結果との差を指導者が見る）にする。この2点を教材の冒頭に書く。
- 教材の題材に顧客案件のrepositoryを使う場合は、顧客資料をagentに読ませてよいかの確認（`COMMON.md`の「禁止」「承認が必要な操作」）が`decision-log.md`にあることを確かめる。確認が無ければ自社repositoryを題材にする。顧客案件を題材にした教材と演習は、当該案件の外（他案件の研修、社外）で使わない。
- 教材を作らせるuserが`COMMON-ORG.md`の「役割ごとの必要な経験」の条件（Qtと組込みLinuxで各1年程度）に満たない場合は、条件を満たす経験者を教材のreviewerに付け、reviewerの氏名か社員IDを`decision-log.md`に書く。

## 入力
- 対象repositoryの絶対path（`SRC`）、Qt prefix（`QT_PREFIX`）、Qt version、build/test command。
- 受講者の人数、C++/Qt経験の分布、研修時間（例: 3日）。
- 研修後に担当させたい作業。
- 先行する研修Playbookの`materials/`、`exercises/`、`measurements.csv`（あれば）。

## 実行手順
1. buildとtestを実行し、`environment.yaml`に記録する。build directoryは`$SCRATCH`配下に作る。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/create-internal-qt-training"; mkdir -p "$EV"
   SRC="${SRC:?}"; SCRATCH="${SCRATCH:?}"; QT_PREFIX="${QT_PREFIX:?}"
   git -C "$SRC" rev-parse HEAD > "$EV/base-commit.txt"
   cmake -S "$SRC" -B "$SCRATCH/build-training" -DCMAKE_PREFIX_PATH="$QT_PREFIX" 2>&1 | tee "$EV/configure.log"
   cmake --build "$SCRATCH/build-training" -j"$(nproc)" 2>&1 | tee "$EV/build.log"
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$SCRATCH/build-training" --no-tests=error --output-on-failure 2>&1 | tee "$EV/ctest.log"
   echo "ctest_exit=$?" >> "$EV/ctest.log"
   # ctestの集計行は「100% tests passed, 0 tests failed out of N」、最終行は「Total Test time (real) = ...」（CMake 4.3.5で実行して確認）
   ```
   Qt 5.15のqmake projectは、`$SCRATCH/b`でshadow buildする。
   ```bash
   set -o pipefail
   mkdir -p "$SCRATCH/b" && (cd "$SCRATCH/b" && "$QT_PREFIX/bin/qmake" "$SRC/<project>.pro" && make -j"$(nproc)" && QT_QPA_PLATFORM=offscreen make check) 2>&1 | tee "$EV/build-qmake.log"
   ```
2. 技術inventoryを作る。次のblockは研修Playbook 4本の共通抽出で、`inventory.csv`（列: `topic,count,example_file_line`）にcountが0のtopicも含めて書く。`count`はmatchした行数、`example_file_line`は最初のhitである。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/create-internal-qt-training"; mkdir -p "$EV"
   SRC="${SRC:?}"
   printf 'topic,count,example_file_line\n' > "$EV/inventory.csv"
   while IFS='@' read -r topic type pat; do
     n=$(rg -c --no-filename -t "$type" -e "$pat" "$SRC" | awk '{s+=$1} END{print s+0}')
     ex=$(rg -n --no-heading -m1 -t "$type" -e "$pat" "$SRC" | head -1 | cut -d: -f1,2)
     printf '%s,%s,%s\n' "$topic" "$n" "${ex#"$SRC"/}" >> "$EV/inventory.csv"
   done <<'TOPICS'
   qobject@cpp@Q_OBJECT
   connect@cpp@connect\(
   connect_old_style@cpp@SIGNAL\(|SLOT\(
   connection_type@cpp@Qt::(Queued|BlockingQueued|Direct|Unique|SingleShot)Connection
   lambda_connect@cpp@connect\(.*\[(=|&|this)[,\]]
   parent_ownership@cpp@new [A-Z][A-Za-z0-9_]*\((this|parent)\)
   smart_ptr_qobject@cpp@std::(unique|shared)_ptr<Q[A-Z]
   delete_qobject@cpp@\bdelete\b|deleteLater\(\)
   qpointer@cpp@QPointer<
   thread@cpp@QThread|moveToThread|QtConcurrent|QThreadPool|QRunnable|std::thread
   event_loop@cpp@\.exec\(\)|processEvents\(
   property@cpp@Q_PROPERTY
   qml_registration@cpp@QML_ELEMENT|QML_NAMED_ELEMENT|QML_SINGLETON|qmlRegister[A-Za-z]*Type|qmlRegisterSingletonInstance|setContextProperty
   qml_file@qml@^\s*import\s
   qml_loader@qml@^\s*Loader\s*\{
   qml_connections@qml@^\s*Connections\s*\{
   item_model@cpp@QAbstract(List|Item|Table)Model|QSortFilterProxyModel
   string_conversion@cpp@toStdString|fromStdString|toLatin1\(\)|toLocal8Bit\(\)
   io_ipc@cpp@QNetworkAccessManager|QTcpSocket|QUdpSocket|QLocalSocket|QDBus|QSerialPort|QCanBus|QSqlDatabase|QSettings
   qt_test@cpp@QTEST_(MAIN|GUILESS_MAIN|APPLESS_MAIN)|QSignalSpy
   TOPICS
   rg -I -o 'find_package\(Qt[56][^)]*\)' -t cmake "$SRC" | sort | uniq -c > "$EV/qt-modules.txt"
   # ripgrep 15.2.0で、6.10.2 qtdeclarative/examples/quickを対象に実行して確認した（qobject,49,scenegraph/vulkanunderqml/vulkansquircle.h:14 等、0件のtopicは「,0,」で出る）
   ```
   qmake projectは`rg -I '^QT\s*\+?=' -t qmake "$SRC" | sort | uniq -c`でmoduleを数える。`qobject`の`count`が0の場合は`SRC`の指定誤りを疑い、`rg --files "$SRC" | wc -l`で対象fileの存在を確認するまで先へ進まない。`smart_ptr_qobject`は`QRhi*`などQObjectでない型にもmatchするので、件数は候補数として扱う。
3. moduleを選ぶ。`count`が0のtopicは除外し、除外一覧を`decision-log.md`に書く。`count`が1以上のtopicを、依存順（QObject→signal/slot→event loop→thread→model→QML→C++連携→test）に並べる。受講者の経験分布から、全員が既に習得しているtopicを「事前課題」へ回す場合も、その理由を`decision-log.md`に書く。
4. moduleごとに`$EV/materials/<n>-<topic>.md`を書く。節は「learning objective（動詞で1文）」「実codeの例（file:line、Qt 5.15/6の差があれば併記）」「説明（1 page以内）」「hands-on課題」「期待結果」「review checklist（3〜5項目）」とする。
5. 教材中のcode例を検証する。対象repositoryからの引用でない例（説明用の短いcode）は、`$SCRATCH/snippets/<n>/`に最小のCMake projectとして置き、buildと実行の出力を教材に貼る。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/create-internal-qt-training"; mkdir -p "$EV/snippets"
   n=1
   cmake -S "$SCRATCH/snippets/$n" -B "$SCRATCH/snippets/$n-build" -DCMAKE_PREFIX_PATH="$QT_PREFIX" && cmake --build "$SCRATCH/snippets/$n-build"
   QT_QPA_PLATFORM=offscreen timeout 30s "$SCRATCH/snippets/$n-build/snippet" > "$EV/snippets/$n.txt" 2>&1; echo "exit=$?" >> "$EV/snippets/$n.txt"
   ```
   GUIを開く例は`QT_QPA_PLATFORM=offscreen`で実行し（描画を見る例は`COMMON.md`の規則に従う）、`exit=124`（timeout）になった例は終了処理を書き足してから再実行する。buildできない例、または説明と出力が食い違う例は教材から外す。
6. 演習を作る。各演習について、作者は「課題の初期状態」「判定test」「解答例」を、この順にscratchのworktreeで作り、3つのpatchとして`$EV/exercises/<n>/`に置く。判定testは、課題の初期状態でfailし、解答例でpassするtest（QSignalSpy、`QTRY_COMPARE`、ASan）にする。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/create-internal-qt-training"; N=1; mkdir -p "$EV/exercises/$N"
   W="$SCRATCH/ex$N"
   git -C "$SRC" worktree add --detach "$W" HEAD
   # (a) 課題の初期状態を作る（既存codeのままなら空patch）
   git -C "$W" add -A && git -C "$W" diff --cached HEAD > "$EV/exercises/$N/task.patch" && git -C "$W" -c user.name=exercise -c user.email=exercise@localhost commit -q --allow-empty -m task
   # (b) 判定test judge_ex$N を追加する（test file、CMakeの add_executable/add_test。受講者が編集するfileには触れない）
   git -C "$W" add -A && git -C "$W" diff --cached HEAD > "$EV/exercises/$N/judge.patch" && git -C "$W" -c user.name=exercise -c user.email=exercise@localhost commit -q -m judge
   # (c) 解答例を実装する
   git -C "$W" add -A && git -C "$W" diff --cached HEAD > "$EV/exercises/$N/solution.patch"
   ```
   判定testは`add_test(NAME judge_ex<N> ...)`で登録する。projectに`enable_testing()`が無ければ、`judge.patch`に含める。
7. 解答例を判定する。新しいworktreeに`task.patch`と`judge.patch`を当ててbuildし、判定testがfailすることを確認してから、`solution.patch`を当ててpassすることを確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/create-internal-qt-training"; N=1; X="$EV/exercises/$N"
   V="$SCRATCH/ex$N-verify"
   git -C "$SRC" worktree add --detach "$V" HEAD
   git -C "$V" apply --allow-empty "$X/task.patch" "$X/judge.patch"   # 空のtask.patchは--allow-emptyが無いと「No valid patches in input」で失敗する（git 2.56で確認）
   cmake -S "$V" -B "$V-build" -DCMAKE_PREFIX_PATH="$QT_PREFIX" > "$X/before-build.log" 2>&1 && cmake --build "$V-build" -j"$(nproc)" >> "$X/before-build.log" 2>&1
   echo "build_exit=$?" >> "$X/before-build.log"
   QT_QPA_PLATFORM=offscreen ASAN_OPTIONS=detect_leaks=0:fast_unwind_on_malloc=0 ctest --test-dir "$V-build" -R "^judge_ex$N\$" --no-tests=error --output-on-failure > "$X/before.txt" 2>&1
   echo "ctest_exit=$?" >> "$X/before.txt"
   git -C "$V" apply "$X/solution.patch" && cmake --build "$V-build" -j"$(nproc)" > "$X/after-build.log" 2>&1
   QT_QPA_PLATFORM=offscreen ASAN_OPTIONS=detect_leaks=0:fast_unwind_on_malloc=0 ctest --test-dir "$V-build" -R "^judge_ex$N\$" --no-tests=error --output-on-failure > "$X/after.txt" 2>&1
   echo "ctest_exit=$?" >> "$X/after.txt"
   # Qt 6.11 + CMake 4.3.5で確認: fail時は「0% tests passed, 1 tests failed out of 1」で ctest_exit=8、
   # pass時は「100% tests passed, 0 tests failed out of 1」で ctest_exit=0、test名が一致しないと「No tests were found!!!」で ctest_exit=8
   ```
   `before-build.log`が`build_exit=0`で、`before.txt`の`ctest_exit`が0以外で、失敗理由が`Not Run`（build失敗）でないことを確認する。`after.txt`は`100% tests passed, 0 tests failed out of 1`を含むことを確認する。ASanの判定は`ERROR: AddressSanitizer: heap-use-after-free`または`attempting double-free`の行で行い、Qtやfontconfig由来のleak reportで落ちないように`ASAN_OPTIONS=detect_leaks=0:fast_unwind_on_malloc=0`を付ける（Qt 6.11で`unique_ptr`とparentの二重所有を実行し、`heap-use-after-free`が出ることを確認した）。
   testはhostの画面を使わないように`QT_QPA_PLATFORM=offscreen`で実行する。offscreenで動かないtest（OpenGLやwindow activationが要るもの）は、`decision-log.md`に理由を書いて`QT_QPA_PLATFORM=vnc:port=5901`で実行する（`COMMON.md`の規則）。
   Qt 5.15のqmake projectは、判定testを`.pro`の`SUBDIRS`に足す形で`judge.patch`を作り、`(cd "$SCRATCH/ex$N-b" && "$QT_PREFIX/bin/qmake" "$V/<project>.pro" && make -j"$(nproc)" && QT_QPA_PLATFORM=offscreen make check)`で判定する。
8. 課題ごとの判定方法を`$EV/exercises/judge.md`に表で書く。列は`module,課題,patch,判定test名,修正前の結果,修正後の結果`とする。判定はstep 7の判定testに限り、「動作を目視で確認」「警告が出ない」だけの判定は不可とする。
9. review checklistを作る。各moduleのchecklistは、課題のdiffをreviewする人がYes/Noで答えられる文にする（例: 「lambda connectにcontext objectがあるか」）。
10. 時間割を作る。moduleごとの説明時間と課題時間を`$EV/schedule.md`に書き、合計が研修時間に収まることを確認する。収まらない場合は、研修後の担当作業に関係の薄いmoduleから削り、削ったtopicと理由を`decision-log.md`に書く。
11. dry-runを行う。受講者1名（または作成者以外のengineer 1名）に、受講者用worktree（`git -C "$SRC" worktree add --detach "$SCRATCH/ex<n>-<受講者ID>" HEAD`に`task.patch`を当てたもの）で課題を解かせ、step 7の`solution.patch`の代わりに受講者の変更で判定する。module別に所要時間と判定結果を`measurements.csv`へ書く（`metric=exercise_time,unit=min`と`metric=exercise_pass,unit=bool`）。実施できない場合は作成者自身の解答時間を`condition=author`で書き、dry-run未実施と報告する。受講者名は`learner-1`のようなIDに置き換える。
12. dry-run結果で判定testや説明を直し、修正点を`decision-log.md`に書く。
13. 保守手順を`$EV/maintenance.md`に書く。releaseごとにstep 2のblockを再実行し、`inventory.csv`の差分でmoduleの追加・削除を判断し、step 7で全patchが新しいHEADに当たり、修正前fail・修正後passが保たれることを確認する。続けて、予算化の材料を`$EV/staffing.md`に書く。agentは時間と件数を書き、予算と人員は人が決める。
   - 作成工数の実績: この研修の作成にかかった時間（agentの実行時間と、人が確認・dry-runに使った時間）。`measurements.csv`へ`metric=authoring_time,unit=h`で書く。
   - 受講者1人あたりの拘束時間: `schedule.md`の合計と事前課題の時間。dry-runの`exercise_time`が`schedule.md`の課題時間を超えたmoduleがあれば、その差を書く。
   - 演習の所要時間の合計: dry-run（無ければ作成者）の`exercise_time`の合計。
   - 指導者の想定工数: 説明時間＋演習のreviewと質問対応の時間（1人あたり×受講者数）。reviewと質問対応の時間は仮置きで、userと合意して`decision-log.md`に書く。
   - 教材保守の想定工数（release毎）: 上記のstep 2とstep 7を全演習で1回再実行した時間の実測（`metric=maintenance_time,unit=h`）に、patchが当たらなくなった演習の作り直し（1件あたりの作成時間の実績×想定件数。想定件数は仮置き）を足す。
14. 作業用worktreeを削除し、対象repositoryの追跡fileに差分が無いことを確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/create-internal-qt-training"; mkdir -p "$EV"
   for w in "$SCRATCH"/ex*; do [ -e "$w/.git" ] && git -C "$SRC" worktree remove --force "$w"; done
   git -C "$SRC" worktree list > "$EV/worktree-after.txt"
   git -C "$SRC" diff --quiet HEAD; echo "tracked_diff_exit=$?" >> "$EV/evidence.md"
   ```
   `tracked_diff_exit=0`が「対象repositoryの追跡fileに差分が無い」ことを示す。`worktree-after.txt`に`$SCRATCH`配下のworktreeが残っていないことも確認する。

## 判定基準
- pass: `inventory.csv`で`count`が1以上のtopicのうち、`decision-log.md`に削除理由が無いtopicすべてにmoduleがあり、`count`が0のtopicのmoduleがない。
- pass: `exercises/judge.md`の全課題に判定testがあり、全課題の`before-build.log`が`build_exit=0`、かつ`before.txt`の`ctest_exit`が0以外で、`after.txt`が`100% tests passed, 0 tests failed out of 1`を含む。
- pass: step 5で検証した全code例の出力が`snippets/`にあり、教材の説明と一致する。
- pass: `schedule.md`の合計時間が研修時間以内で、dry-run（または作成者）の`exercise_time`合計がschedule内に収まる。
- pass: `staffing.md`に作成工数の実績、受講者1人あたりの拘束時間、演習の所要時間の合計、指導者の想定工数、教材保守の想定工数があり、仮置きの値に合意した人が書かれている。
- pass: step 14の`tracked_diff_exit=0`で、`worktree-after.txt`に`$SCRATCH`配下のworktreeが無い。
- fail: 判定testが課題の初期状態でもpassする（修正前後を区別しない）、または判定が目視のみの課題がある。
- fail: 対象repositoryで使っていないAPIを主題にしたmoduleがある。
- 未判定: dry-runが実施できない。作成者の時間で報告し、合格率を未測定と書く。
- 未判定: `inventory.csv`の全topicが0件。`SRC`の指定を確認するまでmodule選定に進まない。
- 人が確認する3点:
  - （PMが確認できる点）`staffing.md`の受講者1人あたりの拘束時間が`schedule.md`の合計と事前課題の和に一致し、研修時間（入力）以内である。教材保守の想定工数と指導者の想定工数が空欄でない。
  - `exercises/judge.md`の各行について、`exercises/<n>/before-build.log`の`build_exit=0`、`before.txt`の`ctest_exit`が0以外、`after.txt`の`100% tests passed`を見る。
  - `measurements.csv`の`exercise_time`の`condition`が`author`だけなら、dry-run未実施であり合格率は未測定である。

## 証拠
- `$EV`（`<evidence-root>/create-internal-qt-training/`）の`environment.yaml`: Qt version、build system、toolchain。
- `evidence.md`: 抽出command、`base-commit.txt`の値、code例と解答例の判定結果、dry-runの記録、`tracked_diff_exit`。
- `measurements.csv`: `exercise_time`、`exercise_pass`、`authoring_time`、`maintenance_time`。
- `staffing.md`: 作成工数の実績、拘束時間、演習の所要時間の合計、指導者と教材保守の想定工数。
- `decision-log.md`: 除外topic、削ったmodule、dry-run後の修正。
- `inventory.csv`、`qt-modules.txt`、`materials/`、`snippets/`、`exercises/<n>/`（`task.patch`、`judge.patch`、`solution.patch`、`before*.txt`、`after*.txt`）、`exercises/judge.md`、`schedule.md`、`plan-3months.md`、`maintenance.md`、`worktree-after.txt`、`configure.log`、`build.log`、`ctest.log`。
- 必須: `environment.yaml`、`evidence.md`、`measurements.csv`、`decision-log.md`、`inventory.csv`、`exercises/<n>/`の3 patchと判定結果、`worktree-after.txt`。

### 根拠（source位置）
- 検証状況: 未検証。
該当なし（source位置を引用していない）。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 対象repositoryがbuildできない。
- 中断: 判定testを修正前failにできない課題が残り、課題の差し替えでも解決しない。
- 中断: 研修時間が最小構成（QObject、signal/slot、担当作業に直結する1 module）にも足りず、userが時間か範囲を変えない。
- escalation: 抽出中に見つけた危険codeを研修の題材にするか修正するかの判断が必要。`consulting/code-review.md`へ渡す。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1〜2日（inventory、教材、演習patchと判定）、人の指示と確認 3〜5人日（教材のreview、dry-run 1名、時間割の調整）、承認待ちの暦日 数日〜1週間（題材の確認、指導者の割り当て）。

## 成果物
- `COMMON.md`の報告8項目。
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論: curriculumと判定付きの演習ができたか（できた／一部／できない）と確度。dry-runの合格率（未実施なら未測定）を添える。
  2. この研修が証明しないこと: 受講後に担当作業をこなせるか、dry-runの人数（1名）の範囲外、削ったmodule。
  3. 本番との環境差: host buildだけで作った場合のtarget機器との差、受講者の経験の分布とdry-runの受講者の差。
  4. 影響範囲: 対象とした技術と受講者、製品codeは変えていないこと。
  5. いつといくら: 作成工数の実績、受講者1人あたりの拘束時間、指導者の想定工数、教材保守の想定工数（release毎）（`staffing.md`）。
  6. risk上位3: 例: 製品の変更で教材が古くなる、研修時間に収まらない、指導者の時間が取れない。
  7. 決めてほしいこと: 実施日と受講者、指導者の割り当て、教材保守の担当。判断者の役割と期限。
  8. 体制と次の報告日: 研修の担当、指導者、次の報告日（日付）。
- 予算化の材料（`staffing.md`）。
- 社内研修curriculum（`materials/`、`schedule.md`、`maintenance.md`）。
- 演習patchと判定test（`exercises/<n>/`、`exercises/judge.md`）、各moduleのreview checklist。
- dry-run結果（`measurements.csv`の要約、修正点）。
- 研修の前後を含む3か月規模の計画表の例（`$EV/plan-3months.md`）。研修本体（`schedule.md`）の前の外部教材と、後のOJTを含め、週ごとの配分を書く。配分と時間は仮置きで、userと合意して`decision-log.md`に書く。例（研修を業務時間の半分とする場合）:
  | 週 | 内容 | 使う教材・Playbook | 学習者の時間（週あたり） | 指導者の時間（週あたり、1人あたり） |
  |---|---|---|---|---|
  | 1〜2 | 外部教材（C++の復習、Qtの一般論） | Qt Academy等、第三者のtrainingやbook | 20時間 | 1時間（質問対応） |
  | 3〜4 | 入門 | `training/qt-introduction.md`、C++経験者は`training/qt-for-cpp-engineers.md` | 20時間 | 3時間（演習のreview） |
  | 5〜6 | QML（QML担当者）またはC++側の誤解矯正 | `training/qml-qt-quick-onboarding.md`、`training/qt-for-cpp-engineers.md` | 20時間 | 3時間 |
  | 7〜8 | 製品構造 | `training/project-onboarding.md` | 20時間 | 4時間 |
  | 9〜12 | OJT（担当moduleの小さな変更。agentを使う場合は育成mode） | 業務のticket | 業務時間 | 4時間（review、育成modeの差の確認） |
- 評価への使用: 判定testのpassは課題を直せたことを示すだけで、理解を測らない。人事評価や資格認定に使う場合は、追加基準（学習者が解いた理由を口頭か記述で説明し、指導者が判定して、指導者の氏名か社員IDと日付を`decision-log.md`に書く）を満たした場合に限る。追加基準を設けない場合は、教材と報告に「評価には使わない」と書く。

## 次のPlaybook
- moduleの個別教材を深める場合は、学習者のQt経験が「なし」なら`training/qt-introduction.md`、「入門済み」なら`training/qt-for-cpp-engineers.md`、QML担当なら`training/qml-qt-quick-onboarding.md`へ。`inventory.csv`と`exercises/`を引き継ぐ。
- 受講者を製品へ参加させる段階では`training/project-onboarding.md`へ。`materials/`を引き継ぐ。
- 題材にした危険codeを修正する場合は`consulting/code-review.md`へ。file:line一覧を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
