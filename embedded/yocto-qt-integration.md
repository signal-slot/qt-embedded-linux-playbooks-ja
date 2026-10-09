# YoctoとQtのintegration問題を調査する

## 目的
Yocto上のQtのbuild、packaging、runtime、graphics問題について、application recipe、Qt recipe（meta-qt5/meta-qt6）、BSP/vendor layer、image、SDK、runtimeのどれが原因かをbitbakeのintrospectionで切り分ける。そのうえで修正し、buildとruntimeで検証する。
このPlaybookは、既にあるYocto環境とimageの問題を調べて直す「調査」の側である。Yocto環境とQt入りimageを新しく作る「構築」は`environment/setup-yocto-qt.md`、製品applicationのrecipe化、image統合、OTA配布は`embedded/yocto-app-integration-ota.md`で行う。

## 前提条件
- Yocto build環境（`oe-init-build-env`済みのshell）で`bitbake`、`bitbake-layers`、`oe-pkgdata-util`を実行できる。`devtool`は手順6で使い、無い場合はその手順を「未判定」とする。
- 対象imageのbuild済みの`TMPDIR`（または`sstate`）があり、`DEPLOY_DIR_IMAGE`（手順5で`bitbake -e <image>`から取る）にimageとmanifestがある。`TMPDIR`はDISTROの設定（例: `tmp-glibc`）で変わるので、`tmp/deploy/images/<machine>/`と決め打ちしない（`environment/setup-yocto-qt.md`の手順1、4と同じ）。無い場合は`bitbake <image>`の所要時間を見積もり、userの承認を得てから実行する。
- targetへsshで入れ、package managerの照会（`opkg`/`rpm`/`dpkg`）ができる。入れない場合は手順8を「未判定」とする。target上の道具（`timeout`の実装、`ldd`、`scp`、証拠の持ち帰り方法）は、`COMMON-QT.md`の「target上の道具」に従って手順8の前に確認する。
- layer（`meta-*`）とapplication recipeの変更はuserの依頼範囲に限り、`conf/local.conf`の変更も依頼範囲に含まれる場合だけ行う。`devtool modify`はworkspace layerを`bblayers.conf`へ追加するので、userの承認を得てから実行する。
- targetへのdeploy、flash、rebootは操作ごとにuserの承認を得る。

## 入力
- 症状（build失敗のtask名、imageに無いfile、runtimeで読めないplugin、QPAやGL/Vulkanが無効、GStreamerのdecoderやVPU pluginが無い）と出力。
- 第三者library（Qt以外）のversion更新を`maintenance/upgrade-dependencies.md`から受けた場合は、対象recipe名、現在と更新後の`PV`/`SRCREV`、更新の理由（CVE、機能）。
- Yocto release、`MACHINE`、`DISTRO`、meta-qt5かmeta-qt6か、対象Qt version。語の意味（layer、recipe、`PACKAGECONFIG`、`-plugins`/`-qmlplugins`/`-tools` package、`RRECOMMENDS`）は`GLOSSARY.md`の「Yocto」を参照する。
- 前のPlaybook（`embedded/bring-up-new-board.md`、`embedded/eglfs-debugging.md`、`embedded/wayland-debugging.md`等）の`ldd`出力や`QT_DEBUG_PLUGINS=1`のlog。

## 実行手順
build host側のcode blockは、`oe-init-build-env`済みの同じshellで実行し、`$EV`を引き継ぐ。

1. evidence directoryを初期化し、症状を分類する。build失敗（`do_fetch`/`do_configure`/`do_compile`/`do_package`）、packaging（fileがpackageに入らない、imageに入らない）、runtime（fileはあるが動かない）、SDK（host側でlinkできない）のどれかを`decision-log.md`へ書く。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/yocto-qt-integration"; mkdir -p "$EV"
   ```
2. layerとrecipeの出所を記録する。
   ```bash
   set -o pipefail
   bitbake-layers show-layers 2>&1 | tee "$EV/layers.txt"
   bitbake-layers show-recipes 'qt*' 2>&1 | tee "$EV/recipes.txt"
   bitbake-layers show-appends qtbase 2>&1 | tee "$EV/appends.txt"
   bitbake-layers show-overlayed 2>&1 | tee "$EV/overlayed.txt"
   for l in $(awk 'NR>3 {print $2}' "$EV/layers.txt"); do echo "$l $(git -C "$l" log -1 --format=%h 2>/dev/null)"; done | tee "$EV/layer-commits.txt"
   ```
   `show-recipes`でqtbaseがどのlayerのどのversionから来るか、`show-appends`でどのbbappendが効くか、`show-overlayed`でvendor layerがQt recipeを上書きしていないかを確認する。vendor layerのbbappendがQtへpatchを当てている場合（bbappendの`SRC_URI`に`.patch`がある）は、以降の分類で「Qt（upstream）」と「Qt（vendor patch適用）」を分け、patchの一覧を`vendor-patches.txt`に書く。顧客やvendorへの説明では、vendor patch適用のQtで起きた問題をupstreamのQtの問題と書かない。
   ```bash
   set -o pipefail
   for f in $(awk '/\.bbappend$/ {print $1}' "$EV/appends.txt"); do echo "== $f"; grep -n -E 'SRC_URI|\.patch' "$f"; done 2>&1 | tee "$EV/vendor-patches.txt"
   ```
3. 変数を展開して確認する。
   ```bash
   set -o pipefail
   bitbake -e qtbase > "$EV/qtbase.env" 2>&1
   grep -E '^(PACKAGECONFIG|DISTRO_FEATURES|MACHINE_FEATURES|PV|SRCREV|FILE|B|D|PKGD|PKGDEST|WORKDIR|PREFERRED_PROVIDER_virtual/egl|PREFERRED_PROVIDER_virtual/libgles2|PREFERRED_PROVIDER_virtual/libgbm)=' "$EV/qtbase.env" | tee "$EV/qtbase-vars.txt"
   ```
   `qtbase.env`では、各変数の値の直前に、どのfileのどの行がその値を決めたかがcommentで出る。
   ```text
   # $PACKAGECONFIG [3 operations]
   #   set /<path>/meta-qt6/recipes-qt/qt6/qtbase_git.bb:<行>
   #     "<そのfileで設定した値>"
   ```
   `#   <操作> <file>:<行>`の行（操作は`set`、`append`、`override[...]`等）を上から読み、最後に値を変えたfileをvendor layerか自分のlayerかで分ける。最後の`PACKAGECONFIG="..."`の行が展開後の値である。
   Wayland client pluginの設定はQt versionで見るrecipeが違う。
   - Qt 5.15とQt 6.9以前: client pluginはqtwaylandにあるので、`bitbake -e qtwayland > "$EV/qtwayland.env" 2>&1`を実行し、`^PACKAGECONFIG=`行に`wayland-client`があるかを確認する。
   - Qt 6.10以降: client plugin（`libqwayland.so`）はqtbaseでbuildされる。`qtbase-vars.txt`の`PACKAGECONFIG`と手順4のqtbaseのconfigure summaryの`Wayland`行を見る。meta-qt6 v6.10.2の`qtbase_git.bb`は、`DISTRO_FEATURES`に`wayland`があれば`PACKAGECONFIG`へ`wayland`を入れる。meta-qt6 v6.8.3/v6.9.3の`qtbase_git.bb`にも`PACKAGECONFIG[wayland]`はあるが、その版のqtbaseにはwayland platform pluginのsourceが無いので、6.9以前はqtwayland側を見る。vendor layerが値を上書きしている場合は、上の`#   <操作> <file>:<行>`の行で設定元を確認する。
   pass: `DISTRO_FEATURES`に必要な`opengl`、`wayland`、`vulkan`があり、`PACKAGECONFIG`に期待する項目（例: `eglfs`、`gbm`、`kms`、`gles2`、`libinput`、`vulkan`、`wayland`）が含まれる。
   fail: 項目が無い。`qtbase.env`の該当行の直前にある`#   <操作> <file>:<行>`のcomment行から、どのfileが値を決めたかを記録する。
4. configure summaryを確認する。`B`（build directory）は手順3の`qtbase-vars.txt`の値を使い、devshellは使わない（対話terminalを開くので、非対話のagentでは実行できない）。
   ```bash
   set -o pipefail
   B_DIR="$(sed -n 's/^B="\(.*\)"$/\1/p' "$EV/qtbase.env")"; T_DIR="$(sed -n 's/^T="\(.*\)"$/\1/p' "$EV/qtbase.env")"
   echo "B=$B_DIR T=$T_DIR" | tee "$EV/build-dirs.txt"
   cp "$B_DIR/config.summary" "$EV/config.summary" 2>&1 | tee -a "$EV/build-dirs.txt"
   grep -E 'EGL|OpenGL|Vulkan|EGLFS|KMS|GBM|libinput|evdev|XCB|Wayland' "$EV/config.summary" | tee "$EV/configure-summary.txt"
   ```
   `config.summary`はQt 5.15とQt 6の両方でbuild directoryに書かれ、`EGLFS ................................ yes`のような行で判定する。`$B_DIR`が無い（`rm_work`で消えた、sstateから復元した）場合は、`$T_DIR/log.do_configure`の`Configure summary:`以降を代わりに使う。どちらも無い場合は「未判定」とし、`bitbake -c configure qtbase`の再実行を見積もってuserに確認する。
   summaryが`no`の理由は次で読む。
   - Qt 6: `"$B_DIR/CMakeCache.txt"`の`QT_FEATURE_<name>:INTERNAL=`行と、`$T_DIR/log.do_configure`の`CMake Warning`/`Could NOT find`行を引用する。
   - Qt 5.15: `"$B_DIR/config.log"`の`Checking for <name>... no`の直前のerror行を引用する。
   `PACKAGECONFIG`に項目があるのに`no`なら、依存（`virtual/egl`、`libdrm`、`libinput`等）がsysrootに無いので、`DEPENDS`と`PREFERRED_PROVIDER`を手順3の値と突き合わせる。
5. imageとpackageの中身を確認する。
   ```bash
   set -o pipefail
   bitbake -e <image> | grep -E '^(IMAGE_INSTALL|DEPLOY_DIR_IMAGE|SDK_DEPLOY|IMAGE_LINK_NAME)=' | tee "$EV/image-install.txt"
   DEPLOY_DIR_IMAGE=$(sed -n 's/^DEPLOY_DIR_IMAGE="\(.*\)"/\1/p' "$EV/image-install.txt"); IMAGE_LINK_NAME=$(sed -n 's/^IMAGE_LINK_NAME="\(.*\)"/\1/p' "$EV/image-install.txt")
   ls "$DEPLOY_DIR_IMAGE/$IMAGE_LINK_NAME.manifest" | tee "$EV/manifest-path.txt"   # 0件ならimage名かbuild状態の誤り。「packageが無い」と判定しない
   grep -i qt "$DEPLOY_DIR_IMAGE/$IMAGE_LINK_NAME.manifest" | tee "$EV/image-manifest.txt"
   oe-pkgdata-util find-path '*/platforms/libqeglfs.so' 2>&1 | tee "$EV/find-path.txt"
   # QML moduleの例: QtQuick.Controlsが「is not installed」になるとき
   oe-pkgdata-util find-path '*/qml/QtQuick/Controls/qmldir' 2>&1 | tee -a "$EV/find-path.txt"
   oe-pkgdata-util list-pkg-files qtbase-plugins 2>&1 | tee "$EV/pkg-files.txt"
   oe-pkgdata-util lookup-recipe <package> 2>&1 | tee -a "$EV/find-path.txt"
   ```
   GStreamerのelementが無い症状では、`oe-pkgdata-util find-path '*/gstreamer-1.0/libgst<名前>.so'`で同じようにpackageを特定する（gst-libav、vendorのVPU pluginのpackage名はlayerで違うので決め打ちしない）。
   `find-path`にglobを渡せない版では、`oe-pkgdata-util find-path --help`で書式を確認し、`pkg-files.txt`から実際のplugin pathを取ってから絶対pathで指定する。plugin pathはmeta-qt5とmeta-qt6で異なるので、`/usr/lib/plugins`を決め打ちしない。`find-path`で欠けているfileがどのpackageに入るかを特定し、そのpackageが`image-manifest.txt`にあるかで「packagingの問題」と「imageに入れていない問題」を分ける。`find-path.txt`が0件ならfileがどのpackageにも入っていないので、手順4のconfigure summaryへ戻る。meta-qt6とmeta-qt5は、QML moduleを`<recipe名>-qmlplugins`（例: `qtdeclarative-qmlplugins`）、Qt pluginを`<recipe名>-plugins`に分け、本体からは`RRECOMMENDS`でしか引かない。`qml`、`qtpaths`等のtoolは`<recipe名>-tools`に入る。`no-recommendations`や`BAD_RECOMMENDATIONS`があるimageでは、これらを`IMAGE_INSTALL`に明示する。
6. recipeを変更して試す場合は`devtool`を使う。`devtool modify`はworkspace layerを`bblayers.conf`へ追加し、sourceをworkspaceへ展開するので、userの承認を得てから実行する。
   ```bash
   set -o pipefail
   # 承認を得てから実行する:
   devtool modify qtbase 2>&1 | tee "$EV/devtool-modify.log"
   devtool build qtbase 2>&1 | tee "$EV/devtool-build.log"
   devtool reset qtbase 2>&1 | tee "$EV/devtool-reset.log"
   ```
   `devtool deploy-target qtbase root@<target>`はtargetへのdeployなので、userの承認を得てから実行する。
7. 修正をbbappendで行う。userの依頼範囲のlayerに`qtbase_%.bbappend`を作る。
   ```bash
   cat > <layer>/recipes-qt/qt6/qtbase_%.bbappend <<'EOF'
   PACKAGECONFIG:append = " vulkan"
   EOF
   git -C <layer> diff --stat; git -C <layer> status --short | tee "$EV/fix-files.txt"
   bitbake qtbase 2>&1 | tee "$EV/build-verify.log"; echo "exit=${PIPESTATUS[0]}" | tee -a "$EV/build-verify.log"
   ```
   Yocto 3.4（honister）より前は`PACKAGECONFIG_append`の旧override構文を使う。imageへpackageを足す場合は`IMAGE_INSTALL:append = " qtbase-plugins"`を依頼範囲のimage recipeか`local.conf`に書く。`DISTRO_FEATURES`の変更はdistro全体に影響するので、`decision-log.md`に影響範囲を書いてからuserに確認する。
   meta-qt6ではrecipeのdirectoryが`recipes-qt/qt6/`、meta-qt5では`recipes-qt/qt5/`で、`qtbase_git.bb`が本体である。bbappendとconfの差分は`git -C <layer> diff > "$EV/fix.diff"`で保存する。image全体の再buildは所要時間を見積もり、userの承認を得てから`bitbake <image>`を実行する。
   第三者library（Qt以外）のversion更新は、依頼範囲のlayerのbbappendで`PV`と`SRCREV`（tarballなら`SRC_URI`のchecksum）を変えるか、layerに複数versionのrecipeがあれば`PREFERRED_VERSION_<recipe名>`を`local.conf`かdistro confに書く。patchが当たるかを`bitbake -c patch <recipe>`で先に確かめ、`bitbake <recipe>`、手順5のmanifest比較の順に進める。CVEの確認はoe-coreの`cve-check` class（`INHERIT += "cve-check"`、結果は`CVE_CHECK_DIR`（既定`${DEPLOY_DIR}/cve`））で、更新前後の結果を`$EV/cve-before/`、`$EV/cve-after/`へcopyして比べる。layerのbranchごと上げる場合（Yocto releaseの更新）は影響がQt全体に及ぶので、`migration/qt-version-upgrade.md`と組み合わせ、順番を`decision-log.md`に書く。
8. runtime側を確認する。target上で次を実行する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/yocto-qt-integration"; mkdir -p "$EV"
   echo "TIMEOUT=$(readlink -f "$(command -v timeout)")" | tee "$EV/target-tools.txt"
   # plugin directory: userの指定 → Qt tool（imageに無いことが多い。meta-qt6ではqtbase-tools）→ 候補の列挙（黙って1つを選ばない）
   PLUGINS="${QT_PLUGIN_DIR:-}"
   [ -n "$PLUGINS" ] || PLUGINS="$(qtpaths6 --plugin-dir 2>/dev/null || qtpaths --plugin-dir 2>/dev/null)"
   find / -xdev -path '*/platforms/libq*.so' 2>/dev/null | tee "$EV/plugin-candidates.txt"
   { opkg list-installed 2>/dev/null || rpm -qa 2>/dev/null || dpkg -l 2>/dev/null; } | grep -i qt | tee "$EV/target-packages.txt"
   # lddが無ければCOMMON-QT.md「target上の道具」の代替（hostでreadelf -dのNEEDEDを取り、targetでls）を使う
   { echo "PLUGINS=$PLUGINS"; ls -l "$PLUGINS/platforms/"; ldd "$PLUGINS/platforms/"libq*.so | grep -E '^/|not found'; } 2>&1 | tee "$EV/target-plugins.txt"
   ```
   `PLUGINS`が空なら、`plugin-candidates.txt`の候補をすべて`decision-log.md`に書き、手順5の`pkg-files.txt`にあるpathと一致する候補をuserの確認を得て`QT_PLUGIN_DIR`に入れてやり直す。一致する候補が無ければ、imageに入ったpluginとrecipeのpathが食い違っているので、それ自体を所見として記録する。
   targetの`EVIDENCE_ROOT`はtarget上のpathで、取得後に`COMMON-QT.md`の「target上の道具」（証拠の持ち帰りの項）に従ってhostの`$EV`へcopyする。target上の`libQt*Gui.so.*`がbuild側と同じbuildかは、strip後のfile同士かbuild-idで比べる。`tmp/work/.../image/`（`${D}`）はstrip前なので比較に使わない。
   ```bash
   set -o pipefail
   # host側: target上のfileをhostへ読み出し、build-idを比べる。sftp-serverが無いtargetでは scp -O（COMMON-QT.md「target上の道具」）
   scp root@<target>:/usr/lib/libQt6Gui.so.6 "$EV/target-libQt6Gui.so.6"
   readelf -n "$EV/target-libQt6Gui.so.6" | grep 'Build ID' | tee "$EV/build-ids.txt"
   find "$(sed -n 's/^WORKDIR="\(.*\)"$/\1/p' "$EV/qtbase.env")/packages-split" -name 'libQt6Gui.so.6*' -type f -exec readelf -n {} \; | grep 'Build ID' | tee -a "$EV/build-ids.txt"
   ```
   target上のpath（`/usr/lib`か`/usr/lib64`か）は`target-plugins.txt`の`ldd`結果で確認し、Qt 5では`libQt5Gui.so.5`に置き換える。`build-ids.txt`の2行が一致すればimageは最新buildで、違えばtargetのimageが古い。flashは承認を得てから行う。build-idが無い（`readelf -n`に`Build ID`が無い）場合は、`packages-split/<pkg>/`のfileと`md5sum`で比べる。どちらの行も0件なら「未判定」とする。
9. SDKを確認する（SDKが症状に関係する場合のみ）。
   ```bash
   set -o pipefail
   SDK_DEPLOY=$(sed -n 's/^SDK_DEPLOY="\(.*\)"/\1/p' "$EV/image-install.txt")   # 手順5で bitbake -e <image> から取った値
   ls "$SDK_DEPLOY" 2>&1 | tee "$EV/sdk-files.txt"
   bitbake -e <image> | grep -E '^TOOLCHAIN_(HOST|TARGET)_TASK=' | tee "$EV/sdk-tasks.txt"
   ```
   Qt入りのSDKは、meta-qt6ではimageに`inherit populate_sdk_qt6`して`bitbake -c populate_sdk <image>`とするか、`bitbake meta-toolchain-qt6`（meta-qt5は`meta-toolchain-qt5`）で作る。SDKが無い場合、どちらも長時間のbuildなので、所要時間を見積もってuserの承認を得てから実行する。SDKを展開したshellで`. <installed-sdk>/environment-setup-*`の後に`ls "$OECORE_TARGET_SYSROOT/usr/lib/cmake/" | grep -i qt`を実行し、QtのCMake configがあるかと、`sdk-tasks.txt`にQtのdev packageが入っているかを確認する。
10. 原因層を分類し、修正後にbuildとruntimeを検証する。build側は手順4〜5を再実行する。runtime側はtargetで次を実行し、logをhostへ持ち帰って`scripts/check_plugin_load.sh`で判定する（`COMMON-QT.md`の「plugin loadの判定」）。exitは`timeout`の実装で読む（GNU coreutilsは124、busyboxは143）。
    ```bash
    set -o pipefail
    # target上
    QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 QT_LOGGING_RULES="qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.plugin.debug=true" \
      QT_QPA_PLATFORM=<qpa> timeout 30s <app> > "$EV/runtime-verify.log" 2>&1; echo "exit=$?" | tee -a "$EV/runtime-verify.log"
    # host上（runtime-verify.logを持ち帰った後）。exit 0=pass、1=fail、2=未判定
    sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/runtime-verify.log" <qpa> <target Qtのversion> | tee "$EV/plugin-load-check.txt"
    ```
    修正がlicenseに関わるpackage（Qt moduleやGStreamer pluginの追加）を含む場合は、imageのlicense manifestを`deployment/release-readiness.md`の手順11の照合へ回す。

## 判定基準
- pass: 原因層（application recipe / Qt recipe（upstream） / Qt recipe（vendor patch適用） / BSP・vendor layer / image / SDK / runtime）が1つに特定され、根拠（`qtbase.env`の設定元file、`vendor-patches.txt`、`configure-summary.txt`の行、`find-path.txt`の結果、`build-ids.txt`）が`evidence.md`にあり、修正後の`build-verify.log`がexit 0で、`plugin-load-check.txt`の最後の行が`result=pass`である。
- fail: 修正後も`configure-summary.txt`の該当項目が`no`、または`image-manifest.txt`に必要packageが出ない。
- 未判定: targetに入れずruntime検証ができない、`config.summary`も`log.do_configure`も無い、buildに必要な時間をuserが許可しない、`plugin-load-check.txt`が`result=undetermined`。
- 人が確認する3点:
  - `qtbase.env`の該当変数の直前の`#   <操作> <file>:<行>`の行。報告が「vendor layerが上書きしている」なら、最後に値を変えたfileがvendor layerのpathか。
  - `find-path.txt`と`image-manifest.txt`。欠けたfileのpackage名が`find-path.txt`にあり、そのpackageが`image-manifest.txt`に無いことで「imageに入れていない」と言えるか（`find-path.txt`が0件なら「packagingの問題」側）。
  - （PMが確認できる点）`build-ids.txt`の2行が一致するか（一致しないのに「修正済み」と報告していないか）。license manifestが変わった場合、`decision-log.md`に法務へ回した日付があるか。

## 証拠
- `<evidence-root>/yocto-qt-integration/`（`$EV`）に保存する。
- `layers.txt`、`recipes.txt`、`appends.txt`、`overlayed.txt`、`layer-commits.txt`、`qtbase.env`、`qtbase-vars.txt`、`qtwayland.env`（Qt 6.9以前）、`build-dirs.txt`、`config.summary`、`configure-summary.txt`、`image-install.txt`、`image-manifest.txt`、`find-path.txt`、`pkg-files.txt`、`vendor-patches.txt`、`fix.diff`（bbappendとconfの変更）、`build-verify.log`、`target-packages.txt`、`target-plugins.txt`、`build-ids.txt`、`runtime-verify.log`、`plugin-load-check.txt`。第三者libraryの更新では`cve-before/`と`cve-after/`。
- 必須の共通file: `environment.yaml`（Yocto release、`MACHINE`、`DISTRO`、layerのcommit、Qt version、target上の`timeout`の実装）、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- `bitbake -e`のhistory comment: bitbake lib/bb/data_smart.py `VariableHistory.emit`（kirkstone版で`#\n# $%s [%d operations]`と`#   %s %s:%s%s`の書式を確認）。
- Wayland client pluginの場所: 6.5.3、6.8.3、6.9.3の`qtbase`には`src/plugins/platforms/wayland`が無く、`qtwayland/src/plugins/platforms/qwayland-egl`等がある。6.10.2 qtbase/src/plugins/platforms/wayland/CMakeLists.txt:130、feature `wayland`は qtbase/src/gui/configure.cmake:1528-1530（label `Wayland`）。移動は6.9.3と6.10.2の間。
- meta-qt6のwayland設定: v6.5.3/v6.8.3/v6.9.3 recipes-qt/qt6/qtwayland_git.bb の`PACKAGECONFIG[wayland-client] = "-DFEATURE_wayland_client=ON,..."`。v6.10.2 recipes-qt/qt6/qtbase_git.bb:61（`PACKAGECONFIG_GRAPHICS`へ`wayland`）、:149（`PACKAGECONFIG[wayland]`）。v6.8.3 同:144、v6.9.3 同:143。
- `config.summary`: 5.15.19 qtbase/mkspecs/features/qt_configure.prf:1897、6.10.2 qtbase/cmake/QtBuildInformation.cmake:182。`QT_FEATURE_<name>:INTERNAL`: 6.10.2 qtbase/cmake/QtFeature.cmake:346。
- package分割: meta-qt6 6.8/v6.10.2 recipes-qt/qt6/qt6.inc:40（`PACKAGE_BEFORE_PN`）、:46-49（`RRECOMMENDS`）、:56-58（`-qmlplugins`）、:60（`-tools`）。meta-qt5 kirkstone recipes-qt/qt5/qt5.inc:53、:60-63。plugin directory: meta-qt6 6.8 classes/qt6-paths.bbclass:12（`${libdir}/plugins`）。
- Qt入りSDK: meta-qt6 recipes-qt/meta/meta-toolchain-qt6.bb:6。
- plugin loadの判定規則: `scripts/check_plugin_load.sh`の冒頭comment。
- `cve-check`: oe-core scarthgap meta/classes/cve-check.bbclass:49（`CVE_CHECK_DIR ??= "${DEPLOY_DIR}/cve"`）、:50-51（recipeごとの結果file）。kirkstoneにも同じclassがある（meta/classes/cve-check.bbclass）。
- `loaded library`: 5.15.19 qtbase/src/corelib/plugin/qlibrary.cpp:587、6.10.2/6.9.3/6.8.3 同:538-540、6.5.3 同:524-526。`Successfully loaded Qt platform plugin`: 6.10.2 qtbase/src/gui/kernel/qguiapplication.cpp:1326（6.5.3 同:1264）。
- busyboxの`timeout`のexit code: `embedded/bring-up-new-board.md`の「根拠」。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: build環境に入れない、`devtool modify`・長時間build・deploy/flashの承認待ち、同じ修正を3回試して同じ結果。
- escalation: vendor layerがQt recipeやGPU driver recipeを上書きしており、vendorの意図を確認する必要がある。`DISTRO_FEATURES`の変更が製品全体に影響し、engineering reviewが必要。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 3〜10時間（imageの再buildとSDKのbuildはそれぞれ1時間を超える）、人の指示と確認 1〜3時間、承認待ちの暦日 1〜3日（`devtool modify`、長時間build、deploy/flashの承認）。`sstate`の有無で再buildの時間が数倍変わる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=build・部品構成・実行の問題が直ったか、2行目=原因の側（application recipe／Qt upstream／Qt vendor patch適用／BSP・vendor layer／image）の見立てと確度、3行目=回避策の有無と検証済みか、4行目=量産への影響（image再buildの要否、OTAで直せるか、同梱software一覧（license manifest）の変化）、5行目=恒久策の工数と暦日、vendorへの問い合わせの有無、6行目=risk上位3つ（BSP更新での再発、license manifestの変化）、7行目=恒久策をどの層で入れるか（自社layerかvendorへの依頼か）、判断者と期限、8行目=担当と次の報告日。
- `COMMON.md`の報告8項目。
- 原因層の分類と根拠。
- 修正内容（bbappend、conf、image recipeのdiff）と影響範囲。
- build検証とruntime検証の結果。

## 次のPlaybook
- package構成は正しいがruntimeでeglfs/waylandが失敗: `embedded/eglfs-debugging.md`または`embedded/wayland-debugging.md`へ。`pkg-files.txt`と`runtime-verify.log`を引き継ぐ。
- GPU driver recipeやversionの問題: `embedded/gpu-driver-investigation.md`へ。`qtbase-vars.txt`の`PREFERRED_PROVIDER`行を引き継ぐ。
- Qtのbuild自体が失敗: `debugging/investigate-build-failure.md`へ。`log.do_configure`/`log.do_compile`のpathを引き継ぐ。
- 製品用に最小のQt構成を作る: `deployment/build-custom-qt-runtime.md`へ。`configure-summary.txt`を引き継ぐ。
- Yocto環境そのものを作る段階: `environment/setup-yocto-qt.md`へ。
- 製品applicationのrecipe、imageへの統合、OTA bundleの問題: `embedded/yocto-app-integration-ota.md`へ。`image-manifest.txt`と`build-ids.txt`を引き継ぐ。
- Qt moduleやGStreamer pluginの追加でimageのlicense構成が変わった: `deployment/release-readiness.md`の手順11へ。`image-manifest.txt`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
