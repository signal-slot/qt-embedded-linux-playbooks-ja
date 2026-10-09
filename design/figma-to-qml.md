# Figma designをproduction QMLへ落とし込む

## 目的
Figmaのdesignからasset、font、theme値を取り出し、代表画面1つをQt Quickで実装してtarget解像度でFigmaと位置・sizeを比べ、残りの画面に使うcomponent方針を決める。

## 前提条件
- Figma fileへのread accessがある。Figma REST APIを使う場合は、userがpersonal access tokenを環境変数`FIGMA_TOKEN`に設定して渡す。agentはtokenを表示せず、command引数、URL、log、evidenceへ書かない（`COMMON.md`の禁止事項）。credential fileからtokenを読み出さない。
- REST APIが使えない場合は、designerにFigmaのExport機能でSVGとPNG（target devicePixelRatioの倍率）を書き出してもらう。
- 対象Qt version（5.15または6.x）、target解像度、devicePixelRatioが分かっている。
- ImageMagick 7（`magick`、`identify`）がある。無い場合のinstallはuserの承認を得てから行う。
- 特定の有料変換toolは前提にしない。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるstepは7（GPU cost）で、開発PCのoffscreen/vncはsoftware adaptation（`GLOSSARY.md`）なのでframe時間の判定に使わない。手順7のframe時間は`performance/measurement-harness.md`で測るので、そのPlaybookの実行手順1の計装と、代表画面を表示し対象animation（`perfTargetAnimation`）を一定時間動かして自分で終了する測定用option（`--perf-run`）をapplicationに入れる。
- このPlaybookで使うFigma REST APIのendpointとparameter（`GET /v1/files/:key`の`depth`、`GET /v1/files/:key/nodes`の`ids`、`GET /v1/images/:key`の`ids`、`format`（jpg/png/svg/pdf）、`scale`（0.01〜4））は、https://developers.figma.com/docs/rest-api/file-endpoints/ （2026-10-12参照）で確認した。`/v1/images`はfile_content:read scopeが要り、返るimage URLは30日で失効し、32 megapixelを超える画像は縮小される。描画に失敗したnodeの値は`null`になる。tokenは`X-Figma-Token` headerで渡す（https://developers.figma.com/docs/rest-api/personal-access-tokens/ ）。実APIへの要求はtokenが無いので実行していない。初回の応答JSONで構造を確認し、違えば`decision-log.md`に書く。

## 入力
- Figma file key（URLの`/file/<key>/`または`/design/<key>/`部分）と、代表画面のframe名。
- target解像度、DPI、devicePixelRatio、向き、Qt Quick Controlsのstyle（既存projectがあればその設定）。
- 既存のQML component、theme、font licenseの情報。
- 比較のpass基準。主軸は位置とsizeの許容差で、未指定なら±1 px（論理pixel）を置く。文字を含まないiconとassetの領域のpixel差分率は、未指定なら1%を置く。どちらも経験則による仮置きなので、designerとuserに合意を取って`agreement.md`と`decision-log.md`に書く。

## 実行手順
0. 実装を始める前に、designerと境界を決めて`$EV/agreement.md`に表で書く。列は`項目,合意内容,決めた人（designer/developer）,確認するstep`とし、次の7項目を1行ずつ置き、決まらない行は「未決定」と書く。`design/qt-design-studio-workflow.md`の`ownership.md`と同じく、1行に1つの境界を書く。下の表は項目と合意内容の例である。
   | 項目 | 合意内容の例 | 確認するstep |
   |---|---|---|
   | token名の規則 | Figma variable `color/primary/500`を`Theme.colorPrimary500`にする変換規則 | 4（`theme-map.md`） |
   | component variantとQMLの対応 | Figmaのvariant property `State=Pressed`をQMLの`states`の`"pressed"`にするか、`pressed`等のpropertyにするか | 8（`component-plan.md`） |
   | assetかQMLで描くか | 角丸は`Rectangle.radius`、影はassetのPNGか`MultiEffect`（Qt 6.5以降。software adaptationでは描かれない）、伸縮する枠は9-patchのPNGを`BorderImage`の`border.*`で描く | 2、6 |
   | 位置比較の対象 | Figmaのlayer名とQMLの`objectName`を同じ名前にするnodeの一覧（1行1名で`$EV/rect-targets.txt`へ書く） | 6 |
   | pixel比較の対象と閾値 | 文字を含まないiconとassetのnode名（`$EV/pixel-targets.txt`）と差分率の閾値 | 6 |
   | 位置とsizeの許容差 | ±1 px（論理pixel。経験則による仮置き） | 6 |
   | 使うtool | REST API（`FIGMA_TOKEN`）、designerのExport、Figma to Qt、Qt Design StudioのQt Bridge for Figma（既存projectだけ）、Qt Design StudioのAI assistantのどれを使うか | 1、2 |
   Qt Group製のtoolの選択肢は次のとおりである（`GLOSSARY.md`の「Qt Group製品（商用）とその公式page」）。どれを使ってもREST APIとExportの経路はそのまま使え、出力は手順6の矩形比較に同じようにかける。
   - Figma to Qt: Qt Group製のFigma plugin。Figma Communityから無料で入手でき、QML projectを出力する。出力したprojectを開発・配布するときはQtのlicense（OSSか商用）の条件に従う。
   - Qt Bridge for Figma: legacyで、既存projectだけが対象である。Qt Design Studioの製品pageのFAQではQt Design Studio Enterpriseの機能とされる。support終了時期は公開情報で食い違う（同FAQは2028年末、Figma to Qtの製品pageとdocは2030年10月）ので、使う場合は提供元に確認して`decision-log.md`に書く。
   - Qt Design StudioのAI assistant: Figma MCP server経由でFigmaのnodeからUIを生成する（https://doc.qt.io/qtdesignstudio/figma-mcp-tutorial.html 、2026-10-14参照）。出力は手順6の同じ比較にかける。
   Qt Design Studioの機能を使う場合は、userの組織が持つeditionで使えるかと、licenseの条件を確認する。licenseの解釈が必要なら人へ回す（`COMMON.md`の「人間の専門家へ相談すべき条件」）。pluginやBridgeで出したQMLをDesign Studioで編集し続ける場合は、`design/qt-design-studio-workflow.md`を先に実行する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/figma-to-qml"; mkdir -p "$EV"
   test -s "$EV/agreement.md" && grep -c '未決定' "$EV/agreement.md"   # 未決定の行数。0でなければ該当stepの前に決める
   wc -l "$EV/rect-targets.txt" "$EV/pixel-targets.txt"            # 各1行以上。0行なら手順6の比較は未判定になる
   ```
1. 証拠の出力先とtokenのheader fileを用意し、Figma fileのframe一覧を取得する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/figma-to-qml"; mkdir -p "$EV" "$EV/figma"
   SCRATCH="${SCRATCH:?}"; : "${FIGMA_TOKEN:?}" "${FIGMA_FILE_KEY:?}"
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   # printfはshell builtinなのでtokenはprocess引数に出ない。header fileはmode 600。
   ( umask 077; printf 'X-Figma-Token: %s\n' "$FIGMA_TOKEN" > "$SCRATCH/hdr" ); stat -c '%a' "$SCRATCH/hdr"   # 期待: 600
   # 実行確認: curl 8.22.0の`-H @file`でheaderが送られることをlocalのHTTP serverで確認した。
   curl -sS --fail -H @"$SCRATCH/hdr" "https://api.figma.com/v1/files/$FIGMA_FILE_KEY?depth=2" -o "$EV/figma/figma-file.json"
   python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); [print(p["name"], "|", f["id"], f["type"], f["name"], f.get("absoluteBoundingBox",{}).get("width"), f.get("absoluteBoundingBox",{}).get("height")) for p in d["document"]["children"] for f in p.get("children",[])]' "$EV/figma/figma-file.json" | tee "$EV/figma/frames.txt"
   # 実行確認: page "Page 1"の下にFRAME "Home"(1280x720)と"Settings"を持つJSONで
   #   "Page 1 | 1:2 FRAME Home 1280 720" と "Page 1 | 1:3 FRAME Settings None None" が出力された。
   ```
   `depth=2`はpageとその直下のframeまでなので、`frames.txt`に代表画面のframe名とnode idが出ることを確認する。0行ならframeがpage直下に無いので、`depth`を外して取り直す。APIが使えない場合は、designerから受け取ったexport一式を`$EV/figma/`へ置く。
2. assetをexportする。iconとillustrationはSVG、写真やgradientを含むbitmapはPNGで取得する。PNGの`scale`はtargetのdevicePixelRatioに合わせ、Qt側で`@<N>x`の命名が要る場合はその倍率も取得する。
   ```bash
   curl -sS --fail -H @"$SCRATCH/hdr" "https://api.figma.com/v1/images/$FIGMA_FILE_KEY?ids=<node-id>&format=svg" -o "$EV/figma/images-svg.json"
   curl -sS --fail -H @"$SCRATCH/hdr" "https://api.figma.com/v1/images/$FIGMA_FILE_KEY?ids=<node-id>&format=png&scale=<target dpr>" -o "$EV/figma/images-png.json"
   ```
   応答JSONの`images`にあるURLからfileを取得し、`icon-name.svg`、`image-name.png`、`image-name@2x.png`の命名で保存する。Qtはdevice pixel ratioを切り上げた倍率Nから順に`@Nx`、…、`@2x`を探す。dpr 1.25でも`@2x`が読まれる。
   SVGにQt SVGが描けない要素がないか確認する。
   ```bash
   ls "$EV"/figma/*.svg | wc -l     # 1以上であることを先に確認する
   grep -l -E '<clipPath|<foreignObject' "$EV"/figma/*.svg          # Qt 5.15/6.10とも未対応
   grep -l -E '<filter|<mask|<pattern' "$EV"/figma/*.svg            # Qt 5.15のみ未対応
   ```
   該当fileは、PNGへrasterizeするか、designerに要素の削除を依頼する。Qt 6.8以降では、SVGをQt Quickのshape itemで描く`VectorImage`（`import QtQuick.VectorImage`）と、SVGからQMLを生成する`svgtoqml`も選べる（Qt 6.5には無い）。どちらもQt SVGのparserで読むので、上で検出した要素はこれらでも描かれない。最終判定はstep 6の比較で行う。Qt 5は`Qt5::Svg`、Qt 6は`Qt6::Svg`をlinkする。
   SVGを`Image`で表示するときは、`sourceSize`を表示size（`sourceSize.width: width`等）にする。指定しないとSVGの既定size（`width`/`height`属性）でrasterizeしてから拡大するので、ぼける。
3. fontを特定し、licenseと配布可否を確認する。`depth=2`のJSONにはTEXT nodeが入らないので、代表画面のframeをnode単位で取得して抽出する。
   ```bash
   set -o pipefail
   curl -sS --fail -H @"$SCRATCH/hdr" "https://api.figma.com/v1/files/$FIGMA_FILE_KEY/nodes?ids=<frame node-id>" -o "$EV/figma/frame-nodes.json"
   python3 -I - "$EV/figma/frame-nodes.json" <<'PY' | tee "$EV/figma/fonts.tsv"
   import json, sys, collections
   c = collections.Counter()
   def w(n):
       if n.get("type") == "TEXT":
           s = n.get("style", {}); c[(s.get("fontFamily"), s.get("fontWeight"), s.get("fontSize"))] += 1
       for k in n.get("children", []): w(k)
   for v in json.load(open(sys.argv[1]))["nodes"].values(): w(v["document"])
   for k, n in c.most_common(): print(n, *k, sep="\t")
   print("TEXT nodes:", sum(c.values()))
   PY
   # 実行確認: GROUPの下のTEXT(Noto Sans JP 700 24)と直下のTEXT(Roboto 400 14)を持つJSONで2行と"TEXT nodes: 2"が出力された。
   fc-list | grep -i '<family>'
   fc-query --format '%{family} | %{style}\n' <font file>
   ```
   `TEXT nodes: 0`なら、frameのnode idが誤っているので未判定とする。fontごとにlicense（OFL、Apache、商用）と、製品へのbundle可否を`decision-log.md`に書く。bundleする場合はQMLで`FontLoader { source: "qrc:/fonts/<file>.ttf" }`を使い、`QT_LOGGING_RULES="qt.text.font.db=true"`を付けたstep 5の起動logでfallbackが起きていないことを確認する。licenseの解釈が必要ならescalationする。
4. Figma variable（color、spacing、radius、typography）をQMLのthemeへ対応付ける。Variables REST API（`/v1/files/<key>/variables/local`）は、Enterprise orgのfull memberだけが使え、guestは使えない。GETにはfileのview accessとtoken scope `file_variables:read`が要り、条件を満たさない場合は403（"Limited by Figma plan"、"Incorrect account type"、"Invalid scope"）になる（https://developers.figma.com/docs/rest-api/variables/ 、https://developers.figma.com/docs/rest-api/variables-endpoints/ 、2026-10-12参照）。403の場合はdesignerにvariable一覧をJSONまたはCSVで書き出してもらう。
   QML側は`pragma Singleton`の`Theme.qml`を1つ作り、variable名とproperty名の対応表を`theme-map.md`に書く。Qt 6は`set_source_files_properties(Theme.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)`で`qt_add_qml_module`に登録し、Qt 5.15は`qmldir`に`singleton Theme 1.0 Theme.qml`を書く。
   ```bash
   set -o pipefail
   find "${SRC:?}" -name '*.qml' | wc -l      # 1以上を確認する
   grep -rnE --include='*.qml' --exclude='Theme.qml' '"#[0-9a-fA-F]{3,8}"' "$SRC" | tee "$EV/hardcoded-colors.txt" | wc -l
   ```
   代表画面の実装後、2行目の値が0であることを確認する。
5. 代表画面を実装し、target解像度で起動する。presentation（`.qml`のvisual tree）とproduct logic（C++ modelやstate）を分け、画面のQMLはTheme、asset、modelのpropertyだけを参照する。Windowの`width`/`height`はtarget解像度に固定する。起動には`qml` tool（Qt 5.15/6の両方にある）を使う。`qmlscene`はQt 6では非推奨で、起動時に`qmlscene is deprecated and will be removed in a future version of Qt. Please use qml instead.`を出す。
   ```bash
   # logだけを見る起動（offscreen）。描画を見る場合はQT_QPA_PLATFORM=vnc:size=<W>x<H>:port=5901にしてuserがVNC viewerで見る。
   QT_QPA_PLATFORM=offscreen QT_LOGGING_RULES="qt.scenegraph.time.renderloop=true;qt.text.font.db=true" timeout 30s qml -I <import path> <Screen>.qml > "$EV/run-screen.log" 2>&1; echo "exit=$?" >> "$EV/run-screen.log"
   grep -m1 -E 'frame rendered in|Frame rendered with' "$EV/run-screen.log" || echo "frame未描画: 起動失敗"
   # 起動確認の文言のversion差は「根拠（source位置）」に書いた。
   # 実行確認: 6.10.2 gcc_64のqmlをoffscreenとvnc:size=320x180:port=5901で起動し、どちらもsoftware loopの行が出た。
   # exit=124はtimeoutによる終了で、起動成功とは別に記録する。
   ```
   high DPIは、Qt 6では既定で有効、Qt 5.15では`QT_ENABLE_HIGHDPI_SCALING=1`または`Qt::AA_EnableHighDpiScaling`が必要である。
6. Figmaと位置・sizeを比べる。合否の主軸はnodeごとの矩形の比較であり、FigmaとQtはglyphのrasterizeが違うので、文字を含む画面全体のpixel差分は合否に使わない（経験則）。
   Qt側は、`$SCRATCH`に置いた画面のcopyのroot Item（`id: root`、`objectName`は空）に次を足し、`objectName`を持つItemの矩形を`mapToItem(null, 0, 0, width, height)`でscene座標（論理pixel）として出し、同時にscreenshotを取る。
   ```qml
   function dumpRects(it) {
       if (it.objectName !== "") {
           var r = it.mapToItem(null, 0, 0, it.width, it.height)
           console.log("rect\t" + it.objectName + "\t" + r.x + "\t" + r.y + "\t" + r.width + "\t" + r.height + "\t" + it.visible)
       }
       for (var i = 0; i < it.children.length; ++i) dumpRects(it.children[i])
   }
   Timer { interval: 1500; running: true
       onTriggered: {
           var o = root.mapToItem(null, 0, 0, root.width, root.height)
           console.log("rect\t__root__\t" + o.x + "\t" + o.y + "\t" + o.width + "\t" + o.height + "\ttrue")
           root.dumpRects(root)
           root.grabToImage(function(r) { console.log("grab saved", r.saveToFile("<$EVの絶対path>/qt-home.png")); Qt.quit() })
       }
   }
   // 実行確認: 6.11.2の/usr/lib64/qt6/bin/qml、offscreen、QT_SCALE_FACTOR=2で、320x180のWindowの各Itemの矩形（論理pixel）と
   //   "grab saved true"、640x360のPNGを得た。mapToItemの値はQT_SCALE_FACTORを変えても論理pixelのままだった。
   ```
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/figma-to-qml"; mkdir -p "$EV"; SCRATCH="${SCRATCH:?}"
   # offscreenではdevicePixelRatioが1なので、targetのdprをQT_SCALE_FACTORで与える。grabToImageの画像sizeはitem size × effectiveDevicePixelRatioになる。
   QT_QPA_PLATFORM=offscreen QT_SCALE_FACTOR=<target dpr> timeout 30s qml -I <import path> "$SCRATCH/<Screen>-grab.qml" 2>&1 | tee "$EV/grab.log"; grep -q 'grab saved true' "$EV/grab.log" || echo "grab失敗: 未判定"
   grep -c $'rect\t' "$EV/grab.log"   # 2以上（__root__と1件以上）。1以下ならobjectNameが無いので未判定
   ```
   Figma側は、step 3で取った`frame-nodes.json`の各nodeの`absoluteBoundingBox`を使う。`absoluteBoundingBox`はcanvas全体の座標なので、frameの`absoluteBoundingBox`の`x`/`y`を引いてframe相対にする。Qt側も`__root__`の位置を引いてroot相対にする。Figmaのframeを物理pixelで描いた場合（frame幅がQMLのroot幅の2倍等）は、frame幅÷root幅をscaleとしてFigmaの値を割る。縦と横のscaleが違えば未判定とする。`visible: false`のFigma nodeと`visible`がfalseのItemは比べない。TEXT nodeの幅と高さはfontのmetricsで変わるので位置だけを比べる（経験則）。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/figma-to-qml"; mkdir -p "$EV"; SCRATCH="${SCRATCH:?}"
   cat > "$SCRATCH/rect-compare.py" <<'PY'
   import json, re, sys, csv
   def undecided(msg): print(msg + ": 未判定", file=sys.stderr); sys.exit(2)
   # 使い方: rect-compare.py <frame-nodes.json> <frame node-id> <qml probe log> <tol px> <out.csv> <targets.txt>
   nodes, fid, qlog, tol, out = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4]), sys.argv[5]
   targets = [l.strip() for l in open(sys.argv[6], encoding="utf-8") if l.strip()]
   if not targets: undecided("targets.txt is empty")
   d = json.load(open(nodes)).get("nodes", {})
   if fid not in d: undecided(f"node {fid} not in {nodes}")
   frame = d[fid]["document"]
   fb = frame["absoluteBoundingBox"]
   fig, dup = {}, set()
   def walk(n, hidden):
       hidden = hidden or n.get("visible", True) is False
       b = n.get("absoluteBoundingBox")
       if n is not frame and b and not hidden:
           if n["name"] in fig: dup.add(n["name"])
           fig[n["name"]] = (n["type"], b["x"] - fb["x"], b["y"] - fb["y"], b["width"], b["height"])
       for c in n.get("children", []): walk(c, hidden)
   walk(frame, False)
   qml, root = {}, None
   for line in open(qlog, encoding="utf-8", errors="replace"):
       m = re.search(r"rect\t([^\t]+)\t([-\d.e]+)\t([-\d.e]+)\t([-\d.e]+)\t([-\d.e]+)\t(true|false)", line)
       if not m: continue
       name, x, y, w, h = m.group(1), *map(float, m.groups()[1:5])
       if name == "__root__": root = (x, y, w, h); continue
       if m.group(6) == "false": continue
       if name in qml: dup.add(name)
       qml[name] = (x, y, w, h)
   if root is None: undecided("__root__ line not found")
   # Figmaのframe幅とQMLのroot幅の比をscaleとする（Figmaを物理pixelで描いた場合は2等）。
   sx, sy = fb["width"] / root[2], fb["height"] / root[3]
   if abs(sx - sy) > 1e-3: undecided(f"scale mismatch sx={sx} sy={sy}")
   n = {"pass": 0, "fail": 0, "missing": 0}
   with open(out, "w", newline="") as f:
       wr = csv.writer(f, lineterminator="\n"); wr.writerow(["name", "figma_type", "fx", "fy", "fw", "fh", "qx", "qy", "qw", "qh", "max_abs_diff", "result"])
       for name in targets:
           if name in dup: wr.writerow([name] + [""] * 10 + ["duplicate"]); n["missing"] += 1; continue
           if name not in qml or name not in fig:
               wr.writerow([name] + [""] * 10 + ["missing_in_" + ("qml" if name not in qml else "figma")]); n["missing"] += 1; continue
           t, fx, fy, fw, fh = fig[name]
           fr = (fx / sx, fy / sy, fw / sx, fh / sy)
           qr = (qml[name][0] - root[0], qml[name][1] - root[1], qml[name][2], qml[name][3])
           # TEXTはglyph metricsで幅と高さが変わるので位置だけを比べる（経験則）。
           idx = (0, 1) if t == "TEXT" else (0, 1, 2, 3)
           d = max(abs(fr[i] - qr[i]) for i in idx)
           r = "pass" if d <= tol else "fail"; n[r] += 1
           wr.writerow([name, t] + [round(v, 2) for v in fr + qr] + [round(d, 2), r])
   print(f"scale={sx:g} targets={len(targets)} pass={n['pass']} fail={n['fail']} missing={n['missing']}")
   sys.exit(2 if n["pass"] + n["fail"] == 0 else (1 if n["fail"] or n["missing"] else 0))
   PY
   python3 -I "$SCRATCH/rect-compare.py" "$EV/figma/frame-nodes.json" '<frame node-id>' "$EV/grab.log" <許容差px> "$EV/rects.csv" "$EV/rect-targets.txt" | tee "$EV/rect-summary.txt"
   echo "exit=${PIPESTATUS[0]}" >> "$EV/rect-summary.txt"   # 0: 全件pass、1: failまたはmissingあり、2: 未判定
   # 実行確認（2026-10-14、Qt 6.11.2のqml、Python 3）: 上のQMLと、frameをcanvasの(1000,2000)に置いたダミーのframe-nodes.json（scale 1と2）で、
   #   許容差1 pxのとき、2 pxずらしたbuttonだけがfail（max_abs_diff=2.0）、幅の違うTEXTはpass、Figmaに無い名前はmissing_in_qml、exit=1。
   #   rootをWindow内の(10,20)に置いてもframe相対の値は一致した。targetsが空、__root__行が無い、node idが無い場合はexit=2。
   ```
   `rects.csv`の`result`が`fail`の行は、`fx..fh`と`qx..qh`のどちらがずれているかを見て、anchorsやmarginの実装を直すか、Figma側の誤りとしてdesignerに返す。`missing_in_*`と`duplicate`は名前の規則（手順0）の不一致なので、規則に合わせて直してから測り直す。
   pixel差分は、`pixel-targets.txt`のiconとassetの領域に限る。Qt側の矩形（論理pixel）にdevicePixelRatioを掛けて切り出す。Figma側はframeを`scale`をtargetのdevicePixelRatioにしてPNGでexportし、`figma-home.png`として置く。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/figma-to-qml"; mkdir -p "$EV"; dpr=<target dpr>
   # 色空間とalphaを揃える。grayscale PNGとsRGB PNGをそのまま比べると差分が0になる例がある（ImageMagick 7.1.2-32で確認）。
   for f in figma-home qt-home; do magick "$EV/$f.png" -background white -alpha remove -colorspace sRGB "PNG24:$EV/$f-n.png"; done
   identify -format '%f %wx%h %[colorspace]\n' "$EV/figma-home-n.png" "$EV/qt-home-n.png" | tee "$EV/sizes.txt"
   awk -F, -v d="$dpr" 'NR==FNR{t[$1]=1; next} FNR>1 && ($1 in t) && $12=="pass"{printf "%s %dx%d+%d+%d\n", $1, $9*d+0.5, $10*d+0.5, $7*d+0.5, $8*d+0.5}' "$EV/pixel-targets.txt" "$EV/rects.csv" > "$EV/crop-regions.txt"
   wc -l < "$EV/crop-regions.txt"   # 1以上。0なら位置比較でpassした対象が無いので未判定
   while read -r name geo; do
     for f in figma-home qt-home; do magick "$EV/$f-n.png" -crop "$geo" +repage "$EV/crop-$name-$f.png"; done
     # 差分pixel率（0〜1）。-threshold 0は1階調でも違えば差分とする。
     r=$(magick "$EV/crop-$name-figma-home.png" "$EV/crop-$name-qt-home.png" -compose difference -composite -colorspace gray -threshold 0 -format '%[fx:mean]' info:)
     echo "$name $geo $r"
   done < "$EV/crop-regions.txt" | tee "$EV/crop-diff.txt"
   # 実行確認（7.1.2-32）: 640x360のgrabと、iconの中の9x9 pixelだけ色を変えた画像で、icon 48x48+52+132の差分率0.0351562（81/2304）。
   ```
   `sizes.txt`の2つのsizeが一致してから比べる。違う場合は比較せず、Figmaの`scale`とtargetのdevicePixelRatioを見直す。`crop-diff.txt`の各値を`measurements.csv`へ書く（`metric=asset_pixel_diff_ratio,unit=ratio,condition=<name>,stat=raw`）。
   画面全体は、designerが`figma-home-n.png`と`qt-home-n.png`を重ね合わせて目視で確認し、確認した人、日付、指摘を`decision-log.md`に書く。重ね合わせ用の差分画像は次で作る。
   ```bash
   EV="${EVIDENCE_ROOT:?}/figma-to-qml"; mkdir -p "$EV"
   magick "$EV/figma-home-n.png" "$EV/qt-home-n.png" -compose difference -composite "$EV/diff-home.png"
   ```
   offscreenはsoftware backendで描くので、GPU backendとの描画差（antialiasing、shader effect）は比較に含まれない。target上のgrabと比べる場合はtargetのQPAで同じcopyを実行する。
7. GPU costを確認する。target上でtargetのQPA（eglfs等）を使い、targetが無ければ未判定とする。測定の手順は`performance/measurement-harness.md`に従い、このPlaybookに固有なのは次の3点である。
   - `--perf-run`は、代表画面を表示して`perfTargetAnimation`を一定時間動かして終了する。
   - `condition`は`screen`にする。
   - pass条件はframeSwapped間隔（`frame_time`のraw）のp95 ≤ 1.5×refresh間隔、かつ`run_over15`のrun中央値が0である（判定基準）。
   ```bash
   # target上で実行する。QT_QPA_PLATFORMはtargetの既定に任せる。
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/figma-to-qml"; mkdir -p "$EV"
   export EVIDENCE_ROOT PLAYBOOK_NAME=figma-to-qml APP="${APP:?}"
   # measure.shは、performance/measurement-harness.mdの実行手順2のheredocを、EVをこのdirectoryにして実行して置く。
   test -x "$EV/measure.sh" || echo "measure.sh無し: measurement-harnessの実行手順2を先に実行する"
   [ -f "$EV/measurements.csv" ] || echo 'metric,unit,run,value,condition,stat,timestamp' > "$EV/measurements.csv"
   # run数とwarm-upはmeasurement-harnessの実行手順5に従う（ここでは30 runの例）。
   for i in $(seq 1 30); do "$EV/measure.sh" frame_time "$i" screen || echo "run $i rc=$?" >> "$EV/run-failures.txt"; done
   hz=$(awk '$1=="refresh_hz"{print $2; exit}' "$EV/raw/frame_time-screen-1.log")
   awk -F, '$1=="frame_time" && $5=="screen" && $6=="raw"{print $4}' "$EV/measurements.csv" | sort -n \
     | awk -v hz="$hz" '{a[NR]=$1} END{if(NR<60||hz+0<=0){print "n="NR" hz="hz": 未判定"; exit 1} printf "raw n=%d p95=%s limit(1.5x)=%.3f\n", NR, a[int(NR*0.95+0.5)], 1.5*1000/hz}' | tee "$EV/frame-summary.txt"
   awk -F, '$1=="frame_time" && $5=="screen" && $6=="run_over15"{print $4}' "$EV/measurements.csv" | sort -n \
     | awk '{a[NR]=$1} END{if(NR==0){print "run_over15 n=0: 未判定"; exit 1} printf "run_over15 runs=%d median=%s max=%s\n", NR, a[int(NR*0.5+0.5)], a[NR]}' | tee -a "$EV/frame-summary.txt"
   ```
   `refresh_hz`が0ならdisplayの仕様値をuserに確認して`decision-log.md`に書き、その値で`limit`を計算する。条件を満たさない場合は、`performance/performance-investigation.md`の実行手順5（`QSG_RENDER_TIMING`の段階logと`QSG_NO_VSYNC=1`のrunの比較）を、`EV`をこのdirectoryにして実行する。`sync+render`はswapとGPUの実行時間を含まないので、分類にだけ使う。分類はその実行手順5の表に従い、`sync-vsync-compare.txt`の2行と判断を平易に書いた1段落を`decision-log.md`に貼る。
   overdrawはtarget上で`QSG_VISUALIZE=overdraw timeout 30s "$APP" > "$EV/overdraw.log" 2>&1`で見る（software adaptationでは表示されない）。sceneを3D表示してopaqueを緑、translucentを赤で描く定性的な表示で、画素ごとの描画回数は出ない。eglfsのtargetにはscreenshot toolが無いので、測定用optionで`QQuickWindow::grabWindow()`の画像を`$EV`へ保存する。大きなtranslucent層（透明Rectangleの重ね、不要な`layer.enabled`）を`evidence.md`に列挙するにとどめ、合否には上のframe時間を使う。
8. 代表画面で使ったcomponentと、Figma component名との対応を`component-plan.md`に書き、残りの画面に流用できるもの、新規に必要なものを分ける。
9. tokenのheader fileを削除する。
   ```bash
   rm -f "$SCRATCH/hdr"; test ! -e "$SCRATCH/hdr" && echo "hdr removed"
   ```

## 判定基準
- pass: `agreement.md`に手順0の7項目があり、「未決定」の行が0である。
- pass: `rect-summary.txt`が`exit=0`で、`rects.csv`の`rect-targets.txt`の全nodeが`pass`（`max_abs_diff`が合意した許容差以下）である。
- pass: `sizes.txt`の2つのsizeが一致し、`crop-diff.txt`の全行の差分率が合意した閾値以下で、画面全体の重ね合わせをdesignerが確認した記録が`decision-log.md`にある。
- pass: `hardcoded-colors.txt`が0行（QML fileが1件以上ある状態で）で、全assetとfontのlicense可否が`decision-log.md`にある。
- pass: target解像度で、`frame-summary.txt`のframeSwapped間隔（`frame_time`のraw、sample 60以上）のp95 ≤ 1.5×refresh間隔（60 Hzなら25 ms）、かつ`run_over15`のrun中央値が0である。1.5倍は`GLOSSARY.md`の`run_over15`の定義に合わせた値、中央値0は経験則による仮置きで、userと合意して`decision-log.md`に書く。`sync+render`はpass/failに使わず、分類にだけ使う。
- fail: Qt SVGで描けないassetが残っている、またはfontのbundleがlicense上できない。
- fail: `rects.csv`に`fail`、`missing_in_*`、`duplicate`の行が残っている。
- fail: `crop-diff.txt`のiconやassetの差分率が閾値を超える。
- fail: 上のframe時間の条件を満たさない。p95がrefresh間隔の2倍以下なら手順7の分類に従って最適化し、2倍を超える場合はescalationする（2倍は経験則による仮置き。userと合意して`decision-log.md`に書く）。
- 未判定: target解像度のhardwareやdisplayがなく、開発PCのoffscreen/vncでしか比較していない。開発PCの値で報告し、target未検証と書く。frame時間はsoftware backendの値なので判定に使わない。
- 未判定: `TEXT nodes: 0`、SVGが0件、`rect-summary.txt`が`exit=2`、`crop-regions.txt`が0行、frame時間のsampleが60未満、`run_over15`の行が無い、`grab saved true`が出ない。
- 人が確認する3点:
  - （PMが確認できる点）`rects.csv`の`result`列でpassとfailの数の和が全行数と一致し、passの割合が要約1行目と同じか。`decision-log.md`にdesignerが重ね合わせで確認した記録（名前と日付）があるか。
  - `frame-summary.txt`の`p95`が`limit(1.5x)`以下で、`run_over15`の`median`が0か。
  - `decision-log.md`の各fontとassetにlicenseとbundle可否が書かれ、`hardcoded-colors.txt`が0行で、`crop-diff.txt`の各値が閾値以下か。

## 証拠
- `<evidence-root>/figma-to-qml/environment.yaml`: Qt version、Controls style、target解像度、devicePixelRatio、ImageMagick version。
- `evidence.md`: 実行したcommand、node id、SVGのcheck結果、screenshot・diff画像へのpath。Figma file名とframe名は製品codenameを含みうるので、`COMMON.md`の秘密情報のmaskに従ってmaskする。
- `measurements.csv`: `asset_pixel_diff_ratio`、`frame_time`のraw、`run_p95`、`run_over15`。
- `decision-log.md`: 許容差と閾値、designerの重ね合わせ確認、font license判断、rasterizeしたasset、theme対応の判断、API応答の構造の違い。
- `agreement.md`、`rect-targets.txt`、`pixel-targets.txt`、`theme-map.md`、`component-plan.md`、`figma/`（export一式、`frames.txt`、`fonts.tsv`、`frame-nodes.json`）、`grab.log`、`rects.csv`、`rect-summary.txt`、`sizes.txt`、`crop-regions.txt`、`crop-diff.txt`、`crop-*.png`、`diff-home.png`、`raw/`、`frame-summary.txt`、`sync-vsync-compare.txt`（分類を行った場合）。tokenとheader fileは保存しない。
- 必須: `environment.yaml`、`evidence.md`、`measurements.csv`、`decision-log.md`、`agreement.md`、`theme-map.md`、`component-plan.md`、`rects.csv`、`rect-summary.txt`、`sizes.txt`、`crop-diff.txt`。

### 根拠（source位置）
- 検証状況: source照合済み。
参照日を書いていないURLの参照日は2026-10-14。
判定に使うlog・warningの文言だけをfile:lineで書き、それ以外はfile名と関数名で書く。frame時間の計装と段階logの文言の根拠は、`performance/measurement-harness.md`と`performance/performance-investigation.md`にある。
- 起動確認の文言: software adaptationの"Frame rendered with 'software' renderloop in"は6.10.2 qtdeclarative/src/quick/scenegraph/adaptations/software/qsgsoftwarerenderloop.cpp:180、5.15.19 :208。GPU backendのQt 6 "frame rendered in"は6.10.2 qsgthreadedrenderloop.cpp:841（6.5.3 :794、6.8.3 :824、6.9.3 :841）、Qt 5.15 "Frame rendered with 'threaded' renderloop in"は5.15.19 同:906。
- `qmlscene`の非推奨warning "qmlscene is deprecated and will be removed in a future version of Qt. Please use qml instead."（category `qt.tools.qmlscene.deprecated`）: 6.10.2 qtdeclarative/tools/qmlscene/main.cpp:411（6.5.3、6.8.3、6.9.3も:411）。5.15.19のqmlsceneには無い。
- `@Nx`の探索開始倍率: qtbase/src/gui/image/qicon.cppの`qt_findAtNxFile()`が`qCeil(targetDevicePixelRatio)`から`@2x`まで降順に探す（5.15.19、6.10.2）。
- Qt SVGの要素: 6.10.2 qtsvg/src/svg/qsvghandler.cppはfilter、mask、patternをTiny12FeaturesOnlyでなければ生成し、clipPathの生成関数は無く、foreignObjectは読み飛ばす。5.15.19 qsvghandler.cppにはfilter/mask/patternの生成関数が無い。
- SVGを`Image`で読むときのsize: qtsvg/src/plugins/imageformats/svg/qsvgiohandler.cppの`QSvgIOHandler::read()`は、scaled size（`Image.sourceSize`）が無ければ`defaultSize()`で描く（5.15.19、6.10.2）。
- `VectorImage`と`svgtoqml`: 6.8.3 qtdeclarative/src/quickvectorimage（URI `QtQuick.VectorImage`、`\since 6.8`）とtools/svgtoqml。6.5.3には無い。生成器のqtdeclarative/src/quickvectorimage/generator/qsvgvisitorimpl.cppは`QSvgTinyDocument`（Qt SVG）を読む。
- `qt.text.font.db`: 5.15.19と6.10.2のqtbase/src/gui/text/qfontdatabase.cppの`Q_LOGGING_CATEGORY`。
- `mapToItem(item, x, y, width, height)`: 5.15.19と6.10.2のqtdeclarative/src/quick/items/qquickitem.cppのQML向けの`QQuickItem::mapToItem()`。`item`がnullならroot QML viewの座標へ写す（同docの記述）。
- `grabToImage`の画像size: 6.10.2 qtdeclarative/src/quick/items/qquickitemgrabresult.cppの`QQuickItemGrabResult`（item size × `effectiveDevicePixelRatio`）。
- `MultiEffect`: 6.5.3 qtdeclarative/src/effects/qquickmultieffect.cpp。`BorderImage`の`border.*`: 5.15.19 qtdeclarative/src/quick/items/qquickborderimage.cpp。
- `QSG_VISUALIZE`: 6.10.2 qtdeclarative/src/quick/items/qquickwindow.cppで読む。overdrawの表示はqtdeclarative/src/quick/doc/src/concepts/visualcanvas/scenegraph.qdocの記述。`QQuickWindow::grabWindow()`: qquickwindow.h。
- Qt Bridge for Figma: https://doc.qt.io/qtdesignstudio/figmaqtbridge.html （2026-10-14参照）。doc pageにはeditionの記述が無く"Available under certain Qt licenses"とだけあり、新規projectにはFigma to Qtを使うようNoteにある。editionとsupport終了時期は、Qt Design StudioとFigma to Qtの製品page（URLは`GLOSSARY.md`の「Qt Group製品（商用）とその公式page」）のFAQ（2026-10-14参照）による。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存され、`$SCRATCH/hdr`が削除されている。
- 中断: Figma fileにaccessできず、exportも入手できない。
- 中断: target解像度とFigma frame sizeが一致せず、designerの判断が必要。
- escalation: font licenseや第三者assetのlicense解釈が必要。
- escalation: 代表画面でframeSwapped間隔のp95がrefresh間隔の2倍を超え、design変更（effect削減等）が必要。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜12時間、人の指示と確認 2〜4時間（designとの見た目の照合を含む）、承認待ちの暦日 1〜5日（Figmaのaccess権とdesignerの確認待ち）。実装する画面とcomponentの数に比例して延びる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=代表画面がdesignどおりの位置と大きさで描けたか（`rects.csv`のpassの割合）と、描画が間に合ったか、2行目=この作業が証明しないこと（代表画面以外の画面、試していない解像度）、3行目=本番との環境差（試した機器と解像度が量産機と同じか）、4行目=残りの画面に使う部品の方針と、fontと画像のlicenseの懸念、5行目=残りの画面の工数と暦日、font購入などの外部費用の要否、6行目=risk上位3つ（designとのずれ、描画の遅れ、license）、7行目=部品の方針で進めるか、designerの承認、判断者と期限、8行目=担当と次の報告日。
- 代表画面（QML、asset、Theme.qml）のpath、位置とsizeの比較結果（`rects.csv`の要約）、asset領域のpixel差分、designerの重ね合わせ確認の結果。
- designerとの合意表（`agreement.md`）。
- component方針（`component-plan.md`）。
- asset/font/GPU上の注意点（rasterizeしたasset、fallbackするfont、overdraw箇所）。

## 次のPlaybook
- 残りの画面を実装し品質をreviewする場合は`design/ui-ux-implementation-review.md`へ。screenshotと`theme-map.md`を引き継ぐ。
- frame時間の条件を満たさない場合は、手順7の分類に従い`performance/rendering-performance.md`（render、sync、GPU）か`performance/qml-performance.md`（polish、animations）へ。`measurements.csv`、`measure.sh`、`sync-vsync-compare.txt`と、performance-investigationの実行手順5の段階logを引き継ぐ。
- designerがQt Design Studioで編集を続ける場合（Figma to QtやQt Bridge for Figmaの出力を編集する場合を含む）は`design/qt-design-studio-workflow.md`へ。`component-plan.md`と`agreement.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
