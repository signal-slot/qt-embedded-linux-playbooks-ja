# Qt EGLFSをdebugする

## 目的
embedded Linux上のeglfsが、plugin load、device integration選択、DRM device、mode設定、EGL初期化、surface/context作成、scene graph初期化、presentation、inputのどのstageで失敗しているかをlogの文言で特定し、修正または回避策を検証する。

## 前提条件
- boardへsshまたはserial consoleで入れ、`/dev/dri/`と`/dev/input/`へアクセスできるuserで作業できる。
- target上の道具（`timeout`の実装、`ldd`、shell、証拠の持ち帰り方法）を、`COMMON-QT.md`の「target上の道具」に従って最初に確認し、`environment.yaml`に書く。`embedded/bring-up-new-board.md`から来た場合は、その`env.txt`の`TO_EXIT`を引き継ぐ。
- `libqeglfs.so`と`egldeviceintegrations/`がboard上にあり、`QT_DEBUG_PLUGINS=1`でlogを取れる。
- `modetest`、`eglinfo`、`kmscube`のうち1つ以上がboardにある。無い場合はStage C〜Eの非Qt controlを「未判定」とする（imageへの追加は`COMMON-QT.md`の「target上の道具」のrecipe名で依頼する）。各toolのflagは対象環境で`--help`を実行して確認する。非KMS integration（`eglfs_viv`、`eglfs_mali`、`eglfs_brcm`等）では、kmscubeとGBM platformは構成上動かないので、BSP付属のvendor EGL demoか`eglinfo`の`Default display`を非Qt controlにする。
- 非Qt GLが動くことを示す結果（`embedded/bring-up-new-board.md`のStage 5相当）がある。無い場合は手順8（Stage E）で取得する。
- eglfsはDRM masterを取るので、稼働中の製品applicationやcompositorがある場合、その停止はuserの承認を得てから行う。電源断、reboot、入力の注入、group変更も操作ごとに承認を得る。

## 入力
- 失敗するcommand、環境変数、出力全文。
- Qt version（5.15か6.x）、期待するdevice integration（`GLOSSARY.md`の「device integration（eglfs）」）、display構成（画面数、2画面なら仮想desktopか別screenか、panelの取り付け向きと回転の要否、touchの方式（静電容量/抵抗膜）とdevice）。期待integrationが分からない場合は、手順1の`plugins.txt`にある`egldeviceintegrations/`の一覧と、`embedded/bring-up-new-board.md`の「入力」の決め方で決め、根拠を`decision-log.md`に書く。
- 前のPlaybookの`qt-window.log`、`drm-status.txt`、`eglinfo.txt`、`kmscube.log`、`egl-integrations.txt`、`environment.yaml`。

## 実行手順
code blockはすべて同じshellで実行し、`$EV`、`$PLUGINS`、`$TO_EXIT`を引き継ぐ。`<app>`の起動は`timeout`で止め、exit codeとfail文言の有無を別々に記録する。timeoutまで生きていたときのexit codeは、GNU coreutilsでは124、busyboxでは143である（手順1で`$TO_EXIT`に入れる）。

1. evidence directoryとplugin pathを初期化し、plugin構成とlibrary依存を記録する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/eglfs-debugging"; mkdir -p "$EV"
   TO_IMPL="$(readlink -f "$(command -v timeout)")"
   case "$TO_IMPL" in *busybox*) TO_EXIT=143;; *) TO_EXIT=124;; esac
   # plugin directory: userの指定 → Qt tool → 候補の列挙（黙って1つを選ばない）
   PLUGINS="${QT_PLUGIN_DIR:-}"
   [ -n "$PLUGINS" ] || PLUGINS="$(qtpaths6 --plugin-dir 2>/dev/null || qtpaths --plugin-dir 2>/dev/null || qmake6 -query QT_INSTALL_PLUGINS 2>/dev/null || qmake -query QT_INSTALL_PLUGINS 2>/dev/null)"
   find / -xdev -name libqeglfs.so 2>/dev/null | tee "$EV/plugin-candidates.txt"
   { echo "TIMEOUT=$TO_IMPL TO_EXIT=$TO_EXIT PLUGINS=$PLUGINS"; ls -l "$PLUGINS/platforms/libqeglfs.so" "$PLUGINS/egldeviceintegrations/"; } 2>&1 | tee "$EV/plugins.txt"
   # lddが無ければCOMMON-QT.md「target上の道具」の代替を使う
   ldd "$PLUGINS/platforms/libqeglfs.so" 2>&1 | grep -E 'EGL|GLES|gbm|drm|not found' | tee "$EV/ldd-eglfs.txt"
   { id; ls -l /dev/dri/; } 2>&1 | tee "$EV/drm-devices.txt"
   # integrationとQPAの選択に効く変数。未設定はunsetと書く
   for v in QT_QPA_PLATFORM QT_QPA_EGLFS_INTEGRATION DISPLAY WAYLAND_DISPLAY XDG_SESSION_TYPE QT_QPA_EGLFS_KMS_CONFIG QT_LOGGING_RULES QT_LOGGING_CONF; do eval "echo $v=\${$v-unset}"; done | tee "$EV/qpa-env.txt"
   ```
   `qpa-env.txt`の値を`environment.yaml`へ写す。build時に決まる既定integrationも記録する。決め方はversionで違う。
   - Qt 5.15: device mkspecの`qmake.conf`にある`EGLFS_DEVICE_INTEGRATION`が、`EGLFS_PREFERRED_PLUGIN`のdefineになる。
   - Qt 6: CMake変数`QT_QPA_DEFAULT_EGLFS_INTEGRATION`が決め、mkspecは関係しない。`eglfs_gbm`のfeatureが有効なら`eglfs_kms`が既定になるので、GBMとVivanteの両方があるSoC（i.MX 8等）では、意図せず`eglfs_kms`が選ばれうる。値はQtのbuild directoryの`CMakeCache.txt`（Yoctoでは`bitbake -e qtbase | grep ^B=`のdirectory）で`grep QT_QPA_DEFAULT_EGLFS_INTEGRATION`して取る。
   Yoctoでbuildしたimageでは、build hostで`bitbake-layers show-appends qtbase`を実行して`$EV/qtbase-appends.txt`に保存する。vendor layer（`meta-imx`等）の`.bbappend`とpatchがあれば、以降の分類で「Qt」を「Qt（vendor patch適用）」と書き分ける。
   `PLUGINS`が空なら、`plugin-candidates.txt`の候補をすべて`decision-log.md`に書き、製品が使う`libQt6Core.so`（Qt 5は`libQt5Core.so`）と同じprefixの候補をuserの確認を得て`QT_PLUGIN_DIR`に入れてやり直す。決められなければ「未判定」として止める。`ldd-eglfs.txt`に`not found`があれば、そのlibrary名を記録して`embedded/yocto-qt-integration.md`へ移る。
2. 全logを1回で取る。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=eglfs QT_QPA_EGLFS_DEBUG=1 QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 \
   QT_LOGGING_RULES="qt.qpa.plugin.debug=true;qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.eglfs.kms=true;qt.qpa.egldeviceintegration=true;qt.qpa.input*=true" \
   timeout 30s ./<app> > "$EV/eglfs-full.log" 2>&1; echo "exit=$?" | tee "$EV/eglfs-full.exit"
   ```
   以降のstageは、このlogのどの行で止まるかで判定する。Qt 6の`QT_DEBUG_PLUGINS`はcategoryの既定値を変えるだけで、distroやYocto imageの`qtlogging.ini`のruleが後から上書きする。そのため`QT_LOGGING_RULES`で明示し、`QT_LOGGING_DEBUG=1`が出す読み込んだrule fileの行を`evidence.md`に記録する。log文言は`qCDebug`の自由文でversionで変わるので、Stage Gでは可能ならpublic APIのprobe（`QGuiApplication::platformName()`、`QQuickWindow::graphicsApi()`）も使う。

   eglfsの初期化失敗の多くは`qFatal`である（`Could not open egl display`、`Could not initialize egl display`、`EGLFS: OpenGL windows cannot be mixed with others.`）。`qFatal`ではprocessがabortしexit 134（とcore dump）になる。この組（exit 134と文言）はeglfsの初期化失敗または構成の問題として扱い、`debugging/investigate-crash.md`の「134=abort」の分類に入れない。
3. Stage A（plugin load）を判定する。
   判定は`scripts/check_plugin_load.sh`で行う（`COMMON-QT.md`の「plugin loadの判定」をscriptにしたもの。`loaded library`の語順の違い（Qt 5.15〜6.3は`loaded library "<path>"`、Qt 6.4以降は`"<path>" loaded library`）と`unloaded library`の除外を含む）。targetで実行するときは、`$EV/eglfs-full.log`をhostへ持ち帰って実行するか、scriptをtargetの`$EV`へcopyする（転送は承認対象）。`PLAYBOOKS`はこのPlaybook集のpath、`<Qt version>`は`environment.yaml`に書いた実行中のQtのversion（例: `5.15.19`、`6.8.3`）である。
   ```bash
   set -o pipefail
   sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/eglfs-full.log" eglfs "<Qt version>" | tee "$EV/stage-a.txt"; echo "check=$?" | tee -a "$EV/stage-a.txt"
   ```
   - pass: exit 0（`result=pass`）。Qt 6.4以降は`Successfully loaded Qt platform plugin "eglfs"`、Qt 5.15とQt 6.0〜6.3はdlopenの行があり、fail文言が無いことを示す。
   - 未判定: exit 2。`stage-a.txt`の`rule-file:`の行に、ruleを`false`にするfile（distroやYocto imageの`qtlogging.ini`等）が無いかを見る。
   - fail: exit 1。`reason=`で分ける。`library-load-error`（`Cannot load library`）なら手順1の`ldd`結果が原因。`found-but-integration-failed`（`even though it was found`）なら、pluginのloadには成功しintegrationの生成で失敗しているので、Stage B〜Eへ進む。`plugin-not-found`か`mismatching-qt-version`なら次の2つを確認する。
     - Qt 6.8以降は、QPA pluginのbuild元Qtのmajor.minorが実行中のQtと一致しないと黙って除外される（6.5.3には無い）。fileがあり`ldd`も通るのに`Could not find the Qt platform plugin "eglfs"`になる場合、`stage-a.txt`の`Ignoring QPA plugin due to mismatching Qt versions <A> <B>`を確認する。この行はQt 6.8.1以降に出る（6.8.0は文言なしで除外する）。`<A>`と`<B>`は`QT_VERSION_CHECK`の値で、`printf '%06x\n' <値>`で`060a00`（6.10.0）のように読める。BSP imageに別minorのQtの`libqeglfs.so`が残っていれば、そのpackageとQt本体のpackageのversionを`decision-log.md`に書く。
     - `QT_QPA_PLATFORM_PLUGIN_PATH="$PLUGINS/platforms"`を付けて再実行する。
4. Stage B（device integration選択）を判定する。
   ```bash
   set -o pipefail
   grep -E 'EGL device integration plugin keys|Trying to load device EGL integration|Failed to load EGL device integration|Using EGL device integration' "$EV/eglfs-full.log" | tee "$EV/stage-b.txt"
   ```
   `EGL device integration plugin keys (sorted):`の行が、Qtが試す順の候補一覧である。候補の順は固定ではない。`DISPLAY`が設定されていると`eglfs_x11`が、無ければ`eglfs_kms`が先頭になり、build時の既定（手順1で記録した`EGLFS_PREFERRED_PLUGIN`。Qt 6では`QT_QPA_DEFAULT_EGLFS_INTEGRATION`の値）と`QT_QPA_EGLFS_INTEGRATION`がさらに前へ出す。指定したintegrationのloadに失敗した場合も、`Failed to load EGL device integration`を出して次のkeyへ進む。sshで`DISPLAY`を持ち込んだsessionでは、意図せず`eglfs_x11`が選ばれる。
   pass: `stage-b.txt`にkey一覧と`Using EGL device integration "<期待したkey>"`があり、強制指定した場合は`Failed to load EGL device integration "<指定したkey>"`が無い。
   fail: 期待と違うintegrationが選ばれた場合、明示して再実行する。`<key>`は`plugins.txt`の`libqeglfs-<名前>-integration.so`から取る（`eglfs_kms`、`eglfs_viv`等）。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=eglfs QT_QPA_EGLFS_INTEGRATION=<key> QT_LOGGING_RULES="qt.qpa.egldeviceintegration=true" timeout 30s ./<app> > "$EV/stage-b-forced.log" 2>&1; echo "exit=$?" | tee "$EV/stage-b-forced.exit"
   ```
   `QT_QPA_EGLFS_INTEGRATION=none`はdevice integration無しでfbdevにfallbackする設定なので、KMS boardでは診断用controlにだけ使う。
5. Stage C（DRM deviceとpermission）を判定する。非KMS integrationでは「対象外」とし、vendorのdevice node（`/dev/galcore`、`/dev/mali0`、`/dev/fb0`）のpermissionだけを同じ方法で確認する。
   fail: `Could not open DRM device`が出る。
   ```bash
   set -o pipefail
   { ls -l /dev/dri/card* /dev/dri/renderD* /dev/galcore /dev/mali0 /dev/fb0; id | grep -o -E 'video|render'; } 2>&1 | tee -a "$EV/drm-devices.txt"
   ```
   `crw-rw---- root video`に対してuserが`video` groupに無ければ、userの承認を得てから`usermod -aG video,render <user>`を実行し、再loginする。card0がdisplayを持たないboard（GPU render nodeとdisplay controllerが別device）では、`QT_QPA_EGLFS_KMS_CONFIG`でdeviceを指定する。
   ```bash
   set -o pipefail
   cat > "$EV/kms.json" <<'EOF'
   { "device": "/dev/dri/card1", "hwcursor": false, "pbuffers": true,
     "outputs": [ { "name": "HDMI1", "mode": "1920x1080" }, { "name": "LVDS1", "mode": "off" } ] }
   EOF
   QT_QPA_EGLFS_KMS_CONFIG="$EV/kms.json" QT_QPA_PLATFORM=eglfs QT_LOGGING_RULES="qt.qpa.eglfs.kms=true" timeout 30s ./<app> > "$EV/kms-config.log" 2>&1; echo "exit=$?" | tee "$EV/kms-config.exit"
   ```
   `name`はsysfsのconnector名（`card0-HDMI-A-1`）ではなく、Qt側の`<type><type_id>`形式で書く。名前は推測せず、`qt.qpa.eglfs.kms=true`のlogに出る`"<name>" mode count:`の行から取る。Qtの名前表は`DSI`までで、`HDMI1`、`LVDS1`、`DSI1`、`DP1`、`eDP1`のようになり、表より後のtype（DPI、Writeback、SPI、USB等）は`UNKNOWN<type_id>`になる。`mode`には`off`、`current`、`preferred`、`skip`、`WxH`、`WxH@vrefresh`、modeline文字列を書ける（https://doc.qt.io/qt-6/embedded-linux.html の「EGLFS with the eglfs_kms backend」）。`skip`はconnectorを切断扱いにして無視し、`off`はmodeを変えてdisplayを消す。
6. Stage D（connectorとmode）を判定する。この判定はKMS系integration（`eglfs_kms`、`eglfs_kms_egldevice`）だけに使い、非KMS integrationでは「対象外」とする。語の意味は`GLOSSARY.md`の「DRM/KMS」を参照する。
   ```bash
   set -o pipefail
   grep -E 'mode count:|Selected mode|Skipping disconnected output|No modes available for output|Invalid mode' "$EV/eglfs-full.log" | tee "$EV/stage-d.txt"
   ```
   pass: `stage-d.txt`に期待するconnectorの`"<name>" mode count:`と`Selected mode`の行がある。
   fail: `Skipping disconnected output`、`No modes available for output`、`Invalid mode`が出る。`modetest.txt`の出力と突き合わせ、`QT_QPA_EGLFS_KMS_CONFIG`の`outputs`で指定する。
   起動後に画面が黒いままで、他のprocess（weston等）が直前にmodeを設定していた場合の対処はintegrationで違う。
   - `eglfs_kms_egldevice`（NVIDIA EGLDevice/EGLStream）: `QT_QPA_EGLFS_ALWAYS_SET_MODE=1`で再実行する。この変数を読むのは`eglfs_kms_egldevice`だけである。documentationは一般的に書いているが、実装は`eglfs_kms`では読まない。
   - `eglfs_kms`（GBM）: 最初のflipで、同じframebufferと同じmodeが既に設定されている場合を除いてmodeを設定する（logは`Setting mode for screen <name>`）。`QT_QPA_EGLFS_ALWAYS_SET_MODE`は効かない。候補は次の3つで、1つずつ試して結果を記録する。
     - `QT_QPA_EGLFS_KMS_ATOMIC=1`でatomic mode settingを使う（logは`Atomic enabled`）。driverがatomicを報告しない場合は`Atomic reported as supported`が出ず、効かない。
     - KMS configの`"mode"`を`"current"`、`"preferred"`、明示の`"WxH@vrefresh"`に変える。
     - `QT_QPA_EGLFS_KMS_PLANE_INDEX=<n>`で使うplaneを指定する（logは`Forcing plane index`）。sourceのcommentはEGLDevice/EGLStream向けで`eglfs_kms`ではおそらく役に立たないと書いているので、他の2つで変わらない場合にだけ試す。
   - `Could not set DRM mode for screen <name>`（qErrnoWarning）が出ていれば、modeの設定がkernelに拒否されている。行末のerrnoと`modetest.txt`のmode一覧を突き合わせる。errnoが`Permission denied`（`EACCES`）なら、modeが不正なのではなく、他のprocess（psplash、plymouth、compositor、前に起動したQt app）がDRM masterを握っている可能性が高い（経験則）。Qtは`drmSetMaster`/`drmDropMaster`を呼ばず、先にDRM deviceを開いたprocessがmasterのままになる。`fuser -v /dev/dri/card*`（無ければ`ls -l /proc/*/fd 2>/dev/null | grep /dev/dri`）で開いているprocessを`$EV/drm-holders.txt`へ記録し、起動順の直し方は`embedded/bring-up-new-board.md`の起動unitの手順（splashとの順序）に従う。processの停止は承認対象である。
   fontや部品の大きさが期待と違う場合はEDIDのphysical sizeが0の可能性があるので、`QT_QPA_EGLFS_PHYSICAL_WIDTH=<mm> QT_QPA_EGLFS_PHYSICAL_HEIGHT=<mm>`を付けて再実行し、`Physical size is`の行と見た目の差を記録する。2画面では環境変数ではなく、KMS configの各outputの`physicalWidth`/`physicalHeight`で与える。
7. Stage D2（2画面の節）。入力の画面数が2以上の場合だけ実行し、1画面なら「対象外」と記録する。最初に、userと次のどちらにするかを決めて`decision-log.md`に書く。
   - 仮想desktop（既定）: 全outputが1つの大きな`QScreen`群になり、windowは座標で画面をまたぐ。mouse cursorを画面間で動かす製品向けである。
   - 別screen: `"separateScreens": true`で、各outputが独立した`QScreen`になる。画面ごとに別のfull screen windowを出す製品（運転席と助手席、操作panelと案内表示）向けである。eglfsは1 screenにOpenGL windowを1つしか持てないので、Qt Quickの画面を2つ出すならこちらにし、各windowを`QWindow::setScreen()`（QMLでは`Window.screen`）で割り当てる。
   KMS系integrationの例を示す。`name`はStage Dの`mode count:`の行から取る。
   ```bash
   set -o pipefail
   cat > "$EV/kms-dual.json" <<'EOF'
   { "device": "/dev/dri/card1", "hwcursor": false, "separateScreens": true,
     "outputs": [
       { "name": "HDMI1", "mode": "1920x1080", "virtualIndex": 0, "primary": true },
       { "name": "LVDS1", "mode": "1280x800", "virtualIndex": 1, "touchDevice": "/dev/input/event2" } ] }
   EOF
   QT_QPA_EGLFS_KMS_CONFIG="$EV/kms-dual.json" QT_QPA_PLATFORM=eglfs QT_LOGGING_RULES="qt.qpa.eglfs.kms=true;qt.qpa.input*=true" timeout 30s ./<app> > "$EV/kms-dual.log" 2>&1; echo "exit=$?" | tee "$EV/kms-dual.exit"
   grep -E 'mode count:|Selected mode|virtual position is|separateScreens:|OrderedScreen' "$EV/kms-dual.log" | tee "$EV/stage-d2.txt"
   ```
   - `virtualIndex`は仮想desktopで左から（`"virtualDesktopLayout": "vertical"`なら上から）並べる順、`virtualPos`は`"0, 1080"`のような左上座標の明示、`primary`は`QGuiApplication::primaryScreen()`にするoutputである。仮想desktopでは`separateScreens`を書かない（既定false）。documentation（emb-linux.qdoc）は「仮想desktopを無効にするには`separateScreens`を`false`に」と書いているが、実装は`true`で別screenになる。
   - 各outputのtouchは`"touchDevice": "/dev/input/event<N>"`で割り当てる（Stage Iの2画面の項）。
   - 仮想desktopでは全outputを同じ解像度にする（documentationの推奨。違うとcursorの動きが崩れる）。
   - 1画面だけを使う簡易な方法として、`QT_QPA_EGLFS_KMS_CONNECTOR_INDEX=<n>`でconnectorを1つに絞れる。2つ目の画面を消すには、そのoutputに`"mode": "off"`を書く。
   - fbdev系の非KMS integration（`eglfs_viv`、`eglfs_mali`）は1 processで1つのframebufferしか使わない。2つ目の画面は`QT_QPA_EGLFS_FB=/dev/fb1`を付けた別processで出し、2 processの起動順と入力の割当てを製品の設計としてuserに確認する。
   pass: `stage-d2.txt`に両outputの`Selected mode`があり、仮想desktopでは`OrderedScreen(...)`の並び（Qt 6は加えて`virtual position is`の行）が期待どおりで、userが各画面に期待の内容が出たことを確認した。
   fail: 片方の画面が黒い、または内容が入れ替わっている。`name`と`virtualIndex`を`modetest.txt`と突き合わせて直す。
8. Stage E（EGL初期化）を判定する。
   fail: `Could not open egl display`または`Could not initialize egl display`が出る。どちらも`qFatal`なので、exit 134とこの文言の組で判定する。
   ```bash
   set -o pipefail
   EGL_LOG_LEVEL=debug eglinfo 2>&1 | tee "$EV/eglinfo-debug.txt"
   # KMS系integrationのみ。非KMS integrationでは実行せず、BSP付属のvendor EGL demoをtimeout付きで起動して$EV/vendor-egl-demo.logへ保存する
   timeout 30s kmscube -D /dev/dri/card<N> 2>&1 | tee "$EV/kmscube.log"   # flagは kmscube --help で確認する
   ```
   `kmscube`はDRM masterを取るので、Qt applicationやcompositorが動いている場合は停止の承認を得てから実行する。
   - KMS系integration: `eglinfo`のGBM platformが初期化できず`kmscube`も失敗するなら、Qt外の問題として`embedded/gpu-driver-investigation.md`へ移る。`kmscube`が動くなら、Qtがlinkしている`libEGL.so`と`kmscube`が使う`libEGL.so`を`ldd`（無ければ`COMMON.md`の代替）で比較し、差を`$EV/ldd-egl-compare.txt`に記録する。
   - 非KMS integration: kmscubeとGBM platformは「対象外」とする（kmscubeはGBMでsurfaceを作るので、fbdevのvendor EGLでは動かない）。`eglinfo-debug.txt`の`Default display`の節でEGL displayを初期化できず、vendor EGL demoも失敗するなら、Qt外の問題として`embedded/gpu-driver-investigation.md`へ移る。どちらかが動くなら、Qtと同じ`libEGL.so`を使っているかを上と同じ方法で比較する。
9. Stage F（surface/context作成）を判定する。
   fail: `EGLFS: OpenGL windows cannot be mixed with others.`（`qFatal`、exit 134）が出た場合は、eglfsのdocumentedな制約である。eglfsは1 screenあたりOpenGL windowを1つ持つ構成か、raster windowだけの構成しか扱えない。QQuickWindowとtop-levelのQWidget（またはQOpenGLWindowと他のwindow）を同時に出す構成で起きる。application構成の問題として扱い、`debugging/investigate-qt-framework-bug.md`へ進めない。
   fail: `EGL Error : Could not create the egl surface: error = 0x3003`のようなEGL error code、`QEGLPlatformContext: Failed to create context`、`eglMakeCurrent failed`のいずれかが出る。
   `QT_QPA_EGLFS_DEBUG=1`の`Created context for format ... with config:`は、context作成に成功した後にだけ出る。失敗したrunにはconfigの出力が無いので、boardが持つconfig一覧は、成功する構成（既定format、または`QT_QUICK_BACKEND=software`等で同じboardのeglfsが起動する構成）を`QT_QPA_EGLFS_DEBUG=2`で走らせて取る（`All EGLConfigs: count=`）。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=eglfs QT_QPA_EGLFS_DEBUG=2 timeout 30s ./<成功するsample> > "$EV/egl-configs.log" 2>&1; echo "exit=$?" | tee "$EV/egl-configs.exit"
   grep -c 'EGLConfig #' "$EV/egl-configs.log" | tee "$EV/egl-configs-count.txt"
   ```
   `egl-configs-count.txt`が0なら成功する構成が無いので「未判定」とし、`eglinfo-debug.txt`のconfig一覧で代用する。failしたappが要求したQSurfaceFormat（applicationの`QSurfaceFormat::setDefaultFormat()`の値）と、一覧にある構成（color depth、depth/stencil、renderable type）を突き合わせる。
   `QT_QPA_EGLFS_FORCE888=1`は、要求formatのRGBを各8bitに上書きするだけである。framebufferが16bppで565 configが選ばれるが888 configも一覧にある場合にだけ使い、565 configしか無いboardでは使わない。
   error codeの意味はEGL仕様の`EGL_BAD_*`定義で引き、名前を`evidence.md`へ書く。
10. Stage G（scene graph初期化、Qt Quickの場合）を判定する。語の意味は`GLOSSARY.md`の「Qt Quickの描画」を参照する。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=eglfs QSG_INFO=1 timeout 30s ./<app> > "$EV/qsg-info.log" 2>&1; echo "exit=$?" | tee "$EV/qsg-info.exit"
   grep -E 'Creating QRhi with backend|Using QRhi with backend|GL_RENDERER|render loop|Failed to' "$EV/qsg-info.log" | tee "$EV/stage-g.txt"
   ```
   ```text
   # Qt 5.15（OpenGL直）: qt.scenegraph.general: GL_RENDERER: ...
   #   fail: Failed to create OpenGL context for format QSurfaceFormat(...)
   # Qt 5.15 + QSG_RHI=1: Using QRhi with backend <name>
   # Qt 6.5〜6.10: Creating QRhi with backend OpenGL for window ...
   #   fail: Failed to initialize graphics backend for OpenGL.
   ```
   Qt 6では`QSG_RHI_BACKEND=opengl`を明示しても同じか確認する。
   `QT_QUICK_BACKEND=software`（Qt 5/6共通）で表示できる場合、EGLのdisplayとsurfaceは作れているので、scene graphのGL/RHI初期化に原因を絞る。`QSG_RENDER_LOOP=basic`（Qt 5/6共通）で挙動が変わるかも記録する。
11. Stage H（presentation）を判定する。logにerrorが無く画面が黒い、tearingがある、古いframeが残る場合がここに入る。`embedded/bring-up-new-board.md`のStage 7で「exitは`$TO_EXIT`でfail文言も無いが黒画面」だった場合は、Stage A〜Gのlogを手順2で取ったうえでここから始めてよい。
    ```bash
    set -o pipefail
    # QT_QPA_EGLFS_ALWAYS_SET_MODEはeglfs_kms_egldeviceだけで効く。eglfs_kmsではQT_QPA_EGLFS_KMS_ATOMIC=1に替える（Stage D）
    case "$(grep -o 'Using EGL device integration "[^"]*"' "$EV/eglfs-full.log" | head -1)" in
      *eglfs_kms_egldevice*) MODEVAR=QT_QPA_EGLFS_ALWAYS_SET_MODE=1;;
      *eglfs_kms*) MODEVAR=QT_QPA_EGLFS_KMS_ATOMIC=1;;
      *) MODEVAR=QT_QPA_EGLFS_FORCEVSYNC=1;;   # fbdev系integration
    esac
    for v in $MODEVAR QT_QPA_EGLFS_SWAPINTERVAL=0; do
      env QT_QPA_PLATFORM=eglfs "$v" timeout 30s ./<app> > "$EV/stage-h-${v%%=*}.log" 2>&1; echo "$v exit=$?" | tee -a "$EV/stage-h.exit"
    done
    ```
    `QT_QPA_EGLFS_FORCEVSYNC=1`はfbdev系integration（`eglfs_viv`、`eglfs_brcm`等）向けで、swap後に`FBIO_WAITFORVSYNC`を発行する。KMS integrationでは効果が無いので、上のcaseでは非KMSのときだけ試す。
    `eglfs_viv`（i.MX 6等のVivante fbdev）でtearingが出たときは、変数を試す前に`eglfs-full.log`に次のwarningがあるかを見る。
    ```bash
    set -o pipefail
    grep -E 'will set environment variable FB_MULTI_BUFFER|QT_EGLFS_IMX6_NO_FB_MULTI_BUFFER' "$EV/eglfs-full.log" | tee "$EV/stage-h-viv.txt"
    for v in FB_MULTI_BUFFER QT_EGLFS_IMX6_NO_FB_MULTI_BUFFER; do eval "echo $v=\${$v-unset}"; done | tee -a "$EV/stage-h-viv.txt"
    ```
    `eglfs_viv`は、`FB_MULTI_BUFFER`が未設定で`QT_EGLFS_IMX6_NO_FB_MULTI_BUFFER`も未設定なら、起動時に`FB_MULTI_BUFFER=2`（double bufferとvsync）を自分で設定してこのwarningを出す。warningが無く`FB_MULTI_BUFFER`が`1`なら、起動unit等でsingle bufferに固定されているのでtearingの原因になりうる。warningがあるのにtearingが出るなら、kernelのframebufferが2画面分の仮想解像度（`fbset`の`virtual`の高さ）を持つかをBSPの文書と合わせて確認する（経験則）。
    KMS configの`"hwcursor": false`でcursor描画の残像が消えるかも確認する。`QT_QPA_EGLFS_HIDECURSOR`は表示不良の診断ではなく、mouseをつないだときにcursorを出すかの製品設定なので、ここでは試さない。製品設定として`embedded/bring-up-new-board.md`の`startup-procedure.md`へ書く。
    Stage Hにはfail文言が無いので、各runの見た目（黒い/tearing/残像の有無）をuserに確認してもらい、変数ごとの結果を`decision-log.md`に書く。
12. 回転の節（縦置きpanel、上下逆の取り付け）。入力のdisplay構成に回転があるか、Stage Hで「表示はあるが向きが違う」場合に実行する。回転の手段はapplicationの種類とQPAで違うので、先にどれを使うかを決めて`decision-log.md`に書く。
    - QWidget（raster content）: `QT_QPA_EGLFS_ROTATION=90`（`180`、`-90`も可）を使う。値はsoftware描画のwidgetと標準のmouse cursorにだけ効く。
    - Qt Quick: `QT_QPA_EGLFS_ROTATION`は描画を回さない。それでも`QEglFSScreen::geometry()`は90/-90で幅と高さを入れ替えるので、設定するとsceneは回らずに画面の大きさだけが入れ替わり、はみ出しや余白になる。Qt Quickではこの変数を外し、QMLのroot Itemで回す（`rotation: 90`と、幅・高さを入れ替えて`anchors.centerIn`）。
    - Wayland: compositor側で回す（westonなら`weston.ini`の`[output]`の`transform=rotate-90`。`embedded/wayland-debugging.md`の手順7）。
    - KMSのplane rotation: Qtはplaneの`rotation` propertyを読むだけで設定しない。DRM driverやdevice treeのpanel orientationでscanoutを回せるBSPもあるが、それはkernel/BSP側の設定であり、Qtの環境変数では変わらない。採用する場合はBSPの文書と`modetest -p`のplane property一覧を`$EV/plane-props.txt`に記録する。
    ```bash
    set -o pipefail
    QT_QPA_PLATFORM=eglfs QT_QPA_EGLFS_ROTATION=90 QT_LOGGING_RULES="qt.qpa.*=true" timeout 30s ./<widgets-app> > "$EV/rotation-widgets.log" 2>&1; echo "exit=$?" | tee "$EV/rotation.exit"
    grep -E 'Invalid rotation' "$EV/rotation-widgets.log" | tee "$EV/rotation-errors.txt"
    ```
    `Invalid rotation <n> specified in QT_QPA_EGLFS_ROTATION`が出たら値が範囲外である。表示を回したら、touchも別に合わせる（Stage Iのtouchの項）。表示の回転とtouchの回転は独立に設定され、片方だけでは座標がずれる。
    pass: userが向きを確認し、画面の4隅をtouchしたときにUI上の同じ隅が反応した。採用した手段と値を`decision-log.md`と`startup-procedure.md`へ書く。
13. Stage I（input）を判定する。
    ```bash
    set -o pipefail
    grep -E 'Adding (keyboard|mouse|device) at|evdevtouch: Adding device at|libinput: Mapping device|Found matching devices' "$EV/eglfs-full.log" | tee "$EV/stage-i.txt"
    ```
    pass: `stage-i.txt`にdevice path付きの行（evdevの`Adding ... at`、udevの`Found matching devices`）が1行以上あり、userの操作でUIが反応する。libinput経路では`Adding`行が出ない場合があるので、0行のときはuserの操作確認だけで判定し、その旨を書く。
    fail: libinputが無い、またはtouchの座標が回転・反転・ずれている。eglfsは、libinputがbuildに入っていれば`QT_QPA_EGLFS_NO_LIBINPUT=1`が無い限りlibinputだけを使い、evdevとtslibのhandlerを作らない。どの経路で直すかを先に決める。
    - evdev（静電容量式で多い）: `rotate=`、`invertx`、`inverty`をparameterに付ける。`rotate`は90/180/270だけを受け付け、他の値は黙って無視される。
      ```bash
      set -o pipefail
      # <N>は bring-up-new-board の input-devices.txt（/proc/bus/input/devices）の Handlers= にある event<N>
      # 画面の回転方向とtouchのずれから決め、試した値をdecision-log.mdに書く
      QT_QPA_PLATFORM=eglfs QT_QPA_EGLFS_NO_LIBINPUT=1 QT_QPA_EVDEV_TOUCHSCREEN_PARAMETERS=/dev/input/event<N>:rotate=<90|180|270> timeout 60s ./<app> > "$EV/stage-i-evdev.log" 2>&1; echo "exit=$?" | tee "$EV/stage-i-evdev.exit"
      QT_QPA_PLATFORM=eglfs QT_QPA_EGLFS_NO_LIBINPUT=1 QT_QPA_EVDEV_TOUCHSCREEN_PARAMETERS=/dev/input/event<N>:invertx:inverty timeout 60s ./<app> > "$EV/stage-i-evdev-invert.log" 2>&1; echo "exit=$?" | tee "$EV/stage-i-evdev-invert.exit"
      ```
    - tslib（抵抗膜式で多い）: Qtが`tslib`のfeature付きでbuildされている場合だけ使える（Qt 6はqtbaseのbuild directoryの`CMakeCache.txt`の`FEATURE_tslib`、Qt 5は同じく`config.summary`の`tslib`の行）。`QT_QPA_EGLFS_NO_LIBINPUT=1 QT_QPA_EGLFS_TSLIB=1`で有効になり、deviceは`TSLIB_TSDEVICE=/dev/input/event<N>`で渡す。calibrationはtslibの`ts_calibrate`で作り、`/etc/pointercal`（`TSLIB_CALIBFILE`）に保存する（tslibの仕様。経験則）。`ts_calibrate`は画面をtouchする操作なので、userに実行してもらう。
    - libinput: Qtは座標の補正をしない。補正はudevの`LIBINPUT_CALIBRATION_MATRIX`（6要素の行列）をudev ruleでdeviceに付けて行う（経験則。行列の形式はlibinputとweston.ini(5)の`calibration_helper`の説明を参照）。ruleの追加はrootfsの変更なので承認対象で、恒久化はimage側で行う。
    - 2画面（Stage D2）: touchを画面に割り当てるには、KMS configの各outputに`"touchDevice": "/dev/input/event<N>"`を書く。evdevtouchとlibinputのtouchだけがこの割当てを読み、tslib等は常にprimary screenへ送る。`touchDevice`はあるが`name`が無いoutputは`Output <n> specifies touchDevice but not name`のwarningで無視される。`event<N>`の番号はboot順で変わりうるので、製品では`/dev/input/by-path/`等の固定名を使う（経験則）。
    pass（touchの補正）: userが画面の4隅と中央をtouchし、UI上の同じ位置が反応した。採用した経路、parameter、calibration fileのpathを`decision-log.md`に書く。
    keyboardとmouseは`QT_QPA_EVDEV_KEYBOARD_PARAMETERS=/dev/input/event<N>`、`QT_QPA_EVDEV_MOUSE_PARAMETERS=/dev/input/event<N>`で同様に指定する。`QT_QPA_EGLFS_DISABLE_INPUT=1`は入力を全て無効にする診断用controlで、input処理がcrashやhangの原因かを切り分ける。
14. 修正または回避策を決め、必要最小の環境変数とconfigだけを残して3回連続で起動を確認する。
    ```bash
    set -o pipefail
    for i in 1 2 3; do env QT_QPA_PLATFORM=eglfs <決定した環境変数> timeout 30s ./<app> > "$EV/fix-verify-$i.log" 2>&1; echo "run=$i exit=$?" | tee -a "$EV/fix-verify.exit"; done
    ```
    3回は、起動のたびに変わる要因（mode設定の競合、device probeの順序）を1回の成功で見逃さないための回数で、経験則による仮置きである。userと合意して`decision-log.md`に書く。
    mode設定の競合、splashとのDRM masterの取り合い、device probeの順序は、board起動直後にだけ出ることが多い（経験則）。上の3回に加えて1回、決定した環境変数とconfigを製品のsystemd unitに書き、rebootからunitで起動した状態（冷起動）で確認する。rebootとunitの変更は承認対象である。unitからの起動で選ばれたintegrationは、`journalctl -b -u <unit>`の`Using EGL device integration`の行で`$EV/fix-verify-coldboot.log`に記録する。
    ```bash
    set -o pipefail
    timeout 30s journalctl -b -u <unit> --no-pager > "$EV/fix-verify-coldboot.log" 2>&1; echo "exit=$?" | tee "$EV/fix-verify-coldboot.exit"
    grep -E 'Using EGL device integration|Could not set DRM mode|Selected mode' "$EV/fix-verify-coldboot.log" | tee -a "$EV/fix-verify.exit"
    ```

## 判定基準
- pass: failしたstage（A〜I、2画面ならD2、回転なら回転の節）が1つに特定され、その根拠となるlog行が`evidence.md`に引用され、修正後3回の起動がすべてexit `$TO_EXIT`（124、busyboxでは143。`COMMON-QT.md`の「target上の道具」で実装を先に記録する）でStage A〜Gのfail文言が0行、冷起動の1回は`fix-verify-coldboot.log`で同じfail文言が0行でuserが表示を確認し、Stage Hについてはuserが3回とも表示を確認した記録が`decision-log.md`にある。
- fail: 特定したstageに対する修正を3回試しても同じfail文言が出る、またはStage Hの症状がuserの確認で3回とも残る。
- 未判定: 表示をuserに確認してもらえない、非Qt control（KMS系では`eglinfo`/`kmscube`、非KMSでは`eglinfo`の`Default display`/vendor EGL demo）が無い、判定grepが0件で対象の存在を確認できない、承認待ちで止まった。
- 人が確認する3点:
  - `stage-table.md`で、failにしたstageの根拠行が`eglfs-full.log`に実在し、非KMS integrationでStage C/Dとkmscubeを「対象外」にした理由が`stage-b.txt`の`Using EGL device integration`と合っているか。
  - （PMが確認できる点）要約1行目の修正前後の結果（症状が出た回数／試した回数）が`decision-log.md`と同じで、修正後の確認が電源を入れ直した起動で3回（`fix-verify.exit`の3行）か。
  - `decision-log.md`に、採用した環境変数を外したときと付けたときの差（同じ条件で1つだけ変えたrun）が書かれているか。

## 証拠
- `<evidence-root>/eglfs-debugging/`（`$EV`）に保存する。target上で作った`$EV`は、`COMMON-QT.md`の「target上の道具」（証拠の持ち帰りの項）に従ってhostへcopyする。
- `plugins.txt`、`plugin-candidates.txt`、`ldd-eglfs.txt`、`drm-devices.txt`、`qpa-env.txt`、`eglfs-full.log`、`stage-a.txt`〜`stage-i.txt`、`kms.json`、`kms-config.log`、`eglinfo-debug.txt`、`kmscube.log`（KMS系）または`vendor-egl-demo.log`（非KMS）、`egl-configs.log`、`qsg-info.log`、`stage-h-*.log`、`fix-verify-{1,2,3}.log`と各`.exit`。
- 該当した場合: `qtbase-appends.txt`（Yocto）、`drm-holders.txt`、`kms-dual.json`と`kms-dual.log`と`stage-d2.txt`（2画面）、`stage-h-viv.txt`（`eglfs_viv`）、`rotation-*.log`と`plane-props.txt`（回転）、`stage-i-evdev*.log`（touch）、`fix-verify-coldboot.log`。
- `stage-table.md`: Stage A〜I（D2と回転の節を含む）のpass/fail/未判定/対象外と根拠行。
- 必須の共通file: `environment.yaml`（integration名、EGL/GLES libraryのpath、`timeout`の実装、使用した環境変数を含む）、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Qt 6.11.2、offscreen）。
- URLの参照日は2026-10-14。
- busyboxの`timeout`のexit code: `embedded/bring-up-new-board.md`の「根拠」（busybox coreutils/timeout.c `timeout_main`）。
- `EGLFS_PREFERRED_PLUGIN`: 6.10.2 qtbase/src/plugins/platforms/eglfs/api/qeglfshooks.cpp:57-58（5.15.19 同:98-99）。候補の順: 6.10.2 同:38-50。`QT_QPA_EGLFS_INTEGRATION`: 同:54。指定key失敗時に次へ進む: 同:73-78。
- Stage Bの文言: `EGL device integration plugin keys (sorted):` 6.10.2 qeglfshooks.cpp:73（5.15.19 同:115）、`EGL device integration plugin keys:` 6.10.2 eglfs/api/qeglfsdeviceintegration.cpp:51（5.15.19 同:103）、`Trying to load device EGL integration` 6.10.2 qeglfshooks.cpp:76（5.15.19 同:118）、`Failed to load EGL device integration` 6.10.2 qeglfsdeviceintegration.cpp:63（5.15.19 同:123）、`Using EGL device integration` 6.10.2 同:61（5.15.19 同:121）。
- Qt 6の`QT_DEBUG_PLUGINS`とrule file: 6.10.2 qtbase/src/corelib/io/qloggingregistry.cpp:520-541、`QT_LOGGING_DEBUG`: 同:284-286。
- Stage Aの文言: `Successfully loaded Qt platform plugin` 6.10.2 qtbase/src/gui/kernel/qguiapplication.cpp:1326（6.5.3 同:1264）。`loaded library` 5.15.19 qtbase/src/corelib/plugin/qlibrary.cpp:587、6.10.2/6.9.3/6.8.3 同:538-540、6.5.3 同:524-526。`even though it was found` 6.10.2 qguiapplication.cpp:1317-1319（5.15.19 同:1226-1228）。`Ignoring QPA plugin due to mismatching Qt versions` 6.10.2 qfactoryloader.cpp:319-326（6.8.3 同:356）。
- plugin loadの判定: `scripts/check_plugin_load.sh`（`COMMON-QT.md`の「plugin loadの判定」の実装）。手元のQt 6.11.2（offscreen）で`result=pass`、存在しない`eglfs`で`result=fail reason=plugin-not-found`、Qt 5.15とQt 6の語順を模したlogで期待どおりの判定を確認した（2026-10-14）。
- build時の既定integration: Qt 6は6.10.2 qtbase/src/plugins/platforms/eglfs/CMakeLists.txt:6-18（`QT_FEATURE_eglfs_gbm`なら`eglfs_kms`）、:18（`QT_QPA_DEFAULT_EGLFS_INTEGRATION`のCACHE変数）、:38（`EGLFS_PREFERRED_PLUGIN=${QT_QPA_DEFAULT_EGLFS_INTEGRATION}`）。Qt 5.15は5.15.19 qtbase/src/plugins/platforms/eglfs/eglfsdeviceintegration.pro:40-41（mkspecの`EGLFS_DEVICE_INTEGRATION`を`EGLFS_PREFERRED_PLUGIN`へ）。
- DRM master: 6.10.2と5.15.19のqtbase/srcで`drmSetMaster`/`drmDropMaster`をgrepして0件（2026-10-14）。`Could not set DRM mode`は`qErrnoWarning`なのでerrnoの文字列が行末に付く（6.10.2 eglfs_kms/qeglfskmsgbmscreen.cpp:259）。`EACCES`をmaster競合と読むのは経験則。
- 2画面: `virtualIndex`/`virtualPos`/`primary` 6.10.2 qkmsdevice.cpp:199-206（5.15.19 同:233-240）、`physicalWidth` 6.10.2 同:324、`virtualDesktopLayout`同:1047、`separateScreens`同:1045（5.15.19 同:1079）と使用箇所:718,729（`true`で別screen）、`virtual position is` 6.10.2 同:719（5.15.19には無い）、`OrderedScreen` 6.10.2 同:578-586、`QT_QPA_EGLFS_KMS_CONNECTOR_INDEX` 6.10.2 同:637（5.15.19 同:671）。documentation 6.10.2 qtdoc/doc/src/platforms/emb-linux.qdoc:472-560（:477が`separateScreens`を`false`と書く誤り）。`QT_QPA_EGLFS_FB` 6.10.2 eglfs/api/qeglfsdeviceintegration.cpp:73（5.15.19 同:133）。
- 回転: `QT_QPA_EGLFS_ROTATION`はraster contentだけ 6.10.2 qtdoc emb-linux.qdoc:111-117（5.15.19 同:132-137）。`QEglFSScreen::geometry()`の幅高さ入替え 6.10.2 eglfs/api/qeglfsscreen.cpp:32-53、`Invalid rotation`同:50（5.15.19 同:72-86）。plane `rotation` propertyは読むだけ 6.10.2 qkmsdevice.cpp:841-848（`initialRotation`、`availableRotations`、`rotationPropertyId`を他で使う箇所は qtbase/src に無い）。weston `[output] transform`: `embedded/wayland-debugging.md`の根拠。
- touch: libinputがあれば`QT_QPA_EGLFS_NO_LIBINPUT`が無い限りlibinputだけ 6.10.2 eglfs/api/qeglfsintegration.cpp:423-428（5.15.19 同:476）、`QT_QPA_EGLFS_TSLIB` 6.10.2 同:431-434（5.15.19 同:483）、tslib有効時はevdevtouchを作らない 同:441-444（5.15.19 同:494）。`rotate`/`invertx`/`inverty` 6.10.2 qtbase/src/platformsupport/input/evdevtouch/qevdevtouchhandler.cpp:183-205（5.15.19 同:216-236）。`touchDevice` 6.10.2 qtbase/src/platformsupport/input/shared/qoutputmapping.cpp:53-85、warning :79（5.15.19 qtouchoutputmapping.cpp:51-78、:75）、libinputのtouchも読む 6.10.2 libinput/qlibinputtouch.cpp:102-105、documentation emb-linux.qdoc:765-810（evdevtouchとlibinputだけ、Qt 5.14以降）。tslibの`TSLIB_TSDEVICE`、`TSLIB_CALIBFILE`、`ts_calibrate`はtslibの仕様（Qtは`ts_setup(nullptr, 1)`を呼ぶだけ、6.10.2 tslib/qtslib.cpp:31）。`LIBINPUT_CALIBRATION_MATRIX`の形式はweston.ini(5)の`calibration_helper`の説明（`embedded/wayland-debugging.md`の根拠）。
- `eglfs_viv`の`FB_MULTI_BUFFER`: 6.10.2 eglfs/deviceintegration/eglfs_viv/qeglfsvivintegration.cpp:20-25（5.15.19 同:61-66）。
- Stage C: `Could not open DRM device` 6.10.2 eglfs/deviceintegration/eglfs_kms/qeglfskmsgbmdevice.cpp:33。
- KMS configのconnector名: 6.10.2 qtbase/src/platformsupport/kmsconvenience/qkmsdevice.cpp:69-87（`connector_type_names`）、:89-99（`nameForConnector`）、`mode count:` :246（5.15.19 同:280）、`Selected mode` :311（5.15.19 同:345）、modeの値 :175-183、`Physical size is` :331。documentation: 6.10.2 qtdoc/doc/src/platforms/emb-linux.qdoc:458-470。
- `QT_QPA_EGLFS_ALWAYS_SET_MODE`: 6.10.2 eglfs/deviceintegration/eglfs_kms_egldevice/qeglfskmsegldevicescreen.cpp:111（5.15.19 同:92）、documentation emb-linux.qdoc:462-464。`eglfs_kms`のmode設定: 6.10.2 eglfs_kms/qeglfskmsgbmscreen.cpp:224-237、`Could not set DRM mode for screen`同:259（5.15.19 同:261）。`QT_QPA_EGLFS_KMS_ATOMIC`: 6.10.2 qkmsdevice.cpp:616（5.15.19 同:650）。`QT_QPA_EGLFS_KMS_PLANE_INDEX`: 6.10.2 qkmsdevice.cpp:446、comment :441-443。
- Stage E: `Could not open/initialize egl display` 6.10.2 eglfs/api/qeglfsintegration.cpp:93,97（5.15.19 同:129,133）。kmscubeのGBM: kmscube common.c :166 `gbm_surface_create_with_modifiers`。
- Stage F: `EGLFS: OpenGL windows cannot be mixed with others.` 6.10.2 eglfs/api/qeglfswindow.cpp:78（5.15.19 同:117）、`Could not create the egl surface` 6.10.2 同:95、`QEGLPlatformContext: Failed to create context` 6.10.2 qtbase/src/gui/opengl/platform/egl/qeglplatformcontext.cpp:163（5.15.19 qtbase/src/platformsupport/eglconvenience/qeglplatformcontext.cpp:202）、`Created context for format` 6.10.2 同:170-172、`All EGLConfigs`同:175-185。`QT_QPA_EGLFS_FORCE888`: 6.10.2 eglfs/api/qeglfsdeviceintegration.cpp:209-214（5.15.19 同:276）。
- Stage G: `GL_RENDERER` 5.15.19 qsgdefaultcontext.cpp:169、`Failed to create OpenGL context for format` 5.15.19 qquickwindow.cpp:3505、`Using QRhi with backend` 5.15.19 qsgrhisupport.cpp:197、`Creating QRhi with backend` 6.10.2/6.9.3 qsgrhisupport.cpp:1134（6.8.3 同:1130、6.5.3 同:1103）、`Failed to initialize graphics backend for` 6.10.2 qquickwindow.cpp:2004（6.9.3 同:1961、6.8.3 同:1941、6.5.3 同:1830）。
- Stage I: evdevの`Adding ... at` 6.10.2 qtbase/src/platformsupport/input/evdev*/q*manager.cpp、udev 6.10.2 devicediscovery/qdevicediscovery_udev.cpp:126。`QT_QPA_EVDEV_TOUCHSCREEN_PARAMETERS` 6.10.2 evdevtouch/qevdevtouchmanager.cpp:26、`rotate=`は90/180/270だけを受け付ける（evdevtouch/qevdevtouchhandler.cpp:187-201）。`QT_QPA_EGLFS_NO_LIBINPUT` 6.10.2 eglfs/api/qeglfsintegration.cpp:425、`QT_QPA_EGLFS_DISABLE_INPUT`同:82。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: boardへ接続できない、group変更・reboot・application/compositor停止の承認待ち、同じstageで同じ手段を3回試して失敗した。
- escalation: Stage E〜Fで非Qt controlも失敗しvendor driverの非公開情報が必要。Stage Hでdriverのscanout挙動を検証する手段が無い。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜6時間、人の指示と確認 1〜3時間（修正後3回と冷起動1回の表示確認を含む）、承認待ちの暦日 0〜2日（group変更、reboot、application/compositor停止の承認）。原因がvendorのEGL/DRM driverにある場合は回避策の探索で延びる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=画面が出ない・崩れる問題が直ったか、どの段階（起動、画面設定、描画、入力）で止まっていたか、2行目=原因の側（application構成／Qt（upstream）／Qt（vendor patch適用）／BSP・driver／起動順・他process）の見立てと確度、3行目=回避策（環境変数や設定file）と、電源を入れ直した起動で検証済みか、4行目=量産への影響（起動設定や画面設定の変更だけで済むか、image再buildか、OTAで配れるか）、5行目=恒久策の工数と暦日、vendorへの問い合わせの有無、6行目=risk上位3つ（回避策の副作用、BSP更新での再発）、7行目=回避策で出荷するか恒久策を待つか、判断者と期限、8行目=担当、vendorの回答期限、次の報告日。
- `COMMON.md`の報告8項目。
- failしたstage名と根拠のlog行。
- 採用した環境変数と`QT_QPA_EGLFS_KMS_CONFIG`の内容、却下した変数とその理由。
- 残る回避策（software backend等）の性能影響の有無。

## 次のPlaybook
- Stage E〜Fで非Qt control（KMS系: `eglinfo`/`kmscube`、非KMS: `eglinfo`の`Default display`/vendor EGL demo）も失敗: `embedded/gpu-driver-investigation.md`へ。`eglinfo-debug.txt`、`kmscube.log`または`vendor-egl-demo.log`、`environment.yaml`を引き継ぐ。
- Stage Gで非Qt GLは動くがQtのcontextだけ失敗: `graphics/opengl-diagnosis.md`へ。`qsg-info.log`と`egl-configs.log`を引き継ぐ。
- Stage Aでlibraryやpluginが欠けている: `embedded/yocto-qt-integration.md`へ。`ldd-eglfs.txt`を引き継ぐ。
- Qt sourceまで追ってeglfs内部の挙動が原因と判断: `debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たし、次の条件もすべて満たす場合 → `debugging/investigate-qt-framework-bug.md`。非Qt controlは同じboardで正常に動く。Qt標準のclass/Itemだけの最小reproducer（`rasterwindow`や最小QML）で再現する。documentedな制約（OpenGL windowの混在禁止、integrationごとの未対応機能、`emb-linux.qdoc`の記述）に該当しない。version条件は、同じLTS系列の最新patch release（商用を含む）で再現する（未確認ならframework-bugのstep 6で確認する）。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。分類は「Qt（QPA plugin: eglfs、device integration名）」とし、Qtの外へ分類しない。手順1の`qtbase-appends.txt`にvendor layerの`.bbappend`かpatchがあれば「Qt（vendor patch適用）」とし、該当patchを外したupstreamのQtでも再現するかを確かめてから「Qt（upstream）」と書く。vendor patchの側ならupstreamではなくBSP vendorへ回す（`embedded/gpu-driver-investigation.md`の`vendor-escalation.md`）。`stage-table.md`、`eglfs-full.log`、`qpa-env.txt`、`kmscube.log`を引き継ぐ。添付logは`qt.qpa.plugin`、`qt.qpa.egldeviceintegration`、`qt.qpa.eglfs.kms`のcategoryに絞る。
- passした場合: `embedded/bring-up-new-board.md`のStage 8へ戻る。`decision-log.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
