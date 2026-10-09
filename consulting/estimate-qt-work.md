# Qt開発工数を見積もる

## 目的
feature名だけではなく、実コード・Qt version・target条件から説明可能なwork breakdownを作り、不確実性を分離した工数rangeを出す。

## 前提条件
- 対象repositoryのsourceとgit履歴を読める。読めない場合は、見積もりの不確実性を「高」に固定し、range幅を広げたうえでその旨を報告する。
- 対象のQt versionとtarget platformが分かる。分からない場合は仮定として明記する。
- spikeを行う場合、userと上限（時間またはstep数）を事前に合意している。合意がない場合はspikeを行わない。
- 見積もりを始める前に、見積もり作業自体の想定工数（人日）とspikeの上限をPMへ示し、承認を`decision-log.md`に書く（`COMMON.md`の「承認が必要な操作」の予算の行）。
- 工数の単位は人日に統一する。1人日の作業時間（例: 7.5時間）と稼働率（兼務、休日、review待ちを除いた割合）をuserと決めて前提に書く。決まらなければ仮置きとし、合意した人を書く。
- 数値の出所は「社内実績」（userが渡した過去の実績）か「Playbook集の経験則」かを区別して書く。金額への換算、約束に使う値、契約の要否は人が決める。
- 対象repositoryは変更しない。configureは自分が作る`build-estimate-qt-work`で行い、spikeはscratch directoryへのcloneで行う。
- 見積もりと実施の両方を求められている場合も、このPlaybookだけを実行する。実施のPlaybook（`migration/qt5-to-qt6.md`、`migration/qmake-to-cmake.md`等）は、見積もりがuserに承認された後に使う（`START-HERE.md`の「Playbook選択ルール」）。
- Qt toolのPATHは`COMMON-QT.md`の「host上のQt tool」に従って決める。Qt 5のprojectでは、Qt 5の`qmake`（distroによっては`qmake-qt5`）を使う。
- 顧客の仕様書、画面一覧、BSP資料をagentに読ませてよいかの確認記録（`COMMON.md`の「禁止」「承認が必要な操作」。確認した人の役割と日付）が`decision-log.md`にある。無い場合は、人が非機密に要約した入力（顧客名、製品のcodename、未発表hardwareの名前を一般化したもの）だけを渡し、原資料を読ませない。確認にかかる暦日を提案の計画に入れる。

## 入力
- 見積もり対象の依頼内容（feature、migration、porting、修正のいずれか）。
- 対象repositoryのpath、Qt version、target platform、release時期。
- userが持つ過去の実績（類似作業の所要時間、1 platform当たりの手動検証時間）があれば受け取る。
- 前のPlaybook（`consulting/technical-discovery.md`）から引き継ぐ`requirements.md`、`unknowns.md`、`decision-log.md`。
- Qt 5→6のmigrationでは、Yoctoで製品を作っているか、使っているlayer（meta-qt5、BSP layer）のpathとYocto release、targetの台数と入手可否。
- 製品の残り寿命（出荷終了と保守終了の時期）、規制の有無と区分（医療、車載の機能安全等）、作業できる人数、顧客側で作業する担当（QA/RA、試験、法務）。不明なら「不明」として前提に書く。
- `consulting/technical-discovery.md`の成果物にある、移行先versionの候補ごとのsupport終了日と製品寿命の比較表があればそれ。
- 見積もりの段階（概算＝repositoryやtargetを見ない、spike後、PoC後）と、前の段階の`estimate.md`があればそれ。
- 新規開発（新しいboardでのHMI開発）では、画面の一覧と数、BSP vendorが検証したQt versionとGPU driverのknown issues（vendorの資料、無ければ「未確認」）、評価boardと本番boardの有無、`consulting/feasibility-poc.md`と`embedded/bring-up-new-board.md`の結果があればそれ。
- Qt 5→6のmigrationでは、`support/legacy-qt-support.md`の要約（移行しない場合のrisk）があればそれ。

## 実行手順
1. 変数を定義し、環境と規模を記録する。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/estimate-qt-work"; mkdir -p "$EV"
   SRC=/abs/path/to/repo                      # 対象repositoryの絶対path
   BUILD=/abs/path/to/scratch/build-estimate-qt-work
   QMAKE=/abs/path/to/Qt/<現在のversion>/gcc_64/bin/qmake   # 現在のQtのqmake。Qt 6ではqmake6の場合がある
   git -C "$SRC" log -1 --format='%H %ci' > "$EV/head.txt"
   "$QMAKE" -query QT_VERSION >> "$EV/head.txt"
   ls "$SRC"/CMakeLists.txt "$SRC"/*.pro 2>/dev/null | tee "$EV/build-system.txt"   # CMakeかqmakeか。両方無ければuserに確認する
   git -C "$SRC" ls-files -z -- '*.cpp' '*.h' '*.hpp' '*.qml' '*.js' | sed -z "s|^|$SRC/|" | xargs -0 -r cat | wc -l > "$EV/total-lines.txt"
   git -C "$SRC" log --since='6 months ago' --oneline | wc -l > "$EV/commits-6m.txt"
   ls -d "$SRC"/.gitlab-ci.yml "$SRC"/.github/workflows "$SRC"/Jenkinsfile 2>/dev/null > "$EV/ci.txt"
   ```
   commit hash、Qt version、build system（`build-system.txt`）、総行数、直近6か月のcommit数、CIの有無を`environment.yaml`へ書く。
2. 依頼を作業項目に分解し、`work-breakdown.md`の表を作る。
   列は、項目、種別（実装／調査／integration／validation）、新規か既存変更か、触るfileとmodule、依存する項目、不確実性（高／中／低）、根拠とする。
   既存codeを変更する項目は、依頼に出る機能名や型名でgrepして触るfileを特定する。
   ```bash
   grep -rnE '<機能名|型名>' --include='*.cpp' --include='*.h' --include='*.qml' "$SRC" | cut -d: -f1 | sort | uniq -c | sort -rn > "$EV/grep-<項目名>.txt"
   ```
   grepが0件の項目は、新規追加か名前の推測違いかをuserに確認し、確認結果を「新規か既存変更か」の列に書く。
   新規追加と確認した項目は、触るfileの代わりに、追加先のmoduleと、似た既存fileがあればそのfileを書く。
   Qt 5からQt 6へのmigrationの見積もりでは、次の分解表を`work-breakdown.md`の雛形にする。行を削らず、該当しない行は「対象なし」と、その確認command（件数0と対象fileの存在確認）を書く。件数はstep 3で取り、単位時間はstep 5のspikeの実測時間から出す。
   | # | 項目 | 実施時のPlaybookと手順 | 件数（step 3） | 単位時間の根拠 |
   |---|---|---|---|---|
   | M0 | Qt 5.15への更新（現行がQt 5.6〜5.14の場合） | `migration/qt-version-upgrade.md`の「Qt 5の場合」のQ1〜Q8 | 現行versionと5.15の間のminor数、`.pro`/`CMakeLists.txt`の数、5.15でのbuild errorの件数（spike） | spikeで1 moduleを5.15でbuildし、errorを直した時間。`migration/qt5-to-qt6.md`は5.15を前提にするので、5.6〜5.14からの移行ではこの行を「対象なし」にしない |
   | M1 | qmake→CMake（任意。userがQt 6への移行と別に選んだ場合だけ） | `migration/qmake-to-cmake.md`のstep 1〜8（cross compileならstep 9も） | `.pro`/`.pri`の数、`SUBDIRS`の数、`QMAKE_EXTRA_COMPILERS`等の独自処理の行数 | spikeで1 subproject（1 module）を移し、install treeの比較まで行った時間。Qt 6もapplicationのqmake buildを提供する（6.10.2の`qtbase/qmake`）。規制下の製品ではbuild systemの変更が再試験の範囲を広げるので、選ばない場合は「対象外（qmake維持）」と書き、選ぶかどうかの判断を`decision-log.md`に書く |
   | M2 | Qt 6のCMake書式とQt policy | `migration/qt5-to-qt6.md`のstep 3〜4 | `CMakeLists.txt`の数、`qt_add_qml_module`未使用のQML module数 | spikeのM1と同じ1 module |
   | M3 | deprecation解消（Qt 5のまま） | 同 step 2 | M0の後に、Qt 5.15で`QT_DEPRECATED_WARNINGS_SINCE=0x060000`を付けたbuildのdeprecation warning件数。5.6〜5.13の`qglobal.h`にはこのmacroが無い（根拠節）ので、現行が5.13以前ならM0のspikeの後に5.15で数え、それまでは件数を「未確定」とする | spikeで1 moduleのwarningを直した時間 ÷ 直した件数 |
   | M4 | 削除API、Core5Compat | 同 step 5 | `qt6-removed-api.txt`の行数と、そのうちCore5Compatで一時的に通せる4 class（`core5compat-count.txt`） | spikeの1 module |
   | M5 | QML import | 同 step 6 | `qt6-removed-modules.txt`の行数、QML file数 | spikeで1画面を移した時間 |
   | M6 | Qt Quick RHI | 同 step 7 | `gpu.txt`の行数（OpenGL直接呼び出し、`QSG_RHI_BACKEND`の設定箇所） | 1件ごとに調査を要するので、spikeで1件を調べた時間。調べられなければ不確実性「高」 |
   | M7 | Qt Multimedia | 同 step 8 | `multimedia.txt`の行数 | spikeの1画面にMultimediaがあればその時間、無ければ仮定と明記 |
   | M8 | high-DPIとfont | 同 step 9 | `highdpi.txt`の行数、比較する画面数 | 1画面のscreenshot比較の時間 |
   | M9 | 性能gate（runtime regression） | 同 step 11 | 画面数、代表scenario数。startupとframe timeはQt 5/Qt 6で各30 run以上（実施側は差が大きければ1段目の10 runで判定するが、見積もりは上限として30 runで見積もる） | 1回の測定時間 × run数 × 2（Qt 5/Qt 6）× target数 |
   | M10 | test整備 | 同 前提条件（testが無ければ`testing/create-test-strategy.md`） | test数（CMakeは`ctest-list.txt`、qmakeは`qmake-testcases.txt`）と、testの無いcritical機能の数 | test 1本を書いた時間（userの実績、無ければ仮定と明記） |
   | M11 | Yocto layer（meta-qt5→meta-qt6） | `environment/setup-yocto-qt.md`、`embedded/yocto-qt-integration.md` | Qtを使うrecipeの数（`yocto-qt-recipes.txt`）、`.bbappend`の数、meta-qt6の対象branchの`LAYERSERIES_COMPAT`にBSPのYocto releaseが含まれるか | recipe 1本を移した時間。`LAYERSERIES_COMPAT`が合わなければBSPのYocto更新が別項目になり、不確実性「高」 |
   | M12 | target検証 | `embedded/bring-up-new-board.md`のStage 6〜8、`deployment/release-readiness.md` | targetの種類数 × 画面数 | 1画面の手動確認時間（userの実績、無ければ仮定と明記） |
   | M13 | 規制対応・process評価（規制下の製品、または顧客がAutomotive SPICE等のprocess評価を要求する場合） | `deployment/release-readiness.md`のregulatoryのevidence。範囲は顧客のQA/RA担当と決める | SOUPとして再評価するcomponent（Qt module、第三者library）の数、V&Vを再実施するtest caseの数、更新する文書（設計書、risk分析、traceability、SOUP一覧）の数、process評価の証跡（作業成果物のreview記録、構成管理の記録、agentの作業の記録）の数、顧客側の作業（審査、承認、試験の立会い、評価の受審） | 顧客の過去の実績。無ければ仮定と明記し不確実性「高」にする。Playbook集の経験則では、規制下の製品のQt移行ではこの行が開発工数と同等以上になる。agentは規制の解釈をしない。工数の行と確認先（顧客のQA/RA担当）は、規制の有無が不明でも空にしない |

   新しいboardでの新規HMI開発の見積もりでは、次の分解表を`work-breakdown.md`の雛形にする（M0〜M13の表とは別に使う）。M表と同じく行を削らず、該当しない行は「対象なし」と理由を書く。repositoryが無い段階では件数をuserの仕様書と画面一覧から取り、単位時間は社内実績、無ければ仮定と明記して不確実性「高」にする。
   | # | 項目 | 実施時のPlaybook | 件数 | 単位時間の根拠 |
   |---|---|---|---|---|
   | N0 | board立ち上げ（表示、入力、GPU、Qtの最小画面） | `embedded/bring-up-new-board.md`のStage 1〜8 | target boardの種類数 | 評価boardでのbring-upの実績。未実施なら不確実性「高」 |
   | N1 | BSP・GPU driverのrisk（vendorが検証したQt versionと製品のQt versionの差、GPU driverのknown issues） | `embedded/gpu-driver-investigation.md`、`consulting/technical-discovery.md` | 差のある項目とknown issuesの件数 | vendorの資料。資料が無ければ「未確認」とし不確実性「高」。vendorの回答待ちは外部待ちとしてstep 7に書く |
   | N2 | Qtのbuildと製品image（Yocto、meta-qt6とBSP layer） | `environment/setup-yocto-qt.md`、`embedded/yocto-qt-integration.md` | layer数、Qt module数 | image 1回のbuildと起動確認の時間 |
   | N3 | 画面の実装 | `design/figma-to-qml.md`、`design/hmi-concept-prototype.md` | 画面数を「単純／標準／複雑」に分けた数 | 種類ごとの1画面の時間（社内実績、またはPoCで作った1画面の実測） |
   | N4 | 共通部品とC++側の処理（model、設定、通信） | `architecture/review-qml-cpp-boundary.md` | 部品数、backendのclass数 | 社内実績か仮定 |
   | N5 | hardware連携（serial、CAN、GPIO、camera） | `embedded/gstreamer-qt-debugging.md`（cameraの場合） | device数 | 1 deviceの接続と確認の時間 |
   | N6 | 性能確認（起動時間、画面の滑らかさ、memory） | `performance/startup-performance.md`、`performance/rendering-performance.md`、`performance/memory-performance.md` | 目標値の数 × 代表scenario数 | 1回の測定時間 × run数 |
   | N7 | test整備 | `testing/create-test-strategy.md` | test対象の機能数 | test 1本の時間 |
   | N8 | 量産image（read-only rootfs、更新機構、起動時の自動起動、license表示） | `embedded/yocto-app-integration-ota.md`、`deployment/release-readiness.md` | 対象の項目数 | 社内実績か仮定 |
   | N9 | target検証 | `deployment/release-readiness.md` | target boardの種類数 × 画面数 | 1画面の手動確認時間 |
   | N10 | 規制対応・process評価（規制下の製品、または顧客がAutomotive SPICE等を要求する場合） | M13と同じ | M13と同じ（process評価の証跡を含む） | M13と同じ |

3. riskを種類別に分離し、各項目に付ける。
   ```bash
   set -o pipefail
   # migration: 削除API/moduleの共通list（4本のPlaybookで同一。migration/qt5-to-qt6.md、migration/legacy-qt-modernization.md、maintenance/triage-qt-technical-debt.mdと同じ）
   QT6_REMOVED_API='QRegExp|QLinkedList|QStringRef|QTextCodec|QDesktopWidget|QGLWidget|QGLFormat|QGLContext|qrand\(|qsrand\(|QTime::elapsed'
   QT6_REMOVED_MODULES='import QtQuick\.Controls 1|import QtQuick 1\.|import QtQuick\.Controls\.Styles|import QtGraphicalEffects|QtXmlPatterns|QtScript|QtWebKit'
   grep -rnE "$QT6_REMOVED_API" --include=*.cpp --include=*.h "$SRC" > "$EV/qt6-removed-api.txt"
   grep -rnE "$QT6_REMOVED_MODULES" --include=*.qml --include=*.js --include=*.pro --include=*.pri --include=CMakeLists.txt --include=*.cpp "$SRC" > "$EV/qt6-removed-modules.txt"
   grep -cE '\b(QRegExp|QStringRef|QTextCodec|QLinkedList)\b' "$EV/qt6-removed-api.txt" > "$EV/core5compat-count.txt"   # Core5Compatで一時的に通せる分
   find "$SRC" \( -name '*.cpp' -o -name '*.h' -o -name '*.qml' \) | wc -l   # 0なら対象なし。上のgrepの0件をpassにしない
   # migration: Multimediaとhigh-DPI
   grep -rnE 'QMediaPlayer|QMediaPlaylist|QCamera|QAudioOutput|QVideoWidget|import QtMultimedia' --include=*.cpp --include=*.h --include=*.qml "$SRC" > "$EV/multimedia.txt"
   grep -rnE 'AA_EnableHighDpiScaling|AA_UseHighDpiPixmaps|devicePixelRatio|QT_SCALE_FACTOR|QT_AUTO_SCREEN_SCALE_FACTOR' --include=*.cpp --include=*.h --include=*.qml --include=*.sh --include=*.service "$SRC" > "$EV/highdpi.txt"
   # migration: Yocto（layerのpathはuserから受け取る。無ければこの3行を省き、M11を「対象なし」か「未確認」にする）
   grep -rlE 'inherit .*(qmake5|cmake_qt5|qt6-cmake|qt6-qmake)' <製品layerのpath> | tee "$EV/yocto-qt-recipes.txt" | wc -l
   find <製品layerのpath> -name '*.bbappend' | wc -l
   grep LAYERSERIES_COMPAT <meta-qt6の対象branchのpath>/conf/layer.conf <BSP layerのpath>/conf/layer.conf | tee "$EV/layerseries.txt"
   # platform分岐
   grep -rnE 'Q_OS_|#ifdef (WIN32|__linux__|__APPLE__)' --include='*.cpp' --include='*.h' "$SRC" | wc -l > "$EV/platform-branches.txt"
   # GPU: source内のOpenGL直接呼び出しと、起動scriptやrecipeで設定するQSG_RHI_BACKEND
   grep -rnE 'QOpenGL|QSG_RHI_BACKEND' --include='*.cpp' --include='*.h' --include='*.sh' --include='*.service' --include='*.conf' --include='*.bb' --include='*.bbappend' --include='*.env' "$SRC" > "$EV/gpu.txt"
   # hardware
   grep -rnE 'QSerialPort|QCanBus|ioctl\(|"/dev/' --include='*.cpp' "$SRC" | wc -l > "$EV/hardware-count.txt"
   # third-party
   git -C "$SRC" submodule status > "$EV/submodules.txt"
   find "$SRC" -name 'conanfile.*' -o -name 'vcpkg.json' > "$EV/package-managers.txt"
   # test（CMakeの場合）: configure後に実行でき、buildは不要。--test-dirはCMake 3.20以降
   cmake -S "$SRC" -B "$BUILD" > "$EV/configure.log" 2>&1; echo "exit=$?" > "$EV/configure.exit"
   ctest --test-dir "$BUILD" -N > "$EV/ctest-list.txt" 2>&1; tail -1 "$EV/ctest-list.txt"
   # test（qmakeの場合）: configureはqmake、test一覧は make check の対象（CONFIG += testcase のproject）
   mkdir -p "$BUILD" && (cd "$BUILD" && "$QMAKE" "$SRC/<top>.pro") > "$EV/configure.log" 2>&1; echo "exit=$?" > "$EV/configure.exit"
   grep -rlE 'CONFIG\s*\+?=.*\btestcase\b' --include=*.pro "$SRC" | tee "$EV/qmake-testcases.txt" | wc -l
   ```
   - migration: 現行のQt versionが5.15より前なら、M0の件数（5.15との間のminor数、build system file数）を書き、M3の件数は「M0の後に5.15で数える」とする。
   - migration: Qt 5.15からQt 6へ跨ぐ場合、`qt6-removed-api.txt`（うちCore5Compatで一時的に通せる分が`core5compat-count.txt`）、`qt6-removed-modules.txt`、`multimedia.txt`、`highdpi.txt`、`gpu.txt`、`yocto-qt-recipes.txt`、`layerseries.txt`の件数を、step 2の分解表M1〜M12の「件数」列に書く。`qt_add_qml_module`未使用のQML module数も数える。
   - platform: platform分岐数を、target毎の検証回数に反映する。
   - GPU: `QSG_RHI_BACKEND`は環境変数なので、`gpu.txt`の起動script、systemd unit、Yocto recipeでの設定も確認する。Qt 5.15では`QSG_RHI=1`のときだけ有効である。
   - hardware: target依存箇所の数を記録し、targetの入手可否をuserに確認する。
   - third-party: external dependencyとversion固定の有無を記録する。
   - build: CMake/qmakeの別、`compile_commands.json`の生成可否、cross compileの有無を記録する。
   - test: `ctest-list.txt`が`Total Tests: 0`、`qmake-testcases.txt`が0件、またはconfigureできない場合は、validation項目に手動検証の工数を入れ、M10（test整備）を不確実性「高」にする。
   - deployment: deployment scriptやpackaging定義（`windeployqt`、`macdeployqt`、Yocto recipe、installer）の有無を記録する。
   - upstream: Qt本体のbug fixやpatchが必要になりうる項目を記録し、該当するQt bug trackerのissue番号を`evidence.md`に書く。
4. 項目ごとに3点見積もりを行う。
   楽観値、最頻値、悲観値を人日で書き、根拠（類似fileの行数、過去のcommit、社内実績、Playbook集の経験則）と出所の区別を添える。
   migrationの項目（M0〜M13）は、最頻値を「spikeで測った1単位の実測時間 × step 3の件数」で出し、楽観値と悲観値はspikeで最も速かった単位と最も遅かった単位の時間で同じ式に入れる。spikeを行っていない項目は、単位時間を仮定と明記して不確実性「高」にする。過去の実績が無いことを理由に、根拠の無い数字を置かない。
   不確実性「高」が1件でもある場合、合計を単一の数値で書かず、rangeで書く。
5. 最も不確かな1項目をspikeで潰し、その結果で見積もり全体を作り直す。見積もりが外れる原因は、件数の多い項目より、1件で数週間かかる不確かな項目（OpenGLの直接呼び出し、第三者library、BSPとYocto releaseの不一致、規制対応）にある（Playbook集の経験則）。
   - step 4の不確実性「高」の項目を、（悲観値 − 最頻値）の大きい順に並べ、`spike-order.md`に項目、差、理由を書く。
   - 先頭の1項目を最初のspikeの対象にする。M6（Qt Quick RHI）なら`gpu.txt`の1件を調べる、M11（Yocto）なら`layerseries.txt`の不一致を対象のYocto releaseでbuildしてみる、第三者libraryならQt 6でbuildしてみる、M13（規制対応）なら技術作業ではなく、顧客のQA/RA担当とV&Vの再実施範囲とSOUP再評価の範囲を決める打合せの議事を根拠にする。M13の打合せはuserが行い、agentは論点（変更範囲、再試験の候補、文書の一覧）を作る。
   - spikeの結果で、step 2の分解（項目の追加・削除、依存）、step 3の件数、step 4の3点見積もりを作り直し、作り直す前と後を`spike-<項目名>.md`に残す。作り直した後に、`spike-order.md`を並べ直す。
   - その後に、残りの項目を件数 × 単位時間で積む。Qt 5→6のmigrationの「1 moduleと1画面」のspike（下の(2)）は、2番目以降の候補にする。2番目以降のspikeは、その項目の悲観値が楽観値の2倍以上あり、短い検証で縮められる見込みがある場合に限る。
   spikeの前に、userと上限（例: 2時間、または20 command）を合意し、`decision-log.md`に書く。
   spikeは対象repositoryを変更せず、scratch directoryへcloneして行う。
   ```bash
   SPIKE=/abs/path/to/scratch/spike-<項目名>
   git clone "$SRC" "$SPIKE"
   # CMakeの場合
   cmake -S "$SPIKE" -B "$SPIKE-build" > "$EV/spike-<項目名>-configure.log" 2>&1
   cmake --build "$SPIKE-build" > "$EV/spike-<項目名>-build.log" 2>&1; echo "exit=$?" > "$EV/spike-<項目名>-build.exit"
   # qmakeの場合
   mkdir -p "$SPIKE-build" && (cd "$SPIKE-build" && "$QMAKE" "$SPIKE/<top>.pro" && make -j"$(nproc)") > "$EV/spike-<項目名>-build.log" 2>&1; echo "exit=$?" > "$EV/spike-<項目名>-build.exit"
   ```
   Qt 5→6のmigrationでは、技術のspikeを次に限る。(0) 現行が5.6〜5.14なら、1 moduleをscratchのcloneでQt 5.15へ上げ（M0）、5.15で`QT_DEPRECATED_WARNINGS_SINCE=0x060000`を付けてM3の件数を取る。(1) `migration/qt5-to-qt6.md`のstep 1〜2（棚卸しとdeprecation件数）だけをscratchのcloneで行い、M3〜M5の件数を確定する。(2) 1 module（M2、M4。M1を選んだ場合はM1も）と1画面（M5、M7、M8）をscratchのcloneでQt 6へ移し、開始と終了の時刻を`spike-<項目名>.md`に書いて単位時間にする。どれも見積もりの根拠を作るためのもので、移行の実施ではない。step 3以降の移行と、対象repositoryへの反映は、見積もりの承認後に`migration/qt5-to-qt6.md`で行う。
   上限に達したら、結果が出ていなくても止め、「検証できた／できなかった」と使った時間を`spike-<項目名>.md`に書く。
   spikeで書いたcodeは見積もりの根拠であり、成果物のcodeではない。userが求めない限り提示しない。
6. 実装、調査、integration、validation、管理・文書・顧客対応、contingencyを分けて集計する。
   contingency（予備の工数）は、項目ごとの（悲観値 − 最頻値）に、不確実性「高」なら1.0、「中」なら0.5、「低」なら0を掛けた値の合計とする。係数は経験則による仮置きで、userと合意して`decision-log.md`に書く。社内実績で係数を変える場合は、理由と実績の出所を書く。
   合計は3つの値に分ける。計画値＝最頻値の合計＋contingency、上限＝悲観値の合計、下限＝楽観値の合計（参考）。contingencyが計画値の何%かを計算する。どの値を予算や納期の約束に使うかはPMが決め、agentは推奨しない。契約形態（請負・準委任）で何を約束に使うかは法務と営業が判断する（`COMMON-ORG.md`の「契約形態と納品物」）。
   pilot（`process/ai-assisted-qt-development.md`）の結果が出て本格導入が決まるまで、単位時間と計画値にagentによる工数削減を織り込まない。
   validationは、target platform数 × Qt version数 × 1組合せ当たりの検証時間とする。1組合せ当たりの検証時間は、自動testの実行時間（`ctest`の実測、無ければ0）と手動確認の時間（userの実績、無ければ仮定として明記）の和とする。
   「管理・文書・顧客対応」を別の行にする。定例と報告（回数 × 1回の時間）、顧客reviewの往復（回数 × 1回の時間）、文書の作成と更新（文書数 × 1文書の時間）、教育（人数 × 時間）を積む。回数と時間はuserの実績を使い、無ければ仮定と明記する。開発工数への一律の割合で置く場合は、割合が経験則による仮置きであることと、userと合意した値を`decision-log.md`に書く。
7. 暦日を見積もる。工数と暦日を分ける。
   - `work-breakdown.md`の「依存する項目」の列から、並行できる項目と、前の項目の完了を待つ項目を分け、critical path（最も長い依存の列）を`calendar.md`に書く。
   - 外部待ち（targetの入手、BSP vendorやSoC vendorの回答、Support Centerの回答、顧客review、顧客側の試験や審査、規制当局の手続き）を項目ごとに書き、期間はuserか顧客に確認する。確認できない期間は「未確定」とする。
   - 外部待ちのうち、契約に応答期限がある相手（Support Center、vendor）は期限を書き、無ければ「未確定（確定に必要な作業、担当、確定予定日）」とする。
   - 暦日は、critical path上の工数を作業人数と稼働率で割った値に、外部待ちを足して出す。人数、1人日の時間、稼働率は前提として書く。計画値と上限の両方で暦日を出す。
   - 主要な節目（例: 見積もり承認、spike完了、board立ち上げ完了、M0完了、target検証開始、release判定）の予定日を、開始日をuserから受け取って`calendar.md`の表（節目、予定日、前提、判断者）にする。開始日が未定なら「開始から何週目」で書く。
8. 移行先versionのsupport終了日と製品寿命を比べる。`consulting/technical-discovery.md`の比較表を引き継ぎ、無ければ候補ごとに、The Qt Companyの商用supportの終了日（出典URLと参照日）、OSS版のpatch releaseが通常tagで出る期間（`git ls-remote --tags https://code.qt.io/qt/qtbase.git`で通常tagの最後と`-lts-lgpl` tagの有無。`GLOSSARY.md`の「LTS」）、製品の保守終了の時期を`support-vs-lifetime.md`の表にする。商用supportの期間は`GLOSSARY.md`の「LTS」と「Support Center」の現行値（商用LTSはQt 6.8以降5年、6.5までは3年、LTSでないminorは12か月）を使い、表には少なくともQt 5.15（subscription保有者の標準supportは2025-05-26に終了）、Qt 6.5（2026-04-03に終了）、Qt 6.8（2029年10月まで）の例を候補と並べる。終了日は値を写さず、実行時にmaintenance periods page（https://www.qt.io/development/qt-framework/maintenance-periods ）で取り直し、参照日を書く。製品の保守終了がsupport終了より後なら、次の移行の時期か延長契約（Extended Support、ESM、PSM）の要否を前提と未確認事項に書く。agentは契約の要否を決めない。
9. license費用の有無を、確認事項として列挙する。金額と要否の判断は人が行う。商用license（Qtを使う人ごとのdeveloper license。developer、UI designer、test automation engineerを含み、OSS版との混在は認められていない（`GLOSSARY.md`の「OSSから商用への切り替え」）。組込み機器の台数に応じたdistribution license）、Extended Support、ESM、PSMの契約、商用のみのtoolやmodule（例は`GLOSSARY.md`の「商用のみのtool・module」）の利用の有無、現行と移行先のlicense条件の差（例: Qt 5.6のqtbaseはLGPLv2.1を含み、Qt 6はLGPL-3.0-only）を書き、法務への技術的な材料は`consulting/license-technical-facts.md`で作ると書く。
10. 前提、除外事項、顧客側の作業を書く。
   見積もりが依存する仮定（Qt version固定、targetの入手、third-partyの更新なし、作業人数、稼働率、BSP vendorの検証済みQt version）を、前提、崩れた場合に変動する項目、崩れた場合の増分（人日と暦日のrange）、確かめる方法と時期、の列の表にする。増分は変動する項目の（悲観値 − 最頻値）から出し、出せなければ「未見積もり」とする。
   「除外事項」に、見積もりに含めないもの（例: 新機能の追加、UIのredesign、qmake→CMake（M1を選ばない場合）、BSPの更新、量産工程の変更、license費用）を書く。
   「顧客側の作業と前提」に、顧客が行う作業（targetと試験環境の提供、仕様の確認、V&Vの実施や立会い、規制関係の文書の承認、license契約）と、その期限を書く。
   追加調査が必要な項目は、調査方法と見込み時間を書く。
11. `estimate.md`にまとめる。
   先頭に「見積もりの段階」の節を置く。段階（概算／spike後／PoC後）、次の段階へ進むと幅がどう縮むか（縮む項目と、縮めるための作業、その工数と暦日）、調査費（spike、PoC、bring-up）と実施費を分けて契約・予算化する案と分けない案を書く。どちらを採るかはPMが決める。
   続けて「rangeの意味」を顧客向けの1文で書く（例: 「下限は＿＿が順調に進んだ場合、上限は＿＿が起きた場合の値です」）。＿＿には不確実性「高」の上位項目を平易な言葉で入れる。
   表は、項目、種別、楽観／最頻／悲観（人日）、不確実性、risk種別、根拠、根拠の出所（社内実績／Playbook集の経験則／仮定）の列とする。
   集計表の行は、実装、調査、integration、validation、管理・文書・顧客対応、contingency、計画値（最頻値の合計＋contingency）、上限（悲観値の合計）、下限（楽観値の合計、参考）とし、contingencyとvalidationの算定式と代入した値、contingencyの割合を書く。集計表の直後に「計画値を超える見込みは何で生じるか」として、（悲観値 − 最頻値）の大きい不確実性「高」の項目を上位3つまで書く。
   集計表の後に、次の節を置く。「暦日の見積もり（並行可能な項目、外部待ち、節目の予定日）」（`calendar.md`の要約）、「license費用の有無（判断は人）」（step 9）、「移行先versionのsupport終了日と製品寿命」（step 8）、「前提と、崩れた場合の増分」（step 10）、「除外事項」、「顧客側の作業と前提」、「最初のspikeの結果と作り直した点」（`spike-order.md`と`spike-<項目名>.md`の要約）。
12. PMが予算化と判断に使う節を`estimate.md`に足す。金額、約束に使う値、契約の要否は書かず、人が埋める欄を空けておく。
   - 「金額への換算表」: 金額への換算は社内単価で人が行うと書いたうえで、行を内部工数（計画値と上限の人日、人月）、agent出力のreview工数（`review_minutes`の社内実績、無ければ仮定と明記）、導入時の初期費用（instruction fileの整備、教育、pilot。案件に按分する場合はその按分の根拠）と外部費用（商用license、Extended Support、ESM、PSM、target、計測機材、外注、agentの利用料）にし、列を「要／不要／未確定」、根拠（step 9等）、見積もり依頼先（The Qt Company（Contact Sales https://www.qt.io/contact-us 、既存顧客はaccount manager）、SoC・BSP vendor、機材の販売元、外注先、社内の情報システム担当）、金額（人が記入）にする。Extended SupportとESMの行には、`GLOSSARY.md`の「Support Center」にある条件（ESMはsecurity patchのみで3年、各開発者にactiveなDeveloper Licenseが要る、第三者libraryは対象外、対象は5.15と6.5。Extended Supportはproject別で1 ticket最大5時間。PSMもある）を前提として書き、Developer Licenseの要否も同じ表の行にする。
   - 「移行しない場合のrisk」（Qt version更新とmigrationの見積もりの場合）: `support/legacy-qt-support.md`の要約（support終了日、未対応の脆弱性の件数、選択肢の比較）を引き継ぐ。無ければ「未作成」と書き、`support/legacy-qt-support.md`の実行を次の作業に挙げる。
   - 「商用licenseにした場合に技術的に変わること」: 各項目に出典を付けて列挙する。Support Centerへ問い合わせられる（`GLOSSARY.md`の「Support Center」）。LTSのstrict期間とvery strict期間の修正は商用releaseにだけ入る（QUIP 16、`GLOSSARY.md`の「LTS」）。「Qt本体のbug」と判定する条件の1つが同じLTS系列の最新patch release（商用を含む）での再現である（`debugging/investigate-qt-framework-bug.md`の入口条件4）。GPL-onlyのmoduleに商用の選択肢がある（`GLOSSARY.md`の「GPL-onlyのmodule」、根拠節）。商用のみのtoolやmoduleを使える（step 9）。static linkと機器のlock（tivoization）が許され、改変を含むsourceが提供される（`GLOSSARY.md`の「OSSから商用への切り替え」）。qmlsc（Qt Quick Compiler Extensions）を使えるので、起動時間やbinding性能が変わりうる（`GLOSSARY.md`の「商用のみのtool・module」。差は測るまで「未測定」）。逆に変わらないことと制約も同じ節に書く: 商用でもFFmpegやChromium等の第三者LGPL componentの義務は残る。License Agreement 4.4以降では、subscriptionが切れた後も配布は続けられるが、変更（bug fix、security update）は加えられない（同、Agreementのversionは Qt Account（https://account.qt.io/ ）で確認）。費用対効果と要否の判断は人が行う。
   - 「再見積もりのきっかけと、実績対計画の報告」: 再見積もりするのは、spikeかPoCの結果が出たとき、前提の表の前提が崩れたとき、節目の時点で実績が計画値の一定割合（例: 20%。経験則による仮置き。PMと合意）を超えたとき、とする。報告は節目ごとに、項目、計画値、実績、差、差の理由、残りの見込み、の表で行う。

## 判定基準
- pass: `work-breakdown.md`の全項目に種別、新規か既存変更か、不確実性、根拠があり、`estimate.md`にrange、前提、contingencyとvalidationの算定式と代入値がある。
- pass: 不確実性「高」の項目があれば、`spike-order.md`があり、最初のspikeの対象が（悲観値 − 最頻値）が最大の項目で、spike前後の見積もりと作り直した点が`spike-<項目名>.md`にある。最初のspikeを行わなかった場合は理由（上限の合意が無い等）が`decision-log.md`にある。
- pass: spikeを行った場合は、上限の合意と使用時間が`decision-log.md`に記録されている。
- pass: Qt 5→6のmigrationでは、`work-breakdown.md`にM0〜M13の全行があり、各行に件数（または「対象なし」「対象外（qmake維持）」とその確認command）と、単位時間の根拠（spikeの実測か、仮定と明記したもの）がある。現行が5.13以前なら、M3の件数が5.15で数えたものか「未確定」である。
- pass: `estimate.md`に、管理・文書・顧客対応の行、暦日の見積もり、license費用の有無、移行先versionのsupport終了日と製品寿命、除外事項、顧客側の作業と前提の節がある。
- pass: `estimate.md`の先頭に見積もりの段階とrangeの意味の1文があり、集計表に計画値と上限が別の行で、contingencyの割合と係数の出所（経験則による仮置き、合意した人）が書かれている。
- pass: `estimate.md`に、前提ごとの崩れた場合の増分、金額への換算表（agent出力のreview工数と導入時の初期費用の行、外部費用の要／不要／未確定と見積もり依頼先）、再見積もりのきっかけ、商用licenseにした場合に技術的に変わること（出典付き）があり、Qt version更新とmigrationでは移行しない場合のriskの節（または「未作成」）がある。`calendar.md`に節目の予定日がある。
- pass: 新規開発の見積もりでは、`work-breakdown.md`にN0〜N10の全行があり、N1にBSP vendorが検証したQt versionとGPU driverのknown issuesの確認結果（または「未確認」）がある。
- fail: 依頼内容を作業項目に分解できない、または既存変更の項目のうち触るfileを1つも特定できない項目が半数を超える。新規追加と確認した項目はこの数に含めない。
- 未判定: repositoryを読めない場合は、依頼文だけからの見積もりであることを明記し、不確実性を「高」とする。
- 人が確認する3点:
  - （PMが確認できる点）`estimate.md`の集計表で、内訳の和が計画値と一致し、上限が計画値以上で、暦日が「計画値 ÷ 人数 ÷ 稼働率」より短くないか。除外事項、顧客側の作業、外部費用の欄が空でなく、仮置きの値に合意した人の名前があるか。
  - `spike-order.md`の先頭の項目が最初のspikeの対象で、`estimate.md`の最頻値が「単位時間 × 件数」で再計算でき、件数が元のfile（例: `qt6-removed-api.txt`）の行数と一致し、単位時間が`spike-<項目名>.md`の開始・終了時刻か、仮定と明記した値か。
  - migrationでは、M0、M10、M11、M12、M13の行が「対象なし」になっていれば、その確認commandと結果が書かれ、M13の確認先（顧客のQA/RA担当）が空でないか。`estimate.md`の暦日に外部待ちが別に書かれているか。

## 証拠
- `<evidence-root>/estimate-qt-work/work-breakdown.md`: 作業項目一覧。
- `<evidence-root>/estimate-qt-work/estimate.md`: 見積もりの段階、3点見積もりと集計（計画値、上限）、前提ごとの増分、金額への換算表、移行しない場合のrisk、商用licenseにした場合に技術的に変わること、再見積もりのきっかけ。
- `<evidence-root>/estimate-qt-work/spike-order.md`: 不確実性「高」の項目の（悲観値 − 最頻値）の順と、spikeの対象。
- `<evidence-root>/estimate-qt-work/spike-<項目名>.md`: spikeごとの結果、使用時間、spike前後の見積もりと作り直した点。
- `<evidence-root>/estimate-qt-work/calendar.md`: 並行できる項目、critical path、外部待ち、稼働率、計画値と上限での暦日、節目の予定日。
- `<evidence-root>/estimate-qt-work/support-vs-lifetime.md`: 移行先versionの候補ごとのsupport終了日と製品寿命（technical-discoveryから引き継いだ場合はその参照）。
- `<evidence-root>/estimate-qt-work/`配下の集計出力（`build-system.txt`、`qt6-removed-api.txt`、`qt6-removed-modules.txt`、`core5compat-count.txt`、`multimedia.txt`、`highdpi.txt`、`gpu.txt`、`yocto-qt-recipes.txt`、`layerseries.txt`、`ctest-list.txt`または`qmake-testcases.txt`等）。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。`measurements.csv`はspikeで測定した場合のみ。

### 根拠（source位置）
- 検証状況: source照合済み。
- Qt 5.15の`QSG_RHI_BACKEND`: 5.15.19 `qtdeclarative/src/quick/scenegraph/qsgrhisupport.cpp:147-148`。
- `QT_DEPRECATED_WARNINGS_SINCE`: qtbaseの`src/corelib/global/qglobal.h`に、`v5.6.3`、`v5.9.9`、`v5.12.12`、`v5.13.2`では0件、`v5.14.2`と`v5.15.2`では定義がある（https://code.qt.io/cgit/qt/qtbase.git/plain/src/corelib/global/qglobal.h?h=<tag> 、2026-10-14確認）。5.6.3は`QT_DEPRECATED_WARNINGS`（`:221`）と`QT_DISABLE_DEPRECATED_BEFORE`（`:241-242`）だけを持つ。
- Qt 6のapplication向けqmake: 6.10.2のSrcに`qtbase/qmake`がある。
- Qt 5.6のqtbaseのlicense: `v5.6.3`のqtbaseに`LICENSE.LGPLv21`がある。6.10.2のqtbaseのsource fileは`LicenseRef-Qt-Commercial OR LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`（例: `qtbase/src/corelib/io/qurl.cpp:1-3`）。詳細は`consulting/license-technical-facts.md`。
- GPL-onlyのmoduleの商用の選択肢: 6.10.2の`qtvirtualkeyboard/src/virtualkeyboard/qvirtualkeyboardinputcontext.cpp:2`が`LicenseRef-Qt-Commercial OR GPL-3.0-only`。
- 商用licenseにした場合に技術的に変わることの出典: LTSのstrict期間はQUIP 16（https://code.qt.io/cgit/meta/quips.git/plain/quip-0016-branch-policy.rst 、2026-10-14参照）。商用LTSの保守期間はmaintenance periods page（`GLOSSARY.md`の「LTS」）。static link、tivoization、第三者LGPLの義務、subscription後の扱いは公開FAQ（`GLOSSARY.md`の「OSSから商用への切り替え」）。qmlscは`GLOSSARY.md`の「商用のみのtool・module」。Qt 5.15とQt 6.5の標準supportの終了とES/ESMは`GLOSSARY.md`の「Support Center」。商用releaseだけに入ったfixの実例は`support/backport-qt-fix.md`の根拠節。
- Core5Compatへ移動したclass: 6.10 `qt5compat/src/core5`。`qrand`のdeprecation: 5.15 `qglobal.h:1285`。
- Yoctoのclass名: meta-qt5は`qmake5.bbclass`、`cmake_qt5.bbclass`（https://github.com/meta-qt5/meta-qt5 masterの`classes/`）、meta-qt6は`qt6-cmake.bbclass`、`qt6-qmake.bbclass`（https://code.qt.io/cgit/yocto/meta-qt6.git/tree/classes?h=6.8 ）。meta-qt6の6.5 branchの`LAYERSERIES_COMPAT_qt6-layer`は`dunfell`から`scarthgap`まで（同`conf/layer.conf?h=6.5`）。いずれも2026-10-14参照。branchごとに異なるので、実行時に対象branchのfileで確認する。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: spikeが合意した上限に達した。spikeに必要なtarget環境にアクセスできない。
- escalation: 複数のarchitecture案で見積もりが2倍以上異なる場合。licenseの解釈（商用Qt module、GPL moduleの使用、license条件の変化）が見積もりに影響する場合は、`consulting/license-technical-facts.md`で材料を作って法務へ回す。規制対応（M13）の範囲が顧客のQA/RA担当と決まらない場合。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 半日〜1日、人の指示と確認 1〜2人日（WBSと換算の確認、上限の検算）、承認待ちの暦日 数日〜1週間（見積もりの承認、外部費用の確認）。

## 成果物
- `COMMON.md`の「顧客向け要約」8行と報告8項目。このPlaybookでの読み替えは次のとおり。
  1. 結論: 計画値と上限（人日）、暦日のrange。確度は見積もりの段階と、残っている不確実性「高」の件数で書く。
  2. 「見積もりの段階」（概算／spike後／PoC後）と、次の段階へ進むと幅がどう縮むか。
  3. 主な前提（targetの入手、Qt version、人数と稼働率、BSP vendorの検証済みQt version）と、崩れた場合の増分。
  4. 影響範囲: 再試験の範囲、量産imageの作り直し、license条件の差と確認の段階（確認済／一次判定／未確認）。
  5. 計画値と上限、contingencyの割合、暦日と節目、外部費用の要／不要／未確定と見積もり依頼先。rangeの意味の1文（step 11）を添える。
  6. 計画値を超える要因の上位3つ（不確実性「高」の項目）と、それが起きた場合の増分。
  7. 決めてほしいこと: 約束に使う値（計画値か上限か）、調査費と実施費を分けるか、M1を選ぶか、M13の範囲、商用licenseやES/ESMの見積もりを依頼するか。判断者と期限。
  8. 見積もり担当、外部への見積もり依頼と回答期限、次の段階の作業と日付、再見積もりの予定日。
- work breakdown。
- 前提と仮定。
- 不確実性の一覧と、各項目の縮め方。
- 工数range。実装／調査／integration／validation／管理・文書・顧客対応／contingencyの内訳と算定式付き。計画値と上限は別の行。
- 暦日と節目の予定日、license費用の有無、移行先versionのsupport終了日と製品寿命、除外事項、顧客側の作業と前提。
- 金額への換算表、移行しない場合のrisk、商用licenseにした場合に技術的に変わること、再見積もりのきっかけと実績対計画の報告の形（step 12）。
- 最初のspikeの対象、結果、作り直した点。
- 追加調査が必要な項目。

## 次のPlaybook
- 不確実性「高」の項目が残り、spikeで縮められない場合は`consulting/feasibility-poc.md`へ移る。`work-breakdown.md`の該当項目と`spike-<項目名>.md`を引き継ぐ。
- Qt 5からQt 6への移行が主な項目の場合は、見積もりのspikeとして`migration/qt5-to-qt6.md`のstep 1〜2だけをscratchで行う（step 5）。移行の実施（step 3以降と対象repositoryへの反映）は、見積もりがuserに承認された後に`migration/qt5-to-qt6.md`で行う。`work-breakdown.md`、step 3のmigration集計、`spike-<項目名>.md`を引き継ぐ。
- license条件の変化や商用licenseの要否が見積もりに影響する場合は`consulting/license-technical-facts.md`へ。step 3の集計（`qt6-removed-modules.txt`、`build-system.txt`）と`estimate.md`のlicense費用の節を引き継ぐ。
- 見積もりの前提となる要件が未確定の場合は`consulting/technical-discovery.md`へ戻る。前提一覧を引き継ぐ。`consulting/technical-discovery.md`の`unknowns.md`で未確定のまま残った項目は前提として扱い、戻らない。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
