# Qt applicationのdeploymentを自動化する

## 目的
target上で必要なruntime要素を漏れなく列挙し、developer machineに依存せず再現可能に配布できる状態にする。platform plugin、QML import、TLS、font、symbol、署名までを検証対象に含める。

## 前提条件
- release buildのapplicationのsourceとCMake projectがある。配布するinstall treeは手順1で作る。
- Qt 6.5以降のshared Qtでnative build（Linux、Windows、macOS）の場合は、QtのCMake deployment API（`qt_generate_deploy_qml_app_script`、QMLを使わないappは`qt_generate_deploy_app_script`）と`install(SCRIPT)`で、Qt library、plugin、QML module、`qt.conf`までを`cmake --install`で配置する。これが既定の方法である。
- deploy APIの用語は`GLOSSARY.md`（deploy API、`qt.conf`、RUNPATH/`$ORIGIN`、`DESTDIR`）を参照する。Qt 5、static Qt、cross build、Androidでは、deploy APIはQt runtimeを配置しない（根拠R1）。その場合はplatformのdeploy tool（Windows `windeployqt`、macOS `macdeployqt`、Android `androiddeployqt`、Linuxは第三者toolの`linuxdeploy`（`linuxdeploy-plugin-qt`付き）または`linuxdeployqt`）か、手順4と手順6の手作業を代替として使う。このPlaybookで使う`windeployqt`と`macdeployqt`のoptionはQt sourceで確認した（根拠R12）。`androiddeployqt`、`linuxdeploy`、`linuxdeployqt`はこのPlaybookでoptionを指定しないので、使う場合は`--help`の出力を`evidence.md`に保存してから使う。
- clean target（Qtを入れていないVM、container、実機image）へアクセスできる。なければ「未判定」として報告する。container imageのpullはdownloadなので承認を得る。
- 実機へのdeploy、package署名key、production機器への接続は`COMMON.md`の承認対象である。
- `syft`、`grype`を使う場合、installは承認を得てから行う。optionは対象環境で`--help`を実行して確認する。
- Qt tool（`qmlimportscanner`等）とQt prefixは`COMMON-QT.md`の「host上のQt tool」で決めた`QT_PREFIX`を使う。targetで実行するstepは`COMMON-QT.md`の「target上の道具」（`ldd`の代替、`timeout`の実装、read-only rootfs、`scp -O`）に従う。
- 開発PCでの起動は`COMMON.md`の規則に従う。QPAはoffscreenかvncにし、`timeout`を付ける。
- 組込み製品でQtとapplicationをYocto imageで配る場合、app recipe、image、OTA bundle（swupdate/RAUC）、量産firmwareの流れは`embedded/yocto-app-integration-ota.md`で扱う。このPlaybookはその配布物の中身（platform plugin、QML module、TLS、font、symbol）の検証に使い、手順1のdeploy APIと手順14の`syft`は補助にする。

## 入力
- 配布対象のbinary、target OS/arch、配布形式（installer、AppImage、deb/rpm、apk、dmg、firmware image）。
- 対象Qt version（Qt 5.15系かQt 6系か）と、applicationが使うmodule一覧。
- applicationの起動完了を示すlog文言（例: `app: ready`）とversionを出力する方法（例: `--version`）。無い場合はuserに確認する。
- developer machineのQt prefix（偶発依存の検出に使う）。
- `deployment/build-custom-qt-runtime.md`を先に実行した場合は、その`runtime-manifest.md`と`environment.yaml`。
- 署名key、SBOM、脆弱性scanの要否。

## 実行手順
0. 証拠の出力先とpathを絶対pathの変数で初期化する。以降のcommandではcwd相対のpathを使わない。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/qt-application-deployment"; mkdir -p "$EV"
   INSTALL=/abs/path/to/install          # 配布するinstall tree
   APP="$INSTALL/bin/app"
   APP_SRC=/abs/path/to/app-source
   QT_DEV="${QT_PREFIX:?}"               # developer machineのQt prefix。COMMON-QT.md「host上のQt tool」で決めた値（例: /home/u/Qt/6.8.3/gcc_64）
   BUILD=/abs/path/to/build-qt-application-deployment   # 新規のbuild directory（COMMON.md）
   READY_MARKER='app: ready'
   export QT_QPA_PLATFORM=offscreen     # COMMON.md「証拠の保存」。描画を見るstepだけ vnc:port=5901
   ```
1. install treeを作る。Qt 6.5以降のshared Qtでnative buildなら、CMakeLists.txtにdeploy scriptを置き、`cmake --install`だけでtreeを作る。CMakeLists.txtの変更はuserの依頼範囲で行い、diffを成果物に含める。
   ```cmake
   qt_standard_project_setup(REQUIRES 6.5)   # Linuxでは CMAKE_INSTALL_RPATH に $ORIGIN 系を足す（根拠R2）。REQUIRES 6.5 でQTP0001を有効にする（根拠R3）
   install(TARGETS app BUNDLE DESTINATION . RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
   # QMLを使わないappは qt_generate_deploy_app_script。INCLUDE_PLUGINS は Qt 6.10以降のoption（根拠R5）なので、
   # 6.5〜6.9では渡さない（linkしたmoduleのpluginがすべて配置される）。qoffscreen は手順3と手順12、15を
   # 開発PCとcontainerで起動するためのもの。targetのQPA plugin（qeglfs、qwayland等）は別に足す
   set(deploy_plugins "")
   if(Qt6_VERSION VERSION_GREATER_EQUAL 6.10)
       set(deploy_plugins INCLUDE_PLUGINS qoffscreen)
   endif()
   qt_generate_deploy_qml_app_script(TARGET app OUTPUT_SCRIPT deploy_script ${deploy_plugins})
   install(SCRIPT ${deploy_script})
   ```
   ```bash
   set -o pipefail
   cmake -S "$APP_SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$QT_DEV" > "$EV/deploy-configure.log" 2>&1; echo "exit=$?" >> "$EV/deploy-configure.log"
   cmake --build "$BUILD" > "$EV/deploy-build.log" 2>&1; echo "exit=$?" >> "$EV/deploy-build.log"
   cmake --install "$BUILD" --prefix "$INSTALL" > "$EV/deploy-install.log" 2>&1; echo "exit=$?" >> "$EV/deploy-install.log"
   # "Writing <path>/qt.conf" と "Running generic Qt deploy tool on <exe>"（Linux）はQt 6.5〜6.10で同じ文言（根拠R6）
   grep -nE 'Writing .*qt\.conf|Running generic Qt deploy tool|CMake Error' "$EV/deploy-install.log" | tee "$EV/deploy-install-summary.txt"
   QTCONF="$INSTALL/bin/qt.conf"; cat "$QTCONF" | tee "$EV/qt-conf.txt"
   qtconf() { sed -n "s/^$1 *= *//p" "$QTCONF" 2>/dev/null; }
   LIBDIR="$INSTALL/$(qtconf Libraries)"; PLUGDIR="$INSTALL/$(qtconf Plugins)"; QMLDIR="$INSTALL/$(qtconf QmlImports)"
   [ -f "$QTCONF" ] || { LIBDIR="$INSTALL/lib"; PLUGDIR="$INSTALL/plugins"; QMLDIR="$INSTALL/qml"; }   # Qt 5や手作業のlayout
   printf 'LIBDIR=%s\nPLUGDIR=%s\nQMLDIR=%s\n' "$LIBDIR" "$PLUGDIR" "$QMLDIR" | tee "$EV/layout.txt"
   ```
   - deploy scriptは、Linuxではgeneric deploy tool、Windowsでは`windeployqt`、macOSでは`macdeployqt`を内部で呼ぶ。`qt_generate_deploy_qml_app_script`の公式documentation（Qt 6.5、6.10）は、`qt_deploy_runtime_dependencies()`を呼ぶplatformとしてmacOSとWindowsだけを挙げるが、実装はQt 6.5.3からLinux（shared Qt、native build）でも`qt_deploy_qml_imports()`に続けて`qt_deploy_runtime_dependencies(... GENERATE_QT_CONF)`を呼ぶ（根拠R7）。`COMMON.md`の「外部情報の扱い」に従って実装を正とし、対象versionで配置されたことは`deploy-install-summary.txt`の`Running generic Qt deploy tool`と`Writing .*qt.conf`の行、および手順2以降で確かめる。QML moduleと`qt.conf`もここで作られ、配置先はdeveloper machineのQtのinstall layoutに合わせて決まる（根拠R7）。以降の手順は`layout.txt`の`LIBDIR`、`PLUGDIR`、`QMLDIR`を使う。
   - 配置されるplatform pluginはversionで違う。Qt 6.10以降は、Qtのbuildの既定QPA（`<Qt prefix>/modules/Gui.json`の`qpa.platforms`）だけを配置し、他は`INCLUDE_PLUGINS`にfile名のinfix（`qoffscreen`、`qeglfs`、`qwayland`）で足す（根拠R4、R5）。Qt 6.5〜6.9は、linkしたmoduleのplugin targetをすべて配置し、`INCLUDE_PLUGINS`は無い（手順1のsnippetは`Qt6_VERSION`で分岐して、6.9以前では渡さない）。Qt 6.11.2のsystem Qt（既定QPAはxcb）で、`INCLUDE_PLUGINS qoffscreen`を付けない場合は`platforms/`に`libqxcb.so`だけが入り手順3が`Could not find the Qt platform plugin "offscreen"`でabortすること、付けると手順3がpassすることを確認した。
   - `qt_standard_project_setup()`を`REQUIRES 6.5`なしで呼ぶと、`qt_add_qml_module`のresource prefixが旧来の`/`になり、`QQmlApplicationEngine::loadFromModule()`を使うappは`Module "<URI>" contains no type named "<型>"`で画面を作れない（根拠R3。Qt 6.11.2で確認）。手順3の`READY_MARKER`が0件でこの文言が出たら、配布漏れではなくこの設定を疑う。
   - distributionのQtを使うと、Qtのplugin directoryにある第三者のplugin（KDEのimage format plugin等）と、その依存（Qt 6.11.2のsystem Qtでは`libc.so.6`等のsystem libraryまで）も配置対象になる。`file RPATH_SET could not write new RPATH`で止まる場合は`-DQT_DEPLOY_USE_PATCHELF=ON`で再configureする（根拠R8。Qt 6.11.2のsystem Qtで、この設定で通ることを確認した）。配布物には、aqtやQt Online Installer、自前build（`deployment/build-custom-qt-runtime.md`）のようにapplication専用のQt prefixを使う。
   - cross buildでは、deploy scriptはQt runtimeを配置せず、optionが無いと`Support for installing runtime dependencies is not implemented for this target platform`でconfigureが止まる（根拠R1）。user自身のQML moduleだけを配置するには`NO_UNSUPPORTED_PLATFORM_ERROR`と`DEPLOY_USER_QML_MODULES_ON_UNSUPPORTED_PLATFORM`を両方付ける（Qt 6.5以降、根拠R9）。Qt本体はtarget image（Yocto等）が持つ。installは`DESTDIR`付きで行い、host上の`/opt`には書かない。
     ```cmake
     qt_generate_deploy_qml_app_script(TARGET app OUTPUT_SCRIPT deploy_script
         NO_UNSUPPORTED_PLATFORM_ERROR DEPLOY_USER_QML_MODULES_ON_UNSUPPORTED_PLATFORM)
     ```
     ```bash
     STAGE=/abs/path/to/stage; DESTDIR="$STAGE" cmake --install "$BUILD" --prefix /opt/app > "$EV/deploy-install.log" 2>&1; echo "exit=$?" >> "$EV/deploy-install.log"
     INSTALL="$STAGE/opt/app"; APP="$INSTALL/bin/app"
     ```
     cross buildのbinaryはhostの`ldd`で解決できないので、手順2と手順5はtarget上で実行するか、`readelf -d`の`NEEDED`と`RUNPATH`で代える（targetに`ldd`が無いときは`COMMON-QT.md`の「target上の道具」）。build treeのbinary（build RPATHにhostの`$QT_TARGET/lib`を持つ）を直接targetへ送らない。
   - Qt 5とstatic Qtでは`cmake --install "$BUILD" --prefix "$INSTALL"`だけを行い、Qtのruntimeは前提条件のdeploy toolか、手順4と手順6の手作業で配置する。
2. 配布対象の実行fileと、link時の依存を列挙する。`not found`が1行でもあれば依存漏れである。
   ```bash
   set -o pipefail
   ldd "$APP" | sort | tee "$EV/ldd-app.txt"                          # Linux（target上でlddが無ければ COMMON-QT.md「target上の道具」の代替）
   objdump -p "$INSTALL/app.exe" | grep "DLL Name" | tee "$EV/dll-app.txt"   # Windows (MinGW/MSVC binary)
   otool -L "$INSTALL/app.app/Contents/MacOS/app" | tee "$EV/otool-app.txt"  # macOS
   ```
3. platform pluginの選択とloadを検証する。全出力を`plugin-load.log`に保存する。開発PCでは`offscreen`で起動する。配布先で使うplatform plugin（xcb、wayland、eglfs等）のloadは、そのplatformのdisplayを持つclean targetのVMか実機で、同じcommandの`QT_QPA_PLATFORM`を替えて確認する（手順15）。Qt 6.10以降は、手順1のsnippetの`INCLUDE_PLUGINS qoffscreen`が無いと`libqoffscreen.so`が配置されず、ここで起動できない。
   ```bash
   set -o pipefail
   QT_VER=6.10.2   # 配布するQtのversion（手順10のqtcore-build.txt）
   timeout 30s env QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 QT_LOGGING_RULES="qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.plugin.debug=true" \
     QT_QPA_PLATFORM=offscreen "$APP" > "$EV/plugin-load.log" 2>&1; echo "exit=$?" >> "$EV/plugin-load.log"
   sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/plugin-load.log" offscreen "$QT_VER" | tee "$EV/plugin-load-check.txt"; echo "check=$?" >> "$EV/plugin-load-check.txt"
   # clean targetのVM/実機上で（配布先で使う全platformについて、QT_QPA_PLATFORMとscriptの第2引数を替えて繰り返す）
   timeout 30s env QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 QT_LOGGING_RULES="qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.plugin.debug=true" \
     QT_QPA_PLATFORM=wayland "$APP" > "$EV/plugin-load-wayland.log" 2>&1; echo "exit=$?" >> "$EV/plugin-load-wayland.log"
   sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/plugin-load-wayland.log" wayland "$QT_VER" | tee "$EV/plugin-load-check-wayland.txt"
   grep -c -- "$READY_MARKER" "$EV/plugin-load.log"     # 1以上でなければ起動未確認
   # loadしたplugin全体の一覧（手順15の比較用）。語順の違いは"で囲まれたpathだけを取って吸収し、unloaded libraryを除く（根拠R10）
   grep -E '(^|[^n])loaded library' "$EV/plugin-load.log" | grep -oE '"[^"]+"' | tr -d '"' | sort -u > "$EV/plugins-loaded.txt"
   ```
   platform pluginのloadの判定は`scripts/check_plugin_load.sh`の最終行（`result=pass|fail|undetermined`）と`check=`のexit code（0=pass、1=fail、2=未判定）で行う。scriptはQt 6.4以降では`Successfully loaded Qt platform plugin "<QPA>"`だけをpassにし、Qt 5.15とQt 6.0〜6.3では`loaded library`の行とfail文言の不在で判定する（`COMMON-QT.md`の「plugin loadの判定」）。targetで実行した場合は、logをhostへ持ち帰ってscriptを当てるか、scriptをtargetの`$EV`へcopyする（転送は承認対象）。`PLAYBOOKS`はこのPlaybook集のpathである。timeoutのexit code 124（target上のbusyboxでは143。`COMMON-QT.md`の「target上の道具」で実装を先に記録する）は起動成功を意味しない。起動は`READY_MARKER`の件数で判定する。`plugins-loaded.txt`が0行のときは抽出失敗として扱い、passにしない。
4. QML import graphをscanし、配布したQML moduleを検証する。Qt 6で手順1のdeploy scriptを使った場合、scanと配置は`qt_deploy_qml_imports`が行っているので、このstepは配置結果のgateである。Qt 5とdeploy APIを使わない構成では、このscan結果で配布するQML moduleを決める。手動で`import`を追加しているC++ code（`QQmlEngine::addImportPath`、`Loader { source: }`、`Qt.createComponent`）は scan結果に出ないので、grepで補う。
   ```bash
   set -o pipefail
   QML_OUT="$BUILD"   # qt_add_qml_moduleの出力先。QT_QML_OUTPUT_DIRECTORYを設定しているprojectではその値
   # -rootPathはapplicationのQML fileがあるdirectory（複数あれば-rootPathを繰り返す）。test用のQML（QtTestをimportするもの）を含めない
   OWN_URIS="$(grep -rhoE 'qt(6)?_add_qml_module\([^)]*URI[[:space:]]+[A-Za-z0-9_.]+' --include=CMakeLists.txt "$APP_SRC" | sed -E 's/.*URI[[:space:]]+//' | sort -u | paste -sd, -)"
   echo "OWN_URIS=$OWN_URIS" | tee "$EV/own-uris.txt"   # 複数行に分けて書いたqt_add_qml_moduleは拾えないので、CMakeLists.txtを読んで補う
   "$QT_DEV/libexec/qmlimportscanner" -rootPath "$APP_SRC/qml" -importPath "$QT_DEV/qml" -importPath "$QML_OUT" > "$EV/qml-imports.json"   # Qt 6（libexec）
   "$QT_DEV/bin/qmlimportscanner" -rootPath "$APP_SRC/qml" -importPath "$QT_DEV/qml" > "$EV/qml-imports.json"                            # Qt 5（bin）
   grep -rn "addImportPath\|createComponent\|setSource" "$APP_SRC/src" | tee "$EV/dynamic-imports.txt"
   # moduleのentryに "path" が付くのはimport pathで見つかった場合だけ（根拠R11）
   python3 -I - "$EV/qml-imports.json" "$QT_DEV" "$QMLDIR" "$OWN_URIS" <<'EOF' | tee "$EV/qml-modules-check.txt"
   import json, os, sys
   data = json.load(open(sys.argv[1]))
   qt = os.path.realpath(sys.argv[2]); qmldir = sys.argv[3]
   own = {u for u in sys.argv[4].split(",") if u}
   mods = {}
   for e in data:
       if e.get("type") != "module" or not e.get("name"):
           continue
       if e.get("path"):
           mods[e["name"]] = e
       else:
           mods.setdefault(e["name"], e)
   print("modules", len(mods))
   for m, e in sorted(mods.items()):
       p = e.get("path")
       if m in own:
           print("OWN " + m)                  # (c) project自身のmodule。qmldirの有無では判定しない
       elif not p:
           print("UNRESOLVED " + m)           # (a) import pathで見つからない
       elif not e.get("plugin") and str(e.get("prefer", "")).startswith(":/"):
           print("EMBEDDED " + m)             # pluginが無くresourceから読むmodule（例: QML）。fileの配布は不要
       else:
           where = "QT" if os.path.realpath(p).startswith(qt + os.sep) else "OTHER"
           ok = os.path.isfile(os.path.join(qmldir, *m.split("."), "qmldir"))
           print(("OK " if ok else "MISSING ") + where + " " + m)   # (b) 配布対象
   EOF
   ```
   判定は3つに分ける。（a）`UNRESOLVED`は`-importPath`が足りないか、moduleがinstallされていない。importを書いたfileと、moduleを提供するはずのQt moduleかprojectを特定し、`-importPath`を足して再scanする。（b）`OK`と`MISSING`は、Qt prefix配下（`QT`）か他の場所（`OTHER`、build treeや第三者module）で見つかったmoduleで、`MISSING`が配布漏れである。（c）`OWN`はproject自身が`qt_add_qml_module`で定義したURIで、executableに埋め込まれているか、deploy scriptが配置する。`OWN`のmoduleはruntimeの読み込み（下の`QML_IMPORT_TRACE`と手順3の起動）で確認する。`modules 0`のときはscanの失敗として扱い、`-rootPath`と`-importPath`を確認する。Qt 6.11.2のsystem Qtと手順1のdeploy scriptで作ったtreeに対して、このscriptが`QML`を`EMBEDDED`、`QtQuick.Controls`等を`OK QT`と出すことを確認した。
   runtimeの読み込みを補助的に確認する場合は`QML_IMPORT_TRACE=1`を使う。出力の形式がversionで異なり、qml-imports.jsonとは網羅範囲も違うので、gateには使わない。
   ```bash
   # Qt 6: category qt.qml.import。6.11.2で "qt.qml.import: addImportPath: ..." を確認。Qt 5.15: "QQmlImports(<url>)::..." の形（根拠R11）
   timeout 30s env QML_IMPORT_TRACE=1 "$APP" > "$EV/qml-import-trace.log" 2>&1
   grep -cE '^qt\.qml\.import:|QQmlImports\(' "$EV/qml-import-trace.log"
   ```
   Windowsでは`windeployqt --qmldir <qml dir> --release app.exe`がscanと配置を同時に行う。macOSは`macdeployqt app.app -qmldir=<qml dir>`。option名はQt 5.15とQt 6.5〜6.10で同じである（根拠R12）。
5. 配置したQML pluginとQt pluginそれぞれの依存shared libraryと、plugin自身のRUNPATHを確認する。pluginは`ldd "$APP"`の対象に出ないので個別に見る。
   ```bash
   set -o pipefail
   find "$INSTALL" -type f -name "*.so*" > "$EV/so-files.txt"; wc -l < "$EV/so-files.txt"   # 0なら対象なし。passにしない
   # lddのstderr（実行bitの無い.soへの「実行パーミッションがありません」等）は判定を読みにくくするので別fileへ分ける
   while read -r f; do echo "== $f"; ldd "$f" 2>>"$EV/plugin-deps.stderr" | grep -E "not found" ; ldd "$f" 2>/dev/null | grep -F -- "$QT_DEV"; done < "$EV/so-files.txt" | tee "$EV/plugin-deps.txt"
   while read -r f; do printf '%s\t' "$f"; readelf -d "$f" | grep -E "R(UN)?PATH" | tr -s ' ' || echo "(none)"; done < "$EV/so-files.txt" | tee "$EV/runpath.txt"
   ```
   `plugin-deps.txt`の`==`以外の行が、依存漏れ（`not found`）か、developer machineのQt prefixへの偶発依存である。`plugin-deps.stderr`は`not a dynamic executable`（ELFでないfile）の確認にだけ使う。target上で行う場合、`ldd`が無ければ`COMMON-QT.md`の「target上の道具」の`readelf -d`と`ls`で代える。
6. rpath/RUNPATHと`qt.conf`が配布layoutに合っているかを確認する。
   ```bash
   set -o pipefail
   readelf -d "$APP" | grep -E "R(UN)?PATH" | tee "$EV/runpath-app.txt"
   cat "$EV/runpath-app.txt" "$EV/runpath.txt" | grep -E "R(UN)?PATH" | grep -v '\$ORIGIN' | tee "$EV/runpath-non-origin.txt"
   ```
   - `qt_standard_project_setup()`を使うprojectでは、`CMAKE_INSTALL_RPATH`に`$ORIGIN`と`$ORIGIN/<bin→libの相対path>`が既に入る（手順1のcomment）。Qtのpluginは、手順1のdeploy scriptが配置時にRUNPATHを`$ORIGIN/<plugin→libの相対path>`へ書き換える（根拠R13）。この場合は確認だけを行い、`CMAKE_INSTALL_RPATH`を重ねて指定しない。
   - `qt_standard_project_setup()`を使わないprojectとQt 5では、`CMAKE_INSTALL_RPATH`を設定してbuildし直す。
     ```bash
     cmake -S "$APP_SRC" -B "$BUILD" -DCMAKE_INSTALL_RPATH='$ORIGIN/../lib' > "$EV/rpath-configure.log" 2>&1
     ```
   - `patchelf --set-rpath`による後付けの書き換えは、sourceからbuildできない第三者binaryに限る。書き換えたfileと前後の値を`runtime-dependencies.md`に書く。
   - `qt.conf`は、手順1のdeploy scriptが`bin/`に書く（`GENERATE_QT_CONF`）。手で書くのはQt 5とdeploy APIを使わない構成だけで、`[Paths]`の`Prefix`、`Libraries`、`Plugins`、QML import path、`Translations`を配布layoutに合わせる。QML import pathのkeyは、Qt 6が`QmlImports`、Qt 5が`Qml2Imports`である。Qt 6も`Qml2Imports`をfallbackとして読むが、deprecatedである（根拠R14）。
7. Qt WebEngineを使う場合、helper process、resources、localesを配置し、sandboxが有効なまま動くか確認する。
   ```bash
   set -o pipefail
   ls "$INSTALL"/libexec/QtWebEngineProcess "$INSTALL"/resources/qtwebengine_resources*.pak "$INSTALL"/translations/qtwebengine_locales | tee "$EV/webengine-files.txt"
   timeout 60s env QT_LOGGING_RULES="qt.webenginecontext=true" "$APP" > "$EV/webengine.log" 2>&1 &
   sleep 15; ps -o args= -C QtWebEngineProcess | tee "$EV/webengine-ps.txt"; wait
   # "Sandboxing disabled by user." はQt 5.15とQt 6にある。category qt.webenginecontext はQt 6だけ（根拠R15）
   grep -c "Sandboxing disabled by user." "$EV/webengine.log"
   grep -c -- "--no-sandbox" "$EV/webengine-ps.txt"
   ```
   Qt 5/6ともprocessの場所を`QTWEBENGINEPROCESS_PATH`で、sandboxの無効化を`QTWEBENGINE_DISABLE_SANDBOX=1`で変更できる（根拠R15）。`--no-sandbox`と`QTWEBENGINE_DISABLE_SANDBOX`は診断専用で、配布設定にしない。配布でsandboxを無効化する場合は人へ回す。
8. ICU、OpenSSL、証明書storeを確認する。Qt 6はTLS backendを`plugins/tls/`のpluginとしてloadする。Qt 5は`-openssl-linked`か`-openssl-runtime`の構成で異なる。
   ```bash
   set -o pipefail
   ldd "$LIBDIR/libQt6Core.so.6" | grep -i icu | tee "$EV/icu.txt"   # Qt 5は libQt5Core.so.5
   ls "$PLUGDIR/tls/" | tee "$EV/tls-plugins.txt"                  # Qt 6のみ（6.11.2: libqopensslbackend.so, libqcertonlybackend.so）
   ```
   `QSslSocket::supportsSsl()`、`QSslSocket::sslLibraryVersionString()`、`QSslConfiguration::systemCaCertificates().size()`を出力する診断sampleをtargetで実行し、出力を`ssl-check.txt`に保存する。TLSのloggingを足す場合、categoryはQt 6が`qt.tlsbackend.ossl`、Qt 5が`qt.network.ssl`である（根拠R16）。
   ```bash
   timeout 30s env QT_LOGGING_RULES="qt.tlsbackend.ossl=true" /abs/path/to/ssl-check > "$EV/ssl-check.txt" 2>&1   # Qt 6
   timeout 30s env QT_LOGGING_RULES="qt.network.ssl=true" /abs/path/to/ssl-check > "$EV/ssl-check.txt" 2>&1       # Qt 5
   grep -c "QSslSocket: cannot resolve" "$EV/ssl-check.txt"   # Qt 5.15/6で同じ文言（根拠R16）
   ```
   RTCもNTPも無いboot（RTCの電池切れ、network未接続の初回起動）を、target上で1回再現する。時刻が証明書の`notBefore`より前だと、TLS接続は`QSslError::CertificateNotYetValid`（`The certificate is not yet valid`）で失敗する（根拠R21）。systemdの機器では起動時の時刻が1970年ではなく、systemdのbuild時刻か`/var/lib/systemd/timesync/clock`の時刻になる（`man systemd`の「System clock epoch」）ので、実際の起動直後の時刻を先に記録する。時刻の変更は承認対象で、試験後にNTPかRTCで戻す。
   ```bash
   set -o pipefail
   { date -u; timedatectl 2>/dev/null; cat /sys/class/rtc/rtc0/since_epoch 2>/dev/null; } | tee "$EV/boot-time.txt"   # 冷起動直後に取る
   date -u -s '2020-01-01 00:00:00'          # 承認を得てから。値は証明書のnotBeforeより前にする
   timeout 30s /abs/path/to/ssl-check https://<製品が接続するhost> > "$EV/ssl-check-notime.txt" 2>&1; echo "exit=$?" >> "$EV/ssl-check-notime.txt"
   grep -c "The certificate is not yet valid" "$EV/ssl-check-notime.txt"
   ```
   この条件で製品applicationも起動し、TLS接続の失敗がuserに分かる表示になるか、時刻の同期後に再接続するか、時刻表示（`QDateTime`）と時刻に依存する判定（有効期限、log rotation）が破綻しないかを確認し、screenshotを`$EV/screenshot-notime.png`に保存する。`ssl-check`に接続先を取る引数が無い場合は、診断sampleに足す。
9. locale、timezone、fontのfallbackを確認する。Qtがfontconfigなしでbuildされている場合、fontはQtのFreeType font databaseが`QT_QPA_FONTDIR`の場所から探すので、そこにfont fileが必要である（根拠R17）。fontconfigの有無はQPAではなくQtのbuild設定で決まる。
   ```bash
   set -o pipefail
   ldd "$LIBDIR/libQt6Gui.so.6" | grep -c libfontconfig | tee "$EV/fontconfig-linked.txt"   # 0ならfontconfigなしのbuild
   ls /usr/share/zoneinfo | head -3 | tee "$EV/tzdata.txt"
   timeout 30s env LANG=ja_JP.UTF-8 TZ=Asia/Tokyo "$APP" > "$EV/locale-ja.log" 2>&1           # 対象regionごとに起動
   timeout 30s env QT_QPA_FONTDIR=/opt/app/fonts "$APP" > "$EV/fontdir.log" 2>&1               # fontconfigなしのbuildの場合
   # Qt 5.15/6で同じ文言（根拠R17）
   grep -c "QFontDatabase: Cannot find font directory" "$EV/fontdir.log"
   ```
   fontconfig付きのbuildで「日本語が□になる」場合、組込みで原因になるのは次の4つである（経験則）。imageにCJK fontが無い、`sans-serif:lang=ja`が別のfontへ解決される、read-only rootfsでfontconfig cacheを書けず起動のたびにscanする、subset化したfontに必要なglyphが無い。target上で次を実行する（`fc-list`/`fc-match`はYoctoでは`fontconfig-utils` package）。
   ```bash
   set -o pipefail
   fc-list :lang=ja family file | tee "$EV/fc-list-ja.txt"; wc -l < "$EV/fc-list-ja.txt"   # 0なら日本語を表示できるfontがimageに無い
   fc-match 'sans-serif:lang=ja' | tee "$EV/fc-match-ja.txt"           # 製品のfont指定（QMLのfont.family等）でも同じように引く
   fc-match -s 'sans-serif:lang=ja' | head -5 | tee -a "$EV/fc-match-ja.txt"   # fallbackの順
   ls -l /var/cache/fontconfig/ 2>&1 | tee "$EV/fc-cache-dir.txt"; mount | grep -E ' / | /var ' | tee -a "$EV/fc-cache-dir.txt"
   ```
   - Yocto imageでは、font fileのpackage名をbuild hostで`oe-pkgdata-util find-path '/usr/share/fonts/*'`で引き、`runtime-dependencies.md`に書く。
   - oe-coreの`fontcache` classを継承したfont packageは、rootfs生成時に`fc-cache`を実行して`/var/cache/fontconfig`へcacheを置く（根拠R22）。`fc-cache-dir.txt`が空でread-only rootfsの場合は、image生成時のcache作成が失敗していないか（`do_rootfs`のlogの`update_font_cache`）を確認する。
   - subset化したfontを同梱する場合は、配布する文字列の全文字がfontにあるかをhostで確かめる。licenseの条件（OFLの改変版の名前の扱い等）は解釈せず、font名、license file、subsetの有無を`license-check.md`（`deployment/release-readiness.md`）へ渡して人へ回す。
   ```bash
   set -o pipefail
   FONT=/abs/path/to/subset-font.ttf
   fc-query --format '%{charset}\n' "$FONT" > "$EV/font-charset.txt"
   python3 -I - "$EV/font-charset.txt" /abs/path/to/translations/*.ts <<'EOF' | tee "$EV/glyph-missing.txt"
   import sys, re
   ranges = []
   for tok in open(sys.argv[1]).read().split():
       a, _, b = tok.partition("-")
       ranges.append((int(a, 16), int(b or a, 16)))
   def has(c): return any(a <= c <= b for a, b in ranges)
   chars = set()
   for f in sys.argv[2:]:
       txt = re.sub(r"<[^>]*>", "", open(f, encoding="utf-8").read())
       chars |= {ord(ch) for ch in txt if ord(ch) > 0x20}
   miss = sorted(c for c in chars if not has(c))
   print("chars", len(chars), "missing", len(miss))
   for c in miss: print("U+%04X %s" % (c, chr(c)))
   EOF
   ```
   `chars 0`は入力fileの指定誤りとして扱い、passにしない。`.ts`は`lupdate`で作り直してから使う。`qsTr()`/`tr()`で囲んでいない文字列とserverから受け取る文字列は`.ts`に出ないので、代表dataをtext fileにして引数に足す（`<`を含むdataでは除去の正規表現を外す）。開発PC（fontconfig 2.18.3、Noto Sans CJK JP）で、`.ts`に入れた絵文字1文字が`U+1F600`として`missing`に出ることを確認した。
   日本語、絵文字、RTL文字を含む画面を1つ以上開き、screenshotを`$EV/screenshot-<locale>.png`へ保存する。開発PCでは`QT_QPA_PLATFORM=vnc:port=5901`で起動し、userがVNC viewerで確認してscreenshotを渡す（Qt 6.10以降のdeploy scriptで作ったtreeでは、`INCLUDE_PLUGINS`に`qvnc`も足す）。applicationに画面保存の診断option（`QQuickWindow::grabWindow()`、`QWidget::grab()`を使うもの）がある場合はそれを使う。
10. debug/release混在を検出する。Windowsは`d` suffix（`Qt6Cored.dll`、`qwindowsd.dll`）が混ざると起動しない。
   ```bash
   set -o pipefail
   find "$INSTALL" \( -name "Qt6*d.dll" -o -name "Qt5*d.dll" \) | tee "$EV/debug-dlls.txt"
   find "$INSTALL/platforms" "$INSTALL/imageformats" -name "*d.dll" | grep -v "qdirect2d.dll" | tee -a "$EV/debug-dlls.txt"
   ```
   Linux/macOSは、配布するQt Core libraryのbuild文字列を確認する（Qt 5.15/6で同じ形、根拠R18）。
   ```bash
   set -o pipefail
   strings -a "$LIBDIR/libQt6Core.so.6" | grep -E "^Qt 6\.[0-9]+\.[0-9]+ \(" | tee "$EV/qtcore-build.txt"   # "release build" を確認。Qt 5は libQt5Core.so.5 と "^Qt 5\."
   ```
   `config.summary`の`Build type`はdebug/releaseを示さないので使わない。
11. symbolをstripし、crash解析用のsymbolを保存する。strip前のbinaryのBuild IDとsymbol fileの対応を`symbols.md`に書く。
    ```bash
    set -o pipefail
    SYM="$EV/symbols"; mkdir -p "$SYM"
    OBJCOPY="${OBJCOPY:-${CROSS_COMPILE:-}objcopy}"   # cross buildではYocto SDKの$OBJCOPYか${CROSS_COMPILE}objcopy。hostのobjcopyを使わない
    echo "OBJCOPY=$OBJCOPY" | tee "$EV/objcopy.txt"; readelf -h "$APP" | grep -E 'Class|Machine' | tee -a "$EV/objcopy.txt"
    $OBJCOPY --only-keep-debug "$APP" "$SYM/app.debug"
    $OBJCOPY --strip-debug "$APP"
    $OBJCOPY --add-gnu-debuglink="$SYM/app.debug" "$APP"
    { echo "| file | Build ID | symbol file |"; echo "|---|---|---|";
      echo "| $APP | $(readelf -n "$APP" | sed -n 's/.*Build ID: //p') | $SYM/app.debug |"; } | tee "$EV/symbols.md"
    file "$APP" | tee -a "$EV/symbols.md"     # "stripped" ではなく debuglink 付きであることを確認
    ```
    配布する各shared libraryとpluginにも同じ処理を行い、`symbols.md`へ行を足す。Windowsは `.pdb` を、macOSは `dsymutil` の出力を同じversion名で保存する。`$OBJCOPY`は`objcopy.txt`の`Machine`（例: `AArch64`）を扱えるbinutilsにする。Yoctoのenvironment-setupをsourceしたshellでは`$OBJCOPY`が設定済みである。
    Yocto imageで配る製品では、この手作業を行わない。package生成時にdebug情報が`-dbg` packageへ分割済みで、方式は`PACKAGE_DEBUG_SPLIT_STYLE`（既定`debug-with-srcpkg`）で決まる（根拠R23）。releaseごとに、`bitbake -e <app recipe> | grep -E '^PACKAGE_DEBUG_SPLIT_STYLE='`の値と、`tmp/work/<arch>/<recipe>/<version>/packages-split/<recipe>-dbg/`（Qtはqtbase等の各recipeの`-dbg`）を保存し、target上のbinaryの`readelf -n`のBuild IDと`-dbg`内の`.debug` fileのBuild IDの対応を`symbols.md`に書く。保存の流れは`embedded/yocto-app-integration-ota.md`の量産firmwareの手順に従う。
12. read-only filesystemとnon-rootで起動する。containerの中で、install treeをread-onlyでmountし、環境変数を足さずに起動する（headlessのためQPAだけを指定する）。read-only rootfsの実機では、`COMMON-QT.md`の「target上の道具」のrootfsの項に従い、確認は`/tmp`等のtmpfsへ置いて行う。
    ```bash
    set -o pipefail
    docker run --rm --read-only --user 1000 -v "$INSTALL:/opt/app:ro" -e QT_QPA_PLATFORM=offscreen <clean-image> \
      timeout 30s /opt/app/bin/app > "$EV/readonly.log" 2>&1; echo "exit=$?" >> "$EV/readonly.log"
    grep -c -- "$READY_MARKER" "$EV/readonly.log"
    grep -nE "Permission denied|Read-only file system" "$EV/readonly.log" | tee "$EV/readonly-errors.txt"
    # Qt 5.15/6で同じ文言（根拠R19）
    grep -n "QStandardPaths: XDG_RUNTIME_DIR not set" "$EV/readonly.log" | tee -a "$EV/readonly-errors.txt"
    ```
    `XDG_RUNTIME_DIR`や`QML_DISABLE_DISK_CACHE`をここで足すと、検出したいwarningとcache書込みの失敗が隠れる。見つかった問題はtargetのunit fileの環境変数かudev ruleで直し、その設定で再度起動して確認する。実機では`id -nG; ls -l /dev/dri /dev/input`でvideo、input、render groupの所属を確認する。
13. updateの原子性とpackage署名を確認する。installは一時directoryへ展開してから`mv -T`で置き換えるか、A/B partitionを使う。read-only rootfsの組込み製品では`/opt/app`へ直接書けないので、恒久配置はimage更新（`embedded/yocto-qt-integration.md`）かupdate機構（swupdate、RAUC）で行い、このstepはその機構のupdateを途中で止める形で行う（`deployment/release-readiness.md`の手順と同じ機構を使う）。原子性は、update処理を途中でkillしてから起動して確かめる。
    ```bash
    set -o pipefail
    /abs/path/to/update-script /abs/path/to/app-new.tar.gz & UPID=$!
    sleep 1; kill -KILL "$UPID"; wait "$UPID"
    timeout 30s /opt/app/bin/app --version > "$EV/after-kill.log" 2>&1   # 旧version（または新version）の完全な状態で起動すること
    gpg --verify app-1.2.3.tar.gz.sig app-1.2.3.tar.gz 2>&1 | tee "$EV/signature.txt"
    rpm -K app-1.2.3.rpm 2>&1 | tee -a "$EV/signature.txt"
    signtool verify /pa /v app.exe                           # Windows
    codesign --verify --deep --strict --verbose=2 app.app    # macOS
    apksigner verify --print-certs app.apk                   # Android
    ```
    `/opt/app`への書込み、`mount -o remount,rw`、実機でのupdateは承認を得てから行う。killのtimingはupdate処理の長さに合わせ、展開中と置換直前の少なくとも2点で行う（2点は経験則による仮置き。userと合意して`decision-log.md`に書く）。検証がfailした署名で配布しない。署名keyの所在はmaskして記録する。
14. SBOMを生成し、脆弱性をscanする。SBOMは配布するinstall tree（candidate artifactを展開したtree）に対して作る。Yocto imageで配る製品では、image全体のcomponentとQtをsourceからbuildした事実は`syft dir:`では拾いきれないので、`create-spdx` classの出力（`${DEPLOY_DIR_IMAGE}/<image名>.spdx.tar.zst`）とlicense manifest（`deployment/release-readiness.md`の手順11）を一次の証拠にし、`syft`は補助にする（根拠R24）。`create-spdx`はscarthgapの`INHERIT_DISTRO`の既定に入っている。
    ```bash
    syft dir:"$INSTALL" -o spdx-json > "$EV/sbom.spdx.json"          # optionは対象環境で --help を確認
    python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); [print(p.get("name"), p.get("versionInfo")) for p in d.get("packages",[])]' "$EV/sbom.spdx.json" | sort -u > "$EV/sbom-components.txt"
    grype "sbom:$EV/sbom.spdx.json" --fail-on high > "$EV/grype.txt" 2>&1; echo "exit=$?" >> "$EV/grype.txt"
    ```
    `sbom-components.txt`に、Qt（使用module）と`runtime-dependencies.md`の各第三者componentが載っているかを照合し、載っていないものを`sbom-missing.txt`に書く。Qt 6.8以降を自分でbuildする場合、Qt自身のSBOMを`-sbom`で生成できる（根拠R20。install先は`<prefix>/sbom/`。6.11.2の`/usr/lib64/qt6/sbom/*.spdx`で確認）。検出されないcomponentは、手でSBOMへ追加するか、Qt等の生成済みSBOMを合わせる。
15. clean targetへpackageを展開し、手順3〜5と9を再実行する。developer machineで通った結果を流用しない。
    ```bash
    set -o pipefail
    docker run --rm -v "$INSTALL:/opt/app:ro" -e QT_QPA_PLATFORM=offscreen -e QT_DEBUG_PLUGINS=1 <clean-image> \
      timeout 30s /opt/app/bin/app > "$EV/clean-plugin-load.log" 2>&1
    grep -c -- "$READY_MARKER" "$EV/clean-plugin-load.log"
    grep -E '(^|[^n])loaded library' "$EV/clean-plugin-load.log" | grep -oE '"[^"]+"' | tr -d '"' | sed 's#.*/plugins/#plugins/#' | sort -u > "$EV/clean-plugins.txt"
    sed 's#.*/plugins/#plugins/#' "$EV/plugins-loaded.txt" | grep '^plugins/' | sort -u | grep -v '/platforms/' > "$EV/dev-plugins.txt"
    grep -v '/platforms/' "$EV/clean-plugins.txt" | diff "$EV/dev-plugins.txt" - | tee "$EV/clean-vs-dev-plugins.diff"
    ```
    containerには`$INSTALL`だけをmountし、`$QT_DEV`やhostのQt prefixをmountしない。Qt prefixが見えると、配布漏れのlibraryやpluginがそこから解決されて検出できない。displayの無いcontainerではxcbが起動しないので、`offscreen`を使う。Qt 6.10以降で手順1のdeploy scriptを使う場合、`libqoffscreen.so`は`INCLUDE_PLUGINS qoffscreen`を付けたときだけ配置される（手順1）。組込みtargetへは、`COMMON-QT.md`の「target上の道具」（`scp -O`、read-only rootfs、`timeout`の実装）に従って`/tmp`へ置いて実行する。比較するのはplatform plugin以外のplugin一覧とQML module一覧だけである。描画とfontはclean targetの実機かVMで手順9を行う。実機へのdeployはuserの承認を得てから行う。

## 判定基準
- pass: 手順1（Qt 6.5以降のshared Qtでnative build）で、`deploy-install.log`が`exit=0`、`CMake Error`が0件、`qt-conf.txt`が空でない。deploy APIを使えない構成では、使えない理由（Qt 5、static、cross、Android）を`decision-log.md`に書く。
- pass: 手順2と手順5で、`so-files.txt`が1件以上あり、`not found`とdeveloper machineのQt prefixへの解決が0件である。
- pass: 手順3で配布先の全platformについて`READY_MARKER`が1件以上、`plugin-load-check*.txt`の最終行が`result=pass`、`plugins-loaded.txt`が1行以上である。`result=undetermined`は未判定として扱う。
- pass: 手順4の`qml-modules-check.txt`が`modules 1`以上で、`MISSING`と`UNRESOLVED`が0件である。`UNRESOLVED`が残る場合は、moduleごとにimport元と理由（条件付きimport等）を書き、手順3の起動で該当画面を開いて確認した結果がある。
- pass: 手順6の`runpath-non-origin.txt`が0行である（RUNPATH/RPATHが`$ORIGIN`系だけ）。
- pass: 手順7（WebEngineを使う場合）で、`QtWebEngineProcess`が起動しており（`webengine-ps.txt`が1行以上）、`Sandboxing disabled by user.`と`--no-sandbox`がともに0件である。
- pass: 手順8で`ssl-check.txt`の`supportsSsl()`が`true`、`sslLibraryVersionString()`が空でなく、system CA証明書数が1以上、`QSslSocket: cannot resolve`が0件である。時刻を戻した条件（`ssl-check-notime.txt`）で接続失敗の理由が`The certificate is not yet valid`と記録され、製品applicationがhangもcrashもせず、その状態をuserに示すscreenshotがある。`icu.txt`の各行が配布treeかtargetの想定libraryへ解決している。
- pass: 手順9で対象localeごとにscreenshotがあり、fontconfigなしのbuildでは`QFontDatabase: Cannot find font directory`が0件である。fontconfig付きのbuildでは`fc-list-ja.txt`が1行以上、`fc-match-ja.txt`の先頭行が製品の想定fontで、subset fontを同梱する場合は`glyph-missing.txt`が`missing 0`（`chars`が1以上）である。
- pass: 手順10で`debug-dlls.txt`が0行（Windows）、`qtcore-build.txt`に`release build`がある（Linux/macOS）。
- pass: 手順11の`symbols.md`に、配布する全ELF fileのBuild IDとsymbol fileの対応がある。cross buildでは`objcopy.txt`の`OBJCOPY`がtargetのbinutilsで、Yocto製品では`-dbg` packageの保存先と`PACKAGE_DEBUG_SPLIT_STYLE`の値がある。
- pass: 手順12でread-onlyかつnon-rootで`READY_MARKER`が出て、`readonly-errors.txt`が0行、またはwarningごとにtargetでの対処（unit file等）と再確認結果がある。
- pass: 手順13で、2点のkillの後どちらも旧versionか新versionの完全な状態で起動し、署名検証がすべて成功する。
- pass: 手順14で`sbom-missing.txt`が0行（Qtと全第三者componentがSBOMにある）、かつ`grype`がexit code 0、または残る各項目に受容理由と承認者が記録されている。`--fail-on high`の閾値は経験則による仮置きで、組織の脆弱性基準があればそれに替え、userと合意して`decision-log.md`に書く。
- pass: 手順15のclean targetで`READY_MARKER`が出て、`clean-vs-dev-plugins.diff`が0行である。
- fail: 上記のいずれかが満たされない。
- 未判定: clean targetまたは実機へアクセスできない。developer machine上の結果のみを「未検証」として報告する。
- 未判定: `READY_MARKER`が決まらない、またはSBOM toolが使えない。該当gateを「未検証」とする。
- 人が確認する3点:
  - `plugin-load.log`の末尾が`exit=124`（busyboxでは143）で`READY_MARKER`の行が1行以上あり、`plugin-load-check.txt`の最終行が`result=pass`であること。exitだけでは起動成功と読まない。
  - （PMが確認できる点）報告の「未検証のplatform、locale、target条件の一覧」の件数と担当が要約2行目と一致し、`qml-modules-check.txt`に`MISSING`と`UNRESOLVED`の行が無いこと（file内の文字検索で確かめられる）。
  - `clean-vs-dev-plugins.diff`が空で、`runpath-non-origin.txt`が空であること（clean targetで配布treeだけから解決できている）。

## 証拠
- `<evidence-root>/qt-application-deployment/`に保存する。
- `runtime-dependencies.md`: binary、plugin、QML module、font、translation、certificate、helper processの一覧と配置先。
- `deploy-configure.log`、`deploy-build.log`、`deploy-install.log`、`deploy-install-summary.txt`、`qt-conf.txt`、`layout.txt`、`own-uris.txt`（手順1、4）。
- `ldd-app.txt`、`plugin-load.log`、`plugins-loaded.txt`、`qml-imports.json`、`qml-modules-check.txt`、`dynamic-imports.txt`、`so-files.txt`、`plugin-deps.txt`、`runpath.txt`、`runpath-non-origin.txt`。
- `plugin-load-check*.txt`（`scripts/check_plugin_load.sh`の出力）。
- `webengine.log`、`webengine-ps.txt`（WebEngineを使う場合）、`ssl-check.txt`、`boot-time.txt`、`ssl-check-notime.txt`、`icu.txt`、`fontconfig-linked.txt`、`fontdir.log`、`fc-list-ja.txt`、`fc-match-ja.txt`、`fc-cache-dir.txt`、`font-charset.txt`と`glyph-missing.txt`（subset fontを同梱する場合）、screenshot。
- `debug-dlls.txt`、`qtcore-build.txt`、`objcopy.txt`、`symbols.md`、`readonly.log`、`readonly-errors.txt`、`after-kill.log`、`signature.txt`。
- `sbom.spdx.json`、`sbom-components.txt`、`sbom-missing.txt`、`grype.txt`、`clean-plugin-load.log`、`clean-vs-dev-plugins.diff`。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Qt 6.11.2、offscreen、fontconfig 2.18.3）。
- R1 Qt 5、static、cross、Androidでdeploy APIがruntimeを配置しない、`Support for installing runtime dependencies is not implemented for this target platform`: 6.10.2 qtbase/src/corelib/Qt6CoreMacros.cmake:3918-3936、qtdeclarative/src/qml/Qt6QmlMacros.cmake:5068-5110（文言は:5102-5108）。
- R2 `qt_standard_project_setup()`が`CMAKE_INSTALL_RPATH`に`$ORIGIN`と`$ORIGIN/<bin→lib>`を足す: 6.10.2 qtbase/src/corelib/Qt6CoreMacros.cmake:3625、6.5.3 同:2794。
- R3 `REQUIRES`の処理: 6.10.2 qtbase/src/corelib/Qt6CoreMacros.cmake:3577-3583。QTP0001（6.5.0で導入、resource prefix）: 6.10.2 qtdeclarative/src/qml/Qt6QmlMacros.cmake:729、:741-745。`Module "%1" contains no type named "%2"`: 6.10.2 qtdeclarative/src/qml/qml/qqmlcomponent.cpp:1461。
- R4 Qt 6.10以降の既定QPA（`Gui.json`の`qpa.platforms`）だけを配置: 6.10.2 qtbase/src/corelib/Qt6CoreDeploySupport.cmake:278、:343-360、:397-400。Qt 6.5〜6.9でlinkしたmoduleのplugin targetをすべて配置: 6.8.3 qtbase/cmake/QtPublicPluginHelpers.cmake:424-457。
- R5 `INCLUDE_PLUGINS`（since Qt 6.10）: 6.10.2 qtbase/src/corelib/doc/src/cmake/qt_generate_deploy_app_script.qdoc:31、:100-103。転送: 6.10.2 qtbase/src/corelib/Qt6CoreMacros.cmake:3824、qtdeclarative/src/qml/Qt6QmlMacros.cmake:4853、qtbase/src/corelib/Qt6CoreDeploySupport.cmake:442、:480-481。
- R6 `Writing <path>/qt.conf`: 6.10.2 qtbase/src/corelib/Qt6CoreDeploySupport.cmake:92、6.5.3/6.8.3 同:92。`Running generic Qt deploy tool on`: 6.10.2 同:805、6.8.3 同:475、6.5.3 同:421。
- R7 `qt_deploy_qml_imports`と`GENERATE_QT_CONF`: 6.10.2 qtdeclarative/src/qml/Qt6QmlMacros.cmake:5068-5079、6.5.3 同:3173。6.5.3 同:3173-3185は`elseif(UNIX AND NOT APPLE AND NOT ANDROID AND NOT CMAKE_CROSSCOMPILING AND QT6_IS_SHARED_LIBS_BUILD)`の枝で、`qt_deploy_qml_imports`と`qt_deploy_runtime_dependencies(EXECUTABLE ... ADDITIONAL_MODULES ... GENERATE_QT_CONF)`を呼ぶ（v6.5.3のtagのsourceで2026-11-21に再確認）。公式documentation（doc.qt.io/qt-6.5、qt-6.10の`qt_generate_deploy_qml_app_script`）の記述はmacOSとWindowsだけで、実装と食い違う。Qt 6.11.3のsystem Qtで生成されたdeploy scriptが`qt6_deploy_runtime_dependencies`を呼ぶことも確認した（2026-11-21）。配置先のlayout（`QT6_INSTALL_PLUGINS`、`QT6_INSTALL_QML`）: 6.10.2 qtbase/src/corelib/Qt6CoreMacros.cmake:3282-3289。
- R8 `QT_DEPLOY_USE_PATCHELF`: 6.10.2 qtbase/src/corelib/Qt6CoreMacros.cmake:3201。
- R9 `NO_UNSUPPORTED_PLATFORM_ERROR`と`DEPLOY_USER_QML_MODULES_ON_UNSUPPORTED_PLATFORM`: 6.10.2 qtdeclarative/src/qml/Qt6QmlMacros.cmake:5081-5100、6.8.3 同:4677-4697、6.5.3 同:3186-3206。
- R10 `loaded library`: Qt 6.10 `qt.core.library: "<path>" loaded library` 6.10.2 qtbase/src/corelib/plugin/qlibrary.cpp:538-540、6.8.3/6.9.3 同:538-540、6.5.3 同:524-526。Qt 5.15 `loaded library "<path>"` 5.15.19 同:587。`Could not find the Qt platform plugin`: 6.10.2 qtbase/src/gui/kernel/qguiapplication.cpp:1322、5.15.19 同:1231。`unloaded library`: 6.10.2 qtbase/src/corelib/plugin/qlibrary.cpp:562。`Successfully loaded Qt platform plugin`: 6.10.2 qtbase/src/gui/kernel/qguiapplication.cpp:1326、6.5.3 同:1264。`scripts/check_plugin_load.sh`は手元のQt 6.11.2の`qml`で、offscreenで`result=pass`、存在しないQPAで`result=fail`、ruleを付けないlogで`result=undetermined`を返すことを確認した（2026-10-14）。
- R11 qmlimportscannerの`path`: 6.10.2 qtdeclarative/tools/qmlimportscanner/main.cpp:399-409。`qt.qml.import`: 6.10.2 qtdeclarative/src/qml/qml/qqmlimport.cpp:34-47。`QQmlImports(`: 5.15.19 同:608。
- R12 windeployqtの`--qmldir`、`--release`: 5.15.19 qttools/src/windeployqt/main.cpp:353、:389、6.5.3 qtbase/src/tools/windeployqt/main.cpp:353、:394、6.8.3 同:377、:437、6.9.3 同:378、:438、6.10.2 同:378、:434。macdeployqtの`-qmldir=`: 5.15.19 qttools/src/macdeployqt/macdeployqt/main.cpp:138、6.5.3 qtbase/src/tools/macdeployqt/macdeployqt/main.cpp:114、6.8.3 同:118、6.9.3/6.10.2 同:119。
- R13 deploy時のplugin RUNPATH書換え: 6.10.2 qtbase/src/corelib/Qt6CoreDeploySupport.cmake:572-600。
- R14 `QmlImports`と`Qml2Imports`: 6.10.2 qtbase/src/corelib/global/qlibraryinfo.cpp:486、:502-503、:741、6.5.3 同:470、:485-486、5.15.19 同:425。
- R15 `Sandboxing disabled by user.`: 5.15 qtwebengine/src/core/web_engine_context.cpp:635、6.5.3 同:709、6.8.3 同:916、6.9.3 同:833（6.11.2はlibQt6WebEngineCore.so.6のstringsで確認）。`qt.webenginecontext`: 6.5.3 同:127、6.8.3/6.9.3 同:134。`QTWEBENGINEPROCESS_PATH`: 5.15 web_engine_library_info.cpp:162、6.5.3 同:130、6.8.3/6.9.3 同:133。`QTWEBENGINE_DISABLE_SANDBOX`: 5.15 web_engine_context.cpp:515、6.5.3 同:601、6.8.3 同:820、6.9.3 同:741。
- R16 `qt.tlsbackend.ossl`: 6.10 qtbase/src/plugins/tls/openssl/qtlsbackend_openssl.cpp:41。`qt.network.ssl`: 5.15 qtbase/src/network/ssl/qssl.cpp:46。`QSslSocket: cannot resolve`: 6.10 qtbase/src/plugins/tls/openssl/qsslsocket_openssl_symbols.cpp:101、5.15 qtbase/src/network/ssl/qsslsocket_openssl_symbols.cpp:132。
- R17 `QT_QPA_FONTDIR`: 6.10 qtbase/src/gui/text/unix/qgenericunixfontdatabase_p.h:20-28、qplatformfontdatabase.cpp:363。`QFontDatabase: Cannot find font directory`: 6.10 qtbase/src/gui/text/freetype/qfreetypefontdatabase.cpp:37、5.15 qtbase/src/gui/text/qplatformfontdatabase.cpp:301。
- R18 Qt Coreのbuild文字列: 6.10 qtbase/src/corelib/global/qlibraryinfo.cpp:220、5.15 同:356。
- R19 `QStandardPaths: XDG_RUNTIME_DIR not set`: 6.10 qtbase/src/corelib/io/qstandardpaths_unix.cpp:273、5.15 同:262。
- R20 `-sbom`: 6.10 qtbase/config_help.txt:108。
- R21 `QSslError::CertificateNotYetValid`: 6.10.2 qtbase/src/network/ssl/qsslerror.h:36、5.15.19 同:64。`The certificate is not yet valid`: 6.10.2 qtbase/src/network/ssl/qsslerror.cpp:219、5.15.19 同:249。systemdの起動時の時刻はsystemd(1)の「System clock epoch」（手元のman pageで確認、2026-10-14）。
- R22 oe-core（scarthgap）meta/classes-recipe/fontcache.bbclass: `FONTCONFIG_CACHE_DIR ?= "${localstatedir}/cache/fontconfig"`（:18）、rootfs生成時の`postinst_intercept update_font_cache`（:27）、`FONT_EXTRA_RDEPENDS ?= "${MLPREFIX}fontconfig-utils"`（:17）。https://git.openembedded.org/openembedded-core/plain/meta/classes-recipe/fontcache.bbclass?h=scarthgap 、2026-10-14参照。glyphの照合scriptは開発PCのfontconfig 2.18.3の`fc-query --format '%{charset}'`で動作を確認した。
- R23 oe-core（master、2026-10-14参照）meta/conf/bitbake.conf:335 `PACKAGE_DEBUG_SPLIT_STYLE ?= "debug-with-srcpkg"`、方式ごとの分割先 meta/lib/oe/package.py:702-724。
- R24 oe-core（scarthgap）meta/conf/distro/defaultsetup.conf:17 `INHERIT_DISTRO ?= "... create-spdx"`、meta/classes/create-spdx.bbclass（`inherit create-spdx-2.2`）、meta/classes/create-spdx-2.2.bbclass:9 `DEPLOY_DIR_SPDX ??= "${DEPLOY_DIR}/spdx/${SPDX_VERSION}"`、:990 `<image名>.spdx.tar.zst`。

## 終了条件
- 完了: 判定基準のpassをすべて満たし、証拠が保存されている。
- 中断: 署名keyがない、clean targetがない、または実機deployの承認が得られない。
- 中断: 同じdeploy failureに同じ手段で3回失敗した。
- escalation: sandbox無効化、`--no-sandbox`の常用、証明書storeの同梱など、securityに影響する判断が必要な場合は人へ回す。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜10時間、人の指示と確認 2〜4時間（実機での起動確認を含む）、承認待ちの暦日 1〜3日（実機操作と配布物の承認）。配布するtarget platformの数に比例して延びる。

## 成果物
- `COMMON.md`の報告8項目。
- CMakeLists.txtのdeploy script（`install(TARGETS)`、`qt_generate_deploy_*_app_script`、`install(SCRIPT)`）のdiff、package定義。手作業で作った場合は`qt.conf`とrpath設定のdiff。
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論: 開発PCに依存せず配布treeだけで起動できたか（できた／一部／できない）と確度。
  2. この作業が証明しないこと: 確かめたtarget、locale、QPAの外、未検証の条件の件数。
  3. 本番との環境差: 確認に使った機器やcontainerと量産機の差（image、rootfsの書込み可否、時刻設定）。
  4. 影響範囲: 配布漏れ、font、TLSの不具合がapplicationの配布物の更新（OTA）で直るか、Qt runtimeやimageの再buildが要るか。同梱するQt moduleとfontのlicense上の確認事項と確認の段階。
  5. いつといくら: 残る配布漏れの修正工数range、署名や証明書の外部費用の要／不要／未確定。
  6. risk上位3: 例: 特定の機器で起動しない、文字が表示されない、通信が暗号化できない。起きた場合に顧客に起きることで書く。
  7. 決めてほしいこと: 未検証の条件を残して次へ進むか、licenseの確認を法務へ回すか。判断者の役割と期限。
  8. 体制と次の報告日: 担当、承認者、法務への依頼と回答期限、次の報告日（日付）。
- `runtime-dependencies.md`、`symbols.md`、SBOM、脆弱性scanの要約。
- 未検証のplatform、locale、target条件の一覧。

## 次のPlaybook
- 配布packageが完成したら`deployment/release-readiness.md`へ移る。`runtime-dependencies.md`、`sbom.spdx.json`、`sbom-components.txt`、`grype.txt`、署名検証の出力、`symbols.md`を引き継ぐ。
- 配布treeのQtが大きすぎる、または不要pluginが多い場合は`deployment/build-custom-qt-runtime.md`へ戻る。`qml-imports.json`と`plugin-load.log`を引き継ぐ。
- clean targetで起動しない場合は`debugging/investigate-crash.md`または`debugging/investigate-rendering-problem.md`へ移る。`plugin-load.log`と`environment.yaml`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
