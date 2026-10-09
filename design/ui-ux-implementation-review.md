# Qt UI/UX実装品質をreviewする

## 目的
好みではなく、accessibility、keyboard/touch操作、scaling、localization、device適応性に影響する実装問題を、Qt APIとtoolと実測で再現可能に見つける。

## 前提条件
- 対象applicationをDebug buildで起動できる。build directoryは`$SCRATCH`配下に作る。
- Linux desktopでAT-SPIのa11y busが動いていて、`python3 -I -c 'import gi; gi.require_version("Atspi","2.0"); from gi.repository import Atspi'`が成功する。失敗する場合はaccessibility treeの自動dumpを「未判定」とし、他OSではWindowsのAccessibility Insights / Inspect、macOSのAccessibility Inspectorの画面を人が確認する。
- 対象Qtが`QT_LINUX_ACCESSIBILITY_ALWAYS_ON`を解釈するAT-SPI bridge付きでbuildされている。distribution版Qtはbridgeを外してbuildされている場合があり、step 2でapplicationがbusに現れなければ「未判定」とする。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookでtarget限定になるstepは8（touch target）と9（hardware key）である。
- AT-SPI bridgeを作るのはxcbとwaylandのplatform pluginだけで、offscreen、vnc、eglfsでは作られない。そのためstep 2、3、10のaccessibility検査はhostの画面（xcb/wayland）を使う。hostの画面で起動する前にuserの許可を得て、許可が無ければこれらのstepは「未判定」とする。
- eglfsで動く製品では、target上にAT-SPIのa11y treeが存在しない。step 2、3、10は「対象外（eglfsにAT-SPI bridgeが無い）」と`decision-log.md`に記録し、touch target（step 8）、hardware key（step 9）、contrast（step 7）、pseudo translation（step 6）を優先して実施する。製品にscreen reader要件がある場合は、QPAの選択自体をescalationする。
- ImageMagick 7（`magick`）、`lupdate`/`lrelease`がある。無い場合のinstallはuserの承認を得てから行う。
- 対象codeの変更はしない。指摘のみを成果物にする。focus順の記録等で一時的なcodeを足す場合は`git worktree add "$SCRATCH/uiux-wt"`で作ったworktreeで行う。

## 入力
- 対象画面の一覧と、reference design（あれば）。
- 対象repositoryのpath（`SRC`）、buildしたapplicationの絶対path（`APP`）、scratch directory（`SCRATCH`）。
- target device（解像度、物理size、devicePixelRatio、touch有無、hardware key、input method）。
- 対応locale（RTL言語の有無）と、projectのTheme（font scale、animation時間）の定義場所。
- `design/figma-to-qml.md`を先に実行した場合は`theme-map.md`とscreenshot。

## 実行手順
1. 証拠の出力先を初期化し、静的に走査する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/ui-ux-implementation-review"; mkdir -p "$EV"
   SRC="${SRC:?}"; SCRATCH="${SCRATCH:?}"; APP="${APP:?}"
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」（lupdate、lrelease）
   find "$SRC" -name '*.qml' > "$EV/qml-files.txt"
   test -s "$EV/qml-files.txt" || echo "QML fileが0件: 静的走査は対象なし"
   grep -rnE --include='*.qml' 'activeFocusOnTab|KeyNavigation\.|focusPolicy' "$SRC" > "$EV/focus-props.txt"
   grep -rnE --include='*.qml' 'text:\s*"' "$SRC" | grep -vE 'qsTr|qsTrId' > "$EV/untranslated.txt"
   grep -rnE --include='*.qml' 'duration:\s*[0-9]+' "$SRC" > "$EV/hardcoded-duration.txt"
   grep -rnE --include='*.qml' 'LayoutMirroring\.(enabled|childrenInherit)' "$SRC" > "$EV/layout-mirroring.txt"
   wc -l "$EV"/focus-props.txt "$EV"/untranslated.txt "$EV"/hardcoded-duration.txt "$EV"/layout-mirroring.txt
   ```
   `untranslated.txt`は未翻訳文字列、`hardcoded-duration.txt`はtheme値を参照しないanimation時間の候補である。
   Qt Quick Controlsは`text`（ComboBoxは表示文字列、GroupBox/Pageは`title`）から`Accessible.name`を暗黙に設定するので、静的走査は「`text`も`Accessible.name`も無いcontrol」に絞る。Slider、SpinBox、TextField等の入力controlは暗黙のnameを持たないので`Accessible.name`の有無だけを見る。
   ```bash
   cat > "$SCRATCH/a11y-scan.py" <<'PY'
   import re, sys, pathlib
   BTN = "Button|ToolButton|RoundButton|DelayButton|CheckBox|RadioButton|Switch|TabButton|MenuItem|ItemDelegate|CheckDelegate|RadioDelegate|SwitchDelegate"
   INP = "Slider|RangeSlider|SpinBox|Dial|TextField|TextArea"
   pat = re.compile(r"(?<![\w.])(%s|%s)\s*\{" % (BTN, INP))
   found = flagged = 0
   for f in sys.argv[1:]:
       src = pathlib.Path(f).read_text(encoding="utf-8", errors="replace")
       for m in pat.finditer(src):
           i, depth, top = m.end(), 1, []
           while i < len(src) and depth:
               ch = src[i]
               if ch == "{": depth += 1
               elif ch == "}": depth -= 1
               elif depth == 1: top.append(ch)
               i += 1
           body = "".join(top); found += 1
           has_name = re.search(r"Accessible\.name\s*:", body)
           has_text = re.search(r"(?<![\w.])text\s*:", body) and re.match("(%s)$" % BTN, m.group(1))
           if not (has_name or has_text):
               flagged += 1
               print(f"{f}:{src.count(chr(10), 0, m.start()) + 1}: {m.group(1)} has neither text nor Accessible.name")
   print(f"controls={found} flagged={flagged}", file=sys.stderr)
   PY
   xargs -r -a "$EV/qml-files.txt" python3 -I "$SCRATCH/a11y-scan.py" > "$EV/a11y-static.txt" 2> "$EV/a11y-static-count.txt"
   cat "$EV/a11y-static-count.txt"
   # 実行確認: Button{text}, Button{icon only}, Slider{}, Slider{Accessible.name}, TextField{} の5件で controls=5 flagged=3
   ```
   `a11y-static-count.txt`の`controls=`の合計が0なら、この走査は「対象なし」でありpassに数えない。`a11y-static.txt`の各行は、step 2のtreeで同じcontrolのnameが空かを確認してから`findings.md`へ書く。
2. accessibility treeをdumpする。Orcaの読み上げは音声でagentが観測できないので、判定はAT-SPI treeのname/role/stateで行う。
   ```bash
   set -o pipefail
   # Qtが読む設定はorg.a11y.StatusのIsEnabled/ScreenReaderEnabled
   busctl --user get-property org.a11y.Bus /org/a11y/bus org.a11y.Status IsEnabled | tee "$EV/a11y-bus.txt"
   # 期待出力: "b true" または "b false"。busが無いとerrorになり、その場合は未判定。
   # userの許可を得てからhostの画面（xcb/wayland）で起動する。offscreen/vncではAT-SPI bridgeが作られない。
   QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 QT_LOGGING_RULES="qt.scenegraph.time.renderloop=true" timeout 60s "$APP" > "$EV/app-a11y.log" 2>&1 &
   for i in $(seq 20); do grep -qE 'frame rendered in|Frame rendered with' "$EV/app-a11y.log" && break; sleep 1; done
   grep -m1 -E 'frame rendered in|Frame rendered with' "$EV/app-a11y.log" || echo "起動未確認: 未判定"
   # 起動確認の文言: Qt 6 "syncAndRender: frame rendered in"、Qt 5.15 "Frame rendered with 'threaded' renderloop in"、
   #                 software adaptationでは"Frame rendered with 'software' renderloop in"。
   cat > "$SCRATCH/atspi-dump.py" <<'PY'
   import sys, gi
   gi.require_version("Atspi", "2.0")
   from gi.repository import Atspi
   S = Atspi.StateType
   n = {"focusable": 0, "empty": 0}
   def walk(o, depth):
       role, name, st = o.get_role_name(), (o.get_name() or ""), o.get_state_set()
       flags = [k for k in ("focusable", "checked", "enabled", "showing") if st.contains(getattr(S, k.upper()))]
       mark = ""
       if st.contains(S.FOCUSABLE):
           n["focusable"] += 1
           if not name.strip():
               n["empty"] += 1; mark = "\tEMPTY_NAME"
       print("  " * depth + f"{role}\t{name!r}\t{','.join(flags)}{mark}")
       for i in range(o.get_child_count()):
           c = o.get_child_at_index(i)
           if c is not None: walk(c, depth + 1)
   d = Atspi.get_desktop(0)
   apps = [a for a in (d.get_child_at_index(i) for i in range(d.get_child_count())) if a is not None and a.get_name() == sys.argv[1]]
   if not apps: print(f"NOT_ON_BUS {sys.argv[1]!r}"); sys.exit(2)
   for a in apps: walk(a, 0)
   print(f"focusable={n['focusable']} empty_name={n['empty']}")
   sys.exit(2 if n["focusable"] == 0 else (1 if n["empty"] else 0))
   PY
   python3 -I -c 'import gi; gi.require_version("Atspi","2.0"); from gi.repository import Atspi; d=Atspi.get_desktop(0); print([d.get_child_at_index(i).get_name() for i in range(d.get_child_count())])'
   python3 -I "$SCRATCH/atspi-dump.py" '<上の一覧に出たapplication名>' > "$EV/atspi-tree.txt"; echo "exit=$?" >> "$EV/atspi-tree.txt"
   # 実行確認（Qt 6.10.2 gcc_64のqml）: application名は"Qml Runtime"。Button{text:"Save"}はname 'Save'、
   # icon-onlyのButton、Slider{}、TextField{}はEMPTY_NAME。exit=1。
   ```
   application名はQGuiApplicationの`applicationDisplayName`で、実行file名と違うことがある。`NOT_ON_BUS`ならbridgeが無いQtか、a11y busが無いので「未判定」とする。各画面へ遷移してdumpを繰り返し、画面ごとに`atspi-tree-<画面>.txt`へ保存する。checked/disabledを持つcontrolは、状態を変えた前後でstate列が変わることを確認する。Orcaでの読み上げは人の確認項目とし、実施しなければ「未判定」と書く。
3. keyboard-only操作を確認する。mouseを使わずTab/Shift+Tab/矢印/Enter/Escapeだけで全user taskを完了させる。step 2と同じくhostの画面の使用許可がある場合だけ、X11で`xdotool key Tab`で入力し、各入力後にstep 2のscriptでdumpして`focused`を持つ要素を記録する（script内のstate一覧に`focused`を足す）。許可が無い場合は、`$SCRATCH/uiux-wt`のworktreeでWindowに`onActiveFocusItemChanged: console.log(activeFocusItem)`を足してbuildし、`QT_QPA_PLATFORM=vnc:size=<W>x<H>:port=5901`で起動してuserがVNC viewerからkey操作し、logでfocus順を記録する。
4. text scalingを確認する。text単独のscalingはQtの環境変数では作れないので、projectのTheme側のfont scale（例: `Theme.fontScale`）を1.3と2.0にして確認する。2.0はWCAG 2.2 SC 1.4.4（Resize Text、200%まで）による。1.3は経験則による仮置きで、userと合意して`decision-log.md`に書く。
   ```bash
   grep -rniE --include='*.qml' 'font.?scale|fontScale|pixelSize\s*:\s*Theme\.' "$SRC" | head -20 > "$EV/font-scale-hooks.txt"
   wc -l < "$EV/font-scale-hooks.txt"
   ```
   0件ならfont scaleの仕組みが無いので、「text単独のscalingは未対応（設計上）」として`findings.md`に1件で書く。
   Qt 6の`QT_FONT_DPI`はlogical DPIからscale factorを計算するのでUI全体が拡大され、`QT_SCALE_FACTOR`と同じ試験になる。`QT_FONT_DPI`をtext scalingに使ってよいのは、Qt 5.15でhigh-DPI scalingが無効（`Qt::AA_EnableHighDpiScaling`も`QT_ENABLE_HIGHDPI_SCALING`も無い）かつ文字が`font.pointSize`で指定されている場合だけである。`font.pixelSize`の文字はDPIの影響を受けない。
   UI全体の拡大は別に確認する。
   ```bash
   # QT_SCALE_FACTORはQt 5.15でも単独で有効
   QT_QPA_PLATFORM=vnc:size=<W>x<H>:port=5901 QT_SCALE_FACTOR=1.5 QT_LOGGING_RULES="qt.scenegraph.time.renderloop=true" timeout 120s "$APP" > "$EV/app-scale150.log" 2>&1 &
   ```
   起動確認はstep 2と同じ文言で行い、userがVNC viewerで画面を確認する。screenshotはVNC viewerで取るか、worktreeのcopyで`grabToImage`を呼んで`$EV`へ保存する。文字の切れ（`elide`なしの溢れ）、重なり、固定`width`/`height`で崩れるItemをscreenshotで記録する。
5. RTLを確認する。`-reverse`はQGuiApplicationのlayout directionを`Qt::RightToLeft`にするだけで、Qt Quickのanchorsやpositionerは`LayoutMirroring.enabled`が無いと反転しない。
   先にstep 1の`layout-mirroring.txt`で、root Item（各Window直下）に`LayoutMirroring.enabled`と`LayoutMirroring.childrenInherit: true`があるかを確認する。
   - 無い場合: 「RTL未対応（設計上）」として`findings.md`に1件で書き、画面ごとの崩れは列挙しない。
   - ある場合: `-reverse`で起動し、反転しない固定`anchors.left`/`x`や、方向を持つiconの未反転を画面ごとに記録する。
   ```bash
   QT_QPA_PLATFORM=vnc:size=<W>x<H>:port=5901 QT_LOGGING_RULES="qt.scenegraph.time.renderloop=true" timeout 120s "$APP" -reverse > "$EV/app-rtl.log" 2>&1 &
   ```
6. localization expansionを確認する。pseudo translationで文字列を1.3倍に伸ばす（1.3倍は経験則による仮置き。翻訳先言語の実測があればその倍率を使い、`decision-log.md`に書く）。
   ```bash
   set -o pipefail
   lupdate "$SRC" -ts "$SCRATCH/pseudo.ts" | tee "$EV/lupdate.log"
   cat > "$SCRATCH/pseudo.py" <<'PY'
   import sys, xml.etree.ElementTree as ET
   t = ET.parse(sys.argv[1]); n = 0
   pad = lambda s: s + "~" * max(1, round(len(s) * 0.3))
   for m in t.iter("message"):
       src = m.findtext("source") or ""; tr = m.find("translation")
       if tr is None: continue
       if m.get("numerus") == "yes":
           forms = tr.findall("numerusform") or [ET.SubElement(tr, "numerusform")]
           for f in forms: f.text = pad(src)
       else:
           tr.text = pad(src)
       tr.attrib.pop("type", None); n += 1
   t.write(sys.argv[1], encoding="utf-8", xml_declaration=True)
   print(f"pseudo-translated messages={n}")
   sys.exit(2 if n == 0 else 0)
   PY
   python3 -I "$SCRATCH/pseudo.py" "$SCRATCH/pseudo.ts" | tee "$EV/pseudo.log"
   lrelease "$SCRATCH/pseudo.ts" -qm "$SCRATCH/<appがloadするfile名>.qm" | tee -a "$EV/pseudo.log"
   # 実行確認（6.10.2 lupdate/lrelease）: qsTr("Hello world")と複数形qsTr("%n file(s)","",3)の2件で
   # "pseudo-translated messages=2"、lreleaseは"Generated 2 translation(s) (2 finished and 0 unfinished)"
   ```
   applicationのtranslation読み込み規則（file名、`QLocale::system().uiLanguages()`の使用）に合わせて`.qm`を置き、`QT_QPA_PLATFORM=vnc:size=<W>x<H>:port=5901 LANGUAGE=<locale> timeout 120s "$APP"`で起動し、userがVNC viewerで確認する。`~`が切れている箇所を記録する。
   限界: `qsTr`等で囲まれていない文字列は伸びない（`untranslated.txt`で別に数える）。複数形は`%n`を展開した後の長さで伸びないので、数値の桁が増える場合は別に確認する。
7. contrastを測る。screenshotから文字色と背景色を取り、WCAGの相対輝度でratioを計算する。
   ```bash
   magick "$EV/shot-<画面>.png" -format '%[pixel:p{<x>,<y>}]\n' info:
   python3 -I -c 'import sys;f=lambda c:(c/255/12.92 if c/255<=0.03928 else ((c/255+0.055)/1.055)**2.4);L=lambda r,g,b:0.2126*f(r)+0.7152*f(g)+0.0722*f(b);a=L(*map(int,sys.argv[1:4]));b=L(*map(int,sys.argv[4:7]));print(round((max(a,b)+0.05)/(min(a,b)+0.05),2))' <r1> <g1> <b1> <r2> <g2> <b2>
   ```
   文字とその直背景の組ごとにratioを`measurements.csv`へ書く（`metric=contrast_ratio,unit=ratio,stat=raw`）。Qt 6.10以降は`Application.styleHints.accessibility.contrastPreference`（`Qt.HighContrast`/`Qt.NoPreference`）をprojectが参照しているかも`grep -rn --include='*.qml' contrastPreference "$SRC"`で確認する。
8. touch targetを実測する。passの基準（userと合意する合格基準）は次の順で決め、使った基準と値を`decision-log.md`に書く。
   - userが製品の基準をmmで指定していれば、その値を使う。
   - 指定が無ければ、WCAG 2.2 SC 2.5.8 Target Size (Minimum)（AA、24×24 CSS px）を最低線、SC 2.5.5 Target Size (Enhanced)（AAA、44×44 CSS px）を推奨とする。
   - CSS pxからmmへの換算は、WCAGがCSS pixelをCSS Values Level 3の参照pixelに合わせるとし、CSSが1 inを96 pxと定めることから、1 CSS px = 25.4/96 ≈ 0.265 mmとする（24 px ≈ 6.35 mm、44 px ≈ 11.64 mm）。参照pixelは視角で定義されるので、腕の長さより遠くから見るHMIでは、userと見る距離を確認して`decision-log.md`に書く。
   比較は物理sizeで行う。`Screen.pixelDensity`（論理pixel/mm）で、`MouseArea`/`TapHandler`の親のQML `width`/`height`（論理pixel）をmmへ換算する。xrandrのpixel数はdevice pixelなのでdevicePixelRatio≠1で比率がずれるため使わない。
   先に、`Screen.pixelDensity`がpanelの実寸から来ているかを確認する。eglfsは物理sizeを取れないと`Screen.pixelDensity`を0にせず100 dpiを仮定するので、もっともらしい誤った値でpass/failを決めてしまう。
   ```bash
   set -o pipefail
   # target上で実行する。EGLFS_KMSのdebug logは、eglfs_kmsが物理size 0を黙って100 dpiに置き換える場合を見るために付ける。
   EV="${EVIDENCE_ROOT:?}/ui-ux-implementation-review"; mkdir -p "$EV"
   QT_LOGGING_RULES="qt.qpa.eglfs.kms=true" timeout 30s "${APP:?}" > "$EV/startup-physsize.log" 2>&1; echo "exit=$?" >> "$EV/startup-physsize.log"
   grep -E 'Unable to query physical screen size, defaulting to 100 dpi|Physical size is QSizeF\(0, 0\)' "$EV/startup-physsize.log" | tee "$EV/physsize-fallback.txt"
   grep -c 'Physical size is' "$EV/startup-physsize.log"   # eglfs_kmsでは1以上。0ならKMS以外のdevice integrationで、上のwarningだけで判断する
   ```
   `physsize-fallback.txt`が1行以上、または後述のlogで`Screen.pixelDensity`が3.937（100 dpi、devicePixelRatio 1の場合）なら、panel仕様書の有効表示領域の幅と高さ（mm）を`QT_QPA_EGLFS_PHYSICAL_WIDTH=<幅mm> QT_QPA_EGLFS_PHYSICAL_HEIGHT=<高さmm>`で与えて起動し直し、測り直す。2つの変数は両方を0以外にしたときだけ効く。値の出典（仕様書の名前、版、page）を`decision-log.md`に書く。仕様書が無ければ、touch targetは「未判定」とする。
   値の取得は、`$SCRATCH/uiux-wt`のworktreeで対象Itemに`Component.onCompleted: console.log("touch", objectName, width, height, Screen.pixelDensity, Math.min(width, height) / Screen.pixelDensity)`を足してbuildするか、GammaRayのproperty表示で読む。結果を`measurements.csv`へ書く（`metric=touch_target_mm,unit=mm`。conditionに`pixelDensity=<値>`と、環境変数で与えた場合はその旨を書く）。
9. input methodとhardware keyを確認する。`QT_QPA_PLATFORM=vnc:size=<W>x<H>:port=5901 QT_IM_MODULE=qtvirtualkeyboard timeout 120s "$APP"`（Qt Virtual Keyboard導入時）で、TextFieldにfocusした時にkeyboardが出て、入力中のpreedit文字が表示されることをuserがVNC viewerで確認する。`QT_IM_MODULE=ibus`はhostのinput method daemonと繋がるので、hostの画面の使用許可がある場合だけ確認する。hardware keyはtarget deviceのkey一覧に対し`Keys.onPressed`の処理があるかを`grep -rnE --include='*.qml' 'Keys\.on|Qt\.Key_' "$SRC"`で確認する。
10. error messageの読み上げを確認する。`Accessible.role: Accessible.AlertMessage`を付けたItemを表示しても、Qt QuickはAT-SPIへ`showing`のstate変化を送るだけで、announcement eventは送らない。そのため、AlertMessage roleだけの実装は「読み上げ未保証」と判定する。Qt 6.8以降は`Accessible.announce()`を必須の確認方法とし、AT-SPIの`object:announcement` eventで観測する。
    ```bash
    cat > "$SCRATCH/atspi-listen.py" <<'PY'
    import sys, gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi, GLib
    def cb(e):
        print(f"{e.type}\trole={e.source.get_role_name() if e.source else None}\tname={(e.source.get_name() if e.source else '')!r}\tdata={e.any_data!r}", flush=True)
    l = Atspi.EventListener.new(cb)
    for t in sys.argv[2:]: l.register(t)
    GLib.timeout_add_seconds(int(sys.argv[1]), lambda: (Atspi.event_quit(), False)[1])
    Atspi.event_main()
    PY
    # step 2と同じく、hostの画面の使用許可がある場合だけ実行する。
    timeout 70s python3 -I "$SCRATCH/atspi-listen.py" 60 object:announcement object:state-changed:showing > "$EV/a11y-events.txt" 2>&1 &
    # この60秒の間にapplicationでerrorを発生させる
    # 実行確認（6.10.2）: AlertMessageのLabelをvisibleにしてannounce("Network error")を呼ぶと
    #   object:state-changed:showing  role=alert name='Network error'
    #   object:announcement           role=alert name='Network error' data='Network error'
    # announceを呼ばない場合はshowingの行だけが出る。
    ```
    Qt 5.15と6.7以前には`announce()`が無いので、AlertMessage roleとname設定の有無だけを記録し、読み上げは「未判定」とする。
11. reduced motionを確認する。Qtにはreduced motionの標準hintがないので、projectが持つ設定（例: Themeの`animationDuration`）を0にして全animationが止まるかを確認する。step 1の`hardcoded-duration.txt`の各行を`findings.md`の候補にする。
12. 指摘を「engineering risk（再現手順付き）」と「design preference」に分け、前者だけを`findings.md`に書く。列は`COMMON.md`の`id,severity,file:line,failure mode,evidence,最小修正`とし、AT-SPI dumpやevent logで確認したものは`evidence=runtime`、静的走査だけのものは`evidence=static`とする。

## 判定基準
| 項目 | 確認方法 | pass条件 |
|---|---|---|
| accessible name | step 1の静的走査、step 2のAT-SPI dump | 全画面の`atspi-tree-*.txt`で`focusable`の要素が1件以上あり、`EMPTY_NAME`が0件 |
| role/state | AT-SPI dumpのrole列とstate列 | checked/disabledを持つcontrolで、操作前後にstate列が変わる |
| screen reader（Orca） | 人による読み上げ確認 | 人が確認した記録がある。無ければ「未判定」 |
| focus order | Tab入力ごとの`focused`要素の記録 | Tab順が視覚的な読み順（LTR: 左→右、上→下）と一致し、`showing`の無い要素へfocusが移らない |
| keyboard-only操作 | mouseなしで全user taskを実行 | 全taskを完了でき、focus indicatorがscreenshotで見える |
| reduced motion | projectのanimation設定を0にする | 全animationが止まり、`hardcoded-duration.txt`の全行がtheme値参照に置き換え済みか`findings.md`にある |
| contrast | screenshotのpixel値からWCAG ratioを計算 | 本文4.5:1以上、large text（18pt≒24px以上、または太字14pt≒18.66px以上）3:1以上（WCAG 2.2 SC 1.4.3 Contrast (Minimum)） |
| text scaling | ThemeのfontScaleを1.3と2.0、`QT_SCALE_FACTOR=1.5` | 文字の切れ・重なりがなく、固定sizeによる崩れが0件。font scaleの仕組みが無い場合は`findings.md`に1件ある |
| RTL | root Itemの`LayoutMirroring`確認、`-reverse` | `LayoutMirroring`がある場合は全画面でlayoutとiconが反転する。無い場合は「RTL未対応（設計上）」が`findings.md`に1件ある |
| localization expansion | pseudo translation（1.3倍、numerus含む） | `pseudo-translated messages`が1以上で、`~`の欠落が0箇所（`elide`で意図的に省略した箇所を除く） |
| touch target実測 | `min(width, height) / Screen.pixelDensity`（mm）。`physsize-fallback.txt`が0行か、仕様書の値を環境変数で与えた後の値 | 全touch targetが`decision-log.md`の最低線以上（userのmm値。無ければWCAG 2.2 SC 2.5.8の24 CSS px ≈ 6.35 mm）。SC 2.5.5の44 CSS px ≈ 11.64 mm未満のものは推奨未満として件数を報告する |
| input method・hardware key | `QT_IM_MODULE`、`Keys.onPressed`の走査 | 全TextFieldでpreeditが表示され、device key一覧の全keyに処理がある |
| error messageの読み上げ | `Accessible.announce()`（Qt 6.8+）とAT-SPI `object:announcement` | 全error表示で`a11y-events.txt`に`object:announcement`が出る。AlertMessage roleだけの場合は「読み上げ未保証」として`findings.md`にある |
- pass: 表の全項目がpass条件を満たすか、満たさない項目が`findings.md`に再現手順付きで書かれている。
- fail: 表の項目を1つでも確認していないのに「問題なし」と書いた。
- fail: 静的走査の対象controlが0件、またはAT-SPI dumpの`focusable`が0件なのにaccessible nameをpassとした。
- 未判定: AT-SPI bridgeまたはa11y busが無く、treeをdumpできない。Orcaの読み上げを人が確認していない。hostの画面の使用許可が無くstep 2、3、10を実行できない。target deviceがなくtouch target・hardware keyを実測できない。100 dpiの仮定が出ていて、panel仕様書の物理sizeも得られない。いずれも未検証と書き、開発PCの値で報告する。eglfs製品のstep 2、3、10は「未判定」ではなく「対象外」と書く。
- 人が確認する3点:
  - `decision-log.md`に使ったtouch targetの基準（mm）と出典があり、`physsize-fallback.txt`が0行か仕様書の値を与えた記録があり、`measurements.csv`の`touch_target_mm`の各行がその基準以上か。
  - `measurements.csv`の`contrast_ratio`の各行が、本文4.5、large text 3.0以上か。
  - （PMが確認できる点）要約1行目の件数が`findings.md`の行数と一致し、`decision-log.md`の未判定と対象外の項目の数と理由が要約2行目に書かれているか。

## 証拠
- `<evidence-root>/ui-ux-implementation-review/environment.yaml`: Qt version、QPA、display、devicePixelRatio、a11y busの状態、input method。
- `evidence.md`: 実行したcommand、screenshot（scaling、RTL、pseudo translation）へのpath。
- `a11y-static.txt`、`a11y-static-count.txt`、`a11y-bus.txt`、`atspi-tree-*.txt`、`a11y-events.txt`。
- `measurements.csv`: `contrast_ratio`、`touch_target_mm`。
- `startup-physsize.log`、`physsize-fallback.txt`: 物理sizeの取得結果（target上）。
- `decision-log.md`: preferenceとして除外した指摘、未検証項目の理由、Orcaを人が確認したかどうか。
- `findings.md`: `COMMON.md`の列に従う指摘。
- 必須: `environment.yaml`、`evidence.md`、`measurements.csv`、`decision-log.md`、`findings.md`、`atspi-tree-*.txt`（未判定の場合はその理由を`decision-log.md`に書く）。

### 根拠（source位置）
- 検証状況: source照合済み。
判定に使うlog・warningの文言だけをfile:lineで書き、それ以外はfile名と関数名で書く。文言はversionで変わるので、0件は未判定とする。
- 起動確認の文言: Qt 6 "syncAndRender: frame rendered in"は6.10.2 qtdeclarative/src/quick/scenegraph/qsgthreadedrenderloop.cpp:841（6.5.3 :794、6.8.3 :824、6.9.3 :841）。Qt 5.15 "Frame rendered with 'threaded' renderloop in"は5.15.19 同:906。software adaptationの"Frame rendered with 'software' renderloop in"は6.10.2 adaptations/software/qsgsoftwarerenderloop.cpp:180、5.15.19 :208。
- 100 dpiの仮定のwarning "Unable to query physical screen size, defaulting to %d dpi."（`defaultPhysicalDpi = 100`）: 6.10.2 qtbase/src/gui/opengl/platform/egl/qeglconvenience.cpp:482、5.15.19 qtbase/src/platformsupport/eglconvenience/qeglconvenience.cpp:513。どちらも`q_physicalScreenSizeFromFb()`で、`QT_QPA_EGLFS_PHYSICAL_WIDTH`と`QT_QPA_EGLFS_PHYSICAL_HEIGHT`が両方0以外ならfbdevへ問い合わせずにその値（mm）を使う。
- eglfs_kmsの物理size: 6.10.2 qtbase/src/platformsupport/kmsconvenience/qkmsdevice.cpp:331、5.15.19 同:365の"Physical size is"（category `qt.qpa.eglfs.kms`）。`QKmsDevice::createScreenForConnector()`が環境変数（`QT_QPA_EGLFS_PHYSICAL_*`、無ければ`QT_QPA_PHYSICAL_*`）、KMS設定fileの`physicalWidth`/`physicalHeight`、connectorの`mmWidth`/`mmHeight`の順に取る。0のときは`QEglFSKmsScreen::physicalSize()`（qtbase/src/plugins/platforms/eglfs/deviceintegration/eglfs_kms_support/qeglfskmsscreen.cpp、5.15.19と6.10.2）がwarningを出さずに1 pixel = 0.254 mm（100 dpi）を返す。
- `Screen.pixelDensity`: 6.10.2 qtdeclarative/src/quick/items/qquickscreen.cpp `QQuickScreenInfo::pixelDensity()`が`QScreen::physicalDotsPerInch() / 25.4`を返し、`QScreen::physicalDotsPerInch()`（qtbase/src/gui/kernel/qscreen.cpp）は論理pixelのsizeと`physicalSize()`から計算する。
- AT-SPI bridgeを作るplatform plugin: 6.10.2 qtbase/src/plugins/platforms/xcb/qxcbintegration.cppとwayland/qwaylandintegration.cppの`accessibility()`が`new QSpiAccessibleBridge()`を作る（5.15.19 qxcbintegration.cppも同じ）。6.10.2の`qtbase/src/plugins/platforms/eglfs/`には`QSpiAccessibleBridge`も`accessibility()`のoverrideも無く、基底の`QPlatformIntegration::accessibility()`（qtbase/src/gui/kernel/qplatformintegration.cpp）がAT-SPIへ出さない`QPlatformAccessibility`を返す。
- Controlsの暗黙の`Accessible.name`: 6.10.2 qtdeclarative/src/quicktemplates/qquickabstractbutton.cppとqquickcombobox.cpp、5.15.19 qtquickcontrols2/src/quicktemplates2/qquickabstractbutton.cppの`maybeSetAccessibleName()`。
- `org.a11y.Status`の読み取りと`QT_LINUX_ACCESSIBILITY_ALWAYS_ON`: 6.10.2 qtbase/src/gui/accessible/linux/dbusconnection.cppの`QAtSpiDBusConnection::checkEnabledState()`、5.15.19 qtbase/src/platformsupport/linuxaccessibility/dbusconnection.cppの`DBusConnection`。
- `QT_FONT_DPI`: 6.10.2 qtbase/src/gui/kernel/qhighdpiscaling.cppとqplatformscreen.cpp、5.15.19 qplatformscreen.cpp。`QT_SCALE_FACTOR`: 5.15.19 qtbase/src/gui/kernel/qhighdpiscaling.cpp。
- `LayoutMirroring`: 6.10.2 qtdeclarative/src/quick/items/qquickitem.cpp、qquickitem_p.hの`QQuickLayoutMirroringAttached`。`-reverse`: qtbase/src/gui/kernel/qguiapplication.cpp `QGuiApplicationPrivate::init()`。
- `contrastPreference`: 6.10.2 qtbase/src/gui/kernel/qaccessibilityhints.hの`REVISION(6, 10)`。
- AlertMessageの表示時のevent: 6.10.2 qtdeclarative/src/quick/items/qquickitem.cppはObjectShow/ObjectHideだけを送る。`Accessible.announce()`: 6.10.2 qtdeclarative/src/quick/items/qquickaccessibleattached.cpp `QQuickAccessibleAttached::announce()`。
- WCAG 2.2とCSS（いずれも2026-10-14参照）:
  - SC 1.4.3: https://www.w3.org/TR/WCAG22/#contrast-minimum
  - SC 1.4.4: https://www.w3.org/TR/WCAG22/#resize-text
  - SC 2.5.8: https://www.w3.org/TR/WCAG22/#target-size-minimum （AA、"at least 24 by 24 CSS pixels"）
  - SC 2.5.5: https://www.w3.org/TR/WCAG22/#target-size-enhanced （AAA、"at least 44 by 44 CSS pixels"）
  - CSS pixelの定義: https://www.w3.org/TR/WCAG22/#dfn-css-pixels （CSS Values Level 3の参照pixelに合わせるとする）
  - 1 in = 96 px: CSS Values and Units Level 3 https://www.w3.org/TR/css-values-3/#absolute-lengths

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: applicationが起動しない。
- 中断: a11y busもAT-SPI bridgeも無く、代替の検査tool（Accessibility Insights等）を使える環境も無い。accessibility項目を未判定として報告する。
- escalation: accessibility要件が法規（調達要件、認証）に関わり、pass条件の解釈が必要。
- escalation: contrastやtouch targetの修正にdesign変更が必要。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 3〜8時間、人の指示と確認 2〜4時間（実機での目視確認を含む）、承認待ちの暦日 0〜2日（実機操作の承認）。reviewする画面と状態の数に比例して延びる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=accessibility（障害のある人の使いやすさ）、keyboard・touch操作、拡大縮小、多言語、機器への適応の問題が何件か（重さ別）、2行目=この作業が証明しないこと（実機で触っていない項目、利用者testではないこと）、3行目=すぐ直せる項目があるか、4行目=影響する画面・言語・機器と、規格や顧客要件への影響、5行目=修正の工数と暦日、6行目=risk上位3つ（押せないbutton、読めない文字など利用者に起きること）、7行目=どれを出荷前に直すか、判断者と期限、8行目=担当と次の報告日。
- 実装上の問題一覧（`findings.md`）。
- 根拠（screenshot、`measurements.csv`、`atspi-tree-*.txt`、`a11y-events.txt`）。
- 改善案（項目ごとのQt API名と変更箇所）。

## 次のPlaybook
- 指摘を修正する場合は、userの依頼による実装作業として扱い、該当画面のQML修正taskへ`findings.md`を渡す。修正後は本Playbookのstep 2〜10を同じ条件で再実行する。
- scalingやRTLの崩れを修正後に再発させないためscreenshot比較を自動化する場合は`testing/ai-visual-regression-tests.md`へ。step 4〜6のscreenshotと`environment.yaml`を引き継ぐ。
- animationやscalingで描画が遅い場合は`performance/qml-performance.md`へ。screenshotと`environment.yaml`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
