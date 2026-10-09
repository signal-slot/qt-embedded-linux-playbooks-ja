# Qt本体のbugかどうか調査する

## 目的
観測した問題がQt本体のdefectか、application・platform・vendor patchの問題かを、対象環境のQt sourceと最小reproducerで判定する。

## 前提条件
- 前のPlaybook（crash / hang / memory / rendering / test failure調査、graphics/*、embedded/*、顧客環境の再現）で、次の入口条件をすべて確認している。1つでも満たさない場合は、該当Playbookへ戻る。stackがQt内部で止まること、application frameを含まないことだけでは、このPlaybookへ移らない。queued call、deferred delete、timer、paint eventを経由したapplication objectのuse-after-freeは、構造上Qt内部のframeの下で止まるからである。
  1. memory破壊について、次のどちらかを満たす。ASanは`ASAN_OPTIONS`に`fast_unwind_on_malloc=0`を付けて実行する（付けないとframe pointer無しのQtを越えられず、`freed by thread`のstackがQtの中で切れてapplication側の破棄が見えない）。
     - ASan/UBSanでclean。accessがQtの中で起きる症状（stackの`#0`がQtのlibrary）は、applicationだけを計装したASanではQtの中のaccessが検査されないので、`valgrind --tool=memcheck`か`configure -sanitize address`でbuildしたQtでもcleanであること。
     - 報告はあるが、accessがQtの中で起き、その破棄（`freed by thread`のstackが示す所有者と方法）が対象classのdocumentation上許されている。帰属は「accessしたstack」と「その削除がdocumentation上許されているか」の組で決め、`freed by thread`のstackは所有者の特定にだけ使う（`debugging/investigate-crash.md`のstep 7）。documentationのURLと該当文を`decision-log.md`に書く。
     leakの調査では、LSanがLinuxで既定で有効なため、`ASAN_OPTIONS=detect_leaks=0:fast_unwind_on_malloc=0`でのASan/UBSanのclean、またはLSanの報告が調査対象のallocationだけであることをcleanと読み替える。thread関連の症状は、次のどちらかで満たす。計装していないQtでのTSanの報告は、どちらの根拠にも使わない。
     - Qt本体も`-sanitize thread`でbuildしたQtと組み合わせたTSanが、Qtの中の非同期accessを報告する（またはapplication側のcleanを示す）。
     - Qt標準classだけのreproducerで再現し、Qt sourceの読解で同期されていない共有状態とaccessする2つのthreadの経路をfile:lineで特定し、そのAPIをthread-safeまたはreentrantとするdocumentationの記述（URLと該当文）を引用している。この場合の確度は中とし、TSan付きQt（作り方と所要時間は`debugging/investigate-crash.md`のstep 7）は確度を高に上げる手段とする。
  2. Qt標準のclass/Item（Qtのpublic APIと標準QML type）だけの最小reproducerで再現する。application固有のQObject、`QQuickItem`/`QSGNode`のsubclass、custom shader、custom QPA/eglfs integrationを含む場合は満たさない。製品codeに依存したreproducerしか無い場合は、先に`upstream/prepare-minimal-reproducer.md`で作る。
  3. documentedな制約に該当しない。確認する範囲は、対象versionのclass documentation（`\note`、`\warning`、関数の契約）、platform notes（Qt for Embedded LinuxのEGLFSの節等）、eglfsのOpenGL windowと他windowの混在禁止（`qFatal("EGLFS: OpenGL windows cannot be mixed with others.")`）、platform pluginごとの未対応機能（例: offscreenの`propagateSizeHints()`）、「not supported」と書かれた構成、driverのblacklist。確認したdocumentationのURL（対象versionの版）とsection名を`decision-log.md`に書く。
  4. 新しいversionでの再現。目的によって条件が2つある。前のPlaybookで確認できていない場合は、このPlaybookのstep 6で確認する。確認が済むまで、step 7でQt本体と判定しない。
     - Qt本体と判定する条件: 同じLTS系列の最新patch release（商用releaseを含む。例: 5.15系なら商用の最新5.15.x）で再現する。BSPがQt 5に縛られたtargetでdevを動かせなくても、この条件は満たせる。これはagentがQt本体と判定する条件で、Support Centerへ出す条件ではない。Support Centerへは入口条件の途中でも問い合わせてよい。最新patch releaseでの再現は、supportから求められることがある。
     - 公開tracker（bugreports.qt.io）へ出す条件: 上に加えて、最新release（最新minorの最新patch）かdevで再現する。満たせない場合は公開trackerへ出さず、Support Centerか報告の未判定事項に回す。
  5. targetのQPA（eglfs、linuxfb、wayland、xcb等、製品が使うplatform plugin）で再現する。開発PCの`offscreen`/`vnc`でだけ確認した場合は満たさない。offscreenとvncではQt Quickは必ずsoftware adaptationで描くからである（`COMMON.md`）。windowを作らない症状（QtCore、QtNetwork等）はこの条件の対象外とし、対象外とした理由を記録する。
- 対象環境に入っているQtのversionとbuild元（installer、distro package、Yocto、source build）を特定できる。
- userの組織がQtのcommercial licenseeかと、対象versionのsupport状態を確認し、`decision-log.md`に書く。licenseeかどうかをuser本人が知らない場合は、社内のQt license管理者（Qt Accountの管理者）に確認してもらう。licenseeでも、対象versionが標準supportの期間内か、顧客の契約（Standard、Premium、Extended Support、Extended Security Maintenance、Premium Security Maintenance）で扱えるかを確認しないとSupport Center（`GLOSSARY.md`）へ出せない。契約の種類（StandardかPremiumか）とsupport期間（終了日）も書く。Standard Supportの範囲はminimal reproducer applicationとTier 1 deviceのpre-built imageで、source buildのQt、Tier 2 device、改変したQtはPremium Supportの範囲である。Qt 5.15の標準supportは2025-05-26（subscription保有者）に、Qt 6.5は2026-04-03に終了した（`GLOSSARY.md`の「Support Center」）。確認できない場合は「support経路は未確認」として進める。
- code.qt.ioへ読み取りaccessできる。cloneはdownloadにあたるため承認を得てから行う。できない場合は、対象Qtのsource tarballまたはvendorのsourceをuserから受け取る。
- Qtをlocal buildするdisk（qtbase + qtdeclarativeのdeveloper buildで50 GB以上。このPlaybook集の目安で、`upstream/prepare-qt-patch.md`と同じ）とCPU時間がある。Qtのbuildは1時間を超える見込みのため、開始前に見積もりを示して承認を得る。無い場合はsource調査とautotestの読解だけで判定し、local build未実施を報告に書く。
- 開発PCでの起動は`COMMON.md`の規則に従う。offscreen/vncでの結果は入口条件5を満たさないので、target機器か、userが許可したhostの画面で再現する。warningの位置は`QT_MESSAGE_PATTERN`の`%{backtrace}`か、`debugging/investigate-crash.md`のstep 5のgdb（`QMessageLogger::warning`へのbreakpoint）で取る。

## 入力
- 前のPlaybookの報告8項目と`environment.yaml`。`environment.yaml`には`QT_QPA_PLATFORM`、`WAYLAND_DISPLAY`、`XDG_SESSION_TYPE`、`DISPLAY`、`QT_QPA_EGLFS_INTEGRATION`の値（未設定ならその旨）を含める。
- 入口条件1〜5それぞれの証拠のpath（`asan.log`、最小reproducer、documentationのURLとsection、再現したQt version、再現したQPA）。
- 次のいずれか: `backtrace-full.txt`/`stacks-*.txt`、`backend-matrix.md`、`validation-messages.md`、`wayland-protocol.log`、`measurements.csv`（再現率、memory増加率）。
- Qt標準のclass/Itemだけの最小reproducer（`main.cpp`または`tst_*.cpp`、`CMakeLists.txt`、必要なら`main.qml`）。
- 問題が出るQt versionと、出ないことが分かっているQt version（あれば）。
- 対象Qtが商用/OSS/vendor patch付きのどれかについてuserが知っている情報。

## 実行手順
1. 変数を初期化し、対象環境のQtを特定して`environment.yaml`へ書く。続けて、既知の問題を検索する（下の「既知の問題の検索」）。既知のfixやreview中のchangeで終わる案件が多いので、Qt sourceのclone（step 2）とlocal build（step 6）より先に行う。症状の層がまだ決まっていなければ、`START-HERE.md`の「症状別の初動（最初の5分）」の該当する行を先に試す。特に`strace -f -e trace=openat <reproducer>`で、reproducerが読んだQt library、plugin、`qt.conf`が対象のQt（vendor patch付きか、別prefixか）であることを確かめ、`QML_IMPORT_TRACE=1`（Qt 6.2以降は`QT_LOGGING_RULES=qt.qml.import=true`と同じcategoryを有効にする。6.10.2で確認）でQML moduleが同じQtから読まれていることを確かめる。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/investigate-qt-framework-bug"; mkdir -p "$EV"
   QT_BUILD_ROOT="${SCRATCH:?}/investigate-qt-framework-bug"; mkdir -p "$QT_BUILD_ROOT"
   QT_SRC="$QT_BUILD_ROOT/qt-src"           # 自分でcloneするQt source tree
   QT_TAG=v6.10.2                           # 対象環境のversionのtag（step 2で実在を確認する。例の値をそのまま使わない）
   QT_LATEST_TAG=<最新のpatch release tag>  # 入口条件4の確認用。available-tags.txtの最新。無ければdev
   QT_BUILD="$QT_BUILD_ROOT/build-qt-$QT_TAG"   # 対象tag用のbuild。dev用のbuild directoryとは別名にする
   REPRO_SRC=/abs/path/to/reproducer-src    # reproducerのsource
   REPRO=/abs/path/to/reproducer            # reproducerのbinary
   export QT_QPA_PLATFORM=offscreen         # COMMON.mdの規則。描画を見るstepだけ vnc:port=5901
   QMAKE="${QT_PREFIX:?}/bin/qmake"; test -x "$QMAKE" || QMAKE=qmake6   # COMMON.mdのPATH規則。distroのQt 6はqmake6
   "$QMAKE" -query QT_VERSION QT_INSTALL_PREFIX QT_INSTALL_LIBS > "$EV/qt-query.txt" || echo "未判定: qmakeが無い" >> "$EV/qt-query.txt"
   strings -a "$("$QMAKE" -query QT_INSTALL_LIBS)/libQt6Core.so.6" | grep -m1 "build; by" >> "$EV/qt-query.txt"   # Qt 5は libQt5Core.so.5
   # Qt 5のみ: QT_EDITION/QT_LICHECK。Qt 6のqconfig.priには無い
   grep -E "^QT_EDITION|^QT_LICHECK" "$("$QMAKE" -query QT_INSTALL_ARCHDATA)/mkspecs/qconfig.pri"
   ```

   - Qt 5: `QT_EDITION`の値（`OpenSource`か、それ以外か）を記録する。grepが0件の場合は「edition不明」とし、商用と推定しない。
   - Qt 6: editionを示す変数は無い。install元（Qt Online Installerの商用account、OSS account、distro package、vendor SDK、source build）をuserに確認するか、install pathとpackage manager（`rpm -qf`、`dpkg -S`）の出力で判定し、根拠と一緒に記録する。判定できない場合は「edition不明」とする。
   - 既知の問題の検索: 結果のURLと参照日時を`$EV/search.md`へ書く。
     - bug tracker: https://bugreports.qt.io/ で`project = QTBUG AND text ~ "<関数名または症状>" ORDER BY created DESC`のJQLを使い、`Affects Version`と`Fix Version`を記録する。
     - Gerrit: https://codereview.qt-project.org/ で`message:"<関数名>" status:merged`に加え、review中のchangeを`status:open message:QTBUG-<番号>`と`status:open file:<変更されうるfile。例: src/corelib/kernel/qtimer.cpp>`で検索する。
     - review中のchangeが見つかった場合は、そのchangeへのreview commentとして再現情報（reproducer、環境、再現率）を提供することを第一候補にする（投稿はuserが行う。`COMMON.md`の「承認が必要な操作」）。新しいbug reportやpatchは、そのchangeが放置されている（最終更新から数か月。経験則による仮置き）と分かった場合に限り検討する。
     - licenseeで標準supportの期間内なら（前提条件）、Support Centerへの問い合わせ案をこの時点で作る（下の「次のPlaybook」）。入口条件4以降が未検証でもよく、未検証の条件は問い合わせ案の入口条件の表に「未検証」と書く。
   - Yocto環境は`oe-pkgdata-util lookup-recipe qtbase`と`bitbake -e qtbase | grep -E "^(PV|SRCREV|SRC_URI)="`でrecipeとpatchの有無を確認し、`recipes-qt/qt6/qtbase/*.patch`（meta-qt5は`recipes-qt/qt5/qtbase/`）を列挙する。vendor BSPのQtは、`SRC_URI`のURLとpatch listをそのまま`evidence.md`へ写す。
2. 対象versionのQt sourceを取得し、tagのcommit hashを記録する。cloneは承認を得てから実行する。

   ```bash
   git clone https://code.qt.io/qt/qt5.git "$QT_SRC"                     # Qt 6もrepository名はqt5。承認を得てから実行する
   git -C "$QT_SRC" tag -l 'v6.*' | sort -V > "$EV/available-tags.txt"  # 使うtagが実在するか先に確認する
   git -C "$QT_SRC" checkout "$QT_TAG"                                   # available-tags.txtにあるtagだけを使う
   (cd "$QT_SRC" && ./init-repository --module-subset=qtbase,qtdeclarative)
   git -C "$QT_SRC/qtbase" rev-parse HEAD > "$EV/qtbase-commit.txt"
   ```

   `available-tags.txt`に無いtagは使わない。6.5のOSS tagは`v6.5.3`より後は`-lts-lgpl`付きしかない（qtbase devで`git tag -l 'v6.5.*'`）。Qt 5.15.3以降や6.5.4以降のような商用LTS releaseは、OSS repositoryでは別名（例: `-lts-lgpl`付き）でしか公開されないか、公開されない場合がある。商用branchやtagを使う場合は、`COMMON.md`の「外部情報の扱い」に従って商用情報として区別し、商用のfixをOSS版へ当てる判断はuserへ回す。vendor patch付きの場合は、patchを当てた状態のsourceも別directoryに用意し、`diff -ru`で差分fileを`$EV/vendor-diff.txt`へ保存する。stackに出るQt関数が、vendor patchで変更されたfileに含まれるかを先に確認する。
3. 入力の種類で分岐し、Qtのsource位置へ対応付ける。
   - stackがある場合: `backtrace-full.txt`の各Qt frameのfile:lineを対象tagのsourceで開き、前提条件（assert、null check、thread affinity check）を読む。
   - stackが無い場合: `backend-matrix.md`等で症状が変わる条件（backend、QPA、Qt version）を特定し、その条件で分岐するQtのsource（例: `src/gui/rhi/`の該当backend、`src/plugins/platforms/<qpa>/`）を対応付ける。対応付けられない場合は、debug buildのQt（step 6）でreproducerを動かしてstackかlogを取り、改めて対応付ける。
   - いずれの場合も、該当関数のautotest（`tests/auto/<module>/<class>/tst_<class>.cpp`）に同じ経路のtestがあるかを`grep`で確認し、無ければ`decision-log.md`に書く。対応表を`$EV/frame-map.md`へ書く。
4. 最小reproducerで再現する。reproducerがQt標準のclass/Item以外に依存していると分かった場合は`upstream/prepare-minimal-reproducer.md`へ移り、戻ってから続ける。reproducer（`$REPRO_SRC`）は対象Qtでbuildし、targetのQPAで`timeout`付きで実行して再現率を`measurements.csv`へ書く（列は`metric,unit,run,value,condition,stat,timestamp`。`condition`にQPA名とQt versionを入れる）。実際に使われたQPAとgraphics APIは、log文言ではなくpublic APIで確認する。reproducerに`QGuiApplication::platformName()`、Qt Quickなら`QQuickWindow::graphicsApi()`（6.0以降）または`window->rendererInterface()->graphicsApi()`を1回出力させ、その行を`repro-probe.txt`へ保存する。
5. step 1の検索に、cloneしたsourceのhistoryの検索を足し、`$EV/search.md`へ追記する。step 3で対応付けた関数名とfileで、step 1のbug trackerとGerritの検索（`status:open file:<file>`を含む）をやり直す。
   - source history: step 2の`available-tags.txt`に両端が存在することを確認してから、`git -C "$QT_SRC/qtbase" log --oneline -S'<関数名>' <対象tag>..<後続tag> -- src/<module>`で後続versionの変更を、`git -C "$QT_SRC/qtbase" log --grep=QTBUG-<番号>`でissue紐付きcommitを探す。後続tagがOSSに無い場合は`origin/<branch>`（例: `origin/6.5`、`origin/dev`）を後端にする。
   - 該当fixが後続versionにある場合、そのcommit hashを記録し、step 7で当てて検証する。
6. Qtをlocal buildし、debug symbol付きで再現する。省略してよいのは、step 7の判定に「Qt内assertの検出」「autotestの追加」「fix commitのcherry-pick」のどれも使わず、application側・vendor側・platform側の根拠だけで判定する場合に限る。省略した場合は理由を`decision-log.md`に書く。
   このstepのconfigure（`-developer-build -no-warnings-are-errors`を既定にする）を、このPlaybook集でQt本体をbuildするときの正本とする。`upstream/investigate-upstream-regression.md`、`upstream/prepare-qt-patch.md`、`support/backport-qt-fix.md`は、ここからの差分だけを書く。compilerは対象branchのCIと同じ系列にする。

   ```bash
   set -o pipefail
   mkdir -p "$QT_BUILD"
   # Qt 6（-opensource/-confirm-licenseは6.10.2 QtProcessConfigureArgs.cmake:1017-1018で無視されるため付けない）
   # -developer-buildは-warnings-are-errorsを既定でonにする（6.10.2 qtbase/config_help.txt:17、:180）。古いtagを新しいcompilerでbuildすると止まるため外す
   (cd "$QT_BUILD" && "$QT_SRC/configure" -developer-build -no-warnings-are-errors -nomake examples -submodules qtbase,qtdeclarative) 2>&1 | tee "$EV/qt-configure.log"
   cmake --build "$QT_BUILD" --parallel 2>&1 | tee "$EV/qt-build.log"; echo "$?" > "$EV/qt-build-exit-code.txt"
   # timing依存の症状用の2つ目のbuild。-developer-buildは-releaseを付けなければdebugになる（同:75-76）
   #   -release -force-debug-info -force-asserts（同:83、:90）で、最適化したままassertとsymbolを残す。build directoryは別名にする
   # (cd "$QT_BUILD-rel" && "$QT_SRC/configure" -developer-build -no-warnings-are-errors -release -force-debug-info -force-asserts -nomake examples -submodules qtbase,qtdeclarative)
   # Qt 5（-warnings-are-errorsの既定は5.15.19 qtbase/config_help.txt:180）
   (cd "$QT_BUILD" && "$QT_SRC/configure" -developer-build -no-warnings-are-errors -opensource -confirm-license -nomake examples -skip qtwebengine) 2>&1 | tee "$EV/qt-configure.log"
   make -C "$QT_BUILD" -j"$(nproc)" 2>&1 | tee "$EV/qt-build.log"; echo "$?" > "$EV/qt-build-exit-code.txt"
   ```

   `-developer-build`はprefix無し・autotest有効で、`-release`を付けなければdebugのbuildである。debug buildはtimingが変わり、race由来の症状が消えることがある。そのため、timing依存の症状は`-release -force-debug-info -force-asserts`のbuildでも試し、どちらのbuildで判定したかを`decision-log.md`に書く。debug buildでだけ再現しない場合を「vendor差」と分類しない。

   reproducerは、`LD_LIBRARY_PATH`で差し替えずに、local buildのQtに対してbuildし直す。別buildのQtへの差し替えは、private API（`Qt_6_PRIVATE_API`のsymbol version）、configure featureの差（`qconfig.h`、`qtgui-config.h`）、`-qtnamespace`の有無で、load時またはrun時に別の挙動になるからである。

   ```bash
   set -o pipefail
   # Qt 6
   "$QT_BUILD/qtbase/bin/qt-cmake" -S "$REPRO_SRC" -B "$QT_BUILD_ROOT/build-repro-$QT_TAG" 2>&1 | tee "$EV/repro-localqt-configure.log"
   cmake --build "$QT_BUILD_ROOT/build-repro-$QT_TAG" 2>&1 | tee "$EV/repro-localqt-build.log"
   REPRO_LOCAL="$QT_BUILD_ROOT/build-repro-$QT_TAG/<reproducerのtarget名>"
   # Qt 5は "$QT_BUILD/qtbase/bin/qmake" で同じdirectoryにbuildする
   timeout 30s "$REPRO_LOCAL" > "$EV/repro-localqt.log" 2>&1; echo "$?" > "$EV/repro-localqt-exit-code.txt"
   ldd "$REPRO_LOCAL" | grep -i qt > "$EV/repro-ldd.txt"   # 補助の確認。local buildのlibに解決されていること
   ```

   `repro-ldd.txt`の全Qt libraryが`$QT_BUILD`配下を指さない場合、このstepの結果は判定に使わない。

   入口条件4が未検証の場合は、同じLTS系列の最新patch release（OSSのtagに無い商用releaseは、userが商用packageを用意する）を、公開trackerへ出す予定があれば`$QT_LATEST_TAG`（無ければ`origin/dev`）も別directoryにcheckoutし、同じ手順でbuildしてreproducerを動かす。build directoryは`build-qt-latest`のように別名にする。同じLTS系列の最新patch releaseで再現しない場合はQt本体の新規bugとせず、step 1とstep 5の検索で既知fixを探し、`upstream/investigate-upstream-regression.md`または`support/backport-qt-fix.md`へ進む。
7. 判定する。最初に、前提条件の入口条件1〜5について、満たしたかと証拠のpathを`decision-log.md`の表に書く。1つでも未検証なら、Qt本体の判定はせず「未判定」とする。
   - documentedな制約との照合: 症状に関係するclass documentation、platform notes、`\note`/`\warning`を対象versionの版で読み、URL、section名、該当文を`frame-map.md`に写す。挙動が該当文どおりなら、documentedな制約（application側または構成の問題）とする。documentationに記述が無い、またはdocumentationと実装が食い違う場合は、「documentationの誤り」「実装の誤り」「documentationに無い挙動」のどれと考えるかを書く。Qt本体の問題とする判定には、このURLと該当文が必須である。
   - assertの扱い: local buildのQtのlogを`grep -E 'ASSERT: |ASSERT failure in '`で探す。`Q_ASSERT`は`ASSERT: "<条件>" in file <file>, line <line>`（5.15.19 qglobal.cpp:3377、6.10.2 qtbase/src/corelib/global/qassert.cpp:113）、`Q_ASSERT_X`は`ASSERT failure in <where>: "<what>", file <file>, line <line>`（6.10.2 同:122）を出す。
     - assertのfileがQtのpublic header（install先の`include/Qt*/`にある、`_p.h`でないheader）なら、application側の前提条件違反として扱う。例: `QList::operator[]`の`Q_ASSERT_X(..., "index out of range")`（6.10.2 qtbase/src/corelib/tools/qlist.h:517）は、release版のQtでもapplicationをdebug buildすれば発火する。
     - 呼び出し側の前提条件（引数の範囲、thread affinity、呼び出し順、objectの寿命）を検査するassertは、reproducerがその前提を満たしているかを確認し、満たしていなければapplication側とする。
     - Qt内部の状態の整合を検査するassert（connection list、posted event、scene graphのnode tree等）は、application側のuse-after-free、cross-thread access、二重deleteでQtのheapやobjectが壊れた結果としても発火する。入口条件1（sanitizer clean）を満たしたreproducerで出た場合に限り、Qt本体の根拠にする。
   - autotestの扱い: 該当関数のautotestにreproducerと同じ経路を追加するとfailする場合、そのtestの期待値の出典を`frame-map.md`とtestのcommentに書く。出典として認めるのは、対象versionのdocumentationのURLとsection、既存testのfile:line、`[ChangeLog]`の記述のいずれかである。出典が無い期待値でのfailはbugの根拠にせず、判定を「Suggestion候補」にする。Qt 6は`ctest --test-dir "$QT_BUILD/qtbase" -R tst_<class> --output-on-failure`、Qt 5は`"$QT_BUILD"/qtbase/tests/auto/<module>/<class>/tst_<class>`を直接実行する。autotestへの追加は`$QT_SRC`（scratch内の自分のclone）で行う。
   - 既知fix: step 1かstep 5で見つけた後続commitを`git -C "$QT_SRC/qtbase" cherry-pick <hash>`で当てて再buildすると再現しなくなる場合は、既知fixとしてbackportの扱いにする。
   - application側またはvendor側: Qt documentationとsourceの前提条件（thread affinity、ownership、呼び出し順）をreproducerが満たしていない、documentedな制約に該当する、またはvendor patchを外したsourceで再現しない。
   - 分類: Qt本体と判定する場合も、どの部分かを次の区分で書く。QPAやbackendで差が出る場合は、Qtを含まないcontrolのprogramで切り分ける。
     - 「Qt（module名）」: QtCore、QtGui、Qt Quickのitem、scene graph、RHI backend等。
     - 「Qt（QPA plugin名）」: eglfs（device integration名も書く。用語は`GLOSSARY.md`）、linuxfb、wayland、xcb、offscreen、vnc。QPA pluginはQt本体の一部であり、bugreports.qt.ioのcomponentは「QPA: *」になる。Qtの外へ分類しない。
     - 「compositor」: Weston、Mutter、KWin等。
     - 「EGL/GPU driver」: vendorのEGL、GLES、Vulkan実装、kernel driver。
     - 切り分けのcontrol: eglfs_kmsでは`kmscube`（GBM前提なので、eglfs_viv/eglfs_maliのfbdev構成では使えず、その場合は「未切り分け」とする。`GLOSSARY.md`のGBM）、waylandでは`weston-simple-egl`または`es2gears_wayland`、xcbでは`es2gears_x11`または`glxgears`。controlでも同じ症状が出ればcompositorまたはdriver側、controlは正常でQtのQPAだけで出ればQt（QPA plugin名）の候補とする。controlのinstallはpackage installにあたるため承認を得る。controlが無い場合は「未切り分け」と記録する。
     - RHI backendの差: 別のbackend（`QSG_RHI_BACKEND`）で再現せず、同じbackendを別のdriverまたはsoftware実装（lavapipe、llvmpipe、WARP）でも再現しない場合はdriver側の候補とする。同じbackendの別実装でも再現する場合は、QtのRHI backend実装側の候補として残す。
8. 別のQt versionでは再現しないことが分かった場合、導入commitの特定は`upstream/investigate-upstream-regression.md`で行う。このPlaybookではgood/badのversion対と再現率だけを記録する。
9. Qt本体の問題と判定し、fixの作成がuserの依頼範囲にある場合は`upstream/prepare-qt-patch.md`へ移る。移る条件は、devのbuildでも再現し、devに対して書いたtestがdevでfailすることである。対象tag（`$QT_TAG`）で作ったtestやcherry-pickの結果は、そのままGerritへ出さない。Qt Projectのpatchはdevへ出してから`Pick-to:`（`GLOSSARY.md`）で戻すのが原則である。環境変数やplatform pluginの挙動を変える修正は、qtdocの該当page（例: `emb-linux.qdoc`）の更新も成果物に含める。例えば6.10.2のeglfsは`QT_QPA_EGLFS_DISABLE_INPUT`を読むが（qtbase/src/plugins/platforms/eglfs/api/qeglfsintegration.cpp:82）、qtdoc/doc/src/platforms/emb-linux.qdocのEGLFSの節にこの変数の記載は無い。似た名前の`QT_QPA_DISABLE_INPUT`（同:302）はVkKhrDisplayの節（同:243）の変数で、qvkkhrdisplayintegration.cpp:183が読むものである。このような記載漏れや食い違いを見つけた場合は、doc修正もpatchの候補にする。このPlaybookではfixを書かない。
10. 原因をCOMMON.mdの5分類（Confirmed root cause / Strong hypothesis / Ruled-out causes / Unknowns / Confidence）で`decision-log.md`へ書く。step 3の対応付けだけで判断したものはStrong hypothesisにし、Confirmedにしない。

## 判定基準
- pass: 対象Qtのversion・build元・edition（不明ならその旨）・patch有無が`environment.yaml`にあり、入口条件1〜5の確認結果と証拠のpathが`decision-log.md`にあり、stackのQt frameまたは症状の分岐条件がsource位置に対応付けられ、判定（Qt（module名またはQPA plugin名） / compositor / EGL/GPU driver / application / vendor / documentedな制約 / Suggestion候補）とその根拠（step 7のどれに該当したか）が記録され、原因をCOMMON.mdの5分類で記録している。Qt本体と判定した場合は、documentationのURLと該当文、同じLTS系列の最新patch releaseでの再現結果（公開trackerへ出す場合は最新releaseかdevでの再現結果も）、targetのQPAでの再現結果がある。
- fail: 判定根拠のいずれにも該当せず、local buildも未実施である。
- 未判定: 入口条件1〜5のいずれかが未検証である。または、local buildのQtで再現せず、対象環境のQtでだけ再現する。後者の場合は、debug buildと`-release -force-debug-info -force-asserts`のbuildの両方で試したかを確認したうえで、vendor patchまたはbuild設定の差を列挙し、Strong hypothesisとして報告して停止する。
- 人が確認する3点:
  - （PMが確認できる点）`decision-log.md`の入口条件1〜5の表で、各行に証拠のpath（`asan.log`、reproducerのsource、documentationのURL、再現したQt versionとQPA）があり、pathのある行の数が要約の「満たした条件の数」と一致すること。pathの無い行が1つでもあれば、agentの「Qt本体のbug」は未判定である。要約に「判定に商用releaseが必要か、OSSで判定できたか」の行があること。
  - `frame-map.md`に引用されたdocumentationのURLを開き、該当文が症状と食い違うことを自分で読む。
  - `repro-probe.txt`の`platformName()`がtargetのQPA（offscreen/vncでない）であり、`measurements.csv`の`condition`に同じLTS系列の最新patch release（公開trackerへ出す場合は最新releaseかdev）のversionがあるかを見る。

## 証拠
- `<evidence-root>/investigate-qt-framework-bug/`に次を保存する。
  - `qt-source.md`: tag、commit hash、取得URL、`available-tags.txt`、vendor patch一覧、`vendor-diff.txt`。
  - `frame-map.md`: stack frameまたは症状の分岐条件と、source位置、前提条件の対応表。documentationのURL、section名、該当文。autotestを使った場合は期待値の出典。
  - `repro-probe.txt`: reproducerが出力した`platformName()`、`graphicsApi()`。非Qt control（`kmscube`等）を使った場合はその結果。
  - `search.md`: bug tracker、Gerrit、git logの検索条件、結果URL、参照日時。
  - `qt-configure.log`、`qt-build-exit-code.txt`、`configure-summary.txt`（Qt 6は`config.summary`の写し）、`repro-localqt.log`、`repro-ldd.txt`。
- 必須の共通file: `environment.yaml`、`evidence.md`、`measurements.csv`（再現率）、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み（手元の実行は`debugging/investigate-crash.md`の根拠を参照）。
- URLの参照日は2026-10-14。
- `-sanitize thread`: 6.10.2 qtbase/config_help.txt:134。
- `EGLFS: OpenGL windows cannot be mixed with others.`: 6.10.2 qtbase/src/plugins/platforms/eglfs/api/qeglfswindow.cpp:78、5.15.19 同:117。offscreenの`propagateSizeHints()`: 6.10.2 qtbase/src/gui/kernel/qplatformwindow.cpp:367。
- offscreen/vncの`RhiBasedRendering`: 6.10.2 qtbase/src/plugins/platforms/offscreen/qoffscreenintegration.cpp:324、vnc/qvncintegration.cpp:73。
- build文字列: 5.15.19 qlibraryinfo.cpp:356、6.10.2 qlibraryinfo.cpp:220。`QT_EDITION`/`QT_LICHECK`: 5.15.19 qtbase/configure.pri:1270,1273。
- `QML_IMPORT_TRACE`: 5.15.19 qtdeclarative/src/qml/qml/qqmlimport.cpp:67、6.10.2 同:34（Qt 6.2以降は`qt.qml.import` categoryを有効にする。v6.2.0 同:77、6.10.2 同:41-46）。
- `fast_unwind_on_malloc=0`とvalgrindでの確認: `debugging/investigate-crash.md`の「根拠」（Qt 6.11.2で確認、2026-10-14）。
- Gerritの検索演算子`status:open`、`message:`、`file:`: Gerrit documentationの「Search Operators」（https://gerrit-review.googlesource.com/Documentation/user-search.html 、2026-10-14参照）。
- Qt 5.15の標準supportの終了日（2025-05-26）とQt 6.5の標準supportの終了日（2026-04-03）: `GLOSSARY.md`の「Support Center」。
- LSanがLinuxで既定で有効: clang AddressSanitizer documentationの「Memory leak detection」節（https://clang.llvm.org/docs/AddressSanitizer.html#memory-leak-detection ）。

## 終了条件
- 完了: 判定基準のpassを満たす。Qt本体かどうか確定しなくても、frame-mapと検索結果、試した実験が記録されていれば、Strong hypothesisとして報告してよい。
- 中断: Qt sourceを取得できない、またはcloneの承認が無い。local buildのdiskやCPUが無い、またはbuildの承認が無い。商用Qtの非公開branchの情報が必要になった。
- escalation: upstreamの挙動が意図的かbugか判断できない。商用branchのfixをOSS版へ当てる必要がある（license判断）。vendor patchの意図がvendorにしか分からない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 3〜8時間（Qt本体のbuildを含む場合は+1〜4時間）、人の指示と確認 1〜3時間、承認待ちの暦日 0〜3日（Qt buildとbug報告の提出の承認）。複数のQt versionで再現を確かめる場合はversionの数に比例して延びる。

## 成果物
- `COMMON.md`の「顧客向け要約」8行。原因の側には、入口条件1〜5のうち満たしたものの数と確度を添え、「Qtのbugです」と書くのは入口条件をすべて満たした場合に限る。review中のupstreamのchangeや既知のfixがあれば、その番号とversionを暫定策・恒久策の欄に書く。
  このPlaybookでの読み替え:
  1. 結論: Qt本体の不具合と判定できたか（判定した／判定できない／Qt本体ではない）と確度。確度は顧客向けに「高（再現と修正で確認済み）」「中（再現済み、修正は未検証）」「低（推定）」と言い換える。
  2. 原因の側: 入口条件1〜5のうち満たした数を添えた現時点の見立て。続けて1行、「判定に商用releaseが必要か、OSSで判定できたか」を書く（入口条件4は同じLTS系列の最新patch release、商用releaseを含む、での再現を求める）。社外へ出す前に帰属の書き方は組織の承認を取る。
  3. 暫定策: application側での回避策、既知のfixのbackport、review中のchange。検証済みか未検証かを分ける。
  4. 影響範囲: 症状が出るQt version、製品、条件と、fixを入れるのにQt runtimeやimageの再buildが要るか、OTAで配れるか。商用branchのfixをOSS版へ適用する場合はlicenseの判断待ちであること（`COMMON.md`の「記録」）。
  5. いつといくら: Qt本体のbuildと再現の時間、upstreamやSupport Centerの回答待ち。「直る時期」が未確定なら「＿月＿日までに見通しを出す」と日付で書く。外部費用（商用license、support契約）の要／不要／未確定。
  6. risk上位3: 例: upstreamのfixが対象versionに入らない、自社でpatchを持つ保守の負担、判定に要るreleaseが手に入らない。
  7. 決めてほしいこと: 商用releaseが判定に必要で手元に無い場合は「費用判断が要る（商用license。Qt 5.15のように標準supportが終わったversionでは別契約。`GLOSSARY.md`の「Support Center」）」。ほかに、Support Centerや公開trackerへ出すか（外部への送信の承認）、自社でpatchを持つか。判断者の役割と期限。送付は`COMMON.md`の「承認が必要な操作」の外部送信の承認者、費用はPMが判断する。agentは費用の要否だけを書き、購入を勧めない。
  8. 体制と次の報告日: 担当、承認者、The Qt Companyとvendorへの依頼と回答期限、次の報告日（日付）。
- `COMMON.md`の報告8項目。入口条件1〜5の表は本文に直接載せる。
- 判定（Qt（module名またはQPA plugin名） / compositor / EGL/GPU driver / application / vendor / documentedな制約 / Suggestion候補）と該当した根拠。Qt本体と判定した場合は、documentationのURLと該当文。
- 対象Qtの特定情報（version、edition、build元、patch一覧、commit hash）。
- 既知issueの一覧（URL、状態、Fix Version）。

## 次のPlaybook
- licenseeで、対象versionが標準supportの期間内か契約で扱える場合（前提条件で確認済み）は、bug reportやpatchの前に、Support Center（`GLOSSARY.md`の「Support Center」、https://account.qt.io/support ）への問い合わせ案（症状、環境、reproducer、入口条件1〜5の表（未検証の条件は「未検証」）、契約の種類、試したこと）を`$EV/support-request-draft.md`に作る。入口条件をすべて満たすまで待たない。送信は外部への送信なので、`COMMON.md`の「承認が必要な操作」にある組織の承認を得てuserが行う。Qt本体のbuildやpatch作成（数時間かかる）へは、userがSupport Centerの回答を待たずに進めると決めた場合だけ進み、その決定を`decision-log.md`に書く。以下の分岐は、licenseeでない場合と、userが並行して進めると決めた場合に使う。
- 入口条件2の確認中に、reproducerがQt標準のclass/Item以外に依存していると分かった → `upstream/prepare-minimal-reproducer.md`。戻ってからstep 4を続ける。引き継ぐ証拠: `frame-map.md`、`environment.yaml`。
- 別のQt versionでは再現しない → `upstream/investigate-upstream-regression.md`。引き継ぐ証拠: good/bad version、reproducer、`measurements.csv`。`upstream/investigate-upstream-regression.md`から両端不一致で戻った場合は、再現条件（QPA、backend、build option、再現率）を見直してgood/badの再現率を各N回取り直すまで、regressionへ送らない。
- Qt本体の問題と判定し、devでも再現してdevでfailするtestがあり、fixを作る → `upstream/prepare-qt-patch.md`。引き継ぐ証拠: `frame-map.md`、`search.md`、`$QT_SRC`のpath、devでのtest結果。`$QT_BUILD`は対象tag用のbuildであり、prepare-qt-patchはdev用のbuild directoryを別に作る。
- review中のupstreamのchangeがある → そのchangeへのreview commentとして再現情報を提供する案（本文、添付するreproducerと`repro-probe.txt`）を`$EV/gerrit-comment-draft.md`に作り、userが投稿する。新しいbug reportやpatchは作らない。
- 既知issueで未報告の条件がある、または新規issueで、入口条件4の公開tracker向けの条件（最新releaseかdevでの再現）を満たす → `upstream/prepare-qt-bug-report.md`。引き継ぐ証拠: reproducer、`search.md`、documentationのURLと該当文、`repro-probe.txt`。vendor build（Yocto、BSP SDK）のQtでは、`qtdiag`の出力、`QLibraryInfo::build()`、meta-qt6のlayerのrevisionと`recipes-qt/qt6/qtbase/*.patch`の一覧、`config.summary`（無ければ`qtgui-config.h`と`qtcore-config.h`）の4点も渡す。添付logは対象category（例: `qt.qpa.plugin`、`qt.qpa.egldeviceintegration`、`qt.qpa.eglfs.kms`、`qt.qpa.wayland*`）に絞り、`qt.core.*=true;qt.qpa.*=true`の全量logは添付しない。
- documentationに無い挙動への期待で、期待値の出典が無い（Suggestion候補） → `upstream/prepare-qt-bug-report.md`でIssue TypeをSuggestionとして扱う。引き継ぐ証拠: reproducer、期待する挙動の説明。
- 後続versionのfixを旧versionへ当てる → `support/backport-qt-fix.md`。引き継ぐ証拠: fix commit hash。
- vendor patchが原因 → `support/maintain-private-qt-patchset.md`。引き継ぐ証拠: `vendor-diff.txt`。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
