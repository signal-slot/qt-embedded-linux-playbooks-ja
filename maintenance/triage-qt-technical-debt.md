# Qt technical debtを優先順位付けする

## 目的
美学ではなく、将来の故障と保守costに効くtechnical debtを証拠付きで特定し、発生確率、影響、先送りcostで順位を付けた一覧を作る。

## 前提条件
- 対象repositoryがbuildでき、warningを含むbuild logが取れる。
- Qt version、compiler、対象platformが`environment.yaml`に書ける。
- `qmllint`、`clazy`または`clang-tidy`が使えると広く拾える。無い場合はgrepとbuild logだけで行い、その旨を報告に書く。
- このPlaybookではcodeを変更しない。改善候補の実施は別Playbookで行う。

## 入力
- 対象repository、branch、build command。
- productの残り寿命、次に予定しているQt version、対象platformの追加予定。
- critical機能の一覧（例: 起動、保存、通信、update）。userから受け取る。`migration/qt5-to-qt6.md`の`inventory.md`があればその画面・機能一覧を使う。どちらも無い場合はuserに確認し、決まるまで手順5を「未判定」とする。
- 既知の不具合一覧、過去1年のhotfix履歴（`git log --since="1 year ago" --grep=fix`等で取得できる場合）。

## 実行手順
0. pathを絶対pathの変数で固定する。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/triage-qt-technical-debt"; mkdir -p "$EV"
   SRC=/abs/path/to/repository
   BUILD=/abs/path/to/build-triage-qt-technical-debt   # 新規に作るbuild directory（repository外）
   ```
1. 環境を固定し、warning付きのfull buildを新しいbuild directoryで取る。
   ```bash
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   qmake -query QT_VERSION 2>/dev/null; qtpaths6 --qt-version 2>/dev/null
   cmake -S "$SRC" -B "$BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Debug -DCMAKE_CXX_FLAGS="-Wall -Wextra"
   cmake --build "$BUILD" --parallel 2>&1 | tee "$EV/build.log"; echo "exit=${PIPESTATUS[0]}" | tee "$EV/build-exit.txt"
   grep -ciE "warning:" "$EV/build.log"
   grep -oiE "warning: .*" "$EV/build.log" | sed -E 's/\[.*\]//' | sort | uniq -c | sort -rn | head -30 > "$EV/warnings.txt"
   ```
   qmakeのproject（`.pro`だけでCMakeLists.txtが無い）では、CMakeの3行を次に替える。build directoryは同じく新しく作り、shadow buildにする。
   ```bash
   mkdir -p "$BUILD"
   qmake CONFIG+=warn_on "QMAKE_CXXFLAGS+=-Wextra" -o "$BUILD/Makefile" "$SRC/<project>.pro" 2>&1 | tee "$EV/qmake.log"; echo "qmake exit=${PIPESTATUS[0]}"
   make -C "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build.log"; echo "exit=${PIPESTATUS[0]}" | tee "$EV/build-exit.txt"
   ```
   Qt 6では`qmake6`の場合がある（`COMMON-QT.md`の「host上のQt tool」）。Qt 5.15で移行の量を数えるbuildでは、`"DEFINES+=QT_DEPRECATED_WARNINGS_SINCE=0x060000"`を足した別のbuild directoryで数える。
   deprecation warningの既定と範囲はversionで異なる。
   - Qt 6.8〜6.11（6.8.3、6.9.3、6.10.2、6.11.2で確認。6.6と6.7は未確認）: 既定で全deprecation warningが出る（`QT_WARN_DEPRECATED_UP_TO`の既定が0x070000）。`QT_WARN_DEPRECATED_UP_TO`を指定するのは範囲を絞る場合だけなので、件数を数えるbuildでは指定しない。
   - Qt 6.5: 既定の範囲は`QT_VERSION`までで、headerで6.6以降にdeprecatedにする予定のAPI（例: `QT_DEPRECATED_VERSION_X_6_8`）のwarningは出ない。将来のdeprecationまで数える場合は`-DQT_WARN_DEPRECATED_UP_TO=0x070000`を足した別のbuild directoryで数える。
   - Qt 5.12以前: `QT_DEPRECATED_WARNINGS`を定義した場合だけ有効である。5.13.0〜5.14.2は5.15と同じく既定で有効である。
   - Qt 5.15: deprecation warningは既定で有効で（`QT_NO_DEPRECATED_WARNINGS`を定義した場合だけ無効）、`QT_DEPRECATED_WARNINGS`の定義は不要である。既定の範囲は`QT_DEPRECATED_WARNINGS_SINCE`=`QT_VERSION`なので、Qt 6で消えるAPI（`QT_DEPRECATED_VERSION_X_6_0`）のwarningは出ない。Qt 6移行の量を数える場合は`-DQT_DEPRECATED_WARNINGS_SINCE=0x060000`を足した別のbuild directoryで数える。`QT_DISABLE_DEPRECATED_BEFORE`は指定しない。指定すると、その値より前にdeprecatedになったAPIがcompile errorになり、件数に入らない。
   各versionのsource位置は根拠節にまとめる。
2. deprecated/private API、削除されたAPIとmoduleの使用箇所を数える。削除API/moduleのlistは`migration/qt5-to-qt6.md`、`migration/legacy-qt-modernization.md`、`consulting/estimate-qt-work.md`と同じものを使う。
   ```bash
   # 削除API/moduleの共通list（4本のPlaybookで同一）
   # C++: Qt 6のQtCoreから削除、またはQt5Compatへ移動
   QT6_REMOVED_API='QRegExp|QLinkedList|QStringRef|QTextCodec|QDesktopWidget|QGLWidget|QGLFormat|QGLContext|qrand\(|qsrand\(|QTime::elapsed'
   QT6_REMOVED_MODULES='import QtQuick\.Controls 1|import QtQuick 1\.|import QtQuick\.Controls\.Styles|import QtGraphicalEffects|QtXmlPatterns|QtScript|QtWebKit'
   grep -rn "private/" --include=*.cpp --include=*.h "$SRC" > "$EV/private-api.txt"
   grep -rnE "core-private|gui-private|quick-private|CorePrivate|GuiPrivate|QuickPrivate" --include=*.pro --include=*.pri --include=CMakeLists.txt "$SRC" > "$EV/private-modules.txt"
   grep -rnE "$QT6_REMOVED_API" --include=*.cpp --include=*.h "$SRC" > "$EV/removed-api.txt"
   grep -rnE "$QT6_REMOVED_MODULES" --include=*.qml --include=*.js --include=*.pro --include=*.pri --include=CMakeLists.txt --include=*.cpp "$SRC" > "$EV/removed-modules.txt"
   grep -rn "Q_WS_" --include=*.cpp --include=*.h "$SRC" > "$EV/qt4-remnants.txt"
   find "$SRC" \( -name "*.cpp" -o -name "*.h" \) | wc -l   # 0なら対象なし。各grepの0件をpassにしない
   ```
   `QTime::elapsed()`はQt 6.10の`qdatetime.h`に無い。呼び出しは`QTime t; ... t.elapsed()`の形が多く、文字列`QTime::elapsed`では拾えないので、build log（手順1）のerror/warningと合わせて数える。
3. platform hackと環境依存のcodeを数える。
   ```bash
   grep -rnE "#if(def)? +Q_OS_|#if(def)? +_WIN32|#if(def)? +__linux__" "$SRC" --include=*.cpp --include=*.h > "$EV/platform-ifdefs.txt"; wc -l < "$EV/platform-ifdefs.txt"
   grep -rnE "qputenv|setenv\(|QT_QPA_PLATFORM|QSG_|QML2?_IMPORT_PATH|QT_PLUGIN_PATH" --include=*.cpp --include=*.h "$SRC" > "$EV/env-hacks.txt"
   grep -rnE "/home/|C:\\\\|/opt/" --include=*.cpp --include=*.h --include=*.qml --include=*.pro --include=CMakeLists.txt "$SRC" > "$EV/hardcoded-paths.txt"
   ```
4. 危険なlifetimeとthread patternを数え、箇所ごとに`architecture/review-threading.md`と`architecture/review-qml-cpp-boundary.md`の観点で危険度を付ける。`deleteLater()`は安全側のidiomなので数えない。
   ```bash
   grep -rnE "QThread::terminate|->terminate\(\)|Qt::DirectConnection|processEvents\(|QCoreApplication::sendEvent" --include=*.cpp "$SRC" > "$EV/thread-lifetime.txt"
   grep -rnE "delete\s+sender\(\)|delete\s+this\s*;" --include=*.cpp "$SRC" >> "$EV/thread-lifetime.txt"
   grep -rnE "setContextProperty|QQmlEngine::CppOwnership|JavaScriptOwnership" --include=*.cpp "$SRC" > "$EV/qml-boundary.txt"
   grep -rnE "^\s*delete\s+[a-zA-Z_]+;" --include=*.cpp "$SRC" > "$EV/raw-delete.txt"; wc -l < "$EV/raw-delete.txt"
   ```
   slot内でsender（signalを出したobject）を即時に`delete`している箇所は、`deleteLater()`への置き換え候補として記録する。grepのhitはstaticな証拠なので、severityを付けてもStrong hypothesisとして扱う。
5. 未testのcritical pathを特定する。test一覧と、入力で受け取ったcritical機能の対応表を`critical-path-tests.md`に作る。
   ```bash
   set -o pipefail
   ctest --test-dir "$BUILD" -N | tail -1 | tee "$EV/test-count.txt"
   find "$SRC" -name "tst_*.cpp" -print | tee "$EV/test-files.txt" | wc -l
   ```
   coverageが取れる場合（`quality/code-coverage.md`の前提条件を満たす場合）は同Playbookの手順で取り、critical pathの行coverageを`measurements.csv`に書く。取れない場合は理由を報告に書く。
6. QMLの重複とlint warningを数える。qmllintの出力は`Warning:`/`Error:`のように大文字で始まる。
   ```bash
   set -o pipefail
   find "$SRC" -name "*.qml" | tee "$EV/qml-files.txt" | wc -l   # 0ならQML無し。lintの0件をpassにしない
   # Qt 6: qt_add_qml_moduleを使っているprojectは all_qmllint targetがある
   cmake --build "$BUILD" --target all_qmllint 2>&1 | tee "$EV/qmllint.txt"
   # 出力の接頭辞は "Warning: "/"Error: "（根拠節）
   grep -ciE '^(warning|error):' "$EV/qmllint.txt"
   # Qt 5.15だけ: -U/--check-unqualified が使える。Qt 6では Unknown option になるので実行しない
   tr '\n' '\0' < "$EV/qml-files.txt" | xargs -0 -r qmllint -U 2>&1 | tee "$EV/qmllint.txt"
   # Qt 5.15の出力: "Warning: ..." と、構文errorの "<file>:<line> : <message>"
   grep -cE '^Warning: |\.qml:[0-9]+ : ' "$EV/qmllint.txt"
   find "$SRC" -name "*.qml" -exec wc -l {} + | sort -rn | head -10
   find "$SRC" -name "*.qml" -exec md5sum {} + | sort | uniq -w32 -d
   ```
   `all_qmllint`が無いQt 6 projectは、`qmllint`をfile listに対して実行する。
7. build fragilityを確認する。変更なしの再buildで何かがbuildされれば、generated fileかtimestamp依存がある。
   ```bash
   set -o pipefail
   cmake --build "$BUILD" --parallel > /dev/null
   ninja -C "$BUILD" -d explain -n 2>&1 | head -20 | tee "$EV/build-fragility.txt"
   ```
   `ninja: no work to do.`以外が出た場合、出たtargetを`build-fragility.txt`に残す。
   qmakeのprojectでは次を使う。
   ```bash
   set -o pipefail
   make -C "$BUILD" -j"$(nproc)" > /dev/null 2>&1
   make -C "$BUILD" -n 2>/dev/null | grep -E "(g\+\+|clang\+\+|c\+\+|moc|uic|rcc) " | head -20 | tee "$EV/build-fragility.txt"
   make -C "$BUILD/<leafのsubdir>" -q; echo "make -q exit=$?"     # 0=最新、1=再buildが要る
   ```
   `TEMPLATE = subdirs`のtop-levelのMakefileは、`make -q`が変更なしでもexit 1を返すので、top-levelでは`make -n`の出力にcompile、moc、uic、rccの行があるかで判定し、`make -q`はleafのdirectory（`TEMPLATE = app`/`lib`）にだけ使う。
8. compilerとC++標準の前提を確認する。Qt 6はC++17が必須である。
   ```bash
   set -o pipefail
   grep -rnE "CMAKE_CXX_STANDARD|CONFIG \+= c\+\+1[1479]|cmake_minimum_required" "$SRC/CMakeLists.txt" "$SRC"/*.pro 2>/dev/null | tee "$EV/cxx-standard.txt"
   c++ --version | head -1
   ```
9. 過去のhotfix履歴と上記の件数を突き合わせ、各debt項目に3軸の点数を付けて`debt-register.md`に書く。
   | 点数 | 発生確率 | 影響（`COMMON.md`のseverity） | 先送りcost |
   |---|---|---|---|
   | 3 | 過去1年のhotfixまたは既知不具合に同じ箇所がある | high（crash、data loss、memory corruption、deadlock、security（`COMMON-QT.md`の「security案件の扱い」の定義に該当するもの）、releaseを止める欠陥）、または次のQt upgradeでbuildが通らない | 次に予定しているQt upgradeかplatform追加で必ず修正が要る |
   | 2 | 同じpatternの不具合が他の箇所で起きている | medium（誤動作、leak、GUI threadのblocking、変更のたびに再発する保守cost） | 2回目以降のupgradeで修正が要る |
   | 1 | 不具合の記録が無い | low（性能、可読性、一貫性、将来のmigration cost） | 予定が無い |
   順位は、影響、発生確率、先送りcostの点数の順に降順で並べ、すべて同点なら手順1〜8の件数が多い方を上にする。点数どうしを掛けたり足したりしない。各項目に根拠として手順1〜8のfileとfile:lineを添える。
10. 各項目に改善候補と対応Playbookを書く。安定して動いているcodeをrewrite対象にしない。rewriteを提案する場合は、現状の不具合または移行blockの証拠を付ける。

## 判定基準
- pass: `debt-register.md`の全項目に、件数または箇所（file:line）の根拠がある。
- pass: 発生確率、影響、先送りcostの点数がすべての項目に付き、手順9の規則で順位が決まっている。
- pass: 手順1〜8の各出力fileが保存され、0件のgrepについては対象fileが存在することを確認してある。
- pass: QMLがあるprojectでは、`qml-files.txt`が1件以上で、qmllintの件数が対象versionの形式で数えられている。
- pass: rewrite提案には不具合または移行blockの証拠が付いている。
- fail: 根拠のない項目（「古いから」「読みにくいから」）が一覧にある。
- 未判定: buildできずwarning logが取れない。grepの結果のみで一覧を作り、「build未実施」と報告する。
- 未判定: critical機能の一覧が無く、手順5の対応表を作れない。
- 人が確認する3点:
  - `debt-register.md`の上位3項目それぞれについて、根拠のfile:lineを1つ開き、書かれた内容（例: `QThread::terminate`の呼び出し）が実際にあるか。
  - `removed-api.txt`等の0件のgrepについて、`find ... | wc -l`の対象file数が1以上か（0件をpassにしていないか）。各項目の点数の根拠に、hotfix履歴（`git log`）か手順1〜8の件数が書かれ、「古いから」「読みにくいから」だけの項目が無いか。
  - （PMが確認できる点）`debt-register.md`のseverity別（high、medium、low）の件数の和が全項目数と一致し、全項目に対応Playbookの欄が空でないか。「未判定」として報告された項目（build未実施、critical機能の一覧が無い等）の件数と、確認する担当が書かれているか。

## 証拠
- `<evidence-root>/triage-qt-technical-debt/`に保存する。
- `debt-register.md`、`build.log`、`qmake.log`（qmakeの場合）、`warnings.txt`、`private-api.txt`、`private-modules.txt`、`removed-api.txt`、`removed-modules.txt`、`qt4-remnants.txt`、`platform-ifdefs.txt`、`env-hacks.txt`、`hardcoded-paths.txt`、`thread-lifetime.txt`、`qml-boundary.txt`、`raw-delete.txt`、`critical-path-tests.md`、`qml-files.txt`、`qmllint.txt`、`build-fragility.txt`、`cxx-standard.txt`。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。coverageを取った場合は`measurements.csv`。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Qt 6.11.2のqmake6、GNU Make 4.4.1）。
- Qt 6.8以降のdeprecation warningの既定: 6.10 `qtbase/src/corelib/CMakeLists.txt:1628`、6.11.2の`QtCore/qtdeprecationdefinitions.h:32`、6.8.3は同CMakeLists.txt `:1568`、6.9.3は同`:1601`。
- Qt 6.5の既定: 6.5.3のCMakeLists.txtにはこの設定が無く、既定は`QT_VERSION`（6.5.3 `qtbase/src/corelib/global/qtdeprecationmarkers.h:57-63`）。印付けの例: 6.5.3 `qtbase/src/corelib/text/qstring.h:1722`。既定で出ないこと: 同`qtdeprecationmarkers.h:174-200`。
- Qt 5のdeprecation warning: 5.12.0、5.12.12、5.13.0、5.13.2、5.14.2 `qglobal.h:290`。5.15.19 `qtbase/src/corelib/global/qglobal.h:290`（既定で有効）、`:314-319`（範囲）、`:383`（`QT_DEPRECATED_WARNINGS_SINCE`）、`:315-316, :339`（`QT_DISABLE_DEPRECATED_BEFORE`）。
- Qt5Compatへ移動したclass: 6.10 `qt5compat/src/core5/text/qregexp.h`、`qstringref.h`、`tools/qlinkedlist.h`、`codecs/qtextcodec.h`。`QTime::elapsed()`は6.10の`qdatetime.h`に無い。
- qmakeの分岐（`CONFIG+=warn_on`、`make -n`、`make -q`）: Qt 6.11.2のqmake6とGNU Make 4.4.1で、`TEMPLATE = subdirs`のprojectを作って確かめた。build直後に、top-levelの`make -q`はexit 1、leafの`make -q`はexit 0、top-levelの`make -n`はcompile行0件で、sourceを`touch`するとcompile行が1件になった（2026-10-14、scratch）。
- qmllintの接頭辞: Qt 6.10 `qtdeclarative/src/qmlcompiler/qcoloroutput.cpp:247-248`（6.11.2で`Warning: t.qml:2:8: ...`を確認）。Qt 5.15の`-U`: 5.15.19 `qtdeclarative/tools/qmllint/main.cpp:110`、出力`tools/qmllint/scopetree.cpp:167`等と`main.cpp:79-80`。

## 終了条件
- 完了: 判定基準のpassをすべて満たし、証拠が保存されている。
- 中断: 対象repositoryがbuildできず、原因究明が依頼範囲外である。
- escalation: 複数のarchitecture案に大きなtrade-offがある場合は、案と証拠を並べて人へ相談する。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜6時間（warning付きfull buildと変更なしの再buildを含む）、人の指示と確認 1〜3時間（critical機能の一覧と3軸の点数の確認）、承認待ちの暦日 0〜2日。codebaseの規模とfull build 1回の時間で大きく変わる。

## 成果物
- `COMMON.md`の「顧客向け要約」8行と報告8項目。このPlaybookでの読み替え:
  1. 結論は「放置すると出荷や次のQt更新を止める負債がある／無い」と、その件数と確度。
  2. 「この作業が証明しないこと」（例: 機械的な検索で見つからない設計上の問題、実行して確かめていない不具合）。
  3. 暫定策は、上位の負債のうち修正せずに当面しのげる方法の有無。無ければ「なし」。
  4. 影響範囲はseverity別の件数と、次のQt更新やplatform追加で必ず修正が要る項目の数。
  5. いつといくらは、上位項目の対応に必要な作業の桁（人日、人週）と対応Playbook。詳細は`consulting/estimate-qt-work.md`で出すと書く。vendorの回答待ちがあれば契約上の応答期限、無ければ「未確定（確定に必要な作業、担当、確定予定日）」。
  6. riskは上位3項目を、放置した場合に顧客に起きること（severityの顧客症状、`COMMON.md`）で書く。
  7. 決めてほしいことは、どの項目をいつ直すか、userの承認が要る改善候補（build system変更、module削除、rewrite）を進めるか。判断者はPM。
  8. 体制は担当、承認者、次の報告日。
- `debt-register.md`（優先度付き一覧、根拠、改善候補、対応Playbook）。
- 改善候補のうちuser承認が必要なもの（build system変更、module削除、rewrite）の一覧。

## 次のPlaybook
- 上位項目がQt version依存なら`migration/legacy-qt-modernization.md`へ移る。`debt-register.md`と`removed-api.txt`、`removed-modules.txt`を引き継ぐ。
- 上位項目が第三者libraryなら`maintenance/upgrade-dependencies.md`へ移る。`debt-register.md`を引き継ぐ。
- 上位項目がthread/lifetimeなら`architecture/review-threading.md`または`architecture/review-qml-cpp-boundary.md`へ移る。`thread-lifetime.txt`、`qml-boundary.txt`を引き継ぐ。
- 未test領域が上位なら`testing/create-test-strategy.md`へ移る。`critical-path-tests.md`を引き継ぐ。
- static analysisを常設する場合は`quality/static-analysis.md`へ移る。`build.log`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
