# Qt入門を実projectで行う

## 目的
Qt未経験または経験の浅い開発者が、対象repositoryの実codeを使ってQObject、ownership、signal/slot、event loop、thread affinityを理解し、小さな変更を自力で完了できる教材と演習を作る。

## 前提条件
- 対象repositoryをbuildし、testを実行できる。製品がtarget向けのcross buildしかできない場合は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従い、hardware非依存のlibraryとtestだけをhost buildの対象にする。題材と演習はその範囲から選び、対象外にしたmoduleを`decision-log.md`に書く。
- 研修Playbookは学習者のQt経験で選ぶ。Qt経験が「なし」または「読める程度」なら、C++経験の有無に関係なくこのPlaybookを使う。QObjectとsignal/slotを書いたことがある（入門済み）C++経験者の誤解矯正は`training/qt-for-cpp-engineers.md`を使う。QML担当者は入門後に`training/qml-qt-quick-onboarding.md`、製品構造の把握は`training/project-onboarding.md`へ進む。
- 学習者のQtの基礎が足りない場合の事前学習（例: Qt Academyの無料course、KDAB等の第三者trainingやbook。`GLOSSARY.md`の「Qt Group製品（商用）とその公式page」）をuserと決め、`decision-log.md`に書く。製品codeを使わない一般論は外部教材に任せてよい。
- 教材作成は対象repositoryの追跡fileを変更しない。build directoryと演習用worktreeは`$SCRATCH`配下に作り、演習の解答例を含め成果物は`$EV`配下に置く。
- 技術inventoryの抽出と、演習patchの作成・判定は`training/create-internal-qt-training.md`のstep 2、6、7と同じ手順で行う。
- 学習者は演習をagent無しで解く。学習者が業務でagentを使う場合は、`COMMON-ORG.md`の「役割ごとの必要な経験」の育成mode（先に仮説と手順を`decision-log.md`に書き、agentの結果との差を指導者が見る）にする。この2点を教材の冒頭に書く。
- 教材の題材に顧客案件のrepositoryを使う場合は、顧客資料をagentに読ませてよいかの確認（`COMMON.md`の「禁止」「承認が必要な操作」）が`decision-log.md`にあることを確かめる。確認が無ければ自社repositoryを題材にする。顧客案件を題材にした教材と演習は、当該案件の外（他案件の研修、社外）で使わない。
- 教材を作らせるuserが`COMMON-ORG.md`の「役割ごとの必要な経験」の条件（Qtと組込みLinuxで各1年程度）に満たない場合は、条件を満たす経験者を教材のreviewerに付け、reviewerの氏名か社員IDを`decision-log.md`に書く。

## 入力
- 対象repositoryの絶対path（`SRC`）、Qt prefix（`QT_PREFIX`）、Qt version、build/test command。
- 学習者の人数とC++経験。
- 学習者が最初に担当する予定の作業（画面、module、bugの種類）。
- 使える時間（例: 2日）。

## 実行手順
1. buildとtestを実行し、学習者が同じ手順で再現できる形で`environment.yaml`と`materials/00-setup.md`に書く。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/qt-introduction"; mkdir -p "$EV"
   SRC="${SRC:?}"; SCRATCH="${SCRATCH:?}"; QT_PREFIX="${QT_PREFIX:?}"
   cmake -S "$SRC" -B "$SCRATCH/build-training" -DCMAKE_PREFIX_PATH="$QT_PREFIX" 2>&1 | tee "$EV/configure.log"
   cmake --build "$SCRATCH/build-training" -j"$(nproc)" 2>&1 | tee "$EV/build.log"
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$SCRATCH/build-training" --no-tests=error --output-on-failure 2>&1 | tee "$EV/ctest.log"
   echo "ctest_exit=$?" >> "$EV/ctest.log"
   ```
   Qt 5.15のqmake projectは、in-source buildを避けて`$SCRATCH/b`でshadow buildする。
   ```bash
   set -o pipefail
   mkdir -p "$SCRATCH/b" && (cd "$SCRATCH/b" && "$QT_PREFIX/bin/qmake" "$SRC/<project>.pro" && make -j"$(nproc)" && QT_QPA_PLATFORM=offscreen make check) 2>&1 | tee "$EV/build-qmake.log"
   ```
   `ctest.log`の`tests passed`を含む行（例: `100% tests passed, 0 tests failed out of 12`）またはfailするtest名を記録する。
2. repositoryが実際に使うQt機能を抽出する。`training/create-internal-qt-training.md`のstep 2のblockを`EV="${EVIDENCE_ROOT:?}/qt-introduction"`に変えて実行し、`$EV/inventory.csv`を作る。このPlaybookで使うtopicは`qobject`、`parent_ownership`、`connect`、`connect_old_style`、`connection_type`、`event_loop`、`thread`、`property`、`qml_registration`、`qml_file`である。`connect_old_style`が1以上なら旧形式connect（文字列ベース）を教材に含め、`qml_file`が0ならQML章を作らない。
3. 概念ごとに実codeの例を1箇所選び、`$EV/materials/<n>-<topic>.md`に「実codeの例（file:line）」「何が起きるか」「典型的な失敗」「演習」の4節で書く。対象はQObjectとparent ownership、signal/slotとconnection type、event loop（`exec()`と長い処理）、thread affinity、QMLを使うならbindingとmodel/delegate、C++連携とする。
   Qt 5.15とQt 6で異なる点は両方書く。
   - `QRegExp`はQt 5のQtCoreにあり、Qt 6ではQt5Compat moduleへ移った。Qt 6のQtCoreでは`QRegularExpression`を使う。
   - `QML_ELEMENT`はQt 5.15から使える。Qt 6では`qt_add_qml_module`と組み合わせる形が推奨で、`qmlRegisterType`はQt 5/6の両方で使える。
   - `qml`と`qmlscene`はQt 5.15とQt 6の両方にある。Qt 6（6.5.3〜6.10.2で確認）の`qmlscene`は起動時に`Warning: qmlscene is deprecated and will be removed in a future version of Qt. Please use qml instead.`を出す。
4. 教材中のcode例を検証する。対象repositoryからの引用でない説明用codeは、`training/create-internal-qt-training.md`のstep 5と同じ手順で`$SCRATCH/snippets/<n>/`に置いてbuildと実行（`QT_QPA_PLATFORM=offscreen`と`timeout 30s`付き）を行い、出力を`$EV/snippets/<n>.txt`に保存して教材に貼る。buildできない例は教材から外す。
5. 演習を概念ごとに1つ作る。各演習は「変更するfile」「期待する動作」「判定test」を持ち、作者は判定testを解答より先に書く。判定testは課題の初期状態でfailし、正しい解答でpassするものに限る。例を示す。
   | 概念 | 課題の初期状態 | 判定test（`judge_ex<n>`） | 修正前 | 修正後 |
   |---|---|---|---|---|
   | ownership | 既存dialogに子objectを追加するcodeがあるが、parentを渡していない | dialogを作り`dialog.findChild<子の型*>()`が非nullで、dialog破棄後に子への`QPointer`がnullになることを`QVERIFY`で確認する | `findChild`がnullでfail | pass |
   | signal/slot | 既存signalに新しいslotが接続されていない | `QSignalSpy`でsignalの発行を確認し、slotの効果（memberの値）を`QCOMPARE`で確認する | slotの効果が無くfail | pass |
   | event loop | 1秒のbusy loopを持つ関数 | `QElapsedTimer`で関数の戻りが100 ms未満であることを`QVERIFY`し、結果の到着を`QTRY_COMPARE`で待つ | 戻りが1秒以上でfail | pass |
   | thread affinity | worker threadからUI側objectのmemberを直接呼ぶ | 受け側のslotで`QThread::currentThread()`を記録し、`QTRY_COMPARE(記録したthread, 受け側object.thread())`で確認する | worker threadで実行されfail | pass |
   「`QT_FATAL_WARNINGS=1`でabortしない」は判定に使わない。parentを渡し忘れても警告は出ず、worker threadからの直接呼び出しでも`QObject: Cannot create children for a parent that is in a different thread.`は親子を作る場合にしか出ないので、修正前後を区別できない。
6. 各演習の`task.patch`、`judge.patch`、`solution.patch`を作り、修正前failと修正後passを確認する。手順は`training/create-internal-qt-training.md`のstep 6とstep 7で、`EV="${EVIDENCE_ROOT:?}/qt-introduction"`、演習用worktreeは`git -C "$SRC" worktree add --detach "$SCRATCH/ex<n>" HEAD`、buildは`cmake -S "$SCRATCH/ex<n>-verify" -B "$SCRATCH/ex<n>-verify-build"`とする。結果は`$EV/exercises/<n>/before.txt`と`after.txt`に残す。解答の所要時間を`measurements.csv`へ書く（`metric=exercise_time,unit=min,condition=author`）。
7. 学習者1名で試行できる場合は、`task.patch`を当てた学習者用worktreeで解かせ、`judge.patch`を当てて判定する。所要時間とつまずいた箇所を`measurements.csv`と`decision-log.md`に書く。学習者名は`learner-1`のようなIDに置き換える。できない場合は未実施と報告する。
8. 作業用worktreeを削除し、対象repositoryの追跡fileに差分が無いことを確認する。`training/create-internal-qt-training.md`のstep 14のblockを`EV="${EVIDENCE_ROOT:?}/qt-introduction"`に変えて実行する。

## 判定基準
- pass: `inventory.csv`の`count`が1以上の概念すべてに教材と演習があり、`count`が0の概念の教材がない。
- pass: 全演習の`before-build.log`が`build_exit=0`、かつ`before.txt`の`ctest_exit`が0以外で、`after.txt`が`100% tests passed, 0 tests failed out of 1`を含む。
- pass: 教材の実codeの例がすべて`file:line`で示され、現在のHEADで一致し、説明用code例の実行出力が`snippets/`にある。
- pass: step 8の`tracked_diff_exit=0`で、`worktree-after.txt`に`$SCRATCH`配下のworktreeが無い。
- fail: 判定testが課題の初期状態でもpassする、または判定が目視や「動作を確認する」のような実行不能な記述である。
- fail: 教材が対象repositoryで使っていないAPIを主題にしている。
- 未判定: 学習者での試行ができない。作成者の所要時間のみで報告する。
- 人が確認する3点:
  - （PMが確認できる点）報告の演習一覧が3件で、各件に修正前の結果（fail）と修正後の結果（pass）が書かれ、`measurements.csv`の`exercise_time`の合計が要約5行目の時間と一致する。
  - 演習ごとに`exercises/<n>/before-build.log`の`build_exit=0`、`before.txt`の`ctest_exit`が0以外、`after.txt`の`100% tests passed`を見る。
  - `materials/`から1つ選び、示されたfile:lineを現HEADで開いて、説明と一致するかを見る。

## 証拠
- `$EV`（`<evidence-root>/qt-introduction/`）の`environment.yaml`: Qt version、build system、build/test command。
- `evidence.md`: 抽出command、hit数、選んだ例のfile:line、解答例の判定結果、`tracked_diff_exit`。
- `measurements.csv`: `exercise_time`。
- `decision-log.md`: 除外した概念と理由、試行で出た修正点。
- `inventory.csv`、`materials/`、`snippets/`、`exercises/<n>/`（3 patch、`before*.txt`、`after*.txt`）、`worktree-after.txt`、`configure.log`、`build.log`、`ctest.log`。
- 必須: `environment.yaml`、`evidence.md`、`measurements.csv`、`decision-log.md`、`inventory.csv`、`exercises/<n>/`の3 patchと判定結果、`worktree-after.txt`。

### 根拠（source位置）
- 検証状況: source照合済み。
- `QML_ELEMENT`のQt 5.15: 5.15.19 qtdeclarative/src/qml/qml/qqml.h:70。`QRegExp`のQt5Compat: 6.10.2 qt5compat/src/core5/text/qregexp.h。
- `qml`と`qmlscene`: 5.15.19、6.10.2のqtdeclarative/tools/。`qmlscene`の非推奨警告: 6.10.2 qtdeclarative/tools/qmlscene/main.cpp:411（6.5.3、6.8.3、6.9.3も:411）。
- `QObject: Cannot create children for a parent that is in a different thread.`: 6.10.2 qtbase/src/corelib/kernel/qobject.cpp:892。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 対象repositoryがbuildできず、演習の判定ができない。
- 中断: 使える時間が演習数に対して不足し、userが対象概念を絞らない。
- escalation: 抽出中にcrashやdata raceの疑いのあるcodeを見つけた。教材に含めず、`consulting/code-review.md`または`architecture/review-threading.md`で扱うことを提案する。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 半日程度、人の指示と確認 1人日程度（教材のreview、演習の試行）、承認待ちの暦日 0〜数日（題材の確認）。

## 成果物
- `COMMON.md`の報告8項目。
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論: 入門資料と演習3件ができたか（できた／一部／できない）と確度。演習が判定testで確かめられたかを添える。
  2. この教材が証明しないこと: 学習者が小さな変更を自力で完了できるか（学習者で試していなければ未測定）、扱わなかった概念。
  3. 本番との環境差: host buildだけで作った場合のtarget機器との差、題材から外したmodule。
  4. 影響範囲: 対象とする学習者（Qt未経験か経験の浅い開発者）と題材にしたmodule、製品codeは変えていないこと。
  5. いつといくら: 教材の作成にかかった時間、演習の所要時間の合計（`exercise_time`。作成者の時間なら学習者の下限）、学習者1人あたりの拘束時間の見込み。
  6. risk上位3: 例: 製品の変更で教材が古くなる、学習者の前提知識が足りない、指導者の時間が取れない。
  7. 決めてほしいこと: 誰にいつ使わせるか、指導者の割り当て。判断者の役割と期限。
  8. 体制と次の報告日: 教材の担当、指導者、次の報告日（日付）。
- project固有の入門資料（`materials/`）。
- 演習一覧（概念、変更するfile、判定test名、修正前と修正後の結果）と`exercises/<n>/`のpatch。
- 評価への使用: 判定testのpassは課題を直せたことを示すだけで、理解を測らない。人事評価や資格認定に使う場合は、追加基準（学習者が解いた理由を口頭か記述で説明し、指導者が判定して、指導者の氏名か社員IDと日付を`decision-log.md`に書く）を満たした場合に限る。追加基準を設けない場合は、教材と報告に「評価には使わない」と書く。

## 次のPlaybook
- 入門を終えた学習者に、標準C++の感覚で誤解しやすい箇所を矯正する場合は`training/qt-for-cpp-engineers.md`へ。`inventory.csv`を引き継ぐ。
- 学習者がQMLを主に触る場合は`training/qml-qt-quick-onboarding.md`へ。`inventory.csv`を引き継ぐ。
- 製品全体の構造を学ぶ段階では`training/project-onboarding.md`へ。`environment.yaml`を引き継ぐ。
- 複数人向けのcurriculumにする場合は`training/create-internal-qt-training.md`へ。`materials/`、`exercises/`、`measurements.csv`を引き継ぐ。
- 抽出中に見つけた危険codeは`consulting/code-review.md`へ。file:line一覧を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
