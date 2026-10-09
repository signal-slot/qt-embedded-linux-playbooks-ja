# Qt Gerritへ出せるchangeを準備する

## 目的
検証済みのQt本体fixを、Qt Projectのcontribution規約とcommit message規約を満たすchangeへ整え、Gerritへ投稿してよいかをchecklistで判定する。投稿のcommandはuserが自分の端末で実行し、agentはcommit message、投稿command、reviewer候補、投稿後にuserが行う作業の一覧を提示するところまでを行う。

## 前提条件
- `upstream/prepare-qt-patch.md`を完了し、patchと関連autotestが通っている。
- Qt sourceが`init-repository`で取得したgit tree（qt5 superrepoとsubmodule）で、そのpathを`QT_SRC`、developer buildのpathを`QT_BUILD`として絶対pathで指定できる。
- 用語（QUIP、change、patchset、+2、staging、EWS/Sanity bot、`Pick-to:`、CLA、LTSのstrict期間）は`GLOSSARY.md`の「Qt Project」を参照する。本文では定義を繰り返さない。
- `init-repository`はqtrepotoolsを暗黙に追加し、各submoduleへcommit-msg、post-commit、pre-commitのhookをsymlinkで入れる（根拠節）。qtrepotoolsが無いtreeでは、hookとsanitize-commitの確認を「未判定」とする。
- Gerrit（`codereview.qt-project.org`）のaccountと登録済みssh keyはuserが持つ。無い場合はuserがwiki Setting up Gerritの「How to get started」（https://wiki.qt.io/Setting_up_Gerrit 、2026-10-14参照）に従って作る。順序は、Qt Accountを作る（user名は小文字）→codereview.qt-project.orgにQt Accountでlogin→Settings→Profileで氏名とemailを登録→Agreementsで署名（step 2の確認と組織の承認の後）→Settings→SSH Keysに公開鍵を登録、である。agentはuserのaccountへloginせず、credentialにも触れない。Gerritへのssh接続確認（`ssh -p 29418 ... gerrit version`）と投稿（`git push gerrit`、`git gpush`）は、userのssh keyでuserとして認証する操作なので、userが自分の端末で実行する。userがagentに実行させると明示した場合だけ、「userのcredentialでuserとして認証する操作である」と書いて操作ごとに承認を取る（`COMMON.md`の「承認が必要な操作」）。
- 投稿したchangeのreview対応、EWS/Sanity botへの対応、+2後のstagingは投稿者（user）の責任である（Qt Contribution Guidelines「Usually, you are responsible for the integration of your own changes.」、https://wiki.qt.io/Qt_Contribution_Guidelines 、2026-10-14参照）。userがこの作業を引き受けられない場合は投稿しない。
- userが組織に属する場合、投稿には`COMMON.md`の「承認が必要な操作」にある組織の承認（上長、法務・知財、必要なら顧客とSoC vendor）の記録が要る。agentはuserに承認者を尋ね、承認者と日付を`decision-log.md`に書く。userの承認だけでは投稿stepへ進まない。
- 同じuserのopenなGerrit changeが3件を超えている場合は、新しいchangeを準備しても投稿しない。これはQt Projectの規則ではなく、このPlaybook集の独自の上限である（`COMMON-QT.md`の「upstreamへの投稿に関する規則」）。件数はuserに、Gerritの検索`owner:self status:open`の結果で確認してもらう。
- `git fetch`はQt sourceのdownloadに当たるので、承認を得てから行う。Gerrit REST APIの匿名の読み取り（`https://codereview.qt-project.org/changes/?q=...`）は閲覧として扱う。
- `$QT_SRC`内でのlocal commit、amend、rebaseは、`COMMON.md`の例外（自分でcloneしたQt source tree）に当たり承認不要である。対象repository（製品code）へのcommitとは区別し、`decision-log.md`にその旨を書く。

## 入力
- `upstream/prepare-qt-patch.md`の報告と、`<evidence-root>/prepare-qt-patch/`の`environment.yaml`、`evidence.md`、`test-results.md`、`decision-log.md`。
- 対象bugのJira ID（`QTBUG-<番号>`）。無い場合はその旨。
- patchの著作者（commitのauthorになる人）の氏名と、Gerritに登録したemail address。所属（個人の貢献か、業務としての貢献か）と、業務の場合は法務・知財担当と組織の承認者（`COMMON.md`の「承認が必要な操作」）の名前。
- 使ったcoding agentのtool名とmodel名（`Assisted-by:` footerに書く）。
- 対象branch（既定は`dev`）と、backport希望branch。

## 実行手順
1. 出力先と変数を初期化する。以降のcommandは同じshellで実行する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/prepare-gerrit-change"; mkdir -p "$EV"
   : "${QT_SRC:?}" "${QT_BUILD:?}"          # 例: QT_SRC=/work/qt5  QT_BUILD=/work/qt5-build（絶対path）
   MOD="$QT_SRC/qtbase"                      # changeを出すmodule。qtdeclarativeなら "$QT_SRC/qtdeclarative"
   git -C "$MOD" status --short --branch | tee "$EV/git-status.txt"
   ```
   作業branchが`origin/dev`から作られていることを、`git -C "$MOD" rev-list --count origin/dev..HEAD`が自分の作ったcommit数（通常1）と一致することで確認する。version tag（例: `v6.5.3`）の上で作ったbranchでは、stable branch側のcommitが含まれて数が大きくなるので、`upstream/prepare-qt-patch.md`へ戻ってdevの上で作り直す。
2. Contribution Agreementの状態と、業務としての貢献の可否を確認する。agentはGerritへloginしない。CLAの種類は`GLOSSARY.md`の「CLA」を参照する。
   - userに、codereview.qt-project.orgのSettings（右上の歯車）の`Agreements`節で、署名済みagreementの種類（Individual/Corporate）を確認してもらう。
   - 業務として書いたcodeなら、貢献してよいかとagreementの種類は、userではなく組織の法務・知財担当が判断する（`COMMON.md`の「承認が必要な操作」）。法務・知財担当に、会社がCorporate agreementを結ぶか（結ぶ場合は会社側のGerrit group管理者が要る）、個人agreementで業務の貢献をしてよいかを、書面（mail等）で確認してもらう。CLA pageは、業務として貢献する場合に雇用契約を確認するかemployerと相談するよう求めている（"If you are contributing as part of your employment, check your employment agreement or discuss with your employer ..."）。
   - commercial licenseeの社員も同じagreementで貢献できる。CLA pageは、agreementが "enables participation of commercial Qt users in the Qt project" と書いている（https://www.qt.io/community/legal-contribution-agreement-qt 、2026-10-14参照）。会社のcommercial license契約上の制約の有無は法務・知財担当が確認する。
   確認者、日時、agreementの種類、法務・知財担当の回答（書面の所在と引用）を`decision-log.md`に書く。agreementの署名、または業務のcodeについての法務・知財担当の回答をuserが確認できない場合は「未確認」と書き、以降の投稿stepを行わない。業務として書いたcodeに個人のagreementしか無い場合は、法務・知財担当が個人agreementでの業務の貢献を書面で認めたときだけ進める。認めた記録が無い場合に投稿しないのは、このPlaybook独自の保守的な運用であり、Qt側の規則ではない。agreementとGerrit画面の根拠は根拠節にまとめる。
3. 第三者codeの混入について、人間のauthorの申告を記録する。agentは追加行の出所を判定しない。
   - userまたはauthorに、追加行にStack Overflow、他OSS、顧客code、他製品からの転記が無いかを申告してもらう。
   - agentが生成した行（`upstream/prepare-qt-patch.md`でagentが書いたfixとtest）は、file:line範囲を`decision-log.md`に列挙し、authorが内容を確認したことの申告も受ける。
   - 申告者、日時、発言の引用を`decision-log.md`に書く。
   - 補助情報として、追加行のlicense文言を列挙する。新規fileのSPDX header（隣接fileと同じQt標準header）はここで必ずhitするので、hitの有無を判定に使わない。
   ```bash
   set -o pipefail
   git -C "$MOD" diff --stat origin/dev...HEAD | tee "$EV/diffstat.txt"
   git -C "$MOD" diff origin/dev...HEAD | grep -n -i -E "^\+.*(copyright|license|SPDX)" > "$EV/license-lines.txt"; echo "grep exit=$?"   # 0=hitあり、1=hit無し
   ```
   申告が無い、または他licenseのcodeを含むと申告された場合は投稿せず、人へ回す。fixには原則として第三者codeを持ち込まない。agentが既存OSS libraryの一部を「小さなhelper」として書き写していないかもauthorに確認してもらう。持ち込む必要がある場合は、人へ回す材料としてQUIP 4「Third-Party Components in Qt」（https://code.qt.io/cgit/meta/quips.git/plain/quip-0004.rst 、2026-10-14参照）の次の4項目を`decision-log.md`に列挙する。
   - 対象moduleのMaintainerとChief Maintainerの明示的な承認（build infrastructure、tests、examplesだけに入る場合はMaintainerの承認でよい）
   - 配置先。Qtのlibraryかpluginの一部になる場合はmodule rootの`src/3rdparty`
   - `qt_attribution.json`による文書化（QUIP 7）
   - releaseのchange logの`[ChangeLog][Third-Party Code]`への記載
   QUIP 26草案（https://codereview.qt-project.org/c/meta/quips/+/742364 、未merge、2026-10-14参照）は、AI toolの利用規約が出力をopen sourceへの貢献に使うことを制限していないかを投稿者が確認するよう求めている。userの確認結果も`decision-log.md`に書く。
   新規fileを追加した場合は、file headerを次の観点で確認する。
   - license式がfileの種類に合っている（QUIP 18、https://code.qt.io/cgit/meta/quips.git/plain/quip-0018-license-specification.rst 、2026-10-14参照）。testsは`LicenseRef-Qt-Commercial OR GPL-3.0-only`、examplesとsnippetsは`LicenseRef-Qt-Commercial OR BSD-3-Clause`、build system fileは`BSD-3-Clause`。moduleの実装fileは同じdirectoryの隣接fileと同じ式にする。
   - copyright行の主体がuserか、userの所属組織である（QUIP 18はThe Qt Company外のcontributorが自分の名前か所属組織を書くことを認めている）。AI toolや、agentの名前を書かない。
   - moduleかpluginの実装fileに`Qt-Security score:<level> reason:<reason>` headerがある（QUIP 23、https://code.qt.io/cgit/meta/quips.git/plain/quip-0023-QtSecurity-Header.rst 、2026-10-14参照）。levelは隣接fileとQUIP 23の基準に合わせ、決めた理由を`decision-log.md`に書く。
4. security案件に当たるかを判定する。定義と扱いは`COMMON-QT.md`の「security案件の扱い」に従う。判定はuntrusted入力（file、network、IPC、外部process、user提供のdata）から修正箇所へ到達できるかで行い、application自身のcodeからしか到達しないmemory corruptionは通常のbugとして扱う。変更fileの`Qt-Security` headerを判定材料に加える。
   ```bash
   set -o pipefail
   git -C "$MOD" diff --name-only origin/dev...HEAD | while read -r f; do printf '%s\t' "$f"; grep -m1 -o "Qt-Security score:[a-z]*" "$MOD/$f" || echo "(header無し)"; done | tee "$EV/qt-security-headers.txt"
   ```
   header無しのfileはQUIP 23の既定により`score:significant`として扱う。判定の根拠（到達経路の有無と、`qt-security-headers.txt`の結果）を`decision-log.md`に書く。判断に迷う場合は該当として扱う。該当する場合の扱い（送信先、送信者、受領確認の期限）は`COMMON-QT.md`の「security案件の扱い」に従い、このPlaybookでは次の差分だけを行う。非公開の報告文を`$EV/security-report.md`に作り、ここで停止してuserへpathを示す。報告文は「再現で確認した事実」と「agentの推定（影響範囲、到達条件）」を別の節に分け、影響評価をAI（tool名とmodel名）が作成したことと、送信前にuserが影響評価を自分で確認したかどうかを明記する。QUIP 26草案（未merge）は、QUIP 15で扱うsecurity報告の技術評価にAIを使わないよう受け手側に求めており、報告者が出す評価がAI由来かどうかはtriageに必要な情報である。公開のGerritへ出さない。送信は組織のsecurity窓口（無ければuser）が行い、agentは行わない。security影響が無いと判定されたissueは通常のbugとして扱われるので、その場合はこのPlaybookの以降のstepへ戻る。
5. commitを1つの論理変更へ整える。
   ```bash
   set -o pipefail
   git -C "$MOD" log --oneline origin/dev..HEAD | tee "$EV/commits-before.txt"
   git -C "$MOD" show --stat --format= HEAD
   ```
   1つのchangeは1つの論理的変更に限る（Commit Policy「Make atomic commits」、https://wiki.qt.io/Commit_Policy 、2026-10-14参照）。`diffstat.txt`の追加・削除行の合計が概ね300行を超える場合は、このPlaybookの目安として、分割案（refactoringとfixの分離、testの準備commitの分離）を`decision-log.md`に書き、投稿前にuserへ示す。1 commitで、変更がfixとregression testだけなら次のstepへ進む。複数commitがある、または無関係のcleanup、生成file、formatterの一括変更が含まれている場合は、次の手順で作り直す。
   ```bash
   git -C "$MOD" log -1 --format=%B HEAD > "$EV/orig-message.txt"        # 元のChange-Idを含むmessageを保存
   git -C "$MOD" diff "$(git -C "$MOD" merge-base HEAD origin/dev)" HEAD > "$EV/before-split.diff"
   git -C "$MOD" reset "$(git -C "$MOD" merge-base HEAD origin/dev)"     # mixed。変更はworking treeに残る
   git -C "$MOD" status --short
   git -C "$MOD" add <fixのsource file> <testのfile>                     # 含めるfileを明示する
   git -C "$MOD" diff --cached --stat
   git -C "$MOD" commit -F "$EV/orig-message.txt"                        # Change-Idを保ったまま作り直す
   git -C "$MOD" stash push -u -m "excluded-from-change"                 # 含めなかった変更を退避する
   ```
   mixed resetの後は変更がunstagedになり、`git add <file>`でそのfileだけがstageされ、`git commit -F`で元のChange-Idが残る（根拠節）。`git reset --soft`の後に`git add -p`する方法は、変更が既にstageされているため何もstageされないので使わない。1つのfile内に無関係な変更が混在する場合は、その変更を`$EV/before-split.diff`から確認して手で戻し、戻した内容を`decision-log.md`に書く。
6. hookとChange-Id、commitのauthorを確認する。
   ```bash
   set -o pipefail
   git -C "$MOD" log -1 --format='author: %an <%ae>%ncommitter: %cn <%ce>' | tee "$EV/commit-author.txt"
   HOOKS="$(git -C "$MOD" rev-parse --path-format=absolute --git-path hooks)"
   ls -l "$HOOKS/commit-msg" "$HOOKS/post-commit" | tee "$EV/hooks.txt"
   git -C "$MOD" log -1 --format=%B | grep -c -E "^Change-Id: I[0-9a-f]{40}$"   # 1であること
   ```
   `commit-msg`が無い場合は、`init-repository`と同じく`ln -s "$QT_SRC/qtrepotools/git-hooks/gerrit_commit_msg_hook" "$HOOKS/commit-msg"`で入れ、`git -C "$MOD" commit --amend --no-edit`でChange-Idを付ける。`post-commit`（`git_post_commit_hook`）はcommitのたびに`sanitize-commit <sha> strict`を実行するので、commit時の出力を`$EV/post-commit.txt`に保存する。`commit-author.txt`のauthorがuser本人の氏名と、Gerritに登録したemail addressであることをuserに確認してもらう（Qt Contribution Guidelines「Verify that your commits have correct author information, including your name and email address as it is registered in Gerrit.」、2026-10-14参照）。emailはgit historyで公開される（Setting up Gerrit）。agentの環境の`user.email`がagent用や別aliasになっている場合は、userが指定した値で`git -C "$MOD" commit --amend --no-edit --author="<氏名> <email>"`を実行し、確認の記録を`decision-log.md`に書く。authorにAI toolやagentの名前を入れない。
7. commit messageを規約に合わせる。件名はclass名またはmodule名で始め、命令形にし、末尾にperiodを付けず、概ね72文字以内にする。本文は72文字で折り返し（qt5 `.commit-template`「Please wrap at 72 characters」）、「何が起きるか」「なぜ起きるか」「どう直すか」を書く。regression testを追加できなかった場合は、その理由を本文に書く（Commit Policy「When you don't add an auto test, provide a reason for why it wasn't added.」）。例（security非該当の挙動の誤り）:
   ```text
   QFileSystemWatcher: emit fileChanged() after a file is replaced by rename

   <問題と原因と修正の説明。72文字で折り返す>

   Fixes: QTBUG-<番号>
   Pick-to: <stable branch> <stable branch>
   Assisted-by: <tool名> [model名]
   Change-Id: I<40桁のhex>
   ```
   agentが書いた、または書き直したcodeを含む場合は`Assisted-by: <tool名> [model名]` footerを必ず付ける（例: `Assisted-by: Claude Code claude-opus-5-5`）。AIを`Co-authored-by:`/`Co-Authored-By:`、author、file headerのcopyright holderに入れない。根拠はCommit Policy「Do not commit anything you do not understand.」と、QUIP 26草案「Use of AI Tools in Qt Contributions」（https://codereview.qt-project.org/c/meta/quips/+/742364 、revision f7d707ca、未merge、2026-10-14参照）の「AI tools cannot hold copyright and must not appear as authors or copyright holders in file headers or commit metadata」と`Assisted-by` footerの規定である。草案はmerge前に変わりうるので、投稿前にGerrit上の最新revisionを確認し、変わっていれば追従する。tool側が`Co-Authored-By:`を自動で付ける設定になっている場合は、その行を消す。
   footerの順序に規則は無い（qtbase devの実例ではFixes→Pick-toとPick-to→Fixesの両方がある）。`Fixes:`、`Task-number:`、`Reopens:`は1行に1つのIDだけを書き、複数あれば行を分ける（sanitize-commitは "Multiple tasks in one footer" を出す）。`Fixes:`はこのchangeでbugが閉じる場合、`Task-number:`は関連するが閉じない場合に使う。`[ChangeLog][<Module>]`は挙動変更と新APIでは必須、通常のbug fixでは任意とし、付けるかどうかと理由を`decision-log.md`に書く。class名やsubtopicの3つ目のtag（`[ChangeLog][<Module>][<Class>]`）はQUIP 17では任意である。security issueを直すchangeの`[ChangeLog]`には、issueの要約と関連するCVE IDを書く（QUIP 17、https://code.qt.io/cgit/meta/quips.git/plain/quip-0017-Change-log-creation.rst 、2026-10-14参照）。ただしsecurity案件はstep 4で停止しているので、ここに来るのはQt Security Teamの指示で公開のchangeを作る場合だけである。messageは`$EV/commit-message.txt`に書き、`git -C "$MOD" commit --amend -F "$EV/commit-message.txt"`で反映する。
8. `Pick-to:`の対象を決める（`GLOSSARY.md`の「`Pick-to:`」と「LTS」）。changeはdevへ出し、`Pick-to:`にはcherry-pick先のbranchを空白区切りで書く。cherry-pickはmerge後にbotが作り、conflictが無ければ自動でapprove・stageされ、あればoriginalのauthorがassigneeになる。手でcherry-pickする場合は`-x`を使い、元のcommit messageの`Pick-to:`の行を消し、Change-Idを変えない。`Pick-to:`を残したまま公開branchへ出すと、merge後にbotが再びcherry-pickを作る（waterfall）。根拠はBranch Guidelines「To cherry-pick changes manually, use the -x option, edit out any Pick-to: footers, and don't change the gerrit Change-Id footer.」（https://wiki.qt.io/Branch_Guidelines 、2026-10-14参照）とQUIP 16「Branch policy」（https://code.qt.io/cgit/meta/quips.git/plain/quip-0016-branch-policy.rst 、2026-10-14参照）である。
   既定は次のとおりである。`Pick-to:`は、QUIP 16の表で変更の種類の行と対象branchの区分がどちらも明確な場合だけ付ける。どちらかを決められない場合は付けず、投稿後のfirst commentで質問する。reviewerやmaintainerが求めたら、そのときに足す。誤った`Pick-to:`は不要なcherry-pick changeを生み、他人の手間になる（経験則）。
   1. 変更の種類を、QUIP 16の「Types of changes to cherry-pick」の表の行から1つ選び、`decision-log.md`に書く。代表的な行と、cherry-pickできるbranchは次のとおりである（表の抜粋。表に無い種類、feature追加、refactoring、新しいC++機能の採用はdevだけで、cherry-pickしない）。
      | 変更の種類（QUIP 16の行） | Stable | LTS strict | LTS very strict | Release |
      |---|---|---|---|---|
      | Bugs: Easily triggered crash | x | x | x | |
      | Bugs: Hard to reproduce crash | x | x | | |
      | Bugs: Regression | x | x | | |
      | Bugs: Hard-to-reproduce regression noticed some time after release | x | | | |
      | Bugs: Other | x | | | |
      | Memory leak、Undefined behavior | x | x | | |
      | Performance: Issue detected by profiling | x | | | |
      | Tests: flakiness | x | x | x | |
      | Documentation: small fixes | x | x | x | |
      | Security issue、Binary/Source compatibility fix | x | x | x | x |
   2. 対象branchの区分を決める。Stableはdevから分岐した最新のminor branch（例: 6.12）、LTSのstableの期間は通常のstable branchと同じに扱う。LTSのstrictとvery strictの期間は、5.15以降は商用releaseだけに適用され、strictなLTS branchへ直接出すことはできない（QUIP 16「From 5.15 onwards ... strict and very strict phases affect only commercial releases」「Submitting changes directly to a strict LTS branch is not possible」）。LTS branch（例: 6.8）がstrict以降かは、公開tagの形で確かめる。`git ls-remote --tags https://code.qt.io/qt/qtbase.git`で、そのLTSの通常tagが止まり`-lts-lgpl` tagになっていれば（例: `v6.8.3`の次が`v6.8.4-lts-lgpl`）stable期間は終わっている（`GLOSSARY.md`の「LTS」）。区分が分からなければ付けない。strict以降のLTSを`Pick-to:`に含めた場合、そのcherry-pickの結果（作られたか、mergeされたか）は公開Gerritと公開branchでは見えない。投稿者は結果を確かめられないので、製品でそのLTSへのfixが必要なら、commercial licenseeはSupport Centerで確認する（`support/backport-qt-fix.md`のstep 4）。
   3. 参考として、同じmoduleで最近mergeされたchangeの`Pick-to:`を集計し、`$EV/recent-pick-to.txt`に保存する。Gerrit REST APIの匿名の読み取りである。集計は既定を変えない。多数派の値をまねて`Pick-to:`を付けない。
      ```bash
      set -o pipefail
      M="qt/$(basename "$MOD")"
      curl -s "https://codereview.qt-project.org/changes/?q=project:$M+branch:dev+status:merged&n=100&o=CURRENT_REVISION&o=CURRENT_COMMIT" | tail -n +2 \
        | python3 -I -c 'import json,sys,re,collections;c=collections.Counter(([l.strip() for l in re.findall(r"^Pick-to:(.*)$",ch["revisions"][ch["current_revision"]]["commit"]["message"],re.M)] or ["(none)"])[0] for ch in json.load(sys.stdin));[print(n,k) for k,n in c.most_common()]' \
        | tee "$EV/recent-pick-to.txt"
      ```
      Gerritの応答は先頭行に `)]}'` が付くので `tail -n +2` で除く。qtbase devで2026-09-25〜10-12にmergeされた300件では、`Pick-to: 6.12` が172件、`Pick-to: 6.12 6.8` が40件だった。
   4. 1と2から`Pick-to:`を決め（集計は判断に使わない）、step 10のsanitize-commitの出力のうち`Pick-to`とcherry-pickに関する行（`Omission of ... from the Pick-to footer ...`、`Omission of <branch> from cherry-pick targets`等）を`decision-log.md`に転記する。警告が出た場合は、警告に従うか、従わない理由を書く。
   5. 1〜4で決められない場合（LTS branchを含めるか、変更の種類がどの行に当たるか）は、`Pick-to:`を付けずに投稿する。maintainerへ個別に問い合わせず、投稿後のGerrit change上のcommentで質問する。その質問文を`gerrit-first-comment.md`（step 15）に入れる。
   各branchでbugが再現することは`support/backport-qt-fix.md`の方法で確認し、未検証なら`gerrit-first-comment.md`に「未検証」と書く。
9. ABI/API影響を確認する。public header（`_p.h`以外の`.h`）の変更を列挙する。
   ```bash
   git -C "$MOD" diff --name-only origin/dev...HEAD -- 'src/**/*.h' | grep -v '_p\.h$' > "$EV/public-headers.txt"; echo "grep exit=$?"   # 1=public header変更無し
   ```
   変更がある場合、exported classのdata member追加・削除、virtual関数の追加・削除・順序変更、inline関数の意味変更があればBinary Compatibility違反で`fail`とする。新APIには`\since` documentationを付け、非推奨化は`QT_DEPRECATED_VERSION_X_<major>_<minor>("use xxx() instead")`形式で行う。判断基準はKDEのBinary Compatibility Issues With C++を参照し、URLと参照日時を`evidence.md`に書く。
   step 4の`qt-security-headers.txt`で`score:critical`のfileがある場合は、そのfileの変更行ごとに、なぜその変更が安全か（境界値、untrusted入力に対する前提）を第一原理から説明した表を`critical-justification.md`に作る。QUIP 23はcritical fileにreviewでの追加の精査と厳しいtest要件を課し、QUIP 26草案は「Every changed line should be justified from first principles」と`Assisted-by` footerの必須を定めている。説明はuserが自分の言葉で確認し、commit message本文に要点を書く。security分野のreviewerを追加する案もuserへ示す。
10. coding styleを確認する。sanitize-commitはrepository名をcwdから決めるので、module rootで実行する。
    ```bash
    set -o pipefail
    (cd "$MOD" && "$QT_SRC/qtrepotools/git-hooks/sanitize-commit" HEAD strict) > "$EV/sanitize-commit.txt" 2>&1; echo "sanitize exit=$?" | tee -a "$EV/sanitize-commit.txt"
    git -C "$MOD" clang-format --diff HEAD~1 > "$EV/clang-format.txt" 2>&1; echo "clang-format exit=$?"
    ```
    sanitize-commitは警告とerrorを同じ `***` 形式で出し、問題があれば0以外で終わる。`exit=0` をpass条件にする。`git clang-format --diff` は変更が無い場合も "no modified files to format" や "clang-format did not modify any files" を出力するので、出力が空かどうかで判定しない。変更した行に対するclang-formatの提案を読み、採用した提案はamendで反映し、採用しなかった提案はその理由（周辺codeの既存styleに合わせた等）を `decision-log.md` に書く。Qt Coding Style（`https://wiki.qt.io/Qt_Coding_Style`）とCoding Conventions（`https://wiki.qt.io/Coding_Conventions`）の参照日時を記録する。
11. regression testが含まれることを確認する。
    ```bash
    set -o pipefail
    git -C "$MOD" show --stat --format= HEAD -- tests/ | tee "$EV/test-files.txt"
    ```
    `tests/` 配下の変更が1行以上あることを確認する。0行の場合は、testを追加できない理由（platform依存、timing依存等）をcommit message本文に「Not possible to add an auto test because ...」の形で書く（Commit Policy）。`reviewer-summary.md` は手元のfileでreviewerは見ないので、そこに書くだけでは足りない。あわせて `upstream/prepare-qt-patch.md` へ戻るかをuserに確認する。
12. 投稿直前に最新の`origin/dev`へrebaseし、再buildして再testする。`git fetch`はuserの承認を得てから実行する。
    ```bash
    git -C "$MOD" fetch origin
    git -C "$MOD" rebase origin/dev; echo "rebase exit=$?"
    git -C "$MOD" log -1 --format='%H %cd' origin/dev | tee "$EV/rebased-onto.txt"
    cmake --build "$QT_BUILD" --target tst_qstring 2>&1 | tee "$EV/rebuild.log"; echo "build exit=${PIPESTATUS[0]}"
    QT_QPA_PLATFORM=offscreen ctest --test-dir "$QT_BUILD/qtbase" -R "^tst_qstring$" --no-tests=error --output-on-failure 2>&1 | tee "$EV/test-after-rebase.log"; echo "ctest exit=${PIPESTATUS[0]}"
    ```
    `tst_qstring` は例であり、対象classのtest名に替える。conflictが出た場合は `git -C "$MOD" rebase --abort` で戻し、`upstream/prepare-qt-patch.md` で解消してから戻る。changeはdevへ出すので、Qt 5.15のbuildでの再testはこのstepでは行わず、`Pick-to:` 先の確認として `support/backport-qt-fix.md` で行う。pass条件は、`ctest exit=0`、またはfailするtestの集合が `<evidence-root>/prepare-qt-patch/baseline-tests.log` と同じであることとする。結果を `test-results.md` に書く。
13. 未検証platformを列挙する。実行したOS、compiler、QPAを`environment.yaml`から転記し、Qt CIが検証する他platform（Windows、macOS、Android、iOS、QNX等）と、namespace付きbuild（`-qtnamespace`）を「未検証」として`reviewer-summary.md`に書く。Commit Policyは「Ensure your change compiles and works on all platforms, also when Qt is built in a namespace.」としている。可能なら別のbuild directoryで`"$QT_SRC/configure" -developer-build -qtnamespace QtNS -submodules <module> -nomake examples`をconfigureし、変更したtargetのbuildだけでも確認する（1時間を超える見込みなら`COMMON.md`の停止条件に従う）。
14. 投稿者が各hunkを説明した記録を取る。`git -C "$MOD" show HEAD`の各hunkについて、意図と、その変更が正しい理由をuserが自分の言葉で説明し、hunkごとに`decision-log.md`へ書く。agentが説明文を代筆しない。userが説明できないhunkがある場合は、そのhunkを削るか、userが理解するまで投稿しない（Commit Policy「Do not commit anything you do not understand.」、QUIP 26草案「The contributor must understand and be able to explain every change they submit.」）。
15. reviewer候補、投稿command、投稿後の作業を提示する。agentはここで止まり、接続確認も投稿も実行しない。
    1. reviewer候補を出す。Qt Contribution Guidelinesは「Add relevant reviewers to your change(s). If you don't do this, your change may go unnoticed.」とし、候補の探し方として`git log`/`git blame`とMaintainers pageを挙げている（https://wiki.qt.io/Qt_Contribution_Guidelines 、https://wiki.qt.io/Maintainers 、2026-10-14参照）。
       ```bash
       set -o pipefail
       git -C "$MOD" diff --name-only origin/dev...HEAD | while read -r f; do echo "== $f"; git -C "$MOD" log --since=2.years --format='%an <%ae>' origin/dev -- "$f" | sort | uniq -c | sort -rn | head -5; done | tee "$EV/reviewer-candidates.txt"
       git -C "$MOD" blame -w --line-porcelain origin/dev -- <変更したfile> | grep '^author ' | sort | uniq -c | sort -rn | head -5
       ```
       Maintainers pageから対象moduleのmaintainerを引き、`reviewer-candidates.txt` に追記する。候補は2〜3人にし、選んだ理由（maintainer、該当codeの直近の変更者）を書く。
    2. 投稿commandを`push-commands.md`に書く。先頭に、userの`~/.ssh/config`に次の設定があるかの確認を置く。wiki Setting up Gerritの「Local Setup」の例（https://wiki.qt.io/Setting_up_Gerrit 、2026-10-14参照）で、agentはuserの`~/.ssh/config`を読まない（`COMMON.md`の「禁止」）ので、userが自分で確認する。
       ```text
       Host codereview.qt-project.org
           Port 29418
           User <Gerritのuser名。emailや手元のlogin名ではない>
           PreferredAuthentications publickey
           IdentityFile ~/.ssh/id_ed25519
       ```
       `init-repository` を `--codereview-username` 無しで実行した場合、`gerrit` remoteのURLはuser名もportも無い `ssh://codereview.qt-project.org/qt/<module>` になり、接続先のportとuser名はこの設定から取られる（根拠節）。設定が無いとpushは失敗する。userは自分の端末で次を実行する。
       ```bash
       ssh codereview.qt-project.org gerrit version                          # 接続確認。~/.ssh/configのPortとUserを使う
       git -C "$MOD" remote -v | grep gerrit                                # username無しで作ったremoteは ~/.ssh/config のUserとPortを使う
       git -C "$MOD" push gerrit HEAD:refs/for/dev                          # 初回uploadをWIPにする場合は HEAD:refs/for/dev%wip
       ```
       `git gpush` を使う場合は、先に `export PATH="$QT_SRC/qtrepotools/bin:$PATH"` を実行する。`git gpush +<reviewer> =<CC>` でreviewerとCCを同時に追加でき、`-n`/`--dry-run` で送信せずに確かめられる。git-gpushは、remoteを `gpush.remote`、無ければ `gerrit` という名前のremote、無ければ `remote.pushdefault` 等、最後にupstreamのremoteの順で選ぶ。WIPを付けるoptionは無いので、WIPにする場合は上の `git push` でGerritのpush option `%wip`（Gerrit user-upload documentation "Work-In-Progress Changes"、https://gerrit-review.googlesource.com/Documentation/user-upload.html 、2026-10-12参照）を使う。`git push` を使う場合は、投稿後にGerritの画面でreviewerを追加するようuserへ書く。
    3. 投稿後の最初のGerrit comment案を`gerrit-first-comment.md`に書く。未検証platform、各branchでの再現の未検証、`Pick-to:`についての質問、critical fileの変更の要点を英語で短く書く。投稿するかどうかはuserが決める。`Pick-to:`にstrict以降のLTSを含めた場合は、同じfileの末尾に「投稿者向けの注記（Gerritには書かない）」の節を置き、「LTSへのcherry-pickの結果は投稿者からは見えない。製品で必要ならcommercial licenseeはSupport Centerで確認する」と日本語で書く。
    4. 投稿後にuserが行う作業を`post-submit-checklist.md`に書く。agentはこれらを代行しない。
       - EWS（Early Warning System）とSanity botの指摘に対応し、patchsetを更新する（Qt Contribution Guidelines「Please act upon the reports and push updates to the patch.」）。
       - review commentにuser自身が答える。答えるために調査が必要な場合は、comment本文をagentに渡して`upstream/prepare-qt-patch.md`か、このPlaybookを再実行する。
       - patchsetの更新は同じChange-Idで`git commit --amend`し、同じcommandで再投稿する。
       - +2が付いたらuserがstagingする。CIがfailした場合は、failの原因がchangeにあるかflakyかを確認し、changeが原因なら直してから、flakyなら再stagingする。
       - 2週間reviewが付かない場合（2週間はこのPlaybook独自の目安で、Qt Projectの規則ではない）は、userが次の順に行う。(1) Maintainers page（https://wiki.qt.io/Maintainers 、2026-10-14参照）で対象moduleのmaintainerを引き、reviewerに追加する。(2) Gerrit change上で1回だけcommentし、reviewしてほしい点を短く書く。(3) さらに2週間反応が無ければ、development@qt-project.org（https://lists.qt-project.org/ 、要購読）でchange URLを添えて問い合わせる。Contribution Guidelinesは、reviewerを追加しないとchangeが気付かれないことがあるとし、候補の探し方にMaintainers pageとdevelopment mailing listを挙げている（https://wiki.qt.io/Qt_Contribution_Guidelines 、2026-10-14参照）。
    5. userから投稿した旨の連絡を受けたら、change URLを`evidence.md`に、投稿の記録（投稿者、日時、発言の引用）を`decision-log.md`に書く。

## 判定基準
| 項目 | pass | fail |
|---|---|---|
| Contribution Agreement | userが確認した種類（個人/企業）、業務のcodeなら法務・知財担当の書面の回答、日時、引用が`decision-log.md`にある | 記録が無い、未署名、または業務のcodeで法務・知財担当の回答が無い。投稿しない（業務のcodeに個人agreementだけで、法務・知財担当が書面で認めていない場合は、このPlaybook独自の保守的運用で投稿しない） |
| 組織の承認 | userが組織に属する場合、上長、法務・知財（必要なら顧客とSoC vendor）の承認者と日付が`decision-log.md`にある（`COMMON.md`） | 組織の承認の記録が無い。投稿しない |
| commit author | `commit-author.txt`のauthorがuser本人の氏名とGerrit登録emailで、userの確認記録がある | agent用・別aliasのemail、AIの名前、確認記録が無い |
| AI利用の開示 | agentが書いたcodeを含む場合に`Assisted-by: <tool名> [model名]` footerがあり、`Co-authored-by`やauthor、copyright行にAIが無い | footerが無い、またはAIがauthor、`Co-authored-by`、copyright行にある |
| hunkごとの説明 | すべてのhunkについて、userが自分の言葉で書いた意図と正しさの説明が`decision-log.md`にある | 説明の無いhunkがある、またはagentの代筆。投稿しない |
| 新規fileのheader | 新規fileが無い、またはQUIP 18の種類別license式、userか所属組織のcopyright行、実装fileの`Qt-Security` headerがある | license式がfileの種類と合わない、AIがcopyright行にある、`Qt-Security` header無し |
| 第三者code混入 | authorの申告（申告者、日時、引用）が`decision-log.md`にあり、他licenseのcode無しと申告され、AI toolの利用規約の確認結果がある | 申告が無い、または他licenseのcodeを含む。投稿せず、QUIP 4の4項目を添えて人へ回す |
| security該当 | `COMMON.md`の定義（untrusted入力からの到達）に非該当と、`qt-security-headers.txt`の結果を含む根拠が`decision-log.md`にある | 該当、または判断に迷う。事実と推定を分け、AI作成を明記した`security-report.md`を作って停止する |
| critical file | `score:critical`のfileを変更していない、または`critical-justification.md`に変更行ごとの正当化があり、userが確認している | critical fileの変更に行ごとの正当化が無い |
| commit構成 | `git log origin/dev..HEAD`が1 commitで、生成file無し。差分が概ね300行を超える場合は分割案がある | 複数commit、無関係変更、生成fileを含む |
| regression test | `test-files.txt`に`tests/`配下の変更がある、または追加できない理由がcommit message本文にある | 無く、commit message本文に理由も無い |
| Change-Id | `Change-Id: I` + 40桁hexの行が1つだけある | 0行、または2行以上 |
| 件名・本文 | class/module名で始まり72文字以内、本文が72文字で折り返され、問題・原因・修正がある | 件名のみ、本文が差分の羅列、または折り返されていない |
| `Fixes:` / `Task-number:` | 1行1 IDで、closeするか否かで使い分けている | 1行に複数ID、存在しないID、両方に同じID |
| `[ChangeLog]` | 挙動変更・新APIでは`[ChangeLog][<Module>]`（class tagは任意）がある。security fixではCVE IDに触れている。bug fixでは有無の判断が`decision-log.md`にある。QUIP 17の規則: noteworthy feature、significant change、多くのuserに影響する変更、互換性に影響する変更、third-party codeの情報変更は書く。test修正、documentation修正、純粋なcleanup、未release commitのregression修正、userに関係ないものは書かない。entryは空行で終わり、複数可（https://code.qt.io/cgit/meta/quips.git/plain/quip-0017-Change-log-creation.rst ） | 挙動変更・新APIなのに無い。QUIP 17の「書かない」に該当するものに付いている |
| `Pick-to:` | QUIP 16の表の行（変更の種類）、対象branchの区分、sanitize-commitのcherry-pick関係の出力が`decision-log.md`にあり、`Pick-to:`の各branchが表の範囲に収まる。決められない点は`Pick-to:`に入れず、`gerrit-first-comment.md`の質問になっている。手でcherry-pickしたcommitには`Pick-to:`の行が無い | 表の範囲外のbranchを含む、根拠の記録が無い、区分を決められないbranchを含む、`recent-pick-to.txt`の多数派だけを根拠にしている |
| 最新devでの再test | `rebased-onto.txt`があり、rebase後の`ctest exit=0`またはfail集合がbaselineと同じ | rebase未実施、またはbaseline外のfailがある |
| 未検証platform | `reviewer-summary.md`にnamespace buildを含めて列挙 | 記載無し |
| ABI/API | public header変更無し（`public-headers.txt`が空でgrep exit=1）、またはBC/SC違反無しと判断根拠がある | exported classのlayout/virtual変更 |
| coding style | `sanitize-commit`が`exit=0`、clang-formatの提案それぞれに採否と理由がある | `exit`が0以外、または提案に対する記録が無い |
| 投稿形式 | `push-commands.md`に`refs/for/<branch>`か`git gpush`のcommandがあり、userが自分の端末で実行する形になっている | agentがuserと組織の承認（前提条件）なしにGerritへ接続または投稿した |
| reviewerと投稿後の作業 | `reviewer-candidates.txt`に理由付きの候補2〜3人、`post-submit-checklist.md`にuserが行うEWS/Sanity対応、review対応、staging がある | 候補が無い、または投稿後の作業がuserの責任として書かれていない |
| 件数上限 | userのopenなchangeが3件以下であることをuserが確認した記録がある（このPlaybook集の独自の上限） | 3件を超えている。投稿しない |

- pass: 表のすべてがpassで、証拠が保存されている。投稿の有無はpass条件に含めない。
- fail: 1項目でもfailがあり、解消できない。
- 未判定: userがAgreementや法務・知財担当の回答を確認できない、またはqtrepotoolsが無くsanitize-commitを実行できない。その項目を「未判定」として報告し、投稿しない。
- 人が確認する3点:
  - （PMが確認できる点）`decision-log.md`のAgreement、組織の承認、hunkごとの説明の3つの記録に、承認者・日付・userの言葉が入っているか。agentの代筆に見える説明はfailとする。
  - `commit-message.txt`の末尾に`Assisted-by:`と`Change-Id:`が1行ずつあり、`Co-authored-by`が無いか。`commit-author.txt`がuser本人の氏名とGerrit登録emailか。
  - `sanitize-commit.txt`の末尾が`sanitize exit=0`で、`test-after-rebase.log`に`tests failed out of <1以上>`の行があるか。

## 証拠
- `<evidence-root>/prepare-gerrit-change/`
  - `environment.yaml`: 前Playbookから引き継ぎ、rebase後のbase commit、検証したOS、compiler、QPAを追記する。必須。
  - `evidence.md`: 実行command、autotest出力の要点、参照したwiki/Gerrit URLと参照日時、投稿後のchange URL。必須。
  - `decision-log.md`: Agreementと法務・知財担当の回答、組織の承認、第三者codeとAI toolの利用規約についてのuserの記録、commit authorの確認、security判定、`[ChangeLog]`と`Pick-to:`の判断、clang-format提案の採否、ABI判断、hunkごとのuserの説明、投稿の記録。必須。
  - `commit-message.txt`: 投稿するcommit message全文。
  - `checklist.md`: 判定基準の表をpass/fail付きで埋めたもの。
  - `test-results.md`、`test-after-rebase.log`、`rebased-onto.txt`: rebase後のtest出力とbase commit。
  - `sanitize-commit.txt`、`clang-format.txt`、`hooks.txt`、`commit-author.txt`、`test-files.txt`、`public-headers.txt`、`qt-security-headers.txt`、`recent-pick-to.txt`。
  - `critical-justification.md`: `score:critical`のfileを変更した場合のみ。変更行ごとの正当化。
  - `reviewer-candidates.txt`、`push-commands.md`、`gerrit-first-comment.md`、`post-submit-checklist.md`: userに渡す投稿一式。
  - `reviewer-summary.md`: 問題、原因、修正方針、test、未検証platform、reviewerへの質問。手元のfileでありreviewerは見ないので、reviewerに伝える内容はcommit message本文か`gerrit-first-comment.md`に移す。
  - `security-report.md`: security該当時のみ。事実と推定を分け、AIが作成したことを明記した非公開の報告文。

### 根拠（source位置）
- 検証状況: command実行済み（mixed resetとChange-Idの保持をscratch repoで確認（git 2.56.0））。
- URLの参照日は2026-10-14。
- `init-repository`のhook設定とqtrepotoolsの暗黙追加: qt5 dev（05ee0350）`cmake/QtIRGitHelpers.cmake:912-917, :976-984`。
- `gerrit` remoteのURL: 同`cmake/QtIRGitHelpers.cmake:104-116`（`--codereview-username`がある場合だけ`<user>@`と`:29418`を入れ、無ければ「rely on proper SSH configuration」としてどちらも入れない）。remoteは同`:304`と`cmake/QtIRHelpers.cmake:316-317`で追加される。
- Gerrit account作成の手順と`~/.ssh/config`の例: wiki Setting up Gerrit「How to get started - Gerrit registration」「Local Setup」（https://wiki.qt.io/Setting_up_Gerrit 、2026-10-14参照）。企業の契約で貢献する場合は、その企業のGerrit user groupの管理者にaccountを追加してもらう（同page）。
- CLA page（https://www.qt.io/community/legal-contribution-agreement-qt 、2026-10-14参照）: 業務での貢献は雇用契約の確認かemployerとの相談、Corporate agreementは「company wants to define a group of employees who are allowed to contribute」場合に使い、内容はIndividualと同一。Contribution Guidelinesにある旧URL `https://www.qt.io/community/legal-contribution-agreement`は2026-10-12時点で404を返した。
- Gerrit本体のAgreements節: serverの`auth.use_contributor_agreements`が有効な場合にSettingsへ`Agreements`節が出て、署名済みagreementが一覧される（gerrit master `polygerrit-ui/app/elements/settings/gr-settings-view/gr-settings-view.ts:328-329, :610-613`）。codereview.qt-project.orgの実画面はlogin後にしか見られないので照合していない。
- QUIP 15（security、https://code.qt.io/cgit/meta/quips.git/plain/quip-0015-Security-Policy.rst 、2026-10-14参照）と、QUIP 26草案の受け手側の規定（https://codereview.qt-project.org/c/meta/quips/+/742364 、revision f7d707ca、未merge、2026-10-14参照）。
- step 5のmixed resetとChange-Idの保持: scratch repoで確認した（git 2.56.0）。
- sanitize-commit（qtrepotools c4da0db `git-hooks/sanitize-commit`）: repository名をcwdから決める`:28-30`、"Multiple tasks in one footer" `:513-520`、`Pick-to`とcherry-pickの警告`:630-673`、`exit($fail)` `:1172-1202`。
- `QT_DEPRECATED_VERSION_X_6_8`の例: 6.10.2 `qtbase/src/corelib/global/qtdeprecationmarkers.h:206`。
- `git clang-format --diff`の「変更なし」の出力: LLVM 23 `git-clang-format:290, :311`。
- git-gpush（qtrepotools c4da0db `bin/git-gpush`）: `+<reviewer> =<CC>` `:37-48`、`-n`/`--dry-run` `:295`、remoteの選択順`:347-351`、`git push <url> <tip>:refs/for/<branch>`を`-o topic=`、`-o r=`、`-o cc=`付きで実行`:2780-2789`。WIPのoptionは`wip`のgrepで0件。
- reviewが付かないときの手順: Contribution Guidelines「Add relevant reviewers to your change(s). If you don't do this, your change may go unnoticed.」（https://wiki.qt.io/Qt_Contribution_Guidelines 、2026-10-14参照）。待つ期間2週間はこのPlaybookの目安。

## 終了条件
- 完了: 判定基準のpassを満たし、`checklist.md`と`commit-message.txt`が保存されている。
- 中断: Agreementの記録が無い、組織の承認の記録が無い、第三者codeの申告が無いか他licenseのcodeを含む、security該当、userが説明できないhunkがある、userのopenなchangeが3件を超えている、のいずれかに該当した。投稿せずuserへ報告する。
- 中断: userが投稿しないと決めた、または投稿後の作業を引き受けられない。change一式を成果物として報告する。
- escalation: public APIの追加・変更、BC/SC判断に迷う、licenseが異なるcodeの扱いが必要（QUIP 4の手続き）。`Pick-to:`にLTS branchを含めるかの判断はescalationにせず、Gerrit change上のcommentで質問する。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜6時間（最新`origin/dev`へのrebase後の再buildと再testを含む）、人の指示と確認 2〜4時間（Agreement、第三者codeの申告、hunkごとの説明）、承認待ちの暦日 3〜15日（組織の承認と法務・知財担当の回答）、投稿後のreview対応の暦日 2〜8週間（Playbook独自の目安。reviewが付かないときにreviewerを追加するまでの待ちは2週間）。public APIやBC/SCに関わる変更は、review対応の往復が増えて延びる。

## 成果物
- `COMMON.md`の顧客向け要約8行と報告8項目。このPlaybookでの読み替え: 1行目=投稿できる状態か、2行目=Qt本体のbugと言える根拠の段階、3行目=製品側の暫定策、4行目=修正がどのQt versionで得られるか（商用／OSS）、5行目=投稿後のreview対応の見込み期間と工数、6行目=risk上位3つ（reviewを通らない、社外にcodeが出る）、7行目=投稿するか（組織の承認者）、8行目=担当と次の報告日。
- `checklist.md`の判定結果。
- `commit-message.txt`と、changeのdiff要約。
- `reviewer-summary.md`、`reviewer-candidates.txt`、`gerrit-first-comment.md`。
- `push-commands.md`: userが自分の端末で実行する投稿command。agentは実行しない。
- `post-submit-checklist.md`: 投稿後にuserが行う作業（reviewer追加、EWS/Sanity bot対応、review commentへの返答とpatchset更新、+2後のstaging、CI failure時の再staging）。投稿後の責任はuserにあると明記する。
- userが投稿した場合はGerrit change URL。

## 次のPlaybook
- review対応のloop: review commentやEWS/Sanity botの指摘が付いたら、userがcomment本文を渡してこのPlaybookをstep 5から再実行する。codeの変更が要る場合は`upstream/prepare-qt-patch.md`へ戻ってから戻る。同じChange-Idでamendし、step 14のhunkごとの説明を更新した部分について取り直す。返答と再投稿はuserが行う。
- 投稿後にreviewerからbackport branchでの再現確認を求められた場合は`support/backport-qt-fix.md`へ。`checklist.md`、`commit-message.txt`、対象branchを引き継ぐ。
- 製品側でupstream mergeを待てず、同じfixを製品Qtに当てる場合は`support/maintain-private-qt-patchset.md`へ。Gerrit change URL、Change-Id、patch fileを引き継ぐ。
- reviewで追加testやscope変更を求められた場合、またはrebaseでconflictが出た場合は`upstream/prepare-qt-patch.md`へ戻る。review commentの要点を`decision-log.md`に書いて引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
