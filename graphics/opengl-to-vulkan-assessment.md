# OpenGLからVulkanへの移行を評価する

## 目的
現在のOpenGL使用箇所、性能問題、platform/driver制約を実codeと測定から棚卸しし、同一sceneでのbackend比較とprototypeの結果を根拠に、全面移行、部分移行、現状維持のいずれを推奨するかを決める。

## 前提条件
- 対象repositoryのsourceを読め、対象環境でQt 6 applicationを`QSG_RHI_BACKEND=opengl`と`vulkan`の両方で起動できる。Qt 5.15のapplicationは、Qt QuickのRHI経路が`QSG_RHI=1`の試験的機能で、QRhiも公開APIでないので、先に`migration/qt5-to-qt6.md`の計画を前提に評価する。
- 代表platformごとに`vulkaninfo`を実行できる。実行できないplatformは対応表で「未判定」とする。
- 測定に使う実機でCPU governorとthermal状態を記録できる。governorの固定はroot権限でのsysfs書込みなので、userの承認を得てから行い、固定できない場合はその旨を`measurements.csv`のconditionに書く。
- 手順4のframe時間には、`performance/measurement-harness.md`の実行手順1の計装（`perfTargetAnimation`、`--perf-run`）、実行手順2の`measure.sh`、実行手順3の`compare.py`を使う。計装を入れられない場合は手順4の採否を「未判定」とする。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるstepは3と4である。
- 実機の電源断、reboot、入力の注入は操作ごとにuserの承認を得る。

## 入力
- 移行を検討する動機（性能、driver問題、platform要件、将来のAPI対応）。
- 対象platform一覧（OS、GPU、driver、QPA）と製品のrelease計画。
- `graphics/opengl-diagnosis.md`や`embedded/gpu-driver-investigation.md`で得たdriver問題の一覧（あれば）。

## 実行手順
code blockはすべて同じshellで実行し、`$EV`を引き継ぐ。`<app>`の起動は`timeout`で止める。

1. evidence directoryを初期化し、OpenGL使用箇所を棚卸しして`$EV/gl-usage-inventory.md`に表（分類、file、行数、備考）で書く。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/opengl-to-vulkan-assessment"; mkdir -p "$EV"
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」（qml、qsb）
   # count <出力file> <正常とみなす最大exit> <command...>: 件数を出し、検索自体のerror（grepは2以上、findは1以上）を0件と区別する
   count() { out=$1; okmax=$2; shift 2; "$@" | tee "$EV/$out" | wc -l; rc=${PIPESTATUS[0]}; [ "$rc" -le "$okmax" ] || echo "$out: 検索error exit=$rc（0件ではなく未判定として扱う）"; }
   count grep-qopengl.txt 1 grep -rn -E 'QOpenGL(Widget|Window|Context|ShaderProgram|Texture|FramebufferObject|Functions|ExtraFunctions|Buffer|VertexArrayObject)' --include='*.cpp' --include='*.h' <src>
   count grep-quick-custom.txt 1 grep -rn -E 'QQuickFramebufferObject|QSGRenderNode|beforeRendering|afterRendering|beforeRenderPassRecording|QSGMaterialShader' --include='*.cpp' --include='*.h' <src>
   count grep-shadereffect.txt 1 grep -rn -E 'ShaderEffect|fragmentShader|vertexShader' --include='*.qml' <src>
   count shader-files.txt 0 find <src> -name '*.vert' -o -name '*.frag' -o -name '*.glsl' -o -name '*.qsb'
   count grep-glcalls.txt 1 grep -rn -E '\bgl[A-Z][A-Za-z]+\(' --include='*.cpp' <src>
   ```
   分類は次の5つにする。（a）Qt Quick sceneのみでcustom GLが無い、（b）Qt Quick内のcustom描画（`QSGRenderNode`、`beforeRendering`、`QQuickFramebufferObject`）、（c）`QOpenGLWidget`/`QOpenGLWindow`、（d）shader file、（e）第三者libraryのGL依存。
   （a）はbackend切り替えだけで移行できる。（b）（c）はQRhi（`QSGRenderNode`、Qt 6.7以降の`QQuickRhiItem`/`QRhiWidget`）かVulkan直書きへの書き換えが要る。（d）は`qsb`での変換、（e）はlibrary側の対応確認が要る。全件0のときは`<src>`の指定違いを疑い、`find <src> -name '*.cpp' | wc -l`で対象fileの存在を確認してから「GL使用なし」と書く。
2. 解決したい問題を測定可能な形で定義し、`decision-log.md`に書く。例: 「platform Xでframe time p95を16.7 ms以下にする」「driver Yの`VUID`/GL error問題を回避する」「startup時のshader compileをNms減らす」。測定できない動機は「根拠なし」として扱う。
3. platform/driver対応表を作る。platformごとに次を実行し、`$EV/platform-matrix.csv`（列: `platform,gpu,driver_version,vulkan_api,qpa,wsi_extension,rhi_vulkan_ok,validation_errors,notes`）へ書く。
   ```bash
   set -o pipefail
   P=<platform>
   vulkaninfo --summary 2>&1 | tee "$EV/vulkaninfo-$P.txt" | grep -E 'apiVersion|driverVersion|deviceName|driverName'
   vulkaninfo 2>/dev/null | grep -oE 'VK_KHR_(wayland_surface|xcb_surface|xlib_surface|display)\b' | sort -u | tee "$EV/wsi-$P.txt"
   QSG_RHI_BACKEND=vulkan QSG_RHI_DEBUG_LAYER=1 QSG_INFO=1 timeout 30s qml "$EV/min.qml" > "$EV/rhi-vulkan-$P.log" 2>&1; echo "exit=$?" | tee "$EV/rhi-vulkan-$P.exit"
   grep -E '(Creating|Using) QRhi with backend|Physical device|using this physical device|Failed to initialize graphics backend' "$EV/rhi-vulkan-$P.log" | tee "$EV/rhi-vulkan-$P-backend.txt"
   grep -c 'VUID-' "$EV/rhi-vulkan-$P.log" | tee "$EV/rhi-vulkan-$P-vuid.txt"
   ```
   `$EV/min.qml`は`embedded/bring-up-new-board.md`手順10の`min.qml`と同じ内容で作る。判定に使う行は次のとおり。
   ```text
   # Qt 6.5〜6.10（文言は同じ）:
   #   qt.scenegraph.general: Creating QRhi with backend Vulkan for window ...
   #   qt.rhi.general: Physical device <n>: '<name>' ... / using this physical device
   #   fail: Failed to initialize graphics backend for Vulkan.
   # Qt 6.0〜6.4: Using QRhi with backend Vulkan
   # Qt 5.15 + QSG_RHI=1: Using QRhi with backend Vulkan
   ```
   `rhi_vulkan_ok`は、`rhi-vulkan-$P-backend.txt`にVulkan生成行（Qt 6.5以降は`Creating QRhi with backend Vulkan`、Qt 6.0〜6.4とQt 5.15 + `QSG_RHI=1`は`Using QRhi with backend Vulkan`）と`using this physical device`があり、exitが124（busyboxでは143）で、userが矩形を確認した場合に`yes`とする。`Failed to initialize graphics backend for Vulkan.`が出た場合は`no`、backend行が0行の場合は「未判定」とする。validation layerが無いplatformは`validation_errors`を「未判定」にし、0件を「error無し」と書かない。
   `wsi_extension`は、QPAに対応するWSI拡張（wayland→`VK_KHR_wayland_surface`、xcb→`VK_KHR_xcb_surface`、compositor無し→`VK_KHR_display`）の有無を書く。`VK_KHR_display_surface`という拡張は無い。Qt 6.5〜6.10のeglfsには`createPlatformVulkanInstance`が無く、eglfs上でVulkan backendは使えない。compositorの無いembedded boardでは`QT_QPA_PLATFORM=vkkhrdisplay`で同じcommandを実行し、その結果で`rhi_vulkan_ok`を決める。Qt 5.15には`vkkhrdisplay`が無い。
   embedded Linuxでは、Yocto側の`DISTRO_FEATURES`に`vulkan`があり`bitbake -e qtbase | grep ^PACKAGECONFIG=`に`vulkan`が含まれるかも`notes`へ書く。
4. 同一sceneでbackendを比較する。計装、`measure.sh`、`compare.py`、run数（1段目は各10 run、差が小さければ30 run）、warm-upの扱いは`performance/measurement-harness.md`の実行手順1〜3、5に従う。frame間隔の一次指標は`frame_time`の`run_over15`、補助は`run_p95`である。
   vsyncが有効だと、両backendともframeSwapped間隔がrefresh間隔に張り付き、差が出ないことがある。そのため`measure.sh`が同じrunで書くheadroom（render threadのCPU時間`render_frame_ms`、`QSG_RENDER_TIMING=1`を付けたrunの`qsg_render_ms`）と、GPU時間（`QSG_RHI_PROFILE=1`のtimestamp、Qt 6.6以降）を比べる。これらはvsyncに張り付いた状態でも残る余裕を表す。log出力のcostは両backendに同じだけ乗る。`sync=`と`render=`に入る待ちは`performance/performance-investigation.md`の実行手順5に従い、backend間で`sync=`が違う場合は同じ条件で`QSG_NO_VSYNC=1`のrunも取る。
   ```bash
   set -o pipefail
   cat /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor 2>&1 | sort | uniq -c | tee "$EV/governor.txt"
   export EVIDENCE_ROOT PLAYBOOK_NAME=opengl-to-vulkan-assessment APP="<app>の絶対path"
   ls "$EV/measure.sh" "$EV/compare.py"   # 無ければperformance/measurement-harness.mdの実行手順2、3を、EVをこのdirectoryにして実行する
   [ -f "$EV/measurements.csv" ] || echo 'metric,unit,run,value,condition,stat,timestamp' > "$EV/measurements.csv"
   for b in opengl vulkan; do
     for i in 1 2 3; do QSG_RHI_BACKEND=$b QSG_INFO=1 QSG_RENDER_TIMING=1 QSG_RHI_PROFILE=1 "$EV/measure.sh" frame_time "$i" "warmup-$b"; done
     for i in $(seq 1 10); do QSG_RHI_BACKEND=$b QSG_INFO=1 QSG_RENDER_TIMING=1 QSG_RHI_PROFILE=1 "$EV/measure.sh" frame_time "$i" "rhi-$b" || echo "rhi-$b run $i rc=$?" >> "$EV/run-failures.txt"; done
   done
   # 各runのlogが意図したbackendか確認する（QRhi::backendName()は"OpenGL"/"Vulkan"）
   for b in opengl vulkan; do n=$([ $b = opengl ] && echo OpenGL || echo Vulkan)
     grep -LE "(Creating|Using) QRhi with backend $n" "$EV"/raw/frame_time-rhi-$b-*.log | sed "s/^/backend不一致: /"; done | tee "$EV/backend-mismatch.txt"
   # GPU時間のp50をmeasurements.csvへ（render_frame_msとqsg_render_msはmeasure.shが書く）
   for b in opengl vulkan; do for f in "$EV"/raw/frame_time-rhi-$b-*.log; do
     r=${f##*-}; r=${r%.log}; ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
     grep -Eo 'GPU frame time was [0-9.]+' "$f" | awk '{print $5}' | sort -n | awk -v r="$r" -v c="rhi-$b" -v ts="$ts" '{a[NR]=$1} END{if(NR) printf "gpu_frame_ms,ms,%s,%s,%s,run_p50,%s\n", r, a[int(NR*0.5+0.5)], c, ts}'
   done; done >> "$EV/measurements.csv"
   ```
   `backend-mismatch.txt`に出たrunは除外ではなく未判定として`decision-log.md`に記録する。条件は、同じbuild、同じscene、同じ操作（`perfTargetAnimation`の連続animation）、各backend同じrun数とする。vsyncの扱いを`decision-log.md`と`environment.yaml`に書く。vsyncを外して比較する場合は`QSG_NO_VSYNC=1`を付け、`QSG_INFO=1`のlogに`Swap interval is 0, attempting to disable vsync when presenting.`が出ることを確認する。driverがvsync無効を無視する場合は`vsync=on`として記録する。
   `gpu_frame_ms`の行が0件なら、そのbackend/driver（Qt 6.5にはこの文言が無い）ではtimestampを取れないので「GPU時間は未判定、CPU側のみ」と明記する。RenderDocやvendor profilerの結果は補助として添える。
   比較は指標ごとに`compare.py`で行う。`compare.py`の出力の`採用可`は「Vulkan（after）の方が小さい」、`悪化`は「Vulkanの方が大きい」、`採用不可`は「差なし」と読み替える。
   ```bash
   set -o pipefail
   for ms in "frame_time run_over15" "frame_time run_p95" "render_frame_ms run_mean" "qsg_render_ms run_mean" "gpu_frame_ms run_p50"; do
     set -- $ms; python3 -I "$EV/compare.py" "$EV/measurements.csv" "$1" "$2" rhi-opengl rhi-vulkan --k 5 --stage1 | sed "s/^/$1 $2: /"
   done | tee "$EV/compare-backends.txt"
   ```
   `--k 5`は、同じbaseline（`rhi-opengl`）に対して試した変更の数（Vulkan backendへの切り替えの1つ）× 同じ変更で採否の根拠にする指標の数（5）で、`compare.py`はαを0.05/5にする。`未判定`（差が小さい）の指標があれば、各backend 30 runまで追加して比べ直す。
5. QRhi経由とVulkan直書きの差を評価し、`decision-log.md`に表で書く。
   - QRhi: OpenGL/Vulkan/Metal/D3D11の全backendで同じcodeが動き、shaderは`qsb`の1 sourceで済む。Qt 6.6以降は`#include <rhi/qrhi.h>`で使い、CMakeでは`Qt::GuiPrivate`にlinkする。sourceとbinaryの互換性保証は無く、開発に使ったQt versionでだけ動作が保証され、source非互換の変更はminor release（6.7、6.8等）で入りうる。6.5の`qtbase/src/gui/rhi/`には`qrhi_p.h`しか無く、`#include <QtGui/private/qrhi_p.h>`で使う。Qt Quickとの統合は`QSGRenderNode`（6.5〜6.10）と`QQuickRhiItem`（6.7以降）が用意されている。
   - Vulkan直書き: `QVulkanWindow`または`QQuickWindow::setGraphicsDevice(QQuickGraphicsDevice::fromDeviceObjects(...))`でQtと共存し、multi-queue、外部engineとの明示的sync、特定extensionなどQRhiが露出しない機能を使える。platformごとにVulkan専用codeを持ち、Metal/D3D platformでは別実装が要る。
   直書きを選ぶ根拠は、QRhiで実現できない機能名を列挙できる場合に限る。QRhiを選ぶ場合は、Qt version更新のたびにQRhi利用codeの修正が要りうることを`cost-risk.md`に書く。
6. 代表pathを1つ選びprototypeする。手順1で最も行数が多い（b）または（c）のpathを`consulting/feasibility-poc.md`の手順でQRhiへ書き換え、同じ測定計画（手順4）でOpenGL実装と比較する。prototypeのcommit、build手順、測定値を`$EV/prototype/`以下に保存する。shaderは`qsb --glsl "100 es,120,150" --hlsl 50 --msl 12 -o <name>.qsb <name>`で変換し、変換できなかったshaderの一覧を`$EV/shader-conversion.md`に書く。
7. cost/riskを見積もる。`gl-usage-inventory.md`の行数、shader本数、`platform-matrix.csv`で`rhi_vulkan_ok=no`または`validation_errors>0`のplatform数、第三者libraryの対応状況、testの有無を入力にして`consulting/estimate-qt-work.md`で見積もり、結果を`$EV/cost-risk.md`に書く。
8. 推奨方針を決める。選択肢は次の4つとする。
   - A: 現状維持（OpenGL）。
   - B: Qt Quickのbackend切り替えのみ（`QSG_RHI_BACKEND=vulkan`または`QQuickWindow::setGraphicsApi(QSGRendererInterface::Vulkan)`）とcustom描画のQRhi化。
   - C: 一部pathのみVulkan直書き。
   - D: 全面Vulkan直書き。
   各選択肢に、手順4の`compare-backends.txt`、`platform-matrix.csv`の対応状況、driver問題一覧、`cost-risk.md`の工数を添えて`$EV/recommendation.md`に書く。全指標が「差なし」（`採用不可`）でdriver問題も無い場合はAを推奨し、Vulkanを推奨する場合は根拠となる`compare-backends.txt`の行とmatrix行を指す。

## 判定基準
- pass: `gl-usage-inventory.md`、`platform-matrix.csv`、`measurements.csv`（両backend同じrun数、7列）、`compare-backends.txt`、prototypeの測定、`cost-risk.md`、`recommendation.md`がそろい、推奨方針の各根拠が証拠fileの行を指している。frame時間の差は`compare-backends.txt`の`frame_time run_over15`の行で判断し、`render_frame_ms`、`qsg_render_ms`、`gpu_frame_ms`は余裕（headroom）の説明に使い、frame間隔が両backendで頭打ちのときは、これらの差で推奨を書く。
- fail: backend比較の測定ができず、推奨が測定なしの判断になっている。
- 未判定: 対象platformの半数以上で`vulkaninfo`またはVulkan起動が「未判定」で、対応表が埋まらない。`compare.py`が、指標の行が無い（`n=0`）ため未判定を返す。計装を入れられず`measure.sh`がsample 0件を返す。
- 人が確認する3点:
  - `platform-matrix.csv`の`rhi_vulkan_ok`が`yes`の行に、`rhi-vulkan-<platform>-backend.txt`のVulkan生成行と`using this physical device`があるか。
  - `compare-backends.txt`の`frame_time run_over15`の行の判定（`採用可`=Vulkanが良い、`採用不可`=差なし）と、`backend-mismatch.txt`が空か。
  - （PMが確認できる点）`recommendation.md`の推奨が要約1行目と同じで、各案の工数と暦日が`cost-risk.md`の値と一致し、`platform-matrix.csv`で試していない機器の数が要約2行目に書かれているか。

## 証拠
- `<evidence-root>/opengl-to-vulkan-assessment/`（`$EV`）に保存する。
- `gl-usage-inventory.md`、`grep-*.txt`、`shader-files.txt`、`platform-matrix.csv`、`vulkaninfo-<platform>.txt`、`wsi-<platform>.txt`、`rhi-vulkan-<platform>.log`、`governor.txt`、`raw/`（`frame_time-rhi-<backend>-<run>.log`）、`run-exit.txt`、`backend-mismatch.txt`、`measure.sh`、`compare.py`、`compare-backends.txt`、`prototype/`、`shader-conversion.md`、`cost-risk.md`、`recommendation.md`。
- 必須の共通file: `environment.yaml`（platformごとのGPU/driver/Qt version）、`evidence.md`、`measurements.csv`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
判定に使う文言だけに行番号を付け、それ以外はtagとfile、関数名で示す。
- `QQuickRhiItem`/`QRhiWidget`の`\since 6.7`: v6.10.2 qtdeclarative src/quick/items/qquickrhiitem.cpp、qtbase src/widgets/kernel/qrhiwidget.cppのdocumentation。v6.5.3には`qquickrhiitem.h`が無く、v6.8.3以降にある。
- "Creating QRhi with backend": qsgrhisupport.cpp v6.10.2とv6.9.3:1134、v6.8.3:1130、v6.5.3:1103。backend名は`QRhi::backendName()`（v6.10.2 qtbase src/gui/rhi/qrhi.cpp、"Vulkan"、"OpenGL"）。"Physical device"、"using this physical device": qrhivulkan.cpp v6.10.2:606、620、v6.9.3:566、580、v6.8.3:483、497、v6.5.3:371、385。"Failed to initialize graphics backend for Vulkan.": qquickwindow.cpp v6.10.2:2004、v6.9.3:1961、v6.8.3:1941、v6.5.3:1830。v5.15.19 + `QSG_RHI=1`の"Using QRhi with backend": qsgrhisupport.cpp:197。
- eglfsに`createPlatformVulkanInstance`が無い: v6.5.3、v6.8.3、v6.9.3、v6.10.2では`qtbase/src/plugins/platforms/`のcocoa、android、vkkhrdisplay、wayland、xcb、windowsにだけある。
- "frame rendered in"（`render=`）と"last retrieved GPU frame time was": qsgthreadedrenderloop.cpp v6.10.2:841、849、basic qsgrenderloop.cpp v6.10.2:734、743。GPU時間の行はv6.9.3:849、752、v6.8.3:832、752、v6.6.3:831、752にあり、v6.5.3には無い。
- `QQuickGraphicsConfiguration::setTimestamps()`（\since 6.6）、`QRhiCommandBuffer::lastCompletedGpuTime()`: v6.10.2 qtdeclarative src/quick/items/qquickgraphicsconfiguration.cpp、qtbase src/gui/rhi/qrhi.h。
- `QSG_NO_VSYNC`: v6.10.2 qsgdefaultcontext.cpp `QSGDefaultContext::defaultSurfaceFormat()`。"Swap interval is 0, attempting to disable vsync when presenting.": v6.10.2 qsgrenderloop.cpp:527、qsgthreadedrenderloop.cpp:944。
- QRhiの互換性の約束と`\inheaderfile rhi/qrhi.h`: v6.10.2 qtbase src/gui/rhi/qrhi.cppの`QRhi`のclass documentation（v6.8.3以降に`\inheaderfile`）。
- 計装、`measure.sh`、`compare.py`、headroom指標: `performance/measurement-harness.md`の「根拠（source位置）」。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 対象platformへアクセスできない、prototypeのbuild環境が無い、governor固定の承認待ち、測定条件を固定できず同じ条件の30 runを3回取り直しても`compare.py`の結論が揃わない。
- escalation: 複数の選択肢に大きなtrade-offが残り、製品のrelease計画やvendor driverのroadmapに依存する。第三者libraryのVulkan対応がlicenseや契約に関わる。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 6〜16時間（prototypeのbuildと、backendごと各10〜30 runの測定を含む）、人の指示と確認 2〜4時間、承認待ちの暦日 2〜5日（対象platformの手配とgovernor固定の承認）。測定する対象platformの数に比例して延びる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=推奨（全面移行／部分移行／現状維持）と確度、2行目=この評価が証明しないこと（試していない画面と機器）、3行目=本番との環境差（試した機器とdriver versionが量産機と同じか）、4行目=影響する製品と機器、量産imageのdriver更新の要否、5行目=移行の工数と暦日、外部費用の要否、6行目=risk上位3つ（driverの品質、性能、保守の負担）、7行目=移行するか、判断者と期限、8行目=担当と次の報告日。
- migration cost/risk（`cost-risk.md`）。
- prototype結果（測定値とcommit）。
- 推奨方針（`recommendation.md`）と、却下した選択肢の根拠。

## 次のPlaybook
- Vulkan起動時にvalidation errorや初期化失敗がある: `graphics/vulkan-diagnosis.md`へ。`rhi-vulkan-<platform>.log`と`platform-matrix.csv`を引き継ぐ。
- OpenGL側の問題を先に解決すべきと判断: `graphics/opengl-diagnosis.md`へ。`gl-usage-inventory.md`を引き継ぐ。
- 特定platformのdriverが支配要因: `embedded/gpu-driver-investigation.md`へ。`platform-matrix.csv`と`vulkaninfo-<platform>.txt`を引き継ぐ。
- Qt 5.15のapplicationで移行を進める: `migration/qt5-to-qt6.md`へ。`gl-usage-inventory.md`を引き継ぐ。
- 推奨方針の工数を詰める: `consulting/estimate-qt-work.md`へ。`cost-risk.md`と`recommendation.md`を引き継ぐ。
- prototypeを本格実装へ進める: `consulting/feasibility-poc.md`へ。`prototype/`と`measurements.csv`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
