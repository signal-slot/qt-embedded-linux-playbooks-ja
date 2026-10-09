# 製品用Qt patchsetを保守する

## 目的
製品固有のQt patchを、各patchの目的・upstream status・検証方法が分かる形で管理し、base Qtの更新時に順番に適用・検証して、不要になったpatchを根拠付きで削除する。

## 前提条件
- 新しいpatchを製品Qtに持ち始める場合（`upstream/prepare-qt-patch.md`、`upstream/prepare-gerrit-change.md`、`upstream/prepare-qt-bug-report.md`、`support/backport-qt-fix.md`から来た場合）は、持ち始めるかをuserが決めるための材料として、次の3点を`decision-log.md`に書く。
  - 製品releaseまでにupstreamのpatch releaseが出るか。Jiraの`Fix versions`と、Qtのrelease計画（wikiの`Qt_<major>.<minor>_Release` page、例: https://wiki.qt.io/Qt_6.12_Release 。一覧は https://wiki.qt.io/Category:Release 。参照日を書く）で確かめる。出るならpatchを持たずにQtを更新する選択肢を並べる。
  - Qt更新ごとのrebase costと検証方法。patchが触るfileの直近1年の変更commit数（`git log --since=1.year --oneline -- <file> | wc -l`）と、patchを検証するautotestかreproducerがあるか。検証方法が無いpatchは持ち始めない案を併記する。
  - userの組織がcommercial licenseeなら、Support Centerから修正版（patchかpatch release）が出るか。問い合わせは外部への送信なので、組織の承認（`COMMON.md`の「承認が必要な操作」）を得てuserが行う。対象versionのsupport状態と契約（Standard、Premium、Extended Support、ESM、PSM）は`support/legacy-qt-support.md`のstep 6で確かめる。契約の種類の確認では、Standard Supportの範囲がminimal reproducer applicationとTier 1 deviceのpre-built imageであること、自社で改変したQtのsupportにはPremium Supportが要ることを確認項目にする（`GLOSSARY.md`の「Support Center」）。private patchsetを当てたQtでの問題は改変したQtに当たりうるので、契約がPremiumかを`decision-log.md`に書く。
  - 持つ場合の出口。patchの責任者（社内の担当者か役割）と、外す条件（upstreamのchange URLと、そのfixが入る予定のQt version。例: 「https://codereview.qt-project.org/c/qt/qtbase/+/<番号> が6.8.<n>に入ったら外す」）。外す条件を書けないpatchは持たない案（製品側での回避、Qt更新を待つ）を併記する。経験則では、private patchsetのcostはpatchの数より責任者と外す条件の不在で膨らむ。
- 用語（quiltと`series`、LTS、Support Center）は`GLOSSARY.md`を参照する。
- patchの適用対象となるQt source（tag、tarball、またはvendor recipeのsource）と、patch fileまたはpatchを積んだbranchにアクセスできる。
- Qtをbuildできる環境がある。build確認は自分のbuild directoryで行う。Qt本体のbuildが1時間を超える見込みなら、`COMMON.md`の停止条件に従い、開始前に見積もりを示して承認を得る。
- patchの再構成と検証は、自分でcloneしたQt source tree（`$QT_SRC`）で行う。そのtree内のbranch作成、`git am`、cherry-pick、rebase、local commitは`COMMON.md`の例外（自分でcloneしたQt source tree）に当たり承認不要である。
- 製品側のpatch file、`series`、recipe、patchを積んだ製品のbranchは対象repositoryであり、変更はuserが依頼した範囲に限る。そこへのcommit、push、branch削除は`COMMON.md`の承認対象である。調査段階では一覧と判定だけを作る。
- Qt sourceの`git fetch`はdownloadに当たるので承認を得る。
- 商用Qt由来のpatchが含まれる場合、OSS版への適用はlicense判断を人へ回す。商用Qt由来とは、元commitが公開origin（`code.qt.io`）のどのbranchにもtagにも無いものを指す。公開originのbranchにあり公開tagが無いだけのcommitは公開済みとして扱う（`support/backport-qt-fix.md`のstep 3）。

## 入力
- patchの所在（`patches/*.patch`、quiltの`series`、Yoctoの`.bbappend`、git branch）。
- 現在のbase version（例: `v6.8.1`）と、更新先のbase version（例: `v6.8.2`）。更新しない場合はその旨。
- 対象Yocto release（Yoctoで管理している場合）。
- 既存の管理情報（README、commit message、Jira/Gerrit URL）。
- `support/legacy-qt-support.md`や`support/backport-qt-fix.md`の`patch-inventory.md`、`provenance.md`があればそれ。

## 実行手順
1. 出力先と変数を初期化し、patchの管理形態を特定して適用順を取り出す。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/maintain-private-qt-patchset"; mkdir -p "$EV"
   : "${QT_SRC:?}" "${QT_BUILD:?}" "${PATCH_DIR:?}" "${SCRATCH:?}"   # 絶対path。PATCH_DIRは製品側のpatch directory
   OLD=v6.8.1; NEW=v6.8.2; MOD="$QT_SRC/qtbase"
   ls "$PATCH_DIR"/*.patch | sort | tee "$EV/patch-files.txt"
   cat "$PATCH_DIR/series" 2>/dev/null | tee "$EV/series.txt"
   grep -rn -E "SRC_URI.*file://.*\.patch" <layer>/recipes-qt/ | tee "$EV/recipe-patches.txt"
   git -C "$MOD" log --oneline "$OLD..product/${OLD#v}" 2>/dev/null | tee "$EV/branch-patches.txt"
   wc -l "$EV/patch-files.txt" "$EV/series.txt" "$EV/recipe-patches.txt" "$EV/branch-patches.txt"
   ```
   `git format-patch`の連番、quiltの`series`、Yoctoの`SRC_URI += "file://0001-xxx.patch"`のいずれかから適用順を`patch-inventory.md`に書く。4つの一覧がすべて0件の場合は、patchの所在が誤っているので「対象なし」と判定せず、userに所在を確認する。管理形態が複数混在している場合はその事実を`decision-log.md`に書く。
2. patchをgit branchとして再構成する。branch管理でない場合は、`$QT_SRC`内で現baseのtagから`git am`で積む。
   ```bash
   set -o pipefail
   git -C "$MOD" checkout -b "rebuild/${OLD#v}" "$OLD"
   while read -r p; do
     if git -C "$MOD" am -3 "$p" > "$EV/am-$(basename "$p").log" 2>&1; then
       echo "$(basename "$p") am-ok"
     else
       git -C "$MOD" am --abort
       if patch -d "$MOD" -p1 --dry-run < "$p" > "$EV/dryrun-$(basename "$p").log" 2>&1; then
         echo "$(basename "$p") am-failed patch-dry-run-ok"
       else
         echo "$(basename "$p") am-failed patch-dry-run-failed"
       fi
     fi
   done < "$EV/patch-files.txt" | tee "$EV/apply-old-base.txt"
   git -C "$MOD" log --oneline "$OLD..HEAD" | wc -l
   ```
   loopの入力は適用順のlistにする。quiltの`series`がある場合は`sed "s|^|$PATCH_DIR/|" "$EV/series.txt"`で絶対pathにしたlistを`patch-files.txt`の代わりに使い、Yoctoでは`SRC_URI`の順に並べる。Yoctoはpatchをquiltで当て、fuzzを許し、mail header（`From:`、`Subject:`）が無いpatchも多いので、`git am`の失敗だけで「現baseで当たらない」と判定しない。headerの無いunified diffは`git am -3`がexit 128で失敗するが、行がずれていても`patch -p1 --dry-run`はexit 0（`Hunk #1 succeeded at 2 (offset 1 line)`）で当たる（根拠節）。`am-failed patch-dry-run-ok`のpatchは、`patch -d "$MOD" -p1 < <patch>`で当ててから`git -C "$MOD" add -A`と`git -C "$MOD" commit -F <patch冒頭から作ったmessage file>`でcommitにする。`am-failed patch-dry-run-failed`のpatchだけを「現baseで当たらない」として`patch-inventory.md`に書く。commit数がpatch数と一致するかを確認し、差を`decision-log.md`に書く。
3. 各patchのheaderを点検し、不足を`patch-inventory.md`に書く。commit message（patch fileの冒頭）に次があるかを確認する。
   - 目的（何のbug/要件か）とJira ID。
   - `Upstream-Status:`。使える値と書式は、対象Yocto releaseのOpenEmbedded patch規約（Contributor Guide等）で確認し、参照したURLと日時を`evidence.md`に書く。値の一覧はreleaseによって変わるので、このPlaybookには固定しない。
   - 対象Qt versionと、製品固有かどうか。
   - 検証方法（autotest名、またはreproducerのpath）。
   ```bash
   set -o pipefail
   for p in "$PATCH_DIR"/*.patch; do echo "== $p"; grep -E "^(Upstream-Status|Change-Id|Fixes|Task-number):|(cherry picked|adapted) from commit" "$p" || echo "  (no status header)"; done | tee "$EV/headers.txt"
   ```
   手で移植したpatchは、QUIP 16の書式で`(adapted from commit <sha1>)`と元commitを書いている場合がある（https://code.qt.io/cgit/meta/quips.git/plain/quip-0016-branch-policy.rst 、2026-10-14参照）。`(cherry picked from commit ...)`と同じく元commitの手がかりとして扱う。
   headerの追加はpatch fileの変更なので、userの依頼範囲内でのみ行う。
4. upstreamに含まれたかを確認する。更新先baseに対して、Change-Id、cherry-pick元hash、patch内容の3通りで探す。
   ```bash
   set -o pipefail
   git -C "$MOD" fetch --tags origin
   git -C "$MOD" log --oneline "$OLD..$NEW" --grep="<Change-Id>"
   git -C "$MOD" log --oneline "$OLD..$NEW" --grep="cherry picked from commit <sha>" --grep="adapted from commit <sha>"
   git -C "$MOD" cherry "$NEW" "rebuild/${OLD#v}" | tee "$EV/git-cherry.txt"
   ```
   `git cherry`で`-`が付いたcommitは、同じ差分がupstreamに存在する。`+`でもChange-Id一致があれば、差分が変わって取り込まれているので手で比較する。結果を`patch-inventory.md`の「upstream状態」列に書く。`git-cherry.txt`が0行の場合は、branchにcommitが無いので判定しない。更新先baseが公開のLTS branch（5.15、6.8等）の公開tagの場合、商用releaseだけに入ったfixは公開treeに無いので、検索が0件でも「upstreamに無い」とは書かず「公開treeに無い」と書く。Jiraの「Fix versions」を確認し、userの組織がcommercial licenseeならSupport Center（https://account.qt.io/support ）で確認する経路を示す。問い合わせはuserが組織の承認を得て行う。
5. 削除判定をする。次のいずれかなら「削除候補」とし、根拠（commit hash、tag）を書く。
   - 更新先baseに同じChange-Idまたは同じ差分がある。
   - patchが対処した問題のupstream fixが別の形で入っており、reproducerが更新先baseで再現しない。
   - patchの対象code（file、関数）が更新先に存在しない。
   削除候補でもworkaround patchは、upstream fixの挙動が製品要件と同じかをreproducerで確認してから削除する。削除候補のcommit hashを1行1つで`$EV/drop.txt`に書く。
6. 更新先baseに、削除候補を除いたcommitを積み直す。元branchは残し、新branchで行う。`git rebase --skip`はconflictで止まったときしか使えず、conflictしない削除候補が残るので使わない。
   ```bash
   set -o pipefail
   git -C "$MOD" log --reverse --format=%H "$OLD..rebuild/${OLD#v}" > "$EV/all-commits.txt"
   grep -v -x -F -f "$EV/drop.txt" "$EV/all-commits.txt" > "$EV/keep-commits.txt"
   wc -l "$EV/all-commits.txt" "$EV/drop.txt" "$EV/keep-commits.txt"
   git -C "$MOD" checkout -b "rebuild/${NEW#v}" "$NEW"
   while read -r c; do
     if git -C "$MOD" cherry-pick -x "$c" > /dev/null 2>&1; then echo "$c clean"; else echo "$c conflict"; break; fi
   done < "$EV/keep-commits.txt" | tee "$EV/rebase-log.txt"
   ```
   drop.txtに入れたcommitは積まれない（根拠節）。`all-commits.txt`の行数が「keep + drop」と一致しない場合は、drop.txtのhashが誤っている。conflictで止まった場合は、`git -C "$MOD" status --short` → 解消 → `git -C "$MOD" add <file>` → `GIT_EDITOR=true git -C "$MOD" cherry-pick --continue`を行い、`keep-commits.txt`の残りから再開する。各patchの結果（clean/conflict解消/drop）を`rebase-log.md`に書く。
7. buildし、各patchの検証を実行する。
   ```bash
   set -o pipefail
   cmake --build "$QT_BUILD" --parallel > "$EV/build.log" 2>&1; echo "build exit=$?"
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$QT_BUILD/qtbase" -R "^tst_<class>$" --no-tests=error --output-on-failure > "$EV/tests.log" 2>&1; echo "ctest exit=$?" | tee -a "$EV/tests.log"
   ```
   `$QT_BUILD`は更新先base用に新しく作ったbuild directoryにし、configureは`support/backport-qt-fix.md`のstep 5と同じcommandで行う。Qt 5.15では`make -C "$QT_BUILD" -j"$(nproc)"`と`make -C "$QT_BUILD/qtbase/tests/auto/<area>/<class>" check`を使う。autotestが無いpatchは、`patch-inventory.md`の検証方法（reproducer）を`timeout 60`付きで実行し、exit codeを書く。検証方法が無いpatchは「未検証」とし、再現条件を人に確認する項目として報告する。
8. patch seriesを再生成する。出力は`$SCRATCH`に置き、製品側の`$PATCH_DIR`へ反映するのはuserの依頼範囲内で、承認を得てから行う。
   ```bash
   set -o pipefail
   git -C "$MOD" format-patch -o "$SCRATCH/patches-${NEW#v}/" "$NEW..rebuild/${NEW#v}"
   diff <(ls "$PATCH_DIR" | sed 's/^[0-9]*-//') <(ls "$SCRATCH/patches-${NEW#v}/" | sed 's/^[0-9]*-//') | tee "$EV/series-diff.txt"
   ```
   Yoctoでは`.bbappend`の`SRC_URI`と`FILESEXTRAPATHS`配下のfileを揃え、`bitbake -c do_patch qtbase`が成功することを確認する。`FILESEXTRAPATHS:prepend`のような`:`区切りのoverride構文は、Yocto 3.4（honister）以降の正式な書き方で、`_prepend`等の旧構文を置き換えた。kirkstone以降のbitbakeは`:append`/`:prepend`/`:remove`だけを認識する。dunfellはyocto-3.1.11以降、hardknottはyocto-3.3.3以降のbitbakeが両方を受け付ける。それより前のdunfell/hardknottとgatesgarth以前では旧構文だけを使う（根拠節）。既存の`.bbappend`の書き方とYocto releaseが合っているかを確認する。差分（追加・削除・rename）を`decision-log.md`に書く。
9. inventoryを完成させる。`patch-inventory.md`の列は、file名、目的、Jira/Gerrit URL、`Upstream-Status`、対象version、分類（製品固有/一般fix/workaround）、責任者、外す条件（upstreamのchange URLとversion）、検証方法、検証結果、判定（keep/drop/未判定）、根拠とする。責任者と外す条件が空の行は「未判定」とし、userに確認する。製品固有patchの外す条件は「製品側の要件が無くなったとき」のように製品側の条件で書く。
10. 保守の工数を`patch-inventory.md`の冒頭の要約に書く。Qt更新1回あたりの作業見込みを人日のrange（楽観〜悲観）で、rebaseとconflict解消、Qtと製品のbuild、再検証（autotestとreproducer、実機確認）の内訳付きで書く。今回の更新で実測した時間があればそれを根拠にし、無ければ仮置きと明記する。年間の更新回数の想定（追従するpatch releaseの頻度）は、userと合意した仮置きとして`decision-log.md`に書き、1回あたりの見込み × 回数を年間工数（人日）として書く。

## 判定基準
- pass: すべてのpatchが`patch-inventory.md`に載り、各行に`Upstream-Status`、分類、責任者、外す条件、検証方法、判定、根拠がある。
- pass: `patch-inventory.md`の要約に、Qt更新1回あたりの作業見込み（人日のrangeと内訳）、年間の更新回数の想定（合意した人）、年間工数がある。
- pass: 更新先baseで、keepのpatchがすべてclean適用またはconflict解消済みで、buildが通り（`build exit=0`）、検証方法のあるpatchがすべてpassしている。
- pass: 削除候補それぞれに、upstream commit hashまたは非再現のexit codeの根拠があり、`rebuild/<新version>`にそのcommitが含まれない。
- fail: 適用できないpatch（`am-failed patch-dry-run-failed`）が残り、対処方針が無い。
- fail: 検証方法のあるpatchがfailする。
- 未判定: 検証方法が無いpatchが残る。件数と名前を報告し、再現条件をuserに確認する。
- 未判定: 商用Qt由来のpatchの扱い。人へ回す。
- 未判定: 責任者か外す条件が空の行が残る。件数と名前を報告する。
- 人が確認する3点:
  - `patch-inventory.md`の行数が`patch-files.txt`（または`series.txt`）の行数と一致し、`tests.log`に`tests failed out of <1以上>`の行があるか。新しく持ち始めるpatchなら、`decision-log.md`に前提条件の3点があるか。
  - dropした各patchについて、根拠のupstream commit hashが`git -C "$MOD" tag --contains <hash>`で更新先のtagに含まれるか（1件は自分で実行する）。
  - （PMが確認できる点）`patch-inventory.md`の要約で、keep・drop・未判定の件数の和が全patch数と一致し、責任者が空の行が0件か（残る場合は件数と確認先があるか）。年間工数が「1回あたりの見込み × 年間の更新回数」で再計算でき、回数に合意した人が書かれているか。

## 証拠
- `<evidence-root>/maintain-private-qt-patchset/`
  - `environment.yaml`: 現baseと更新先baseのtag/hash、管理形態、Yocto release、build環境。必須。
  - `evidence.md`: command、`git cherry`の出力、build/test出力の要点、参照したGerrit URL、OE patch規約のURLと日時。必須。
  - `decision-log.md`: 各patchのkeep/drop判断と根拠、header不足、license判断を人へ回した項目、製品側への反映の承認記録。必須。
  - `patch-inventory.md`: inventory表。
  - `apply-old-base.txt`、`am-*.log`、`dryrun-*.log`: 現baseでの適用結果。
  - `all-commits.txt`、`drop.txt`、`keep-commits.txt`、`rebase-log.txt`、`rebase-log.md`: patchごとの積み直しの結果。
  - `tests.log`: autotest出力。
  - `series-diff.txt`: 再生成したseriesとの差分。

### 根拠（source位置）
- 検証状況: command実行済み（`git am -3`、`patch --dry-run`、dropの挙動をscratch repoで確認（git 2.56.0））。
- step 2の`git am -3`と`patch -p1 --dry-run`の挙動、step 6のdrop.txtで3 commitのうち2番目を除くと残り2 commitだけが積まれること: scratch repoで確認した（git 2.56.0、GNU patch）。
- `(adapted from commit <sha1>)`: QUIP 16（https://code.qt.io/cgit/meta/quips.git/plain/quip-0016-branch-policy.rst 、2026-10-14参照）。
- override構文: poky `documentation/migration-guides/migration-3.4.rst` "Override syntax changes"、kirkstone `bitbake/lib/bb/data_smart.py:29-30`。dunfellとhardknottでの読み替え: bitbake commit a6d5fb75（1.46）、f8d1bc20（1.50）を`git tag --contains`で確認。

## 終了条件
- 完了: 判定基準のpassを満たし、`patch-inventory.md`と`rebase-log.md`が保存されている。
- 中断: conflict解消がroot causeの再実装になるpatchがある。そのpatchを`upstream/prepare-qt-patch.md`または`support/backport-qt-fix.md`の対象として報告する。
- 中断: patch fileやrecipeの変更が必要だが、userの依頼範囲外であるか、承認が得られない。
- escalation: 商用Qt由来patchのlicense。public headerを変えるpatchのABI影響。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜16時間（前提条件のとおりQt本体のbuildは1時間を超える見込みで、その時間を含む）、人の指示と確認 2〜4時間（削除候補とinventoryの確認）、承認待ちの暦日 1〜5日（Qt本体のbuildとpatch fileへの反映の承認）。patchの数とconflictの数に比例して延びる。

## 成果物
- `COMMON.md`の「顧客向け要約」8行と報告8項目。このPlaybookでの読み替え:
  1. 結論は「更新先のQtへ独自の修正を載せ替えられた／条件付き／できない」と確度。
  2. 「この作業が証明しないこと」（例: 検証方法の無い修正の効果、実機での長時間動作）。
  3. 当たらない修正の扱い（作り直し、外す、待つ）と検証の有無。
  4. 影響範囲は持ち続ける修正の件数（keep・drop・未判定）と、image再buildの要否。
  5. いつといくらは、今回の作業の人日と、Qt更新1回あたりの見込みと年間工数（人日）。The Qt Companyやvendorの回答待ちは契約上の応答期限（The Qt Companyの公開値はStandard 2営業日、Premium 1営業日。実際は契約で確認）か「未確定（確定に必要な作業、担当、確定予定日）」。
  6. riskは責任者のいない修正、外す条件の無い修正が残ることで、Qt更新のたびに費用がかかり続けること。
  7. 決めてほしいことは、未判定の修正の扱いと年間の更新回数。判断者はPM。
  8. 体制は修正ごとの責任者、外部への問い合わせと回答期限、次の報告日。
- `patch-inventory.md`（冒頭に保守工数の要約。keep/drop/未判定の件数と一覧、責任者と外す条件が空の行）。
- 更新先baseでの適用結果とtest結果。
- 削除したpatchと根拠。
- 再生成したseriesまたはrecipe差分（依頼範囲内のとき）。

## 次のPlaybook
- 更新先baseで当たらないpatchを作り直す場合は`support/backport-qt-fix.md`へ。該当patch、元commit、対象versionを引き継ぐ。
- `Upstream-Status: Pending`の一般fixをupstreamへ出す場合は、devで作り直す必要があるので`upstream/prepare-qt-patch.md`へ。patchと検証結果を引き継ぐ。
- base更新が製品のQt minor version upgradeを伴う場合は`migration/qt-version-upgrade.md`へ。`patch-inventory.md`を引き継ぐ。
- Yoctoでの適用やbuildに問題が出た場合は`embedded/yocto-qt-integration.md`へ。recipe差分と`bitbake`の出力を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
