# Yocto上のQt開発環境を構築する

## 目的
Yocto製品で、どのlayerからどのversionのQtが来ているかを確定し、Qt入りimageのbuild、Qt付きSDKの生成、SDKでのapplication build、QEMUでのplugin load確認と実機での実行までを再現可能にする。
このPlaybookは環境の「構築」を扱う。既にあるimageでQtが動かない・packageが欠ける原因の「調査」（`bitbake -e`の履歴、`show-appends`、`oe-pkgdata-util`による照合の深掘り）は`embedded/yocto-qt-integration.md`、製品applicationのrecipe化からOTA配布までは`embedded/yocto-app-integration-ota.md`で行う。

## 前提条件
- Yocto build環境（`oe-init-build-env`済みのbuild directory）へaccessできる。無い場合はuserから`conf/bblayers.conf`、`conf/local.conf`、layer一覧を受け取り、確認できる範囲だけ行う。
- bitbakeを実行できるdiskとCPU時間がある（Qt入りimageで100 GB以上。Yocto Project Reference Manualの「System Requirements」はimage一般で90 GB以上としており、100 GBは経験則による仮置き。userと合意して`decision-log.md`に書く）。image buildは1時間を超える見込みのため、開始前に見積もりを示して承認を得る。
- `conf/local.conf`や`conf/bblayers.conf`、BSP layerの変更は、共用build環境ではuserの承認が必要である。自分で作ったbuild directoryでは変更してよい。
- 実機へのflashと実機の操作は承認が必要である。QEMUではdisplay deviceが無いため、eglfsは確認できない。QEMUで確認できるのは`offscreen`でのplugin loadまでであり、eglfsとGPU依存の確認は実機でだけ行う。
- このPlaybookで使うbitbake、`oe-pkgdata-util`、`runqemu`のoptionは、pokyのkirkstoneとscarthgapのsourceで確認した（「根拠」節）。それ以外のrelease（dunfell等）では`--help`の出力を`evidence.md`に保存してから使う。
- `bitbake -e`、`PACKAGECONFIG`、`-qmlplugins`/`-plugins` package、`RRECOMMENDS`/`BAD_RECOMMENDATIONS`の意味は`GLOSSARY.md`の「Yocto」を参照する。

## 入力
- Yocto release、`MACHINE`、`DISTRO`、image recipe名、BSP layerの入手元。
- 使いたいQt version（meta-qt6かmeta-qt5か、商用layerか）。
- Boot to Qt（meta-boot2qt、b2qt image）の場合は、applicationを起動する仕組み（appcontrollerの設定）と、Qtの環境変数（`QT_QPA_PLATFORM`等）がどのfileに置かれているかを記録する。meta-boot2qtとboot2qt-manifestはcode.qt.ioで公開されており（https://code.qt.io/cgit/yocto/meta-boot2qt.git 、https://code.qt.io/cgit/yocto/boot2qt-manifest.git 。`git ls-remote`で確認、2026-10-14）、appcontrollerのrecipeと環境変数の置き場所はそこで照合する。
- QBSP、prebuilt image、商用版だけのlayerの内容の照合は、商用licenseを持つ人へ回し、確認できなかったことを`decision-log.md`に書く。Boot to Qtの利用条件（商用license）の判断は法務へ回す（`GLOSSARY.md`の「商用のみのtool・module」）。
- 対応boardで評価だけを行う場合は、Boot to Qtのprebuilt imageやQBSPを使う選択肢もある（商用license。`GLOSSARY.md`の「Qt Group製品（商用）とその公式page」）。Boot to Qtの既定imageは開発用で、製品にはproduction向けの変更が要る（https://doc.qt.io/Boot2Qt/b2qt-images.html 、2026-10-14参照）。
- 必要なQt module、QPA（eglfs、wayland）、multimedia（GStreamer）の要否。

## 実行手順
1. 変数を初期化し、build構成を記録する。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/setup-yocto-qt"; mkdir -p "$EV"
   WORK="${SCRATCH:?}/setup-yocto-qt"; mkdir -p "$WORK"
   POKY=/abs/path/to/poky; YBUILD=/abs/path/to/build    # 自分が作ったbuild directory、または読むだけの共用build directory
   IMAGE=<image recipe名>
   source "$POKY/oe-init-build-env" "$YBUILD"
   bitbake-layers show-layers 2>&1 | tee "$EV/layers.txt"          # layer名、path、priority
   bitbake -e 2>/dev/null | grep -E '^(MACHINE|DISTRO|DISTRO_FEATURES|TUNE_FEATURES|SDKMACHINE)=' | tee "$EV/globals.txt"
   bitbake -e "$IMAGE" 2>/dev/null | grep -E '^(IMAGE_INSTALL|DEPLOY_DIR_IMAGE|DEPLOY_DIR|SDK_DEPLOY|IMAGE_LINK_NAME)=' | tee "$EV/image-vars.txt"
   ```

   `IMAGE_INSTALL`はimage recipeで設定されることが多いため、大域の`bitbake -e`ではなく`bitbake -e "$IMAGE"`の値を使う。`image-vars.txt`の`IMAGE_INSTALL`と`DEPLOY_DIR_IMAGE`が0件なら、image名の誤りとして止める。`DISTRO_FEATURES`に`opengl`、`wayland`、`x11`、`vulkan`のどれがあるかを`environment.yaml`へ書く。
2. Qt layerとQt recipeの出所を確定する。

   ```bash
   set -o pipefail
   grep -E "meta-qt6|meta-qt5" "$EV/layers.txt"
   grep LAYERSERIES_COMPAT <meta-qt6のpath>/conf/layer.conf      # Yocto releaseとの対応。meta-qt5も同様
   git -C <meta-qt6のpath> log -1 --format='%H %d %cd'             # layerのbranch/commit
   bitbake-layers show-recipes 'qtbase*' 2>/dev/null | tee "$EV/recipes.txt"
   bitbake-layers show-appends qtbase 2>/dev/null | tee -a "$EV/recipes.txt"   # bbappendの有無
   bitbake -e qtbase 2>/dev/null | grep -E '^(PV|FILE|SRC_URI|SRCREV|PACKAGECONFIG|DEPENDS|WORKDIR)=' | tee "$EV/qtbase-vars.txt"
   ```

   `qtbase-vars.txt`が0件ならqtbaseのrecipeが無いため止める。`FILE`がどのlayerのrecipeかで出所（meta-qt6 / meta-qt5 / vendor / custom / commercial）を決める。`SRC_URI`に`code.qt.io`以外のURLやpatch fileがあれば列挙する。meta-qt6はQt versionごとのbranch（例: `6.5`、`6.8`）、meta-qt5はYocto releaseごとのbranchであるため、`LAYERSERIES_COMPAT`がbuild中のYocto releaseを含むことを確認する。

   Qt versionを変える（`migration/qt-version-upgrade.md`、`migration/qt5-to-qt6.md`から来た）場合は、Yocto製品のQt versionはmeta-qt6のbranchで決まるので、次の3つを`decision-log.md`の表にする。branch変更とimage buildは承認を得てから行う。
   - 移行先のmeta-qt6 branchの`conf/layer.conf`の`LAYERSERIES_COMPAT_qt6-layer`に、build中のYocto release（`grep -h LAYERSERIES_CORENAMES <POKY>/meta/conf/layer.conf`）が含まれるか。
   - BSP layerとvendor layer（`layers.txt`の各path）の`LAYERSERIES_COMPAT_*`も同じreleaseを含むか。含まなければQtだけを上げることはできず、BSPの更新が先に要る。
   - BSP layerがQt recipeに`.bbappend`を持つか（`bitbake-layers show-appends`）。持つなら、その`.bbappend`が移行先のrecipe名とversionに合うかをvendorに確認する。

   ```bash
   set -o pipefail
   for d in $(awk '$2 ~ /^\// {print $2}' "$EV/layers.txt"); do grep -H '^LAYERSERIES_COMPAT' "$d/conf/layer.conf"; done | tee "$EV/layerseries-compat.txt"
   ```
3. `PACKAGECONFIG`を確認する。step 2の`PACKAGECONFIG=`行に、必要な項目（例: `gles2`、`eglfs`、`kms`、`vulkan`、`xcb`）があるかを見る。値の候補はrecipeの`PACKAGECONFIG[...]`定義で確認する。

   ```bash
   set -o pipefail
   grep -n 'PACKAGECONFIG\[' <recipeのpath>                                     # FILE= のpath
   bitbake -e qtwayland 2>/dev/null | grep -E '^(PV|PACKAGECONFIG)='             # waylandを使う場合
   bitbake -e qtmultimedia 2>/dev/null | grep -E '^(PV|PACKAGECONFIG|QT_DEFAULT_MEDIA_BACKEND|LICENSE_FLAGS_ACCEPTED)=' | tee "$EV/qtmultimedia-vars.txt"   # Qt Multimediaを使う場合
   ```

   meta-qt6のqtmultimediaは、既定のmedia backendを`QT_DEFAULT_MEDIA_BACKEND ?= "${@bb.utils.contains('PACKAGECONFIG', 'gstreamer', 'gstreamer', 'ffmpeg', d)}"`でrecipeが固定し、`-DQT_DEFAULT_MEDIA_BACKEND`としてQtへ渡す。ffmpegは`LICENSE_FLAGS_ACCEPTED`に`commercial`か`commercial_ffmpeg`が無いと`PACKAGECONFIG`に入らない。VPUのdecoderをGStreamer plugin（vendor layerが提供）として持つSoCでは、`PACKAGECONFIG`に`gstreamer`が無いと既定backendがffmpegになり、Qt Multimediaからhardware decodeの経路が使われない。`qtmultimedia-vars.txt`の3つの値を`environment.yaml`へ書き、`embedded/gstreamer-qt-debugging.md`へ引き継ぐ。

   不足があれば、自分のbuild directoryの`conf/local.conf`に`PACKAGECONFIG:append:pn-qtbase = " eglfs kms"`（Yocto 3.4未満は`PACKAGECONFIG_append_pn-qtbase`）を書き、変更前後の差分を`$EV/local.conf.diff`へ保存する。共用環境ではlayerの`.bbappend`として提案し、承認を得る。
4. imageにQtを入れる設定を確認し、imageをbuildする。buildは承認を得てから開始する。

   ```bash
   set -o pipefail
   ls <meta-qt6のpath>/recipes-qt/packagegroups/                 # 使えるpackagegroup名を確認
   bitbake "$IMAGE" 2>&1 | tee "$EV/image-build.log"; echo "$?" > "$EV/image-build-exit-code.txt"
   DEPLOY_DIR_IMAGE=$(sed -n 's/^DEPLOY_DIR_IMAGE="\(.*\)"/\1/p' "$EV/image-vars.txt")
   ls "$DEPLOY_DIR_IMAGE"/"$IMAGE"*.manifest > "$EV/manifest-path.txt"
   grep -E "^qt" "$(head -1 "$EV/manifest-path.txt")" | tee "$EV/image-qt-packages.txt"
   ```

   deploy先はDISTROの`TMPDIR`設定（例: `tmp-glibc`）で変わるため、`tmp/deploy/images/...`と決め打ちせず`DEPLOY_DIR_IMAGE`を使う。`manifest-path.txt`が空ならimage buildが完了していない。製品imageの`IMAGE_INSTALL`は、meta-qt6の`packagegroup-qt6-essentials`（qtbase、qtdeclarative、qtdeclarative-tools、qttools、qttools-tools、翻訳）と、必要な個別package（`qtdeclarative-qmlplugins`、`qtbase-plugins`、`qtmultimedia`等）だけを起点にする。`packagegroup-qt6-modules`は`packagegroup-qt6-addons`を含み、addonsにはqtvirtualkeyboard、qtquick3d、qtcharts、qtgraphs、qtlottie、qtquicktimeline、qtwayland（compositor側を含む）が入る。これらにはGPL-3.0のみのmodule（`GLOSSARY.md`の「GPL-onlyのmodule」）があるので、`-modules`と`-addons`は評価用imageだけに使い、製品imageには入れない。製品imageに入ったQt packageのlicense分類は`deployment/release-readiness.md`の手順11（license gate）で行う。meta-qt6とmeta-qt5は、QML moduleを`<recipe名>-qmlplugins`、Qt pluginを`<recipe名>-plugins`という別packageに分け、本体のpackageからは`RRECOMMENDS`でしか引かない。`BAD_RECOMMENDATIONS`や`NO_RECOMMENDATIONS`、`IMAGE_FEATURES`の`no-recommendations`でrecommendが外れるとQML moduleが入らないので、明示する。`image-vars.txt`の`IMAGE_INSTALL`に必要なpackageが無ければ、自分の`conf/local.conf`に`IMAGE_INSTALL:append = " packagegroup-qt6-essentials qtdeclarative-qmlplugins qtbase-plugins"`のように書く。`image-qt-packages.txt`に期待するpackageが並ぶことを確認する。
5. packageの中身を確認する。

   ```bash
   set -o pipefail
   {
     oe-pkgdata-util lookup-recipe qtbase
     oe-pkgdata-util list-pkg-files qtbase | grep -E "libQt6Core|libQt5Core"
     oe-pkgdata-util find-path /usr/lib/libQt6Core.so.6             # Qt 5は libQt5Core.so.5
     oe-pkgdata-util list-pkg-files qtbase-plugins | grep platforms  # QPA plugin
     oe-pkgdata-util list-pkg-files qtdeclarative-qmlplugins | grep -m1 '/QtQuick/qmldir'   # QML moduleのinstall先（meta-qt6、meta-qt5とも-qmlpluginsに入る）
   } 2>&1 | tee "$EV/package-files.txt"
   ```

   `find-path`がpackage名を返すこと、`platforms/`に`libqeglfs.so`、`libqoffscreen.so`、またはWayland pluginがあることを記録する。Wayland pluginの名前は、Qt 6.9以前が`libqwayland-egl.so`/`libqwayland-generic.so`（ほかに`libqwayland-brcm-egl.so`）、Qt 6.10以降が`libqwayland.so`である。QML moduleのinstall先は`QtQuick/qmldir`の親directoryとして`package-files.txt`から読み、step 8の確認に使う。`qtdeclarative`本体のpackageを`list-pkg-files`しても、QML moduleは`-qmlplugins`に分かれているので0件になる。`qtdeclarative-qmlplugins`で0件なら、vendor layerがpackage分割を変えているので、`oe-pkgdata-util list-pkgs 'qtdeclarative*'`と`oe-pkgdata-util find-path '*/QtQuick/qmldir'`で探し直し、どのpackageに入っているかを記録する。
6. SDKを生成し、scratch directory配下へinstallする。

   ```bash
   set -o pipefail
   ls <meta-qt6のpath>/classes/ | grep populate_sdk               # populate_sdk_qt6（meta-qt5はpopulate_sdk_qt5）があるか
   ls <meta-qt6のpath>/recipes-qt/meta/                          # meta-toolchain-qt6.bb（meta-qt5はmeta-toolchain-qt5.bb）があるか
   bitbake "$IMAGE" -c populate_sdk 2>&1 | tee "$EV/sdk-build.log"; echo "$?" > "$EV/sdk-build-exit-code.txt"
   SDK_DEPLOY=$(sed -n 's/^SDK_DEPLOY="\(.*\)"/\1/p' "$EV/image-vars.txt")   # 0件ならDEPLOY_DIRの下のsdk/を探す
   ls "$SDK_DEPLOY"/*.sh | tee "$EV/sdk-installer.txt"
   SDK_DIR="$WORK/sdk"
   "$(head -1 "$EV/sdk-installer.txt")" -y -d "$SDK_DIR" 2>&1 | tee "$EV/sdk-install.log"
   ```

   SDKのinstall先は自分が書き込めるscratch directory配下にする。`/opt`等へinstallする場合はroot権限とsystem directoryへの書込みになるため、承認を得てから行う。image recipeが`inherit populate_sdk_qt6`（meta-qt5は`populate_sdk_qt5`）していない場合、SDKにQt host toolが入らない。その場合は自分のbuild directory用のimage `.bbappend`で`inherit`を追加することを提案し、承認を得る。imageを変えられない場合は、`bitbake meta-toolchain-qt6`（meta-qt5は`meta-toolchain-qt5`）でQt入りのSDKを作る。meta-toolchain-qt6は`inherit populate_sdk populate_sdk_qt6`で、target側に`packagegroup-qt6-modules`を入れるので、image側のpackage構成とは一致しない。`populate_sdk_qt6`をinheritしたimageのSDKも同じくsysrootに`packagegroup-qt6-modules`を入れるので、SDKではGPL-onlyのmoduleにもlinkできてしまう。applicationの`find_package`/`QT +=`にimageへ入れていないmoduleが無いかを確認し、差を`decision-log.md`に書く。
7. SDKでapplicationをbuildし、生成物を検証する。

   ```bash
   SRC=/abs/path/to/app-repo; BSDK="$WORK/build-setup-yocto-qt"
   source "$SDK_DIR"/environment-setup-*
   { echo "$CC"; echo "$SDKTARGETSYSROOT"; which qt-cmake cmake qmake; } > "$EV/sdk-env.txt" 2>&1
   ```

   Qt 6（meta-qt6のSDK）の場合。`qt-cmake`が無ければ`cmake`（SDKのwrapperが`OEToolchainConfig.cmake`を渡す）に替える:

   ```bash
   qt-cmake -S "$SRC" -B "$BSDK" 2>&1 | tee "$EV/app-configure.log"; echo "${PIPESTATUS[0]}" > "$EV/app-configure-exit-code.txt"
   ```

   Qt 5（meta-qt5のSDK、CMake project）の場合。`qmake -query`が`$SDKTARGETSYSROOT`配下を指すことを先に確認する:

   ```bash
   qmake -query QT_INSTALL_LIBS >> "$EV/sdk-env.txt"
   cmake -S "$SRC" -B "$BSDK" 2>&1 | tee "$EV/app-configure.log"; echo "${PIPESTATUS[0]}" > "$EV/app-configure-exit-code.txt"
   ```

   どちらの場合も、続けてbuildとstagingを行う:

   ```bash
   cmake --build "$BSDK" 2>&1 | tee "$EV/app-build.log"; echo "${PIPESTATUS[0]}" > "$EV/app-build-exit-code.txt"
   STAGE="$WORK/stage"; DESTDIR="$STAGE" cmake --install "$BSDK" --prefix /usr 2>&1 | tee "$EV/app-install.log"   # build treeのbinaryはbuild RPATHを持つので、install後のbinaryを検査する
   { file "$STAGE/usr/bin/<target名>"; readelf -d "$STAGE/usr/bin/<target名>" | grep -E "NEEDED|RUNPATH"; } > "$EV/app-readelf.txt"
   ```

   `file`がtarget archを示し、`RUNPATH`にhost pathが無いことを確認する。build treeのbinaryにはhost上のsysroot pathを含むbuild RPATHが入るので、検査とtargetへの転送にはinstall後の`$STAGE`のbinaryを使う。QML moduleを持つappは、`deployment/qt-application-deployment.md`の手順1のcross buildの項（`NO_UNSUPPORTED_PLATFORM_ERROR`と`DEPLOY_USER_QML_MODULES_ON_UNSUPPORTED_PLATFORM`）でuserのQML moduleを`$STAGE`へ入れる。Qt本体はimageが持つ。host pathの混入検査は`environment/setup-cross-compilation.md`のstep 6と同じ方法（compile_commands.jsonとverboseのlink行）で行う。
8. QEMUでplugin loadを確認し、実機でeglfsを確認する。QEMUと実機で実行する前に、`COMMON-QT.md`の「target上の道具」（`timeout`の実装、`ldd`、`scp -O`、read-only rootfs、証拠の持ち帰り）を1回確認して`environment.yaml`に書く。下の`echo "$?"`の124はbusyboxでは143と読む。
   - appの置き場所: step 7でSDKを使ってbuildしたappはimageに入っていない。imageの`/usr/bin/<app>`にあるのは、step 9でrecipe化してimageへ入れた場合だけである。recipe化しない場合は、次のどちらかを選んで`decision-log.md`に書く。
     - `runqemu ... slirp`で起動し、hostの`$STAGE`を`scp -P 2222 -r "$STAGE/usr/." root@127.0.0.1:/tmp/app/`で送る（runqemuのslirpは既定でhostの127.0.0.1:2222をQEMUの22へforwardする。2222が使用中なら別portに替えて起動時に表示するので、そのportを使う）。下のcommandの`/usr/bin/<app>`を`/tmp/app/bin/<app>`に読み替え、`LD_LIBRARY_PATH`は付けない（Qt本体はimageのものを使う）。
     - QEMUでの確認を「対象外（appがimageに無い）」として記録し、実機での確認だけを行う。
   - QEMU: `runqemu`の`nographic`ではdisplay deviceが無いため、eglfsは起動しない。QEMUでは`offscreen`でQt runtimeとplugin探索だけを確認する。

     ```bash
     runqemu <MACHINE> nographic slirp                             # QEMU machineの場合。slirpはappを送るときだけ要る
     # QEMU上
     timeout 30s env QT_QPA_PLATFORM=offscreen QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 QT_LOGGING_RULES="qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.plugin.debug=true" QML_IMPORT_TRACE=1 /usr/bin/<app> > /tmp/qemu-run.log 2>&1; echo "$?"
     ```

     QEMU上の`/tmp/qemu-run.log`をhostへ取り出し（`scp -P 2222`、sftp-serverが無ければ`-O`）、`$EV/qemu-run.log`として保存し、hostで判定する（`COMMON-QT.md`の「plugin loadの判定」）。`<Qt version>`は`qtbase-vars.txt`の`PV=`の値を使う。

     ```bash
     set -o pipefail; EV="${EVIDENCE_ROOT:?}/setup-yocto-qt"
     sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/qemu-run.log" offscreen "<Qt version>" | tee "$EV/plugin-load-check-qemu.txt"
     ```

     scriptのexit codeは0がpass、1がfail、2が未判定で、同じ結果が最後の`result=`行に出る。判定にはfileの`result=`行を使う。
   - 実機: imageのflashと実機での実行は、承認を得てから行う。appの置き場所はQEMUと同じ考え方で、recipe化していなければ`environment/setup-cross-compilation.md`の手順7の方法で`/tmp/app`等へ送る。

     ```bash
     # 承認を得てから実行する（実機上）
     timeout 30s env QT_QPA_PLATFORM=eglfs QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 QT_LOGGING_RULES="qt.qpa.*=true;qt.core.plugin.*.debug=true;qt.core.library.debug=true" QML_IMPORT_TRACE=1 /usr/bin/<app> > /tmp/target-run.log 2>&1; echo "$?"
     ```

     取り出したlogを`$EV/target-run.log`として保存し、hostで`sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/target-run.log" eglfs "<Qt version>" | tee "$EV/plugin-load-check-target.txt"`を実行する。QML moduleの解決先は、Qt 6では`qt.qml.import`の行、Qt 5.15では`QQmlImports(`で始まる行で読み、step 5で得たQML moduleのinstall先と一致することを確認する。
9. applicationのrecipe化が依頼範囲にある場合、`inherit qt6-cmake`（meta-qt6）または`inherit cmake_qt5`/`qmake5`（meta-qt5 dunfell/kirkstone classes/）と`DEPENDS`、`RDEPENDS:${PN}`（QML moduleの`qtdeclarative-qmlplugins`等、Qt pluginの`qtbase-plugins`等）を持つrecipeを自分のlayerに作り、`bitbake <app-recipe>`が通ることと、`oe-pkgdata-util list-pkg-files <app>`に実行fileが含まれることを確認する。ここでは環境の確認に必要な最小のrecipeに留める。systemd unit、`FILES`、imageへの統合、OTA bundle、量産firmwareまで扱う場合は`embedded/yocto-app-integration-ota.md`へ移る。
10. 失敗した箇所があれば、その原因をCOMMON.mdの5分類（Confirmed root cause / Strong hypothesis / Ruled-out causes / Unknowns / Confidence）で`decision-log.md`へ書く。失敗が無ければ、各分類に「なし」と書く。

## 判定基準
- pass: `qtbase-vars.txt`でQtの出所とversionとPACKAGECONFIGが確定し、`image-qt-packages.txt`に必要なpackageがあり、`sdk-build-exit-code.txt`と`app-build-exit-code.txt`が0で、`app-readelf.txt`がtarget archを示し、`plugin-load-check-qemu.txt`または`plugin-load-check-target.txt`が`result=pass`で、原因をCOMMON.mdの5分類で記録している。eglfsでの表示を要件に含む場合は、`plugin-load-check-target.txt`（実機、`eglfs`）が`result=pass`であること。
- fail: `LAYERSERIES_COMPAT`が不一致でparse errorになる。SDKでbuildしたbinaryがhost archになる。QEMUまたは実機の`plugin-load-check-*.txt`が`result=fail`になる。
- 未判定: `plugin-load-check-*.txt`が`result=undetermined`（rule fileでlogが抑止された等）。bitbakeを実行できる環境が無く、設定fileの確認のみ。またはeglfsが要件なのに実機の承認が無く、QEMUの`offscreen`確認までしかできない。この場合は確認した設定と推定される不足を列挙して停止・報告する。
- 人が確認する3点:
  - `qtbase-vars.txt`の`PV=`と`FILE=`の行。Qt versionと、どのlayerのrecipeかがそこで決まる。`layerseries-compat.txt`（作った場合）で各layerが同じYocto releaseを含むこと。
  - `image-qt-packages.txt`に`qtdeclarative-qmlplugins`と`qtbase-plugins`（またはvendorが分けたpackage）があること。無ければQML moduleやplatform pluginがimageに入っていない。
  - （PMが確認できる点）`decision-log.md`で、実機への書き込みなど承認が要る操作すべてに承認者と日時があり、QEMUで確かめたか実機で確かめたかが要約3行目と同じか。

## 証拠
- `<evidence-root>/setup-yocto-qt/`に次を保存する。
  - `layers.txt`、`globals.txt`、`image-vars.txt`、`recipes.txt`、`qtbase-vars.txt`、`qtmultimedia-vars.txt`（Qt Multimediaを使う場合）、`package-files.txt`。
  - `image-build.log`、`image-qt-packages.txt`、`sdk-build.log`、`sdk-install.log`、`sdk-env.txt`、`app-configure.log`、`app-build.log`、`app-install.log`、`app-readelf.txt`、各`*-exit-code.txt`。
  - `qemu-run.log`、`target-run.log`（実機で実行した場合）、`plugin-load-check-qemu.txt`、`plugin-load-check-target.txt`。
  - `local.conf.diff`: 自分のbuild directoryで加えた設定差分。
- 必須の共通file: `environment.yaml`（Yocto release、MACHINE、DISTRO、Qt出所、layer commit）、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Qt 6.11.2、offscreen）。
- bitbakeの`-e`/`--environment`、`-c`/`--cmd`: poky scarthgap bitbake/lib/bb/main.py:142、:167、kirkstone 同:194、:139。`oe-pkgdata-util`の`list-pkgs`、`list-pkg-files`、`find-path`: kirkstone/scarthgap scripts/oe-pkgdata-util:539、:548、:573。`runqemu`の`nographic`: 両branch scripts/runqemu:68。
- `runqemu`の`slirp`と既定のport forward（`hostfwd=tcp:127.0.0.1:2222-:22`、使用中なら別portへ替える）: poky scarthgap scripts/runqemu:80、:531-532、:1116、:1120-1138。
- `LAYERSERIES_COMPAT_qt6-layer`: meta-qt6 branch 6.8 2a9a0070 conf/layer.conf:38、tag v6.10.2 同:38（どちらもkirkstone〜whinlatter）。
- qtmultimediaの`QT_DEFAULT_MEDIA_BACKEND`とffmpegの`LICENSE_FLAGS_ACCEPTED`: meta-qt6 tag v6.10.2 recipes-qt/qt6/qtmultimedia_git.bb:24、:37-38、branch 6.8 2a9a0070 同:22、:35-36。
- override syntaxの変更（`:append:pn-`）: poky documentation migration-3.4.rst "Override syntax changes"。
- packagegroup: meta-qt6 6.8/v6.10.2 recipes-qt/packagegroups/（`packagegroup-qt6-essentials`、`-modules`、`-addons`）。`packagegroup-qt6-essentials`の中身: 同packagegroup-qt6-essentials.bb:10-18（branch 6.8 2a9a0070、dev a6950900とも同じ行）。`packagegroup-qt6-modules`が`packagegroup-qt6-essentials`と`packagegroup-qt6-addons`を含む: packagegroup-qt6-modules.bb:11-12（6.8、devとも）。addonsの中のGPL-only候補: branch 6.8 packagegroup-qt6-addons.bb:15 qtcharts、:21 qtgraphs、:27 qtlottie、:33 qtquick3d、:35 qtquicktimeline、:46 qtvirtualkeyboard、:47 qtwayland（dev a6950900では:15、:21、:27、:34、:37、:49、:50）。SDKの`TOOLCHAIN_TARGET_TASK:append = " packagegroup-qt6-modules"`: classes/populate_sdk_qt6.bbclass:5（6.8、dev）。SPDXの例: 6.10.2 qtvirtualkeyboard/src/virtualkeyboard/qvirtualkeyboardinputcontext.cpp:2、qtcharts/src/charts/qchart.cpp:2、qtgraphs/src/graphs2d/qgraphsview.cpp:2、qtwayland/src/compositor/compositor_api/qwaylandcompositor.cpp:2が`LicenseRef-Qt-Commercial OR GPL-3.0-only`。
- `-qmlplugins`/`-plugins`の分割と`RRECOMMENDS`: meta-qt6 6.8/v6.10.2 recipes-qt/qt6/qt6.inc:40、:46-49、:56-58、meta-qt5 kirkstone 644ebf2 recipes-qt/qt5/qt5.inc:53、:60-63、:80。
- Wayland pluginの名前: 6.5.3、6.8.3、6.9.3 qtwayland/src/plugins/platforms/qwayland-egl/CMakeLists.txt:12、qwayland-generic/CMakeLists.txt:11、6.10.2 qtbase/src/plugins/platforms/wayland/CMakeLists.txt:130（`OUTPUT_NAME qwayland`）。
- `populate_sdk_qt6`: meta-qt6 6.5/6.8/6.9 classes/、meta-qt5 dunfell/kirkstone classes/（`populate_sdk_qt5`）。`meta-toolchain-qt6`: meta-qt6 6.8/v6.10.2 recipes-qt/meta/meta-toolchain-qt6.bb:6、classes/populate_sdk_qt6.bbclass:4-5。`qt6-cmake.bbclass`: meta-qt6 6.5/6.8/6.9 classes/。
- plugin loadの判定（`scripts/check_plugin_load.sh`）の文言: `loaded library`の語順 5.15.19 qtbase/src/corelib/plugin/qlibrary.cpp:587、6.10.2 同:538-540、`unloaded library` 6.10.2 同:562。`Successfully loaded Qt platform plugin` 6.10.2 qtbase/src/gui/kernel/qguiapplication.cpp:1326（6.5.3 同:1264）、`even though it was found` 6.10.2 同:1317-1319（5.15.19 同:1226-1228）。`Ignoring QPA plugin due to mismatching Qt versions` 6.10.2 qtbase/src/corelib/plugin/qfactoryloader.cpp:324（6.8.3 同:356）。scriptは手元のQt 6.11.2のoffscreen（pass）、存在しないQPA（fail）、ruleなし（未判定）のlogと、Qt 5.15の語順を模したlogで確認した（2026-10-14）。QML import trace: 6.10.2 qtdeclarative/src/qml/qml/qqmlimport.cpp:41、5.15.19 同:1818。

## 終了条件
- 完了: 判定基準のpassを満たす。
- 中断: 共用build環境のconf変更、BSP layerの変更、image build、実機flashに承認が無い。diskやCPU時間が足りずimage buildが完走しない。判定基準の未判定に該当した。
- escalation: vendor BSP layerがQt recipeをoverrideしており、その意図が文書化されていない。商用Qt layerのlicenseやaccessが必要である。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 6〜16時間（1時間を超えるimage buildとSDKのbuildを含む）、人の指示と確認 1〜3時間、承認待ちの暦日 1〜3日（image buildと実機操作の承認）。`sstate`のmirrorが無い初回buildは数時間から十数時間かかる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=Qt入りimageと開発用SDKができ、applicationが実機（またはQEMU）で動いたか、2行目=この作業が証明しないこと（製品applicationの全機能、量産imageの構成）、3行目=本番との環境差（QEMU（模擬実行環境）で確かめたか実機で確かめたか）、4行目=製品imageへ入るQt packageの起点（`packagegroup-qt6-essentials`か、評価用の`-modules`か）とGPL-only moduleの有無、5行目=image build・SDK生成の所要時間と、実機確認に要る承認、6行目=risk上位3つ（license、build時間、BSPとの相性）、7行目=GPL-only moduleを入れるか（法務）、この構成で進めるか、判断者と期限、8行目=担当と次の報告日。
- `COMMON.md`の報告8項目。
- Qtの出所（layer、branch/commit、recipe、patch、PACKAGECONFIG）。
- image/SDK/applicationのbuild手順と、`local.conf.diff`（恒久化はlayer側へ提案）。
- SDK利用手順（`environment-setup`のpath、`qt-cmake`/`cmake`/`qmake`のどれを使うか）。
- QEMUと実機のどちらで何を確認したか。vendor固有の前提（BSP layerのoverride、GPU driver package名）。

## 次のPlaybook
- image/packaging/runtimeで問題が出た（recipeはあるのに動かない） → `embedded/yocto-qt-integration.md`。引き継ぐ証拠: `qtbase-vars.txt`、`image-qt-packages.txt`、`package-files.txt`、`target-run.log`。
- QPAが起動しない → `embedded/eglfs-debugging.md`または`embedded/wayland-debugging.md`。引き継ぐ証拠: `target-run.log`。
- GStreamer/Qt Multimedia → `embedded/gstreamer-qt-debugging.md`。引き継ぐ証拠: `qtmultimedia-vars.txt`（`PACKAGECONFIG`、`QT_DEFAULT_MEDIA_BACKEND`、`LICENSE_FLAGS_ACCEPTED`）。
- SDKを使わずhost側でcross buildする → `environment/setup-cross-compilation.md`。引き継ぐ証拠: `sdk-env.txt`（SDKのsysroot path）。
- 製品用に不要moduleを削る → `deployment/build-custom-qt-runtime.md`。引き継ぐ証拠: `image-qt-packages.txt`。
- 新boardのbring-up → `embedded/bring-up-new-board.md`。引き継ぐ証拠: `globals.txt`、`image-vars.txt`。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
