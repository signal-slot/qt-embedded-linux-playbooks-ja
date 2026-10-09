# QML / Qt Quickの性能を調査する

## 目的
frame dropやGUI threadのCPU負荷を、binding、delegate churn、JavaScript hot path、同期I/O、image decode、texture upload、clip/layer/ShaderEffect、overdrawのいずれかに分解し、CPU bound（QML側）かそれ以外かを切り分ける。GPU bound、sync bound、batchingの調査は`performance/rendering-performance.md`が担当する。どちらから始めるかは`performance/performance-investigation.md`の実行手順0（`QSG_INFO`、QML Profiler 1 run、`QSG_VISUALIZE` 1 run）の結果で決め、Profilerの上位がBinding、JavaScript、Signal Handling、CreatingならこのPlaybook、`QSG_VISUALIZE`の斜線やoffscreen passが目立てば`performance/rendering-performance.md`へ進む。

## 前提条件
- 対象applicationをReleaseまたはRelWithDebInfoでbuildし、target環境で実行できる。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるstepは、採否に使う測定（実行手順1、10）、`QSG_RENDER_TIMING`の分類（実行手順2）、`QSG_VISUALIZE`（実行手順8）である。QML Profiler（実行手順3）、binding loopとqmllint（実行手順4）、strace（実行手順6）は開発PCのoffscreenでも行える。
- `performance/measurement-harness.md`の実行手順1の計装と、実行手順2の`measure.sh`、実行手順3の`compare.py`を使える。使えない場合は`QSG_RENDER_TIMING`の分類までを行い、採用判定を「未判定」とする。
- QML Profilerを使う場合、Qt自体が`QT_FEATURE_qml_debug`付きでbuildされ、applicationが`QT_QML_DEBUG`を定義している（両方が要る。`GLOSSARY.md`）。組込み向けのQt buildではこのfeatureを外していることがあり、その場合はdebug serviceがcompileされない。`grep -n 'QT_FEATURE_qml_debug' "$(qmake -query QT_INSTALL_HEADERS)/QtQml/qtqml-config.h"`（includeの場所はprefix直下とは限らない。Qt 6.11.2のdistribution packageでは`/usr/include/qt6`）で値が1であることを確認し、1でなければQML Profilerの手順を「対象外」とする。
- QML Profilerを使う場合、applicationが`QT_QML_DEBUG`を定義してbuildされている（CMake: `target_compile_definitions(app PRIVATE QT_QML_DEBUG)`、Qt 6.10以降は`set_target_properties(app PROPERTIES QT_ENABLE_QML_DEBUG ON)`も使える、qmake: `CONFIG += qml_debug`）。このbuildの測定値は採否判定に使わず、production buildにこの定義を入れたまま出荷しない。
- `qmlprofiler`（qtdeclarativeのtool）またはQt Creatorを使える。使えない場合は`QSG_RENDER_TIMING=1`と`perf`で代替し、binding単位の分解ができないことを報告に書く。
- 指標の定義は`performance/performance-investigation.md`の実行手順2、測定環境の固定、run数、採否の規則、所要時間の見積もりは`performance/measurement-harness.md`に従う。採否はframe間隔（`run_over15`。1.5×refresh間隔を超えたframeの数。`performance/measurement-harness.md`の実行手順2の表）の非劣性と、headroom（`gui_frame_ms`、`render_frame_ms`）の減少の2本で決める。QML側の修正はGUI threadの負荷を減らすので、frame間隔が頭打ちの環境でも`gui_frame_ms`に出る。

## 入力
- 症状が出る画面と操作手順。
- `performance/performance-investigation.md`からの仮説（実行手順0）、`profile-first.qtd`、`measurements.csv`、`measure.sh`、`compare.py`、`qsg-timing.log`、`perf-report.txt`。ない場合は実行手順1で取る。
- 対象Qt version。Qt 5.15とQt 6で手順が分かれる箇所がある。

## 実行手順
1. baselineのframe timeとheadroomを取る。1 runの定義、計装、`measure.sh`、run数（1段目は各10 run、差が小さければ30 run）、初回sampleの扱いは`performance/measurement-harness.md`の実行手順1、2、5に従い、`PLAYBOOK_NAME=qml-performance`で`condition=baseline`を取る。深さがQuickで修正をしない依頼では、この手順は省き、手順2以降で候補を挙げる（採否判定を行わないのでbaselineは要らない）。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/qml-performance"; mkdir -p "$EV"
   export PATH="${QT_PREFIX:?}/bin:$PATH"          # COMMON-QT.mdの「host上のQt tool」（qmlprofiler、qmllint）
   PI="$EVIDENCE_ROOT/performance-investigation"
   [ -f "$PI/measure.sh" ] && [ -f "$PI/compare.py" ] && cp "$PI/measure.sh" "$PI/compare.py" "$EV/"
   ls "$EV/measure.sh" "$EV/compare.py"            # 無ければperformance/measurement-harness.mdの実行手順2、3で作る
   grep -c 'gui_frame_ms' "$EV/measure.sh"         # 0なら古いmeasure.shなので作り直す
   ```
   `QSG_RENDER_TIMING`の`frame rendered`値は整数msでrender thread側の時間しか含まないので、frame timeの採否には使わず、実行手順2の分類だけに使う。
2. 支配要因の側を切り分ける。`QSG_RENDER_TIMING=1`で1 runを取り、GUI thread側とrender thread側の行を読む。開発PCのoffscreenとvncはsoftware adaptationなのでこの行は出ず（0件、未判定）、その場合は切り分けを飛ばして手順3へ進み、側の判定はtargetで行うことを`decision-log.md`に書く。
   ```bash
   timeout 60s env QSG_RENDER_TIMING=1 "$APP" --perf-run 2> "$EV/qsg-timing-baseline.log"; echo "exit=$?" > "$EV/qsg-timing-baseline.exit"
   grep -c '^READY' "$EV/qsg-timing-baseline.log"
   # gui thread側: Qt 6 "Frame prepared, polish=%d ms, lock=%d ms, blockedForSync=%d ms, animations=%d ms"
   #              Qt 5.15 "Frame prepared with 'threaded' renderloop, polish=..., lock=..., blockedForSync=..., animations=..."
   grep 'Frame prepared' "$EV/qsg-timing-baseline.log" | head -5
   # render thread側: Qt 6 "syncAndRender: frame rendered in %dms, sync=%d, render=%d, swap=%d"、basic "syncAndRender: frame rendered in %dms, polish=%d, sync=..."
   #                 Qt 5.15 "Frame rendered with 'threaded' renderloop in %dms, sync=..."、basic "Frame rendered with 'basic' renderloop in %dms, polish=..."
   grep -Ei '(frame rendered in|renderloop in:?) *[0-9]+ *ms' "$EV/qsg-timing-baseline.log" | grep -Eo '(frame rendered in|renderloop in:?) *[0-9]+' | grep -Eo '[0-9]+$' | sort -n \
     | awk '{a[NR]=$1} END{if (NR==0) {print "n=0 未判定"; exit} printf "n=%d p50=%s p95=%s max=%s\n", NR, a[int(NR*0.5+0.5)], a[int(NR*0.95+0.5)], a[NR]}'
   ```
   `READY`が0件、またはrender thread側の件数が0なら「未判定」とする。上の文言はQt 6.5.3、6.8.3、6.9.3、6.10.2で同じだが形式は定められていないので、0件は、software adaptationで動いている、frameを描画していない、対象versionで文言が変わった、のいずれかとして記録する。basic render loopではGUI threadで描画するので`Frame prepared`行は出ず、`frame rendered`行の`polish=`を使う。
   - GUI thread側（`Frame prepared`行）の`polish=`、`animations=`が大きい: CPU bound（QML側）。step 3へ。
   - `blockedForSync=`が大きい、またはrender thread側の`sync=`が大きい: この値には`beginFrame()`の待ちが入る（`performance/performance-investigation.md`の実行手順5）ので、値だけでsync boundと判定しない。同じ条件で`QSG_NO_VSYNC=1`のrunを取り、`sync=`のp50が縮むならvsync throttling、縮まないならsync処理と判定し、根拠3点を同手順5のとおり`decision-log.md`に貼る。sync処理なら`performance/rendering-performance.md`の実行手順3へ移り、このPlaybookでは扱わない。内訳はQML Profilerの「Scene Graph」行で確認する。
     ```bash
     set -o pipefail
     timeout 60s env QSG_RENDER_TIMING=1 QSG_NO_VSYNC=1 "$APP" --perf-run 2> "$EV/qsg-timing-novsync.log"; echo "exit=$?" > "$EV/qsg-timing-novsync.exit"
     for f in qsg-timing-baseline qsg-timing-novsync; do grep -Eo 'sync=[0-9]+' "$EV/$f.log" | cut -d= -f2 | sort -n | awk -v f="$f" '{a[NR]=$1} END{printf "%s sync n=%d p50=%s\n", f, NR, (NR ? a[int(NR*0.5+0.5)] : "未判定")}'; done | tee "$EV/sync-vsync-compare.txt"
     ```
   - render thread側の`render=`が大きい、`qt.scenegraph.time.renderer`の`rendering=`が大きい: GPU boundまたはbatching。`performance/rendering-performance.md`へ。同じく`QSG_NO_VSYNC=1`のrunと比べてから分類する。
   - `swap=`が表示周期（60 Hzで16 ms）付近で安定し他が小さい: vsync待ちで正常。frame dropの原因は別のframeにあるので、maxが出た前後の行を読む。
3. QML Profilerでbindingとsignal handlerの時間を取る。`QT_QML_DEBUG`付きbuildで行う。
   ```bash
   # CLI（applicationを起動して計測。終了時にfileへ書く）
   timeout 120s qmlprofiler --output "$EV/profile.qtd" "$APP" --perf-run; echo "exit=$?" > "$EV/qmlprofiler.exit"
   # 既に起動済みのprocessへattachする場合
   timeout 120s "$APP" --perf-run -qmljsdebugger=port:3768,block & APPT=$!
   timeout 120s qmlprofiler --attach 127.0.0.1 --port 3768 --output "$EV/profile.qtd"
   wait "$APPT"
   # targetのboardで動かす場合: target側で起動し、hostからssh tunnelで接続する（firewallを開けない）
   ssh <target> "timeout 120s $TARGET_APP --perf-run -qmljsdebugger=port:3768,block" & SSHT=$!
   ssh -N -L 3768:localhost:3768 <target> & TUN=$!; sleep 2
   timeout 120s qmlprofiler --attach localhost --port 3768 --output "$EV/profile.qtd"; kill "$TUN"; wait "$SSHT"
   ```
   `block`を付けると、profilerが接続するまでapplicationは起動を待つ。QML debuggerが動いている間は、compile済みcode（AOTとqmlc）が使われず実行時compileになる（documented）。そのため、profileがproduction（AOT実行）と違うcode pathを測ることがある。`QML_FORCE_DISK_CACHE=1`（debuggerの条件だけを上書きする。`qmlprofiler`の環境に置けば起動されるapplicationに引き継がれる。Qt 6.11.2で確認）の有無を`environment.yaml`に書き、`QML_FORCE_DISK_CACHE=1`を付けたtraceと付けないtraceを1回ずつ取り、上位5件のrangeが入れ替わるかを`decision-log.md`に書く。`profile.qtd`をQt Creatorの「QML Profiler」→「Load QML Trace」で開くか、次のscriptでrangeの種類ごとに総時間の上位5件を出す。入れ子のrange（bindingの中のJavaScript）は両方に数えるので、種類をまたいで足さない。上位5件のfile:line、総時間、回数を`evidence.md`へ書く。
   ```bash
   set -o pipefail
   python3 -I - "$EV/profile.qtd" <<'PY' | tee "$EV/profile-top.txt"
   import sys, collections, xml.etree.ElementTree as ET
   t = ET.parse(sys.argv[1]).getroot(); ev = {}
   for e in t.iter("event"):
       ev[int(e.get("index"))] = (e.findtext("type"), e.findtext("displayname"), (e.findtext("details") or "")[:60])
   tot, cnt = collections.Counter(), collections.Counter()
   for r in t.iter("range"):
       if r.get("duration") is not None:
           i = int(r.get("eventIndex")); tot[i] += int(r.get("duration")); cnt[i] += 1
   for ty in ("Binding", "Javascript", "HandlingSignal", "Creating", "Compiling"):
       print("==", ty)
       for d, i in sorted(((tot[i], i) for i in tot if ev[i][0] == ty), reverse=True)[:5]:
           print(f"  {d/1e6:8.1f} ms  n={cnt[i]:6d}  {ev[i][1]}  {ev[i][2]}")
   PY
   ```
   同じbindingの回数`n`がdelegate数×frame数に近いものは、下の典型patternの表の1行目（binding fan-out）を疑う。
4. binding loop、AOTされない関数、典型patternを確認する。
   ```bash
   # "Binding loop detected for property"（Qt 5.15とQt 6で同じ前方文言）
   timeout 60s "$APP" --perf-run 2> "$EV/run-bindingloop.log"; echo "exit=$?" > "$EV/run-bindingloop.exit"
   grep -E 'Binding loop detected' "$EV/run-bindingloop.log" | sort | uniq -c > "$EV/binding-loops.txt"
   ```
   qmllintはQt versionでoptionが違うので、どちらか一方のblockだけを実行する。
   ```bash
   set -o pipefail
   # Qt 5.15だけ: -U/--check-unqualified。--jsonは無い
   qmllint -U Main.qml 2>&1 | tee "$EV/qmllint.txt"
   ```
   ```bash
   set -o pipefail
   # Qt 6.5以降だけ: --json。各warningの"id"がcategory名（-UはQt 6では"Unknown option"でexit 1になる）
   # --compiler warning: 既定では表示しないcompiler categoryを出す（AOTでC++にcompileされない関数とbinding）
   cd "${SRC:?}" && qmllint --compiler warning --json "$EV/qmllint.json" -I "${BUILD:?}" *.qml; echo "exit=$?" > "$EV/qmllint.exit"   # QML fileのあるdirectoryで実行する。-Iはbuild directory（qt_add_qml_moduleが生成したqmldirとtypeinfo）
   python3 -I -c 'import json,sys,collections; d=json.load(open(sys.argv[1])); c=collections.Counter(w.get("id","?") for f in d["files"] for w in f.get("warnings",[])); [print(k,c.get(k,0)) for k in ("unqualified","missing-property","incompatible-type","import","unresolved-type")]; [print(k,v) for k,v in sorted(c.items()) if k not in ("unqualified","missing-property","incompatible-type","import","unresolved-type")]' "$EV/qmllint.json" | tee "$EV/qmllint-categories.txt"
   ```
   category名はQt 6.10.2で確認した（「根拠（source位置）」）。textの書式はversionごとに変わるので、Qt 6ではtextをgrepせず`qmllint-categories.txt`の数を報告する。`binding-loops.txt`の各行を、QML Profilerの上位range、または`Frame prepared`の`polish=`の大きいframeと照合し、frame timeに寄与しているbinding loopだけを修正候補にする。寄与しないbinding loopは一覧として報告し、userの依頼範囲外なら修正しない。`unqualified`のwarningが出たbindingは、lookupがscope chainを辿るのでhot pathなら修正候補に入れる。Qt 6では`compiler`のwarning（例: `Functions without type annotations won't be compiled`）のfile:lineを`profile-top.txt`の上位5件と照合し、一致した関数とbindingはAOTされずinterpreterで動いているので、型注釈（`function score(i: int, t: real): real`）を付ける修正を第一候補にする。perfの上位が`QV4::Runtime::`の関数だけで箇所が分からない場合も、この照合で箇所を決める。`compiler`の照合結果（件数、一致したfile:line）を`decision-log.md`に書く。
   次に、QML Profilerの上位を典型patternと照合し、当てはまった行を`decision-log.md`に書く。対処は標準のものから試す。

   | 型 | QML Profilerでの見え方 | 標準の対処 |
   |---|---|---|
   | Timer→property→全delegateのbinding（fan-out） | 同じbindingの回数がdelegate数×Timerの発火数に近く、`onTriggered`がSignal Handlingの上位にある | 毎frame変わる値を全delegateへbindしない。表示に要る間隔へ下げるか、表示中のItemだけが読むmodelのroleにする |
   | 同じ処理の連続呼び出し | 同じJavaScriptのrangeが1 frameの中で何度も並ぶ | `Qt.callLater()`で次のevent loopへまとめる |
   | GUI threadが詰まるとspinnerやtransitionが止まる | 長いJavaScriptやCreatingのrangeの間、`NumberAnimation`の進行も止まる | `OpacityAnimator`、`RotationAnimator`、`ScaleAnimator`、`XAnimator`、`YAnimator`でrender threadへ移す（threaded render loopのときだけrender threadで動く） |
   | 非表示画面が生きている | 表示していない画面のBindingとSignal Handlingが動き続ける | `Loader.active: false`、`StackView`のpopで破棄する |
   | 大量の`Repeater` | 表示時にCreatingがitem数だけ並ぶ | `ListView`/`GridView`へ置き換え、表示分だけ生成する |
   | `Canvas`の毎frame再描画 | `onPaint`のJavaScriptが毎frame出る | `Shape`や`Image`に置き換えるか、`requestPaint()`の回数を減らす |
   | `Behavior`の連鎖 | 1つのproperty変更から複数のAnimationとBindingが連続して起きる | 連鎖の途中の`Behavior`を外し、`Transition`で明示する |
   | `Component.onCompleted`の重い初期化 | Creatingの直後に長いJavaScriptのrange | `Qt.callLater()`、`Loader { asynchronous: true }`で遅らせるか、C++へ移す |
`missing-property`、`incompatible-type`、`unresolved-type`はQML/C++境界の型情報の欠落を示すので、件数を`architecture/review-qml-cpp-boundary.md`へ渡す。
5. delegate churnを確認する。ListView/GridView/Repeaterで、scroll中にQML Profilerの「Creating」rangeが連続していればdelegateの生成破棄が支配している。
   - 最初にdelegateのobject数を減らす。delegateのroot Itemの子要素数（`Component.onCompleted`で`children.length`をlog）を記録し、不要な`Loader`、`Image`、`Text`を減らす。
   - Qt 5.15以降、Qt 6では`ListView`/`GridView`に`reuseItems: true`を設定する。delegateでは`ListView.onPooled`でTimerとAnimationを止め（pool中も動き続ける）、`Component.onCompleted`に置いた初期化を`ListView.onReused`へ移す。reuse時に`Component.onCompleted`は走らず、model以外のpropertyは前の値を保持する（documented）。
   - `cacheBuffer`を画面高さの1〜2倍に設定して再測定する。buffer内のdelegateは非同期に生成されてmemoryを常に保持し、documentationも「slow-loading delegateの問題を先送りするだけ」としている。採用する前に`performance/memory-performance.md`の手順で`run_peak`を測り、`compare.py`が`悪化`を出したら採用しない。
6. JavaScript hot pathと同期I/Oを確認する。QML Profilerの「JavaScript」rangeで1回あたり1 ms以上の関数を抜き出す。GUI threadの同期I/Oは`strace`で確認し、GUI thread（tidがpidと同じ行）だけを見る。`-f`と`-o`を同時に使うと全行の先頭にPID（thread ID）が付き、`-T`は行末に`<秒>`を付ける。
   ```bash
   timeout 120s strace -f -T -e trace=read,openat,recvfrom -o "$EV/strace.log" "$APP" --perf-run; echo "exit=$?" > "$EV/strace.exit"
   MAIN=$(awk 'NR==1{print $1}' "$EV/strace.log")
   awk -v m="$MAIN" '$1==m && match($0, /<[0-9.]+>$/) {t=substr($0, RSTART+1, RLENGTH-2); if (t+0 >= 0.010) print t, $0}' "$EV/strace.log" | sort -rn | head -20
   ```
   GUI threadで`openat`/`read`が1回あたり10 ms以上（経験則による仮置き。60 Hzの1 frame 16.7 msの半分強で、userと合意して`decision-log.md`に書く）かかる行があれば、その呼び出し元を`QFile`/`XMLHttpRequest`/`Qt.labs.settings`等から特定する。1回の呼び出しが200 ms以上（`performance/performance-investigation.md`の実行手順5と同じ仮置きの閾値）なら`debugging/investigate-hang-or-ui-freeze.md`へ移る。
7. image decodeとtexture uploadを確認する。
   - `Image`の`sourceSize`が表示sizeに合っているか確認する。`sourceSize`未指定で元画像が表示sizeの2倍以上なら、decodeとuploadが無駄になる。`sourceSize`を変えると画像を再loadするので（`setSourceSize()`が`load()`を呼ぶ）、`sourceSize`は固定値か、resizeでしか変わらない値にし、animationするwidth/heightへbindしない。
   - local file（`file:`、`qrc:`）の`Image`に`asynchronous: true`を設定し、GUI threadの「Creating」時間が減るかQML Profilerで再測定する。network経由の画像は設定に関係なく非同期でloadされる。
   - texture uploadが毎frame起きているかの判定は`performance/rendering-performance.md`の実行手順5で行う。
8. clip、layer、ShaderEffect、overdrawを可視化する。
   ```bash
   # targetで実行する。screenshotは測定用optionの--grabで保存する（performance/rendering-performance.mdの実行手順4）
   # overdraw: 3D表示、opaqueは緑、translucentは赤（定性のみ）/ batches: unmergedは斜線 / clip: clip: trueのItem / changes: 毎frame変化するnode
   for v in overdraw batches clip changes; do
     timeout 60s env QSG_VISUALIZE=$v "$APP" --perf-run --grab "$EV/visualize-$v.png"; echo "$v exit=$?" >> "$EV/visualize.exit"
   done
   ```
   `QSG_VISUALIZE`はQt 5、Qt 6（RHI）で共通。screenshotを`evidence.md`から参照する。`overdraw`は画素ごとの描画回数を出さないので、大きなtranslucent層とviewport外のgeometryを見つける定性的な確認に限り、定量は`performance/rendering-performance.md`の実行手順7のGPU timeで行う。`clip: true`はbatchを分断するので、scroll領域以外のclipを外して`QSG_VISUALIZE=batches`の斜線（unmerged batch）の領域とbatch数が減るか確認する。offscreen passを増やすのは`layer.enabled: true`と`ShaderEffectSource`（MultiEffectの内部を含む）なので、`changes`で毎frame点滅しているlayerを候補にする。`ShaderEffect`自体は通常のrender passの中でmaterialとして描かれ、sourceが`Image`ならoffscreen passは増えない。`ShaderEffect`はfragment costとbatchingの観点で`performance/rendering-performance.md`の実行手順4、7で扱う。
9. QML compile cacheの影響を分離する。compileはcomponentのload時に起き、steady stateのframe間隔には出ないので、指標はframe timeではなく`performance/startup-performance.md`の`startup_engine_to_loaded`、または対象`Loader`の`loaded`までの時間（計装で`loader_loaded_ms`として出す）にする。
   ```bash
   # QML_DISABLE_DISK_CACHE: Qt 5、Qt 6共通。QML_DISK_CACHE: Qt 6.6以降（AOT、qmlc、disk cacheは GLOSSARY.md）
   # 測り方と1 runの定義はperformance/startup-performance.mdの実行手順に従い、conditionだけを変える
   #   condition=nocache     : QML_DISABLE_DISK_CACHE=1
   #   condition=cache-aot   : QML_DISK_CACHE=aot   （6.6以降。AOTのnativeとbytecodeだけ）
   #   condition=cache-qmlc  : QML_DISK_CACHE=qmlc  （6.6以降。host file systemのqmlcだけ）
   ls ~/.cache/<org>/<app>/qmlcache/ | head
   python3 -I "$EV/compare.py" "$EV/measurements.csv" startup_engine_to_loaded raw nocache baseline --stage1
   ```
   `採用可`（cache有効のほうが速い）なら、起動時やLoaderのcompile時間が支配しているので、`qt_add_qml_module`（Qt 6）または`CONFIG += qtquickcompiler`（Qt 5.11以降）で事前compileし、`performance/startup-performance.md`も参照する。6.6以降は`cache-aot`と`cache-qmlc`も比べ、どの層（AOT、qmlc）が効いているかを`decision-log.md`に書く。商用licenseでQt Quick Compiler Extensions（qmlsc）が使える場合は、qmlscの有無も条件として測る。OSSでは使えない（`GLOSSARY.md`の「商用のみのtool・module」）。
10. 改善を1つずつ適用し、採否を決める。当て方とbaselineの取り直しは`performance/measurement-harness.md`の実行手順6、判定は実行手順7の`python3 -I "$EV/compare.py" "$EV/measurements.csv" frame headroom <baseline名> after-<変更名> --k "$K"`で行い、frame間隔の非劣性と`gui_frame_ms`の減少の2本で決める。`採用可`の変更は、採用前に同手順8の3点（`pss`の`run_peak`、screenshotの比較、見た目が変わる変更のdesignerの承認）を確かめる。`reuseItems`はdelegateにmodel以外のpropertyやanimationの状態が残るbugを起こしうるので、scroll後のscreenshotで確かめる。`cacheBuffer`の拡大は`run_peak`を増やす。修正したcomponentを使う画面の一覧を次で出し、他の画面にも効くかの判断材料として報告に添える。
    ```bash
    set -o pipefail
    for c in <修正したComponent名>; do echo "== $c"; grep -rlE --include='*.qml' "(^|[^A-Za-z0-9_.])$c( *\{|\.)" "${SRC:?}" | grep -v "/$c\.qml$"; done | tee "$EV/affected-screens.txt"
    ```
11. hot pathがQt Quick内部（`QQuickItem::polish`、`QQmlBinding::update`、`QV4::`）にあり、application側で回避できない場合は、対象Qt versionのqtdeclarative sourceで該当関数を読み、`evidence.md`にfile:lineとcommitを書く。

## 判定基準
- pass: `measurements.csv`にbaselineとafterの`frame_time`（`run_over15`、`run_p95`）と`gui_frame_ms`が`performance/measurement-harness.md`のrun数以上あり、原因が実行手順2〜9の分類と典型patternの表のいずれかにQML Profilerまたは`QSG_RENDER_TIMING`の数値で結び付いており、採用した変更に`compare.txt`の`採用可`の行と副作用3点の記録がある。
- fail: frame timeに寄与していると実行手順4で照合したbinding loopが残ったまま改善を終えた、frame間隔だけで採否を決めた、またはDebug buildまたは`QT_QML_DEBUG`付きbuildの測定値だけで採否を判断した。
- 未判定: `qmlprofiler`とQt Creatorの両方が使えず、binding単位の分解ができない。その場合は`QSG_RENDER_TIMING`の分類までを報告し、binding単位の特定を「未検証」と書く。render thread側の`QSG_RENDER_TIMING`行が0件の場合も未判定とする。
- 人が確認する3点:
  - `compare.txt`: 採用した変更の最後の行が`採用可`で、`[headroom] gui_frame_ms`の行が`減少`、`[frame非劣性]`の行が`悪化なし`か`改善`である。
  - （PMが確認できる点）要約1行目の修正前後の数値と測定回数が`compare.txt`と同じで、要約4行目の効く画面の数が`affected-screens.txt`の行数と同じか。
  - `binding-loops.txt`と`affected-screens.txt`: 修正前後のbinding loopの件数と、修正したcomponentを使う画面の一覧が報告に書かれている。

## 証拠
- `<evidence-root>/qml-performance/`に保存する。
- `environment.yaml`（必須）: Qt version、render loop、backend、`QT_QML_DEBUG`の有無、`QT_FEATURE_qml_debug`の値、`QML_FORCE_DISK_CACHE`の有無。
- `measurements.csv`（必須）: frame timeのraw sampleと`run_over15`、`run_p95`。
- `evidence.md`（必須）: `profile-top.txt`、`affected-screens.txt`、`qsg-timing-*.log`、`sync-vsync-compare.txt`、`profile.qtd`、`binding-loops.txt`、`qmllint.txt`または`qmllint.json`と`qmllint-categories.txt`、`QSG_VISUALIZE`のscreenshot、`strace.log`へのpath。QML Profilerの上位5件。
- `decision-log.md`（必須）: 分類結果と根拠3点、当てはまった典型pattern、`compiler`のwarningとProfiler上位の照合、試した変更の数、比べたbaselineの名前、採用/却下した変更と`compare.txt`の出力、副作用3点。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Qt 6.11.2）。
判定に使う文言だけに行番号を付け、それ以外はtagとfile、関数名で示す。
- `QT_FEATURE_qml_debug`とdebug service、`QT_ENABLE_QML_DEBUG`: v6.10.2 qtdeclarative src/qml/CMakeLists.txt、src/qml/Qt6QmlProperties.cmake。
- "Frame prepared"、"frame rendered in"の文言と行: `performance/performance-investigation.md`の「根拠（source位置）」。`QSG_RENDER_TIMING`のcategory: v6.10.2 qsgdefaultcontext.cpp。
- debugger中のdisk cache無効、`QML_FORCE_DISK_CACHE`、`QML_DISABLE_DISK_CACHE`、`QML_DISK_CACHE`: v6.10.2 src/qml/doc/src/qmldiskcache.qdoc、実装 src/qml/jsruntime/qv4engine.cpp（`QML_DISK_CACHE`はv6.6.0 qtdeclarative/src/qml/jsruntime/qv4engine.cpp にあり、v6.5.3に無い）。
- "Binding loop detected for property": src/qml/qml/qqmlabstractbinding.cpp `QQmlAbstractBinding::printBindingLoopError()`、v5.15.19:194、v6.5.3とv6.8.3:160、v6.9.3とv6.10.2:159。v6.8.3以降はqqmlbinding.cpp:173にもある。
- qmllint: v5.15.19 tools/qmllint/main.cppの`-U`、v6.5.3とv6.10.2の同fileの`--json`と、categoryごとに`--<category> <level>`のoptionを作る処理（`compiler`は既定で表示しないcategoryなのでhelpに出ない）。JSONの"id"はsrc/qmlcompiler/qqmljslinter.cpp。category名はv6.10.2 src/qmlcompiler/qqmljslogger.cppの`QMLLINT_DEFAULT_CATEGORIES`（`compiler`、`import`、`incompatible-type`、`missing-property`、`unqualified`、`unresolved-type`）、v6.5.3は同fileの`qmlCompiler`。
- "Functions without type annotations won't be compiled": src/qmlcompiler/qqmljsfunctioninitializer.cpp `QQmlJSFunctionInitializer::populateSignature()`、v6.5.3:92、v6.10.2:96。Qt 6.11.2の`qmllint --compiler warning`で`Card.qml:10:5: Could not determine signature of function score: Functions without type annotations won't be compiled [compiler]`が出ることを2026-10-14に確認した。
- `.qtd`のformat（`<event index>`、`<range eventIndex duration>`）: Qt 6.11.2の`qmlprofiler --output`で書いたfileで確認した（2026-10-14）。
- `reuseItems`、`cacheBuffer`: v6.10.2 src/quick/items/qquicklistview.cppのdocumentation。`sourceSize`: src/quick/items/qquickimagebase.cpp `QQuickImageBase::setSourceSize()`。overdrawとclip: src/quick/doc/src/concepts/visualcanvas/scenegraph.qdoc（v6.10.2、Performanceの節）。
- Animator: src/quick/util/qquickanimator_p.h の`QQuickAnimator`と`QQuickOpacityAnimator`、`QQuickRotationAnimator`、`QQuickScaleAnimator`、`QQuickXAnimator`、`QQuickYAnimator`（v5.15.19、v6.10.2）。`Qt.callLater()`: v6.10.2 src/qml/qml/qqmlbuiltinfunctions.cpp `QtObject::callLater()`、v5.15.19 src/qml/qml/qqmldelayedcallqueue.cpp。
- strace: `-f -o`のPIDと`-T`はstrace(1)。
- `QT_QML_DEBUG_NO_WARNING`: v6.10.2 src/qml/debugger/qqmldebug.h。"QML Debugger: Waiting for connection": src/plugins/qmltooling/qmldbg_tcp/qtcpserverconnection.cpp v5.15.19:161、v6.5.3〜v6.9.3:124、v6.10.2:125。"QML Debugger: Ignoring": src/qml/debugger/qqmldebugconnector.cpp v5.15.19:117、v6.5.3〜v6.10.2:81。

## 終了条件
- 完了: 判定基準のpassを満たし、production buildでQML debuggingが無効であることを次の3点で確認した。`QML debugging is enabled. Only use this in a safe environment.`の文言が0件であることは、`QT_QML_DEBUG_NO_WARNING`で文言だけを消せるので、判定に使わない。
  - production buildの`compile_commands.json`に`QT_QML_DEBUG`と`QT_QML_DEBUG_NO_WARNING`のどちらも無い（`grep -cE 'QT_QML_DEBUG(_NO_WARNING)?\b' "$BUILD/compile_commands.json"`が0）。`compile_commands.json`が無い場合は、userの既存build directoryを再configureせず、新しいbuild directoryで`-DCMAKE_EXPORT_COMPILE_COMMANDS=ON`を付けてconfigureする。qmake projectでは`.pro`と生成Makefileの`DEFINES`を同じ文字列でgrepする。
  - CMakeで`QT_ENABLE_QML_DEBUG`のtarget propertyと変数が設定されていない（Qt 6.10以降。`grep -rn 'QT_ENABLE_QML_DEBUG' CMakeLists.txt cmake/ "$BUILD/CMakeCache.txt"`が0件）。
  - production buildを`timeout 30s "$APP" -qmljsdebugger=port:3768 2> "$EV/prod-start.log"`で起動し、同じlogに`READY`等の起動完了の行があり、`QML Debugger: Waiting for connection`が0件である。debuggingが無効なbuildでは`QML Debugger: Ignoring "-qmljsdebugger=`が出るので、その件数も記録する。
- 中断: 症状が再現する操作をuserから得られず、targetでもframe timeのmaxがbaselineの範囲内に収まる。再現手順を依頼して止める。開発PC（offscreen、vnc）で再現しないことは中断条件ではない（採否に使う測定はtargetで行う前提）。Quickでは、再現しなくても手順3〜7の候補の列挙までを行う。
- escalation: hot pathがqtdeclarative内部で、sourceを読んでも意図的な挙動かbugか判断できない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜12時間（QML Profiler用buildとproduction buildの両方を含む）、人の指示と確認 1〜4時間（見た目の変更はdesignerの確認を加える）、承認待ちの暦日 0〜3日（designerの承認）。改善候補の数に比例して延びる（候補ごとに測定し直す）。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=目標（60 fps等）に達したか。`final`と`baseline`の比較の数値で書く、2行目=支配要因（画面部品の再計算、一覧の部品の作り直し、script、同期の読み込み、画像の展開など）の見立てと確度、3行目=暫定策（設定変更で改善するか）、4行目=他の画面に効くか（`affected-screens.txt`）、見た目の変更があるか、designerの承認、5行目=残る改善の工数と暦日、6行目=risk上位3つ（副作用: memory、起動時間、見た目を含む）、7行目=採用するか戻すか、判断者と期限、8行目=担当と次の報告日。1行目の例:「3秒のscrollで落ちたframe 23→2。変更はCard.qmlの3点。memoryと起動時間は悪化なし。Cardを使う4画面に効く。影の見た目が変わるのでdesignerの承認を得た」。数値は`performance/measurement-harness.md`の実行手順6の`final`と`baseline`の比較から取り、p値は付録に回す。
- `COMMON.md`の報告8項目。
- 原因分類（binding / delegate churn / JavaScript / 同期I/O / image / clip・layer / overdraw / Qt内部）、当てはまった典型pattern、根拠。
- QML Profilerの上位5件（file:line、総時間、回数）と、`compiler`のwarningとの照合。候補が複数あるときは、Profilerの総時間の大きい順に並べ、確度を候補ごとに書く。
- before/after表（run数、`run_over15`の合計、`run_p95`のp50/p95、`gui_frame_ms`のp50、`compare.txt`の判定）。
- 修正したcomponentを使う画面の一覧（`affected-screens.txt`）。
- frame timeに寄与しないbinding loopの一覧（修正しなかったもの）。

## 次のPlaybook
- GPU bound、sync bound、batching、texture churnが支配要因なら`performance/rendering-performance.md`へ。`qsg-timing-*.log`と`QSG_VISUALIZE=batches`のscreenshotを渡す。
- compile cacheや初回loadが支配要因なら`performance/startup-performance.md`へ。step 9の比較値を渡す。
- 1回のstallが200 ms以上なら`debugging/investigate-hang-or-ui-freeze.md`へ。`strace.log`の該当行を渡す。`debugging/investigate-hang-or-ui-freeze.md`から画面遷移の一回のstallとして来た場合は適用しない。
- Qt Quick内部のhot pathがbugと疑われる: `debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合は`debugging/investigate-qt-framework-bug.md`へ。このPlaybookでの条件は、`architecture/review-qml-cpp-boundary.md`の該当step（binding loop、ownership、thread）を通したこと、Qt標準のItemだけの固定内容のsceneで再現することである。version条件は、同じLTS系列の最新patch release（商用を含む）で再現すること。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。binding loopは修正候補でありQtのbugの根拠にしない。`profile.qtd`、`perf-report.txt`、`QSG_NO_VSYNC=1`との比較、比較した2つのQt version、該当sourceのfile:lineを渡す。
- 改善にQML/C++境界の設計変更が必要なら`architecture/review-qml-cpp-boundary.md`へ。原因分類と候補を渡す。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
