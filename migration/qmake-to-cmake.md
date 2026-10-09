# qmakeからCMakeへ移行する

## 目的
application behaviorとinstall treeを変えずに、build systemをqmakeからCMakeへ移す。生成物の比較で同一性を示す。

## 前提条件
- qmakeでbuildとinstallが通り、`make install INSTALL_ROOT=<dir>`で比較用のinstall treeを作れる。
- 移行先のQt versionはqmake側と同じversionである。Qt 6なら`qt-cmake`が、Qt 5なら`Qt5Config.cmake`がある。`qmake`が`qmake6`という名前の環境があるので、toolの名前とPATHは`COMMON-QT.md`の「host上のQt tool」に従う。
- `qmake2cmake`はQt 6向けのCMakeを生成するtoolである。使う場合のinstall（`pip install qmake2cmake`）は承認を得てから行う。qmake2cmake 1.0.8の`qmake2cmake_all --help`は`qmake2cmake_all [--min-qt-version MIN_QT_VERSION] ... <path>`で、手順の呼び出しはこの形に合う。Qt 5のprojectには使わず、手順4の表で手書きする。
- architecture変更、Qt version変更（Qt 5→6を含む）、source整理を同時に行わない。
- このPlaybookはQt 6への移行の前提ではない。Qt 6もapplicationのqmake buildを提供するので、CMake化は任意の別判断である（`migration/qt5-to-qt6.md`の前提条件）。規制下の製品ではbuild systemの変更がそのまま再試験の範囲になるので、行う理由（AOT、deploy API、IDE、CIの統一等）を`decision-log.md`に書いてから始める。

## 入力
- 対象repositoryと、`.pro`/`.pri`の一覧。
- qmakeのbuild command（`qmake CONFIG+=release`等）とinstall手順、`target.path`等のinstall先prefix。
- qmake側のQt version（`qmake -query QT_VERSION`）と、cross compileの有無。
- applicationの起動完了を示すlog文言。

## 実行手順
0. pathを絶対pathの変数で固定する。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/qmake-to-cmake"; mkdir -p "$EV"
   SRC=/abs/path/to/repository
   WORK=/abs/path/to/scratch                    # 対象repository外
   BQ="$WORK/build-qmake"; BC="$WORK/build-cmake"
   TREE_Q="$WORK/tree-qmake"; TREE_C="$WORK/tree-cmake"
   QT=/abs/path/to/Qt/<qmake側と同じversion>/gcc_64
   INSTALL_PREFIX=/usr                          # qmakeのtarget.pathが使うprefix（例: target.path=/usr/bin なら /usr）
   READY_MARKER='app: ready'
   export QT_QPA_PLATFORM=offscreen     # COMMON.md「証拠の保存」。描画を見るstepだけ vnc:port=5901 に替える
   ```
1. qmake側を棚卸しし、`qmake-inventory.md`に書く。
   ```bash
   set -o pipefail
   "$QT/bin/qmake" -query QT_VERSION | tee "$EV/qmake-qt-version.txt"
   find "$SRC" -name "*.pro" -o -name "*.pri" | tee "$EV/pro-files.txt"
   grep -rhE "^\s*(QT|CONFIG|DEFINES|INCLUDEPATH|LIBS|RESOURCES|FORMS|TRANSLATIONS|INSTALLS|SUBDIRS)\s*[+-]?=" --include=*.pro --include=*.pri "$SRC" | sort | uniq -c | tee "$EV/qmake-vars.txt"
   grep -rnE "QMAKE_EXTRA_COMPILERS|QMAKE_EXTRA_TARGETS|QMAKE_POST_LINK|QMAKE_PRE_LINK|system\(" --include=*.pro --include=*.pri "$SRC" | tee "$EV/qmake-custom.txt"
   grep -rnE "^(win32|unix|macx|linux|android|ios|contains\(|equals\(|CONFIG\()" --include=*.pro --include=*.pri "$SRC" | tee "$EV/qmake-conditions.txt"
   grep -rnE "^\s*target\.path|INSTALLS" --include=*.pro --include=*.pri "$SRC" | tee "$EV/qmake-install-paths.txt"
   ```
2. 比較用のqmake install treeを作り、prefix以下の相対pathで一覧にする。
   ```bash
   set -o pipefail
   mkdir -p "$BQ"
   (cd "$BQ" && "$QT/bin/qmake" "$SRC/app.pro" CONFIG+=release && make -j"$(nproc)" && make install INSTALL_ROOT="$TREE_Q") 2>&1 | tee "$EV/build-qmake.log"
   (cd "$TREE_Q" && find . -type f | sort) > "$EV/tree-qmake.txt"
   wc -l < "$EV/tree-qmake.txt"   # 0ならinstallされていない。比較をpassにしない
   ```
   qmakeは`INSTALL_ROOT`の下に`target.path`の絶対pathを付けてinstallする（例: `$TREE_Q/usr/bin/app`）。
3. 初期CMakeListsを作る。
   - qmake側がQt 6の場合: `qmake2cmake`で生成してよい。`--min-qt-version`はqmake側のversion（手順1の`qmake-qt-version.txt`）に合わせる。
   ```bash
   qmake2cmake_all "$SRC" --min-qt-version <qmake-qt-version.txtのmajor.minor>
   ```
   - qmake側がQt 5の場合: `qmake2cmake`の出力はQt 6向けなので使わない。手順4の表のQt 5の列で手書きする。
   `pro2cmake.py`はQt自身の移行用のscriptで、applicationには使わない（6.10以降のQt sourceには無い）。applicationの移行には`qmake2cmake`を使う。
4. 対応表に従い、生成されなかった項目を手で書く。

   | qmake | CMake（Qt 6） | CMake（Qt 5） |
   |---|---|---|
   | `QT += core gui quick` | `find_package(Qt6 REQUIRED COMPONENTS Core Gui Quick)` + `target_link_libraries(app PRIVATE Qt6::Quick)` | `find_package(Qt5 REQUIRED COMPONENTS Core Gui Quick)` + `Qt5::Quick` |
   | `TEMPLATE = app` | `qt_add_executable(app ...)` | `add_executable(app ...)` + `set(CMAKE_AUTOMOC ON)` |
   | `TEMPLATE = lib` / `CONFIG += staticlib` | `qt_add_library(app STATIC ...)` | `add_library(app STATIC ...)` |
   | `TEMPLATE = lib`の`VERSION = 1.2.3` | `set_target_properties(mylib PROPERTIES VERSION 1.2.3 SOVERSION 1)`（shared libraryのfile名とsymlinkを作る） | 同左 |
   | `CONFIG += plugin` | `qt_add_plugin(name)` | `add_library(name MODULE ...)` |
   | `TEMPLATE = subdirs` | `add_subdirectory()` | 同左 |
   | `CONFIG += c++17` | `set(CMAKE_CXX_STANDARD 17)` | 同左 |
   | `DEFINES += FOO=1` | `target_compile_definitions(app PRIVATE FOO=1)` | 同左 |
   | `INCLUDEPATH += inc` | `target_include_directories(app PRIVATE inc)` | 同左 |
   | `LIBS += -L/x -lfoo` | `find_library(FOO foo PATHS /x)` + `target_link_libraries` | 同左 |
   | `RESOURCES += a.qrc` | 最小差分: `set(CMAKE_AUTORCC ON)`を明示し、`a.qrc`を`qt_add_executable`のsourceに入れる（`qt_standard_project_setup()`はAUTOMOCとAUTOUICだけを有効にし、AUTORCCは有効にしない）。書き直す場合: `qt_add_resources(app "a" PREFIX "<.qrcのprefix>" FILES ...)`を`<qresource prefix>`ごとに1回呼び、`.qrc`の`alias`はsource file property `QT_RESOURCE_ALIAS`で移す。QML moduleなら`qt_add_qml_module` | `set(CMAKE_AUTORCC ON)` + sourceに`a.qrc` |
   | `FORMS += x.ui` | `set(CMAKE_AUTOUIC ON)`（`qt_standard_project_setup()`が設定。6.3以降） | `set(CMAKE_AUTOUIC ON)` |
   | `TRANSLATIONS += ja.ts` | qmake側の`.qm`の扱いで書き分ける。`CONFIG += lrelease embed_translations`（`.qm`を`:/i18n`に埋め込む）なら`qt_add_translations(app TS_FILES ja.ts)`（`RESOURCE_PREFIX`も`QM_FILES_OUTPUT_VARIABLE`も無いと`/i18n`へ埋め込む）。`.qm`をfileとして`INSTALLS`していたなら`qt_add_translations(app TS_FILES ja.ts QM_FILES_OUTPUT_VARIABLE qm)` + `install(FILES ${qm} DESTINATION <qmakeと同じ場所>)`。`RESOURCE_PREFIX`と`QM_FILES_OUTPUT_VARIABLE`は同時に指定できない。lupdateは`update_translations` targetで行う。`qt_add_translations`は6.2以降。どちらを選んだかを`decision-log.md`に書く | `qt5_add_translation(QM_FILES ja.ts)` + `add_custom_target(translations ALL DEPENDS ${QM_FILES})`。lupdateは別の`add_custom_target(lupdate COMMAND ...)`にする |
   | `QMAKE_EXTRA_COMPILERS` | `add_custom_command(OUTPUT ... COMMAND ... DEPENDS ...)` | 同左 |
   | `QMAKE_POST_LINK` | `add_custom_command(TARGET app POST_BUILD COMMAND ...)` | 同左 |
   | `target.path` + `INSTALLS` | `install(TARGETS app RUNTIME DESTINATION bin)` | 同左 |
   | `win32 { }` / `unix:!macx { }` | `if(WIN32)` / `if(UNIX AND NOT APPLE)` | 同左 |
   | `android { }` / `ios { }` | `if(ANDROID)` / `if(IOS)` | 同左 |
   | `CONFIG(debug, debug\|release)` | `$<CONFIG:Debug>` generator expression | 同左 |
   | `TEMPLATE = app`の`VERSION = 1.2.3` | `project(app VERSION 1.2.3)`だけにする。codeでversionを使うなら`target_compile_definitions(app PRIVATE APP_VERSION="${PROJECT_VERSION}")`。executableに`VERSION` propertyを付けない（CMakeは`app-1.2.3`と`app`のsymlinkを作り、手順6の`install-tree-diff.txt`に必ず差分が出る。`cmake --help-property VERSION`） | 同左 |
   | `RC_ICONS` / `QMAKE_INFO_PLIST` | `.rc` fileをsourceに追加 / `MACOSX_BUNDLE_INFO_PLIST` | 同左 |
   | `QML_IMPORT_PATH` | qmakeの`QML_IMPORT_PATH`はQt Creatorのcode model用のhintで、module定義ではない。`set(QML_IMPORT_PATH <dir> CACHE STRING "" FORCE)`（IDE用）と、qmllintとqmlcachegenに必要なら`qt_add_qml_module(... IMPORT_PATH <dir>)` | `QML_IMPORT_PATH` cache変数（Qt Creator用） |

   Qt 5で`qt5_create_translation()`を使わない。build時にlupdateを走らせてsource treeの`.ts`を書き換え、qmakeの`TRANSLATIONS`（宣言だけで、自動でbuildしない）と挙動が変わる。
5. Qt 6ではtop-levelに`qt_standard_project_setup()`（6.3以降）を置き、`.qrc`をsourceに入れた場合は`CMAKE_AUTORCC`を明示する。Qt 5では`CMAKE_AUTOMOC`、`CMAKE_AUTORCC`、`CMAKE_AUTOUIC`を明示する。moc対象headerがsource listに入っているかを確認する。
6. CMakeでbuildし、qmakeと同じprefixを`DESTDIR`の下にinstallして比較する。
   ```bash
   cmake -S "$SRC" -B "$BC" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$QT" -DCMAKE_INSTALL_PREFIX="$INSTALL_PREFIX" -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
   cmake --build "$BC" --parallel 2>&1 | tee "$EV/build-cmake.log"; echo "exit=${PIPESTATUS[0]}" | tee "$EV/build-cmake-exit.txt"
   DESTDIR="$TREE_C" cmake --install "$BC"
   (cd "$TREE_C" && find . -type f | sort) > "$EV/tree-cmake.txt"
   diff "$EV/tree-qmake.txt" "$EV/tree-cmake.txt" | tee "$EV/install-tree-diff.txt"
   ```
   両方が`./usr/bin/app`のように同じprefixの相対pathになっていることを確認してから差分を読む。prefixが揃っていない比較結果は判定に使わない。
7. compile定義とlinkを比較する。qmakeのMakefileとCMakeの`compile_commands.json`から`-D`を抽出し、差を説明できる状態にする。
   ```bash
   set -o pipefail
   grep -ohE "\-D[A-Za-z_0-9=]+" "$BQ"/Makefile* | sort -u > "$EV/defines-qmake.txt"
   grep -oE "\-D[A-Za-z_0-9=]+" "$BC/compile_commands.json" | sort -u > "$EV/defines-cmake.txt"
   diff "$EV/defines-qmake.txt" "$EV/defines-cmake.txt" | tee "$EV/defines.diff"
   ldd "$TREE_Q$INSTALL_PREFIX/bin/app" | sed 's/ (0x[0-9a-f]*)//' | sort > "$EV/ldd-qmake.txt"
   ldd "$TREE_C$INSTALL_PREFIX/bin/app" | sed 's/ (0x[0-9a-f]*)//' | sort > "$EV/ldd-cmake.txt"
   diff "$EV/ldd-qmake.txt" "$EV/ldd-cmake.txt" | tee "$EV/ldd.diff"
   ```
8. runtimeを比較する。両方のbinaryで同じtestと起動確認を行い、loadされたpluginの一覧を両方から取る。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$BC" --output-on-failure --output-junit "$EV/ctest-cmake.xml" 2>&1 | tee "$EV/ctest-cmake.log"
   (cd "$BQ" && QT_QPA_PLATFORM=offscreen make check) 2>&1 | tee "$EV/test-qmake.log"   # 従来のtest command
   QT_VER="$(cat "$EV/qmake-qt-version.txt")"
   for side in qmake cmake; do
     T="$TREE_Q"; [ "$side" = cmake ] && T="$TREE_C"
     timeout 30s env QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 QT_LOGGING_RULES="qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.plugin.debug=true" \
       "$T$INSTALL_PREFIX/bin/app" > "$EV/plugins-$side.log" 2>&1
     grep -c -- "$READY_MARKER" "$EV/plugins-$side.log"
     # platform pluginの判定（COMMON-QT.md「plugin loadの判定」）。exit 0=pass、1=fail、2=未判定
     sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/plugins-$side.log" offscreen "$QT_VER" | tee "$EV/plugin-load-check-$side.txt"
     # loadされたplugin全体の一覧。語順の違いは引用符の中のpathだけを取って吸収し、unloaded libraryの行は除く
     grep -E '(^|[^n])loaded library' "$EV/plugins-$side.log" | grep -oE '"[^"]+"' | tr -d '"' | sed 's#.*/plugins/#plugins/#' | sort -u > "$EV/plugins-$side.txt"
   done
   wc -l "$EV/plugins-qmake.txt" "$EV/plugins-cmake.txt"
   diff "$EV/plugins-qmake.txt" "$EV/plugins-cmake.txt" | tee "$EV/plugins.diff"
   ```
   `PLAYBOOKS`はこのPlaybook集のcheckout（`COMMON.md`があるdirectory）の絶対pathにする。
   GUI applicationなので`timeout`で終了させる。timeoutのexit code 124は起動成功を意味せず、起動は`READY_MARKER`の件数で確認する。
9. cross compile構成がある場合、Qt 6は`-DCMAKE_TOOLCHAIN_FILE=<target-qt>/lib/cmake/Qt6/qt.toolchain.cmake -DQT_HOST_PATH=<host-qt>`で、Qt 5は従来のtoolchain fileと`CMAKE_PREFIX_PATH`でbuildし、`file "$TREE_C$INSTALL_PREFIX/bin/app"`と`file "$TREE_Q$INSTALL_PREFIX/bin/app"`のarchを比べる。
   Yoctoのrecipeでbuildしている場合は、recipeも変える。recipeとlayerの変更、image buildは承認を得てから行う。
   - `inherit qmake5`（meta-qt5）は`inherit cmake_qt5`へ、`inherit qt6-qmake`（meta-qt6）は`inherit qt6-cmake`へ変える。qmakeのrecipeは`INSTALL_ROOT=${D}`で、CMakeのrecipeは`DESTDIR=${D}`でinstallするので、手順6でinstall treeが一致していればpackageの中身も揃う。
   - qmakeの`EXTRA_QMAKEVARS_PRE`/`EXTRA_QMAKEVARS_POST`に書いていた設定は、`EXTRA_OECMAKE`の`-D`へ移す。
   - installを`/opt/<app>`のような既定外のpathにしている場合は、`FILES:${PN}`に同じpathがあるかを確かめる（既定の`FILES:${PN}`は`${bindir}`等だけ）。
   - 変更前後でpackageの中身を比べる（bitbakeを使う環境で実行する）。
   ```bash
   set -o pipefail
   oe-pkgdata-util list-pkg-files <app-package> | sort > "$EV/pkg-files-qmake.txt"    # recipe変更前のbuild後
   oe-pkgdata-util list-pkg-files <app-package> | sort > "$EV/pkg-files-cmake.txt"    # recipe変更後のbuild後
   diff "$EV/pkg-files-qmake.txt" "$EV/pkg-files-cmake.txt" | tee "$EV/pkg-files.diff"
   ```
   `pkg-files.diff`の各差分の理由を`decision-log.md`に書く。両方が0行なら`<app-package>`の名前が誤っているので未判定とする。imageへの統合とOTAでの配布は`embedded/yocto-app-integration-ota.md`で扱う。
10. `.pro`/`.pri`を削除するかどうかはuserが決める。削除は依頼があった場合に限る。

## 判定基準
- pass: `tree-qmake.txt`が1行以上あり、prefixを揃えた`install-tree-diff.txt`の差分が0件、または各差分に理由が`decision-log.md`にある。
- pass: `defines.diff`と`ldd.diff`の各差分に説明がある。
- pass: CMake buildのtest pass数がqmake buildと同数以上である。
- pass: `plugins-qmake.txt`と`plugins-cmake.txt`がともに1行以上で、両方の`READY_MARKER`が1件以上あり、`plugins.diff`が0行である。
- pass: target buildがある場合、`file`の出力archが一致する。
- pass: `plugin-load-check-qmake.txt`と`plugin-load-check-cmake.txt`の最終行がどちらも`result=pass`である。
- pass: Yocto recipeを変えた場合、`pkg-files-qmake.txt`と`pkg-files-cmake.txt`がともに1行以上で、`pkg-files.diff`の各差分に説明がある。
- fail: 上記のいずれかが満たされない、またはarchitecture変更やQt version変更を同時に行った。
- 未判定: qmake側のbuild環境が再現できず、比較用のinstall treeが作れない。CMake側の結果だけを「未検証（比較なし）」として報告する。
- 人が確認する3点:
  - `tree-qmake.txt`と`tree-cmake.txt`の先頭行が同じprefix（例: `./usr/bin/`）で始まり、`install-tree-diff.txt`の各行に`decision-log.md`の説明がある。
  - （PMが確認できる点）報告に書かれた差分の件数（install tree、compile定義、link、plugin）と、`decision-log.md`で説明の付いた件数が一致し、説明の無い差分が0件である。
  - `ctest-cmake.xml`と`test-qmake.log`のpass数を並べ、CMake側が少なくない。

## 証拠
- `<evidence-root>/qmake-to-cmake/`に保存する。
- `qmake-inventory.md`、`qmake-qt-version.txt`、`pro-files.txt`、`qmake-install-paths.txt`、`build-qmake.log`、`build-cmake.log`、`tree-qmake.txt`、`tree-cmake.txt`、`install-tree-diff.txt`、`defines-*.txt`、`defines.diff`、`ldd-*.txt`、`ldd.diff`、`plugins-*.log`、`plugins-*.txt`、`plugins.diff`、`plugin-load-check-*.txt`、`pkg-files-*.txt`と`pkg-files.diff`（Yocto recipeを変えた場合）、`ctest-cmake.xml`、`test-qmake.log`。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- `pro2cmake.py`: 6.5.3、6.8.3、6.9.3は`qtbase/util/cmake/pro2cmake.py`、6.10.2には`qtbase/util/cmake`自体が無い。
- `qt_standard_project_setup()`がAUTORCCを有効にしない: 6.10.2 qtbase/src/corelib/Qt6CoreMacros.cmake:3632、6.5.3 同:2801。6.3以降の定義: 6.10 同:3540。`QT_RESOURCE_ALIAS`: 6.10.2 同:1915。
- `embed_translations`の`:/i18n`: 6.10.2 qtbase/mkspecs/features/lrelease.prf:13。`qt_add_translations`の既定埋め込み: 6.10.2 qttools/src/linguist/Qt6LinguistToolsMacros.cmake:712-714、`RESOURCE_PREFIX`と`QM_FILES_OUTPUT_VARIABLE`の排他: 同:704-707、`update_translations`: 同:369。6.2以降: 6.10 qttools/src/linguist/linguist/doc/cmake-macros.qdoc:262。`qt5_create_translation()`がlupdateを走らせる: 5.15.19 qttools/src/linguist/Qt5LinguistToolsMacros.cmake:36,107-111,114。
- `qt_add_qml_module(... IMPORT_PATH)`: 6.10.2 qtdeclarative/src/qml/doc/src/cmake/qt_add_qml_module.qdoc:583-584。
- `loaded library`の語順: Qt 6.10 qtbase/src/corelib/plugin/qlibrary.cpp:538-540（`"<path>" loaded library`）、5.15.19 同:587（`loaded library "<path>"`）。Qt 6の`unloaded library`: 6.10.2 同:562。platform pluginの判定は`scripts/check_plugin_load.sh`（`Successfully loaded Qt platform plugin`は6.10.2 qtbase/src/gui/kernel/qguiapplication.cpp:1326、6.5.3 同:1264）。
- Yoctoのclass: meta-qt5 master classes/qmake5.bbclass:4（`inherit qmake5_base`）、qmake5_base.bbclass:236（`oe_runmake install INSTALL_ROOT=${D}`）、cmake_qt5.bbclass:1（`inherit cmake`）。meta-qt6 6.8 branch（2a9a0070） classes/qt6-cmake.bbclass:1（`inherit cmake ... qt6-paths`）、classes/qt6-qmake.bbclass:256（`INSTALL_ROOT=${D}`）。oe-core master meta/classes-recipe/cmake.bbclass:314-316（`DESTDIR='${D}'`）、meta/conf/bitbake.conf:342（既定の`FILES:${PN}`）。いずれも2026-10-14に取得して照合した。

## 終了条件
- 完了: 判定基準のpassをすべて満たし、証拠が保存されている。
- 中断: `QMAKE_EXTRA_COMPILERS`や`system()`の処理内容が不明で、同じ生成物を作れない。該当箇所を列挙して報告する。
- escalation: build system変更がSDK利用者のABIや配布layoutに影響する場合は人へ相談する。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜16時間（install tree、compile定義、runtimeの比較を含む）、人の指示と確認 2〜4時間、承認待ちの暦日 0〜2日（`.pro`/`.pri`の削除とcommitの判断）。subdirsのproject数と、`QMAKE_EXTRA_COMPILERS`・`system()`・cross compile構成の有無で大きく変わる。

## 成果物
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論は、新しいbuildの仕組み（CMake）で前と同じ配布物が作れたか（できた／できない／条件付き）と確度。
  2. 「この作業が証明しないこと」（比較できなかったbuild、実機で未確認のpackage）。
  3. 「本番との環境差」（開発PCのbuildと量産imageのbuild）。
  4. 再試験の範囲（配布物の中身、compile定義、link、pluginの差分の有無）と量産への影響（Yocto recipeの変更とimage再buildの要否、packageの中身の差）。規制下の製品ではbuildの仕組みの変更が再試験の範囲を広げると書く。
  5. 残りの工数と暦日（見積もりの計画値と実績の差）。外部費用は通常不要と書き、要る場合は項目を書く。
  6. risk上位3（例: 独自の生成処理を再現できない、SDK利用者向けの配布構成が変わる）。
  7. `.pro`を残すか消すか。判断者の役割と期限。
  8. 体制と次の報告日。
- `COMMON.md`の報告8項目。
- CMakeLists.txtのdiff、対応表で手で書いた項目の一覧。
- `install-tree-diff.txt`と差分の説明。

## 次のPlaybook
- Qt 5のCMake化が完了し、Qt 6へ進む場合は`migration/qt5-to-qt6.md`へ移る。`install-tree-diff.txt`、`plugins-cmake.txt`、`environment.yaml`を引き継ぐ。
- CMake化後にCIを整える場合は`deployment/ci-cd-for-qt.md`へ移る。build commandと`ctest-cmake.xml`を引き継ぐ。
- build errorが解決できない場合は`debugging/investigate-build-failure.md`へ移る。build logを引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
