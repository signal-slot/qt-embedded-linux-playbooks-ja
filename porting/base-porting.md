# Qtを新しいOS/BSPへbase portingする

## 目的
新しいOS/BSP向けにQtをconfigureし、既存のQPA pluginとbackendで足りるかを先に判定して、必要なplatform integration codeを最小範囲に限定する。対象はQt configureと新OS対応（Qt Coreとoffscreenでの Qt GUI）までとし、display、GPU、入力を含むruntimeのbring-upは`embedded/bring-up-new-board.md`へ委譲する。

## 前提条件
- target向けのcross toolchain（compiler、sysroot）とhost build環境がある。ない場合は`environment/setup-cross-compilation.md`または`environment/setup-yocto-qt.md`を先に実行する。
- targetへbinaryを転送し、shellで実行できる。deploy/flashはuserの承認を得る。転送方法（`scp -O`、read-only rootfsでの`/tmp`配置）、target上の`timeout`の実装、`$EV`の持ち帰りは`COMMON-QT.md`の「target上の道具」に従い、cross buildと転送の手順は`environment/setup-yocto-qt.md`（SDKでのbuild）と`environment/setup-cross-compilation.md`（転送）を使う。転送できない場合は、`CMAKE_CROSSCOMPILING_EMULATOR`（例: qemu-user）でhost上のtest実行を代替し、その旨を報告に書く。
- Qt source（対象version tag）を読める。Yocto userは`bitbake -e qtbase | grep ^S=`が示すdirectoryにqtbaseのsourceがある（`bitbake qtbase -c unpack`済みの場合）。sourceが無くても、手順5のsampleはこのPlaybookのcodeで足りる。
- 既存のLinux系BSPで、OSとQtのconfigureに変更が要らずboardのdisplay/GPU/入力だけが新しい場合は、このPlaybookではなく`embedded/bring-up-new-board.md`を使う。

## 入力
- target OS/BSPの情報（kernel、libc、display stack、GPU driver、input device）。
- BSPのrelease noteとknown issues、vendorが検証したQt versionとvendorがQtへ当てているpatch（Yoctoでは`bitbake-layers show-appends qtbase`）。最初に`evidence.md`へ記録し、既知の不具合とQt versionの制約を先に除く。
- 必要なQt module（Core、GUI、Quick、Multimedia等）と描画backend（OpenGL ES、Vulkan、softwareのみ）。
- `embedded/bring-up-new-board.md`を実行済みなら、各stageの結果。

## 実行手順
1. targetの能力を記録し、`environment.yaml`へ書く。実行場所ごとにblockを分ける。target上で作った`$EV`のfileは、終了時にhostの同名directoryへcopyする（`COMMON-QT.md`の「target上の道具」）。
   ```bash
   # targetで実行する
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/base-porting"; mkdir -p "$EV"
   { uname -a; cat /etc/os-release; } > "$EV/target-os.txt" 2>&1
   ls /dev/dri/ /dev/fb* /dev/input/ > "$EV/target-devices.txt" 2>&1
   ls /usr/lib*/libEGL* /usr/lib*/libGLESv2* /usr/lib*/libvulkan* /usr/lib*/libwayland-client* >> "$EV/target-devices.txt" 2>&1
   ```
   ```bash
   # hostで実行する（cross toolchain）
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/base-porting"; mkdir -p "$EV"
   ${CROSS_COMPILE}gcc --version 2>&1 | head -1 | tee "$EV/toolchain.txt"
   ```
   ```bash
   set -o pipefail
   # hostで、sysrootのpkg-configを使って実行する。Yocto SDKでは environment-setup-* をsourceすると PKG_CONFIG_SYSROOT_DIR と PKG_CONFIG_PATH が設定される
   pkg-config --variable=pc_sysrootdir pkg-config 2>&1 | tee "$EV/pkgconfig.txt"     # sysrootのpathが出ること。空か"/"ならhostのpkg-configを見ている
   pkg-config --modversion egl glesv2 wayland-client libinput xkbcommon fontconfig >> "$EV/pkgconfig.txt" 2>&1
   ```
   `$QT_SRC`はQt sourceの絶対path、`$WORK`はrepository外に作る作業directoryである。libcの種類（glibc/musl/bionic等）、thread（pthread）、filesystem（read-onlyか）、networkの有無も書く。OSがLinux系でない場合、Qt sourceの`src/corelib/global/qsystemdetection.h`に該当`Q_OS_*`があるか確認し、なければ新OS扱いとする。
2. 既存QPAで足りるかを判定する。host Qtで候補一覧を確認する。toolの名前（`qtpaths6`/`qtpaths`、`qmake6`/`qmake`）は`COMMON-QT.md`の「host上のQt tool」で決めたものを使う。
   ```bash
   set -o pipefail
   # Qt 6（6.11.2で確認）
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   ls "$(qtpaths6 --query QT_INSTALL_PLUGINS)/platforms" | tee "$EV/host-platforms.txt"
   ```
   ```bash
   set -o pipefail
   # Qt 5
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   ls "$(qmake -query QT_INSTALL_PLUGINS)/platforms" | tee "$EV/host-platforms.txt"
   ```
   判定表を`decision-log.md`へ書く。

   | targetの状態 | `QT_QPA_PLATFORM`候補 |
   |---|---|
   | `/dev/dri/card*`とEGL/GLES library（KMS/DRM） | `eglfs`（`QT_QPA_EGLFS_INTEGRATION=eglfs_kms`） |
   | vendor EGL（framebufferに直接描画） | `eglfs`（`eglfs_viv`、`eglfs_mali`、`eglfs_brcm`等。source: `src/plugins/platforms/eglfs/deviceintegration/`） |
   | `/dev/fb0`のみ、GPUなし | `linuxfb`（software rendering。Qt Quickは`QT_QUICK_BACKEND=software`） |
   | Wayland compositorが動く | `wayland` |
   | X serverが動く | `xcb` |
   | displayなし | `offscreen`、`minimal`、`vnc` |
   | Vulkan WSIのdisplay拡張のみ | `vkkhrdisplay`（Qt 6のみ） |

   いずれにも当たらない場合のみ、新規QPA plugin（`src/plugins/platforms/minimal`を雛形にする）またはeglfs device integrationの追加を計画する。QPAとeglfs device integration（`GLOSSARY.md`）のAPIはprivateである（`QEglFSDeviceIntegration`は`_p.h`のheaderにある）。Qtのminor versionごとの互換は保証されず、minorを上げるたびに再buildと追従が要る。Qt 6.8以降は、QPA pluginのbuild元Qtのmajor.minorが実行中のQtと一致しないと、pluginは読み込まれない。Qt 6.8.1以降は`Ignoring QPA plugin due to mismatching Qt versions`だけを出し、6.8.0は文言なしで除外する。out-of-treeで持つか、継続保守を避けるためにupstreamへ出すかを、追従の工数と合わせて`decision-log.md`の判断項目にする。
3. Qtをtarget向けにconfigureし、featureの判定結果を確認する。build directoryは新規の名前にする。
   ```bash
   set -o pipefail
   # Qt 5（source treeの外にbuild directoryを作り、そこでconfigureを呼ぶ）
   mkdir -p "$WORK/build-base-porting-qt5"
   (cd "$WORK/build-base-porting-qt5" && "$QT_SRC/configure" -device <device> \
     -device-option CROSS_COMPILE=${CROSS_COMPILE} -sysroot <sysroot> -prefix /usr/local/qt5 -opengl es2 -eglfs -no-xcb \
     -opensource -confirm-license) 2>&1 | tee "$EV/configure.log"
   grep -E 'EGLFS|OpenGL ES|evdev|libinput|Fontconfig|Wayland' "$WORK/build-base-porting-qt5/config.summary"
   # Qt 6
   cmake -G Ninja -S "$QT_SRC" -B "$WORK/build-base-porting" -DCMAKE_TOOLCHAIN_FILE=<toolchain.cmake> -DQT_HOST_PATH=<host-qt> \
     -DCMAKE_INSTALL_PREFIX=/usr/local/qt6 -DINPUT_opengl=es2 -DQT_FEATURE_eglfs=ON -DQT_FEATURE_xcb=OFF 2>&1 | tee "$EV/configure.log"
   grep -E 'EGLFS|OpenGL ES|evdev|libinput|Fontconfig|Wayland' "$WORK/build-base-porting/config.summary"
   ls "$WORK/build-base-porting/CMakeFiles/CMakeConfigureLog.yaml" "$WORK/build-base-porting/CMakeFiles/CMakeError.log" 2>&1
   ```
   Qt 5では`-device <name>`だけを使い、`-xplatform`を併記しない。両方を渡すと、`-device`が選んだ`mkspecs/devices/<name>`を`-xplatform`のmkspecが黙って上書きし、device mkspecに書かれたvendorのinclude/lib、compiler flag、`EGLFS_DEVICE_INTEGRATION`（例: `linux-imx6-g++`の`eglfs_viv`）が効かない。errorは出ず、eglfsの既定integrationが変わるだけなので気づきにくい（根拠節）。`configure.log`の先頭近くに出るmkspecのpathが`devices/<name>`であることを確かめる。`<device>`は`mkspecs/devices/`のdirectory名の一部で、複数に一致するとconfigureが候補を出して止まる。
   `config.summary`で必要featureが`yes`であること。grepが0件ならfeature名の表記がversionで違うので、`config.summary`全体を保存して目視で確認する。`no`のfeatureは、Qt 5では`config.log`、Qt 6では`config.summary`末尾のNoteと、CMake 3.26以降は`CMakeFiles/CMakeConfigureLog.yaml`、それより前は`CMakeFiles/CMakeError.log`で不足libraryを特定する（CMake 3.26でconfigure logが追加され、同時に`CMakeOutput.log`/`CMakeError.log`へ書かれなくなった。https://cmake.org/cmake/help/latest/release/3.26.html 、`cmake --help-manual cmake-configure-log`の`versionadded:: 3.26`、2026-10-12参照）。新しいOSではQt 5は`mkspecs/devices/<name>/qmake.conf`と`qplatformdefs.h`、Qt 6はtoolchain fileと`cmake/`以下のplatform判定を追加する必要があり、その範囲を`decision-log.md`へ書く。
4. Qt Coreを新OS上で動かす。`QCoreApplication`と`QTimer`、`QThread`、`QFile`、`QProcess`、`QTcpSocket`を使うconsole sampleをtargetで実行する。
   ```bash
   timeout 60s ./core-sample > "$EV/core-sample.log" 2>&1; echo "exit=$?" > "$EV/core-sample.exit"    # targetで実行する
   ```
   `exit=0`で、`QTimer`の100 ms×10回の経過がQElapsedTimerで950〜1050 msに入ること（±5%は経験則による仮置き。userと合意して`decision-log.md`に書く）。qtbaseのautotestを使う場合は、Qt 6では`-DQT_BUILD_TESTS=ON`でbuildする。cross buildしたtest binaryはhostの`ctest`では実行できないので、次のどちらかで実行する。
   ```bash
   set -o pipefail
   # (a) test binaryをtargetへ転送して直接実行する（転送は承認を得てから）
   find "$WORK/build-base-porting" -type f \( -name tst_qthread -o -name tst_qtimer -o -name tst_qfile -o -name tst_qeventloop \) > "$EV/test-binaries.txt"
   # target上で: for t in tst_qthread tst_qtimer tst_qfile tst_qeventloop; do timeout 600s ./$t -o "$t.txt,txt"; echo "$t exit=$?"; done
   # (b) emulatorで実行する（configure時に -DCMAKE_CROSSCOMPILING_EMULATOR=qemu-arm を指定した場合）
   ctest --test-dir "$WORK/build-base-porting" -R 'tst_qthread|tst_qtimer|tst_qfile|tst_qeventloop' --output-on-failure 2>&1 | tee "$EV/ctest-core.log"
   ```
   `test-binaries.txt`が空、または`ctest`が`No tests were found`なら未判定とする。Qt 5では各testのdirectoryで`qmake && make`したbinaryを同様に転送して実行する。failしたtestは名前と出力を`evidence.md`へ書く。
5. Qt GUIを新OS上でdisplayなしで動かす。`QT_QPA_PLATFORM=offscreen`で`QGuiApplication`と`QRasterWindow`の最小sampleを実行し、sample側が描画後に出す`sample_painted`の行で判定する。sampleは次の2 fileで、`$WORK/gui-sample`に置いてcross buildする（Qt 5では`Qt6`を`Qt5`に替える）。Qt 6.11.2のoffscreenで`sample_painted platform=offscreen`を出してexit 0になることを確認した。Qt付属の`examples/gui/rasterwindow`（Qt sourceの`qtbase/examples/gui/rasterwindow`）でもよいが、描画後に終了しないので`timeout`のexit codeで判定しない。
   ```cpp
   // main.cpp: QRasterWindowを1回描いたら sample_painted を出して終了する
   #include <QGuiApplication>
   #include <QRasterWindow>
   #include <QPainter>
   #include <QTimer>
   #include <cstdio>
   class W : public QRasterWindow {
   protected:
       void paintEvent(QPaintEvent *) override {
           QPainter p(this); p.fillRect(QRect(QPoint(0, 0), size()), Qt::darkCyan);
           std::fprintf(stderr, "sample_painted platform=%s\n", qPrintable(QGuiApplication::platformName()));
           QTimer::singleShot(0, qApp, &QCoreApplication::quit);
       }
   };
   int main(int argc, char **argv) {
       QGuiApplication app(argc, argv);
       W w; w.resize(320, 240); w.show();
       return app.exec();
   }
   ```
   ```cmake
   cmake_minimum_required(VERSION 3.16)
   project(gui-sample LANGUAGES CXX)
   find_package(Qt6 REQUIRED COMPONENTS Gui)
   add_executable(gui-sample main.cpp)
   target_link_libraries(gui-sample PRIVATE Qt6::Gui)
   ```
   ```bash
   timeout 30s env QT_QPA_PLATFORM=offscreen ./gui-sample > "$EV/gui-offscreen.log" 2>&1; echo "exit=$?" > "$EV/gui-offscreen.exit"   # targetで実行する
   grep -c 'sample_painted' "$EV/gui-offscreen.log"
   grep -E 'Could not find the Qt platform plugin|could not be initialized' "$EV/gui-offscreen.log"
   ```
   `This application failed to start because no Qt platform plugin could be initialized.`が出たらplugin pathを`QT_QPA_PLATFORM_PLUGIN_PATH`で指定し直す。
6. display、GPU、入力を含むruntimeの確認は`embedded/bring-up-new-board.md`のStage 6〜8（platform pluginのload、最小Qt window、最小Qt Quick）へ委譲し、その報告を受け取る。委譲先へは次の判定方法を渡す。
   - rendererの確認: `QT_QPA_EGLFS_DEBUG=1`はEGL configを出すだけでrenderer文字列を出さない。`QSG_INFO=1`の出力（Qt 6.10は`qt.rhi.general`の`OpenGL VENDOR: %s RENDERER: %s VERSION: %s`、Qt 5.15のOpenGL直接は`GL_RENDERER:`）か、sample側で`glGetString(GL_RENDERER)`を出した行で判定する。
   - 入力の確認: touchは`QT_LOGGING_RULES="qt.qpa.input.events=true"`でeventごとのlogを確認できる。Qt 5.15はevdevtouchだけがこのcategoryを持ち、Qt 6.10はevdevtouchとlibinputのtouchの両方にある（出力は`touch down`/`touch move`）。該当categoryが無いもの（keyboard、mouse、Qt 5.15のlibinput touch）は、sample側の`mousePressEvent`/`touchEvent`/`keyPressEvent`が出す行（例: `sample_input touch`）で判定する。
7. 必要なplatform integration codeを最小範囲で実装する。対象はeglfs device integration（EGL display/surfaceの取得、vsync hook）、入力plugin、`qplatformdefs.h`に限定し、private APIへの依存（step 2）を`decision-log.md`に書いたうえで、Qt本体への変更は`upstream/prepare-qt-patch.md`の形式（patch、関連autotest）で管理する。変更範囲はuserの依頼に従う。
8. 未対応featureを一覧にする。`config.summary`で`no`のまま残したfeatureと、autotestでfailしたものを「未対応」「代替あり」「後回し」に分けて`decision-log.md`へ書く。

## 判定基準
- pass: step 4のcore sampleが`exit=0`でtimer精度の条件を満たし、Qt Coreのautotest結果（実行したtest名と結果が1件以上）が保存され、step 5の`sample_painted`が1件以上あり、`config.summary`が保存され、未対応featureの一覧がある。display/GPU/入力は`embedded/bring-up-new-board.md`の報告を参照し、未実施なら「未検証」と書く。
- fail: `offscreen`でもQt GUIが起動しない（Qt Coreまたはbuild構成の問題）、または既存QPAで足りるのに新規QPAを実装した。
- 未判定: targetへの転送または実行の承認が得られず、emulatorも使えず、host上のcross buildまでしか確認できない。その場合は`config.summary`までを報告し、実行確認を「未検証」とする。
- 人が確認する3点:
  - `decision-log.md`のQPA判定表で、選んだQPAの行が`target-devices.txt`の内容（`/dev/dri`、`/dev/fb0`、EGL library）と合っている。
  - （PMが確認できる点）入力に挙げたmoduleの数と、`config.summary`で`yes`になった数・ならなかった数の和が合い、ならなかったmoduleが要約に書かれているか。
  - `core-sample.exit`と`gui-offscreen.exit`が`exit=0`で、`gui-offscreen.log`に`sample_painted platform=offscreen`がある。

## 証拠
- `<evidence-root>/base-porting/`に保存する。
- `environment.yaml`（必須）: target OS/BSP、toolchain、libc、GPU/driver、選んだQPA、Qt version/commit、configure option。
- `evidence.md`（必須）: `configure.log`、`config.summary`、`core-sample.log`、autotest結果（`ctest-core.log`またはtarget上の`tst_*.txt`）、`gui-offscreen.log`、sampleのbuild/run手順へのpath。
- `decision-log.md`（必須）: QPA判定表、新OS扱いの判断、integration codeの範囲、未対応feature、`embedded/bring-up-new-board.md`へ委譲した項目。

### 根拠（source位置）
- 検証状況: command実行済み（pkgconf 3.0.7）。
- eglfs device integrationのprivate API: 6.10.2 qtbase/src/plugins/platforms/eglfs/api/qeglfsdeviceintegration_p.h、plugin iidは同:33の`...QEglFSDeviceIntegrationFactoryInterface.5.5`。
- `Ignoring QPA plugin due to mismatching Qt versions`: 6.10.2 qtbase/src/corelib/plugin/qfactoryloader.cpp:324。
- Qt 5の`-device`と`-xplatform`: 5.15.19 qtbase/configure.pri:509-528（`qtConfOutput_prepareSpec`）。`-device`は`mkspecs/devices/*<device>*`に一致した1つを`XSPEC`にし（:511-520、0件と複数件は`qtConfFatalError`）、その後で`-xplatform`が指定されていれば`XSPEC = $$xspec`で無条件に上書きする（:522-526）。device mkspecの`EGLFS_DEVICE_INTEGRATION`は5.15.19 qtbase/mkspecs/devices/linux-imx6-g++/qmake.conf:35にあり、qtbase/src/plugins/platforms/eglfs/eglfsdeviceintegration.pro:40-41で`EGLFS_PREFERRED_PLUGIN`になる。
- `QT_QPA_EGLFS_DEBUG=1`がEGL configだけを出す: Qt 6.10 qeglplatformcontext.cpp:170-173。`OpenGL VENDOR: %s RENDERER: %s VERSION: %s`: Qt 6.10 qtbase qrhigles2.cpp:839。Qt 5.15の`GL_RENDERER:`: qtdeclarative qsgdefaultcontext.cpp:169。
- `qt.qpa.input.events`: 5.15.19 qtbase/src/platformsupport/input/evdevtouch/qevdevtouchhandler.cpp:80（出力は同:549-550、:795-796）。6.10.2 qtbase/src/platformsupport/input/evdevtouch/qevdevtouchhandler.cpp:49、libinput/qlibinputtouch.cpp:17（`touch down`/`touch move`は同:146、:166）。
- `examples/gui/rasterwindow`: 5.15.19と6.10.2のqtbase/examples/gui/rasterwindowにある。
- Yocto SDKの`environment-setup-*`が`PKG_CONFIG_SYSROOT_DIR`と`PKG_CONFIG_PATH`をexportする: poky kirkstone meta/classes/toolchain-scripts.bbclass:51-52。`pc_sysrootdir`はpkgconf 3.0.7で`PKG_CONFIG_SYSROOT_DIR`の値を返し、未設定では空を返すことを確認した。

## 終了条件
- 完了: 判定基準のpassを満たし、各stageの再現手順が`evidence.md`にある。
- 中断: deploy/flashの承認が得られない、またはtoolchain/sysrootが揃わず`environment/*`のPlaybookが先に必要。
- escalation: vendor EGL/GPU driverの非公開仕様が必要、または新OSのthread/filesystem意味論がQt Coreの前提（pthread、POSIX file API）と合わず設計判断が必要。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 3〜10日（target向けQt本体のbuildは1回で1時間を超える見込み。platform integration codeの実装を含む）、人の指示と確認 1〜3日、承認待ちの暦日 2〜10日（deploy/flashと実機操作。`embedded/bring-up-new-board.md`へ委譲した確認の報告待ちを含む）。platform integration codeの実装が要るかどうかで大きく変わる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=既存の画面出力方式（QPA）とbackendで足りるか、新規の移植code（platform integration code）が要るか、2行目=原因の側（Qt本体のconfigure／BSP）の見立てと確度、3行目=暫定策（機能を外して進める等）の有無、4行目=Qtのminor versionを上げるたびに追従が要る内部API（private API）の保守cost、5行目=移植の工数と暦日、6行目=risk上位3つ、7行目=新規codeを書くか、判断者と期限、8行目=担当、BSP vendorの回答期限、次の報告日。
- porting結果（configure、Core、offscreen GUIの各stageのpass/fail、使った環境変数）。
- 必要patch/integration（file一覧、Qt本体への変更はpatch形式）。
- 未対応featureの一覧と代替。

## 次のPlaybook
- display、GPU、入力を含むruntimeのbring-upへ進むなら`embedded/bring-up-new-board.md`へ。`config.summary`、選んだQPA、step 6の判定方法を渡す。
- Qt本体へのpatchが必要なら`upstream/prepare-qt-patch.md`へ。変更fileとautotest結果を渡す。
- toolchainやsysrootの整備が必要なら`environment/setup-cross-compilation.md`または`environment/setup-yocto-qt.md`へ。`environment.yaml`を渡す。
- applicationの移植へ進むなら`porting/cross-platform-port.md`へ。選んだQPAと未対応featureを渡す。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
