# Qt Multimedia / GStreamerをdebugする

## 目的
playback、capture、latency、zero-copy、format、plugin問題を、Qt Multimedia backend、GStreamer plugin/caps、hardware codec、sink/sourceに分け、standalone pipelineでQt外でも再現するかを確認して責任範囲を決める。

## 前提条件
- targetで`gst-inspect-1.0`、`gst-launch-1.0`、`gst-discoverer-1.0`を実行できる。
- target上の道具（`timeout`の実装、shell、証拠の持ち帰り方法）を、`COMMON-QT.md`の「target上の道具」に従って最初に確認し、`environment.yaml`に書く。code blockは配列や`[[`を使わず、busybox ashでも動く形にしてある。
- Qt applicationと同じuser、同じ環境変数（`GST_PLUGIN_PATH`、`XDG_RUNTIME_DIR`等）で作業できる。
- `dot`（graphviz）がhostにある。無い場合は`.dot` fileをそのまま証拠として保存する。
- latency測定でcameraやdisplayを撮影する場合、撮影機材と測定を手伝うuserがいる。無い場合は手順9の端から端までの測定を「未判定」とする。
- `kmssink`のようにdisplayを占有するsinkを試す場合、Qt applicationやcompositorの停止はuserの承認を得てから行う。電源断、reboot、入力の注入、package installも操作ごとに承認を得る。

## 入力
- 症状（再生しない、音だけ、映像が止まる、遅延、CPU負荷、特定fileのみ）と再現手順。
- Qt version、使用API（Qt 6: `QMediaPlayer`/`QVideoSink`/QML `MediaPlayer`+`VideoOutput`、Qt 5: `QMediaPlayer`/`QCamera`/QML `VideoOutput`）、backend設定。
- 対象media fileまたはstream、hardware codecの有無、zero-copy要件。

## 実行手順
code blockはすべて同じshellで実行し、`$EV`と`$PLUGINS`を引き継ぐ。`<app>`と`gst-launch-1.0`は`timeout`で止め、exit codeとerror行の有無を別々に記録する。timeoutまで動いていたときのexit codeは、GNU coreutilsでは124、busyboxでは143である（`COMMON-QT.md`の「target上の道具」で実装を先に記録する）。
GStreamerとQtのmessageはlocaleで翻訳される（日本語localeでは`Your GStreamer installation is missing a plug-in.`が「GStreamer はプラグインを見つけることができません」になる）ので、grepで判定するcommandは`LC_ALL=C`で実行する。手順1の先頭で`export LC_ALL=C`する。

1. evidence directoryとplugin pathを初期化し、Qt Multimedia backendを特定する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/gstreamer-qt-debugging"; mkdir -p "$EV"; export LC_ALL=C
   echo "TIMEOUT=$(readlink -f "$(command -v timeout)")" | tee "$EV/plugin-dir.txt"
   # plugin directory: userの指定 → Qt tool → 候補の列挙（黙って1つを選ばない）
   PLUGINS="${QT_PLUGIN_DIR:-}"
   [ -n "$PLUGINS" ] || PLUGINS="$(qtpaths6 --plugin-dir 2>/dev/null || qtpaths --plugin-dir 2>/dev/null || qmake6 -query QT_INSTALL_PLUGINS 2>/dev/null || qmake -query QT_INSTALL_PLUGINS 2>/dev/null)"
   # 開発PCでは / 全体の探索に数十秒〜数分かかるので、SEARCH_ROOTをQt prefix（例: /usr/lib64/qt6）に限る。targetでは / のままでよい
   find "${SEARCH_ROOT:-/}" -xdev \( -path '*/multimedia/lib*mediaplugin.so' -o -path '*/mediaservice/libgst*.so' \) 2>/dev/null | tee "$EV/plugin-candidates.txt"
   echo "PLUGINS=$PLUGINS SEARCH_ROOT=${SEARCH_ROOT:-/}" | tee -a "$EV/plugin-dir.txt"
   ```
   `PLUGINS`が空なら、`plugin-candidates.txt`の候補をすべて`decision-log.md`に書き、製品が使う`libQt6Multimedia.so`（Qt 5は`libQt5Multimedia.so`）と同じprefixの候補をuserの確認を得て`QT_PLUGIN_DIR`に入れてやり直す。決められなければ「未判定」として止める。
   Qt 6:
   ```bash
   set -o pipefail
   ls -l "$PLUGINS/multimedia/" 2>&1 | tee "$EV/multimedia-plugins.txt"
   : > "$EV/qt-media-backend.txt"
   for b in default gstreamer ffmpeg; do
     if [ "$b" != default ] && ! grep -q "lib${b}mediaplugin.so" "$EV/multimedia-plugins.txt"; then
       echo "$b: 対象なし（lib${b}mediaplugin.soが無い）" | tee -a "$EV/qt-media-backend.txt"; continue
     fi
     # defaultではQT_MEDIA_BACKENDを外す（配列を使わずPOSIX shで書く）
     if [ "$b" = default ]; then unset QT_MEDIA_BACKEND; else QT_MEDIA_BACKEND="$b"; export QT_MEDIA_BACKEND; fi
     QT_DEBUG_PLUGINS=1 QT_LOGGING_RULES="qt.multimedia.*=true" timeout 60s ./<app> > "$EV/qt-media-$b.log" 2>&1; echo "$b exit=$?" | tee -a "$EV/qt-media.exit"
     unset QT_MEDIA_BACKEND
     loaded=$(grep -E '(^|[^n])loaded library' "$EV/qt-media-$b.log" | grep -oE 'lib(gstreamer|ffmpeg)mediaplugin\.so' | sort -u | tr '\n' ' ')
     echo "$b loaded=${loaded:-none} $(grep -m1 -E 'Loading media backend|loading backend' "$EV/qt-media-$b.log")" | tee -a "$EV/qt-media-backend.txt"
     # decoderやsinkが無いとき、GStreamerはerrorではなくwarningを出し、Qtは再生を続ける
     grep -E 'GST_PLAY_MESSAGE_WARNING|Some plugins were missing|missing-plugin|missing a plug-in|qt.multimedia.player: Warning:' "$EV/qt-media-$b.log" | sed "s/^/$b: /" | tee -a "$EV/qt-media-missing.txt"
   done
   ```
   ```text
   # Qt 6.8〜6.10: qt.multimedia.plugin: Loading media backend "<name>"
   # Qt 6.5:       loading backend "<name>"（文言が違う）
   # QT_MEDIA_BACKEND: 6.8以降は小文字化して読む。6.5は小文字化しない
   # 既定backend: build時の QT_DEFAULT_MEDIA_BACKEND がplugin一覧にあればそれ、無ければLinuxではffmpeg pluginがあればffmpeg（6.5〜6.10で同じ）
   # plugin file名: libgstreamermediaplugin.so / libffmpegmediaplugin.so（6.5〜6.10で同じ）
   # 要求したbackendのpluginがloadできないと、errorを出さずにQFallbackIntegrationへ切り替わる
   # "loaded library" 行: Qt 6.4以降 qt.core.library: "<path>" loaded library（Qt 5.15〜6.3は loaded library "<path>"）。unloaded libraryの行は除く。dlopenの成功であり、backendが使われた証明ではない（使われたbackendは上のLoading media backend行と再生結果で判定する）
   ```
   media backend pluginはQPA pluginではないので、`scripts/check_plugin_load.sh`の対象外とし、ここでは`loaded=`で判定する。
   `qt-media-missing.txt`に行があれば、Qt appが`PlayingState`になっていても、そのbackendではdecoder等のGStreamer pluginが欠けている（映像が出ずに音だけ流れ、`EndOfMedia`へ進むことがある）。Qt 6.8以降のgstreamer backendは`GST_PLAY_MESSAGE_WARNING`をlogに出すだけで再生を止めず、Qt 6.5は`qt.multimedia.player: Warning:`を出す。この行があれば手順3のdecoderの確認を先に行う。
   `multimedia-plugins.txt`に`libgstreamermediaplugin.so`と`libffmpegmediaplugin.so`のどちらがあるかを記録する。backendが実際に使われたかは、`qt-media-backend.txt`の`loaded=`で判定する。`Loading media backend "<name>"`は要求されたbackend名をload前に出すだけのlogなので、pluginが無くても出る。`loaded=none`の行は、そのbackendではなく機能の限られたfallbackで動いた結果であり、backendの比較に使わない。`multimedia-plugins.txt`に無いbackendは「対象なし」と記録し、比較したことにしない。
   既定backendは、この一覧とQtのbuild設定（`QT_DEFAULT_MEDIA_BACKEND`）で決まり、`default`の行の`loaded=`が実際に選ばれたbackendである。Yocto（meta-qt6）では、recipeが`QT_DEFAULT_MEDIA_BACKEND`を`PACKAGECONFIG`に`gstreamer`があれば`gstreamer`に固定し、ffmpegは`LICENSE_FLAGS_ACCEPTED`に`commercial`か`commercial_ffmpeg`が無いとbuildされない。そのため、upstreamの「Linuxではffmpeg pluginがあればffmpeg」という判断はYocto imageでは成り立たない。`environment/setup-yocto-qt.md`の`qtmultimedia-vars.txt`があれば、`QT_DEFAULT_MEDIA_BACKEND`の値と`default`の行が一致するかを確認する。`gstreamer`と`ffmpeg`の両方が`loaded=`で確認できた場合だけ、両backendで症状を比較し、gstreamer固有の症状かを切り分ける。`qt-media-backend.txt`の`default`の行が`loaded=none`なら、backend選択を確認できないので「未判定」とする。
   Qt 5:
   ```bash
   set -o pipefail
   ls -l "$PLUGINS/mediaservice/" 2>&1 | tee "$EV/multimedia-plugins.txt"
   QT_DEBUG_PLUGINS=1 timeout 60s ./<app> > "$EV/qt-media.log" 2>&1; echo "exit=$?" | tee "$EV/qt-media.exit"
   grep -E '(^|[^n])loaded library' "$EV/qt-media.log" | grep -F 'libgstmediaplayer.so' | tee "$EV/qt-media-backend.txt"
   ```
   Qt 5.15の行は`loaded library "<path>/mediaservice/libgstmediaplayer.so"`の形である。Qt 5の`QT_GSTREAMER_PLAYBIN_FLAGS`と`QT_GSTREAMER_CAMERABIN_VIDEOSRC`を使っている場合は値を`environment.yaml`へ書く。
2. GStreamer環境を記録する。
   ```bash
   set -o pipefail
   { gst-inspect-1.0 --version; echo "GST_PLUGIN_PATH=$GST_PLUGIN_PATH GST_REGISTRY=${GST_REGISTRY-unset} GST_REGISTRY_1_0=${GST_REGISTRY_1_0-unset} GST_REGISTRY_UPDATE=${GST_REGISTRY_UPDATE-unset} XDG_CACHE_HOME=${XDG_CACHE_HOME-unset} HOME=$HOME"; ls -l "${XDG_CACHE_HOME:-$HOME/.cache}/gstreamer-1.0/"; gst-inspect-1.0 | wc -l; gst-inspect-1.0 -b; } 2>&1 | tee "$EV/gst-env.txt"
   gst-inspect-1.0 2>&1 | grep -i -E 'v4l2|vpu|omx|vaapi|va|nv|imx|dmabuf' | tee "$EV/gst-hw-elements.txt"
   { gst-inspect-1.0 qml6glsink; gst-inspect-1.0 qmlglsink; } > "$EV/gst-qmlsink.txt" 2>&1
   ```
   `-b`で出るblacklisted pluginはload失敗したpluginなので、名前と`GST_DEBUG=3 gst-inspect-1.0 <plugin名>`のerror行を`gst-env.txt`へ追記する。Qt applicationが別userやsystemd unitで動く場合、registry cacheと`GST_PLUGIN_PATH`が違うので、同じ条件で再実行する。
   registry cacheの置き場所は`GST_REGISTRY_1_0`、`GST_REGISTRY`、`$XDG_CACHE_HOME/gstreamer-1.0/registry.<arch>.bin`（既定は`$HOME/.cache`）の順で決まる。read-only rootfsや`HOME`の無いservice userでcacheを書けないと、起動のたびに全pluginのscanが走り、Qt appの起動時間が延びる（経験則。手元のhostでは、cache無しの`gst-inspect-1.0 fakesink`が0.38秒、cache有りが0.02秒だった。plugin数とCPUで変わる）。cacheが`gst-env.txt`の`ls`に無い、または製品のunitで`HOME`がread-onlyなら、次のどちらかを`decision-log.md`に書いて提案する。（a） unitの`Environment=GST_REGISTRY=/var/cache/gstreamer-1.0/registry.bin`のように書けるpath（tmpfsか永続領域）を指す。（b） image生成時（Yoctoのrootfs postprocess等）に作ったregistryを置き、`GST_REGISTRY_UPDATE=no`で更新のscanを止める。（b）はpluginを入れ替えたときに作り直しが要る。起動時間への効果は`performance/startup-performance.md`で測る。
3. mediaと、それを受けるdecoderの有無を確認する。
   ```bash
   set -o pipefail
   LC_ALL=C timeout 60s gst-discoverer-1.0 -v <file-or-uri> > "$EV/discoverer.txt" 2>&1; echo "exit=$?" | tee "$EV/discoverer.exit"
   grep -A5 '^Missing plugins' "$EV/discoverer.txt" | tee "$EV/discoverer-missing.txt"
   # 映像streamのcapsの型（例: video/x-h264）を受けるdecoderを、klassとsink pad templateで探す。rank noneはplaybin/decodebinが自動では選ばない
   CAPS=video/x-h264   # discoverer.txtのvideo streamのcapsの先頭に置き換える
   LC_ALL=C gst-inspect-1.0 -t Codec/Decoder/Video 2>/dev/null | sed -n 's/^[^:]*: *\([^:]*\):.*/\1/p' | while read -r e; do
     i=$(LC_ALL=C gst-inspect-1.0 "$e" 2>/dev/null); printf '%s\n' "$i" | grep -q "^ *$CAPS" || continue
     echo "$e rank=$(printf '%s\n' "$i" | sed -n 's/^ *Rank *//p')"
   done | tee "$EV/decoders-for-caps.txt"
   ```
   container、codec、解像度、framerate、`Seekable`を記録する。`discoverer-missing.txt`に`Missing plugins`の節があれば、その下の行（`(gstreamer|1.0|gst-discoverer-1.0|H.264 (Main Profile) decoder|decoder-video/x-h264, level=(string)3, profile=(string)main, ...)`の形）の4つ目と5つ目の欄が、欠けているelementの説明と種類である。exit 0でも欠けていることがあるので、exit codeでは判定しない。
   `decoders-for-caps.txt`が0行、またはrankが`none (0)`の行（`fakevideodec`のような試験用element）だけなら、そのimageにはこのcapsのdecoderが無い。この場合は責任範囲を「imageのpackaging（gst-libav、openh264、vendorのVPU plugin等）」とし、手順4以降のQt側の調査より先に`embedded/yocto-qt-integration.md`へ回す。decoderがある場合は、hardware codecが対応するprofile/levelかを`gst-inspect-1.0 <decoder>`の`Pad Templates`と`discoverer.txt`のcapsで比較する。
   `gst-inspect-1.0 --print-plugin-auto-install-info`の`decoder-video/x-h264`の行は、rank noneの試験用elementでも出るので、decoderの有無の判定に使わない（手元のGStreamer 1.26.11で、H.264 decoderが無いのに`fakevideodec`の分が出た）。
4. standalone pipelineで再現する。
   ```bash
   set -o pipefail
   LC_ALL=C GST_DEBUG=3 timeout 60s gst-launch-1.0 playbin uri=file:///<path> video-sink=fakesink > "$EV/standalone-playbin.log" 2>&1; echo "exit=$?" | tee "$EV/standalone-playbin.exit"
   LC_ALL=C GST_DEBUG=3 timeout 60s gst-launch-1.0 -v filesrc location=<path> ! qtdemux ! h264parse ! <decoder> ! videoconvert ! fakesink sync=true > "$EV/standalone-manual.log" 2>&1; echo "exit=$?" | tee "$EV/standalone-manual.exit"
   grep -E 'Missing element|No decoder available for type|missing-plugin|missing a plug-in|Some plugins were missing' "$EV"/standalone-*.log | tee "$EV/standalone-missing.txt"
   ```
   decoderが無いとき、`playbin`はerrorではなく`WARNING: ... No decoder available for type '...'`と`Missing element: <説明>`を出し、残りのstream（音声）を再生してexit 0で終わる。`standalone-missing.txt`に行があれば、exit 0でも「standaloneでも映像は再生されていない」と記録する。
   `fakesink`でdecodeまでを確認し、次にQt applicationが使うsinkに近い`waylandsink`または`kmssink`に替える。`kmssink`はdisplayを占有するので、Qt applicationやcompositorの停止の承認を得てから実行する。
   責任範囲は次の順で決め、`$EV/responsibility.md`に記録する。
   - `discoverer-missing.txt`、`standalone-missing.txt`、`qt-media-missing.txt`のいずれかに行がある: imageのpackaging（必要なGStreamer pluginが無い）。Qt外とQt内で文言が違っても同じ原因として扱う。
   - Qt外で同じerror（またはwarning）が出る: GStreamer側（plugin、codec、caps）。
   - Qt内でのみ出る: Qt Multimedia側。
   - 上のどれにも当たらない（error行もmissing行も0行）が映像が出ない: userに表示を確認してもらうまで「未判定」とし、「両方正常」とは書かない。
   任意: Qt 6.8以降のgstreamer backendでは、standaloneで動いたsource側のpipelineを`QMediaPlayer::setSource(QUrl("gstreamer-pipeline: <source部分のpipeline>"))`で渡し、Qt内のsink経路だけで再現するかを見て、差を狭められる。この機能はexperimentalで、media statusやmetadata、transport stateのAPIと対応しない（Qt 6.10のdocumentation「Qt Multimedia GStreamer backend」の`gstreamer-pipeline:`の節）。使った場合はexperimental機能での結果として`responsibility.md`に書き、単独の根拠にしない。
5. caps negotiation失敗を読む。
   ```bash
   set -o pipefail
   GST_DEBUG=3,GST_CAPS:5,GST_NEGOTIATION:5 timeout 60s gst-launch-1.0 -v <pipeline> > "$EV/caps-negotiation.log" 2>&1; echo "exit=$?" | tee "$EV/caps-negotiation.exit"
   grep -n -E 'not-negotiated|could not link|erroneous pipeline|Internal data stream error' "$EV/caps-negotiation.log" | tee "$EV/caps-errors.txt"
   ```
   `streaming stopped, reason not-negotiated (-4)`は上流と下流のcapsが交わらない状態で、`-v`の`caps = video/x-raw, format=(string)NV12, ...`行から上流が出すformatと、`gst-inspect-1.0 <下流element>`の`Pad Templates`の`SINK`が受けるformatを突き合わせる。交わらない場合は`videoconvert`または`capsfilter caps="video/x-raw,format=NV12"`を入れて再試行し、どのelementが制約かを記録する。
   `WARNING: erroneous pipeline: could not link A to B`はlink時のtemplate不一致なので、両elementの`Pad Templates`を引用する。
6. pipeline graphを保存する。
   ```bash
   set -o pipefail
   mkdir -p "$EV/dot"; GST_DEBUG_DUMP_DOT_DIR="$EV/dot" timeout 60s gst-launch-1.0 <pipeline> > "$EV/dot-run.log" 2>&1
   for f in "$EV"/dot/*PAUSED_PLAYING*.dot; do [ -e "$f" ] && dot -Tpng "$f" -o "${f%.dot}.png"; done; ls -l "$EV/dot/" | tee "$EV/dot-files.txt"
   ```
   Qt application内のpipelineも、Qt 6.10のgstreamer backendは`GST_DEBUG_DUMP_DOT_DIR`が設定されていればgraphを書き出す（state変更やseekの失敗時等）。Qt appも同じ変数を付けて起動し、出力された`.dot`をstandaloneのgraphと比べる。
   ```bash
   set -o pipefail
   mkdir -p "$EV/dot-qt"; GST_DEBUG_DUMP_DOT_DIR="$EV/dot-qt" timeout 60s ./<app> > "$EV/dot-qt-run.log" 2>&1; echo "exit=$?" >> "$EV/dot-qt-run.log"
   ls -l "$EV/dot-qt/" | tee "$EV/dot-qt-files.txt"
   ```
   書き出す箇所はversionで違う。対象versionでは`grep -rn "dumpGraph\|GST_DEBUG_BIN_TO_DOT_FILE" qtmultimedia/src/plugins/multimedia/gstreamer`で確認する。`dot-qt/`が空なら、そのversionとscenarioでは書き出す箇所を通っていないので、standaloneのgraphだけを保存したと記録する。
7. zero-copy pathを確認する。
   ```bash
   set -o pipefail
   timeout 60s gst-launch-1.0 -v filesrc location=<path> ! qtdemux ! h264parse ! v4l2h264dec capture-io-mode=dmabuf ! fakesink 2>&1 | grep -E 'memory:DMABuf|memory:GLMemory' | tee "$EV/zero-copy-caps.txt"
   eglinfo 2>/dev/null | grep -E 'EGL_EXT_image_dma_buf_import|EGL_KHR_image_base' | tee "$EV/egl-dmabuf.txt"
   ```
   decoder名と`capture-io-mode`の有無は`gst-inspect-1.0 <decoder>`で確認してから使う。`-v`のcapsに`video/x-raw(memory:DMABuf)`が出ればdecoderはDMABUFを出せる。`zero-copy-caps.txt`が0行なら、decoderがDMABUFを出していないか、elementが無いので、`gst-hw-elements.txt`と合わせて「未判定」か「DMABUF無し」かを区別する。Qt 6.5〜6.10のgstreamer backendは、capsが`memory:DMABuf`のとき`eglCreateImage(..., EGL_LINUX_DMA_BUF_EXT, ...)`でEGL imageとして取り込む。このcodeはQtのbuild featureが`gstreamer_gl`（6.8以降は`gstreamer_gl_egl`）と`linux_dmabuf`の両方有効なときだけ入るので、Qt Multimediaのconfigure summaryで両featureを確認する。`EGL_EXT_image_dma_buf_import`が無いboardではcopy pathになる前提で記録する。
   applicationがpipelineを自前で持つ構成では、Qt Multimediaではなくgst-plugins-goodのsinkとQML型を使う（どちらもQt version一致のbuildが必要）。QML型名はQtのmajor versionで違う。
   - Qt 6: element `qml6glsink`と、`import org.freedesktop.gstreamer.Qt6GLVideoItem 1.0`の`GstGLQt6VideoItem`。
   - Qt 5: element `qmlglsink`と、`import org.freedesktop.gstreamer.GLVideoItem 1.0`の`GstGLVideoItem`。
   Qt 5の`import org.freedesktop.gstreamer.GLVideoItem`と`GstGLVideoItem`をQt 6で書くと、`module ... is not installed`か型が無いerrorになる。`gst-qmlsink.txt`にelementの説明が出ることを確認する。
   copyの有無は`top -H -b -n 10 -d 1 -p <pid>`の出力を`$EV/top-<condition>.txt`へ保存し、`videoconvert`等のthreadのCPU使用率と、pipelineから`videoconvert`を外した場合のCPU使用率を`measurements.csv`（metric `cpu_percent`）で比較する。
8. frame rateを測る。
   ```bash
   set -o pipefail
   timeout 70s gst-launch-1.0 -v <source...> ! fpsdisplaysink video-sink=fakesink text-overlay=false 2>&1 | grep -E 'last-message' | tee "$EV/fps.log"
   ```
   `fpsdisplaysink0: last-message = rendered: N, dropped: M, current: X, average: Y`（GStreamer 1.26.11で確認）の`dropped`と`average`を、最後の行から記録する。`fps.log`が0行なら、`-v`が付いていないかelementが無いので「未判定」とする。
9. latencyを測る。latency tracerの`time`は1つのsrc→sink経路を1 bufferが通る時間（ns）、`ts`はtracer記録時刻（ns）である。経路ごとに分け、warm-upを`ts`で除外し、msへ変換する。
   ```bash
   set -o pipefail
   GST_TRACERS='latency(flags=pipeline)' GST_DEBUG=GST_TRACER:7 GST_DEBUG_NO_COLOR=1 timeout 70s gst-launch-1.0 <pipeline> > /dev/null 2> "$EV/latency.log"
   grep -o 'src-element=(string)[^,]*, src=(string)[^,]*, sink-element-id=(string)[^,]*, sink-element=(string)[^,]*' "$EV/latency.log" | sed 's/sink-element-id=(string)[^,]*, //' | sort | uniq -c | tee "$EV/latency-paths.txt"
   SRC=<src-element名>; SINK=<sink-element名>; WARM_NS=5000000000   # latency-paths.txt から映像経路を選ぶ
   awk -v src="$SRC" -v sink="$SINK" -v warm_ns="$WARM_NS" '
     / latency, / && index($0, "src-element=(string)" src ",") && index($0, "sink-element=(string)" sink ",") {
       match($0, /time=[(]guint64[)][0-9]+/); t = substr($0, RSTART + 14, RLENGTH - 14)
       match($0, / ts=[(]guint64[)][0-9]+/); ts = substr($0, RSTART + 13, RLENGTH - 13)
       if (ts + 0 >= warm_ns) printf "%.3f\n", t / 1e6 }' "$EV/latency.log" | sort -n > "$EV/latency-ms-$SRC-$SINK.txt"
   awk '{a[NR]=$1} END { if (NR == 0) { print "n=0: 未判定"; exit 1 }
     split("0.50 0.95 0.99", p, " "); printf "n %d", NR
     for (i = 1; i <= 3; i++) { k = int(NR * p[i]); if (k < NR * p[i]) k++; printf " p%d_ms %s", p[i] * 100, a[k] }
     printf " max_ms %s\n", a[NR] }' "$EV/latency-ms-$SRC-$SINK.txt" | tee "$EV/latency-summary.txt"
   ```
   record形式（`latency, src-element-id=..., src-element=..., src=..., sink-element-id=..., sink-element=..., sink=..., time=(guint64)..., ts=(guint64)...;`）と、`latency(flags=pipeline)`で記録が出ることはGStreamer 1.26.11で確認した。対象versionで記録が0件の場合は、`GST_TRACERS=latency`に変えて再実行し、それでも0件なら「未判定」とする。audioとvideoの経路を1つの分布に混ぜない。
   warm-up 5秒を除いた60秒以上のsampleについて、`latency-summary.txt`のp50/p95/p99/maxを`measurements.csv`（`COMMON.md`の7列、metric `pipeline_latency_ms`、unit `ms`、stat `p50`/`p95`/`p99`/`max`、conditionに`<pipeline構成>;src=$SRC;sink=$SINK`）へ書く。raw sampleは`latency-ms-*.txt`に残す。
   warm-up 5秒と60秒は、起動直後のpreroll（decoderとsinkの初期化）を除き、1秒あたり数十frameで数千sampleを集めるための値で、経験則による仮置きである。userと合意して`decision-log.md`に書く。
   端から端まで（camera→display）は、動く時計をcameraに写し、実物の時計と表示を1枚の写真に収めて差を読む方法で30回以上（経験則による仮置き。p95を読むのに要る最小の回数として置く）測り、metric `e2e_latency_ms`、stat `raw`として書く。tracerの値はpipeline内部の経過時間で、撮影法はwall clockの差であり、両者を足し引きしない。
10. 責任範囲と修正を決める。
    - plugin欠落（手順3、4の`*-missing.txt`に行がある）: imageに必要なplugin（package名）を`responsibility.md`に書き、`embedded/yocto-qt-integration.md`へ回す。
    - standaloneで再現: GStreamer plugin、codec、capsの問題で、`gst-launch-1.0`で動くpipelineをQt側に反映する。
    - Qt内のみ再現: Qt Multimediaのsource（Qt 6: `qtmultimedia/src/plugins/multimedia/gstreamer`、Qt 5: `qtmultimedia/src/gsttools`と`src/plugins/gstreamer`）でsinkのcapsとpipeline構築を確認する。
    - 修正後、手順4と手順8を再実行し、`$EV/fix-verify.log`に保存する。

## 判定基準
- pass: 責任範囲（imageのpackaging / Qt Multimedia / GStreamer plugin / codec / sink/source / caps）が1つに絞られ、`discoverer-missing.txt`、`decoders-for-caps.txt`、standaloneとQt内の再現結果が`responsibility.md`にあり、修正後の`gst-launch-1.0`またはQt applicationで同じerror行と`*-missing.txt`の行が0行になっている。
- pass: Qt内の再現に使ったbackendが、`qt-media-backend.txt`の`loaded=`で確認されている（`loaded=none`のrunを根拠にしていない）。
- fail: standaloneもQt内も再現せず、再現条件が特定できない。exit 0とerror行0行だけを根拠に「GStreamerもQtも正常」と結論している（missing pluginのwarningを見ていない）場合もfailとする。
- 未判定: hardware codecやzero-copyの検証に必要なelementがimageに無い、判定grepが0件で対象の存在を確認できない。その場合はelement名と0件のcommandを記録する。
- 人が確認する3点:
  - `discoverer-missing.txt`と`decoders-for-caps.txt`。`Missing plugins`の節があるのに責任範囲をQt側にしていないか、decoderの行がrank `none (0)`だけでないか。
  - `qt-media-backend.txt`の各行の`loaded=`。比較の根拠にしたrunが`loaded=none`でないか、`default`の行が期待したbackendか。
  - （PMが確認できる点）要約1行目の遅延の修正前後の値と測定回数が`measurements.csv`と同じか。codecのlicenseの懸念がある場合、`decision-log.md`に法務へ回した日付と回答期限があるか。

## 証拠
- `<evidence-root>/gstreamer-qt-debugging/`（`$EV`）に保存する。
- `plugin-dir.txt`、`multimedia-plugins.txt`、`qt-media-*.log`、`qt-media-backend.txt`（backendごとの`loaded=`）、`qt-media-missing.txt`、`discoverer-missing.txt`、`decoders-for-caps.txt`、`standalone-missing.txt`、`dot-qt/`、`dot-qt-run.log`、`gst-env.txt`、`gst-hw-elements.txt`、`gst-qmlsink.txt`、`discoverer.txt`、`standalone-playbin.log`、`standalone-manual.log`、`caps-negotiation.log`、`caps-errors.txt`、`dot/`（`.dot`と`.png`）、`zero-copy-caps.txt`、`egl-dmabuf.txt`、`fps.log`、`latency.log`、`latency-paths.txt`、`latency-ms-*.txt`、`latency-summary.txt`、`fix-verify.log`、`responsibility.md`。
- 必須の共通file: `environment.yaml`（GStreamer version、backend、`GST_PLUGIN_PATH`、`timeout`の実装を含む）、`evidence.md`、`decision-log.md`。latencyやCPUを測った場合は`measurements.csv`。
- target上で作った`$EV`は、`COMMON-QT.md`の「target上の道具」（証拠の持ち帰りの項）に従ってhostへcopyする。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Qt 6.11.2、GStreamer 1.26.11、H.264 decoderの無いhost）。
- `Loading media backend`: 6.10.2 qtmultimedia/src/multimedia/platform/qplatformmediaintegration.cpp:86、6.9.3 同:86、6.8.3 同:83。Qt 6.5の`loading backend`: 6.5.3 同:99。
- `QT_MEDIA_BACKEND`の読み方: 6.10.2/6.9.3 同:82、6.8.3 同:79（`.toLower()`）、6.5.3 同:95（小文字化しない）。
- 既定backend（`defaultBackend()`）: 6.10.2 同:49-59、6.9.3 同:47-59、6.8.3 同:44-56、6.5.3 同:51-63。`QT_DEFAULT_MEDIA_BACKEND`: qtmultimedia/src/multimedia/CMakeLists.txt 6.10.2:531-533、6.9.3:467-469、6.8.3:449-451、6.5.3:347-349。
- plugin file名: src/plugins/multimedia/gstreamer/CMakeLists.txt `OUTPUT_NAME gstreamermediaplugin` 6.10.2:94、6.5.3:7。ffmpeg/CMakeLists.txt `OUTPUT_NAME ffmpegmediaplugin` 6.10.2:295。
- fallback: 6.10.2 qplatformmediaintegration.cpp:86でlogを出した後、:88-93でQFallbackIntegrationへ。6.8.3 同:83-90。
- `loaded library`: 6.10.2 qtbase/src/corelib/plugin/qlibrary.cpp:538-540、6.5.3 同:524-526、5.15.19 同:587。Qt 5のplugin名: 5.15.19 qtmultimedia/src/plugins/gstreamer/mediaplayer/mediaplayer.pro:1。
- meta-qt6の既定backendとffmpegのlicense flag: meta-qt6 tag v6.10.2 recipes-qt/qt6/qtmultimedia_git.bb:24、:37-38、branch 6.8 同:22、:35-36。
- `gstreamer-pipeline:`: 6.10.2 qtmultimedia/src/multimedia/doc/src/backend-notes-gstreamer.qdoc:75-93、6.8.3 qtmultimedia/src/plugins/multimedia/gstreamer/common/qgstreamermediaplayer_p.h:128（`isCustomSource()`）。
- Qt内のdot出力: 6.10.2 qtmultimedia/src/plugins/multimedia/gstreamer/common/qgst.cpp:1279-1284（環境変数の確認）、:1085、:1104、qgstpipeline.cpp:144、:196、:218。6.8.3 qgst.cpp:1268、qgstreamermediaplayer.cpp:936。
- DMABUFの取り込み: qtmultimedia/src/plugins/multimedia/gstreamer/common/qgstvideobuffer.cpp 6.10.2:461、6.9.3:363、6.8.3:350、6.5.3:348。build featureの条件: 6.10.2 同:147、6.8.3 同:128、6.5.3 同:128。
- gst-plugins-goodのQML型: 1.26 ext/qt6/gstqt6element.cc:35（`GstGLQt6VideoItem`）、ext/qt/gstqtelement.cc:35（`GstGLVideoItem`）。
- `fpsdisplaysink`のlast-messageとlatency tracerのrecord形式: GStreamer 1.26.11で確認。
- missing pluginの文言（GStreamer 1.26.11 source、gitlab.freedesktop.org/gstreamer/gstreamer tag 1.26.11、2026-10-14参照）: `Missing plugins` subprojects/gst-plugins-base/tools/gst-discoverer.c:535。`Missing element: %s` subprojects/gstreamer/tools/gst-launch.c:885。`No decoder available for type '%s'.` subprojects/gst-plugins-base/gst/playback/gsturidecodebin.c:1004。`Some plugins were missing`同gst/playback/gstdecodebin3.c:3247。`Your GStreamer installation is missing a plug-in.` subprojects/gstreamer/gst/gsterror.c:160（翻訳対象の`_()`）。
- registry cacheの場所と更新: 同subprojects/gstreamer/gst/gstregistry.c:1909-1914（`GST_REGISTRY_1_0`、`GST_REGISTRY`、`$XDG_CACHE_HOME/gstreamer-1.0/`）、:1931-1933（`GST_REGISTRY_UPDATE=no`で更新を止める）。
- Qtがwarningで再生を止めないこと: 6.10.2 qtmultimedia/src/plugins/multimedia/gstreamer/common/qgstreamermediaplayer.cpp:472（`qt.multimedia.player`へ`QGstPlayMessageAdaptor`を出す）、:584-590（`GST_PLAY_MESSAGE_WARNING`は何もせず`false`）、qgst_debug.cpp:664-669（warningの書式）。6.9.3 qgstreamermediaplayer.cpp:578、6.8.3 同:580。6.5.3は`GST_MESSAGE_WARNING`を`qCWarning(qLcMediaPlayer) << "Warning:"`で出すだけ（6.5.3 同:393-402）。
- 手元の確認（2026-10-14、Qt 6.11.2の`qml`、offscreen、GStreamer 1.26.11、H.264 Main+AACのmp4、H.264 decoderの無いhost）: `LC_ALL=C gst-discoverer-1.0`はexit 0で`Missing plugins`と`decoder-video/x-h264, level=(string)3, profile=(string)main, ...`を出した。`playbin ... video-sink=fakesink`はexit 0で`Missing element: H.264 (Main Profile) decoder`を出した。`QT_MEDIA_BACKEND=gstreamer`のQt appは`PlayingState`（`app: ready`）になり、`GST_PLAY_MESSAGE_WARNING ... Your GStreamer installation is missing a plug-in.`と`Some plugins were missing`をlogに出した。`LC_ALL`無しの日本語localeでは前者が翻訳された。手順3のdecoder探索loopは`fakevideodec rank=none (0)`の1行だけを出し、`video/x-theora`では`theoradec rank=primary (256)`を出した。
- 手順1のPOSIX版loopは、手元のQt 6.11.2の`qml`、offscreen、`bash --posix`で、`default loaded=libffmpegmediaplugin.so`、`gstreamer loaded=libgstreamermediaplugin.so`、`ffmpeg loaded=libffmpegmediaplugin.so`を出すことを確認した。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: targetへ接続できない、display占有やpackage変更の承認待ち、同じ手段で3回失敗した。
- escalation: vendor codec pluginの内部挙動が原因と疑われvendor情報が必要。zero-copyのmemory型がQtとvendor pluginの両方で未対応で設計判断が要る。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 3〜8時間、人の指示と確認 1〜3時間（camera→displayの遅延を写真で読む30回以上の測定を含む）、承認待ちの暦日 0〜2日（display占有とpackage変更の承認）。端から端の遅延測定は人の作業なので、測定回数に比例して人の時間が延びる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=再生・録画・遅延の問題が直ったか、Qtを使わない再生でも再現するか。2行目=原因の側（imageの部品構成／GStreamer plugin・codec（BSP・driver）／Qt Multimedia／application）の見立てと確度。3行目=回避策（再生方式や経路の変更）の有無と検証済みか。4行目=必要なplugin（package名）の追加がimage再buildを要するか、OTAで配れるか（`embedded/yocto-app-integration-ota.md`）、codecのlicense（ffmpeg、H.264のpatent等）の懸念を法務へ回すか（`consulting/license-technical-facts.md`）。5行目=暦日と工数、codecのlicense費用の要否。6行目=risk上位3つ（映像の遅れ、特定形式が再生できない、license）。7行目=回避策を採るか、法務確認やlicense購入を進めるか、判断者と期限。8行目=担当、法務の回答期限、次の報告日。
- `COMMON.md`の報告8項目（engineer向けの添付）。
- pipeline構成（graphと`gst-launch-1.0`の文字列）。
- 責任範囲の判定と根拠。
- 測定値（fps、経路ごとのlatency p50/p95/p99、CPU）と修正内容。

## 次のPlaybook
- EGL image/DMABUF取り込みでGPU側が失敗: `embedded/gpu-driver-investigation.md`へ。`egl-dmabuf.txt`と`caps-negotiation.log`を引き継ぐ。
- pluginやcodecがimageに無い: `embedded/yocto-qt-integration.md`へ。`gst-env.txt`、`multimedia-plugins.txt`、`discoverer-missing.txt`、`decoders-for-caps.txt`を引き継ぐ。
- registry cacheを書けず起動が遅い: `performance/startup-performance.md`へ。`gst-env.txt`と`decision-log.md`の提案を引き継ぐ。
- Qt Multimedia内部の挙動が原因: `debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合 → `debugging/investigate-qt-framework-bug.md`。version条件は、同じLTS系列の最新patch release（商用を含む）で再現すること。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。`responsibility.md`と最小reproducerを引き継ぐ。
- 映像は出るがframeが落ちる: `performance/rendering-performance.md`へ。`measurements.csv`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
