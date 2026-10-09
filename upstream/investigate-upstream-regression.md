# Qt upstream regressionを特定する

## 目的
再現するQt versionと再現しないQt versionの間で、regressionを導入したQt本体のcommitを`git bisect`で特定し、その変更が意図的な挙動変更かbugかを判断する材料を揃える。

## 前提条件
- 再現手順が自動化されているか、少なくとも手動で数分以内に判定できる。判定に製品全体が必要なら、先に`upstream/prepare-minimal-reproducer.md`を実行する。
- good version（再現しない）とbad version（再現する）が同じmajor version内にある。Qt 5とQt 6の間のbisectは行わず、Qt 6側で最初に再現するminor versionを探す作業に置き換える。
- Qt sourceをbuildできる環境がある。diskの目安は50 GB以上（このPlaybook集の目安。build directoryをversionごとに作るので、その数だけ増える）。build時間は`upstream/prepare-qt-patch.md`の前提条件と同じ方法（`ninja -n`の全step数と最初の10分の進み具合からの外挿）で見積もり、外挿であると書く。incremental buildの時間はbisectの最初の1回で実測し、残りの回数（`git bisect`が表示する残りstep数）を掛けて見込みを更新する。bisectは1時間を超える見込みなので、`COMMON.md`の停止条件に従い、開始前に見積もりを示して承認を得る。
- Qt sourceのclone、`git fetch`、submoduleの取得はdownloadに当たるので承認を得る。
- 変更するのは自分でcloneしたQt source tree（`$QT_SRC`）と自分のbuild directoryだけである。`$QT_SRC`内のcheckoutとbisectは`COMMON.md`の例外（自分でcloneしたQt source tree）に当たり承認不要である。

## 入力
- `debugging/investigate-qt-framework-bug.md`の報告と、`environment.yaml`、`evidence.md`、`decision-log.md`、`measurements.csv`（再現率）。
- 再現するversion、再現しないversion、再現手順またはreproducerのpath。
- 疑われるmodule（stack traceや症状から）。不明ならその旨。
- bisect所要時間の上限（user指定。未指定なら8時間を目安とし、`decision-log.md`に書く）。

## 実行手順
1. 出力先と変数を初期化する。以降のcommandは同じshellで実行する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/investigate-upstream-regression"; mkdir -p "$EV"
   : "${QT_SRC:?}" "${QT_BUILD_ROOT:?}" "${REPRO_SRC:?}" "${SCRATCH:?}"   # 絶対path。例: QT_SRC=/work/qt5 QT_BUILD_ROOT=/work/qt-builds
   GOOD=v6.7.3; BAD=v6.8.0                                                # 例。入力のversionに替える
   ```
2. good/badをtagで確定し、祖先関係を確認する。
   ```bash
   set -o pipefail
   git -C "$QT_SRC" fetch --tags origin
   git -C "$QT_SRC/qtbase" fetch --tags origin
   git -C "$QT_SRC" tag | grep -E "^v6\." | sort -V | tail -20
   git -C "$QT_SRC/qtbase" merge-base --is-ancestor "$GOOD" "$BAD"; echo "is-ancestor exit=$?"
   git -C "$QT_SRC/qtbase" merge-base "$GOOD" "$BAD" | tee "$EV/merge-base.txt"
   git -C "$QT_SRC/qtbase" rev-list --count "$(cat "$EV/merge-base.txt")..$BAD"
   ```
   Qtのrelease tagは別々のrelease branch上にあるので、minor versionをまたぐと多くの場合`is-ancestor exit=1`になる（実例は根拠節）。この場合、`git bisect`は最初にmerge baseの検証を求め、範囲（merge base..bad）にはgood側branchへcherry-pickされたcommitのdev側の元commitも含まれる。そのため、good側のbuildには、merge baseのcommitそのものを使う。merge baseで非再現であることをstep 5で確認し、確認できればmerge baseをgoodとしてbisectする。merge baseで再現した場合は、regressionはgood側branchにも入っているので、good versionの選び方を見直して`decision-log.md`に書く。Qt 5.15は`v5.15.2`の後、`v5.15.3-lts-lgpl`以降の形式でOSS公開tagが付く（`GLOSSARY.md`の「LTS」）。commercial-onlyの版は`code.qt.io`にtagが無いことがあり、その場合は近い公開tagで代替し、`decision-log.md`に書く。
3. reproducerの判定をexit codeにする。bisect scriptから呼べるように、再現時に非0、非再現時に0で終了するようにする。GUIのreproducerはtimeoutで止める。
   ```bash
   QT_QPA_PLATFORM=offscreen timeout 60 <reproducer-build>/repro; echo "exit=$?"
   ```
   `exit=124`はtimeoutであり、再現とも非再現とも扱わない。視覚的にしか判定できない場合は、`QQuickWindow::grabWindow()`やlog出力で判定できる形にreproducerを直し、できなければ手動bisectにする。
   次に、1 commitあたりの試行回数Nを決める。再現率pは、入力の`measurements.csv`のbad側の再現率を使う。bad側の実行が20回未満なら、bad側で20回実行して測り直す。Nは (1−p)^N < 0.01 を満たす最小の整数で、p=0.3ならN=13、p=0.5ならN=7、p=0.9ならN=2、p=1ならN=1である。1回でも再現したcommitはbad、N回すべて非再現のcommitだけをgoodとする。1回の非再現でgoodとすると、再現率30%の症状では70%の確率で誤ってgoodとし、誤ったcommitに収束する。0.01は1 commitをgoodと誤る確率の上限で、経験則による仮置きである。bisectは約log2(範囲のcommit数)回判定するので、範囲が広い場合は0.001にすることをuserと相談する。p、N、計算式、採用した上限を`decision-log.md`に書く。
   ```bash
   set -o pipefail
   P=0.3   # bad側の再現率。measurements.csvから
   N="$(python3 -c "import math,sys; p=float(sys.argv[1]); print(1 if p>=1 else math.ceil(math.log(0.01)/math.log(1-p)))" "$P")"
   echo "p=$P N=$N" | tee -a "$EV/decision-log.md"
   ```
   次のどちらかに当たる場合は、bisectを始めずに止めてuserへ報告する。（a）Nが30を超える（pが約0.15未満。30は経験則による仮置き）。（b）1 commitの所要時間（incremental buildとreproducer N回）×log2(範囲のcommit数)が、入力のbisect所要時間の上限を超える。報告には、再現率を上げる案（reproducer内で同じ操作をloopさせる、負荷を掛ける、`QT_QPA_PLATFORM`やrender loopを変える）と、step 12の`git log -S`による候補の絞り込みを並べる。
4. 公開済みbinaryのpatch releaseで範囲を狭める。source buildの前に、goodとbadの間にあるpatch release（例: GOODが`v6.5.3`、BADが`v6.8.3`なら、6.6.x、6.7.x、6.8.0〜6.8.2の各patch release。beta/rcは除く）のbinaryでreproducerをbuildし、N回ずつ判定する。binaryの入手先は、Qt Online Installer、aqtinstall（第三者tool。`aqt list-qt linux desktop --arch <version>`でarchを調べ、`aqt install-qt linux desktop <version> <arch> --outputdir "$SCRATCH/qt-bin"`）、distributionのpackage、Yoctoのsstate、commercial licenseeなら商用packageである。いずれもdownloadかpackage installなので承認を得る。
   ```bash
   set -o pipefail
   for V in 6.6.3 6.7.3 6.8.0 6.8.1 6.8.2; do                 # 例。間のpatch releaseを古い順に並べる
     QB="$SCRATCH/qt-bin/$V/<arch>"; RB="$QT_BUILD_ROOT/repro-bin-$V"
     cmake -S "$REPRO_SRC" -B "$RB" -DCMAKE_PREFIX_PATH="$QB" > /dev/null && cmake --build "$RB" > /dev/null || { echo "$V build-failed"; continue; }
     r=0; i=0
     while [ "$i" -lt "$N" ]; do
       i=$((i+1))
       QT_QPA_PLATFORM=offscreen timeout 60 "$RB/repro" >> "$EV/judge-bin-$V.log" 2>&1; rc=$?
       echo "judge-bin-$V,exitcode,$i,$rc,QT_QPA_PLATFORM=offscreen,raw,$(date -Is)" >> "$EV/measurements.csv"
       [ "$rc" -ne 0 ] && [ "$rc" -ne 124 ] && r=$((r+1))
     done
     echo "$V repro=$r/$N" | tee -a "$EV/binary-narrowing.txt"
   done
   ```
   `repro=0/<N>`だった最も新しいversionを新しいGOOD、1回以上再現した最も古いversionを新しいBADとし、`decision-log.md`に書く。範囲が隣り合う2つのpatch releaseまで狭まったら、そのtagをstep 5以降の`GOOD`と`BAD`にする。binaryはrelease buildで、developer buildと設定が違うので、step 5で両端を同じ判定でsourceから確かめ直す。OSS版のLTSのstable期間の後（`-lts-lgpl` tag）は公開binaryが無いことがあり、targetのQtのようにbinaryが入手できない場合は、このstepを省いた理由を`decision-log.md`に書く。
5. good側とbad側でQtをbuildし、両端で判定が一致することを確認する。build directoryはversionごとに分け、1つのbuild directoryを別versionへ使い回さない。Qt 6のdeveloper buildはsource treeを参照するので、各versionのbuildはcheckout直後に判定まで終え、source treeを別versionへ切り替えた後に古いbuildを再利用しない。configureは`debugging/investigate-qt-framework-bug.md`のstep 6を正本とし、ここでの差分は`-nomake tests`（bisectではQtのautotestをbuildしない）だけである。compilerは対象branchのCIと同じ系列にする。
   ```bash
   set -o pipefail
   build_and_judge() {   # $1=ラベル（good/bad） $2=superrepoのrefまたはtag
     B="$QT_BUILD_ROOT/build-$1"; RB="$QT_BUILD_ROOT/repro-$1"
     git -C "$QT_SRC" checkout "$2"
     git -C "$QT_SRC" submodule update --recursive          # 初期化済みの全moduleを同じsuperrepo commitへ揃える
     git -C "$QT_SRC" submodule status | tee "$EV/submodules-$1.txt"
     mkdir -p "$B"
     (cd "$B" && "$QT_SRC/configure" -developer-build -no-warnings-are-errors -nomake examples -nomake tests -submodules qtbase,qtdeclarative) > "$EV/configure-$1.log" 2>&1 || return 125
     cmake --build "$B" --parallel > "$EV/build-$1.log" 2>&1 || return 125
     cmake -S "$REPRO_SRC" -B "$RB" -DCMAKE_PREFIX_PATH="$B/qtbase" > /dev/null && cmake --build "$RB" > /dev/null || return 125
     ldd "$RB/repro" | grep -i qt > "$EV/ldd-$1.txt"
     r=0; i=0; : > "$EV/judge-$1.log"
     while [ "$i" -lt "$N" ]; do                            # step 3のN回
       i=$((i+1))
       QT_QPA_PLATFORM=offscreen timeout 60 "$RB/repro" >> "$EV/judge-$1.log" 2>&1; rc=$?
       echo "judge-$1,exitcode,$i,$rc,QT_QPA_PLATFORM=offscreen,raw,$(date -Is)" >> "$EV/measurements.csv"
       [ "$rc" -eq 124 ] && return 124
       [ "$rc" -ne 0 ] && r=$((r+1))
     done
     echo "judge-$1 repro=$r/$N" | tee -a "$EV/judge-$1.log"
     [ "$r" -eq 0 ]
   }
   build_and_judge good "$GOOD"; echo "good exit=$?"
   build_and_judge bad "$BAD"; echo "bad exit=$?"
   ```
   step 2でmerge baseをgoodに使う場合は、superrepoのmerge base（`git -C "$QT_SRC" merge-base "$GOOD" "$BAD"`）を`build_and_judge mergebase <sha>`でbuildして判定する。`-submodules`はQt 6のconfigure optionである。Qt 5.15では`(cd "$B" && "$QT_SRC/configure" -developer-build -no-warnings-are-errors -opensource -confirm-license -nomake examples -nomake tests)`と`make -C "$B" -j"$(nproc)"`、reproducerは`"$B/qtbase/bin/qmake"`でbuildする。`ldd-*.txt`で、reproducerがそれぞれのbuildのlibに解決されていることを確認する。goodで`exit=0`（N回すべて非再現）、badで`exit=1`（1回以上再現）にならない場合は、再現条件がversion以外（configure差、環境差）にあるので中断し、報告する。
6. moduleを特定する。superrepoのtag間でmoduleごとのcommitを取る。
   ```bash
   set -o pipefail
   git -C "$QT_SRC" rev-parse "$GOOD:qtbase" "$BAD:qtbase" | tee "$EV/module-range.txt"
   git -C "$QT_SRC" rev-parse "$GOOD:qtdeclarative" "$BAD:qtdeclarative" | tee -a "$EV/module-range.txt"
   ```
   単独のmoduleをbad側へ進めてよいのは、依存される側（qtbase）だけである。qtdeclarative等の依存する側は`find_package(Qt6 ${PROJECT_VERSION} ...)`で自分と同じversion以上のqtbaseを要求し、Qtのpackage version fileは`COMPATIBILITY AnyNewerVersion`なので（根拠節）、qtdeclarativeだけをbad側へ進めて古いqtbaseと組み合わせるとconfigureできない。
   - qtbaseだけをbad側（`$BAD:qtbase`のcommit）へ進め、他のmoduleをgood側に残してbuildと判定を行う。再現すればbisect対象をqtbaseに絞り、`decision-log.md`に書く。
   - 再現しない場合、または依存する側のmoduleが疑わしい場合は、superrepo側でbisectする（step 8）。
7. module内のbisect scriptを作る。scratch directoryに置き、exit codeの規約（0=good、1〜127=bad、125=skip）に合わせる。reproducerをstep 3のN回実行し、1回でも再現したらbad、N回すべて非再現ならgoodとする。build directoryはbisect専用に新しく作る。他のmoduleは、bisect範囲の下端より古いversionに固定する必要があるので、superrepoをgood側（`is-ancestor exit=1`ならsuperrepoのmerge base）へcheckoutしてからconfigureする。good tagのqtdeclarativeはqtbaseの同じversion以上を要求するので、qtbaseのmerge baseとは組み合わせられない（根拠節）。
   ```bash
   SUPER_GOOD="$(git -C "$QT_SRC" merge-base "$GOOD" "$BAD")"     # superrepoでも is-ancestor exit=0 なら "$GOOD"
   git -C "$QT_SRC" checkout "$SUPER_GOOD" && git -C "$QT_SRC" submodule update --recursive
   BB="$QT_BUILD_ROOT/build-bisect"; RB="$QT_BUILD_ROOT/repro-bisect"; mkdir -p "$BB"
   (cd "$BB" && "$QT_SRC/configure" -developer-build -no-warnings-are-errors -nomake examples -nomake tests -submodules qtbase,qtdeclarative) > "$EV/configure-bisect.log" 2>&1; echo "configure exit=$?"
   cat > "$SCRATCH/bisect.sh" <<SH
   #!/bin/sh
   set -u
   cmake --build "$BB" --parallel > /dev/null 2>&1 || exit 125
   cmake -S "$REPRO_SRC" -B "$RB" -DCMAKE_PREFIX_PATH="$BB/qtbase" > /dev/null 2>&1 || exit 125
   cmake --build "$RB" > /dev/null 2>&1 || exit 125
   c=\$(git -C "$QT_SRC/qtbase" rev-parse --short HEAD)
   i=0
   while [ "\$i" -lt $N ]; do
     i=\$((i+1))
     QT_QPA_PLATFORM=offscreen timeout 60 "$RB/repro" > /dev/null 2>&1
     rc=\$?
     echo "bisect-\$c,exitcode,\$i,\$rc,QT_QPA_PLATFORM=offscreen,raw,\$(date -Is)" >> "$EV/measurements.csv"
     [ "\$rc" -eq 124 ] && exit 125
     [ "\$rc" -ne 0 ] && exit 1
   done
   exit 0
   SH
   chmod +x "$SCRATCH/bisect.sh"; cp "$SCRATCH/bisect.sh" "$EV/bisect.sh"
   ```
   heredocは`$BB`、`$N`等をscript作成時に展開し、`\$rc`、`\$i`、`\$c`だけを実行時に評価する。reproducerがsignalで終わる（exit 139等）場合も、`git bisect run`が中止する128以上を返さないように`exit 1`にしている。timeout（124）は再現とも非再現とも扱わずskipにする。Qt 5.15では`cmake --build "$BB"`を`make -C "$BB" -j"$(nproc)"`に替え、`.pro`が変わったcommitでは`make -C "$BB" qmake_all`を先に実行する。developer buildのincremental buildを使い、clean buildは行わない。
8. bisectを実行する。
   ```bash
   set -o pipefail
   GOOD_SHA="$(cat "$EV/merge-base.txt")"           # is-ancestor exit=0なら "$(git -C "$QT_SRC" rev-parse "$GOOD:qtbase")"
   BAD_SHA="$(git -C "$QT_SRC" rev-parse "$BAD:qtbase")"
   git -C "$QT_SRC/qtbase" bisect start "$BAD_SHA" "$GOOD_SHA"
   git -C "$QT_SRC/qtbase" bisect run "$SCRATCH/bisect.sh" 2>&1 | tee "$EV/bisect.log"
   git -C "$QT_SRC/qtbase" bisect log > "$EV/bisect-log.txt"
   git -C "$QT_SRC/qtbase" bisect reset
   ```
   bisect中に動くのはqtbaseだけで、他のmoduleはstep 7の`$SUPER_GOOD`のcommitに残る。`<sha> is the first bad commit`の行を確認する。skipが多く範囲が狭まらない場合は、buildできないcommitの原因（依存moduleの不一致）を`decision-log.md`に書き、superrepo側のbisectに切り替える。superrepo側では、superrepoのcommit（`Update submodules on 'dev in qt/qt5'`等）を単位にし、script内で`git -C "$QT_SRC" submodule update --recursive`を実行してから同じbuildと判定を行う。superrepoで範囲を1つのsubmodule更新に絞ったら、そのsubmoduleの更新前後のcommitでmodule内のbisectへ移る。
9. 導入commitを読む。
   ```bash
   set -o pipefail
   git -C "$QT_SRC/qtbase" show --stat <sha> | tee "$EV/introducing-show.txt"
   git -C "$QT_SRC/qtbase" show <sha> -- tests/ > "$EV/introducing-tests.diff"
   git -C "$QT_SRC/qtbase" log -1 --format=%B <sha> | grep -E "^(Change-Id|Fixes|Task-number|Pick-to):"
   ```
   親commitでN回すべて非再現、そのcommitで1回以上再現することを、`build_and_judge`と同じ手順で個別に確認する。`Change-Id`を使ってGerrit changeを開く: `https://codereview.qt-project.org/q/<Change-Id>`。review comment、修正版の履歴、関連changeを読み、URLと参照日時を`evidence.md`に書く。
10. 意図的変更かbugかの材料を集める。次の各点を`decision-log.md`に書く。
   - commit messageに`[ChangeLog]`があり、観測した挙動が記述と一致するか。
   - 同じcommitがautotestの期待値を変更しているか（`introducing-tests.diff`に期待値の変更があるか）。
   - documentation（`\note`、`\since`）の変更を含むか。
   - `Fixes:`のJira issueが、観測した挙動の反対側を要求しているか。
   - bad以降のbranchで同じ箇所がさらに修正されているか。
   ```bash
   git -C "$QT_SRC/qtbase" log --oneline <sha>..origin/dev -- <変更されたfile>
   git -C "$QT_SRC/qtbase" log --oneline --all --grep="<Change-Id>"
   ```
   後続commitに`Fixes:`付きの修正があれば、既知の問題として報告し、そのcommitを`support/backport-qt-fix.md`の入力にする。
   意図的変更と判断した場合（`[ChangeLog][Important Behavior Changes]`、`[ChangeLog][Potentially Source-Incompatible Changes]`等で告知済み、autotestの期待値も変えている等。QUIP 17、https://code.qt.io/cgit/meta/quips.git/plain/quip-0017-Change-log-creation.rst 、2026-10-14参照）は、新しいbug reportもSuggestionも作らず、製品側で対応することを既定にする。userが変更に異論を持つ場合だけ、元のGerrit changeかJira issueへのcomment案（製品のuse case、影響、再現手順）を英語で`$EV/upstream-comment-draft.md`に作る。commentの投稿はuserが行う。
11. 既存のbug reportを探す。bugreports.qt.ioで導入commitのJira IDと症状を検索し、`evidence.md`にURLと参照日時を書く。投稿はしない。
12. bisectができない場合の代替を記録する。build時間が上限を超える場合は、`git log -S`と`git log -L`で候補を絞り、候補commitだけをrevertして確認する。revertは`$QT_SRC`内のlocal branchで行う。
    ```bash
    git -C "$QT_SRC/qtbase" log --oneline -S"<症状に関わる識別子>" "$GOOD_SHA..$BAD_SHA" -- src/
    git -C "$QT_SRC/qtbase" log -L :<関数名>:<file> "$GOOD_SHA..$BAD_SHA"
    ```
    この方法で特定した場合は、bisectでの確認ができていないことを `decision-log.md` に書き、結論はStrong hypothesisとして報告する。

## 判定基準
- pass: `git bisect run`が`is the first bad commit`を出力し、そのcommitの親でN回すべて非再現、そのcommitで1回以上再現することを個別に確認した。Nとその根拠（p、計算式）が`decision-log.md`にある。この場合、導入commitをConfirmed root causeとして報告する。
- pass: 導入commitのChange-Id、Gerrit URL、`[ChangeLog]`/autotest変更の有無が`decision-log.md`にある。
- fail: good/badの両端で判定が一致しない（goodで再現する、badで再現しない）。
- fail: bisectのskipが続き、範囲を1 commitに絞れない。
- 未判定: Nが30を超えるか、所要時間の見込みが上限を超えたので、bisectを始めずに止めた（step 3）。
- 未判定: build時間が上限を超え、`git log -S`等で候補を絞っただけ。候補commitをStrong hypothesisとし、未確認の旨を報告する。
- 未判定: good versionが商用のみで取得できず、公開tagで代替した。代替の影響を報告する。
- 人が確認する3点:
  - `bisect.log`に`is the first bad commit`の行があり、`judge-*.log`の`repro=`行で導入commitの親が`0/<N>`、導入commitが1以上か。`decision-log.md`のNが、bad側の再現率pから (1−p)^N < 0.01 で計算されているか。
  - （PMが確認できる点）`decision-log.md`に試したQt versionの一覧があり、再現した・しなかった・未判定の数の和が試した数と合い、要約4行目の影響範囲と同じか。
  - `decision-log.md`の「意図的変更かbugか」の材料に、Gerrit URLと、`[ChangeLog]`かautotest期待値の変更の有無が書かれているか。

## 証拠
- `<evidence-root>/investigate-upstream-regression/`
  - `environment.yaml`: good/bad tag、merge base、bisect対象module、configure option、compiler。必須。
  - `evidence.md`: 両端の判定出力、bisect所要時間、Gerrit/Jira URLと参照日時。必須。
  - `decision-log.md`: 再現率p、試行回数Nと計算式、binaryで狭めた範囲（または省いた理由）、good側に使ったcommitとその理由、module特定の根拠、skipの扱い、意図的変更かbugかの判断材料と結論、未確定事項。必須。
  - `measurements.csv`: binary、good/bad、bisect中の各commit、導入commit前後での各試行のexit code。必須。
  - `binary-narrowing.txt`、`judge-bin-*.log`: binaryのpatch releaseでの判定（step 4を行った場合）。
  - `merge-base.txt`、`module-range.txt`、`submodules-*.txt`、`configure-*.log`、`build-*.log`、`ldd-*.txt`、`judge-*.log`。
  - `bisect.log`、`bisect-log.txt`: `git bisect run`の出力と`git bisect log`。
  - `bisect.sh`: 使用したscript。
  - `introducing-commit.md`: commit hash、件名、Change-Id、Gerrit URL、変更fileと要点。
  - `upstream-comment-draft.md`: 意図的変更にuserが異論を持つ場合のみ。元change/issueへのcomment案。

### 根拠（source位置）
- 検証状況: source照合済み。
- release tagの祖先関係: qtbaseで`v6.7.3`と`v6.7.0`はどちらも`v6.8.0`の祖先ではなく、merge baseは`ca38ac77313`。`v6.8.0`も`v6.8.1`の祖先ではない。superrepoでも`v6.7.3`は`v6.8.0`の祖先ではない（qt5 cloneで確認）。
- `-submodules`: 6.10.2 `qtbase/config_help.txt:220`。
- moduleのversion要求: qt5 dev（05ee0350）`qtdeclarative/CMakeLists.txt:16`（`find_package(Qt6 ${PROJECT_VERSION} ...)`）、6.10.2 `qtbase/cmake/QtPostProcessHelpers.cmake:577`（`COMPATIBILITY AnyNewerVersion`）。qtdeclarative `v6.7.3`の`.cmake.conf`は`QT_REPO_MODULE_VERSION "6.7.3"`、qtbaseのmerge base `ca38ac77313`は`"6.7.0"`。
- 意図的変更の告知: QUIP 17（https://code.qt.io/cgit/meta/quips.git/plain/quip-0017-Change-log-creation.rst 、2026-10-14参照）。

## 終了条件
- 完了: 判定基準のpassを満たし、`introducing-commit.md`が保存されている。
- 中断: 両端で判定が一致しない。再現条件の見直しが必要なため`debugging/investigate-qt-framework-bug.md`へ戻る。
- 中断: bisect所要時間の上限に達した。候補範囲を報告して止める。
- escalation: 導入commitが意図的な挙動変更と読めるが、観測した挙動がdocumentationと食い違う。意図的かbugかを判断できない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1〜3日（両端のQt本体のbuildと、入力のbisect所要時間の上限（未指定なら8時間）までのbisectを含む）、人の指示と確認 2〜4時間、承認待ちの暦日 1〜3日（1時間を超えるbisectの開始承認）、投稿後のreview対応の暦日 0日（このPlaybookは投稿しない。報告とcommentの後は`upstream/prepare-qt-bug-report.md`の目安に従う）。再現率が低いとreproducerの反復回数Nが増え、bisectが上限に達しやすくなる。

## 成果物
- `COMMON.md`の顧客向け要約8行と報告8項目。このPlaybookでの読み替え: 1行目=regressionを入れたQt本体のcommitが特定できたか、2行目=Qt本体のbugと言える根拠の段階（意図的な挙動変更かbugか）、3行目=製品側の暫定策（Qt versionの据え置き、回避code）、4行目=影響するQt versionの範囲と、修正がどのQt versionで得られるか（商用／OSS）、5行目=暦日と工数（Qtのbuild時間を含む）、6行目=risk上位3つ、7行目=bug reportを出すか、Qt versionを据え置くか（社外へ出す場合は組織の承認者）、判断者と期限、8行目=担当と次の報告日。
- 導入commit（hash、Change-Id、Gerrit URL）と、変更の要約。
- 意図的変更かbugかの判断と、その材料。
- bisect範囲（binaryで狭めた結果、good側に使ったcommit、範囲のcommit数）、1 commitあたりの試行回数Nとその根拠、skipしたcommitとその理由。
- 後続のupstream fixが既にある場合はそのcommit。

## 次のPlaybook
- 導入commitを特定し、bugと判断してfixの方針が決まったら`upstream/prepare-qt-patch.md`へ。`introducing-commit.md`、reproducer、`environment.yaml`を引き継ぐ。
- 意図的変更と判断した場合は、upstreamへの新規報告は行わず、製品側の対応として報告を終える。製品codeの修正が必要なら、該当する`migration/qt-version-upgrade.md`等のPlaybookへ`introducing-commit.md`を引き継ぐ。userが異論を持つ場合は`upstream-comment-draft.md`（元change/issueへのcomment案）を成果物にし、投稿はuserが行う。
- 後続branchに既にfixがある場合は`support/backport-qt-fix.md`へ。fix commitのhashとChange-Idを引き継ぐ。
- 両端で判定が一致しない場合は`debugging/investigate-qt-framework-bug.md`へ戻る。両端の判定出力を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
