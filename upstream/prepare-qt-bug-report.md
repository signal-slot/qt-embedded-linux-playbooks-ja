# Qtへの高品質なbug reportを作る

## 目的
Qt maintainerが追加の質問なしに再現・判断できるbug report本文と添付物を作り、userの承認後にbugreports.qt.ioへ投稿できる状態にする。

## 前提条件
- 製品非依存の最小reproducerがあり、`upstream/prepare-minimal-reproducer.md`の判定基準を満たしている。無い場合はそのPlaybookを先に実行する。
- reproducerに含まれる製品code由来の行と、Environmentや添付logに出る環境情報について、公開してよいという承認記録が`decision-log.md`にある。userが組織に属する場合は、userの承認に加えて`COMMON.md`の「承認が必要な操作」にある組織の承認（上長、法務・知財、必要なら顧客とSoC vendor）の承認者と日付が要る。無い場合はstep 2で承認を得る。
- 最新のQt release、またはdev branchのbuildで再現を確認できる。古いLTSだけでの確認では報告しない。確認できない場合は「未判定」として扱う。
- targetのQPA/graphics backend（target機器のeglfs、wayland、またはuserが許可したhostの画面でのxcb、wayland）での再現結果がある。開発PCのoffscreenとvncは検証用のpluginで、vncではQt Quickがsoftware adaptationで描くので、そこで見た描画の不具合はsoftware rendererの挙動である（`COMMON.md`の「証拠の保存」）。offscreenかvncでしか確認していない場合は、Descriptionの`Environment:`に`reproduced only with QT_QPA_PLATFORM=offscreen`（vncなら`vnc`）と明記し、判定を「未判定」とする。`vncgl`のようにupstreamのQtに無いQPA pluginでの結果は再現環境として書かない。
- userの組織がQtのcommercial licenseeかどうかを確認する。user本人が知らない場合は、社内のQt license管理者（Qt Accountの管理者）に確認してもらう（`GLOSSARY.md`の「Support Center」）。commercial licenseeは、Qt Accountから使えるSupport Center（https://account.qt.io/support ）での報告を第一候補にする。ただし、対象versionのsupport状態と顧客の契約（標準、ES、ESM、PSM）を出典付きで`decision-log.md`に書き、契約が対象versionを含む場合に限る（Qt 5.15は2025-05-26、Qt 6.5は2026-04-03に標準supportが終了した（`GLOSSARY.md`の「Support Center」）。https://www.qt.io/blog/extended-security-maintenance-for-qt-5.15-begins-may-2025 、2026-10-14参照。確認の手順は`support/legacy-qt-support.md`のstep 6）。support teamがworkaroundの提案と、userに代わるJira taskの作成を行う（Reporting Bugs「Reporting bugs as a commercial customer」、https://wiki.qt.io/Reporting_Bugs 、2026-10-14参照）。commercial-onlyのLTS（公開tagの無いpatch release）でしか再現しない案件は、公開trackerでは最新releaseかdevでの再現が求められるので、Support Center経由にする。`upstream/prepare-minimal-reproducer.md`で作る最小reproducerは、Standard Supportが求める「minimal reproducer applications」（`GLOSSARY.md`の「Support Center」）にも合うので、Support Centerへ出す材料にもなる。
- leakの報告では、最小reproducerでの周期ごとの増分（同じ周期の定義で3試行）と、増分に対応するheaptrackの周期ごとの差分を添える。終了時のLSan報告だけでは報告しない。LSanは、Qtのglobal static、fontconfig、Mesaのようにprocess寿命で一度だけ確保されるallocationも終了時に報告するので、application frameが無いことだけではQt本体のleakの根拠にならない。
- 同じcomponentへのuserのopenなreportが3件を超えている場合は、新しいreportを投稿しない。これはQt Projectの規則ではなく、このPlaybook集の独自の上限である（`COMMON-QT.md`の「upstreamへの投稿に関する規則」）。重複検索（step 3）の結果と合わせてuserに確認してもらう。
- bugreports.qt.ioへの投稿は`COMMON.md`の「承認が必要な操作」である。本文作成までを行い、投稿前に停止する。投稿（Jiraのsubmit）はuserが自分のQt Accountで行う。投稿にはQt Account（https://account.qt.io ）が要る（Reporting Bugs、https://wiki.qt.io/Reporting_Bugs 、2026-10-14参照）。投稿後にmaintainerの質問へ答え、Need More Infoへ返答する人（監視責任者）をuserが決められない場合は投稿しない。
- security案件の定義と扱いは`COMMON-QT.md`の「security案件の扱い」に従う。

## 入力
- `upstream/prepare-minimal-reproducer.md`の報告と、`repro.tar.gz`、`README.md`、`environment.yaml`、`repro-env.log`、`measurements.csv`、`decision-log.md`。
- 再現したversionと再現しないversion（`upstream/investigate-upstream-regression.md`を実行済みなら`introducing-commit.md`）。
- Qt sourceの該当位置（`debugging/investigate-qt-framework-bug.md`でsource根拠がある場合のみ）。
- 見つかっているworkaround。

## 実行手順
1. 出力先と変数を初期化し、security案件に当たるかを判定する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/prepare-qt-bug-report"; mkdir -p "$EV"
   : "${SCRATCH:?}" "${REPRO:?}"     # 絶対path。REPROは展開したreproducerのdirectory
   ```
   `COMMON-QT.md`の「security案件の扱い」の定義に該当する場合は、公開reportを作らず、非公開の報告文を`$EV/security-report.md`に作り、停止してuserへpathを示す。reproducerの入力がapplication自身のcodeからしか与えられない場合（例: application側のlifetime bugによるuse-after-free）は通常のbugとして扱う。到達する関数のfileの先頭に`Qt-Security score:critical`があるかを判定材料に加え、判断に迷う場合は該当として扱う。送信先、送信者（組織のsecurity窓口、無ければuser）、受領確認の期限は`COMMON.md`に従う。このPlaybookの差分として、報告文は次の構成にする。
   - 再現で確認した事実（再現手順、入力、観測した結果、version）
   - agentの推定（影響範囲、到達条件、severityの見当）。事実と別の節にする。
   - 影響評価をAI（tool名とmodel名）が作成したこと、送信前にuserが自分で影響評価を確認したかどうか
   security影響が無いと判定された場合は通常のbugとして公開trackerへ回されるので、このPlaybookのstep 2へ戻る。
2. 開示可否の承認を確認する。`<evidence-root>/prepare-minimal-reproducer/decision-log.md`に製品code由来の行の開示についての承認記録があるかを確認する。無い場合は、reproducerの全fileの一覧と`copied-from-product.md`をuserへ示して承認を求め、承認者、日時、発言の引用を`decision-log.md`に書く。userが組織に属する場合は、組織の承認（`COMMON.md`の「承認が必要な操作」）の承認者と日付も書く。Environmentと添付logに出るSoC、BSP、vendor driverの情報は、step 6で一般化した後の内容を承認の対象にする。承認が得られない場合は、本文と添付を作らずに中断する。
3. 重複を検索する。bugreports.qt.ioの検索でJQLを使い、結果のissue番号、状態、参照日時を`evidence.md`に書く。
   ```text
   project = QTBUG AND text ~ "<class名> <症状>" ORDER BY updated DESC
   project = QTBUG AND component = "<component名>" AND text ~ "<症状>"
   ```
   component名は画面の選択肢から選ぶ。Componentはmoduleと一致しないことがある（Qt Coreには複数のsub-componentがある）。既存issueがあれば新規作成せず、commentとVoteを付ける方が修正されやすいとされている（Reporting Bugs、https://wiki.qt.io/Reporting_Bugs 、2026-10-14参照）。同じ問題のissueが開いていれば、新規報告ではなくそのissueへのcomment案を作る。閉じていてfix versionより新しい版で再現するなら、新規報告に「`QTBUG-<番号>`の再発」と書く。
4. 再現versionを揃える。最新release（installer版）またはdevのdeveloper buildを必ず含め、同じreproducerを各versionでbuildして実行する。
   ```bash
   set -o pipefail
   for q in /opt/Qt/6.5.3/gcc_64 /opt/Qt/<最新release>/gcc_64; do      # devで確認する場合は <dev build>/qtbase を加える
     v=$(basename "$(dirname "$q")"); B="$SCRATCH/repro-build-$v"
     cmake -S "$REPRO" -B "$B" -DCMAKE_PREFIX_PATH="$q" > "$EV/configure-$v.log" 2>&1 && cmake --build "$B" > "$EV/build-$v.log" 2>&1 || { echo "$v build failed"; continue; }
     QT_QPA_PLATFORM=offscreen timeout 60 "$B/repro" > "$EV/run-$v.log" 2>&1; echo "$v exit=$?" | tee -a "$EV/versions-raw.txt"
   done
   ```
   reproducerがQML単体の場合は、buildの2行を省き、`QT_QPA_PLATFORM=offscreen timeout 60 "$q/bin/qml" "$REPRO"/*.qml`で実行し、`"$q/bin/qml" --version`の出力を`versions-raw.txt`に足す。上のloopは開発PCでのversion比較で、offscreenを使う。targetのQPAでの再現は、target機器（eglfs、wayland）か、userが許可したhostの画面（xcb、wayland）で同じreproducerを実行して確かめ、QPA名、`qtdiag`の出力、Qt Quickを使う場合は`QSG_INFO=1`の出力を`$EV/target-run.log`に保存する。`exit=124`はtimeoutであり、判定方法に従って再現か非再現かを別に判定する。versionごとの再現有無を、QPAの列を付けて`versions.md`に表で書く。最新releaseとdevのどちらでも確認できない場合は、step 9の本文に確認していない旨を書き、判定を「未判定」とする。Qt 5.15で確認した場合は`qmake -query QT_VERSION`の値も書く。
5. crashの場合はbacktraceを取る。
   ```bash
   QT_QPA_PLATFORM=offscreen timeout 300 gdb -batch -ex run -ex bt --args "$SCRATCH/repro-build-<version>/repro" > "$EV/backtrace.txt" 2>&1; echo "gdb exit=$?"
   ```
   `exit=124`はtimeoutで、crashしなかったことを意味する。Qt debug symbolが無い場合は、frameにQt関数名が出ていることだけ確認し、symbol無しの旨を本文に書く。
6. logを添付用に整える。`repro-env.log`、`backtrace.txt`、`target-run.log`（`qtdiag`、`QSG_INFO=1`の出力）から、user名、hostname、path中の個人名、顧客名をmaskする。SoC、BSP、未発表hardwareの名前とversion、NDA下のvendor driverの情報（`GL_RENDERER`、`GL_VERSION`、`qtdiag`のGPU行、`dmesg`/`lsmod`のvendor名）は`COMMON.md`の「秘密情報のmask」に従って「ARM Mali系GPU、vendor製GLES 3.2 driver」のように一般化し、一般化した旨をlogの先頭とDescriptionの`Environment:`に書く。maskと一般化した箇所の種類を`evidence.md`に書く。
   ```bash
   grep -n -E "/home/[^/]+|$(hostname)" "$EV/repro-env.log" "$EV/backtrace.txt" > "$EV/identifiers.txt"; echo "grep exit=$?"   # 1=hit無し
   grep -n -i -E "GL_RENDERER|GL_VERSION|<SoC名>|<BSP名>|<vendor名>" "$EV/repro-env.log" "$EV/target-run.log" > "$EV/vendor-lines.txt"; echo "grep exit=$?"   # hitした行を一般化する
   ```
   対象fileが存在しない場合はgrepがexit 2になるので、hit無しとは扱わない。
7. 記載項目を決める。bugreports.qt.ioの入力項目に対応させて`bug-report.md`に書く。field名はJiraの実際の名前に合わせる（`https://bugreports.qt.io/rest/api/2/field`の値。`versions`=Affects versions、`customfield_11358`=Last Working Versions、`components`=Components、`customfield_10124`=Platform/s、`fixVersions`=Fix versions、`environment`=Environment）。記載内容の規則はReporting Bugs（https://wiki.qt.io/Reporting_Bugs 、2026-10-14参照）に従う。報告は英語で書く。
   | 項目 | 書く内容 |
   |---|---|
   | Project | Qt（QTBUG）。Qt Creatorは QTCREATORBUG、Qt Design Studioは QDS |
   | Issue Type | Bug。documentedな仕様への機能要望なら Suggestion。告知済みの意図的な挙動変更への異論はSuggestionにせず、元のGerrit changeかJira issueへのcommentにする |
   | Summary | class名または module名 + 条件 + 結果。例: `QQuickTextInput: cursor disappears after setText() while IME is active` |
   | Affects versions | 再現を確認したversionすべて。現行minor versionでないなら現行minorでも確認する |
   | Last Working Versions | regressionの場合は必ず埋める。動いていた最新のversion。空欄ならregressionとして扱われない。Summaryの先頭の`[REG <x> -> <y>]`は任意（Reporting Bugsはこのfieldが旧来の書き方を置き換えたとするが、trackerでは今も広く使われている） |
   | Components | 症状のmodule。選択肢に無い場合は近いもの |
   | Platform/s | 特定platformだけで起きる場合に選ぶ。全platformなら空欄か"All"、不明なら空欄 |
   | Environment | OS、window manager、compiler、Qt package名またはgitのbranchとcommit ID。graphics、High DPI、multi screenの問題は`qtdiag`の出力（5.3.0以降）を添付する。SoC、BSP、vendor driverはstep 6で一般化した名前で書き、一般化した旨を書く |
   | Assignee | 既定の"Automatic"のまま変えない |
   | Description | 下記の構成 |
   | Attachment | `repro.tar.gz`（QML単体のreproducerなら`.qml` file 1つ）、`backtrace.txt`、`repro-env.log`、targetでの`qtdiag`出力（step 6でSoC/BSP/driverを一般化したもの）。leakなら周期ごとの増分の表（3試行）とheaptrackの周期ごとの差分。Reporting Bugsの規約では、archiveとその中のdirectoryとprojectをissue名（例: `QTBUG-424242.tgz`）にし、build treeを含めない。番号は作成後に決まるので、作成後に`upstream/prepare-minimal-reproducer.md`の手順でdirectory名とproject名を`QTBUG-<番号>`へ改名してから添付する手順をuserに渡す。stack trace、program output、source codeは画像でなくtextで添付する |
8. Descriptionを書く。maintainerが最初に読むのはSteps、Expected、Actual、Environmentの4つで、それ以外が長いと読まれない（経験則）。先頭の4項目を必須として固定し、他の項目は各1行に抑える。
   ```text
   Steps to reproduce:
   1. Build the attached reproducer with Qt <version> (cmake -S . -B build -DCMAKE_PREFIX_PATH=...)
   2. Run ./build/repro
   Expected: <1文>
   Actual: <1文、log文言やexit codeを含む>
   Environment: Linux (<distribution>), <compiler>, QPA <target platform>, QSG_RHI_BACKEND=<backend>

   Reproducibility: <再現回数>/<試行回数> runs
   Regression: reproduces with <versions>, does not reproduce with <versions>
   Why not application code: <1文。例: only Qt classes are used, ASan clean, documented contract at <doc URL> says ...>
   Workaround: <1文。無ければ "none found">

   Analysis (unverified):
   <source位置（https://code.qt.io のURL）と、そのcodeが何をしているかの事実、原因の見当。仮説であることを明示する>

   This report was prepared with the help of <tool名> [model名]. <監視責任者の名前> will answer follow-up questions.
   ```
   必須はSteps to reproduce、Expected、Actual、Environmentの4項目である。Reproducibility、Regression、Why not application code、Workaroundは各1行にし、該当しないRegressionは行ごと省く。`Why not application code:`は1行でも省かない（Reporting BugsのSSCE「Correct: Verify and describe why the bug is not in customer code.」）。`Analysis (unverified):`節は、確認したsource位置がある場合だけ書き、無ければ節ごと省く。原因の推測はこの節にだけ書き、必須4項目には混ぜない。Reporting Bugsは「If you have an idea where the bug could be, explain it.」とし、原因の見当とsource位置の提示を歓迎している。offscreenかvncでしか確認していない場合は、`Environment:`の行末に`; reproduced only with QT_QPA_PLATFORM=offscreen`（vncなら`vnc`）と書く。導入commitが分かっている場合は`Regression:`にcommit hashとGerrit URLを書く。AI toolの利用と監視責任者の行は、userが文言を確認してから残す。
9. workaroundを検証する。環境変数やAPI呼び出しの回避策を見つけた場合は、reproducerで効果を確認し、確認したcommandと結果を`evidence.md`に書く。確認していない回避策は書かない。
10. 本文を点検する。
    - `bug-report.md`と添付logにmask対象（顧客名、製品codename、個人名、hostname、IP、一般化前のSoC/BSP/driverの名前とversion）が無いことを`grep`で確認し、grepの終了code（1=hit無し）を`evidence.md`に書く。
    - 添付fileが`README.md`の手順どおりにbuildできることを、`repro.tar.gz`を`$SCRATCH`の新しいdirectoryへ展開して再確認する。
    - 推測を表す表現（「おそらく」「〜と思われる」「probably」「might be caused」）が、`Analysis (unverified):`より前の節に無いことを確認する。
      ```bash
      sed '/^Analysis (unverified):/,$d' "$EV/bug-report.md" | grep -n -i -E "probably|might be caused|おそらく|と思われる"; echo "grep exit=$?"   # 1=hit無し
      ```
11. 投稿の準備を渡す。`bug-report.md`の内容と添付file一覧をuserへ示す。投稿（Jiraのsubmit）はuserが自分のaccountで行う。あわせて、投稿後の監視責任者（人の名前）と、Need More Infoへの返答手順を`post-submit.md`に書く。
    - maintainerが状態を「Need More Info」にしたら、監視責任者がcommentで情報を追加し、「Provide Missing Info」transitionで「Reported」へ戻す。Need More Infoのままのreportは自動でcloseされることがある（Reporting Bugs、https://wiki.qt.io/Reporting_Bugs 、2026-10-14参照）。
    - 追加情報を作るために調査が必要な場合は、maintainerのcomment本文を入力にして、このPlaybookか「次のPlaybook」の該当Playbookを再実行する。
    - agentはJiraへcommentもtransitionも行わない。
    userから投稿した旨の連絡を受けたら、投稿の記録（投稿者、日時、発言の引用）を `decision-log.md` に、発行された `QTBUG-<番号>` とURLを `evidence.md` に書く。userが投稿しない場合は、本文を成果物として報告する。

## 判定基準
- pass: `bug-report.md`に記載項目の表のすべてが埋まり、Descriptionの先頭にSteps to reproduce、Expected、Actual、Environmentの4項目があり、他の項目が各1行で、添付reproducerが別directoryでbuild・再現できた。
- pass: `versions.md`に、最新releaseまたはdevでの再現結果と、非再現version（または「他versionは未検証」）があり、targetのQPA/backendでの再現結果と`qtdiag`の出力がある。
- pass: Descriptionに`Why not application code:`があり、推測が`Analysis (unverified):`節にだけある。
- pass: `post-submit.md`に監視責任者（人）とNeed More Infoへの返答手順がある。
- pass: 重複検索の結果と参照日時が`evidence.md`にある。
- pass: 製品code由来の行と環境情報の開示についてuserの承認記録が`decision-log.md`にあり、userが組織に属する場合は組織の承認者と日付もある。製品code由来の行が無い場合も、環境情報の承認は要る。
- pass: leakの報告では、最小reproducerでの周期ごとの増分（3試行）とheaptrackの周期ごとの差分が添付にある。
- fail: reproducerが製品依存を含む、または添付fileにmask漏れがある。
- fail: security該当なのに公開report本文を作った。
- fail: leakを終了時のLSan報告だけを根拠に報告しようとしている。
- 未判定: 最新releaseとdevのどちらでも再現確認ができない（環境が無い）。本文に未検証の旨を書いて報告する。
- 未判定: offscreenかvncでしか再現を確認していない。Descriptionの`Environment:`に`reproduced only with QT_QPA_PLATFORM=<plugin>`と書いて報告する。
- 人が確認する3点:
  - `versions.md`に最新releaseかdevの行があり、QPAの列がtargetのQPA（eglfs、wayland等）か。offscreen/vncだけならDescriptionの`Environment:`に`reproduced only with`があるか。
  - `bug-report.md`と添付logを開き、顧客名、codename、一般化前のSoC/BSP/driverの名前が無いか（`vendor-lines.txt`と`identifiers.txt`のhitが一般化済みか）。
  - （PMが確認できる点）`decision-log.md`に、userと組織の承認者・日付と、投稿後の監視責任者の名前があるか。

## 証拠
- `<evidence-root>/prepare-qt-bug-report/`
  - `environment.yaml`: 前Playbookから引き継ぎ、追加で確認したversionを追記する。必須。
  - `evidence.md`: JQLと検索結果、version別の実行出力、mask箇所、点検grepの終了code、投稿後のissue URL。必須。
  - `decision-log.md`: commercial licenseeの場合の対象versionのsupport状態と契約（出典付き）、開示可否と投稿の承認記録、新規報告かcomment追記か、Component選定、Suggestion/Bugの判断、workaroundの採否。必須。
  - `measurements.csv`: 前Playbookから引き継いだ再現率と、追加で実行したversion別の結果。必須。
  - `bug-report.md`: 投稿本文。
  - `versions.md`、`versions-raw.txt`: version別再現表とその元出力。
  - `backtrace.txt`、`repro-env.log`: mask済み添付log。
  - `security-report.md`: security該当時のみ。事実と推定を分け、AIが作成したことを明記した非公開の報告文。
  - `target-run.log`: targetのQPAでの実行出力、`qtdiag`、`QSG_INFO=1`の出力。
  - `post-submit.md`: 監視責任者とNeed More Infoへの返答手順。
  - `vendor-lines.txt`、`identifiers.txt`: step 6のmaskと一般化の対象行。

### 根拠（source位置）
- 検証状況: source照合済み。
- Jiraのfield ID: `https://bugreports.qt.io/rest/api/2/field`は2026-10-14時点で`https://qt-project.atlassian.net/rest/api/2/field`へredirectされ、上記の対応だった。
- Qt Accountが要ること、commercial customerはSupport Centerを使えること、archiveの命名規約、Need More Infoの扱い: Reporting Bugs（https://wiki.qt.io/Reporting_Bugs 、2026-10-14参照）。
- security issueの送信先と受領確認の期限: QUIP 15（https://code.qt.io/cgit/meta/quips.git/plain/quip-0015-Security-Policy.rst 、2026-10-14参照）。扱いの詳細は`COMMON-QT.md`の「security案件の扱い」。

## 終了条件
- 完了: 判定基準のpassを満たし、`bug-report.md`と添付fileが保存されている。
- 中断: security該当。`security-report.md`を作り、公開せずuserへ報告する。
- 中断: userが製品code由来の行の開示を承認しない。
- 中断: 重複issueが開いており、新規報告が不要と判断した。comment案を成果物として報告する。
- 中断: 監視責任者が決まらない、またはuserの同じcomponentへのopenなreportが3件を超えている。本文を成果物として報告し、投稿しない。
- escalation: 挙動が意図的な仕様かbugか判断できず、BugとSuggestionのどちらで出すか決められない。`[ChangeLog]`等で告知済みの意図的変更と分かった場合はSuggestionを出さず、`upstream/investigate-upstream-regression.md`の方針で元change/issueへのcomment案にする。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜6時間（devのdeveloper buildで再現versionを揃える場合はその時間を加える）、人の指示と確認 1〜2時間（本文の点検と投稿）、承認待ちの暦日 1〜5日（開示可否と監視責任者の決定）、投稿後のreview対応の暦日 1〜8週間（Playbook独自の目安。maintainerのtriageと質問への回答）。crashのbacktrace取得と複数versionでの再現確認の要否で大きく変わる。

## 成果物
- `COMMON.md`の顧客向け要約8行と報告8項目。このPlaybookでの読み替え: 1行目=投稿できる状態か、2行目=Qt本体のbugと言える根拠の段階、3行目=製品側の暫定策、4行目=修正がどのQt versionで得られる見込みか（商用／OSS）、5行目=投稿後の応答待ちの見込み期間と監視の工数、6行目=risk上位3つ（顧客情報の流出、対応されないまま）、7行目=投稿するか（組織の承認者）、8行目=担当、投稿後の監視責任者、次の報告日。
- `bug-report.md`の全文と添付file一覧。
- 重複候補issueと、新規報告とする理由。
- `post-submit.md`（監視責任者、Need More Infoへの「Provide Missing Info」での返答手順）。投稿後の責任はuserにあると明記する。
- userが投稿した場合はissue URL、未投稿なら投稿に必要な確認事項。

## 次のPlaybook
- maintainerがNeed More Infoにした場合は、comment本文を入力にしてこのPlaybookをstep 4から再実行し、追記案を作る。監視責任者がcommentを書き、「Provide Missing Info」で戻す。target QPAでの再現や`qtdiag`を求められた場合は、targetで実行した結果を`target-run.log`に足す。
- maintainerから情報追加を求められ、regression範囲が必要になった場合は`upstream/investigate-upstream-regression.md`へ。reproducerと`versions.md`を引き継ぐ。
- 製品のreleaseをupstream fixまで待てず、fixを自分で作る場合は`upstream/prepare-qt-patch.md`へ。issue URL（`Fixes:`に使う）、reproducer、source位置を引き継ぐ。できたpatchを製品Qtに保持する場合は、その後`support/maintain-private-qt-patchset.md`へ移る。
- upstream fixを待つ間、製品側でworkaroundだけを使う場合は、issue URLとworkaroundの検証結果を報告に書いて終える。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
