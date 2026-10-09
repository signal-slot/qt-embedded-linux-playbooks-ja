# Qt本体のpatchを作る

## 目的
Qt本体のdefectに対して、root causeを直す最小のfixとregression testを、対象moduleのsource treeとautotestで検証した状態で作る。

## 前提条件
- Qt本体のbugであることが`debugging/investigate-qt-framework-bug.md`または`upstream/investigate-upstream-regression.md`で判定済みである。判定前なら、そのPlaybookへ戻る。
- userの組織がQtのcommercial licenseeなら、patchを作る前に、Support Center（`GLOSSARY.md`の「Support Center」、https://account.qt.io/support ）への問い合わせ案を作るかをuserに確認する。supportは修正版やworkaroundを出せることがあり、Qtのbuildとpatch作成の時間を省ける。licenseeかどうかをuserが知らない場合は、社内のQt license管理者（Qt Accountの管理者）に確認してもらう。問い合わせの送信は外部への送信なので、`COMMON.md`の「承認が必要な操作」にある組織の承認を得てuserが行う。userがpatchを作ると決めた場合、またはlicenseeでない場合に、このPlaybookを進める。決定を`decision-log.md`に書く。
- patchを書く前に、同じbugへの未mergeのchange（他者が作業中のもの、review中に止まっているもの）がGerritに無いことを確かめてある。Gerritの読み取りは`COMMON.md`で許可されている。検索は`status:open message:QTBUG-<番号>`と`status:open file:<変更するfileのpath>`の2つで、web UI（`https://codereview.qt-project.org/q/status:open+message:QTBUG-<番号>`）かREST APIで行う。
  ```bash
  set -o pipefail; EV="${EVIDENCE_ROOT:?}/prepare-qt-patch"; mkdir -p "$EV"
  curl -s 'https://codereview.qt-project.org/changes/?q=status:open+message:QTBUG-<番号>&n=25' | tail -n +2 > "$EV/gerrit-open-by-bug.json"
  curl -s 'https://codereview.qt-project.org/changes/?q=status:open+project:qt/qtbase+file:<変更するfileのpath>&n=25' | tail -n +2 > "$EV/gerrit-open-by-file.json"
  python3 -c 'import json,sys; [print(c["_number"], c["branch"], c["updated"][:10], c["subject"]) for f in sys.argv[1:] for c in json.load(open(f))]' "$EV"/gerrit-open-by-*.json | tee "$EV/gerrit-open.txt"
  ```
  REST APIの応答は先頭に`)]}'`の1行が付くので`tail -n +2`で外す。0件は`[]`になる。同じbugへのopenなchangeが見つかった場合は、patchを新しく作らず、そのchangeへのreview commentと再現情報（reproducer、再現したversionとplatform）の提供を第一候補にし、comment案を`$EV/upstream-comment-draft.md`に作る（投稿はuser）。同じfileへの無関係なchangeだけなら、conflictの可能性として`decision-log.md`に書いて進める。検索結果とURL、参照日時を`evidence.md`に書く。
- Qt sourceを取得・buildできる環境がある。diskの目安は50 GB以上（source、dev用build directory、reproducerのbuildの合計。このPlaybook集の目安）。build時間は完走しての実測が無い（根拠節。手元の22 core機では6.10.2の`-submodules qtbase,qtdeclarative`のdeveloper buildが約10分で全14,594 stepのうち2,318 stepまで進み、build directoryは7.5 GBになったが、compilerとの非互換で止まった）。そのため開始前に、userの機材でconfigureした後の`ninja -C "$QT_BUILD" -n | tail -1`で全step数を出し、build開始から10分の進んだstep数で外挿した見込み時間を示す。見込みが1時間を超えるなら`COMMON.md`の停止条件に従い、承認を得てから続ける。見込みは外挿であり実測ではないと書く。
- Qt 6のbuildに必要なCMakeの最低versionは、対象branchの`qtbase/.cmake.conf`の`QT_SUPPORTED_MIN_CMAKE_VERSION_FOR_BUILDING_QT_SHARED`で確認する（6.10.2とdevは`"3.22"`）。Ninjaも使う。Qt 5.15はperlとmakeが必要である。不足する場合は`environment/setup-development-environment.md`で整え、install操作は承認を得る。
- Qt sourceのclone、`git fetch`、`init-repository`によるsubmodule取得は、`COMMON.md`のdownloadに当たるので承認を得てから行う。
- 変更するのは、自分でcloneしたQt source tree（`$QT_SRC`）と自分のbuild directory（`$QT_BUILD`）だけで、対象repository（製品code）のsourceは変更しない。
- `$QT_SRC`内でのlocal commitは、`COMMON.md`の例外（自分でcloneしたQt source tree）に当たり承認不要である。対象repositoryへのcommitとは区別する。

## 入力
- 前Playbookの報告と、`environment.yaml`、`evidence.md`、`decision-log.md`。
- 最小reproducer（`upstream/prepare-minimal-reproducer.md`の成果物）か、Qt内部で再現するstack/条件。
- 問題が出たQt version（tag）での再現記録。前Playbookの`measurements.csv`または`evidence.md`にあるもの。
- Qt内部のsource位置（file、関数、行）と、Confirmed root causeまたはStrong hypothesis。
- regressionの場合は導入commit hashとChange-Id。
- `debugging/investigate-qt-framework-bug.md`から移る場合、そのPlaybookの`$QT_SRC`をそのまま`QT_SRC`として使う。そのPlaybookの`$QT_BUILD`（`build-qt-<tag>`）は対象version tagのbuildなので`QT_BUILD`には使わず、step 3でdev用のbuild directoryを新しく作る。
- 対象branch（既定は`dev`）。fixは`dev`に対して作る。stable branchやQt 5.15へは、devのchangeに付ける`Pick-to:`か`support/backport-qt-fix.md`で届ける。

## 実行手順
1. 出力先と変数を初期化する。以降のcommandは同じshellで実行する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/prepare-qt-patch"; mkdir -p "$EV"
   : "${QT_SRC:?}" "${QT_BUILD:?}" "${REPRO_SRC:?}"   # 絶対path。例: QT_SRC=/work/qt5 QT_BUILD=/work/qt5-build-dev REPRO_SRC=/work/repro
   MOD="$QT_SRC/qtbase"                                # root causeのsource位置が属するmodule
   REPRO_BUILD="$QT_BUILD-repro"
   ```
2. Qt sourceをdevへ揃える。既存のcloneを使う場合もこのstepは省略しない。`debugging/investigate-qt-framework-bug.md`が作ったtreeはversion tag（例: `v6.5.3`）をcheckoutしているので、そのままfixを作らない。
   ```bash
   set -o pipefail
   # 新規clone（承認後）
   git clone https://code.qt.io/qt/qt5.git "$QT_SRC"
   # 既存cloneを含め、superrepoをorigin/devへ揃える（承認後）
   git -C "$QT_SRC" fetch origin
   git -C "$QT_SRC" checkout origin/dev
   (cd "$QT_SRC" && ./init-repository -f --branch --module-subset=qtbase,qtdeclarative)
   # 修正するmoduleで、origin/devから作業branchを作る
   git -C "$MOD" fetch origin
   git -C "$MOD" checkout -b fix/QTBUG-<番号> origin/dev
   git -C "$MOD" rev-list --count origin/dev..HEAD      # 0であること
   git -C "$MOD" log -1 --format='%H %cd' origin/dev | tee "$EV/base-commit.txt"
   ```
   `-f`は既にcheckout済みのsubmoduleも初期化し直し、`--branch`は各submoduleを対応するbranchへcheckoutする。qtrepotoolsは`init-repository`が暗黙に追加する。後でGerritへ出す場合、`--codereview-username`を付けないと`gerrit` remoteはuser名もportも無いURLになり、userの`~/.ssh/config`の設定を使う（`upstream/prepare-gerrit-change.md`のstep 15）。対象moduleは、root causeのsource位置が属するmoduleと、その依存module（qtdeclarativeならqtbaseも）にする。`git -C "$MOD" describe`の出力を`environment.yaml`に書く。
3. developer buildをconfigureする。build directoryは新規に作り、userや他Playbookのbuild directoryを再configureしない。configureは`debugging/investigate-qt-framework-bug.md`のstep 6を正本とし、ここでの差分は`-no-warnings-are-errors`を既定では付けないこと（patchがwarning無しでcompileできることを確かめるため）である。compilerは対象branchのCIと同じ系列にする。
   ```bash
   grep -n "QT_SUPPORTED_MIN_CMAKE_VERSION_FOR_BUILDING_QT_SHARED" "$QT_SRC/qtbase/.cmake.conf"; cmake --version | head -1
   mkdir -p "$QT_BUILD"
   (cd "$QT_BUILD" && "$QT_SRC/configure" -developer-build -nomake examples -submodules qtbase,qtdeclarative) 2>&1 | tee "$EV/configure.log"; echo "configure exit=${PIPESTATUS[0]}"
   grep "QT_BUILD_TESTS:BOOL" "$QT_BUILD/CMakeCache.txt"
   ```
   `cmake --version`が`.cmake.conf`の値以上であること、`configure.log`の末尾に`Qt is now configured for building`があること、`QT_BUILD_TESTS:BOOL=ON`が出ることを確認する。`-submodules`はQt 6のconfigure optionである。Qt 5.15のtreeでは`(cd "$QT_BUILD" && "$QT_SRC/configure" -developer-build -opensource -confirm-license -nomake examples)`を使い、build root（`$QT_BUILD`）の`config.summary`で`grep "Build parts" "$QT_BUILD/config.summary"`に`tests`が含まれることを確認する。developer buildはwarningをerrorとして扱うので、patchはwarning無しでcompileできる必要がある。対象Qtより新しいcompilerでは、patchと無関係なwarningでbuildが止まることがある（根拠節のGCC 16の例）。その場合は、compilerを対象branchのCIと同じ系列に揃えるか、`-no-warnings-are-errors`を足してconfigureし直し、足したことと、patchの変更行でwarningが出ていないこと（`build.log`を変更fileで`grep`）を`decision-log.md`に書く。
4. buildする。
   ```bash
   cmake --build "$QT_BUILD" --parallel 2>&1 | tee "$EV/build.log"; echo "build exit=${PIPESTATUS[0]}"
   ```
   Qt 5.15では`make -C "$QT_BUILD" -j"$(nproc)"`を使う。`build exit=0`と、`$QT_BUILD/qtbase/bin/`の生成（Qt 5.15は`$QT_BUILD/qtbase/bin/qmake`）を確認する。所要時間を`evidence.md`に書く。
5. reproducerをdev buildに対してbuildし、devで再現するかを確認する。
   ```bash
   cmake -S "$REPRO_SRC" -B "$REPRO_BUILD" -DCMAKE_PREFIX_PATH="$QT_BUILD/qtbase" 2>&1 | tee "$EV/repro-configure.log"
   cmake --build "$REPRO_BUILD" 2>&1 | tee "$EV/repro-build.log"; echo "build exit=${PIPESTATUS[0]}"
   ldd "$REPRO_BUILD/repro" | grep -i qt | tee "$EV/repro-ldd.txt"      # $QT_BUILD 配下のlibに解決されていること
   QT_QPA_PLATFORM=offscreen timeout 60 "$REPRO_BUILD/repro" > "$EV/repro-before.log" 2>&1; echo "exit=$?" | tee -a "$EV/repro-before.log"
   ```
   Qt 5.15では`"$QT_BUILD/qtbase/bin/qmake" -o "$REPRO_BUILD/Makefile" "$REPRO_SRC/repro.pro" && make -C "$REPRO_BUILD"`を使う。`exit=124`はtimeoutであり、再現とも非再現とも扱わず、判定方法を見直す。次のように分岐する。
   - devで再現する → step 6へ進む。
   - devで再現しない → devで既に修正されている可能性がある。`git -C "$MOD" log --oneline <再現したtag>..origin/dev --grep="QTBUG-<番号>"`と`git -C "$MOD" log --oneline -S'<関数名>' <再現したtag>..origin/dev -- src/`で修正commitを探し、見つかれば`support/backport-qt-fix.md`へ移る。見つからなければ、configure差（feature、platform）を`decision-log.md`に書き、`debugging/investigate-qt-framework-bug.md`へ戻る。
6. 修正前に既存autotestのbaselineを取る。対象classのtestと、同じdirectory配下の関連testを実行し、failの集合を保存する。
   ```bash
   set -o pipefail
   cmake --build "$QT_BUILD" --target tst_qstring
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$QT_BUILD/qtbase" -R "^tst_qstring$" --no-tests=error --output-on-failure > "$EV/baseline-tests.log" 2>&1; echo "ctest exit=$?" | tee -a "$EV/baseline-tests.log"
   { grep -oE "^FAIL!  : [^ (]+" "$EV/baseline-tests.log"; sed -n '/The following tests FAILED:/,$p' "$EV/baseline-tests.log" | grep -oE "[0-9]+ - [^ ]+ \([^)]*\)" | sed 's/^[0-9]* - //'; } | sort -u > "$EV/baseline-fails.txt"
   grep -E "tests failed out of [1-9]" "$EV/baseline-tests.log"   # 一致が無ければtestが実行されていない
   ```
   `tst_qstring`は例であり、対象classのtest名に替える。`-R "tst_qstring"`は`tst_qstringapisymmetry`、`tst_qstringbuilder`、`tst_qstringview`等にも一致する（6.10.2 `qtbase/tests/auto/corelib/text/`）ので、`^...$`で固定する。関連testを足す場合は`-R "^(tst_qstring|tst_qstringview)$"`のように列挙する。qtdeclarativeのtestは`--test-dir "$QT_BUILD/qtdeclarative"`にする。`FAIL!  `と`Totals: `はQtTestのplain出力の文言である。Qt 5.15では`make -C "$QT_BUILD/qtbase/tests/auto/corelib/text/qstring" check > "$EV/baseline-tests.log" 2>&1`を使う。ctestは一致するtestが無いと`No tests were found!!!`を出してexit 0で終わるので、`--no-tests=error`を付け、`tests failed out of <1以上>`の行があることを確認する。Qt 5.15の`make check`では`Totals: `の行が1行以上あることを確認する。どちらも無い場合はbaselineとして扱わない。
7. regression testを先に書く。testの期待値は、対象versionのdocumentation（関数の契約、`\note`）、既存testの期待値、`[ChangeLog]`の記述のいずれかを出典にし、出典（URLとsection、またはfile:line）を`test-results.md`に書く。出典が無い期待値でtestがfailしても、bugの根拠にはならない。既存のtest fileに追加し、新規test fileは作らない。場所は`tests/auto/<area>/<class>/tst_<class>.cpp`（例: `qtbase/tests/auto/corelib/text/qstring/tst_qstring.cpp`、`qtdeclarative/tests/auto/quick/qquicktextinput/tst_qquicktextinput.cpp`）である。QML fileが必要な場合は同directoryの`data/`に置く。test名は挙動を表す名前にし、本文のcommentにJira IDを書く。
   ```bash
   cmake --build "$QT_BUILD" --target tst_qstring
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$QT_BUILD/qtbase" -R "^tst_qstring$" --no-tests=error --output-on-failure > "$EV/regression-before-fix.log" 2>&1; echo "ctest exit=$?"
   grep -E "^FAIL!  : .*<追加したtest関数名>" "$EV/regression-before-fix.log"
   ```
   追加したtest関数の`FAIL!`行が1行以上出ることを確認し、出力を`test-results.md`に貼る。passするtestはbugを捕まえていないので書き直す。
8. fixを書く。root causeの位置だけを変更し、同じfile内の無関係なcleanup、rename、formatterの一括適用を混ぜない。変更するfileの先頭の`Qt-Security score:<level>`を`grep -m1 "Qt-Security" <file>`で確認し、`decision-log.md`に書く。`score:critical`のfile（QUIP 23、https://code.qt.io/cgit/meta/quips.git/plain/quip-0023-QtSecurity-Header.rst 、2026-10-14参照）は、次のPlaybookで変更行ごとの正当化が必要になるので、変更を最小にする。fixに第三者codeを持ち込まない。private header（`*_p.h`）の変更はよいが、public headerの変更は`upstream/prepare-gerrit-change.md`のABI/API判定の対象になるので`decision-log.md`に理由を書く。
   ```bash
   set -o pipefail
   git -C "$MOD" diff --stat | tee "$EV/diffstat.txt"
   ```
   変更fileがsource 1〜2 fileとtest 1 fileに収まらない場合は、分割できるかを`decision-log.md`に書く。
9. 再buildし、regression testと関連autotestを実行して、failの集合をbaselineと比べる。
   ```bash
   cmake --build "$QT_BUILD" --parallel 2>&1 | tee "$EV/rebuild.log"; echo "build exit=${PIPESTATUS[0]}"
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$QT_BUILD/qtbase" -R "^tst_qstring$" --no-tests=error --output-on-failure > "$EV/after-tests.log" 2>&1; echo "ctest exit=$?" | tee -a "$EV/after-tests.log"
   { grep -oE "^FAIL!  : [^ (]+" "$EV/after-tests.log"; sed -n '/The following tests FAILED:/,$p' "$EV/after-tests.log" | grep -oE "[0-9]+ - [^ ]+ \([^)]*\)" | sed 's/^[0-9]* - //'; } | sort -u > "$EV/after-fails.txt"
   diff "$EV/baseline-fails.txt" "$EV/after-fails.txt"; echo "diff exit=$?"
   ```
   この抽出は`FAIL!  : <test関数>`と`<test名> (Failed)`、`<test名> (Subprocess aborted)`を拾う（根拠節）。`diff exit=0`（failの集合がbaselineと同じ）で、追加したtest関数の`FAIL!`行が無いことを確認する。Qt 5.15では step 6と同じ`make ... check`を使う。
10. reproducerを再実行し、再現しないことを確認する。
    ```bash
    set -o pipefail
    cmake --build "$REPRO_BUILD"
    QT_QPA_PLATFORM=offscreen timeout 60 "$REPRO_BUILD/repro" > "$EV/repro-after.log" 2>&1; echo "exit=$?" | tee -a "$EV/repro-after.log"
    ```
    exit codeと出力を `evidence.md` に書く。
11. 他platformへの影響をsourceで確認する。変更した関数内の`#ifdef Q_OS_*`、`#if QT_CONFIG(...)`、`Q_PROCESSOR_*`分岐を列挙し、分岐ごとに変更が及ぶかを`decision-log.md`に書く。実行できないplatformは「未検証」と書く。
12. commitする。`$QT_SRC`内のlocal commitなので承認は不要だが、`decision-log.md`に「自分でcloneしたQt source treeへのlocal commit」と書く。commit messageの規約は次のPlaybookで整えるため、ここでは件名、本文、`Fixes:`/`Task-number:`と、agentが書いたcodeを含む場合は`Assisted-by: <tool名> [model名]`を書いたfileを使う。commitのauthorはuser本人（Gerritに登録した氏名とemail）にし、AIやagentの名前をauthorや`Co-authored-by:`に入れない（`COMMON-QT.md`の「upstreamへの投稿に関する規則」）。`git -C "$MOD" config user.email`がuserのGerrit登録emailと違う場合は、`git -C "$MOD" commit --author="<氏名> <email>" -F ...`でuserが指定した値を使う。
    ```bash
    git -C "$MOD" status --short
    git -C "$MOD" add <fixのsource file> <testのfile>
    git -C "$MOD" diff --cached --stat
    git -C "$MOD" commit -F "$EV/commit-message-draft.txt"
    git -C "$MOD" format-patch -1 -o "$EV/" HEAD
    ```
    `git add` には変更したfileを明示し、`git add -p` や `-m` も `-F` も無い `git commit` のような対話操作は使わない。`git status --short` に、含めないfileが残っていないかを確認する。

## 判定基準
- pass: step 5でdevの上で再現し、step 7で追加したtest関数が`FAIL!`し、step 9でfailの集合がbaselineと同じ（`diff exit=0`）で追加したtest関数のfailが無く、step 10でreproducerが再現しない。
- pass: `gerrit-open.txt`があり、同じbugへのopenなchangeが無いか、あってもpatchを作る理由が`decision-log.md`にある。
- pass: `git -C "$MOD" rev-list --count origin/dev..HEAD`が1で、`git show --stat`の変更がroot cause位置とtestに限られる。
- fail: 修正後も再現する。
- fail: 修正前にregression testがpassする（testがbugを捕まえていない）。
- fail: baselineに無いfailが修正後に増えた（`after-fails.txt`にだけある行がある）。
- 未判定: developer buildがbuildできない。`debugging/investigate-build-failure.md`の方法でbuild失敗を調べ、解決しなければ中断する。
- 未判定: 対象platformでしか再現せず、その環境が無い。再現未確認のまま「未判定」として報告する。
- 未判定: ctestの`tests failed out of <1以上>`（Qt 5.15は`Totals:`）の行が無く、testが実行されたことを確認できない。
- 人が確認する3点:
  - `test-results.md`に、追加したtest関数の修正前の`FAIL!`行と修正後のPASSがあり、期待値の出典（documentationのURLとsection、または既存testのfile:line）が書かれているか。
  - （PMが確認できる点）`baseline-fails.txt`と`after-fails.txt`のfailの数が同じ（修正で増えていない）で、要約1行目に追加したtestの数が書かれているか。
  - `git show --stat`の変更がroot causeのfileとtest fileだけか（`diffstat.txt`）、`repro-after.log`が判定方法どおり非再現か。

## 証拠
- `<evidence-root>/prepare-qt-patch/`
  - `environment.yaml`: Qt branch、base commit、`git describe`の出力、configure option、CMake version、compiler、QPA。必須。
  - `evidence.md`: command、build所要時間、再現/非再現のexit codeと出力、参照したsource位置（file:line）。必須。
  - `decision-log.md`: fix方針、却下した代替案、scopeに含めなかった変更、platform分岐の判断、local commitの記録。必須。
  - `measurements.csv`: devでの再現回数（`metric=repro`）。前Playbookの再現率と同じ形式で書く。
  - `gerrit-open-by-bug.json`、`gerrit-open-by-file.json`、`gerrit-open.txt`: 未mergeのchangeの検索結果。
  - `base-commit.txt`、`configure.log`、`build.log`、`repro-ldd.txt`。
  - `baseline-tests.log`、`after-tests.log`、`baseline-fails.txt`、`after-fails.txt`: 修正前後のautotest出力とfailの集合。
  - `test-results.md`: regression testがFAILした出力と、修正後にPASSした出力。
  - `repro-before.log`、`repro-after.log`。
  - `0001-*.patch`: `git format-patch`の出力。

### 根拠（source位置）
- 検証状況: command実行済み（Gerrit REST API、ctestのfail抽出、6.10.2のdeveloper buildをGCC 16.2.1で実行（2026-10-14））。
- CMakeの最低version: 6.10.2とdevの`qtbase/.cmake.conf:16`（`QT_SUPPORTED_MIN_CMAKE_VERSION_FOR_BUILDING_QT_SHARED "3.22"`）。
- `init-repository`の`-f`/`--branch`: qt5 dev（05ee0350）`cmake/QtIRHelp.txt:11-13, :69-74`。qtrepotoolsの暗黙追加: 同`cmake/QtIRGitHelpers.cmake:976-984`。`gerrit` remoteのURL: 同`:104-116`、`:304`。
- `Qt is now configured for building`: 6.10.2 `qtbase/cmake/QtBuildInformation.cmake:121`。`-submodules`: 6.10.2 `qtbase/config_help.txt:220`。
- Qt 5.15の`config.summary`: 5.15.19 `qtbase/mkspecs/features/qt_configure.prf:1897`が`$$OUT_PWD/config.summary`へ書き、`qtbase/configure.pri:427-429`がdeveloper buildでtestsを足す。
- QtTestの出力文言: 6.10.2 `qtbase/src/testlib/qplaintestlogger.cpp:117, :441`、5.15.19は同file `:85, :354`。
- GerritのREST APIの応答の先頭に`)]}'`が付くこと、`status:open`と`file:`の検索が動くこと: `https://codereview.qt-project.org/changes/?q=status:open+project:qt/qtbase+file:src/corelib/io/qurl.cpp&n=3`で確認した（2026-10-14）。
- ctestの`--no-tests=error`（付けるとexit 8）と、step 9のfail抽出がFailedとSubprocess abortedを拾うこと: scratchのCMake projectで確認した（ctest 4.3.5）。
- 新しいcompilerでのdeveloper buildの停止: 6.10.2のsourceを`-developer-build -submodules qtbase,qtdeclarative`でGCC 16.2.1 20260926を使ってbuildすると、`qtbase/src/corelib/text/qregularexpression.h:31`の`-Werror=sfinae-incomplete=`で止まった（2026-10-14、手元で確認）。`-no-warnings-are-errors`を付けて続けると、2,318/14,594 step（約10分、22 core、build directory 7.5 GB）で`qtbase/src/gui/text/qtextmarkdownimporter.cpp:53`のstatic assertionで止まった。完走時のbuild時間とdisk使用量は未実測である。

## 終了条件
- 完了: 判定基準のpassを満たし、patch fileと`test-results.md`が保存されている。
- 中断: developer buildが、手段を1回変えた後もbuildできない。
- 中断: 修正に別moduleやpublic APIの変更が必要になり、scopeがuserの依頼を超える。
- 中断: devで再現せず、修正commitが見つかった。`support/backport-qt-fix.md`へ移る。
- escalation: public API設計やABIに影響する。複数のfix案にtrade-offがある。挙動が意図的な仕様かbugか判断できない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1〜2日（developer buildは前提条件の外挿で22 core機約1時間、機材により数時間。再buildとautotestを含む）、人の指示と確認 2〜4時間（fix案と期待値の確認）、承認待ちの暦日 0〜3日（1時間を超えるbuildの承認）、投稿後のreview対応の暦日 0日（このPlaybookは投稿しない。投稿後は`upstream/prepare-gerrit-change.md`の目安に従う）。Qt本体のdeveloper build 1回の時間で大きく変わる。

## 成果物
- `COMMON.md`の顧客向け要約8行と報告8項目。このPlaybookでの読み替え: 1行目=Qt本体の修正とtestができたか、2行目=Qt本体のbugと言える根拠の段階、3行目=製品側の暫定策（自社でpatchを当てる場合の保守範囲）、4行目=修正がどのQt versionで得られるか（商用／OSS）、patchを製品に入れる場合のlicense上の扱い、5行目=工数と暦日、6行目=risk上位3つ（自社patchの保守cost、既存testの悪化）、7行目=製品に当てるか、upstreamへ出すか（組織の承認者）、判断者と期限、8行目=担当と次の報告日。
- 未mergeのchangeの検索結果（`gerrit-open.txt`）。
- patch file（`0001-*.patch`）と変更の要約。
- regression testの名前と、修正前FAIL・修正後PASSの出力。
- 関連autotestの実行結果（baselineとのfail集合の比較）と、未検証platform。
- 上流への投稿可否についての所見（投稿は次のPlaybookで判定する）。agentが書いた行のfile:line範囲（次のPlaybookでuserがhunkごとに説明する対象）。

## 次のPlaybook
- patchと関連autotestが通ったら`upstream/prepare-gerrit-change.md`へ。`environment.yaml`、`evidence.md`、`decision-log.md`、`test-results.md`、`baseline-tests.log`、patch file、`$QT_SRC`と`$QT_BUILD`のpathを引き継ぐ。
- 同じbugへのopenなchangeが見つかった場合は、patchを作らず、そのchangeへの`upstream-comment-draft.md`を成果物にして終える。製品で先に必要なら、そのchangeのpatchsetを`support/maintain-private-qt-patchset.md`で製品側に持つ案を示す。
- devで再現せず、devに修正commitがある場合は`support/backport-qt-fix.md`へ。修正commitのhash、Change-Id、再現したtagを引き継ぐ。
- 製品で使うQt versionへ先に当てる必要がある場合は`support/backport-qt-fix.md`へ。patch fileと対象versionを引き継ぐ。
- 製品Qtのpatchsetとして保持する場合は`support/maintain-private-qt-patchset.md`へ。patch fileと、upstream statusを引き継ぐ。
- 修正中にQtの挙動変更が意図的と判明した場合（`[ChangeLog]`で告知済み、autotestの期待値が意図して変えられている等）は、patchを作らず、Suggestionも出さず、製品側で対応することを既定にする。userが異論を持つ場合だけ、元のGerrit changeかJira issueへのcomment案（use caseと影響、reproducer）を`$EV/upstream-comment-draft.md`に作り、投稿はuserが行う。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
