# Qt描画性能を改善する

## 目的
frame timeの分布とGPU timeを測り、rendering costの支配要因をbatching、material change、texture churn、clip/layer/offscreen pass、shader、overdraw、render loop、vsync待ち、scene graph syncのいずれかに特定して改善する。scene graph sync boundの調査は、performance系Playbookのうちこの1本が担当する。CPU側（binding、JavaScript、delegate生成）は`performance/qml-performance.md`が担当し、どちらから始めるかは`performance/performance-investigation.md`の実行手順0（`QSG_INFO`、QML Profiler 1 run、`QSG_VISUALIZE` 1 run）の結果で決める。

## 前提条件
- 対象applicationをReleaseまたはRelWithDebInfoでbuildし、target環境で実行できる。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるstepは、採否に使う測定（実行手順2、8、9）、`QSG_RENDER_TIMING`と`QSG_RENDERER_DEBUG`の分類（実行手順3〜5）、`QSG_VISUALIZE`（実行手順4、6）、GPU time（実行手順7）である。offscreenとvncはsoftware adaptation（`GLOSSARY.md`）で描くので、開発PCでは手順と計装の動作確認だけを行う。用語（batch、atlas、offscreen pass、overdraw）は`GLOSSARY.md`の「Qt Quickの描画」を見る。
- `performance/measurement-harness.md`の実行手順1の計装と、実行手順2の`measure.sh`、実行手順3の`compare.py`を使える。使えない場合は`QSG_RENDER_TIMING`の段階logだけで分類し、採用判定を「未判定」とする。
- `QSG_RENDER_TIMING`と`QSG_RENDERER_DEBUG`の出力をstderrから取れる。これらの文言は形式が定められていないので分類の補助に限り、採否と支配要因の一次指標は`frameSwapped`間隔、QML Profilerのtrace、`QQuickGraphicsConfiguration::setTimestamps()`（Qt 6.6以降）で有効にしたGPU timeに置く。
- GPU timeはQt 6.6以降では`QSG_RHI_PROFILE=1`と`QSG_RENDER_TIMING=1`、またはapplicationで`QQuickGraphicsConfiguration::setTimestamps(true)`を設定して取る（実行手順7）。Qt 5.15、またはこの出力が無い場合は`apitrace`か`renderdoc`を使い、どちらも使えない場合はrender threadの`render=`と`swap=`から推定してGPU timeが直接測定でないことを報告に書く。
- 指標の定義は`performance/performance-investigation.md`の実行手順2、測定環境の固定、run数、採否の規則、所要時間の式は`performance/measurement-harness.md`に従う。採否はframe間隔（`run_over15`）の非劣性と、headroom（`render_frame_ms`、`gui_frame_ms`、`renderers_per_frame`）の減少の2本で決める。resolutionとbackendをbaselineと改善後で変えない。render loop比較（実行手順8）で2条件が加わることを見積もりに含める。

## 入力
- 症状が出る画面と操作手順。
- `performance/performance-investigation.md`または`performance/qml-performance.md`からの`measurements.csv`、`measure.sh`、`compare.py`、`qsg-timing-*.log`。
- Qt version、render loop、backend。versionごとの選択肢は次のとおり。

  | Qt version | render loop（`QSG_RENDER_LOOP`） | backend |
  |---|---|---|
  | Qt 5.15 | `threaded`、`basic`、`windows`（Windowsのみ） | 既定はOpenGL直接。`QSG_RHI=1`のときだけRHIを使い、`QSG_RHI_BACKEND`の`gl`/`gles2`/`opengl`、`d3d11`/`d3d`、`vulkan`、`metal`、`null`が有効。`QT_QUICK_BACKEND=software`でsoftware adaptation |
  | Qt 6（既定の選択） | OpenGL以外のbackendは`threaded`。OpenGLではplatformが`ThreadedOpenGL` capabilityを持てば`threaded`、無ければ`basic`。`null` backendは`basic`。`QML_BAD_GUI_RENDER_LOOP`で`basic`、`QML_FORCE_THREADED_RENDERER`で`threaded`、`QSG_RENDER_LOOP`はその後に評価されて優先する | 該当なし |
  | software adaptation（Qt 5.15、Qt 6） | `QSG_RENDER_LOOP=threaded`のときだけ`QSGSoftwareThreadedRenderLoop`、それ以外の値ではsoftwareの単一thread loop。`QSG_RENDER_LOOP=basic`はscene graphのbasic loopにならない。`QSG_INFO`の`threaded render loop`/`basic render loop`行は出ず、`QSG_RENDER_TIMING`も効かない（`QSGDefaultContext`だけがcategoryを有効にする） | `QT_QUICK_BACKEND=software`、またはoffscreen/vnc（`COMMON.md`） |
  | Qt 6 | `threaded`、`basic` | 常にRHI。`QSG_RHI_BACKEND`の`gl`/`gles2`/`opengl`、`d3d11`/`d3d`、`d3d12`、`vulkan`、`metal`、`null`（`d3d12`は6.6以降）。`QT_QUICK_BACKEND=software`でsoftware adaptation |

## 実行手順
1. render loopとbackendを固定して記録する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/rendering-performance"; mkdir -p "$EV"
   timeout 30s env QSG_INFO=1 "$APP" --perf-run > "$EV/qsg-info-full.log" 2>&1; echo "exit=$?" > "$EV/qsg-info.exit"
   grep -c '^READY' "$EV/qsg-info-full.log"                       # 0なら起動未確認
   grep -E 'qt\.(scenegraph|rhi)\.general' "$EV/qsg-info-full.log" > "$EV/qsg-info.log"
   # Qt 6.5以降: "Creating QRhi with backend"、Qt 6.0〜6.4: "Using QRhi with backend"。Qt 6ではqt.rhi.generalの"OpenGL VENDOR: %s RENDERER: %s VERSION: %s"（QSG_INFO=1でqt.rhi.generalも有効になる）
   # Qt 5.15: OpenGL直接では"GL_RENDERER:"、QSG_RHI=1では"Using QRhi with backend"
   grep -cE '(Creating|Using) QRhi with backend|GL_RENDERER:' "$EV/qsg-info.log"   # 0なら未判定
   ```
   `Creating QRhi with backend`の文言は6.5.3、6.8.3、6.9.3、6.10.2で同じである。Qt 6.0〜6.4は`Using QRhi with backend`を出す。測定中は`QSG_RENDER_LOOP`と、対応するversionでは`QSG_RHI_BACKEND`を明示設定して変動を防ぐ。各runの`qsg-info-full.log`で`threaded render loop`または`basic render loop`の行を確認し、どちらも無ければsoftware adaptationとして扱い、render loop、`QSG_RENDER_TIMING`、GPU timeの手順を「対象外」と記録する。
   ```bash
   grep -cE 'threaded render loop|basic render loop' "$EV/qsg-info-full.log"   # 0ならsoftware adaptation（または文言の変更）として扱う
   ```
2. frame time分布とheadroomを取る。1 runの定義、計装、`measure.sh`、run数、初回sampleの扱いは`performance/measurement-harness.md`の実行手順1、2、5に従い、`PLAYBOOK_NAME=rendering-performance`で`condition=baseline`を取る。`QSG_RENDER_TIMING`は分類用に別runで取る。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/rendering-performance"; mkdir -p "$EV"
   PI="$EVIDENCE_ROOT/performance-investigation"
   [ -f "$PI/measure.sh" ] && [ -f "$PI/compare.py" ] && cp "$PI/measure.sh" "$PI/compare.py" "$EV/"
   ls "$EV/measure.sh" "$EV/compare.py" || exit 1   # 無ければperformance/measurement-harness.mdの実行手順2、3で作る
   timeout 60s env QSG_RENDER_TIMING=1 "$APP" --perf-run 2> "$EV/qsg-timing-baseline.log"; echo "exit=$?" > "$EV/qsg-timing-baseline.exit"
   # Qt 6 "syncAndRender: frame rendered in %dms, sync=%d, render=%d, swap=%d"、Qt 5.15 "Frame rendered with 'threaded' renderloop in %dms, sync=..."
   grep -Eci '(frame rendered in|renderloop in:?) *[0-9]+ *ms' "$EV/qsg-timing-baseline.log"     # 0なら未判定
   ```
   `baseline-summary.txt`（`performance/measurement-harness.md`の実行手順5）の「1.5×refresh間隔を超えたframeの数」「`run_p95`」「max」「`render_frame_ms`と`gui_frame_ms`のp50」を`decision-log.md`へ書く。
3. 段階別の時間で支配要因を分ける。`qsg-timing-baseline.log`のrender thread側の`sync=`、`render=`、`swap=`、GUI thread側の`Frame prepared`行の`polish=`、`blockedForSync=`、`animations=`、`qt.scenegraph.time.renderer`の`preprocess=`、`updates=`、`rendering=`を読む。値は整数msである。
   - `rendering=`が大きい: draw call数、batch数、shader、overdraw。step 4へ。
   - `updates=`または`preprocess=`が大きい: node変更量、texture upload、layer再描画。step 5、6へ。
   - `swap=`が大きく`render=`が小さい: GPU処理待ちまたはvsync待ち。step 7、8へ。
   - render thread側の`sync=`、またはGUI thread側の`blockedForSync=`が大きい: この値には`beginFrame()`の待ちが入る（`performance/performance-investigation.md`の実行手順5）。値だけでsync boundと判定せず、同じ条件で`QSG_NO_VSYNC=1`のrunを取り、`sync=`のp50が縮むならvsync throttling（step 7、8へ）、縮まないならsync処理と判定する。分類の根拠3点（生の行、`sync-vsync-compare.txt`の2行、平易な説明）を同手順5のとおり`decision-log.md`に貼る。
     ```bash
     set -o pipefail
     timeout 60s env QSG_RENDER_TIMING=1 QSG_NO_VSYNC=1 "$APP" --perf-run 2> "$EV/qsg-timing-novsync.log"; echo "exit=$?" > "$EV/qsg-timing-novsync.exit"
     for f in qsg-timing-baseline qsg-timing-novsync; do
       grep -Eo 'sync=[0-9]+' "$EV/$f.log" | cut -d= -f2 | sort -n \
         | awk -v f="$f" '{a[NR]=$1} END{if (NR==0) {print f, "sync n=0 未判定"; exit} printf "%s sync n=%d p50=%s p95=%s\n", f, NR, a[int(NR*0.5+0.5)], a[int(NR*0.95+0.5)]}'
     done | tee "$EV/sync-vsync-compare.txt"
     ```
     縮まない場合はscene graphのsync処理と判定し、内訳をQML Profilerの「Scene Graph」行で確認する。`QQuickItem::updatePaintNode`の処理、1 frameで変更されるnode数、`QQuickWindow::beforeSynchronizing`/`afterSynchronizing`に接続したslotの処理を候補にする。render threadとGUI threadのstackを次で取り、`updatePaintNode`、`QSGNode`の生成、`QSGGeometry`の再確保がどこから呼ばれているかを`evidence.md`へ書く。
     ```bash
     # 起動を含めないため、READYの後にattachする（performance-investigation.mdの実行手順6と同じ形。OPSECは操作時間＋1秒）
     timeout 120s "$APP" --perf-run 2> "$EV/perf-sync-run.log" & TPID=$!
     for n in $(seq 1 150); do grep -q '^READY' "$EV/perf-sync-run.log" 2>/dev/null && break; sleep 0.2; done
     timeout 60s perf record --call-graph dwarf -o "$EV/perf-sync.data" -p "$(pgrep -P "$TPID")" -- sleep "${OPSEC:?}"; echo "exit=$?" > "$EV/perf-sync.exit"; wait "$TPID"
     perf report -i "$EV/perf-sync.data" --no-children -g none --sort comm,sym | grep -E 'updatePaintNode|QSGRenderThread|QSG' | head -40 > "$EV/perf-sync.txt"
     ```
     `QSG_VISUALIZE=changes`で毎frame点滅するnodeが、animationしていない要素なら、不要なbinding再評価がnode変更を起こしているので`performance/qml-performance.md`の実行手順3へ戻る。
4. batchとmaterial changeを数える。
   ```bash
   set -o pipefail
   # "Rendering:" に続く " -> Opaque: N nodes in M batches..." と " -> Alpha: ..."
   timeout 60s env QSG_RENDERER_DEBUG=render "$APP" --perf-run 2> "$EV/renderer-debug.log"; echo "exit=$?" > "$EV/renderer-debug.exit"
   # layer.enabled、ShaderEffectSource、MultiEffectの内部はそれぞれ別のrendererとして同じ行を出すので、rendererごとに分ける。
   # 各frameはlayerのrendererが先に描き、最後にwindow本体のrendererが描く。window本体はlogの最後のRenderer::render()のaddress
   awk '/Renderer::render\(\) QSGAbstractRenderer\(/ { match($0, /0x[0-9a-f]+/); cur = substr($0, RSTART, RLENGTH); if (!(cur in n)) nr++; n[cur]++; calls++; last = cur; next }
        / -> (Opaque|Alpha):/ && cur != "" { rec[++k] = cur " " ($2 == "Opaque:" ? "opaque" : "alpha") " " $6 }
        END { if (!calls) { print "Renderer::render() 0件: 未判定"; exit }
              printf "renderer数=%d render()呼び出し=%d window本体=%s(%d回) 1 frameあたりのrender()=%.2f\n", nr, calls, last, n[last], calls / n[last]
              for (i = 1; i <= k; i++) { split(rec[i], f, " "); if (f[1] == last) b[f[2] " " f[3]]++ }
              for (x in b) printf "window本体 %s batches: %d frame\n", x, b[x] }' "$EV/renderer-debug.log" | sort | tee "$EV/renderer-summary.txt"
   timeout 60s env QSG_VISUALIZE=batches "$APP" --perf-run --grab "$EV/visualize-batches.png"   # targetで実行。merged batchは単色、unmerged batchは斜線pattern
   ```
   `-> Opaque:`の件数が0なら文言が一致していないので未判定とし、対象versionの`qsgbatchrenderer.cpp`でgrepし直す。`QSG_VISUALIZE`はtargetで実行する。screenshotは、測定用optionに`--grab <path>`を足し、`op_end`の直前に`window->grabWindow().save(path)`で保存する（eglfsのtargetにはscreenshot toolが無いことが多いため）。開発PCで見る場合は`vncgl`がある環境に限る（`COMMON.md`）。`renderer-summary.txt`の「1 frameあたりのrender()」はoffscreen pass（`layer.enabled`、`ShaderEffectSource`、effect）の数を含むrendererの数であり、batch数とは独立の指標として`decision-log.md`に書く。1を大きく超えるなら、batch数より先にlayerとeffectを減らす候補を探す。documentationの目安「batchは10未満、そのうち少なくとも3〜4はopaque」は、window本体のrendererのbatch数にだけ当てる。layerを外すとそのItemがwindow本体のrendererへ移ってbatch数が増えることがあり、手元の例ではrendererが425個（1 frameあたり13.6回）から1個に減り、window本体のalpha batchは8〜9から24〜27に増えた。この場合はbatch数ではなく実行手順9のheadroomで採否を決める。採否に使う場合は`QSG_RENDERER_DEBUG=render`を付けたrunを`condition=rdebug-baseline`、`rdebug-after-<変更名>`として各5 run以上`measure.sh`で取り、`renderers_per_frame`を`compare.py`の単一指標の使い方（`--stage1`）で比べる（`performance/measurement-harness.md`の実行手順2の表）。`QSG_VISUALIZE=batches`では、色数よりも斜線（unmerged batch）の領域を別に記録する。unmerged batchは中のnodeごとにdraw callになるので、多数のnodeを含む斜線領域が性能に効く（documented）。batch数が多い原因候補は`clip: true`、頻繁な`z`変更、異なるmaterialの交互配置、`layer.enabled`、`ShaderEffect`、`mipmap: true`の`Image`（atlasに入らずbatchされない）、`QSGMaterial::RequiresFullMatrix`を立てたcustom material（全batchingを止める）である（いずれもdocumented）。Qt 5.15の`QtGraphicalEffects`（`DropShadow`、`FastBlur`、`Glow`）とQt 6の`Qt5Compat.GraphicalEffects`は、Itemごとにoffscreen passとshaderを足すので、`renderers_per_frame`とGPU timeが大きい画面では最初の候補にする。Qt 6.5以降は`QtQuick.Effects`の`MultiEffect`（shadow、blur、colorizationを1つのpassにまとめる）への置き換えを検討し、移行の判断は`migration/qt5-to-qt6.md`へ渡す。
5. geometryとtextureのuploadを確認する。
   ```bash
   # geometry: QSG_RENDERER_DEBUG=upload の "Uploading Opaque Batches:"、"already uploaded..."、"- uploading element:"
   timeout 60s env QSG_RENDERER_DEBUG=upload "$APP" --perf-run 2> "$EV/renderer-upload.log"
   awk '/Uploading Opaque Batches:/{f++} /- uploading element:/{e[f]++} END{for (i=1; i<=f; i++) print i, e[i]+0}' "$EV/renderer-upload.log" | tail -20
   # texture: QSG_RENDER_TIMINGで有効になるqt.scenegraph.time.texture
   #   Qt 6.10 "atlastexture upload enqueued in: %lldms (%dx%d)"。atlas外のtextureの行は無い
   #   Qt 5.15 OpenGL直接 "atlastexture uploaded in:"、"plain texture uploaded in:"。QSG_RHI=1 "atlastexture upload enqueued in:"
   grep -cE 'texture upload(ed)? (enqueued )?in' "$EV/qsg-timing-baseline.log"
   ```
   scroll中やanimation中に`- uploading element:`がframeごとに出続けるなら、geometryが毎frame再uploadされている。textureの行がframeごとに出続けるなら毎frame texture uploadが起きている。textureの候補は`Image`の`source`切り替え、`Canvas`の毎frame再描画、`layer.enabled`なItemのsize変化である。`Text`の毎frame内容変更は、まずglyph geometryの再生成（geometryのupload）として分類する。glyph cacheのtexture uploadは新しいglyphのときだけ起き、atlastextureのlogには出ない。Qt 6.10ではatlas外のtexture uploadがlogに出ないので、0件をchurn無しと判定せず、`QSG_VISUALIZE=changes`とstep 3の`updates=`で補う。どのtextureがatlasに入っているかは`QSG_ATLAS_OVERLAY=1`のscreenshotで確認する（atlas内のtextureが着色される）。atlasに入らない大きなtextureは、`QSG_INFO=1`の`rhi texture atlas dimensions:`（Qt 6、Qt 5.15の`QSG_RHI=1`）または`opengl texture atlas dimensions:`（Qt 5.15 OpenGL直接）を超えるものとして確認する。
6. clip、layer、offscreen passを可視化する。
   ```bash
   for v in clip overdraw changes; do   # targetで実行。screenshotは実行手順4と同じ--grab
     timeout 60s env QSG_VISUALIZE=$v "$APP" --perf-run --grab "$EV/visualize-$v.png"; echo "$v exit=$?" >> "$EV/visualize.exit"
   done
   ```
   `clip`で表示されるItemのうちscroll領域以外を外し、step 4のbatch数が減るか確認する。`overdraw`はscene全体を3Dで回転表示し、opaqueを緑、translucentを赤、viewportを青枠で描く表示で、画素ごとの描画回数は出ない（documented）。そのため定性的な確認（大きなtranslucent層、全面Rectangleの上の全面Image、viewport外のgeometry）に限る。定量の判断は、候補のItemを外した場合と外さない場合でstep 7のGPU timeを比べて行う。`changes`で毎frame点滅するnodeが、animationしていない要素なら不要なbinding再評価が原因であり、`performance/qml-performance.md`へ戻る。
7. GPU timeを測る。render threadの`render=`はCPU側のcommand発行時間であり、GPU実行時間ではない。Qt 6では最初に次を試す。
   ```bash
   # Qt 6.6以降。QSG_RHI_PROFILEでtimestampを有効にする（6.5.3はdebug markerだけでtimestampは無効）
   # "syncAndRender: last retrieved GPU frame time was %.4f ms"（6.5.3と5.15.19には無い）
   timeout 60s env QSG_RHI_PROFILE=1 QSG_RENDER_TIMING=1 "$APP" --perf-run 2> "$EV/gpu-timing.log"; echo "exit=$?" > "$EV/gpu-timing.exit"
   grep -o 'last retrieved GPU frame time was [0-9.]*' "$EV/gpu-timing.log" | awk '{print $NF}' | sort -n \
     | awk '{a[NR]=$1} END{if (NR==0) {print "n=0 未判定"; exit} printf "n=%d gpu_p50=%s gpu_p95=%s max=%s\n", NR, a[int(NR*0.5+0.5)], a[int(NR*0.95+0.5)], a[NR]}'
   ```
   この行は直前に取得できたframeのGPU時間であり、同じ行のframeの値ではない。driverがtimestamp queryに対応しない場合と、Qt 6.5以前では行が出ない（Qt 6.6以降）。この行の文言は形式が定められていないので、applicationで`QQuickGraphicsConfiguration::setTimestamps(true)`（\since 6.6）を設定し、`QQuickWindow::afterFrameEnd`などrender thread側の処理で`QRhiCommandBuffer::lastCompletedGpuTime()`を自分で読む計装を一次指標にしてよい。どちらで取ったかを`decision-log.md`に書く。0件の場合とQt 5.15では外部toolを使う。
   ```bash
   timeout 120s apitrace trace -o "$EV/app.trace" "$APP" --perf-run       # OpenGL/GLES。Vulkanではrenderdocを使う
   apitrace replay --pgpu "$EV/app.trace" > "$EV/gpu-time.txt"
   ```
   `--pgpu`の出力でcall単位のGPU時間（ns）を合計し、frame単位のGPU timeをstep 2のframe timeと比較する。GPU time > frame budget（60 Hzで16.7 ms）ならGPU bound。renderdocを使う場合は、`QSG_RHI_BACKEND`を固定したうえでframe captureし、Event Browserの「Duration」列を保存する。RenderDoc layerの登録はuserの承認を得てから行う。embedded GPUでいずれも使えない場合は、resolutionを半分にして`render=`と`swap=`の変化を見る（GPU boundなら大きく減る）。
8. render loopとvsyncの影響を分離する。各設定でstep 2と同じ`measure.sh`を`performance/measurement-harness.md`の実行手順5のrun数（1段目は各10 run）で実行し、`condition`を設定名にする。
   ```bash
   for i in $(seq 1 10); do QSG_RENDER_LOOP=basic "$EV/measure.sh" frame_time "$i" loop-basic; done          # Qt 5、Qt 6共通
   for i in $(seq 1 10); do QSG_RENDER_LOOP=threaded "$EV/measure.sh" frame_time "$i" loop-threaded; done
   python3 -I "$EV/compare.py" "$EV/measurements.csv" frame_time run_over15 loop-threaded loop-basic --stage1   # 未判定（差が小さい）なら各30 runへ増やす
   python3 -I "$EV/compare.py" "$EV/measurements.csv" frame_time run_p95 loop-threaded loop-basic --stage1      # 補助
   ```
   各runの前にstep 1と同じ`QSG_INFO=1`の確認で`basic render loop`/`threaded render loop`の行が設定どおりに出ることを確かめる。software adaptationで動いている場合はこの比較を行わない（表のsoftware adaptationの行）。`threaded`でGUI threadのblockingがframe dropを起こす場合、`basic`では悪化する。`basic`のほうが`採用可`（速い）と出るなら、driverまたはcompositorとの同期問題を疑い、`embedded/eglfs-debugging.md`または`embedded/wayland-debugging.md`を参照する。production設定を変える判断は`decision-log.md`に書く。
9. 改善を1つずつ適用し、採否を決める。当て方とbaselineの取り直しは`performance/measurement-harness.md`の実行手順6、判定は実行手順7の`python3 -I "$EV/compare.py" "$EV/measurements.csv" frame headroom <baseline名> after-<変更名> --k "$K"`で行い、frame間隔の非劣性とheadroom（`render_frame_ms`、`gui_frame_ms`）の減少の2本で決める。step 4の`renderers_per_frame`、batch数、step 7のGPU timeは`decision-log.md`に並べる。`採用可`の変更は、採用前に同手順8の3点を確かめる。layer、effect、`clip`、antialiasing、`mipmap`、`sourceSize`の変更は見た目が変わるので、変更前後のscreenshotとdesignerの承認を必ず`decision-log.md`に書き、texture cacheや`cacheBuffer`の変更は`pss`の`run_peak`を比べる。
10. hot pathがQt Quick scene graph内部（`QSGBatchRenderer::Renderer::`）にあり、application側で回避できない場合は、対象Qt versionのqtdeclarative/src/quick/scenegraph/coreapi/qsgbatchrenderer.cppを読み、file:lineを`evidence.md`へ書く。

## 判定基準
- pass: `measurements.csv`にbaselineとafterの`frame_time`（`run_over15`、`run_p95`）とheadroom（`render_frame_ms`、`gui_frame_ms`）が`performance/measurement-harness.md`のrun数以上あり、支配要因が実行手順3〜8のいずれかに`sync=`/`render=`/`swap=`、rendererの数、window本体のbatch数、upload件数、GPU timeの数値で結び付き、sync/vsyncの分類では根拠3点が`decision-log.md`にあり、採用した変更に`compare.txt`の`採用可`の行と副作用3点の記録がある。
- fail: 平均FPSだけで改善を判断した、frame間隔だけで採否を決めた、全rendererの`-> Opaque/Alpha`行をまとめた数でbatchingを判定した、またはresolutionやbackendがbaselineと異なる条件で比較した。
- 未判定: GPU timeを直接測れず、CPU bound / GPU boundを分けられない。その場合はresolution比較の結果を書き、GPU timeを「未検証」とする。render thread側の`QSG_RENDER_TIMING`行、`Renderer::render()`行、`-> Opaque:`行が0件の場合も、その分類を未判定とする。
- 人が確認する3点:
  - `compare.txt`: 採用した変更の最後の行が`採用可`で、`[frame非劣性]`の行が`悪化なし`か`改善`、`[headroom]`の行のどれかが`減少`、kが試した変更の数と一致する。
  - `sync-vsync-compare.txt`: `QSG_NO_VSYNC=1`で`sync=`のp50が縮んだかが、`decision-log.md`の分類（vsync throttling / sync処理）と合っている。
  - （PMが確認できる点）要約1行目の修正前後の数値と測定回数が`compare.txt`の`final`と`baseline`の値と同じで、見た目が変わる変更に`decision-log.md`でdesignerの承認（名前と日付）があるか。

## 証拠
- `<evidence-root>/rendering-performance/`に保存する。
- `environment.yaml`（必須）: Qt version、render loop、backend、resolution、GPU/driver、display refresh rate。
- `measurements.csv`（必須）: frame timeのraw sampleと`run_over15`、`run_p95`、`render_frame_ms`、`gui_frame_ms`、`renderers_per_frame`、GPU time、batch数。
- `evidence.md`（必須）: `qsg-info.log`、`qsg-timing-*.log`、`sync-vsync-compare.txt`、`renderer-debug.log`、`renderer-summary.txt`、`renderer-upload.log`、`gpu-timing.log`、`perf-sync.txt`、`QSG_VISUALIZE`のscreenshot、`app.trace`またはrenderdoc captureへのpath。
- `decision-log.md`（必須）: 支配要因と分類の根拠3点、1.5×refresh間隔の超過数とp95、rendererの数とwindow本体のbatch数、試した変更の数、比べたbaselineの名前、採用/却下した変更と`compare.txt`の出力、副作用3点とdesignerの承認。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Qt 6.11.2、vncgl）。
判定に使う文言だけに行番号を付け、それ以外はtagとfile、関数名で示す。
- render loopの選択: qtdeclarative src/quick/scenegraph/qsgrenderloop.cpp `QSGRenderLoop::instance()`（v5.15.19、v6.10.2）。文言"threaded render loop"、"basic render loop"は`performance/performance-investigation.md`の「根拠（source位置）」。software adaptationのloop: v6.10.2 src/quick/scenegraph/adaptations/software/qsgsoftwareadaptation.cpp。`QSG_RENDER_TIMING`のcategory: v6.10.2 qsgdefaultcontext.cpp。
- `QSG_RHI_BACKEND`: qsgrhisupport.cpp `QSGRhiSupport::applySettings()`（v5.15.19、v6.10.2）。`d3d12`はv6.5.3に無く、v6.6.3以降にある。
- backendの文言"Creating QRhi with backend": qsgrhisupport.cpp v6.5.3:1103、v6.8.3:1130、v6.9.3とv6.10.2:1134。"OpenGL VENDOR": qtbase src/gui/rhi/qrhigles2.cpp v6.5.3:701、v6.8.3:780、v6.9.3:804、v6.10.2:839、v5.15.19:428。v5.15.19の"GL_RENDERER:"はqsgdefaultcontext.cpp:169、"Using QRhi with backend"はqsgrhisupport.cpp:197。`QSG_INFO`でqt.rhi.generalも有効になる処理: qtbase src/gui/rhi/qrhi.cpp（v5.15.19、v6.10.2）。
- "frame rendered in"、"Frame prepared": `performance/performance-investigation.md`の「根拠（source位置）」。windows loop: v5.15.19 qsgwindowsrenderloop.cpp:530。
- "Renderer::render()"の行: src/quick/scenegraph/coreapi/qsgbatchrenderer.cpp `QSGBatchRenderer::Renderer::render()`、v5.15.19:4216、v6.5.3:3583、v6.8.3:3741、v6.9.3とv6.10.2:3736。"-> Opaque:": v5.15.19:3967、v6.10.2:3842。layerのrendererがwindow本体より先に出て各frameの最後がwindow本体であることと、renderer数425→1、window本体のalpha batch 8〜9→24〜27は、2026-10-14にQt 6.11.2のvncglで取った`QSG_RENDERER_DEBUG=render`のlogに上の集計を通して確認した。
- batchの目安、unmerged batch、`mipmap`、`RequiresFullMatrix`、overdraw、`QSG_ATLAS_OVERLAY`: src/quick/doc/src/concepts/visualcanvas/scenegraph.qdoc（v6.10.2、Rendererの節とPerformanceの節）。`QSG_ATLAS_OVERLAY`の読込み: v6.10.2 qsgrhiatlastexture.cpp、v5.15.19 qsgopenglatlastexture.cpp。
- upload: "Uploading Opaque Batches:" qsgbatchrenderer.cpp v5.15.19:4311、v6.10.2:3827。"already uploaded" v5.15.19:2143、v6.10.2:2089。"- uploading element:" v5.15.19:2032、v6.10.2:1977。texture: "atlastexture upload enqueued in:" v6.10.2 qsgrhiatlastexture.cpp:318、v5.15.19 qsgrhiatlastexture.cpp:377、"atlastexture uploaded in:" v5.15.19 qsgopenglatlastexture.cpp:502、"plain texture uploaded in:" v5.15.19 qsgplaintexture.cpp:256。"texture atlas dimensions": v6.10.2 qsgrhiatlastexture.cpp:54、v5.15.19 qsgrhiatlastexture.cpp:91、qsgopenglatlastexture.cpp:102。
- GPU time: `QSG_RHI_PROFILE`はsrc/quick/items/qquickgraphicsconfiguration.cpp（v6.6.3〜v6.10.2でtimestampを有効にし、v6.5.3はdebug markerだけ）。"last retrieved GPU frame time was": qsgthreadedrenderloop.cpp v6.6.3と6.7.3:831、v6.8.3:832、v6.9.3とv6.10.2:849、basic qsgrenderloop.cpp v6.6.3〜v6.9.3:752、v6.10.2:743。`QQuickGraphicsConfiguration::setTimestamps()`（\since 6.6）、`QQuickWindow::afterFrameEnd()`、`QRhiCommandBuffer::lastCompletedGpuTime()`、`QQuickWindow::grabWindow()`: v6.10.2のqquickgraphicsconfiguration.cpp、qquickwindow.h、qtbase src/gui/rhi/qrhi.h。
- `QtGraphicalEffects`: v5.15.19 qtgraphicaleffects module。`Qt5Compat.GraphicalEffects`: Qt 6のqt5compat module。`MultiEffect`: v6.5.3以降のqtdeclarative src/effects（`QtQuick.Effects`）。
- 外部tool: `apitrace trace -o`、`apitrace replay --pgpu`はapitraceのcli/cli_trace.cpp、cli/cli_retrace.cpp。RenderDoc Event Browserの`Duration`列はqrenderdoc/Windows/EventBrowser.cpp。

## 終了条件
- 完了: 判定基準のpassを満たし、production設定（render loop、backend）を変えた場合はその理由が`decision-log.md`にある。
- 中断: step 8で`basic`のほうが速く、driverやcompositorとの同期問題が疑われ、application側の変更がどれも`採用可`にならない。`embedded/*`の調査をuserへ提案して止める。
- escalation: GPU driverの挙動（shader compile時間、texture upload stall）が原因と推定されるが、vendor情報なしに検証できない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜12時間（render loop比較の2条件を含む）、人の指示と確認 1〜4時間、承認待ちの暦日 0〜3日（production設定の変更と見た目の変更の承認）。GPU timeの測定手段がdriverで使えるかどうかで大きく変わる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=目標（60 fps等）に達したか。`final`と`baseline`の比較の数値で書く、2行目=支配要因（GPU／描画のまとめ方（batching）／画面の同期（sync）／vsync待ち等）の見立てと確度、3行目=暫定策（設定変更で改善するか）、4行目=他の画面に効くか、見た目の変更があるか、designerの承認、5行目=残る改善の工数と暦日、6行目=risk上位3つ（副作用: memory、起動時間、見た目を含む）、7行目=採用するか戻すか、判断者と期限、8行目=担当と次の報告日。数値は`performance/measurement-harness.md`の実行手順6の`final`と`baseline`の比較から取る。p値は付録に回す。
- `COMMON.md`の報告8項目。
- 支配要因（batching / material change / texture churn / clip・layer / offscreen pass / overdraw / GPU bound / vsync / sync）と根拠。
- rendererの数、window本体のbatch数、upload件数、GPU timeのbefore/after。
- before/after表（run数、`run_over15`、`run_p95`のp50/p95、`render_frame_ms`と`gui_frame_ms`のp50、`compare.txt`の判定）。
- 修正したcomponentを使う画面の一覧（`performance/qml-performance.md`の実行手順10のcommand）。

## 次のPlaybook
- `changes`の可視化で不要なbinding再評価が見つかったら`performance/qml-performance.md`へ。screenshotと`qsg-timing-*.log`を渡す。
- driverまたはcompositorとの同期が疑われるなら`embedded/eglfs-debugging.md`、`embedded/wayland-debugging.md`、`embedded/gpu-driver-investigation.md`へ。`qsg-info.log`、render loop比較の数値を渡す。
- backend固有（OpenGL/Vulkan）の問題なら`graphics/opengl-diagnosis.md`または`graphics/vulkan-diagnosis.md`へ。`gpu-timing.log`、`app.trace`またはrenderdoc captureを渡す。
- scene graph内部のbugが疑われる: `debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合は`debugging/investigate-qt-framework-bug.md`へ。このPlaybookでの条件は、application提供のnode、material、shader、render nodeを外しQt標準のItemだけの固定内容のsceneで再現すること、`architecture/review-qml-cpp-boundary.md`の該当stepを通したことである。version条件は、同じLTS系列の最新patch release（商用を含む）で再現すること。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。`QSG_NO_VSYNC=1`との比較（`sync-vsync-compare.txt`）、QML Profilerのtrace（`.qtd`）、比較した2つのQt versionとbackend、該当sourceのfile:lineを渡す。添付logは`qt.scenegraph.general`、`qt.rhi.*`、`qt.qpa.*`（platform依存の場合）、`qt.scenegraph.time.renderloop`に絞り、`renderer-debug.log`は全dumpでなく「batch数N、うちopaque M」の要約にする。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
