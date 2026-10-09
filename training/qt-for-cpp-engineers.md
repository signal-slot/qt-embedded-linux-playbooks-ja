# C++経験者向けのQt導入研修を行う

## 目的
このPlaybookはagentに教材と演習を作らせる手順であり、読み物ではない。Qt入門済みのC++経験者向けに、QObjectのlifetime、meta-object、event-driven設計について標準C++の感覚から生じる誤解を、対象repositoryの実codeを例に矯正する教材と、修正前後を判定できる演習3件を作る。自分で読む場合は、doc.qt.ioの5ページと、`GLOSSARY.md`の「QObjectとC++の違い」を読む。所有、signal、threadについては[Object Trees & Ownership](https://doc.qt.io/qt-6/objecttrees.html)、[Signals & Slots](https://doc.qt.io/qt-6/signalsandslots.html)、[Threads and QObjects](https://doc.qt.io/qt-6/threads-qobject.html)の3ページを読む。mocとdataの共有については[The Meta-Object System](https://doc.qt.io/qt-6/metaobjects.html)、[Implicit Sharing](https://doc.qt.io/qt-6/implicit-sharing.html)の2ページを読む。

## 前提条件
- 対象repositoryをbuildし、testを実行できる。製品がtarget向けのcross buildしかできない場合は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従い、hardware非依存のlibraryとtestだけをhost buildの対象にする。題材と演習はその範囲から選び、対象外にしたmoduleを`decision-log.md`に書く。
- 研修Playbookは学習者のQt経験で選ぶ。このPlaybookは、modern C++（RAII、smart pointer、lambda、`std::thread`）を使え、QObjectとsignal/slotを書いたことがある（Qt入門済み）学習者が対象である。Qt経験が「なし」または「読める程度」なら、C++経験の有無に関係なく`training/qt-introduction.md`を使う。
- 対象repositoryの危険codeの一覧（risk list）を作ることはこのPlaybookの目的ではない。危険codeの洗い出しと修正判断は`consulting/code-review.md`で行い、static analysis（clazy、clang-tidy）の導入は`quality/static-analysis.md`で行う。
- 教材作成は対象repositoryの追跡fileを変更しない。build directoryと演習用worktreeは`$SCRATCH`配下に作り、成果物は`$EV`配下に置く。
- 技術inventoryの抽出と、演習patchの作成・判定は`training/create-internal-qt-training.md`のstep 2、6、7と同じ手順で行う。
- ASan付きでbuildできるcompiler（GCCまたはClangの`-fsanitize=address`）がある。無い場合はASanを使う演習を未判定と報告する。
- 学習者は演習をagent無しで解く。学習者が業務でagentを使う場合は、`COMMON-ORG.md`の「役割ごとの必要な経験」の育成mode（先に仮説と手順を`decision-log.md`に書き、agentの結果との差を指導者が見る）にする。この2点を教材の冒頭に書く。
- 教材の題材に顧客案件のrepositoryを使う場合は、顧客資料をagentに読ませてよいかの確認（`COMMON.md`の「禁止」「承認が必要な操作」）が`decision-log.md`にあることを確かめる。確認が無ければ自社repositoryを題材にする。顧客案件を題材にした教材と演習は、当該案件の外（他案件の研修、社外）で使わない。
- 教材を作らせるuserが`COMMON-ORG.md`の「役割ごとの必要な経験」の条件（Qtと組込みLinuxで各1年程度）に満たない場合は、条件を満たす経験者を教材のreviewerに付け、reviewerの氏名か社員IDを`decision-log.md`に書く。

## 入力
- 対象repositoryの絶対path（`SRC`）、Qt prefix（`QT_PREFIX`）、Qt version、build/test command。
- 学習者の人数と、担当予定のmodule。
- 既知のcrashやthread関連bugの履歴（あれば）。

## 実行手順
1. buildとtestを実行し、`environment.yaml`に記録する。手順は`training/qt-introduction.md`のstep 1（CMakeとQt 5.15のqmake projectの両方）のblockを`EV="${EVIDENCE_ROOT:?}/qt-for-cpp-engineers"`に変えて実行する。`ctest.log`の`tests passed`を含む行またはfailするtest名を記録する。
2. 誤解しやすい箇所の使用状況を抽出する。`training/create-internal-qt-training.md`のstep 2のblockを`EV="${EVIDENCE_ROOT:?}/qt-for-cpp-engineers"`に変えて実行し、`$EV/inventory.csv`を作る。このPlaybookで使うtopicは`qobject`、`parent_ownership`、`smart_ptr_qobject`、`delete_qobject`、`lambda_connect`、`qpointer`、`connection_type`、`thread`、`property`、`string_conversion`である。`qml_registration`はこのPlaybookでは扱わず、`training/qml-qt-quick-onboarding.md`で扱う。
3. topicごとに教材の題材にする実codeの例を1〜2箇所選び、`$EV/examples.md`（列: `topic,file:line,標準C++での読み方,Qtでの実際`）に書く。題材は誤解の説明に向く箇所を選ぶ。選ぶ途中でcrashやdata raceの疑いが強い箇所を見つけた場合は、教材に使わず`$EV/handoff-code-review.md`にfile:lineと疑いの理由を書き、`consulting/code-review.md`へ渡す。
4. 学習メモを`$EV/materials/`に書く。各topicは「標準C++での常識」「Qtでの実際」「実codeの例（file:line）」「確認方法」「出典」の5節とし、topicは次の表のとおりとする。「Qtでの実際」は表の「正とする出典」に書かれていることだけを書き、「出典」節にそのURLと節名を引用する。用語の定義は`GLOSSARY.md`の「QObjectとC++の違い」を参照させ、教材で別の定義を作らない。inventoryの`count`が0のtopicは作らず、`decision-log.md`に除外理由を書く。

   | topic（inventory） | 教材に必ず入れる点 | 正とする出典（doc.qt.io、節名） |
   |---|---|---|
   | parent ownershipとRAII（`parent_ownership`、`smart_ptr_qobject`） | `~QObject`は子を`delete`し、子の`~QObject`はparentの子listから自分を外す。子がparentより先に破棄されれば安全で、逆なら二重破棄になる。stack上の子とheapのparentの宣言順の例を1つ示す。 | https://doc.qt.io/qt-6/objecttrees.html 「Construction/Destruction Order of QObjects」 |
   | QObjectはcopy/moveできない（`qobject`） | `QObject`は`Q_DISABLE_COPY`で、copyもmoveもできない。値として扱うdataは`QObject`の外（値型のstructや`Q_GADGET`）に置き、containerには`QObject*`を入れる。 | https://doc.qt.io/qt-6/object.html 「Qt Objects: Identity vs Value」 |
   | signal/slotとconnection type（`lambda_connect`、`connection_type`） | lambda connectで`this`をcaptureし、context object（第3引数）を渡さないと、receiverの破棄後もlambdaが呼ばれる。`Qt::AutoConnection`は、emit時のthreadとreceiverの所属threadで直接呼び出しかqueuedかが決まる。 | https://doc.qt.io/qt-6/signalsandslots.html 「Signals and Slots」、https://doc.qt.io/qt-6/threads-qobject.html 「Signals and Slots Across Threads」 |
   | QThreadとstd::thread（`thread`） | （1）queued connectionのslotはreceiverが属するthreadのevent loopで走るので、event loopの無いthread（`std::thread`、`run()`をoverrideした`QThread`）ではslotが走らない。（2）queued connectionの引数はcopyされてreceiverのthreadへ送られ、型がmeta-type systemに知られていないと`QObject::connect: Cannot queue arguments of type`になる。（3）`QThread` object自体は、それを作ったthreadに属し、`run()`の中のthreadには属さない。 | https://doc.qt.io/qt-6/threads-qobject.html 「Per-Thread Event Loop」「Signals and Slots Across Threads」 |
   | `deleteLater`とevent loop（`delete_qobject`） | `deleteLater`は、objectが属するthreadのevent loopへ制御が戻ったときに削除する。event loopの無いthreadに属するobjectはthread終了時に削除される。nested loop（`QDialog::exec()`等）の出入りでは処理されず、nested loopの中で`deleteLater`されたobjectはそのloopが終わった時点で削除される。signal処理中のobjectを`delete`すると、呼び出し元へ戻った後に破棄済みobjectへaccessする。 | https://doc.qt.io/qt-6/qobject.html 「deleteLater()」 |
   | moc（`qobject`） | `Q_OBJECT`は`metaObject()`等のvirtual関数を宣言するだけで、実装はmocが生成する。生成fileがlinkされないと`undefined reference to 'vtable for ...'`になる。CMakeでは`AUTOMOC`（`qt_standard_project_setup()`で有効）がこれを行う。 | https://doc.qt.io/qt-6/metaobjects.html 「The Meta-Object System」 |
   | `Q_PROPERTY`（`property`） | mocがpropertyのmeta-dataを作るので、QML、animation、`QObject::property()`が名前で読み書きできる。`NOTIFY`の無いpropertyはQMLのbindingで更新されない。 | https://doc.qt.io/qt-6/properties.html 「Requirements for Declaring Properties」 |
   | `QSharedPointer`と`std::shared_ptr`（`smart_ptr_qobject`） | parentを持つ`QObject`を共有所有しない。parentの無い`QObject`を共有所有する場合は、`QSharedPointer`のdeleterに`&QObject::deleteLater`を渡せる。 | https://doc.qt.io/qt-6/qsharedpointer.html 「QSharedPointer(X *ptr, Deleter d)」 |
   | implicit sharing | `QString`や`QList`は、参照countが2以上のときだけ書き込み時にdetach（deep copy）する。共有されたnon-constのcontainerをrange-forで回すとdetachが起きるので、`std::as_const(c)`を使う。 | https://doc.qt.io/qt-6/implicit-sharing.html 「Implicit Sharing in Detail」 |
   | `QString`変換（`string_conversion`） | `QString`の内部はUTF-16なので、`toStdString()`（UTF-8）や`fromStdString()`は呼ぶたびにencoding変換とcopyが起きる。`toLatin1()`は非Latin-1文字を失う。 | https://doc.qt.io/qt-6/qstring.html 「Detailed Description」 |
   | `QPointer`（`qpointer`） | `QPointer`は破棄を追跡するが、nullの確認と使用の間に別threadでobjectが破棄されうるので、別threadで破棄されうるobjectの寿命保護には使えない。 | https://doc.qt.io/qt-6/qpointer.html 「Detailed Description」、https://doc.qt.io/qt-6/threads-reentrancy.html 「Reentrancy and Thread-Safety」 |

   Qt 5.15とQt 6の差を併記する。`QList`はQt 6で`QVector`と同一型、`QStringRef`と`QRegExp`はQt 6でQt5Compat moduleへ移動、`QVariant`の型はQt 6で`typeId()`/`QMetaType`で扱う。Qt 5.15の教材では出典URLの`qt-6`を`qt-5`に替えた版を引用する。
5. 教材中のcode例を検証する。説明用codeは`training/create-internal-qt-training.md`のstep 5と同じ手順で`$SCRATCH/snippets/<n>/`に置いてbuildと実行（`QT_QPA_PLATFORM=offscreen`と`timeout 30s`付き）を行い、出力を`$EV/snippets/<n>.txt`に保存して教材に貼る。ownershipの例はASan付きでbuildし、`ASAN_OPTIONS=detect_leaks=0:fast_unwind_on_malloc=0`で実行した出力を貼る。
   ```bash
   EV="${EVIDENCE_ROOT:?}/qt-for-cpp-engineers"; SCRATCH="${SCRATCH:?}"; mkdir -p "$EV"; mkdir -p "$EV/snippets"
   # Qt 6.11、GCCで実行して確認: parentを先にdeleteし、その子をunique_ptrでも保持する例は
   # 「ERROR: AddressSanitizer: heap-use-after-free」で exit=1 になる
   QT_QPA_PLATFORM=offscreen ASAN_OPTIONS=detect_leaks=0:fast_unwind_on_malloc=0 timeout 30s "$SCRATCH/snippets/1-build/snippet" > "$EV/snippets/1.txt" 2>&1; echo "exit=$?" >> "$EV/snippets/1.txt"
   ```
6. 演習を3つ作る。作者は判定testを解答より先に書き、判定testは課題の初期状態でfailし、正しい解答でpassするものに限る。
   | 演習 | 課題の初期状態 | 判定test（`judge_ex<n>`） | 修正前 | 修正後 |
   |---|---|---|---|---|
   | lambda connectにcontext objectを追加する | `this`をcaptureしたlambda connectにcontext objectが無い | receiverを破棄した後にsenderのsignalをemitする。ASan付きbuildで実行する | `ERROR: AddressSanitizer: heap-use-after-free`でfail | pass |
   | worker threadからの直接呼び出しをsignal経由にする | worker threadからUI側objectのmemberを直接呼ぶ | `training/qt-introduction.md`のstep 5の「thread affinity」の行と同じ判定testを使う | 同左 | 同左 |
   | `std::unique_ptr<QObject>`とparentの二重所有を解消する | parentを持つ子を`unique_ptr`でも保持し、parentが先に破棄される | parentを破棄してから保持側を破棄する。ASan付きbuildで実行する | `heap-use-after-free`または`attempting double-free`でfail | pass |
   ASan付きbuildは、step 7のverify用configureに`-DCMAKE_CXX_FLAGS=-fsanitize=address -DCMAKE_EXE_LINKER_FLAGS=-fsanitize=address`を足して行い、`ASAN_OPTIONS=detect_leaks=0:fast_unwind_on_malloc=0`でQtやfontconfig由来のleak reportを判定から外す。`fast_unwind_on_malloc=0`は、frame pointer無しのQtを越えて`freed by thread`のstackに演習のcode（破棄した側）を出すために付ける（`debugging/investigate-crash.md`のstep 7）。
7. 各演習の`task.patch`、`judge.patch`、`solution.patch`を作り、修正前failと修正後passを確認する。手順は`training/create-internal-qt-training.md`のstep 6とstep 7で、`EV="${EVIDENCE_ROOT:?}/qt-for-cpp-engineers"`、演習用worktreeは`git -C "$SRC" worktree add --detach "$SCRATCH/ex<n>" HEAD`、buildは`cmake -S "$SCRATCH/ex<n>-verify" -B "$SCRATCH/ex<n>-verify-build"`とする。結果は`$EV/exercises/<n>/before.txt`と`after.txt`に残し、解答の所要時間を`measurements.csv`へ書く（`metric=exercise_time,unit=min,condition=author`）。
8. 作業用worktreeを削除し、対象repositoryの追跡fileに差分が無いことを確認する。`training/create-internal-qt-training.md`のstep 14のblockを`EV="${EVIDENCE_ROOT:?}/qt-for-cpp-engineers"`に変えて実行する。

## 判定基準
- pass: `examples.md`の各行に`file:line`、標準C++での読み方、Qtでの実際があり、file:lineが現HEADで存在する。
- pass: `materials/`の各topicの「出典」節が、step 4の表の「正とする出典」のURLを引用し、「教材に必ず入れる点」をすべて含む。確認は`for f in "$EV"/materials/*.md; do grep -c 'https://doc.qt.io/' "$f"; done`で、0件のfileがあればfailとする。
- pass: 3演習の`before-build.log`が`build_exit=0`で、`before.txt`の`ctest_exit`が0以外で、`after.txt`が`100% tests passed, 0 tests failed out of 1`を含む。ASanを使う演習の`before.txt`はASanの`ERROR: AddressSanitizer`行を含む。
- pass: 説明用code例の実行出力が`snippets/`にあり、教材の説明と一致する。
- pass: step 8の`tracked_diff_exit=0`で、`worktree-after.txt`に`$SCRATCH`配下のworktreeが無い。
- fail: 判定testが課題の初期状態でもpassする。
- fail: 教材が対象repositoryで使っていないAPI（例: QML未使用なのに`QML_ELEMENT`）を主題にしている。
- fail: 教材の「Qtでの実際」が、引用した出典の記述と食い違う。
- 未判定: ASan付きbuildができない。ASanを使う2演習を未判定として報告する。
- 人が確認する3点:
  - `materials/`から1 topicを選び、「出典」節のURLを開いて、「Qtでの実際」の文が出典の節に書かれていることを確かめる。
  - `exercises/<n>/before-build.log`の`build_exit=0`と`before.txt`の`ctest_exit`が0以外、`after.txt`の`100% tests passed`を3演習分見る。
  - （PMが確認できる点）報告の演習一覧が3件で、各件に修正前の結果（fail）と修正後の結果（pass）が書かれ、`measurements.csv`の`exercise_time`の合計が要約5行目の時間と一致する。`decision-log.md`に、扱わなかったtopicとその理由が書かれている。

## 証拠
- `$EV`（`<evidence-root>/qt-for-cpp-engineers/`）の`environment.yaml`: Qt version、compiler、sanitizerの有無。
- `evidence.md`: 抽出commandとhit数、解答例の判定結果、`tracked_diff_exit`。
- `measurements.csv`: `exercise_time`。
- `decision-log.md`: 題材の選定理由、除外したtopic。
- `inventory.csv`、`examples.md`、`materials/`、`snippets/`、`exercises/<n>/`（3 patch、`before*.txt`、`after*.txt`）、`handoff-code-review.md`（該当がある場合）、`worktree-after.txt`。
- 必須: `environment.yaml`、`evidence.md`、`measurements.csv`、`decision-log.md`、`inventory.csv`、`examples.md`、`exercises/<n>/`の3 patchと判定結果、`worktree-after.txt`。

### 根拠（source位置）
- 検証状況: source照合済み。
URLの参照日は2026-10-14。
- 出典の節名は6.10.2のdocumentation sourceで確認した。
  - Object Trees & Ownership: qtbase/src/corelib/doc/src/objectmodel/objecttrees.qdoc:6、:47。
  - Qt Objects: Identity vs Value: object.qdoc:55。
  - Signals & Slots: signalsandslots.qdoc:6、:35。
  - The Meta-Object System: metaobjects.qdoc:6。
  - The Property System: properties.qdoc:20。
  - Implicit Sharing: qtbase/src/corelib/doc/src/implicit-sharing.qdoc:19、:79。
  - Threads and QObjects: qtdoc/doc/src/frameworks-technologies/threads.qdoc:524、:588、:669。
- `QThread` objectの所属: threads.qdoc:659。`Cannot queue arguments of type`: 6.10.2 qobject.cpp:94。`Q_DISABLE_COPY(QObject)`: 6.10.2 qobject.h:395。
- `deleteLater`のdocumentation（event loopの無いthread、nested loop）: 6.10.2 qtbase/src/corelib/kernel/qobject.cpp:2400-2424。deferred deleteのlevel比較: qcoreapplication.cpp:1848-1863。
- `QString`の内部表現: 6.10.2 qstring.cpp:1708-1709。`toStdString()`のUTF-8: 5.15.19 qtbase/src/corelib/text/qstring.h:1549-1550、6.10.2 qstring.h:1070。
- `QSharedPointer`のdeleterと`deleteLater`: 6.10.2 qtbase/src/corelib/tools/qsharedpointer.cpp:396-405。
- `qt_standard_project_setup()`が`CMAKE_AUTOMOC`を有効にする: 6.10.2 qtbase/src/corelib/Qt6CoreMacros.cmake:3632-3634。
- Qt 5.15とQt 6の差: `QList`と`QVector`は6.10.2 qtbase/src/corelib/tools/qcontainerfwd.h:39、Qt5Compatは6.10.2 qt5compat/src/core5/text/qstringref.h、qregexp.h、`QVariant::typeId()`は6.10.2 qtbase/src/corelib/kernel/qvariant.h:466。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 対象repositoryがbuildできない。
- escalation: 題材の選定中にdata raceやuse-after-freeの疑いが強いcodeを見つけ、production codeの修正判断が必要。`handoff-code-review.md`を添えて`consulting/code-review.md`へ渡す。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 半日〜1日、人の指示と確認 1〜2人日（教材のreview、演習の試行）、承認待ちの暦日 0〜数日（題材の確認）。

## 成果物
- `COMMON.md`の報告8項目。
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論: 学習メモと演習3件ができたか（できた／一部／できない）と確度。演習が判定testで確かめられたかを添える。
  2. この教材が証明しないこと: 学習者の誤解が実際に直るか（学習者で試していなければ未測定）、扱わなかったtopic。
  3. 本番との環境差: host buildだけで作った場合のtarget機器との差、題材から外したmodule。
  4. 影響範囲: 対象とする学習者（Qt入門済みのC++経験者）と題材にしたmodule、製品codeは変えていないこと。
  5. いつといくら: 教材の作成にかかった時間、演習の所要時間の合計（`exercise_time`。作成者の時間なら学習者の下限）、学習者1人あたりの拘束時間の見込み。
  6. risk上位3: 例: 製品の変更で教材が古くなる、学習者の前提知識が足りない、指導者の時間が取れない。
  7. 決めてほしいこと: 誰にいつ使わせるか、指導者の割り当て。判断者の役割と期限。
  8. 体制と次の報告日: 教材の担当、指導者、次の報告日（日付）。
- 学習メモ（`materials/`）と題材一覧（`examples.md`）。
- 演習3件の`exercises/<n>/`のpatchと判定結果。
- 危険codeの引き継ぎ（`handoff-code-review.md`、該当がある場合）。
- 評価への使用: 判定testのpassは課題を直せたことを示すだけで、理解を測らない。人事評価や資格認定に使う場合は、追加基準（学習者が解いた理由を口頭か記述で説明し、指導者が判定して、指導者の氏名か社員IDと日付を`decision-log.md`に書く）を満たした場合に限る。追加基準を設けない場合は、教材と報告に「評価には使わない」と書く。

## 次のPlaybook
- 危険codeの洗い出しと修正判断は`consulting/code-review.md`へ。`handoff-code-review.md`を引き継ぐ。
- thread関連の疑いが多い場合は`architecture/review-threading.md`へ。`handoff-code-review.md`のthread行を引き継ぐ。
- QMLを担当する学習者には`training/qml-qt-quick-onboarding.md`へ。`inventory.csv`を引き継ぐ。
- 複数人向けcurriculumにする場合は`training/create-internal-qt-training.md`へ。`materials/`と`exercises/`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
