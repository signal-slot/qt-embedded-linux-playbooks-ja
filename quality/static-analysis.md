# Qt/C++ codeへstatic analysisを適用する

## 目的
compiler warningとstatic analyzerの出力から、memory、lifetime、thread、Qt object model、error handlingに関わる実害のあるdefect候補を抽出し、severity順に修正する。

## 前提条件
- 対象projectをlocalでbuildできる。CMake projectなら`compile_commands.json`を出せる。
- `clang-tidy`、`clazy`（`clazy-standalone`）、`cppcheck`のうち少なくとも1つが使える。Qt Creatorのinstallerは`<Qtのinstall先>/Tools/QtCreator/libexec/qtcreator/clang/bin/`に`clang-tidy`と`clazy-standalone`を同梱する（Qt Creator 20.0.2ではLLVM 22.1.8。`run-clang-tidy`と`clang-apply-replacements`は含まない）ので、distributionに無い場合はこれを使ってよい。それも無いtoolはinstallの承認をuserへ求め、承認が無ければ使えるtoolだけで進めて報告に書く。対象環境のversionが「根拠」節のversionと違う場合は`clazy-standalone --list-checks`と`cppcheck --help`の出力を`evidence.md`に保存する。
- clang-tidyとclazyにはclang++で作ったcompile DBを渡す。GCCで作ったcompile DBにはQt 6のCMake targetがGCC向けに付ける`-mno-direct-extern-access`が入り、clangはこれを`unknown argument`として扱ってそのfileを解析しない（warningは0件になる）。clang++が無ければclang系analyzerは未判定とする。
- QML projectでは`qmllint`がQtのbin directoryにある。Qt 5.15の`qmllint`も`-U`（未修飾access）と`-I <qmltypes dir>`（未知import）のcheckを持つ。
- 製品がtarget向けのcross buildしか無い場合は`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従い、host向けbuildを作れる範囲を対象にする。Yocto SDKのcompile DBをそのまま使う場合は、sysrootとcross compilerのflagをclangが解釈できるかを手順4の`unknown argument`の件数で確かめる。
- 対象repositoryのsourceを変更するのは、userが修正を依頼した範囲に限る。

規格（MISRA C++、AUTOSAR C++14等）への適合の証跡や認証済みtoolが要る製品では、clang-tidy、clazy、cppcheckに加えて商用のstatic analyzer（例: Qt GroupのAxivion Suite。他の商用analyzerでもよい。`GLOSSARY.md`の「Qt Group製品（商用）とその公式page」）が候補になる。toolの選定とtool qualificationは安全担当者が決める。agentは本Playbookの結果を、その判断の材料として渡す。Qt CreatorとAxivionの連携はhttps://doc.qt.io/qtcreator/creator-axivion.html （2026-10-14参照）を参照する。

## 入力
- userから: 対象directory、既存の`.clang-tidy`/`.clazy`/cppcheck設定の有無、修正を依頼する範囲、CIへの組み込み要否。
- 前のPlaybookから: `consulting/code-review.md`または`debugging/*`で疑われたfile一覧（あれば）、`environment.yaml`。

## 実行手順
1. 変数を初期化し、tool versionとQt versionを記録する。
   ```bash
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/static-analysis"; mkdir -p "$EV"
   SRC="$(git rev-parse --show-toplevel)"; BUILD="${SCRATCH:?}/build-static-analysis-clang"
   { clang-tidy --version | head -2; clang --version | head -1; clazy-standalone --version; cppcheck --version
     qmllint --version; qtpaths --qt-version 2>/dev/null || qmake -query QT_VERSION; } 2>&1 | tee "$EV/tool-versions.txt"
   ```
   clazyは対応するclang versionと一致している必要があるので、`clang --version`も記録する。
2. `compile_commands.json`付きで、clang++でbuildする。userの既存build設定に影響を与えないため、build directoryは`$SCRATCH`配下に新規に作る。製品のcompilerがGCCなら、手順3のcompiler warningは製品と同じGCCのbuild logでも取り、clang側と分けて記録する。
   - Qt 6 / CMake:
     ```bash
     set -o pipefail
     cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=Debug -DCMAKE_EXPORT_COMPILE_COMMANDS=ON -DCMAKE_CXX_COMPILER=clang++
     cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build.log"
     ls "$BUILD/compile_commands.json"
     ```
   - Qt 5.15 / qmake: qmakeは`compile_commands.json`を出さない。`bear`があれば`mkdir -p "$BUILD" && ( cd "$BUILD" && qmake "$SRC/project.pro" -spec linux-clang && bear -- make -j"$(nproc)" ) 2>&1 | tee "$EV/build.log"`で生成する（`bear -- <build command>`はBear 3.0.0以降の形式で、2.4.4以前は`bear make`のように`--`を付けない。`bear --version`で記録する）。無ければcompiler warningとcppcheckのdirectory指定のみで進め、`decision-log.md`へ書く。
3. 既存のcompiler warningを集計する。`build.log`から`warning:`行を抽出し、種類別に数える。
   ```bash
   set -o pipefail
   grep -E 'warning: ' "$EV/build.log" | sed -E 's/.*\[(-W[^]]+)\].*/\1/' | sort | uniq -c | sort -rn | tee "$EV/compiler-warnings.txt"
   ```
   `-Wall -Wextra`が有効でないなら、`-DCMAKE_CXX_FLAGS="-Wall -Wextra"`を付けたbuildを`$SCRATCH`の別directoryで試し、差分を記録する。Qt固有の見落としを出すため、次のdefineの有無を`grep -rn 'QT_NO_CAST_FROM_ASCII\|QT_NO_FOREACH\|QT_DISABLE_DEPRECATED' "$SRC/CMakeLists.txt" "$SRC"/*.pro`で確認する。Qt 5.15は`QT_DISABLE_DEPRECATED_BEFORE=0x050F00`、Qt 6.5以降は`QT_DISABLE_DEPRECATED_UP_TO`を使う。
4. clang-tidyを実行する。対象をsource directoryに限定し、`moc_*.cpp`、`qrc_*.cpp`、`*_autogen/`はbuild directory側にあるので対象regexに含めない。`-header-filter`はcompile DBの絶対pathに対して一致させるので、`^`から始めない。
   ```bash
   set -o pipefail
   run-clang-tidy -p "$BUILD" -quiet \
     -checks='-*,bugprone-*,clang-analyzer-*,cppcoreguidelines-pro-type-member-init,performance-*,readability-container-size-empty' \
     -header-filter='.*/(src|lib)/.*' -export-fixes "$EV/clang-tidy-fixes.yaml" 'src/.*\.cpp$' 2>&1 | tee "$EV/clang-tidy.log"
   grep -E ': (warning|error): ' "$EV/clang-tidy.log" | wc -l
   grep -E 'Error while processing|error: unknown argument' "$EV/clang-tidy.log" | wc -l   # 0であること
   ```
   既存の`.clang-tidy`がある場合は`-checks`を付けず、その設定で実行する。処理したfile数（`run-clang-tidy`の出力の`clang-tidy`起動行の数）が0なら、file regexが誤っているので未判定とする。`Error while processing`または`error: unknown argument`が1件以上なら、そのfileは解析されておらずwarning件数は意味を持たないので、clang-tidyの結果を未判定とする（compile DBがGCC由来でないかを手順2で確かめる）。`-header-filter`を`^(src|lib)/`のように`^`から始めると、headerの警告が`non-user code`として抑止される。
5. clazyを実行する。level0で実行してlogを保存し、その後にlevel1を実行する2段にする。level2は手順8の分類が済んでから、userと合意した場合だけ追加する。
   ```bash
   set -o pipefail
   grep -oE '"file": *"[^"]+\.cpp"' "$BUILD/compile_commands.json" | cut -d'"' -f4 | grep -vE 'moc_|qrc_|_autogen' > "$EV/clazy-files.txt"
   wc -l < "$EV/clazy-files.txt"   # 1以上であること
   for level in level0 level1; do
     while read -r f; do clazy-standalone -p "$BUILD/compile_commands.json" -checks="$level" "$f"; done < "$EV/clazy-files.txt" \
       > "$EV/clazy-$level.log" 2>&1
     grep -oE '\[-Wclazy-[a-z0-9-]+\]' "$EV/clazy-$level.log" | sort | uniq -c | sort -rn | tee "$EV/clazy-$level-counts.txt"
     grep -E 'Error while processing|error: unknown argument' "$EV/clazy-$level.log" | wc -l   # 0であること
   done
   ```
   `Error while processing`または`error: unknown argument`が1件以上のlevelは、clang-tidyと同じ理由で未判定とする。level1の結果にはlevel0のcheckも含まれるので、level1で増えた分を`clazy-level0-counts.txt`との差で見る。優先して読むcheck: `connect-by-name`、`connect-non-signal`、`lambda-in-connect`（level0）、`detaching-temporary`、`incorrect-emit`、`qproperty-without-notify`、`range-loop-detach`（level1）。`-checks`を省略した場合の既定はlevel1で、level0とlevel1の両方が動く。有効になるcheckの一覧は`clazy-standalone -checks=<level> --list-checks`で出る。Qt 5→6移行前なら`-checks=qt6-deprecated-api-fixes,qt6-header-fixes,qt6-qhash-signature`を別途実行する。この3つはv1.16までにあり、v1.17には無いので、`clazy-standalone --version`がv1.17以降なら実行しない。
6. cppcheckを実行する。
   ```bash
   set -o pipefail
   cppcheck --project="$BUILD/compile_commands.json" --library=qt \
     --enable=warning,performance,portability --inline-suppr \
     -i "$BUILD/" -i "$SRC/3rdparty/" --xml 2> "$EV/cppcheck.xml"
   grep -c '<cppcheck version=' "$EV/cppcheck.xml"   # 1であること（XMLが書かれた）
   grep -oE '<error id="[^"]+"' "$EV/cppcheck.xml" | sort | uniq -c | sort -rn | tee "$EV/cppcheck-counts.txt"
   ```
   cppcheckのXMLでは指摘1件が`<error id="...">`要素1つになる（severityが`style`や`performance`でも要素名は同じ）。`cppcheck-counts.txt`の合計が指摘件数である。`--library=qt`はcppcheck同梱の`qt.cfg`を使い、`Q_OBJECT`等のmacroによる誤検出を減らす。`--xml`は結果をstderrへ書くので`2>`で保存する。`-i`はfileかdirectoryに一致したtranslation unitを丸ごと飛ばす。`.cpp`末尾の`#include "<名前>.moc"`の行で出る`preprocessorErrorDirective`は、mocの生成fileが持つ`#error`をcppcheckが評価したもので、誤検出の候補として扱う。
7. QML codeに`qmllint`を実行する。
   - Qt 6: `qt_add_qml_module`を使うprojectは`all_qmllint` targetが生成される。
     ```bash
     set -o pipefail
     cmake --build "$BUILD" --target all_qmllint 2>&1 | tee "$EV/qmllint.log"
     grep -cE '^(Warning|Error):' "$EV/qmllint.log"
     # qmllint 6.11.2で確認: 出力は"Warning: <file>:<line>:<col>: ..."の形式
     ```
     targetが無い場合は`qmllint -I <import path> $(find "$SRC/src" -name '*.qml')`を直接実行する。
   - Qt 5.15（Qt 6には`-U`が無く`Unknown option`でexit 1になるので、Qt 6のblockと混ぜない）: `qmllint -U -I <qmltypes dir> <file>.qml`で、構文errorに加えて未修飾accessと未知importを検出できる。
   対象QML fileが0件なら、この手順は「対象なし」とする。
8. warningを`COMMON.md`のseverity尺度（high/medium/low）で分類し、`$EV/findings.md`へ書く。列は`id,severity,file:line,failure mode,evidence,最小修正`とし、`check名`を`failure mode`に含める。
   - high: crash、memory corruption、deadlock、securityにつながる（clang-analyzerのnull dereference、cppcheckの`uninitvar`、use-after-free等）。
   - medium: 誤動作（`connect-non-signal`、`incorrect-emit`、`qproperty-without-notify`、`connect-by-name`、signal接続失敗、`writing-to-temporary`のように書き込みが失われるlogic誤り）。
   - low: 性能、可読性（`detaching-temporary`、`range-loop-detach`、`qstring-allocations`、`performance-*`、style）。
   clazyのcheckの分類は、clazy v1.17の`docs/checks/README-<check名>.md`の説明に基づいて決める。highとmediumは実際にcodeを読み、誤検出かどうかを判定してから載せる。analyzerの出力だけに基づく項目は`evidence`列を`static`とし、報告ではStrong hypothesisとして扱う。testや最小codeで再現した項目だけを`runtime`とする。
9. userが依頼した範囲でhigh、mediumから修正する。修正ごとにbuildとtestを通し、同じanalyzerを再実行してwarningが消えたことを確認する。
   ```bash
   set -o pipefail
   cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build-after.log" && QT_QPA_PLATFORM=offscreen ctest --test-dir "$BUILD" --output-on-failure 2>&1 | tee "$EV/ctest-after.log"
   ```
10. 継続運用の設定を提案する。`.clang-tidy`、`.clazy`、cppcheckのsuppression fileの案を`$EV/config-proposal/`へ置き、CIへの組み込みはuserの依頼範囲内で行う。

## 判定基準
- pass: 使用したtoolごとのlogが保存され、各toolが処理したfile数が1以上で、`findings.md`に`COMMON.md`の列とseverityで分類された一覧（件数と代表例）があり、high/mediumの各項目に誤検出判定の根拠がある。修正を依頼された範囲では、修正後の再実行で対象warningが0件になり、testが修正前と同じ結果か改善している。
- fail: `compile_commands.json`が生成できず、代替手段（bear、directory指定）でもanalyzerが対象fileを1つも処理しない。
- 未判定: analyzerがQt headerやgenerated code内でcrashまたはtimeoutし、対象fileの一部を処理できない（処理できなかったfileを一覧にして報告する）。toolの処理file数が0。clang-tidyまたはclazyのlogに`Error while processing`か`error: unknown argument`が1件以上ある。
- 人が確認する3点:
  - `clang-tidy.log`と`clazy-level*.log`で`Error while processing`と`unknown argument`が0件である（0件でなければwarning 0件は「解析されていない」の意味）。
  - （PMが確認できる点）`findings.md`の行数が要約1行目の件数と同じで、そのうち誤検出とした数と修正した数が要約に書かれているか。
  - `findings.md`のhigh/mediumの各行に、該当source行を読んで誤検出かどうかを判断した理由と`static`/`runtime`の区別がある。

## 証拠
- `<evidence-root>/static-analysis/`に保存する。
  - `tool-versions.txt`、`build.log`、`compiler-warnings.txt`、`clang-tidy.log`、`clang-tidy-fixes.yaml`、`clazy-files.txt`、`clazy-level0.log`、`clazy-level1.log`、`clazy-*-counts.txt`、`cppcheck.xml`、`cppcheck-counts.txt`、`qmllint.log`
  - `findings.md`（severity、誤検出判定、`static`/`runtime`、修正の有無）
  - `config-proposal/`（`.clang-tidy`、`.clazy`、suppression fileの案）
- 必須の共通file: `environment.yaml`（tool version、clang version、Qt version）、`evidence.md`、`decision-log.md`（有効にしたcheck、無効にしたcheckとその理由）。`measurements.csv`は任意で、warning件数のbefore/afterを`metric=warning_count`で記録する。

### 根拠（source位置）
- 検証状況: command実行済み（run-clang-tidy、clazy-standalone、cppcheck、qmllintをQt 6.11.2のprojectで実行）。
- `-mno-direct-extern-access`: Qt 6.11.2 `/usr/lib64/cmake/Qt6/Qt6Targets.cmake`の`Qt6::Platform`の`INTERFACE_COMPILE_OPTIONS`（GCCでは`-mno-direct-extern-access`、Clangでは`-fno-direct-access-external-data`）。手元でGCCのcompile DBではrun-clang-tidyとclazy-standaloneがともに`error: unknown argument`と`Error while processing`を出し（各2行）、`-DCMAKE_CXX_COMPILER=clang++`では0行になった（clang-tidy/LLVM 23.1.3、clazy 1.17）。
- clang-tidyの`-header-filter`: clang-tidy 23.1.3で、header `src/a.h`の警告は`-header-filter='^(src|lib)/'`で`Suppressed 1 warnings (1 in non-user code)`になり、`'.*/(src|lib)/.*'`で出力された。
- clazy: v1.17 README.md（既定levelの説明）、src/ClazyStandaloneMain.cpp（`--list-checks`のoption定義）。check名とlevelの対応はv1.11〜v1.17の`checks.json`で同じ。qt6-*の3 checkはv1.11〜v1.16の`checks.json`にmanual level（`-1`）としてあり、v1.17には無い。
- cppcheck: 2.22.0 cfg/qt.cfg（`--library=qt`）、cli/cmdlineparser.cpp（`--xml`の出力先と`-i`の解析）。手元のcppcheck 2.21.0で`<error id="preprocessorErrorDirective"`が`#include "<名前>.moc"`の行に1件出た。
- Bear: 3.0.0以降と2.4.4以前の各tagのREADME.md（`bear --`の有無）。
- qmllint `-U`: v5.15.19 qtdeclarative/tools/qmllint/main.cppの`QCommandLineOption`定義。Qt 6.11.2の`qmllint -U`は`Unknown option 'U'`でexit 1。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: tool installの承認が得られない。highの修正がpublic APIやABIの変更を伴う。修正後にtestがfailし、原因が修正そのものか判断できない。
- escalation: data raceやlifetime問題の指摘がthread設計に起因し、局所修正では解決できない（`architecture/review-threading.md`の範囲）。security案件に該当する指摘（buffer overflow、format string等）は`COMMON-QT.md`の「security案件の扱い」に従い、非公開の報告文を作ってuserへ渡す。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜16時間（clang++での新しいbuild、各analyzerの実行、highとmediumの修正を含む）、人の指示と確認 2〜6時間（severity分類と修正範囲の確認）、承認待ちの暦日 0〜3日（tool installと修正範囲の承認）。warningの件数と修正を依頼された範囲で大きく変わる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=実害のある欠陥候補が何件あり、何件直したか、2行目=この作業が証明しないこと（解析できなかった範囲、実行で確かめていない指摘）、3行目=暫定策の有無、4行目=影響するmoduleと再試験の範囲、5行目=残りの修正の工数と暦日、6行目=risk上位3つ、7行目=残りの指摘をいつ直すか、判断者と期限、8行目=担当と次の報告日。
- 固有項目: tool別warning件数（before/after）、high/medium一覧と誤検出判定、適用した修正のdiff要約、無効化したcheckとその理由、継続運用の設定案。

## 次のPlaybook
- highにcrashやuse-after-freeの指摘があり、実行時に再現する → `debugging/investigate-crash.md`。`findings.md`の該当項目とsource位置を引き継ぐ。
- data raceやthread affinity違反の指摘が複数箇所にある → `architecture/review-threading.md`。`findings.md`を引き継ぐ。
- 継続運用のためにCIへ組み込む → `deployment/ci-cd-for-qt.md`。`config-proposal/`を引き継ぐ。
- 指摘がcode reviewの観点に属する（設計、命名、重複） → `consulting/code-review.md`。`findings.md`のlowを引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
