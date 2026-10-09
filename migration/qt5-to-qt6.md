# Qt 5からQt 6へ移行する

## 目的
既存動作を維持しながら、Qt 6でbuild、test、runできる状態へ段階的に移行する。build成功で終わらず、runtime regressionの検証までを完了条件にする。

## 前提条件
- 現在のprojectがQt 5.15.xでbuildとtestが通る。5.15未満なら先に`migration/qt-version-upgrade.md`の「Qt 5の場合」で5.15へ上げる。
- 移行先のQt 6（例: 6.8.3）がinstallされ、`qtpaths6 --qt-version`で確認できる（6.11.2で`6.11.2`を出力することを確認。`qt-cmake --version`はCMakeのversionを出すので使わない）。toolの名前とPATHは`COMMON-QT.md`の「host上のQt tool」に従う。
- Yocto製品では、targetのQt versionはmeta-qt6（Qt 5ではmeta-qt5）のbranchと、BSP layerの`LAYERSERIES_COMPAT`の組み合わせで決まる。meta-qt6の`conf/layer.conf`は`QT_VERSION`と対応するYocto releaseの一覧（`LAYERSERIES_COMPAT_qt6-layer`）を持つので、移行先のQt 6を持つbranchがBSPのYocto releaseを含むかを`environment/setup-yocto-qt.md`で先に確認する。layerの変更とimage buildは承認を得てから行う。aqt等で入れたdesktop Qtでの結果はhost側の判定にだけ使い、targetの判定（起動、frame time、screenshot）には使わない。
- 既存のtest suiteがあり、Qt 5でのpass数を記録できる。testが無い場合は`testing/create-test-strategy.md`を先に実行する。
- build systemはCMakeでもqmakeでもよい。Qt 6もapplicationのqmake buildを提供するので、qmakeからCMakeへの移行は任意で、Qt 6への移行とは別の判断にする。規制下の製品ではbuild systemの変更がそのまま再試験の範囲になるので、同時に行うかをuserと決めて`decision-log.md`に書く。CMakeへ移す場合は`migration/qmake-to-cmake.md`を先に、または移行完了後に別段階で実行する。qmakeのまま移行する場合は、各手順の「qmake projectの場合」の分岐に従う。
- 開発PCでの起動は`COMMON.md`の規則に従う。QPAはoffscreenかvncにし、`timeout`を付ける。screenshotを自動で保存するには、applicationに画面保存の診断option（`QQuickWindow::grabWindow()`、`QWidget::grab()`を使うもの）が要る。無い場合はuserのVNC viewerでのscreenshotを使い、どちらも無ければscreenshot gateを未判定とする。
- frame時間はvsyncと実GPUに依存するので、`offscreen`/`vnc`での値は実機の値の代わりにならない。frame timeのgateは、target実機かuserが許可した画面で測った値で判定し、開発PCの値は条件を付けて記録だけする。

## 入力
- 対象repository、branch、Qt 5でのbuild手順とtest実行command。
- 使用module一覧、private API使用箇所、第三者libraryのQt 6対応状況。
- `migration/qmake-to-cmake.md`を実行した場合は、その`install-tree-diff.txt`と`environment.yaml`。
- applicationの起動完了を示すlog文言（例: `app: ready`）と、性能を測る代表scenario（一定のanimationが動く画面と、その画面を開く方法）。
- 比較する画面の一覧と、各画面を開く方法（起動option等）。
- `consulting/estimate-qt-work.md`の`calendar.md`（節目の予定日）と、段階ごとの判断者の役割。無ければ`migration-plan.md`の該当欄を「未確定」「未決定」にする。

## 実行手順
0. pathを絶対pathの変数で固定し、測定scriptを用意する。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/qt5-to-qt6"; mkdir -p "$EV"
   SRC=/abs/path/to/repository
   WORK=/abs/path/to/scratch                       # 対象repository外
   B5="$WORK/build-qt5"; B6="$WORK/build-qt6"
   QT5=/abs/path/to/Qt/5.15.x/gcc_64; QT6=/abs/path/to/Qt/6.8.3/gcc_64
   READY_MARKER='app: ready'
   export QT_QPA_PLATFORM=offscreen     # COMMON.md「証拠の保存」。描画を見るstepだけ vnc:port=5901 に替える
   PLAYBOOKS=/abs/path/to/playbooks    # このPlaybook集のcheckout（COMMON.mdがあるdirectory）
   MS="$PLAYBOOKS/scripts/qt-migration"
   ls "$MS/measure-startup.sh" "$MS/frame-p95.py" "$MS/compare.py" "$PLAYBOOKS/scripts/compare_runs.py"
   [ -f "$EV/measurements.csv" ] || echo 'metric,unit,run,value,condition,stat,timestamp' > "$EV/measurements.csv"   # compare_runs.pyはheader行で列を読む
   ```
   測定scriptは`migration/qt-version-upgrade.md`と共通である。`measure-startup.sh`（bashが要る。host上で実行する）は起動から`READY_MARKER`が出るまでの時間を`startup_total`（`performance/performance-investigation.md`の実行手順2の表と同じ名前）として`measurements.csv`へ追記し、最初の1回をwarm-upとして捨て、timeoutで終わったrunを`NA`にして起動成功に数えない。`frame-p95.py`はrenderloop logからrunごとのp95を`renderloop_p95_ms`（stat `p95`）として出す。`qt.scenegraph.time.renderloop`の値はversion差の比較の補助指標で、採否の一次指標は起動時間と、計装できる場合は`performance/measurement-harness.md`の`frame_time`である。採否（悪化したか）は`scripts/compare_runs.py`（Mann-Whitney U検定）で決める。`compare.py`は2条件の中央値の比とbootstrapの95%信頼区間（効果量）を出す報告専用で、採否には使わない。`NA`の行は両scriptとも読み飛ばす。抽出する文言とsource位置は各scriptの冒頭commentにある。
1. Qt 5環境で棚卸しとbaselineを取る。結果を`inventory.md`と`measurements.csv`に書く。削除API/moduleのlistは`maintenance/triage-qt-technical-debt.md`、`migration/legacy-qt-modernization.md`と同じものを使う。
   ```bash
   set -o pipefail
   "$QT5/bin/qmake" -query QT_VERSION | tee "$EV/qt5-version.txt"
   grep -rhoE "find_package\(Qt5[^)]*\)|Qt5::[A-Za-z]+" --include=CMakeLists.txt --include=*.cmake "$SRC" | sort -u | tee "$EV/qt5-modules.txt"
   grep -rhE "^\s*QT\s*[+-]?=" --include=*.pro --include=*.pri "$SRC" | sort | uniq -c | tee -a "$EV/qt5-modules.txt"   # qmake project
   grep -rn "private/" --include=*.cpp --include=*.h "$SRC" | tee "$EV/private-api.txt" | wc -l
   grep -rhoE "^import [A-Za-z.]+ [0-9.]+" --include=*.qml "$SRC" | sort | uniq -c | tee "$EV/qml-imports.txt"
   # 削除API/moduleの共通list（4本のPlaybookで同一。migration/qt5-to-qt6.md、migration/legacy-qt-modernization.md、maintenance/triage-qt-technical-debt.md、consulting/estimate-qt-work.md）
   QT6_REMOVED_API='QRegExp|QLinkedList|QStringRef|QTextCodec|QDesktopWidget|QGLWidget|QGLFormat|QGLContext|qrand\(|qsrand\(|QTime::elapsed'
   QT6_REMOVED_MODULES='import QtQuick\.Controls 1|import QtQuick 1\.|import QtQuick\.Controls\.Styles|import QtGraphicalEffects|QtXmlPatterns|QtScript|QtWebKit'
   grep -rnE "$QT6_REMOVED_API" --include=*.cpp --include=*.h "$SRC" > "$EV/qt6-removed-api.txt"
   grep -rnE "$QT6_REMOVED_MODULES" --include=*.qml --include=*.js --include=*.pro --include=*.pri --include=CMakeLists.txt --include=*.cpp "$SRC" > "$EV/qt6-removed-modules.txt"
   cmake -S "$SRC" -B "$B5" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$QT5"
   cmake --build "$B5" --parallel 2>&1 | tee "$EV/build-qt5.log"
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$B5" --output-on-failure --output-junit "$EV/ctest-qt5.xml" 2>&1 | tee "$EV/ctest-qt5.log"
   ```
   qmake projectの場合は、cmakeの2行を次に置き換える（`-o`でMakefileをbuild directoryに置き、cwdに依存しない）。以降の手順でも`cmake --build "$B"`は`make -C "$B" -j"$(nproc)"`、`ctest`はprojectのtest実行方法（`make -C "$B" check`等）に読み替える。
   ```bash
   mkdir -p "$B5"; "$QT5/bin/qmake" "$SRC/app.pro" -o "$B5/Makefile" CONFIG+=release 2>&1 | tee "$EV/qmake-qt5.log"
   make -C "$B5" -j"$(nproc)" 2>&1 | tee "$EV/build-qt5.log"; echo "exit=${PIPESTATUS[0]}" | tee "$EV/build-qt5-exit.txt"
   ```
   Qt 5のbaselineを、手順11と同じ条件（同じmachine、同じdisplay、同じscenario、Release build）で測る。
   ```bash
   bash "$MS/measure-startup.sh" "$B5/app" "$READY_MARKER" 10 "$EV/measurements.csv" qt5   # 1段目は各10 run
   for i in $(seq 0 10); do timeout 20s env QT_LOGGING_RULES="qt.scenegraph.time.renderloop=true" "$B5/app" > "$EV/renderloop-qt5-$i.log" 2>&1; done   # run 0はwarm-up
   python3 -I "$MS/frame-p95.py" "$EV" qt5 10 >> "$EV/measurements.csv"
   ```
   run数は`COMMON-QT.md`の「修正の採否の2段階」に従い、1段目を各10 runにする。手順11の`compare_runs.py`が`未判定`を出したら、2段目として各30 runへ足す（手順11）。
   計装できる場合（`performance/measurement-harness.md`の前提条件）は、frame間隔の一次指標としてharnessの`frame_time`（stat `run_over15`）とheadroomも`condition=qt5`で測る。
   frame時間は描画を伴うので、手順0でexportした`offscreen`ではなく、target実機かuserが許可した画面で測る。開発PCで測る場合は`QT_QPA_PLATFORM=vnc:port=5901`を付け、`measurements.csv`のconditionに書く。frame時間はinteger msでvsync待ちを含むので、表示間隔に張り付いた場合は差が出ない。その場合は「差を検出できない」と記録する。
   棚卸しの後に`migration-plan.md`を作る。列は、段階、手順、終わったと言える条件（平易に）、予定日、判断者（次の段階へ進むかを決める人の役割）、その時点で中止した場合に残るもの、検証point、rollback方法とする。予定日は`consulting/estimate-qt-work.md`の`calendar.md`から写し、無ければ「未確定（確定に必要な作業、担当、確定予定日）」と書く。判断者はuserから受け取り、決まっていなければ空にせず「未決定」と書く。
   | 段階 | 手順 | 終わったと言える条件 | その時点で中止した場合に残るもの |
   |---|---|---|---|
   | 1 | 0〜1 | 今の製品の機能、test結果、起動時間が記録された | 移行に要る作業の一覧と、比較の基準になる測定値 |
   | 2 | 2 | 今のQt 5のまま、Qt 6で使えなくなる書き方が減り、testが前と同じだけ通る | Qt 5のまま出荷できる、手直し済みのcode |
   | 3 | 3〜5 | Qt 6で製品のprogramが作れ、testが前と同じだけ通る | Qt 6で作れるcode（未出荷）。Qt 5版はそのまま出荷できる |
   | 4 | 6〜10 | 画面、描画、動画、文字の大きさがQt 6で確認された | 画面ごとの差の一覧 |
   | 5 | 11 | 起動時間と画面の滑らかさがQt 5と比べて許容範囲にある | 性能の比較結果。未達なら原因調査に引き継ぐ |
   | 6 | 実機と量産image（`embedded/yocto-qt-integration.md`、`deployment/release-readiness.md`） | 実機で全画面を確認し、出荷判定の材料が揃った | 実機での確認結果。顧客の審査（規制下の製品）は別の暦日 |
2. Qt 5のままdeprecation warningを出し、Qt 5で動く範囲で直す。件数を数えるbuildでは`QT_DISABLE_DEPRECATED_BEFORE`を指定しない（その値より前にdeprecatedになったAPIがcompile errorになり、件数に入らない）。
   ```bash
   set -o pipefail
   # Qt 5.15はdeprecation warningが既定で有効。既定の範囲はQT_VERSIONまでなので、
   # Qt 6で消えるAPI（QT_DEPRECATED_VERSION_X_6_0）も出すには QT_DEPRECATED_WARNINGS_SINCE=0x060000 を指定する
   cmake -S "$SRC" -B "$WORK/build-qt5-deprecations" -G Ninja -DCMAKE_PREFIX_PATH="$QT5" -DCMAKE_CXX_FLAGS="-DQT_DEPRECATED_WARNINGS_SINCE=0x060000"
   cmake --build "$WORK/build-qt5-deprecations" --parallel 2>&1 | tee "$EV/deprecations-qt5.log"
   grep -cE "is deprecated|\[-Wdeprecated-declarations\]" "$EV/deprecations-qt5.log"
   ```
   `QRegExp`→`QRegularExpression`、`QStringRef`→`QStringView`、`qrand()`→`QRandomGenerator`、`QDesktopWidget`→`QScreen`、`Connections { onX: }`→`function onX()`はQt 5.15で先に置き換える。段階ごとにtestを実行する。
3. Qt 5とQt 6の同居環境で、Qt 6が選ばれていることを固定する。
   ```bash
   set -o pipefail
   cmake -S "$SRC" -B "$B6" -G Ninja -DCMAKE_PREFIX_PATH="$QT6" -DCMAKE_BUILD_TYPE=Debug
   grep -E "^Qt6_DIR|^Qt5_DIR" "$B6/CMakeCache.txt" | tee "$EV/qt-dirs.txt"
   "$QT6/bin/qtpaths6" --qt-version | tee "$EV/qt6-version.txt"
   ```
   `Qt5_DIR`がCMakeCacheに残る構成はfailである。link結果は手順5のbuild後に`ldd`で確認する。
   qmake projectの場合は、Qt 6のqmakeをpathで指定して呼ぶ。distroのpackageでは名前が`qmake6`のことがある（`GLOSSARY.md`の「qtpaths」）。PATH上の`qmake`はQt 5を指すことがあるので使わない。
   ```bash
   set -o pipefail
   QMAKE6="$QT6/bin/qmake"; [ -x "$QMAKE6" ] || QMAKE6="$QT6/bin/qmake6"
   "$QMAKE6" -query QT_VERSION | tee "$EV/qt6-version.txt"
   mkdir -p "$B6"; "$QMAKE6" "$SRC/app.pro" -o "$B6/Makefile" CONFIG+=debug 2>&1 | tee "$EV/qmake-qt6.log"
   grep -E '^QMAKE_QMAKE|^QMAKE *=' "$B6/Makefile" | tee "$EV/qt-dirs.txt"   # Qt 6のqmakeのpathであること
   ```
4. CMakeをQt 6の書式へ変える。`find_package(Qt6 REQUIRED COMPONENTS Core Gui Quick)`、`qt_standard_project_setup()`（6.3以降）、`qt_add_executable()`を使う。`qt_standard_project_setup()`はAUTOMOC、AUTOUICを設定する。
   ```cmake
   qt_standard_project_setup(REQUIRES 6.5 SUPPORTS_UP_TO 6.8)   # REQUIRES: projectがsupportする最小のQt。SUPPORTS_UP_TO: 移行先（例: 6.8.3）のmajor.minor
   qt_add_executable(app main.cpp)
   qt_add_qml_module(app URI MyApp VERSION 1.0 QML_FILES Main.qml RESOURCES icons/logo.png)
   target_link_libraries(app PRIVATE Qt6::Quick)
   ```
   - `REQUIRES`にはprojectがsupportする最小のQtを書く。`REQUIRES 6.5`でNEWになるのは、導入versionが6.5.0以下のQt policyだけである。移行先が6.8以降なら、6.8.0で入ったQTP0004（subdirectoryのQML file用の追加qmldir）とQTP0005（`DEPENDENCIES`/`IMPORTS`の`TARGET`指定）が未設定のまま残り、`Qt policy QTP0004 is not set`の`AUTHOR_WARNING`が出る。`SUPPORTS_UP_TO 6.8`を併記するか、`qt_policy(SET QTP0004 NEW)`のように個別に設定する。Qt 6.11.2で、subdirectoryにQML fileを置いた`qt_add_qml_module`は`REQUIRES 6.5`だけだとQTP0004のwarningが1件出て、`SUPPORTS_UP_TO 6.8`を足すと0件になることを確認した。
     ```bash
     set -o pipefail
     cmake -S "$SRC" -B "$B6" -G Ninja -DCMAKE_PREFIX_PATH="$QT6" 2>&1 | tee "$EV/configure-qt6.log"
     grep -c "Qt policy QTP" "$EV/configure-qt6.log"   # 0件をpass条件にする。1件以上なら、policyごとに挙動の差を確認してから設定する
     ```
   - QML fileを`.qrc`で持っていた場合は`qt_add_qml_module`の`QML_FILES`/`RESOURCES`へ移す。
   - resource prefixはpolicy QTP0001で決まる。QTP0001がNEWの場合（`qt_standard_project_setup(REQUIRES 6.5)`以上を指定した場合など）は`/qt/qml/`になり、QMLは`qrc:/qt/qml/MyApp/Main.qml`、または`engine.loadFromModule("MyApp", "Main")`で読む。QTP0001が未設定またはOLDの場合は prefix `/`のままで、path は`qrc:/MyApp/Main.qml`になり、configure時にwarningが出る。`grep -rn "qrc:/" "$SRC"`で直接指定しているC++とQMLを探し、選んだpolicyに合わせて直す。
   - static buildで`qt_import_qml_plugins()`の呼び出しが不要になるのは、`qt_add_executable`を使い、かつproject側の`cmake_minimum_required(VERSION 3.19)`以上でfinalizeが遅延される場合に限る（遅延はCMake 3.19以降の`cmake_language(DEFER CALL ...)`で行われ、それ以外は即時にfinalizeされる）。CMake 3.16〜3.18では、後から書いた`target_link_libraries(... Qt6::Quick)`がfinalizerに反映されない。Qt 6.5と6.8の利用側の最小CMakeは3.16である。CMake 3.19未満では`qt_add_executable(app MANUAL_FINALIZATION ...)`と、全`target_link_libraries`の後の`qt_finalize_target(app)`を使う。`qt_add_executable`を使わず`add_executable`を使う場合は`qt_import_qml_plugins(app)`を足す。
   qmake projectの場合は、手順4のCMakeの書き換えを行わず、`.pro`/`.pri`を次のように直す。1つ直すたびに手順5のbuildをする。
   - `QT +=`のmodule名は、Qt 6のmodule名を小文字にしたものになる。Qt 6で分かれたmoduleを足す。`QOpenGLWidget`は`QT += openglwidgets`、`QOpenGLBuffer`等は`QT += opengl`、`QRegExp`等のQt5Compatへ移ったclassは一時的に`QT += core5compat`。`QT += widgets`はQt 5と同じ。
   - Qt 5専用の分岐（`greaterThan(QT_MAJOR_VERSION, 4)`等）は、Qt 5とQt 6の両方でbuildする期間は残し、`equals(QT_MAJOR_VERSION, 6)`の分岐を足す。
   - C++から登録するQML型（`QML_ELEMENT`）は、`CONFIG += qmltypes`、`QML_IMPORT_NAME = <URI>`、`QML_IMPORT_MAJOR_VERSION = <major>`を`.pro`に書く。どちらかが無いとqmakeが`Need TARGET_PATH or QML_IMPORT_NAME in order to generate qml types.`などのerrorで止まる。
   - `qt_add_qml_module`に当たる機能（qmlcachegenによるAOT、qmldirの生成）はqmakeでは限られる。AOTが必要になった時点でCMakeへの移行を別の判断として`decision-log.md`に書く（経験則）。
   Qt 6.11.2の`qmake6`で、`QT += widgets openglwidgets core5compat qml`、`CONFIG += qmltypes`、`QML_IMPORT_NAME`と`QML_IMPORT_MAJOR_VERSION`を書いた`.pro`が`-o <build>/Makefile`でbuildでき、`libQt6OpenGLWidgets`と`libQt6Core5Compat`がlinkされ、`app.qmltypes`が生成されることを確認した。
5. Qt 6でbuildし、compiler errorをAPIの対応ごとに直す。1つのAPI群を直すたびにbuildする。
   - `QRegExp`、`QLinkedList`、`QStringRef`、`QTextCodec`: Qt5Compatへ移動している。一時的に`find_package(Qt6 COMPONENTS Core5Compat)`と`Qt6::Core5Compat`で通し、置き換え完了後にCore5Compatを外す。`QTextCodec`の恒久対応は`QStringDecoder`/`QStringEncoder`。
   - `QVariant::type()`→`typeId()`/`metaType()`、`QVariant::Type`→`QMetaType::Type`。
   - `QList`と`QVector`は統合され、`size()`は`qsizetype`を返す。`int`へ代入している箇所は`-Wconversion`で洗い出す。`QHash`の反復順序はQt 5と異なる。
   - OpenGL関連のclassは移動先moduleが分かれる（Qt 6.10のheaderの場所で確認）。
     - QtGuiのまま（`Qt6::Gui`）: `QOpenGLFunctions`、`QOpenGLExtraFunctions`、`QOpenGLContext`。
     - `Qt6::OpenGL`へ移動: `QOpenGLBuffer`、`QOpenGLFramebufferObject`、`QOpenGLShaderProgram`、`QOpenGLTexture`、`QOpenGLVertexArrayObject`、`QOpenGLDebugLogger`、`QOpenGLPaintDevice`、`QOpenGLWindow`、versioned functions（`QOpenGLFunctions_3_3_Core`等）。
     - `Qt6::OpenGLWidgets`へ移動: `QOpenGLWidget`。`QGLWidget`は削除されたので`QOpenGLWidget`へ移す。
   - private header（`private/*_p.h`）使用箇所は`Qt6::CorePrivate`等をlinkする。private headerはpatch versionの間でも変わり得る（各`_p.h`冒頭のcomment「This header file may change from version to version without notice, or even be removed.」）ので、patch versionまで固定して`environment.yaml`に書き、patch updateでも再buildする。
   build後、Qt 5のlibraryがlinkされていないことを確認する。
   ```bash
   cmake --build "$B6" --parallel 2>&1 | tee "$EV/build-qt6.log"; echo "exit=${PIPESTATUS[0]}" | tee "$EV/build-qt6-exit.txt"
   ldd "$B6/app" | tee "$EV/ldd-qt6.txt" | grep -c "libQt5"     # 0であること
   grep -c "libQt6" "$EV/ldd-qt6.txt"                           # 1以上であること（0ならlddの対象が誤り）
   ```
6. QML importを直す。Qt 6ではversionなしの`import QtQuick`が使える。`QtGraphicalEffects`は`Qt5Compat.GraphicalEffects`または`QtQuick.Effects`（6.5以降の`MultiEffect`）へ、`QtQuick.Controls 1`はControls 2系へ、`QtQuick.Dialogs`は6.2以降の新APIへ移す。
   ```bash
   set -o pipefail
   find "$SRC" -name "*.qml" | wc -l     # 0ならQML無し。lintの0件をpassにしない
   cmake --build "$B6" --target all_qmllint 2>&1 | tee "$EV/qmllint.txt"
   # 出力は "Warning: " / "Error: " と大文字で始まる（Qt 6.10のsourceと6.11.2で確認）
   grep -ciE '^(warning|error):' "$EV/qmllint.txt"
   grep -ciE '^error:' "$EV/qmllint.txt"
   ```
   6.11.2では構文errorも`Warning:`接頭辞で出て、qmllintのexit codeが0以外になる。`all_qmllint`のbuildのexit codeも記録する。
7. Qt Quick RHIに合わせる。Qt 6は`QSG_RHI_BACKEND`（`opengl`、`vulkan`、`metal`、`d3d11`、`d3d12`）でbackendを選ぶ。`QSG_RENDER_LOOP`と`QT_QUICK_BACKEND=software`はQt 5/6共通である。
   ```bash
   timeout 30s env QSG_INFO=1 "$B6/app" > "$EV/qsg-info-qt6.log" 2>&1
   timeout 30s env QSG_RHI_BACKEND=opengl QSG_INFO=1 "$B6/app" > "$EV/qsg-info-qt6-opengl.log" 2>&1
   # Qt 6.5〜6.10: "Creating QRhi with backend %s for window %p"。Qt 6.0〜6.4: "Using QRhi with backend %s"
   grep -hE "(Creating|Using) QRhi with backend" "$EV"/qsg-info-qt6*.log
   grep -c -- "$READY_MARKER" "$EV/qsg-info-qt6.log"
   ```
   Qt 5.15のQSG_INFOは、RHIを使わない既定の経路では`GL_VENDOR:`/`GL_RENDERER:`の行を、`QSG_RHI=1`の場合は`Using QRhi with backend`を出す。Qt 6.5〜6.10は同じ`Creating QRhi with backend`を出し、Qt 6.0〜6.4は`Using QRhi with backend`を出す。
   `QQuickWindow::beforeRendering`でOpenGLを直接呼ぶcodeは、`QQuickWindow::setGraphicsApi(QSGRendererInterface::OpenGL)`を`QGuiApplication`生成前に呼び、GL呼び出しを`beginExternalCommands()`/`endExternalCommands()`で囲む。`QQuickFramebufferObject`はOpenGL限定になるので、Qt 6.7以降なら`QQuickRhiItem`（6.7で追加）へ移す。
8. Qt Multimediaを直す。まずbackendとhardware decodeの経路を確かめる。Qt 6 Multimediaは、Linuxではffmpeg pluginがあればffmpeg backendを既定にする。i.MX等でvendorのVPU用GStreamer plugin（`gst-inspect-1.0`で名前を確認する）を使うpipelineを前提にしていた製品は、ffmpeg backendではそのpluginを使わず、hardware decodeの経路を失う。build時の既定は`QT_DEFAULT_MEDIA_BACKEND`で変わり、meta-qt6のqtmultimedia recipeは`PACKAGECONFIG`に`gstreamer`があれば`gstreamer`を既定にする。実行時は`QT_MEDIA_BACKEND`が優先する。
   ```bash
   set -o pipefail
   timeout 30s env QT_LOGGING_RULES="qt.multimedia.plugin=true" "$B6/app" > "$EV/media-backend.log" 2>&1
   grep -E 'Available backends|Loading media backend' "$EV/media-backend.log" | tee "$EV/media-backend.txt"
   # Yocto製品では、imageのrecipeの値を記録する（bitbakeを使う環境で実行）
   bitbake -e qtmultimedia | grep -E '^(QT_DEFAULT_MEDIA_BACKEND|PACKAGECONFIG)=' | tee "$EV/media-backend-yocto.txt"
   ```
   `media-backend.txt`の`Loading media backend`が、Qt 5で使っていた経路（GStreamerとvendor plugin）と違う場合は、targetでvideoを再生してCPU使用率とdecoder elementを`embedded/gstreamer-qt-debugging.md`の手順で確認し、`QT_MEDIA_BACKEND=gstreamer`をunitに書くか、recipeの`QT_DEFAULT_MEDIA_BACKEND`を変えるかを`decision-log.md`に書く。0行の場合はlogging ruleが効いていないので未判定とする。
   APIの変更: `QMediaPlayer::setMedia()`→`setSource()`、`QMediaPlaylist`削除、`QAudioOutput`を`setAudioOutput()`で明示、`QCamera`は`QMediaCaptureSession`経由、`QVideoWidget`/`QVideoSink`の構成変更。backendは`QT_MEDIA_BACKEND=gstreamer`または`ffmpeg`で切り替え、`QT_LOGGING_RULES="qt.multimedia.*=true"`で選択結果を記録する。backend差の不具合は`embedded/gstreamer-qt-debugging.md`へ回す。
   使うmoduleのlicenseを分類し直す。Qt 6の一部module（Virtual Keyboard、Charts、Graphs、Quick 3D等）はGPL-only（`GLOSSARY.md`の「GPL-onlyのmodule」）である。移行で新しく足したmodule（`QtGraphicalEffects`の代わり、ChartsからGraphsへの置き換え等）と、Qt 5でcommercial licenseで使っていたmoduleを含め、Qt 6で使うmoduleの一覧（手順5のbuild後の`ldd-qt6.txt`の`libQt6*`）を`deployment/release-readiness.md`の手順11のlicense gateへ渡し、法務へ渡す事実は`consulting/license-technical-facts.md`でまとめる。判断は人へ回す。
9. high-DPIとfontを確認する。Qt 6ではscalingが常時有効で`Qt::AA_EnableHighDpiScaling`は無効化される。scale factorの丸めの既定は、Qt 5が`Round`（Android以外）、Qt 6が`PassThrough`である。Qt 5と同じ丸めで比較するには、Qt 6側に`QT_SCALE_FACTOR_ROUNDING_POLICY=Round`を指定するか、`QGuiApplication::setHighDpiScaleFactorRoundingPolicy(Qt::HighDpiScaleFactorRoundingPolicy::Round)`を`QGuiApplication`生成前に呼ぶ。
   Qt 5とQt 6を同じscale factor、同じ画面sizeで1つずつ起動し、同一画面のscreenshotを保存して比較する。
   ```bash
   # vnc QPAは "port=" と "size=" を解釈する（Qt 6.10）
   # <screenshot-option> はapplicationの画面保存の診断option（grabWindow()/grab()でpathへ保存するもの）に置き換える
   for v in 5 6; do
     B="$B5"; [ "$v" = 6 ] && B="$B6"
     timeout 60s env QT_QPA_PLATFORM=vnc:port=5901:size=1920x1080 QT_SCALE_FACTOR=2 QT_SCALE_FACTOR_ROUNDING_POLICY=Round \
       "$B/app" <screenshot-option> "$EV/screen-qt$v.png" > "$EV/screenshot-run-qt$v.log" 2>&1
     grep -c -- "$READY_MARKER" "$EV/screenshot-run-qt$v.log"
   done
   compare -metric AE "$EV/screen-qt5.png" "$EV/screen-qt6.png" "$EV/screen-diff.png" 2> "$EV/screen-compare.txt"
   ```
   `compare`の数値はImageMagickのversionによって差分pixel数を表さない場合があるので、判断は`screen-diff.png`を目視して行い、画面ごとに受容か修正かを`decision-log.md`に書く。`inventory.md`の各画面について、画面を開く起動optionを付けて繰り返す。
   Windowsのfont: Qt 6.8.0以降は、`directwrite3`付きでbuildされている場合、既定でDirectWrite font databaseを使う。Qt 5.15と6.7.3以前はGDIのfont databaseが既定である。文字幅の差で崩れる画面は、まずQt 6側を`QT_QPA_PLATFORM=windows:fontengine=gdi`（6.8.0以降にある選択肢）で起動してQt 5と比べる。`fontengine=freetype`は第二候補にする。6.7.3以前ではDirectWriteは`fontengine=directwrite`を指定した場合だけ使い、`fontengine=gdi`の選択肢は無い。
10. QML cacheの生成物を整理する。Qt 5が残した`.qmlc`/`.jsc`をsource treeから探す。Qt 6は`qt_add_qml_module`がbuild時に`qmlcachegen`を走らせ、生成物をbinaryへ埋め込む。
    ```bash
    set -o pipefail
    find "$SRC" -name "*.qmlc" -o -name "*.jsc" | tee "$EV/stale-qmlc.txt"
    timeout 30s env QML_DISABLE_DISK_CACHE=1 "$B6/app" > "$EV/run-nocache.log" 2>&1
    grep -c -- "$READY_MARKER" "$EV/run-nocache.log"
    ```
11. runtime regressionを検証する。buildが通ったあとに必ず行う。
    ```bash
    set -o pipefail
    timeout 30s env QT_QPA_PLATFORM=offscreen QSG_INFO=1 "$B6/app" > "$EV/run-qt6.stderr.log" 2>&1
    grep -c -- "$READY_MARKER" "$EV/run-qt6.stderr.log"       # 1以上でなければ起動失敗
    grep -cE "Error|TypeError|ReferenceError|is not a type|Cannot load" "$EV/run-qt6.stderr.log"
    QT_QPA_PLATFORM=offscreen ctest --test-dir "$B6" --output-on-failure --output-junit "$EV/ctest-qt6.xml" 2>&1 | tee "$EV/ctest-qt6.log"
    ```
    Debug buildでassertが出ないことを確認したあと、Release buildで手順1と同じ条件で測る。
    ```bash
    set -o pipefail
    B6R="$WORK/build-qt6-release"
    cmake -S "$SRC" -B "$B6R" -G Ninja -DCMAKE_PREFIX_PATH="$QT6" -DCMAKE_BUILD_TYPE=Release && cmake --build "$B6R" --parallel
    bash "$MS/measure-startup.sh" "$B6R/app" "$READY_MARKER" 10 "$EV/measurements.csv" qt6   # 1段目は各10 run
    for i in $(seq 0 10); do timeout 20s env QT_LOGGING_RULES="qt.scenegraph.time.renderloop=true" "$B6R/app" > "$EV/renderloop-qt6-$i.log" 2>&1; done   # run 0はwarm-up
    python3 -I "$MS/frame-p95.py" "$EV" qt6 10 >> "$EV/measurements.csv"
    # 採否: Mann-Whitney U検定。悪化の検出なのでαは0.05のまま（--k 1）
    python3 -I "${PLAYBOOKS:?}/scripts/compare_runs.py" "$EV/measurements.csv" startup_total raw qt5 qt6 --k 1 --stage1 | tee "$EV/judge-startup.txt"
    python3 -I "${PLAYBOOKS:?}/scripts/compare_runs.py" "$EV/measurements.csv" renderloop_p95_ms p95 qt5 qt6 --k 1 --stage1 | tee "$EV/judge-renderloop.txt"
    # 効果量の報告（採否には使わない）: 中央値の比とbootstrapの95%信頼区間
    python3 -I "$MS/compare.py" "$EV/measurements.csv" startup_total raw qt5 qt6 | tee "$EV/compare-startup.txt"
    python3 -I "$MS/compare.py" "$EV/measurements.csv" renderloop_p95_ms p95 qt5 qt6 | tee "$EV/compare-frame.txt"
    ```
    `judge-*.txt`の最後の行が`未判定`なら、2段目として両条件に20 runずつ足して各30 runにし、上の4つのcommandを再実行する。
    ```bash
    RUN_START=11 bash "$MS/measure-startup.sh" "$B5/app" "$READY_MARKER" 20 "$EV/measurements.csv" qt5
    RUN_START=11 bash "$MS/measure-startup.sh" "$B6R/app" "$READY_MARKER" 20 "$EV/measurements.csv" qt6
    for i in $(seq 11 30); do timeout 20s env QT_LOGGING_RULES="qt.scenegraph.time.renderloop=true" "$B5/app" > "$EV/renderloop-qt5-$i.log" 2>&1
                              timeout 20s env QT_LOGGING_RULES="qt.scenegraph.time.renderloop=true" "$B6R/app" > "$EV/renderloop-qt6-$i.log" 2>&1; done
    python3 -I "$MS/frame-p95.py" "$EV" qt5 30 11 >> "$EV/measurements.csv"
    python3 -I "$MS/frame-p95.py" "$EV" qt6 30 11 >> "$EV/measurements.csv"
    ```
    harnessの`frame_time`を測った場合は、`condition=qt6`でも同じ手順で測り、`python3 -I "${PLAYBOOKS:?}/scripts/compare_runs.py" "$EV/measurements.csv" frame headroom qt5 qt6 --k 1 | tee "$EV/judge-frame.txt"`で比べる。
    `inventory.md` の全画面を手順9の方法で開き、Qt 5のscreenshotと比較する。
12. 各段階でtestが通らない場合、その段階の変更を戻してuserへ報告する。段階を飛ばして先へ進まない。

## 判定基準
- pass: Qt 6でbuildが通り、`Qt5_DIR`がCMakeCacheになく（qmake projectでは`qt-dirs.txt`の`QMAKE_QMAKE`がQt 6のqmakeを指し）、`ldd-qt6.txt`の`libQt6`が1件以上、`libQt5`が0件である。
- pass: 手順4の`configure-qt6.log`で`Qt policy QTP`のwarningが0件である。
- pass: `ctest`のpass数が手順1のQt 5と同数以上で、減った場合はその原因が`decision-log.md`にある。
- pass: 手順11で`READY_MARKER`が1件以上あり、stderr error件数が0、または各件の原因と対応が記録されている。
- pass: QML fileが1件以上ある場合、`qmllint.txt`の`^error:`（大文字小文字を区別しない）が0件である。
- pass: `qsg-info-qt6.log`の`Creating QRhi with backend`（Qt 6.5以降）または`Using QRhi with backend`（Qt 6.0〜6.4）の行が意図したbackendを示す。
- pass: 全画面のscreenshot比較で差分が記録され、差分ごとに受容か修正かが`decision-log.md`にある。
- pass: 起動時間（`startup_total`）について、`judge-startup.txt`の最後の行が`採用可`か`採用不可`である（`採用可`は非劣性を満たしmargin以上の有意な改善、`採用不可`は改善が有意でないかmargin未満で悪化がmargin内。`悪化`と`未判定`はpassでない）。harnessの`frame_time`を測った場合は、`judge-frame.txt`の`[frame非劣性]`が`悪化なし`か`改善`である。判定は`scripts/compare_runs.py`（`--stage1`付き、1段目各10 run、2段目各30 run。改善はMann-Whitney U検定、非劣性は事前に決めたmargin（既定はbaselineの中央値の10%）とbootstrapの片側95%信頼区間）で行い、`未判定`なら出力にある目安までrunを足す（`COMMON-QT.md`の「修正の採否の2段階」）。
- pass: `悪化`が出た場合は、`compare-*.txt`の中央値の比と95%信頼区間（効果量）を添えて、userが受容するかを決め、受容と理由を`decision-log.md`に書いている。受容の目安として、中央値の比の上限1.10（10%の悪化まで）を示してよい（経験則による仮置き。userと合意して`decision-log.md`に書く）。
- `renderloop_p95_ms`（`judge-renderloop.txt`）は補助指標で、単独では採否を決めない。`悪化`なら効果量を添えて報告し、`frame_time`を測っていない場合はframe timeについての判断をuserが行う。
- pass: `media-backend.txt`のbackendがQt 5で使っていた経路と同じか、変わった理由とhardware decodeの扱いが`decision-log.md`にある（Multimediaを使う場合）。
- fail: Core5Compatへの依存が残ったまま完了を宣言する、またはrelease buildのみで検証して debug buildのassertを確認していない。
- 未判定: 実機または対象GPUでの描画確認ができない。該当画面を「未検証」として報告する。
- 未判定: `READY_MARKER`が決まらず起動時間を測れない、または`NA`のrunが多く、2段目でも`compare_runs.py`が`未判定`を出した。
- 人が確認する3点:
  - （PMが確認できる点）`migration-plan.md`の全段階に予定日（または「未確定」と確定予定日）と判断者があり、終わった段階に判断者の記録（役割と日付）が`decision-log.md`にある。未検証として報告された画面の数と、その担当が書かれている。
  - `ctest-qt5.xml`と`ctest-qt6.xml`のpass数を並べ、減ったtestごとに`decision-log.md`に原因がある。
  - `judge-startup.txt`の`n=`が1段目で各10、`未判定`の後は各30以上で、最後の行が`採用可`か`採用不可`、`[非劣性]`の行の`margin=`が`decision-log.md`で合意したmarginと同じか。`悪化`の場合に、`compare-startup.txt`の中央値の比と`ci95`を添えた受容がuserの名前付きで`decision-log.md`にあるか。

## 証拠
- `<evidence-root>/qt5-to-qt6/`に保存する。
- `inventory.md`: module、private API、削除API、QML importの一覧と対応方針。
- `migration-plan.md`: 段階、終わったと言える条件、予定日、判断者、中止した場合に残るもの、各段階の検証point、rollback方法。
- `qt5-version.txt`、`qt6-version.txt`、`qt-dirs.txt`、`configure-qt6.log`、`ldd-qt6.txt`、`qt6-removed-api.txt`、`qt6-removed-modules.txt`、`deprecations-qt5.log`、`qmllint.txt`、`qsg-info-qt6*.log`、`run-qt6.stderr.log`、`ctest-qt5.xml`、`ctest-qt6.xml`、`renderloop-qt5-*.log`、`renderloop-qt6-*.log`、`judge-startup.txt`、`judge-renderloop.txt`、`judge-frame.txt`（harnessで測った場合）、`compare-startup.txt`、`compare-frame.txt`、`stale-qmlc.txt`、screenshot（`screen-qt5.png`、`screen-qt6.png`、`screen-diff.png`）。
- 必須の共通file: `environment.yaml`、`evidence.md`、`measurements.csv`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- deprecation macro（Qt 5.15）: 既定で有効は5.15.19 qtbase/src/corelib/global/qglobal.h:290、既定の範囲は同:314-319、`QT_DEPRECATED_VERSION_X_6_0`の範囲指定は同:383、`QT_DISABLE_DEPRECATED_BEFORE`でcompile errorになる仕組みは同:315-316,339。
- `qt_standard_project_setup(REQUIRES)`でNEWになるpolicyの範囲: 6.10.2 qtbase/src/corelib/Qt6CoreMacros.cmake:3526-3533、:3583-3590。未設定時の`AUTHOR_WARNING`: 同:3530-3534。QTP0004: 6.10.2 qtdeclarative/src/qml/Qt6QmlMacros.cmake:3873。QTP0005: 同:631。QTP0001のwarning: 同:740-750。
- finalizerの遅延: 6.10 qtdeclarative/src/qml/Qt6QmlConfigExtras.cmake.in:10、6.10.2 qtbase/src/corelib/Qt6CoreMacros.cmake:916-928。利用側の最小CMake 3.16: 6.5.3 qtbase/.cmake.conf:24、6.8.3 同:23。
- Qt5Compatの移動先: 6.10 qt5compat/src/core5/text/qregexp.h、tools/qlinkedlist.h、text/qstringref.h、codecs/qtextcodec.h。private headerの注意書き: 6.10 qtbase/src/corelib/kernel/qobject_p.h:13-14。
- qmllintの`Warning:`/`Error:`: 6.10 qtdeclarative/src/qmlcompiler/qcoloroutput.cpp:247-248。
- `Creating QRhi with backend`: 6.10.2/6.9.3 qtdeclarative/src/quick/scenegraph/qsgrhisupport.cpp:1134、6.8.3 同:1130、6.5.3 同:1103。Qt 5.15の`GL_VENDOR:`/`GL_RENDERER:`: 5.15 qsgdefaultcontext.cpp:168-171。Qt 5.15 + `QSG_RHI=1`の`Using QRhi with backend`: 5.15 qsgrhisupport.cpp:197。`QQuickRhiItem`の`\since 6.7`: 6.10 qtdeclarative/src/quick/items/qquickrhiitem.cpp:12。
- scale factorの丸め: 5.15.19 qtbase/src/gui/kernel/qguiapplication.cpp:151-157（`Round`）、6.10 同:142-143（`PassThrough`）。vnc QPAの`port=`: 6.10 qtbase/src/plugins/platforms/vnc/qvncintegration.cpp:30、`size=`: qvncscreen.cpp:35,48。
- Windowsのfont database: 6.10 qtbase/src/plugins/platforms/windows/qwindowsintegration.cpp:486-489（DirectWrite既定）、:143-145（`fontengine=gdi`）。6.8.0 同:488、6.8.3 同:487-489と:145、6.9.3 同:486-488と:144。5.15 同:188-193（GDI既定）。6.5.3 同:169-171、:522-524、6.7.3 同:488（`fontengine=directwrite`のときだけDirectWrite）。
- renderloop logの文言とsource位置: `scripts/qt-migration/frame-p95.py`の冒頭comment。
- Qt 6のqmake: 6.10.2 qtbase/qmake（applicationのbuild用に提供）。`QT +=`のmodule名はmodule名の小文字: 6.10.2 qtbase/cmake/QtModuleHelpers.cmake:267-268（`CONFIG_MODULE_NAME`の既定が`${module_lower}`）、pri生成は qtbase/cmake/QtPriHelpers.cmake。`QT += core5compat`の記述: 6.10.2 qt5compat/src/core5/doc/src/qtcore5-index.qdoc:23。
- `CONFIG += qmltypes`、`QML_IMPORT_NAME`、`QML_IMPORT_MAJOR_VERSION`: 6.10.2 qtdeclarative/src/qml/doc/src/cppintegration/definetypes.qdoc:92-93,145-147、qmake feature 6.10.2 qtdeclarative/tools/qmltyperegistrar/qmltypes.prf:9-25（`Need TARGET_PATH or QML_IMPORT_NAME in order to generate qml types.`は:21）。
- Multimediaの既定backend: 6.10.2 qtmultimedia/src/multimedia/platform/qplatformmediaintegration.cpp:49-63（`QT_DEFAULT_MEDIA_BACKEND`、Linuxでffmpegを既定）、:82（`QT_MEDIA_BACKEND`）、:86（`Loading media backend`、category `qt.multimedia.plugin`は:39）。6.5.3 同:53-67。`QT_DEFAULT_MEDIA_BACKEND`のCMake変数: 6.10.2 qtmultimedia/src/multimedia/CMakeLists.txt:531-533。meta-qt6 6.8 branch（2a9a0070） recipes-qt/qt6/qtmultimedia_git.bb:21-23（`PACKAGECONFIG`の既定に`gstreamer`、`ffmpeg`は`LICENSE_FLAGS_ACCEPTED`が`commercial`のときだけ）、:35-36（`QT_DEFAULT_MEDIA_BACKEND`）、dev（a6950900） 同:41-42。ffmpeg backendのhardware accelerationの実装はVAAPI、D3D11等（6.10.2 qtmultimedia/src/plugins/multimedia/ffmpeg/qffmpeghwaccel_*.cpp）で、GStreamerのvendor pluginは使わない。
- meta-qt6の`QT_VERSION`と`LAYERSERIES_COMPAT_qt6-layer`: meta-qt6 v6.8.4-lts-lgpl conf/layer.conf:51、:38（`kirkstone`〜`whinlatter`）、v6.10.2 同:49、:38。

## 終了条件
- 完了: 判定基準のpassをすべて満たし、証拠が保存されている。
- 中断: ある段階のtestが通らず、戻しても原因が分からない。段階と証拠を添えて報告する。
- 中断: 第三者libraryにQt 6対応版がない。代替案を列挙して報告する。
- escalation: private API依存がABI互換に関わる、またはrendering差がGPU/driver依存と疑われる場合は人へ相談する。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 3〜15日（段階ごとのbuild、test、runtime検証）、人の指示と確認 2〜5日、承認待ちの暦日 3〜10日（段階ごとの承認と実機確認。規制下の製品の顧客審査は別の暦日で、含まない）。codebaseの規模と、Multimedia・RHI・private APIの使用有無で大きく変わる。

## 成果物
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論は「今どの段階か（全6段階中の何段階目、`migration-plan.md`）」と、その段階が終わったか。
  2. 「この作業が証明しないこと」（開発PCでだけ確認した画面、未確認の実機、顧客の審査）。
  3. 「本番との環境差」（開発PCと実機、desktop版Qtとimageに入るQt）。
  4. 再試験の範囲（build systemを変えたか、動画の再生経路、画面の差の数）、量産への影響（Yocto layerの変更とimage再buildの要否、OTA＝遠隔更新で配れるか）、license条件の差（Qt 5で使っていたmoduleのQt 6でのlicense、GPL-only moduleの有無。判断は法務）。
  5. 残りの段階の暦日と工数（計画値と上限は見積もりから引き継ぎ、実績との差を書く）。外部費用の要否。
  6. risk上位3（例: 第三者libraryのQt 6対応版が無い、動画のhardware再生を失う、性能が許容範囲を超える）。
  7. 次の段階へ進むか、CMake化を同時に行うか。判断者は`migration-plan.md`の判断者。
  8. 体制と次の報告日。vendorや顧客の回答待ちは契約上の応答期限か「未確定（確定に必要な作業、担当、確定予定日）」。
- `COMMON.md`の報告8項目。
- `migration-plan.md`、修正一覧（API群ごとのdiff要約）、未解決compatibility差分。
- Qt 5とQt 6の測定値比較、screenshot差分の一覧。

## 次のPlaybook
- buildは通ったがruntime regressionがある場合は`debugging/investigate-crash.md`、`debugging/investigate-rendering-problem.md`、`testing/investigate-test-failures.md`へ移る。`run-qt6.stderr.log`、`ctest-qt6.xml`、screenshotを引き継ぐ。
- 性能がbaselineより悪い場合は`performance/qml-performance.md`へ移る。`measurements.csv`と`renderloop-qt6-*.log`を引き継ぐ。qml-performanceの手順1でbaselineを取り直す（このPlaybookの`renderloop_p95_ms`と`startup_total`の値は測り方が違うので、そのままqml-performanceの`frame_time`のbaselineにしない）。
- Multimediaの挙動差は`embedded/gstreamer-qt-debugging.md`へ移る。`qt.multimedia`のlogを引き継ぐ。
- 移行完了後のminor version追従は`migration/qt-version-upgrade.md`を使う。`inventory.md`と`measurements.csv`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
