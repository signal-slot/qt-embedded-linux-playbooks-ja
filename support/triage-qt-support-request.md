# Qt技術相談を一次切り分けする

## 目的
曖昧な相談を、環境と再現条件が特定された問題定義に変換し、分類して次に使うPlaybookを決める。

## 前提条件
- 相談内容（文章、chat、ticket）を読める。
- 対象repositoryと実行環境にアクセスできる場合は、不足情報をagent自身で取得する。アクセスできない場合は、取得できない項目を「userに確認」として残す。
- このPlaybookでは修正を行わない。変更するのはevidence directoryだけである。

## 入力
- 相談の原文。
- 対象repositoryのpath、build directory、実行環境（分かる範囲）。
- 相談者が既に試したこと。

## 実行手順
1. 相談の原文から、次のchecklistを埋める。原文に無い項目は「不明」と書く。
   | 項目 | 内容 |
   |---|---|
   | 症状 | 何が起きるか。error文言、画面の状態、exit code |
   | 期待 | 本来どうなるべきか |
   | Qt version | 数値。取得元（installer/distribution/Yocto/自前build） |
   | platform | OS、version、architecture、target機器 |
   | QPA / backend | xcb、wayland、eglfs、windows、cocoa。Qt QuickならRHI backend |
   | 再現手順 | 操作の列。自動化の有無 |
   | 頻度 | N回中M回。初回のみか、特定操作後か |
   | recent change | 直前に変えたもの（code、Qt version、OS、driver、toolchain） |
   | log | 既に取れているlog、backtrace、screenshot |
   | 影響 | 開発中か、production機器か、顧客報告か |
   | 期限 | 量産判定、release、監査、顧客への回答の日付。日付が無ければ「不明」 |
   | 止まっている業務 | 出荷、量産試験、顧客の受け入れ試験、開発のどれが止まっているか |
   | Qt license | userの組織がcommercial licenseeか（Support Centerを使えるか）。userが知らなければ、社内のQt license管理者（Qt Accountの管理者）に確認してもらう |
   | support状態と契約 | 対象Qt versionがThe Qt Companyの標準supportの期間内か、顧客の契約がStandard、Premium、Install Support、Small Business、Extended Support、Extended Security Maintenance（ESM）、Premium Security Maintenance（PSM）のどれか。出典（URLと参照日）を付ける。種類と期間の現行値は`GLOSSARY.md`の「Support Center」と「LTS」にある。例: Qt 5.15の標準supportは2025-05-26（subscription保有者）に、Qt 6.5は2026-04-03に終了し、Qt 6.8の商用LTSは2029年10月まで（https://www.qt.io/development/qt-framework/maintenance-periods 、https://www.qt.io/development/qt-framework/security-maintenance 、2026-10-14参照。実行時に取り直す） |
2. 環境にアクセスできる場合、不明の項目をagentが取得する。Qt toolのPATHは先に`COMMON-QT.md`の「host上のQt tool」に従って決める。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/triage-qt-support-request"; mkdir -p "$EV"
   APP="${APP:?}"                         # 相談対象のapplicationの絶対path
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON.mdの規則
   qmake -query QT_VERSION
   qtpaths --qt-version
   c++ --version | head -1
   uname -srm; cat /etc/os-release | head -2
   echo "QT_QPA_PLATFORM=${QT_QPA_PLATFORM:-<unset>}"
   git -C <repo> log --oneline -10
   git -C <repo> status --short | head
   ```
   `qmake -query QT_VERSION`はQt 5.15（Qt 6は`qmake6`）、`qtpaths --qt-version`はQt 6で使う。結果を`environment.yaml`に書く。production機器や顧客機器への接続はuserの承認が必要で、承認が無ければ「不明」のまま進める。
3. 利用可能なQPA pluginと、実際に選ばれるpluginを確認する。applicationはGUIを開いたまま終わらないことがあるので、すべての起動に`timeout`を付ける。
   ```bash
   QT_QPA_PLATFORM=nonexistent timeout 30 "$APP" > "$EV/qpa-list.log" 2>&1; echo "exit=$?"
   grep -A1 "Available platform plugins" "$EV/qpa-list.log"
   QT_QPA_PLATFORM=offscreen QT_LOGGING_RULES="qt.qpa.*=true" timeout 30 "$APP" > "$EV/qpa-log.log" 2>&1; echo "exit=$?"
   QT_QPA_PLATFORM=offscreen QT_DEBUG_PLUGINS=1 timeout 30 "$APP" > "$EV/plugins.log" 2>&1; echo "exit=$?"
   grep -E "(^|[^n])loaded library" "$EV/plugins.log" | sort -u
   ```
   開発PCでの起動は`COMMON.md`の規則に従う。hostの画面（xcb、wayland）を使わず、`offscreen`で起動する。相談者の環境で実際に選ばれるQPAとbackendは、この起動では分からないので、相談者のlogか、承認を得たtarget機器での実行で確認する。描画を見る必要がある場合は`QT_QPA_PLATFORM=vnc:port=5901`を使う。`exit=124`はtimeoutで終了させたことを示し、起動成功とは扱わない。platform pluginがloadできたかは、`scripts/check_plugin_load.sh`の`result=pass`で別に判定する（logはscriptの冒頭commentの環境変数で取る）。Qt Quickの場合は`QT_QPA_PLATFORM=offscreen QSG_INFO=1 timeout 30 "$APP" > "$EV/sg-info.log" 2>&1`の後に`grep -i "backend" "$EV/sg-info.log"`でbackendを記録する。Qt 6.5以降は`Creating QRhi with backend <名前>`、Qt 6.0〜6.4とQt 5.15（`QSG_RHI=1`のとき）は`Using QRhi with backend <名前>`を出す。software backendが選ばれた場合は、Qt 5.15/6.5〜6.10とも`Loading backend software`が出る（source位置は根拠節）。一致が0件の場合は、backendを「未判定」と書く。出力はmaskして`triage-run.log`に保存する。
4. 再現を試みる。再現手順があるなら最大10回実行し、頻度を数える。
   ```bash
   set -o pipefail
   for i in $(seq 1 10); do
     QT_QPA_PLATFORM=offscreen timeout 30 "$APP" <args> > "$EV/run-$i.log" 2>&1
     rc=$?; echo "run=$i exit=$rc" | tee -a "$EV/triage-run.log"
     echo "repro,count,$i,$rc,QT_QPA_PLATFORM=offscreen,raw,$(date -Is)" >> "$EV/measurements.csv"
   done
   ```
   `exit=124`はtimeoutで、再現か非再現かは症状の判定方法（crashのsignal、log文言等）で各runのlogから別に判定する。再現回数を`evidence.md`に書く。`measurements.csv`の列は`COMMON.md`の定義に従う。GUI操作が必要で自動化できない場合は、`QT_QPA_PLATFORM=vnc:port=5901`で起動してuserにVNC viewerで操作してもらうか、userの許可を得てhostの画面で手順を1回実行し、観測結果を`evidence.md`に書く。実行できない場合は「未再現（理由）」と書く。
5. 症状を分類する。複数に当たる場合は、最初に観測される症状で分類し、他を`decision-log.md`に書く。
   | 分類 | 判定材料 | route先Playbook |
   |---|---|---|
   | 相談が設計・方針の話 | 症状が無く、選択や見積もりを求めている | `consulting/technical-discovery.md`、`consulting/estimate-qt-work.md` |
   | 仕様・使い方 | documentedな仕様についての質問、APIの使い方の質問。期待と違う挙動が、対象versionのclass documentation、platform notes、「not supported」と書かれた構成のいずれかで説明できる | Playbookなし。対象versionのdocumentationの該当箇所（URLとsection）を`problem-statement.md`に書いてuserへ示す。bug trackerへは行かせない。追加の質問はQt Forumやmailing list（https://wiki.qt.io/Qt_Contribution_Guidelines 、2026-10-14参照）の領分である |
   | 環境構築 | Qt未導入、SDK/toolchainが無い | `environment/setup-development-environment.md`、`environment/setup-cross-compilation.md`、`environment/setup-yocto-qt.md` |
   | build失敗 | compile/link/cmake/qmakeのerror | `debugging/investigate-build-failure.md`（build環境自体が壊れていれば`environment/fix-qt-build-environment.md`） |
   | crash | signal、abort、`ASSERT:`出力 | `debugging/investigate-crash.md` |
   | hang / UI freeze | 応答なし、event loopが止まる | `debugging/investigate-hang-or-ui-freeze.md` |
   | 描画異常 | 表示崩れ、黒画面、flicker | `debugging/investigate-rendering-problem.md`（eglfs/waylandなら`embedded/eglfs-debugging.md`、`embedded/wayland-debugging.md`） |
   | memory増加 | RSSが増え続ける | `debugging/investigate-memory-leak.md` |
   | 性能 | 遅い、frame落ち、起動が遅い、入力遅延 | `performance/performance-investigation.md` |
   | test失敗 | autotest/CIのfail | `testing/investigate-test-failures.md` |
   | The Qt CompanyのSupport Centerへの問い合わせ | userの組織がcommercial licenseeで、step 1の「support状態と契約」が対象versionを含み、Qt本体のbug疑い、commercial-onlyのLTSでしか再現しない問題、商用module、commercial-onlyのfixの有無のいずれか | Playbookなし。Support Center（`GLOSSARY.md`の「Support Center」、https://account.qt.io/support ）への問い合わせ案（症状、環境、再現手順、試したこと）を`problem-statement.md`に作る。Standard Supportの範囲はminimal reproducer applicationとTier 1 deviceのpre-built imageで、source build、Tier 2 device、改変したQt、application全体の解析はPremium Supportの範囲である（`GLOSSARY.md`の「Support Center」）。custom BSPや自前buildのQtでの問題は、契約の種類と合わせて範囲に入るかを問い合わせ案に書く。送信は外部への送信なので、組織の承認（`COMMON.md`の「承認が必要な操作」）を得てuserが行う。Qt本体のbug疑いなら、並行して下の行のPlaybookで材料を集めてよい |
   | Qt本体のbug疑い | application codeを除外した最小sampleでも再現し、documentedな制約（仕様・使い方の行）に該当しない。stackがQt内部で止まることだけでは当てはめない（`START-HERE.md`の移行条件） | userの組織がcommercial licenseeなら、まず上の行の問い合わせ案を作る。そのうえで`debugging/investigate-qt-framework-bug.md`（再現に製品全体が必要なら先に`upstream/prepare-minimal-reproducer.md`） |
   | multimedia | 音声/動画/GStreamer | `embedded/gstreamer-qt-debugging.md` |
   | 配布・実行環境 | plugin not found、library missing | `deployment/qt-application-deployment.md` |
   | 移行 | Qt 5→6、qmake→CMake、version upgrade | `migration/qt5-to-qt6.md`、`migration/qmake-to-cmake.md`、`migration/qt-version-upgrade.md` |
   | 旧Qtの保守 | EOL version、古いtoolchain | `support/legacy-qt-support.md` |
   | 顧客環境でのみ再現 | 手元で再現せず環境差が疑われる | `environment/reproduce-customer-environment.md` |
   | license・法務 | 商用/LGPLの解釈、LGPLで出荷してよいか、商用へ切り替えるべきか | `consulting/license-technical-facts.md`（法務へ渡す技術的事実をまとめる。判断は法務が行い、agentは結論を書かない） |
   | security | `COMMON-QT.md`の「security案件の扱い」の定義（untrusted入力から到達できるmemory corruption、DoS、情報漏洩、検証の迂回等）に該当する疑い。application自身のcodeからしか到達しないmemory corruptionはcrashの行で扱う | Playbookなし。`COMMON.md`に従い、非公開の報告文を`$EV/security-report.md`に作るまでを行い、userへpathを示す。送信は組織のsecurity窓口（無ければuser）が行う |
6. 暫定策（workaround、`GLOSSARY.md`）の候補を挙げ、reproducerで効果を確かめる。候補は、設定変更（環境変数、`qt.conf`、QPAやbackendの切り替え）、該当機能の回避、application側の迂回（例: 遷移先を`Loader { asynchronous: true }`で先に読む、画像を非同期で読む）、直前の変更を戻す、の順に考える。各候補をstep 4と同じ回数で実行し、再現回数を`measurements.csv`の`condition`列に候補名を入れて記録する。再現回数が0になった候補は「検証済み（開発PC/target、N回中0回）」、試していない候補は「未検証」と書く。暫定策はroot causeの調査と並行して先にuserへ報告し、root causeの確定を待たない。暫定策が製品の仕様や安全に影響する場合は、採用をuserと顧客が決める旨を書く。
7. 問題定義を書く。`problem-statement.md`に、症状（1文）、期待（1文）、環境（`environment.yaml`の要約）、再現手順、頻度、recent change、期限と止まっている業務、分類、route先、暫定策（候補ごとに検証済み／未検証と結果）、不足情報を書く。
   `problem-statement.md`の末尾に、PMが出し先を選ぶための次の2表を置く。出し先を選ぶのはPMであり、社外への送付は承認が必要な操作である（`COMMON.md`の「承認が必要な操作」）。
   | 出し先の候補 | 使える条件（契約の有無、原因の側の見立て） | 期待できる回答時期 | 費用 |
   |---|---|---|---|
   | The Qt CompanyのSupport Center | commercial licenseeで、契約が対象versionを含む。Qt本体の疑い | 公開値: Standard 2営業日、Premium 1営業日（`GLOSSARY.md`の「Support Center」）。実際は契約で確認し、確認できなければ「未確定（確定に必要な作業、担当、確定予定日）」 | 契約内か別途見積もりか（PMが契約で確認） |
   | SoC・BSP vendor | vendorとの支援契約がある。GPU driver、BSP、表示設定の疑い | 契約上の応答期限（あれば）。無ければ「未確定（確定に必要な作業、担当、確定予定日）」 | 契約内か別途見積もりか（PMが契約で確認） |
   | 自社 | 原因がapplicationの疑い、または外部の回答を待てない | step 9の区切り（社内で決める日付） | 社内工数（人日） |
   | The Qt Company Professional Services（https://www.qt.io/qt-professional-services ） / Qt Partner（https://www.qt.io/contact-us/partners ） | Supportの範囲外（custom BSP、full application解析）、社内に経験者がいない | 契約時に決める | 別途見積もり |
   | 外注（社外のconsultant） | 社内に経験者がいない、または期限に人手が足りない | 契約時に決める | 別途見積もり |
   契約状態の確認表は、agentが埋めずに各欄を「PM記入」とし、契約の有無、種類（Standard／Premium／Install Support／Small Business／Extended Support／ESM／PSM）、対象version、期限、更新日、応答時間（公開値: Standard 2営業日、Premium 1営業日。実際は契約で確認）、社内の窓口を列にする。agentはstep 1で分かった値を「参考（出典）」として横に書くだけにする。
   契約上どうなるか（保証、責任分担）はこのPlaybookの対象外だが、契約担当へ渡す材料（再現条件、影響範囲、暫定策、known limitation（既知の制約として出荷する扱い）の候補）は`problem-statement.md`と`deployment/release-readiness.md`の`known-defects.md`を使える、と1行書く。
8. route先Playbookの「前提条件」を読み、満たせない項目を列挙する。満たせない場合は代替Playbookか、userへの確認事項を`decision-log.md`に書く。
9. 期限から調査の区切りを決める。期限が分かる場合は、週単位の計画（例: 1週目でtargetでの測定と暫定策の検証、2週目でroot cause、以降は修正と検証）と、各区切りでuserへ出す判断材料を`decision-log.md`に書く。区切りの長さは経験則による仮置きで、userと合意して書く。
10. 人への相談が必要な分類（license、security、production変更）は、`COMMON.md`の「人間の専門家へ相談すべき条件」の整理項目（問題概要、再現手順、環境、証拠、試したこと）を`problem-statement.md`に揃える。

## 判定基準
- pass: checklistの14項目が、値または「不明（取得できない理由）」で埋まっている。
- pass: `problem-statement.md`の暫定策の欄に、候補ごとの「検証済み（条件と回数）」か「未検証」があるか、候補が無い理由がある。
- pass: `problem-statement.md`に出し先の表と、「PM記入」の欄を持つ契約状態の確認表がある。
- pass: 分類が1つに決まり、route先Playbookのpathが`INDEX.md`に存在する。「仕様・使い方」に分類した場合は、route先の代わりにdocumentationのURLとsectionが`problem-statement.md`にある。
- pass: 再現を試みた結果（頻度、または未再現の理由）が`evidence.md`にあり、実行した場合は各runが`measurements.csv`にある。
- fail: 分類が決まらず、route先が複数のまま。候補と、決めるために必要な情報を報告する。
- 未判定: 環境にアクセスできず、再現も情報取得もできない。userへの確認事項一覧を成果物として報告する。
- 人が確認する3点:
  - `evidence.md`の再現回数が`measurements.csv`の行数と一致し、`exit=124`を再現とも成功とも数えていないか。暫定策で「検証済み」とした候補に、同じ`condition`の行があるか。
  - 分類とroute先の理由が`decision-log.md`にあり、`problem-statement.md`の症状と期待が相談の原文と同じことを言っているか。commercial licenseeならsupport状態と契約の出典と、Support Centerへの問い合わせ案を作るかの判断が書かれているか。
  - （PMが確認できる点）`problem-statement.md`の期限と止まっている業務が空でなく、出し先の表の回答時期が日付か「未確定（担当と確定予定日）」で、契約状態の確認表が自分の確認した値で埋まっているか。

## 証拠
- `<evidence-root>/triage-qt-support-request/`
  - `environment.yaml`: 取得できた環境情報と取得方法。必須。
  - `evidence.md`: 実行command、再現結果、log file path。必須。
  - `decision-log.md`: 分類の判断、複数分類の扱い、route先の選定理由。必須。
  - `problem-statement.md`: 問題定義。期限、止まっている業務、暫定策（検証済み／未検証）、出し先の表、契約状態の確認表を含む。
  - `triage-run.log`: mask済みの実行log。
  - `measurements.csv`: 再現試行の各run（実行した場合）。

### 根拠（source位置）
- 検証状況: source照合済み。
- `Creating QRhi with backend`: 6.10.2 `qtdeclarative/src/quick/scenegraph/qsgrhisupport.cpp:1134`、6.5.3 同file `:1103`、6.8.3 同`:1130`、6.9.3 同`:1134`。`Using QRhi with backend`: 5.15.19 同file `:197`、v6.0.0 同`:219`、v6.4.0 同`:147`。
- `Loading backend software`: 6.5.3/6.8.3 `qsgcontextplugin.cpp:129`、6.9.3/6.10.2 同`:127`、5.15.19 同`:146`。
- supportの種類、範囲、公開の応答時間、Qt 6.5の標準supportの終了、商用LTSの保守期間: `GLOSSARY.md`の「Support Center」と「LTS」（https://www.qt.io/qt-support 、https://www.qt.io/development/qt-framework/maintenance-periods 、2026-10-14参照）。
- Qt 5.15の標準supportの終了日（2025-05-26）とその後の契約形態: qt.io blog「Extended Security Maintenance for Qt 5.15 begins May 2025」（2025-03-12、https://www.qt.io/blog/extended-security-maintenance-for-qt-5.15-begins-may-2025 、2026-10-14参照）。ESMはsecurity patchだけで技術supportを含まず、技術supportはExtended Support（ES）の別契約。
- commercial customerはSupport Centerから報告できる: Reporting Bugs「Reporting bugs as a commercial customer」（https://wiki.qt.io/Reporting_Bugs 、2026-10-14参照）。

## 終了条件
- 完了: 判定基準のpassを満たし、`problem-statement.md`が保存されている。
- 中断: 相談がQtと無関係と判明した。その根拠を報告する。
- 中断: production機器や顧客機器への接続が必要で、承認が得られない。
- escalation: license・法務、security、機能安全に関わる相談。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜6時間（再現の最大10回実行と暫定策の検証を含む）、人の指示と確認 1〜2時間、承認待ちの暦日 0〜5日（production機器や顧客機器への接続の承認）。相談者の環境へagentがアクセスできるかどうかで大きく変わる。

## 成果物
- `COMMON.md`の「顧客向け要約」8行。このPlaybookでの読み替え:
  1. 結論は「問題を特定できた／できない」と分類、再現の有無（N回中M回）。
  2. 原因の側は分類から見た「現時点の見立て」で、確度は低か中にとどめる。
  3. 暫定策は`problem-statement.md`の暫定策の欄から書き、原因が未確定でも先に出す。
  4. 影響範囲は相談のchecklistの「影響」と「止まっている業務」。
  5. いつといくらは、次の区切り（step 9）の日付と、出し先ごとの回答時期（契約上の応答期限、無ければ未確定）。
  6. riskは期限に間に合わない場合に顧客に起きること。
  7. 決めてほしいことは出し先（出し先の表から）と、外部へ送付してよいか。判断者はPM。
  8. 体制は担当、出し先への依頼と回答期限、次の報告日。
- `COMMON.md`の報告8項目（原因の判定は「Unknowns」中心でよい）。
- `problem-statement.md`。
- 分類とroute先Playbook、前提条件の充足状況。
- userへの確認事項一覧。

## 次のPlaybook
- step 5の表のroute先へ移行する。`environment.yaml`、`evidence.md`、`problem-statement.md`、`triage-run.log`を引き継ぐ。
- 再現手順が製品全体に依存し、Qt本体の問題が疑われる場合は`upstream/prepare-minimal-reproducer.md`へ。`debugging/investigate-qt-framework-bug.md`は製品codeを含まない再現を前提条件にしているので、先にreproducerを作る。`measurements.csv`（再現頻度）とQPA/backend情報を引き継ぐ。
- license・法務に分類した場合は`consulting/license-technical-facts.md`へ。`environment.yaml`と`problem-statement.md`を引き継ぐ。
- 分類が決まらず、設計上の疑問が主である場合は`consulting/technical-discovery.md`へ。`problem-statement.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
