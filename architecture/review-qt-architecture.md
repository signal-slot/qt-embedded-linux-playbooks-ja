# Qt application architectureをreviewする

## 目的
module境界、dependency方向、QObject ownership、threading、model、QML/C++境界、storage、IPC、hardware abstractionをsourceから地図にし、保守性・正しさ・性能・testabilityに実害のあるriskを証拠付きで順位づける。

## 前提条件
- 対象repositoryのsourceとbuild設定を読める。読めない場合はこのPlaybookを実行せず、userへ報告する。
- CMake projectならconfigureできる。configureできない場合はbuild設定の解析を`.pro`/`CMakeLists.txt`の読解に限定し、その旨を報告する。
- directory間のinclude方向をtoolで解析する場合は、Ninja generatorでbuildできる。できない場合はtarget間の依存（`deps.dot`）だけを根拠にし、directory間の方向は「未検証」とする。
- gitの履歴を読める。履歴がない場合はhotspot分析（step 9）を省略し、理由を`decision-log.md`に書く。
- 対象repositoryは変更しない。configureとbuildは自分が作る`$SCRATCH/build-review-qt-architecture`で行う。`SCRATCH`の既定は`COMMON.md`に従う。

## 入力
- 対象repositoryのpathと、reviewする範囲（全体、または特定のmodule）。
- userが懸念している症状（変更に時間がかかる箇所、再発するbug、testできない部分）。
- 対象のQt version、Qt prefix（`QT_PREFIX`）、target platform、release形態。
- 前のPlaybook（`consulting/technical-discovery.md`等）から引き継ぐ`environment.yaml`、`decision-log.md`。

## 実行手順
1. 変数を定義し、環境と規模を記録する。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/review-qt-architecture"; mkdir -p "$EV"
   SRC="${SRC:?}"                             # 対象repositoryの絶対path
   BUILD="${SCRATCH:?}/build-review-qt-architecture"
   export PATH="${QT_PREFIX:?}/bin:$PATH"
   git -C "$SRC" log -1 --format='%H %ci' > "$EV/head.txt"
   QMAKE="$QT_PREFIX/bin/qmake"; test -x "$QMAKE" || QMAKE=qmake6   # COMMON.mdのPATH規則
   "$QMAKE" -query QT_VERSION >> "$EV/head.txt" || echo "未判定: qmakeが無い" >> "$EV/head.txt"
   git -C "$SRC" ls-files -z -- '*.cpp' '*.h' '*.hpp' '*.qml' '*.js' | sed -z "s|^|$SRC/|" | xargs -0 -r cat | wc -l > "$EV/total-lines.txt"
   ls "$SRC"/CMakeLists.txt "$SRC"/*.pro 2>/dev/null > "$EV/build-system.txt"
   ```
   commit hash、Qt version、総行数、build systemを`environment.yaml`へ書く。
   総行数は全fileを1本のstreamで数えるので、file数が多い場合や空白を含むfile名でも小計に分かれない。
2. build targetとQt moduleの依存を列挙する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qt-architecture"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qt-architecture"
   cmake -S "$SRC" -B "$BUILD" -G Ninja -DCMAKE_PREFIX_PATH="${QT_PREFIX:?}" -DCMAKE_EXPORT_COMPILE_COMMANDS=ON --graphviz="$EV/deps.dot" > "$EV/configure.log" 2>&1
   echo "exit=$?" > "$EV/configure.exit"
   grep -rhoE 'Qt[56]?::[A-Za-z0-9]+' --include='CMakeLists.txt' --include='*.cmake' "$SRC" | sort | uniq -c | sort -rn > "$EV/qt-modules-cmake.txt"
   grep -rnE '^\s*QT\s*\+?=|^\s*SUBDIRS' --include='*.pro' --include='*.pri' "$SRC" > "$EV/qt-modules-qmake.txt"     # qmake
   ```
   `deps.dot`のtarget間edgeを`architecture-map.md`に写す。target間の循環は`deps.dot`のedgeから判定する。
   `qt-modules-cmake.txt`と`qt-modules-qmake.txt`が両方0行の場合は、Qt moduleを別の変数やfileで指定している可能性があるので、`find_package(Qt`と`QT_MAJOR_VERSION`の使用箇所を読むまで「未判定」とする。
   Qt 6で`Qt6::Core5Compat`に依存している場合は、使用箇所をgrepし、移行debtとして記録する。
3. source directory間のinclude方向を、compilerが解決したincludeから求める。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qt-architecture"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qt-architecture"
   cmake --build "$BUILD" > "$EV/build.log" 2>&1; echo "exit=$?" > "$EV/build.exit"
   ninja -C "$BUILD" -t deps > "$EV/ninja-deps.txt"
   # depfileの最初のdepは翻訳単位のsource。$SRC配下のdepだけを、directory単位の「include元 -> include先」にする
   awk -v src="$SRC/" '
     /^[^ ]/ { first=1; next }
     /^ +/ { d=$1; if (index(d, src) != 1) next
             d=substr(d, length(src)+1); sub(/\/[^\/]*$/, "", d)
             if (first) { o=d; first=0; next }
             if (d != o) print o " -> " d }
   ' "$EV/ninja-deps.txt" | sort | uniq -c | sort -rn > "$EV/include-edges.txt"
   awk '{print $2, $4}' "$EV/include-edges.txt" | sort -u > "$EV/include-pairs.txt"
   awk 'NR==FNR {e[$1" "$2]=1; next} ($2" "$1) in e && $1 < $2' "$EV/include-pairs.txt" "$EV/include-pairs.txt" > "$EV/include-cycles.txt"
   ```
   `ninja-deps.txt`のpathが`$SRC`からの絶対pathでない場合は、awkの`src`を実際の形式に合わせる。`include-edges.txt`が0行の場合はpathの形式が合っていないので、判定に使わない。
   `include-cycles.txt`の各組（AがBをincludeし、BもAをincludeしている）を循環依存として問題とする。
   UI層（widgets、QML公開type）のdirectoryをdomain層やstorage層のdirectoryがincludeしている`include-edges.txt`の行を、逆方向依存として問題とする。どのdirectoryをどの層とみなしたかを`architecture-map.md`に書く。
   Ninjaでbuildできない場合は、このstepを「未検証」とし、target間の依存（step 2）だけで判定する。
4. 大域状態とownershipの集中点を確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qt-architecture"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qt-architecture"
   grep -rnE 'Q_GLOBAL_STATIC|static [A-Za-z_:]+\s*\*?\s*instance\(\)' --include='*.h' --include='*.cpp' "$SRC" > "$EV/singletons.txt"
   grep -rnE 'qApp->|QCoreApplication::instance\(\)->' --include='*.cpp' "$SRC" > "$EV/qapp-access.txt"
   grep -rlE 'Q_OBJECT' --include='*.h' "$SRC" | wc -l > "$EV/qobject-headers.txt"
   ```
   singletonが他のsingletonを生成順に依存している（起動順でcrashしうる）、またはsingletonを破棄する責任者がいない場合を問題とする。
   `qApp->property()`や`qApp->findChild()`で部品間通信している箇所は、隠れた依存として記録する。
5. threadingの概要を取り、詳細は`architecture/review-threading.md`へ回す。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qt-architecture"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qt-architecture"
   grep -rnE 'QThread|moveToThread|QtConcurrent::|QThreadPool|QFuture|std::thread' --include='*.cpp' --include='*.h' "$SRC" > "$EV/threading.txt"
   ```
   件数が0でなければ、threadを使うmoduleと目的を`architecture-map.md`に1行ずつ書く。0件の場合は「GUI threadのみ」と記録する。
6. modelとdataの流れを確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qt-architecture"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qt-architecture"
   grep -rlE 'QAbstractItemModel|QAbstractListModel|QAbstractTableModel|QStandardItemModel|QSortFilterProxyModel' --include='*.h' "$SRC" > "$EV/models-cpp.txt"
   grep -rnE '^\s*ListModel\s*\{|ListElement' --include='*.qml' "$SRC" > "$EV/models-qml.txt"
   ```
   business dataをQML側の`ListModel`に持ち、C++側に正本がない場合は、test不能として問題とする。
   同じdataを複数のmodelに複製し、同期を手動で行っている場合を問題とする。
7. QML/C++境界の規模を測り、詳細は`architecture/review-qml-cpp-boundary.md`へ回す。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qt-architecture"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qt-architecture"
   QML_FUNCS=$(grep -rhoE 'function [A-Za-z_]+\(' --include='*.qml' "$SRC" | wc -l)
   CPP_INVOKABLES=$(grep -rhoE 'Q_INVOKABLE' --include='*.h' "$SRC" | wc -l)
   CPP_SLOT_SECTIONS=$(grep -rhoE '(Q_SLOTS|slots)[[:space:]]*:' --include='*.h' "$SRC" | wc -l)
   QML_IO=$(grep -rnE 'XMLHttpRequest|LocalStorage' --include='*.qml' "$SRC" | wc -l)
   QML_DYN=$(grep -rnE 'Qt\.createQmlObject|Qt\.createComponent' --include='*.qml' "$SRC" | wc -l)
   echo "qml_functions=$QML_FUNCS cpp_invokables=$CPP_INVOKABLES cpp_slot_sections=$CPP_SLOT_SECTIONS qml_io=$QML_IO qml_dynamic=$QML_DYN" > "$EV/qml-cpp-scale.txt"
   ```
   `qml_io`が1以上で、`qml_functions`が`cpp_invokables`の2倍を超える場合を、business logicのQML混在として問題とする。2倍は判断の目安であり、採用した閾値を`decision-log.md`に書く。
   `qml_io`が0の場合は、関数数の比だけでは問題にせず、記録に留める。
   repositoryに`*.qml`が無い場合はこのstepを「対象なし」とする。
8. storage、IPC、hardware abstractionを確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qt-architecture"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qt-architecture"
   grep -rnE 'QSettings|QSqlDatabase|QSaveFile|QDataStream|QJsonDocument' --include='*.cpp' "$SRC" | cut -d: -f1 | sort | uniq -c > "$EV/storage.txt"
   grep -rnE 'QDBus|QLocalSocket|QTcpSocket|QProcess|QSharedMemory|QRemoteObject' --include='*.cpp' "$SRC" | cut -d: -f1 | sort | uniq -c > "$EV/ipc.txt"
   grep -rnE 'QSerialPort|QCanBus|QBluetooth|QModbus|ioctl\(|"/dev/' --include='*.cpp' "$SRC" | cut -d: -f1 | sort | uniq -c > "$EV/hardware.txt"
   ```
   hardwareやIPCの呼び出しがUI classに直接書かれ、interfaceで差し替えられない場合を、testabilityとporting riskとして問題とする。
9. hotspotを確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qt-architecture"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qt-architecture"
   git -C "$SRC" log --since='1 year ago' --format= --name-only | sort | uniq -c | sort -rn | head -20 > "$EV/hotspot-commits.txt"
   find "$SRC" \( -name '*.cpp' -o -name '*.qml' \) -not -path "$BUILD/*" -print0 | xargs -0 -r wc -l | grep -v ' total$' | sort -rn | head -10 > "$EV/hotspot-size.txt"
   ```
   変更頻度上位とstep 3〜8の問題箇所が重なるfileを、severity判定で優先する。
10. testの配置を確認する。
    ```bash
    set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qt-architecture"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qt-architecture"
    ctest --test-dir "$BUILD" -N > "$EV/ctest-list.txt" 2>&1     # configure後に実行でき、buildは不要。--test-dirはCMake 3.20以降
    tail -1 "$EV/ctest-list.txt"
    grep -rlE 'QTest|QSignalSpy|QAbstractItemModelTester|QQuickTest' --include='*.cpp' "$SRC" > "$EV/test-files.txt"
    ```
    CMake 3.20未満では`(cd "$BUILD" && ctest -N) > "$EV/ctest-list.txt" 2>&1`を使う。
    `ctest -N`が`Total Tests: 0`、または問題箇所のmoduleをtestが1つも参照していない場合を記録する。
11. build設定と、Qt 6移行時に残るdebtを確認する。
    ```bash
    set -o pipefail; EV="${EVIDENCE_ROOT:?}/review-qt-architecture"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-review-qt-architecture"
    grep -rnE 'QT_DISABLE_DEPRECATED_BEFORE|QT_DISABLE_DEPRECATED_UP_TO|QT_NO_CAST_FROM_ASCII|-Werror' --include='CMakeLists.txt' --include='*.pro' --include='*.pri' --include='*.cmake' "$SRC" > "$EV/build-flags.txt"
    # Qt 6でCore5Compatへ移動したAPI
    grep -rnE '\b(QRegExp|QStringRef|QTextCodec|QTextEncoder|QTextDecoder|QLinkedList|QXmlSimpleReader|QXmlInputSource|QBinaryJson)\b' --include='*.cpp' --include='*.h' "$SRC" > "$EV/core5compat-apis.txt"
    # Qt 6で削除されたAPI（Qt 5.15でdeprecated）
    grep -rnE '\bq(s)?rand\(' --include='*.cpp' --include='*.h' "$SRC" > "$EV/removed-apis.txt"
    wc -l "$EV/core5compat-apis.txt" "$EV/removed-apis.txt"
    ```
    `QT_DISABLE_DEPRECATED_BEFORE`の設定有無では移行debtを測らない。Qt 5.15で`QRegExp`、`QStringRef`はclass宣言自体がdeprecated指定されておらず、このmacroを設定しても使用箇所はbuild errorにならない。
    `core5compat-apis.txt`の件数はQt 6で`Qt6::Core5Compat`へ移るAPIの使用数として、`removed-apis.txt`の件数は書き換えが必須のAPIの使用数として、別々に記録する。
    build flagの設定状況は、build設定のriskとして別に記録する。
12. 各issueを`findings.md`に書く。
    列は`COMMON.md`の`id,severity,file:line,failure mode,evidence,最小修正`とし、severityは`COMMON.md`の尺度（high/medium/low）を使う。移行debtはlow（将来のmigration cost）、変更のたびに再発する保守costはmediumとする。型による既定値は、影響（出荷判断、安全、頻度、稼働時間）で引き上げてよく、引き上げた理由を`decision-log.md`に書く（`COMMON.md`の「severityの尺度」）。
    `evidence`列は、grep、`deps.dot`、`include-edges.txt`、読解だけなら`static`、実行やtestで確認したら`runtime`と書く。
    highとmediumの各行には、`findings.md`とは別に、migration risk（改善を入れた場合に壊れうる範囲）を`decision-log.md`へ書く。
    rewriteは、highのissueが2件以上あり、それらが同じ構造上の原因を共有している場合にだけ提案し、段階的な移行案を併記する。

## 判定基準
- pass: `architecture-map.md`にstep 2〜8の全区分が「記録済み／対象なし／未検証」のいずれかで埋まり、`findings.md`の全行が`COMMON.md`の6列を持ち、highの各行に最小修正とmigration riskが書かれている。
- pass: `evidence`列が`static`の行は、報告でStrong hypothesisとして扱い、Confirmed root causeに入れていない。
- fail: configureもできず、`.pro`/`CMakeLists.txt`の読解でもtarget間の依存を求められず、step 2〜8の半数以上が「未検証」になる。
- 未判定: 対象moduleがgenerated codeや外部vendor codeで、sourceがrepositoryにない場合は、そのmoduleを「未検証」とし、残りで判定する。
- 未判定: grepの結果が0件で、対象が存在しないことを別の手段で確認していない区分は、「記録済み」に数えない。
- 人が確認する3点:
  - `architecture-map.md`の区分の表で、「記録済み」の各行が`deps.dot`、`include-edges.txt`、grep出力のどれかのpathを根拠に持つかを見る。
  - `findings.md`のhighの行を開き、file:lineを2〜3件sourceで確かめ、最小修正とmigration riskが書かれていることを見る。
  - （PMが確認できる点）要約1行目の件数が`findings.md`のhigh、medium、lowの行数の和と一致し、要約7行目の改善案の実施順が`decision-log.md`の順と同じか。

## 証拠
- `<evidence-root>/review-qt-architecture/architecture-map.md`: target依存、Qt module、layer、thread、model、storage、IPC、hardwareの地図。
- `<evidence-root>/review-qt-architecture/findings.md`: `COMMON.md`の列に従うissue一覧。
- `<evidence-root>/review-qt-architecture/deps.dot`、`include-edges.txt`、`include-cycles.txt`、`qml-cpp-scale.txt`、`core5compat-apis.txt`、各grepの出力。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。`measurements.csv`は不要。

### 根拠（source位置）
- 検証状況: source照合済み。
- Core5Compatへ移動したAPI: 6.10.2 qt5compat/src/core5/{text,codecs,tools,sax,serialization}。`qrand`/`qsrand`のdeprecated: 5.15.19 qglobal.h:1285。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 対象repositoryにsourceの大半がない、sourceを読めない、または承認が必要なsubmodule取得が発生した。
- escalation: 複数のarchitecture案に大きなtrade-offがあり、product方針なしに選べない場合。public APIやABIに影響する改善が必要な場合。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜6時間、人の指示と確認 1〜3時間（改善案の実施順の判断を含む）、承認待ちの暦日 0〜2日（submodule取得と実施順の承認）。reviewするmoduleの数とsourceの規模に比例して延びる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=保守性・正しさ・性能・testのしやすさに実害のあるriskが何件か（high件数）と確度、2行目=この作業が証明しないこと（sourceを読んだだけで実行していない範囲、reviewしなかったmodule）、3行目=大きな作り替えなしに当てられる小さな修正、4行目=影響するmoduleと製品、今後の機能追加や移行への影響、5行目=改善案ごとの工数と暦日、6行目=放置した場合のrisk上位3つ（変更に時間がかかる、同じbugが再発する）、7行目=改善案の実施順を承認するか、判断者と期限、8行目=担当と次の報告日。
- `COMMON.md`の報告8項目。原因の判定はConfirmed root cause（`runtime`の指摘）とStrong hypothesis（`static`の指摘）に分けて書く。
- architecture map。
- `findings.md`。各行にid、severity、file:line、failure mode、evidence、最小修正を含む。
- highとmediumのissueのmigration risk。
- 改善案の実施順と、順序の根拠。`decision-log.md`に同じ内容を書く。

## 次のPlaybook
- threadingの問題が1件以上ある場合は`architecture/review-threading.md`へ移る。`architecture-map.md`のthread区分と`findings.md`を引き継ぐ。
- QML/C++境界の問題が1件以上ある場合は`architecture/review-qml-cpp-boundary.md`へ移る。`architecture-map.md`のQML区分と`findings.md`を引き継ぐ。
- 改善の順位づけと工数が必要な場合は`maintenance/triage-qt-technical-debt.md`または`consulting/estimate-qt-work.md`へ移る。`findings.md`を引き継ぐ。
- Qt 6移行debtが主なriskの場合は`migration/qt5-to-qt6.md`へ移る。step 11の`core5compat-apis.txt`と`removed-apis.txt`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
