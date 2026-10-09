# QtとGPU driverの相互作用を調査する

## 目的
graphics問題がapplication、Qt scene graph/RHI、GL/Vulkan API層、compositor、DRM/KMS、vendor driverのどこにあるかを、GPU stackの記録、backend切り替え、最小workloadへの縮小で特定し、driver原因と言う前に再現可能な証拠を作る。GL call列そのものの検証（API trace、debug output）は`graphics/opengl-diagnosis.md`が受け持つ。

## 前提条件
- 最初に、vendor BSPのrelease noteのknown issuesと、vendorが検証したQt version（BSP layerがmeta-qt6/meta-qt5に当てているbbappendの版）を確認し、BSP release名、文書のURLかfile名、該当するknown issueの番号を`evidence.md`に記録する。Yocto build環境があれば`bitbake-layers show-appends qtbase`（Qt 6ではqtdeclarative、qtwayland、qtmultimediaも）の出力を`$EV/qt-appends.txt`に保存し、release noteの記述と照合する。既知のdriver不具合をここで見つければ手順2以降を短縮できる（経験則）。文書が手に入らない場合は「未確認」と書いて進む。
- targetへsshで入れ、`dmesg`を読め、`/dev/dri/`（非KMS構成ではvendorのdevice node）へアクセスできる。
- target上の道具（`timeout`の実装、`ldd`、shell、debug tool、証拠の持ち帰り方法）を、`COMMON-QT.md`の「target上の道具」に従って最初に確認し、`environment.yaml`に書く。
- `eglinfo`または`glxinfo`、`vulkaninfo`（Vulkanを使う場合）、非Qt GL workload（KMS系とwaylandでは`kmscube`/`es2gears_wayland`/`glmark2-es2-drm`、非KMS integrationの`eglfs_viv`/`eglfs_mali`/`eglfs_brcm`等ではBSP付属のvendor EGL demo）のうち1つ以上がある。無い場合は手順6の非Qt workloadの行を「未判定」とする（imageへの追加は`COMMON-QT.md`の「target上の道具」のrecipe名で依頼する）。各toolのflagは対象環境で`--help`を実行して確認する。
- `/sys/kernel/debug/`を読むにはroot権限とdebugfsのmountが要る。どちらも承認対象なので、承認が無ければ手順2を「未判定」とする。
- 電源断、reboot、driver moduleのunload/reload、driver packageの入れ替え、compositorや製品applicationの停止は、操作ごとにuserの承認を得る。

## 入力
- 症状（crash、hang、描画崩れ、黒画面、性能低下）と再現手順。
- Qt version、QPA、eglfsならdevice integration、使用backend（Qt 5.15: 既定はOpenGL直、`QSG_RHI=1`でRHI。Qt 6: `QSG_RHI_BACKEND`）。語の意味は`GLOSSARY.md`の「QtのGUIの層」「Qt Quickの描画」を参照する。
- 前のPlaybook（`embedded/eglfs-debugging.md`、`embedded/wayland-debugging.md`、`debugging/investigate-rendering-problem.md`、`graphics/*`）の`environment.yaml`、log、最小reproducer。`debugging/investigate-rendering-problem.md`から来た場合は、その`backend-matrix.md`を引き継ぎ、手順6で行を追加する（作り直さない）。

## 実行手順
code blockはすべて同じshellで実行し、`$EV`と`$TO_EXIT`を引き継ぐ。`<app>`の起動は`timeout`で止め、exit codeとfail文言の有無を別々に記録する。timeoutまで生きていたときのexit codeは、GNU coreutilsでは124、busyboxでは143である（手順1で`$TO_EXIT`に入れる）。

1. evidence directoryを初期化し、GPU stackを記録して`$EV/gpu-stack.md`に表（層、名前、version、取得command）を作る。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/gpu-driver-investigation"; mkdir -p "$EV"
   TO_IMPL="$(readlink -f "$(command -v timeout)")"
   case "$TO_IMPL" in *busybox*) TO_EXIT=143;; *) TO_EXIT=124;; esac
   echo "TIMEOUT=$TO_IMPL TO_EXIT=$TO_EXIT" | tee "$EV/timeout-impl.txt"
   dmesg 2>&1 | grep -i -E 'drm|gpu|galcore|etnaviv|panfrost|pvr|mali' | tee "$EV/dmesg-gpu.txt"
   lsmod | grep -i -E 'galcore|etnaviv|panfrost|pvr|mali|lima|msm|vc4|i915|xe|amdgpu' | tee "$EV/lsmod-gpu.txt"
   eglinfo > "$EV/eglinfo.txt" 2>&1; glxinfo > "$EV/glxinfo.txt" 2>&1; vulkaninfo --summary > "$EV/vulkaninfo.txt" 2>&1
   ls -l /usr/lib*/libEGL.so* /usr/lib*/libGLESv2.so* /usr/lib*/libgbm.so* /usr/lib*/libvulkan.so* 2>&1 | tee "$EV/gpu-libs.txt"
   { opkg list-installed 2>/dev/null; rpm -qa 2>/dev/null; dpkg -l 2>/dev/null; } | grep -i -E 'mesa|mali|vivante|imx-gpu|pvr|libegl|libgles|vulkan' | tee "$EV/gpu-packages.txt"
   # 性能と再現条件を固定するための状態（CPU governor、GPU devfreq、thermal）。症状の前後で2回取る
   for f in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor /sys/devices/system/cpu/cpu*/cpufreq/scaling_cur_freq \
            /sys/class/devfreq/*/governor /sys/class/devfreq/*/cur_freq /sys/class/thermal/thermal_zone*/type /sys/class/thermal/thermal_zone*/temp; do
     [ -r "$f" ] && echo "$f: $(cat "$f")"
   done 2>&1 | tee "$EV/clock-thermal-before.txt"
   { uname -a; cat /proc/cmdline; tr '\0' '\n' < /proc/device-tree/compatible; } 2>&1 | tee "$EV/kernel-dt.txt"
   ```
   `eglinfo.txt`の`EGL vendor string`/`EGL version string`/`OpenGL ES profile renderer`（vendor EGLが`EGL_EXT_platform_base`を持たない非KMS構成では`Default display`の節）、`vulkaninfo.txt`の`deviceName`/`driverVersion`/`driverName`を`environment.yaml`へ書く。`gpu-packages.txt`が0行なら、package managerが無いか名前が違うので「未判定」とし、`gpu-libs.txt`のpathとsymlink先で代用する。vendor名とdriver versionは`COMMON.md`の「秘密情報のmask」の対象である。
   `clock-thermal-before.txt`のgovernor（`performance`/`ondemand`/`schedutil`等）、GPU devfreqの`cur_freq`、thermal zoneの温度を`gpu-stack.md`の「clockとthermal」の行に書く。症状の再現後に同じloopを`$EV/clock-thermal-after.txt`へ取り、GPU clockが下がっているか、温度がBSPのtrip pointに近いかを比べる。governorとthermalの差で性能の再現が揺れる（経験則）ので、比較するrun同士は同じgovernorで取る。`/sys/class/devfreq/`が空のSoC（vendor driverが独自のsysfsを持つ）では、BSPの文書のpathを使い、無ければ「未判定」とする。
   KMS系か非KMSかを、`eglfs`なら前のPlaybookの`Using EGL device integration`の行、waylandならcompositorのbackend（DRM/KMS）で決め、`gpu-stack.md`の先頭に書く。手順6と7の非Qt workloadの選び方がこれで変わる。
2. DRM debugfsを記録する。debugfsのmountとroot権限での読み取りは、userの承認を得てから実行する。非KMS構成では「対象外」とする。
   ```bash
   set -o pipefail
   mount | grep -q debugfs || echo "debugfs未mount: mountは承認後に行う" | tee "$EV/debugfs.txt"
   # 承認を得てから実行する:
   # mount -t debugfs none /sys/kernel/debug
   { cat /sys/kernel/debug/dri/0/name; cat /sys/kernel/debug/dri/0/clients; } 2>&1 | tee -a "$EV/debugfs.txt"
   cat /sys/kernel/debug/dri/0/state > "$EV/drm-state.txt" 2>&1
   ```
   `clients`にapplicationとcompositorが出るか、`state`でactiveなcrtc/plane/fbを記録する。承認が無い場合は「未判定」とする。
3. Qt側のbackend情報を記録する。
   ```bash
   set -o pipefail
   QSG_INFO=1 timeout 30s ./<app> > "$EV/qsg-info.log" 2>&1; echo "exit=$?" | tee "$EV/qsg-info.exit"
   grep -E 'Creating QRhi with backend|Using QRhi with backend|GL_RENDERER|OpenGL VENDOR|Physical device|using this physical device|render loop' "$EV/qsg-info.log" | tee "$EV/rhi-info.log"
   ```
   ```text
   # Qt 6.5〜6.10: QSG_INFO=1 は qt.scenegraph.general と qt.rhi.general の両方を有効にする
   #   qt.scenegraph.general: Creating QRhi with backend <name> for window ...
   #   qt.rhi.general: OpenGL VENDOR: <v> RENDERER: <r> VERSION: <ver>
   #   qt.rhi.general: Physical device <n>: '<name>' ... / using this physical device
   # Qt 5.15（OpenGL直）: qt.scenegraph.general: GL_RENDERER: <r>
   # Qt 6.0〜6.4: Using QRhi with backend <name>
   # Qt 5.15 + QSG_RHI=1: Using QRhi with backend <name>（QSG_INFOがあればqt.rhi.generalも有効になる）
   ```
   上の行は`qCDebug`の自由文で、versionで変わる（例: `Using QRhi`→`Creating QRhi`）。一次証拠はpublic APIのprobeにする。`embedded/bring-up-new-board.md`手順10の`min.qml`は、`Qt.platform.pluginName`、`GraphicsInfo.api`、`Window.frameSwapped`の回数を`probe platform=... api=... frames=...`の形で出力する。C++のapplicationでは`QGuiApplication::platformName()`、`QQuickWindow::graphicsApi()`（Qt 6）または`window->rendererInterface()->graphicsApi()`、OpenGLなら`QOpenGLContext::currentContext()->format()`を1回出力させる。log行は補助の証拠として`rhi-info.log`に残す。
   `rhi-info.log`もprobeの出力も0行なら、backend情報を取れていないので「未判定」とする。Qtが報告するrenderer名が`eglinfo.txt`のrendererと一致しない場合は、Qtが別の`libEGL`/`libGLESv2`を読んでいる可能性をStrong hypothesisとし、`<app>`とQt GUI libraryの依存（`ldd`、無ければ`COMMON-QT.md`の「target上の道具」の代替）を`$EV/ldd-gl.txt`へ保存して確認する。
4. driverのdebug出力を付けて再現する。
   ```bash
   set -o pipefail
   dmesg -w > "$EV/dmesg-live.txt" 2>&1 & DMESG_PID=$!
   MESA_DEBUG=1 LIBGL_DEBUG=verbose EGL_LOG_LEVEL=debug timeout 60s ./<app> > "$EV/driver-debug.log" 2>&1; echo "exit=$?" | tee "$EV/driver-debug.exit"
   kill "$DMESG_PID"
   grep -i -E 'hang|timeout|fault|recover|reset' "$EV/dmesg-live.txt" | tee "$EV/dmesg-gpu-fault.txt"
   ```
   busyboxの`dmesg`に`-w`が無い場合は、起動前と終了後に`dmesg`を保存して差分を取る。Mesa以外のvendor driverでは`MESA_*`/`LIBGL_*`は効かないので、vendor documentationのdebug変数名を`evidence.md`に出典付きで書き、確認できないものは使わない。
   `dmesg-gpu-fault.txt`にGPU hang/fault行が症状と同時刻に出れば、kernel driver以下の証拠として記録する。
5. Vulkanを使う場合は、WSIとQPAの組み合わせを確認する。
   ```bash
   set -o pipefail
   vulkaninfo 2>/dev/null | grep -oE 'VK_KHR_(wayland_surface|xcb_surface|xlib_surface|display)\b' | sort -u | tee "$EV/vk-wsi.txt"
   ```
   compositorの無い画面へVulkanで出す拡張は`VK_KHR_display`である。Qt 6.5〜6.10のeglfsは`createPlatformVulkanInstance`を持たないので、eglfs上で`QSG_RHI_BACKEND=vulkan`は使えない。compositor無しでVulkanを試す場合は`QT_QPA_PLATFORM=vkkhrdisplay`を使い、displayとmodeは`QT_VK_DISPLAY_INDEX`/`QT_VK_MODE_INDEX`で選ぶ。Qt 5.15のeglfsはVulkan instanceの作成をdevice integrationへ委譲し、実装を持つのは`eglfs_viv`だけで、`vkkhrdisplay` pluginは無い。
6. 最小workloadへ縮小し、どこまで再現するかを`$EV/backend-matrix.md`に表で記録する。
   ```bash
   set -o pipefail
   for cond in "QT_QUICK_BACKEND=software" "QSG_RENDER_LOOP=basic" "QSG_RHI_BACKEND=opengl" "QSG_RHI_BACKEND=vulkan" "QSG_RHI_PREFER_SOFTWARE_RENDERER=1"; do
     env "$cond" QSG_INFO=1 timeout 30s ./<app> > "$EV/matrix-${cond%%=*}-${cond#*=}.log" 2>&1; echo "$cond exit=$?" | tee -a "$EV/matrix.exit"
   done
   QML="$(command -v qml || command -v qml6)"; echo "QML=$QML" | tee -a "$EV/timeout-impl.txt"
   QSG_INFO=1 timeout 30s "$QML" "$EV/min.qml" > "$EV/matrix-min-qml.log" 2>&1; echo "min-qml exit=$?" | tee -a "$EV/matrix.exit"
   ```
   `$EV/min.qml`は`embedded/bring-up-new-board.md`手順10の`min.qml`と同じ内容（回転animation付き）で作る（Qt 5では`import QtQuick 2.15`と`import QtQuick.Window 2.15`）。probeの`frames`はanimationがある間だけ増えるので、animationを外した`min.qml`では`frames=1`で止まり、「描画が止まった」と誤って読む。`qml`も`qml6`も無いimageでは、bring-upの手順10と同じく最小C++ sampleで代える。各runで、probeの`api`（無ければ手順3と同じbackend行）を確認し、意図したbackendで起動していないrunは「未判定」とする。
   software backendとの比較の読み方に注意する。software adaptation（`GLOSSARY.md`）はbatch rendererとは別のrendererで、ShaderEffect、particle、`layer.effect`等を描かず、textの描き方も違う。effectを含む領域では「softwareで消えた」は何も言えない。softwareで再現しない場合もbatch renderer（Qt）とdriverの両方が候補に残る。
   `QT_QUICK_BACKEND=software`と`QSG_RENDER_LOOP`はQt 5/6共通である。`QSG_RHI_BACKEND`と`QSG_RHI_PREFER_SOFTWARE_RENDERER`はQt 6では常に有効で、Qt 5.15では`QSG_RHI=1`のときだけ有効である。このPlaybookではQt 5.15は既定のOpenGL直のpathを前提にし、`QSG_RHI=1`の行は試した場合だけ書く。
   非Qt workloadは構成で選ぶ。KMS系integrationとwaylandでは`kmscube`、`glmark2-es2-drm`、`es2gears_wayland`を使う。これらは`/dev/dri`のDRM masterやcompositorを使うので、Qt applicationやcompositorの停止が要る場合はuserの承認を得てから実行する。非KMS integration（`eglfs_viv`、`eglfs_mali`、`eglfs_brcm`等）では、kmscubeとGBMを使うworkloadは構成上動かないので実行せず、BSP付属のvendor EGL demoを使う。出力は`$EV/nonqt-<tool>.log`へ保存する。
   表の行は「製品application」「最小Qt Quick」「software backend」「別RHI backend」「非Qt GL workload」「非Qt Vulkan workload（`vkcube`等、該当時のみ）」、列は「再現する/しない/未判定/この構成で対象外」と、使ったtool名と根拠log path。非KMS構成でkmscubeを実行しなかった行は「この構成で対象外」とし、代わりに使ったvendor EGL demoの名前を書く。どちらも無ければ「未判定」で、「再現しない」と書かない。
7. 責任範囲を判定する。分類は「Qt（module名、またはQPA plugin名: eglfs/wayland/xcb）」「compositor」「EGL/GPU driver」「application」に分ける。QPA pluginはQtの一部であり、Qtの外へ分類しない。Qtの分類は、前提条件の`qt-appends.txt`でBSP layerがQtのrecipeに`.bbappend`とpatchを当てていれば「Qt（vendor patch適用）」、当てていなければ「Qt（upstream）」と書き分ける。vendor patch適用のQtで再現した場合は、同じversionのupstreamのQt（patchを外したbuild）で再現するかを確かめるまで、Qt Projectへの報告対象にしない（報告先はBSP vendorが先になる）。以下の「非Qt GL workload」は、手順6で構成に合わせて選んだもの（KMS系ではkmscube等、非KMSではvendor EGL demo）を指す。`backend-matrix.md`でその行が「未判定」なら、Qt内外の切り分けはできないので、どの分類にも入れずUnknownsに書く。
   - 非Qt GL workloadで再現し、`dmesg-gpu-fault.txt`にGPU faultがある: kernel driver以下をStrong hypothesis（確度高）とし、確定に要る実験（別driver version、vendorの再現）とvendorへ出す再現手順を書く。
   - 非Qt GL workloadで再現せず、Qtの最小Qt Quickや製品applicationで再現する: QtまたはapplicationのGL call列の検証が要るので、`graphics/opengl-diagnosis.md`へ移る。このPlaybookへは戻らず、opengl-diagnosis側でdriver原因かを結論する。
   - software backendで再現しない: GPU path内と絞れるが、driver原因とは言わない。batch renderer、RHI backend（Qt）も候補に残る。
   - 非Qt GL workloadで再現せず、同じbackendをllvmpipe/lavapipe（`GLOSSARY.md`）等のsoftware実装（`QSG_RHI_PREFER_SOFTWARE_RENDERER=1`、Mesaなら`LIBGL_ALWAYS_SOFTWARE=1`）で動かしても再現する: driverではなくQt（RHI backend、scene graph）またはapplicationの候補とする。Qt本体と判断する前に、`debugging/investigate-qt-framework-bug.md`の入口条件を確認する。
     - vendor GPU blobのimageにはMesaのllvmpipe/lavapipeが通常入っていないので、この条件はtarget上では満たせないことが多い。その場合は「target上ではsoftware実装で未確認」と書き、次のどちらかで代えたことを`decision-log.md`に書く。（a） Mesaを含む同じYocto releaseのQEMU image（`runqemu ... publicvnc`で表示をVNCで見る）で、同じQt version、同じbackendの最小QMLを`LIBGL_ALWAYS_SOFTWARE=1`で動かす。（b） 同じSoCでMesaのopen driver（etnaviv、panfrost等）を使うimageがあれば、それで同じ最小QMLを動かす。どちらも無ければ未判定のままにし、framework-bugへ移るかはuserが決める。
   - Qt 6で`QSG_RHI_BACKEND`を変えると再現しない: 特定backendのRHI実装かdriverの組み合わせとして記録し、Vulkanだけで再現する場合は`graphics/vulkan-diagnosis.md`へ移る。
8. 回避策を提案する場合は、その性能影響を測る。計装は`performance/measurement-harness.md`（`performance/performance-investigation.md`の手順4が参照する計装と`measure.sh`）に揃え、条件を`baseline`と`workaround`（提案する環境変数、例: `QT_QUICK_BACKEND=software`）の2つにする。run数と採否は`COMMON-QT.md`の「修正の採否の2段階」に従う（差が大きければ各5〜10 run、小さければ各30 run以上と`run_over15`のMann-Whitney U検定）。`measurements.csv`は`COMMON.md`の7列で書く。
   回避策で症状が消えたことの確認は、少なくとも1回をsystemd unitからの冷起動（電源断からのboot、承認対象）で行う。mode設定の競合、device probeの順序、GPU firmwareのloadの遅れは、appの再起動では出ず冷起動でだけ出る（経験則）。冷起動を確認できなければ「冷起動は未検証」と書く。
   render loopのlog（`QSG_RENDER_TIMING=1`）は回避策の比較に使わない。software backendは`QSG_RENDER_TIMING=1`で時間を出さず（`qt.scenegraph.time.*`を有効にするのはGPU側のcontextだけ）、出る場合もrender loopの時間は整数msでswap待ちを含み、vsync有効時は表示間隔に張り付くからである。`frameSwapped`間隔はpublic APIなので、backendの違いと文言の変更の影響を受けない。採用した方法を`decision-log.md`に書く。
9. driver versionの差分を調べる。別versionのdriverがimage内またはvendor BSPにある場合、`environment.yaml`に両方を書く。入れ替えはpackage変更なので、userの承認を得てから行う。

## 判定基準
- pass: `gpu-stack.md`と`backend-matrix.md`が埋まり、責任範囲（application / Qt / API層 / compositor / DRM / vendor driver）が1つに絞られ、その根拠（dmesg行、matrixの行、backend情報の行）が`evidence.md`にある。GL call列の検証が要ると判定して`graphics/opengl-diagnosis.md`へ移した場合も、`backend-matrix.md`が埋まっていればこのPlaybookはpassとする。起動の成否はexit `$TO_EXIT`（124、busyboxでは143。`COMMON-QT.md`の「target上の道具」で実装を先に記録する）とfail文言の有無で読む。
- fail: matrixのうち「製品application」以外がすべて「未判定」で、縮小ができていない。
- 未判定: 非Qt workloadが無い（非KMS構成でvendor EGL demoも無い場合を含む）、Qt内外の切り分けができない、または`rhi-info.log`もprobeも0行でbackendを特定できない。この場合は責任範囲をUnknownsとして報告する。
- 人が確認する3点:
  - （PMが確認できる点）`backend-matrix.md`の各行で「再現する／しない／未試行」の数の和が試した組み合わせの数と合い、要約2行目の原因の側がその表（どの方式で再現し、どれで再現しないか）から読めるか。
  - 「driver原因」とする報告では、`dmesg-gpu-fault.txt`の行の時刻が症状の時刻と重なるか。
  - 「Qt原因」とする報告では、software実装での再現をtarget上で確かめたのか、QEMU等で代えたのかが`decision-log.md`に書かれているか。

## 証拠
- `<evidence-root>/gpu-driver-investigation/`（`$EV`）に保存する。target上で作った`$EV`は、`COMMON-QT.md`の「target上の道具」（証拠の持ち帰りの項）に従ってhostへcopyする。
- `gpu-stack.md`、`qt-appends.txt`（Yocto build環境がある場合）、`clock-thermal-before.txt`、`clock-thermal-after.txt`、`kernel-dt.txt`、`vendor-escalation.md`（vendorへ出す場合）、`timeout-impl.txt`、`dmesg-gpu.txt`、`lsmod-gpu.txt`、`gpu-libs.txt`、`gpu-packages.txt`、`eglinfo.txt`、`glxinfo.txt`、`vulkaninfo.txt`、`debugfs.txt`、`drm-state.txt`、`qsg-info.log`、`rhi-info.log`、`driver-debug.log`、`dmesg-live.txt`、`dmesg-gpu-fault.txt`、`vk-wsi.txt`、`matrix-*.log`、`nonqt-*.log`、`backend-matrix.md`。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。回避策を測った場合は`measurements.csv`。

### 根拠（source位置）
- 検証状況: command実行済み（Qt 6.11.2の`qml`、offscreenとvnc）。
- busyboxの`timeout`のexit code: `embedded/bring-up-new-board.md`の「根拠」（busybox coreutils/timeout.c `timeout_main`）。
- `QSG_INFO`と`qt.rhi.general`: 6.10.2/6.9.3 qtbase/src/gui/rhi/qrhi.cpp:31（`Q_LOGGING_CATEGORY_WITH_ENV_OVERRIDE`）、6.8.3 同:8499-8500、6.5.3 同:5601-5602（QRhi生成時に`setEnabled`）、5.15.19 同:57、:4278-4279。
- `Creating QRhi with backend`: 6.10.2/6.9.3 qtdeclarative/src/quick/scenegraph/qsgrhisupport.cpp:1134、6.8.3 同:1130、6.5.3 同:1103。`Using QRhi with backend`: 5.15.19 同:197。`GL_RENDERER`: 5.15.19 qsgdefaultcontext.cpp:169。
- `OpenGL VENDOR`: 6.10.2 qtbase/src/gui/rhi/qrhigles2.cpp:839、6.9.3 同:804、6.8.3 同:780、6.5.3 同:701。`Physical device`/`using this physical device`: 6.10.2 qrhivulkan.cpp:606,620、6.9.3 同:566,580、6.8.3 同:483,497、6.5.3 同:371,385。
- Vulkanと QPA: 6.10.2で`createPlatformVulkanInstance`を持つのは`qtbase/src/plugins/platforms/`のcocoa、android、vkkhrdisplay、wayland、xcb、windowsだけ。`QT_VK_DISPLAY_INDEX`/`QT_VK_MODE_INDEX`: 6.5.3/6.8.3/6.9.3/6.10.2 vkkhrdisplay/qvkkhrdisplayvulkaninstance.cpp:118-121。6.9以前のwayland: 6.9.3 qtwayland/src/client/qwaylandintegration.cpp:297。Qt 5.15: 5.15.19 eglfs/api/qeglfsintegration.cpp:251-253、eglfs/deviceintegration/eglfs_viv/qeglfsvivintegration.cpp:114。
- `QSG_RHI_BACKEND`/`QSG_RHI_PREFER_SOFTWARE_RENDERER`: 6.10.2 qsgrhisupport.cpp:77、qquickgraphicsconfiguration.cpp:837。Qt 5.15: 5.15.19 qsgrhisupport.cpp:147-148,189。
- `QSG_RENDER_TIMING`がsoftware backendで効かない理由: 6.10.2 qtdeclarative/src/quick/scenegraph/qsgdefaultcontext.cpp:72-79（5.15.19 同:107-108）、adaptations/software/qsgsoftwarecontext_p.h:40。software render loopのcategory: 6.10.2 adaptations/software/qsgsoftwarerenderloop.cpp:25（5.15.19 adaptations/software/qsgsoftwarecontext.cpp:72）。`Frame rendered with 'software' renderloop`: 5.15.19 qsgsoftwarerenderloop.cpp:208、6.5.3/6.8.3 同:177、6.9.3/6.10.2 同:180。
- probeの`frames`がanimationがある間だけ増えること: 手元のQt 6.11.2の`qml`でoffscreenとvncの両方で、回転animation無しでは`frames=1`、有りでは3秒で`frames=180`。
- kmscubeがGBMを使うこと: kmscube common.c :166 `gbm_surface_create_with_modifiers`。`eglinfo`の`Default display`: mesa-demosの`eglinfo`（手元の`/usr/bin/eglinfo`の文字列で確認）。
- CPU governor、devfreq、thermalのsysfs: Linux kernelのABI文書 Documentation/ABI/testing/sysfs-devices-system-cpu（`cpufreq/scaling_governor`）、sysfs-class-devfreq（`governor`、`cur_freq`）、sysfs-class-thermal（`thermal_zoneN/temp`、`type`）。Qtのsourceに依存しない。どの値で性能が揺れるかは経験則。
- `bitbake-layers show-appends`: bitbake master lib/bblayers/query.py:283（`do_show_appends`）、:545（subcommandの登録）。recipeごとに適用される`.bbappend`のpathを出す。
- `eglretrace`: apitraceのretrace tool（https://github.com/apitrace/apitrace/blob/master/docs/USAGE.markdown 、2026-10-14参照）。
- `runqemu`の`publicvnc`と`egl-headless`: poky scarthgap scripts/runqemu:75、:84。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: targetへ接続できない、debugfs mount・compositor停止・driver入れ替えの承認待ち、同じ手段で3回失敗した。
- escalation: vendor binary driverの内部挙動が原因と疑われ、vendorの非公開情報が必要。GPU hangの再現にhardware固有の条件が要り検証環境が無い。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 3〜8時間、人の指示と確認 1〜3時間、承認待ちの暦日 1〜5日（debugfs mount、compositor停止、driver入れ替え、冷起動の承認）。driverの不具合と判定した後のvendorの回答待ちは暦日として別に書く。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=描画の問題がどの層にあるか特定できたか、直ったか。2行目=原因の側（手順7の分類: application／Qt（upstream）／Qt（vendor patch適用）／compositor／EGL・GPU driver）の見立てと確度。3行目=回避策（例: 描画方式の切り替え）とその性能影響を測ったか。4行目=影響する機器とdriver version、driver更新がBSP更新（image再build）を要するか、OTAで直せるか。5行目=暦日と工数、vendorへの問い合わせと回答期限。6行目=risk上位3つ（回避策の性能低下、driver更新待ちで止まる）。7行目=回避策を採るか、vendorへ原因を伝えて問い合わせるか（社外へ出す承認）、判断者と期限。8行目=担当、vendorの回答期限、次の報告日。
- `COMMON.md`の報告8項目（engineer向けの添付）。
- `gpu-stack.md`の表（clockとthermalの行を含む）と`backend-matrix.md`の表。
- 最小reproducer（Qt内/Qt外）とそのcommand。
- 責任範囲の判定と、BSP release noteのknown issuesとの照合結果。
- driver側と判定してvendorへ出す場合は`$EV/vendor-escalation.md`。送付は`COMMON.md`の承認（userと組織）を得てから行い、`COMMON.md`の「秘密情報のmask」はvendorとのNDAの範囲に合わせてuserと決める。雛形は次の項目を1行ずつ埋める。
  - BSP release名とYocto release、vendor layerのcommit
  - kernel version（`uname -a`）と`/proc/cmdline`
  - device tree（`/proc/device-tree/compatible`、使ったdtbのfile名）
  - GPU driverのversion文字列（`dmesg-gpu.txt`のload行、`eglinfo.txt`のvendor/version/renderer）
  - Qtを含まないreproducer（vendor EGL demoのcommand、またはapitraceで取ったtraceとそれを`eglretrace`で再生するcommand）
  - 発生頻度（N回中M回）と条件（clockとthermalの状態、冷起動か）
  - 期待する結果と実際の結果、`dmesg-gpu-fault.txt`の該当行
  - escalationの判定条件: Qtを含まないreproducerで再現する（apitraceのtraceを`eglretrace`で再生して同じ症状が出る、またはvendor EGL demoで出る）。traceの再生で再現しない場合はvendorへは「Qt経由でのみ再現」と明記し、先に`graphics/opengl-diagnosis.md`でGL call列を確かめる。

## 次のPlaybook
- 非Qt GL workloadで再現せずQt側でのみ再現し、GL call列の検証が要る: `graphics/opengl-diagnosis.md`へ。`backend-matrix.md`、`gpu-stack.md`、`eglinfo.txt`を引き継ぐ。opengl-diagnosisからこのPlaybookへは戻さない。
- Vulkan backendのみ再現: `graphics/vulkan-diagnosis.md`へ。`vulkaninfo.txt`、`vk-wsi.txt`、`backend-matrix.md`を引き継ぐ。
- Qt scene graph/RHIの内部挙動が原因: `debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たし、次の条件もすべて満たす場合 → `debugging/investigate-qt-framework-bug.md`。非Qt workload（KMS系: `kmscube`、`weston-simple-egl`、`glmark2-es2-drm`等。非KMS: vendor EGL demo）では再現しない。同じbackendのsoftware実装（llvmpipe/lavapipe。target上で無ければ手順7の代替）でも再現する。Qt標準のItemだけの最小QMLで再現し、application固有の`QSGNode`、`QSGMaterialShader`、`.qsb`、custom QQuickItemを含まない。documentedな制約に該当しない。version条件は、同じLTS系列の最新patch release（商用を含む）で再現する（未確認ならframework-bugのstep 6で確認する）。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。`backend-matrix.md`、probeの出力、最小Qt Quick reproducerを引き継ぐ。
- driver versionやpackage構成の変更が必要: `embedded/yocto-qt-integration.md`へ。`gpu-stack.md`を引き継ぐ。
- 回避策の性能影響を詰める: `performance/rendering-performance.md`へ。`measurements.csv`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
