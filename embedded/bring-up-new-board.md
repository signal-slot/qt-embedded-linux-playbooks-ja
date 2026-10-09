# 新しいembedded boardでQtをbring-upする

## 目的
新しいboard上で、OS boot、display、input、GPU kernel driver、GPU userspace、Qt platform plugin、最小Qt window、最小Qt Quickの順にstackを下から確認し、各stageのpass条件を満たしてから製品applicationを起動する。

## 前提条件
- 最初に、BSPのrelease noteのknown issuesと、BSP vendorが検証したQt version（vendor layerがqtbaseへ当てているbbappendの版）を確認し、`evidence.md`に記録する。Yoctoでは`bitbake-layers show-appends qtbase`の出力と照合する。既知のdriver不具合を数日かけて切り分け直さないための一手である（経験則）。release noteを入手できない場合は、その事実を記録して進む。
- boardへserial consoleまたはsshで入れ、root権限か、`video`/`render`/`input` groupに属するuserで作業できる。
- target向けにbuildしたQt（Qt 5.15またはQt 6）のlibraryとplugin directoryがboard上にある。
- target上の道具（`timeout`の実装、`ldd`、shell、`scp`、rootfsの書込み可否、証拠の持ち帰り方法）を、`COMMON-QT.md`の「target上の道具」に従って最初に確認し、`environment.yaml`に書く。serial consoleしか無いboardでは、証拠の持ち帰り方法を先に決める。
- `dmesg`、`modetest`、`evtest`または`libinput`、`eglinfo`、`kmscube`のうち、各stageで使うtoolがboardにある。無いtoolがあるstageは「未判定」とし、理由を記録する。imageへの追加は`COMMON-QT.md`の「target上の道具」のrecipe名でlayerの管理者に依頼する。`modetest`、`kmscube`、`evtest`のflagは版で異なるので、対象環境で`--help`を実行して確認してから使う。
- Stage 6〜7で使う最小Qt window（`rasterwindow`）を、次のどれかでboard上に用意できる。
  - imageの`qtbase-examples` package（meta-qt6で`PACKAGECONFIG`に`examples`を入れたqtbase。`${datadir}/examples`に入る）。
  - Qt sourceの`qtbase/examples/gui/rasterwindow`。Yoctoでは`bitbake -e qtbase | grep ^S=`のdirectoryにある。
  - 上の2つが無ければ、手順8に置いたQRasterWindowの最小sample（Qt 5/6共通、15行）。
  cross buildは`environment/setup-yocto-qt.md`の手順7（SDKでbuild）か`environment/setup-cross-compilation.md`の手順5、boardへの転送は`environment/setup-cross-compilation.md`の手順7に従う。転送は承認対象である。
- 受注前の評価（`consulting/technical-discovery.md`から来た場合）ではStage 8（最小Qt Quick、手順10）で止め、残りのstage（Stage 9の製品applicationと手順12の最終起動手順）は受注後に行う。止めたことと残したstageを`stage-results.md`と`decision-log.md`に書く。
- boardの電源断、reboot、flash、入力の注入、compositorの起動・停止は、`COMMON.md`の承認ルールに従い、操作ごとにuserの承認を得る。

## 入力
- board名、SoC、GPU、BSP/Yocto release、kernel version、target Qt versionとbuild元。
- 期待する構成（QPA: `eglfs`/`wayland`/`linuxfb`、eglfsの場合は期待するdevice integration、画面の数と向き（縦置きpanelか）、display解像度、input device種別、起動時のsplash（psplash、plymouth、bootloaderのlogo）の有無）。2画面と回転は`embedded/eglfs-debugging.md`の「2画面」「回転」の節で扱うので、このPlaybookでは1画面目の表示までを確かめる。語の意味は`GLOSSARY.md`の「QtのGUIの層」を参照する。
  - 期待QPAが分からない場合は、既存の製品の起動方法から決める。`systemctl cat <unit>`の`Environment=`、`cat /proc/<pid>/environ | tr '\0' '\n' | grep QT_`、`ps | grep -E 'weston|compositor'`（compositorがあればwaylandの可能性が高い）。製品がまだ無いboardでは、Stage 2で`/dev/dri/card*`があればeglfs、`/dev/fb0`しか無ければlinuxfbを仮に置く。
  - 期待device integrationが分からない場合は、手順1の`egl-integrations.txt`（board上の`$PLUGINS/egldeviceintegrations/`の一覧）とStage 4のGPU driverから決める。DRM/KMS driver（`/dev/dri/card*`があり、Mesa系かNVIDIA）なら`eglfs_kms`か`eglfs_kms_egldevice`、Vivanteの`galcore`でfbdevなら`eglfs_viv`、Maliのfbdev blobなら`eglfs_mali`を候補にする。
  - どちらも、決めた値と根拠（command出力の行）を`decision-log.md`に書く。
- `environment/setup-yocto-qt.md`または`environment/setup-cross-compilation.md`を先に実行した場合、その`environment.yaml`と`evidence.md`。
- 製品applicationのbinaryとpath。Stage 9まで使わない。

## 実行手順
各stageはpass条件を満たしてから次へ進む。failしたstageで止め、「次のPlaybook」へ移る。code blockはすべて同じshellで実行し、`$EV`、`$PLUGINS`、`$QPA`、`$TO_EXIT`を引き継ぐ。targetにbashが無ければ、code blockはPOSIX shで動く形にしてある。GUIを起動するcommandは`timeout 30s`で止め、exit codeとfail文言の有無を別々に記録する。timeoutまで生きていたときのexit codeは、GNU coreutilsでは124、busyboxでは143である（手順1で`$TO_EXIT`に入れる）。

1. evidence directoryとplugin pathを初期化し、環境を記録する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/bring-up-new-board"; mkdir -p "$EV"
   QPA=eglfs   # 入力の期待QPA（eglfs / wayland / linuxfb）に置き換える
   # timeoutの実装で「timeoutまで生きていた」exit codeが変わる（COMMON-QT.md「target上の道具」）
   TO_IMPL="$(readlink -f "$(command -v timeout)")"
   case "$TO_IMPL" in *busybox*) TO_EXIT=143;; *) TO_EXIT=124;; esac
   # plugin directory: userの指定 → Qt tool → 候補の列挙（黙って1つを選ばない）
   PLUGINS="${QT_PLUGIN_DIR:-}"
   [ -n "$PLUGINS" ] || PLUGINS="$(qtpaths6 --plugin-dir 2>/dev/null || qtpaths --plugin-dir 2>/dev/null || qmake6 -query QT_INSTALL_PLUGINS 2>/dev/null || qmake -query QT_INSTALL_PLUGINS 2>/dev/null)"
   find / -xdev -path '*/platforms/libq*.so' 2>/dev/null | tee "$EV/plugin-candidates.txt"   # targetで実行する。開発PCでは探索範囲をQt prefixに限る
   { uname -a; cat /etc/os-release; echo "TIMEOUT=$TO_IMPL TO_EXIT=$TO_EXIT QPA=$QPA PLUGINS=$PLUGINS"; ls -l "$PLUGINS/platforms/"; find / -xdev -name 'libQt[56]Core.so.*' 2>/dev/null; } 2>&1 | tee "$EV/env.txt"
   ls -l "$PLUGINS/egldeviceintegrations/" 2>&1 | tee "$EV/egl-integrations.txt"
   # QPAの自動選択とeglfsのintegration選択に効く変数。未設定はunsetと書く
   for v in QT_QPA_PLATFORM WAYLAND_DISPLAY XDG_SESSION_TYPE DISPLAY QT_QPA_EGLFS_INTEGRATION QT_LOGGING_RULES QT_LOGGING_CONF; do eval "echo $v=\${$v-unset}"; done | tee -a "$EV/env.txt"
   ```
   `PLUGINS`が空なら、`plugin-candidates.txt`の候補をすべて`decision-log.md`に書き、製品が実際に使うQtの`libQt6Core.so`（Qt 5は`libQt5Core.so`）の位置（`LD_TRACE_LOADED_OBJECTS=1 ./<product-app> | grep -E 'Qt[56]Core'`）と同じprefixの候補を、userの確認を得て`QT_PLUGIN_DIR`に入れてやり直す。決められなければ「未判定」として止める。meta-qt5とmeta-qt6でplugin pathが異なる（meta-qt6の既定は`${libdir}/plugins`）ので、`/usr/lib/plugins`を決め打ちしない。kernel version、Qt version、plugin path、`timeout`の実装を`environment.yaml`へ書く。
   `egl-integrations.txt`のfile名は`libqeglfs-<名前>-integration.so`で、`<名前>`に`_`を付けて`eglfs_kms`、`eglfs_viv`のように読むと`QT_QPA_EGLFS_INTEGRATION`に渡すkeyになる。
   `QT_QPA_PLATFORM`を指定しない場合、Qt 6は`WAYLAND_DISPLAY`や`XDG_SESSION_TYPE=wayland`があれば`wayland`を、`DISPLAY`があれば`xcb`を、build時の既定（例: eglfs）より先に試す。westonが動いているboardで`QT_QPA_PLATFORM`を書き忘れると、製品はeglfsではなくwaylandで起動する。このPlaybookでは`QT_QPA_PLATFORM`を常に明示し、実際に選ばれたpluginをStage 6の`qt.qpa.plugin`の行で確認する。eglfsでは`DISPLAY`があると`eglfs_x11`がintegration候補の先頭になるので、sshで`DISPLAY`を持ち込んだsessionでは`unset DISPLAY`してから試す。
2. Stage 1（OS boot）を確認する。
   ```bash
   set -o pipefail
   dmesg 2>&1 | tee "$EV/dmesg.txt" | grep -i -E 'error|fail|oops|panic' | head -50
   systemctl --failed 2>&1 | tee "$EV/systemctl-failed.txt"
   ```
   pass: login shellに入れ、`systemctl --failed`が`0 loaded units listed.`を出す。failed unitがあっても後続stageに関係しない場合は、unit名を記録して進む。
3. Stage 2（display）を確認する。
   ```bash
   set -o pipefail
   ls -l /dev/dri/ /dev/fb* 2>&1 | tee "$EV/drm-status.txt"
   for c in /sys/class/drm/card*-*; do echo "$c: $(cat "$c/status")"; cat "$c/modes"; done 2>&1 | tee -a "$EV/drm-status.txt"
   grep -i 'Initialized' "$EV/dmesg.txt" | tee -a "$EV/drm-status.txt"
   modetest -M <driver> -c 2>&1 | tee "$EV/modetest.txt"
   ```
   `<driver>`は`dmesg`の`[drm] Initialized <driver> ...`行の名前を使う。connectorとmodeの意味は`GLOSSARY.md`の「DRM/KMS」を参照する。
   pass（eglfs/wayland、DRM/KMSのboard）: 少なくとも1つのconnectorが`connected`で、`modes`に期待解像度があり、`modetest.txt`に同じconnectorと`modes:`一覧が出る。
   pass（linuxfb、またはfbdevの非KMS integration）: `/dev/fb0`があり、`drm-status.txt`にその行がある。`modetest`は「対象外」とする。
   pass（linuxfb、`/dev/fb0`が無いDRM専用board）: `QT_QPA_FB_DRM=1`を付けるとlinuxfbはDRMのdumb bufferへ描くので、DRM/KMSのboardのpass条件（connectorが`connected`）で判定し、以降のStageでlinuxfbを起動するcommandすべてに`QT_QPA_FB_DRM=1`を付ける。付けたことを`decision-log.md`に書く。
   fail: `/dev/dri`も`/dev/fb*`も無い、またはDRM/KMSのboardで全connectorが`disconnected`か`unknown`。`/dev/fb0`しか無いboardで`eglfs_kms`かwaylandを期待していた場合は、期待構成との不一致として`decision-log.md`に書き、userに`QPA=linuxfb`へ変えるか、非KMS integrationを使うかを確認する。`/dev/fb0`が無いことだけでlinuxfbを候補から外さない（上の`QT_QPA_FB_DRM=1`）。
4. Stage 3（input）を確認する。
   ```bash
   set -o pipefail
   cat /proc/bus/input/devices 2>&1 | tee "$EV/input-devices.txt"
   libinput list-devices 2>&1 | tee -a "$EV/input-devices.txt"
   timeout 60s evtest /dev/input/event<N> 2>&1 | tee "$EV/evtest.log"
   ```
   `<N>`は`input-devices.txt`の`Handlers=`にある`event<N>`から取る。`evtest`起動後、userにtouchまたはkey操作を依頼する。agentは入力を注入しない。
   pass: 期待deviceが`input-devices.txt`に出て、`evtest.log`に`Event: time ..., type 3 (EV_ABS), code 53 (ABS_MT_POSITION_X)`や`type 1 (EV_KEY)`のようなevent行が1行以上ある。
   fail: deviceが無い、またはuserが操作したのにevent行が0行。userが操作できなかった場合は「未判定」とする。
5. Stage 4（GPU kernel driver）を確認する。`QPA=linuxfb`ではGPUを使わないので、このstageとStage 5を「対象外」と記録して手順7へ進む。
   ```bash
   set -o pipefail
   grep -i -E 'drm|gpu|galcore|etnaviv|panfrost|pvr|mali' "$EV/dmesg.txt" | tee "$EV/dmesg-gpu.txt"
   lsmod | grep -i -E 'galcore|etnaviv|panfrost|pvr|mali|lima|msm|vc4' | tee "$EV/lsmod-gpu.txt"
   ls -l /dev/dri/renderD* /dev/galcore /dev/mali0 2>&1 | tee "$EV/gpu-nodes.txt"
   ```
   pass: `dmesg-gpu.txt`にGPU driverのload/version行が1行以上あり、render nodeかvendor device nodeがあり、GPUの`timeout`/`hang`/`fault`行が無い。
   fail: driver moduleが無い、またはprobe失敗の行がある。
6. Stage 5（GPU userspace、EGL/GLES）を確認する。判定は期待device integrationで分ける。
   ```bash
   set -o pipefail
   ls -l /usr/lib*/libEGL.so* /usr/lib*/libGLESv2.so* /usr/lib*/libgbm.so* 2>&1 | tee "$EV/gl-libs.txt"
   eglinfo 2>&1 | tee "$EV/eglinfo.txt" | grep -E 'platform|Default display|EGL (vendor|version)|OpenGL ES profile (vendor|renderer|version)'
   # KMS系integration（eglfs_kms、eglfs_kms_egldevice）とwaylandのみ。非KMS integrationでは実行しない
   timeout 30s kmscube -D /dev/dri/card<N> 2>&1 | tee "$EV/kmscube.log"   # flagは kmscube --help で確認する
   ```
   `kmscube`にframe数指定のflagが無い版では、cubeの表示をuserに確認してもらい、timeoutで止める。`kmscube`はDRM master（`GLOSSARY.md`）を取るので、compositorや他のQt applicationが動いている場合は、停止の承認を得てから実行する。
   - pass（KMS系integration、wayland）: `eglinfo.txt`のGBMまたはsurfaceless platformで`EGL version`と`OpenGL ES profile renderer`がvendor GPU名を示し、`kmscube.log`にerror行が無く、userがcubeの表示を確認した。
   - pass（非KMS integration: `eglfs_viv`、`eglfs_mali`、`eglfs_brcm`等）: kmscubeとGBM platformの判定は「対象外」とする。kmscubeはGBMでsurfaceを作るので、fbdevのvendor EGLでは動かない。代わりに、BSP付属のvendor EGL demo（名前はBSPの文書で確認する）をtimeout付きで起動してuserが表示を確認するか、`eglinfo.txt`の`Default display`（vendor EGLが`EGL_EXT_platform_base`を持たないときに出る節）で`EGL version`と`OpenGL ES profile renderer`がvendor GPU名を示すことで判定する。どちらで判定したかを`stage-results.md`に書く。
   - fail: `eglinfo`がどのplatform（非KMSでは`Default display`）でもEGL displayを初期化できない、KMS系で`kmscube`がerrorで終了する、または非KMSでvendor EGL demoがerrorで終了する。rendererが`llvmpipe`/`softpipe`の場合は、softwareであることを記録して進む。
7. Stage 5W（compositor、`QPA=wayland`のみ）を確認する。eglfs/linuxfbでは「対象外」と記録する。socketの場所と`WAYLAND_DISPLAY`は`COMMON-QT.md`の「target上の道具」に従って先に確認し、`export`してから始める。
   ```bash
   set -o pipefail
   echo "WAYLAND_DISPLAY=$WAYLAND_DISPLAY XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR" | tee "$EV/compositor.txt"
   ls -l /run/wayland-* "$XDG_RUNTIME_DIR"/wayland-* 2>&1 | tee -a "$EV/compositor.txt"
   case "$WAYLAND_DISPLAY" in /*) S="$WAYLAND_DISPLAY";; *) S="$XDG_RUNTIME_DIR/${WAYLAND_DISPLAY:-wayland-0}";; esac
   ls -l "$S" 2>&1 | tee -a "$EV/compositor.txt"
   ps -eo user,group,pid,cmd | grep -E 'weston|sway|cage|compositor' | grep -v grep | tee -a "$EV/compositor.txt"
   ```
   pass: `$S`が`srw`で始まり、作業userがsocketを読み書きできる（所有者が同じか、group権限`rw`があり作業userがそのgroupに属する）、compositor processがある。
   fail: どの場所にもsocketが無く、compositor processも無い。compositorの起動はuserの承認を得てから行う。socketが`/run/wayland-0`にあるのに`$S`が別pathを指していた場合は、failではなく`WAYLAND_DISPLAY`の設定漏れなので、直して再実行する。
8. Stage 6（Qt platform pluginのload）を確認する。Stage 7のsample（前提条件の`rasterwindow`）を先にbuildしてboardへ置く。Qt sourceもexamples packageも無い場合は、次の最小sampleを使う（Qt 5.15とQt 6でbuildできる）。
   ```cpp
   // main.cpp。CMakeでは find_package(Qt6 REQUIRED COMPONENTS Gui) と Qt6::Gui（Qt 5はQt5::Gui）をlinkする
   #include <QGuiApplication>
   #include <QPainter>
   #include <QRasterWindow>
   class W : public QRasterWindow {
       void paintEvent(QPaintEvent *) override {
           const QRect r(0, 0, width(), height());
           QPainter p(this); p.fillRect(r, Qt::darkBlue);
           p.setPen(Qt::white); p.drawText(r, Qt::AlignCenter, "QRasterWindow OK");
       }
   };
   int main(int argc, char **argv) {
       QGuiApplication app(argc, argv);
       W w; w.resize(320, 240); w.show();
       return app.exec();
   }
   ```
   このsampleを使った場合は、以降の`./rasterwindow`をそのbinary名に読み替え、使ったことを`evidence.md`に書く。
   ```bash
   set -o pipefail
   case "$QPA" in
     eglfs) PLUGIN_FILE=libqeglfs.so;;
     linuxfb) PLUGIN_FILE=libqlinuxfb.so;;
     wayland) PLUGIN_FILE=libqwayland.so; [ -e "$PLUGINS/platforms/$PLUGIN_FILE" ] || PLUGIN_FILE=libqwayland-egl.so;;   # Qt 6.10以降 / Qt 6.9以前とQt 5.15
   esac
   # Qt 6のQT_DEBUG_PLUGINSはqtlogging.iniやQT_LOGGING_RULESのruleに上書きされるので、ruleを明示し、読み込まれたrule fileをQT_LOGGING_DEBUG=1で記録する
   QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 QT_LOGGING_RULES="qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.plugin.debug=true" \
     QT_QPA_PLATFORM=$QPA timeout 30s ./rasterwindow > "$EV/qt-plugins.log" 2>&1; echo "exit=$?" | tee "$EV/qt-plugins.exit"
   # 判定はscripts/check_plugin_load.sh（COMMON-QT.md「plugin loadの判定」）。exit 0=pass、1=fail、2=未判定
   # QT_VERはenv.txtのlibQt[56]Core.so.<version>から取る。targetにscriptが無ければlogをhostへ持ち帰って実行する
   QT_VER=<target Qtのversion>   # 例: 6.8.3、5.15.19
   sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/qt-plugins.log" "$QPA" "$QT_VER" "$PLUGIN_FILE" | tee "$EV/plugin-load-check.txt"; echo "check=$?" | tee -a "$EV/plugin-load-check.txt"
   ```
   scriptはPOSIX shで動くので、承認を得てtargetの`$EV`へcopyしてもよい。Wayland pluginのfile名は、Qt 6.10以降が`libqwayland.so`の1つ、Qt 6.9以前とQt 5.15が`libqwayland-egl.so`/`libqwayland-generic.so`である。
   - pass: `plugin-load-check.txt`の最後の行が`result=pass`。Qt 6.4以降は`Successfully loaded Qt platform plugin "<qpa>"`の行が`$QPA`と一致したとき、Qt 5.15とQt 6.0〜6.3は`loaded library`の行があり失敗の行が無いときにpassになる。
   - 未判定: `result=undetermined`。`rule-file:`の行に、ruleを`false`にするfile（distroやYocto imageの`qtlogging.ini`等）があれば、そのpathを記録する。ruleが効いていることを確認できない場合は「未判定」のまま止める。
   - fail（`result=fail`）: `liberr:`の行（`Cannot load library ...`）があれば、欠けたlibraryを`COMMON-QT.md`の「target上の道具」の`ldd`（無ければhostの`readelf -d`の`NEEDED`とtarget上の`ls`）で調べ、`$EV/ldd-missing.txt`に記録する。`reason=found-but-integration-failed`（`even though it was found`）なら、pluginのloadには成功しintegrationの生成で失敗しているので、直前のQPAのwarning（eglfsなら`qt.qpa.egldeviceintegration`、waylandなら`Failed to create wl_display`等）を見てStage 7へ進む。`reason=plugin-not-found`（`Could not find the Qt platform plugin "<qpa>" in ""`）か`reason=mismatching-qt-version`なら、次の2つを確認する。
     - Qt 6.8以降は、QPA pluginのbuild元Qtのmajor.minorが実行中のQtと一致しないと、key登録の段階で黙って除外される（6.5.3には無い）。このときfileはあり依存libraryも揃っている。`Ignoring QPA plugin due to mismatching Qt versions <A> <B>`の行はQt 6.8.1以降に出る（6.8.0は文言なしで除外する）。`plugin-load-check.txt`にこの行があれば、BSP imageに別minorのQtのplugin（vendorの`libqeglfs.so`等）が残っている。`<A>`と`<B>`は`QT_VERSION_CHECK`の値で、`printf '%06x\n' <値>`で`060a00`（6.10.0）のように読める。`Got keys from plugin meta data`の行はこの除外の前に出るので、keyがあっても除外されていないとは限らない。pluginのpackage（`rpm -qf`、`opkg search`、`dpkg -S`）とQt本体のpackageのversionを照合して`decision-log.md`に書く。
     - `QT_QPA_PLATFORM_PLUGIN_PATH="$PLUGINS/platforms"`を付けて再実行し、差を記録する。
9. Stage 7（最小Qt window）を確認する。sampleは手順8の`rasterwindow`（QWindow + QBackingStore、Qt 5/6共通）を使う。commandとpass条件はQPAで分ける。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=$QPA QT_LOGGING_RULES="qt.qpa.*=true" timeout 30s ./rasterwindow > "$EV/qt-window.log" 2>&1; echo "exit=$?" | tee "$EV/qt-window.exit"
   grep -E 'EGL device integration plugin keys|Using EGL device integration|mode count:|Selected mode|Adding QPlatformScreen' "$EV/qt-window.log" | tee "$EV/qt-window-screen.txt"
   ```
   eglfsでは、Qt 5/6ともraster windowの内容をEGL上のcompositor（QOpenGLCompositor）で画面へ出すので、Stage 5のpassが前提になる。`EGL device integration plugin keys (sorted):`の行が、このboardでQtが試すintegrationの順である。
   - pass（eglfs、KMS系integration: `eglfs_kms`、`eglfs_kms_egldevice`）: exitが`$TO_EXIT`（124、busyboxでは143）で、`qt.qpa.egldeviceintegration: Using EGL device integration "<key>"`と、`qt.qpa.eglfs.kms:`の`"<connector>" mode count:`および`Selected mode`の行があり、userが表示を確認した。
   - pass（eglfs、非KMS integration: `eglfs_viv`、`eglfs_mali`、`eglfs_brcm`等）: `qt.qpa.eglfs.kms`はKMS系integrationにしか無いので、exitが`$TO_EXIT`、`Using EGL device integration "<key>"`の行がある、userが表示を確認した、の3つで判定する。
   - pass（wayland）: exitが`$TO_EXIT`で、`Failed to create wl_display`と`The Wayland connection broke`が0行で、userが表示を確認した。
   - pass（linuxfb）: exitが`$TO_EXIT`で、`Failed to open framebuffer`、`Unable to figure out framebuffer device`が0行で、userが表示を確認した。
   - fail（eglfs）: `Could not open egl display`、`Could not initialize egl display`、`EGL Error : Could not create the egl surface`、`Could not open DRM device`のいずれかが出る。`Could not open egl display`と`Could not initialize egl display`は`qFatal`なので、processはabortしexit 134（とcore dump）になる。exit 134とこの文言の組は、crashではなくeglfsの初期化失敗として扱い、`debugging/investigate-crash.md`へは回さない。
   - fail（wayland）: `Failed to create wl_display`が出る。
   - fail（linuxfb）: `Failed to open framebuffer`または`Failed to mmap framebuffer`が出る。
   - fail（全QPA、黒画面）: exitが`$TO_EXIT`でfail文言も無いが、userが表示を確認できない（画面が黒いまま、または前の画面が残る）。eglfsなら`embedded/eglfs-debugging.md`のStage H（presentation）へ、waylandなら`embedded/wayland-debugging.md`へ移る。
   exitが`$TO_EXIT`以外でfail文言も無い場合は、crashか即時終了として`qt-window.log`の末尾を`stage-results.md`へ引用し、`debugging/investigate-crash.md`の手順でbacktraceを取る。その前に、`environment.yaml`の`timeout`の実装と`$TO_EXIT`が一致していることを確かめる（busyboxで124を期待すると、正常な起動がここに落ちる）。
10. Stage 8（最小Qt Quick）を確認する。target上の`qml` toolの有無は`COMMON-QT.md`の「host上のQt tool」と同じ扱い（meta-qt6では`qtdeclarative-tools`、名前は`qml`か`qml6`）で、どちらも無ければ`QQuickView`で`min.qml`を開くだけの最小C++ sampleで代え、代えたことを`evidence.md`に書く。
    ```bash
    set -o pipefail
    cat > "$EV/min.qml" <<'EOF'
    import QtQuick
    Rectangle { id: root; width: 320; height: 240; color: "steelblue"
        property int frames: 0
        Text { anchors.centerIn: parent; text: "Qt Quick OK"; color: "white"
            NumberAnimation on rotation { from: 0; to: 360; duration: 2000; loops: Animation.Infinite } }
        Connections { target: root.Window.window
            function onFrameSwapped() { root.frames++
                if (root.frames === 1 || root.frames % 60 === 0)
                    console.log("probe platform=" + Qt.platform.pluginName + " api=" + root.GraphicsInfo.api
                                + " opengl=" + (root.GraphicsInfo.api === GraphicsInfo.OpenGL || root.GraphicsInfo.api === GraphicsInfo.OpenGLRhi)
                                + " software=" + (root.GraphicsInfo.api === GraphicsInfo.Software) + " frames=" + root.frames) } } }
    EOF
    QML="$(command -v qml || command -v qml6)"; echo "QML=$QML" | tee -a "$EV/env.txt"
    QT_QPA_PLATFORM=$QPA QSG_INFO=1 timeout 30s "$QML" "$EV/min.qml" > "$EV/qsg-info.log" 2>&1; echo "exit=$?" | tee "$EV/qsg-info.exit"
    grep -E 'probe platform=' "$EV/qsg-info.log" | tee "$EV/qsg-probe.txt"
    grep -E 'Creating QRhi with backend|Using QRhi with backend|GL_RENDERER|render loop|Loading backend' "$EV/qsg-info.log" | tee "$EV/qsg-backend.txt"
    ```
    判定の一次証拠は、public APIのprobe（`Qt.platform.pluginName`、`GraphicsInfo.api`、`Window.frameSwapped`）の出力`qsg-probe.txt`である。Qt Quickは変化が無ければ再描画しないので、probeの`frames`はanimationがある間だけ増える。`min.qml`の回転animationを消すと`frames=1`で止まり、pass条件に届かない。`api`の数値はQt 5.15とQt 6で対応が違う（`GraphicsInfo.api`のdocumentation: https://doc.qt.io/qt-6/qml-qtquick-graphicsinfo.html ）ので、判定は`opengl=`と`software=`の真偽で行う。`QSG_INFO`のlog文言は`qCDebug`の自由文でversionで変わるため、補助の証拠にする。Qt 6.11.2の`qml`とoffscreen/vncで、このprobeが`probe platform=offscreen api=1 opengl=false software=true`を出し、`frames`が3秒で180まで増えることを確認した。
    Qt 5では`import QtQuick 2.15`と`import QtQuick.Window 2.15`に変え、`qml`が無ければ`qmlscene`を使う。`QPA=linuxfb`ではGPUを使わないので`QT_QUICK_BACKEND=software`を付ける。
    補助の証拠に使う行はversionで違う。
    ```text
    # Qt 5.15（既定のOpenGL直のpath）: qt.scenegraph.general: GL_RENDERER: <GPU名>
    #                                  threaded render loop / basic render loop
    # Qt 5.15 + QSG_RHI=1:             Using QRhi with backend <name>
    # Qt 6.0〜6.4:                     Using QRhi with backend <name>
    # Qt 6.5〜6.10:                    Creating QRhi with backend <name> for window ...
    #                                  qt.scenegraph.general: threaded render loop / basic render loop
    # QSG_RENDER_TIMING=1: Qt 5.15 "Frame rendered with '<loop>' renderloop in <N>ms"
    #                      Qt 6.5〜6.10 "syncAndRender: frame rendered in <N>ms"
    # software backend:    Loading backend software
    ```
    pass（eglfs/wayland）: `qsg-probe.txt`に`probe platform=<$QPA>`で`opengl=true`（Vulkanを使う構成なら`api`がVulkanの値）の行が1行以上あり、`frames=60`以上の行もあり、exitが`$TO_EXIT`（124、busyboxでは143）、userが回転する文字を確認した。補助として、`qsg-backend.txt`にQt 5.15では`GL_RENDERER:`、Qt 6.5以降では`Creating QRhi with backend OpenGL`、Qt 6.0〜6.4では`Using QRhi with backend OpenGL`の行があることを記録する。`frames=60`は「animationが少なくとも約1秒（60 Hzで60 frame）描かれ続けた」ことを見る下限で、性能の判定値ではない（経験則による仮置き。userと合意して`decision-log.md`に書く）。
    pass（linuxfb）: `qsg-probe.txt`に`software=true`の行と`frames=60`以上の行があり、exitが`$TO_EXIT`、userが回転する文字を確認した。
    fail（Qt 5.15）: `Failed to create OpenGL context for format QSurfaceFormat(...)`が出る。
    fail（Qt 6）: `Failed to initialize graphics backend for OpenGL.`が出る。
    failの場合、`QT_QUICK_BACKEND=software`を付けて同じcommandを`$EV/qsg-software.log`へ保存し、表示されればGL/RHI側の問題として記録する。
11. Stage 9（製品application）を起動する。
    ```bash
    set -o pipefail
    QT_QPA_PLATFORM=$QPA QSG_INFO=1 QT_LOGGING_RULES="qt.qpa.*=true" timeout 60s ./<product-app> > "$EV/product-app.log" 2>&1; echo "exit=$?" | tee "$EV/product-app.exit"
    grep -E 'is not installed|not found|Failed|Could not|cannot be mixed with others' "$EV/product-app.log" | tee "$EV/product-app-errors.txt"
    ```
    pass: exitが`$TO_EXIT`で、userが主要画面の表示とStage 3で確認したdeviceの操作へのUIの反応を確認し、`product-app-errors.txt`に`module "..." is not installed`が無い。
    fail（eglfs）: `EGLFS: OpenGL windows cannot be mixed with others.`（`qFatal`、exit 134）が出た場合は、eglfsのdocumentedな制約（1 screenにOpenGL windowは1つで、raster windowと混在できない）に違反するapplication構成の問題である。QQuickWindowとtop-levelのQWidgetを同時に出す構成で起きる。crashやQt本体のbugとして扱わず、`debugging/investigate-qt-framework-bug.md`へ進めない。
    fail（その他）: Stage 8がpassしているので、application側の問題として`debugging/`のPlaybookへ移る。
12. 最終起動手順を`$EV/startup-procedure.md`へ書く。QPA、環境変数、plugin path（`$PLUGINS`の実値）、必要なgroup、起動command、systemd unitの案を含める。
    - systemd unitには`QT_QPA_PLATFORM`を必ず明示する（未指定だと`WAYLAND_DISPLAY`、`XDG_SESSION_TYPE`、`DISPLAY`の有無でpluginが変わる）。eglfsでは`QT_QPA_EGLFS_INTEGRATION`も明示し、KMS configを使うなら`QT_QPA_EGLFS_KMS_CONFIG`のpathも書く。waylandでは`WAYLAND_DISPLAY`と`XDG_RUNTIME_DIR`をunitに書く（対話shellで動いてもserviceで落ちる原因になる）。
    - 製品設定として決める変数もここに書く。例えば`QT_QPA_EGLFS_HIDECURSOR=1`はmouseをつないだときにcursorを出さない設定で、黒画面やtearingの診断には使わない。
    - 起動時のsplash（psplash、plymouth）があるboardでは、splashとの順序をunitに書く。DRMのrendererで描くsplash（plymouthのdrm renderer等）はDRM master（`GLOSSARY.md`）を持ち、Qtは`drmSetMaster`/`drmDropMaster`を呼ばないので、splashがmasterのまま残るとQtのmode設定が拒否される。oe-coreのpsplashはfbdevへ描くのでmasterを取らないが、splashの終了とQtの最初のframeの間に黒い時間が出うる。unit案には、splashのserviceの後に起動する`After=`（oe-coreでは`psplash-start.service`）と、splashを終わらせる手順（plymouthは`plymouth quit --retain-splash`で最後の画面を残して終了、psplashは`psplash-write QUIT`）を書く。serviceとcommandの名前はBSPのimageで`systemctl list-unit-files | grep -E 'splash|plymouth'`を実行して確認する。KMS系integrationでは、KMS configの該当outputに`"mode": "current"`を書くと、splashが設定したmodeをそのまま使い、解像度の切り替えによる点滅を避けられる（点滅しないかはboardで確認する。経験則）。`Could not set DRM mode for screen <name>`のwarningのerrnoが`EACCES`（Permission denied）なら、別のprocessがDRM masterを持っていると読む（経験則）。
    - unitで起動したprocessのlogを、手順8と同じ環境変数（`QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 QT_LOGGING_RULES="qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.plugin.debug=true"`。`scripts/check_plugin_load.sh`の冒頭commentの組）で1回取り、手順8と同じ`check_plugin_load.sh`で実際に選ばれたpluginを確認して`startup-procedure.md`に写す。このとき`systemctl show -p Environment <unit>`と`tr '\0' '\n' < /proc/<pid>/environ | grep QT_`も保存する（`env.txt`は作業shellの環境で、serviceの環境ではない）。
    - unitからの起動は、少なくとも1回は電源投入からの冷起動で確かめる（reboot・電源断は承認対象）。mode設定の競合、splashとの順序、device probeの順序は、appの再起動では再現しない。冷起動で画面が出るまでの間に黒い時間や点滅があれば、userに確認してもらい`startup-procedure.md`に書く。
    - 製品imageへの組み込み（recipe、systemd unitのpackage化、OTA）は`embedded/yocto-app-integration-ota.md`で行う。

## 判定基準
- pass: 選んだQPAの経路で対象となるStage（eglfs: 1〜9、wayland: 1〜5、5W、6〜9、linuxfb: 1〜3、6〜9）がすべてpassし、unitからの冷起動を1回以上確かめ、`startup-procedure.md`と`stage-results.md`が保存されている。対象外のstage（非KMS integrationでのkmscube、linuxfbでのGPU stage等）は「対象外」と理由を`stage-results.md`に書く。
- fail: いずれかのstageがfailし、そのstage番号、command、出力の該当行が`stage-results.md`にある。
- 未判定: toolが無い、grepの結果が0件で対象の存在を確認できない、`check_plugin_load.sh`が`result=undetermined`を出した、表示をuserに確認してもらえない、承認待ち（冷起動のrebootを含む）のいずれかで止まったstageがある。そのstageを「未判定」として記録し、全体も未判定として報告する。
- 人が確認する3点:
  - `env.txt`の`TIMEOUT=`と`TO_EXIT=`。busyboxなら143、GNU coreutilsなら124で、各`.exit`の値と照らしてpass/failの読みが正しいか。
  - （PMが確認できる点）`stage-results.md`の表でpass・fail・対象外・未判定の数の和が全stage数と合い、要約1行目の「どこまで動いたか」と同じか。対象外の各行に理由があるか。
  - `qsg-probe.txt`の最後の行の`platform=`、`opengl=`、`frames=`。`platform`が期待QPA、`frames`が60以上で、userが回転を見た記録が`decision-log.md`にあるか。

## 証拠
- `<evidence-root>/bring-up-new-board/`（`$EV`）に保存する。target上で作った`$EV`は、`COMMON-QT.md`の「target上の道具」（証拠の持ち帰りの項）に従ってhostへcopyする。
- `stage-results.md`: stage番号、QPA、command、pass/fail/未判定/対象外、該当log pathの表。
- `plugin-load-check.txt`（手順8と手順12）、`env.txt`（`timeout`の実装、`QT_QPA_PLATFORM`、`WAYLAND_DISPLAY`、`XDG_SESSION_TYPE`、`DISPLAY`、`QT_QPA_EGLFS_INTEGRATION`、使った`qml`を含む）、`plugin-candidates.txt`、`egl-integrations.txt`、`dmesg.txt`、`systemctl-failed.txt`、`drm-status.txt`、`modetest.txt`、`input-devices.txt`、`evtest.log`、`dmesg-gpu.txt`、`gl-libs.txt`、`eglinfo.txt`、`kmscube.log`（KMS系のみ）、`compositor.txt`（wayland）、`qt-plugins.log`、`qt-window.log`、`qsg-info.log`、`qsg-probe.txt`、`product-app.log`と各`.exit`。
- `startup-procedure.md`: 最終起動手順。unitの`Environment=`、splashとの順序、冷起動の結果、`systemctl show -p Environment`と`/proc/<pid>/environ`の出力を含む。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。`measurements.csv`は`kmscube`のfpsを記録した場合のみ。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Qt 6.11.2、offscreen）。
- URLの参照日は2026-10-14。
- busyboxの`timeout`: coreutils/timeout.c の`timeout_main`。中間の子が孫になり`kill(parent, signo)`（:135）でsignalを送り、親は`BB_EXECVP_or_die`（:157）でPROGにexec済みなので、exit codeはPROGがSIGTERMで終わった値（143）になる。手元で同じ構造（`sh -c '(sleep 3; kill -TERM $$) & exec <qml>'`）を模擬し143を確認した。
- QPAの自動選択: 6.10.2 qtbase/src/gui/kernel/qguiapplication.cpp:1502-1531（6.5.3 同:1448-1471）。`;`区切りのfallback: 同:1292。
- eglfsのintegration候補の順と`QT_QPA_EGLFS_INTEGRATION`: 6.10.2 qtbase/src/plugins/platforms/eglfs/api/qeglfshooks.cpp:38-50（`DISPLAY`で`eglfs_x11`、無ければ`eglfs_kms`を先頭）、:54、`EGL device integration plugin keys (sorted):`は:73（5.15.19 同:115）。`Using EGL device integration`: 6.10.2 eglfs/api/qeglfsdeviceintegration.cpp:61（5.15.19 同:121）。
- device integrationのfile名: 6.10.2 qtbase/src/plugins/platforms/eglfs/deviceintegration/eglfs_kms/CMakeLists.txt:34 `OUTPUT_NAME qeglfs-kms-integration`、eglfs_viv/CMakeLists.txt:9、eglfs_mali/CMakeLists.txt:9、eglfs_kms_egldevice/CMakeLists.txt:9。keyは各`.json`の`"Keys"`。
- meta-qt6（6.8 branch）: plugin directory `QT6_INSTALL_PLUGINSDIR ?= "${libdir}/plugins"`（classes/qt6-paths.bbclass:12）、examples `QT6_INSTALL_EXAMPLESDIR ?= "${datadir}/examples"`（同:27）、`PACKAGECONFIG[examples]`（recipes-qt/qt6/qt6.inc:3）、`${PN}-examples`と`${PN}-tools`のpackage分割（qt6.inc:40、:60、:124）。
- `QRasterWindow`: 5.15.19と6.10.2のqtbase/src/gui/kernel/qrasterwindow.h。最小sampleは手元のQt 6.11.2でbuildし、offscreenで`Successfully loaded Qt platform plugin "offscreen"`とexit 124を確認した。
- Qt 6の`QT_DEBUG_PLUGINS`とrule fileの優先: 6.10.2 qtbase/src/corelib/io/qloggingregistry.cpp:520-541、`QT_LOGGING_DEBUG`: 同:284-286。
- plugin loadの判定規則: `scripts/check_plugin_load.sh`の冒頭comment（`COMMON-QT.md`の「plugin loadの判定」と同じ）。手元のQt 6.11.2（offscreen）の実logと、Qt 5.15の語順、`even though it was found`、`Ignoring QPA plugin due to mismatching Qt versions`、`unloaded library`の行を模したlogで、pass/fail/未判定のexit code（0/1/2）を確認した（2026-10-14）。
- `QT_QPA_FB_DRM`: 5.15.19 qtbase/src/plugins/platforms/linuxfb/qlinuxfbintegration.cpp:84、6.10.2 同:46（`QLinuxFbDrmScreen`を使う）。
- DRM master: 6.10.2のqtbase/src/platformsupport/kmsconvenience、plugins/platforms/eglfs、plugins/platforms/linuxfbに`drmSetMaster`/`drmDropMaster`の呼び出しは0件（5.15.19も同じ）。`Could not set DRM mode for screen %s`（`qErrnoWarning`でerrnoを付ける）: 6.10.2 eglfs/deviceintegration/eglfs_kms/qeglfskmsgbmscreen.cpp:259（5.15.19 同:261）。同じmodeと同じfbが既に設定されていればmode設定を省く判定: 6.10.2 同:228-234。
- KMS configの`"mode": "current"`: 6.10.2 qtbase/src/platformsupport/kmsconvenience/qkmsdevice.cpp:181（5.15.19 同:215）、現在のmodeの採用は6.10.2 同:291。
- `QT_QPA_EGLFS_HIDECURSOR`: 6.10.2 eglfs/api/qeglfscursor.cpp:35、eglfs_kms/qeglfskmsgbmcursor.cpp:43。
- psplash（oe-core scarthgap）: `psplash-start.service`、`psplash-systemd.service`の`After=psplash-start.service`（meta/recipes-core/psplash/files/、`SYSTEMD_SERVICE`はpsplash_git.bb:127）。`QUIT`のcommand処理: psplash psplash.c:129（https://git.yoctoproject.org/psplash/plain/psplash.c 、2026-10-14参照）。描画先はfbdev（同:250 `--fbdev`）。plymouthの`quit --retain-splash`はplymouth(1)のmanual pageの記述で、sourceは照合していない。boardのplymouthで`plymouth --help`を実行して確認する。
- `Successfully loaded Qt platform plugin`: 6.10.2 qtbase/src/gui/kernel/qguiapplication.cpp:1326（6.5.3 同:1264）。`even though it was found`: 6.10.2 同:1317-1319（5.15.19 同:1226-1228）。
- `loaded library`の語順: 5.15.19 qtbase/src/corelib/plugin/qlibrary.cpp:587、6.10.2/6.9.3/6.8.3 同:538-540、6.5.3 同:524-526。
- Qt 6.8以降のQPA pluginのversion照合: 6.10.2 qtbase/src/corelib/plugin/qfactoryloader.cpp:319-326（`Got keys from plugin meta data`は:314）、6.8.3 同:356。6.5.3には無い。`Ignoring QPA plugin due to mismatching Qt versions`の文言はv6.8.1から（v6.8.0はversion checkだけで文言が無い）。
- Wayland pluginのfile名: 6.5.3/6.8.3/6.9.3 qtwayland/src/plugins/platforms/qwayland-egl/CMakeLists.txt:12 `OUTPUT_NAME qwayland-egl`、qwayland-generic/CMakeLists.txt:11。6.10.2 qtbase/src/plugins/platforms/wayland/CMakeLists.txt:130 `OUTPUT_NAME qwayland`。
- Stage 7のlog: `qt.qpa.eglfs.kms`の`mode count:`と`Selected mode` 6.10.2 qtbase/src/platformsupport/kmsconvenience/qkmsdevice.cpp:246,311（5.15.19 同:280,345）。categoryはKMS系だけ（6.10.2 eglfs_kms_support/qeglfskmsintegration.cpp:19、qkmsdevice.cpp:22）。`Could not open/initialize egl display`: 6.10.2 eglfs/api/qeglfsintegration.cpp:93,97。`Could not create the egl surface`: 同qeglfswindow.cpp:95。`Failed to create wl_display`: 6.10.2 qtbase/src/plugins/platforms/wayland/qwaylanddisplay.cpp:329（5.15.19 qtwayland/src/client/qwaylanddisplay.cpp:149）。linuxfbの文言: 6.10.2 qtbase/src/plugins/platforms/linuxfb/qlinuxfbscreen.cpp:311,319。
- `GraphicsInfo.api`の値: 6.10.2 qtdeclarative/src/quick/items/qquickgraphicsinfo_p.h:50-66（`OpenGLRhi = OpenGL`）、5.15.19 同:84-95（`OpenGL`と`OpenGLRhi`は別の値）。`Failed to initialize graphics backend for OpenGL.`: 6.10.2 qtdeclarative/src/quick/items/qquickwindow.cpp:2004。`Failed to create OpenGL context for format`: 5.15.19 qquickwindow.cpp:3505。
- `QSG_INFO`の補助行: `GL_RENDERER` 5.15.19 qsgdefaultcontext.cpp:169。render loop 5.15.19 qsgrenderloop.cpp:301,310、6.8.3〜6.10.2 同:239,244、6.5.3 同:236,241。`Using QRhi with backend` 5.15.19 qsgrhisupport.cpp:197。`Creating QRhi with backend` 6.10.2/6.9.3 qsgrhisupport.cpp:1134、6.8.3 同:1130、6.5.3 同:1103。`Frame rendered with` 5.15.19 qsgthreadedrenderloop.cpp:906、qsgrenderloop.cpp:818。`syncAndRender: frame rendered in` 6.10.2 qsgthreadedrenderloop.cpp:841、qsgrenderloop.cpp:734（6.9.3 同:841,743、6.8.3 同:824,743、6.5.3 同:794,701）。`Loading backend software` 5.15.19 qsgcontextplugin.cpp:146、6.10.2 同:127。
- `EGLFS: OpenGL windows cannot be mixed with others.`: 6.10.2 qtbase/src/plugins/platforms/eglfs/api/qeglfswindow.cpp:78（5.15.19 同:117）。
- kmscubeがGBMでsurfaceを作ること: kmscube common.c の`gbm_surface_create_with_modifiers`（:166）。`eglinfo`の`Default display`: mesa-demosの`eglinfo`が`EGL_EXT_platform_base`の無いEGLで出す節（手元の`/usr/bin/eglinfo`の文字列で確認）。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: boardへ接続できない、reboot/flash/入力注入/compositor停止の承認待ちになった、同じstageで同じ手段を3回試して失敗した。
- escalation: Stage 4〜5でvendor binary driverが初期化に失敗し、vendor非公開情報が必要。Stage 2でkernelがdisplay controllerをprobeできずBSP側の修正が必要。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜12時間、人の指示と確認 2〜6時間（表示の目視確認と冷起動の電源操作を含む）、承認待ちの暦日 1〜5日（reboot、flash、入力注入、compositor停止の承認）。BSPやGPU driverに問題があるstageで止まると、vendorの回答待ちの分だけ延びる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=どのstage（段階）まで動いたか（全stage数のうちpassの数）、2行目=止まった原因の側（BSP・driver／Qt／application／環境）の見立てと確度、BSPの既知の不具合に当たったか、3行目=回避策の有無と検証済みか、4行目=量産imageへの影響（image再buildの要否、起動時の黒画面や点滅の有無）、5行目=残り作業の暦日とvendorへの問い合わせの有無、6行目=risk上位3つ（vendorの回答待ちで止まる、量産機で再発する等）、7行目=vendorへ問い合わせるか、回避策で進めるか、判断者と期限、8行目=担当、vendorの回答期限、次の報告日。
- `COMMON.md`の報告8項目。
- stageごとの結果表（`stage-results.md`の内容）と、採用したQPAとdevice integration、その決め方。
- 最初にfailしたstageと、そのstageで取得した出力の該当行。
- 最終起動手順（環境変数、plugin path、起動command）。

## 次のPlaybook
- Stage 7がeglfsでfail（黒画面を含む）: `embedded/eglfs-debugging.md`へ。黒画面だけならStage H（presentation）から始める。`qt-window.log`、`drm-status.txt`、`eglinfo.txt`、`kmscube.log`、`egl-integrations.txt`、`environment.yaml`を引き継ぐ。
- Stage 5WまたはStage 7がwaylandでfail（黒画面を含む）: `embedded/wayland-debugging.md`へ。`compositor.txt`、`qt-window.log`、`environment.yaml`を引き継ぐ。
- Stage 5がfail、またはStage 8で`QT_QUICK_BACKEND=software`のみ表示できる: `embedded/gpu-driver-investigation.md`へ。`eglinfo.txt`、`kmscube.log`（KMS系のみ）、`qsg-info.log`、`dmesg.txt`、Stage 5で対象外にした項目を引き継ぐ。
- Stage 6でlibraryやpluginが欠けていてYocto imageが原因: `embedded/yocto-qt-integration.md`へ。`qt-plugins.log`と`ldd-missing.txt`を引き継ぐ。
- Stage 9で描画不良: `debugging/investigate-rendering-problem.md`へ。crash: `debugging/investigate-crash.md`へ。`product-app.log`と`stage-results.md`を引き継ぐ。
- 全stage pass後に性能確認が必要: `performance/rendering-performance.md`へ。`startup-procedure.md`を引き継ぐ。
- 2画面、画面回転、touchの座標合わせが要る: `embedded/eglfs-debugging.md`の「2画面」「回転」の節とStage Iへ。`startup-procedure.md`を引き継ぐ。
- 受注前の評価（Stage 8で止めた場合） → `consulting/feasibility-poc.md`。`stage-results.md`、`environment.yaml`、BSPのknown issues（前提条件で`evidence.md`に記録したもの）を引き継ぐ。
- 全stage pass後に製品imageとOTAへ組み込む: `embedded/yocto-app-integration-ota.md`へ。`startup-procedure.md`（unit案、環境変数）を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
