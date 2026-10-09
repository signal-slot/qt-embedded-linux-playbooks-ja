# Qt上のOpenGL/OpenGL ES問題を診断する

## 目的
OpenGL/OpenGL ESの問題が、application側のGL code、QtのGL integration（Qt 5のscene graph、Qt 6のRHI）、EGL/GLX contextの作成、GPU driverのどこにあるかを、context formatの確認、debug output、API traceによるGL call列の検証で特定する。GPU stackの記録と非Qt workloadへの縮小は`embedded/gpu-driver-investigation.md`が受け持つ。

## 前提条件
- 対象environmentで、Qt applicationとGL情報取得tool（`glxinfo`/`eglinfo`）を実行できる。
- `apitrace`または`renderdoc`がある。無い場合は手順7を「未判定」とし、理由を書く。各toolのflagは対象環境で`--help`を実行して確認する。
- Qt 5とQt 6のどちらで起きているかが分かっている。
- 対象applicationのsourceを読め、最小sampleをbuildできる。debug output用のcode追加は、最小sample、またはscratch directoryに`git worktree add`した作業treeで行い、対象repositoryのsourceを直接変更しない。
- 開発PCでの起動は`COMMON.md`の規則に従う。offscreenとvncではQt Quickがsoftware adaptationで描くので、Qt QuickのGL経路（手順3、6、7）はtarget環境か、userが許可したGPU経路のある画面で行う。
- 実機の電源断、reboot、入力の注入は操作ごとにuserの承認を得る。

## 入力
- 症状（黒画面、描画崩れ、特定GPUのみ、GL error、shader compile失敗、context作成失敗）と再現手順。
- Qt version、platform、QPA、GL種別（desktop GL / GLES2 / GLES3）、使用API（QOpenGLWidget、QOpenGLWindow、QQuickFramebufferObject、QSGRenderNode、`beforeRendering`、ShaderEffect）。
- `embedded/gpu-driver-investigation.md`から来た場合は、`backend-matrix.md`、`gpu-stack.md`、`eglinfo.txt`。このPlaybookでは`backend-matrix.md`に行を追加し、別名の表を作らない。

## 実行手順
code blockはすべて同じshellで実行し、`$EV`を引き継ぐ。`<app>`の起動は`timeout`で止め、exit code（124は「timeoutまで生きていた」。busyboxでは143）とfail文言の有無を別々に記録する。

1. evidence directoryを初期化し、Qt buildのGL種別とdriverを記録する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/opengl-diagnosis"; mkdir -p "$EV"
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   grep -E 'QT_FEATURE_(opengl|opengles2|opengles3|egl|vulkan) ' "$QT_PREFIX/include/QtGui/qtgui-config.h" | tee "$EV/qt-gl-features.txt"
   glxinfo > "$EV/glxinfo.txt" 2>&1; eglinfo > "$EV/eglinfo.txt" 2>&1
   grep -c KHR_debug "$EV/glxinfo.txt" "$EV/eglinfo.txt" | tee "$EV/khr-debug.txt"
   ```
   `glxinfo -B`はextension一覧を出さないので使わない。`qtgui-config.h`はQt 5.8以降とQt 6で同じ場所にある。`khr-debug.txt`で`GL_KHR_debug`の有無を確認し、手順4の方法を選ぶ。両fileが空（toolが無い、displayに接続できない）なら0件は「無し」ではなく「未判定」とする。
   Qt 6では、`QOpenGLContext`、`QOpenGLFunctions`、`QOpenGLExtraFunctions`はQtGui、`QOpenGLShaderProgram`、`QOpenGLFramebufferObject`、`QOpenGLDebugLogger`、`QOpenGLWindow`はQtOpenGL、`QOpenGLWidget`はQtOpenGLWidgetsにある。
2. 実際に得たcontext formatを記録する。最小sampleまたはworktree上のapplicationで`QOpenGLContext::format()`を出力する。
   ```cpp
   qDebug() << QOpenGLContext::currentContext()->format() << QOpenGLContext::currentContext()->isOpenGLES();
   ```
   出力の`QSurfaceFormat(version 3.0, ... renderableType OpenGLES, profile NoProfile, ...)`を、`QSurfaceFormat::setDefaultFormat()`で要求した値と比較し、差を`$EV/context-format.txt`へ書く。要求とdepth/stencil/version/profileが違う場合、その差が症状の原因かを先に判定する。
   Windowsでは`QT_OPENGL=desktop`、`QT_OPENGL=software`で実装を切り替えて比較する。Qt 5では`QT_OPENGL=angle`も使える。Qt 6はANGLEを同梱しないので`angle`は使えず、Qt QuickのWindows既定backendはD3D11なので、GLを使うには`QSG_RHI_BACKEND=opengl`を付ける。
   Linux X11では`QT_XCB_GL_INTEGRATION=xcb_egl`と`xcb_glx`で切り替えて比較する。
3. Qt QuickのGL経路とbackend情報を記録する。
   ```bash
   set -o pipefail
   QSG_RHI_BACKEND=opengl QSG_INFO=1 timeout 30s ./<app> > "$EV/qsg-info.log" 2>&1; echo "exit=$?" | tee "$EV/qsg-info.exit"
   grep -E '(Creating|Using) QRhi with backend|GL_RENDERER|OpenGL VENDOR|render loop' "$EV/qsg-info.log" | tee "$EV/qsg-backend.txt"
   ```
   ```text
   # Qt 6.5〜6.10（QSG_INFO=1 で qt.scenegraph.general と qt.rhi.general が有効になる。文言は同じ）
   #   Creating QRhi with backend OpenGL for window ...
   #   qt.rhi.general: OpenGL VENDOR: <v> RENDERER: <r> VERSION: <ver>
   # Qt 5.15（既定のOpenGL直）: qt.scenegraph.general: GL_RENDERER: <r>
   # Qt 6.0〜6.4: Using QRhi with backend OpenGL
   # Qt 5.15 + QSG_RHI=1: Using QRhi with backend OpenGL
   ```
   `qsg-backend.txt`が0行なら、Qt Quickを使っていないかbackend情報を取れていないので、この手順を「未判定」とする。Qt 6では`QSG_RHI_BACKEND`は常に有効で、Qt 5.15では`QSG_RHI=1`のときだけ有効である。codeで固定する場合は`QQuickWindow::setGraphicsApi(QSGRendererInterface::OpenGL)`をwindow作成前に呼ぶ。
   QQuickWindow内で自前のGL callを使う場合、Qt 5は`beforeRendering`の後に`QQuickWindow::resetOpenGLState()`、Qt 6は`beforeRenderPassRecording`で`beginExternalCommands()`/`endExternalCommands()`を挟み`QQuickOpenGLUtils::resetOpenGLState()`を呼ぶ。
   GL contextの取得は、Qt 5は`QQuickWindow::openglContext()`、Qt 6はslot内の`QOpenGLContext::currentContext()`または`rendererInterface()->getResource(window, QSGRendererInterface::OpenGLContextResource)`を使う。この差が守られていない箇所をsourceで探し、`evidence.md`へ位置を書く。
4. GL errorとdebug outputを取る。`GL_KHR_debug`がある場合は`QOpenGLDebugLogger`を使う。code追加は前提条件のとおり最小sampleかworktreeで行う。
   ```cpp
   QSurfaceFormat f = QSurfaceFormat::defaultFormat(); f.setOption(QSurfaceFormat::DebugContext); QSurfaceFormat::setDefaultFormat(f); // QGuiApplication作成前
   auto *logger = new QOpenGLDebugLogger(ctx);
   if (logger->initialize()) { QObject::connect(logger, &QOpenGLDebugLogger::messageLogged, [](const QOpenGLDebugMessage &m){ qWarning() << m; });
                               logger->startLogging(QOpenGLDebugLogger::SynchronousLogging); }
   ```
   ```bash
   set -o pipefail
   timeout 30s ./<debug-build> > "$EV/gl-debug.log" 2>&1; echo "exit=$?" | tee "$EV/gl-debug.exit"
   MESA_DEBUG=1 timeout 30s ./<debug-build> > "$EV/mesa-debug.log" 2>&1
   grep -c 'QOpenGLDebugMessage(' "$EV/gl-debug.log" | tee "$EV/gl-debug-count.txt"
   ```
   `initialize()`が`false`ならcontextがdebug contextでないか`GL_KHR_debug`が無いので、`glGetError()`を疑わしいcallの前後に入れて`GL_NO_ERROR`（0）以外を記録する。Mesaでは`MESA_DEBUG=1`で`Mesa: User error: GL_INVALID_OPERATION in glDrawElements`のような行が出る。
   `QOpenGLDebugMessage`の出力から`HighSeverity`と`ErrorType`の件数を数え、最初に出るmessageとその直前のcallを記録する。`gl-debug-count.txt`が0のとき、loggerの`initialize()`が`true`だったことをlogで確認していない限り、「errorが無い」とは判定しない。
5. shader、FBO、syncを確認する。
   - shader: `QOpenGLShaderProgram::link()`が`false`なら`log()`を保存する。GLSL versionはGLES2が`#version 100`、GLES3が`#version 300 es`、desktopは`#version 120`以降で、Qtはdesktop GLに`lowp`/`mediump`/`highp`のdefineを前置する。Qt 6のQt Quick（ShaderEffect、QSGMaterial）は`.qsb`が必要で、`qsb --glsl "100 es,120,150" --hlsl 50 --msl 12 -o shader.frag.qsb shader.frag`で生成し、CMakeでは`qt_add_shaders()`を使う。
   - FBO: `QOpenGLFramebufferObject::isValid()`と`glCheckFramebufferStatus(GL_FRAMEBUFFER)`が`GL_FRAMEBUFFER_COMPLETE`（0x8CD5）かを確認する。GLES2ではRGBA8のrenderbufferに`GL_OES_rgb8_rgba8`、depth+stencil結合に`GL_OES_packed_depth_stencil`が要るので、`eglinfo.txt`のextension一覧に無い場合は`CombinedDepthStencil`が使えない。`glReadPixels`はGLES2では`GL_RGBA`/`GL_UNSIGNED_BYTE`以外は`GL_IMPLEMENTATION_COLOR_READ_FORMAT`で問い合わせる。
   - sync: thread間でtextureを共有する場合、`Qt::AA_ShareOpenGLContexts`と`QOpenGLContext::setShareContext()`を設定し、生成側で`glFinish()`または`glFenceSync`/`glClientWaitSync`（GLES3以降、`QOpenGLExtraFunctions`）を使っているかをsourceで確認する。GLES2ではfence syncが無いので`glFinish()`の有無を見る。
   確認結果を`$EV/gl-checks.md`に項目ごとのpass/failで書く。
6. GL種別の差を疑う場合、同じ最小sampleを別のGL種別で動かす。種別は環境変数ではなく、`QSurfaceFormat`で要求して切り替える。
   ```cpp
   // main.cpp: QGuiApplication作成前に呼ぶ。argv[1]: desktop / gles2 / gles3
   QSurfaceFormat f;
   const QByteArray mode = argc > 1 ? QByteArray(argv[1]) : QByteArray("gles2");
   if (mode == "desktop") { f.setRenderableType(QSurfaceFormat::OpenGL); f.setVersion(2, 1); }
   else { f.setRenderableType(QSurfaceFormat::OpenGLES); f.setVersion(mode == "gles3" ? 3 : 2, 0); }
   QSurfaceFormat::setDefaultFormat(f);
   ```
   ```bash
   set -o pipefail
   for m in desktop gles2 gles3; do timeout 30s ./<sample> "$m" > "$EV/gltype-$m.log" 2>&1; echo "$m exit=$?" | tee -a "$EV/gltype.exit"; done
   QT_QUICK_BACKEND=software timeout 30s ./<app> > "$EV/software.log" 2>&1; echo "software exit=$?" | tee -a "$EV/gltype.exit"
   ```
   各runで手順2の`format()`出力を確認し、要求した`renderableType`とversionが実際に得られたrunだけを比較に使う。得られなかったrun（例: GLES専用build（`QT_FEATURE_opengles2 1`）で`desktop`を要求した）は「対象外」と書く。xcbでGLESを使うには`QT_XCB_GL_INTEGRATION=xcb_egl`も付ける。`QT_QUICK_BACKEND=software`（Qt 5/6共通）との比較は、問題領域にShaderEffect、`layer.effect`、MultiEffect、particle、View3D、application提供のGL code（`QSGRenderNode`、`QQuickFramebufferObject`、`beforeRendering`等に接続したGL呼び出し）が無い場合に限って使う。software adaptation（`GLOSSARY.md`）はShaderEffectとparticleを描かず、これらを含む領域では症状が消えても何も言えないからである。`debugging/investigate-rendering-problem.md`の実行手順3の`grep-quick-effects.txt`と`grep-quick-custom.txt`を同じ方法で作り、1件でもあれば`backend-matrix.md`のsoftwareの行を「判定に使えない」とする。0件の場合に限り、softwareで症状が消えればGL pathの候補（Qt GL integration、GL driver、application GL code）と絞れる。
7. API traceを取り、GL call列を検証する。
   ```bash
   set -o pipefail
   timeout 60s apitrace trace --api egl -o "$EV/app.trace" ./<app> > "$EV/apitrace-trace.log" 2>&1; echo "exit=$?" | tee "$EV/apitrace.exit"
   apitrace dump "$EV/app.trace" > "$EV/apitrace-dump.txt" 2>&1
   timeout 120s apitrace replay "$EV/app.trace" > "$EV/apitrace-replay.log" 2>&1; echo "replay exit=$?" | tee -a "$EV/apitrace.exit"
   ```
   desktop GLは`--api gl`にする。replayで再現すればcall列が原因で、`qapitrace`（GUI）で最初に`glGetError`が非0になるcall番号とstateを記録する。replayにはwindow system（X11/Wayland）が要る構成があり、eglfs専用のboardではreplayできない場合がある。replayが起動できない、または描画を確認できない場合は、replayの行を「未判定」とし、traceを別のhost（同じGL種別）でreplayできるかを試して結果を書く。
   RenderDocを使う場合は、`timeout 120s renderdoccmd capture ./<app>`で起動する（出力先等のoptionは`renderdoccmd capture --help`で確認する）。captureは自動では作られないので、起動したwindowにfocusを当ててF12（またはPrintScreen）を押す、`qrenderdoc`から起動中のprocessへ接続して「Trigger Capture」を押す、application内でRenderDoc in-application APIの`TriggerCapture()`を呼ぶ、のいずれかで取る。keyboard focusの無いeglfsでは後の2つを使う。`.rdc`が生成されなければ「未判定」とする。該当drawのpipeline state（bound texture、FBO attachment、shader）を保存する。
8. 最小GL workloadとの差を`backend-matrix.md`に記録する。Qt付属の`examples/opengl/hellogl2`（Qt 5/6共通）、`examples/gui/rasterwindow`、手順6の最小sampleで同じGL種別の最小codeが動くかを確認し、`$EV/backend-matrix.md`（`embedded/gpu-driver-investigation.md`から来た場合はその表）に「Qt GL最小sample」「apitrace replay」「GL種別<desktop/gles2/gles3>」の行を追加する。
   `embedded/gpu-driver-investigation.md`を経由していない状態で、非Qt workloadでも再現しそうな兆候（Qt最小sampleでも再現、`dmesg`にGPU fault）がある場合だけ、gpu-driver-investigationへ移る。gpu-driver-investigationから来た場合は戻さず、このPlaybookで結論する。
9. 責任範囲を結論する。
   - debug outputかtrace上でapplicationのcallがGL errorを出す: application GL codeが原因。
   - Qtのcall（scene graph/RHI）がGL errorを出す: application提供のGL code（`QSGRenderNode`、`QQuickFramebufferObject`、`beforeRendering`等でのGL呼び出し、custom material、ShaderEffectの`.qsb`）を外し、Qt標準のItemだけの最小QMLでも同じerrorが出るかを確かめる。application側のGL呼び出しが残したstate（bindしたままのbuffer、変えたままのblend/depth/viewport）でQtのcallがerrorになることがあるからである。標準Itemだけで出て、同じGL種別のMesa llvmpipe（`GLOSSARY.md`。`LIBGL_ALWAYS_SOFTWARE=1`で選ぶ。vendor GPU blobのtarget imageには通常入っていないので、同じQtのhost buildで確かめる）でも出る場合に限りQt GL integrationの候補とし、`debugging/investigate-qt-framework-bug.md`の入口条件1〜5（version条件は同じLTS系列の最新patch release（商用を含む）での再現）を確かめてから同Playbookへ移る。外すと消える場合はapplication GL codeとする。
   - call列にGL errorが無く、仕様上正しいのに描画が崩れ、traceを別driverでreplayすると正しく描画される: driverをStrong hypothesis（確度高）とし、replay結果を根拠に添えてescalationする。別driverでのreplayができない場合は確度中とする。
10. 修正または回避策を適用し、手順4のdebug outputで`ErrorType`が0件（loggerの`initialize()`が`true`であることを確認済み）になること、手順7のreplayで症状が出ないことを3回確認して`$EV/fix-verify-{1,2,3}.log`に保存する。

## 判定基準
- pass: 責任範囲（application GL code / Qt GL integration / context作成 / driver）が1つに絞られ、根拠（context formatの差、debug messageの引用、trace上のcall番号、`backend-matrix.md`の行）が`evidence.md`にあり、修正後にdebug messageのerrorが0件（logger有効を確認済み）で症状が3回出ない。
- fail: 修正後も同じdebug messageまたは同じreplay結果が出る。
- 未判定: debug outputもtraceも取れず、GL errorの位置を特定できない。replayができず、traceでの再現を確認できない。
- 人が確認する3点:
  - `gl-debug.log`にloggerの`initialize()`が`true`だった行があり、`gl-debug-count.txt`の値がその前提で読まれているか。
  - `evidence.md`の根拠（`context-format.txt`の差、debug messageの引用、traceのcall番号）が、結論した責任範囲を直接指しているか。
  - （PMが確認できる点）要約1行目に修正前後の症状の出た回数（試した回数付き）があり、修正後は`fix-verify-{1,2,3}.log`の3本とも症状と同じdebug messageが出ていないか。

## 証拠
- `<evidence-root>/opengl-diagnosis/`（`$EV`）に保存する。
- `qt-gl-features.txt`、`glxinfo.txt`、`eglinfo.txt`、`khr-debug.txt`、`context-format.txt`、`qsg-info.log`、`qsg-backend.txt`、`gl-debug.log`（QOpenGLDebugLoggerの出力）、`mesa-debug.log`、`gl-checks.md`、`gltype-*.log`、`app.trace`、`apitrace-dump.txt`、`apitrace-replay.log`、RenderDoc capture、`backend-matrix.md`、`fix-verify-{1,2,3}.log`。
- 必須の共通file: `environment.yaml`（GL種別、driver、`QT_OPENGL`/`QSG_RHI_BACKEND`等の環境変数）、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
判定に使う文言だけに行番号を付け、それ以外はtagとfile、関数名で示す。
- Qt 6のGL classの置き場所: v6.10.2 qtbase src/gui/kernel/qopenglcontext.h、src/gui/opengl/（QtGui）、src/opengl/（QtOpenGL）。
- `QT_XCB_GL_INTEGRATION`: v6.10.2 qtbase src/plugins/platforms/xcb/qxcbconnection.cpp `QXcbConnection::glIntegration()`。
- `QSG_INFO`で`qt.rhi.general`が有効になる: qtbase src/gui/rhi/qrhi.cpp（v6.9.3とv6.10.2は`Q_LOGGING_CATEGORY_WITH_ENV_OVERRIDE`、v6.5.3とv6.8.3はQRhi生成時に`setEnabled`、v5.15.19も生成時）。
- "Creating QRhi with backend": qsgrhisupport.cpp v6.10.2とv6.9.3:1134、v6.8.3:1130、v6.5.3:1103。"OpenGL VENDOR": qrhigles2.cpp v6.10.2:839、v6.9.3:804、v6.8.3:780、v6.5.3:701。v5.15.19の"GL_RENDERER:": qsgdefaultcontext.cpp:169。"Using QRhi with backend": v5.15.19 qsgrhisupport.cpp:197。`QSG_RHI_BACKEND`が`QSG_RHI=1`のときだけ有効: v5.15.19 qsgrhisupport.cpp `QSGRhiSupport::applySettings()`。
- `QQuickOpenGLUtils::resetOpenGLState()`: v6.10.2 qtdeclarative src/quick/util/qquickopenglutils.h。
- `QOpenGLDebugMessage(`の出力: v6.10.2 qtbase src/opengl/qopengldebug.cpp:1016、v5.15.19 src/gui/opengl/qopengldebug.cpp:1054。
- software adaptationが描かないもの: v6.10.2 qtdeclarative src/quick/scenegraph/adaptations/software/qsgsoftwareadaptation.cpp `QSGSoftwareAdaptation::flags()`、src/quick/doc/src/concepts/visualcanvas/adaptations.qdoc（Software Adaptationの節）。
## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 対象環境で実行できない、実機操作の承認待ち、同じ手段で3回失敗した。
- escalation: vendor driverがGL仕様上正しいcall列で失敗し、vendorの回答が必要。driver固有の挙動を検証できるhardwareが無い。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜6時間、人の指示と確認 1〜2時間（修正後3回の症状確認を含む）、承認待ちの暦日 0〜2日（実機操作の承認）。traceのreplayを再現環境で回せない場合は延びる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=描画の不具合の原因が特定できたか、直ったか、2行目=原因の側（applicationの描画code／Qtの描画部分／描画環境の初期設定（context）／GPU driver）の見立てと確度、3行目=暫定策の有無と検証済みか、4行目=影響する機器・GPU・driver version、image再buildの要否とOTAで直せるか、5行目=恒久策の工数と暦日、vendorへの問い合わせの有無、6行目=risk上位3つ、7行目=暫定策で出荷するか恒久策を待つか、判断者と期限、8行目=担当と次の報告日。
- 最小reproducer（Qt内/Qt外）とtrace上のcall番号。
- 責任範囲の判定と根拠。
- 修正または回避策と、GL種別ごとの未検証platform。

## 次のPlaybook
- gpu-driver-investigationを経由しておらず、Qt最小sampleでも再現しGPU faultがある: `embedded/gpu-driver-investigation.md`へ。`app.trace`、`backend-matrix.md`、`eglinfo.txt`を引き継ぐ。gpu-driver-investigationから来た場合は戻さない。
- QtのGL integration内部の挙動が原因: `debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合は`debugging/investigate-qt-framework-bug.md`へ。このPlaybookでの条件は、Qt標準のItemだけの最小sampleで再現すること、llvmpipeでも再現すること、`architecture/review-qml-cpp-boundary.md`の該当stepを通したことである。version条件は、同じLTS系列の最新patch release（商用を含む）で再現すること。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。`gl-debug.log`と最小sampleを引き継ぐ。添付logは`qt.scenegraph.general`、`qt.rhi.*`、`qt.qpa.*`に絞る。
- 製品codeに依存しないreproducerが必要: `upstream/prepare-minimal-reproducer.md`へ。最小sampleと`context-format.txt`を引き継ぐ。
- 描画は正しいが遅い: `performance/rendering-performance.md`へ。`qsg-info.log`を引き継ぐ。
- Vulkanへの移行を検討する: `graphics/opengl-to-vulkan-assessment.md`へ。`gl-checks.md`と`backend-matrix.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
