# Qt開発タスクとPlaybookの対応表

この表は、Qt開発でよく発生する作業を、このrepositoryのどのPlaybookで進められるか整理したものです。

| 開発タスク | 主なPlaybook | 備考 |
|---|---|---|
| 技術調査・要件整理 | `consulting/technical-discovery.md` | codeと実機条件から整理 |
| PoC・実現性確認 | `consulting/feasibility-poc.md` | 成否条件を先に定義 |
| code review | `consulting/code-review.md`, `architecture/*` | styleよりdefect/riskを優先 |
| crash / hang / memory増加 | `debugging/investigate-crash.md`, `debugging/investigate-hang-or-ui-freeze.md`, `debugging/investigate-memory-leak.md` | 再現と全thread stackを先に取る |
| build failure | `debugging/investigate-build-failure.md`, `environment/fix-qt-build-environment.md` | 最初のerrorから直す |
| 描画不具合 | `debugging/investigate-rendering-problem.md`, `graphics/*` | backend / driver / sceneを分離 |
| Qt本体のbug判定 | `debugging/investigate-qt-framework-bug.md`, `upstream/*` | reproducer→test→patch。commercial licenseeはSupport Centerへの問い合わせ案を先に作る（triage） |
| test failure | `testing/investigate-test-failures.md` | product bug / test bug / 環境差を分類 |
| 開発環境構築 | `environment/*` | clean再現を重視 |
| 顧客環境の再現 | `environment/reproduce-customer-environment.md` | 差分一覧を残す |
| cross compile / board bring-up | `environment/setup-cross-compilation.md`, `embedded/bring-up-new-board.md` | 実機検証まで |
| Yocto / embedded Linux | `environment/setup-yocto-qt.md`, `embedded/yocto-qt-integration.md` | BSP/vendor layer込み |
| applicationのrecipe化、OTA配布、量産firmware | `embedded/yocto-app-integration-ota.md` | license manifest、debug情報、更新とrollbackの試験を含む |
| license相談の技術的事実 | `consulting/license-technical-facts.md` | 判断は法務。法務へ渡す事実と問いを揃える |
| performance改善 | `performance/*`, `graphics/*` | 必ずbefore/afterを測定 |
| Qt version migration | `migration/*` | behavior維持を優先 |
| 他frameworkからQtへ移植 | `porting/port-to-qt.md` | vertical sliceから開始 |
| cross-platform移植 / base porting | `porting/cross-platform-port.md`, `porting/base-porting.md` | platform依存を分離 |
| middleware / Web hybrid | `porting/middleware-integration.md`, `porting/native-web-hybrid.md` | thread境界とsecurity境界を明示 |
| HMI prototype | `design/hmi-concept-prototype.md` | normal/error stateを含める |
| Figma / Qt Design Studio | `design/*` | designer/developer境界を明確化 |
| UI/UX実装review | `design/ui-ux-implementation-review.md` | accessibilityを実測 |
| Qt/QML研修 | `training/*` | 実repositoryを教材化 |
| test戦略 / test suite改善 | `testing/create-test-strategy.md`, `testing/improve-existing-test-suite.md` | 検出力を指標にする |
| GUI test自動化 | `testing/ai-generated-gui-tests.md`, `testing/ai-visual-regression-tests.md`, `quality/squish-test-automation.md` | functional/visualを分ける |
| code coverage / static analysis | `quality/code-coverage.md`, `quality/static-analysis.md` | 率を目的化しない |
| test automation基盤 | `quality/test-automation-framework.md` | diagnostic artifactを保存 |
| CI/CD | `deployment/ci-cd-for-qt.md` | diagnostic artifactを保存 |
| Qt runtime / SDK | `deployment/build-custom-qt-runtime.md`, `deployment/create-qt-sdk.md` | clean環境で検証 |
| application deployment | `deployment/qt-application-deployment.md` | developer PC依存を排除 |
| release判定 | `deployment/release-readiness.md` | 必須gateを表で判定 |
| dependency更新 / technical debt | `maintenance/*` | rollback pointを残す |
| 旧Qtの保守 | `support/legacy-qt-support.md`, `support/backport-qt-fix.md`, `support/maintain-private-qt-patchset.md` | patch provenanceを管理 |
| 技術相談の一次切り分け | `support/triage-qt-support-request.md` | 症状に合うPlaybookへroute |
| coding agent導入 / workflow改善 | `process/*` | 権限境界を先に決める |
| GStreamer等のintegration | `porting/middleware-integration.md`, `embedded/gstreamer-qt-debugging.md` | Qt外でも切り分け |
| OpenGL / Vulkan / 3D | `graphics/*` | API/driver/Qtを分離 |

## 自社工程との対応表

受託開発の工程（V字）に、どのPlaybookを差し込むかの例です。「Playbookの出力」は各Playbookの「成果物」「証拠」のfile名で、社内の成果物名は各社で置き換えてください。工数は各Playbookの「終了条件」にある「所要の目安」を参照してください（経験則による仮置き）。承認と記録の規則は`COMMON.md`の「承認が必要な操作」「判断と合意の記録」と`COMMON-ORG.md`の「契約形態と納品物」に従います。

| 自社工程 | 主なPlaybook | 入力 | Playbookの出力 | 社内成果物への対応（例） | 承認・記録 |
|---|---|---|---|---|---|
| 引合い・見積もり | `consulting/technical-discovery.md`、`consulting/feasibility-poc.md`、`consulting/estimate-qt-work.md` | 顧客の依頼文、仕様書・画面一覧・BSP資料（agentに読ませてよいかの確認記録があるもの）、repository | `requirements.md`、`unknowns.md`、PoCの結果と`limitations.md`、`work-breakdown.md`、`estimate.md` | 技術調査報告書、見積根拠書 | 見積もりの承認はPM。金額への換算と約束に使う値は人が決め、契約形態ごとの扱いは法務と営業が判断する |
| 要件定義 | `consulting/technical-discovery.md`（規制区分とprocess評価の要求を含む） | 顧客要求 | `requirements.md`、`unknowns.md`、`risks.md` | 要件定義書の技術的前提（要件そのものは人が書く） | 顧客との合意。要件の最終決定はPlaybookの範囲外 |
| 基本設計・方式設計 | `architecture/*`、`design/*`、`porting/*` | 設計書、source | `findings.md`、選択肢と推奨 | 設計review記録 | reviewerと承認者の氏名か社員ID、日付を`decision-log.md`に書く |
| 詳細設計・実装 | `debugging/*`、`performance/*`、`migration/*`、`process/ai-assisted-qt-development.md` | 依頼文（`request.md`）、許可したpath | 変更のdiff、報告8項目、`decision-log.md` | 実装記録、codeのreview記録 | commitする人とreviewerの確認。変更単位の記録（commit trailerかPR template）とreview checklist |
| 単体test | `testing/ai-generated-unit-tests.md`、`quality/static-analysis.md`、`quality/code-coverage.md` | `test-gaps.md`、仕様書 | `oracle.md`（要件IDの列）、seeded defectの結果、`findings.md`、coverage | 単体test仕様書・成績書、静的解析記録 | 期待値の承認者は依頼者と別の人にできる（社内版では必須）。受入判定者と日付 |
| 結合test | `testing/ai-generated-integration-tests.md`、`testing/ai-test-generation-from-bug-history.md` | `boundaries.md`、bugの履歴 | `oracle.md`、`bug-test-map.md` | 結合test仕様書・成績書 | 単体testと同じ |
| 総合（system）test | `testing/ai-generated-gui-tests.md`、`testing/ai-visual-regression-tests.md`、`quality/squish-test-automation.md` | 画面仕様、workflow | 自動化したworkflowの一覧、繰り返し実行の結果 | 総合test仕様書・成績書（自動化した部分） | 実機でしか確かめられない項目は未検証として残る |
| test計画 | `testing/create-test-strategy.md` | risk、CIの制約 | `strategy.md`（社内のtest levelとの対応表）、`risk-matrix.md`、`test-gaps.md` | test計画書 | 戦略の承認者は依頼者と別の人にできる（社内版では必須） |
| 構成管理・CI | `deployment/ci-cd-for-qt.md`、`quality/test-automation-framework.md` | CI設定 | `pipeline-design.md`、artifactの一覧とhash | 構成管理計画、build手順書 | 証拠とartifactの保管場所・期間は組織の記録管理規程 |
| release判定 | `deployment/release-readiness.md`、`deployment/qt-application-deployment.md`、Yocto製品では前段に`embedded/yocto-app-integration-ota.md`、license確認は`consulting/license-technical-facts.md` | candidate artifact、CIの記録、`license.manifest`、`license-facts.md`と法務への問い | `release-gates.md`、`known-defects.md`、`risk-acceptance.md`、`vuln-acceptance.md` | 出荷判定記録、既知不具合一覧 | 品質保証責任者と事業責任者（氏名と承認日）。脆弱性の受容は製品security担当も |
| 受入（顧客） | `deployment/release-readiness.md`の`known-defects.md`、各Playbookの顧客向け要約 | 検収基準 | 顧客向け要約（文書管理の項目付き）、既知不具合一覧 | 納品物一覧、検収資料 | 社外への送付は組織の承認。請負では検収前のlicense scan |
| 保守 | `maintenance/*`、`support/*`、`testing/investigate-test-failures.md` | 不具合報告、依存の一覧 | `debt-register.md`、`rollback.md`、`failure.md` | 保守記録、変更管理票 | 変更の承認者の氏名か社員ID |
| 不適合・是正 | Playbook無し。`COMMON-ORG.md`の「契約形態と納品物」の欠陥記録と是正の規則を使う | 欠陥の記録 | 欠陥記録（作成手段、混入工程、見逃した工程）、instruction fileや社内版Playbookの改訂の記録 | 不適合報告、是正処置記録 | 是正の判断と改訂の承認を`decision-log.md`に書く |
| 要員・育成 | `training/*`、`process/ai-assisted-qt-development.md`（pilot） | repository、受講者 | `staffing.md`、演習と判定、3か月規模の計画表の例 | OJT計画、教育記録 | 評価に使う場合は指導者の判定と日付（各training Playbookの「成果物」） |
| 工程改善 | `process/modernize-development-workflow.md`、`process/introduce-qt-tools.md` | 現状の工程 | `current-map.md`、`cost-benefit.md` | 工程改善提案 | 適用の承認（役割と日付） |

## このrepositoryが扱わない判断

以下はcoding agentだけで最終責任を負わせないでください。

- 法的なcommercial/open-source license解釈
- safety/security certificationにおける最終責任
- product requirementや契約上の最終意思決定
- 未検証のproduction変更の承認
- releaseの最終承認
- security脆弱性の公開可否

技術調査や証拠作りにはPlaybookを使えますが、責任を伴う最終判断は、判断の権限を持つ人（PM、法務、品質責任者）が行ってください。
