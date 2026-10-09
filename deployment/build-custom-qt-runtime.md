# 製品用の最小Qt runtimeをbuildする

## 目的
applicationが使うmodule、plugin、QML import、featureを棚卸しし、必要機能を落とさずに製品向けQt runtimeをconfigure、build、検証する。

## 前提条件
- 対象applicationが既存のQt（full build）で動き、代表workflowが定義されている。
- Qt sourceが対象versionで入手できる（tarball `qt-everywhere-src-<ver>.tar.xz`、または`code.qt.io`のsuperrepo `qt/qt5.git`）。sourceのdownloadは承認を得てから行う。
- 用語（host Qt、`QT_HOST_PATH`、`-prefix`/`-extprefix`、toolchain file、`DESTDIR`）は`GLOSSARY.md`を参照する。
- cross buildの場合、Qt 6ではtargetと同じversionのhost Qtと、target向けのCMake toolchain file（`CMAKE_SYSROOT`とcross compilerを設定したもの）が必要である。host Qtは、targetでbuildするmoduleのhost tool（少なくともqtdeclarativeとqtshadertools）を含む。target側のqtdeclarativeは`QT_HOST_PATH`から`Qt6ShaderToolsTools`を`QUIET`で探すので、host Qtにqtshadertoolsが無いとerrorにならずShaderTools無しでconfigureされ、`qt_add_shaders`やQt Quick Effectsを使うappがtargetでbuildできない（根拠R1）。Qt 5ではcross compilerのprefixとsysrootが必要である。
- cleanなbuild環境（container、VM、または新規sysroot）がある。無い場合は検証を「未判定」とする。
- Qt本体のbuildは1時間を超える見込みが高いので、開始前に見積もりを示して承認を得る（`COMMON.md`の停止条件）。
- 開発PCでの起動は`COMMON.md`の規則に従う。QPAはoffscreenかvncにし、`timeout`を付ける。targetで行うstepは`COMMON-QT.md`の「target上の道具」に従う。

## 入力
- applicationのbinaryまたはinstall tree、使用moduleの一覧。
- target（arch、OS、QPA、GPU）、cross compileのtoolchainとsysroot。
- applicationの起動完了を示すlog文言（例: `app: ready`）。無い場合はuserに確認し、決まるまで起動判定を「未判定」とする。
- sizeや起動時間の目標値があればその値。
- `deployment/qt-application-deployment.md`を先に実行した場合は`qml-imports.json`と`plugin-load.log`。

## 実行手順
0. 以降のstepで使うpathを絶対pathの変数で固定する。stepの間で`cd`に依存しない。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/build-custom-qt-runtime"; mkdir -p "$EV"
   WORK=/abs/path/to/scratch            # 対象repository外の自分が作るdirectory
   SRC="$WORK/qt-src"                   # Qt source（superrepoまたはtarball展開先）
   BUILD="$WORK/qt-build"               # Qtのbuild directory（out-of-source）
   PREFIX=/opt/qt-runtime               # target上のinstall先
   STAGE="$WORK/qt-runtime-stage"       # host上のinstall先（-extprefix）。nativeでもcrossでもここへinstallし、/optへ直接書かない
   APP=/abs/path/to/full-qt/app         # full buildのQtで動くapplication
   APP_SRC=/abs/path/to/app-source
   QTDIR_FULL="${QT_PREFIX:?}"          # 現在使っているfull buildのQt prefix（COMMON-QT.md「host上のQt tool」で決めた値）
   READY_MARKER='app: ready'            # applicationの起動完了log（入力で決めたもの）
   export QT_QPA_PLATFORM=offscreen     # COMMON.md「証拠の保存」。描画を見るstepだけ vnc:port=5901
   ```
1. 使用module、plugin、QML import、featureを棚卸しし、`runtime-manifest.md`に書く。
   ```bash
   set -o pipefail
   ldd "$APP" | grep -oE "libQt[56][A-Za-z0-9]+" | sort -u | tee "$EV/qt-libs.txt"
   timeout 30s env QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 QT_LOGGING_RULES="qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.plugin.debug=true" "$APP" > "$EV/plugin-load.log" 2>&1; echo "exit=$?" >> "$EV/plugin-load.log"
   sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/plugin-load.log" "$QT_QPA_PLATFORM" <full buildのQt version> | tee "$EV/plugin-load-check.txt"   # exit 0=pass、1=fail、2=未判定
   grep -c -- "$READY_MARKER" "$EV/plugin-load.log"   # 1以上でなければ起動未確認。棚卸しを「未判定」にする
   # Qt 6: qmlimportscannerはlibexec（6.11.2で確認）。Qt 5: bin
   APP_BUILD_FULL=/abs/path/to/app-build-full   # full buildのQtでbuildしたapplicationのbuild directory（qt_add_qml_moduleの出力先）
   "$QTDIR_FULL/libexec/qmlimportscanner" -rootPath "$APP_SRC/qml" -importPath "$QTDIR_FULL/qml" -importPath "$APP_BUILD_FULL" > "$EV/qml-imports.json"   # Qt 6
   "$QTDIR_FULL/bin/qmlimportscanner" -rootPath "$APP_SRC/qml" -importPath "$QTDIR_FULL/qml" > "$EV/qml-imports.json"      # Qt 5
   grep -rhoE "Q(Ssl|Sql|Printer|Image(Reader|Writer)|MediaPlayer|WebEngine)[A-Za-z]*" --include=*.cpp --include=*.h "$APP_SRC/src" | sort -u | tee "$EV/feature-classes.txt"
   ```
   timeoutで終了したときのexit code 124（busyboxでは143）は起動成功を意味しない。起動確認は`READY_MARKER`の件数で行う。
   platform pluginのloadの判定は`plugin-load-check.txt`の最終行（`result=pass`）で行う（`scripts/check_plugin_load.sh`、`COMMON-QT.md`の「plugin loadの判定」）。loadされたplugin全体は次で抽出する。`loaded library`の語順は、Qt 5.15〜6.3が`loaded library "<path>"`、Qt 6.4以降が`"<path>" loaded library`で、`unloaded library`を除く。
   ```bash
   grep -E '(^|[^n])loaded library' "$EV/plugin-load.log" | grep -oE '"[^"]+"' | tr -d '"' | sort -u > "$EV/plugins-loaded.txt"
   wc -l < "$EV/plugins-loaded.txt"   # 0なら抽出失敗。passにしない
   ```
   `qml-imports.json`のmoduleのうち、`path`の無いentryは未解決、`path`がQt prefix配下のものがruntimeに残すQML module、project自身のURI（`qt_add_qml_module`のURI）は対象外として`runtime-manifest.md`に分けて書く（判定の詳細は`deployment/qt-application-deployment.md`の手順4。`path`が付くのはimport pathで見つかった場合だけ）。
   image format、TLS、SQL driver、multimedia backend、platform pluginは`plugins-loaded.txt`の`imageformats/`、`tls/`（Qt 6のみ）、`sqldrivers/`、`multimedia/`、`platforms/`で判断する。
   開発PCの`offscreen`での棚卸しには、targetのQPAでだけloadされるpluginが出ない。`generic/`（evdev、tslib、libinputの入力）、`egldeviceintegrations/`（eglfsのdevice integration）、`platforminputcontexts/`（入力method、virtual keyboard）、`platforms/`のtarget用QPA（eglfs、wayland、linuxfb）と、waylandの`wayland-shell-integration/`、`wayland-graphics-integration-client/`は、targetのQPAで同じ棚卸し（`QT_QPA_PLATFORM`をtargetの値にした`plugin-load-target.log`）をもう1回行うまで削除対象にしない。target実機での実行は承認対象で、できない場合はこれらを「残す」として`runtime-manifest.md`に書き、理由を`decision-log.md`に書く。
2. Qt sourceを取得する（downloadは承認を得てから実行する）。
   ```bash
   set -o pipefail
   git clone --branch v6.8.3 https://code.qt.io/qt/qt5.git "$SRC"
   git -C "$SRC" submodule update --init qtbase qtdeclarative qtshadertools qtsvg
   git -C "$SRC" submodule status | tee "$EV/qt-source-commit.txt"
   git -C "$SRC" rev-parse HEAD >> "$EV/qt-source-commit.txt"
   ```
   Qt 6では、手順4のconfigureに`-init-submodules`を足して`-submodules`のmoduleを取得させてもよい（根拠R2）。Qt 5は`--branch v5.15.2`等で同じrepositoryを使い、`git -C "$SRC" submodule update --init qtbase qtdeclarative qtsvg`とする。tarballの場合は`$SRC`へ展開して`ls "$SRC"`でmodule directoryを確認する。
   tag（`v6.8.3`、`v5.15.2`）は例で、製品に入れるruntimeのversionではない。commercial licenseeは、Qt Online InstallerかQt Account（https://account.qt.io/ ）から商用の最新patch releaseのsourceを使う（商用LTSの保守期間とdelayed patchは`GLOSSARY.md`の「LTS」）。OSS userは、同じminorの最新の公開tag（`-lts-lgpl`を含む。`git ls-remote --tags https://code.qt.io/qt/qtbase.git`で確認）か最新minorを選び、選んだtagと理由を`decision-log.md`に書く。手順4のconfigureの`-opensource`はOSS editionを選ぶoption（Qt 5の`config_help.txt`は「Build the Open-Source Edition of Qt」、Qt 6は`qt_cmdline.cmake`で`commercial`を`no`にする。根拠R2）なので、商用sourceでは使わない。
3. 利用可能なfeatureを一覧にし、落とす候補を決める。
   ```bash
   mkdir -p "$BUILD"
   # -list-features はQt 5.15とQt 6の両方にある（根拠R2）
   (cd "$BUILD" && "$SRC/configure" -list-features) > "$EV/features.txt" 2>&1
   wc -l < "$EV/features.txt"   # 0なら一覧取得失敗
   ```
   落とす候補は手順1の棚卸しに無い機能に限り、`excluded-features.md`に理由と影響を書く。
4. configureする。`configure`はbuild directoryをcwdとして動くので、subshellの`cd "$BUILD"`で呼ぶ。
   - Qt 6（native）:
   ```bash
   set -o pipefail
   (cd "$BUILD" && "$SRC/configure" -prefix "$PREFIX" -extprefix "$STAGE" -release -opensource -confirm-license \
     -submodules qtbase,qtdeclarative,qtshadertools,qtsvg \
     -nomake examples -nomake tests \
     -no-feature-sql -no-feature-printsupport -no-feature-testlib -feature-openssl -openssl-runtime \
     -optimize-size -gc-binaries) 2>&1 | tee "$EV/configure.log"
   # feature名とoptionの根拠はR3。-extprefixはnativeでも付け、cmake --installが/optへ書かないようにする
   ```
   `-submodules`は、列挙したrepositoryとその依存だけをbuildする（根拠R3）。列挙していないqtwebengine等は最初から対象外なので、`-skip`と併用しない。`-skip`は、`-submodules`を使わずcheckoutした全repositoryからbuildし、一部だけを除外する場合に使う（例: `-skip qtwebengine,qt3d`）。どちらを使ったかを`excluded-features.md`に書く。
   `-extprefix`の代わりに、configureは`-prefix "$PREFIX"`だけにして手順5で`DESTDIR="$STAGE" cmake --install "$BUILD"`としてもよい。その場合、install先は`$STAGE$PREFIX`になるので、手順6と7の`$STAGE`を`$STAGE$PREFIX`に読み替える。
   - Qt 6（cross）: compilerとsysrootは`--`の後ろの`-DCMAKE_TOOLCHAIN_FILE`で渡す。これが無いとhost compilerでbuildされる。
   ```bash
   set -o pipefail
   (cd "$BUILD" && "$SRC/configure" -prefix "$PREFIX" -extprefix "$STAGE" -qt-host-path /abs/path/to/qt6-host \
     -release -opensource -confirm-license \
     -submodules qtbase,qtdeclarative,qtshadertools,qtsvg -nomake examples -nomake tests \
     -no-feature-sql -no-feature-printsupport -no-feature-testlib -feature-openssl -openssl-runtime \
     -optimize-size -gc-binaries \
     -- -DCMAKE_TOOLCHAIN_FILE=/abs/path/to/aarch64-toolchain.cmake) 2>&1 | tee "$EV/configure.log"
   # Qt 6: -sysroot は "deprecated and no longer has any effect" のwarningだけ、-device はcompilerを切り替えない（根拠R4）
   # QT_HOST_PATH が無いと "You need to set QT_HOST_PATH to cross compile Qt."（根拠R4）
   ```
   Qt 6で`-sysroot`、`-device`、`-device-option CROSS_COMPILE=...`を使わない。Qt 6.5〜6.9も同じで、toolchain fileを必須とする（6.5.3の`-sysroot`はwarningも出さず無視される。根拠R4）。host Qtのversionがtargetと一致しない場合、configureが止まる。errorの全文を`evidence.md`に保存する。
   - Qt 5（cross）: `-device`、`-device-option CROSS_COMPILE`、`-sysroot`はQt 5専用である。
   ```bash
   set -o pipefail
   (cd "$BUILD" && "$SRC/configure" -prefix "$PREFIX" -release -opensource -confirm-license \
     -skip qtwebengine -skip qt3d -nomake examples -nomake tests \
     -no-feature-sql -no-feature-printer -no-feature-testlib -openssl-runtime -optimize-size -gc-binaries \
     -device linux-generic-g++ -device-option CROSS_COMPILE=aarch64-linux-gnu- -sysroot /abs/path/to/sysroot \
     -extprefix "$STAGE" -hostprefix /abs/path/to/qt5-host) 2>&1 | tee "$EV/configure.log"
   # Qt 5.15のoptionとfeature名の根拠はR5
   ```
   configure後、`cp "$BUILD/config.summary" "$EV/"`で保存し、`WARNING:`と`Note:`行をすべて`evidence.md`に書く。featureの依存で有効にできない場合のerror文言はQt 5とQt 6で異なる。
   ```bash
   # Qt 6.5〜6.10: Feature "x": Forcing to "ON" breaks its condition:   Qt 5.15: Feature 'x' was enabled, but the pre-condition '...' failed.（根拠R6）
   grep -nE 'Forcing to "(ON|OFF)" breaks its condition|was enabled, but the pre-condition' "$EV/configure.log"
   ```
5. buildしてinstallする。
   Qt 6（どちらか一方のblockだけを実行する）:
   ```bash
   cmake --build "$BUILD" --parallel 2>&1 | tee "$EV/build.log"; echo "exit=${PIPESTATUS[0]}" | tee "$EV/build-exit.txt"
   cmake --install "$BUILD" 2>&1 | tee "$EV/install.log"   # -extprefixにより $STAGE へ入る
   grep -c -- "Installing: $PREFIX/" "$EV/install.log"   # 1以上なら-extprefixが効いていない。止めて手順4を見直す
   ```
   Qt 5:
   ```bash
   make -C "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build.log"; echo "exit=${PIPESTATUS[0]}" | tee "$EV/build-exit.txt"
   make -C "$BUILD" install 2>&1 | tee "$EV/install.log"
   ```
   targetや`$PREFIX`（`/opt`等のsystem directory）への配置は、`$STAGE`の検証が終わってから承認を得て行う（`COMMON.md`）。
   featureを後から変える方法は、buildの形で異なる。
   - top-level build（superrepoの`configure`でbuildした場合）: `cmake -DFEATURE_<name>=OFF "$BUILD"`でreconfigureし、`cmake --build "$BUILD" --parallel`を実行する。
   - installed Qtに対して1 moduleだけ単独でbuildする場合: `qt-configure-module <module-source-dir> -no-feature-<name>`を、そのmodule用の新しいbuild directoryで実行する（6.11.2の`qt-configure-module`のusageは`<module-source-dir> [options]`）。top-level buildの中では使わない。
6. 生成物のsizeと内容を記録する。
   ```bash
   set -o pipefail
   R="$STAGE"   # native、crossとも。DESTDIRを使った場合は "$STAGE$PREFIX"
   du -sb "$R/lib" "$R/plugins" "$R/qml" | tee "$EV/size.txt"
   ls "$R/plugins/platforms" "$R/plugins/imageformats" | tee "$EV/plugins-installed.txt"
   # build文字列の形はQt 5.15/6で同じ（根拠R7）
   strings -a "$R/lib/libQt6Core.so.6" | grep -E "^Qt 6\.[0-9]+\.[0-9]+ \("   # Qt 5は libQt5Core.so.5 と "^Qt 5\."
   ```
   `strings`の出力に`release build`が含まれることを確認する（6.11.2の実例: `Qt 6.11.2 (x86_64-little_endian-lp64 shared (dynamic) release build; by GCC 16.2.0)`）。`config.summary`の`Build type`はdebug/releaseを示さない（Qt 6には行が無く、Qt 5.15は`$$[QMAKE_SPEC] (arch)`。根拠R7）。full buildの同じ値を並べ、`measurements.csv`に`metric=install_size,unit=bytes`で書く。
7. clean環境でapplicationをこのruntimeに対してbuildし、代表workflowを実行する。full buildの`QT_PLUGIN_PATH`、`QML2_IMPORT_PATH`、`QML_IMPORT_PATH`、`LD_LIBRARY_PATH`を消した環境で行う。
   ```bash
   set -o pipefail
   APP_BUILD="$WORK/app-build-custom"
   env -u QT_PLUGIN_PATH -u QML2_IMPORT_PATH -u QML_IMPORT_PATH -u LD_LIBRARY_PATH \
     cmake -S "$APP_SRC" -B "$APP_BUILD" -G Ninja -DCMAKE_PREFIX_PATH="$STAGE"   # DESTDIRを使った場合は "$STAGE$PREFIX"
   # Qt 6 crossは -DCMAKE_TOOLCHAIN_FILE="$STAGE/lib/cmake/Qt6/qt.toolchain.cmake" -DQT_HOST_PATH=/abs/path/to/qt6-host
   cmake --build "$APP_BUILD" --parallel 2>&1 | tee "$EV/app-build.log"
   timeout 30s env -u QT_PLUGIN_PATH -u QML2_IMPORT_PATH -u LD_LIBRARY_PATH QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 \
     QT_LOGGING_RULES="qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.plugin.debug=true" \
     "$APP_BUILD/app" > "$EV/plugin-load-custom.log" 2>&1; echo "exit=$?" >> "$EV/plugin-load-custom.log"
   grep -c -- "$READY_MARKER" "$EV/plugin-load-custom.log"   # 1以上でなければ起動失敗
   sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/plugin-load-custom.log" "$QT_QPA_PLATFORM" <custom runtimeのQt version> | tee "$EV/plugin-load-check-custom.txt"
   grep -E '(^|[^n])loaded library' "$EV/plugin-load-custom.log" | grep -oE '"[^"]+"' | tr -d '"' | sed 's#.*/plugins/#plugins/#' | sort -u > "$EV/plugins-loaded-custom.txt"
   sed 's#.*/plugins/#plugins/#' "$EV/plugins-loaded.txt" | grep '^plugins/' | sort -u > "$EV/plugins-loaded-full.txt"
   diff "$EV/plugins-loaded-full.txt" "$EV/plugins-loaded-custom.txt" | tee "$EV/plugin-diff.txt"
   ```
   次の文言が出たら、落としたmodule/featureが原因である。
   ```bash
   # 3つの文言はQt 5.15とQt 6.10で同じ（根拠R8）
   grep -nE 'Could not find the Qt platform plugin|is not installed|QSslSocket: cannot resolve|Cannot load library' "$EV/plugin-load-custom.log"
   ```
   開発PCでの起動は`QT_QPA_PLATFORM=offscreen`（手順0でexport済み）で行う。配布先のplatform plugin（xcb、eglfs等）のloadは、clean環境のVMか実機で確認する。実機での実行とruntimeの実機へのdeployは承認を得てから行う。
8. 落としたfeatureごとに影響を確認する。`excluded-features.md`の各項目に、代表workflowでの確認結果を書く。影響が出た項目はconfigureに戻し、手順4から繰り返す。

## 判定基準
- pass: `config.summary`が保存され、`WARNING:`行がすべて説明されている。
- pass: `plugins-loaded-full.txt`が1件以上あり、`plugin-diff.txt`の差分が落とすと決めたpluginだけである。`plugin-load-check.txt`と`plugin-load-check-custom.txt`の最終行が`result=pass`である。`generic/`、`egldeviceintegrations/`、`platforminputcontexts/`等のtarget用pluginを落とした場合は、targetのQPAでの棚卸し（`plugin-load-target.log`）がある。
- pass: 手順7で`READY_MARKER`が1件以上出て、代表workflowがclean環境で完走し、手順7のgrepが0件である。
- pass: 手順6の`strings`出力に`release build`があり、Qt versionが入力どおりである。
- pass: `excluded-features.md`の全項目に理由と確認結果がある。
- pass: sizeと起動時間がfull buildと並べて`measurements.csv`にある。
- fail: 上記のいずれかが満たされない、またはfull buildの環境変数（`QT_PLUGIN_PATH`、`QML2_IMPORT_PATH`、`LD_LIBRARY_PATH`）を残したまま検証した。
- fail: Qt 6のcross buildを`-DCMAKE_TOOLCHAIN_FILE`なしでconfigureした。
- 未判定: clean環境または実機がなく、full Qtが入ったmachineでしか検証できない。「未検証」として報告する。
- 未判定: `READY_MARKER`が決まらず、起動完了を確認できない。
- sizeと起動時間の目標値は入力の値を使う。入力に無い場合は合否に使わず、比較値として記録する。
- 人が確認する3点:
  - `plugin-diff.txt`の`<`行（full buildにだけあるplugin）が、`excluded-features.md`で落とすと決めたものだけであること。
  - `plugin-load-custom.log`に`READY_MARKER`の行があり、末尾の`exit=`が124（busyboxでは143）であること。exitだけでは起動成功と読まない。
  - （PMが確認できる点）`measurements.csv`の`install_size`がfull buildと並んでいて、要約1行目の削減量と一致すること。`excluded-features.md`の各行に、落とした理由と代表workflowでの確認結果があり、空欄が無いこと。

## 証拠
- `<evidence-root>/build-custom-qt-runtime/`に保存する。
- `runtime-manifest.md`、`excluded-features.md`、`features.txt`、`configure.log`、`config.summary`（copy）、`build.log`、`build-exit.txt`、`size.txt`、`plugin-load.log`、`plugin-load-custom.log`、`plugin-load-check.txt`、`plugin-load-check-custom.txt`、`plugin-load-target.log`（targetで棚卸しした場合）、`plugins-loaded-full.txt`、`plugins-loaded-custom.txt`、`plugin-diff.txt`、`qml-imports.json`、`qt-source-commit.txt`。
- 必須の共通file: `environment.yaml`（Qt source commit hashを含む）、`evidence.md`、`measurements.csv`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- R1 target側qtdeclarativeが`Qt6ShaderToolsTools`を`QUIET`で探す: 6.10.2 qtdeclarative/CMakeLists.txt:25-39。
- R2 `-init-submodules`: 6.10 qtbase/config_help.txt:234。`-list-features`: 6.10 qtbase/config_help.txt:61、5.15 config_help.txt:78。`-opensource`: 5.15 config_help.txt:85、6.10.2 qtbase/qt_cmdline.cmake:105（`NAME commercial VALUE no`）。
- R3 `-extprefix`: 6.10.2 qtbase/config_help.txt:18。`-submodules`: 同:220-224。`-skip`: 同:225-227。feature名（Qt 6.10）: qtbase/configure.cmake:1133（printsupport）、:1139（sql）、:1144（testlib）。
- R4 `-sysroot`のwarning: 6.10.2 qtbase/cmake/QtProcessConfigureArgs.cmake:1180-1185、6.8.3 同:1124-1125、6.9.3 同:1156-1157、6.5.3は`-DINPUT_sysroot`として渡すだけ（同:932-935）。`-device`が`QT_QMAKE_TARGET_MKSPEC`だけを設定: 6.10.2 同:1021-1023、6.5.3 同:844-847、6.8.3 同:954-957、6.9.3 同:983-986。`You need to set QT_HOST_PATH to cross compile Qt.`: 6.10.2 qtbase/cmake/QtBuildHelpers.cmake:364、6.8.3/6.9.3 同:351/:358、6.5.3 qtbase/cmake/QtBuild.cmake:573。
- R5 Qt 5.15 configure: config_help.txt:24（-hostprefix）、:116（-device-option）、:186（-sysroot）、:262（-openssl-runtime）。feature名: qtbase/configure.json:1380（sql）、:1385（testlib）、qtbase/src/printsupport/configure.json:52（printer）。
- R6 `Forcing to "ON" breaks its condition`: 6.10.2 qtbase/cmake/QtFeature.cmake:819、6.5.3 同:288、6.8.3 同:331、6.9.3 同:786。`was enabled, but the pre-condition`: 5.15 qtbase/mkspecs/features/qt_configure.prf:1682。
- R7 Qt Coreのbuild文字列: 6.10 qtbase/src/corelib/global/qlibraryinfo.cpp:220、5.15 同:356。Qt 5.15の`Build type`: 5.15.19 qtbase/configure.pri:1367。
- R8 `Could not find the Qt platform plugin`: 6.10 qtbase/src/gui/kernel/qguiapplication.cpp:1322、5.15 同:1231。`module "X" is not installed`: 6.10 qtdeclarative/src/qml/qml/qqmlimport.cpp:179、5.15 同:1591。`QSslSocket: cannot resolve`: 6.10 qtbase/src/plugins/tls/openssl/qsslsocket_openssl_symbols.cpp:101、5.15 qtbase/src/network/ssl/qsslsocket_openssl_symbols.cpp:132。`loaded library`の語順と`unloaded library`、`Successfully loaded Qt platform plugin`: `deployment/qt-application-deployment.md`の根拠R10。判定は`scripts/check_plugin_load.sh`。

## 終了条件
- 完了: 判定基準のpassをすべて満たし、証拠が保存されている。
- 中断: configureが同じerrorで3回止まり、手段を変えても解決しない。
- 中断: host Qtとtarget Qtのversionを一致させられない。
- 中断: Qt本体のbuildの見積もりについて承認が得られない。
- escalation: 商用Qt moduleのlicense範囲、またはsysroot/vendor BSPの非公開情報が必要な場合は人へ相談する。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜10時間（1時間を超えるQt本体のbuildを含む）、人の指示と確認 1〜3時間、承認待ちの暦日 1〜3日（Qt buildと実機操作の承認）。build machineのcore数とbuildするmoduleの数でQt本体のbuild時間が数倍変わる。

## 成果物
- `COMMON.md`の報告8項目。
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論: 必要な機能を落とさずにcustom runtimeを作れたか、落としたmodule/featureと削減量（size、起動時間）。確度。
  2. この作業が証明しないこと: 棚卸しで使わなかった画面や操作、targetのQPAで棚卸しをやり直していないpluginの有無。
  3. 本番との環境差: 開発PCで確かめた範囲とtarget機器の差。
  4. 影響範囲: image再buildの要否、OTAで配れるか、残したmoduleにGPL-onlyのmodule（`GLOSSARY.md`）があるかと確認の段階。
  5. いつといくら: Qtのbuildの時間、再試験の範囲と工数、外部費用の要／不要／未確定。
  6. risk上位3: 例: 落とした機能を後で使う画面が動かない、Qt更新のたびに作り直しが要る。
  7. 決めてほしいこと: 落とすmoduleの確定、licenseの確認を法務へ回すか。判断者の役割と期限。
  8. 体制と次の報告日: 担当、承認者、次の報告日（日付）。
- configure command（Qt 5/6、native/cross）、`runtime-manifest.md`、`excluded-features.md`。
- full buildとのsize/起動時間比較。

## 次のPlaybook
- runtimeをapplication developerへ配る場合は`deployment/create-qt-sdk.md`へ移る。configure command、`config.summary`、`environment.yaml`を引き継ぐ。
- runtimeを配布packageに組み込む場合は`deployment/qt-application-deployment.md`へ移る。`runtime-manifest.md`、`plugin-load-custom.log`、`qml-imports.json`を引き継ぐ。
- Yocto上でQtを構成する場合は`environment/setup-yocto-qt.md`へ移る。`excluded-features.md`を`PACKAGECONFIG`の入力として引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
