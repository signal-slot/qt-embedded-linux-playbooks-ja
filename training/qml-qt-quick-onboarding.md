# QML / Qt Quickの導入研修を行う

## 目的
新しい開発者が対象製品のQML/Qt Quick（object tree、binding、model/delegate、Loader、Connections、C++連携）を理解し、既存画面を壊さずに変更できるようにする教材と、修正前後を判定できる演習3件を作る。

## 前提条件
- 対象repositoryをbuildし、applicationを起動できる。製品がtarget向けのcross buildしかできない場合は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従い、hardware非依存のlibraryとtestだけをhost buildの対象にする。題材と演習はその範囲から選び、対象外にしたmoduleを`decision-log.md`に書く。
- 学習者はQObjectとsignal/slotの基本を知っている。知らない場合は`training/qt-introduction.md`を先に使う。
- `qmllint`が使える（`"$QT_PREFIX/bin/qmllint"`）。Qt 5.15の`qmllint`は`-U`（`--check-unqualified`）でunqualified accessを検出できるが、型解決はQt 6より弱い。Qt 6の`qmllint`に`-U`は無い。
- 演習の判定testにQt Quick Test（`QUICK_TEST_MAIN`、`TestCase`）またはQt Testを使う。
- 教材作成は対象repositoryの追跡fileを変更しない。build directoryと演習用worktreeは`$SCRATCH`配下に作り、成果物は`$EV`配下に置く。
- 技術inventoryの抽出と、演習patchの作成・判定は`training/create-internal-qt-training.md`のstep 2、6、7と同じ手順で行う。
- 学習者は演習をagent無しで解く。学習者が業務でagentを使う場合は、`COMMON-ORG.md`の「役割ごとの必要な経験」の育成mode（先に仮説と手順を`decision-log.md`に書き、agentの結果との差を指導者が見る）にする。この2点を教材の冒頭に書く。
- 教材の題材に顧客案件のrepositoryを使う場合は、顧客資料をagentに読ませてよいかの確認（`COMMON.md`の「禁止」「承認が必要な操作」）が`decision-log.md`にあることを確かめる。確認が無ければ自社repositoryを題材にする。顧客案件を題材にした教材と演習は、当該案件の外（他案件の研修、社外）で使わない。
- 教材を作らせるuserが`COMMON-ORG.md`の「役割ごとの必要な経験」の条件（Qtと組込みLinuxで各1年程度）に満たない場合は、条件を満たす経験者を教材のreviewerに付け、reviewerの氏名か社員IDを`decision-log.md`に書く。

## 入力
- 対象repositoryの絶対path（`SRC`）、Qt prefix（`QT_PREFIX`）、Qt version、QML import path、起動command。
- 学習者のQML経験と担当予定の画面。
- 既知のQML関連bug（binding loop、見えないItem、遅い画面）の履歴。

## 実行手順
1. buildと起動を確認し、`environment.yaml`に記録する。起動は`timeout`付きで行い、scene graphの初期化logで起動完了を確認する。COMMON.mdに従いhostの画面（xcb、wayland）は使わず、logだけを見るこのstepは`QT_QPA_PLATFORM=offscreen`で起動する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/qml-qt-quick-onboarding"; mkdir -p "$EV"
   SRC="${SRC:?}"; SCRATCH="${SCRATCH:?}"; QT_PREFIX="${QT_PREFIX:?}"
   cmake -S "$SRC" -B "$SCRATCH/build-training" -DCMAKE_PREFIX_PATH="$QT_PREFIX" 2>&1 | tee "$EV/configure.log"
   cmake --build "$SCRATCH/build-training" -j"$(nproc)" 2>&1 | tee "$EV/build.log"
   QT_QPA_PLATFORM=offscreen QSG_INFO=1 timeout 30s "$SCRATCH/build-training/<app>" > "$EV/startup-stderr.log" 2>&1; echo "app_exit=$?" > "$EV/startup-exit.txt"
   # 起動完了の確認: Qt 6.5以降は「Creating QRhi with backend <名前>」、Qt 6.0〜6.4とQt 5.15（QSG_RHI=1のとき）は「Using QRhi with backend <名前>」、
   # Qt 5.15（QSG_RHI未設定）は「GL_RENDERER:」。offscreenとvncではsoftware adaptationになり「Loading backend software」だけが出る（source位置は「根拠」）。
   grep -c -E '(Creating|Using) QRhi with backend|GL_RENDERER:|Loading backend' "$EV/startup-stderr.log"
   grep -n -E 'Binding loop detected|ReferenceError|TypeError|is not a type' "$EV/startup-stderr.log" > "$EV/startup-warnings.txt"
   ```
   起動完了logの件数が0件なら起動を確認できていないので、警告の件数を「0件（問題なし）」と扱わず未判定にする。これらのlogを出さないapplication（scene graphを使わないWidgets application等）は、application固有の起動logを使う。`app_exit=124`はtimeoutで止めたことを示し、起動成功の根拠にはしない。警告の行は教材の「既存anti-pattern」候補にする。
2. QMLの使用状況を抽出する。`training/create-internal-qt-training.md`のstep 2のblockを`EV="${EVIDENCE_ROOT:?}/qml-qt-quick-onboarding"`に変えて実行し、`$EV/inventory.csv`を作る。加えて、このPlaybook固有のtopicを抽出する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/qml-qt-quick-onboarding"; mkdir -p "$EV"
   rg -I -t qml '^import ' "$SRC" | sort | uniq -c | sort -rn > "$EV/qml-imports.txt"
   rg -o -I -t qml '^\s*(Component|Repeater|ListView|GridView|PathView|TableView|StackView|SwipeView)\s*\{' "$SRC" | tr -d ' {' | sort | uniq -c > "$EV/qml-views.txt"
   rg -n -t qml '^\s*(State|Transition|Behavior|[A-Za-z]*Animation)\s*\{' "$SRC" > "$EV/qml-animation.txt"
   rg -n -t qml 'Qt\.createComponent|Qt\.createQmlObject|createObject\(' "$SRC" > "$EV/qml-dynamic.txt"
   rg -n -t cpp 'Q_PROPERTY\([^)]*\)' "$SRC" | rg -v 'NOTIFY|CONSTANT|BINDABLE' > "$EV/property-no-notify.txt"
   ```
   `NOTIFY`も`CONSTANT`も`BINDABLE`もない`Q_PROPERTY`は、QMLからbindingしても更新されないので教材の例にする。Qt 6では`BINDABLE`を持つpropertyはNOTIFYが無くてもbindingの依存として捕捉されるので、grepから除外し、教材ではQt 6のbindable property（`QProperty`、`QObjectBindableProperty`）を別の節で説明する。`setContextProperty`のhitがあれば、`QML_ELEMENT`/`QML_SINGLETON`とstatic `create()`、root objectへ渡すだけなら`required property`と`setInitialProperties()`（Qt 5.15から使え、Qt 6で推奨）との違いを書く。
3. C++から公開している型を`$EV/cpp-types.md`に表で書く。列は`型名,公開方法（QML_ELEMENT/qmlRegisterType/context property/singleton）,thread,所有者,参照しているQML file数`とする。公開型の数は、型名の一意数で数える。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/qml-qt-quick-onboarding"; mkdir -p "$EV"
   # QML_ELEMENT等を持つclass名と、qmlRegister*Type<T>のT、setContextPropertyの名前を一意化する
   { rg -o -N -t cpp -U 'class\s+\w+[^{;]*\{[^}]*?QML_(ELEMENT|NAMED_ELEMENT|SINGLETON)' "$SRC" | rg -o 'class\s+\w+' | awk '{print $2}'
     rg -o -N -t cpp 'qmlRegister[A-Za-z]*Type<\s*\w+' "$SRC" | sed 's/.*<\s*//'
     rg -o -N -t cpp 'setContextProperty\(\s*(QStringLiteral\()?"\w+"' "$SRC" | rg -o '"\w+"' | tr -d '"'
   } | sort -u > "$EV/public-types.txt"
   wc -l < "$EV/public-types.txt"
   # ripgrep 15.2.0で6.10.2 qtdeclarative/examples/quickに対して実行し、QML_*を持つ20 fileから20型名と、context property 1件が出ることを確認した
   ```
   QML file数は`rg -l -t qml '\b<型名>\b' "$SRC" | wc -l`で数える。`public-types.txt`の行数と`cpp-types.md`の行数が一致することを確認し、一致しない場合は抽出から漏れた型（macroで包んだclass等）を手で補い、`decision-log.md`に書く。
4. 既存anti-patternを探し、`$EV/antipatterns.md`に`file:line`と理由を書く。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/qml-qt-quick-onboarding"; mkdir -p "$EV"
   rg -n -t qml 'parent\.parent' "$SRC" > "$EV/ap-parent-parent.txt"
   rg -n -t qml 'Component\.onCompleted:.*=' "$SRC" > "$EV/ap-oncompleted-assign.txt"
   QT_QPA_PLATFORM=offscreen QT_LOGGING_RULES="qt.qml.binding.removal.info=true" QSG_INFO=1 timeout 30s "$SCRATCH/build-training/<app>" > "$EV/binding-removal.log" 2>&1; echo "app_exit=$?" >> "$EV/binding-removal.log"
   grep -c -E '(Creating|Using) QRhi with backend|GL_RENDERER:|Loading backend' "$EV/binding-removal.log"
   grep -n 'Overwriting binding on' "$EV/binding-removal.log" > "$EV/ap-binding-removal.txt"
   ```
   起動完了logが0件のときは、`ap-binding-removal.txt`が空でも「binding破壊なし」と扱わない。`Overwriting binding on ...`の行は、JavaScript代入でbindingを壊している箇所である。さらに`qmllint`のunqualified access警告も候補に加える（Qt 6: `qmllint <file>`、Qt 5.15: `qmllint -U <file>`）。`id: root`は公式exampleでも使われる慣習なので、anti-patternに数えない。
5. 教材を`$EV/materials/`に書く。章はobject treeとid/scope、property bindingと代入の違い、signal handlerとConnections、model/delegate（C++ modelの`roleNames`と`dataChanged`、下の`required property`の規則）、Loader/Componentと遅延生成、state/transition/animation、C++連携（`cpp-types.md`）、resource/font/imageとscene graphとする。scene graphの章では、`QSG_VISUALIZE=overdraw`と`QT_QUICK_BACKEND=software`はQt 5.15/6の両方で使え、`QSG_RHI_BACKEND`はQt 6では常に、Qt 5.15では`QSG_RHI=1`のときだけ有効と書く。各章に実codeの例をfile:lineで示す。
   次の2つは、Qt 5.15以降の移行期のcodeで繰り返し踏まれるので、model/delegateとConnectionsの章に必ず入れる。
   - delegateが`required property`を1つでも宣言すると、model roleはcontext propertyとして渡されなくなる。既存のdelegateに`required property string name`を1つ足すと、宣言していない他のrole（例: `age`）を参照している式が`ReferenceError: age is not defined`になる。delegateが使うroleをすべて`required property`で宣言するか、どれも宣言しないかのどちらかにする。`index`や`model`も使うなら`required property int index`、`required property var model`を宣言する。
   - `Connections`のhandlerは`function onFoo(<引数>) { ... }`の形で書く。Qt 5.15以降、`onFoo: ...`の形は`Implicitly defined onFoo properties in Connections are deprecated.`のwarningを出す。教材の例と演習の解答はすべて関数形式にする。

   Qt 5.15とQt 6の差を併記する。importのversion（`import QtQuick 2.15`とversionless）、登録方法（`qmlRegisterType`はQt 5/6の両方、`QML_ELEMENT`はQt 5.15から使えQt 6では`qt_add_qml_module`と組み合わせる）、起動tool（`qml`と`qmlscene`は5.15/6.10の両方にあり、Qt 6（6.5.3〜6.10.2で確認）の`qmlscene`は非推奨警告を出す）、`qmllint`の検査範囲。
6. 教材中のcode例を検証する。説明用のQML例は`$SCRATCH/snippets/<n>/`に置き、例の末尾で`Qt.quit()`を呼んで自分で終了させ、`QT_QPA_PLATFORM=offscreen timeout 30s "$QT_PREFIX/bin/qml" "$SCRATCH/snippets/<n>/main.qml"`で実行して（Qt 6.11.2の`qml`で`console.log`の出力`qml: ok`とexit 0を確認した）、出力を`$EV/snippets/<n>.txt`に保存し教材に貼る。C++を含む例は`training/create-internal-qt-training.md`のstep 5と同じ手順でbuildする。
7. 製品固有の演習を3件作る。作者は判定testを解答より先に書き、判定testは課題の初期状態でfailし、正しい解答でpassするものに限る。
   | 演習 | 課題の初期状態 | 判定test（`judge_ex<n>`） | 修正前 | 修正後 |
   |---|---|---|---|---|
   | 既存delegateに表示項目を1つ追加する（modelのroleを使う） | delegateに項目が無い | Qt Quick Testの`TestCase`で`createTemporaryObject`によりdelegateをmodel dataつきで生成し、`findChild(delegate, "<objectName>")`の`text`を`compare`する。delegateが既に使っている他のroleを表示するItemの`text`も`compare`し、`ReferenceError`が出ないことを`failOnWarning`（Qt 6.3以降）か`warning`の出力の確認で見る | `findChild`がnullでfail | pass。`required property`を足した場合は、既存のroleもすべて`required property`で宣言していること |
   | C++の`Q_PROPERTY`を1つ追加（`NOTIFY`付き）してQMLでbindする | propertyが無い、または`NOTIFY`が無い | Qt Testで`QSignalSpy`によりNOTIFY signalを確認し、`QQmlComponent`で読み込んだbinding先の値が更新されることを`QTRY_COMPARE`で確認する | build errorにならない形で用意した初期状態で、値が更新されずfail | pass |
   | `antipatterns.md`の1件（binding破壊）を`Binding`または条件付きbindingに直す | JavaScript代入でbindingを壊すcode | Qt Quick Testで、該当codeを実行した後にbinding元を変更し、binding先が追従することを`tryCompare`で確認する | 追従せずfail | pass |
   `TestCase`の`createTemporaryObject`、`findChild`、`tryCompare`はQt 5.15とQt 6.10の両方にある。判定testは`QT_QPA_PLATFORM=offscreen`を付けて実行し、offscreenで動かないtestは`COMMON.md`の規則に従う。
8. 各演習の`task.patch`、`judge.patch`、`solution.patch`を作り、修正前failと修正後passを確認する。手順は`training/create-internal-qt-training.md`のstep 6とstep 7で、`EV="${EVIDENCE_ROOT:?}/qml-qt-quick-onboarding"`、演習用worktreeは`git -C "$SRC" worktree add --detach "$SCRATCH/ex<n>" HEAD`、buildは`cmake -S "$SCRATCH/ex<n>-verify" -B "$SCRATCH/ex<n>-verify-build"`とする。結果は`$EV/exercises/<n>/before.txt`と`after.txt`に残し、解答の所要時間を`measurements.csv`へ書く（`metric=exercise_time,unit=min,condition=author`）。
9. 作業用worktreeを削除し、対象repositoryの追跡fileに差分が無いことを確認する。`training/create-internal-qt-training.md`のstep 14のblockを`EV="${EVIDENCE_ROOT:?}/qml-qt-quick-onboarding"`に変えて実行する。

## 判定基準
- pass: `inventory.csv`で`count`が1以上のQML関連topicすべてに章があり、`cpp-types.md`の行数が`public-types.txt`の型名の一意数と一致する（不一致を手で補った場合は`decision-log.md`に理由がある）。
- pass: 3演習の`before-build.log`が`build_exit=0`、かつ`before.txt`の`ctest_exit`が0以外で、`after.txt`が`100% tests passed, 0 tests failed out of 1`を含む。
- pass: `antipatterns.md`の各行に`file:line`と理由があり、実行時警告を根拠とする行はlog行を引用している。
- pass: step 9の`tracked_diff_exit=0`で、`worktree-after.txt`に`$SCRATCH`配下のworktreeが無い。
- fail: 判定testが課題の初期状態でもpassする、または判定が「画面を見て確認」だけである。
- fail: 教材が対象で使っていないQML module（例: Qt Quick 3D未使用なのに3D章）を主題にしている。
- 未判定: 起動完了log（step 1）が0件で、実行時警告の有無を判定できない。offscreenで起動完了logが出ない場合は、`QT_QPA_PLATFORM=vnc:port=5901`で再実行し、それでも出なければ実行時警告に基づく教材を未検証と書く。
- 人が確認する3点:
  - `startup-stderr.log`に起動完了logの行（offscreenなら`Loading backend software`）があることを見る。0件なら`antipatterns.md`の実行時警告の行は根拠が無い。
  - （PMが確認できる点）報告の演習一覧が3件で、各件に修正前の結果（fail）と修正後の結果（pass）が書かれ、`measurements.csv`の`exercise_time`の合計が要約5行目の時間と一致する。
  - 演習ごとに`exercises/<n>/before-build.log`の`build_exit=0`、`before.txt`の`ctest_exit`が0以外、`after.txt`の`100% tests passed`を見る。

## 証拠
- `$EV`（`<evidence-root>/qml-qt-quick-onboarding/`）の`environment.yaml`: Qt version、QML import path、QPA、backend。
- `evidence.md`: 抽出commandとhit数、`startup-stderr.log`と`startup-exit.txt`、qmllint出力へのpath、解答例の判定結果、`tracked_diff_exit`。
- `measurements.csv`: `exercise_time`。
- `decision-log.md`: 除外したtopic、anti-patternの判断、公開型の手補完。
- `inventory.csv`、`qml-*.txt`、`property-no-notify.txt`、`public-types.txt`、`cpp-types.md`、`ap-*.txt`、`antipatterns.md`、`binding-removal.log`、`materials/`、`snippets/`、`exercises/<n>/`（3 patch、`before*.txt`、`after*.txt`）、`worktree-after.txt`。
- 必須: `environment.yaml`、`evidence.md`、`measurements.csv`、`decision-log.md`、`inventory.csv`、`startup-stderr.log`、`cpp-types.md`、`antipatterns.md`、`exercises/<n>/`の3 patchと判定結果、`worktree-after.txt`。

### 根拠（source位置）
- 検証状況: command実行済み（Qt 6.11.2の`qml`でbackendのlog、required propertyのerror、Connectionsの警告を確認（2026-10-14））。
- `Creating QRhi with backend`: 6.5.3 qtdeclarative/src/quick/scenegraph/qsgrhisupport.cpp:1103、6.8.3 同:1130、6.9.3 同:1134、6.10.2 同:1134。`GL_RENDERER:`（Qt 5.15、`QSG_RHI`未設定）: 5.15.19 qsgdefaultcontext.cpp:169。`Using QRhi with backend`: 5.15.19 qsgrhisupport.cpp:197、v6.4.0 qtdeclarative 同:147（v6.5.0から`Creating`）。
- `Loading backend`: 5.15.19 qsgcontextplugin.cpp:146、6.5.3/6.8.3 同:129、6.9.3/6.10.2 同:127。`QSG_INFO`で有効になるcategory `qt.scenegraph.general`: 5.15.19 qsgrhisupport.cpp:212、6.5.3 同:150、6.8.3/6.9.3/6.10.2 同:140。Qt 6.11.2の`qml`をoffscreenとvncで実行し、`Loading backend software`だけが出ることを確認した。
- `Binding loop detected`: 5.15.19 qtdeclarative/src/qml/qml/qqmlabstractbinding.cpp:194、6.10.2 同:159。
- `BINDABLE`の依存捕捉: 6.10.2 qtdeclarative/src/qml/qml/qqmljavascriptexpression.cpp:315-327。
- `qt.qml.binding.removal`: 5.15.19 qtdeclarative/src/qml/jsruntime/qv4qobjectwrapper.cpp:92、6.10.2 同:55。`Overwriting binding on`: 5.15.19 同:488、6.10.2 同:702,711。
- `QSG_RHI_BACKEND`（Qt 5.15）: 5.15.19 qsgrhisupport.cpp:147-148。`qmlscene`の非推奨警告: 6.10.2 qtdeclarative/tools/qmlscene/main.cpp:411（6.5.3、6.8.3、6.9.3も:411）。Qt 5.15の`qmllint -U`: 5.15.19 qtdeclarative/tools/qmllint/main.cpp:110。
- delegateの`required property`とmodel role: 5.15.19 qtdeclarative/src/quick/doc/src/concepts/modelviewsdata/modelview.qdoc:169-171（「If a delegate contains required properties, the named roles are not provided.」）、6.10.2 同:157-166。Qt 6.11.2の`qml`で、`required property string name`だけを宣言したdelegateが`age`を参照すると`ReferenceError: age is not defined`になることを確認した（2026-10-14）。
- `Implicitly defined onFoo properties in Connections are deprecated.`: 5.15.19 qtdeclarative/src/qml/types/qqmlconnections.cpp:286、6.10.2 qtdeclarative/src/qmlmeta/types/qqmlconnections.cpp:380。Qt 6.11.2の`qml`でも出ることを確認した（2026-10-14）。
- `TestCase`の`createTemporaryObject`、`findChild`、`tryCompare`: 5.15.19 qtdeclarative/src/imports/testlib/TestCase.qml:658,976,1032、6.10.2 qtdeclarative/src/qmltest/TestCase.qml:766,1087,1143。`TestCase.failOnWarning`の`\since 6.3`: 6.10.2 同:1294-1295。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 対象repositoryがbuildできない、またはQMLを使っていない（`inventory.csv`の`qml_file`が0）。
- escalation: `cpp-types.md`でworker threadに属するobjectがQMLへ直接公開されており、修正判断が必要。`architecture/review-qml-cpp-boundary.md`へ渡す。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 半日〜1日、人の指示と確認 1〜2人日（教材のreview、演習の試行）、承認待ちの暦日 0〜数日（題材の確認）。

## 成果物
- `COMMON.md`の報告8項目。
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論: QML onboarding資料と演習3件ができたか（できた／一部／できない）と確度。演習が判定testで確かめられたかを添える。
  2. この教材が証明しないこと: 学習者が実際に画面を変更できるか（学習者で試していなければ未測定）、扱わなかったQMLの機能。
  3. 本番との環境差: host buildだけで作った場合のtarget機器との差、題材から外したmodule。
  4. 影響範囲: 対象とする学習者（QML担当の新しい開発者）と題材にしたmodule、製品codeは変えていないこと。
  5. いつといくら: 教材の作成にかかった時間、演習の所要時間の合計（`exercise_time`。作成者の時間なら学習者の下限）、学習者1人あたりの拘束時間の見込み。
  6. risk上位3: 例: 製品の変更で教材が古くなる、学習者の前提知識が足りない、指導者の時間が取れない。
  7. 決めてほしいこと: 誰にいつ使わせるか、指導者の割り当て。判断者の役割と期限。
  8. 体制と次の報告日: 教材の担当、指導者、次の報告日（日付）。
- QML onboarding資料（`materials/`、`cpp-types.md`、`antipatterns.md`）。
- 演習3件の`exercises/<n>/`のpatchと判定結果。
- 評価への使用: 判定testのpassは課題を直せたことを示すだけで、理解を測らない。人事評価や資格認定に使う場合は、追加基準（学習者が解いた理由を口頭か記述で説明し、指導者が判定して、指導者の氏名か社員IDと日付を`decision-log.md`に書く）を満たした場合に限る。追加基準を設けない場合は、教材と報告に「評価には使わない」と書く。

## 次のPlaybook
- C++/QML境界の問題が見つかった場合は`architecture/review-qml-cpp-boundary.md`へ。`cpp-types.md`を引き継ぐ。
- 画面が遅い問題が見つかった場合は`performance/qml-performance.md`へ。`startup-stderr.log`と`environment.yaml`を引き継ぐ。
- 複数人向けcurriculumにする場合は`training/create-internal-qt-training.md`へ。`materials/`と`exercises/`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
