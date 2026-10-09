# QML/C++境界をreviewする

## 目的
QMLへ公開しているC++ typeとobjectについて、ownership、lifetime、thread affinity、registration整合、model通知を調べ、crash・leak・表示更新漏れにつながる境界の欠陥を証拠付きで特定する。

## 前提条件
- 対象repositoryのsourceを読め、対象のQt versionでbuildできる。buildできない場合はstatic checkのみ行い、runtime checkは「未検証」として報告する。
- `qmllint`はQt installの`bin/`にあるもの（`"$QT_PREFIX/bin/qmllint"`）を使う。Qt 6では`all_qmllint` targetか個別実行、Qt 5.15では`qmllint -U`（`--check-unqualified`）でunqualified accessを検出できる。
- GammaRay（`GLOSSARY.md`）があれば使う。無い場合はgdbとlogging categoryで代替する。
- 対象repositoryは変更しない。buildは自分が作る`$SCRATCH/build-review-qml-cpp-boundary`で行い、実験はscratch directoryへのcopyで行う。`SCRATCH`の既定は`COMMON.md`に従う。
- QML/C++境界以外の差分review（compiler warning、clang-tidy等）は`consulting/code-review.md`で行い、このPlaybookでは扱わない。

## 入力
- 対象repositoryのpathと、reviewする範囲（directory、module、または変更差分）。
- 対象のQt version、Qt prefix（`QT_PREFIX`）、QML moduleの登録方式（qmake `.pro`、CMake `qt_add_qml_module`、手動`qmlRegister*`）。
- 既知の症状があればその内容（crash、更新されないView、warningの文言）と、症状が出る操作手順。
- 起動したappが起動完了したと判断できるlog文言（無ければstep 11の`QSG_INFO`を使う）。
- 前のPlaybook（`architecture/review-qt-architecture.md`等）から引き継ぐ`environment.yaml`、`evidence.md`、`findings.md`。

## 実行手順
1. 変数を定義し、環境を記録する。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/review-qml-cpp-boundary"; mkdir -p "$EV"
   SRC="${SRC:?}"                             # 対象repositoryの絶対path
   BUILD="${SCRATCH:?}/build-review-qml-cpp-boundary"
   export PATH="${QT_PREFIX:?}/bin:$PATH"
   export QT_QPA_PLATFORM=offscreen           # COMMON.mdの規則。描画を見る場合はvnc:port=5901
   QMAKE="$QT_PREFIX/bin/qmake"; test -x "$QMAKE" || QMAKE=qmake6
   "$QMAKE" -query QT_VERSION > "$EV/qt-version.txt" || echo "未判定: qmakeが無い" >> "$EV/qt-version.txt"
   "$QT_PREFIX/bin/qmllint" --version >> "$EV/qt-version.txt"
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCMAKE_PREFIX_PATH="$QT_PREFIX" > "$EV/build.log" 2>&1 && cmake --build "$BUILD" >> "$EV/build.log" 2>&1; echo "exit=$?" > "$EV/build.exit"
   ```
   offscreenとvncではQt Quickは必ずsoftware adaptationで描き（`COMMON.md`）、`QRhi with backend`と`GL_RENDERER:`の行は必ず0件で、`Loading backend software`だけが出る。開発PCでの起動確認は、`Loading backend software`か、appに`QGuiApplication::platformName()`を1回出力させるprobeで行う。開発PCではbackendが製品と一致するかの判定は対象外とし、target機器か、userが許可したhostの画面で行う（`architecture/review-threading.md`のstep 8と同じ扱い）。
   出力を`environment.yaml`へ書く。以降の各blockは先頭で`EV`、`SRC`、`BUILD`を定義し直し、`cd`に依存しない。
2. QMLへ公開しているC++ typeとobjectを列挙し、`boundary-map.md`を作る。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qml-cpp-boundary"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qml-cpp-boundary"
   grep -rnE 'QML_ELEMENT|QML_NAMED_ELEMENT|QML_SINGLETON|QML_UNCREATABLE|QML_FOREIGN|QML_ANONYMOUS' --include='*.h' "$SRC" > "$EV/exposed-macros.txt"
   grep -rnE 'qmlRegister(Type|SingletonType|SingletonInstance|UncreatableType|AnonymousType|Interface)' --include='*.cpp' "$SRC" > "$EV/exposed-register.txt"
   grep -rnE 'setContextProperty|setInitialProperties' --include='*.cpp' "$SRC" > "$EV/exposed-context.txt"
   grep -rnE 'Q_INVOKABLE|Q_PROPERTY' --include='*.h' "$SRC" > "$EV/exposed-members.txt"
   wc -l "$EV"/exposed-*.txt
   ```
   表の列は、type名、登録方式、URI、version、instanceの生成者、生成thread、ownership設定、参照しているQML fileとする。
   `exposed-macros.txt`、`exposed-register.txt`、`exposed-context.txt`の合計が0行で、repositoryに`*.qml`がある場合は、登録をmacro化した独自wrapperがある可能性があるので、`main()`とQML engineの生成箇所を読んで登録経路を特定する。特定できるまで以降のstepを「未判定」とする。
3. registrationとimportの整合を確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qml-cpp-boundary"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qml-cpp-boundary"
   grep -rnE 'qt_add_qml_module|^\s*URI |^\s*VERSION ' --include='CMakeLists.txt' "$SRC" > "$EV/qml-modules.txt"                          # Qt 6
   grep -rnE 'QML_IMPORT_NAME|QML_IMPORT_MAJOR_VERSION|CONFIG \+= qmltypes' --include='*.pro' --include='*.pri' "$SRC" >> "$EV/qml-modules.txt"   # Qt 5.15
   grep -rhoE '^import [A-Za-z][A-Za-z0-9.]*( [0-9]+\.[0-9]+)?' --include='*.qml' "$SRC" | sort | uniq -c > "$EV/qml-imports.txt"
   ```
   `import`のURIとmajor versionが、登録側のURIとversionに一致しない組を問題とする。
   `qt_standard_project_setup(REQUIRES 6.5)`以上を指定している、またはpolicy QTP0001をNEWにしている場合、`qt_add_qml_module`のresource prefixは`/qt/qml/`になる。この場合に`qrc:/`直書きのimport pathやURLが残っていれば問題とする。最小修正は、`main()`の`engine.load(QUrl("qrc:/..."))`を`QQmlApplicationEngine::loadFromModule("<URI>", "<type名>")`（6.5以降）へ置き換えることである。resource prefixに依存しないので、`/qt/qml/`への書き換えより変更に強い。QML内のresource pathの直書きは、`Qt.resolvedUrl()`かmodule内の相対URLに置き換える。
   runtime logに`module "X" is not installed`または`is not a type`が出る場合は、この不整合を第一候補とする（位置は「根拠」）。
4. QMLから呼べる関数が返すQObject*のownershipを確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qml-cpp-boundary"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qml-cpp-boundary"
   # Q_INVOKABLEでpointerを返す宣言（constを含む）
   grep -rnE 'Q_INVOKABLE[[:space:]]+(const[[:space:]]+)?[A-Za-z_:<>]+[[:space:]]*\*' --include='*.h' "$SRC" > "$EV/invokable-ptr.txt"
   # Q_INVOKABLEでQObjectのlistやQVariantを返す宣言
   grep -rnE 'Q_INVOKABLE[[:space:]]+(QList<[^>]*\*>|QObjectList|QVariant|QVariantList|QVariantMap)' --include='*.h' "$SRC" >> "$EV/invokable-ptr.txt"
   # public slot節でpointerを返す宣言
   find "$SRC" -name '*.h' -print0 | xargs -0 -r awk '
     FNR==1 {s=0}
     /(Q_SLOTS|slots)[[:space:]]*:/ {s=1; next}
     /^[[:space:]]*(public|protected|private|signals|Q_SIGNALS)[[:space:]]*:/ {s=0}
     s && /^[[:space:]]*(virtual[[:space:]]+)?(const[[:space:]]+)?[A-Za-z_:<>]+[[:space:]]*\*[[:space:]]*[A-Za-z_]+[[:space:]]*\(/ {print FILENAME":"FNR": "$0}
   ' > "$EV/slot-ptr.txt"
   grep -rnE 'setObjectOwnership' --include='*.cpp' "$SRC" > "$EV/set-ownership.txt"
   wc -l "$EV/invokable-ptr.txt" "$EV/slot-ptr.txt"
   ```
   返すobjectにparentがなく、`QQmlEngine::setObjectOwnership(obj, QQmlEngine::CppOwnership)`も呼んでいない場合、engineはJavaScriptOwnershipとして扱い、garbage collectionでdeleteする（https://doc.qt.io/qt-6/qtqml-cppintegration-data.html 「Data Ownership」）。C++側がそのpointerを保持し続ける場合を問題とする。
   Q_PROPERTYのREADで返すobjectはownershipが変わらないので、この観点の対象外とする。
   QMLで使い終わったobjectをC++がCppOwnershipで保持し続け、誰もdeleteしない場合はleakとして問題とする。
   `invokable-ptr.txt`と`slot-ptr.txt`が両方0行で、step 2で公開typeが1つ以上ある場合は、正規表現が宣言の書式（改行、typedef、macro）を拾えていない可能性がある。公開typeのheaderを全件読み、確認したfile名を`evidence.md`に書くまでこの観点を「未判定」とする。
   runtimeで確認するなら、`QQmlEngine::objectOwnership(obj)`を`qDebug()`で出力するか、GammaRayのObjects viewでparentの有無を見る。
5. context propertyの寿命を確認する。
   step 2の`setContextProperty`ごとに、渡したobjectの生成場所と破棄場所をsourceで特定する。
   `main()`のstack上でengineより後に宣言したobjectは、engineより先に破棄される。この場合、engine破棄中にQML側が破棄済みobjectを参照するので問題とする。
   heap上のobjectにparentもdeleteもない場合はleakとして問題とする。
   Qt 6では、context propertyをqmllintとqmlcachegenが型解決できないので、置き換えを改善案に書く。第一候補は`QML_SINGLETON`（または`QML_NAMED_ELEMENT`との組み合わせ）とstatic `create(QQmlEngine *, QJSEngine *)`の組み合わせで、型が`.qmltypes`に載るのでqmllintとqmlcachegenから見える。root objectへ値を渡すだけなら、QML側に`required property`を宣言し、C++から`QQmlApplicationEngine::setInitialProperties()`で渡す。`qmlRegisterSingletonInstance`はruntimeの登録で`.qmltypes`に載らないので、tooling上の利点がcontext propertyと変わらないことを改善案に明記し、第一候補にしない。
   Qt 5.15でも`qmlRegisterSingletonInstance`（5.14以降）と`QML_SINGLETON`（5.15以降）が使える。
6. singletonとQMLから参照するobjectのthread affinityを確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qml-cpp-boundary"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qml-cpp-boundary"
   grep -rnE 'moveToThread|QThread::create|new QThread' --include='*.cpp' "$SRC" > "$EV/thread-moves.txt"
   ```
   thread checkが掛かるのは`qmlRegisterSingletonInstance`の経路だけで、2つの経路で確認方法が違う。
   - `qmlRegisterSingletonInstance`に渡すinstanceの`thread()`がQML engineのthreadと異なる場合、Qtは登録を拒否してsingletonをnullにする。check関数`checkSingletonInstance()`を呼ぶのはこの経路のfunctorだけである。このとき次のwarningが出るので、step 11のlogで確認する。
   - `QML_SINGLETON`（とstatic `create()`、`qmlRegisterSingletonType`のcallback）が返すinstanceにはthread checkが無い。別threadのinstanceを返してもwarningは出ずにsingletonとして使われ、最初のbindingの接続で後述の`qFatal`になる。この経路はruntime logで検出できないので、create関数が返すinstanceの生成場所と`moveToThread`の有無をsourceで必ず確認し、`thread-moves.txt`と照合する。cross-threadなら、`qFatal`の文言がまだ出ていなくてもseverity highとする。
   ```text
   Registered object must live in the same thread as the engine it was registered with
   ```
   QMLのbindingが別threadに住むobjectのsignalへ接続しようとすると、Qtは次の文言で`qFatal`する。
   ```text
   QQmlEngine: Illegal attempt to connect to
   ```
   前者（`qmlRegisterSingletonInstance`経路のwarning）は誤動作（severity medium）、後者はcrash（severity high）として扱う。`QML_SINGLETON`のcreate経路で別threadのinstanceを返すsourceは、前段のとおりseverity highとする。
   既存instanceをcreate関数から返す場合、`QQmlEngine::setObjectOwnership(instance, QQmlEngine::CppOwnership)`を呼んでいなければ問題とする。
   runtimeではgdbで`p obj->thread()`と`p QThread::currentThread()`を比較する。
7. lambda captureとqueued connectionの組み合わせを確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qml-cpp-boundary"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qml-cpp-boundary"
   grep -rnE 'connect\(.*\[(this|=|&)' --include='*.cpp' --include='*.h' "$SRC" > "$EV/lambda-connect.txt"
   ```
   clazyを使う場合は、先に`clazy-standalone --help`でcheck一覧を出すoptionを確認し、その一覧を`$EV/clazy-checks.txt`へ保存する。`connect-3arg-lambda`と`lambda-in-connect`が一覧にある場合だけ、`clazy-standalone -p "$BUILD" -checks=<一覧にあったcheck> <対象.cpp>`を実行して`$EV/clazy.txt`へ保存する。一覧に無いcheck名は使わず、「未実行」と記録する。対象`.cpp`が0件ならclazyは実行せず、その旨を記録する。
   receiver contextを渡さない3引数connectのlambdaが`this`やraw pointerをcaptureしている場合、capture先が先に破棄されるとdanglingになるので問題とする。
   最小修正は、第3引数にcontext objectを渡すか、`QPointer`でcaptureしてlambda先頭でnullを確認する。
   `Qt::QueuedConnection`でQObject*を引数に渡す箇所は、送信から配送までの間に引数のobjectを破棄しうる経路がある場合に限り問題とする。Qtは配送までにpointer先の破棄を検出しない。破棄しうる経路の例は、送信直後に`delete`/`deleteLater`する、引数のobjectが別threadに住み配送前にそのthreadで破棄される、引数のobjectのparentがreceiverより先に破棄される、である。引数のobjectがreceiverより長く生きる（application全体のsingleton、receiverのparent）か、ownershipごと受信側へ渡して送信側が触らない設計の場合は問題にしない。この形は広く正しく使われているので、経路を示せない箇所は`findings.md`に書かない。問題とした場合の最小修正は、送信側で`QPointer`をcaptureしたlambdaを`QMetaObject::invokeMethod(receiver, [p = QPointer<Foo>(obj)] { if (p) ...; }, Qt::QueuedConnection)`の形で送り、受信時にnullを確認する。slotの引数型を`QPointer`に変える修正はmetatype登録が必要になるので採らない。
8. parent ownershipとsmart pointerの併用を確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qml-cpp-boundary"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qml-cpp-boundary"
   grep -rnE '(std::unique_ptr|std::shared_ptr|QScopedPointer|QSharedPointer)<' --include='*.h' --include='*.cpp' "$SRC" > "$EV/smart-ptr.txt"
   grep -rnE 'make_(unique|shared)<[^>]+>\([^)]*\)|reset\(new [A-Za-z_]+\(|setParent\(' --include='*.cpp' --include='*.h' "$SRC" > "$EV/smart-ptr-parent.txt"
   ```
   smart pointerで保持するQObjectにparentがあること自体は問題にしない。`Parent`のmember `std::unique_ptr<Child>`が`make_unique<Child>(this)`で作られている場合、member破棄が`QObject::~QObject`より先に走り、子は自分をparentから外すのでdouble deleteは起きない。
   問題とするのは、smart pointerの破棄より先にparentが破棄される経路がある場合に限る。例は、smart pointerの保持者とparentが別objectで保持者の方が長生きする、`QSharedPointer`や`std::shared_ptr`のcopyがparentより長く生きる、後から`setParent()`で寿命の短いobjectへ付け替える、の3つである。
   問題とした箇所は、`-fsanitize=address`を付けたbuildで該当経路を実行し、`AddressSanitizer: attempting double-free`または`AddressSanitizer: heap-use-after-free`が出れば`evidence`列を`runtime`にする。
9. QMLから呼ばれるQ_INVOKABLE/slotの再入性を確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qml-cpp-boundary"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qml-cpp-boundary"
   grep -rnE 'processEvents|QEventLoop|->exec\(\)|\.exec\(\)' --include='*.cpp' "$SRC" > "$EV/reentrancy.txt"
   ```
   Q_INVOKABLEやslotの中でevent loopを回す経路がある場合、戻った後の`this`参照を問題とする。
   signalをemitし、QML側handlerが呼び出し元objectを`destroy()`、Loaderの`active = false`、StackViewの`pop()`で破棄できる経路がある場合も、戻った後の`this`参照を問題とする。
   最小修正は、破棄を`deleteLater()`に限定し、nested callの後に`QPointer`で生存を確認することである。
10. QAbstractItemModelの通知完全性を確認する。
    ```bash
    set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qml-cpp-boundary"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qml-cpp-boundary"
    grep -rnE 'begin(Insert|Remove|Move)(Rows|Columns)|end(Insert|Remove|Move)(Rows|Columns)|beginResetModel|endResetModel|dataChanged' --include='*.cpp' "$SRC" > "$EV/model-notify.txt"
    grep -rnA20 'roleNames' --include='*.cpp' "$SRC" > "$EV/model-roles.txt"
    ```
    次の各条件を問題とする。
    - begin/endが対になっていない場合はseverity highとする。
    - `beginInsertRows()`より前に内部containerへ追加している場合はseverity mediumとする。beginの時点で`rowCount()`は旧値を返す必要がある。
    - `roleNames()`にQML delegateが参照する名前がない場合はseverity mediumとする。
    - `dataChanged`のroles引数が空の場合は「全role」を意味する正当な呼び出しなので、表示更新漏れとしては扱わず、性能の指摘（severity low）に限る。
    unit testで`QAbstractItemModelTester`（Qt 5.11以降、`Qt::Test` module）を`FailureReportingMode::Fatal`で付けて実行し、abortしないことを確認する。
11. runtime logを取得する。
    ```bash
    set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qml-cpp-boundary"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qml-cpp-boundary"
    test -x "$BUILD/<app>" || echo "app未build: 未判定"
    QSG_INFO=1 QT_LOGGING_RULES="qt.qml.binding.removal.info=true" \
    QT_MESSAGE_PATTERN="%{time} %{category} %{type} %{message}" \
      timeout 30s "$BUILD/<app>" > "$EV/qml-runtime.log" 2>&1
    echo "exit=$?" > "$EV/qml-runtime.exit"     # 124はtimeoutによる終了で、起動成功を意味しない
    # 起動完了の確認（QSG_INFOのlog）。開発PC（offscreen/vnc）では "Loading backend software" だけが出る
    #   target QPA: Qt 5.15は "Using QRhi with backend"（QSG_RHI=1）か "GL_RENDERER:"、Qt 6.0〜6.4は "Using QRhi with backend"、Qt 6.5以降は "Creating QRhi with backend"
    grep -cE 'QRhi with backend|GL_RENDERER:|Loading backend software' "$EV/qml-runtime.log"
    grep -nE 'TypeError|ReferenceError|is not a type|is not installed|Binding loop detected|Unable to assign|Registered object must live in the same thread|Illegal attempt to connect to' "$EV/qml-runtime.log" > "$EV/qml-runtime-warnings.txt"
    ```
    起動完了の文言が0件の場合は、appが起動していないか、QMLのwindowを作っていないので、warningの件数も「未判定」とする。userから起動完了の文言を受け取っている場合はそちらを使う。
    `Binding loop detected`は6.8.3以降、`Binding loop detected for property "<名前>":`の形も加わる（6.5.3には無い）。`qt.qml.binding.removal`は既定QtWarningMsgのcategoryなので、`.info=true`で詳細が出る。`qt.qml.*=true`は判定に不要なdebug出力を増やすので使わない。
    起動しただけでは通らない経路がある。userから受け取った操作手順を実行できない場合、その経路は「未検証」とする。
    `qml-runtime-warnings.txt`の各行をstep 3〜10の該当項目へ対応づける。
12. qmllintを実行する。
    ```bash
    set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qml-cpp-boundary"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qml-cpp-boundary"
    # Qt 6、qt_add_qml_module使用時
    cmake --build "$BUILD" --target all_qmllint > "$EV/qmllint.log" 2>&1; echo "exit=$?" > "$EV/qmllint.exit"
    # Qt 6、qt_add_qml_module未使用時
    qmllint -I <import-path> <file.qml> >> "$EV/qmllint.log" 2>&1
    # Qt 6.5以降: --jsonでcategoryごとに機械集計する（各warningの"id"がcategory名）
    qmllint --json "$EV/qmllint.json" -I <import-path> <file.qml ...>; echo "exit=$?" >> "$EV/qmllint.exit"
    python3 -I -c 'import json,sys,collections; d=json.load(open(sys.argv[1])); c=collections.Counter(w.get("id","?") for f in d["files"] for w in f.get("warnings",[])); print("files", len(d["files"])); [print(k,c.get(k,0)) for k in ("unqualified","missing-property","incompatible-type","import","unresolved-type")]; [print(k,v) for k,v in sorted(c.items()) if k not in ("unqualified","missing-property","incompatible-type","import","unresolved-type")]' "$EV/qmllint.json" | tee "$EV/qmllint-categories.txt"
    # Qt 5.15（-U/--check-unqualified。--jsonは無い）
    qmllint -U -I <qmltypesのdirectory> <file.qml> >> "$EV/qmllint.log" 2>&1
    grep -ciE 'unqualified access' "$EV/qmllint.log"
    ```
    Qt 6ではtextの書式がversionごとに変わるので、`qmllint-categories.txt`の数を報告し、少なくとも`unqualified`、`missing-property`、`incompatible-type`、`import`、`unresolved-type`の5つを書く。`all_qmllint` targetのtext出力（`qmllint.log`）は補助として残す。Qt 5.15のunqualified accessの文言は`unqualified access at`なので、大文字小文字を区別せずに数える。
    `unqualified`はcontext propertyか親scopeへの暗黙参照を示すので、step 5の裏付けに使う。`missing-property`と`incompatible-type`は、C++側の`Q_PROPERTY`、`Q_INVOKABLE`の型とQML側の使い方の不一致を示すので、step 2の`boundary-map.md`の該当typeに対応づける。`import`と`unresolved-type`はstep 3の登録とimportの不整合の裏付けに使う。
    qmllintを実行したfile数（`qmllint-categories.txt`の`files`行）が0の場合は、件数0をpassにせず「未判定」とする。
13. GammaRayが使え、userがhostの画面へのGammaRay windowの表示を許可した場合だけ、`timeout 300s gammaray "$BUILD/<app>"`で起動し、Objects viewで対象objectのparent、thread、Connectionsを確認してscreenshotを`$EV/`へ保存する。GammaRayが無い、または許可が無い場合は「未実行」と記録する。
14. 各問題を`findings.md`に書く。
    列は`COMMON.md`の`id,severity,file:line,failure mode,evidence,最小修正`とし、severityは`COMMON.md`の尺度（high/medium/low）を使う。型による既定値は、影響（出荷判断、安全、頻度、稼働時間）で引き上げてよく、引き上げた理由を`decision-log.md`に書く（`COMMON.md`の「severityの尺度」）。
    `evidence`列は、grepと読解だけなら`static`、step 8のASan、step 11のlog、gdb、GammaRayで確認したら`runtime`と書く。
    報告では、`runtime`の指摘だけをConfirmed root causeに入れ、`static`だけの指摘はStrong hypothesisとして確度と確定に必要な実験を書く。

## 判定基準
- pass: `boundary-map.md`がstep 2で列挙した全typeを含み、step 3〜10の各項目に「問題なし／問題あり／未判定／未検証」が記録され、step 11で起動完了の文言を1件以上確認し、`qml-runtime-warnings.txt`の各行が`findings.md`の項目に対応づけられている。
- pass: `findings.md`の全行が`COMMON.md`の6列を持ち、`evidence`列が`static`の行がConfirmed root causeに入っていない。
- fail: step 2の列挙でQMLから参照される型のうち登録経路を特定できないものが残る、または問題と判定した項目に最小修正を書けない。
- 未判定: buildできない、または起動完了の文言を確認できずstep 11〜13の結果を使えない場合は、static checkの結果だけで報告し、runtime項目を「未検証」とする。
- 未判定: grepの結果が0件で、対象が存在しないことを別の手段（header全件の読解等）で確認していない項目は、passに数えない。
- 開発PC（offscreen/vnc）での起動完了は`Loading backend software`かprobeの`platformName()`で数え、backendが製品と一致するかの判定は対象外とする。
- 人が確認する3点:
  - `qml-runtime.log`に起動完了の行が1件以上あることを見る。0件ならwarning 0件は「問題なし」ではない。
  - `findings.md`の`evidence`列が`runtime`の行について、`qml-runtime-warnings.txt`の行かASanの出力を指していることを見る。`static`の行がConfirmedに入っていないかも見る。
  - （PMが確認できる点）要約1行目の件数が`findings.md`のhigh、medium、lowの行数の和と一致し、そのうち`evidence`列が`runtime`の行数が要約2行目の「実行で確かめた指摘」の数と同じか。

## 証拠
- `<evidence-root>/review-qml-cpp-boundary/boundary-map.md`: 公開type一覧（step 2の表）。
- `<evidence-root>/review-qml-cpp-boundary/findings.md`: `COMMON.md`の列に従う問題一覧。
- `<evidence-root>/review-qml-cpp-boundary/`配下のgrep出力（`exposed-*.txt`、`invokable-ptr.txt`、`slot-ptr.txt`等）。
- `<evidence-root>/review-qml-cpp-boundary/qml-runtime.log`、`qml-runtime.exit`、`qml-runtime-warnings.txt`、`qmllint.log`、`qmllint.json`、`qmllint-categories.txt`、clazy出力、GammaRay screenshot。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。`measurements.csv`は不要。

### 根拠（source位置）
- 検証状況: command実行済み（Qt 6.11.2、offscreen）。
URLの参照日は2026-10-14。
- vnc portの指定: 5.15.19 qvncintegration.cpp:65、6.10.2 同:30。Qt 5.15の`qmllint --version`: 5.15.19 tools/qmllint/main.cpp:104。開発PCで`QRhi with backend`が0件、`Loading backend software`だけが出ることは、Qt 6.11.2のoffscreenで確認した。
- `loadFromModule`: qtdeclarative/src/qml/qml/qqmlapplicationengine.h 6.5.3と6.10.2:32。`module "X" is not installed`/`is not a type`: 5.15.19 qqmltypedata.cpp:724、qqmlimport.cpp:1050、6.10.2 qqmlimport.cpp:179、876。
- `checkSingletonInstance()`: 6.10.2 qtdeclarative/src/qml/qml/qqml.cpp:521-536、呼び出し546、565（6.8.3も同じ、6.5.3は341、366、385）。`QML_SINGLETON`のcreate経路: 6.10.2 qqmlengine.cpp:1840-1875。`Registered object must live in the same thread`: 5.15.19 qqml.cpp:92、6.5.3 同:353、6.8.3/6.9.3/6.10.2 同:533。`Illegal attempt to connect to`: 5.15.19 qqmlnotifier.cpp:131、6.5.3/6.8.3/6.9.3 同:97、6.10.2 同:101。
- `Binding loop detected`: 5.15.19 qqmlabstractbinding.cpp:194、6.5.3 qqmlabstractbinding.cpp:160とqqmlpropertybinding.cpp:149、6.8.3 同:160と151、6.9.3と6.10.2 同:159と154。6.8.3以降の`Binding loop detected for property`はqqmlbinding.cpp:173。`Unable to assign [undefined] to`: 5.15.19 qqmlbinding.cpp:467、6.5.3 同:531、6.8.3〜6.10.2 同:544。
- `qt.qml.binding.removal`: 5.15.19 qv4qobjectwrapper.cpp:92、6.5.3 同:54、6.8.3 同:52、6.9.3 同:53、6.10.2 同:55。
- qmllint: `--json`は tools/qmllint/main.cpp 6.5.3:57、6.10.2:90。warningの`id`はqqmljslinter.cpp 6.5.3:361、6.10.2:453。category名は6.10.2 qmlcompiler/qqmljslogger.cpp:80、84、95、143、149、6.5.3 同:27、34、37、38、44。Qt 5.15の`-U`は5.15.19 tools/qmllint/main.cpp:110、`unqualified access at`はtools/qmllint/scopetree.cpp:375。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 対象をbuildできず、同じbuild failureに3回失敗した場合は`debugging/investigate-build-failure.md`へ移るかuserへ報告する。
- escalation: 修正にQML moduleのpublic API（URI、version、property名）の変更が必要な場合、または商用Qt moduleの挙動が原因候補の場合。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 3〜8時間、人の指示と確認 1〜3時間、承認待ちの暦日 0〜1日（一時変更とprobeを入れるbuildの承認）。境界をまたぐQML moduleとC++ classの数に比例して延びる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=画面とC++の境界で異常終了・memoryの漏れ・表示の更新漏れにつながる欠陥が何件見つかったか（重さ別）と確度、2行目=実行で確かめた指摘とsourceを読んだだけの指摘の数（この作業が証明しないこと）、3行目=大きな作り替えなしに当てられる修正があるか、4行目=影響する画面と製品version、再試験の範囲、5行目=highとmediumの修正の工数と暦日、6行目=直さずに出荷した場合に利用者に起きること（異常終了、古い表示）の上位3つ、7行目=どの指摘を出荷前に直すか、判断者と期限、8行目=担当と次の報告日。
- `COMMON.md`の報告8項目。原因の判定はConfirmed root cause（`runtime`の指摘）とStrong hypothesis（`static`の指摘）に分けて書く。
- boundary map。
- `findings.md`。各行にid、severity、file:line、failure mode、evidence、最小修正を含む。
- 未検証項目と、検証に必要な環境。

## 次のPlaybook
- cross-thread accessが見つかった場合は`architecture/review-threading.md`へ移る。`boundary-map.md`と`findings.md`を引き継ぐ。
- double deleteやdanglingをruntimeで再現できた場合は`debugging/investigate-crash.md`へ移る。ASan出力と再現手順を引き継ぐ。
- model通知の過剰（空roles、頻繁なresetModel）が表示性能に影響している場合は`performance/qml-performance.md`へ移る。`findings.md`を引き継ぐ。
- 修正の実装が依頼範囲に含まれる場合は、変更後に`consulting/code-review.md`で差分をreviewする。`findings.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
