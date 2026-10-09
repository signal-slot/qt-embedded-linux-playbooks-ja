# Qt code reviewを行う

## 目的
style論ではなく、QObject lifetime、thread affinity、signal/slot、model/view、QML/C++ APIのdefectと実害のあるengineering riskを、static toolと読解で見つけ、位置・failure mode・最小修正付きで報告する。

## 前提条件
- 対象repositoryのsourceとreview対象の差分を読める。
- 対象のQt versionでconfigureでき、`compile_commands.json`を生成できる。生成できない場合はclazyとclang-tidyを省略し、grepと読解のみで行う旨を報告する。
- clazy、clang-tidy、qmllintのうち使えるものを確認し、無いものは「未実行」として記録する。
- 対象repositoryは変更しない。configureとbuildは自分が作る`$SCRATCH/build-code-review`（`SCRATCH`の既定は`COMMON.md`）で行い、userの既存build directoryは使わない。修正はuserが依頼した場合に限り、依頼範囲のfileだけに行う。
- このPlaybookは差分のreviewに使う。static analysisをCIへ組み込む作業は`quality/static-analysis.md`、QML/C++境界の全体reviewは`architecture/review-qml-cpp-boundary.md`、threading設計の全体reviewは`architecture/review-threading.md`で行う。

## 入力
- review対象。base branchとHEAD、PR/MR番号、または差分file一覧。
- 対象のQt version、Qt prefix（`QT_PREFIX`）、target platform、C++ standard。
- userが重視する観点（crash、性能、移植性、testability）。
- 前のPlaybook（`architecture/review-qt-architecture.md`、`architecture/review-threading.md`、`architecture/review-qml-cpp-boundary.md`）から引き継ぐ`findings.md`があれば受け取る。

## 実行手順
1. 変数を定義し、範囲と環境を記録する。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/code-review"; mkdir -p "$EV"
   SRC="${SRC:?}"                             # 対象repositoryの絶対path
   BUILD="${SCRATCH:?}/build-code-review"
   BASE=<base commit or branch>
   export PATH="${QT_PREFIX:?}/bin:$PATH"
   export QT_QPA_PLATFORM=offscreen           # COMMON.mdの規則
   git -C "$SRC" diff --stat "$BASE"..HEAD > "$EV/diff-stat.txt"
   git -C "$SRC" diff --name-only --diff-filter=d "$BASE"..HEAD > "$EV/diff-files.txt"
   wc -l < "$EV/diff-files.txt"
   grep -E '\.(cpp|cc|cxx)$' "$EV/diff-files.txt" | sed "s|^|$SRC/|" > "$EV/diff-cpp.txt"
   grep -E '\.qml$' "$EV/diff-files.txt" | sed "s|^|$SRC/|" > "$EV/diff-qml.txt"
   QMAKE="$QT_PREFIX/bin/qmake"; test -x "$QMAKE" || QMAKE=qmake6   # COMMON.mdのPATH規則
   "$QMAKE" -query QT_VERSION > "$EV/qt-version.txt" || echo "未判定: qmakeが無い" >> "$EV/qt-version.txt"
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_PREFIX_PATH="$QT_PREFIX" -DCMAKE_EXPORT_COMPILE_COMMANDS=ON > "$EV/configure.log" 2>&1; echo "exit=$?" > "$EV/configure.exit"
   ```
   `QT_QPA_PLATFORM=offscreen`は、step 12のctestでGUI testがhostの画面にwindowを出さないために設定する。
   `diff-files.txt`が0行の場合は、`$BASE`の指定が誤っているので、userに確認するまで以降を実行しない。
   差分file一覧、commit hash、Qt versionを`environment.yaml`と`evidence.md`へ書く。
2. compiler warningを集める。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/code-review"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-code-review"
   cmake --build "$BUILD" --clean-first > "$EV/build.log" 2>&1; echo "exit=$?" > "$EV/build.exit"
   grep -E 'warning:|error:' "$EV/build.log" | sort | uniq -c | sort -rn > "$EV/warnings-all.txt"
   grep -F -f "$EV/diff-files.txt" "$EV/warnings-all.txt" > "$EV/warnings.txt"
   ```
   `--clean-first`で全fileを再compileするので、build済みfileのwarningも出る。
   `warnings.txt`の全件を`findings.md`の候補に入れる。`build.exit`が0でない場合は、build failureを先に記録する。
3. clazyを実行する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/code-review"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-code-review"
   clazy-standalone --help > "$EV/clazy-help.txt" 2>&1
   ```
   `clazy-help.txt`でcheck一覧を出すoptionを確認し、その一覧を`$EV/clazy-checks.txt`へ保存する。
   `diff-cpp.txt`が1行以上ある場合だけ、`xargs -a "$EV/diff-cpp.txt" -r clazy-standalone -p "$BUILD" -checks=level0,level1,<一覧にあった追加check> > "$EV/clazy.txt" 2>&1`を実行する。0行の場合はclazyを実行せず、「対象の`.cpp`なし」と記録する。
   追加checkの候補は`thread-with-slots`、`connect-3arg-lambda`、`lambda-in-connect`、`qproperty-without-notify`、`incorrect-emit`、`connect-non-signal`とし、`clazy-checks.txt`に無い名前は使わない。
   level0とlevel1の指摘は原則すべて候補に入れ、採用しない指摘には理由を書く。
4. clang-tidyを差分fileに対して実行する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/code-review"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-code-review"
   xargs -a "$EV/diff-cpp.txt" -r clang-tidy -p "$BUILD" \
     -checks='-*,bugprone-*,performance-*,clang-analyzer-*' \
     -header-filter='.*/(src|lib)/.*' > "$EV/clang-tidy.txt" 2>&1
   ```
   `-header-filter`はrepositoryのheaderを置くdirectoryに合わせて書き換え、差分のheaderが含まれることを`diff-files.txt`と照合する。
   `diff-cpp.txt`が0行で差分がheaderだけの場合は、そのheaderをincludeする`.cpp`を1つ選んで渡し、選んだfileを`evidence.md`に書く。
   `bugprone-use-after-move`、`bugprone-dangling-handle`、`clang-analyzer-cplusplus.NewDelete`の指摘はseverity highの候補とする（3つとも`clang-tidy -list-checks`で実在を確認する）。
5. QObject lifetimeを確認する。
   - 探し方: `xargs -a "$EV/diff-cpp.txt" -r grep -nE 'new [A-Z][A-Za-z0-9_]*\(' > "$EV/new-objects.txt"`で差分fileのheap生成を列挙する。
   - 探し方: `xargs -a "$EV/diff-cpp.txt" -r grep -nE 'delete [a-z]|\.reset\(|make_unique|QScopedPointer|QSharedPointer|setParent\(|addWidget\(|setCentralWidget\(|setLayout\(|addItem\(' > "$EV/ownership.txt"`でdeleteの責任者と所有権の移譲を見る。
   - 問題とする条件: parentもsmart pointerもない`new`で、生成後にlayout追加、`setCentralWidget()`、`setParent()`等で所有権を移譲していないことを読解で確認したもの（leak）。
   - 問題とする条件: parentを持つobjectを、parentより長生きするsmart pointerでも管理している（double delete）。
   - 問題とする条件: slotやevent handler内で`delete this`や呼び出し元objectの直接`delete`を行う（use-after-free）。
   - 問題とする条件: `deleteLater()`を呼んだ後にpointerを使い続ける。
   - 最小修正の型: parentを渡すか、smart pointerかのどちらか一方にする。event loop内からの破棄は`deleteLater()`にする。非所有の参照は`QPointer`にし、使用前にnullを確認する。
6. thread affinityを確認する。
   - 探し方: `xargs -a "$EV/diff-cpp.txt" -r grep -nE 'moveToThread|QtConcurrent::run|QThreadPool|new QThread|std::thread|Qt::DirectConnection|Qt::BlockingQueuedConnection|QSqlDatabase::(addDatabase|database|cloneDatabase)|QSqlQuery' > "$EV/threads.txt"`
   - 問題とする条件: 他threadに住むQObjectのmember関数を直接呼ぶ。
   - 問題とする条件: `QTimer`、`QSocketNotifier`、`QNetworkAccessManager`を、それが住むthreadと別のthreadから操作する。
   - 問題とする条件: `QPixmap`や`QWidget`をGUI thread以外で触る。
   - 問題とする条件: GUI threadで`wait()`、`waitFor*()`、`QFuture::result()`を呼ぶ。
   - 問題とする条件: `QSqlDatabase`のconnectionを、`addDatabase`したthreadと別のthread（`QtConcurrent::run`、`QThreadPool`のtask、worker thread）で`QSqlDatabase::database(<名前>)`や`QSqlQuery`に使う。connectionは作ったthreadでしか使えない（「Threads and the SQL Module」）。runtimeでは`QSqlDatabasePrivate::database: requested database does not belong to the calling thread.`が出る。最小修正は、threadごとに別名のconnectionを`addDatabase`（同じ設定なら`cloneDatabase`）で作り、そのthreadの中だけで使うことである（Qt 6.8以降は`QSqlDatabase::moveToThread()`も使える）。
   - 最小修正の型: `QMetaObject::invokeMethod(obj, lambda, Qt::QueuedConnection)`（Qt 5.10以降）かsignalで対象threadへ渡す。結果は`QFutureWatcher`（Qt 5/6）または`QFuture::then()`（Qt 6.0以降、6.10 qfuture.qdoc:1214）で受ける。`QImage`を使い`QPixmap`はGUI threadで作る。
   - 差分がthread構成そのものを変える場合は、`architecture/review-threading.md`へ委譲する。
7. signal/slotを確認する。
   - 探し方: `xargs -a "$EV/diff-cpp.txt" -r grep -nE 'connect\(|SIGNAL\(|SLOT\(' > "$EV/connects.txt"`
   - 問題とする条件: `SIGNAL()`/`SLOT()`の文字列接続で、接続先の誤りがruntimeにしか分からない。
   - 問題とする条件: context objectのないlambdaが`this`をcaptureする。
   - 問題とする条件: 同じ接続を初期化のたびに重ねて多重発火する。
   - 問題とする条件: QMLから参照する`Q_PROPERTY`にNOTIFYも`BINDABLE`もなく、`CONSTANT`でもないので、QMLのbindingが更新されない。Qt 6では`BINDABLE`を持つpropertyはNOTIFYが無くてもbindingの依存として捕捉されるので（6.10.2 qtdeclarative/src/qml/qml/qqmljavascriptexpression.cpp:315-327）、対象から外す。
   - 最小修正の型: `&Class::signal`の関数pointer接続にする。lambda接続には第3引数でcontextを渡す。`Qt::UniqueConnection`はlambdaやfunctorの接続には効かない（member関数pointerの接続でのみ効く）ので、接続を1回だけ行う場所に移す。NOTIFY signalを追加し、値が変わった時だけemitする。
8. model/viewを確認する。
   - 探し方: `xargs -a "$EV/diff-cpp.txt" -r grep -nE 'begin(Insert|Remove|Move)|end(Insert|Remove|Move)|beginResetModel|endResetModel|dataChanged|roleNames|createIndex' > "$EV/models.txt"`
   - 問題とする条件: begin/endの対応漏れ（severity high）。
   - 問題とする条件: `beginInsertRows()`前にcontainerを変更している（severity medium）。
   - 問題とする条件: `roleNames()`に無いroleをQML delegateが参照している（severity medium）。
   - 問題とする条件: `index()`が範囲checkなしで`createIndex()`する（severity high）。
   - 問題とする条件: `QSortFilterProxyModel`のsource変更をsignalなしで行う（severity medium）。
   - `dataChanged`のroles引数が空の場合は「全role」を意味する正当な呼び出しなので、更新漏れとしては扱わず、性能の指摘（severity low）に限る。
   - 最小修正の型: 変更前にbegin、変更後にendを対で呼ぶ。unit testに`QAbstractItemModelTester`（Qt 5.11以降）を`FailureReportingMode::Fatal`で追加する。
9. QML/C++ APIを確認する。
   - 差分がQML公開type（`QML_ELEMENT`、`qmlRegister*`、`setContextProperty`、`Q_INVOKABLE`、public slot）を含むかを、`sed "s|^|$SRC/|" "$EV/diff-files.txt" | xargs -r grep -nE 'QML_ELEMENT|QML_SINGLETON|qmlRegister|setContextProperty|Q_INVOKABLE|slots[[:space:]]*:' > "$EV/qml-exposed-diff.txt"`で確認する。
   - 含む場合は、`architecture/review-qml-cpp-boundary.md`のstep 4〜10を差分fileに限定して実行し、その`findings.md`の行をこのPlaybookの`findings.md`へ転記する。判定基準はboundaryのPlaybookに従い、このPlaybookでは重複して定義しない。
   - 含まない場合は「対象なし」と記録する。
10. qmllintを実行する。
    ```bash
    set -o pipefail; EV="${EVIDENCE_ROOT:?}/code-review"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-code-review"
    # Qt 6、qt_add_qml_module使用時
    cmake --build "$BUILD" --target all_qmllint > "$EV/qmllint.txt" 2>&1; echo "exit=$?" > "$EV/qmllint.exit"
    # Qt 6.5以降、差分fileを個別実行し、--jsonでcategoryごとに集計する
    #   各warningの"id"がcategory名
    xargs -a "$EV/diff-qml.txt" -r qmllint --json "$EV/qmllint.json" -I <import-path>; echo "exit=$?" >> "$EV/qmllint.exit"
    python3 -I -c 'import json,sys,collections; d=json.load(open(sys.argv[1])); c=collections.Counter(w.get("id","?") for f in d["files"] for w in f.get("warnings",[])); print("files", len(d["files"])); [print(k,c.get(k,0)) for k in ("unqualified","missing-property","incompatible-type","import","unresolved-type")]; [print(k,v) for k,v in sorted(c.items()) if k not in ("unqualified","missing-property","incompatible-type","import","unresolved-type")]' "$EV/qmllint.json" | tee "$EV/qmllint-categories.txt"
    # Qt 5.15（-U/--check-unqualified。--jsonは無い）
    xargs -a "$EV/diff-qml.txt" -r qmllint -U -I <qmltypesのdirectory> >> "$EV/qmllint.txt" 2>&1
    grep -ciE 'unqualified access' "$EV/qmllint.txt"
    ```
    Qt 6ではtextの書式がversionごとに変わるので、`qmllint-categories.txt`の数で報告し、少なくとも`unqualified`、`missing-property`、`incompatible-type`、`import`、`unresolved-type`を書く。`all_qmllint`のtext出力（`qmllint.txt`）は補助とする。Qt 5.15のunqualified accessの文言は`unqualified access at`なので、大文字小文字を区別せずに数える。
    `diff-qml.txt`が0行の場合は「対象なし」とし、件数0をpassに数えない。
    `unqualified`はcontext propertyか親scopeへの暗黙参照なので、step 9の候補に入れる。`missing-property`と`incompatible-type`はC++側の型とQML側の使い方の不一致なので、step 9の`qml-exposed-diff.txt`の該当typeに対応づけ、`import`と`unresolved-type`は登録とimportの不整合としてstep 9でboundaryのPlaybookへ渡す。
11. scene graph、resource、error handlingを確認する。
    ```bash
    set -o pipefail; EV="${EVIDENCE_ROOT:?}/code-review"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-code-review"
    xargs -a "$EV/diff-cpp.txt" -r grep -nE 'QOpenGLFunctions|glBindTexture|glDraw' > "$EV/direct-gl.txt"
    xargs -a "$EV/diff-cpp.txt" -r grep -nE '\.open\(|->open\(|\.start\(|\.exec\(' > "$EV/unchecked-calls.txt"
    ```
    Qt 6でscene graphに直接OpenGL呼び出しをしている箇所は、RHI backendがOpenGL以外のときに動作しないので記録する。
    `unchecked-calls.txt`の各行を読み、`QFile::open()`、`QSqlQuery::exec()`の戻り値を見ていない箇所と、`QProcess::start()`の起動失敗を受け取る手段が無い箇所を問題とする。`QProcess`の最小修正は、`QProcess::errorOccurred`（Qt 5.6以降。`QProcess::FailedToStart`）か`started`のsignalで結果を受ける形とする。GUI threadで`waitForStarted()`を呼ぶ修正は、step 6のGUI threadの`waitFor*()`の指摘を新たに生むので採らない。worker threadの中で同期的に使う場合に限り、`waitForStarted()`の戻り値の確認を最小修正にしてよい。
12. testを実行し、Qt warningを確認する。
    ```bash
    set -o pipefail; EV="${EVIDENCE_ROOT:?}/code-review"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-code-review"
    ctest --test-dir "$BUILD" -N > "$EV/ctest-list.txt" 2>&1; tail -1 "$EV/ctest-list.txt"
    ctest --test-dir "$BUILD" --output-on-failure > "$EV/ctest.txt" 2>&1; echo "exit=$?" > "$EV/ctest.exit"
    # QtTestはwarningを QWARN  : <test>() <message> の形でtest logに出す。fatal化せずにこの行を集める
    ctest --test-dir "$BUILD" -V > "$EV/ctest-verbose.txt" 2>&1; grep -E '^QWARN' "$EV/ctest-verbose.txt" | sort | uniq -c | sort -rn > "$EV/ctest-qwarn.txt"
    ```
    `ctest-list.txt`が`Total Tests: 0`の場合は、testが存在しないのでこのstepを「未判定」とし、testabilityの指摘として記録する。
    `QT_FATAL_WARNINGS`の使い分けは`COMMON.md`の規則に従う（testでは使わない）。
    `ctest-qwarn.txt`の各warningについて、そのtestの`ignoreMessage`対象でなく、offscreen plugin由来（`This plugin does not support`で始まる文言）でもないものだけをsourceで確認して`findings.md`に入れる。
    warningをtest側で検出させる修正案は、Qt 6.3以降なら`QTest::failOnWarning(pattern)`、Qt 6.8以降なら引数なしの`QTest::failOnWarning()`とする。
    差分が触るclassをどのtestも参照していない場合は、testabilityの指摘として記録する。
13. 指摘を`findings.md`にまとめる。
    列は`COMMON.md`の`id,severity,file:line,failure mode,evidence,最小修正`とし、severityは`COMMON.md`の尺度（high/medium/low）を使う。型による既定値は、影響（出荷判断、安全、頻度、稼働時間）で引き上げてよく、引き上げた理由を`decision-log.md`に書く（`COMMON.md`の「severityの尺度」）。
    `evidence`列は、tool出力、grep、読解だけなら`static`、test、sanitizer、再現で確認したら`runtime`と書く。
    報告では、`runtime`の指摘だけをConfirmed root causeに入れ、`static`だけの指摘はStrong hypothesisとして確度と確定に必要な実験を書く。

## 判定基準
- pass: 差分の全fileについてstep 5〜8の4観点に「問題なし／問題あり／対象なし」が記録され、step 9は「対象なし」かboundaryの結果の転記がある。
- pass: step 2〜4、10、12のtool出力が`$EV`に保存されているか、未実行の理由が記録され、highの各指摘に最小修正と根拠が書かれている。
- pass: `findings.md`の全行が`COMMON.md`の6列を持ち、`evidence`列が`static`の行がConfirmed root causeに入っていない。
- fail: configureできず、かつ差分の読解でも4観点の判定ができないfileが残る。
- 未判定: toolが無い、またはtestが存在しない場合は、該当stepを「未実行」として報告し、残りで判定する。
- 未判定: 対象fileが0件のstepの件数0は、passに数えない。
- 人が確認する3点:
  - `findings.md`のhighの行のfile:lineを差分（`git diff "$BASE"..HEAD`）で開き、failure modeがその行で起きうるかを読む。
  - `evidence`列が`static`の行がConfirmedに入っていないこと、`runtime`の行が`ctest-qwarn.txt`等のpathを指していることを見る。
  - （PMが確認できる点）`findings.md`のhigh・medium・lowの行数の和が要約の指摘件数と一致し、highの各行に最小修正があるか。未実行のtool（`ctest-list.txt`の`Total Tests:`、`clazy-checks.txt`の有無で分かる）の件数と、実行に要る環境と担当が報告に書かれているか。

## 証拠
- `<evidence-root>/code-review/findings.md`: `COMMON.md`の列に従う指摘一覧。
- `<evidence-root>/code-review/diff-files.txt`、`build.log`、`warnings.txt`、`clazy-checks.txt`、`clazy.txt`、`clang-tidy.txt`、`qmllint.txt`、`qmllint.json`、`qmllint-categories.txt`、`ctest.txt`、`ctest-verbose.txt`、`ctest-qwarn.txt`、各grepの出力。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。`measurements.csv`は性能指摘を測定で裏付けた場合のみ。

### 根拠（source位置）
- 検証状況: source照合済み。
- `QProcess::errorOccurred`の`\since 5.6`: 5.15.19 qtbase/src/corelib/io/qprocess.cpp:787-788、6.10.2 同:912。
- `QSqlDatabase`のthread: 「Threads and the SQL Module」は5.15.19 qtdoc/doc/src/frameworks-technologies/threads.qdoc:751-754、6.10.2 同:731-735。`QSqlDatabase::moveToThread`（`\since 6.8`）は6.10.2 qtbase/src/sql/kernel/qsqldatabase.cpp:1348、:1363。warning `requested database does not belong to the calling thread.`は5.15.19 qsqldatabase.cpp:235、6.10.2 同:187。
- vnc portの指定: 5.15.19 qvncintegration.cpp:65、6.10.2 同:30。
- qmllint: `--json`はtools/qmllint/main.cpp 6.5.3:57、6.10.2:90。warningの`id`はqqmljslinter.cpp 6.5.3:361、6.10.2:453。category名は6.10.2 qmlcompiler/qqmljslogger.cpp:80、84、95、143、149。Qt 5.15の`-U`は5.15.19 tools/qmllint/main.cpp:110、`unqualified access at`はtools/qmllint/scopetree.cpp:375。
- `QWARN`の書式: 6.10.2 qtbase/src/testlib/qplaintestlogger.cpp:117。fatal判定の位置: 6.10.2 qlogging.cpp:411-412。offscreenの`propagateSizeHints()`: 6.10.2 qtbase/src/gui/kernel/qplatformwindow.cpp:367。
- `QTest::failOnWarning(pattern)`の`\since 6.3`: 6.10.2 qtestcase.cpp:2279。引数なしの`\since 6.8`: 同:2266。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 差分が大きくuserの指定した範囲を超える場合は、範囲の確認を求める。同じbuild failureに3回失敗した。
- escalation: public APIやABIに影響する修正しか残らない場合。security案件（`COMMON-QT.md`の定義）の可能性がある場合は公開の場に書かず、非公開の報告文をevidence directoryに置いてuserへpathを示す。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜6時間、人の指示と確認 1〜2時間、承認待ちの暦日 0〜1日。review対象の差分の行数とmodule数に比例して延びる。

## 成果物
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替えは次のとおり。
  1. 結論: 差分をそのまま取り込めるか（取り込める／直してから／取り込めない）と、severity別の指摘件数、確度（runtimeで確かめた指摘の割合）。
  2. 「このreviewが証明しないこと」（未実行のtool、testの無い範囲、読んでいないfile）。
  3. reviewした環境と本番の差（buildしたQt version、target、sanitizerを使ったか）。
  4. 影響範囲: highの指摘が顧客に起こしうること（`COMMON.md`のseverityの顧客症状）と、再試験の範囲。
  5. 修正の工数の桁と、再reviewの暦日。外部費用は通常不要。
  6. risk上位3つ: highの指摘を、顧客に起きること、戻せるか、最小修正の形で。
  7. 決めてほしいこと: highを直すまで取り込みを止めるか、mediumを次回に回すか。判断者と期限。
  8. 担当、修正の担当、次のreviewの日付。
- `COMMON.md`の報告8項目。原因の判定はConfirmed root cause（`runtime`の指摘）とStrong hypothesis（`static`の指摘）に分けて書く。
- `findings.md`。各行にid、severity、file:line、failure mode、evidence、最小修正を含む。
- 採用しなかったtool指摘と、その理由。
- 未実行のtoolと、実行に必要な環境。

## 次のPlaybook
- 指摘がthreadingに集中する場合は`architecture/review-threading.md`へ移る。`findings.md`を引き継ぐ。
- 指摘がQML/C++境界に集中する場合は`architecture/review-qml-cpp-boundary.md`へ移る。`findings.md`を引き継ぐ。
- static analysisをCIへ組み込む場合は`quality/static-analysis.md`へ移る。`clazy.txt`、`clang-tidy.txt`と採用したcheck一覧を引き継ぐ。
- 指摘箇所にtestがない場合は`testing/ai-generated-unit-tests.md`へ移る。対象classと`findings.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
