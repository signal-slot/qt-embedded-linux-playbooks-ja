# Qt projectへのonboardingを行う

## 目的
Qtを使える新規参加者が、対象製品のstartup sequence、module構成、data flow、thread、外部interfaceを短時間で把握し、修正前後を判定できる3段階の演習で変更できる状態にする。

## 前提条件
- 対象repositoryをbuildし、testを実行できる。製品がtarget向けのcross buildしかできない場合は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従い、hardware非依存のlibraryとtestだけをhost buildの対象にする。題材と演習はその範囲から選び、対象外にしたmoduleを`decision-log.md`に書く。
- 参加者はQtの基本（QObject、signal/slot、QML）を知っている。知らない場合は`training/qt-introduction.md`を先に使う。
- Graphvizの`dot`がある。なければMermaid記法のtextで図を書く。
- 教材作成は対象repositoryの追跡fileを変更しない。build directory、graphviz出力、演習用worktreeは`$SCRATCH`配下に作り、成果物は`$EV`配下に置く。
- 技術inventoryの抽出と、演習patchの作成・判定は`training/create-internal-qt-training.md`のstep 2、6、7と同じ手順で行う。
- 学習者は演習をagent無しで解く。学習者が業務でagentを使う場合は、`COMMON-ORG.md`の「役割ごとの必要な経験」の育成mode（先に仮説と手順を`decision-log.md`に書き、agentの結果との差を指導者が見る）にする。この2点を教材の冒頭に書く。
- 教材の題材に顧客案件のrepositoryを使う場合は、顧客資料をagentに読ませてよいかの確認（`COMMON.md`の「禁止」「承認が必要な操作」）が`decision-log.md`にあることを確かめる。確認が無ければ自社repositoryを題材にする。顧客案件を題材にした教材と演習は、当該案件の外（他案件の研修、社外）で使わない。
- 教材を作らせるuserが`COMMON-ORG.md`の「役割ごとの必要な経験」の条件（Qtと組込みLinuxで各1年程度）に満たない場合は、条件を満たす経験者を教材のreviewerに付け、reviewerの氏名か社員IDを`decision-log.md`に書く。

## 入力
- 対象repositoryの絶対path（`SRC`）、Qt prefix（`QT_PREFIX`）、Qt version、build/test/deploy command。
- 参加者が最初に担当するmoduleまたは画面。
- 既存のarchitecture文書（あれば）。

## 実行手順
1. buildとtestを実行し、`environment.yaml`と`materials/00-build-run-test.md`に書く。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/project-onboarding"; mkdir -p "$EV"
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
   起動を教材に含める場合は`timeout 30s`と`QT_QPA_PLATFORM=offscreen`（描画を見る場合は`COMMON.md`の規則に従う）を付け、application固有の起動完了log（Qt Quickなら`QSG_INFO=1`で出る行。Qt 6.5以降は`Creating QRhi with backend <名前>`、Qt 6.0〜6.4とQt 5.15（`QSG_RHI=1`のとき）は`Using QRhi with backend <名前>`、Qt 5.15のOpenGLは`GL_RENDERER:`、offscreenとvncは`Loading backend`。`training/qml-qt-quick-onboarding.md`のstep 1を参照）で起動を確認する。deploy手順はREADMEやCI設定から転記し、実行できたものだけ「確認済み」と書く。
2. startup sequenceを追う。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/project-onboarding"; mkdir -p "$EV"
   rg -n -t cpp 'int main\(' "$SRC" > "$EV/startup-main.txt"
   rg -n -t cpp 'Q(Gui|Core)?Application\s+\w+\(|QQmlApplicationEngine|QQuickView|QMainWindow' "$SRC" > "$EV/startup-objects.txt"
   rg -n -t cpp 'engine\.load\(|setContextProperty|loadFromModule|setInitialProperties' "$SRC" > "$EV/startup-load.txt"
   ```
   `main()`から最初のwindow表示までに呼ばれる関数を順に`materials/01-startup.md`に書く。Qt 6.5以降なら`loadFromModule`、それ以前とQt 5.15なら`load(QUrl)`の形になる。
3. module構成と依存を図にする。graphvizの出力とconfigure先は`$SCRATCH`と`$EV`に置く。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/project-onboarding"; mkdir -p "$EV"
   rg -n -t cmake 'add_(library|executable)|qt_add_(library|executable|qml_module|plugin)' "$SRC" > "$EV/cmake-targets.txt"
   cmake --graphviz="$EV/deps.dot" -S "$SRC" -B "$SCRATCH/build-graph" -DCMAKE_PREFIX_PATH="$QT_PREFIX" > "$EV/graphviz.log" 2>&1 && dot -Tsvg "$EV/deps.dot" -o "$EV/deps.svg"
   # CMake 4.3.5で実行し、deps.dotが$EV側に出てsource treeの`git status --porcelain`が空のままであることを確認した
   ```
   qmake projectは`rg -n -t qmake '^TEMPLATE|^SUBDIRS|^TARGET' "$SRC"`と`rg -I -t qmake '^QT\s*\+?=' "$SRC"`で代替する。Qt moduleの一覧は、step 4で作る`qt-modules.txt`を使う。
4. thread、storage、network/IPC、hardware interfaceを抽出し、`materials/02-architecture.md`に書く。件数は`training/create-internal-qt-training.md`のstep 2のblockを`EV="${EVIDENCE_ROOT:?}/project-onboarding"`に変えて実行し、`$EV/inventory.csv`の`thread`、`io_ipc`、`property`、`qml_registration`、`qml_file`、`qml_loader`、`qml_connections`の行を使う。表を作るためのfile:line一覧は次で取る。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/project-onboarding"; mkdir -p "$EV"
   rg -n -t cpp 'QThread|moveToThread|QtConcurrent|QThreadPool|QRunnable|std::thread' "$SRC" > "$EV/arch-thread.txt"
   rg -n -t cpp 'QSqlDatabase|QSettings|QSaveFile|QStandardPaths' "$SRC" > "$EV/arch-storage.txt"
   rg -n -t cpp 'QNetworkAccessManager|QTcpSocket|QUdpSocket|QLocalSocket|QDBus|QWebSocket|QMqtt' "$SRC" > "$EV/arch-ipc.txt"
   rg -n -t cpp 'QSerialPort|QCanBus|QBluetooth|QModbus|/dev/' "$SRC" > "$EV/arch-hw.txt"
   git -C "$SRC" ls-files '*.ui' | wc -l > "$EV/ui-file-count.txt"
   ```
   threadごとに「所属するobject」「通信手段（signal、queue、mutex）」を表にする。UIがQt Quick（`inventory.csv`の`qml_file`が1以上）かWidgets（`ui-file-count.txt`が1以上）か、両方かを書く。
5. 最初に読むべきfile/directoryを10個選ぶ。`main`、最大module、変更頻度の高いfile、参加者の担当moduleのentry pointから選び、各項目に理由を1文書く。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/project-onboarding"; mkdir -p "$EV"
   git -C "$SRC" log --since="1 year ago" --format= --name-only | sort | uniq -c | sort -rn | head -20 > "$EV/hot-files.txt"
   ```
   `hot-files.txt`にはfile名だけを出し、著者名は出さない。
6. 3段階の演習を作る。作者は判定testを解答より先に書き、判定testは課題の初期状態でfailし、正しい解答でpassするものに限る。
   | 段階 | 課題の初期状態 | 判定test（`judge_ex<n>`） | 修正前 | 修正後 |
   |---|---|---|---|---|
   | 小変更 | 現在のHEAD | 変更対象の文字列または定数を使う関数の戻り値を、新しい値と`QCOMPARE`する | 旧値でfail | pass、かつ`git -C <worktree> diff --stat HEAD`の変更fileが1 file |
   | 複数component | C++ propertyが無い | `QSignalSpy`でNOTIFY signalを確認し、QMLまたはWidget側の表示値が更新されることを`QTRY_COMPARE`で確認する | 更新されずfail | pass |
   | debugging | 欠陥を仕込んだ状態（例: 1箇所の`connect`削除）を`task.patch`にする | 欠陥を検出する既存test、または作者が足した判定test | fail | 参加者の修正でpass、かつ特定したfile:lineが仕込み箇所と一致 |
   仕込んだ欠陥の内容とfile:lineは`$EV/exercises/3/answer.md`に書き、参加者には`task.patch`を当てたworktreeだけを渡す。
7. 各演習の`task.patch`、`judge.patch`、`solution.patch`を作り、修正前failと修正後passを確認する。手順は`training/create-internal-qt-training.md`のstep 6とstep 7で、`EV="${EVIDENCE_ROOT:?}/project-onboarding"`、演習用worktreeは`git -C "$SRC" worktree add --detach "$SCRATCH/ex<n>" HEAD`、buildは`cmake -S "$SCRATCH/ex<n>-verify" -B "$SCRATCH/ex<n>-verify-build"`とする。debugging演習で既存testが欠陥を検出する場合、`judge.patch`は空にし、`ctest -R`の対象をそのtest名にする。結果は`$EV/exercises/<n>/before.txt`と`after.txt`に残し、解答の所要時間を`measurements.csv`へ書く（`metric=exercise_time,unit=min,condition=author`）。
8. 人員計画の材料を`$EV/staffing.md`に書く。agentは時間と件数を書き、計画は人が決める。
   - 作成工数の実績: この教材と演習の作成にかかった時間（agentの実行時間と、人が確認した時間）。`measurements.csv`へ`metric=authoring_time,unit=h`で書く。
   - 演習の所要時間の合計: step 7の`exercise_time`（`condition=author`）の合計。参加者は作者より時間がかかるので、作者の時間は下限として扱う。
   - 指導者の想定工数: 演習1件ごとの解答のreviewと質問対応の時間×3件＋教材の説明時間。値は仮置きで、userと合意して`decision-log.md`に書く。
   - 戦力化の目安: 3段階の演習（小変更、複数component、debugging）をすべて判定testでpassしたことを、担当moduleの小さな変更を任せられる目安とする（Playbook集の経験則）。任せる作業の範囲は人が決める。目安は配員の参考で、評価には使わない（評価に使う場合は「成果物」の追加基準）。
9. 作業用worktreeを削除し、対象repositoryの追跡fileに差分が無いことを確認する。`training/create-internal-qt-training.md`のstep 14のblockを`EV="${EVIDENCE_ROOT:?}/project-onboarding"`に変えて実行する。

## 判定基準
- pass: `materials/`にstartup、module図（`deps.svg`またはMermaid）、thread表、外部interface表、重要file10個があり、file:lineが現HEADと一致する。
- pass: 3演習の`before-build.log`が`build_exit=0`、かつ`before.txt`の`ctest_exit`が0以外で、`after.txt`が`100% tests passed`を含み、`ctest_exit=0`である。
- pass: build/test/deployのうち実行できなかった手順が「未確認」と明記されている。
- pass: `staffing.md`に作成工数の実績、演習の所要時間の合計、指導者の想定工数、戦力化の目安があり、仮置きの値に合意した人が書かれている。
- pass: step 9の`tracked_diff_exit=0`で、`worktree-after.txt`に`$SCRATCH`配下のworktreeが無い。
- fail: 重要file一覧に理由のない項目がある。
- fail: 判定testが課題の初期状態でもpassする。debugging演習では、欠陥を仕込んでもtestがpassする（判定不能）。
- 未判定: deploy環境にaccessできない。deploy手順を未確認として報告する。
- 人が確認する3点:
  - `materials/01-startup.md`の関数の順を、`startup-main.txt`と`startup-load.txt`のfile:lineで2〜3箇所たどって確かめる。
  - 演習ごとに`exercises/<n>/before-build.log`の`build_exit=0`、`before.txt`の`ctest_exit`が0以外、`after.txt`の`100% tests passed`を見る。debugging演習は`answer.md`のfile:lineと`task.patch`の変更行が一致するかを見る。
  - （PMが確認できる点）`staffing.md`の演習の所要時間の合計が、`measurements.csv`の`exercise_time`3行の和と一致し、指導者の想定工数と戦力化の目安が空欄でない。`materials/00-build-run-test.md`で、「確認済み」と「未確認」の手順が分けて書かれている。

## 証拠
- `$EV`（`<evidence-root>/project-onboarding/`）の`environment.yaml`: Qt version、build system、toolchain、target。
- `evidence.md`: 抽出commandとhit数、`deps.svg`へのpath、解答例の判定結果、`tracked_diff_exit`。
- `measurements.csv`: `exercise_time`、`authoring_time`。
- `staffing.md`: 作成工数の実績、演習の所要時間の合計、指導者の想定工数、戦力化の目安。
- `decision-log.md`: 重要file選定の理由、除外したmodule。
- `inventory.csv`、`startup-*.txt`、`cmake-targets.txt`、`deps.dot`、`deps.svg`、`arch-*.txt`、`hot-files.txt`、`materials/`、`exercises/<n>/`（3 patch、`before*.txt`、`after*.txt`、debugging演習の`answer.md`）、`worktree-after.txt`。
- 必須: `environment.yaml`、`evidence.md`、`measurements.csv`、`decision-log.md`、`inventory.csv`、`materials/`、`exercises/<n>/`の3 patchと判定結果、`worktree-after.txt`。

### 根拠（source位置）
- 検証状況: 未検証。
該当なし（source位置を引用していない）。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 対象repositoryがbuildできない。
- 中断: testが存在せず、作者が判定testを追加してもdebugging演習の欠陥を検出できない。testなしの2段階で報告する。
- escalation: 抽出中にthread間の無保護共有やproduction credentialの追跡を見つけた。教材に含めず、userへ報告する。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 半日〜1日、人の指示と確認 1〜2人日（教材のreview、演習の試行）、承認待ちの暦日 0〜数日（題材の確認）。

## 成果物
- `COMMON.md`の報告8項目。
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論: 教材と3段階の演習ができたか（できた／一部／できない）と確度。演習が判定testで確かめられたかを添える。
  2. この教材が証明しないこと: 参加者が実際に戦力になるか（dry-runをしていなければ未測定）、教材の対象外にしたmodule。
  3. 本番との環境差: host buildだけで作った場合のtarget機器との差、確認できなかったdeploy手順。
  4. 影響範囲: 教材が対象とするmoduleと画面、製品codeは変えていないこと。
  5. いつといくら: 作成工数の実績、演習の所要時間の合計、指導者の想定工数（`staffing.md`）。
  6. risk上位3: 例: 製品codeの変更で教材が古くなる、指導者の時間が取れない、参加者のQtの経験が前提に足りない。
  7. 決めてほしいこと: 指導者の割り当てと期間、参加者に最初に任せる作業。判断者の役割と期限。
  8. 体制と次の報告日: 指導者、参加者、次の報告日（日付）。
- 人員計画の材料（`staffing.md`）。
- architecture概要（`materials/01-startup.md`、`02-architecture.md`、`deps.svg`）。
- 重要file一覧（10個、理由付き）。
- 3段階演習の`exercises/<n>/`のpatchと判定結果。
- 評価への使用: 判定testのpassは課題を直せたことを示すだけで、理解を測らない。人事評価や資格認定に使う場合は、追加基準（学習者が解いた理由を口頭か記述で説明し、指導者が判定して、指導者の氏名か社員IDと日付を`decision-log.md`に書く）を満たした場合に限る。追加基準を設けない場合は、教材と報告に「評価には使わない」と書く。

## 次のPlaybook
- 参加者がQtの基本を知らない場合は`training/qt-introduction.md`へ。`environment.yaml`を引き継ぐ。
- QML担当者には`training/qml-qt-quick-onboarding.md`へ。`02-architecture.md`のUI節を引き継ぐ。
- architecture上の問題が見つかった場合は`architecture/review-qt-architecture.md`へ。`deps.svg`とthread表を引き継ぐ。
- 複数人向けcurriculumにする場合は`training/create-internal-qt-training.md`へ。`materials/`と`exercises/`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
