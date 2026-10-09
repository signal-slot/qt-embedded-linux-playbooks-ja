# Qt上のVulkan問題を診断する

## 目的
QtとVulkanのinstance、device、swapchain、resource、synchronizationの問題を、loader log、validation layer、Qt側のQVulkanInstance/QRhi設定、RenderDoc captureで切り分け、validation messageを証拠として保存する。

## 前提条件
- 対象environmentで`vulkaninfo`を実行でき、Vulkan loader（`libvulkan.so.1`）とICD（`/usr/share/vulkan/icd.d/*.json`または`/etc/vulkan/icd.d/`）がある。
- `VK_LAYER_KHRONOS_validation`がinstallされている。無い場合は手順3を「未判定」とする。layerのpackage installはuserの承認を得てから行う。
- QtがVulkan有効でbuildされている（`qtgui-config.h`に`QT_FEATURE_vulkan 1`）。
- Qt 5.15ではQVulkanInstance/QVulkanWindowが使え、Qt QuickのVulkan描画は`QSG_RHI=1 QSG_RHI_BACKEND=vulkan`の試験的pathに限る。Qt 6ではQt QuickがRHI経由でVulkanを正式に使う。
- 開発PCでの起動は`COMMON.md`の規則に従う。offscreenとvncではQt QuickがVulkanを使わない（software adaptation）ので、このPlaybookのstepはtarget環境か、userが許可したGPU経路のある画面で行う。
- `renderdoccmd`/`qrenderdoc`がある。無い場合は手順7を「未判定」とする。RenderDocのVulkan layerの登録は、user環境の全Vulkan applicationに影響する永続変更なので、userの承認を得てから行う。toolのflagは`--help`で確認する。

## 入力
- 症状（instance作成失敗、黒画面、validation error、device lost、resize時のcrash、特定GPUのみ）と再現手順。
- Qt version、QPA、使用API（QVulkanWindow、Qt Quick + `QSG_RHI_BACKEND=vulkan`、`QQuickGraphicsDevice`での自前device）。
- `embedded/gpu-driver-investigation.md`や`graphics/opengl-to-vulkan-assessment.md`から来た場合の`vulkaninfo.txt`、`vk-wsi.txt`、`backend-matrix.md`、`platform-matrix.csv`。

## 実行手順
code blockはすべて同じshellで実行し、`$EV`を引き継ぐ。`<app>`の起動は`timeout`で止め、exit code（124は「timeoutまで生きていた」。busyboxでは143）とerror行の有無を別々に記録する。

1. evidence directoryを初期化し、Vulkan環境を記録する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/vulkan-diagnosis"; mkdir -p "$EV"
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   vulkaninfo --summary > "$EV/vulkaninfo-summary.txt" 2>&1
   vulkaninfo > "$EV/vulkaninfo.txt" 2>&1
   ls /usr/share/vulkan/icd.d/ /etc/vulkan/icd.d/ /usr/share/vulkan/explicit_layer.d/ /usr/share/vulkan/implicit_layer.d/ 2>&1 | tee "$EV/vulkan-manifests.txt"
   grep -oE 'VK_KHR_(wayland_surface|xcb_surface|xlib_surface|display)\b|VK_LAYER_KHRONOS_validation' "$EV/vulkaninfo.txt" | sort -u | tee "$EV/vk-wsi.txt"
   grep 'QT_FEATURE_vulkan' "$QT_PREFIX/include/QtGui/qtgui-config.h" | tee "$EV/qt-vulkan-feature.txt"
   ```
   `apiVersion`、`driverVersion`、`deviceName`、`driverName`を`environment.yaml`へ書く。QPAに対応するWSI extension（wayland→`VK_KHR_wayland_surface`、xcb→`VK_KHR_xcb_surface`、compositor無しの画面→`VK_KHR_display`）が無い場合、surface作成は失敗する。`VK_KHR_display_surface`という拡張は無い。
   compositorの無いembedded boardについて:
   - Qt 6.5〜6.10のeglfsには`createPlatformVulkanInstance`が無く、eglfsではVulkanを使えない。compositor無しでは`QT_QPA_PLATFORM=vkkhrdisplay`を使う。displayとmodeは`QT_VK_DISPLAY_INDEX`/`QT_VK_MODE_INDEX`で選び、拡張が無ければ`Failed to enable VK_KHR_display extension`が出る。
   - Qt 5.15のeglfsは`createPlatformVulkanInstance`をdevice integrationへ委譲し、基底class以外で実装を持つのは`eglfs_viv`だけである。5.15には`vkkhrdisplay`が無い。
2. loaderのlogを取る。
   ```bash
   set -o pipefail
   VK_LOADER_DEBUG=all timeout 30s ./<app> > "$EV/loader.log" 2>&1; echo "exit=$?" | tee "$EV/loader.exit"
   grep -n -E '^(\[Vulkan Loader\] )?(ERROR|WARNING)|Found ICD manifest file|Searching for ICD drivers named|with driver:' "$EV/loader.log" | head -40 | tee "$EV/loader-summary.txt"
   ```
   loaderの行は、Vulkan-Loader v1.4.309以降が`[Vulkan Loader] <LEVEL> | <TYPE>:`で始まり、v1.4.307以前は先頭の`[Vulkan Loader] `が無く`<LEVEL> | <TYPE>:`で始まる（Vulkan-Loader `loader/log.c`、v1.4.307には`"[Vulkan Loader] "`の文字列が無く、v1.4.309にある）。選ばれたdriverは`Using "<device>" with driver: "<path>"`の行に出る（`loader/loader.c`、v1.3.209以降。v1.3.208以前には無い）。手元のVulkan loader 1.4.363で`VK_LOADER_DEBUG=all vulkaninfo --summary`を実行し、`[Vulkan Loader] DRIVER:                Using "Intel(R) Arc(tm) Graphics (MTL)" with driver: "/usr/lib64/libvulkan_intel.so"`と`[Vulkan Loader] INFO | LAYER:   Insert instance layer "..."`の行を確認した。
   pass: ICD manifestが見つかり、`with driver:`の行（または対象loaderで同等の行）にdriverのlibraryが出る。
   fail: ICDが見つからない、またはloadに失敗する。`VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/<driver>.json`で1つに固定して再実行し、差を記録する。`loader-summary.txt`が0行ならloaderのlogが出ていないので「未判定」とする。
3. validation layerを有効にして再現する。Khronos validation layerは、applicationがdebug messengerを登録していない場合だけ既定のcallbackでmessageを出し、出力先の既定は`stdout`である。Qtの`QVulkanInstance`は`NoDebugOutputRedirect`を付けない限り`VK_EXT_debug_utils`のmessengerを登録するので、Qt経由ではlayerのmessageは`vkDebug:`行として`qDebug`でstderrへ出る。自前instanceや`NoDebugOutputRedirect`ではstdoutへ出るので、両方を同じfileへ保存するため`> validation.log 2>&1`にする。
   ```bash
   set -o pipefail
   VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation timeout 60s ./<app> > "$EV/validation.log" 2>&1; echo "exit=$?" | tee "$EV/validation.exit"
   grep -o 'VUID-[A-Za-z0-9_-]*' "$EV/validation.log" | sort | uniq -c | sort -rn | tee "$EV/validation-vuid-count.txt"
   grep -c -E 'vkDebug:|Validation (Error|Warning)' "$EV/validation.log" | tee "$EV/validation-lines.txt"
   ```
   Qt 6のQt Quickでは`QSG_RHI_BACKEND=vulkan QSG_RHI_DEBUG_LAYER=1 QSG_INFO=1`を付け、`validation.log`でVulkan backendの生成とlayerの有効化を確認する。
   ```text
   # Qt 6.5〜6.10: Creating QRhi with backend Vulkan for window ...\n  Graphics API debug/validation layers: 1
   #               qt.rhi.general: Physical device <n>: '<name>' ... / using this physical device
   # Qt 6.0〜6.4: Using QRhi with backend Vulkan
   # Qt 5.15 + QSG_RHI=1: Using QRhi with backend Vulkan\n  graphics API debug/validation layers: 1
   # Qtのdebug callbackの行: Qt 6.5〜6.10 "vkDebug: <message>"、Qt 5.15 "vkDebug: <layer>: <code>: <message>"
   ```
   自前のQVulkanInstanceでは、codeで有効化する。
   ```cpp
   QVulkanInstance inst;
   inst.setLayers({ "VK_LAYER_KHRONOS_validation" });
   if (!inst.create()) qFatal("Vulkan instance creation failed: %d", inst.errorCode());
   ```
   `validation-lines.txt`が0の場合、layerが有効になっていない可能性があるので、`loader.log`に`Insert instance layer "VK_LAYER_KHRONOS_validation"`の行があるかを確認し、無ければ「未判定」とする（error 0件とは判定しない）。
   `$EV/validation-messages.md`には各VUIDの件数、最初の発生箇所の全文、関連object handleを書く。
4. layerとextensionの要求を確認する。
   ```cpp
   qDebug() << inst.supportedLayers(); qDebug() << inst.supportedExtensions();
   ```
   `create()`が`false`で`errorCode()`が`VK_ERROR_LAYER_NOT_PRESENT`（-6）または`VK_ERROR_EXTENSION_NOT_PRESENT`（-7）なら、要求したlayer/extensionを`vulkaninfo.txt`の一覧と突き合わせる。
   Qt 6のRHIでGPUを選ぶ場合は`QT_VK_PHYSICAL_DEVICE_INDEX=<n>`を使い、`QSG_INFO=1`（`qt.rhi.general`も有効になる）または`QT_LOGGING_RULES="qt.rhi.*=true"`でphysical deviceの一覧と選択結果を記録する。`QT_LOGGING_RULES="qt.vulkan=true"`でQVulkanInstance側のlogも取る。
5. swapchainとpresentationを確認する。validation layerとloaderはAPIの戻り値をlogに出さないので、`VK_ERROR_OUT_OF_DATE_KHR`等の戻り値は次の情報源から取る。
   - Qt 6のQRhi: `qt.rhi.*`と既定のwarningを含む`validation.log`から、次の行を数える。
     ```bash
     set -o pipefail
     grep -E 'Device loss detected in|Failed to acquire next swapchain image|Failed to present' "$EV/validation.log" | tee "$EV/swapchain-errors.txt"
     ```
     `Device loss detected in vkAcquireNextImageKHR()`/`vkQueuePresentKHR()`はdevice lost、`Failed to acquire next swapchain image: <VkResult>`と`Failed to present: <VkResult>`はその他のerrorである。`VK_ERROR_OUT_OF_DATE_KHR`はQRhiが`QRhi::FrameOpSwapChainOutOfDate`を返してswapchainを作り直すのでlogに出ない。OUT_OF_DATEの頻度を知りたい場合は、application側で`beginFrame()`/`endFrame()`の戻り値を記録する。
   - QVulkanWindowや自前の描画: application側で`vkAcquireNextImageKHR`/`vkQueuePresentKHR`の戻り値（`VK_ERROR_OUT_OF_DATE_KHR`=-1000001004、`VK_SUBOPTIMAL_KHR`=1000001003、`VK_ERROR_SURFACE_LOST_KHR`=-1000000000、`VK_ERROR_DEVICE_LOST`=-4）を`qWarning`で出すcodeを、最小sampleまたはscratchの`git worktree`上で追加し、logを`$EV/app-vkresult.log`へ保存する。
   resize時の症状は、windowを連続でresizeして`validation-vuid-count.txt`に`VUID-VkSwapchainCreateInfoKHR-imageExtent-01274`のようなextent関連のmessageが増えるかを見る。windowのresizeはuserに依頼する。
   QVulkanWindowは`QVulkanWindowRenderer::initSwapChainResources()`/`releaseSwapChainResources()`でresourceを作り直す必要があるので、applicationの実装を確認する。Qt 6のQRhiはdevice lostを`QRhi::isDeviceLost()`で報告するので、application側で戻り値を握りつぶしていないかを確認する。
6. resource lifetime、layout transition、synchronizationを確認する。
   `VUID-vkCmdPipelineBarrier-*`、`VUID-VkImageMemoryBarrier-*`、`VUID-vkQueueSubmit-*`、`VUID-vkDestroy*`系のmessageは、対象object handleと直前のcommandを記録し、該当codeがQt側（`qtbase/src/gui/rhi/qrhivulkan.cpp`、QVulkanWindow）かapplication側かをstack traceとsourceで特定する。
   自前deviceをQt Quickへ渡す構成（`QQuickWindow::setGraphicsDevice(QQuickGraphicsDevice::fromDeviceObjects(...))`）では、`QSGRendererInterface::getResource()`で得たqueue/command bufferをQtのrender passの外で使っていないかを確認する。
7. RenderDocでcaptureする。
   ```bash
   set -o pipefail
   # 承認を得てから実行する（user環境の全Vulkan applicationにRenderDoc layerが登録される）:
   # renderdoccmd vulkanlayer --register --user
   timeout 120s renderdoccmd capture ./<app> > "$EV/renderdoc.log" 2>&1; echo "exit=$?" | tee "$EV/renderdoc.exit"
   ```
   layerの登録状態は`renderdoccmd vulkanlayer --help`で確認方法を調べ、登録した場合は作業後に解除するかをuserに確認し、`decision-log.md`に書く。出力先等のoptionは`renderdoccmd capture --help`で確認する。captureは自動では作られないので、起動したwindowにfocusを当ててF12（またはPrintScreen）を押す、`qrenderdoc`から起動中のprocessへ接続して「Trigger Capture」を押す、application内でRenderDoc in-application APIの`TriggerCapture()`を呼ぶ、のいずれかで取る。keyboard focusの無い構成（`vkkhrdisplay`等）では後の2つを使う。`.rdc`が生成されなければ「未判定」とする。
   該当frameのdraw、image layout、descriptor、pipeline stateを保存し、validation messageと同じframeで比較する。
8. 最小reproducerへ縮小する。Qt付属のVulkan exampleは、Qt 5.15が`hellovulkanwindow`、`hellovulkantriangle`、`hellovulkancubes`、`hellovulkantexture`、`hellovulkanwidget`、Qt 6.10が`hellovulkantriangle`、`hellovulkancubes`、`hellovulkanwidget`である（`qtbase/examples/vulkan/`）。Qt 5/6で共通に使える`hellovulkantriangle`を基準にする。Qt Quickでは`QSG_RHI_BACKEND=vulkan timeout 30s qml "$EV/min.qml"`（`min.qml`は`embedded/bring-up-new-board.md`手順10と同じ内容）、非Qtでは`vkcube`（Vulkan-Tools）を同じenvironmentで動かし、各logを`$EV/reduce-<name>.log`に保存して、`$EV/reduction-matrix.md`に再現の有無を書く。
   非Qtでも再現する場合は`embedded/gpu-driver-investigation.md`へ移る。
9. 修正後、手順3を再実行し、`validation-lines.txt`が0ではなくlayerが有効であることを確認したうえで`VUID-`件数が0、症状が3回出ないことを`$EV/fix-verify-{1,2,3}.log`に保存する。

## 判定基準
- pass: 問題の層（loader/ICD、instance/layer、swapchain、resource/sync、Qt RHI/QVulkanInstance、driver）が1つに絞られ、根拠のVUIDまたはerror行と発生箇所が`validation-messages.md`にあり、修正後にlayer有効を確認したうえで`VUID-`件数が0で症状が3回出ない。
- fail: 修正後も同じVUIDが出る、または`create()`が同じ`errorCode()`で失敗する。
- 未判定: validation layerが無い、またはlayerの有効化を確認できず、message無しで症状だけが残る。この場合はlayerの導入をuserへ提案して止める。
- 人が確認する3点:
  - `loader.log`に`Insert instance layer "VK_LAYER_KHRONOS_validation"`の行があり、`validation-lines.txt`が0でないか（0件を「error無し」と読まない前提）。
  - `validation-messages.md`の最初のVUIDの全文と発生箇所が、結論した層（loader/ICD、instance/layer、swapchain、resource/sync、Qt RHI、driver）と合っているか。
  - （PMが確認できる点）要約1行目の修正前後の検査警告（validation message）の件数が`validation-lines.txt`と`fix-verify-{1,2,3}.log`の件数と同じで、修正後は3本とも0件か。

## 証拠
- `<evidence-root>/vulkan-diagnosis/`（`$EV`）に保存する。
- `vulkaninfo-summary.txt`、`vulkaninfo.txt`、`vulkan-manifests.txt`、`vk-wsi.txt`、`qt-vulkan-feature.txt`、`loader.log`、`loader-summary.txt`、`validation.log`、`validation-vuid-count.txt`、`validation-lines.txt`、`validation-messages.md`、`swapchain-errors.txt`、`app-vkresult.log`（該当時）、RenderDoc capture（`.rdc`）と`renderdoc.log`、`reduce-*.log`、`reduction-matrix.md`、`fix-verify-{1,2,3}.log`。
- 必須の共通file: `environment.yaml`（driver、apiVersion、ICD path、layer、使用した環境変数）、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
判定に使う文言だけに行番号を付け、それ以外はtagとfile、関数名で示す。
- eglfsに`createPlatformVulkanInstance`が無い: v6.5.3、v6.8.3、v6.9.3、v6.10.2では`qtbase/src/plugins/platforms/`のcocoa、android、vkkhrdisplay、wayland、xcb、windowsにだけある。`QT_VK_DISPLAY_INDEX`/`QT_VK_MODE_INDEX`: vkkhrdisplay/qvkkhrdisplayvulkaninstance.cpp `QVkKhrDisplayVulkanInstance::chooseDisplay()`付近。"Failed to enable VK_KHR_display extension": 同file:25（v6.5.3〜v6.10.2で同じ行）。
- Qt 5.15のeglfs: v5.15.19 qtbase src/plugins/platforms/eglfs/api/qeglfsintegration.cpp `QEglFSIntegration::createPlatformVulkanInstance()`、qeglfsdeviceintegration.cpp、deviceintegration/eglfs_viv/qeglfsvivintegration.cpp（Vivanteだけが実装）。
- validation layerの既定出力: Vulkan-ValidationLayers（main c93a48d）layers/layer_options.cppの`log_filename = "stdout"`、layers/error_message/logging.cpp。
- `QVulkanInstance`のdebug messenger: qtbase src/gui/vulkan/qbasicvulkanplatforminstance.cpp `QBasicPlatformVulkanInstance::initInstance()`と`setupDebugOutput()`（v6.5.3〜v6.10.2）。"vkDebug:": 同file v6.8.3〜v6.10.2:427、v6.5.3:422、v5.15.19 src/platformsupport/vkconvenience/qbasicvulkanplatforminstance.cpp:376。
- "Creating QRhi with backend"と"Graphics API debug/validation layers": qsgrhisupport.cpp v6.10.2とv6.9.3:1134-1135、v6.8.3:1130-1131、v6.5.3:1103-1104、v5.15.19:197。"Physical device"、"using this physical device": qrhivulkan.cpp v6.10.2:606、620、v6.9.3:566、580、v6.8.3:483、497、v6.5.3:371、385。
- `QT_VK_PHYSICAL_DEVICE_INDEX`: v6.10.2 qrhivulkan.cpp `QRhiVulkan::create()`。`QSG_INFO`と`qt.rhi.general`: v6.10.2 qtbase src/gui/rhi/qrhi.cpp。`qt.vulkan`: v6.10.2 src/gui/vulkan/qvulkandefaultinstance.cpp、qbasicvulkanplatforminstance.cpp、v5.15.19 src/gui/vulkan/qvulkanwindow.cpp。
- swapchainのerror行（device loss、acquire/present失敗、OUT_OF_DATE）: v6.10.2 qrhivulkan.cpp:2631、2791、2635、2795、2627-2628。`QRhi::isDeviceLost()`: v6.10.2 qtbase src/gui/rhi/qrhi.cpp。
- `QSG_RHI_PREFER_SOFTWARE_RENDERER`: v6.10.2 qtdeclarative src/quick/items/qquickgraphicsconfiguration.cpp `QQuickGraphicsConfigurationPrivate::QQuickGraphicsConfigurationPrivate()`。
## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 対象環境で実行できない、layerやpackageのinstall・RenderDoc layer登録の承認待ち、同じ手段で3回失敗した。
- escalation: validationが通るのにdriverで結果が異なり、vendorの回答が必要。device lostの再現にhardware固有条件が要る。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜6時間、人の指示と確認 1〜2時間（修正後3回の症状確認を含む）、承認待ちの暦日 0〜2日（layerとpackageのinstall、RenderDoc layer登録の承認）。validation layerを対象環境に入れられない場合は延びる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=Vulkan（描画API）の問題が特定できたか、直ったか、2行目=原因の側（loader・driverの導入／instance・layer／swapchain（画面への受け渡し）／resource・同期／Qt RHI／driver）の見立てと確度、3行目=暫定策（OpenGLへの切り替え等）と検証済みか、4行目=影響する機器・driver version、image再buildの要否とOTAで直せるか、5行目=恒久策の工数と暦日、vendorへの問い合わせの有無、6行目=risk上位3つ、7行目=暫定策で出荷するか恒久策を待つか、判断者と期限、8行目=担当と次の報告日。
- validation結果（`validation-messages.md`）と最初のmessageの全文。
- 問題の層の判定と根拠。
- 修正内容と、未検証のGPU/driver。

## 次のPlaybook
- 非Qtの`vkcube`でも再現しdriverが疑わしい: `embedded/gpu-driver-investigation.md`へ。`vulkaninfo.txt`、`loader.log`、`reduction-matrix.md`を引き継ぐ。`embedded/gpu-driver-investigation.md`から来て`vkcube`でも再現した場合は、`reduction-matrix.md`をgpu-driverの`vendor-escalation.md`へ渡して終え、戻さない。
- QRhiやQVulkanWindow内部の挙動が原因: `debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合は`debugging/investigate-qt-framework-bug.md`へ。このPlaybookでの条件は、application提供のnode、material、shader（`.qsb`）、render node（`QSGRenderNode`、`QQuickRhiItem`）を外したQt標準のItemだけの最小reproducerで再現すること、同じbackendのlavapipe（`GLOSSARY.md`。`QSG_RHI_PREFER_SOFTWARE_RENDERER=1`で選ぶ。MesaのVulkan software ICD（`lvp_icd*.json`）が`vulkan-manifests.txt`に無ければ使えないので、同じQtのhost buildで確かめる）でも再現すること、`architecture/review-qml-cpp-boundary.md`の該当stepを通したことである。version条件は、同じLTS系列の最新patch release（商用を含む）で再現すること。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。`validation-messages.md`と最小reproducerを引き継ぐ。添付logは`qt.scenegraph.general`、`qt.rhi.*`、`qt.qpa.*`に絞る。
- 製品codeに依存しないreproducerが必要: `upstream/prepare-minimal-reproducer.md`へ。最小sampleと`validation.log`を引き継ぐ。
- OpenGLに戻すかの判断が必要: `graphics/opengl-to-vulkan-assessment.md`へ。`validation-messages.md`と`environment.yaml`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
