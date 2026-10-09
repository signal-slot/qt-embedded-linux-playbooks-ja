# 診断と連携確認のための最小Qt sampleを作る

## 目的
特定のAPI、integration、platform capabilityを、製品と同じQt moduleとruntime backendで示す、standaloneでbuildできる最小sampleを作る。
Qt本体のbugをupstreamへ報告するためのreproducerは`upstream/prepare-minimal-reproducer.md`で作り、このPlaybookは使わない。

## 前提条件
- sampleが示す対象（API、integration、挙動）を1つに絞ってuserと合意している。
- 製品と同じQt version、QPA plugin、backendにアクセスできる。一致させられない項目は制約として記録する。
- sampleはscratch directory内の新規projectとして作る。対象repositoryは変更せず、製品codeをcopyしない。製品の型定義が必要な場合はその型だけをcopyし、file名と理由を記録する。
- 製品名、顧客名、hostname、credentialをsampleに含めない。

## 入力
- sampleが示す対象と、用途（support問い合わせ、社内説明、integration確認）。
- 製品のQt version、Qt prefix（`QT_PREFIX`）、使用module、QPA、graphics/media backend。
- 示したい挙動がある場合は、その手順と期待結果・実際の結果。
- 前のPlaybook（`consulting/feasibility-poc.md`、`debugging/*`）から引き継ぐPoC sourceや再現手順。

## 実行手順
1. 変数を定義し、製品の構成を記録する。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/sample-program"; mkdir -p "$EV"
   PRODUCT_SRC=/abs/path/to/product-repo      # 製品repositoryの絶対path
   PRODUCT_BIN=/abs/path/to/product-binary
   SAMPLE="${SCRATCH:?}/sample"               # sampleのsource directory。SCRATCHの既定はCOMMON.md
   BUILD="$SCRATCH/build-sample-program"
   export PATH="${QT_PREFIX:?}/bin:$PATH"
   export QT_QPA_PLATFORM=offscreen           # COMMON.mdの規則。描画を見る場合はvnc:port=5901
   QMAKE="$QT_PREFIX/bin/qmake"; test -x "$QMAKE" || QMAKE=qmake6   # COMMON.mdのPATH規則
   "$QMAKE" -query QT_VERSION > "$EV/qt-version.txt" || echo "未判定: qmakeが無い" >> "$EV/qt-version.txt"
   # build設定上のQt module
   grep -rhoE 'Qt[56]?::[A-Za-z0-9]+' --include='CMakeLists.txt' --include='*.cmake' "$PRODUCT_SRC" | sort -u > "$EV/product-modules-cmake.txt"
   grep -rhE '^\s*QT\s*\+?=' --include='*.pro' --include='*.pri' "$PRODUCT_SRC" | sort -u > "$EV/product-modules-qmake.txt"
   # link時に解決されるQt library（Linux）
   ldd "$PRODUCT_BIN" | grep -iE 'libQt[56]' | awk '{print $1}' | sort > "$EV/product-linked.txt"
   # runtimeに読むQML module
   grep -rhoE '^import [A-Za-z][A-Za-z0-9.]*' --include='*.qml' "$PRODUCT_SRC" | sort -u > "$EV/product-qml-imports.txt"
   ```
   開発PCで検証する間は`offscreen`か`vnc`を使い、描画はuserがVNC viewerで確認する。製品と同じQPAで実行する場合は、targetで`QT_QPA_PLATFORM`を製品の値に置き換え、置き換えた値を`environment.yaml`に書く。
   Windowsでは`dumpbin /dependents <製品binary>`、macOSでは`otool -L <製品binary>`を`ldd`の代わりに使う。
   `ldd`等はlink時に解決されるlibraryしか出さず、QPA pluginやQML pluginのようにruntimeに読み込むmoduleは出ない。QML moduleは`product-qml-imports.txt`のimport文から、QPA pluginはuserから受け取った本番の`QT_QPA_PLATFORM`か、製品を`QT_DEBUG_PLUGINS=1 QT_QPA_PLATFORM=offscreen timeout 30s "$PRODUCT_BIN"`で起動したlog（読み込まれたplatform以外のplugin）から求める。
   sampleで使うmoduleは、`product-linked.txt`、`product-qml-imports.txt`、QPA pluginの和集合の部分集合にする。
   `environment.yaml`に、Qt version、module一覧、QML module一覧、QPA、backendを書く。
2. sampleの範囲を`$EV/scope.md`に書く。
   示す対象、入力、期待する出力、含めない製品要件を1行ずつ書く。
   期待する出力は、sampleが`qInfo()`で出す文言として書く。
3. scratch directoryにprojectを作る。この雛形とversion別の注意は`consulting/feasibility-poc.md`のstep 3からも参照される。変更するときは両方の用途（sample、PoC）で成り立つかを確かめる。
   Qt 6.5以降のCMake例を書く。
   ```cmake
   cmake_minimum_required(VERSION 3.22)   # Qt 6.10が要求するCMakeの最小version（「根拠」）
   project(sample LANGUAGES CXX)
   find_package(Qt6 REQUIRED COMPONENTS Core Gui Quick)
   qt_standard_project_setup(REQUIRES 6.5)  # qt_standard_project_setupは6.3以降。REQUIRES 6.5でQTP0001がNEWになりresource prefixが/qt/qml/になる
   qt_add_executable(sample main.cpp)
   qt_add_qml_module(sample URI Sample VERSION 1.0 QML_FILES Main.qml)
   target_link_libraries(sample PRIVATE Qt6::Core Qt6::Gui Qt6::Quick)
   ```
   `main.cpp`では`engine.loadFromModule("Sample", "Main");`（Qt 6.5以降）でQMLを読み込む。
   対象のQtが6.8以降なら、`qt_standard_project_setup(REQUIRES 6.5 SUPPORTS_UP_TO <対象Qtのmajor.minor>)`とする。`REQUIRES 6.5`だけでは6.5.0より後に入ったQt policy（QTP0004とQTP0005は6.8.0）が未設定のまま残る。QTP0004はQML fileを`qt_add_qml_module`のsubdirectoryに置いた場合にだけ評価され、そのときconfigure時に`Qt policy QTP0004 is not set`の`AUTHOR_WARNING`が出る。QTP0005は既定でwarningを出さない。このため、QML fileがtop directoryだけにある雛形では`Qt policy QTP`は0件でも正常である。warningが出た場合は0件にしてから先へ進む。
   Qt 6.3と6.4では`qt_standard_project_setup`に`REQUIRES`が無く、`QQmlApplicationEngine::loadFromModule`も無い。このため`qt_standard_project_setup()`を引数なしで呼び、`engine.load(QUrl(QStringLiteral("qrc:/Sample/Main.qml")))`で読み込む。`RESOURCE_PREFIX`を省略した`qt_add_qml_module`のresource prefixは`/`にURIの`.`を`/`へ置き換えたpathを足したものになる。Qt 6.0〜6.2には`qt_standard_project_setup`が無い。
   Qt 5.15のCMake例を書く。
   ```cmake
   cmake_minimum_required(VERSION 3.16)
   project(sample LANGUAGES CXX)
   set(CMAKE_AUTOMOC ON)
   set(CMAKE_AUTORCC ON)
   find_package(Qt5 REQUIRED COMPONENTS Core Gui Quick)
   add_executable(sample main.cpp qml.qrc)
   target_link_libraries(sample PRIVATE Qt5::Core Qt5::Gui Qt5::Quick)
   ```
   Qt 5.15ではQML fileを`qml.qrc`に入れ、`main.cpp`で`engine.load(QUrl(QStringLiteral("qrc:/Main.qml")))`のように読み込む。
   製品がqmakeならqmakeの`.pro`でも作れるが、buildの再現性のためCMakeを既定とする。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/sample-program"; SAMPLE="${SCRATCH:?}/sample"; BUILD="$SCRATCH/build-sample-program"
   cmake -S "$SAMPLE" -B "$BUILD" -DCMAKE_PREFIX_PATH="${QT_PREFIX:?}" > "$EV/configure.log" 2>&1
   cmake --build "$BUILD" > "$EV/build.log" 2>&1; echo "exit=$?" > "$EV/build.exit"
   ```
4. 最小の実装を書く。
   `main.cpp`と、必要なら`Main.qml`の2 fileを目安とする。fileを追加する場合は、`scope.md`の示す対象に必要な理由を書く。
   期待する出力と実際の出力を比較できるよう、結果を`qInfo()`で標準出力へ出す。
   起動完了を示す文言として、windowの表示またはQMLの読み込み完了時に`qInfo("sample: ready")`を出す。
   結果を出し終えたら`QCoreApplication::quit()`でsample自身が終了するようにし、`timeout`は安全のための上限として使う。
5. 製品と同じruntime条件で実行する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/sample-program"; BUILD="${SCRATCH:?}/build-sample-program"
   # Qt 6のQT_DEBUG_PLUGINSはqtlogging.iniやQT_LOGGING_RULESのruleに上書きされるので、ruleを明示し、読み込まれたrule fileをQT_LOGGING_DEBUG=1で記録する
   QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 QT_LOGGING_RULES="qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.plugin.debug=true" \
     timeout 30s "$BUILD/sample" > "$EV/plugins-run.log" 2>&1
   # 判定はscripts/check_plugin_load.sh（COMMON-QT.mdの「plugin loadの判定」）。exit 0=pass、1=fail、2=未判定
   QPA="${QT_QPA_PLATFORM:?}"; QPA="${QPA%%:*}"     # vnc:port=5901 → vnc
   QT_VER=$(head -n 1 "$EV/qt-version.txt")        # 例: 6.8.3、5.15.19
   sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/plugins-run.log" "$QPA" "$QT_VER" > "$EV/plugins.log"; echo "check=$?" >> "$EV/plugins.log"
   QT_LOGGING_RULES="qt.qpa.*=true" timeout 30s "$BUILD/sample" > "$EV/run.log" 2>&1
   echo "exit=$?" > "$EV/run.exit"     # 124はtimeoutによる終了で、sampleが自分で終了しなかったことを示す
   grep -c 'sample: ready' "$EV/run.log"
   ```
   `plugins.log`の`result=`の行で判定する。`result=pass`（`check=0`）だけをplugin loadのpassとし、`result=fail`（`check=1`）はfail、`result=undetermined`（`check=2`）は未判定とする。独自のgrepでpassにしない。`PLAYBOOKS`はこのPlaybook集のroot directoryである。
   `QT_DEBUG_PLUGINS=1`の`loaded library`の語順は、Qt 5.15〜6.3が`loaded library "<path>"`、Qt 6.4以降が`"<path>" loaded library`である。scriptは両方を受け、`unloaded library`の行を除外する。
   `sample: ready`が0件の場合は、sampleが起動していないので、以降の比較を「未判定」とする。
   Qt 6でscene graphのbackendを合わせる場合は`QSG_RHI_BACKEND=<opengl|vulkan|d3d11|metal>`を使う。Qt 5.15では`QSG_RHI=1`を同時に設定したときだけ有効である。
   backendは`QSG_INFO=1`で確認する。文言は、Qt 6.5以降が`Creating QRhi with backend <名前>`、Qt 6.0〜6.4とQt 5.15（`QSG_RHI=1`のとき）が`Using QRhi with backend <名前>`、5.15 OpenGLが`GL_RENDERER:`である。grepは両方を受ける（`grep -E '(Creating|Using) QRhi with backend'`）。開発PC（offscreen/vnc）では`Loading backend software`だけが出るので、backendの一致の判定は対象外とする。
   `QT_QPA_PLATFORM=offscreen`で動作確認した場合は、描画依存の挙動を「未検証」と書く。
6. sampleが対象を示していることを確認する。
   `scope.md`の期待出力と`run.log`を比較し、一致または意図した不一致であることを記録する。
   期待結果と実際の結果の両方を`run.log`から引用する。
7. `README.md`をsample directoryに書く。
   項目は、目的、前提（Qt version、OS、QPA、backend）、build command、実行command、環境変数、期待する出力（`sample: ready`と結果の文言）、既知の制約とする。
8. 新しいbuild directoryで、cleanな状態からのbuildと実行を再現する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/sample-program"; SAMPLE="${SCRATCH:?}/sample"
   CLEAN="$SCRATCH/build-sample-program-clean"     # 既存directoryと重ならない新規名
   cmake -S "$SAMPLE" -B "$CLEAN" -DCMAKE_PREFIX_PATH="${QT_PREFIX:?}" > "$EV/clean-configure.log" 2>&1
   cmake --build "$CLEAN" > "$EV/clean-build.log" 2>&1; echo "exit=$?" > "$EV/clean-build.exit"
   timeout 30s "$CLEAN/sample" > "$EV/clean-run.log" 2>&1; echo "exit=$?" > "$EV/clean-run.exit"
   grep -c 'sample: ready' "$EV/clean-run.log"
   ```
   `README.md`の手順以外の操作が必要だった場合は、`README.md`に追記する。
9. 製品との差分を`$EV/differences.md`に書き、sampleを証拠へcopyする。
   使っていないmodule、違うQt patch version、違うbackend、省いた製品要件を列挙する。
   ```bash
   EV="${EVIDENCE_ROOT:?}/sample-program"; SAMPLE="${SCRATCH:?}/sample"
   mkdir -p "$EV/sample" && cp -r "$SAMPLE"/. "$EV/sample/"
   ```

## 判定基準
- pass: sampleが`README.md`の手順のみで新しいbuild directoryからbuildと実行ができ、`clean-run.log`に`sample: ready`がある。
- pass: 製品と同じQPAで`plugins.log`が`result=pass`（`scripts/check_plugin_load.sh`のexit 0）であり、`run.log`が`scope.md`の期待出力（または意図した不一致の実際出力）を含む。
- fail: 製品と同じQt major versionでbuildできない、またはfileを追加しても示す対象を再現できない。
- 未判定: 製品と同じbackendやhardwareを用意できず、offscreenでのみ動作確認した場合。描画やhardware依存の挙動を「未検証」とする。
- 未判定: `sample: ready`が0件の場合。
- 人が確認する3点:
  - （PMが確認できる点）`differences.md`の製品との差の件数と、「示せなかったこと」「未検証」の件数が要約に書かれ、未検証の各項目に確かめる担当と環境が書かれているか。
  - `clean-run.log`に`sample: ready`があり、`clean-build.exit`が`exit=0`であることを見る。`plugins.log`の`result=`の行が`result=pass`で、`qpa=`が製品と同じQPA名であることを見る。
  - `differences.md`を読み、製品との差（Qt patch version、backend、省いた要件）が、sampleで示したい挙動に影響しないかを自分で判断する。

## 証拠
- `<evidence-root>/sample-program/sample/`: sourceと`README.md`（scratchからcopy）。
- `<evidence-root>/sample-program/scope.md`、`differences.md`、`plugins.log`、`run.log`、`run.exit`、`clean-run.log`。
- `<evidence-root>/sample-program/product-*.txt`: 製品の構成。
- 必須の共通file: `environment.yaml`、`evidence.md`。`decision-log.md`は製品要件を含めた判断がある場合。`measurements.csv`は不要。

### 根拠（source位置）
- 検証状況: command実行済み（Qt 6.11.2でtemplate projectをconfigure）。
- `QT_SUPPORTED_MIN_CMAKE_VERSION_FOR_USING_QT_SHARED`（3.22）: 6.10.2 qtbase/.cmake.conf:23。
- `QT_DEBUG_PLUGINS`の文言: 成功は5.15.19 qlibrary.cpp:587、6.10.2 qlibrary.cpp:537-540（6.5.3:524-526、6.8.3〜6.10.2:538-540）。失敗は5.15.19 qlibrary_unix.cpp:281、6.10.2 qlibrary.cpp:540、qlibrary_unix.cpp:245。Qt 6.11.2の出力に`unloaded library`の行が混ざることを確認した。`"<path>" loaded library`の語順はv6.4.0 qtbase qlibrary.cpp:520から。plugin loadの判定規則は`scripts/check_plugin_load.sh`の冒頭comment。
- Qt policy: QTP0004は6.10.2 qtdeclarative/src/qml/Qt6QmlMacros.cmake:3871-3875（`extra_qmldirs`があるときだけ評価）、QTP0005は同:628-634（warningを抑止）。`AUTHOR_WARNING`は6.10.2 qtbase/src/corelib/Qt6CoreMacros.cmake:3526-3534。雛形どおりのprojectを6.11.2でconfigureし、`Qt policy QTP`が0件であることを確認した。
- `qt_standard_project_setup`の`REQUIRES`: 6.5.3 qtbase/src/corelib/Qt6CoreMacros.cmake:2720で追加（6.4.3には無い）。6.3.2、6.4.3のqqmlapplicationengine.hに`loadFromModule`は無い。resource prefix: 6.4.3 qtdeclarative/src/qml/Qt6QmlMacros.cmake:443-448と681-683、6.3.2 同:423-428と637-639。
- 起動確認の文言: `Using QRhi with backend`は5.15.19 qsgrhisupport.cpp:197、v6.4.0 qtdeclarative 同:147（v6.5.0から`Creating`）、`GL_RENDERER:`は5.15.19 qsgdefaultcontext.cpp:169、`Creating QRhi with backend`は6.5.3 qsgrhisupport.cpp:1103、6.8.3 同:1130、6.9.3/6.10.2 同:1134、`Loading backend software`は6.10.2 qsgcontextplugin.cpp:127。`QSG_RHI_BACKEND`（Qt 5.15）は5.15.19 qsgrhisupport.cpp:147-148。vnc portの指定は5.15.19 qvncintegration.cpp:65、6.10.2 同:30。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 製品の型定義をcopyせずに示せず、copyにuserの許可が必要な場合。同じbuild failureに3回失敗した。
- escalation: sampleで示した挙動がQt本体の不具合かplatform/driverの不具合か切り分けられない場合。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜5時間、人の指示と確認 1〜2時間、承認待ちの暦日 0〜1日（顧客へ渡す前の承認）。使うQt moduleと確かめる環境の数で延びる。

## 成果物
- `COMMON.md`の報告8項目。
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替えは次のとおり。
  1. 結論: sampleで示したい挙動を示せたか（示せた／示せない／条件付き）と確度。
  2. 「このsampleが証明しないこと」（省いた製品要件、示せなかったこと）。
  3. 「本番との環境差」（`differences.md`の要点。offscreenだけで確かめた場合はその旨）。
  4. 影響範囲: sampleを渡す相手（顧客、vendor、Support Center）と、渡すときに外す情報。
  5. 作成に使った工数と暦日。外部費用は通常不要。
  6. risk上位3つ: sampleと製品の差のうち、結論を変えうるもの。
  7. 決めてほしいこと: sampleを社外へ渡すか（組織の承認が要る）、判断者と期限。
  8. 担当、送付先と回答期限（契約上の応答期限が無ければ「未確定」）、次の報告日。
- 最小sampleと`README.md`。
- 前提と制約。製品との差分一覧を含む。
- sampleが示したこと、示せなかったこと。

## 次のPlaybook
- sampleがQt本体の不具合を示した場合は`upstream/prepare-minimal-reproducer.md`へ移り、reproducerとしての作り直しはそちらで行う。sample sourceと`run.log`を引き継ぐ。
- sampleがsupport問い合わせ用の場合は`support/triage-qt-support-request.md`へ移る。`README.md`と`differences.md`を引き継ぐ。
- sampleを研修教材にする場合は`training/create-internal-qt-training.md`へ移る。sample sourceを引き継ぐ。
- sampleで性能や互換性の測定が必要になった場合は`consulting/feasibility-poc.md`へ移る。sample sourceを引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
