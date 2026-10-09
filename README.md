# Qt Embedded Linux Playbooks 日本語版

組込みLinux上のQt®開発を、より簡単に、安全に、再現可能に進めるための実践Playbook集です。公開者は「公開者について」の節に書いています。QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。

| | |
|---|---|
| 使う人 | Qt applicationを自分でbuildして動かせるengineer。agentの報告のreviewは、Qtと組込みLinuxで各1年程度の経験がある人が行う（最初の体験は「まず使ってみる」のとおり、経験が浅くても始められる） |
| 使う場面 | 画面が出ない、遅い、落ちる、memoryが増える、Qtの版を上げる、boardを立ち上げる、出荷前の確認、見積もり、license相談の技術資料 |
| 受け取るもの | 原因の確度を明記した報告、顧客や上司に渡せる形に整えた「顧客向け要約」（送付は組織の承認を経る）、証拠のfile一式 |
| 判断する人 | 人。agentは「release可」「出荷してよい」「Qtのbug」を自分では書かない。commit、push、実機への書き込み、外部への送信は操作ごとに人が承認する |

Claude Code、Codex、Cursor、GitHub Copilotなど、source treeとbuild/test環境へアクセスできるcoding agentへ、そのまま渡して使うことを想定しています。

## 何ができるか

困っているQtの問題（画面が出ない、遅い、落ちる、memoryが増える、buildできない、Qt 6へ上げたい、Yoctoに載せたい）を、coding agentに調査、修正、検証させるための手順集です。87本のPlaybookが、症状ごとに「何を確かめ、何を測り、どの証拠を残し、どこで人の判断を仰ぐか」を決めています。agentは一般論で答えるのではなく、対象のcodeを読み、buildし、動かし、測り、必要ならQt本体のsourceまで確認して、根拠付きの結果を返します。

## まず使ってみる

実機もYoctoも要らない最初の体験は、次の2つです。どちらも開発PCだけで10〜20分で終わり、agentが見つけた問題を自分の目で確かめられます。

1. 自分のQt applicationの問題点を1つ見つける。repositoryがbuildできれば、read-onlyで動きます。

   ```text
   COMMON.md と architecture/review-qt-architecture.md に従って作業してください。深さは Quick です。
   対象は <repositoryのpath>、Qt prefix は <Qtのinstall先>、evidence-root は <保存先> です。
   直すのではなく、最も影響の大きい問題を1つ、証拠付きで報告してください。
   ```

2. 付属のsampleで、性能問題を見つけさせる。`samples/perf-listview`は欠陥を5つ持つListViewのapplicationで、答え（`samples/perf-listview/README.md`）と照らし合わせられます。sampleが使う画像はrepositoryに入れていないので、先に`python3 samples/perf-listview/gen-photo.py`で生成します（Pillowが要る）。

   ```text
   COMMON.md と performance/qml-performance.md に従って作業してください。深さは Quick です。
   対象は samples/perf-listview（QML Profiler用に -DVET_QML_DEBUG=ON で build）、QPA は offscreen、evidence-root は <保存先> です。
   scrollが重い原因の候補を、QML Profilerの結果と一緒に報告してください。修正はしないでください。
   ```

結果の読み方は、報告の先頭の結論と確度、証拠fileへのpath、「人が確認する3点」です。次に進むときは「使い方（詳細）」の項目を揃え、深さをStandardにします。

## どんな問題に使えるか

| 困っていること | 最初のPlaybook |
|---|---|
| 画面が出ない、起動しない | `debugging/investigate-rendering-problem.md`、`embedded/eglfs-debugging.md` |
| 遅い、frameが落ちる、起動が遅い | `performance/performance-investigation.md` |
| 落ちる、固まる、memoryが増える | `debugging/investigate-crash.md`、`debugging/investigate-hang-or-ui-freeze.md`、`debugging/investigate-memory-leak.md` |
| buildできない、環境がおかしい | `debugging/investigate-build-failure.md`、`environment/fix-qt-build-environment.md` |
| Qt 5からQt 6へ、minor versionを上げる | `migration/qt5-to-qt6.md`、`migration/qt-version-upgrade.md` |
| Yocto、新しいboard、OTA | `environment/setup-yocto-qt.md`、`embedded/bring-up-new-board.md`、`embedded/yocto-app-integration-ota.md` |
| Qt本体のbugかもしれない | `debugging/investigate-qt-framework-bug.md` → `upstream/` |
| 見積もり、PoC、license相談の材料 | `consulting/estimate-qt-work.md`、`consulting/feasibility-poc.md`、`consulting/license-technical-facts.md` |
| どれか分からない | [`START-HERE.md`](START-HERE.md)（症状別の初動と全Playbookへの入口） |

## なぜ信用できるか

- **sourceで確かめた文言だけを使う**: 判定に使うlog文言、環境変数、flagは、対象versionのQt sourceで確認したものだけで、位置は各Playbookの「根拠（source位置）」にあります。
- **再現と測定**: 修正の前に再現し、性能は環境を固定して測り、採否は事前に決めた統計の規則（`COMMON-QT.md`の「修正の採否の2段階」）で決めます。
- **証拠が残る**: 環境、依頼、判断、測定値がfileとして残り、報告は確定した原因と仮説を分けて書きます。
- **人が承認する**: commit、push、実機への書き込み、外部への送信は操作ごとに人が承認し、release可否、license、顧客への約束はagentが決めません。
- **どこまで確かめたかを公開する**: Playbookごとの検証状況（scenario実行済み、command実行済み、source照合済み、未検証）を`INDEX.md`に、検証したQt versionを「前提とするQt version」に書いています。`scripts/check_all.sh`と`scripts/regression/run.sh`で、文面の検査と代表的なcommand列の実行を機械的に繰り返せます。回帰試験は代表3件（plugin判定、modernize、性能harness）であり、全Playbookの実行を保証するものではありません。

## 目的

Qtは強力ですが、環境構築、組込みLinux、QML、GPU、migration、debugging、test、Qt本体の調査など、経験がないと遠回りしやすい領域が多くあります。

このrepositoryは、熟練したQt engineerが行う調査、切り分け、検証の手順を公開し、経験の差にかかわらず、より多くの開発者がQtを安全に使えるようにすることを目的としています。

特定の答えを暗記するための資料ではありません。coding agentが対象projectを実際に調べ、buildし、測定し、Qt sourceまで確認して、根拠のある結果を出すための作業手順です。

## 基本方針

- 実際のcodeと環境を確認する
- 修正前に再現する
- 推測より証拠を優先する
- 最適化前に測定する
- 必要ならQt本体のsourceまで読む
- application / Qt / platform / driver / environmentを切り分ける
- 変更後は必ず検証する
- 判断材料が足りない場合は、無理に結論を出さない。仮説は仮説として報告する

表記: 技術用語（file、build、source、review、agent、license、target）は英語のまま書き、片仮名にしません。agentが人に渡す「顧客向け要約」だけは、英語の技術用語を使わない日本語で書く規則です（`COMMON.md`の「作業終了時の報告」）。

## 構成

| file | 役割 |
|---|---|
| `COMMON.md` | 全Playbook共通のルール（1層目、常に読む）。権限と安全境界、外部情報の扱い、証拠の保存形式、報告形式、完了の定義 |
| `COMMON-QT.md` | Qt作業の技術規則（2層目、該当する作業のときに読む）。実行環境の確認、修正の採否、security案件、upstreamへの投稿 |
| `COMMON-ORG.md` | 組織の規則（3層目、必要な場合に読む）。契約形態と納品物、再委託、役割ごとの経験、組織で置き換える値、Playbookの検証状況 |
| `PLAYBOOK-TEMPLATE.md` | Playbookの書式。各Playbookはこの書式に従う |
| `START-HERE.md` | 症状からPlaybookを選ぶ入口。Playbook間の移行条件と停止条件 |
| `INDEX.md` | 全Playbookの一覧 |
| `SERVICE-COVERAGE.md` | 開発タスクとPlaybookの対応表 |
| `<分野>/<playbook>.md` | 個別のPlaybook |
| `GLOSSARY.md` | 用語集。Playbookの判定条件に出る語と、license/supportの事実の正本 |
| `LICENSE.md` | 文書とscriptのlicense、商標、出典表示の例 |
| `scripts/validate_playbooks.py` | Playbookの機械検査。節の有無、証拠の出力先、承認注記、INDEXとの整合を検査する |
| `scripts/compare_runs.py` | 測定値の採否判定（`COMMON-QT.md`の「修正の採否の2段階」の実装） |
| `scripts/check_plugin_load.sh` | platform pluginのload判定（`COMMON-QT.md`の「plugin loadの判定」の実装） |
| `scripts/check_all.sh` | 形式（`validate_playbooks.py`）、bash blockの構文とshellcheck（`check_commands.py`。shellcheckが無いと失敗）、参照先の存在（`check_links.py`）、license fileとSPDX、Pythonの構文と単体試験をまとめて実行 |
| `scripts/regression/run.sh` | 代表3件のPlaybookのcommand列を`samples/`に対して実行する回帰試験（`scripts/regression/README.md`。agentに実行させた記録は`scripts/regression/records/`） |
| `samples/` | 回帰試験用の小さなQt project（性能調査用のListView、clang-tidy modernize用の古い書き方） |
| `scripts/qt-migration/` | Qt 5からQt 6への移行で使う起動時間とframe時間の測定script |

各Playbookは、目的、前提条件、入力、実行手順、判定基準、証拠、終了条件、成果物、次のPlaybookの9節で構成されています。

## 使い方（詳細）

coding agentへ次を渡します。

1. `COMMON.md`（用語は `GLOSSARY.md`。`COMMON-QT.md`と`COMMON-ORG.md`はPlaybookが参照したときにagentが読む）
2. 対応するPlaybook。分からない場合は `START-HERE.md`
3. 対象repositoryとbuild/test環境。Qtのinstall先（`QT_PREFIX`）、sourceのpath（`SRC`）、scratch directory（`SCRATCH`）、対象binary（`APP`）など、Playbookの「入力」が要求する値
4. 証拠の保存先（`evidence-root`）
5. 実際に困っていること
6. agentに許可する操作の範囲。既定ではread-onlyで、変更はuserの依頼範囲に限られます
7. 作業の深さ（Quick / Standard / Formal。`COMMON.md`の「作業の深さ」）。指定しなければStandardで、原因調査から再発防止までの報告が返ります

例:

```text
COMMON.md と performance/qml-performance.md に従って作業してください。
evidence-root は /work/evidence です。
対象は Qt 6.8.3、target は i.MX8MP、QPA は eglfs です。

履歴画面でsample数が5,000件を超えると30 fpsを下回ります。
見た目と仕様を変えずに原因を調査し、改善してください。
src/ 以下の変更は許可します。commit は私が行います。
```

## 立場別の読み方

| 立場 | 読むもの | 所要の目安 |
|---|---|---|
| 導入を判断する人（PM、管理職） | この節の下「導入を判断する人へ」、`COMMON.md`の「承認が必要な操作」「禁止」「停止条件」「作業終了時の報告」「人間の専門家へ相談すべき条件」、`GLOSSARY.md`の「判断する人のための用語」、`LICENSE.md` | 15分 |
| agentに作業を依頼するengineer | `START-HERE.md`の症状表、`COMMON.md`全体、対象Playbook | 1時間 |
| 法務・知財 | `LICENSE.md`、`consulting/license-technical-facts.md`の目的と成果物、`COMMON-QT.md`の「upstreamへの投稿に関する規則」 | 15分 |
| coding agent | `COMMON.md`、`START-HERE.md`、対象Playbook | |
| 受託案件の見積もりと提案を承認する人 | `consulting/estimate-qt-work.md`の成果物、`COMMON-ORG.md`の「契約形態と納品物」「再委託先での利用」 | 30分 |
| 育成を計画する人 | `training/create-internal-qt-training.md`の`staffing.md`、`COMMON-ORG.md`の「役割ごとの必要な経験」 | 30分 |
| Playbookの保守者 | `PLAYBOOK-TEMPLATE.md`、`scripts/validate_playbooks.py`（社内の追加検査は`checks`に関数を足す）、`scripts/regression/README.md` | |

## 導入を判断する人へ

- **期待できること**: 調査、測定、証拠集め、最小reproducerの作成、移行の棚卸しと見積もりの材料作りを、手順どおりに、証拠付きで行う。人が同じ手順を踏む場合より、環境の記録と証拠の保存が漏れない。
- **変わらないこと**: 判断と責任は人のまま。release可否、license、脆弱性の受容、規制対応、顧客への約束はagentが決めない。顧客に対する責任は契約当事者（受託した組織）が負い、社内ではcommitした人とreviewした人が確認の責任を持つ（`COMMON-ORG.md`の「契約形態と納品物」）。顧客に渡す資料で責任主体を個人として書かない。
- **限界と誤りのrisk**: agentは誤った結論を出しうる。歯止めは、確定と仮説を分けて書く規則、証拠fileへのpath、承認制の操作、「人が確認する点」である。それでも最終的にはengineerのreviewに依存する。
- **機密**: 顧客やSoC vendorから預かった情報をagentに読ませる前に、契約（NDA、委託契約）と社内規程で許されるかを組織が確認する（「安全について」）。確認できない場合は読ませない。
- **前提となる環境と人**: Linuxの開発PC、対象のQtとsource、target機器への接続（必要な場合）、Qtと組込みLinuxで各1年程度の経験があるengineer。
- **費用の種類**: coding agentの利用料、環境構築、engineerの学習、reviewの時間。各Playbookの「終了条件」に「所要の目安」（agentの実行時間、人の指示と確認の時間、承認待ちの暦日。多くは経験則による仮置き）がある。効果の実績値（作業時間の削減率、品質指標）はこの文書では示さない。pilotで測り、結果が出るまで見積もりと計画に織り込まない。
- **始め方**: `process/ai-assisted-qt-development.md`のpilot（3件、顧客の機密を含まないrepositoryで）。効果の指標（作業時間、手戻り）と合格基準を事前に決める。
- **Qt製品の契約とsupport**: Qt製品の評価、契約、supportの相談先はThe Qt Company（https://www.qt.io/contact-us 。日本の窓口は https://www.qt.io/contact-us/qt-offices ）。評価版は https://www.qt.io/development/download 。commercial licenseeはSupport Center（`GLOSSARY.md`）を使える。このPlaybook集はSupportを置き換えず、Support Centerへ出す材料（最小reproducer、環境情報、証拠）を揃える。
- **AI利用の開示**: Qt Projectへの投稿には`Assisted-by:`を付ける規則がある。顧客への納品物や製品codeで開示するかは、顧客契約と組織の方針に従って人が決める。
- **版と保証**: この文書は無保証（CC BY 4.0 第5条）。版は、使ったcommit hash（またはtag）を`environment.yaml`に書いて表す。検証したQt versionは「前提とするQt version」に、Playbookごとの検証状況（scenario実行済み、command実行済み、source照合済み、未検証）は`INDEX.md`と各Playbookの「根拠（source位置）」にある。このPlaybook集の誤りの報告先は「公開者について」の節にある。

### 社内と顧客への説明例

「AIによる作業は、公開された手順書と承認の規則に従って行います。変更の記録は担当者が操作ごとに承認し、社外への送信は組織の承認を経ます。AIの結論は証拠fileで人が検証してから採用します。release可否は品質責任者と事業責任者が、licenseと顧客への約束は人が決めます。AIが作成・変更した範囲は作業記録と変更単位の記録に残します。」提案書や監査には、この説明例ではなく`process/ai-assisted-qt-development.md`の`ai-usage-statement.md`と、`COMMON.md`の「共通file」「判断と合意の記録」に定めた記録を使う。

## 公開者について

合同会社シグナルスロット（Signal Slot Inc.）が作成し、公開しています。The Qt Companyが作成、承認、保証したものではありません。Qt製品の契約とsupportの窓口はThe Qt Companyです。このPlaybook集についての問い合わせと誤りの報告は、repositoryのissueへお願いします。公開者による個別の支援（教育、導入支援、review）の有無と窓口は、この文書には書いていません。

## 安全について

`COMMON.md` は、agentが承認なしに行ってよい操作を、自分で作ったbuild directory、evidence directory、scratch directoryへの書き込みに限定しています。commit、push、Gerrit投稿、package install、実機へのflash、production機器への接続は、操作ごとにuserの承認が必要です。

production変更、release判定、security review、license解釈の最終責任をagentに負わせないでください。Playbookは証拠を集め、判断材料を整えるためのものです。責任の所在は「導入を判断する人へ」の「変わらないこと」のとおりです。

coding agentの製品によっては、読ませたsourceやlogが提供会社のserverへ送られます。顧客やvendorから預かった情報は、契約と社内規程で許されることを確認してから読ませてください。

## 収録範囲

87本のPlaybookを収録しています。重点は、組込みLinux、Qt Quick、Qt本体の調査です。crash調査、build failure、deployment、performanceのような汎用のPlaybookも、commandはLinuxの道具（`ldd`、`gdb`、`/proc`、`strace`、`coredumpctl`、`perf`）とbashを前提に書いています。Windows、macOS、Android、iOS向けのdesktop/mobile applicationは、別のPlaybook集として用意する予定です。Qt Widgets固有の話題も、この集では一般論の範囲でしか扱いません。

| directory | 分野 |
|---|---|
| `environment/` | 開発環境構築、cross compile、Yocto、顧客環境の再現 |
| `training/` | Qt / QML導入とonboarding、社内研修 |
| `debugging/` | crash、hang、memory、描画、build failure、Qt本体のbug判定 |
| `performance/` | 性能調査と改善、測定harness |
| `migration/` | Qt version migration、qmakeからCMake、旧codeの段階的な修正 |
| `embedded/` | board bring-up、eglfs、Wayland、GPU driver、GStreamer、Yocto統合とOTA |
| `graphics/` | OpenGL、Vulkan、Qt Quick 3D |
| `design/` | HMI prototype、Qt Design Studio、Figma、UI/UX実装review |
| `testing/`、`quality/` | AIを活用したunit / integration / GUI / visual regression test、coverage、static analysis、test基盤、Squish |
| `deployment/` | CI/CD、deployment、SDK、最小runtime、release判定 |
| `consulting/` | code review、工数見積もり、PoC、技術調査、最小sample、license相談の技術的事実 |
| `support/`、`maintenance/` | 旧Qtの保守とbackport、private patchset、依存の更新、technical debt |
| `upstream/` | Qt本体のbug調査、reproducer、patch、Gerrit投稿 |
| `architecture/`、`porting/`、`process/` | architectureとthreadingのreview、他frameworkからの移植、middlewareとWebの統合、coding agent導入 |

最初にどのPlaybookを使えばよいか分からない場合は [`START-HERE.md`](START-HERE.md) を使ってください。

## 前提とするQt version

PlaybookはQt 6.5以降を主な対象とします。Qt 5.15、Qt 6.0〜6.4、Qt 6.5〜6.9、Qt 6.10以降で挙動やlog文言が異なる箇所は、それぞれ書き分けています。判定に使う文言は、対象versionのsourceで確認したものだけを使います。検証に使ったQt versionは、5.15.19、6.5.3、6.8.3、6.9.3、6.10.2（sourceの照合）と6.11.2（手元での実行）です。Playbookごとにどこまで確かめたか（検証状況の4区分）は`INDEX.md`にあります。それより古いQtは`support/legacy-qt-support.md`で扱います。

## license

このrepositoryの文書はCC BY 4.0で提供します。詳細は [`LICENSE.md`](LICENSE.md) を参照してください。
