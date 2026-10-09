# Yocto製品へQt applicationを統合しOTAで配布する

## 目的
製品のQt applicationをYoctoのrecipeにし、imageへ統合し、OTA bundle（swupdateかRAUC）で配って量産firmwareとして出せる状態にする。その過程で、imageに入るQt moduleとlicense manifest、debug情報の保存、起動環境の固定、更新・rollback・電源断の動作を証拠付きで確かめる。

## 前提条件
- Yocto build環境（`oe-init-build-env`済みのshell）で`bitbake`、`bitbake-layers`、`oe-pkgdata-util`を実行できる。recipeの書式（`S`の値、unpack先が`${WORKDIR}`か`${UNPACKDIR}`か、旧override構文）はYocto releaseで違うので、同じlayerにある既存のrecipeに合わせる。既存のimageの問題を調べるだけなら`embedded/yocto-qt-integration.md`を使う。
- `embedded/bring-up-new-board.md`がpassし、その`startup-procedure.md`（QPA、環境変数、unit案、splashとの順序）がある。無ければ先にそれを実行する。
- update機構（swupdateとmeta-swupdate、RAUCとmeta-rauc、その他）と、partition構成（A/Bのrootfs、application用partition、書込み可能なdata partition）が決まっている。決まっていない場合、それは製品の設計判断なので、このPlaybookで決めずにuserとBSPの担当者に確認し、未決として止める。
- bundleの署名鍵と証明書はpathだけを受け取り、中身を読まない（`COMMON.md`の禁止事項）。開発鍵か量産鍵かをuserに確認する。量産鍵での署名はuserか鍵の管理者が行う。
- image build（通常1時間を超える）、targetへのflash、reboot、電源断、OTAのinstallは、操作ごとにuserの承認を得る（`COMMON.md`の承認ルール）。電源断はuserが手で行うか、userが用意したpower switchで行う。
- target上の道具（`timeout`の実装、shell、証拠の持ち帰り方法）を`COMMON-QT.md`の「target上の道具」に従って確認し、`environment.yaml`に書く。

## 入力
- applicationのsource repositoryとcommit、build system（CMakeかqmake）、Qt version、meta-qt6かmeta-qt5か。
- `startup-procedure.md`（`QT_QPA_PLATFORM`、`QT_QPA_EGLFS_INTEGRATION`、`QT_QPA_EGLFS_KMS_CONFIG`等の値、unit案）。
- `embedded/yocto-qt-integration.md`から来た場合は、その`image-manifest.txt`（imageに入ったpackage）と`build-ids.txt`（targetとbuild側のbuild-id）。imageの起点とflashしたimageが最新buildかの確認に使う。
- update機構、slotの構成（device名、bootloader）、bundleの`compatible`文字列、署名方式（swupdateはRSAかCMS、RAUCはX.509）、鍵と証明書のpath。
- rootfsがread-onlyか、書込み可能なpartitionのmount先（例: `/data`）。
- license方針（LGPLで出すか、commercial licenseがあるか）。判断はuserと法務が行う。この入力は照合の前提として受け取るだけである。

## 実行手順
build host側のcode blockは、`oe-init-build-env`済みの同じshellで実行する。`<image>`、`<app>`は入力の名前に置き換える。

1. evidence directoryを初期化し、build環境とimageの設定を記録する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/yocto-app-integration-ota"; mkdir -p "$EV"
   bitbake-layers show-layers 2>&1 | tee "$EV/layers.txt"
   bitbake-layers show-recipes qtbase 'swupdate*' 'rauc*' 2>&1 | tee "$EV/recipes.txt"
   bitbake -e <image> > "$EV/image.env" 2>&1
   grep -E '^(DISTRO|DISTRO_VERSION|MACHINE|IMAGE_FEATURES|IMAGE_FSTYPES|INCOMPATIBLE_LICENSE|LICENSE_FLAGS_ACCEPTED|PACKAGE_DEBUG_SPLIT_STYLE|IMAGE_GEN_DEBUGFS|LICENSE_DIRECTORY|DEPLOY_DIR_IMAGE|IMAGE_LINK_NAME|IMAGE_NAME|SSTATE_PKGARCH|INHERIT|IMAGE_INSTALL)=' "$EV/image.env" | tee "$EV/image-vars.txt"
   ```
   `DISTRO_VERSION`からYocto releaseを決めて`environment.yaml`に書く。`recipes.txt`にswupdateもRAUCも無いのにOTAを求められている場合は、update機構のlayerが未導入なので、userに確認して止める。
2. application recipeを書く。依頼範囲のlayerに`recipes-apps/<app>/<app>_git.bb`を作る。Qt 6のCMake projectの最小例を次に示す。
   ```bash
   mkdir -p <layer>/recipes-apps/<app>/files
   cat > <layer>/recipes-apps/<app>/<app>_git.bb <<'EOF'
   SUMMARY = "<product> Qt application"
   LICENSE = "CLOSED"
   SRC_URI = "git://<repo>;protocol=ssh;branch=<branch> file://<app>.service"
   SRCREV = "<commit>"
   # S と unit fileの置き場所（${WORKDIR} か ${UNPACKDIR}）は同じlayerの既存recipeに合わせる
   inherit qt6-cmake systemd
   DEPENDS += "qtbase qtdeclarative qtdeclarative-native"
   # QMLのimportとQt pluginはELFのNEEDEDに出ないので、自動の依存解析では入らない。明示する
   RDEPENDS:${PN} += "qtbase-plugins qtdeclarative-qmlplugins"
   SYSTEMD_SERVICE:${PN} = "<app>.service"
   do_install:append() {
       install -D -m 0644 <unpack先>/<app>.service ${D}${systemd_system_unitdir}/<app>.service
   }
   EOF
   ```
   - build systemで`inherit`を変える。Qt 6のqmake projectは`qt6-qmake`、Qt 5は`qmake5`（qmake）か`cmake_qt5`（CMake）。qmakeのprojectをCMakeへ移すかどうかはこのPlaybookでは決めない（`migration/qmake-to-cmake.md`）。
   - `LICENSE`と`LIC_FILES_CHKSUM`は製品のlicenseに合わせる。社内専用なら`CLOSED`で、license manifestにもそう出る。
   - `RDEPENDS`に入れるpackageは、applicationが`import`するQML moduleごとに`oe-pkgdata-util find-path '*/qml/<module path>/qmldir'`で決める（例: `QtQuick.Controls`は`*/qml/QtQuick/Controls/qmldir`）。`QtMultimedia`等の追加moduleは、そのrecipeの`-qmlplugins`と`-plugins`も要る。imageの起点に`packagegroup-qt6-modules`や`-addons`を使わない（GPL-onlyのmoduleを引き込む。`environment/setup-yocto-qt.md`）。
   - application自身がQML moduleやpluginを`${QT6_INSTALL_QMLDIR}`、`${QT6_INSTALL_PLUGINSDIR}`へinstallする場合は、既定の`FILES:${PN}`に入らないので`FILES:${PN} += "${QT6_INSTALL_QMLDIR}/<Module> ${QT6_INSTALL_PLUGINSDIR}/<type>"`を足す。足さないと`installed-vs-shipped`のQA errorになる。
   - unit file（`files/<app>.service`）は`startup-procedure.md`のunit案から作る。`QT_QPA_*`等の環境変数はshellのprofileではなくunitの`Environment=`に書く。対話shellで動いてもserviceでは読まれない。Boot to Qtならappcontrollerの設定（`environment/setup-yocto-qt.md`）を起動unitの`Environment=`と同じ扱いにする。read-only rootfsでは、Qtが書きに行くpath（`QSettings`の保存先、QMLのdisk cache、fontconfigのcache、GStreamerのregistry）を書込み可能なpartitionへ向けるか、image生成時に作る。QMLのdisk cacheは`QML_DISK_CACHE_PATH`で場所を変えられるが、`qt_add_qml_module`でAOT compileしたQMLはcacheに頼らない。
3. recipeをbuildし、packageの中身と依存を確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/yocto-app-integration-ota"; mkdir -p "$EV"
   bitbake <app> 2>&1 | tee "$EV/app-build.log"; echo "exit=${PIPESTATUS[0]}" | tee -a "$EV/app-build.log"
   grep -E 'WARNING|ERROR' "$EV/app-build.log" | grep -E 'QA Issue|installed-vs-shipped|file-rdeps|already-stripped' | tee "$EV/app-qa.txt"
   oe-pkgdata-util list-pkg-files <app> 2>&1 | tee "$EV/app-pkg-files.txt"
   oe-pkgdata-util read-value RDEPENDS <app> 2>&1 | tee "$EV/app-rdepends.txt"
   ```
   pass: exitが0で、`app-qa.txt`が0行で、`app-pkg-files.txt`にbinaryとunit fileがあり、`app-rdepends.txt`に手順2で明示したpackageがある。`app-qa.txt`が0行のときは、`app-build.log`に`Tasks Summary`の行があることを確かめてから0行と判定する（logが途中で切れていないか）。`already-stripped`は、applicationのbuildが自分でstripしていて`-dbg` packageへdebug情報が分かれないことを示すので、手順6の前に直す。
4. imageへ統合する。依頼範囲のimage recipe（または`local.conf`）に`IMAGE_INSTALL:append = " <app>"`を書き、imageをbuildする（所要時間を見積もり、承認を得てから実行する）。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/yocto-app-integration-ota"; mkdir -p "$EV"
   bitbake <image> 2>&1 | tee "$EV/image-build.log"; echo "exit=${PIPESTATUS[0]}" | tee -a "$EV/image-build.log"
   DEPLOY_DIR_IMAGE=$(sed -n 's/^DEPLOY_DIR_IMAGE="\(.*\)"/\1/p' "$EV/image-vars.txt"); IMAGE_LINK_NAME=$(sed -n 's/^IMAGE_LINK_NAME="\(.*\)"/\1/p' "$EV/image-vars.txt")
   ls -l "$DEPLOY_DIR_IMAGE/$IMAGE_LINK_NAME.manifest" | tee "$EV/manifest-path.txt"   # 無ければimage名かbuildの誤り。「packageが無い」と判定しない
   cp "$DEPLOY_DIR_IMAGE/$IMAGE_LINK_NAME.manifest" "$EV/image.manifest"
   grep -E '^(<app>|qt|packagegroup-qt)' "$EV/image.manifest" | tee "$EV/image-qt-packages.txt"
   ```
   imageの起点は`packagegroup-qt6-essentials`か個別のpackageにする。`packagegroup-qt6-essentials`には開発用の`qtdeclarative-tools`と`qttools-tools`も入るので、量産imageで不要なら個別packageに置き換え、置き換えたことを`decision-log.md`に書く。`image-qt-packages.txt`に、applicationが使わないQt module（`qtvirtualkeyboard`、`qtcharts`、`qtgraphs`、`qtquick3d`、`qtwayland`のcompositor等）があれば、どのpackageが引き込んだかを`oe-pkgdata-util read-value RDEPENDS <pkg>`で辿り、手順5のlicense照合へ回す。
5. license manifestを確認し、release gateへ渡す。manifestの場所はYocto releaseで違う（kirkstoneまでは`${LICENSE_DIRECTORY}/<IMAGE_NAME>/`、scarthgap以降は`${LICENSE_DIRECTORY}/<SSTATE_PKGARCH>/<IMAGE_NAME>/`。`LICENSE_DIRECTORY`の既定は`${DEPLOY_DIR}/licenses`）。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/yocto-app-integration-ota"; mkdir -p "$EV"
   LICDIR=$(sed -n 's/^LICENSE_DIRECTORY="\(.*\)"/\1/p' "$EV/image-vars.txt"); IMAGE_NAME=$(sed -n 's/^IMAGE_NAME="\(.*\)"/\1/p' "$EV/image-vars.txt")
   find "$LICDIR" -path "*/$IMAGE_NAME/license.manifest" 2>/dev/null | tee "$EV/license-manifest-path.txt"
   M=$(head -1 "$EV/license-manifest-path.txt"); [ -n "$M" ] && cp "$M" "$EV/license.manifest"
   # Qtのpackageごとに、manifestに書かれたlicense（OR式から選ばれた側）を1行にする
   awk '/^PACKAGE NAME:/ {p=$3} /^LICENSE:/ {sub(/^LICENSE: /,""); if (p ~ /^qt/) print p "\t" $0}' "$EV/license.manifest" | tee "$EV/qt-licenses.tsv"
   grep -E 'The-Qt-Company-Commercial' "$EV/qt-licenses.tsv" | tee "$EV/qt-licenses-commercial.txt"
   grep -v 'LGPL-3.0-only' "$EV/qt-licenses.tsv" | grep 'GPL-3.0-only' | tee "$EV/qt-licenses-gpl-only.txt"
   ```
   - `license-manifest-path.txt`が0行なら、image名の誤りかbuild未完了なので「未判定」とする。0行を「license上の問題なし」と読まない。
   - manifestの`LICENSE:`行は、recipeのOR式（meta-qt6は`The-Qt-Company-Commercial | ...`）から、`INCOMPATIBLE_LICENSE`で除外されない側が選ばれて書かれる。`INCOMPATIBLE_LICENSE`に`GPL-3.0*`を入れると、GPL-onlyのmoduleはbuildで止まらず、commercialの側が選ばれて通る。そのため`INCOMPATIBLE_LICENSE`が通ったことを「GPL-onlyのmoduleが入っていない」根拠にしない。`qt-licenses-commercial.txt`に行があればcommercial licenseを前提にした構成、`qt-licenses-gpl-only.txt`に行があればGPL-only（`GLOSSARY.md`）のmoduleが入っている。どちらも、userにcommercial licenseの有無を確認する事項として`decision-log.md`に書く。
   - LGPLv3のmoduleを使い、OTAが署名付きbundleしか受け付けない、secure bootで起動imageを検証する、rootfsがread-only、のどれかに当たる場合は、機器上でQt libraryを差し替える手段（Installation Information、`GLOSSARY.md`）が問題になる。どの手段を用意しているか（または用意していないか）を事実として`decision-log.md`に書き、判断は法務へ回す。
   - SBOMはoe-coreの`create-spdx`（`INHERIT += "create-spdx"`。出力は`DEPLOY_DIR_SPDX`）を一次の証拠にする。`image-vars.txt`の`INHERIT`に無ければ、追加とimage再buildをuserに提案する。
   - ここまでの事実を`deployment/release-readiness.md`の手順11と`consulting/license-technical-facts.md`へ渡す。agentは「出荷してよい」と書かない。
6. OTA bundleを作る。update機構で分ける。どちらも、bundleの`compatible`（swupdateは`hardware-compatibility`）は機器の種類を区別するだけで、Qtのversionは見ない。
   - RAUC（meta-rauc）: bundle recipeを作る。
     ```bash
     cat > <layer>/recipes-core/bundles/<product>-bundle.bb <<'EOF'
     inherit bundle
     RAUC_BUNDLE_COMPATIBLE = "<compatible文字列>"
     RAUC_BUNDLE_VERSION = "<製品version>"
     RAUC_BUNDLE_FORMAT = "verity"
     RAUC_BUNDLE_SLOTS = "rootfs"
     RAUC_SLOT_rootfs = "<image>"
     RAUC_KEY_FILE = "<鍵のpath>"
     RAUC_CERT_FILE = "<証明書のpath>"
     EOF
     ```
     生成される`manifest.raucm`は`[update]`の`compatible=`、`version=`、`[bundle]`の`format=verity`、`[image.rootfs]`の`filename=`、`sha256=`を持つ。target側の`/etc/rauc/system.conf`には`[system]`の`compatible=`と`bootloader=`、`[keyring]`の`path=`、A/Bの`[slot.rootfs.0]`/`[slot.rootfs.1]`（`device=`、`type=`、`bootname=`）が要る。hostでの署名の確認は`rauc info --keyring=<CA証明書> <bundle>.raucb`で行う。
   - swupdate（meta-swupdate）: update image recipeで`inherit swupdate`し、`SWUPDATE_IMAGES = "<image>"`と`SWUPDATE_IMAGES_FSTYPES[<image>] = ".ext4.gz"`を書く。署名は`SWUPDATE_SIGNING = "RSA"`（または`"CMS"`）と`SWUPDATE_PRIVATE_KEY`（鍵のpath）で行う。`sw-description`は、A/Bを「software collection」で書き分ける。
     ```text
     software = {
         version = "<製品version>";
         hardware-compatibility = [ "<board revision>" ];
         stable: {
             main: { images: ( { filename = "<image>.ext4.gz"; device = "/dev/<slot A>"; compressed = "zlib"; sha256 = "$swupdate_get_sha256(<image>.ext4.gz)"; } );
                     bootenv: ( { name = "<BSPのslot選択変数>"; value = "<A>"; } ); };
             alt:  { images: ( { filename = "<image>.ext4.gz"; device = "/dev/<slot B>"; compressed = "zlib"; sha256 = "$swupdate_get_sha256(<image>.ext4.gz)"; } );
                     bootenv: ( { name = "<BSPのslot選択変数>"; value = "<B>"; } ); };
         };
     }
     ```
     target側ではinstallする先（稼働していない側）を`-e stable,main`か`-e stable,alt`で選び、公開鍵を`-k`で渡す。`-c`はinstallせずにbundleを検査する。slot選択とbootcountの変数名はBSPのbootloader設定に依存するので、BSPの文書で確認して`decision-log.md`に書く。
   - Qt libraryを含むrootfsとapplicationを別の更新単位（application用partition、container）で配る場合は、次を`decision-log.md`に書く。Qtは同じmajor versionの中で後方互換を目指すので、古いQtでbuildしたapplicationは新しいQtで動きうるが、逆は保証されない。QPAのclassやprivate API（`Qt::GuiPrivate`等）を使うplugin（vendorのQPA plugin、application独自のplugin）は、buildしたQtのversionでしか動作が保証されない。Qt 6.8以降は、minorの違うQPA pluginを黙って除外する（`embedded/bring-up-new-board.md`手順8）。この組合せを避ける最も単純な方法は、QtとapplicationとQt pluginを同じrootfs slotに入れて一緒に更新することである。別にする場合は、bundleのversionにbuild時のQt versionを含め、install前のhook（RAUCの`[handlers]`、swupdateのscript）で稼働中のQt versionと照合する。
   - rollbackの「成功」の判定点を決める。bootloaderは、新しいslotで規定回数起動に失敗すると古いslotへ戻る。いつ「成功」とするかはOTA側が決めるので、Qt applicationが最初の画面を出した後に成功を記録する。RAUCでは、applicationのunitの後に動くunit（`After=<app>.service`）か、application自身が最初の`frameSwapped`の後に`rauc status mark-good`を実行する。swupdateでは、bootloader環境変数（既定`ustate`）とBSPのbootcountを同じ時点で更新する。unitが起動しただけで成功とすると、QPAの初期化失敗（exit 134）で画面が出ないimageでもrollbackしない。
7. 量産firmwareとして記録する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/yocto-app-integration-ota"; mkdir -p "$EV"
   grep -E '^(PACKAGE_DEBUG_SPLIT_STYLE|IMAGE_GEN_DEBUGFS)=' "$EV/image-vars.txt" | tee "$EV/debug-split.txt"
   DEPLOY_DIR_IMAGE=$(sed -n 's/^DEPLOY_DIR_IMAGE="\(.*\)"/\1/p' "$EV/image-vars.txt"); IMAGE_LINK_NAME=$(sed -n 's/^IMAGE_LINK_NAME="\(.*\)"/\1/p' "$EV/image-vars.txt")
   ls -l "$DEPLOY_DIR_IMAGE/" | grep -E "$IMAGE_LINK_NAME|\.raucb|\.swu|dbg" | tee "$EV/release-artifacts.txt"
   sha256sum "$DEPLOY_DIR_IMAGE/$IMAGE_LINK_NAME".* 2>/dev/null | tee "$EV/release-sha256.txt"
   # applicationとQt libraryのbuild-id。packages-splitはstrip後のfileなのでtargetの実物と比べられる
   W=$(bitbake -e <app> | sed -n 's/^WORKDIR="\(.*\)"$/\1/p'); QW=$(bitbake -e qtbase | sed -n 's/^WORKDIR="\(.*\)"$/\1/p')
   find "$W/packages-split/<app>" "$QW/packages-split/qtbase" -type f \( -name '<app>' -o -name 'libQt6*.so.6*' \) -exec sh -c 'printf "%s " "$1"; readelf -n "$1" | sed -n "s/.*Build ID: //p"' _ {} \; | tee "$EV/build-ids.txt"
   ```
   - crashの解析に要るdebug情報を、releaseごとに保存する。`PACKAGE_DEBUG_SPLIT_STYLE`（既定`debug-with-srcpkg`）で分かれた`-dbg` packageか、`IMAGE_GEN_DEBUGFS = "1"`で作られるdebugfsのimageを、`build-ids.txt`と一緒に保管する。build-idが一致しないdebug情報ではbacktraceを読めない。`build-ids.txt`が0行なら`rm_work`で消えているので、保管の方法をuserに確認して「未判定」とする。
   - target上のbinaryが量産のbuildと同じかは、`embedded/yocto-qt-integration.md`の手順8のbuild-idの照合で確かめる。
   - 環境変数がunitに固定されていることを、target上で`systemctl show -p Environment <app>.service`と`tr '\0' '\n' < /proc/$(pidof <app>)/environ | grep QT_`で確かめる（手順8で取る）。
8. targetで検証する。各操作（flash、reboot、install、電源断）は承認を得てから行い、結果を`ota-verification.md`の表（試験名、回数、起動したslot、表示されたversion、plugin load判定、mark-goodの有無、log path）に書く。
   ```bash
   # target上。冷起動のたびに実行する
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/yocto-app-integration-ota"; mkdir -p "$EV"
   N=<試験名-回数>
   { cat /etc/os-release; cat /proc/cmdline; rauc status 2>/dev/null; } > "$EV/$N-state.txt" 2>&1
   journalctl -b -u <app>.service --no-pager > "$EV/$N-app.journal" 2>&1
   systemctl show -p Environment -p ActiveState -p NRestarts <app>.service > "$EV/$N-unit.txt" 2>&1
   tr '\0' '\n' < "/proc/$(pidof <app>)/environ" 2>/dev/null | grep QT_ > "$EV/$N-environ.txt"
   ```
   plugin loadの判定に使う場合は、unitの`Environment=`に一時的に`QT_DEBUG_PLUGINS=1`、`QT_LOGGING_DEBUG=1`、`QT_LOGGING_RULES="qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.plugin.debug=true"`（`scripts/check_plugin_load.sh`の冒頭commentと同じ組）を足したimageで1回だけ取り、journalをhostへ持ち帰って`sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/<N>-app.journal" <qpa> <Qt version>`で判定する。量産imageにこの設定を残さない。
   - 冷起動: flashした直後と、電源を切ってからの起動を1回ずつ行う。userが画面の表示を確認する。
   - 更新: 現行versionから新versionのbundleをinstallし、reboot後に新しいslotで起動して、mark-goodが記録されることを確かめる。
   - rollback: applicationが画面を出さないbundle（試験用。unitの`ExecStart=`をすぐ失敗させる等。scratchのlayerで作り、製品layerへ入れない）をinstallし、bootloaderが古いslotへ戻ることを確かめる。
   - 再更新: rollback後の機器へ正常なbundleをもう一度installし、新しいslotで起動することを確かめる。
   - 電源断中の更新: install中（bundleの展開・書込み中）に電源を切り、旧slotで起動すること、もう一度installできることを確かめる。回数は5回を仮置きとする（経験則による仮置き。userと合意して`decision-log.md`に書く）。
   - 初回起動の時間: QMLのdisk cacheやfontconfigのcacheをimage生成時に作っていない場合、更新後の最初の起動だけが遅い。遅い場合は`performance/startup-performance.md`へ回す。

## 判定基準
- pass: 次をすべて満たす。
  - `app-build.log`がexit 0で、`app-qa.txt`が0行（`Tasks Summary`の行を確認済み）。
  - `image.manifest`にapplicationと手順2で明示したpackageがあり、`qt-licenses-commercial.txt`と`qt-licenses-gpl-only.txt`の各行について、userの確認（commercial licenseの有無）が`decision-log.md`にある。
  - `license.manifest`と、Installation Informationに関わる事実（署名、secure boot、read-only rootfs）が`deployment/release-readiness.md`へ渡されている。
  - bundleの署名を検査で確かめた（`rauc info --keyring`、または`swupdate -c`）。
  - `ota-verification.md`で、冷起動、更新、rollback、再更新、電源断中の更新（合意した回数）がすべて期待どおりのslotとversionで起動し、applicationの画面をuserが確認した。
  - `build-ids.txt`と保管した`-dbg`（またはdebugfs）が対応し、target上の`<N>-environ.txt`に`startup-procedure.md`の環境変数がある。
- fail: QA errorが残る、必要なQML moduleやpluginがimageに無い、署名の検査に失敗する、rollbackで古いslotへ戻らない、電源断の後に起動しないか再installできない、unitの環境変数が`startup-procedure.md`と違う。
- 未判定: manifestかlicense manifestが見つからない、`build-ids.txt`が0行、承認待ちでtargetの検証ができない、update機構かpartition構成が未決。
- 人が確認する3点:
  - `qt-licenses.tsv`。applicationが使うつもりの無いQt moduleの行が無いか、`The-Qt-Company-Commercial`かGPL-3.0-onlyだけの行がある場合にcommercial licenseの確認が`decision-log.md`に書かれているか。
  - （PMが確認できる点）`ota-verification.md`の試験の表でpass・fail・未実施の数の和が全試験数と合い、未達の数が要約1行目と同じか。rollbackと電源断の回数が`decision-log.md`で合意した回数に達しているか。
  - `build-ids.txt`と保管したdebug情報のfile名。releaseのversionと同じ行にあり、target上のbinaryのbuild-idと一致するか。

## 証拠
- `<evidence-root>/yocto-app-integration-ota/`（`$EV`）に保存する。target上の`$EV`は`COMMON-QT.md`の「target上の道具」（証拠の持ち帰りの項）に従ってhostへcopyする。
- `layers.txt`、`recipes.txt`、`image.env`、`image-vars.txt`、recipeとunit fileとbundle設定のdiff（`fix.diff`）、`app-build.log`、`app-qa.txt`、`app-pkg-files.txt`、`app-rdepends.txt`、`image-build.log`、`image.manifest`、`image-qt-packages.txt`、`license.manifest`、`qt-licenses.tsv`、`qt-licenses-commercial.txt`、`qt-licenses-gpl-only.txt`、`debug-split.txt`、`release-artifacts.txt`、`release-sha256.txt`、`build-ids.txt`、`ota-verification.md`と各試験の`<N>-state.txt`、`<N>-app.journal`、`<N>-unit.txt`、`<N>-environ.txt`。
- 必須の共通file: `environment.yaml`（Yocto release、`MACHINE`、`DISTRO`、Qt version、update機構）、`evidence.md`、`decision-log.md`（imageの起点、license確認、Qtとapplicationの更新単位、mark-goodの時点、電源断の回数）。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、host上の模擬manifestでawkを確認）。
- meta-qt6（branch 6.8、2a9a0070）: `qt6-cmake` classは`inherit cmake ... qt6-paths`（classes/qt6-cmake.bbclass:1）、`DEPENDS:prepend = "qtbase-native "`（同:3）、`QT_HOST_PATH`をnative sysrootへ（同:14）。`qt6-qmake`の`do_configure`と`do_install`（classes/qt6-qmake.bbclass:211、:250）。`QT6_INSTALL_PLUGINSDIR ?= "${libdir}/plugins"`、`QT6_INSTALL_QMLDIR ?= "${libdir}/qml"`（classes/qt6-paths.bbclass:12、:17）。package分割（recipes-qt/qt6/qt6.inc:40 `PACKAGE_BEFORE_PN`、:46-49 `RRECOMMENDS`、:56-58 `FILES:${PN}-qmlplugins`、:65-69 `FILES:${PN}-plugins`）。`packagegroup-qt6-essentials`の中身（recipes-qt/packagegroups/packagegroup-qt6-essentials.bb:11-17、`qtdeclarative-tools`と`qttools-tools`を含む）、`packagegroup-qt6-modules`がaddonsを含む（packagegroup-qt6-modules.bb:11-12）。recipeの`LICENSE`のOR式: recipes-qt/qt6/qtbase_git.bb:1、qtcharts_git.bb:1、qtvirtualkeyboard_git.bb:1、qtquick3d_git.bb:1、qtwayland_git.bb:1、qtgraphs_git.bb:1。
- meta-qt5（master）: classes/qmake5.bbclass:4（`inherit qmake5_base`）、classes/cmake_qt5.bbclass:1（`inherit cmake`）。
- oe-core（scarthgap）: `SYSTEMD_AUTO_ENABLE ??= "enable"`（meta/classes-recipe/systemd.bbclass:15）。`FILES:${PN}`の既定（meta/conf/bitbake.conf:331）、`FILES:${PN}-dbg`（同:363）、`PACKAGE_DEBUG_SPLIT_STYLE ?= "debug-with-srcpkg"`（同:324。分割の実装はmeta/lib/oe/package.py:704-726）、`DEPLOY_DIR ?= "${TMPDIR}/deploy"`（同:445）。`IMAGE_GEN_DEBUGFS ?= "0"`（meta/classes-recipe/image.bbclass:46）、`IMAGE_INSTALL ?= ""`（同:84）。read-only rootfsのhook（meta/classes-recipe/rootfs-postcommands.bbclass:26）。`LICENSE_DIRECTORY ??= "${DEPLOY_DIR}/licenses"`（master meta/classes-global/license.bbclass:12）。license manifestのpath: kirkstone meta/classes/license_image.bbclass:46（`${LICENSE_DIRECTORY}/${IMAGE_NAME}/license.manifest`）、scarthgap meta/classes-recipe/license_image.bbclass:52（`${LICENSE_DIRECTORY}/${SSTATE_PKGARCH}/${IMAGE_NAME}/license.manifest`）。manifestの`PACKAGE NAME:`と`LICENSE:`の書式と、`INCOMPATIBLE_LICENSE`を考慮してOR式から選んだlicenseを書くこと（scarthgap license_image.bbclass:59-87）。OR式から除外licenseを含まない側を選ぶ`choose_licenses`（scarthgap meta/lib/oe/license.py:115-158）。`DEPLOY_DIR_SPDX ??= "${DEPLOY_DIR}/spdx/${SPDX_VERSION}"`（scarthgap meta/classes/spdx-common.bbclass:8）、`create-spdx`は`create-spdx-2.2`を継承（meta/classes/create-spdx.bbclass:8）。取得元は https://git.openembedded.org/openembedded-core/plain/<path>?h=<branch>（2026-10-14参照）。
- RAUC（rauc/rauc HEAD 0fdbd8f9b7cc、docs/reference.rst、2026-10-14参照。https://rauc.readthedocs.io/en/latest/reference.html）: system.confの例（:34-55）、manifestの例と`manifest.raucm`（:888-912）、`rauc status mark-good`（:261）。meta-rauc（81a0380af9c3）classes-recipe/bundle.bbclass: `RAUC_BUNDLE_COMPATIBLE`、`RAUC_BUNDLE_FORMAT`、`RAUC_BUNDLE_SLOTS`、`RAUC_SLOT_rootfs`（:11-17）、`RAUC_KEY_FILE`、`RAUC_CERT_FILE`、`RAUC_KEYRING_FILE`（:123-128）。
- swupdate（sbabic/swupdate HEAD d6a021483361、2026-10-14参照。https://sbabic.github.io/swupdate/sw-description.html）: software collectionでA/Bを書き分ける例（doc/source/sw-description.rst:1110-1150）、`hardware-compatibility`（同:548-560）、`ustate`（同:924-929）、`sha256`属性（同:1570）。command optionの`-c`/`--check`、`-i`/`--image`、`-k`/`--key`、`-e`/`--select`（core/swupdate.c:85、:97、:99、:133）。meta-swupdate（5baea9076ba4）: `inherit swupdate`と`SWUPDATE_IMAGES`、`SWUPDATE_IMAGES_FSTYPES`（classes-recipe/swupdate.bbclass:12-34）、`SWUPDATE_SIGNING`（`RSA`/`CMS`）と`SWUPDATE_PRIVATE_KEY`（classes-recipe/swupdate-common.bbclass:188-208）。`$swupdate_get_sha256`はmeta-swupdateのREADMEの記法で、sourceでは照合していない。
- Qtのversion互換: 6.10.2 qtdoc/doc/src/releases.qdoc:62-74（同じmajorで後方binary互換、同じtoolchainと同じconfigureが条件）、qtdoc/doc/src/platformintegration/qpa.qdoc:16-19（QPAのclassにsourceとbinaryの互換保証は無い）。QPA pluginのminorの照合: 6.10.2 qtbase/src/corelib/plugin/qfactoryloader.cpp:319-326（6.8.3 同:356）。QMLのcompile済みdataのversion照合: 6.10.2 qtdeclarative/src/qml/common/qv4compileddata.cpp:32-34、`QML_DISK_CACHE_PATH`: 同:104。
- plugin loadの判定規則: `scripts/check_plugin_load.sh`の冒頭comment。
- 手元では、この手順のcommandのうちhostで動くもの（awkによるlicense manifestの集計）だけを、oe-coreの書式どおりに作った模擬manifestで確かめた。bitbake、RAUC、swupdateを使う手順はbuild環境もtargetも無いので実行していない（2026-10-14）。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: update機構かpartition構成が未決、image build・flash・install・reboot・電源断の承認待ち、量産鍵での署名が必要になった（鍵の管理者へ回す）、同じ試験で同じ手段を3回試して失敗した。
- escalation: rollbackや電源断の試験で機器が起動しなくなった（bootloaderとBSPの担当者へ）。license manifestにcommercialかGPL-onlyのQt moduleがあり、userがlicenseの状況を確認できない（法務とThe Qt Companyの窓口へ）。secure bootやbundleの署名とLGPLv3のInstallation Informationの関係を判断する必要がある（法務へ）。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 6〜16時間（1回で1時間を超えるimage buildを複数回と、5回のOTA試験を含む）、人の指示と確認 2〜6時間（電源断を手で行う場合を含む）、承認待ちの暦日 2〜5日（image build、flash、reboot、電源断、OTA installの操作ごとの承認）。`sstate`の有無でimage buildの時間が数倍変わる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=量産へ出せる状態か（未達の試験の数）、2行目=この作業が証明しないこと（試した台数と電源断の回数の範囲外）、3行目=本番との環境差（評価boardか量産機か）、4行目=license上の懸念（commercialかGPL-onlyのmodule、Installation Information）と、OTAで直せる範囲（Qtとapplicationの更新単位）、5行目=残りの工数と暦日、外部費用（license、更新配信の仕組み）の要否、6行目=risk上位3つ（更新の失敗で起動しなくなる、戻せるか、軽減策）、7行目=未決の事項と期限、量産判定と法務の判断者、8行目=担当、法務の回答期限、次の報告日。
- `COMMON.md`の報告8項目。
- application recipe、unit file、image recipeの変更、bundle設定のdiff。
- imageに入ったQt packageとlicenseの表（`qt-licenses.tsv`）と、userに確認した事項。
- `ota-verification.md`の表（冷起動、更新、rollback、再更新、電源断中の更新）。
- 量産firmwareの記録（artifactのsha256、build-id、debug情報の保管場所、unitの環境変数）。

## 次のPlaybook
- 出荷判断: `deployment/release-readiness.md`へ。`license.manifest`、`qt-licenses.tsv`、`ota-verification.md`、`build-ids.txt`を引き継ぐ。
- license上の事実を法務へ渡す: `consulting/license-technical-facts.md`へ。`qt-licenses.tsv`とInstallation Informationに関わる事実を引き継ぐ。
- 冷起動で画面が出ない、更新後にQPAの初期化に失敗する: `embedded/eglfs-debugging.md`または`embedded/wayland-debugging.md`へ。`<N>-app.journal`と`<N>-environ.txt`を引き継ぐ。
- QML moduleやpluginがimageに入らない、vendor layerがQt recipeを上書きしている: `embedded/yocto-qt-integration.md`へ。`image.manifest`と`app-rdepends.txt`を引き継ぐ。
- 更新後の最初の起動が遅い: `performance/startup-performance.md`へ。
- OTAでQtのversionを上げる: `migration/qt-version-upgrade.md`へ。Qtとapplicationの更新単位の判断を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
