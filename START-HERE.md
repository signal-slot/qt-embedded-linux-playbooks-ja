# START HERE

何を使えばよいか分からない場合は、このfileをcoding agentへ渡してください。

人向けの案内: 症状や作業からPlaybookを選ぶ表は「症状からの入口」と「作業の種類からの入口」にあります。「coding agentへの指示」と「症状別の初動（最初の5分）」はagentへの指示なので、engineerでない人は読まなくてかまいません。導入を判断する人は`README.md`の「立場別の読み方」から始めてください。

## coding agentへの指示

まず `COMMON.md` を読んでください。権限の境界と証拠の保存先を確認してから作業を始めてください。依頼に作業の深さ（Quick / Standard / Formal。`COMMON.md`の「作業の深さ」）が無ければStandardで進めてください。

次に、userの依頼、repository、build環境、実行環境を確認し、以下から症状に合うPlaybookを1つ以上選んでください。複数必要な場合は、原因究明→変更→検証の順になるように実行順を決め、`decision-log.md` に順番と理由を書いてください。

選んだPlaybookの「前提条件」を満たせない場合は、Playbookを変えるか、満たせない旨をuserへ報告してください。推測で代替しないでください。

### 症状別の初動（最初の5分）

症状のPlaybookへ入る前に、最初の症状に合う行の道具だけを試し、結果を`evidence.md`に書く。行に無い道具は、選んだPlaybookの手順が求めたときに使う。どの行でも先に、Qt version（`qmake -query QT_VERSION`。suffix付きのtool名は`COMMON.md`の規則に従う）、QPA、開発PCかtargetかを`environment.yaml`に書く。実機でしか起きない描画や性能の問題では、5分で測定環境を用意できないことがあるので、再現条件と環境の記録までを初動とし、測定はPlaybookの手順で行う。

| 最初の症状 | 初動で確かめること | 道具 |
|---|---|---|
| buildできない | compiler、Qt、CMakeのversionと最初のerror | `cmake --version`、`qmake -query QT_VERSION`、最初のerror行。`find_package`やheaderの不一致に見えるときだけ`strace -f -e trace=openat cmake …`（`debugging/investigate-build-failure.md`） |
| 起動しない、画面が出ない | platform plugin、入力device、EGL/KMSの選択、pluginのload | `QT_LOGGING_RULES="qt.qpa.*=true;qt.core.plugin.*=true"`、`QT_DEBUG_PLUGINS=1`（`COMMON-QT.md`の「plugin loadの判定」）、`strace -f -e trace=openat <app>`（`qt.conf`、plugin、font、設定fileを実際にどこから読んだか） |
| QMLのmoduleが見つからない | QML moduleの探索pathと`module not installed`の原因 | `QML_IMPORT_TRACE=1`（Qt 6.2以降は`QT_LOGGING_RULES=qt.qml.import=true`と同じcategoryを有効にする。6.10.2で確認）、`qml <file>.qml`（applicationを外してQML単体で再現するか） |
| 描画がおかしい | render loop、backend、software adaptationかどうか、driverの既知の問題 | `QSG_INFO=1`、`QT_LOGGING_RULES="qt.qpa.*=true"`、BSPのrelease noteとknown issues、vendorが検証したQt version（`bitbake-layers show-appends qtbase`） |
| 遅い | 再現条件、支配要因の候補、測定環境 | QML Profiler 1 run（`-qmljsdebugger=port:3768`）でbinding、JavaScript、生成、scene graphの上位5件、`QSG_INFO=1`（software adaptationなら測定対象外）、再現条件と環境の固定（`performance/performance-investigation.md`） |
| crashする、固まる | core dump、backtrace、再現条件、threadの構成 | `coredumpctl`またはcore fileと`gdb -batch -ex bt`、`QT_LOGGING_RULES="qt.qpa.*=true"`、GammaRayか`QObject::dumpObjectTree()`（object tree、thread affinity、signal接続） |
| memoryが増える | 増え方（単調か、操作に連動するか）と計測の単位 | `/proc/<pid>/smaps_rollup`の`Pss`を操作前後で2回、GammaRayのobject数（`debugging/investigate-memory-leak.md`） |
| Qtの移行 | 現行version、移行先、依存library | `qmake -query QT_VERSION`、依存libraryの一覧（`ldd`）、`migration/`の各Playbookの前提条件 |
| 相談内容が曖昧 | 症状の層（build、起動、描画、性能、crash）を1つに絞る | `support/triage-qt-support-request.md` |

### 症状からの入口

| 困っていること | 最初に使うPlaybook |
|---|---|
| 相談内容が曖昧 | `support/triage-qt-support-request.md` |
| 案件の技術調査をしたい | `consulting/technical-discovery.md` |
| Qtの環境を作りたい | `environment/setup-development-environment.md` |
| build環境が壊れた | `environment/fix-qt-build-environment.md` |
| cross compileしたい | `environment/setup-cross-compilation.md` |
| YoctoでQtを使いたい | `environment/setup-yocto-qt.md` |
| 顧客環境で再現したい | `environment/reproduce-customer-environment.md` |
| buildできない | `debugging/investigate-build-failure.md` |
| crashする | `debugging/investigate-crash.md` |
| UIが固まる（数秒で戻る場合を含む） | `debugging/investigate-hang-or-ui-freeze.md` |
| 描画がおかしい | `debugging/investigate-rendering-problem.md` |
| memoryが増える | `debugging/investigate-memory-leak.md` |
| Qt本体のbugか調べたい | `debugging/investigate-qt-framework-bug.md`。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい（`GLOSSARY.md`） |
| testが落ちる | `testing/investigate-test-failures.md` |
| 重い、遅い | `performance/performance-investigation.md` |
| QML/Qt Quickが重い | `performance/qml-performance.md` |
| 描画が遅い、frameが落ちる | `performance/rendering-performance.md` |
| 起動が遅い | `performance/startup-performance.md` |
| 入力の反応が遅い | `performance/input-latency.md` |
| memoryを減らしたい | `performance/memory-performance.md` |
| targetで画面が出ない、真っ黒 | `embedded/bring-up-new-board.md`。QPAが分かっていれば `embedded/eglfs-debugging.md`（Stage H）または `embedded/wayland-debugging.md` |
| 起動しない（`Could not find the Qt platform plugin`） | `embedded/eglfs-debugging.md`（Stage A）。desktopなら `environment/setup-development-environment.md` |
| 手動では動くがserviceから起動すると落ちる | `embedded/bring-up-new-board.md` の起動unitのstepと `environment/reproduce-customer-environment.md` の`env.txt`と`service-env.txt`の比較 |
| touchやkeyが効かない、座標がずれる | `embedded/eglfs-debugging.md`（Stage I）または `embedded/wayland-debugging.md`（入力の手順） |
| 日本語が□になる、fontが違う | `deployment/qt-application-deployment.md`（font/fontconfigの手順） |
| 電源投入から画面表示までが遅い | `performance/startup-performance.md`（`systemd-analyze`の区間をまず分ける） |
| targetでだけ `module "QtQuick.Controls" is not installed` | `deployment/qt-application-deployment.md`（`QML_IMPORT_TRACE`の手順）と `embedded/yocto-qt-integration.md`（`-qmlplugins`） |
| 日本語入力やvirtual keyboardが出ない | `design/ui-ux-implementation-review.md`（入力method、`QT_IM_MODULE`）。Virtual KeyboardはGPL-only（`GLOSSARY.md`） |
| 画面を回転したい、縦置きpanel | `embedded/eglfs-debugging.md`（回転の節） |
| 2画面にしたい | `embedded/eglfs-debugging.md`（2画面の節） |
| 起動時にsplashからQt appへ切り替わるときに黒くなる、一瞬消える | `embedded/bring-up-new-board.md`（起動unitとDRM masterの引き継ぎ） |
| 電源断で設定が消える、壊れる | `deployment/release-readiness.md`（電源断の試験） |
| LGPLで出荷してよいか、commercialに切り替えるべきか | `consulting/license-technical-facts.md`（法務へ渡す技術的事実。判断は法務） |
| agentが「Qt本体のbug」と報告してきた。正しいか確かめたい | `debugging/investigate-qt-framework-bug.md` の判定基準。確認点は、入口条件1〜5の証拠path、documentationのURLと該当文、最新release/devでの再現、targetのQPAでの再現、leakなら周期ごとの増分 |

### 作業の種類からの入口

| やりたいこと | 最初に使うPlaybook |
|---|---|
| Qt 5からQt 6への移行の費用と期間を知りたい | `consulting/estimate-qt-work.md`（見積もりだけ。実施は承認後） |
| 今のQtを使い続けるriskを知りたい | `support/legacy-qt-support.md` |
| 受注前に、新しいboardでこのHMIを作れるか答えたい | `consulting/technical-discovery.md` → `embedded/bring-up-new-board.md`（Stage 8の最小Qt Quickまで） → `consulting/feasibility-poc.md` → `consulting/estimate-qt-work.md`。営業日10日なら配分は2日、2日、3日、3日が目安で、配分は`consulting/technical-discovery.md`の冒頭で`decision-log.md`に書く。顧客資料をagentに読ませる確認（`COMMON.md`の「禁止」）の所要は別に見る |
| 承認済みのQt 5からQt 6への移行を実施する | `migration/qt5-to-qt6.md` |
| Qt 6のminor versionを上げたい | `migration/qt-version-upgrade.md` |
| Qt 5のminor/patch versionを上げたい（5.12→5.15など） | `migration/qt-version-upgrade.md` の「Qt 5の場合」の節 |
| qmakeからCMakeへ移したい | `migration/qmake-to-cmake.md` |
| 古いQt codeを段階的に直したい | `migration/legacy-qt-modernization.md` |
| 第三者libraryを更新したい | `maintenance/upgrade-dependencies.md` |
| technical debtを整理したい | `maintenance/triage-qt-technical-debt.md` |
| code reviewしたい | `consulting/code-review.md` |
| architectureをreviewしたい | `architecture/review-qt-architecture.md` |
| threading設計をreviewしたい | `architecture/review-threading.md` |
| QML/C++境界をreviewしたい | `architecture/review-qml-cpp-boundary.md` |
| UI実装をreviewしたい | `design/ui-ux-implementation-review.md` |
| 工数を見積もりたい | `consulting/estimate-qt-work.md` |
| PoCを作りたい | `consulting/feasibility-poc.md` |
| 最小sampleを作りたい | `consulting/sample-program.md` |
| FigmaからQMLを作りたい | `design/figma-to-qml.md` |
| HMI prototypeを作りたい | `design/hmi-concept-prototype.md` |
| Qt Design Studioを導入したい | `design/qt-design-studio-workflow.md` |
| testを増やしたい | `testing/create-test-strategy.md` |
| 既存testを改善したい | `testing/improve-existing-test-suite.md` |
| AIでunit testを作りたい | `testing/ai-generated-unit-tests.md` |
| AIでintegration testを作りたい | `testing/ai-generated-integration-tests.md` |
| GUI testを自動化したい | `testing/ai-generated-gui-tests.md` |
| visual regression testを作りたい | `testing/ai-visual-regression-tests.md` |
| 過去bugからregression testを作りたい | `testing/ai-test-generation-from-bug-history.md` |
| Squishを使いたい | `quality/squish-test-automation.md` |
| coverageを取りたい | `quality/code-coverage.md` |
| static analysisを入れたい | `quality/static-analysis.md` |
| test基盤を作りたい | `quality/test-automation-framework.md` |
| CI/CDを整えたい | `deployment/ci-cd-for-qt.md` |
| 製品用のQt runtimeを作りたい | `deployment/build-custom-qt-runtime.md` |
| SDKを配りたい | `deployment/create-qt-sdk.md` |
| applicationを配布したい | `deployment/qt-application-deployment.md` |
| releaseしてよいか判断したい | `deployment/release-readiness.md` |
| 新しいboardでQtを動かしたい | `embedded/bring-up-new-board.md` |
| Waylandで動かない | `embedded/wayland-debugging.md` |
| eglfsで動かない | `embedded/eglfs-debugging.md` |
| 自分の製品のQPAが分からない | `GLOSSARY.md`の「QPA」の調べ方（起動unitの`Environment=`、`/proc/<pid>/environ`、compositorの有無）で決めてから上の2行を選ぶ |
| GStreamer/Qt Multimediaがおかしい | `embedded/gstreamer-qt-debugging.md` |
| GPU driverが怪しい | `embedded/gpu-driver-investigation.md` |
| Yoctoのbuild/packagingがおかしい | `embedded/yocto-qt-integration.md` |
| applicationをYoctoのrecipeにしてOTAで配布したい、量産firmwareを作りたい | `embedded/yocto-app-integration-ota.md` |
| OpenGLの問題を調べたい | `graphics/opengl-diagnosis.md` |
| Vulkanの問題を調べたい | `graphics/vulkan-diagnosis.md` |
| Qt Quick 3Dの問題を調べたい | `graphics/qt-quick-3d-investigation.md` |
| Vulkanへ移行すべきか判断したい | `graphics/opengl-to-vulkan-assessment.md` |
| 別platformへ移植したい | `porting/cross-platform-port.md` |
| 新しいOS/BSPへQtを移植したい | `porting/base-porting.md` |
| 他frameworkからQtへ移植したい | `porting/port-to-qt.md` |
| middlewareを繋ぎたい | `porting/middleware-integration.md` |
| Web contentを組み込みたい | `porting/native-web-hybrid.md` |
| 旧Qtを保守したい | `support/legacy-qt-support.md` |
| fixを旧versionへbackportしたい | `support/backport-qt-fix.md` |
| 製品用Qt patchを管理したい | `support/maintain-private-qt-patchset.md` |
| Qtへbug reportしたい | `upstream/prepare-qt-bug-report.md` |
| 最小reproducerを作りたい | `upstream/prepare-minimal-reproducer.md` |
| regressionの導入commitを探したい | `upstream/investigate-upstream-regression.md` |
| Qt本体を修正したい | `upstream/prepare-qt-patch.md` |
| Gerritへ出したい | `upstream/prepare-gerrit-change.md` |
| coding agentを安全に導入したい | `process/ai-assisted-qt-development.md` |
| 案件が遅れている、予算を超えそう | 原因が技術なら `support/triage-qt-support-request.md`、agent導入で挽回を考えるなら `process/ai-assisted-qt-development.md` のpilot（効果が出るまで計画に織り込まない）、見積もりの見直しなら `consulting/estimate-qt-work.md` の再見積もり |
| Qt toolを導入したい | `process/introduce-qt-tools.md` |
| 開発workflowを改善したい | `process/modernize-development-workflow.md` |
| 新しいmemberへ説明したい | `training/project-onboarding.md` |
| Qt未経験の開発者に教えたい（C++経験の有無を問わない） | `training/qt-introduction.md` |
| Qt入門済みのC++経験者の誤解（ownership、thread affinity、lambda capture）を正したい | `training/qt-for-cpp-engineers.md` |
| QMLを教えたい | `training/qml-qt-quick-onboarding.md` |
| 社内研修を作りたい | `training/create-internal-qt-training.md` |

## Playbook選択ルール

- 症状が曖昧なら `support/triage-qt-support-request.md` または `consulting/technical-discovery.md` から始める。
- 見積もりを求められている場合は `consulting/estimate-qt-work.md` だけを実行し、実施のPlaybook（migration等）は見積もりの承認後に使う。
- Qt Widgetsのdesktop applicationは、このPlaybook集では一般論の範囲である。frame time、QML、eglfsのgateと手順は対象外として記録し、Widgets固有の判定はuserに確認する。
- `$APP`がtarget向けで、症状がGPU、render thread、eMMC、CPU周波数に依存しうる場合（固まる、描画、起動時間）は、開発PCでの再現を既定にせず、targetでの測定を先にする。
- `$APP`がtarget向けのcross buildで開発PCで起動できない場合は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従って、host向けbuildを作るかtargetで実行するかを先に決める。
- performance問題は、いきなりcodeを変えず、最初にbaselineを測る。
- platform問題は、full applicationよりminimal sampleでstackを下から確認する。
- Qt本体が疑わしい場合は、application側のworkaroundだけで終わらせず、Qt sourceまで調査する。
- 1つのPlaybookで解決しない場合は、得られた証拠を次のPlaybookへ引き継ぐ。

## Playbook間の移行条件

各Playbookの「次のPlaybook」節に詳細があります。代表的な移行は次のとおりです。

| 移行元 | 移行先 | 条件 |
|---|---|---|
| crash / hang / rendering / test failure 調査 | `debugging/investigate-qt-framework-bug.md` | application codeを除外した最小reproducerでも再現し、ASan/UBSan（`fast_unwind_on_malloc=0`付き。leakは`detect_leaks=0`で）でcleanで、Qt標準のclass/Itemだけで再現し、documentedな制約に該当せず、同じLTS系列の最新patch release（商用含む）でも再現する。公開trackerへ出すには最新releaseかdevでの再現を別途求める。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。帰属はaccessしたstackとその削除がdocumentation上許されているかの組で決め、`freed by`のstackにapplication frameが無いことだけでは移らない。thread関連はTSan付きQtか、source上の非同期accessの特定とdocumentationのthread-safety記述の引用のどちらかで足りる。stackがQt内部で止まることだけでは移らない。製品codeに依存するreproducerしか無い場合は先に`upstream/prepare-minimal-reproducer.md`。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい |
| `debugging/investigate-qt-framework-bug.md` | `upstream/prepare-minimal-reproducer.md` | Qt内部の挙動が原因と判断したが、reproducerが製品codeに依存している |
| `debugging/investigate-qt-framework-bug.md` | `upstream/investigate-upstream-regression.md` | 別のQt versionでは再現しない |
| `upstream/investigate-upstream-regression.md` | `upstream/prepare-qt-patch.md` | 導入commitを特定し、fixの方針が決まった |
| `upstream/prepare-qt-patch.md` | `upstream/prepare-gerrit-change.md` | patchと関連autotestが通った |
| `upstream/prepare-minimal-reproducer.md` | `upstream/prepare-qt-bug-report.md` | reproducerが製品非依存でbuildでき、開示の承認があり、Qt本体の問題と判断した |
| `performance/performance-investigation.md` | `performance/qml-performance.md` 等の個別Playbook | profileで支配要因がQML、rendering、startup、input、memoryのいずれかに絞れた |
| `debugging/investigate-rendering-problem.md` | `graphics/*`、`embedded/gpu-driver-investigation.md` | application sceneを除外しても再現し、backendまたはdriver依存が疑われる |
| `embedded/bring-up-new-board.md` | `embedded/eglfs-debugging.md` / `embedded/wayland-debugging.md` | 最小Qt windowの段階で失敗した |
| `migration/qt5-to-qt6.md` | `debugging/*`、`testing/investigate-test-failures.md`、`performance/qml-performance.md` | buildは通ったがruntime regression（crash、描画、test失敗、性能）が出た |
| `support/legacy-qt-support.md` | `support/backport-qt-fix.md` | 必要なfixがnewer branchに存在する |

## 停止条件と打ち切り基準

- **crash / hang / leak調査**: 再現率が計測され、最小reproducerが作れたか、作れない理由が記録されたら、root cause未確定でも報告してよい。Strong hypothesisとして確度と次の実験を書く。
- **performance改善**: 目標値（user指定、なければbaselineの改善幅）に達したら止める。採否は全Playbook共通で`COMMON-QT.md`の「修正の採否の2段階」（1段目は各10 run、2段目は各30 run以上とMann-Whitney U検定α=0.05/k、非劣性は事前に決めたmarginとbootstrapの片側95%信頼区間、frame間隔は非劣性とheadroomの2本、30 run未満は探索的判断）に従い、ここでは再定義しない。改善候補が尽きた場合は、支配要因と残りの候補を報告して止める。
- **migration**: 各段階でtestが通らない場合、その段階を戻してuserへ報告する。段階を飛ばして先へ進まない。
- **deployment / release**: 必須gateが1つでもfailなら、releaseをblockとして報告する。agentがblockを解除しない。
- **upstream作業**: Contribution Agreementの確認、第三者codeの混入確認、`Assisted-by:` footerと投稿者が各hunkを説明できることの記録が取れていない場合、Gerritへ投稿しない。openなchangeが3件を超えるか、同じcomponentへのopenなreportが3件を超えている間は新規に投稿しない。
- **全般**: `COMMON.md` の停止条件（承認が必要な操作への到達、同一手段での3回失敗、環境へのアクセス不能）に該当したら止める。

「十分調査した」の定義は `COMMON.md`の「完了の定義」に従います。
