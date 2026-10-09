# Qt開発環境を構築する

## 目的
対象Qt projectを、projectが指定するQt version・toolchainで、clean状態からconfigure・build・test・runできる状態にし、別の開発者が同じ手順で再現できる形で記録する。

## 前提条件
- 対象repositoryをcloneできる。
- Qtとtoolchainのinstallが必要な場合、その操作はpackage installとdownloadにあたるため承認が必要である。承認前はinstall計画の提示までを行う。
- 開発PCでの起動は`COMMON.md`の規則に従う。QPAはoffscreenかvncにし、`timeout`を付ける。VNCも使えない場合は`offscreen`だけで確認し、未検証の表示系を報告に書く。

## 入力
- 対象repositoryのURLまたはpath、branch。
- userが使いたいQt version、OS、compiler。指定が無い場合はprojectの指定を正とする。
- 既存の環境構築資料（README、Dockerfile、CI設定、setup script）。

## 実行手順
1. 変数を初期化し、projectが要求する環境を資料から抜き出して`requirements.md`へ書く。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/setup-development-environment"; mkdir -p "$EV"
   SRC=/abs/path/to/repo
   BUILD="$(dirname "$SRC")/build-setup-development-environment"
   export QT_QPA_PLATFORM=offscreen         # 開発PC上の検証。描画を見るstepだけ vnc:port=5901 に替える。hostの画面はuserの許可がある場合だけ
   {
     grep -rn "find_package(Qt" --include=CMakeLists.txt "$SRC" | head
     grep -rn -E "cmake_minimum_required|CMAKE_CXX_STANDARD|qt_standard_project_setup" --include=CMakeLists.txt "$SRC" | head
     grep -rn -E "QT_VERSION|requires\(|CONFIG \+= c\+\+" --include=*.pro --include=.qmake.conf "$SRC" | head
     ls -a "$SRC" | grep -E "CMakePresets.json|conanfile|vcpkg.json|Dockerfile|\.github|\.gitlab-ci.yml|environment-setup"
   } > "$EV/project-requirements-raw.txt"
   ```

   `find_package(Qt6 6.5 REQUIRED COMPONENTS ...)`のversionとcomponent、`.github/workflows/*.yml`や`.gitlab-ci.yml`のQt install手順（`aqt install-qt`、`apt install`、Docker image名）、CMakePresets.jsonの`cacheVariables`を転記する。projectが指定するversionを優先し、理由なく最新版へ上げない。指定が無い場合は、CIが使うversionを採用し、その判断を`decision-log.md`へ書く。
2. 既にあるQtとtoolchainを確認する（`environment/fix-qt-build-environment.md`のstep 1〜2と同じcommand）。要求を満たすQtがあれば、それを使う。無ければinstall計画を`decision-log.md`へ書き、承認を得てからinstallする。

   ```bash
   # 承認を得てから実行する（downloadとinstall）。install先はuserが指定したdirectory
   aqt install-qt linux desktop 6.5.3 gcc_64 -m qtmultimedia -O <install先>
   # aqtinstall 3.3.0で確認: 6.5.3のarchは gcc_64、6.8.3は linux_gcc_64（aqt list-qt linux desktop --arch <version>）
   # 承認を得てから実行する（package install、root権限）
   sudo apt install qt6-base-dev qt6-declarative-dev
   ```

   Qt 5は`aqt install-qt linux desktop 5.15.2 gcc_64`、distroは`qtbase5-dev qtdeclarative5-dev`に読み替える。使うQtのprefixを`QT_PREFIX`として以降のstepで使う。
3. compilerとCMakeの要件を確認する。Qt 6.5以降はC++17、GCC 9以降 / Clang 10以降 / MSVC 2019以降が必要である（https://doc.qt.io/qt-6/supported-platforms.html ）。Qt 5.15はC++11、GCC 5以降で動く。CMakeの最小versionは、使うQtが宣言する値を読む。`QT_PREFIX`の決め方とPATHは`COMMON-QT.md`の「host上のQt tool」に従う（distroのQtでは`qmake6`のようにsuffix付きのことがある）。

   ```bash
   QT_PREFIX=<step 2で決めたQtのprefix>; export PATH="$QT_PREFIX/bin:$PATH"
   QMAKE="$(command -v qmake6 || command -v qmake)"; echo "QMAKE=$QMAKE" > "$EV/tool-versions.txt"
   { gcc --version | head -1; cmake --version | head -1; ninja --version; } >> "$EV/tool-versions.txt"
   QT_LIBDIR=$("$QMAKE" -query QT_INSTALL_LIBS)
   ```

   Qt 6の場合:

   ```bash
   grep -H "QT_SUPPORTED_MIN_CMAKE_VERSION_FOR_USING_QT" "$QT_LIBDIR/cmake/Qt6/Qt6ConfigExtras.cmake" > "$EV/qt-min-cmake.txt"
   ```

   Qt 5の場合:

   ```bash
   grep -h -m1 "requires at least CMake version" "$QT_LIBDIR/cmake/Qt5Core/Qt5CoreConfig.cmake" > "$EV/qt-min-cmake.txt"
   ```

   `qt-min-cmake.txt`が0行なら未判定とし、対象versionのQt documentationの要件を参照してURLを`evidence.md`へ書く。`tool-versions.txt`のCMakeがその値以上であることを`environment.yaml`へ書く。
4. clean状態からconfigureとbuildを行い、logと終了codeを保存する。次の3通りのうち、どれか1つだけを実行する。複数を実行すると`configure.log`が上書きされる。選んだ方法を`decision-log.md`に書く。

   （a） CMake:

   ```bash
   set -o pipefail
   cmake -S "$SRC" -B "$BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Debug -DCMAKE_PREFIX_PATH="$QT_PREFIX" 2>&1 | tee "$EV/configure.log"; echo "$?" > "$EV/configure-exit-code.txt"
   cmake --build "$BUILD" --parallel 2>&1 | tee "$EV/build.log"; echo "$?" > "$EV/build-exit-code.txt"
   ```

   （b） CMakePresets.jsonがある場合。presetの`binaryDir`がuserの既存build directoryと重ならないことを先に確認する:

   ```bash
   set -o pipefail
   cmake --preset <preset名> 2>&1 | tee "$EV/configure.log"; echo "$?" > "$EV/configure-exit-code.txt"
   cmake --build --preset <preset名> 2>&1 | tee "$EV/build.log"; echo "$?" > "$EV/build-exit-code.txt"
   ```

   （c） qmake:

   ```bash
   set -o pipefail
   mkdir -p "$BUILD-qmake" && (cd "$BUILD-qmake" && "$QMAKE" "$SRC/project.pro" CONFIG+=debug) 2>&1 | tee "$EV/configure.log"; echo "$?" > "$EV/configure-exit-code.txt"
   make -C "$BUILD-qmake" -j"$(nproc)" 2>&1 | tee "$EV/build.log"; echo "$?" > "$EV/build-exit-code.txt"
   ```

   `set -o pipefail`により`$?`は`tee`ではなくcmake/make/qmakeの終了codeになる。失敗したら`debugging/investigate-build-failure.md`へ移り、戻ってから続ける。
5. testを実行する。testの数を先に確認する。

   ```bash
   set -o pipefail
   ctest --test-dir "$BUILD" -N | tail -1 > "$EV/ctest-count.txt"          # "Total Tests: N"
   ctest --test-dir "$BUILD" --output-on-failure 2>&1 | tee "$EV/ctest.log"; echo "$?" > "$EV/ctest-exit-code.txt"
   "$BUILD/tests/tst_foo" -o "$EV/tst_foo.xml,junitxml"                    # Qt 5.15 / Qt 6とも junitxml
   ```

   `junitxml`はQt 5.15とQt 6の両方で受け付けられ、Qt 6.10は`xunitxml`をdeprecatedとして扱う。`ctest-count.txt`が`Total Tests: 0`なら「testなし」と記録し、`100% tests passed`をpassの根拠にしない。testがある場合は`ctest.log`の末尾`100% tests passed, 0 tests failed out of N`を`evidence.md`へ写す。失敗したtestは`testing/investigate-test-failures.md`の範囲とし、ここでは件数と名前を記録する。
6. applicationを起動し、runtime依存を確認する。GUI applicationは`timeout`付きで起動し、platform pluginのload行で起動完了を確認する。step 1の`QT_QPA_PLATFORM=offscreen`により`libqoffscreen.so`のload行が出る。画面の見た目を確認する場合は`QT_QPA_PLATFORM=vnc:port=5901`で起動し、userにVNC viewerで確認してもらう。

   ```bash
   set -o pipefail
   APP="$BUILD/<target名>"
   timeout 30s env QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 QT_LOGGING_RULES="qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.plugin.debug=true" "$APP" > "$EV/run.log" 2>&1; echo "$?" > "$EV/run-exit-code.txt"   # 124はtimeoutで打ち切った
   # 起動確認（COMMON-QT.md「plugin loadの判定」）。exit 0=pass、1=fail、2=未判定
   QT_VER="$(qtpaths6 --qt-version 2>/dev/null || qtpaths --qt-version)"
   sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/run.log" "${QT_QPA_PLATFORM%%:*}" "$QT_VER" | tee "$EV/plugin-load-check.txt"
   timeout 30s env QML_IMPORT_TRACE=1 "$APP" > "$EV/qml-import.log" 2>&1
   # Qt 6: category qt.qml.import。Qt 5.15: "QQmlImports(" で始まる行
   grep -m20 -E "qt\.qml\.import|QQmlImports\(" "$EV/qml-import.log"
   ldd "$APP" | grep -E "not found|Qt" > "$EV/ldd.txt"
   fc-list | head -3 > "$EV/fonts.txt"
   ```

   `plugin-load-check.txt`が`result=fail`、`run.log`に`module "X" is not installed`、`ldd.txt`に`not found`があれば、不足しているplugin/QML module/libraryを`requirements.md`へ追記する。QMLを使うのにimport traceのgrepが0件なら、QML engineが起動していないため未判定とする。Qt 6で`qt_add_qml_module`を使うprojectは`QML_IMPORT_PATH`、Qt 5は`QML2_IMPORT_PATH`で解決先を指定する。
7. 手順を`$EV/setup-steps.md`（説明）と`$EV/setup-steps.sh`（実行用）へ書く。`setup-steps.sh`は、冒頭で`set -o pipefail`、`SRC`、`QT_PREFIX`、検証用build directory（`$(dirname "$SRC")/build-setup-development-environment-verify`）を定義し、configureからbuildまでを行い、最後のcommandの終了codeで終わるscriptとする。環境変数を引き継がないshellで実行して再現性を確認する。

   ```bash
   env -i HOME="$HOME" PATH=/usr/bin:/bin bash --noprofile --norc "$EV/setup-steps.sh" > "$EV/setup-verify.log" 2>&1
   echo "$?" > "$EV/setup-verify-exit-code.txt"
   ```
8. 既存のREADMEやsetup scriptが実際の手順と食い違う場合、差分を`decision-log.md`へ書き、修正案を提示する。README/scriptの変更はuser承認が必要な変更として扱い、承認を得た範囲だけ適用する。承認が無い場合は、修正案の提示までを成果物とする。
9. 環境構築で失敗した箇所があれば、その原因をCOMMON.mdの5分類（Confirmed root cause / Strong hypothesis / Ruled-out causes / Unknowns / Confidence）で`decision-log.md`へ書く。失敗が無ければ、各分類に「なし」と書く。

## 判定基準
- pass: `configure-exit-code.txt`と`build-exit-code.txt`が0、`ctest-count.txt`が1件以上で`ctest-exit-code.txt`が0（testが無いprojectは`Total Tests: 0`を記録）、`plugin-load-check.txt`が`result=pass`で、QML module不足のerrorが無く、`setup-verify-exit-code.txt`が0であり、原因をCOMMON.mdの5分類で記録している。
- fail: clean shellでの再実行で、手順に書いていない環境変数やpackageが必要になる（`setup-verify-exit-code.txt`が0以外）。
- 未判定: Qt installの承認が得られず、既存のQtでは要求versionを満たせない。またはdisplayもoffscreenも使えず起動確認ができない。この場合はinstall計画または未確認項目を提示して停止する。
- 人が確認する3点:
  - `setup-verify-exit-code.txt`が0であること。`env -i`のclean shellで手順書だけから再現できたことを示す。
  - （PMが確認できる点）`ctest.log`末尾のtest数（`out of N`）とpass・failの数の和が合い、要約1行目に書いたtest数と同じか（0なら「testなし」と記録されているか）。
  - `plugin-load-check.txt`の最後の行が`result=pass`で、`run.log`に`is not installed`が無いこと。

## 証拠
- `<evidence-root>/setup-development-environment/`に次を保存する。
  - `requirements.md`: projectが要求するQt version/module、compiler、CMake、依存library、runtime依存。
  - `tool-versions.txt`、`qt-min-cmake.txt`。
  - `configure.log`、`build.log`、`ctest.log`、`ctest-count.txt`、`run.log`、`plugin-load-check.txt`、`qml-import.log`、`ldd.txt`と、各`*-exit-code.txt`。
  - `setup-steps.md`と`setup-steps.sh`、`setup-verify.log`、`setup-verify-exit-code.txt`。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Qt 6.11.2、offscreen）。
- URLの参照日は2026-10-14。
- `vnc:port=`: 5.15.19 qtbase/src/plugins/platforms/vnc/qvncintegration.cpp:65、6.10.2 同:30。
- Qt 6の最小CMake: 6.10.2 qtbase/cmake/QtConfigExtras.cmake.in:4。6.10.2の値は3.22（qtbase/.cmake.conf:23-25）。Qt 5: 5.15.19 qtbase/mkspecs/features/data/cmake/Qt5BasicConfig.cmake.in:2。
- `junitxml`: 5.15.19 qtbase/src/testlib/qtestcase.cpp:671、6.10.2 同:801。`xunitxml`のdeprecated: 6.10.2 同:803。
- plugin loadの判定（`scripts/check_plugin_load.sh`）: `loaded library`の語順 5.15.19 qtbase/src/corelib/plugin/qlibrary.cpp:587、6.10.2 同:538-540、`Successfully loaded Qt platform plugin` 6.10.2 qtbase/src/gui/kernel/qguiapplication.cpp:1326（6.5.3 同:1264）。手元のQt 6.11.2で`QT_QPA_PLATFORM=offscreen`の`qml`を起動し、`result=pass reason=successfully-loaded qpa=offscreen`を確認した（2026-10-14）。
- `qtpaths --qt-version`: 6.10.2 qtbase/src/tools/qtpaths/qtpaths.cpp:182、5.15.19 qttools/src/qtpaths/qtpaths.cpp:218。
- QML import trace: 6.10.2 qtdeclarative/src/qml/qml/qqmlimport.cpp:41（category `qt.qml.import`）、5.15.19 同:608、:1766、:1818（`QQmlImports(`）。
- `Could not find the Qt platform plugin`: 5.15.19 qtbase/src/gui/kernel/qguiapplication.cpp:1231、6.10.2 同:1322。`module "X" is not installed`: 5.15.19 qtdeclarative/src/qml/qml/qqmlimport.cpp:1591、6.10.2 同:179。

## 終了条件
- 完了: 判定基準のpassを満たす。
- 中断: Qt/toolchainのinstall、README/scriptの変更に承認が得られない。対象repositoryをcloneできない。
- escalation: projectが要求するQt versionが入手できない（EOL、商用限定module）。要求するcompilerと対象OSの組み合わせが成立しない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1〜4時間（Qt本体をsourceからbuildする場合は+1〜4時間）、人の指示と確認 0.5〜2時間、承認待ちの暦日 0〜1日（sudoとpackage installの承認）。downloadの帯域とinstallするQt moduleの数で延びる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=手順書だけで環境を再現できたか（`setup-verify-exit-code.txt`）、2行目=この作業が証明しないこと（他のOS、他の開発者の端末）、3行目=本番との環境差（CIやrelease用buildとの差）、4行目=対象OS・Qt version・compilerの組み合わせ、5行目=新しい開発者が環境を作るのにかかる時間、installやREADME変更の承認待ち、6行目=risk上位3つ、7行目=installやREADME変更を承認するか、判断者と期限、8行目=担当と次の報告日。
- `COMMON.md`の報告8項目。
- `requirements.md`、`setup-steps.md`、`setup-steps.sh`、build/test/run command。
- README/setup scriptとの食い違いと修正案（承認の有無）。
- 未検証の項目（displayが無いためGUI起動未確認、など）。

## 次のPlaybook
- configure/buildが失敗し、原因がproject側 → `debugging/investigate-build-failure.md`。引き継ぐ証拠: `configure.log`、`build.log`。
- 原因が環境側（複数Qt混在、toolchain） → `environment/fix-qt-build-environment.md`。引き継ぐ証拠: `environment.yaml`、`tool-versions.txt`。
- testが失敗する → `testing/investigate-test-failures.md`。引き継ぐ証拠: `ctest.log`。
- targetが別architecture → `environment/setup-cross-compilation.md`。Yocto → `environment/setup-yocto-qt.md`。引き継ぐ証拠: `requirements.md`。
- 手順をCIへ固定する → `deployment/ci-cd-for-qt.md`。引き継ぐ証拠: `setup-steps.sh`。
- 新memberへの説明資料にする → `training/project-onboarding.md`。引き継ぐ証拠: `setup-steps.md`。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
