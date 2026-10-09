# Qt製品のrelease readinessを確認する

## 目的
candidate buildについて、必須gateと推奨gateの結果を表で示し、blockerと受容可能なknown limitationを分けて報告する。release可否の判定はuserが行い、agentは判定材料を揃える。

## 前提条件
- candidate buildのartifact（CIが生成したもの）、CIのbuild記録（job ID、commit hash、artifact hash、builder image）、build log、`deployment/qt-application-deployment.md`の証拠がある。
- previous production versionのartifactが入手できる。なければupgrade gateは「未判定」になる。
- 実機またはそれと同等のtarget imageで、update、rollback、disk full、watchdog、電源断の試験ができる。実機へのdeploy、update、rollback、電源断、factory reset、flash、diskを埋める操作は`COMMON.md`の承認対象であり、操作ごとに承認を得る。
- `syft`、`grype`、署名検証tool（`gpg`、`rpm`、`signtool`、`codesign`、`apksigner`のうち該当するもの）が使える。`syft`/`grype`のinstallは承認を得てから行い、optionは対象環境で`--help`を確認する。
- Yocto imageとOTA bundleで出荷する組込み製品は、app recipe、image、bundleの署名とA/B、量産firmwareの作り方を`embedded/yocto-app-integration-ota.md`で先に済ませ、その証拠（`license.manifest`、`qt-licenses.tsv`、bundleの署名検証を含む`ota-verification.md`、`build-ids.txt`）を入力にする。このPlaybookの手順1と手順3の「配布tree」は、その場合image（rootfs）とOTA bundleと読み替える。
- 実機で行うstep（手順5〜9）は`COMMON-QT.md`の「target上の道具」（`timeout`の実装、read-only rootfs、`scp -O`、証拠の持ち帰り）に従う。開発PCでの起動は`COMMON.md`の規則に従う。QPAはoffscreenかvncにし、`timeout`を付ける。

## 入力
- candidate buildのversionとtag。
- CIのbuild記録。agentが作ったものではなく、CI systemが保存したもの（job ID、commit hash、artifact名とsha256、builder image digest）。
- 既知defect一覧と、productの性能budget（起動時間、memory、frame time）。
- `deployment/qt-application-deployment.md`の`runtime-dependencies.md`、`sbom-components.txt`、`symbols.md`、署名検証の出力。
- applicationの起動完了を示すlog文言とversionの出力方法。
- 対象region/locale/timezoneの一覧、log容量の上限、規制・機能安全の要件の有無。機能安全の要件がある場合は、安全に関わる表示の実装方式（例: Qt Safe Renderer。Qt for Device Creation Enterpriseに含まれる。`GLOSSARY.md`の「商用のみのtool・module」）も聞く。方式の選択と妥当性の判断は安全担当者が行う。
- 連続稼働の要件（1回の稼働時間、24時間稼働か）と代表workflow。設定やuser dataを保存する操作と、その保存先のfilesystem。
- Qtのlicense形態（OSSのLGPL/GPLか、commercial licenseか）と、機器のsecure boot、署名付きOTA、read-only rootfsの有無。不明ならuserに確認し、推測で埋めない。
- Yocto製品の場合、image名、`MACHINE`、Yoctoのrelease名（kirkstone、scarthgap等）、`INCOMPATIBLE_LICENSE`の設定値。
- `embedded/yocto-app-integration-ota.md`から来た場合は、その`license.manifest`、`qt-licenses.tsv`、`ota-verification.md`、`build-ids.txt`。`embedded/yocto-qt-integration.md`から来た場合は、その`image-manifest.txt`。
- `consulting/license-technical-facts.md`を先に行った場合は、その`license-facts.md`、`legal-questions.md`、法務の回答の記録（あれば）。手順11ではこれを読み、同じ事実を作り直さない。
- release判定の予定日、法務の回答期限（license事実のgateの判断。release判定日より前に置く）、規制担当（QA/RA）の回答期限。期限が無ければuserに決めてもらい、`decision-log.md`に書く。
- release可否、脆弱性の受容、既知defectの分類、risk受容の承認者の役割。組織で決まっていなければ、成果物の「承認者の役割の例」を示してuserに決めてもらい、`decision-log.md`に書く。担当engineerが単独で承認者にならない。

## 実行手順
0. 証拠の出力先とpathを初期化する。gateの判定対象は常にcandidate artifactであり、agentの手元のcheckoutやlocal buildではない。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/release-readiness"; mkdir -p "$EV"
   CAND=/abs/path/to/candidate-artifacts      # CIからdownloadしたartifact（downloadは承認を得る）
   CI_RECORD=/abs/path/to/ci-build-record      # CIが保存したbuild記録（job ID、commit、artifact hash）
   TREE="$EV/candidate-tree"; mkdir -p "$TREE"
   REPO=/abs/path/to/repository
   READY_MARKER='app: ready'
   export QT_QPA_PLATFORM=offscreen     # COMMON.md「証拠の保存」。描画を見るstepだけ vnc:port=5901
   ```
1. candidate artifactの素性を、CIのbuild記録と突き合わせる。
   ```bash
   set -o pipefail
   (cd "$CAND" && sha256sum -- *) | tee "$EV/artifact-hashes.txt"
   cp "$CI_RECORD" "$EV/ci-build-record.txt"
   git -C "$REPO" rev-parse "<tag>^{commit}" | tee "$EV/tag-commit.txt"
   tar -C "$TREE" -xf "$CAND/app-<version>.tar"          # 配布形式に合わせて展開する
   find "$TREE" \( -name 'libQt6Core.so.6' -o -name 'libQt5Core.so.5' \) | tee "$EV/candidate-qtcore-path.txt"   # deploy scriptのtreeでは lib/ でなく lib64/ 等になる（qt.confのLibraries）
   wc -l < "$EV/candidate-qtcore-path.txt"   # 2以上なら複数のQtが同梱されている。どれを使うかをqt.confとRUNPATHで決めて decision-log.md に書く
   QTCORE="<candidate-qtcore-path.txt から decision-log.md で選んだpath>"
   strings -a "$QTCORE" | grep -E "^Qt [56]\.[0-9]+\.[0-9]+ \(" | tee "$EV/candidate-qt-version.txt"   # QTCOREが空の場合、Qtをtarget image側が持つ構成（Yocto等）なら「対象なし」、Qtを同梱する配布形式ならdeployを経ていないartifactなのでfail
   ```
   `artifact-hashes.txt`の各hashがCIのbuild記録のhashと一致すること、CIのbuild記録のcommitが`tag-commit.txt`と一致することを確認し、`provenance.md`に表で書く。CIのbuild記録が無い場合、agentの手元でbuildしたartifactで代用しない。
2. reproducible buildを確認する。同じcommitを、CIと同じbuilder image（digest一致）、同じbuild path、空のbuild directoryでもう1回buildし、candidateを展開したtreeとhashを比較する。CIで別のclean jobとして実行するのが基本で、localで行う場合も同じcontainer imageと同じpathを使う。
   ```bash
   set -o pipefail
   (cd "$TREE" && find . -type f -exec sha256sum {} + | sort -k2) > "$EV/tree-candidate.sha256"
   # 再buildしたartifactを $EV/rebuild-tree へ展開した後
   (cd "$EV/rebuild-tree" && find . -type f -exec sha256sum {} + | sort -k2) > "$EV/tree-rebuild.sha256"
   wc -l < "$EV/tree-candidate.sha256"   # 0なら展開失敗
   diff "$EV/tree-candidate.sha256" "$EV/tree-rebuild.sha256" | tee "$EV/rebuild.diff"
   ```
   差分が出たfileは、timestampやbuild path埋め込みが原因かを`strings`で確認し、`decision-log.md`に書く。
3. SBOMと脆弱性scanを、candidateを展開したtreeに対して行う。
   ```bash
   syft dir:"$TREE" -o spdx-json > "$EV/sbom.spdx.json"
   python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); [print(p.get("name"), p.get("versionInfo")) for p in d.get("packages",[])]' "$EV/sbom.spdx.json" | sort -u > "$EV/sbom-components.txt"
   grype "sbom:$EV/sbom.spdx.json" --fail-on high > "$EV/grype.txt" 2>&1; echo "exit=$?" >> "$EV/grype.txt"
   ```
   Yocto imageで出荷する製品では、`syft dir:`はimage全体のcomponentとQtをsourceからbuildした事実を拾いきれないので、`create-spdx` classの出力（`${DEPLOY_DIR_IMAGE}/<image名>.spdx.tar.zst`）と手順11（c）の`license.manifest`を一次の証拠にし、`syft`の結果は補助にする（根拠R3）。`create-spdx`はscarthgapの`INHERIT_DISTRO`の既定に入っている。kirkstoneでは`INHERIT += "create-spdx"`の有無を`bitbake -e <image> | grep -E '^INHERIT='`で確認し、無ければ未判定とする。
   ```bash
   set -o pipefail
   DEPLOY_DIR_IMAGE=$(bitbake -e <image> | sed -n 's/^DEPLOY_DIR_IMAGE="\(.*\)"/\1/p')   # tmpのdirectory名は決め打ちしない
   ls -l "$DEPLOY_DIR_IMAGE"/*.spdx.tar.zst 2>&1 | tee "$EV/yocto-spdx.txt"   # Yocto製品のみ。build hostで実行する
   ```
   `sbom-components.txt`にQt（配布するmodule）と、`runtime-dependencies.md`の各第三者componentが載っているかを照合し、載っていないものを`sbom-missing.txt`に書く。検出0件のcomponentがあると脆弱性scanはその分だけ常にpassするので、`sbom-missing.txt`が空でない限りscanの結果をpassに数えない。`High`と`Critical`の各項目について、受容する場合は受容理由をuserから取得し、承認者の役割と氏名と日付を`vuln-acceptance.md`に書く（承認者は成果物の「承認者の役割の例」の表と、`COMMON.md`の「承認が必要な操作」に従う）。列は成果物の「risk受容の記録」と同じにする。
4. 署名を検証する。candidate artifactすべてに対して実行し、出力を保存する。
   ```bash
   set -o pipefail
   gpg --verify "$CAND/app.tar.gz.sig" "$CAND/app.tar.gz" 2>&1 | tee "$EV/signature.txt"; rpm -K "$CAND/app.rpm" 2>&1 | tee -a "$EV/signature.txt"
   signtool verify /pa /v app.exe; codesign --verify --deep --strict --verbose=2 app.app; apksigner verify app.apk
   ```
5. secure update、upgrade、rollbackを実機で検証する。各操作（update、改ざんartifactのupdate、rollback）の直前にuserの承認を得てから実行する。
   - previous production versionを入れた機器へcandidateをupdateし、起動確認（`READY_MARKER`とversion出力）を記録する。
   - 1 byte書き換えた改ざんartifactのupdateが拒否されることを確認する。
   - 設定fileとuser dataがupgrade後も読めることを確認する。
   - rollbackして、previous versionが起動し、user dataが読めることを確認する。
   - update機構がRAUC、swupdate、OSTree等の場合は、その状態表示command（例: `rauc status`、`ostree admin status`）の出力を各操作の前後で`$EV/update-*.txt`へ保存する。
   - read-only rootfsの製品では、この手順がapplicationの唯一の恒久配置経路である（`COMMON-QT.md`の「target上の道具」）。`deployment/qt-application-deployment.md`の手順13で確かめた原子性は、同じupdate機構で行ったものを使い、`mount -o remount,rw`での直接書込みの結果で代えない。
6. crash dumpの個人情報対策を確認する。判定は、upload前にmask処理が入っていることをcodeで確認することで行う。
   - crash reporter（Crashpad、Breakpad、独自実装、systemd-coredump）のupload経路をcodeで追い、upload前に呼ばれるmask/除外処理のfile:lineを`crash-dump-review.md`に書く。upload経路が無く、dumpが機器外へ出ない場合はその根拠（設定fileのpath等）を書く。
   - 実製品のbinaryを、実dataに相当するtest data（userが用意したもの）で動かしてcrashさせ、そのdumpに対してmask処理後の出力を確認する。実機でcrashを起こす操作は承認を得てから行う。
   ```bash
   cat /proc/sys/kernel/core_pattern; ulimit -c
   coredumpctl list --no-pager | tail -3
   coredumpctl dump <PID> -o "$EV/core.dump"              # systemd-coredumpの場合
   strings -a "$EV/core.dump" | grep -ciE "<test dataに入れた識別用の文字列>"   # mask前後で件数を比べる補助確認
   ```
   `strings`のgrepは補助確認であり、hitが0件でも「含まれない」証明にはならない。dump本体はmaskして保存し、外部へ送らない。
7. loggingの容量とrotation、連続稼働でのmemoryとfdの増加を測る。設定の確認と、代表workflowを実行しながらの時系列で行う。
   ```bash
   set -o pipefail
   systemd-analyze cat-config systemd/journald.conf | grep -E "^(SystemMaxUse|RuntimeMaxUse|SystemMaxFileSize|MaxRetentionSec)" | tee "$EV/journald-limits.txt"   # drop-in（journald.conf.d）を含む
   cat /etc/logrotate.d/<app> | tee "$EV/logrotate.txt"
   for i in $(seq 0 12); do printf '%s,%s,%s\n' "$(date +%s)" "$(du -sb /var/log/journal | cut -f1)" "$(du -sb /var/log/<app> | cut -f1)"; sleep 300; done | tee "$EV/log-size-timeseries.csv"
   # 連続稼働（soak）。代表workflowを回し続けながら、applicationのPss、fd数、thread数を一定間隔で取る
   PID="$(systemctl show -p MainPID --value <app>.service)"
   while kill -0 "$PID" 2>/dev/null; do printf '%s,%s,%s,%s\n' "$(date +%s)" "$(awk '/^Pss:/{print $2}' /proc/$PID/smaps_rollup)" "$(ls /proc/$PID/fd | wc -l)" "$(ls /proc/$PID/task | wc -l)"; sleep 600; done | tee "$EV/soak-timeseries.csv"   # 終了は入力の稼働時間で止める
   ```
   60分の時系列から1時間あたりの増加量（bytes/h）を求め、`増加量 × 24 + 開始時の容量`をlog上限と比べる。60分の測定と24時間の外挿は経験則による仮置きで、製品の連続稼働時間とrotation周期に合わせ、userと合意して`decision-log.md`に書く。application独自のlog fileも同じ方法で測る。値は`measurements.csv`に`metric=log_growth,unit=bytes_per_hour`で書く。
   連続稼働は、入力の1回の稼働時間（無ければ48時間。経験則による仮置き。userと合意して`decision-log.md`に書く）続け、`soak-timeseries.csv`の後半の半分でPss、fd数、thread数が単調に増えていないかを見る。増えている場合は、画面一巡後に止まるcacheか本当のleakかを`performance/memory-performance.md`と`debugging/investigate-memory-leak.md`の測り方で分ける。24時間稼働の機器で数日後にOOMやfd枯渇に達する増加は、`COMMON.md`の「severityの尺度」に従ってhighに引き上げる。`/proc/<pid>/smaps_rollup`はkernel 4.14以降で、無ければ`/proc/<pid>/status`の`VmRSS`で代え、代えたことを書く。値は`measurements.csv`に`metric=soak_pss_kb`、`soak_fd`、`soak_threads`で書く。
8. watchdog、disk full、電源断の試験を行う。各操作の直前に承認を得る。
   ```bash
   set -o pipefail
   systemctl show <app>.service -p WatchdogUSec -p Restart -p NRestarts | tee "$EV/watchdog-before.txt"
   kill -STOP "$(systemctl show -p MainPID --value <app>.service)"        # hangを注入する（承認を得てから）
   sleep 120; systemctl show <app>.service -p NRestarts -p MainPID | tee "$EV/watchdog-after.txt"
   fallocate -l "$(df --output=avail -B1 /data | tail -1)" /data/fill.bin  # disk full（承認を得てから）。自分が作ったfileのみ削除してよい
   ```
   `sleep 120`は例で、`WatchdogUSec`より長くする。`NRestarts`が増え、`MainPID`が変わり、新しいprocessで`READY_MARKER`が出ればwatchdogは動いている。`WatchdogUSec=0`かつapplicationがsd_notifyを使っていない場合は、watchdog gateはfailである。hardware watchdogを使う製品は、userが指定する確認手順が無い限り未判定とする。disk fullでは起動と保存操作を行い、保存失敗がuserへ通知されることを確認してから`/data/fill.bin`を削除する。
   電源断の試験は、起動できるかではなく、書込み中の電源断で設定とuser dataが消えるか壊れるかを見る。
   - 保存先のfilesystemとmount optionを記録する: `findmnt -no SOURCE,FSTYPE,OPTIONS -T <保存先directory> | tee "$EV/powercut-fs.txt"`（ext4の`data=`、`commit=`、ubifs、`sync`等）。
   - 試験の前に、保存前の設定file（旧値）と、同じ保存操作を電源断なしで行った後の設定file（新値）のsha256を`$EV/powercut-expected.txt`に取る。
   - 保存操作の直後（操作から0〜1秒の間で時刻をずらす）に電源を切り、起動後に設定fileのsha256と保存先directoryの一覧（`ls -la`、残った一時file）を`$EV/powercut-<n>.txt`に取る。これを10回以上繰り返す（回数とtimingは経験則による仮置き。userと合意して`decision-log.md`に書く）。電源の操作はuserか、userが用意した電源制御装置で行う。
   - codeで、保存に`QSaveFile`か`QSettings`を使っているか、`QSettings::sync()`の後に`status()`を確認しているか、`setAtomicSyncRequired(false)`にしていないかを見て、file:lineを`powercut-code.md`に書く。`QSettings`は`sync()`かdestructorまでfileに書かない。`QSaveFile`（`QSettings`も内部で使う）は一時fileを`fdatasync`してからrenameするが、親directoryはfsyncしない（根拠R4）ので、rename直後の電源断ではfilesystemとmount optionによって旧fileに戻りうる。旧値に戻るのは仕様上ありうる結果で、壊れることとは分けて記録する。
   - 保存先が書けないdirectoryで`QSettings`が直接書込みへfallbackしていないかは、`setAtomicSyncRequired`の設定と保存先directoryの書込み権で確かめる（根拠R4）。
9. factory resetとrecoveryをuserの承認を得て実行し、初回起動相当の状態へ戻ることを確認する。
10. region、locale、timezoneを対象一覧の全組み合わせで起動し、日付・数値・通貨の表示をscreenshotで保存する。時刻未設定（RTCもNTPも無い）で起動した場合の時刻表示とTLS接続も1回確認する。手順と判定は`deployment/qt-application-deployment.md`手順8の時刻を戻した条件を使い、その`ssl-check-notime.txt`とscreenshotを引き継ぐ（実機の時刻変更は承認対象）。
    ```bash
    # 開発PCでは描画をVNCで確認する（port= の解釈は根拠R1）。userがVNC viewerでscreenshotを取る。Qt 6.10以降のdeploy scriptのtreeでは INCLUDE_PLUGINS に qvnc が要る
    timeout 30s env QT_QPA_PLATFORM=vnc:port=5901 LANG=de_DE.UTF-8 TZ=Europe/Berlin "$TREE/bin/app" > "$EV/locale-de.log" 2>&1
    grep -c -- "$READY_MARKER" "$EV/locale-de.log"
    ```
11. license noticeを確認する。対象は配布treeに入っているQt moduleである。
    ```bash
    set -o pipefail
    ls "$TREE/lib" | grep -oE "libQt[56][A-Za-z0-9]+" | sort -u | tee "$EV/distributed-modules.txt"
    # optionは根拠R2
    qtattributionsscanner <qt-src>/qtbase --output-format json --filter QDocModule=qtcore > "$EV/attributions-qtcore.json"   # 配布moduleごとに繰り返す
    ```
    各moduleの第三者componentとlicenseを、applicationのnotice画面のscreenshotと突き合わせ、`license-check.md`に表で書く。LGPLの場合、userがQt libraryを差し替えられる形（dynamic link、またはobject fileの提供）と、改変したQtのsource提供の体制を確認する。
    組込み機器では、さらに次の3点を事実として集める。agentは出荷できるかを判定せず、集めた事実を`license-check.md`に書いて人（法務）へ回す。語は`GLOSSARY.md`の「Installation Information」と「GPL-onlyのmodule」を参照する。法務へ渡す事実の全体の形は`consulting/license-technical-facts.md`に従う。
    - （a） 配布treeかimage manifestにある各Qt module（library、plugin、QML module）を、GPL-onlyかどうかで分類する。分類の方法（directoryとfileのSPDX headerで数える）の正本は`consulting/license-technical-facts.md`の手順2（事実1）で、このPlaybookでは方法を再定義しない。その`license-facts.md`があれば結果をそのまま使い、無ければ同じ方法で分類する。moduleごとの結果は`qt-module-spdx.txt`に書く。GPL-onlyのmoduleの例は`GLOSSARY.md`の「GPL-onlyのmodule」にある（根拠R5）。一覧はversionで増えるので、判定はSPDXの集計で行う。GPL-onlyのmoduleが1つでもあれば、commercial licenseの有無をuserに確認し、回答を`license-check.md`に書く。moc、uic等のhost toolの`GPL-3.0-only WITH Qt-GPL-exception-1.0`は機器へ入らないので分類から外し、外したことを書く。
    - （b） LGPLv3のmoduleについて、利用者が機器上でQt libraryを差し替えて実行する手段が文書化されているかを確認する。secure bootの鍵の扱い、OTAが受け付ける署名、read-only rootfs、Qt libraryの置き場所（`/usr/lib`かapplication同梱か）を事実として表にし、「文書化あり（文書名）／無し／不明」を書く。
    - （c） Yocto製品では、imageのlicense manifestを一次の証拠にして、imageに入ったQtのpackageと、そのpackageの`LICENSE:`行を照合する。`INCOMPATIBLE_LICENSE`の値は補助として記録する。manifestの場所はYoctoのreleaseで違い、kirkstoneは`${DEPLOY_DIR}/licenses/<IMAGE_NAME>/license.manifest`、scarthgap以降は`${DEPLOY_DIR}/licenses/<SSTATE_PKGARCH>/<IMAGE_NAME>/license.manifest`である（根拠R6）。
      license manifestの場所（`LICENSE_DIRECTORY`。`tmp`のdirectory名は決め打ちしない）と抽出のcommandは、`embedded/yocto-app-integration-ota.md`の手順5を正本とする。otaの`qt-licenses.tsv`と`qt-licenses-*.txt`（`qt-licenses-commercial.txt`、`qt-licenses-gpl-only.txt`）があればそれを使い、無ければ同じcommandで作る。
      ```bash
      set -o pipefail
      bitbake -e <image> | grep -E '^(INCOMPATIBLE_LICENSE|INCOMPATIBLE_LICENSE_EXCEPTIONS|LICENSE_DIRECTORY|IMAGE_NAME|SSTATE_PKGARCH)=' | tee "$EV/yocto-license-vars.txt"
      OTA_EV="${EVIDENCE_ROOT:?}/yocto-app-integration-ota"
      if [ -s "$OTA_EV/qt-licenses.tsv" ]; then
        cp "$OTA_EV/license-manifest-path.txt" "$OTA_EV/license.manifest" "$OTA_EV/qt-licenses.tsv" "$OTA_EV"/qt-licenses-*.txt "$EV/"
      else   # otaの手順5と同じcommand
        LICDIR=$(sed -n 's/^LICENSE_DIRECTORY="\(.*\)"/\1/p' "$EV/yocto-license-vars.txt"); IMAGE_NAME=$(sed -n 's/^IMAGE_NAME="\(.*\)"/\1/p' "$EV/yocto-license-vars.txt")
        find "$LICDIR" -path "*/$IMAGE_NAME/license.manifest" 2>/dev/null | tee "$EV/license-manifest-path.txt"
        M=$(head -1 "$EV/license-manifest-path.txt"); [ -n "$M" ] && cp "$M" "$EV/license.manifest"
        awk '/^PACKAGE NAME:/ {p=$3} /^LICENSE:/ {sub(/^LICENSE: /,""); if (p ~ /^qt/) print p "\t" $0}' "$EV/license.manifest" | tee "$EV/qt-licenses.tsv"
        grep -E 'The-Qt-Company-Commercial' "$EV/qt-licenses.tsv" | tee "$EV/qt-licenses-commercial.txt"
        grep -v 'LGPL-3.0-only' "$EV/qt-licenses.tsv" | grep 'GPL-3.0-only' | tee "$EV/qt-licenses-gpl-only.txt"
      fi
      ```
      `embedded/yocto-qt-integration.md`の`image-manifest.txt`（またはotaの`image.manifest`）があれば、imageに入ったpackageの照合に使う。`qt-licenses.tsv`のQt packageがimage manifestにあるか、image manifestにあるQt packageが`qt-licenses.tsv`に漏れていないかを`license-check.md`に書く。
      meta-qt6のQt recipeの`LICENSE`は`The-Qt-Company-Commercial | ...`の選択式である（根拠R7）。manifestの`LICENSE:`行はrecipeの式そのままではなく、oe-coreが除外licenseを考慮して選んだ側である（根拠R6）。`INCOMPATIBLE_LICENSE`が無ければGPL側の枝が、`INCOMPATIBLE_LICENSE = "GPL-3.0*"`なら`The-Qt-Company-Commercial`が書かれ、どちらの場合もbuildは止まらない。qtbaseも非commercial側に`GPL-3.0-only & Qt-GPL-exception-1.0`を含むので同じである。したがって`INCOMPATIBLE_LICENSE`を設定してbuildが通ったことを「GPL-onlyのmoduleを止められた」とは判定しない。`qt-licenses-commercial.txt`の各行（`LICENSE:`に`The-Qt-Company-Commercial`があるpackage。commercialの枝が選ばれた）と、`qt-licenses-gpl-only.txt`の各行（`LGPL-3.0-only`を含まず`GPL-3.0-only`だけを含むpackage。GPL-onlyのmodule）を`license-check.md`に表で書き、どちらもcommercial licenseの確認が要るsignalとして、有無をuserに確認して人へ回す。`license-manifest-path.txt`が0行なら未判定とする。
    license解釈が必要な場合は結論を書かず、人へ回す。商用licenseへの切り替えを検討する場合は、`consulting/license-technical-facts.md`で材料を作り、条件と見積もりはContact Sales（https://www.qt.io/contact-us ）へuserが組織の承認を得て問い合わせる。
12. regulatory、safety、認証のevidenceは、存在の有無と保管場所だけを記録し、内容の判定は人へ回す。規制担当（QA/RA）への確認事項を`regulatory-questions.md`に表で書く。列は「確認事項、確認先（役割）、依頼日、回答期限、回答」で、確認事項は少なくとも「今回の変更で再認証、当局への届出、技術文書の更新が要るか」を含める。回答が無い間は、regulatory/safety evidenceのgateを未判定とする。
13. 既知defectを一覧にし、blocker候補とknown limitation候補を分ける。推奨gateのfailもknown limitation候補としてここへ送る。分類はuserが確定し、確定した結果をuserの記録として`known-defects.md`に保存する。列は「id、症状（顧客から見た1文）、由来（既知defect／推奨gateのfail）、分類（blocker／known limitation）、severity（`COMMON.md`の尺度）、社内の欠陥ランク、顧客向け説明文（1文）、回避策、修正予定（版、OTAで配れるか）、分類の承認者の役割と日付」とする。顧客向け説明文はagentが案を書き、userが確定する。`known-defects.md`の冒頭に、severity（high/medium/low）と社内の欠陥ランク（顧客の重大度区分があればそれも）の対応表を置く。対応は品質保証が決め（`COMMON-ORG.md`の「組織で置き換える値の一覧」）、決まっていなければ社内の欠陥ランクの列を「未対応づけ」と書く。
14. 判定表を作る。各gateの結果、確認方法、証拠pathを`release-gates.md`に書く。表には判定基準の表の「守るもの」と「落ちた場合に顧客に起きること」の列を写す。必須gateのfailと未検証の各項目（blocker）について、成果物の「blockerの一覧」と「blockerごとの選択肢」の表を同じfileに書く。修正の工数と暦日は、原因が分かっていない間はrangeと「未確定（確定に必要な作業、担当、確定予定日）」で書く。

## 判定基準

| gate | 区分 | 守るもの（平たい説明） | 落ちた場合に顧客に起きること | 確認方法 | pass条件 |
|---|---|---|---|---|---|
| artifact provenance | 必須 | 出荷するfileが、正式な手順（CI）で作ったものと同じであること | 検証していない版や手を加えられた版が出荷され、不具合の原因を後から追えない | 手順1 | candidate artifactの全hashがCIのbuild記録と一致し、記録のcommitがtagのcommitと一致する。CIの記録が無い場合はfail |
| reproducible build | 必須 | 同じsourceから同じ製品を作り直せること | 後で修正版を作るとき出荷版と違うものができ、修正の影響範囲を説明できない | 手順2 | 同じbuilder imageと同じpathでのrebuildで、`tree-candidate.sha256`が1行以上あり、`rebuild.diff`が0行。差分がある場合は原因が`decision-log.md`にあり、userが受容を記録している |
| dependency vulnerability | 必須 | 使っている部品に、既知の安全上の弱点が残っていないこと | 既知の攻撃手口で機器を乗っ取られる、dataを盗まれる | 手順3 | `sbom-missing.txt`が0行で、`grype`がexit 0、または残る各項目について`vuln-acceptance.md`にuserの受容理由と承認者がある |
| binary/package署名 | 必須 | 製品fileが正規の発行元のものと確かめられること | 偽の製品fileや更新fileを見分けられない | 手順4 | 全candidate artifactの署名検証が成功している |
| secure update | 必須 | 改ざんされた更新を機器が拒むこと | 改ざんされた更新を受け入れ、機器が意図しない動作をする | 手順5 | 改ざんartifactのupdateが拒否され、正規artifactのupdate後に`READY_MARKER`とcandidateのversionが出る |
| rollback実機検証 | 必須 | 更新に失敗した機器を元の版へ戻せること | 戻せないと、現地での機器の交換や修理が必要になる | 手順5 | rollback後にprevious versionのversionが出て、user dataが読める |
| previous production versionからのupgrade | 必須 | 今の出荷版の機器を新版に上げても、設定と記録が残ること | 更新後に設定や記録が消える、起動しない | 手順5 | upgrade後に起動し、設定とuser dataが引き継がれる |
| crash dumpの個人情報対策 | 必須 | 異常終了時の記録に個人情報が入らないか、機器の外へ出ないこと | 利用者の個人情報が社外へ送られる | 手順6 | upload前のmask処理（またはdumpが機器外へ出ない根拠）をcodeのfile:lineで確認し、実製品のdumpでmask後の出力を確認した |
| logging容量とrotation | 必須 | 動作の記録が保存領域を使い切らないこと | 長く動かすと保存領域が埋まり、設定を保存できない、起動しない | 手順7 | 上限設定とrotationが存在し、`増加量 × 24 + 開始時の容量`が上限を下回る |
| watchdog/disk full/電源断 | 必須 | 固まったら自動で再起動し、容量不足を知らせ、停電で設定が壊れないこと | 画面が固まったまま戻らない、停電の後に設定が消える、起動しない | 手順8 | hang注入後に`NRestarts`が増えて再起動し、disk fullで保存失敗が通知され、書込み中の電源断の全回で起動し、設定fileのsha256が旧値か新値のどちらかに一致する（`powercut-*.txt`） |
| 連続稼働 | 推奨（24時間稼働の機器では必須） | 長時間動かしても使用memory等が増え続けないこと | 数日〜数週間で動作が遅くなる、止まる | 手順7 | 入力の稼働時間の後半でPss、fd数、thread数が単調に増えていない。増えている場合は原因と増加率が`decision-log.md`にあり、userが受容を記録している |
| factory reset/recovery | 推奨 | 工場出荷の状態へ戻して復旧できること | 故障時に現地で復旧できず、回収が必要になる | 手順9 | resetで初回起動状態へ戻り、recovery手順が文書化されている |
| region/locale/timezone | 推奨 | 出荷先の言語、日付、時刻で正しく表示されること | 日付や数値を誤って表示する、時計が未設定だと起動しない | 手順10 | 対象一覧の全組み合わせで`READY_MARKER`とscreenshotがあり、表示崩れがない。時刻未設定の起動でhangもcrashもせず、TLS接続の失敗がuserに示される |
| license notice | 必須 | 使っている部品の権利表示が製品に正しく載っていること | 部品の利用条件を満たさない状態で出荷しうる（違反かどうかの判断は法務） | 手順11 | 配布する全moduleの第三者componentがnotice画面と一致し、LGPL obligationの対応が記録されている |
| license事実（組込み） | 人へ回す | Qtの利用条件を判断する材料が揃っていること | 利用条件を満たさない状態で出荷しうる（判断は法務） | 手順11（a）〜（c） | `qt-module-spdx.txt`の全moduleが分類され、GPL-onlyのmoduleがあればcommercial licenseの有無についてuserの回答があり、差し替え手段の文書化の有無と`license.manifest`の照合結果が`license-check.md`にある。出荷可否の判断は法務が行う。法務の回答が入力の期限までに無ければ未判定 |
| regulatory/safety evidence | 人へ回す | 規制や認証に必要な記録が揃い、手続きの要否が分かっていること | 認証の取り直しや出荷の停止が必要になりうる（判断は規制担当） | 手順12 | 保管場所が記録され、`regulatory-questions.md`の全確認事項にQA/RAの回答がある。回答が無ければ未判定。内容判定はagentが行わない |
| 性能budget | 推奨 | 起動時間、動作の速さ、memoryが約束の範囲内であること | 起動が遅い、操作がもたつく | `measurements.csv` | 起動時間、memory、frame timeがbudget内（p95） |
| 既知defect分類 | 必須 | 直さずに出す不具合をすべて把握し、承認者が分類したこと | 知らされていない不具合を顧客が見つける | 手順13 | 全defectがblockerかknown limitationに分類され、userの確定が`known-defects.md`に記録されている |

- pass: 必須gateがすべてpassである。この場合もagentは「release可」と書かず、「必須gateはすべてpass」と報告する。
- fail: 必須gateが1つでもfailである。releaseをblockとして報告し、agentはblockを解除しない。
- 未判定: 実機、previous version、CIのbuild記録、署名keyのいずれかがなく、必須gateを確認できない。その必須gateを「未検証」としてblock扱いで報告する。
- agentの手元のcheckout、local build、agent自身の申告は、どのgateの証拠にも使わない。userの受容・確定が必要なgateは、userの記録が無ければ未判定とする。
- 報告のConfidence（高/中/低）は報告の確からしさで、gateの合否やrelease可否ではない。
- 推奨gateのfailはreleaseをblockしない。known limitation候補として`known-defects.md`へ送り、userが分類する（手順13）。分類の承認者は役割と日付で記録する。
- `grype --fail-on high`の閾値は経験則による仮置きで、組織の脆弱性基準があればそれに替え、userと合意して`decision-log.md`に書く。性能budgetの判定（p95）は入力のbudgetの定義に従う。
- 人が確認する3点:
  - `provenance.md`の表で、`artifact-hashes.txt`の各hashとCIのbuild記録のhashが行ごとに一致し、記録のcommitが`tag-commit.txt`と一致する。
  - （PMが確認できる点）`release-gates.md`で、必須gateの数とpass・fail・未検証の件数の和が一致する。`risk-acceptance.md`と`vuln-acceptance.md`の各行に承認者の役割、承認日、期限があり、`known-defects.md`の各行に顧客向け説明文と分類の承認者がある。空欄があれば、その項目は未承認である。
  - `update-*.txt`と`watchdog-after.txt`で、改ざんartifactが拒否され、rollback後にprevious versionが起動し、hang注入後に`NRestarts`が増えている。

## 証拠
- `<evidence-root>/release-readiness/`に保存する。
- `powercut-fs.txt`、`powercut-expected.txt`、`powercut-<n>.txt`、`powercut-code.md`、`soak-timeseries.csv`。
- `qt-module-spdx.txt`、`yocto-license-vars.txt`、`license-manifest-path.txt`、`license.manifest`、`qt-licenses.tsv`、`qt-licenses-commercial.txt`、`qt-licenses-gpl-only.txt`、`yocto-spdx.txt`（Yocto製品）。
- `release-gates.md`: 上記表に結果、証拠path、確認日時を加えたもの。
- `artifact-hashes.txt`、`ci-build-record.txt`、`tag-commit.txt`、`provenance.md`、`candidate-qt-version.txt`、`tree-candidate.sha256`、`tree-rebuild.sha256`、`rebuild.diff`。
- `sbom.spdx.json`、`sbom-components.txt`、`sbom-missing.txt`、`grype.txt`、`vuln-acceptance.md`、`signature.txt`。
- update/rollbackのlog（`update-*.txt`）、`crash-dump-review.md`（mask済み）、`journald-limits.txt`、`log-size-timeseries.csv`、`watchdog-*.txt`、locale screenshot、`distributed-modules.txt`、`license-check.md`。
- `known-defects.md`: blocker候補とknown limitation候補、userの確定結果、顧客向け説明文。
- `risk-acceptance.md`、`regulatory-questions.md`。
- 必須の共通file: `environment.yaml`、`evidence.md`、`measurements.csv`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、6.10.2のsource treeで集計loopを実行）。
- R1 vnc QPAの`port=`: 6.10 qtbase/src/plugins/platforms/vnc/qvncintegration.cpp:30。
- R2 qtattributionsscannerの`--output-format`: 6.10 qttools/src/qtattributionsscanner/main.cpp:33。`--filter`（例: `QDocModule=qtcore`）: 同:42-45。
- R3 oe-core（scarthgap）meta/conf/distro/defaultsetup.conf:17 `INHERIT_DISTRO ?= "... create-spdx"`、meta/classes/create-spdx.bbclass（`inherit create-spdx-2.2`）、meta/classes/create-spdx-2.2.bbclass:9 `DEPLOY_DIR_SPDX ??= "${DEPLOY_DIR}/spdx/${SPDX_VERSION}"`、:990 `<image名>.spdx.tar.zst`。https://git.openembedded.org/openembedded-core/plain/meta/classes/create-spdx-2.2.bbclass?h=scarthgap 、2026-10-14参照。
- R4 `QSaveFile::commit()`の`syncToDisk()`とrename: 6.10.2 qtbase/src/corelib/io/qsavefile.cpp:297-313。`fdatasync`（`_POSIX_SYNCHRONIZED_IO`が無ければ`fsync`）: 6.10.2 qtbase/src/corelib/io/qfsfileengine_unix.cpp:164-166。qsavefile.cppとqfilesystemengine_unix.cppにdirectoryのfsyncは無い（grepで0件）。`QSettings`の書込みは`QSaveFile`で、`setDirectWriteFallback(!atomicSyncOnly)`: 6.10.2 qtbase/src/corelib/io/qsettings.cpp:1446-1447。`QSettings::sync()`: 同:2768、`status()`: 同:2852、`setAtomicSyncRequired()`: 同:2896。
- R5 6.10.2の`src/`のSPDX header: qtvirtualkeyboard/src/virtualkeyboard/qvirtualkeyboardinputcontext.cpp:2、qtwayland/src/compositor/compositor_api/qwaylandcompositor.cpp:3、qtcharts/src/charts/qchart.cpp:2、qtquick3d/src/quick3d/qquick3dviewport.cpp:2が`LicenseRef-Qt-Commercial OR GPL-3.0-only`。上のloopで6.10.2を数えると、qtvirtualkeyboard、qtcharts、qtgraphs、qtlottie、qtquicktimeline、qtquick3dは`lgpl_files=0`、qtwaylandはclient側の24 fileがLGPLだった。qtbaseの`WITH`の付かないGPL-only fileは`src/plugins/platforms/wasm`の54 fileと`src/3rdparty/*/import_*.sh`の7 file、qtdeclarativeは`src/quickcontrolstestutils`等のtest utilityで、host toolは`GPL-3.0-only WITH Qt-GPL-exception-1.0`だった（2026-10-14）。
- R6 oe-core license_image.bbclass: kirkstone meta/classes/license_image.bbclass:46 `${LICENSE_DIRECTORY}/${IMAGE_NAME}/license.manifest`、scarthgap meta/classes-recipe/license_image.bbclass:52 `${LICENSE_DIRECTORY}/${SSTATE_PKGARCH}/${IMAGE_NAME}/license.manifest`、`INCOMPATIBLE_LICENSE`の照合 同:60-75、manifestの`PACKAGE NAME:`/`RECIPE NAME:`/`LICENSE:`行 同:84-87。`LICENSE_DIRECTORY ??= "${DEPLOY_DIR}/licenses"`: meta/classes-global/license.bbclass:12。除外licenseを含まない枝を選ぶ`is_included`の`choose_licenses`: meta/lib/oe/license.py（scarthgap）:115-158、`incompatible_pkg_license`の`choose_lic_set`: 同:308-317、manifestの`LICENSE:`に書く選択結果は`manifest_licenses`（license_image.bbclass:75-80、license.py:217）。2026-10-14参照。
- R7 meta-qt6（6.8 branch、2a9a0070）recipes-qt/qt6/qtvirtualkeyboard_git.bb:1、qtcharts_git.bb:1、qtquick3d_git.bb:1、qtwayland_git.bb:1、qtbase_git.bb:1の`LICENSE`。

## 終了条件
- 完了: 全gateの結果が`release-gates.md`にあり、必須gateのfailと未検証がすべて列挙されている。
- 中断: 実機操作、電源断、factory reset、disk full、hang注入の承認が得られない。該当gateを未検証として報告する。
- escalation: license解釈、regulatory/safety evidence、security脆弱性の受容判断は人へ回す。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1〜2日（手順1〜4、11〜14）、人の指示と確認 3〜5人日（手順5〜10の実機、分類と承認）に連続稼働の時間を足す、承認待ちの暦日 実機操作1つあたり1営業日と、法務とQA/RAの回答期限（内訳は「成果物」冒頭の暦日の目安）。

## 成果物
- 成果物の冒頭に、このPlaybookの所要暦日の目安を書く（経験則による仮置き。userと合意して`decision-log.md`に書く）。
  - 手順1〜4（記録の照合、作り直しの確認、部品一覧と脆弱性、署名）: 1〜2営業日。CIでの作り直しの所要時間に左右される。
  - 手順5〜10（実機）: 3〜5営業日に、連続稼働の時間（入力の稼働時間。無ければ48時間）を足す。電源断10回以上で半日〜1日。
  - 承認待ち: update、rollback、改ざんした更新、電源断、容量不足、hang注入、factory resetはそれぞれ承認を取る。承認者がその日に応じられなければ1操作あたり1営業日を見込む。
  - 法務とQA/RAの回答: 入力の回答期限。期限がrelease判定日より後なら、その旨を要約に書く。
  - 実機の占有: 1台を手順5〜10の期間（連続稼働を含めて4〜7暦日）占有する。連続稼働と電源断を別の機器で並行すれば短くなる。
- `COMMON.md`の報告8項目。
- `release-gates.md`と、必須gateのfail一覧（blocker）。
- blockerの一覧（`release-gates.md`内）。列は「blocker（gate名かdefect id）、落ちた場合に顧客に起きること（1文）、修正の工数range（人日）、再検証に要る暦日、OTAで後から直せるか（OTAで配れる／image再buildが要る／現地作業が要る）」。
- blockerごとの選択肢（`release-gates.md`内）。agentは材料だけを書き、どれを選ぶかは人が決める。承認者の役割と顧客への通知の要否は例であり、組織と契約に従って人が決める。
  | 選択肢 | 追加工数と暦日 | 残るrisk | 承認者の役割（例） | 顧客への通知 |
  |---|---|---|---|---|
  | 延期して修正する | 修正の工数range＋再検証の暦日 | 修正が効かない場合の再延期 | 事業責任者（PM） | 納期が変わるなら要 |
  | 条件付きでreleaseする（条件と期限を決める） | 条件を満たす作業の工数と期限 | 期限までの間、blockerが残る | 品質責任者と事業責任者。契約に定めがあれば顧客 | 要（条件と期限） |
  | riskを受容して出荷する | 記録と説明文の作成のみ | blockerがそのまま残る | 品質責任者と事業責任者。securityは製品security担当も | 契約と組織の方針に従い人が決める |
  | 該当機能を無効化して出荷する | 無効化と再試験の工数と暦日 | 機能が使えない | 事業責任者と顧客（仕様の変更） | 要 |
- risk受容の記録（`risk-acceptance.md`）。`vuln-acceptance.md`も同じ列にする。
  ```markdown
  | id | 受容したrisk（顧客に起きること、1文） | 対象（gate名かdefect id） | 受容の理由 | 軽減策 | 期限（再評価日か修正予定の版） | 承認者の役割と氏名 | 承認日 | 顧客への通知（要/不要、判断者） |
  |---|---|---|---|---|---|---|---|---|
  ```
- 承認者の役割の例。組織で決まっている役割があればそれに従う。PMが承認者でない判断も、結果をPMへ共有し、承認者の役割と日付を`decision-log.md`に書く。
  | 判断 | 承認者の役割の例 |
  |---|---|
  | release可否 | 品質責任者と事業責任者（PM） |
  | 脆弱性の受容 | 品質責任者と事業責任者（PM）。製品security担当（PSIRT等）も |
  | 既知defectの分類（blocker／known limitation） | 品質責任者。顧客に見える制限は事業責任者（PM）も |
  | 規制上の手続きの要否 | 規制担当（QA/RA） |
  | licenseの判断 | 法務 |
- `known-defects.md`（顧客向け説明文の列を含む）。再現条件、影響範囲、暫定策、known limitationとしての扱いをまとめたものなので、顧客と契約担当へ渡す材料に使える（社外への送付は`COMMON.md`の承認を取る）。
- `regulatory-questions.md`（QA/RAへの確認事項、回答期限、回答）。
- 未検証gateと、検証に必要な環境・承認。
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。要約の頭の文書管理の項目（対象、版、日付、作成者、確認者、承認者と承認日）は`COMMON.md`の「作業終了時の報告」に従う。このPlaybookでの読み替え:
  1. 結論: 「必須gateはすべてpass」か「blockerあり（件数）、未検証あり（件数）」。「release可」と書かない。
  2. この確認が証明しないこと: 試験した機器の台数と条件の外、未検証のgate。
  3. 本番との環境差: 試験機と量産機の差（hardwareの版、試験用の設定）、連続稼働と電源断の回数。
  4. 影響範囲: blockerがapplicationの更新（OTA）で直せるか、Qt runtimeやimageの再buildが要るか、license上の懸念（GPL-onlyのmodule、Installation Informationの文書化、manifestの照合結果）の有無と確認の段階。
  5. いつといくら: release判定までの残りの暦日（連続稼働、電源断、承認待ちを含む）、blockerの修正工数range、法務待ちの項目と回答期限。
  6. risk上位3: blockerかknown limitation候補から、gate表の「落ちた場合に顧客に起きること」で書く。
  7. 決めてほしいこと: blockerごとの選択肢（上の表）、受容する脆弱性、known limitationの分類、それぞれの承認者の役割と期限。
  8. 体制と次の報告日: 法務、QA/RAへの依頼と回答期限、AI利用の有無、次の報告日（日付）。

## 次のPlaybook
- 必須gateがfailで原因がdeploymentにある場合は`deployment/qt-application-deployment.md`へ戻る。`release-gates.md`と該当gateの証拠を引き継ぐ。
- CIのbuild記録が無い、または再現性gateがfailの場合は`deployment/ci-cd-for-qt.md`へ移る。`rebuild.diff`と`provenance.md`を引き継ぐ。
- crashや性能budget超過がblockerの場合は`debugging/investigate-crash.md`または`performance/performance-investigation.md`へ移る。`measurements.csv`と`crash-dump-review.md`を引き継ぐ。
- 脆弱性が第三者libraryにある場合は`maintenance/upgrade-dependencies.md`へ移る。`sbom.spdx.json`と`grype.txt`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
