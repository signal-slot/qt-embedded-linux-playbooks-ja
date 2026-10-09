# 顧客環境を再現する

## 目的
顧客環境でだけ起きるQt問題を、調査環境との差分を列挙した上で同等環境に再現し、code変更前に問題そのものを再現する。完全に再現できない差分は明示する。

## 前提条件
- 顧客環境の情報を、顧客またはuserから受け取れる。顧客機器へ直接接続する場合は、機器名を挙げたuserの許可が必要である。
- 受け取る情報には個人情報や顧客名が含まれ得るため、`COMMON.md`のmask規則を適用してから保存する。
- 再現環境を作る手段（container、VM、SDK、sysroot、同型board、OS image）のいずれかがある。無い場合は差分一覧の作成までを行う。
- 開発PCでの起動は`COMMON.md`の規則に従う。QPAはoffscreenかvncにし、`timeout`を付ける。顧客機器や組込みtargetでscriptを実行する場合は、`COMMON-QT.md`の「target上の道具」（busyboxの`timeout`、`ldd`の有無、bashの有無）を先に確認する。

## 入力
- 症状の報告（操作、頻度、screenshot、log、core dump）。
- 顧客環境の情報（OS/image、Qt、compiler、architecture、GPU/driver、display stack、環境変数、plugin、third-party library）。
- 調査環境の`environment.yaml`（既にあれば）。

## 実行手順
1. 変数を初期化し、顧客環境で実行してもらう情報収集scriptを`$EV/collect.sh`として用意する。収集は顧客側の操作であるため、scriptは読み取りだけで構成し、項目ごとに別fileへ出力する。

   `collect.sh`はPOSIX shで書き、bashの無いYocto imageやbusybox ashでも動くようにする（配列、`[[`、process substitutionを使わない）。`ldd`が無い環境では`LD_TRACE_LOADED_OBJECTS=1`で代える（`COMMON-QT.md`の「target上の道具」）。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/reproduce-customer-environment"; mkdir -p "$EV"
   cat > "$EV/collect.sh" <<'EOF'
   #!/bin/sh
   # 使い方: sh collect.sh <applicationの絶対path> <出力directory> [<systemd unit名>]
   # 読み取りだけで構成する。無いcommandは "<名前>: not found" として記録し、次の項目へ進む
   # env.txtはこのscriptを実行したshellの環境で、serviceの環境ではない。serviceの環境はservice-*.txtに取る
   set -u
   APP="$1"; OUT="$2"; UNIT="${3:-}"; mkdir -p "$OUT"
   QTVARS='^(QT_|QML|QSG_|QV4_|XDG_|WAYLAND_|DISPLAY|LD_|LANG|LC_|TZ)'
   have() { command -v "$1" >/dev/null 2>&1; }
   { uname -a; cat /etc/os-release; if have ldd; then ldd --version 2>&1 | head -1; fi; } > "$OUT/os.txt" 2>&1
   { grep -m1 -i -E "model name|^Hardware|^Model" /proc/cpuinfo; if have lspci; then lspci | grep -i -E "vga|3d|display"; fi; } > "$OUT/hw.txt" 2>&1
   if have ldd; then ldd "$APP"; else LD_TRACE_LOADED_OBJECTS=1 "$APP"; fi > "$OUT/ldd.txt" 2>&1
   QTCORE=$(awk '/libQt[56]Core\.so/ {print $3; exit}' "$OUT/ldd.txt")
   if [ -n "$QTCORE" ] && [ -f "$QTCORE" ]; then
     echo "$QTCORE" > "$OUT/qtcore-path.txt"
     grep -a -o 'Qt [0-9.]* ([[:print:]]*build; by [[:print:]]*)' "$QTCORE" | head -1 > "$OUT/qt-build-string.txt"
   else
     echo "QtCore not found in ldd output" > "$OUT/qtcore-path.txt"
   fi
   env | grep -E "$QTVARS" > "$OUT/env.txt"
   # 製品の起動unitと、動いているprocessの実際の環境（/proc/<pid>/environは他userのprocessではrootが要る）
   PID=""
   if [ -n "$UNIT" ] && have systemctl; then
     { systemctl cat "$UNIT"; echo "--- show"; systemctl show -p Environment -p EnvironmentFiles -p User -p ExecStart -p After -p MainPID "$UNIT"; } > "$OUT/service-unit.txt" 2>&1
     PID=$(systemctl show -p MainPID "$UNIT" 2>/dev/null | cut -d= -f2)
   elif have pidof; then
     PID=$(pidof "$(basename "$APP")" 2>/dev/null | awk '{print $1}')
   fi
   if [ -n "$PID" ] && [ "$PID" != 0 ] && [ -r "/proc/$PID/environ" ]; then
     tr '\0' '\n' < "/proc/$PID/environ" | grep -E "$QTVARS" > "$OUT/service-env.txt"
   else
     echo "process environ not readable (pid=${PID:-none})" > "$OUT/service-env.txt"
   fi
   # loggingのrule file（serviceの環境の値を優先）とKMS config fileの中身
   LCONF=$(sed -n 's/^QT_LOGGING_CONF=//p' "$OUT/service-env.txt"); [ -n "$LCONF" ] || LCONF="${QT_LOGGING_CONF:-}"
   KCONF=$(sed -n 's/^QT_QPA_EGLFS_KMS_CONFIG=//p' "$OUT/service-env.txt"); [ -n "$KCONF" ] || KCONF="${QT_QPA_EGLFS_KMS_CONFIG:-}"
   for f in "$LCONF" /etc/xdg/QtProject/qtlogging.ini "${HOME:-/root}/.config/QtProject/qtlogging.ini" "$KCONF"; do
     [ -n "$f" ] || continue
     if [ -f "$f" ]; then echo "=== $f"; cat "$f"; else echo "=== $f: not found"; fi
   done > "$OUT/qt-config-files.txt" 2>&1
   { cat /proc/cmdline; } > "$OUT/cmdline.txt" 2>&1
   dmesg > "$OUT/dmesg.txt" 2>&1 || echo "dmesg: not readable" > "$OUT/dmesg.txt"
   for c in "glxinfo -B" "eglinfo" "vulkaninfo --summary"; do
     set -- $c
     if have "$1"; then $c 2>&1 | head -60; else echo "$1: not found"; fi
   done > "$OUT/gpu.txt" 2>&1
   { if have fc-list; then fc-list | wc -l; else echo "fc-list: not found"; fi; locale; cat /etc/timezone; } > "$OUT/locale-font.txt" 2>&1
   APPDIR=$(dirname "$APP")
   { ls -l "$APPDIR"/qt.conf "$APPDIR"/../plugins/platforms "$APPDIR"/../qml; cat "$APPDIR"/qt.conf; } > "$OUT/deploy-layout.txt" 2>&1
   { id -u; mount | grep -E ' / | /opt '; readlink -f "$(command -v timeout)"; } > "$OUT/runtime.txt" 2>&1
   if have qtdiag; then qtdiag; elif have qtdiag6; then qtdiag6; else echo "qtdiag: not found"; fi > "$OUT/qtdiag.txt" 2>&1
   echo "done" > "$OUT/collect-complete.txt"
   EOF
   ```

   Qt libraryのpathは`ldd`の結果から求めるため、顧客に書き換えてもらう箇所は引数の2つ（製品がserviceで起動する場合は3つ目のunit名を加えた3つ）だけである。`env.txt`はscriptを実行したshellの環境であり、serviceから起動した製品の環境ではない。「手動では動くがserviceから起動すると落ちる」症状では、`service-unit.txt`の`Environment=`と`service-env.txt`（`/proc/<pid>/environ`）を`env.txt`と比べる。`/proc/<pid>/environ`は他userのprocessではrootでないと読めないので、読めなければ`service-env.txt`にその旨が残る。`qt-config-files.txt`には、`QT_LOGGING_CONF`の指すfile、`/etc/xdg/QtProject/qtlogging.ini`、userの`~/.config/QtProject/qtlogging.ini`（`QT_DEBUG_PLUGINS`や`QT_LOGGING_RULES`を上書きしうる）と、`QT_QPA_EGLFS_KMS_CONFIG`の指すKMS config fileの中身が入る。`dmesg.txt`はkernelの`dmesg_restrict`により非rootでは読めないことがある。これらにはhostnameやserial numberが含まれ得るので、受け取ったらmaskしてから保存する。`qt-build-string.txt`はQtCoreに埋め込まれたbuild文字列（`Qt <version> (<arch> ... build; by <compiler>)`）である。`qtdiag`（`GLOSSARY.md`）が無い環境では`qtdiag.txt`が`not found`になるが、他の項目は取れる。`runtime.txt`の最後の行は`timeout`の実装（busyboxなら`/bin/busybox`）で、下のexit codeの読み方に使う。

   問題発生時のlogを取る前に、製品がserviceで動いているかを確認する。eglfsは画面のDRM master（`GLOSSARY.md`）を取るので、稼働中のserviceを残したまま製品を手で2つ目として起動すると、2つ目は画面を取れずに別の症状で失敗する。顧客に`systemctl stop <unit>`を実行してもらってから取得し、取得後に`systemctl start <unit>`で戻してもらう。serviceの停止は顧客機器の操作なので、userと顧客の承認を得てから依頼する。停止できない場合は、unitに`QT_DEBUG_PLUGINS=1`等を一時的に足すdrop-in（`systemctl edit <unit>`）で取得する案を示し、どちらにしたかを`decision-log.md`に書く。serviceの環境変数は`service-env.txt`の値を次のcommandの`env`に足して、serviceと同じ条件にする。問題発生時のlogは、次を顧客に実行してもらう。

   ```bash
   timeout 60s env QT_DEBUG_PLUGINS=1 QT_LOGGING_RULES="qt.qpa.*=true" \
     QT_MESSAGE_PATTERN="[%{time process}] %{category} %{type} %{function}: %{message}" \
     <applicationの絶対path> > <出力directory>/plugin-debug.log 2>&1; echo "$?" > <出力directory>/plugin-debug-exit-code.txt
   ```

   `plugin-debug-exit-code.txt`の124（busyboxでは143。`COMMON-QT.md`の「target上の道具」で実装を先に記録する）は60秒間生きていたことを示し、crashではない。

   crashがあれば`coredumpctl info`の出力も含めてもらう。core本体の送付は顧客の承認が必要であり、受け取る場合もevidenceには置かずlocal保管にする。受け取った出力はmask後に`$EV/customer-env/`へ置き、`collect-complete.txt`が無ければscriptが途中で止まったとして記録する。
2. 調査環境で同じscriptを実行し、`$EV/investigation-env/`へ保存する。

   ```bash
   env -u DISPLAY -u WAYLAND_DISPLAY sh "$EV/collect.sh" /abs/path/to/app "$EV/investigation-env"
   ```

   開発PCでは`DISPLAY`と`WAYLAND_DISPLAY`を外して実行し、`glxinfo`がhostの画面へ接続しないようにする（`COMMON.md`の「証拠の保存」）。その結果`gpu.txt`のGLX部分は取れないので、`environment-diff.md`ではGPU行を「調査側は未取得（hostの画面を使わないため）」と書く。
3. 差分一覧`$EV/environment-diff.md`を作る。項目ごとに「顧客 / 調査 / 影響の見込み（高/中/低）/ 再現環境で合わせるか」を書く。

   ```bash
   for f in env.txt service-env.txt service-unit.txt qt-config-files.txt cmdline.txt os.txt gpu.txt locale-font.txt deploy-layout.txt runtime.txt qt-build-string.txt; do
     test -f "$EV/customer-env/$f" || echo "顧客側に無い: $f" >> "$EV/missing-items.txt"
     diff <(sort "$EV/customer-env/$f") <(sort "$EV/investigation-env/$f") > "$EV/diff-$f"
   done
   diff <(awk '{print $1, $3}' "$EV/customer-env/ldd.txt" | sort) <(awk '{print $1, $3}' "$EV/investigation-env/ldd.txt" | sort) > "$EV/diff-ldd.txt"
   ```

   `missing-items.txt`に出た項目は「差分なし」ではなく「未取得」として表に書く。最低限、次を項目に含める: OS/kernel、glibc、Qt version/edition/build元/patch、QPA（`QT_QPA_PLATFORM`。`service-env.txt`の値を優先する）、serviceの環境と対話shellの環境の差、`qtlogging.ini`とKMS config、kernel command line、render loop/backend、GPU/driver version、compositor、DPI/screen構成、locale/timezone/font、third-party libraryのversion、環境変数、filesystemのread-only有無、実行user（root/non-root）。
4. 再現環境を作る。影響「高」の差分を優先して合わせる。
   - 同じdistro/version: `docker run -it --rm ubuntu:22.04`（またはpodman）に同じQtを入れる。imageのpullとQtのinstallはdownloadにあたるため、承認を得てから実行する。GPUが要る場合は`--device /dev/dri`を渡し、softwareで足りるなら`QT_QUICK_BACKEND=software`で比較する。
   - 同じimage: 顧客のOS imageをVMで起動する、またはYoctoなら同じ`MACHINE`/`DISTRO`でbuildしたimageを`runqemu`で起動する。
   - 同じtarget: 同型boardに同じimageをflashする。flashは承認を得てから実行する。
   - 同じSDK/sysroot: `environment/setup-cross-compilation.md`または`environment/setup-yocto-qt.md`で作る。
   再現環境でstep 1のscriptを実行して`$EV/reproduction-env/`へ保存し、差分が縮んだことを`environment-diff.md`へ反映する。
5. 顧客と同じbinaryを使う。顧客に配布したものと同じbuild（同じcommit、同じQt、同じdeploy手順）を再現環境に置き、`ldd`と`sha256sum`で一致を確認する。再buildが必要な場合は、同じcommitと同じQtで行い、差異（compiler版等）を記録する。
6. 問題を再現する。顧客の操作手順を`$EV/run-scenario.sh`として自動化し、最低10回実行する（10回は経験則による仮置き。userと合意して`decision-log.md`に書く。間欠的な症状で顧客報告の頻度が低いなら回数を増やす）。`run-scenario.sh`の終了code規約を次のとおり決め、script内で症状を検出して返す。
   - 0: scenarioを最後まで実行し、症状は出なかった。
   - 1: 症状を検出した（crash、freeze、描画異常など、検出方法をscript冒頭のcommentに書く）。
   - 124: `timeout`で打ち切った（busyboxの`timeout`では143。targetで回す場合は`case`に143も加える）。
   - それ以外: scenario自体の失敗（起動しない、操作対象が無い）。

   ```bash
   for i in $(seq 1 10); do
     timeout 300s "$EV/run-scenario.sh" > "$EV/scenario-run-$i.log" 2>&1; rc=$?
     case "$rc" in 0) flag=0;; 1) flag=1;; *) flag=invalid;; esac
     echo "scenario_exit_code,code,$i,$rc,customer-like-v1,raw,$(date -Is)" >> "$EV/measurements.csv"
     echo "repro,flag,$i,$flag,customer-like-v1,raw,$(date -Is)" >> "$EV/measurements.csv"
   done
   ```

   再現率は`flag`が0または1のrunだけを分母にし、`repro_rate,percent,all,<値>,customer-like-v1,ratio,<timestamp>`として書く。`invalid`が1回でもあればscenarioを直してからやり直す。再現したら、再現環境の`environment.yaml`と`environment-diff.md`を確定し、症状に応じたdebugging Playbookへ移る。
7. 再現しない場合、残っている差分を1つずつ顧客側に合わせて再試行する。合わせられない差分（vendor driver、実機固有hardware、顧客data）は`environment-diff.md`に「合わせられない」と理由を書く。3回合わせても再現しなければ、顧客環境での追加log取得（step 1のlogging設定）を依頼して停止・報告する。
8. code変更は再現後に限る。再現前に変更が必要になった場合（例: 計測用のlog追加）は、承認を得て、変更の有無で再現率が変わらないことを確認する。
9. 原因（または原因候補の差分）をCOMMON.mdの5分類（Confirmed root cause / Strong hypothesis / Ruled-out causes / Unknowns / Confidence）で`decision-log.md`へ書く。合わせた結果再現しなくなった差分はRuled-outに、合わせられない差分はUnknownsに書く。

## 判定基準
- pass: `environment-diff.md`が全項目埋まり（未取得の項目はその旨を明記）、再現環境の`environment.yaml`があり、`measurements.csv`に有効な10回以上の試行（`flag`が0か1）と再現率が記録され、再現率が顧客報告の頻度と同程度（間欠なら10回中1回以上）であり、原因候補をCOMMON.mdの5分類で記録している。
- fail: 影響「高」の差分を全て合わせても有効な10回中0回で、顧客側では継続して発生している。
- 未判定: 合わせられない差分が残り、その差分が影響「高」である。この場合は、顧客環境での追加情報取得を依頼し、Strong hypothesisとして「差分Xが原因である可能性」を書いて停止・報告する。未判定は完了ではない。
- 「10回中1回以上」と「3回合わせても」の回数は経験則による仮置きである。userと合意した値を`decision-log.md`に書く。
- 人が確認する3点:
  - `environment-diff.md`の影響「高」の行が、すべて「合わせた」か「合わせられない（理由）」のどちらかになっていること。`missing-items.txt`の項目が「差分なし」と書かれていないこと。
  - （PMが確認できる点）要約1行目の再現率が`measurements.csv`の再現した回数／試した回数と同じで、試した回数が10以上か。`environment-diff.md`の「合わせられない」行の数が要約3行目と合うか。
  - `customer-env/`と再現環境の`qt-build-string.txt`、`ldd.txt`（`diff-ldd.txt`）で、Qt versionとQtCoreのpathが一致していること。

## 証拠
- `<evidence-root>/reproduce-customer-environment/`に次を保存する。
  - `collect.sh`、`customer-env/`、`investigation-env/`、`reproduction-env/`（全てmask後）。
  - `environment-diff.md`、`diff-*.txt`、`missing-items.txt`。
  - `run-scenario.sh`（終了code規約をcommentに含む）、`scenario-run-*.log`。
  - 顧客から受け取った`plugin-debug.log`、screenshot、`coredumpctl info`出力（mask後）。
- 必須の共通file: `environment.yaml`（再現環境のもの）、`evidence.md`、`measurements.csv`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Gentoo、systemdで`collect.sh`を実行）。
- `qtlogging.ini`の探索順（`QT_LOGGING_CONF`、Qtのdata path、`GenericConfigLocation`の`QtProject/qtlogging.ini`）: 6.10.2 qtbase/src/corelib/io/qloggingregistry.cpp:343-370。
- `QT_QPA_EGLFS_KMS_CONFIG`を読む箇所: 6.10.2 qtbase/src/platformsupport/kmsconvenience/qkmsdevice.cpp:1007、qtbase/src/platformsupport/input/shared/qoutputmapping.cpp:55（5.15.19 qkmsdevice.cpp:1041、input/shared/qtouchoutputmapping.cpp:51）。
- `collect.sh`は`bash --posix -n`で構文を確認し、手元（Gentoo、systemd）で実行した。unit名に停止中のsystem unitを与えると`service-unit.txt`に`systemctl cat`の内容が入り、`MainPID=0`なので`service-env.txt`が`process environ not readable (pid=0)`になった。unit名を省くと`pidof`で同名の動いているprocessの環境が入った（同名processが複数あれば先頭の1つ）。`qtlogging.ini`が無い場合は`qt-config-files.txt`に`not found`と残った（2026-10-14）。
- QtCoreのbuild文字列（`Qt <version> (<arch> ... build; by <compiler>)`）: 5.15.19 qtbase/src/corelib/global/qlibraryinfo.cpp:356、6.10.2 同:220。

## 終了条件
- 完了: 判定基準のpassを満たす。
- 中断: 顧客機器への接続、imageのflash、core dumpの受領、container imageのdownloadに承認が無い。顧客から情報収集の結果が返らない。差分を3回合わせても再現しない（step 7）。判定基準の未判定またはfailに該当した。いずれの場合も、差分一覧、試した組み合わせ、再現率0/Nを報告して止める。
- escalation: 非公開のvendor driver/BSP情報が無いと差分を埋められない。顧客dataを使わないと再現しない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜12時間（10回以上のscenario実行を差分の組み合わせごとに行う）、人の指示と確認 1〜3時間、承認待ちの暦日 2〜10日（顧客の情報収集と追加logの受け取り待ち）。顧客からの回答待ちが暦日を支配する。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=顧客環境の問題を再現したか（再現率N/M）、2行目=原因の側の候補となった差分（serviceの環境、driver等）、3行目=合わせられなかった差分（本番との環境差）、4行目=影響する顧客環境と製品version、5行目=顧客に依頼すること（追加log、serviceの停止、core dumpの送付）とその期限、再現にかかった工数、6行目=risk上位3つ（再現できない差分が原因である可能性）、7行目=顧客へ依頼を出すか、判断者と期限、8行目=担当、顧客の回答期限、次の報告日。
- `COMMON.md`の報告8項目。
- `environment-diff.md`（合わせた差分、合わせられない差分とその理由、未取得の項目）。
- 再現環境の作り方（container/VM/image/boardのどれか、手順、binaryの一致確認）。
- 再現率と、再現に必要だった条件。

## 次のPlaybook
- 再現した: crash → `debugging/investigate-crash.md`、freeze → `debugging/investigate-hang-or-ui-freeze.md`、描画 → `debugging/investigate-rendering-problem.md`、memory → `debugging/investigate-memory-leak.md`。引き継ぐ証拠: 再現環境の`environment.yaml`、`environment-diff.md`、`run-scenario.sh`、`measurements.csv`。
- 再現環境の構築自体がcross compileやYoctoを要する → `environment/setup-cross-compilation.md`、`environment/setup-yocto-qt.md`。引き継ぐ証拠: `customer-env/`。
- 差分がGPU driverに絞れた → `embedded/gpu-driver-investigation.md`。Wayland/EGLFS固有 → `embedded/wayland-debugging.md`、`embedded/eglfs-debugging.md`。
- 差分がQt versionのみで、`debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合 → `debugging/investigate-qt-framework-bug.md`。version条件は、同じLTS系列の最新patch release（商用を含む）で再現すること。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。引き継ぐ証拠: 両versionでの`measurements.csv`、`run-scenario.sh`、`environment-diff.md`。
- deploy物の構成差（plugin、QML module不足） → `deployment/qt-application-deployment.md`。引き継ぐ証拠: `customer-env/plugin-debug.log`、`customer-env/deploy-layout.txt`、`diff-ldd.txt`。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
