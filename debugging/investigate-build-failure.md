# Qt build failureを調査する

## 目的
対象projectのbuildがconfigure、moc/uic/rcc、qmlcachegen/qmltyperegistrar、compile、linkのどの段階で最初に失敗したかを特定し、最初のerrorの原因を証拠付きで報告する。環境側（PATH、複数Qtの混在、toolchain、libraryの出所）の問題は`environment/fix-qt-build-environment.md`へ渡す。

## 前提条件
- 対象repositoryのsourceとbuild方法（CMake、qmake）が分かる。
- 自分で作ったbuild directory（`build-investigate-build-failure`）でbuildし直せる。userの既存build directoryは再configureせず、logと`CMakeCache.txt`を読むだけにする。
- CI logがある場合は、ローカルの結果とCIの結果を別に記録する。

## 入力
- 失敗したbuildのlog全体（CIまたはlocal）。
- userが変更した内容（新しいfile、CMakeLists.txtの編集、Qt versionの変更）。
- 期待するbuild構成（Qt version、compiler、Debug/Release、target）。

## 実行手順
1. 変数を初期化し、buildの入口と環境を`environment.yaml`へ記録する。以降のcommandはすべてこのshellで実行し、出力は`$EV`配下の絶対pathへ書く。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/investigate-build-failure"; mkdir -p "$EV"
   SRC=/abs/path/to/repo                                   # 対象repositoryの絶対path
   BUILD="$(dirname "$SRC")/build-investigate-build-failure"   # repository外の新規directory
   QT_PREFIX="${QT_PREFIX:?}"                              # 使うQtのprefix（例: /opt/Qt/6.5.3/gcc_64）。COMMON-QT.mdの「host上のQt tool」で決める
   { cmake --version; ninja --version; make --version | head -1; } > "$EV/tool-versions.txt" 2>&1
   grep -rn "find_package(Qt" --include=CMakeLists.txt "$SRC" | head > "$EV/find-package.txt"
   "$QT_PREFIX/bin/qmake" -query QT_VERSION QT_INSTALL_LIBS > "$EV/qt-query.txt"   # Qt 5 / Qt 6共通
   ```

   `START-HERE.md`の「症状別の初動（最初の5分）」のbuildの行のとおり、buildでは`strace`を使う。step 3の最初のerrorが`find_package`、`#include`、link対象のQtの不一致に見える場合に限り、`strace -f -e trace=openat -o "$EV/strace-configure.txt" cmake -S "$SRC" -B "$BUILD"`で、CMakeが実際に読んだ`Qt6Config.cmake`（Qt 5は`Qt5Config.cmake`）と`qt.conf`のpathを確かめる。`QML_IMPORT_TRACE`は実行時のimport失敗（step 6）にだけ使う。

   userの既存build directoryがある場合は、その`CMakeCache.txt`から`CMAKE_PREFIX_PATH`、`Qt6_DIR`（Qt 5は`Qt5_DIR`）、`CMAKE_CXX_COMPILER`、`CMAKE_BUILD_TYPE`を`grep`で抜き出し、`$EV/cmake-cache-excerpt.txt`へ保存する。
2. 自分のbuild directoryでclean buildし、logと終了codeを保存する。並列度1で最初のerrorを先頭に出す。`CMAKE_AUTOGEN_VERBOSE=ON`はAUTOMOC/AUTOUIC/AUTORCCの実際の呼び出し行をlogへ出すために付ける。CMake projectかqmake projectかに応じて、下のどちらか一方だけを実行する。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/investigate-build-failure"; SRC=/abs/path/to/repo; BUILD="$(dirname "$SRC")/build-investigate-build-failure"; QT_PREFIX="${QT_PREFIX:?}"
   # CMake
   cmake -S "$SRC" -B "$BUILD" -G Ninja -DCMAKE_PREFIX_PATH="$QT_PREFIX" \
     -DCMAKE_EXPORT_COMPILE_COMMANDS=ON -DCMAKE_AUTOGEN_VERBOSE=ON 2>&1 | tee "$EV/configure.log"
   echo "$?" > "$EV/configure-exit-code.txt"
   cmake --build "$BUILD" --verbose -j1 -- -k 0 2>&1 | tee "$EV/build.log"   # Ninja。Makefilesは -- -k
   echo "$?" > "$EV/build-exit-code.txt"
   # qmake（Qt 5 / Qt 6）
   BUILD_QMAKE="$BUILD-qmake"; mkdir -p "$BUILD_QMAKE"
   (cd "$BUILD_QMAKE" && "$QT_PREFIX/bin/qmake" "$SRC/project.pro") 2>&1 | tee "$EV/configure-qmake.log"; echo "$?" > "$EV/configure-qmake-exit-code.txt"
   make -C "$BUILD_QMAKE" -j1 -k 2>&1 | tee "$EV/build-qmake.log"; echo "$?" > "$EV/build-qmake-exit-code.txt"
   ```

   qmake projectでは、以降のstepの`configure.log`、`build.log`、`*-exit-code.txt`を`*-qmake*`の名前に読み替える。
3. 最初のerrorを特定する。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-build-failure"
   grep -n -m1 -E "CMake Error|error:|Error [0-9]+|FAILED:|undefined reference|ld: " "$EV/configure.log" "$EV/build.log"
   ```

   `build-exit-code.txt`が0以外なのに上のgrepが0件の場合は、未判定としてlogの末尾100行を読み、errorの書式を`evidence.md`へ記録する。最初のerrorより後の行は追わない。該当行の前後30行を`$EV/first-error.txt`へ保存し、どの段階かを分類する。
   - `CMake Error at ... find_package`、`Could not find a package configuration file provided by "Qt6"`（Qt 5は`"Qt5"`） → 環境側。`environment/fix-qt-build-environment.md`へ。
   - `CMake Error ... qt_add_qml_module`、`qt_add_executable`、`Unknown CMake command "qt_standard_project_setup"` → Qt 6 CMake APIの使い方。step 4。
   - `AutoMoc`、`moc:`、`undefined reference to 'vtable for`、`undefined reference to '<Class>::staticMetaObject'` → moc（`GLOSSARY.md`のmoc。mocの生成fileがlinkされていない）。step 5。
   - `AutoUic`、`ui_*.h: No such file` → uic。step 5。
   - `AutoRcc`、`RCC: Error in`、`Cannot find file` → rcc。step 5。
   - `qmlcachegen`、`qmltyperegistrar`、`Error compiling qml file` → QML tooling。step 6。
   - `error:`がcompiler由来（`#include`不在、template error、`-Werror`） → step 7。
   - `undefined reference`、`ld:`、`cannot find -lQt` → link。step 8。

4. CMakeのQt API（Qt 6）を確認する。`find_package(Qt6 REQUIRED COMPONENTS Core Gui Qml Quick)`で必要なcomponentが揃っているか、`qt_add_qml_module`に`URI`と`VERSION`があるか、`QML_FILES`の相対pathが実在するかを確認する。必要なCMakeの最小versionは、対象Qtが宣言する値を読んで決める。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/investigate-build-failure"; QT_PREFIX="${QT_PREFIX:?}"
   # Qt 6: Qt6ConfigExtras.cmakeが宣言する変数。6.10.2の値は3.22
   QT_LIBDIR=$("$QT_PREFIX/bin/qmake" -query QT_INSTALL_LIBS)
   grep -H "QT_SUPPORTED_MIN_CMAKE_VERSION_FOR_USING_QT" "$QT_LIBDIR/cmake/Qt6/Qt6ConfigExtras.cmake" | tee "$EV/qt-min-cmake.txt"
   # Qt 5: "requires at least CMake version 3.1.0"
   grep -h -m1 "requires at least CMake version" "$QT_LIBDIR/cmake/Qt5Core/Qt5CoreConfig.cmake"
   ```

   fileが無いか0件の場合は未判定とし、対象versionのQt documentationの要件を参照してURLを`evidence.md`へ書く。Qt 5の`qt5_wrap_cpp`/`qt5_add_resources`/`qt5_wrap_ui`を使うprojectは、`CMAKE_AUTOMOC`等との二重処理（同じfileを両方で処理）が無いか確認する。
5. moc / uic / rccを確認する。
   - moc: `Q_OBJECT`を持つclassのheaderが`AUTOMOC`の対象か、`.cpp`内で`Q_OBJECT`を宣言していれば`#include "<file>.moc"`があるかを確認する。`AUTOMOC`が走査するheaderは、targetのSOURCESに含まれるheaderに加えて、SOURCESの`.cpp`と同じbase名のheader（`foo.cpp`に対する`foo.h`と`foo_p.h`）である（`cmake --help-property AUTOMOC`の「Header file processing」）。base名の違うheaderをSOURCESに入れていない場合は走査されない。
   - qmake projectで、既存のclassに`Q_OBJECT`を足した後にqmakeを再実行せず`make`だけを実行すると、Makefileにそのheaderのmoc ruleが無いまま`undefined reference to 'vtable for <Class>'`になる。`qmake`を再実行（または`make qmake`）してから再buildし、直れば原因として記録する。step 2の`CMAKE_AUTOGEN_VERBOSE=ON`により、`build.log`に`AutoMoc:`で始まる行とmoc本体の呼び出し行が出る。`grep -E "^AutoMoc|/moc " "$EV/build.log" > "$EV/tool-invocation.txt"`で抜き出し、`-I`に必要なheaderのdirectoryがあるかを見る。0件の場合は、`"$BUILD"/CMakeFiles/<target>_autogen.dir/AutogenInfo.json`のinclude一覧を代わりに保存する。
   - uic: `.ui`のobjectName変更後にgenerated headerが古い場合は、`find "$BUILD" -name 'ui_*.h'`でbuild directory内の`ui_*.h`を探し、timestampを比較する。
   - rcc: `.qrc`の`<file>`のpathが`.qrc`からの相対であること、aliasの重複が無いことを確認する。
6. QML toolingを確認する。
   - `qmlcachegen`のerrorは、QML syntaxかimport解決の失敗である。`qmllint <file>.qml`でlocalに再現する。Qt 6のqmllintはtype情報を使う。Qt 5.15のqmllintは`-U`（`--check-unqualified`）と`-I`を受け付ける。
   - 実行時のimport失敗は`module "X" is not installed`で現れる。build時のerrorと区別して記録する。診断は`START-HERE.md`の「症状別の初動（最初の5分）」のQML moduleの行の道具を使う。`QML_IMPORT_TRACE=1`（Qt 6.2以降は`QT_LOGGING_RULES=qt.qml.import=true`と同じcategoryを有効にする。6.10.2で確認）で探索したimport pathと、moduleごとの`qmldir`の探索結果を見る。`strace -f -e trace=openat <app> 2>&1 | grep -E 'qmldir|\.so'`で、実際にどのpathの`qmldir`とpluginを開こうとして失敗したか（`ENOENT`）を見る。targetでだけ起きる場合は`deployment/qt-application-deployment.md`へ移る。
   - `qmltyperegistrar`のerrorは、`QML_ELEMENT`を付けたclassのheaderが`qt_add_qml_module`のtargetに含まれていないか、`QML_IMPORT_NAME`（Qt 6は`qt_add_qml_module`の`URI`で代替）が無い場合に出る。
   - Qt 5には`qt_add_qml_module`が無い。qmakeの`CONFIG += qtquickcompiler`でqmlcachegenを使うQt 5 projectは、`.qrc`に登録したQML fileだけが対象であるため、errorのfileが`.qrc`にあるかを確認する。
7. compile errorを確認する。`#include <QtModule/QClass>`のmoduleが`find_package`と`target_link_libraries`に含まれているかを確認する。Qt 6はC++17が必須で、`error: Qt requires a C++17 compiler`が出たら`CMAKE_CXX_STANDARD`とcompiler versionを記録する。Qt 5.15からQt 6で削除またはQt5Compatへ移ったAPI（`QRegExp`、`QTextCodec`、`QStringRef`等）のerrorは`migration/qt5-to-qt6.md`の範囲とし、このPlaybookではfileと件数だけ列挙する。
8. link errorを確認する。このPlaybookでは「undefinedのsymbolが、実際にlinkしたQt libraryに存在するか」だけを判定する。libraryの出所やbuild compilerの照合は行わない。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-build-failure"
   grep "undefined reference" "$EV/build.log" | sed 's/.*undefined reference to //' | c++filt | sort -u > "$EV/undefined-symbols.txt"
   grep -E 'libQt[56][A-Za-z0-9]*\.so' "$EV/build.log" | tr ' ' '\n' | grep -E 'libQt[56][A-Za-z0-9]*\.so' | sort -u > "$EV/linked-qt-libs.txt"
   test -s "$EV/linked-qt-libs.txt" || echo "未判定: link行からQt libraryを取れない（--verboseのlogか確認）"
   nm -DC --defined-only <linked-qt-libs.txtのlibrary> | grep -F "<symbol名の一部>" > "$EV/symbol-lookup.txt"
   ```

   - symbolがlinkしたQt libraryに存在するのにundefined → link順、またはmodule未link（`target_link_libraries`に`Qt6::X`が無い）。project側として修正する。
   - `vtable for`/`staticMetaObject`のundefined → step 5のmocへ戻る。
   - symbolが存在しない → 候補は次の4つで、このPlaybookでは確定しない。（a）headerとlibraryが別のQt version、（b）private API（`_p.h`）を使っているが対応する`Qt6::XPrivate`をlinkしていない、（c）`-qtnamespace`付きのQtで名前空間が一致しない（`nm -DC`で`<namespace>::QObject`のように見える）、（d）対象Qtでそのmodule featureが無効。候補と`symbol-lookup.txt`を`environment/fix-qt-build-environment.md`へ渡し、出所の照合はそちらで行う。
9. 最初のerrorの原因を1つに絞り、userの依頼範囲にある場合のみ修正する。修正後、step 2と同じcommandでclean buildし直す（`cmake --build "$BUILD" --clean-first ...`）。`build-exit-code.txt`が0、`build.log`に`error:`が0件、対象targetのbinaryが`$BUILD`に存在する（`test -x "$BUILD/<target>"`）ことを確認する。CIで失敗した場合は、CIと同じcompiler/Qt versionでの検証を未実施なら報告に書く。
10. 原因をCOMMON.mdの5分類（Confirmed root cause / Strong hypothesis / Ruled-out causes / Unknowns / Confidence）で`decision-log.md`へ書く。localで再現しただけで修正していないものはConfirmedにしない。

## 判定基準
- pass: `first-error.txt`に最初のerrorと段階分類があり、原因（project側 / 環境側）が根拠付きで記録され、原因をCOMMON.mdの5分類で記録している。修正した場合は、`build-exit-code.txt`が0で、`build.log`に`error:`が0件で、対象targetのbinaryが`$BUILD`に存在する。
- fail: 修正後も最初のerrorが同じ位置で再現する。または修正により別のtargetが新たにerrorになる。
- 未判定: logが不完全で最初のerrorを特定できず、localで再現もできない。終了codeが0以外なのにerror行を1件も抽出できない場合も未判定とする。この場合はuserへ完全なlogまたは環境へのaccessを求めて停止する。
- 人が確認する3点:
  - `first-error.txt`の最初のerror行を読み、step 3の分類表のどの行に当たるかを自分で決めて、agentの分類と比べる。
  - （PMが確認できる点）要約の結論（直った／直らない）と、`build-exit-code.txt`（qmakeでは`build-qmake-exit-code.txt`）の値（0なら成功）が一致すること。修正した場合は、clean buildの終了codeが報告に添えられていること。
  - 修正した場合は、`decision-log.md`の原因が「project側」か「環境側」かと、その根拠のlog行を見る。

## 証拠
- `<evidence-root>/investigate-build-failure/`に次を保存する。
  - `configure.log`、`build.log`、`configure-exit-code.txt`、`build-exit-code.txt`、`first-error.txt`。
  - `cmake-cache-excerpt.txt`: `CMakeCache.txt`からQt、compiler、prefix関連の行。
  - `qt-min-cmake.txt`: 対象Qtが宣言するCMakeの最小version。
  - `tool-invocation.txt`: moc/uic/rcc/qmlcachegenの実際の呼び出し行。
  - link errorの場合は`undefined-symbols.txt`、`linked-qt-libs.txt`、`symbol-lookup.txt`。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Qt 6.11.2、CMake 4.3.5）。
- `Error compiling qml file: `: 5.15.19 qtdeclarative/tools/qmlcachegen/qmlcachegen.cpp:545、6.10.2 同:257,307。
- `QT_SUPPORTED_MIN_CMAKE_VERSION_FOR_USING_QT`: 6.10.2 qtbase/cmake/QtConfigExtras.cmake.in:4、値は6.10.2 qtbase/.cmake.conf:23-25（3.22）。Qt 6.11.2のinstall treeで`"3.22"`が出ることを確認した。Qt 5の`requires at least CMake version`: 5.15.19 qtbase/mkspecs/features/data/cmake/Qt5BasicConfig.cmake.in:2。
- `QML_IMPORT_TRACE`: 5.15.19 qtdeclarative/src/qml/qml/qqmlimport.cpp:67、6.10.2 同:34（Qt 6.2以降は`qt.qml.import` categoryを有効にする。v6.2.0 同:77、6.10.2 同:41-46）。AUTOMOCのheader走査: `cmake --help-property AUTOMOC`の「Header file processing」（CMake 4.3.5で確認、2026-10-14）。
- `module "X" is not installed`: 5.15.19 qqmlimport.cpp:1591、6.10.2 qqmlimport.cpp:179、qqmltypedata.cpp:1020。

## 終了条件
- 完了: 判定基準のpassを満たす。
- 中断: Qtやtoolchainのinstall/変更が必要（承認が必要）。CI runnerにしか無い環境でのみ失敗し、runnerへaccessできない。
- escalation: Qt提供のCMake module（`Qt6CoreMacros.cmake`等）内でerrorが出て、projectの設定に問題が見当たらない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1〜4時間（Qt本体のbuildを含む場合は+1〜4時間）、人の指示と確認 0.5〜2時間、承認待ちの暦日 0〜1日（package installと長時間buildの承認）。build 1回の所要時間と試行回数の積で延びる。

## 成果物
- `COMMON.md`の「顧客向け要約」8行。原因の側は「project側 / 環境側」で書く。
  このPlaybookでの読み替え:
  1. 結論: buildが通るようになったか、何をすれば通るか、確度。
  2. 原因の側: 「project側（sourceやbuild設定）」か「環境側（compiler、Qtのinstall、SDK）」かを、現時点の見立てとして書く。
  3. 暫定策: 環境を合わせる、特定のfileを除く等の回避策と、検証済みか未検証か。
  4. 影響範囲: 同じ失敗が起きる環境（開発PC、CI、他のengineer）と、製品の出荷物に影響するか。
  5. いつといくら: 調査に使った時間、修正の工数range。「直る時期」が未確定なら「＿月＿日までに見通しを出す」と日付で書く。
  6. risk上位3: 例: CIが止まり他の作業も止まる、環境の差が残り再発する。
  7. 決めてほしいこと: 環境（compiler、Qt version）を揃えるか、package installなど承認が要る操作。判断者の役割と期限。
  8. 体制と次の報告日: 担当、承認者、次の報告日（日付）。
- `COMMON.md`の報告8項目。最初のerror行（`first-error.txt`の該当1〜3行）は本文に直接載せる。
- 失敗段階の分類と最初のerror、原因（project側 / 環境側）。
- link errorの場合は、symbolの存在判定と、存在しない場合の候補一覧。
- 修正した場合はdiffの要約と、clean build結果（終了code、生成物）。

## 次のPlaybook
- 最初のerrorが環境側（Qt package未検出、複数Qt混在、toolchain不一致、pkg-config）、またはsymbolがlinkしたQt libraryに存在しない → `environment/fix-qt-build-environment.md`。引き継ぐ証拠: `first-error.txt`、`cmake-cache-excerpt.txt`、`undefined-symbols.txt`、`linked-qt-libs.txt`、`symbol-lookup.txt`、`environment.yaml`。
- 削除APIや挙動変更によるerrorが多数 → `migration/qt5-to-qt6.md`。引き継ぐ証拠: errorのfile別件数。
- qmake projectで構造的にCMake化が必要 → `migration/qmake-to-cmake.md`。
- buildは通ったが実行時に失敗する → `debugging/investigate-crash.md`または`environment/setup-development-environment.md`のrun確認。
- cross compile固有（sysroot、toolchain file） → `environment/setup-cross-compilation.md`。引き継ぐ証拠: `configure.log`。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
