# Qtのfixを旧versionへbackportする

## 目的
新しいQt branchに存在するfixを、製品が使う旧Qt versionへ、同じbugが存在することを確認したうえで最小差分で移植し、provenanceと検証結果を残す。

## 前提条件
- backportする前に、次の3案を比べ、選んだ案と理由を`decision-log.md`に書いてある。比べる材料は、対象LTS系列にfixを含むpatch releaseが出ているか・出る予定か（OSS版はstable期間の後は`-lts-lgpl` tagで遅れて公開される。`GLOSSARY.md`の「LTS」）、patchを持ち続けるcost（Qt更新ごとのrebase、`support/maintain-private-qt-patchset.md`）、commercial licenseeならSupport Centerから修正が出るか（対象versionのsupport状態と契約は`support/legacy-qt-support.md`のstep 6。契約の種類がStandardかPremiumかも確かめる。Standard Supportの範囲はminimal reproducer applicationとTier 1 deviceのpre-built imageで、自社で改変したQtのsupportにはPremium Supportが要る。`GLOSSARY.md`の「Support Center」）、の3つである。`support/legacy-qt-support.md`から直接来た場合も、この比較を省かない。
  - （a）fixを含むpatch releaseへ上げる。
  - （b）patchを当てる（このPlaybook）。
  - （c）upstreamの修正を待ち、製品側で回避する（workaround、`GLOSSARY.md`）。
- 旧versionのQt sourceが取得でき、buildできる。vendor Qt（Yocto、distribution package）の場合は、そのsourceとpatch適用後のtreeを対象にする。
- 元fixのcommit hash、Jira ID、Gerrit URLのいずれかが分かっている。どれも無い場合は`debugging/investigate-qt-framework-bug.md`で該当fixの有無を調べる。
- 元fixが公開されているかの判定には、`code.qt.io`の公開repositoryをoriginにしたclone（`$QT_SRC`）を使う。商用sourceのtreeでは、fixが公開済みかどうかを区別できない。
- 商用Qt限定（commercial-only）のfixをOSS版へ適用するかは、license判断として人へ回す。agentは適用可否を判断しない。ここでいうcommercial-onlyは「公開origin（`code.qt.io`）のどのbranchにもtagにも無いcommit」だけを指す。公開originのdevやstable branchにmergeされ、まだreleaseされていないcommitは、open source licenseで公開されたcodeである（公開repositoryのfileはQUIP 18のSPDX式で提供されている。例は根拠節）。QUIP、LTSの期間と`-lts-lgpl` tag、`Pick-to:`、backportは`GLOSSARY.md`の「Qt Project」を参照する。
- Qt sourceのclone、`git fetch`、submoduleの取得はdownloadに当たるので承認を得る。
- 変更するのは自分でcloneしたQt source tree（`$QT_SRC`、またはtarballから作ったgit tree）とbuild directoryだけである。そのtree内のbranch作成、cherry-pick、`git am`、local commitは`COMMON.md`の例外（自分でcloneしたQt source tree）に当たり承認不要である。製品のrepositoryやpatchsetへの取り込みは対象repositoryへの変更なので、`support/maintain-private-qt-patchset.md`でuserの承認を得て行う。
- Support Centerへの問い合わせ、公開Gerritへのcherry-pick changeの投稿、元changeへのcommentは外部への送信なので、userの承認に加えて`COMMON.md`の「承認が必要な操作」にある組織の承認（上長、法務・知財、必要なら顧客とSoC vendor）の承認者と日付を`decision-log.md`に書いてから、userが行う。agentは文面とcommandを作るところまでにする。
- Qt本体のbuildは1時間を超える見込みなので、`COMMON.md`の停止条件に従い、開始前に見積もりを示して承認を得る。

## 入力
- 元fixの識別子（commit hash、`QTBUG-<番号>`、Change-Id、Gerrit URLのいずれか）。
- 対象version（例: 5.15.2、6.5.3）と、対象Qtの取得元（tag、tarball、vendor recipe）。
- bugの再現手順またはreproducer（`upstream/prepare-minimal-reproducer.md`の成果物があればそれ）。
- 前Playbookの`environment.yaml`、`evidence.md`、`decision-log.md`。

## 実行手順
1. 出力先と変数を初期化する。以降のcommandは同じshellで実行する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/backport-qt-fix"; mkdir -p "$EV"
   : "${QT_SRC:?}" "${QT_BUILD_ROOT:?}" "${REPRO_SRC:?}" "${SCRATCH:?}"   # 絶対path
   TARGET=v6.5.3                                  # 対象versionのtag。Qt 5.15のOSSは v5.15.<n>-lts-lgpl 形式
   MOD="$QT_SRC/qtbase"                           # fixが属するmodule
   QT_BUILD="$QT_BUILD_ROOT/build-$TARGET"; REPRO_BUILD="$QT_BUILD_ROOT/repro-$TARGET"
   ```
2. 元commitを特定する。Jira IDしか無い場合はcommit messageから探す。
   ```bash
   set -o pipefail
   git -C "$MOD" fetch --tags origin
   git -C "$MOD" remote get-url origin | tee "$EV/origin-url.txt"          # code.qt.io の公開repositoryであること
   git -C "$MOD" log --all --oneline --grep="QTBUG-<番号>" | tee "$EV/candidates.txt"
   git -C "$MOD" log -1 --format="%H%n%s%n%b" <sha> | grep -E "^(Change-Id|Fixes|Task-number|Pick-to):|cherry picked from"
   ```
   Gerritでは`https://codereview.qt-project.org/q/message:QTBUG-<番号>`または`https://codereview.qt-project.org/q/<Change-Id>`で探す。見つけたcommit hash、Change-Id、Gerrit URL、参照日時を`provenance.md`に書く。
3. fixが公開されているか（commercial-onlyでないか）を判定する。
   ```bash
   set -o pipefail
   git -C "$MOD" cat-file -e "<sha>^{commit}"; echo "exists exit=$?"
   git -C "$MOD" tag --contains <sha> | sort -V | tee "$EV/tags-containing.txt"
   git -C "$MOD" branch -r --contains <sha> | tee "$EV/branches-containing.txt"
   ```
   判定は「公開originのbranchかtagに含まれるか」だけで行い、次の2つに分ける。
   - 公開originのbranchかtagに含まれる（`branches-containing.txt`か`tags-containing.txt`が1行以上） → 公開済みとして扱う。公開tag（`v6.x.y`、または`v5.15.<n>-lts-lgpl`）が無い場合は「未release」と記録するだけで、止めない。
   - 公開originに無い（`exists exit`が0以外で、branchにもtagにも無い） → commercial-onlyの可能性がある。ここで止めてlicense判断を人へ回す。
   `branch -r --contains`が0件のときは、先に`git -C "$MOD" fetch origin`済みであることと、`origin-url.txt`が`code.qt.io`の公開repositoryであることを確認する。公開qtbaseの`-lts-lgpl` tagの範囲は`git ls-remote --tags https://code.qt.io/qt/qtbase.git`で実行時点の一覧を取り直す（参照時点の一覧は根拠節）。判定と根拠を`decision-log.md`に書く。
4. 既にbackportされていないかを確認する。Qtのcherry-pickはChange-Idを保つので、対象branchで同じChange-Idを探す。
   ```bash
   set -o pipefail
   git -C "$MOD" log --oneline origin/6.5 --grep="<Change-Id>" | tee "$EV/backport-search.txt"
   git -C "$MOD" log --oneline origin/5.15 --grep="<Change-Id>" | tee -a "$EV/backport-search.txt"
   curl -sL "https://bugreports.qt.io/rest/api/2/issue/QTBUG-<番号>?fields=fixVersions,status" | tee "$EV/jira-fixversions.json"
   ```
   対象branchに含まれていれば、backportは不要で、その版へ更新する選択肢を報告して終了する。`Pick-to:`にあるbranchは、bot cherry-pickの結果もGerritで確認する。
   0件の場合は「public branchに無い」とだけ記録し、「未backport」とは書かない。公開のLTS branchは、LGPL版を公開するときにしか更新されない（根拠節）。商用releaseに入ったfixは公開cloneでは見えない。あわせて次を確認し、`decision-log.md`に書く。
   - Jiraの「Fix versions」（`jira-fixversions.json`）。対象のminor versionのpatch release（例: `6.8.10`）が入っていて、そのversionの公開tagが無ければ、商用releaseでだけ提供されている可能性がある。実例は根拠節。
   - userの組織がcommercial licenseeなら、Support Center（`GLOSSARY.md`の「Support Center」、https://account.qt.io/support ）かcommercial sourceで、対象versionにfixが入っているかを確認する経路をuserに示す。licenseeかどうかをuserが知らない場合は、社内のQt license管理者（Qt Accountの管理者）に確認してもらう。agentは商用sourceを取りに行かない。
   - Gerritで同じChange-Idを検索し（`https://codereview.qt-project.org/q/<Change-Id>`）、公開のcherry-pick changeの有無を記録する。公開Gerritに無いbranchへの`Pick-to:`は、公開されていない経路で処理されている可能性がある。
5. 対象versionで同じbugが存在することを確認する。superrepoを対象tagへcheckoutし、初期化済みの全moduleを揃え、新しいbuild directoryでconfigure・buildし、reproducerをそのbuildに対して作り直して実行する。configureは`debugging/investigate-qt-framework-bug.md`のstep 6を正本とし、このstepに差分は無い。compilerは対象branchのCIと同じ系列にする。
   ```bash
   set -o pipefail
   git -C "$QT_SRC" checkout "$TARGET"
   git -C "$QT_SRC" submodule update --recursive                     # 初期化済みの全moduleを対象tagのcommitへ揃える
   git -C "$QT_SRC" submodule status | tee "$EV/submodules.txt"
   mkdir -p "$QT_BUILD"
   (cd "$QT_BUILD" && "$QT_SRC/configure" -developer-build -no-warnings-are-errors -nomake examples -submodules qtbase,qtdeclarative) > "$EV/configure.log" 2>&1; echo "configure exit=$?"
   cmake --build "$QT_BUILD" --parallel > "$EV/build.log" 2>&1; echo "build exit=$?"
   cmake -S "$REPRO_SRC" -B "$REPRO_BUILD" -DCMAKE_PREFIX_PATH="$QT_BUILD/qtbase" > "$EV/repro-configure.log" 2>&1 && cmake --build "$REPRO_BUILD" > "$EV/repro-build.log" 2>&1; echo "repro build exit=$?"
   ldd "$REPRO_BUILD/repro" | grep -i qt | tee "$EV/repro-ldd.txt"      # $QT_BUILD 配下のlibに解決されていること
   QT_QPA_PLATFORM=offscreen timeout 60 "$REPRO_BUILD/repro" > "$EV/repro-before.log" 2>&1; echo "exit=$?" | tee -a "$EV/repro-before.log"
   ```
   `submodules.txt`に先頭が`+`の行（checkoutが対象tagの記録と異なるmodule）が無いことを確認する。先頭が`-`の行は未初期化のmoduleである。Qt 5.15では`(cd "$QT_BUILD" && "$QT_SRC/configure" -developer-build -no-warnings-are-errors -opensource -confirm-license -nomake examples)`、`make -C "$QT_BUILD" -j"$(nproc)"`、`"$QT_BUILD/qtbase/bin/qmake" -o "$REPRO_BUILD/Makefile" "$REPRO_SRC/repro.pro" && make -C "$REPRO_BUILD"`を使う。`exit=124`はtimeoutであり、判定方法に従って別に判定する。再現しない場合は、以降のstepを行わず、終了条件の「対象versionで再現しない」に従う。
6. 元fixの依存変更を調べる。fixが触るfileの、対象tagからfix commitまでの履歴を見る。
   ```bash
   set -o pipefail
   git -C "$MOD" log --oneline "$TARGET..<sha>" -- $(git -C "$MOD" show --name-only --format= <sha>) | tee "$EV/dependency-candidates.txt"
   git -C "$MOD" show <sha> | grep -E "^\+.*\b(QByteArrayView|qsizetype|QStringView|QSpan|QLatin1StringView|_s\b)"
   ```
   fixが依存するrefactoring commitがあれば、それも持ち込むか、手で書き換えるかを`decision-log.md`に書く。Qt 6 → 5.15では、`QByteArrayView`・`QSpan`・`QLatin1StringView`・`u""_s` literalが5.15に無く、`QList`/`QVector`が別型である点を確認する。file配置も変わっている場合があるので、元fixのpathが対象tagに存在するかを`git -C "$MOD" cat-file -e "$TARGET:<path>"`で確認する。例: `qsimd.cpp`は5.15では`src/corelib/tools/`、Qt 6では`src/corelib/global/`にあり、`qtextcodec.cpp`は5.15ではqtbaseの`src/corelib/codecs/`、Qt 6ではqt5compatの`src/core5/codecs/`にある（5.15.19と6.10.2のSrcで確認）。
7. cherry-pickする。
   ```bash
   git -C "$MOD" checkout -b "backport/QTBUG-<番号>-$TARGET" "$TARGET"
   git -C "$MOD" cherry-pick -x <sha>; echo "cherry-pick exit=$?"
   ```
   手でcherry-pickしたcommitのmessageから`Pick-to:`の行を消す。残したまま公開branchへ出すと、merge後にbotが再びcherry-pickを作る（waterfall）。Branch Guidelinesは「To cherry-pick changes manually, use the -x option, edit out any Pick-to: footers, and don't change the gerrit Change-Id footer.」としている（https://wiki.qt.io/Branch_Guidelines 、2026-10-14参照）。`git -C "$MOD" log -1 --format=%B HEAD | grep -c "^Pick-to:"`が0であることを確かめ、1以上なら`git -C "$MOD" commit --amend`で行を消す。Change-Idの行は変えない。
   conflictが出たら`git -C "$MOD" status --short`で対象fileを見て解消し、`git -C "$MOD" add <file>`の後に`GIT_EDITOR=true git -C "$MOD" cherry-pick --continue`を実行する（editorを開かずに続け、`-x`が付けた`(cherry picked from commit <sha>)`行が残る。根拠節）。やり直す場合は`git -C "$MOD" cherry-pick --abort`。解消した箇所と判断を`decision-log.md`に書く。
   - `-x`が使えない場合（手で移植した、conflictの解消で大きく書き換えた、tarballへ`git am`で当てた）は、commit messageの末尾に`(adapted from commit <元commitのsha1>)`を書く。QUIP 16は「Even when the change is a complete rewrite, it shall reference the original commit in its commit message, using a "fake" cherry-pick footer following the pattern (adapted from commit <sha1>)」としている（https://code.qt.io/cgit/meta/quips.git/plain/quip-0016-branch-policy.rst 、2026-10-14参照）。sha1はlocal cloneのものではなく、公開branchにmergeされたcommitのsha1を使う。
   - 対象がtarballでgit treeが無い場合は、tarballを`$SCRATCH`に展開して`git init`し、未変更の状態をbaseline commitにしてから`git am -3`で当てる。`git apply --3way`はrepository外では`error: '--3way' outside a repository`（exit 128）になる。
   ```bash
   git -C "$MOD" format-patch -1 <sha> -o "$EV/upstream-patch/"
   git -C "$SCRATCH/qtbase-tarball" init
   git -C "$SCRATCH/qtbase-tarball" add -A
   git -C "$SCRATCH/qtbase-tarball" commit -q -m "baseline: <tarball名> <sha256>"
   git -C "$SCRATCH/qtbase-tarball" am -3 "$EV"/upstream-patch/0001-*.patch; echo "am exit=$?"
   ```
   `am exit=0`で、baselineの上に1 commitが積まれる。`git am`で当てたcommitには`(cherry picked from commit ...)`行が付かないので、`git -C "$SCRATCH/qtbase-tarball" commit --amend`でmessageの末尾に`(adapted from commit <sha1>)`を足す。`git am`が失敗した場合は`git -C "$SCRATCH/qtbase-tarball" am --abort`で戻し、conflict箇所を手で移植する。
8. API/architecture差を手で確認する。conflictが無くても、置き換えた型やfunctionの意味が同じかをsourceで確認する。確認した箇所と判断を`decision-log.md`に書く。
   ```bash
   git -C "$MOD" diff "$TARGET" -- src/ > "$EV/backport-src.diff"
   ```
9. regression testを移植する。元commitがtestを含む場合、対象versionの同じtest fileへ追加する。Qt 6はCMake（`qt_internal_add_test`）、Qt 5.15はqmake（`.pro`、`CONFIG += testcase`）なので、新規test fileを追加する場合はbuild記述も合わせる。testを移植できない場合は理由を`decision-log.md`に書く。
10. buildし、regression testと関連autotestを実行する。
    ```bash
    set -o pipefail
    cmake --build "$QT_BUILD" --parallel > "$EV/rebuild.log" 2>&1; echo "build exit=$?"
    QT_QPA_PLATFORM=offscreen ctest --test-dir "$QT_BUILD/qtbase" -R "^tst_<class>$" --no-tests=error --output-on-failure > "$EV/tests-with-fix.log" 2>&1; echo "ctest exit=$?" | tee -a "$EV/tests-with-fix.log"
    ```
    Qt 5.15では `make -C "$QT_BUILD" -j"$(nproc)"` と `make -C "$QT_BUILD/qtbase/tests/auto/<area>/<class>" check` を使う。`100% tests passed, 0 tests failed out of <1以上>`（Qt 5.15は `Totals: N passed, 0 failed`）を確認する。
11. 移植したtestがfix無しでFAILすることを確認する。fixはstep 7でcommit済みなので、`git stash`では外れない（commit直後の`git stash push`は "No local changes to save" を出す）。srcだけを1つ前のcommitへ戻してbuildし、testを実行してから戻す。
    ```bash
    set -o pipefail
    git -C "$MOD" checkout HEAD~1 -- src/
    git -C "$MOD" diff --name-only --diff-filter=A HEAD~1 HEAD -- src/ | xargs -r git -C "$MOD" rm -q --   # fixが追加したsrc fileも外す
    git -C "$MOD" status --short | tee "$EV/nofix-status.txt"                                            # src/ だけが変わっていること
    cmake --build "$QT_BUILD" --parallel > "$EV/build-nofix.log" 2>&1; echo "build exit=$?"
    QT_QPA_PLATFORM=offscreen ctest --test-dir "$QT_BUILD/qtbase" -R "^tst_<class>$" --no-tests=error --output-on-failure > "$EV/tests-without-fix.log" 2>&1; echo "ctest exit=$?"
    grep -E "^FAIL!  : .*<移植したtest関数名>" "$EV/tests-without-fix.log"
    git -C "$MOD" checkout HEAD -- src/
    git -C "$MOD" status --short; git -C "$MOD" diff --quiet HEAD; echo "restored exit=$?"                # 0であること
    cmake --build "$QT_BUILD" --parallel > "$EV/build-restored.log" 2>&1; echo "build exit=$?"
    ```
    `checkout HEAD~1 -- src/` はfixが追加したfileを残すので、上の `git rm` で外す。`checkout HEAD -- src/` で追加fileも含めて戻り、`git diff --quiet HEAD` が0になる。移植したtest関数の `FAIL!` 行が出ることを確認する。fixが `src/` 以外のsource（`git -C "$MOD" show --stat --format= HEAD` で `tests/` 以外のdirectory）も変更している場合は、そのdirectoryも同じ方法で戻してから確認する。
12. reproducerを再実行し、再現しないことを確認する。
    ```bash
    set -o pipefail
    cmake --build "$REPRO_BUILD"
    QT_QPA_PLATFORM=offscreen timeout 60 "$REPRO_BUILD/repro" > "$EV/repro-after.log" 2>&1; echo "exit=$?" | tee -a "$EV/repro-after.log"
    ```
13. patch fileとprovenanceを保存する。
    ```bash
    set -o pipefail
    git -C "$MOD" format-patch -1 -o "$EV/" HEAD
    git -C "$MOD" log -1 --format="%H %s" HEAD | tee -a "$EV/provenance.md"
    ```
    `provenance.md` に、元commit hash、Change-Id、Gerrit URL、元branch、公開originでの有無と公開tagの有無（step 3）、Jiraの「Fix versions」（step 4）、対象version、`(cherry picked from commit ...)` と `(adapted from commit ...)` のどちらを使ったか、元fixとの差分の理由、移植したtest、参照日時を書く。
    ```bash
    git -C "$MOD" log -1 --format=%B HEAD | grep -E "^\((cherry picked|adapted) from commit [0-9a-f]{40}\)$"; echo "provenance grep exit=$?"   # 0であること
    ```

## 判定基準
- pass: 対象versionでbugが再現し（step 5）、backport後に再現せず（step 12）、関連autotestが全passし（step 10）、移植したtestがfix無しでFAILした（step 11の`FAIL!`行と`restored exit=0`）。
- pass: `provenance.md`に元commit、Change-Id、Gerrit URL、公開originでの有無、差分理由があり、backport commitのmessageに`(cherry picked from commit <sha1>)`か`(adapted from commit <sha1>)`があり、`Pick-to:`の行が無い。
- pass: 3案（patch releaseへ上げる、patchを当てる、製品側で回避）の比較と選んだ理由が`decision-log.md`にある。
- pass: step 4で0件だった場合、「public branchに無い」という記録と、Jiraの「Fix versions」とcommercialの経路の確認結果が`decision-log.md`にある。
- fail: backport後も再現する、または既存testがfailする。
- fail: 移植したtestがfix無しでもpassする（testがbugを捕まえていない）。
- 未判定: 元fixの依存commitが多く、持ち込む範囲を決められない。候補commit一覧を報告し、userに範囲を決めてもらう。
- 未判定: 元fixが公開originのどのbranchにもtagにも無い。license判断を人へ回す。公開originのbranchにあり公開tagが無いだけの場合は、未判定にせず「未release」と記録して進める。
- 人が確認する3点:
  - `repro-before.log`が再現、`repro-after.log`が非再現で、両方の`repro-ldd.txt`が`$QT_BUILD`配下のlibを指しているか。
  - `tests-without-fix.log`に移植したtest関数の`FAIL!`行があり、`restored exit=0`か。`provenance.md`の元commitが`tags-containing.txt`か`branches-containing.txt`にあり、backport commitのmessage末尾が`(cherry picked from commit ...)`か`(adapted from commit ...)`か。
  - （PMが確認できる点）`measurements.csv`の再現回数が、backport前はN回中1回以上、backport後は同じN回中0回で、Nが前後で同じか。`decision-log.md`の3案の比較に選んだ理由があり、外部への送信（Support Center、Gerrit）をした場合は承認者と日付があるか。

## 証拠
- `<evidence-root>/backport-qt-fix/`
  - `environment.yaml`: 対象version、tag、取得元、configure option、compiler。必須。
  - `evidence.md`: command、再現/非再現のexit code、autotest出力の要点、参照URLと日時。必須。
  - `decision-log.md`: 3案の比較と選んだ理由、公開tagの判定、依存commitの扱い、API差の置き換え判断、conflictの解消、test移植可否。必須。
  - `measurements.csv`: backport前後のreproducer実行結果（再現回数）。必須。
  - `provenance.md`: 元commit、Change-Id、Gerrit URL、公開tag、対象version、差分理由。
  - `0001-*.patch`: backport patch。
  - `tags-containing.txt`、`branches-containing.txt`、`backport-search.txt`、`jira-fixversions.json`、`submodules.txt`、`repro-ldd.txt`、`configure.log`、`build.log`。
  - `tests-with-fix.log`、`tests-without-fix.log`、`repro-before.log`、`repro-after.log`。

### 根拠（source位置）
- 検証状況: command実行済み（gitのcherry-pick、apply、amの挙動をscratch repoで確認（git 2.56.0））。
- 公開repositoryのSPDX式の例: 6.10.2 `qtbase/src/corelib/io/qurl.cpp:1-3`。
- 手でのcherry-pickで`Pick-to:`を消す規則: Branch Guidelines（https://wiki.qt.io/Branch_Guidelines?action=raw 、2026-10-14参照）。
- 公開qtbaseの`-lts-lgpl` tag: 2026-10-14の`git ls-remote --tags https://code.qt.io/qt/qtbase.git`では5.15が`v5.15.19-lts-lgpl`、6.2が`v6.2.13-lts-lgpl`、6.5が`v6.5.10-lts-lgpl`、6.8が`v6.8.4-lts-lgpl`までだった。
- 公開LTS branchの更新: 2026-10-14の`git ls-remote https://code.qt.io/qt/qtbase.git`で、`refs/heads/5.15`は`v5.15.19-lts-lgpl^{}`（c68297f）と、`refs/heads/6.8`は`v6.8.4-lts-lgpl^{}`（ed77a3c）と一致した。
- 商用releaseだけのfixの例: QTBUG-151273のFix versionsは`6.8.10`、`6.12.1`等で、公開の6.8は`v6.8.4-lts-lgpl`までである（2026-10-14確認）。
- `(adapted from commit <sha1>)`と、devへ出してcherry-pickで降ろす規則: QUIP 16（https://code.qt.io/cgit/meta/quips.git/plain/quip-0016-branch-policy.rst 、2026-10-14参照）。
- sanitize-commit: qtrepotools c4da0db `git-hooks/sanitize-commit:673`（"Commit on LTS branch is not a cherry-pick"）、`:298`（既定のLTS一覧）。
- step 7の`cherry-pick --continue`が`-x`の行を残すこと、`git apply --3way`のrepository外のerror、`git am -3`でbaselineの上に1 commitが積まれること、step 11の`checkout HEAD~1 -- src/`と`git rm`と復元の挙動: scratch repoで確認した（git 2.56.0）。

## 終了条件
- 完了: 判定基準のpassを満たし、patch fileと`provenance.md`が保存されている。
- 中断: 対象versionで再現しない（step 5）。対象versionにbugが無いか再現条件が異なるので、試した条件を`decision-log.md`に書き、backport不要として`support/legacy-qt-support.md`へ戻る。
- 中断: 対象versionに元fixの前提となるAPIが無く、書き換えがroot causeの再実装になる。fixを新規に作る必要がある旨を報告する。
- escalation: 公開originに無い（commercial-onlyの可能性がある）fixをOSS版へ適用する判断が必要。ABIに影響するheader変更が必要。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜12時間（前提条件のとおりQt本体のbuildは1時間を超える見込みで、その時間を含む）、人の指示と確認 1〜3時間、承認待ちの暦日 0〜3日（Qt本体のbuildの承認、commercial-onlyのfixとABIの判断）。conflictの量と、対象versionとのAPI差の確認量で大きく変わる。

## 成果物
- `COMMON.md`の「顧客向け要約」8行と報告8項目。このPlaybookでの読み替え:
  1. 結論は「古いQtに修正を移して直った／条件付き／移せない」と確度（再現と非再現の回数）。
  2. 原因の側は元の修正が直したQt本体の不具合で、「現時点の見立て」として書く。
  3. 暫定策は3案の（c）（製品側の回避）の有無と検証の有無。
  4. 影響範囲は対象のQt versionと製品、image再buildの要否、OTAで配れるか、再試験の範囲。
  5. いつといくらは、移植と検証の人日、今後Qt更新ごとに修正を持ち続ける費用（`support/maintain-private-qt-patchset.md`）。Support Centerの回答待ちは契約上の応答期限（あれば。公開値はStandard 2営業日、Premium 1営業日）、無ければ「未確定（確定に必要な作業、担当、確定予定日）」。
  6. riskは移せなかったtestの範囲と、公開されていない修正の扱い（license判断待ち）。
  7. 決めてほしいことは3案のどれを採るか。判断者はPM、公開されていない修正を使うかは法務。
  8. 体制は担当、承認者、Support Centerや外部への依頼と回答期限、次の報告日。
- 3案（patch releaseへ上げる、patchを当てる、製品側で回避）の比較。
- backport patchと、元fixとの差分の説明。
- 対象versionでの再現確認と、backport後の非再現確認。
- autotestの結果、fix無しでのFAIL確認、移植できなかったtest。
- `provenance.md`。

## 次のPlaybook
- 製品のQt patchsetへ取り込む場合は`support/maintain-private-qt-patchset.md`へ。patch file、`provenance.md`、testの実行方法を引き継ぐ。
- upstreamのstable branchにも同じfixを届けたい場合は、stable branchへ直接changeを出さない。changeはdevに対して出し、cherry-pickで降ろす（QUIP 16「Changes are generally developed and submitted against the dev branch」、https://code.qt.io/cgit/meta/quips.git/plain/quip-0016-branch-policy.rst 、2026-10-14参照）。sanitize-commitの "Commit on LTS branch is not a cherry-pick" が出るのは、`sanity.<repo>.lts-branch`設定か既定のLTS一覧（`5.6 5.9 5.12 5.15 6.2 6.5`。6.8は含まれない。根拠節）にあるbranchだけなので、この警告が出ないことを根拠にしない。届け方は次の3つに分ける。
  - devのchangeがまだ開いている → そのchangeの`Pick-to:`を見直すよう`upstream/prepare-gerrit-change.md`へ。
  - merge済みで、対象が公開のopen stable branch（QUIP 16のStable） → author自身がGerrit UIのcherry-pick機能か、公開branchにmergeされたcommitからの`git cherry-pick -x`でchangeを作る（Branch Guidelines「Alternatively, use the gerrit UI to cherry-pick a change into target branches.」、https://wiki.qt.io/Branch_Guidelines 、2026-10-14参照）。`git cherry-pick -x`で作った場合は、commit messageの`Pick-to:`の行を消し、Change-Idは変えない（同Branch Guidelines「edit out any Pick-to: footers」）。作成と投稿はuserが行う。agentは対象branch、Change-Id、再現結果を`decision-log.md`にまとめる。
  - 対象がcommercial-only phase（strict/very strict）のLTS → 公開Gerritからは出せない（QUIP 16「Submitting changes directly to a strict LTS branch is not possible」「strict and very strict phases affect only commercial releases」）。commercial licenseeはSupport Centerで依頼し（組織の承認を得てuserが送る）、OSS userは`-lts-lgpl` tagの公開を待つか、`support/maintain-private-qt-patchset.md`で製品側に持つ。
  - 判断に迷う（対象branchがどの区分か分からない、QUIP 16の表のどの行に当たるか分からない） → 元のGerrit change上のcommentでuserが質問する。そのcomment案を`decision-log.md`に書く。
- step 5で再現しなかった場合は、終了条件のとおり`support/legacy-qt-support.md`へ戻る。`decision-log.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
