# 古いQt codebaseを段階的にmodernizeする

## 目的
rewriteせず、古いQt製品の保守riskを下げるために、移行必須の変更と任意のcleanupを分け、検証point付きの段階計画を作る。

## 前提条件
- 対象codebaseが現在のQt versionでbuildできる。できない場合は`environment/fix-qt-build-environment.md`または`support/legacy-qt-support.md`を先に実行する。
- 現在のQt version（Qt 4、Qt 5.x、Qt 6.x）、build system（qmake、CMake、その他）、compilerが分かる。
- 既存のtestがあるか、代表workflowの手動確認手順がある。
- このPlaybookでは計画を作り、変更は各段階のPlaybookで行う。
- clang-tidyと`run-clang-tidy`を使える。distributionのLLVMに無い場合も、Qt Creatorのinstallerに同梱のclang-tidy（`quality/static-analysis.md`の前提条件）を`run-clang-tidy -clang-tidy-binary <path>`で使える。どちらも無い場合は手順8の任意cleanupの件数を「未測定」とする。compile DBの条件は`quality/static-analysis.md`の実行手順2、4に従う。

## 入力
- 対象repository、branch、build command、対象platform。
- productの残り寿命、目標Qt version、締め切り。
- `maintenance/triage-qt-technical-debt.md`を実行済みなら`debt-register.md`。

## 実行手順
0. pathを絶対pathの変数で固定する。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/legacy-qt-modernization"; mkdir -p "$EV"
   SRC=/abs/path/to/repository
   BUILD=/abs/path/to/build-legacy-qt-modernization   # 新規に作るbuild directory（repository外）
   ```
1. 現状を固定し、`environment.yaml`に書く。Qt toolの名前（`qmake`/`qmake6`、`qtpaths`/`qtpaths6`）とPATHは`COMMON-QT.md`の「host上のQt tool」に従って決める。どれも無ければQt versionを未判定とし、build systemの記述（`find_package`、`.pro`）から推定した値を「推定」と書く。
   ```bash
   set -o pipefail
   { qmake -query QT_VERSION || qmake6 -query QT_VERSION || qtpaths6 --qt-version; } 2>/dev/null | tee "$EV/qt-version.txt"
   find "$SRC" -name "*.pro" | wc -l; find "$SRC" -name CMakeLists.txt | wc -l
   c++ --version | head -1
   grep -rhoE "^QT\s*\+=.*" --include=*.pro "$SRC" | tr ' ' '\n' | grep -vE "^QT|^\+=|^$" | sort | uniq -c | tee "$EV/qt-modules-qmake.txt"
   grep -rhoE "find_package\(Qt[56][^)]*\)" --include=CMakeLists.txt "$SRC" | sort -u | tee "$EV/qt-modules-cmake.txt"
   ```
2. 移行blockになる項目を数える。Qt 4痕跡、Qt 6で削除されたAPI/moduleを分けて数える。削除API/moduleのlistは`maintenance/triage-qt-technical-debt.md`、`migration/qt5-to-qt6.md`と同じものを使う。
   ```bash
   # 削除API/moduleの共通list（4本のPlaybookで同一。migration/qt5-to-qt6.md、migration/legacy-qt-modernization.md、maintenance/triage-qt-technical-debt.md、consulting/estimate-qt-work.md）
   QT6_REMOVED_API='QRegExp|QLinkedList|QStringRef|QTextCodec|QDesktopWidget|QGLWidget|QGLFormat|QGLContext|qrand\(|qsrand\(|QTime::elapsed'
   QT6_REMOVED_MODULES='import QtQuick\.Controls 1|import QtQuick 1\.|import QtQuick\.Controls\.Styles|import QtGraphicalEffects|QtXmlPatterns|QtScript|QtWebKit'
   find "$SRC" \( -name "*.cpp" -o -name "*.h" \) | wc -l   # 0なら対象なし。各grepの0件をpassにしない
   grep -rnE "Q_WS_|#include <QtGui/Q(Widget|MainWindow|Application)>" --include=*.cpp --include=*.h "$SRC" > "$EV/qt4-remnants.txt"
   # Qt for Embedded Linux（QWS）の痕跡。直接の移行先が無いので別に数える
   grep -rnE "QWSServer|QWSClient|QDirectPainter|QScreenDriverPlugin|QScreenDriverFactory|QWSMouseHandler|QWSKeyboardHandler|QWS_MOUSE_PROTO|QWS_DISPLAY|QWS_KEYBOARD|-qws\b|Q_WS_QWS" \
     --include=*.cpp --include=*.h --include=*.pro --include=*.pri --include=*.sh --include=*.service --include=*.conf "$SRC" > "$EV/qws-remnants.txt"
   grep -rnE "$QT6_REMOVED_API" --include=*.cpp --include=*.h "$SRC" > "$EV/qt6-removed-api.txt"
   grep -rnE "$QT6_REMOVED_MODULES" --include=*.qml --include=*.js --include=*.pro --include=*.pri --include=CMakeLists.txt --include=*.cpp "$SRC" > "$EV/qt6-removed-modules.txt"
   grep -rn "private/" --include=*.cpp --include=*.h "$SRC" > "$EV/private-api.txt"
   wc -l "$EV"/qt4-remnants.txt "$EV"/qws-remnants.txt "$EV"/qt6-removed-*.txt "$EV"/private-api.txt
   ```
   `qws-remnants.txt`が1件以上あれば、QWSの機能ごとに移行先を`modernization-plan.md`の別の段階として書く。どれもQt 5/6に同名の置き換えは無く、構成の変更になる。起動scriptやsystemd unitの`-qws`と`QWS_*`も対象に含める。
   | QWSの機能 | 移行先 | 注意 |
   |---|---|---|
   | `QWSServer`（複数processのwindow server） | Wayland compositor（westonか、Qt Wayland Compositorで自作） | Qt Wayland CompositorはGPL-only（`GLOSSARY.md`の「GPL-onlyのmodule」）。commercial licenseの有無をuserに確認し、`deployment/release-readiness.md`の手順11のlicense gateへ回す。1 processで足りるならeglfsにする |
   | `QScreenDriverPlugin`、QWSの`QScreen`のsubclass（grepでは拾わないので`QScreenDriverPlugin`の実装から辿る）、`QWS_DISPLAY` | eglfsのdevice integrationか、linuxfb（`QT_QPA_PLATFORM`） | `embedded/bring-up-new-board.md`で構成を決める |
   | `QDirectPainter`（framebufferへの直接描画） | 対応するpublic APIは無い。Qt Quickの描画（`QQuickPaintedItem`、`QQuickRhiItem`）かapplication側の描画へ置き換える | 置き換え方針はarchitectureの判断として`decision-log.md`に書く |
   | `QWSMouseHandler`、`QWSKeyboardHandler`、`QWS_MOUSE_PROTO`、`QWS_KEYBOARD` | libinput（eglfsの既定）か、evdevの`QT_QPA_EVDEV_TOUCHSCREEN_PARAMETERS`、`QT_QPA_EVDEV_MOUSE_PARAMETERS`、`QT_QPA_EVDEV_KEYBOARD_PARAMETERS` | touchの回転と較正は`embedded/eglfs-debugging.md`のStage Iで合わせる |
3. graphics APIを棚卸しする。`QGLWidget`、`QGraphicsView` + OpenGL viewport、直接のOpenGL呼び出し、`QQuickFramebufferObject`、`QQuickWindow::beforeRendering`の使用箇所を数える。
   ```bash
   grep -rnE "QGLWidget|QGLFormat|QGLContext|QQuickFramebufferObject|beforeRendering|glBegin\(|glDrawArrays\(" --include=*.cpp --include=*.h "$SRC" > "$EV/graphics-api.txt"
   ```
4. platform hackと危険なownership/threadを`maintenance/triage-qt-technical-debt.md`の手順3〜4と同じcommandで数える。既に実行済みならその結果を使う。
5. 未test領域を一覧にする。testの有無、代表workflowの手動確認手順、各段階で実行できるsmoke testを`verification-points.md`に書く。testが無い領域は、段階を始める前にsmoke testを追加する計画を入れる（`testing/create-test-strategy.md`）。
6. 現在のQt versionでdeprecation warningを数える。件数を数えるbuildでは、warningを隠す指定やerrorに変える指定をしない。
   ```bash
   # 対象のQt versionに合う1行だけを実行する
   # Qt 5.15: 既定の範囲はQT_VERSIONまで。Qt 6で消えるAPIも数えるには 0x060000 を指定する。QT_DISABLE_DEPRECATED_BEFORE は指定しない
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_CXX_FLAGS="-DQT_DEPRECATED_WARNINGS_SINCE=0x060000"   # Qt 5.15
   # Qt 6.8.3以降: 既定で全warningが出るので指定しない
   cmake -S "$SRC" -B "$BUILD"                                                                   # Qt 6.8.3以降
   # Qt 6.5.3: 既定はQT_VERSIONまでなので、6.6以降にdeprecatedにする予定のAPIも数えるには 0x070000 を指定する
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_CXX_FLAGS="-DQT_WARN_DEPRECATED_UP_TO=0x070000"            # Qt 6.5
   cmake --build "$BUILD" --parallel 2>&1 | tee "$EV/deprecation-build.log"; echo "exit=${PIPESTATUS[0]}" | tee "$EV/deprecation-build-exit.txt"
   grep -cE "is deprecated|\[-Wdeprecated-declarations\]" "$EV/deprecation-build.log"
   ```
   qmake projectは、新しいbuild directoryで`qmake "$SRC/app.pro" "DEFINES+=QT_DEPRECATED_WARNINGS_SINCE=0x060000"`とする（Qt 5.15）。MSVCの場合は`C4996`で数える。deprecated APIをerrorにして使用を禁止する（`QT_DISABLE_DEPRECATED_BEFORE`、Qt 6は`QT_DISABLE_DEPRECATED_UP_TO`）のは、件数が0になった後の別の段階で行う。
7. 移行必須の変更と任意cleanupを分ける。必須は「次の段階に進むためにbuildまたはruntimeで必要なもの」に限り、任意はそれ以外とする。rewriteは、現状の不具合または移行blockの証拠がある部分に限る。
8. 段階計画を`modernization-plan.md`に書く。順序は次を基本とし、projectの事情で変える場合は理由を`decision-log.md`に書く。
   1. compilerとC++標準の更新（Qt 6はC++17必須）。検証: full build、test。
   2. test不足領域へのsmoke test追加。検証: 新testがpass。
   3. 任意: qmake→CMake（`migration/qmake-to-cmake.md`）。Qt 6もapplicationのqmake buildを提供するので、Qt 6への移行の必須段階にはしない。規制下の製品ではbuild systemの変更がそのまま再試験の範囲になるので、行うかどうかをuserと決めて`decision-log.md`に書く。検証: install tree diff。
   4. Qt 5.15最新patch releaseへ更新し、deprecation warningを0にする（Qt 4ならQt 5.15へ先に移行）。`migration/qt-version-upgrade.md`の「Qt 5の場合」を使う。検証: 手順6の件数、test。
   5. 削除API/moduleの置き換え（`Qt5Compat`を一時的に使う場合は撤去段階を別に設ける）。検証: build、test。
   6. `QGLWidget`→`QOpenGLWidget`。検証: build、該当画面のscreenshot比較。
   7. Qt 6移行（`migration/qt5-to-qt6.md`）。graphics APIのRHI対応（`QQuickWindow::beforeRendering`での直接OpenGL呼び出し、`QQuickFramebufferObject`）はこの段階で行う。Qt 5.15のRHIはopt-in（`QSG_RHI=1`）のtech previewなので、Qt 5の段階では行わない。検証: 同Playbookの判定基準。移行先がQt 6.5以降のshared Qtでnative buildなら、qmlimportscanner、`patchelf`、`qt.conf`の手書き等の配布の手作業を、この段階でCMakeのdeploy script（`qt_generate_deploy_qml_app_script`か`qt_generate_deploy_app_script`と`install(SCRIPT)`）へ置き換える（`deployment/qt-application-deployment.md`の手順1）。検証: 同Playbookの手順2〜5。
   8. 任意cleanup。各項目を独立した変更にする。C++の古い書き方（`NULL`/`0`→`nullptr`、上書きへの`override`、`typedef`→`using`、添字loop→range-for、空のconstructor/destructor→`= default`）はclang-tidyの`modernize-*`で機械的に直せるので、件数を先に数えて段階の見積もりに使い、適用は1 checkを1つの変更にする。
      ```bash
      set -o pipefail; EV="${EVIDENCE_ROOT:?}/legacy-qt-modernization"; SRC="${SRC:?}"; BUILD="${BUILD:?}"
      cd "$SRC" && run-clang-tidy -p "$BUILD" -quiet \
        -checks='-*,modernize-use-nullptr,modernize-use-override,modernize-use-using,modernize-loop-convert,modernize-use-equals-default' \
        -header-filter='.*/(src|lib)/.*' 'src/.*\.cpp$' 2>&1 | tee "$EV/modernize-count.log"
      grep -E ': warning: ' "$EV/modernize-count.log" | sort -u | sed -E 's/.*\[(modernize-[^]]+)\].*/\1/' | sort | uniq -c | sort -rn | tee "$EV/modernize-count.txt"   # headerの指摘はincludeするTUごとに重複するのでsort -uで1件にする
      grep -E 'Error while processing|error: unknown argument' "$EV/modernize-count.log" | wc -l   # 0であること。1以上なら件数を未判定とする
      ```
      適用する段階では、`-checks`を1つに絞り`-fix`を付けて実行し、buildとtestが通ることを確かめてから次のcheckへ進む。`moc_*.cpp`、`qrc_*.cpp`、`*_autogen/`はbuild directory側にあり、`src/`のregexで除かれる。Qt 5.15で`Q_NULLPTR`、`Q_DECL_OVERRIDE`を使っている箇所は、`modernize-*`の対象にならないので`grep -rn 'Q_NULLPTR\|Q_DECL_OVERRIDE' "$SRC/src"`で別に数える。
   各段階に、検証point、rollback方法（戻すcommit範囲）、見積もりの根拠（手順2〜6の件数）を書く。
9. 各段階の完了条件を「testがpassし、前段階と同じ代表workflowが通る」と定義し、段階を飛ばさない。ある段階のtestが通らない場合はその段階を戻してuserへ報告する。
10. 計画をuserに提示し、段階の順序と着手範囲の承認を得る。

## 判定基準
- pass: `modernization-plan.md`の各段階に、検証point、rollback方法、根拠となる件数がある。
- pass: 必須と任意が分かれ、任意に分類した項目が段階の完了条件に含まれていない。
- pass: 手順1〜6の出力fileが保存され、deprecation warning件数が`QT_DISABLE_DEPRECATED_BEFORE`なしのbuildで記録されている。
- pass: 手順2のsource file数が1以上で、0件のgrepが「対象なし」と区別して記録されている。
- pass: rewrite提案があれば、不具合または移行blockの証拠が付いている。
- fail: 根拠のないrewrite提案、または複数段階を1つの変更にまとめた計画になっている。
- 未判定: buildできず件数が取れない項目がある。該当項目を「推定」と明記する。
- 人が確認する3点:
  - `modernization-plan.md`の各段階の行に、検証point、rollbackのcommit範囲、根拠の件数（手順2〜6のfile名と行数）がそろっている。
  - （PMが確認できる点）`modernization-plan.md`の段階の数と報告の段階の数が一致し、各段階に終わったと言える条件と見積もりの根拠（件数）が空欄なく書かれ、「推定」とした項目の数と確定の担当が報告にある。
  - `deprecation-build.log`を作ったcmakeの行に`QT_DISABLE_DEPRECATED_BEFORE`と`QT_DISABLE_DEPRECATED_UP_TO`が無い。

## 証拠
- `<evidence-root>/legacy-qt-modernization/`に保存する。
- `modernization-plan.md`、`verification-points.md`、`qt-version.txt`、`qt-modules-*.txt`、`qt4-remnants.txt`、`qws-remnants.txt`、`qt6-removed-api.txt`、`qt6-removed-modules.txt`、`private-api.txt`、`graphics-api.txt`、`deprecation-build.log`、`modernize-count.txt`（clang-tidyを使った場合）。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-16、Qt 6.11.2、LLVM 23.1.3と22.1.8）。
- Qt 5.15のdeprecation macro: 5.15.19 qtbase/src/corelib/global/qglobal.h:290（既定で有効）、:314-319（`QT_DEPRECATED_WARNINGS_SINCE`の既定）、:383（`QT_DEPRECATED_VERSION_X_6_0`）、:315-316,339（`QT_DISABLE_DEPRECATED_BEFORE`でcompile errorになる）。
- QWSのclassと環境変数: Qt 4.8 documentation（https://doc.qt.io/archives/qt-4.8/qt-embedded-linux.html 、https://doc.qt.io/archives/qt-4.8/qwsserver.html 、https://doc.qt.io/archives/qt-4.8/qdirectpainter.html 、https://doc.qt.io/archives/qt-4.8/qscreendriverplugin.html 、`QWS_DISPLAY`/`QWS_MOUSE_PROTO`/`QWS_KEYBOARD`は https://doc.qt.io/archives/qt-4.8/qt-embedded-envvars.html 。2026-10-14参照）。Qt 4のsourceは手元に無く、documentationで照合した。
- evdevの環境変数: 6.10.2 qtbase/src/platformsupport/input/evdevtouch/qevdevtouchmanager.cpp:26（`QT_QPA_EVDEV_TOUCHSCREEN_PARAMETERS`）、evdevmouse/qevdevmousehandler.cpp:75（`QT_QPA_EVDEV_MOUSE_PARAMETERS`）、evdevkeyboard/qevdevkeyboardmanager.cpp:25（`QT_QPA_EVDEV_KEYBOARD_PARAMETERS`）。eglfsでlibinputを外す`QT_QPA_EGLFS_NO_LIBINPUT`: 6.10.2 qtbase/src/plugins/platforms/eglfs/api/qeglfsintegration.cpp:425。
- Qt 6のqmake: 6.10.2 qtbase/qmake（applicationのqmake buildを提供）。
- clang-tidyの`modernize-use-nullptr`、`modernize-use-override`、`modernize-use-using`、`modernize-loop-convert`、`modernize-use-equals-default`は、LLVM 23.1.3とQt Creator 20.0.2同梱のclang-tidy（LLVM 22.1.8）の両方で`clang-tidy -list-checks -checks='-*,modernize-*'`の出力にある。`run-clang-tidy`の`-p`、`-quiet`、`-checks`、`-header-filter`、`-fix`、`-clang-tidy-binary`は`run-clang-tidy --help`（LLVM 23.1.3）で確認した。
- 手順8のcommandは、`NULL`、`typedef`、`override`なしの仮想関数、添字loop、空のdestructorを含む3 fileのQt 6.11.2 project（clang++ 23.1.3のcompile DB）で2026-10-16に実行した。どちらのclang-tidyでも件数は同じで、`sort -u`後に`modernize-use-nullptr` 3、`modernize-use-override` 2、`modernize-use-using` 1、`modernize-use-equals-default` 1、`modernize-loop-convert` 1だった（`sort -u`なしではheaderの指摘が2つのTUで重複し14件になる）。`-checks='-*,modernize-use-nullptr' -fix`は2 file 3行を書き換え、rebuildと実行が通り、同じcheckの再実行は0件になった。
- `QT_WARN_DEPRECATED_UP_TO`の既定0x070000: 6.10 qtbase/src/corelib/CMakeLists.txt:1628、6.8.3 同:1568、6.9.3 同:1601。6.5.3の既定`QT_VERSION`: qtbase/src/corelib/global/qtdeprecationmarkers.h:57-63、範囲外のwarning: 同:174-200。

## 終了条件
- 完了: 判定基準のpassをすべて満たし、計画がuserに提示されている。
- 中断: 現在のQt versionでbuildできず、原因究明が依頼範囲外である。
- escalation: 複数のarchitecture案に大きなtrade-offがある、またはgraphics API移行がGPU/driver依存の検証を要する場合は人へ相談する。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 3〜8時間（棚卸しと計画まで。移行の実施は含まない）、人の指示と確認 2〜6時間（段階計画と必須/任意の区別の確認）、承認待ちの暦日 1〜5日（段階の順序と着手範囲の承認）。graphics APIの使用箇所の数で棚卸しと計画の量が大きく変わる。

## 成果物
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論は、段階的に移行できるか（できる／できない／条件付き）と確度。
  2. 「この計画が証明しないこと」（buildできず「推定」とした件数、実機で未確認の描画や入力）。
  3. 「本番との環境差」（調べた環境と出荷中の機器の差）。
  4. 段階ごとの再試験の範囲（build systemを変えるか、旧来の画面表示の仕組み（QWS）の構成を変えるか）と量産・保守への影響、license条件の差（QWSからWayland compositorへ移る場合のGPL-only module、Qt 4と5.6までのLGPLv2.1からQt 6のLGPLv3への変化。判断は法務）。
  5. 段階ごとの工数の桁と暦日は`consulting/estimate-qt-work.md`で出すと書き、このPlaybookでは根拠の件数だけを渡す。
  6. risk上位3（例: 第三者libraryにQt 6版が無い、描画の仕組みの変更がGPU driverに依存する）。
  7. 段階の順序と着手範囲。判断者の役割と期限。
  8. 体制と次の報告日。
- `COMMON.md`の報告8項目。
- risk一覧（項目、件数、影響、段階）。
- `modernization-plan.md`（段階、検証point、rollback、見積もり根拠）。

## 次のPlaybook
- 段階3は`migration/qmake-to-cmake.md`へ移る。`environment.yaml`と`.pro`一覧を引き継ぐ。
- 段階4は`migration/qt-version-upgrade.md`の「Qt 5の場合」へ移る。`deprecation-build.log`を引き継ぐ。
- 段階7は`migration/qt5-to-qt6.md`へ移る。`qt6-removed-api.txt`、`qt6-removed-modules.txt`、`private-api.txt`、`graphics-api.txt`、`verification-points.md`を引き継ぐ。
- 段階2は`testing/create-test-strategy.md`へ移る。`verification-points.md`を引き継ぐ。
- Qt 6移行後のminor更新は`migration/qt-version-upgrade.md`を使う。`measurements.csv`を引き継ぐ。
- 第三者libraryが段階をblockする場合は`maintenance/upgrade-dependencies.md`へ移る。`modernization-plan.md`の該当段階を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
