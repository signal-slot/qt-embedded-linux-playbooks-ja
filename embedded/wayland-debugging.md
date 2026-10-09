# Qt on Waylandをdebugする

## 目的
Wayland上のQt applicationの起動、表示、shell、buffer/EGL、decoration、scale、inputの問題を、compositor、Qt Wayland plugin、runtime directory、GPU stackのどこにあるかprotocol logとQt logで切り分ける。

## 前提条件
- compositor（weston、他のwlroots系、製品compositor等）が動いているtargetへsshで入れ、compositorのsocketへ接続できるuserで作業できる。語の意味（compositor、global、xdg-shell、ivi-shell）は`GLOSSARY.md`の「compositor（Wayland）」を参照する。
- target上の道具（`timeout`の実装、`ldd`、shell、`WAYLAND_DISPLAY`、証拠の持ち帰り方法）を、`COMMON-QT.md`の「target上の道具」に従って最初に確認し、`environment.yaml`に書く。sshの非login shellでは`WAYLAND_DISPLAY`が未設定なので、`COMMON.md`の手順でsocketを確かめて`export`してから手順1を始める。
- Qt Wayland platform pluginとshell integration pluginがtargetにある。plugin名はQt versionで違う（Qt 5.15とQt 6.9以前は`libqwayland-egl.so`/`libqwayland-generic.so`、Qt 6.10以降は`libqwayland.so`の1つ）。
- `wayland-info`（wayland-utils）または`weston-info`（旧weston）と、Qtを含まないWayland EGL client（`es2gears_wayland`（mesa-demos）、`weston-simple-egl`（weston））がある。無い場合、global一覧は`WAYLAND_DEBUG=1`で代用し、非Qt clientの行は「未判定」とする（imageへの追加は`COMMON-QT.md`の「target上の道具」のrecipe名で依頼する）。
- 診断用controlとして`QT_QPA_PLATFORM=xcb`または`eglfs`で同じapplicationを起動できる環境がある。無い場合は手順10を「未判定」とする。
- compositorの停止や再起動、電源断、入力の注入は、操作ごとにuserの承認を得てから行う。

## 入力
- 失敗するcommand、環境変数、出力全文。
- Qt version、compositor名とversion、期待するshell（xdg-shell、ivi-shell等）、scale設定。
- `embedded/bring-up-new-board.md`から来た場合は`compositor.txt`、`qt-window.log`、`env.txt`（`TO_EXIT`）、`environment.yaml`。

## 実行手順
code blockはすべて同じshellで実行し、`$EV`、`$PLUGINS`、`$WL_PLUGIN`、`$TO_EXIT`を引き継ぐ。`<app>`の起動は`timeout`で止め、exit codeとfail文言の有無を別々に記録する。timeoutまで生きていたときのexit codeは、GNU coreutilsでは124、busyboxでは143である（手順1で`$TO_EXIT`に入れる）。

1. evidence directoryを初期化し、runtime directoryとsocketを確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/wayland-debugging"; mkdir -p "$EV"
   TO_IMPL="$(readlink -f "$(command -v timeout)")"
   case "$TO_IMPL" in *busybox*) TO_EXIT=143;; *) TO_EXIT=124;; esac
   case "$WAYLAND_DISPLAY" in /*) SOCK="$WAYLAND_DISPLAY";; *) SOCK="$XDG_RUNTIME_DIR/${WAYLAND_DISPLAY:-wayland-0}";; esac
   { echo "TIMEOUT=$TO_IMPL TO_EXIT=$TO_EXIT"
     echo "WAYLAND_DISPLAY=$WAYLAND_DISPLAY XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR SOCK=$SOCK"
     echo "QT_QPA_PLATFORM=${QT_QPA_PLATFORM-unset} XDG_SESSION_TYPE=${XDG_SESSION_TYPE-unset} DISPLAY=${DISPLAY-unset}"; id
     ls -ld "$XDG_RUNTIME_DIR"; ls -l /run/wayland-* "$XDG_RUNTIME_DIR"/wayland-*; ls -l "$SOCK"
     ps -eo user,group,pid,cmd | grep -E 'weston|sway|cage|compositor' | grep -v grep; } 2>&1 | tee "$EV/runtime-dir.txt"
   ```
   `QT_QPA_PLATFORM`が未設定のとき、Qt 6は`WAYLAND_DISPLAY`か`XDG_SESSION_TYPE=wayland`があれば`wayland`を、`DISPLAY`があれば`xcb`を、build時の既定より先に試す。この3つと`QT_QPA_PLATFORM`の値を`environment.yaml`へ写す。`WAYLAND_DISPLAY`は相対名（`wayland-0`、`$XDG_RUNTIME_DIR`基準）と絶対path（Yoctoのweston構成の`/run/wayland-0`）のどちらでもよい。
   pass: `$SOCK`が`srw`で始まり、作業userがsocketを読み書きできる（socketの所有者が作業userであるか、group権限が`rw`で作業userがそのgroupに属する）、compositor processがある。compositorが別user（例: `weston` user）で動いていても、この条件を満たせばpassとする。
   fail: どの場所にもsocketが無い、または作業userに権限が無い。compositorの起動方法やsocketの権限を変える場合は、userの承認を得てから行う。`runtime-dir.txt`の`ls -l /run/wayland-*`にsocketがあるのに`$SOCK`が別pathを指している場合は、failではなく`WAYLAND_DISPLAY`の設定漏れなので、`export WAYLAND_DISPLAY=<そのpath>`して手順1をやり直す。
2. plugin pathを確定し、plugin構成を記録する。
   ```bash
   set -o pipefail
   # plugin directory: userの指定 → Qt tool → 候補の列挙（黙って1つを選ばない）
   PLUGINS="${QT_PLUGIN_DIR:-}"
   [ -n "$PLUGINS" ] || PLUGINS="$(qtpaths6 --plugin-dir 2>/dev/null || qtpaths --plugin-dir 2>/dev/null || qmake6 -query QT_INSTALL_PLUGINS 2>/dev/null || qmake -query QT_INSTALL_PLUGINS 2>/dev/null)"
   find / -xdev -path '*/platforms/libqwayland*.so' 2>/dev/null | tee "$EV/plugin-candidates.txt"
   WL_PLUGIN="$PLUGINS/platforms/libqwayland.so"; [ -e "$WL_PLUGIN" ] || WL_PLUGIN="$PLUGINS/platforms/libqwayland-egl.so"   # Qt 6.10以降 / Qt 6.9以前とQt 5.15
   { echo "PLUGINS=$PLUGINS WL_PLUGIN=$WL_PLUGIN"; ls -l "$PLUGINS/platforms/" | grep -i wayland
     ls -l "$PLUGINS/wayland-shell-integration/" "$PLUGINS/wayland-graphics-integration-client/" "$PLUGINS/wayland-decoration-client/"; } 2>&1 | tee "$EV/wayland-plugins.txt"
   # lddが無ければCOMMON-QT.md「target上の道具」の代替を使う
   ldd "$WL_PLUGIN" 2>&1 | grep -E 'wayland|EGL|not found' | tee "$EV/ldd-wayland.txt"
   ```
   `PLUGINS`が空なら、`plugin-candidates.txt`の候補をすべて`decision-log.md`に書き、製品が使う`libQt6Core.so`（Qt 5は`libQt5Core.so`）と同じprefixの候補をuserの確認を得て`QT_PLUGIN_DIR`に入れてやり直す。
   Qt 6.10以降は`platforms/libqwayland.so`が1つでkeyは`wayland`/`wayland-egl`/`wayland-brcm`、Qt 6.9以前とQt 5.15はqtwaylandの`platforms/libqwayland-egl.so`（key `wayland-egl`）と`libqwayland-generic.so`（key `wayland`）である。Qt 6.10でpluginはqtwaylandからqtbaseへ移った。
   `wayland-plugins.txt`にwayland platform pluginが1つも無い場合は、pluginがimageに無いので`embedded/yocto-qt-integration.md`へ移る。`ldd-wayland.txt`に`not found`があれば記録して同じく移る。
3. compositorが提供するglobalを記録する。
   ```bash
   set -o pipefail
   { wayland-info || weston-info; } > "$EV/wayland-info.txt" 2>&1
   grep -E "interface: '(wl_compositor|wl_shm|wl_seat|wl_output|xdg_wm_base|wl_shell|ivi_application|zwp_fullscreen_shell_v1|zxdg_decoration_manager_v1|wp_fractional_scale_manager_v1|zwp_linux_dmabuf_v1)'" "$EV/wayland-info.txt" | tee "$EV/wayland-globals.txt"
   ```
   `wayland-info`も`weston-info`も無い場合は、手順4の`wayland-protocol.log`の`wl_registry`の`global`行で代用する。期待するshell globalが無い場合、Qt側の設定では直らないので、compositor側の問題として記録する。
4. Qt logとprotocol logを取る。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=wayland QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 \
     QT_LOGGING_RULES="qt.qpa.plugin.debug=true;qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.wayland*=true" \
     timeout 30s ./<app> > "$EV/wayland-qt.log" 2>&1; echo "exit=$?" | tee "$EV/wayland-qt.exit"
   WAYLAND_DEBUG=1 QT_QPA_PLATFORM=wayland timeout 30s ./<app> > /dev/null 2> "$EV/wayland-protocol.log"; echo "exit=$?" | tee "$EV/wayland-protocol.exit"
   # plugin loadの判定（COMMON-QT.md「plugin loadの判定」をscriptにしたもの）。<Qt version>はenvironment.yamlの値（例: 6.8.3）
   sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/wayland-qt.log" wayland "<Qt version>" | tee "$EV/plugin-load-check.txt"; echo "check=$?" | tee -a "$EV/plugin-load-check.txt"
   grep -c -E 'wl_registry[@#][0-9]+\.global\(' "$EV/wayland-protocol.log" | tee "$EV/wayland-globals-count.txt"
   grep -n -E 'wl_display[@#][0-9]+\.error\(|[@#][0-9]+: error [0-9]+:' "$EV/wayland-protocol.log" | head | tee "$EV/wayland-protocol-errors.txt"
   ```
   `WAYLAND_DEBUG`の行のobject名とidの区切りは、libwayland 1.22以前が`@`（例: `wl_display@1.error(`）、1.23.0以降が`#`（例: `wl_registry#2.global(`）なので、patternは`[@#]`で両方に一致させる。libwayland 1.25.0以降は名前と`#`の間にcolor escapeが入りうるが、stderrをfileへredirectすれば入らない（`FORCE_COLOR`が環境に設定されている場合だけ入るので、そのときは`NO_COLOR=1`を付けるか`sed 's/\x1b\[[0-9;]*m//g'`で除去してからgrepする）。
   `check_plugin_load.sh`はtargetにcopyする（転送は承認対象）か、`wayland-qt.log`をhostへ持ち帰って実行する。`PLAYBOOKS`はこのPlaybook集のpathである。QPAが`wayland`のとき、scriptはdlopenの行を`libqwayland*.so`のどれでも数える。Qt 6.9以前とQt 5.15で`QT_QPA_PLATFORM=wayland`がloadするのは`libqwayland-generic.so`（key `wayland`）で、`libqwayland-egl.so`ではない。
   pass（接続）: `wayland-globals-count.txt`が1以上で、`plugin-load-check.txt`がexit 0（`result=pass`）。`wayland-protocol.log`が空なら`WAYLAND_DEBUG`が効いていないので「未判定」とする。scriptがexit 2（未判定）の場合は、`plugin-load-check.txt`の`rule-file:`の行で、ruleを`false`にする`qtlogging.ini`等が読まれていないかを確認する。
   fail（load）: scriptがexit 1。`reason=found-but-integration-failed`（`even though it was found`）はpluginのdlopenには成功したがintegrationの生成に失敗したことを示す。直前の`qt.qpa.wayland`のwarningを見る。`reason=mismatching-qt-version`（`Ignoring QPA plugin due to mismatching Qt versions <A> <B>`、Qt 6.8.1以降。6.8.0は文言なしで除外する）は、pluginのbuild元Qtのmajor.minorが実行中のQtと違うため除外されたことを示す（`<A>`、`<B>`は`printf '%06x\n' <値>`で読める）。imageに別minorのQtのpluginが残っていないかを確認する。
   fail（接続）: `Failed to create wl_display`が出る。手順1へ戻る。
   fail（protocol）: `wayland-protocol-errors.txt`に行があり、object名とmessageが出る。その行を`evidence.md`へ引用する。`The Wayland connection broke. Did the Wayland compositor die?`はcompositor側のcrashか切断なので、compositorのlogを合わせて記録する。
5. shell integrationを判定する。
   ```bash
   set -o pipefail
   grep -c -E '(xdg_surface|wl_shell_surface|ivi_surface|zwp_fullscreen_shell_v1)[@#][0-9]+' "$EV/wayland-protocol.log" | tee "$EV/shell-surface-count.txt"
   ```
   pass: windowが表示され（userが確認）、`shell-surface-count.txt`が1以上。
   fail: errorは無いがwindowが表示されない。手順3のglobalに合わせて明示する。
   ```bash
   set -o pipefail
   for s in xdg-shell ivi-shell; do
     QT_QPA_PLATFORM=wayland QT_WAYLAND_SHELL_INTEGRATION=$s QT_IVI_SURFACE_ID=1001 timeout 30s ./<app> > "$EV/shell-$s.log" 2>&1; echo "$s exit=$?" | tee -a "$EV/shell.exit"
   done
   ```
   `QT_WAYLAND_SHELL_INTEGRATION`に指定できる値は、installされた`wayland-shell-integration/`のpluginのkeyで、`wayland-plugins.txt`で確認する。Qt 6.5〜6.10は`xdg-shell`、`wl-shell`、`fullscreen-shell-v1`、`ivi-shell`、`qt-shell`、Qt 5.15はこれに加えて`xdg-shell-v6`、`xdg-shell-v5`があり、`qt-shell`は無い。指定が無いときの優先順は、Qt 6.5〜6.10が`xdg-shell`、`wl-shell`、`ivi-shell`、`qt-shell`、Qt 5.15が`xdg-shell`、`xdg-shell-v6`、（`QT_WAYLAND_USE_XDG_SHELL`設定時だけ`xdg-shell-v5`）、`wl-shell`、`ivi-shell`である。
6. buffer integrationとEGLを判定する。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=wayland QT_QUICK_BACKEND=software timeout 30s ./<app> > "$EV/wayland-software.log" 2>&1; echo "exit=$?" | tee "$EV/wayland-software.exit"
   QT_QPA_PLATFORM=wayland-egl QT_WAYLAND_CLIENT_BUFFER_INTEGRATION=wayland-egl QSG_INFO=1 timeout 30s ./<app> > "$EV/wayland-egl.log" 2>&1; echo "exit=$?" | tee "$EV/wayland-egl.exit"
   grep -E 'Creating QRhi with backend|Using QRhi with backend|GL_RENDERER|OpenGL VENDOR|Failed to' "$EV/wayland-egl.log" | tee "$EV/wayland-egl-backend.txt"   # Creating はQt 6.5以降、Using はQt 6.0〜6.4とQt 5.15 + QSG_RHI=1
   timeout 30s es2gears_wayland > "$EV/es2gears.log" 2>&1; echo "exit=$?" | tee "$EV/es2gears.exit"
   ```
   `QT_QPA_PLATFORM=wayland`はbuffer integrationを自動選択し、`QT_WAYLAND_CLIENT_BUFFER_INTEGRATION`は固定する。
   ```text
   # Qt 5.15（OpenGL直）: qt.scenegraph.general: GL_RENDERER: ...
   # Qt 5.15 + QSG_RHI=1: Using QRhi with backend <name>
   # Qt 6.0〜6.4: Using QRhi with backend <name>
   # Qt 6.5〜6.10: Creating QRhi with backend <name> for window ...
   #          qt.rhi.general: OpenGL VENDOR: ... RENDERER: ... VERSION: ...
   ```
   software backendで表示でき`wayland-egl`で表示できない場合はEGL pathの問題で、`es2gears_wayland`（無ければ`weston-simple-egl`）も失敗するならQt外として`embedded/gpu-driver-investigation.md`へ移る。非Qt clientが無い場合は「Qt外かは未判定」と書いて同じく移る。`wayland-egl-backend.txt`が0行で表示も無い場合は「未判定」とする。
7. decorationとcompositor側の設定を判定する。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=wayland QT_WAYLAND_DISABLE_WINDOWDECORATION=1 timeout 30s ./<app> > "$EV/decoration-off.log" 2>&1; echo "exit=$?" | tee "$EV/decoration-off.exit"
   ```
   compositorがserver side decorationを持つかkioskで使う場合はこの変数を採用し、`zxdg_decoration_manager_v1`の有無を`wayland-globals.txt`から記録する。
   組込みの表示の多くはQtではなくcompositorの設定で決まる。westonでは`weston.ini`（Yoctoの既定は`/etc/xdg/weston/weston.ini`。実際のpathは`ps`の`--config`か起動unitで確かめる）を`$EV/weston.ini`へcopyし、次の3つを記録する。他のcompositorでは同じ役割の設定を記録する。
   - `[core]`の`shell=`: 1つのappを全画面で出す製品では`kiosk`（weston 9以前は`kiosk-shell.so`。対象versionの`weston.ini(5)`で確認）。kiosk-shellはxdg-shellのtop-level windowを全画面にするので、appの`resize()`やwindowの大きさの指定は効かない（経験則）。`ivi`ならappに`QT_WAYLAND_SHELL_INTEGRATION=ivi-shell`と`QT_IVI_SURFACE_ID`が要る（手順5）。
   - `[output]`の`transform=`: 画面の回転（`rotate-90`、`rotate-180`、`rotate-270`、`flipped-*`）。Waylandでは回転をapp側でなくここで行い、touchの座標もcompositorが合わせる。`embedded/eglfs-debugging.md`の回転の節と同じく、appの環境変数では回さない。
   - `[core]`の`idle-time=`: 無操作で画面を黒くするまでの秒数。未設定なら300秒で、「5分放置すると画面が消える」の原因になる。`0`で無効になる。westonの`-i`の起動optionが`weston.ini`より優先する。
   ```bash
   set -o pipefail
   grep -n -E '^\[|^(shell|transform|idle-time|mode|scale)=' "$EV/weston.ini" | tee "$EV/compositor-settings.txt"
   ps -eo pid,cmd | grep -E '[w]eston' | tee -a "$EV/compositor-settings.txt"
   ```
   `weston.ini`の変更とcompositorの再起動は承認対象で、恒久化はimage側（weston-initのbbappend等）で行う。
8. scaleを判定する。
   ```bash
   set -o pipefail
   grep -A12 "interface: 'wl_output'" "$EV/wayland-info.txt" | grep -E 'scale|width|height|refresh' | tee "$EV/scale-check.log"
   cat > "$EV/scale.qml" <<'EOF'
   import QtQuick
   import QtQuick.Window
   Window { visible: true; width: 200; height: 100
       Component.onCompleted: console.log("screen", Screen.width, Screen.height, "dpr", Screen.devicePixelRatio) }
   EOF
   QML="$(command -v qml || command -v qml6)"; echo "QML=$QML" | tee -a "$EV/runtime-dir.txt"
   QT_QPA_PLATFORM=wayland timeout 15s "$QML" "$EV/scale.qml" > "$EV/scale-default.log" 2>&1
   QT_SCALE_FACTOR=1 QT_QPA_PLATFORM=wayland timeout 15s "$QML" "$EV/scale.qml" > "$EV/scale-factor1.log" 2>&1
   grep -h screen "$EV/scale-default.log" "$EV/scale-factor1.log" | tee -a "$EV/scale-check.log"
   ```
   Qt 5では`import QtQuick 2.15`と`import QtQuick.Window 2.15`に変え、`qml`が無ければ`qmlscene`を使う。`qml`も`qml6`も無いimage（meta-qt6では`qtdeclarative-tools`に入る）では、この手順を「未判定」とし、`QGuiApplication::primaryScreen()->devicePixelRatio()`を出す最小C++ sampleで代えた場合はその旨を書く。
   pass: `dpr`が`wl_output`の`scale`と一致し、UIの大きさがuserの期待と一致する。`scale-check.log`に`screen`行が無い場合は「未判定」とする。
   fractional scaleが必要な場合、`wp_fractional_scale_manager_v1`がcompositorにあるかを`wayland-globals.txt`で確認する。Qt側はQt 6.5以降が`wp_fractional_scale_manager_v1`をbindする。Qt 5.15のqtwaylandにはこのprotocolの実装が無いので、5.15では整数scaleだけになる。
9. seatとinputを判定する。
   ```bash
   set -o pipefail
   grep -A4 "interface: 'wl_seat'" "$EV/wayland-info.txt" | grep capabilities | tee "$EV/seat.txt"
   QT_LOGGING_RULES="qt.qpa.wayland.input=true" QT_QPA_PLATFORM=wayland WAYLAND_DEBUG=1 timeout 60s ./<app> > "$EV/wayland-input.log" 2>&1; echo "exit=$?" | tee "$EV/wayland-input.exit"
   grep -E 'wl_(pointer|keyboard|touch)[@#][0-9]+\.(enter|down|key|motion)' "$EV/wayland-input.log" | head | tee "$EV/input-events.txt"
   ```
   起動中にuserへ操作を依頼する。agentは入力を注入しない。`capabilities`に`pointer`、`keyboard`、`touch`のうち期待するものがあり、`input-events.txt`に対応するeventが出ることを確認する。eventは来るがUIが反応しない場合はQt側（category `qt.qpa.wayland.input`）、eventが来ない場合はcompositor/seat側として記録する。userが操作できなかった場合は「未判定」とする。
10. 診断用controlで比較する。
    ```bash
    set -o pipefail
    QT_QPA_PLATFORM=xcb timeout 30s ./<app> > "$EV/control-xcb.log" 2>&1; echo "exit=$?" | tee "$EV/control-xcb.exit"
    ```
    eglfsをcontrolに使う場合はcompositorの停止が要るので、userの承認を得てから実行し、`$EV/control-eglfs.log`へ保存する。xcbまたはeglfsで症状が出なければ、Wayland固有として絞る。controlの結果は切り分けの根拠であり、修正として採用しない。
11. 修正または回避策を決め、3回連続で起動と表示を確認する。
    ```bash
    set -o pipefail
    for i in 1 2 3; do env QT_QPA_PLATFORM=wayland <決定した環境変数> timeout 30s ./<app> > "$EV/fix-verify-$i.log" 2>&1; echo "run=$i exit=$?" | tee -a "$EV/fix-verify.exit"; done
    ```
    3回は、起動のたびに変わる要因（compositorとの接続順、configure eventの順）を1回の成功で見逃さないための回数で、経験則による仮置きである。userと合意して`decision-log.md`に書く。
    compositorとappの起動順、socketの作成待ち、`XDG_RUNTIME_DIR`の作成は、board起動直後にだけ問題になることが多い（経験則）。上の3回に加えて1回、決定した環境変数を製品のsystemd unitに書き、rebootからunitで起動した状態（冷起動）で確認する。rebootとunitの変更は承認対象である。
    ```bash
    set -o pipefail
    timeout 30s journalctl -b -u <unit> --no-pager > "$EV/fix-verify-coldboot.log" 2>&1; echo "exit=$?" | tee "$EV/fix-verify-coldboot.exit"
    grep -E 'Failed to create wl_display|The Wayland connection broke|could not connect' "$EV/fix-verify-coldboot.log" | tee -a "$EV/fix-verify.exit"
    ```

## 判定基準
- pass: 問題のstage（runtime dir、接続、protocol error、shell、buffer/EGL、decoration、scale、input）が1つに特定され、根拠行が`evidence.md`にあり、修正後3回の起動がすべてexit `$TO_EXIT`（124、busyboxでは143。`COMMON-QT.md`の「target上の道具」で実装を先に記録する）で同じfail文言が0行、userが3回とも表示を確認し、冷起動の1回も`fix-verify-coldboot.log`に同じfail文言が無くuserが表示を確認した。
- fail: 修正後も同じprotocol errorまたは同じ症状が出る。
- 未判定: compositorのlogを取れない、controlを実行できない、表示をuserに確認してもらえない、判定grepが0件で対象の存在を確認できない。
- 人が確認する3点:
  - `runtime-dir.txt`の`SOCK=`と`ls -l /run/wayland-*`の行。socketが実在するpathを`WAYLAND_DISPLAY`が指していたか（指していなければ「compositorの問題」という報告は誤り）。
  - `wayland-protocol-errors.txt`か`wayland-globals.txt`の、根拠にした1行。「globalが無いのでcompositor側」とする報告では、その名前が`wayland-globals.txt`に無いことを自分で`grep`する。
  - （PMが確認できる点）要約1行目の修正前後の結果（症状が出た回数／試した回数）が`decision-log.md`と同じで、修正後の確認が3回（`fix-verify.exit`の3行）か。

## 証拠
- `<evidence-root>/wayland-debugging/`（`$EV`）に保存する。target上で作った`$EV`は、`COMMON-QT.md`の「target上の道具」（証拠の持ち帰りの項）に従ってhostへcopyする。
- `runtime-dir.txt`、`plugin-candidates.txt`、`wayland-plugins.txt`、`ldd-wayland.txt`、`wayland-info.txt`、`wayland-globals.txt`、`wayland-qt.log`、`wayland-protocol.log`、`wayland-protocol-errors.txt`、`shell-*.log`、`wayland-software.log`、`wayland-egl.log`、`es2gears.log`、`decoration-off.log`、`scale-check.log`、`seat.txt`、`wayland-input.log`、`input-events.txt`、`control-xcb.log`、`fix-verify-{1,2,3}.log`と各`.exit`、`plugin-load-check.txt`、`weston.ini`と`compositor-settings.txt`（westonの場合）、`fix-verify-coldboot.log`、`qtbase-appends.txt`（Yoctoの場合）。
- `stage-table.md`: 各stageのpass/fail/未判定と根拠行。
- 必須の共通file: `environment.yaml`（compositor名/version、libwayland version、shell、buffer integration、`timeout`の実装、使用した環境変数を含む）、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- busyboxの`timeout`のexit code: `embedded/bring-up-new-board.md`の「根拠」（busybox coreutils/timeout.c `timeout_main`）。
- Yoctoのwestonのsocket: oe-core scarthgap meta/recipes-graphics/wayland/weston-init/weston-socket.sh（`/etc/profile.d/`に置かれ、login shellだけが`WAYLAND_DISPLAY`を設定する）。
- QPAの自動選択: 6.10.2 qtbase/src/gui/kernel/qguiapplication.cpp:1502-1531。
- Wayland pluginのfile名: 6.10.2 qtbase/src/plugins/platforms/wayland/CMakeLists.txt:130 `OUTPUT_NAME qwayland`、同qwayland.json。6.5.3/6.8.3/6.9.3 qtwayland/src/plugins/platforms/qwayland-egl/CMakeLists.txt:12 `OUTPUT_NAME qwayland-egl`、qwayland-generic/CMakeLists.txt:11。5.15.19 qtwayland/src/plugins/platforms/qwayland-egl、qwayland-generic。6.5.3、6.8.3、6.9.3のqtbaseには`src/plugins/platforms/wayland`が無い。
- `WAYLAND_DEBUG`のformat: libwayland 1.22.0 src/connection.c `"[%7u.%03u] %s%s%s@%u.%s("`（1.18.0、1.20.0〜1.22.0で同じ）、1.23.0 同`"%s%s%s#%u.%s("`。error行は1.22.0 src/wayland-client.c `%s@%u: error %d: %s`、1.23.0 `%s#%u: error %d: %s`。1.26.0 src/connection.c:1585 `%s%s%s%s%s%s%s#%u%s.%s%s(`（間の`%s`は`WL_DEBUG_COLOR_MAGENTA`等）。colorの有効条件: 1.26.0 src/wayland-client.c:1242-1255（stderrがtty、または`FORCE_COLOR`が空でない。`NO_COLOR`で無効）。libwayland 1.26.0とkwin_wayland `--virtual`で、redirect時escape 0行、`FORCE_COLOR=1`時に`^[[34mwl_display^[[35m#1^[[36m.get_registry`を確認した。
- `Successfully loaded Qt platform plugin`: 6.10.2 qguiapplication.cpp:1326（6.5.3 同:1264）。`even though it was found`: 6.10.2 同:1317-1319（5.15.19 同:1226-1228）。`Ignoring QPA plugin due to mismatching Qt versions`: 6.10.2 qtbase/src/corelib/plugin/qfactoryloader.cpp:324（6.8.3 同:356）。`QT_DEBUG_PLUGINS`とrule file: 6.10.2 qtbase/src/corelib/io/qloggingregistry.cpp:520-541。`loaded library`: 5.15.19 qtbase/src/corelib/plugin/qlibrary.cpp:587、6.10.2/6.9.3/6.8.3 同:538-540、6.5.3 同:524-526。
- `Failed to create wl_display`: 6.10.2 qtbase/src/plugins/platforms/wayland/qwaylanddisplay.cpp:329、6.9.3 qtwayland/src/client/qwaylanddisplay.cpp:328、6.8.3 同:327、6.5.3 同:332、5.15.19 同:149。`The Wayland connection broke`: 6.10.2 qwaylanddisplay.cpp:552、6.9.3 qtwayland同:548、6.8.3 同:532、6.5.3 同:73、5.15.19 同:211。
- shell integrationのkey: 5.15.19 qtwayland/src/plugins/shellintegration/、6.5.3/6.8.3/6.9.3 qtwayland/src/plugins/shellintegration/*/*.json（`xdg-shell-v6`と`xdg-shell-v5`は6.5.3に無い）、6.10.2 qtbase/src/plugins/platforms/wayland/plugins/shellintegration/*/*.json と qtwayland/src/plugins/shellintegration/*/*.json。既定の優先順: 6.10.2 qtbase/src/plugins/platforms/wayland/qwaylandintegration.cpp:425-427、6.9.3 qtwayland/src/client/qwaylandintegration.cpp:412-414、6.8.3 同:410-412、6.5.3 同:408-410、5.15.19 同:398-406。
- `QT_WAYLAND_CLIENT_BUFFER_INTEGRATION`: 6.10.2 qwaylandintegration.cpp:346、6.9.3 qtwayland src/client/qwaylandintegration.cpp:337、6.8.3 同:335、6.5.3 同:333、5.15.19 同:323。
- backend行: `GL_RENDERER` 5.15.19 qsgdefaultcontext.cpp:169、`Using QRhi with backend` 5.15.19 qsgrhisupport.cpp:197、`Creating QRhi with backend` 6.10.2/6.9.3 qsgrhisupport.cpp:1134（6.8.3 同:1130、6.5.3 同:1103）、`OpenGL VENDOR` 6.10.2 qrhigles2.cpp:839（6.9.3 同:804、6.8.3 同:780、6.5.3 同:701）。
- `QT_WAYLAND_DISABLE_WINDOWDECORATION`: 6.10.2 qwaylanddisplay.cpp:918。
- fractional scale: 6.5.3 qtwayland/src/client/qwaylanddisplay.cpp:626-627 と qwaylandfractionalscale.cpp、6.8.3/6.9.3 同:769-772、6.10.2 qtbase/src/plugins/platforms/wayland/qwaylanddisplay.cpp:769-772 と qwaylandfractionalscale.cpp。5.15.19のqtwaylandには無い。
- `qt.qpa.wayland.input`: 6.10.2 qwaylandinputdevice.cpp:60。
- plugin loadの判定: `scripts/check_plugin_load.sh`（`COMMON-QT.md`の「plugin loadの判定」の実装）。key `wayland`は6.8.3 qtwayland/src/plugins/platforms/qwayland-generic/qwayland-generic.json、key `wayland-egl`は同qwayland-egl/qwayland-egl.json。
- westonの設定: weston.ini(5)（https://gitlab.freedesktop.org/wayland/weston/-/blob/main/man/weston.ini.man 、weston 16.0.90のmain、2026-10-14参照）。`shell=`の値（desktop、ivi、kiosk、lua）:98-112、`idle-time=`（既定300秒、0で無効、`-i`が優先）:143-155、`[output]`の`transform=`:548-560、`calibration_helper`と`LIBINPUT_CALIBRATION_MATRIX`の形式:344-367。weston 9以前の`kiosk-shell.so`表記は経験則で、対象versionのman pageで確認する。
- meta-qt6の`qml`のpackage: meta-qt6 6.8 recipes-qt/qt6/qt6.inc:60（`FILES:${PN}-tools`に`${QT6_INSTALL_BINDIR}`）。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: targetへ接続できない、compositor停止や再起動の承認待ち、同じstageで同じ手段を3回試して失敗した。
- escalation: compositorが製品独自でprotocol実装の仕様を確認できない。vendor EGL実装のWayland対応（`wayland-egl`）を検証する手段が無い。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜6時間、人の指示と確認 1〜3時間（修正後3回と冷起動1回の表示確認を含む）、承認待ちの暦日 0〜2日（compositor停止と再起動の承認）。compositor側の不具合の場合は回避策の探索で延びる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=起動・表示・入力の問題が直ったか、2行目=原因の側（application／Qt（upstream）／Qt（vendor patch適用）／compositorの設定／compositorの実装／BSP・driver）の見立てと確度、3行目=回避策が環境変数か`weston.ini`（画面管理programの設定file）の変更か、検証済みか、4行目=量産への影響（imageの`weston.ini`や起動設定の変更で済むか、OTAで配れるか）、5行目=恒久策の工数と暦日、vendorへの問い合わせの有無、6行目=risk上位3つ、7行目=回避策で出荷するか恒久策を待つか、判断者と期限、8行目=担当と次の報告日。
- `COMMON.md`の報告8項目。
- 特定したstageとprotocol/Qt logの根拠行。
- 採用した環境変数と、controlで得た比較結果。
- compositor側に必要な変更があればその内容。

## 次のPlaybook
- 手順6でsoftware backendのみ表示でき`es2gears_wayland`も失敗: `embedded/gpu-driver-investigation.md`へ。`wayland-egl.log`と`environment.yaml`を引き継ぐ。
- 手順6でQtのGL contextだけ失敗: `graphics/opengl-diagnosis.md`へ。`wayland-egl.log`を引き継ぐ。
- 手順2でpluginやlibraryが欠けている: `embedded/yocto-qt-integration.md`へ。`wayland-plugins.txt`と`ldd-wayland.txt`を引き継ぐ。
- protocolは正しくQt Wayland plugin内部の挙動が原因: `debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たし、次の条件もすべて満たす場合 → `debugging/investigate-qt-framework-bug.md`。Qtを含まないcontrol（`weston-simple-egl`、`es2gears_wayland`、`weston-terminal`等）は同じcompositorで正常に動く（controlも失敗するならcompositorかEGL/GPU driver側として扱う）。Qt標準のclass/Itemだけの最小reproducerで再現する。documentedな制約（compositorが提供しないglobalを要する機能、Qt Waylandのplatform notesにある未対応機能）に該当しない。version条件は、同じLTS系列の最新patch release（商用を含む）で再現する（未確認ならframework-bugのstep 6で確認する）。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。可能なら別のcompositor（weston、mutter、kwin等）でも再現するかを記録する。分類は「Qt（QPA plugin: wayland）」とし、Qtの外へ分類しない。Yoctoのimageでは、build hostの`bitbake-layers show-appends qtbase qtwayland`を`$EV/qtbase-appends.txt`に保存し、vendor layerの`.bbappend`かpatchがあれば「Qt（vendor patch適用）」と書く。patchを外したupstreamのQtでも再現してから「Qt（upstream）」と書き、vendor patchの側ならBSP vendorへ回す（`embedded/gpu-driver-investigation.md`の`vendor-escalation.md`）。`wayland-protocol.log`の該当範囲、`stage-table.md`、`runtime-dir.txt`を引き継ぐ。添付logは`qt.qpa.plugin`と`qt.qpa.wayland*`のcategoryに絞る。
- 入力は届くが遅い: `performance/input-latency.md`へ。`wayland-input.log`を引き継ぐ。
- passした場合: `embedded/bring-up-new-board.md`のStage 8へ戻る。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
