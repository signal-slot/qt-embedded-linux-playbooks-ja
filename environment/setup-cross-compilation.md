# Qtのcross compile環境を構築する

## 目的
hostとtargetが異なるQt製品を、sysroot・cross toolchain・target Qt・host Qtの組み合わせを固定して再現可能にbuildし、生成物がtarget向けであり、host libraryを誤linkしていないことを検証する。

## 前提条件
- target用のsysroot（libc、EGL/GLES/Vulkan、fontconfig等のheaderとlibrary）とcross compilerがある。Yocto SDKがあればそれで代替できる。
- Qt 6は、targetと同じversionのhost Qt（`QT_HOST_PATH`、`GLOSSARY.md`の「host Qt / target Qt」）が要る。host Qtは少なくともtargetでbuildするmoduleのhost tool（qtdeclarative、qtshadertools）を含むこと。target側のqtdeclarativeは`Qt6ShaderToolsTools`が無くてもerrorにならずShaderTools無しでconfigureされるので、`qt_add_shaders`やQuick Effectsを使うapplicationがtargetでbuildできなくなる。
- target用にbuildされたQt、またはそれをbuildするQt sourceがある。`-prefix`、`-extprefix`、toolchain file、sysrootの意味は`GLOSSARY.md`の「buildと配置」を参照する。
- 実機またはQEMUへdeployして起動できる。実機へのdeploy・flash・接続は承認が必要である。起動確認ができない場合は、`readelf`による静的検証までを行い、未判定として停止・報告する。
- target Qtのbuildは1時間を超える見込みのため、開始前に見積もりを示して承認を得る。install先（`-extprefix`）は自分が書き込めるscratch directory配下にする。`/opt`等のsystem directoryへの書込みは承認を得てから行う。

## 入力
- host OS、target architecture（例: aarch64）、target OS/libc、sysrootとtoolchainの入手元。
- 使うQt version、必要なmodule、QPA（eglfs、wayland、linuxfb）。
- 既存のtoolchain file、`environment-setup-*`、CI設定。

## 実行手順
1. 変数を初期化し、hostとtargetを`environment.yaml`へ記録する。以降のcommandはこの変数を使う。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/setup-cross-compilation"; mkdir -p "$EV"
   WORK="${SCRATCH:?}/setup-cross-compilation"; mkdir -p "$WORK"
   SRC=/abs/path/to/repo                    # 対象applicationのsource
   SYSROOT=/abs/path/to/sysroot
   CROSS=aarch64-linux-gnu-                 # cross compilerのprefix（例）
   QT_HOST=/opt/Qt/6.5.3/gcc_64             # Qt 6: targetと同じversionのhost Qt
   QT_TARGET="$WORK/qt6-aarch64"            # target Qtのhost上のinstall先（Qt 5は例: "$WORK/qt5-aarch64"）
   BT="$WORK/build-setup-cross-compilation" # applicationのbuild directory
   { uname -m; gcc --version | head -1; "${CROSS}gcc" --version | head -1; } > "$EV/toolchain-versions.txt"
   ls "$SYSROOT"/usr/include/EGL > "$EV/sysroot-check.txt" 2>&1
   # libc.so.6の場所はsysrootで違う（oe-coreは${base_libdir}、usrmerge無しなら/lib、Debianは/usr/lib/<triplet>/）
   find "$SYSROOT" -name 'libc.so.6' -exec file -L {} + >> "$EV/sysroot-check.txt"   # "ARM aarch64" 等、target archを確認。0件なら未判定
   ```

   Yocto SDKの場合は`source <SDKのinstall先>/environment-setup-<arch>-poky-linux`の後に`echo $CC $SDKTARGETSYSROOT $OECORE_NATIVE_SYSROOT`を記録する。
2. target Qtを確認する。既にあるなら、そのQtがtarget向けであることを確認する。

   Qt 6の場合（どちらか一方を実行する）:

   ```bash
   file -L "$QT_TARGET"/lib/libQt6Core.so.6 > "$EV/target-qt-check.txt"   # target archであること
   # cross build時にconfigureへ渡したhost Qtのpathが記録される。host向けQtでは空文字列
   grep -H "__qt_platform_initial_qt_host_path " "$QT_TARGET"/lib/cmake/Qt6/Qt6Dependencies.cmake >> "$EV/target-qt-check.txt"
   ```

   Qt 5の場合:

   ```bash
   file -L "$QT_TARGET"/lib/libQt5Core.so.5 > "$EV/target-qt-check.txt"   # target archであること
   <Qt 5のhostprefix>/bin/qmake -query QT_INSTALL_PREFIX QT_INSTALL_LIBS QT_SYSROOT QMAKE_XSPEC >> "$EV/target-qt-check.txt"
   ```

   `file`がhost archを示す、またはQt 6で`__qt_platform_initial_qt_host_path`が空文字列なら、そのQtはcross build用ではない。
3. toolchain fileを用意する。Qt 5用とQt 6用で`CMAKE_FIND_ROOT_PATH`が異なる。`CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY`では、`CMAKE_FIND_ROOT_PATH`に無いprefixのpackageは見つからないため、使うQtのprefixを必ず入れる（CMake 4.3.5で、root pathに無いprefixの`find_package`が失敗し、追加すると成功することを確認した）。

   ```cmake
   # "$WORK/toolchain-base.cmake": Qt 6本体のbuildと、Qt 6 applicationのchainload用
   set(CMAKE_SYSTEM_NAME Linux)
   set(CMAKE_SYSTEM_PROCESSOR aarch64)
   set(CMAKE_SYSROOT /abs/path/to/sysroot)
   set(CMAKE_C_COMPILER aarch64-linux-gnu-gcc)
   set(CMAKE_CXX_COMPILER aarch64-linux-gnu-g++)
   set(CMAKE_FIND_ROOT_PATH ${CMAKE_SYSROOT})
   set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
   set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
   set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
   set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)
   set(ENV{PKG_CONFIG_SYSROOT_DIR} ${CMAKE_SYSROOT})
   set(ENV{PKG_CONFIG_LIBDIR} ${CMAKE_SYSROOT}/usr/lib/pkgconfig:${CMAKE_SYSROOT}/usr/share/pkgconfig)
   ```

   ```cmake
   # "$WORK/toolchain-qt5.cmake": Qt 5 applicationのCMake build用。上と同じ内容で、CMAKE_FIND_ROOT_PATHだけ次にする
   set(CMAKE_FIND_ROOT_PATH ${CMAKE_SYSROOT} /abs/path/to/qt5-aarch64)   # Qt 5 target Qtのprefix
   ```

   Qt 6 applicationでは、target Qtの`qt.toolchain.cmake`が自分のprefixを`CMAKE_FIND_ROOT_PATH`の先頭に足すため、`toolchain-base.cmake`にQtのprefixを書かない。Qt 6本体をこのtoolchainでbuildすると、その`qt.toolchain.cmake`は同じfileをchainloadする（`init_original_toolchain_file`）ため、toolchain fileは移動しないpathに置く。`CMAKE_FIND_ROOT_PATH_MODE_PROGRAM`だけ`NEVER`にし、hostのtoolを探せるようにする。作ったfileを`$EV/`へcopyする。
4. target Qtが無い場合は、sysrootに対してQtをconfigureする。configure出力の`Build options`と`Qt Gui`のEGL/OpenGL ES欄を`$EV/configure-summary.txt`へ保存する。
   - Qt 6: cross buildにはtoolchain fileが必須である。`-sysroot`は6.10では「The -sysroot option is deprecated and no longer has any effect」というwarningだけを出す。`-xplatform`と`-device-option`はqmake用の変数（`QT_QMAKE_TARGET_MKSPEC`、`QT_QMAKE_DEVICE_OPTIONS`）に写されるだけで、compilerもsysrootも決めない。toolchain fileを渡さないと`CMAKE_CROSSCOMPILING`が偽のまま、host向けのQtがerror無しでbuildされる。

     ```bash
     set -o pipefail
     QT6SRC=/abs/path/to/qt6-src; QT6BUILD="$WORK/build-qt6-target"; mkdir -p "$QT6BUILD"
     (cd "$QT6BUILD" && "$QT6SRC/configure" -release -opengl es2 -nomake examples -nomake tests \
       -qt-host-path "$QT_HOST" -prefix /usr/local/qt6 -extprefix "$QT_TARGET" \
       -submodules qtbase,qtshadertools,qtdeclarative \
       -- -DCMAKE_TOOLCHAIN_FILE="$WORK/toolchain-base.cmake") 2>&1 | tee "$EV/configure.log"
     echo "$?" > "$EV/configure-exit-code.txt"
     grep -E "^CMAKE_TOOLCHAIN_FILE" "$QT6BUILD/CMakeCache.txt" >> "$EV/configure-summary.txt"
     cmake --build "$QT6BUILD" --parallel 2>&1 | tee "$EV/qt-build.log"; echo "$?" > "$EV/qt-build-exit-code.txt"
     file -L "$QT6BUILD"/qtbase/lib/libQt6Core.so.6 >> "$EV/configure-summary.txt"   # target archでなければ中止
     cmake --install "$QT6BUILD" 2>&1 | tee "$EV/qt-install.log"
     ```

     qmakeでもapplicationをbuildする場合だけ、`-xplatform linux-aarch64-gnu-g++`を加えてqmake用mkspecを指定する。
   - Qt 5: `-sysroot`と`-device-option CROSS_COMPILE=`はQt 5専用である。

     ```bash
     set -o pipefail
     QT5SRC=/abs/path/to/qt5-src; QT5BUILD="$WORK/build-qt5-target"; mkdir -p "$QT5BUILD"
     (cd "$QT5BUILD" && "$QT5SRC/configure" -release -opengl es2 -nomake examples -nomake tests -opensource -confirm-license \
       -xplatform linux-aarch64-gnu-g++ -device-option CROSS_COMPILE="$CROSS" \
       -sysroot "$SYSROOT" -prefix /usr/local/qt5 -extprefix "$WORK/qt5-aarch64" -hostprefix "$WORK/qt5-aarch64-host") 2>&1 | tee "$EV/configure.log"
     echo "$?" > "$EV/configure-exit-code.txt"
     make -C "$QT5BUILD" -j"$(nproc)" 2>&1 | tee "$EV/qt-build.log"; echo "$?" > "$EV/qt-build-exit-code.txt"
     make -C "$QT5BUILD" install 2>&1 | tee "$EV/qt-install.log"
     ```

     board固有のmkspecがある場合は`-xplatform`の代わりに`-device <name>`（`qtbase/mkspecs/devices/`にある名前）を使う。`-device`と`-xplatform`を併記してはいけない。Qt 5のconfigureは`-device`で決めたmkspecを`-xplatform`で黙って上書きするので、device mkspecのvendorのinclude/lib、`EGLFS_DEVICE_INTEGRATION`、compiler flagが捨てられ、eglfsのdevice integrationが作られなくてもerrorにならない。

   Qt 6でhost Qtとtarget Qtのversionが合わない場合、host Qtのpackage version検査で不一致となり、`... was requested but an incompatible version was found: <version>`というwarningの後に`find_package`が失敗してconfigureが止まる。`QT_NO_PACKAGE_VERSION_CHECK=TRUE`で検査を外せるが、Qt自身が「There is no guarantee the build will succeed」と警告するため使わず、versionを揃える。`You need to set QT_HOST_PATH to cross compile Qt.`は、cross build中に`QT_HOST_PATH`が既存のdirectoryを指していない場合だけ出る。
5. applicationをcross buildする。compile commandとverboseのlink行をstep 6の検査に使う。次の4通りのうち、どれか1つだけを実行する。複数を実行すると`app-configure.log`が上書きされ、exit codeは最後のものだけが残る。選んだ方法を`decision-log.md`に書く。

   （a） Qt 6、`qt-cmake`（`qt.toolchain.cmake`を渡す）:

   ```bash
   set -o pipefail
   "$QT_TARGET/bin/qt-cmake" -S "$SRC" -B "$BT" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_EXPORT_COMPILE_COMMANDS=ON 2>&1 | tee "$EV/app-configure.log"; echo "$?" > "$EV/app-configure-exit-code.txt"
   cmake --build "$BT" --verbose 2>&1 | tee "$EV/app-build.log"; echo "$?" > "$EV/app-build-exit-code.txt"
   ```

   （b） Qt 6、`cmake`を直接使う:

   ```bash
   set -o pipefail
   cmake -S "$SRC" -B "$BT" -G Ninja -DCMAKE_TOOLCHAIN_FILE="$QT_TARGET/lib/cmake/Qt6/qt.toolchain.cmake" \
     -DQT_CHAINLOAD_TOOLCHAIN_FILE="$WORK/toolchain-base.cmake" -DCMAKE_EXPORT_COMPILE_COMMANDS=ON 2>&1 | tee "$EV/app-configure.log"; echo "$?" > "$EV/app-configure-exit-code.txt"
   cmake --build "$BT" --verbose 2>&1 | tee "$EV/app-build.log"; echo "$?" > "$EV/app-build-exit-code.txt"
   ```

   （c） Qt 5、CMake（Qt 5用のtoolchain fileと`CMAKE_PREFIX_PATH`）:

   ```bash
   set -o pipefail
   cmake -S "$SRC" -B "$BT" -G Ninja -DCMAKE_TOOLCHAIN_FILE="$WORK/toolchain-qt5.cmake" \
     -DCMAKE_PREFIX_PATH="$WORK/qt5-aarch64" -DCMAKE_EXPORT_COMPILE_COMMANDS=ON 2>&1 | tee "$EV/app-configure.log"; echo "$?" > "$EV/app-configure-exit-code.txt"
   cmake --build "$BT" --verbose 2>&1 | tee "$EV/app-build.log"; echo "$?" > "$EV/app-build-exit-code.txt"
   ```

   （d） Qt 5、qmake:

   ```bash
   set -o pipefail
   mkdir -p "$BT-qmake" && (cd "$BT-qmake" && "$WORK/qt5-aarch64-host/bin/qmake" "$SRC/project.pro") 2>&1 | tee "$EV/app-configure.log"; echo "$?" > "$EV/app-configure-exit-code.txt"
   make -C "$BT-qmake" -j"$(nproc)" 2>&1 | tee "$EV/app-build.log"; echo "$?" > "$EV/app-build-exit-code.txt"
   ```

   （d）ではcompile DBが無いので、step 6の`include-dirs.txt`は`app-build.log`の`-I`/`-isystem`から取る。

   Yocto SDKでは`source environment-setup-*`後に`cmake`（SDKのwrapperが`OEToolchainConfig.cmake`を渡す）または`qt-cmake`（meta-qt6のSDK）を使う。
6. 生成物を静的に検証する。host pathの混入は、compile commandのinclude pathとverboseのlink行を対象に判定する。

   build treeのbinaryは、build RPATHにhostの`$QT_TARGET/lib`を持つ（`GLOSSARY.md`の「RPATH / RUNPATH / `$ORIGIN`」）ため、`^$QT_TARGET`を除外する下の検査では混入を検出できない。検査と転送は`DESTDIR`でinstall（stage）した後のbinaryに対して行う。QML moduleを持つapplicationは、CMakeLists.txtに`qt_generate_deploy_qml_app_script(TARGET app OUTPUT_SCRIPT s NO_UNSUPPORTED_PLATFORM_ERROR DEPLOY_USER_QML_MODULES_ON_UNSUPPORTED_PLATFORM)`と`install(SCRIPT ${s})`を置くと、userのQML moduleだけがstageへ入る（Qt 6.5以降。optionが無いとcross buildではconfigureが止まる）。Qt本体はtarget image側が持つ。

   ```bash
   set -o pipefail
   STAGE="$WORK/stage"; rm -rf "$STAGE"; DESTDIR="$STAGE" cmake --install "$BT" --prefix /opt/app 2>&1 | tee "$EV/install.log"
   APPBIN="$STAGE/opt/app/bin/<target名>"   # install(TARGETS ... RUNTIME DESTINATION bin) の場合。実際の配置は install.log で確認する
   { file "$APPBIN"; readelf -h "$APPBIN" | grep -E "Class|Machine"; readelf -d "$APPBIN" | grep -E "NEEDED|RPATH|RUNPATH"; } > "$EV/readelf.txt"
   readelf -d "$APPBIN" | grep -E "R(UN)?PATH" | grep -E "$QT_HOST|/usr/lib/x86_64|/usr/lib64" && echo "HOST PATH LEAK: RUNPATH" >> "$EV/readelf.txt"
   # include path。-isystem は次のtokenと結合してから判定する
   jq -r '.[] | (.command // (.arguments|join(" ")))' "$BT/compile_commands.json" | tr ' ' '\n' \
     | awk '(prev=="-isystem"||prev=="-I"){print $0} /^-I./{print substr($0,3)} {prev=$0}' | sort -u > "$EV/include-dirs.txt"
   # link行の -L と、絶対pathで渡された .so
   { grep -oE -- '-L[^ ]+' "$EV/app-build.log" | cut -c3-; grep -oE ' /[^ ]+\.so[.0-9]*' "$EV/app-build.log" | sed 's/^ //'; } | sort -u > "$EV/lib-paths.txt"
   test -s "$EV/include-dirs.txt" && test -s "$EV/lib-paths.txt" || echo "未判定: compile/link行を取れない"
   cat "$EV/include-dirs.txt" "$EV/lib-paths.txt" | grep -v -e "^$SYSROOT" -e "^$QT_TARGET" -e "^$SRC" -e "^$BT" > "$EV/host-path-candidates.txt"
   ```

   `include-dirs.txt`か`lib-paths.txt`が0件の場合は、host pathが無いとは判定せず未判定とする。`host-path-candidates.txt`の各行について、hostのQt（`$QT_HOST`）やhostの`/usr/include`、`/usr/lib`を指していれば混入として`decision-log.md`に書き、toolchain fileの`CMAKE_FIND_ROOT_PATH_MODE_*`と`CMAKE_PREFIX_PATH`を見直す。Qt 6の`$QT_HOST`配下のtool（moc等）の実行pathは混入ではない。`NEEDED`に出るlibraryがsysrootまたはtarget Qtに存在することを`find "$SYSROOT" "$QT_TARGET" -name '<lib名>'`で確認する。
7. deployして起動する。scpとsshでの実機操作は、承認を得てから実行する。target上のQtのpathと`qt.conf`またはRPATHが一致していることを確認する。target上の`timeout`の実装、`ldd`の有無、`scp -O`の要否、rootfsが書き込めるかは、`COMMON-QT.md`の「target上の道具」に従って先に`environment.yaml`へ記録する。このPlaybook固有の差分は次の2つである。
   - rootfsがread-onlyなら、`DEST=/tmp/app`のようにtmpfsへ置いて起動確認までを行う。`/opt/app`への恒久配置はimage更新（`embedded/yocto-qt-integration.md`）かupdate機構で行い、このPlaybookでは行わない。
   - `$EV`の証拠はhost側で取る（下のcommandはtargetの出力をhostの`$EV`へredirectする）ので、target上に`$EV`は作らない。

   ```bash
   set -o pipefail
   # 承認を得てから実行する。build treeのbinaryではなくstageのtreeを送る
   DEST=/opt/app                       # read-only rootfsなら /tmp/app
   ssh <target> "mkdir -p $DEST"
   scp -r "$STAGE/opt/app/." <target>:"$DEST"/   # sftp-serverが無いtargetでは scp -O -r（COMMON-QT.md「target上の道具」）
   ssh <target> "ldd $DEST/bin/<target名> | grep -E 'not found|Qt'" > "$EV/target-ldd.txt"   # lddが無ければ COMMON.mdの代替
   ssh <target> "timeout 30s env QT_QPA_PLATFORM=eglfs QT_LOGGING_RULES='qt.qpa.plugin.debug=true;qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.egldeviceintegration=true' QT_DEBUG_PLUGINS=1 $DEST/bin/<target名>" > "$EV/target-run.log" 2>&1; echo "exit=$?" > "$EV/target-run.exit"
   # plugin loadの判定（COMMON-QT.md「plugin loadの判定」）。logはhostの$EVにあるのでhostで実行する
   sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/target-run.log" eglfs "<target Qtのversion>" | tee "$EV/plugin-load-check.txt"
   ```

   `target-run.exit`は`exit=124`（busyboxでは143。`COMMON-QT.md`の「target上の道具」で実装を先に記録する）なら30秒間生きていたことを示す。`target-ldd.txt`に`not found`が無く、`plugin-load-check.txt`の最後の行が`result=pass`であることを確認する。scriptはQt 6.4以降では`Successfully loaded Qt platform plugin "eglfs"`を、Qt 5.15とQt 6.0〜6.3では`unloaded`を除いた`loaded library`の行（語順の違いを含む）を見て、`even though it was found`と`Ignoring QPA plugin due to mismatching Qt versions`をfailにする。`result=undetermined`のときは、target imageの`qtlogging.ini`がruleを上書きしていないかを、ssh commandに`QT_LOGGING_DEBUG=1`を足して取り直し、scriptが出す`rule-file:`の行で確認する。`Could not find the Qt platform plugin`が出た場合、またはQPAが起動しない場合は`embedded/eglfs-debugging.md`または`embedded/wayland-debugging.md`へ移る。
8. 手順を`$EV/cross-build-steps.sh`に固定し、`env -i HOME="$HOME" PATH=/usr/bin:/bin bash --noprofile --norc "$EV/cross-build-steps.sh"`で再実行して、step 5のbuildとstep 6の検証が同じ結果になることを確認する。scriptの冒頭で`set -o pipefail`と、step 1の変数をすべて定義する。

## 判定基準
- pass: `readelf.txt`がtarget archを示し、`host-path-candidates.txt`にhostのpathが無く（`include-dirs.txt`と`lib-paths.txt`は1件以上）、`NEEDED`の全てがsysrootまたはtarget Qtに存在し、`cross-build-steps.sh`の再実行で同じ結果になり、target上にdeployして`target-ldd.txt`に`not found`が無く、`plugin-load-check.txt`が`result=pass`である。
- fail: `readelf`または`host-path-candidates.txt`にhost pathがある。Qt 6のtarget Qtが`file`でhost archを示す。target上で`not found`が出るか、`plugin-load-check.txt`が`result=fail`になる。
- 未判定: deployの承認が無く静的検証のみ。またはcompile/link行を取れない。この場合は静的検証の結果をまとめて停止・報告する。未判定は完了ではない。
- 原因の報告: fail・未判定の原因をCOMMON.mdの5分類（Confirmed root cause / Strong hypothesis / Ruled-out causes / Unknowns / Confidence）で`decision-log.md`に記録している。
- 人が確認する3点:
  - `readelf.txt`の`Machine:`がtarget arch（例: `AArch64`）で、`RUNPATH`にhostのpath（`/usr/lib64`、`$QT_HOST`）が無いこと。
  - `host-path-candidates.txt`が空で、かつ`include-dirs.txt`と`lib-paths.txt`が1行以上あること（空同士はpassではない）。
  - （PMが確認できる点）`plugin-load-check.txt`の`result=`の値が要約1行目と同じで、`target-ldd.txt`に`not found`が無いか。実機への転送など承認が要った操作に、`decision-log.md`で承認者と日時があるか。

## 証拠
- `<evidence-root>/setup-cross-compilation/`に次を保存する。
  - `toolchain-versions.txt`、`sysroot-check.txt`、`target-qt-check.txt`。
  - `configure.log`、`configure-exit-code.txt`、`configure-summary.txt`（Qt 6は`config.summary`の写しも）、`qt-build-exit-code.txt`、`app-configure.log`、`app-build.log`、`app-build-exit-code.txt`。
  - `toolchain-base.cmake`、`toolchain-qt5.cmake`（使った場合）、`cross-build-steps.sh`。
  - `readelf.txt`、`include-dirs.txt`、`lib-paths.txt`、`host-path-candidates.txt`、`target-ldd.txt`、`target-run.log`、`plugin-load-check.txt`。
- 必須の共通file: `environment.yaml`（host/target/sysroot/Qt両方、targetの`timeout`実装と`ldd`の有無）、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Qt 6.11.2、offscreen）。
- target qtdeclarativeが`Qt6ShaderToolsTools`をQUIETで探す: 6.10.2 qtdeclarative/CMakeLists.txt:25-39。
- `__qt_platform_initial_qt_host_path`: 6.10.2 qtbase/cmake/QtConfigDependencies.cmake.in:15。
- `qt.toolchain.cmake`がprefixを`CMAKE_FIND_ROOT_PATH`へ足す: 6.10.2 qtbase/cmake/qt.toolchain.cmake.in:125-126。chainload（`init_original_toolchain_file`）: 同:24。
- configure summaryのEGL/OpenGL ES欄: 6.10.2 qtbase/configure.cmake:1305、qtbase/src/gui/configure.cmake:1614。
- `-sysroot`のdeprecation warning: 6.10.2 qtbase/cmake/QtProcessConfigureArgs.cmake:1180-1185。`-xplatform`/`-device-option`の写し先: 6.10.2 qtbase/qt_cmdline.cmake:154、:67。
- Qt 5の`-sysroot`、`-device-option CROSS_COMPILE=`: 5.15.19 qtbase/config_help.txt:114、:116、:186。`-device`と`-xplatform`の併記: 5.15.19 qtbase/configure.pri:509-528（`qtConfOutput_prepareSpec`で`-device`の一致したmkspecを`XSPEC`に入れた後、`-xplatform`が空でなければ`XSPEC = $$xspec`で上書きする。warningもerrorも出ない）。
- host Qtのversion検査: 6.10.2 qtbase/cmake/QtCMakePackageVersionFile.cmake.in:18-22、warning同:56-61、`QT_NO_PACKAGE_VERSION_CHECK`同:14-15、警告文同:36-40。`You need to set QT_HOST_PATH to cross compile Qt.`: 6.10.2 qtbase/cmake/QtBuildHelpers.cmake:362-364。
- `DEPLOY_USER_QML_MODULES_ON_UNSUPPORTED_PLATFORM`: 6.10.2 qtdeclarative/src/qml/Qt6QmlMacros.cmake:5081-5100、6.8.3 同:4677-4697、6.5.3 同:3186-3206。
- `Successfully loaded Qt platform plugin`: 6.10.2 qtbase/src/gui/kernel/qguiapplication.cpp:1326、6.5.3 同:1264。`even though it was found`: 6.10.2 同:1317-1319、5.15.19 同:1226-1228。`Could not find the Qt platform plugin`: 6.10.2 同:1322、5.15.19 同:1231。
- `loaded library`の語順: 5.15.19 qtbase/src/corelib/plugin/qlibrary.cpp:587、6.10.2 同:538-540、`unloaded library` 6.10.2 同:562。判定は`scripts/check_plugin_load.sh`にまとめ、手元のQt 6.11.2のoffscreen（pass）、存在しないQPA（fail）、ruleなし（未判定）と、Qt 5.15の語順を模したlogで確認した（2026-10-14）。
- `Ignoring QPA plugin due to mismatching Qt versions`: 6.10.2 qtbase/src/corelib/plugin/qfactoryloader.cpp:324、6.8.3 同:356。

## 終了条件
- 完了: 判定基準のpassを満たす。
- 中断: sysrootやtoolchainの入手、Qtのbuild、実機へのdeployに承認が無い。target Qtのbuildに必要なsysroot内のlibrary（EGL等）が無く、追加はBSP変更になる。判定基準の未判定に該当した。
- escalation: vendor提供のsysrootとQtのABIが合わない。board固有のmkspecやdevice optionがvendorにしか無い。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜10時間（1時間を超えるtarget Qtのbuildを含む）、人の指示と確認 1〜3時間、承認待ちの暦日 1〜3日（target Qtのbuildと実機操作の承認）。sysrootを既存imageから取れるか、作り直すかで数倍変わる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=target（実機）でQtのprogramが起動したか（`plugin-load-check.txt`の`result=`）、2行目=この作業が証明しないこと（製品applicationの全機能、性能）、3行目=本番との環境差（評価boardか量産機か、sysrootが製品imageと同じか）、4行目=対象のtarget arch・sysroot・Qt versionと、host（開発機）のlibrary混入の有無、5行目=target Qtのbuild時間と実機deployに要る承認、残りの工数、6行目=risk上位3つ、7行目=この構成で開発を進めるか、判断者と期限、8行目=担当と次の報告日。
- `COMMON.md`の報告8項目。
- toolchain設定（toolchain file、configure option、host Qt/target Qtのpathとversion）。
- build/deploy手順（`cross-build-steps.sh`）と静的検証結果。
- 実機検証結果（起動log）、または未検証の理由。

## 次のPlaybook
- target上でQPAが起動しない → `embedded/eglfs-debugging.md`または`embedded/wayland-debugging.md`。引き継ぐ証拠: `target-run.log`。
- 新しいboardで、まずQt windowを出す段階 → `embedded/bring-up-new-board.md`。引き継ぐ証拠: `environment.yaml`、`configure-summary.txt`。
- Yoctoでtarget Qtとsysrootを作る → `environment/setup-yocto-qt.md`。引き継ぐ証拠: 必要module一覧。
- hostの複数Qt混在でhost Qtの解決を誤る → `environment/fix-qt-build-environment.md`。引き継ぐ証拠: `app-configure.log`。
- 製品用に不要moduleを削ったQtを作る → `deployment/build-custom-qt-runtime.md`。SDKとして配る → `deployment/create-qt-sdk.md`。引き継ぐ証拠: configure option、toolchain file。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
