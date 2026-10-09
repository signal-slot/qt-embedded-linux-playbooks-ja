# Qt projectのcode coverageを導入・改善する

## 目的
coverage値を目的化せず、重要なcodeのうちtestが通っていない領域を証拠付きで特定し、追加testの優先順位を決める。

## 前提条件
- 対象projectをlocalでbuildし、test（ctestまたはQtTest binary）を実行できる。製品がtarget向けのcross buildしか無い場合は`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従い、host向けbuildを作れるhardware非依存のlibraryとtestだけを対象にする。target上で`.gcda`を回収する方法は「終了条件」のescalationに当たる。
- GCC系なら`gcov`と`gcovr`または`lcov`、clang系なら`llvm-profdata`と`llvm-cov`が使える。無い場合はpackage installの承認をuserへ求める。
- coverage用のbuild directoryを`$SCRATCH`配下に新規に作る。既存のbuild directoryへflagを追加しない。
- 対象がQt 5.15のqmake projectかQt 6のCMake projectかを把握している。

## 入力
- userから: 対象repository、対象module/directory、除外してよい領域（third-party、generated code、platform固有code）、目標があればその数値と根拠。
- 前のPlaybookから: `testing/create-test-strategy.md`の優先領域一覧（あれば）、`environment.yaml`。

## 実行手順
1. 変数を初期化し、環境とtool versionを記録する。gcovrが8.6、lcovが1.16/2.x（使ったoptionの確認元は「証拠」節末尾の「根拠」）と大きく違う場合は`--help`の出力を`evidence.md`に保存する。
   ```bash
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/code-coverage"; mkdir -p "$EV" "$EV/coverage"
   SRC="$(git rev-parse --show-toplevel)"; BUILD="${SCRATCH:?}/build-cov"
   { g++ --version | head -1; gcov --version | head -1; gcovr --version | head -1; lcov --version
     llvm-cov --version | head -2; qtpaths --qt-version 2>/dev/null || qmake -query QT_VERSION; } 2>&1 | tee "$EV/tool-versions.txt"
   ```
   出力のtool versionを`environment.yaml`へ書く。gcovのversionはcompilerのversionと一致している必要がある。
2. coverage flag付きでbuildする。build directoryは新規に作り、既存のbuild directoryへflagを追加しない。
   - Qt 6 / CMake（GCC）:
     ```bash
     set -o pipefail
     cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=Debug \
       -DCMAKE_CXX_FLAGS="--coverage" -DCMAKE_EXE_LINKER_FLAGS="--coverage" \
       -DCMAKE_SHARED_LINKER_FLAGS="--coverage"
     cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build.log"
     ```
   - Qt 6 / CMake（clang + llvm-cov）:
     ```bash
     set -o pipefail
     cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=Debug -DCMAKE_CXX_COMPILER=clang++ \
       -DCMAKE_CXX_FLAGS="-fprofile-instr-generate -fcoverage-mapping" \
       -DCMAKE_EXE_LINKER_FLAGS="-fprofile-instr-generate" -DCMAKE_SHARED_LINKER_FLAGS="-fprofile-instr-generate"
     cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build.log"
     ```
   - Qt 5.15 / qmake: `.pro`へ直接書かず、command lineで渡す。cwdはsubshellの中だけで変える。
     ```bash
     set -o pipefail
     mkdir -p "$BUILD" && ( cd "$BUILD" && qmake "$SRC/project.pro" CONFIG+=debug "QMAKE_CXXFLAGS+=--coverage" "QMAKE_LFLAGS+=--coverage" \
       && make -j"$(nproc)" ) 2>&1 | tee "$EV/build.log"
     ```
   build後に`find "$BUILD" -name '*.gcno' | wc -l`（GCC）が0でないことを確認する。0ならflagが伝わっていない。
3. testを実行してcounterを集める。
   ```bash
   set -o pipefail
   ctest --test-dir "$BUILD" -N | grep 'Total Tests:'   # 1以上であること
   LLVM_PROFILE_FILE="$BUILD/prof/%p-%m.profraw" QT_QPA_PLATFORM=offscreen \
     ctest --test-dir "$BUILD" --output-on-failure -j"$(nproc)" 2>&1 | tee "$EV/ctest.log"
   find "$BUILD" -name '*.gcda' | wc -l; ls "$BUILD/prof" 2>/dev/null | wc -l
   ```
   GCCでは`*.gcda`、clangでは`$BUILD/prof/*.profraw`が1件以上生成されたことを確認する（`LLVM_PROFILE_FILE`はGCC buildでは無視される）。failしたtestがあれば`testing/investigate-test-failures.md`へ回し、coverageは「fail testを含む状態で測定」と明記する。
4. reportを生成し、generated codeとthird-partyを除外する。除外条件は次の1組に統一し、手順5と手順7でも同じものを使う: `moc_`、`qrc_`、`ui_`、`_autogen/`、`3rdparty/`、test code（`tests/`）、Qt 6の`_qmltyperegistrations`と`qmlcache`。
   - gcovr:
     ```bash
     set -o pipefail
     EXCL=(--exclude '.*/moc_.*\.cpp' --exclude '.*/qrc_.*\.cpp' --exclude '.*/ui_.*\.h' --exclude '.*_autogen/.*' \
           --exclude '(.+/)?3rdparty/.*' --exclude '(.+/)?tests?/.*' --exclude '.*_qmltyperegistrations\.cpp' --exclude '.*qmlcache.*')
     gcovr -r "$SRC" "$BUILD" "${EXCL[@]}" --print-summary \
       --html-details "$EV/coverage/index.html" --xml "$EV/coverage/coverage.xml" 2>&1 | tee "$EV/coverage/summary.txt"
     ```
     gcovrは`--exclude`をroot（`-r`）相対のpathに当てるので、`$SRC`直下の`tests/`や`3rdparty/`は先頭に`/`が無い。patternを`.*/tests?/.*`にすると一致せず、test codeがreportに残る。
   - lcov: branch coverageは既定で集計されないので、`--rc`で有効にする。名前はLCOV 2.xが`branch_coverage`、1.xが`lcov_branch_coverage`である。LCOV 2.xは一致しなかった`--remove`のpatternを`(unused)` errorとして扱い、fileを書いた後にexit 25を返すので、`--ignore-errors unused`を付ける。このoptionは1.xには無いので`lcov --version`で分ける。
     ```bash
     set -o pipefail
     case "$(lcov --version)" in
       *"version 1."*) RC=(--rc lcov_branch_coverage=1); IGN_UNUSED=() ;;
       *)              RC=(--rc branch_coverage=1);      IGN_UNUSED=(--ignore-errors unused) ;;
     esac
     lcov "${RC[@]}" --capture --directory "$BUILD" --output-file "$EV/coverage/raw.info"
     lcov "${RC[@]}" "${IGN_UNUSED[@]}" --remove "$EV/coverage/raw.info" '/usr/*' '*/moc_*' '*/qrc_*' '*/ui_*' '*_autogen/*' \
       '*/3rdparty/*' '*/tests/*' '*/test/*' '*_qmltyperegistrations*' '*qmlcache*' --output-file "$EV/coverage/filtered.info"
     genhtml "${RC[@]}" "$EV/coverage/filtered.info" --output-directory "$EV/coverage/html"
     lcov "${RC[@]}" --summary "$EV/coverage/filtered.info" 2>&1 | tee "$EV/coverage/summary.txt"
     ```
   - llvm-cov:
     ```bash
     set -o pipefail
     IGN='(moc_|qrc_|ui_|_autogen/|(^|/)3rdparty/|(^|/)tests?/|_qmltyperegistrations|qmlcache)'
     llvm-profdata merge -sparse "$BUILD"/prof/*.profraw -o "$EV/coverage/merged.profdata"
     llvm-cov report "$BUILD/tests/tst_foo" -instr-profile="$EV/coverage/merged.profdata" \
       -ignore-filename-regex="$IGN" | tee "$EV/coverage/report.txt"
     llvm-cov show "$BUILD/tests/tst_foo" -instr-profile="$EV/coverage/merged.profdata" \
       -format=html -output-dir="$EV/coverage/html" -ignore-filename-regex="$IGN"
     ```
     test binaryが複数ある場合は`-object`で追加する。
   `summary.txt`（gcovr、lcov）または`report.txt`（llvm-cov）のline coverageとbranch coverageの値を`measurements.csv`へ書く。
5. 除外が効いているかを、使ったtoolの出力で確認する。対象fileが1件以上あり、除外対象が0件であることの両方を見る。
   - gcovr: `grep -c '<class ' "$EV/coverage/coverage.xml"`が1以上、`grep -cE 'filename="([^"]*/)?(moc_|qrc_|ui_|[^"]*_autogen/|3rdparty/|tests?/)' "$EV/coverage/coverage.xml"`が0。gcovrのfilenameはroot相対なので、`tests/...`のように先頭から一致する形も数える。
   - lcov: `grep -c '^SF:' "$EV/coverage/filtered.info"`が1以上、`grep -cE '^SF:.*(moc_|qrc_|ui_|_autogen/|(^|/)3rdparty/|(^|/)tests?/)' "$EV/coverage/filtered.info"`が0。
   - llvm-cov: `report.txt`のfile行（`TOTAL`と見出しを除く）が1以上、`grep -cE '(moc_|qrc_|ui_|_autogen/|(^|[ /])3rdparty/|(^|[ /])tests?/)' "$EV/coverage/report.txt"`が0。
   0でなければ除外条件を修正して手順4へ戻る。この検査が除外漏れを拾えることは、除外optionを外したreportで1以上になることで1回確かめ、その出力を`evidence.md`に残す。
6. QML codeの扱いを明記する。gcov/llvm-covはC++のみを計測し、QML/JavaScriptのline coverageはこの手順では取れない。QML fileは「計測不能」として`evidence.md`へ列挙し、test case数などの別の数で代替しない。ただし次の2点を`decision-log.md`に書き、QMLのcoverageを追うかをuserに決めてもらう。
   - Qt 6で`qt_add_qml_module`のAOT compile（qmlcachegen）がC++へ変換した関数とbindingは、build directoryの`.rcc/qmlcache/<target>_<file>_qml.cpp`に生成され、gcov/llvm-covで部分的に見える。手順4の除外条件（`qmlcache`）とgcovrの`-r "$SRC"`で外しているので、見る場合は除外を外した別reportで確認し、`$EV/coverage-aot/`へ保存する。生成codeの各関数の先頭comment `// <関数名> at line <行>, column <列>`でQMLの行へ対応付ける。AOT compileされなかった関数（bytecodeのまま解釈実行されるもの）と、qmlcachegenがbytecodeしか生成しないQt 5.15では見えないので、この数値をQML全体のcoverageとして報告しない。
   - 商用のCoco（旧Squish Coco、Qt Group）は、add-onのCocoQML（instrumentation toolの`cocoqmlscanner`と、利用者がbuildするtracker plugin）でQMLのcoverageを扱うとdocumentationにある。計測できる粒度（statement、decision、condition）と対応するQt versionは要確認である。導入はlicense購入を伴うので、選択肢として提示するだけにし、license判断はuserへ回す（`COMMON.md`の「外部情報の扱い」の商用情報の区別）。
7. 未coverage領域をriskで並べる。file別のline coverageを低い順に出し、user指定のcritical path（serialization、protocol、state machine、error handling、hardware boundary）と突き合わせる。除外条件は手順4と同じものを使う。
   - gcovr: `gcovr -r "$SRC" "$BUILD" "${EXCL[@]}" --csv "$EV/coverage/files.csv"`で出し、header行で行coverageの列名を確認してからその列でsortする。
   - lcov: `lcov "${RC[@]}" --list "$EV/coverage/filtered.info" | tee "$EV/coverage/files.txt"`。
   - llvm-cov: `report.txt`のfile行の`Lines`の`Cover`列でsortする。
   「critical pathかつline coverage 50%未満」（50%は経験則による仮置き。userと合意して`decision-log.md`に書く）のfileを`$EV/uncovered-critical.md`へ、関数名と未実行の分岐の内容とともに書く。
8. CIでcoverage reportを保存するかを決める。CI設定の変更はuserの依頼範囲内に限る。依頼外なら設定案を`decision-log.md`へ書くに留める。userがlocal測定のみを依頼した場合は省略してよい。

## 判定基準
- pass: 手順4のreportが生成され、手順5で使ったtoolの確認が「対象file 1件以上、除外対象0件」で、`measurements.csv`にline/branch coverageが記録され、`uncovered-critical.md`に「critical pathの未coverage一覧」か「該当なし」の根拠がある。
- fail: `.gcno`/`.profraw`が生成されない、またはtest実行後に`.gcda`/`.profraw`が0件のままで、原因をflag伝搬やlinker設定で特定できない。
- 未判定: testの一部がfailし、その影響でcoverageが変わる領域がある（該当fileを「未判定」として一覧に残し、`testing/investigate-test-failures.md`の結果待ちとする）。`ctest -N`が0件。lcov経路でbranch coverageが`no data`になり、`--rc`の名前を確認できない。
- 数値目標がuserから与えられた場合、その達成/未達は報告するが、達成のためだけにtestを足さない。
- 人が確認する3点:
  - `coverage/coverage.xml`（または`filtered.info`、`report.txt`）のfilename一覧に、`tests/`、`3rdparty/`、`moc_`で始まるfileが無い。
  - `evidence.md`に、除外optionを外したreportで手順5の検査が1以上になった出力がある（検査が素通りしていない証拠）。
  - （PMが確認できる点）`uncovered-critical.md`の行数が要約1行目の件数と同じで、各行がuserの挙げた重要なcode（critical path）のどれに当たるかが書かれているか。

## 証拠
- `<evidence-root>/code-coverage/`に保存する。
  - `coverage/`（HTML report、`coverage.xml`・`filtered.info`・`report.txt`のうち使ったもの、`summary.txt`、`files.csv`または`files.txt`）
  - `uncovered-critical.md`（file、関数、未実行分岐、riskの理由）
  - `tool-versions.txt`、`build.log`、`ctest.log`
- 必須の共通file: `environment.yaml`（compiler、gcov/llvm-cov version、Qt version、build flag）、`evidence.md`（計測不能としたQML file、AOT生成codeを見た場合はそのreportのpath、参照したCocoのdocumentationのURLと参照日）、`measurements.csv`（`metric`はline_coverage、branch_coverage、`unit`は`percent`）、`decision-log.md`（除外した領域とその理由）。

### 根拠（source位置）
- 検証状況: command実行済み（gcovr 8.6の`--exclude`、LCOV 2.6の`--ignore-errors unused`を確認）。
- gcovrのoption（`-r`、`-e`/`--exclude`、`-s`/`--print-summary`、`--html-details`、`-x`/`--xml`、`--csv`）: gcovr 8.6の`--help`。`--exclude`がroot相対pathに当たることは、gcovr 8.6で`.*/tests?/.*`が`tests/tst_target.cpp`を残し、`(.+/)?tests?/.*`で除外されたことで確認した。
- lcovの`--rc`名: lcovrc(5)のLCOV 2.0版と1.16版の`branch_coverage`、`lcov_branch_coverage`の項（2.0版では`lcov_branch_coverage`はdeprecated。manpages.debian.org、2026-10-12参照）。`--ignore-errors unused`: LCOV 2.6の`lcov --help`と`man lcov`の`unused`の項。LCOV 2.6で`--remove`の未一致patternがexit 25、`--ignore-errors unused`付きでexit 0になることを確認した。
- llvm-covの`--ignore-filename-regex`、`--instr-profile`、llvm-profdataの`--sparse`: LLVM 23.1.3の`llvm-cov report --help`、`llvm-profdata merge --help`。
- AOT生成codeの名前空間`QmlCacheGeneratedCode`と`aotBuiltFunctions`: v6.10.2 qtdeclarative/src/qmlcompiler/qqmljscompiler.cppの`qSaveQmlJSUnitAsCpp()`。関数ごとの先頭comment `// %1 at line %2, column %3`: v6.5.3、v6.10.2 qtdeclarative/src/qmlcompiler/qqmljscodegenerator.cppの`QQmlJSCodeGenerator::run()`。生成file名`.rcc/qmlcache/${target}_<file>_qml.cpp`: v6.10.2 qtdeclarative/src/qml/Qt6QmlMacros.cmakeの`qt6_target_qml_sources()`。v5.15.19のqmlcachegen（qtdeclarative/tools/qmlcachegen/qmlcachegen.cpp）は`QmlCacheGeneratedCode`にbytecodeだけを書き、`AOTCompiledFunction`はqtdeclarative全体に無い。
- Coco: Coco Manual 7.5.2「CocoQML Setup」 https://doc.qt.io/coco/qml-setup.html （2026-10-14参照）。`cocoqmlscanner`、tracker pluginをsourceから利用者がbuildすること、add-onとして別packageであることを確認した。QMLで計測できる粒度と対応Qt versionは同pageに記載が無く、要確認である。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: coverage用のtool installが必要で承認が得られない。build flagを変えても`.gcno`/`.profraw`が出ない状態を3回試しても解決しない。
- escalation: cross compile環境（Yocto等）でtarget上の`.gcda`を回収する必要があり、target側へのfile書き込み権限が無い。
- escalation: target上の回収経路が無い、または規格がMC/DC等のcoverageを求める。商用tool（例: Coco。target対応、MC/DC。`GLOSSARY.md`の「Qt Group製品（商用）とその公式page」）も候補として人へ回す。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 3〜8時間（coverage flag付きの新しいbuildとtest実行を含む）、人の指示と確認 1〜2時間（critical pathの指定と優先順位の確認）、承認待ちの暦日 0〜3日（tool installとCI設定変更の承認）。cross compileでtargetから`.gcda`を回収する場合は実機操作が加わり延びる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=重要なcodeのうちtestが通っていない領域が何件か、2行目=この作業が証明しないこと（coverageが高くても動作の正しさは示さない）、3行目=本番との環境差（測ったbuild構成とrelease buildの差）、4行目=影響するmoduleと再試験の範囲、5行目=追加testの工数と暦日、6行目=risk上位3つ、7行目=どこからtestを足すか、判断者と期限、8行目=担当と次の報告日。
- 固有項目: line/branch coverageの値と除外条件、critical pathの未coverage一覧、追加test案（対象関数、確認したいbehavior、unit/integration/GUIのどれで書くか）、QMLが計測不能である旨と、AOT生成codeの部分的な数値・商用toolの選択肢（userの判断待ちか判断済みか）。

## 次のPlaybook
- 未coverageのcritical pathがC++ unit単位で閉じている → `testing/ai-generated-unit-tests.md`。`uncovered-critical.md`と`coverage/`を引き継ぐ。
- 未coverageがcomponent境界（QML↔C++、DB、network、IPC）にある → `testing/ai-generated-integration-tests.md`。同上。
- coverage測定中にtestがfailした → `testing/investigate-test-failures.md`。`ctest.log`を引き継ぐ。
- 測定したcoverageをtest戦略の入力にする → `testing/create-test-strategy.md`。`measurements.csv`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
