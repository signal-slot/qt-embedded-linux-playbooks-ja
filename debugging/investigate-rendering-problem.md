# Qt描画不具合を調査する

## 目的
表示欠落、破損、stale表示、layer/clipの異常、platform依存の描画差を、application scene、Qt renderer（RHI backend実装を含む）、platform plugin、GPU driver、compositorのどこに責任があるか切り分ける。

## 前提条件
- 症状をscreenshotまたは動画で記録できる。実機で取れない場合はcamera撮影で代替し、その旨を書く。
- 対象環境で環境変数を変えて起動し直せる。production機器の場合は承認が必要である。
- Qt Quickの場合はscene graph backendを切り替えられる（software、OpenGL、Qt 6はVulkan/Metal/D3D）。
- `apitrace`、`glxinfo`/`eglinfo`、`vulkaninfo`が使えると切り分けが速い。無い場合はQtのlogだけで判定し、未使用を報告に書く。
- 開発PCでの起動は`COMMON.md`の規則に従う。offscreenと`vnc`ではQt Quickが必ずsoftware adaptation（`GLOSSARY.md`）で描くので、`vnc`での結果は`backend-matrix.md`の`software`の行として扱い、GPU経路の再現には数えない。
- 調査の時間上限（例: 2日。経験則による仮置き）を、作業開始前にuserと決めて`decision-log.md`に書く。上限の50%と100%で途中報告し（`COMMON.md`の「停止条件」）、上限に達したら、確定したこと、仮説、次に要る作業と時間を報告して止める。延長するかはuser（予算を持つPM）が決める。

## 入力
- 症状のscreenshot、発生条件（操作、window size、DPI、外部monitor）、再現率。
- 対象のUI種別（Qt Quick、Widgets、QOpenGLWidget/QRhiWidget、Qt Quick 3D）。
- 環境（OS、QPA、GPU、driver version、compositor）。
- 修正のpassの目標（顧客と合意する合格基準。例: 指定の画面と条件で症状が出ないこと、許容する表示の差）。顧客の要求か仕様書から取り、無ければPMが顧客と合意する。合意まではPlaybookの値を仮置きとして使い、仮置きの値を顧客へ出す前にPMの確認を取る。出典を`decision-log.md`に書く。

## 実行手順
1. 変数を初期化し、backendと環境を`environment.yaml`へ記録する。開発PC上では、softwareとrasterの確認は`QT_QPA_PLATFORM=vnc:port=5901`で行い、userにVNC viewerで画面を確認してもらう。GPU backend、QPA、DPIを比較するstep 3〜4はhostの画面かtarget機器が必要なため、hostの画面を使う場合はuserの許可を得る。applicationは`timeout`付きで起動し、backend生成のlogで起動完了を確認する。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/investigate-rendering-problem"; mkdir -p "$EV"
   APP=/abs/path/to/app
   export QT_QPA_PLATFORM="vnc:port=5901"  # 開発PC上の既定。hostの画面やtarget機器を使う許可を得たstepだけ替える
   timeout 30s env QSG_INFO=1 "$APP" > "$EV/sg-info.log" 2>&1; echo "$?" > "$EV/sg-info-exit-code.txt"
   timeout 30s env QT_LOGGING_RULES="qt.qpa.*=true;qt.scenegraph.general=true;qt.rhi.*=true" "$APP" > "$EV/qpa.log" 2>&1   # qt.rhi.* はQt 6のみ
   # 起動確認（backend生成のlog）
   #  Qt 6.5以降: "Creating QRhi with backend <名前>"
   #  Qt 6.0〜6.4、Qt 5.15 + QSG_RHI=1: "Using QRhi with backend <名前>"
   #  Qt 5.15 既定（OpenGL直接）: "GL_VENDOR:"
   grep -E "Creating QRhi with backend|Using QRhi with backend|GL_VENDOR:|Loading backend software" "$EV/sg-info.log" \
     || echo "未判定: backendを確認できない"
   { glxinfo -B; eglinfo | head -40; vulkaninfo --summary; } > "$EV/gpu-info.txt" 2>&1   # 使えるもの
   "${QT_PREFIX:?}/bin/qtdiag" > "$EV/qtdiag.txt" 2>&1 || echo "未判定: qtdiagが無い。qpa.logで代える" >> "$EV/qtdiag.txt"
   ```

   `qtdiag`はinstallに含まれないことがある（`COMMON-QT.md`の「host上のQt tool」）。無い場合はscreen、DPI、OpenGLの情報を`qpa.log`（`QT_LOGGING_RULES="qt.qpa.*=true"`）で代える。Qt 6.10のGPU行は`OpenGL VENDOR: ... RENDERER: ... VERSION: ...`または`Physical device %d: '%s'`である。`sg-info.log`のrender loop、backend、GPU/driver行を`environment.yaml`へ書き写す。

   `START-HERE.md`の「症状別の初動（最初の5分）」の描画の行の道具も試し、結果を`evidence.md`に書く。描画での使いどころは次の2つである。
   - `QML_IMPORT_TRACE=1`（Qt 6.2以降は`QT_LOGGING_RULES=qt.qml.import=true`と同じcategoryを有効にする。6.10.2で確認）: 描画が欠ける要素のQML module（`QtQuick.Effects`、`Qt5Compat.GraphicalEffects`、`QtQuick.Shapes`等）がtargetで読めているかを見る。importの失敗は描画不具合でなくdeploymentの問題である。
   - `strace -f -e trace=openat <app>`: 画像、font、`.qsb`、pipeline cacheを実際にどのpathから読んだか（古い資源や別のfontを読んでいないか）を見る。
2. 症状を記録する。window全体の画像を取り、問題領域を`evidence.md`で座標指定する。hostの画面を撮るcommand（`import -window root`、`grim`）は使わない（`COMMON.md`）。
   - 第一の手段は`QQuickWindow::grabWindow()`（Widgetsは`QWidget::grab()`）である。承認を得て、applicationかreproducerに、問題が出た時点で`window->grabWindow().save("<EVの絶対path>/grab-before.png")`を1回呼ぶ一時変更を入れる。offscreenでもvncでも動く。
   - vncで描いた画面は、userにVNC viewerの画面保存機能で`shot-before.png`を保存してもらう。target機器の画面はcamera撮影か、targetに入っている画面取得の手段で取り、手段を`evidence.md`に書く。

   grabはsceneをもう一度描画して読み戻すため、画面との食い違いはQt側のpresent経路（swapchain、partial update、swap interval）の不具合でも起きる。この段階ではcompositorと判定せず、step 3の結果と合わせてstep 9で判定する。
3. render loopとbackendを切り替え、症状の有無を`$EV/backend-matrix.md`の表に1行ずつ書く。列は「QPA、render loop、backend、driver/実装、再現（有/無/判定に使えない）、screenshot」である。各起動は`timeout 30s`を付け、step 1の起動確認と同じgrepでbackendが切り替わったことを確認してから再現を判定する。
   software adaptationとの比較の前に、問題領域のQMLとC++で、software adaptationが描かない要素とapplication提供のscene graph要素を列挙する。software adaptationはShaderEffectを「対応すると申告したうえでnodeを返さない」ので描かず、particleも描かず、textは`Text.NativeRendering`相当になる（https://doc.qt.io/qt-6/qtquick-visualcanvas-adaptations-software.html ）。
   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-rendering-problem"
   SRC=/abs/path/to/app-source     # 問題領域のQML/C++を含むdirectory
   grep -rnE '\b(ShaderEffect|ShaderEffectSource|MultiEffect|ParticleSystem|ImageParticle|ItemParticle|Emitter|View3D)\b|layer\.effect' \
     --include='*.qml' --include='*.js' --include='*.ui.qml' "$SRC" > "$EV/grep-quick-effects.txt"
   grep -rnE '\b(QSGGeometryNode|QSGGeometry|QSGMaterial|QSGMaterialShader|QSGRenderNode|QSGSimpleTextureNode|QQuickRhiItem|QQuickFramebufferObject|QSGTextureProvider)\b|updatePaintNode' \
     --include='*.cpp' --include='*.h' "$SRC" > "$EV/grep-quick-custom.txt"
   find "$SRC" -name '*.qsb' -o -name '*.frag' -o -name '*.vert' >> "$EV/grep-quick-custom.txt"
   wc -l "$EV/grep-quick-effects.txt" "$EV/grep-quick-custom.txt"
   ```
   `grep-quick-effects.txt`に問題領域の行が1件でもあれば、`backend-matrix.md`のsoftwareの行の「再現」列を「判定に使えない」と書き、softwareで症状が消えたことも残ったことも判定の根拠にしない。`grep-quick-custom.txt`の行はstep 8で外す対象として残す。

   ```bash
   APP=/abs/path/to/app
   timeout 30s env QSG_RENDER_LOOP=basic "$APP"              # Qt 5 / Qt 6共通
   timeout 30s env QT_QUICK_BACKEND=software "$APP"          # Qt 5.8以降 / Qt 6共通。grep-quick-effects.txtが0件のときだけ判定に使う
   timeout 30s env QSG_RHI_BACKEND=opengl "$APP"             # Qt 6。vulkan / metal / d3d11 / d3d12 も比較する
   timeout 30s env QSG_RHI_PREFER_SOFTWARE_RENDERER=1 QSG_RHI_BACKEND=vulkan "$APP"   # Vulkan/D3DのCPU実装（lavapipe、WARP）で比較
   timeout 30s env QSG_RHI=1 QSG_RHI_BACKEND=opengl "$APP"   # Qt 5.15のみ。RHI経路（tech preview）での比較
   timeout 30s env LIBGL_ALWAYS_SOFTWARE=1 "$APP"            # Mesaのsoftware GL（llvmpipe）で比較
   ```

   `QSG_RHI_BACKEND`、`QSG_RHI_DEBUG_LAYER`、`QSG_RHI_PREFER_SOFTWARE_RENDERER`はQt 5.15では`QSG_RHI=1`のときだけ有効である。

   Qt 5.15の既定はOpenGL直接であり、`QSG_RHI=1`の結果は製品の経路と異なるため、表では参考扱いと明記する。5.15の`QSG_RHI=1`経路はtech previewで、OSSではsupportが終わっているので、この経路だけで得た結果をQt側の根拠にしない。software adaptationはscene graphのbatch rendererとは別のrendererであり、`QSG_RENDER_LOOP=basic`もsoftware adaptationでは効かない（`QSG_RENDER_LOOP=threaded`のときだけsoftwareのthreaded loopになる）。Widgetsの場合は、`QT_QPA_PLATFORM=offscreen`で`QWidget::grab()`した画像と画面表示を比較し、表に加える。
4. QPAとDPIを切り替える。別のQPA（`QT_QPA_PLATFORM=xcb`、`wayland`、`eglfs`、`linuxfb`）で再現を比較する。DPI起因は`QT_SCALE_FACTOR=1`と`QT_SCALE_FACTOR=2`で位置・sizeのずれが変わるかを記録する。high-DPI scalingの有無の比較は、Qt 5では既定が無効のため`QT_ENABLE_HIGHDPI_SCALING=1`で有効にした場合と比べ、Qt 6では既定が有効のため`QT_ENABLE_HIGHDPI_SCALING=0`で無効にした場合と比べる。`devicePixelRatio`は`qtdiag.txt`のscreen欄で確認する。結果は`backend-matrix.md`へ行を足す。
5. sceneを可視化し、application sceneの構造に原因があるかを見る。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-rendering-problem"; APP=/abs/path/to/app
   timeout 30s env QSG_VISUALIZE=batches "$APP"      # Qt 5 / Qt 6共通。batches / clip / overdraw / changes（batchは`GLOSSARY.md`）
   timeout 30s env QSG_RENDERER_DEBUG=render "$APP" > "$EV/renderer-debug.log" 2>&1   # batch構成のdump
   ```

   `clip`で問題領域がclipされていないか、`changes`で更新されない領域が再描画対象から外れていないか（stale表示）を確認する。`layer.enabled: true`、`ShaderEffect`、`Canvas`、`Image`の`sourceSize`、`smooth`/`mipmap`、`visible: false`との組み合わせを`grep`で列挙する。
6. texture / image formatを確認する。問題のimage fileを`file image.png`で形式を確認し、`QImage::Format`を`qDebug() << image.format()`相当で出す一時変更をuserへ提案する（承認が必要）。16-bit、indexed、premultiplied未対応のformatをGPUへ渡していないか、`QQuickImageProvider`の返すformatを確認する。
   - textureの大きさの上限: Qt Quickは、GPUのtexture上限を超える画像をwarning無しで上限まで縮小してuploadする。古いGPU（上限2048や4096）のboardで「特定の画像だけぼやける」症状の典型である（経験則）。上限は、Qt 6では`qtdiag`の`Max Texture Size:`（RHIの`TextureSizeMax`）、Qt 5.15では`QSG_INFO=1`の`Max Texture Size:`の行で取り、`identify -format '%w %h' image.png`（ImageMagick）か`file image.png`で得た画像の幅と高さ、`Image`の`sourceSize`と比べて`decision-log.md`に書く。どちらかが上限を超えていれば、`sourceSize`で上限以下にdecodeするか、画像を分割する。`qtdiag`が無い場合は、targetの`eglinfo`/`es2_info`の`GL_MAX_TEXTURE_SIZE`で代える。
   - clipの崩れ: 回転した、または矩形でないclip（`clip: true`のItemが回転している等）は、scissorではなくstencil bufferを使う。stencil bufferの無いsurface（EGL configのstencil sizeが0）では、clipが効かないか崩れる。`QSG_VISUALIZE=clip`（step 5）で該当Itemがclipされているかを見て、`embedded/eglfs-debugging.md`のStage F（EGL configのdepth/stencil）で選ばれたconfigのstencil sizeを確かめる。`Failed to build stencil clip pipeline`のwarningが出ていればstencil clipの経路を通っている。
7. GPU側のerrorを取る。Qt 6は`QSG_RHI_DEBUG_LAYER=1`でVulkan validation layer / D3D debug layerを有効にし、出力を`$EV/rhi-debug.log`へ保存する（Qt 5.15は`QSG_RHI=1`のときだけ有効）。OpenGLは`QSurfaceFormat::setOption(QSurfaceFormat::DebugContext)`と`QOpenGLDebugLogger`を使う一時変更をuserへ提案する。`apitrace`が使える場合は`timeout 60s apitrace trace -o "$EV/app.trace" "$APP"`で記録し、`qapitrace "$EV/app.trace"`で問題frameのdraw callと状態を確認する。flagは対象環境で`apitrace trace --help`で確認する。
8. 最小reproducerへ縮小する。問題のItemだけを含むqmlを作り、`timeout 30s qml reproducer.qml`（Qt 5は`qmlscene reproducer.qml`も可）で再現するかを確認する。再現しなくなる直前に外した要素を`decision-log.md`へ書く。縮小は2段階で行い、結果を`backend-matrix.md`の列「標準Itemだけ」に書く。
   - 段階1: `grep-quick-custom.txt`に挙がったapplication提供のnode、material、shader（`.qsb`）、render node（`QSGRenderNode`、`QQuickRhiItem`、`QQuickFramebufferObject`）、`updatePaintNode`を持つcustom Itemをすべて外し、Qt標準のItem（`Rectangle`、`Image`、`Text`、`ListView`等）だけで同じ症状が出るかを確かめる。
   - 段階2: 標準Itemだけで再現した場合に限り、C++なしで`qml`だけで動く`reproducer.qml`にする。外すと消えた場合は、消えた直前に外したcustom要素（`markDirty`の漏れ、uniform layoutの不一致、render node側の状態漏れ等）を`decision-log.md`に書き、Qt側の候補にしない。
9. 責任範囲を判定する。上から順に当てはめ、最初に該当したものを採る。
   - step 8の段階1でapplication固有の要素（custom node、material、shader、render node、ShaderEffectの`.qsb`）を外すと消える → application。
   - softwareでも再現し（`grep-quick-effects.txt`が0件の場合に限る）、標準Itemだけの最小QMLにも残る → Qt Quick item側（Qt）候補。`Text`のlayout、`Image`、`Flickable`等のitem実装はbackendと無関係に共通なので、application sceneとは限らない。
   - GPU経路でだけ再現し、標準Itemだけの最小QMLにも残る場合は、同じbackendをsoftware実装（OpenGLはMesa llvmpipe、Vulkanはlavapipe、D3DはWARP）でも試す。software実装でも再現すれば、Qt renderer（batch rendererとRHI backend実装）候補とする。GLとVulkanを替えても同じvendor driver（同じshader compiler）を通る場合があるので、backendを替えて再現することだけではQt rendererの根拠にしない。特定のvendor driverでだけ再現し、llvmpipe/lavapipeでは再現しなければplatform / driverとする。
   - softwareで消える場合は、batch renderer（Qt）とGPU driverの両方の候補を残し、上のllvmpipe/lavapipeの比較で絞る。`grep-quick-effects.txt`に行がある場合、softwareで消えたことはどちらの根拠にもならない。
   - grabには正しく出るが画面に出ない場合は、まずQt側のpresent経路を変える（`QSG_RENDER_LOOP=basic`、別backend）。それでも画面にだけ出ない状態が変わらなければcompositor / QPA plugin（Qtの一部であり、bugreportsのcomponent「QPA: *」の候補）とする。present経路を変えて症状が変わればQt renderer側の候補として残す。
   - Qt側の候補とした場合は、報告の前に、同じLTS系列の最新patch release（商用を含む。公開trackerへ出す場合は最新releaseかdevも）とtarget QPA（eglfs、wayland、xcb。offscreenと`vnc`は不可）で再現するかを確かめ、`backend-matrix.md`にQt versionの列を足して書く。最新versionで再現しなければ修正済みとして記録し、修正commitの特定が必要な場合だけ`upstream/investigate-upstream-regression.md`へ進む。
10. 修正または回避策がuserの依頼範囲にある場合のみ適用し、step 2と同じ方法で`$EV/grab-after.png`（または`shot-after.png`）を取り、before/afterを並べる。回避策（backend固定、layer無効化等）はその副作用（性能、他platform）を`decision-log.md`へ書く。
11. 原因をCOMMON.mdの5分類（Confirmed root cause / Strong hypothesis / Ruled-out causes / Unknowns / Confidence）で`decision-log.md`へ書く。

## 判定基準
- pass: `environment.yaml`にbackend/render loop/GPU/driverがあり、step 3〜4の切り替え表が`backend-matrix.md`にあり（各行でbackendの切り替わりをlogで確認済み）、責任範囲（application / Qt Quick item側 / Qt renderer / QPA plugin / driver / compositor）がstep 9の根拠付きで記録され、Qt側とした場合は標準Itemだけのreproducerと最新versionでの再現結果があり、before screenshotがあり、原因をCOMMON.mdの5分類で記録している。修正した場合はafter screenshotで問題領域が消えていること。
- fail: 修正後も同条件で症状が残る。または回避策が別backend/platformで新たな症状を出す。
- 未判定: 症状が再現せずscreenshotも無い。またはbackendの切り替わりをlogで確認できない行しか無い。この場合はuserへ再現条件とscreenshotを求めて停止する。
- 人が確認する3点:
  - （PMが確認できる点）`grab-before.png`（または`shot-before.png`）と修正後のscreenshotを並べて開き、`evidence.md`の座標の問題領域で、修正前に症状が写り修正後に消えていること。未検証の環境（target機器、GPU、driver version）の件数が報告に書かれていること。
  - `backend-matrix.md`の各行について、`sg-info.log`の起動確認の行（backend名）が書かれていることと、`vnc`/offscreenの行がsoftwareとして扱われていることを見る。
  - Qt側と判定した場合は、`reproducer.qml`が標準Itemだけでできていることと、最新versionとtarget QPAの行が`backend-matrix.md`にあることを見る。

## 証拠
- `<evidence-root>/investigate-rendering-problem/`に次を保存する。
  - `grab-before.png`、`grab-after.png`、または`shot-before.png`、`shot-after.png`。
  - `sg-info.log`、`qpa.log`、`gpu-info.txt`、`qtdiag.txt`、`renderer-debug.log`、`rhi-debug.log`、`app.trace`。
  - `backend-matrix.md`: QPA × render loop × backend × driver/実装 × Qt version × 標準Itemだけでの再現の表。
  - `grep-quick-effects.txt`、`grep-quick-custom.txt`: software比較の可否とstep 8で外した要素の根拠。
  - `reproducer.qml`または最小project。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。`measurements.csv`は再現率を取った場合のみ。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Qt 6.11.2、offscreenとvnc）。
- URLの参照日は2026-10-14。
- backend生成のlog: `Creating QRhi with backend`は6.10.2 qsgrhisupport.cpp:1134、`Using QRhi with backend`は5.15.19 qsgrhisupport.cpp:197、v6.4.0 同:147（v6.5.0から`Creating`）、`GL_VENDOR:`は5.15.19 qsgdefaultcontext.cpp:168。GPU行は6.10.2 qrhigles2.cpp:839、qrhivulkan.cpp:606。
- software adaptationのShaderEffect: 6.10.2 qtdeclarative/src/quick/scenegraph/adaptations/software/qsgsoftwareadaptation.cpp:31-36のcomment。textとparticle: 6.10.2 src/quick/doc/src/concepts/visualcanvas/adaptations.qdoc:115-130。softwareのrender loop: 6.10.2 qsgsoftwareadaptation.cpp:39-54。
- RHIの環境変数: Qt 5.15は5.15.19 qsgrhisupport.cpp:147-148,182,189。Qt 6.10は`QSG_RHI_BACKEND`が6.10.2 qsgrhisupport.cpp:77、`QSG_RHI_DEBUG_LAYER`/`QSG_RHI_PREFER_SOFTWARE_RENDERER`が6.10.2 qquickgraphicsconfiguration.cpp:829,837。
- high-DPI: 5.15.19 qhighdpiscaling.cpp:64,276-283、6.10.2 qhighdpiscaling.cpp:24,140。`QSG_RENDERER_DEBUG`: 5.15.19 qsgbatchrenderer.cpp:88、6.10.2 qsgbatchrenderer.cpp:31。
- textureの縮小: `QSGPlainTexture::commitTextureOperations`の`rhi->resourceLimit(QRhi::TextureSizeMax)`と`scaled()`、6.10.2 qtdeclarative/src/quick/scenegraph/util/qsgplaintexture.cpp:230-233（5.15.19はOpenGL直接の`QSGPlainTexture::bind()`で`maxTextureSize()`と`boundedTo`、同:221-226）。`Max Texture Size:`は6.10.2 qttools/src/qtdiag/qtdiag.cpp:357、5.15.19 qtdeclarative/src/quick/scenegraph/qsgdefaultcontext.cpp:175（`QSG_INFO`）。
- `Failed to build stencil clip pipeline`: 6.10.2 qtdeclarative/src/quick/scenegraph/coreapi/qsgbatchrenderer.cpp:2374。
- `QML_IMPORT_TRACE`: 5.15.19 qtdeclarative/src/qml/qml/qqmlimport.cpp:67、6.10.2 同:34（Qt 6.2以降は`qt.qml.import` categoryを有効にする。v6.2.0 同:77、6.10.2 同:41-46）。
- `QQuickWindow::grabWindow()`: Qt 6.11.2のoffscreenと`vnc:port=5999`で、赤い`Rectangle`のsceneから100x80、pixel `ffff0000`の画像が得られることを確認した（2026-10-14）。Qt 6.11.2のinstall（`/usr/lib64/qt6/bin`）にqtdiagが無いことも確認した。

## 終了条件
- 完了: 判定基準のpassを満たす。責任範囲が絞れなくても、切り替え表とreproducerの縮小結果が記録されていれば、Strong hypothesisとして報告してよい。
- 中断: 環境変数の変更やdebug layerの有効化に、production機器の操作承認が必要で得られない。
- escalation: 特定のGPU driverでだけ再現し、vendor driverのsourceやtoolが無い。validation layerの報告がQt内部に限られ、意図かbugか判断できない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜6時間、人の指示と確認 1〜3時間（表示の目視確認を含む）、承認待ちの暦日 0〜2日（実機操作と一時変更の承認）。入力で決めた調査の時間上限を超える場合は上限の規則に従って止める。切り替えて比べるbackendとGPU/driverの組み合わせの数で延びる。

## 成果物
- `COMMON.md`の「顧客向け要約」8行。暫定策の欄には、backend固定、layer無効化、`sourceSize`の指定等の回避策と、その副作用と検証の有無を書く。
  このPlaybookでの読み替え:
  1. 結論: 直ったか、直るか、暫定策で回避できるか。確度は顧客向けに「高（再現と修正で確認済み）」「中（再現済み、修正は未確認）」「低（推定）」と言い換える。
  2. 原因の側: 現時点の見立てとして確度付きで書く。社外へ出す前に帰属の書き方は組織の承認を取る（`COMMON.md`の「作業終了時の報告」）。
  3. 暫定策: 上の規則どおり、回避策と副作用、検証済みか未検証かを書く。
  4. 影響範囲: 症状が出るversion、製品、条件と、修正をOTAで配れるか、image再buildが要るか。
  5. いつといくら: 調査の時間上限と使った時間。「直る時期」が未確定なら「＿月＿日までに見通しを出す」と日付で書き、「未確定」だけにしない。
  6. risk上位3: 起きた場合に顧客に起きること（例: 画面が止まる、dataが消える）で書く。
  7. 決めてほしいこと: 暫定策で出荷するか恒久策を待つか、調査を延長するか、修正の目標値（仮置きの場合）。判断者の役割と期限。
  8. 体制と次の報告日: 担当、承認者、vendorや顧客への依頼と回答期限、次の報告日（日付）。
- `COMMON.md`の報告8項目。判定を決めた証拠の抜粋（`backend-matrix.md`の再現の有無が分かれた2行）は本文に直接載せる。
- 責任範囲の分類と、分類に使った`backend-matrix.md`。
- before/after screenshot、reproducerのpath。
- 回避策を採った場合は、その副作用と恒久対策の案。

## 次のPlaybook
- step 9でQt Quick item側（Qt）候補またはQt renderer候補とし、`debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合 → `debugging/investigate-qt-framework-bug.md`。このPlaybookでの条件は、application提供のnode、material、shader、render nodeを外したQt標準のItemだけの`reproducer.qml`で再現すること、Qt rendererとする場合は同じbackendのllvmpipe/lavapipeでも再現すること、同じLTS系列の最新patch release（商用を含む。公開trackerへ出す場合は最新releaseかdevも）とtargetのQPA（offscreen/vnc/vncglは不可）で再現すること、`architecture/review-qml-cpp-boundary.md`の該当step（ownership、thread、binding）を通したことである。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。引き継ぐ証拠: `backend-matrix.md`、`grep-quick-effects.txt`、`grep-quick-custom.txt`、`reproducer.qml`、`sg-info.log`。添付logは`qt.scenegraph.general`、`qt.rhi.*`、`qt.qpa.*`（platform依存の場合）に絞り、`renderer-debug.log`は全dumpでなく「batch数N、うちopaque M」の要約にする。
- step 9でapplicationでないと判定した後で、OpenGL固有なら → `graphics/opengl-diagnosis.md`。Vulkan固有なら → `graphics/vulkan-diagnosis.md`。Qt Quick 3D → `graphics/qt-quick-3d-investigation.md`。引き継ぐ証拠: `rhi-debug.log`、`app.trace`、`backend-matrix.md`。
- driver依存 → `embedded/gpu-driver-investigation.md`。引き継ぐ証拠: `backend-matrix.md`、driver version。
- compositor/QPA依存 → `embedded/wayland-debugging.md`または`embedded/eglfs-debugging.md`。引き継ぐ証拠: `qpa.log`、grabと画面の比較、present経路を変えた結果。
- 症状が描画の遅さやframe落ち → `performance/rendering-performance.md`。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
