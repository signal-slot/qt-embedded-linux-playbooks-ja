# Qt 6のversion upgradeを行う

## 目的
Qt 6.xからQt 6.yへ上げ、buildだけでなくruntime behavior、QML warning、性能の差分を確認して、採用可否の材料を揃える。Qt 5のminor/patch upgrade（5.12→5.15など）は、実行手順の「Qt 5の場合」の分岐で行う。

## 前提条件
- 現在のQtでbuildとtestが通り、起動時間とframe timeのbaselineがあるか、手順1で測れる。
- 移行先Qtがinstallされている。`aqt install-qt linux desktop 6.8.3 <arch> --outputdir <dir>`のように固定versionで入れる。aqtinstall 3.3.0で`aqt list-qt linux desktop --arch 6.8.3`は`linux_gcc_64`を返した（6.5.3と5.15.2は`gcc_64`。2026-10-12実行）。`-O`/`--outputdir`は同versionの`aqt install-qt --help`にある。他のversionのarch名は同じ`--arch`の出力で決める。installとdownloadは承認を得てから行う。toolの名前とPATHは`COMMON-QT.md`の「host上のQt tool」に従う。
- Yocto製品では、targetのQt versionはmeta-qt6（Qt 5ではmeta-qt5）のbranchと、BSP layerの`LAYERSERIES_COMPAT`の組み合わせで決まり、aqtでは上げられない。meta-qt6の`conf/layer.conf`は`QT_VERSION`と対応するYocto releaseの一覧（`LAYERSERIES_COMPAT_qt6-layer`）を持つ。移行先のQtを持つmeta-qt6のbranchがBSPのYocto releaseを含むかを`environment/setup-yocto-qt.md`で先に確認し、layerの変更とimage buildの承認を得る。aqt等で入れたdesktop Qtでの結果はhost側の判定にだけ使い、targetの判定（起動、frame time、screenshot）には使わない。
- 対象platform、GPU、QPAの実機または同等環境がある。
- 開発PCでの起動は`COMMON.md`の規則に従う。QPAはoffscreenかvncにし、`timeout`を付ける。screenshotを自動で保存するには、applicationに画面保存の診断option（`QQuickWindow::grabWindow()`、`QWidget::grab()`を使うもの）が要る。無い場合はuserのVNC viewerでのscreenshotを使い、どちらも無ければscreenshot gateを未判定とする。
- frame時間はvsyncと実GPUに依存するので、`offscreen`/`vnc`での値は実機の値の代わりにならない。frame timeのgateは、target実機かuserが許可した画面で測った値で判定し、開発PCの値は条件を付けて記録だけする。
- Qt 5からQt 6への移行は対象外である。`migration/qt5-to-qt6.md`を使う。

## 入力
- 現在と移行先のQt version。CMakeの`find_package(Qt6 <version>)`の指定値、またはqmake projectの`.pro`。
- 使用module一覧、private API使用箇所、第三者libraryのQt version制約。
- applicationの起動完了を示すlog文言（例: `app: ready`）と、性能を測る代表scenario。
- 比較する画面の一覧と、各画面を開く方法。
- `migration/qt5-to-qt6.md`から来た場合は`inventory.md`と`measurements.csv`。
- `consulting/estimate-qt-work.md`の`calendar.md`（節目の予定日）と、段階ごとの判断者の役割。無ければ`migration-plan.md`の該当欄を「未確定」「未決定」にする。

## 実行手順
0. pathを絶対pathの変数で固定し、測定scriptを用意する。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/qt-version-upgrade"; mkdir -p "$EV"
   SRC=/abs/path/to/repository
   WORK=/abs/path/to/scratch                         # 対象repository外
   QT_OLD=/abs/path/to/Qt/6.7.3/gcc_64; QT_NEW=/abs/path/to/Qt/6.8.3/gcc_64
   B_OLD="$WORK/build-old"; B_NEW="$WORK/build-new"
   QTSRC=/abs/path/to/qt-src                         # private APIの差分確認に使うQt source（任意）
   READY_MARKER='app: ready'
   export QT_QPA_PLATFORM=offscreen     # COMMON.md「証拠の保存」。描画を見るstepだけ vnc:port=5901 に替える
   PLAYBOOKS=/abs/path/to/playbooks    # このPlaybook集のcheckout（COMMON.mdがあるdirectory）
   MS="$PLAYBOOKS/scripts/qt-migration"
   ls "$MS/measure-startup.sh" "$MS/frame-p95.py" "$MS/compare.py" "$PLAYBOOKS/scripts/compare_runs.py"
   [ -f "$EV/measurements.csv" ] || echo 'metric,unit,run,value,condition,stat,timestamp' > "$EV/measurements.csv"   # compare_runs.pyはheader行で列を読む
   ```
   測定scriptは`migration/qt5-to-qt6.md`と共通で、使い方は同Playbookの手順0に書いた。起動時間は`startup_total`、renderloop logのrunごとのp95は`renderloop_p95_ms`（stat `p95`）として書く。`qt.scenegraph.time.renderloop`の値はversion差の比較の補助指標で、採否の一次指標は起動時間と、計装できる場合は`performance/measurement-harness.md`の`frame_time`である。採否は`scripts/compare_runs.py`（Mann-Whitney U検定）で決め、`compare.py`の中央値の比と信頼区間は効果量の報告にだけ使う。Qt 5.6〜6.10のrenderloop logの文言とsource位置は`frame-p95.py`の冒頭commentにある。
   Qt 5のprojectは、この手順0のあと「Qt 5の場合」へ進む。
1. 現在のversionとbaselineを固定する。baselineはRelease buildで、新規のbuild directoryに作る。
   ```bash
   set -o pipefail
   "$QT_OLD/bin/qtpaths6" --qt-version | tee "$EV/qt-old-version.txt"
   grep -rn "find_package(Qt6" --include=CMakeLists.txt "$SRC" | tee "$EV/find-package.txt"
   cmake -S "$SRC" -B "$B_OLD" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$QT_OLD"
   cmake --build "$B_OLD" --parallel 2>&1 | tee "$EV/build-old.log"
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$B_OLD" --output-on-failure --output-junit "$EV/ctest-before.xml" 2>&1 | tee "$EV/ctest-before.log"
   bash "$MS/measure-startup.sh" "$B_OLD/app" "$READY_MARKER" 10 "$EV/measurements.csv" old   # 1段目は各10 run
   for i in $(seq 0 10); do timeout 20s env QT_LOGGING_RULES="qt.scenegraph.time.renderloop=true" "$B_OLD/app" > "$EV/renderloop-old-$i.log" 2>&1; done   # run 0はwarm-up
   python3 -I "$MS/frame-p95.py" "$EV" old 10 >> "$EV/measurements.csv"
   ```
   run数は`COMMON-QT.md`の「修正の採否の2段階」に従い、1段目を各10 runにする。手順8の`compare_runs.py`が`未判定`を出したら、2段目として各30 runへ足す（手順8）。計装できる場合は、harnessの`frame_time`（stat `run_over15`）とheadroomも`condition=old`で測る。
   frame時間のlogは代表scenario（一定のanimationが動く画面）で取る。手順0でexportした`offscreen`の値は実機の代わりにならないので、target実機かuserが許可した画面で測る。開発PCで測る場合は`QT_QPA_PLATFORM=vnc:port=5901`を付け、`measurements.csv`のconditionに書く。integer msでvsync待ちを含むので、表示間隔に張り付いた場合は「差を検出できない」と記録する。
   baselineの後に`migration-plan.md`を作る。列は、段階、手順、終わったと言える条件（平易に）、予定日、判断者（次の段階へ進むかを決める人の役割）、その時点で中止した場合に残るものとする。予定日は`consulting/estimate-qt-work.md`の`calendar.md`から写し、無ければ「未確定（確定に必要な作業、担当、確定予定日）」と書く。判断者はuserから受け取り、決まっていなければ「未決定」と書く。
   | 段階 | 手順 | 終わったと言える条件 | その時点で中止した場合に残るもの |
   |---|---|---|---|
   | 1 | 0〜2 | 今のversionの機能、test結果、起動時間と、新versionの変更点の要約が記録された | 比較の基準になる測定値と変更点の要約。製品は今のversionのまま |
   | 2 | 3〜5 | 新versionで製品のprogramが作れ、testが前と同じだけ通る | 新旧どちらでも作れるように直したcode |
   | 3 | 6〜8 | 画面と性能が今のversionと比べて許容範囲にある | 画面ごとの差と性能の比較結果 |
   | 4 | 9〜10 | 配布物（install tree、image）とCIが新versionで揃い、採用の判断材料が揃った | 採用するかの判断材料。採用しなければ今のversionのまま |
   Qt 5の場合は、段階1をQ1〜Q3、段階2をQ4、段階3をQ5〜Q7、段階4をQ8に読み替える。
2. release notesとknown issuesを読み、使用moduleに関わる項目を`release-notes-digest.md`へ抜き出す。参照URLと参照日時を`evidence.md`に書く。
   - `https://doc.qt.io/qt-6/whatsnew<xy>.html`（例: `whatsnew68.html`）。
   - `https://code.qt.io/cgit/qt/qtreleasenotes.git/`と、wiki.qt.io の`Qt 6.y Known Issues`。Qt 6の各module repositoryの`dist/`には6.1以降のchanges fileが無いので使わない。
   - sourceの変更は`git -C "$QTSRC/qtbase" log v6.7.3..v6.8.3 -- src/corelib`で追う。
   - bugreports.qt.io で移行先versionを`Affects Version`にして使用moduleを検索する。
   - 同じLTS系列の中でpatch releaseを上げる場合（例: 6.8.3→6.8.x）は、OSS版と商用版でtagが違うことを先に確かめる。OSS版のpatch releaseはstable期間（次のminor releaseまで）だけで、以降の修正は商用releaseに入る（QUIP 16）。OSS版には、商用releaseの12か月後にdelayed patchとして`-lts-lgpl` tagで公開される（The Qt Companyのmaintenance periods page）。出典はどちらも`GLOSSARY.md`の「LTS」にある。userのlicenseと、移行先として選べるtag（例: `v6.8.4-lts-lgpl`）を`decision-log.md`に書く。
3. 新しいQtで別のbuild directoryにbuildし、deprecation warningを数える。
   ```bash
   cmake -S "$SRC" -B "$B_NEW" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$QT_NEW" 2>&1 | tee "$EV/configure-new.log"
   grep "^Qt6_DIR" "$B_NEW/CMakeCache.txt" | tee "$EV/qt6-dir-new.txt"
   grep -c "Qt policy QTP" "$EV/configure-new.log"   # 1件以上なら、qt_standard_project_setupのSUPPORTS_UP_TOか個別のqt_policyで設定する（migration/qt5-to-qt6.mdの手順4）
   cmake --build "$B_NEW" --parallel 2>&1 | tee "$EV/build-new.log"; echo "exit=${PIPESTATUS[0]}" | tee "$EV/build-new-exit.txt"
   grep -cE "is deprecated|\[-Wdeprecated-declarations\]" "$EV/build-old.log" "$EV/build-new.log"
   ```
   Qt 6.8.3以降（6.8.3、6.9.3、6.10.2で確認）のdeprecation warningは既定ですべて出る（`QT_WARN_DEPRECATED_UP_TO`の既定は0x070000）。`QT_WARN_DEPRECATED_UP_TO`は範囲を絞るためのmacroなので、件数を数えるbuildでは指定しない。Qt 6.5.3では既定が`QT_VERSION`で、6.6以降でdeprecatedにする予定のAPI（例: `QT_DEPRECATED_VERSION_X_6_8`）のwarningは出ない。旧versionが6.5で、新versionで消えるAPIを旧version側でも数える場合は、旧versionのbuildに`-DQT_WARN_DEPRECATED_UP_TO=0x070000`を足す。projectが既に指定している場合は、値と理由を`decision-log.md`に書く。将来消えるAPIをerrorにする`QT_DISABLE_DEPRECATED_UP_TO`は、件数が0になった後の別のbuildで使う。
4. deprecation warningとbuild errorをAPI群ごとに直し、各群でbuildする。無関係なrefactorを混ぜない。private header使用箇所は、新versionのsourceでclass layoutの変更を確認する。private headerはpatch versionでも変わり得るので、patch updateでも行う。
   ```bash
   set -o pipefail
   grep -rn "private/" --include=*.cpp --include=*.h "$SRC" | tee "$EV/private-api.txt"
   diff <(git -C "$QTSRC/qtbase" show v6.7.3:src/corelib/kernel/qobject_p.h) <(git -C "$QTSRC/qtbase" show v6.8.3:src/corelib/kernel/qobject_p.h) | tee "$EV/private-diff-qobject_p.txt"
   ```
5. qmllintを新旧のQtで実行し、新規に出たwarningを一覧にする。出力は`Warning:`/`Error:`のように大文字で始まる（Qt 6.10のsourceと6.11.2で確認）。
   ```bash
   set -o pipefail
   find "$SRC" -name "*.qml" | wc -l    # 0ならQML無し。lintの0件をpassにしない
   cmake --build "$B_NEW" --target all_qmllint 2>&1 | tee "$EV/qmllint-new.txt"
   cmake --build "$B_OLD" --target all_qmllint 2>&1 | tee "$EV/qmllint-old.txt"
   grep -ciE '^(warning|error):' "$EV/qmllint-old.txt" "$EV/qmllint-new.txt"
   diff <(grep -oiE '^(warning|error): .*' "$EV/qmllint-old.txt" | sed -E 's/:[0-9]+:[0-9]+:/:/' | sort -u) \
        <(grep -oiE '^(warning|error): .*' "$EV/qmllint-new.txt" | sed -E 's/:[0-9]+:[0-9]+:/:/' | sort -u) | tee "$EV/qmllint.diff"
   ```
6. 同じ環境変数で新旧を起動し、backendとstderrを比較する。
   ```bash
   for v in old new; do B="$B_OLD"; [ "$v" = new ] && B="$B_NEW"
     timeout 30s env QSG_INFO=1 "$B/app" > "$EV/run-$v.stderr.log" 2>&1
     grep -c -- "$READY_MARKER" "$EV/run-$v.stderr.log"
     grep "qt.scenegraph.general" "$EV/run-$v.stderr.log" > "$EV/qsg-info-$v.txt"
     grep -cE "Error|TypeError|ReferenceError|is not a type|Cannot load" "$EV/run-$v.stderr.log"
   done
   # Qt 6.5〜6.10: "Creating QRhi with backend %s for window %p"。Qt 6.0〜6.4とQt 5.15（QSG_RHI=1）: "Using QRhi with backend %s"
   grep -h "QRhi with backend" "$EV/qsg-info-old.txt" "$EV/qsg-info-new.txt"
   ```
   backend名が旧versionと異なる場合は`QSG_RHI_BACKEND`で揃えてから比較する。
7. 全画面を開き、旧versionのscreenshotと比較する。新旧を1つずつ、同じ画面sizeで起動する。
   ```bash
   # vnc QPAは "port=" と "size=" を解釈する（Qt 6.10）
   # <screenshot-option> はapplicationの画面保存の診断option（grabWindow()/grab()でpathへ保存するもの）に置き換える
   for v in old new; do B="$B_OLD"; [ "$v" = new ] && B="$B_NEW"
     timeout 60s env QT_QPA_PLATFORM=vnc:port=5901:size=1920x1080 "$B/app" <screenshot-option> "$EV/screen-$v.png" > "$EV/screenshot-run-$v.log" 2>&1
     grep -c -- "$READY_MARKER" "$EV/screenshot-run-$v.log"
   done
   compare -metric AE "$EV/screen-old.png" "$EV/screen-new.png" "$EV/screen-diff.png" 2> "$EV/screen-compare.txt"
   ```
   `compare`の数値はImageMagickのversionによって差分pixel数を表さない場合があるので、`screen-diff.png`を目視し、差分のある画面をrelease notesの該当項目と対応付ける。
8. testと性能を新versionで測り、手順1と同じ条件で`measurements.csv`に書く。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$B_NEW" --output-on-failure --output-junit "$EV/ctest-after.xml" 2>&1 | tee "$EV/ctest-after.log"
   bash "$MS/measure-startup.sh" "$B_NEW/app" "$READY_MARKER" 10 "$EV/measurements.csv" new   # 1段目は各10 run
   for i in $(seq 0 10); do timeout 20s env QT_LOGGING_RULES="qt.scenegraph.time.renderloop=true" "$B_NEW/app" > "$EV/renderloop-new-$i.log" 2>&1; done   # run 0はwarm-up
   python3 -I "$MS/frame-p95.py" "$EV" new 10 >> "$EV/measurements.csv"
   # 採否: Mann-Whitney U検定。悪化の検出なのでαは0.05のまま（--k 1）
   python3 -I "${PLAYBOOKS:?}/scripts/compare_runs.py" "$EV/measurements.csv" startup_total raw old new --k 1 --stage1 | tee "$EV/judge-startup.txt"
   python3 -I "${PLAYBOOKS:?}/scripts/compare_runs.py" "$EV/measurements.csv" renderloop_p95_ms p95 old new --k 1 --stage1 | tee "$EV/judge-renderloop.txt"
   # 効果量の報告（採否には使わない）: 中央値の比とbootstrapの95%信頼区間
   python3 -I "$MS/compare.py" "$EV/measurements.csv" startup_total raw old new | tee "$EV/compare-startup.txt"
   python3 -I "$MS/compare.py" "$EV/measurements.csv" renderloop_p95_ms p95 old new | tee "$EV/compare-frame.txt"
   ls -l "$B_OLD/app" "$B_NEW/app" | tee "$EV/binary-size.txt"
   ```
   `judge-*.txt`の最後の行が`未判定`なら、2段目として両条件に20 runずつ足して各30 runにし、`compare_runs.py`と`compare.py`の4行を再実行する。
   ```bash
   RUN_START=11 bash "$MS/measure-startup.sh" "$B_OLD/app" "$READY_MARKER" 20 "$EV/measurements.csv" old
   RUN_START=11 bash "$MS/measure-startup.sh" "$B_NEW/app" "$READY_MARKER" 20 "$EV/measurements.csv" new
   for i in $(seq 11 30); do timeout 20s env QT_LOGGING_RULES="qt.scenegraph.time.renderloop=true" "$B_OLD/app" > "$EV/renderloop-old-$i.log" 2>&1
                             timeout 20s env QT_LOGGING_RULES="qt.scenegraph.time.renderloop=true" "$B_NEW/app" > "$EV/renderloop-new-$i.log" 2>&1; done
   python3 -I "$MS/frame-p95.py" "$EV" old 30 11 >> "$EV/measurements.csv"
   python3 -I "$MS/frame-p95.py" "$EV" new 30 11 >> "$EV/measurements.csv"
   ```
   harnessの`frame_time`を測った場合は、`condition=new`でも同じ手順で測り、`python3 -I "${PLAYBOOKS:?}/scripts/compare_runs.py" "$EV/measurements.csv" frame headroom old new --k 1 | tee "$EV/judge-frame.txt"`で比べる。
9. 第三者library、deploy tool、CIのQt versionを同じversionに揃え、`deployment/qt-application-deployment.md`の手順1（deploy scriptによるinstall tree）、手順3（platform plugin）、手順4（QML import）を再実行する。deploy scriptが配置するplatform pluginは6.10で変わり、6.10以降は既定QPAだけになる（同Playbookの手順1）。旧versionが6.9以前で新versionが6.10以降なら、`platforms/`の一覧を新旧で比べ、必要なpluginを`INCLUDE_PLUGINS`で足す。
   targetへQt libraryを入れ替える場合は、QPA plugin、device integration、QML pluginも同じQt versionのbuildで入れ替える。Qt 6.8以降は、build元のQtのmajor.minorが実行中のQtと違うQPA pluginを黙って除外する（`Ignoring QPA plugin due to mismatching Qt versions`。この行はQt 6.8.1以降に出て、6.8.0は文言なしで除外する）。BSPのimageに旧versionのplugin（vendorの`libqeglfs.so`等）が残っていないかを、targetで`COMMON-QT.md`の「plugin loadの判定」のlogを取り、`sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/plugin-load-target.log" "<QPA>" "<新version>" | tee "$EV/plugin-load-check.txt"`で確かめる（exit 0=pass、1=fail、2=未判定）。targetでの起動は承認対象である。Yocto製品で更新をOTAで配る場合のbundleと互換条件（同じminor、QPA pluginのversion一致）は`embedded/yocto-app-integration-ota.md`に従う。
10. 差分のうち採用を妨げるものを`decision-log.md`に書き、`find_package(Qt6 6.8 ...)`の変更はuserの承認後にcommitする。

### Qt 5の場合（5.x→5.yのminor/patch upgrade）
Qt 5のminor/patch upgrade（例: 5.12→5.15、5.15.2→5.15.x）は、手順0のあと次のQ1〜Q8を行い、判定基準のQt 6向けの行は対応するQt 5の行に読み替える。
- Q1. 現在のversionと構成を固定する。qmake projectは`qmake -query`でversionとprefixを確認する。
  ```bash
  set -o pipefail
  QT5_OLD=/abs/path/to/Qt/5.12.12/gcc_64; QT5_NEW=/abs/path/to/Qt/5.15.x/gcc_64
  "$QT5_OLD/bin/qmake" -query QT_VERSION | tee "$EV/qt-old-version.txt"
  "$QT5_NEW/bin/qmake" -query QT_VERSION | tee "$EV/qt-new-version.txt"
  "$QT5_NEW/bin/qmake" -query QT_INSTALL_PREFIX
  grep -rnE "QT_DEPRECATED_WARNINGS|QT_DISABLE_DEPRECATED_BEFORE|QT_NO_DEPRECATED" --include=*.pro --include=*.pri --include=CMakeLists.txt "$SRC" | tee "$EV/deprecation-defines.txt"
  ```
  CMake projectは`find_package(Qt5 ...)`で、`Qt5_DIR`が移行先を指すことを`CMakeCache.txt`で確認する。
- Q2. 旧versionのbaselineを、手順1と同じscriptで取る（conditionは`old`）。qmake projectは新規のbuild directoryで`(cd "$B_OLD" && "$QT5_OLD/bin/qmake" "$SRC/app.pro" CONFIG+=release && make -j"$(nproc)")`とする。testは従来のcommand（`make check`等）で実行し、pass数を記録する。
- Q3. release notesを読む。Qt 5の各module repositoryには`dist/changes-5.y.z`がある（5.15.2まで。5.15.3以降のfileは無い）。5.15.3以降はQt sourceの`git log`と、利用しているQt 5 LTSの配布元のrelease noteで確認する。参照URLと参照日時を`evidence.md`に書く。
- Q4. 新versionでbuildし、deprecation warningを数える。Qt 5.15では次のとおりに扱う。
  - deprecation warningは既定で有効である（`QT_NO_DEPRECATED_WARNINGS`を定義した場合だけ無効）。`.pro`にある`DEFINES += QT_DEPRECATED_WARNINGS`は5.15のqglobal.hでは参照されず、定義しても変わらない。5.13.0〜5.14.2も同じく既定で有効である。5.12以前は逆で、`QT_DEPRECATED_WARNINGS`を定義した場合だけ有効になる。旧versionが5.12以前なら、旧versionのbaselineは`DEFINES += QT_DEPRECATED_WARNINGS`の有無で件数が変わるので、`deprecation-defines.txt`の結果と合わせて記録する。
  - warningを出す範囲は`QT_DEPRECATED_WARNINGS_SINCE`で決まり、既定は`QT_VERSION`である。このため5.15へ上げると、5.13〜5.15でdeprecatedになったAPI（`QT_DEPRECATED_VERSION_X_5_15`等）のwarningが新たに出る。upgradeで増えた分を分けて数えるには、旧versionの値（例: `0x050C00`）を指定したbuildと既定のbuildを並べる。
  - Qt 6で消えるAPIのwarning（`QT_DEPRECATED_VERSION_X_6_0`）は既定では出ない。Qt 6移行の準備として数える場合は`QT_DEPRECATED_WARNINGS_SINCE=0x060000`を指定する。
  - `QT_DISABLE_DEPRECATED_BEFORE`の既定は`0x050000`である。値を上げると、その値より前にdeprecatedになったAPIが宣言ごと消えてcompile errorになる。件数を数えるbuildでは指定せず、warningが0になった後に使用禁止を固定する目的で、別のbuildで指定する。
  ```bash
  set -o pipefail
  # qmake project（新規のbuild directoryで）
  mkdir -p "$B_NEW" "$WORK/build-new-since-old"
  (cd "$B_NEW" && "$QT5_NEW/bin/qmake" "$SRC/app.pro" CONFIG+=release && make -j"$(nproc)") 2>&1 | tee "$EV/build-new.log"
  (cd "$WORK/build-new-since-old" && "$QT5_NEW/bin/qmake" "$SRC/app.pro" CONFIG+=release "DEFINES+=QT_DEPRECATED_WARNINGS_SINCE=0x050C00" && make -j"$(nproc)") 2>&1 | tee "$EV/build-new-since-old.log"
  grep -cE "is deprecated|\[-Wdeprecated-declarations\]" "$EV/build-new.log" "$EV/build-new-since-old.log"
  ldd "$B_NEW/app" | grep libQt5Core | tee "$EV/ldd-qt5core-new.txt"   # 移行先のprefixへ解決していること
  ```
- Q5. Qt Quickのbackendは変えない。Qt 5.15のRHIはopt-inのtech preview（`QSG_RHI=1`のときだけ有効）なので、minor upgradeでは`QSG_RHI`と`QSG_RHI_BACKEND`を設定しない。backendの比較は手順6と同じcommandで行い、`QSG_INFO=1`の`GL_VENDOR:`/`GL_RENDERER:`/`GL_VERSION:`の行を新旧で比べる。
- Q6. qmllintを新旧で実行する。Qt 5.15のqmllintは`-U`/`--check-unqualified`を持つ（Qt 6のqmllintには無い）。出力は`Warning: `で始まる行と、構文errorの`<file>:<line> : <message>`である。5.14以前のqmllintのoptionは`qmllint --help`で確認する。
  ```bash
  find "$SRC" -name "*.qml" > "$EV/qml-files.txt"; wc -l < "$EV/qml-files.txt"
  tr '\n' '\0' < "$EV/qml-files.txt" | xargs -0 -r "$QT5_NEW/bin/qmllint" -U > "$EV/qmllint-new.txt" 2>&1
  grep -cE '^Warning: |\.qml:[0-9]+ : ' "$EV/qmllint-new.txt"
  ```
- Q7. 手順6〜8を、`B_OLD`/`B_NEW`をQt 5のbuild directoryにして実行する。frame時間の抽出は`frame-p95.py`のQt 5.15の形式を使う。Qt 5.6〜5.14のrenderloop logも5.15と同じ"Frame rendered with 'threaded'|'basic' renderloop in"で（`frame-p95.py`のcomment参照）、同じ抽出が使える。5.6より前のversionは文言を照合していないので、frame timeのgateを未判定とする。
- Q8. 第三者libraryとdeploy toolを揃え、`.pro`の変更（`QT_DISABLE_DEPRECATED_BEFORE`の値など）はuserの承認後にcommitする。

## 判定基準
- pass: 新versionでbuildが通り、`Qt6_DIR`（Qt 5のCMake projectは`Qt5_DIR`、qmake projectは`qmake -query QT_VERSION`と`ldd`のlibQt5Core）が移行先を指す。
- pass: Qt 6のCMake projectで、`configure-new.log`の`Qt policy QTP`のwarningが0件である。
- pass: test pass数が`ctest-before.xml`（Qt 5のqmake projectは従来のtest commandの結果）と同数以上で、減った場合は原因が記録されている。
- pass: QML fileが1件以上ある場合、qmllintの新規warning（`qmllint.diff`の新version側）とstderr errorがそれぞれ0、または各件に対応が記録されている。
- pass: 新旧の`READY_MARKER`がそれぞれ1件以上あり、`QSG_INFO`のbackend（Qt 6は`QRhi with backend`の行、Qt 5は`GL_RENDERER:`の行）が旧versionと同じ、または変更理由が記録されている。
- pass: 起動時間（`startup_total`）について、`judge-startup.txt`の最後の行が`採用可`か`採用不可`である（`採用可`は非劣性を満たしmargin以上の有意な改善、`採用不可`は改善が有意でないかmargin未満で悪化がmargin内。`悪化`と`未判定`はpassでない）。harnessの`frame_time`を測った場合は、`judge-frame.txt`の`[frame非劣性]`が`悪化なし`か`改善`である。判定は`scripts/compare_runs.py`（`--stage1`付き、1段目各10 run、2段目各30 run。改善はMann-Whitney U検定、非劣性は事前に決めたmargin（既定はbaselineの中央値の10%）とbootstrapの片側95%信頼区間）で行い、`未判定`なら出力にある目安までrunを足す（`COMMON-QT.md`の「修正の採否の2段階」）。
- pass: `悪化`が出た場合は、`compare-*.txt`の中央値の比と95%信頼区間（効果量）とbinary sizeの増加を添えて、userが受容するかを決め、受容と理由を`decision-log.md`に書いている。受容の目安として、中央値の比の上限1.10（10%の悪化まで）を示してよい（経験則による仮置き。userと合意して`decision-log.md`に書く）。
- `renderloop_p95_ms`（`judge-renderloop.txt`）は補助指標で、単独では採否を決めない。`悪化`なら効果量を添えて報告し、`frame_time`を測っていない場合はframe timeについての判断をuserが行う。
- pass: targetでQt libraryを入れ替えた場合、`plugin-load-check.txt`の最終行が`result=pass`である。
- pass: screenshot差分の各画面に受容か修正かの判断がある。
- fail: 上記のいずれかが満たされない。
- fail: deprecation warningの件数を、`QT_DISABLE_DEPRECATED_BEFORE`を上げたbuild、または`QT_WARN_DEPRECATED_UP_TO`で範囲を絞ったbuildで数えた。
- 未判定: 対象GPUまたは実機で確認できない画面がある。該当画面を「未検証」として報告する。
- 未判定: `READY_MARKER`が決まらない、`NA`のrunが多く2段目でも`compare_runs.py`が`未判定`を出した、または旧versionが5.6より前でrenderloop logの文言を照合していない。
- 人が確認する3点:
  - （PMが確認できる点）`migration-plan.md`の全段階に予定日（または「未確定」と確定予定日）と判断者があり、終わった段階の判断が役割と日付付きで`decision-log.md`にある。報告の「未検証」の画面数と、各画面の担当が書かれている。
  - `ctest-before.xml`と`ctest-after.xml`のpass数を並べ、`qmllint.diff`の`>`行（新version側で増えたwarning）ごとに`decision-log.md`に対応がある。
  - `judge-startup.txt`の`n=`が1段目で各10、`未判定`の後は各30以上で、最後の行が`採用可`か`採用不可`、`[非劣性]`の行の`margin=`が`decision-log.md`で合意したmarginと同じか。`悪化`の場合に、`compare-startup.txt`の中央値の比と`ci95`を添えた受容がuserの名前付きで`decision-log.md`にあるか。

## 証拠
- `<evidence-root>/qt-version-upgrade/`に保存する。
- `migration-plan.md`: 段階、終わったと言える条件、予定日、判断者、中止した場合に残るもの。
- `release-notes-digest.md`、`qt-old-version.txt`、`build-old.log`、`build-new.log`、`build-new-exit.txt`、`private-api.txt`、`qmllint-old.txt`、`qmllint-new.txt`、`qmllint.diff`、`run-old.stderr.log`、`run-new.stderr.log`、`qsg-info-*.txt`、`ctest-before.xml`、`ctest-after.xml`、`renderloop-old-*.log`、`renderloop-new-*.log`、`judge-startup.txt`、`judge-renderloop.txt`、`judge-frame.txt`（harnessで測った場合）、`compare-startup.txt`、`compare-frame.txt`、`binary-size.txt`、`plugin-load-target.log`と`plugin-load-check.txt`（targetでQtを入れ替えた場合）、screenshot（`screen-old.png`、`screen-new.png`、`screen-diff.png`）。
- Qt 5の場合は加えて`deprecation-defines.txt`、`build-new-since-old.log`、`ldd-qt5core-new.txt`。
- 必須の共通file: `environment.yaml`、`evidence.md`、`measurements.csv`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- Qt 6のchanges file: 6.10.2のqtbase/distの最新は`changes-6.0.0`。Qt 5は5.15.19 sourceのqtbase/distに`changes-5.12.0`〜`changes-5.15.2`がある。
- `QT_WARN_DEPRECATED_UP_TO`の既定0x070000: 6.10 qtbase/src/corelib/CMakeLists.txt:1628、6.8.3 同:1568、6.9.3 同:1601、6.11.2の`QtCore/qtdeprecationdefinitions.h:32`。6.5.3の既定`QT_VERSION`: 6.5.3 qtbase/src/corelib/global/qtdeprecationmarkers.h:57-63、範囲外のwarning: 同:174-200、例: qstring.h:1722。
- qmllintの`Warning:`/`Error:`（Qt 6）: 6.10 qtdeclarative/src/qmlcompiler/qcoloroutput.cpp:247-248。Qt 5.15のqmllint: `-U`は5.15.19 qtdeclarative/tools/qmllint/main.cpp:110、`Warning: `はtools/qmllint/scopetree.cpp:167等、構文errorはmain.cpp:80。
- `Creating QRhi with backend`: 6.10.2/6.9.3 qtdeclarative/src/quick/scenegraph/qsgrhisupport.cpp:1134、6.8.3 同:1130、6.5.3 同:1103。Qt 5.15の`GL_VENDOR:`等: 5.15 qsgdefaultcontext.cpp:168-171。Qt 5.15のRHI opt-in: 5.15.19 qtdeclarative/src/quick/scenegraph/qsgrhisupport.cpp:147。
- vnc QPAの`port=`: 6.10 qtbase/src/plugins/platforms/vnc/qvncintegration.cpp:30、`size=`: qvncscreen.cpp:35,48。
- deprecation macro（Qt 5）: 5.15.19 qtbase/src/corelib/global/qglobal.h:290（既定で有効）、:314-319（`QT_DEPRECATED_WARNINGS_SINCE`の既定）、:375-381（`QT_DEPRECATED_VERSION_X_5_15`等）、:383（`QT_DEPRECATED_VERSION_X_6_0`）、:322-323（`QT_DISABLE_DEPRECATED_BEFORE`の既定）、:339（`QT_DEPRECATED_SINCE`）。5.13.0、5.13.2、5.14.2 qglobal.h:290 `#elif !defined(QT_NO_DEPRECATED_WARNINGS)`。5.12.0、5.12.12 同:290 `#elif defined(QT_DEPRECATED_WARNINGS)`。
- renderloop logの文言とsource位置（Qt 5.6〜6.10）: `scripts/qt-migration/frame-p95.py`の冒頭comment。
- Qt 6.8以降のQPA pluginのversion照合: 6.10.2 qtbase/src/corelib/plugin/qfactoryloader.cpp:324（`Ignoring QPA plugin due to mismatching Qt versions`、category `qt.core.plugin.factoryloader`）、6.8.3 同:356。6.5.3には無い。判定は`scripts/check_plugin_load.sh`。
- OSS版LTSのpatch releaseがstable期間だけで、strict以降の修正が商用releaseにだけ入ること: QUIP 16（https://code.qt.io/cgit/meta/quips.git/plain/quip-0016-branch-policy.rst 、2026-10-14参照）。OSS版へのdelayed patchが商用releaseの12か月後に公開されること: maintenance periods page（https://www.qt.io/development/qt-framework/maintenance-periods 、2026-10-14参照）。`-lts-lgpl` tagの名前は`git ls-remote --tags https://code.qt.io/qt/qtbase.git`で確認。`GLOSSARY.md`の「LTS」。
- meta-qt6の`QT_VERSION`と`LAYERSERIES_COMPAT_qt6-layer`: meta-qt6 v6.8.4-lts-lgpl conf/layer.conf:51、:38、v6.10.2 同:49、:38。

## 終了条件
- 完了: 判定基準のpassをすべて満たし、証拠が保存されている。
- 中断: 新versionでtestが通らず、変更を戻しても原因が分からない。
- 中断: 第三者libraryが新versionに対応していない。
- escalation: 新versionのQt側の挙動変更がbugか意図的か判断できない場合は`debugging/investigate-qt-framework-bug.md`を経て人へ相談する。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1〜3日（新旧のbuild、全画面のscreenshot比較、testと性能の測定を含む）、人の指示と確認 4〜8時間（release notesの判断と画面比較の確認）、承認待ちの暦日 1〜5日（`find_package`変更のcommitとCIのversion変更）。deprecation warningの件数とprivate headerの使用有無で大きく変わる。

## 成果物
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論は「今どの段階か（全4段階中の何段階目、`migration-plan.md`）」と、新versionを採用できる材料が揃ったか。
  2. 「この作業が証明しないこと」（開発PCでだけ確認した画面、未確認の実機）。
  3. 「本番との環境差」（開発PCと実機、desktop版Qtとimageに入るQt）。
  4. 再試験の範囲（画面の差の数、新しく出た警告の数、testの増減）、量産への影響（image再buildの要否、OTA＝遠隔更新でQt libraryとpluginを一緒に配れるか）、license条件の差（無償版で修正版が出続けるか、`-lts-lgpl` tagか商用releaseか。判断は人）。
  5. 残りの段階の暦日と工数（計画値と上限は見積もりから引き継ぎ、実績との差を書く）。外部費用の要否。
  6. risk上位3（例: 第三者libraryが新versionに未対応、性能の悪化、画面の差）。
  7. 採用するversionとtag、次の段階へ進むか。判断者は`migration-plan.md`の判断者。
  8. 体制と次の報告日。vendorの回答待ちは契約上の応答期限か「未確定（確定に必要な作業、担当、確定予定日）」。
- `COMMON.md`の報告8項目。
- 変更一覧（API群ごと）、`release-notes-digest.md`。
- before/afterの測定値、screenshot差分、qmllint差分。

## 次のPlaybook
- Qt側の挙動変更が疑われ、`debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合 → `debugging/investigate-qt-framework-bug.md`。version条件は、同じLTS系列の最新patch release（商用を含む）で再現すること。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。同Playbookでregressionの導入commitを特定する必要があると判断した場合（新旧versionの間で挙動が変わり、旧versionでは再現しないことを確認した場合）は、続けて`upstream/investigate-upstream-regression.md`へ進む。`release-notes-digest.md`、`run-new.stderr.log`、再現手順を引き継ぐ。
- 性能が悪化した場合は`performance/performance-investigation.md`へ移る。`measurements.csv`と`renderloop-*.log`を引き継ぐ。移行先では`performance/measurement-harness.md`の手順でbaselineを取り直す（`renderloop_p95_ms`はharnessの`frame_time`と別の指標）。
- Qt 5.15へ上げた後にQt 6へ進む場合は`migration/qt5-to-qt6.md`へ移る。`build-new.log`と`measurements.csv`を引き継ぐ。
- 採用が決まったら`deployment/ci-cd-for-qt.md`でCIのQt versionを更新し、`deployment/qt-application-deployment.md`で配布treeを再検証する。`environment.yaml`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
