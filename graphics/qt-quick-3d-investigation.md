# Qt Quick 3Dの問題を調査する

## 目的
Qt Quick 3Dのmodel、material、texture、camera、lighting、animation、rendering performanceの問題を、asset importの確認、最小sceneへの縮小、frame時間の測定、`View3D`の統計とQML Profilerで切り分け、原因と改善を根拠付きで示す。

## 前提条件
- Qt 6（QtQuick3D moduleが入ったbuild）で対象applicationと`qml` toolを実行できる。Qt 5.15のQt Quick 3D（Tech Preview、`import QtQuick3D 1.15`）は対象外とし、使っている場合はQt 6への移行を先に`migration/qt5-to-qt6.md`で扱う。
- `balsam`（Qt Quick 3Dのasset import tool）がhostにある。
- 手順6のQML Profilerには次の3つが要る。満たせない場合は手順6を「未判定」とする。
  - Qt自体が`QT_FEATURE_qml_debug`付きでbuildされている（`<Qtのinclude>/QtQml/qtqml-config.h`の`QT_FEATURE_qml_debug`が1）。組込み向けのQt buildではこのfeatureを外していることがあり、その場合はdebug serviceがcompileされない。`QT_QML_DEBUG`との違いは`GLOSSARY.md`にある。
  - applicationがQML debuggingを有効にしてbuildされている（`QT_QML_DEBUG`を定義する。CMakeなら`target_compile_definitions(<target> PRIVATE QT_QML_DEBUG)`、Qt 6.10以降は`set_target_properties(<target> PROPERTIES QT_ENABLE_QML_DEBUG ON)`も使える）。無効なbuildでは`-qmljsdebugger`引数は無視され、`QML Debugger: Ignoring "-qmljsdebugger=`が出る。
  - targetの`qmltooling/`に`libqmldbg_tcp.so`、`libqmldbg_profiler.so`、`libqmldbg_quickprofiler.so`、`libqmldbg_quick3dprofiler.so`がある。
  - hostの`qmlprofiler`かQt CreatorのQML Profilerをtargetのportへ接続できる（手順6のssh tunnel）。debug portはnetworkに開くので、製品buildに残さない。
- 手順5のframe時間には、`performance/measurement-harness.md`の実行手順1の計装（`perfTargetAnimation`、`--perf-run`）、実行手順2の`measure.sh`、実行手順3の`compare.py`を使う。計装を入れられない場合は採否を「未判定」とし、`renderStats`と段階logだけで分類する。
- 開発PCでの起動は`COMMON.md`の規則に従う。View3Dはsoftware adaptationでは描かれないので、手順3以降はtarget環境（または開発PCのGPU経路）で行う。
- desktopで再現する場合は`renderdoc`がある。無い場合は手順7を「未判定」とする。toolのflagは`--help`で確認する。
- 実機の電源断、reboot、入力の注入は操作ごとにuserの承認を得る。

## 入力
- 症状（modelが出ない、materialが黒い、textureが崩れる、影やlightが期待と違う、animationが動かない、frameが落ちる）と再現手順。
- Qt version（6.x minor）、`QSG_RHI_BACKEND`、GPU、asset形式（glTF 2.0、FBX、OBJ等）と元のDCC tool。
- 対象sceneのQMLとasset、期待する見た目（screenshotやreference画像）。

## 実行手順
code blockはすべて同じshellで実行し、`$EV`を引き継ぐ。`<app>`と`qml`の起動は`timeout`で止め、exit code（124は「timeoutまで生きていた」。busyboxでは143）とfail文言の有無を別々に記録する。

1. evidence directoryを初期化し、環境とbackendを記録する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/qt-quick-3d-investigation"; mkdir -p "$EV"
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」（qml、balsam、qmlprofiler）
   QSG_INFO=1 timeout 30s ./<app> > "$EV/qsg-info.log" 2>&1; echo "exit=$?" | tee "$EV/qsg-info.exit"
   grep -E '(Creating|Using) QRhi with backend|OpenGL VENDOR|Physical device|using this physical device|Failed to initialize graphics backend' "$EV/qsg-info.log" | tee "$EV/backend.txt"
   ```
   ```text
   # QSG_INFO=1 で qt.scenegraph.general と qt.rhi.general が有効になる。Qt 6.5〜6.10で文言とcategoryは同じ
   #   Creating QRhi with backend <name> for window ...（Qt 6.0〜6.4は Using QRhi with backend <name>）
   #   qt.rhi.general: OpenGL VENDOR: <v> RENDERER: <r> VERSION: <ver>
   #   qt.rhi.general: Physical device <n>: '<name>' ... / using this physical device
   ```
   `backend.txt`が0行なら、backendを特定できないので「未判定」とする。Qt Quick 3DはRHI backend上でのみ動くので、software adaptation（`GLOSSARY.md`）では`View3D`は描画されない。`QSG_RHI_BACKEND`をOpenGL/Vulkan/Metal/D3D11で切り替えて症状が変わるかを`environment.yaml`に書く。
2. assetのimport結果を確認する。
   ```bash
   set -o pipefail
   balsam -o "$EV/imported" <asset.gltf> 2>&1 | tee "$EV/balsam.log"
   ls -R "$EV/imported" | head -50 | tee "$EV/imported-files.txt"
   ```
   出力の`.qml`、`meshes/*.mesh`、texture fileの有無と、`balsam.log`のwarningを記録する。生成された`.qml`のmaterialのproperty（`baseColorMap`、`normalMap`、`metalness`、`roughness`）が元assetの意図と合うかを確認し、差を`$EV/asset-import.md`に書く。
   runtimeで読む構成（`QtQuick3D.AssetUtils`の`RuntimeLoader`）では、`status`が`RuntimeLoader.Error`のときの`errorString`を出力させて記録する。
3. 最小sceneを作り、段階的に要素を足す。
   ```bash
   set -o pipefail
   cat > "$EV/min3d.qml" <<'EOF'
   import QtQuick
   import QtQuick3D
   Window { visible: true; width: 640; height: 480
       View3D { id: view3d; anchors.fill: parent
           environment: SceneEnvironment { clearColor: "#303030"; backgroundMode: SceneEnvironment.Color }
           PerspectiveCamera { position: Qt.vector3d(0, 0, 400) }
           DirectionalLight { eulerRotation.x: -30 }
           Model { source: "#Cube"; materials: PrincipledMaterial { baseColor: "steelblue" } } } }
   EOF
   QSG_INFO=1 timeout 30s qml "$EV/min3d.qml" > "$EV/min3d.log" 2>&1; echo "exit=$?" | tee "$EV/min3d.exit"
   ```
   primitive（`#Cube`）→importしたmesh→元のmaterial→texture→light/shadow→animationの順に1要素ずつ置き換え、どの段階で症状が出るかを`$EV/reduction-steps.md`に表（段階、変更内容、再現する/しない、screenshot path）で書く。表示の確認はuserに依頼する。
4. material/lightingを`DebugSettings`で切り分ける（Qt 6.5以降）。
   ```qml
   environment: SceneEnvironment { debugSettings: DebugSettings { materialOverride: DebugSettings.Normals; wireframeEnabled: true } }
   ```
   `materialOverride`を`BaseColor`、`Roughness`、`Metalness`、`Normals`、`Tangents`、`AmbientOcclusion`の順に切り替え（6.5〜6.10で同じ値）、どのchannelで崩れるかを記録する。`Normals`で崩れればmeshのnormal/tangent、`BaseColor`で崩れればtextureかUV、`wireframeEnabled`でgeometryが欠けていればimportかLODの問題として絞る。
5. frame時間と`View3D`の統計を取る。計装、`measure.sh`、`compare.py`、run数（1段目は各10 run、差が小さければ30 run）は`performance/measurement-harness.md`の実行手順1〜3、5に従い、採否は同手順7の`frame headroom`の比較（frame間隔の非劣性とheadroomの減少）で決める。scene内の連続animation（例: `Model`の回転）に`objectName: "perfTargetAnimation"`を付け、`--perf-run`でそのanimationを一定時間（例: 10秒）動かして自分で終了させる。warm-upの扱いもharnessに従い、各runの初回cost（shader生成、pipeline作成）を含めて測る。Quick 3Dでは初回costが大きいので、その内訳は下の`renderStats`の`materialGenerationTime`と`pipelineCreationTime`で別に記録する。
   ```bash
   export EVIDENCE_ROOT PLAYBOOK_NAME=qt-quick-3d-investigation APP="<app>の絶対path"
   ls "$EV/measure.sh" "$EV/compare.py"   # 無ければperformance/measurement-harness.mdの実行手順2、3を、EVをこのdirectoryにして実行する
   [ -f "$EV/measurements.csv" ] || echo 'metric,unit,run,value,condition,stat,timestamp' > "$EV/measurements.csv"
   STAGE=<reduction-stepsの段階名>
   for i in 1 2 3; do "$EV/measure.sh" frame_time "$i" warmup; done
   for i in $(seq 1 10); do "$EV/measure.sh" frame_time "$i" "stage=$STAGE" || echo "stage=$STAGE run $i rc=$?" >> "$EV/run-failures.txt"; done
   ```
   分類には、同じ段階で`QSG_RENDER_TIMING`の段階logとGPU時間を1 runずつ取る。`sync=`に入る待ちと`QSG_NO_VSYNC`の意味は`performance/performance-investigation.md`の実行手順5に従う。GPU時間（`QSG_RHI_PROFILE=1`の`last retrieved GPU frame time was <F> ms`、Qt 6.6以降）はframeSwapped間隔とは別の指標である。vsync有効の環境ではframeSwapped間隔がrefresh間隔に張り付き、GPUの余裕を表さないので、GPU boundかどうかの分類にだけ使う。
   ```bash
   set -o pipefail
   timeout 60s env QSG_RENDER_TIMING=1 QSG_RHI_PROFILE=1 "$APP" --perf-run > "$EV/timing-$STAGE.log" 2>&1; echo "exit=$?" > "$EV/timing-$STAGE.exit"
   timeout 60s env QSG_RENDER_TIMING=1 QSG_NO_VSYNC=1 "$APP" --perf-run > "$EV/timing-$STAGE-novsync.log" 2>&1; echo "exit=$?" > "$EV/timing-$STAGE-novsync.exit"
   for f in timing-$STAGE timing-$STAGE-novsync; do
     grep -Eo 'sync=[0-9]+' "$EV/$f.log" | cut -d= -f2 | sort -n \
       | awk -v f="$f" '{a[NR]=$1} END{if (NR==0) {print f, "sync n=0 未判定"; exit} printf "%s sync n=%d p50=%s p95=%s\n", f, NR, a[int(NR*0.5+0.5)], a[int(NR*0.95+0.5)]}'
   done | tee "$EV/sync-vsync-compare-$STAGE.txt"
   grep -Eo 'GPU frame time was [0-9.]+' "$EV/timing-$STAGE.log" | awk '{print $5}' | sort -n \
     | awk '{a[NR]=$1} END{if (NR==0) {print "gpu n=0 未判定"; exit} printf "gpu_frame_ms n=%d p50=%s p95=%s\n", NR, a[int(NR*0.5+0.5)], a[int(NR*0.95+0.5)]}' | tee "$EV/gpu-$STAGE.txt"
   ```
   `gpu-$STAGE.txt`が`n=0`なら、そのversion（6.5にはこの文言が無い）かbackendではGPU時間を取れないので「GPU時間は未判定」と書く。`renderStats.frameTime`は直前1 frameの値で、`frameTimeChanged`等の通知は約200 msごとにしか出ず、`fps`と`maxFrameTime`は1秒ごとに更新されるので、全frameの分布にはならない。内訳は`renderStats`から取り、通知ごとに記録する。
   ```qml
   import QtQuick3D.Helpers
   DebugView { source: view3d; resourceDetailsVisible: true }
   Connections { target: view3d.renderStats
       function onFrameTimeChanged() { console.log("rs", Date.now(), view3d.renderStats.frameTime, view3d.renderStats.renderTime,
                                                   view3d.renderStats.syncTime, view3d.renderStats.maxFrameTime) } }
   ```
   この行は約5 Hzのsampleなので、`measurements.csv`にはstat `sample`として書き、p50/p95の算出には使わない。Qt 6.5以降では`renderStats.extendedDataCollectionEnabled: true`で`drawCallCount`、`drawVertexCount`、`imageDataSize`、`meshDataSize`、`pipelineCount`、`renderPassCount`、`materialGenerationTime`、`pipelineCreationTime`も取れる（6.5〜6.10で同じ名前）。`lastCompletedGpuTime`は6.6以降にある。Qt 5.15のQt Quick 3Dにはどれも無い。
   `DebugView`の表示はscreenshotとして保存する。eglfsのtargetでは測定用optionで`QQuickWindow::grabWindow()`の画像を`$EV`へ保存する。
6. QML ProfilerでQuick3Dのeventを取る。前提条件の3つを満たしている場合だけ実行する。
   ```bash
   set -o pipefail
   timeout 300s ./<app> -qmljsdebugger=port:3768,block > "$EV/qmlprofiler-app.log" 2>&1; echo "exit=$?" | tee "$EV/qmlprofiler-app.exit"
   ```
   targetで動かす場合は、target側で上のcommandを実行し、host側でportをssh tunnelで転送してから接続する。debug portをnetworkへ直接開かずに済む。
   ```bash
   set -o pipefail
   # host側。<target>はssh接続先
   ssh -N -L 3768:localhost:3768 <target> & SSHPID=$!
   timeout 120s qmlprofiler --attach localhost -p 3768 -o "$EV/profile.qtd" > "$EV/qmlprofiler-host.log" 2>&1; echo "exit=$?" | tee "$EV/qmlprofiler-host.exit"
   kill "$SSHPID"
   ```
   `qmlprofiler`のoptionは`qmlprofiler --help`で確認する（Qt 6.11.2で`-a, --attach <hostname>`、`-p, --port <port>`、`-o, --output <file>`）。`qmlprofiler`は対話式で、`r`で記録の開始と停止、`q`で終了する。
   `qmlprofiler-app.log`に`QML Debugger: Waiting for connection on port 3768...`が出ない場合は、QML debuggingが有効でないbuildなので「未判定」とする。Qt Creatorを使う場合は「Analyze > QML Profiler (Attach to Waiting Application)」でlocalhostの3768へ接続し、Quick3Dのcategory（frame、sync、render、mesh load、texture load）を有効にして30秒以上記録する。traceを`$EV/profile.qtd`で保存し、`materialGenerationTime`やmesh/texture loadがframe内で突出する箇所を`$EV/profile-notes.md`に書く。
7. GPU captureを取る（desktop再現時）。
   ```bash
   set -o pipefail
   QSG_RHI_BACKEND=vulkan timeout 120s renderdoccmd capture ./<app> > "$EV/renderdoc.log" 2>&1; echo "exit=$?" | tee "$EV/renderdoc.exit"
   ```
   出力先等のoptionは`renderdoccmd capture --help`で確認する。captureは自動では作られないので、起動したwindowにfocusを当ててF12（またはPrintScreen）を押す、`qrenderdoc`から起動中のprocessへ接続して「Trigger Capture」を押す、のいずれかで取る。`.rdc`が生成されなければ「未判定」とする。
   OpenGL backendでは`timeout 120s apitrace trace --api gl -o "$EV/app.trace" ./<app>`を使う。該当frameのdraw call数、各drawのtexture format/size、shaderを記録し、手順5の`drawCallCount`と一致するか確認する。
8. 性能問題の支配要因を絞る。`reduction-steps.md`の各段階で手順5の測定を行い、`run_over15`と`run_p95`が最も増える段階を特定する。
   - texture: `imageDataSize`と解像度、mipmapの有無、圧縮形式。
   - geometry: `drawVertexCount`、`drawCallCount`、instancingの有無。
   - lighting/shadow: light数、`castsShadow`、shadow map解像度。
   - AA: `SceneEnvironment.antialiasingMode`（`NoAA`/`SSAA`/`MSAA`/`ProgressiveAA`）と`antialiasingQuality`を変えて差を測る。
   - render mode: `View3D.renderMode`（`Offscreen`/`Underlay`/`Overlay`/`Inline`）で差を測る。
   改善候補は、改善前後を手順5の`measure.sh`で測り、`performance/measurement-harness.md`の実行手順6（当て方とbaselineの取り直し）と実行手順7（採否）に従って判定する。Quick 3Dの改善（shadow map解像度、AA、light数）はrender threadとGPUの負荷を減らすので、frame間隔が頭打ちでも`render_frame_ms`とGPU時間に出る。
   ```bash
   set -o pipefail
   python3 -I "$EV/compare.py" "$EV/measurements.csv" frame headroom "stage=<変更前>" "stage=<変更後>" --k <試行した変更の数> | tee -a "$EV/compare-<変更名>.txt"
   ```
   最後の行が`採用可`の変更だけを採用し、採用前に同手順8の副作用（AA、shadow、textureの変更は見た目が変わるのでscreenshotとdesignerの承認）を確かめる。試した変更の数を`decision-log.md`に書く。
9. Qt Quick 3D本体が疑わしい場合、同じ最小sceneを別のQt 6 minor versionで動かして差を記録し、`qtquick3d/src/runtimerender`のsourceと対象versionのchangelogで該当箇所を探す。
10. 修正または改善を適用し、手順3の最小sceneと製品sceneの両方で症状が消えること（userの目視確認）、手順5の測定で改善が採用基準を満たすことを記録する。

## 判定基準
- pass: 症状が再現する最小段階が`reduction-steps.md`で1つに特定され、原因の層（asset/import、material、texture、light、camera、animation、Qt Quick 3D本体、GPU/driver）が根拠付きで絞られ、修正後の最小sceneと製品sceneで症状が出ないことをuserが確認した。性能問題では改善前後の`frame_time`とheadroom（`render_frame_ms`、`gui_frame_ms`）が`performance/measurement-harness.md`のrun数以上`measurements.csv`にあり、`compare-*.txt`の最後の行が`採用可`である。
- fail: 最小sceneでも製品sceneでも再現条件を特定できない。改善が採用基準を満たさない。
- 未判定: frame時間も統計もprofilerも取れず、支配要因を数値で示せない。計装が入らず`measure.sh`がsample 0件を返す。
- 人が確認する3点:
  - `reduction-steps.md`の表で、症状が「再現する」に変わる段階が1つで、その段階のscreenshotで症状が見えるか。
  - `compare-*.txt`の最後の行が`採用可`で、`[frame非劣性]`が`悪化なし`か`改善`、`decision-log.md`に試した変更の数があるか。
  - （PMが確認できる点）要約1行目の修正前後の数値と測定回数が`compare-*.txt`と同じか。見た目が変わる変更に、`decision-log.md`でdesignerの承認（名前と日付）があるか。

## 証拠
- `<evidence-root>/qt-quick-3d-investigation/`（`$EV`）に保存する。
- `qsg-info.log`、`backend.txt`、`balsam.log`、`imported-files.txt`、`asset-import.md`、`min3d.qml`、`min3d.log`、`reduction-steps.md`、各段階のscreenshot、`DebugView`のscreenshot、`raw/`、`run-exit.txt`、`timing-*.log`、`sync-vsync-compare-*.txt`、`gpu-*.txt`、`compare-*.txt`、`profile-notes.md`と`profile.qtd`、RenderDoc capture。
- 必須の共通file: `environment.yaml`、`evidence.md`、`measurements.csv`（性能問題の場合、`COMMON.md`の7列）、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
判定に使う文言だけに行番号を付け、それ以外はtagとfile、関数名で示す。
- `QT_FEATURE_qml_debug`でdebug serviceをcompileするか、`QT_ENABLE_QML_DEBUG`: v6.10.2 qtdeclarative src/qml/CMakeLists.txt、src/qml/Qt6QmlProperties.cmake。"QML Debugger: Ignoring \"-qmljsdebugger=": v6.10.2 src/qml/debugger/qqmldebugconnector.cpp:81。"Waiting for connection on port": v6.10.2 src/plugins/qmltooling/qmldbg_tcp/qtcpserverconnection.cpp:125。
- Quick3D profiler plugin: v6.10.2 qtquick3d src/plugins/qmldbg_quick3dprofiler/（key `QQuick3DProfilerAdapter`）。
- `QSG_INFO`で`qt.rhi.general`が有効になる: qtbase src/gui/rhi/qrhi.cpp（v6.5.3〜v6.10.2）。
- "Creating QRhi with backend": qsgrhisupport.cpp v6.10.2とv6.9.3:1134、v6.8.3:1130、v6.5.3:1103。"OpenGL VENDOR": qrhigles2.cpp v6.10.2:839、v6.9.3:804、v6.8.3:780、v6.5.3:701。"Physical device"、"using this physical device": qrhivulkan.cpp v6.10.2:606、620、v6.9.3:566、580、v6.8.3:483、497、v6.5.3:371、385。
- `DebugSettings.materialOverride`の値: qtquick3d src/quick3d/qquick3ddebugsettings_p.hの`QQuick3DDebugSettings::QQuick3DMaterialOverrides`（v6.5.3〜v6.10.2で同じ値）。
- "last retrieved GPU frame time was": qtdeclarative src/quick/scenegraph/qsgthreadedrenderloop.cpp v6.10.2とv6.9.3:849、v6.8.3:832。v6.5.3には無い。
- `renderStats`の更新間隔（約200 msごとの通知、`fps`と`maxFrameTime`は1秒）: v6.10.2 qtquick3d src/quick3d/qquick3drenderstats.cpp `QQuick3DRenderStats::onFrameSwapped()`（`notifyInterval = 200.0f`）。extended dataのpropertyと`lastCompletedGpuTime`（\since 6.6）: qquick3drenderstats_p.h（v6.5.3〜v6.10.2）。
- `QQuickWindow::grabWindow()`: v6.10.2 qtdeclarative src/quick/items/qquickwindow.h。
- 計装、`measure.sh`、`compare.py`: `performance/measurement-harness.md`の「根拠（source位置）」。
## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 対象環境で実行できない、QML debugging有効buildの用意やprofiler接続の承認待ち、同じ手段で3回失敗した。
- escalation: driver固有のshader compile結果が原因と疑われvendor情報が必要。assetの修正にDCC tool側の作業が必要でdesigner判断が要る。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 3〜8時間（各10〜30 runの測定を含む）、人の指示と確認 1〜3時間、承認待ちの暦日 0〜2日（QML debugging有効buildとprofiler接続の承認）。sceneのassetと比べる段階の数で延びる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=3D表示の問題が直ったか（修正前後の数値）、2行目=原因の側（model・素材・照明の作り方／application／Qt Quick 3D／GPU driver）の見立てと確度、3行目=暫定策（素材や影の簡略化など）と見た目の変化、4行目=影響する画面と3D素材、見た目が変わる場合のdesignerの承認、5行目=残る改善の工数と暦日、6行目=risk上位3つ（副作用: memory、起動時間、見た目を含む）、7行目=採用するか戻すか、判断者と期限、8行目=担当と次の報告日。
- 最小scene（QMLとasset）と再現段階。
- frame時間の分布、`View3D`統計とprofileの要点。
- 原因と改善内容、改善前後のp50/p95と採用判定。

## 次のPlaybook
- backendを変えると症状が変わりdriverが疑わしい: `embedded/gpu-driver-investigation.md`へ。`qsg-info.log`と最小sceneを引き継ぐ。
- Vulkan backendでvalidation errorが出る: `graphics/vulkan-diagnosis.md`へ。最小sceneと`environment.yaml`を引き継ぐ。
- OpenGL backendでGL errorが出る: `graphics/opengl-diagnosis.md`へ。最小sceneとtraceを引き継ぐ。
- Qt Quick 3D本体の挙動が原因: `debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合は`debugging/investigate-qt-framework-bug.md`へ。このPlaybookでの条件は、custom material、custom effect、`QQuick3DGeometry`や`QQuick3DTextureData`のapplication実装を外し、Qt Quick 3D標準の型（`Model`の組込みmesh、`PrincipledMaterial`等）だけの最小sceneで再現すること、`architecture/review-qml-cpp-boundary.md`の該当stepを通したことである。version条件は、同じLTS系列の最新patch release（商用を含む）で再現すること。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。View3Dはsoftware adaptationでは描かれない。`reduction-steps.md`、最小scene、性能の場合は`QSG_NO_VSYNC=1`との比較とQML Profilerのtrace（`.qtd`）を引き継ぐ。添付logは`qt.scenegraph.general`、`qt.rhi.*`、`qt.qpa.*`に絞る。
- 2D側のQML/scene graphが支配要因: `performance/qml-performance.md`または`performance/rendering-performance.md`へ。`measurements.csv`と`profile.qtd`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
