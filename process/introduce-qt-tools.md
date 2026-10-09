# Qt開発toolを導入する

## 目的
qmllint、QML Profiler、GammaRay等のQt開発toolを、対象projectで測定できるbottleneckに対して導入し、toolの種類（lint、profiler、inspector）ごとの基準で既知の問題に対する効果を測って採否を決める。C++のstatic analysis（clazy、clang-tidy）の導入は`quality/static-analysis.md`で扱う。IDEに統合されたtool（Qt Creatorのclazy/Clang-Tidy統合、Axivion plugin、Coco plugin等）を使う場合も、同じ基準で評価する。

## 前提条件
- 対象repositoryをbuildし、applicationを起動できる環境がある。
- toolのinstallは、権限の有無に関係なくuserの承認を得てから行う（`COMMON.md`の「承認が必要な操作」）。
- 対象Qtのprefix（`QT_PREFIX`）が`COMMON-QT.md`の「host上のQt tool」の手順で決まっている。
- QML Profilerを使う場合、Debug buildでQML debuggingが有効である（`QT_FEATURE_qml_debug`と`QT_QML_DEBUG`の両方。`GLOSSARY.md`）。Qt 5 qmakeは`CONFIG += qml_debug`、CMakeは`target_compile_definitions(<target> PRIVATE QT_QML_DEBUG)`。
- 開発PCでの起動は`COMMON.md`の規則に従う。offscreenか`vnc`を使う。

## 入力
- 対象repositoryのpath（以下`$SRC`）と、作業用のscratch directory（以下`$SCRATCH`）。
- 現在のworkflowで時間がかかっている作業（例: QMLの未定義property参照の発見、binding loopの特定、import解決の調査）。
- 対象Qt version、build system、teamのOSとIDE。
- 既存のlint/format設定（`.qmllint.ini`、`.qmlformat.ini`）とCIのlint job。
- lint系（qmllint）の評価用に、既知の不具合3件。各件について、修正commit、修正前のcommit、原因箇所のfile:lineが分かっているもの。候補toolが扱う種類（QMLの型・参照、import）から選ぶ。
- 年間の件数の見込み: 候補toolが扱う種類の不具合・性能問題が年に何件起きるか（issue trackerの直近1年の件数）、CIのlint jobの年間実行回数、toolを使う人数。分からなければ「未確定」と書く。
- profiler（QML Profiler、heaptrack、perf）とinspector（GammaRay）の評価用に、既知の性能・構造の問題2〜3件。各件について、修正前のcommit、原因箇所（file:line、QMLのbinding、object）、toolなしで原因に到達した時間の記録（issue trackerの調査開始から原因特定までの時刻、または調べた人の申告）が分かっているもの。

## 実行手順
1. 環境と既存toolを記録する。
   ```bash
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/introduce-qt-tools"; mkdir -p "$EV"
   SRC="${SRC:?}"; SCRATCH="${SCRATCH:?}"; QTBIN="$QT_PREFIX/bin"
   { qtpaths --qt-version 2>/dev/null || qmake -query QT_VERSION; } | tee "$EV/qt-version.txt"
   ls "$QTBIN" | grep -E '^(qmllint|qmlformat|qmlls|qmlprofiler|qmlscene|qml|lupdate|designer)$' | tee "$EV/qt-tools.txt"
   which gammaray heaptrack perf hotspot | tee "$EV/other-tools.txt"   # hotspotは任意（GLOSSARY.md）
   ```
   見つかったtoolの名前とversionを`environment.yaml`へ書く。`qmlls`はQt 6.3以降にあるが、distribution packageでは別packageのことがあるので、`qt-tools.txt`に出たかどうかで判断する。
2. 既知の不具合と性能・構造の問題を、修正前のcommitのworktreeとして用意する。対象repositoryのworking treeは変えない。
   ```bash
   git -C "$SRC" worktree add --detach "$SCRATCH/bug-<n>" <修正前のcommit>
   ```
   各件の原因箇所file:lineを`$EV/known-bugs.csv`（列: `bug,commit,file,line,種類,tool種別`）に書く。`tool種別`は`lint`、`profiler`、`inspector`のいずれかとする。原因箇所は修正commitのdiffから取る。
3. 候補toolを各worktreeで実行し、出力を保存する。build directoryは`$SCRATCH/build-tools-<n>`にする。
   qmllint（Qt 6）:
   ```bash
   # unqualified accessのwarningが出てもexit codeは0なので、exit codeでは判定しない
   (cd "$SCRATCH/bug-<n>" && "$QTBIN/qmllint" -I <QML import path> $(git ls-files '*.qml')) > "$EV/qmllint-<n>.log" 2>&1
   grep -c '^Warning:' "$EV/qmllint-<n>.log"
   ```
   `qt_add_qml_module`を使うprojectでは、`cmake --build "$SCRATCH/build-tools-<n>" --target all_qmllint`でも全moduleをcheckできる。対象versionにtargetがあるかは`cmake --build "$SCRATCH/build-tools-<n>" --target help | grep all_qmllint`で確認する。
   qmllint（Qt 5.15）:
   ```bash
   # Qt 5.15専用（Qt 6には -U が無い）。warningかerrorがあるとexit codeは非0、-U指定時はunqualifiedの検出もfailになる
   (cd "$SCRATCH/bug-<n>" && qmllint -U -I <qmltypesのdirectory> $(git ls-files '*.qml')) > "$EV/qmllint-<n>.log" 2>&1; echo "exit=$?" >> "$EV/qmllint-<n>.log"
   ```
   Qt 5.15の`-U`はunqualified accessを検出するが、型の解決はqmltypesで与えた範囲に限られる。C++で登録した型のqmltypesが無ければ、その型のproperty参照は検査されない。
   QML Profiler（接続待ちまでの確認）:
   ```bash
   QT_QPA_PLATFORM=offscreen timeout 30s "$SCRATCH/build-tools-<n>/<app>" -qmljsdebugger=port:3768,block > "$EV/qmlprofiler-wait-<n>.log" 2>&1
   echo "exit=$?" >> "$EV/qmlprofiler-wait-<n>.log"
   grep 'QML Debugger: Waiting for connection on port 3768' "$EV/qmlprofiler-wait-<n>.log"
   ```
   文言が出れば接続待ちに入っている（timeoutのexit 124は起動成功の意味ではない）。profileの取得は、Qt Creatorの「Analyze > QML Profiler (Attach to Waiting Application)」で人が接続するか、command lineの`qmlprofiler`を使う。`qmlprofiler`のoptionは`qmlprofiler --help`で対象versionを確認してから使う。trace fileは`$EV/`に保存する。
   heaptrackとperf: 対象環境の`heaptrack --help`と`perf record --help`でoptionを確かめてから、出力先を`$EV/`（例: heaptrackは`-o "$EV/heaptrack-<n>"`、perfは`-g -o "$EV/perf-<n>.data"`）にし、`timeout`付きで実行する。終了後に`pgrep -f <app>`が0件であることを確かめる。
   GammaRay:
   ```bash
   QT_QPA_PLATFORM=vnc:port=5901 timeout 60s gammaray "$SCRATCH/build-tools-<n>/<app>" > "$EV/gammaray-<n>.log" 2>&1; echo "exit=$?" >> "$EV/gammaray-<n>.log"
   ```
   hostの画面（xcb、wayland）は使わず、GammaRayとapplicationの画面はVNC viewerで`localhost:5901`へ接続して人が確認する（`QT_QPA_PLATFORM`はGammaRayのlauncherにも効く。GammaRayでのvnc動作は対象環境で確認する）。GammaRayはapplicationと同じQt version・同じABIでbuildされている必要がある。GammaRayの起動logの文言とObject treeの確認方法は対象環境で確認し、確認結果（screenshotのpath等）を`evidence.md`に書く。
   QML import解決:
   ```bash
   # 文言はQt 5.15とQt 6で違うが、どちらも "addLibraryImport" を含む（「根拠」節）
   QT_QPA_PLATFORM=offscreen QML_IMPORT_TRACE=1 timeout 30s "$SCRATCH/build-tools-<n>/<app>" > "$EV/import-trace-<n>.log" 2>&1
   grep -c 'addLibraryImport' "$EV/import-trace-<n>.log"
   ```
   0件ならQMLが読み込まれる前に終了したか、変数が効いていない。解決先pathの判定には使わず、原因を`evidence.md`に書く。
4. toolの種類ごとに効果を判定する。lint系は、`tool種別=lint`の各件について、tool出力に`known-bugs.csv`のfileとlineを含む行があればhit、無ければmissとする。
   ```bash
   # Qt 6: "Warning: <path>/<file>:<line>:<col>: ..."
   grep -n -F '<file>:<line>:' "$EV/qmllint-<n>.log"
   # Qt 5.15 -U: "... at <line>:<col>" でfile名を含まない。原因fileだけを対象に実行して照合する
   qmllint -U -I <qmltypesのdirectory> "$SCRATCH/bug-<n>/<file>" 2>&1 | grep -n -E " at <line>:[0-9]+"
   ```
   複数行にまたがる式でlineが数行ずれて出る場合は、許容した幅を`decision-log.md`に書く。`measurements.csv`へ`metric=known_bug_hit,unit=bool,run=<n>,condition=<tool名>`で記録する。
   profilerとinspectorは、出力にfile:lineが出ないか、対話的に辿るtoolなので、file:lineのgrepでは判定しない。`tool種別=profiler`または`inspector`の各件について、toolを使って原因箇所（QML Profilerのbinding・signal handlerのevent、heaptrackとperfのcall stack、GammaRayのobject・property）に到達するまでの時間を測り、`$EV/time-to-cause.csv`（列: `bug,tool,with_tool_min,without_tool_min,担当者,到達した箇所,根拠のscreenshotまたはtrace`）に書く。
   - 開始はtoolを起動した時刻、終了は原因箇所を`known-bugs.csv`の箇所と照合できた時刻とし、担当者が記録する。
   - `without_tool_min`は、issue trackerに記録された調査開始から原因特定までの時間か、原因を知らない別の人がtoolなし（log、`qDebug`、code reading）で同じ件を調べた時間とする。原因を知った人がtoolありを測ると短く出るので、同じ人に同じ件の両方を担当させない。
   - `measurements.csv`へ`metric=time_to_cause,unit=min,run=<n>,condition=<tool名>`と`condition=without_tool`で記録する。
5. lint系の誤検出を数える。hitに使ったwarning以外のwarningから、先頭30件（30件未満なら全件）を読み、欠陥でないものの件数を`metric=false_positive,unit=count,condition=<tool名>`、読んだ件数を`metric=reviewed_warnings,unit=count`で記録する。判断理由は1件1行で`$EV/false-positives.md`に書く。
6. CIへの追加時間を見積もる。導入候補をCIのlint jobへ入れる前提で、localの実行時間と既存jobの所要時間を比べる。
   ```bash
   set -o pipefail
   s=$EPOCHREALTIME; cmake --build "$SCRATCH/build-tools-<n>" --target all_qmllint > "$EV/all_qmllint-time.log" 2>&1; e=$EPOCHREALTIME
   LC_ALL=C awk -v s="$s" -v e="$e" 'BEGIN{printf "local_lint_seconds,%.2f\n", e-s}' | tee -a "$EV/ci-duration.txt"
   # GitHub Actionsの場合
   (cd "$SRC" && gh run list --workflow <lint workflow> --limit 20 --json databaseId,startedAt,updatedAt,conclusion) > "$EV/ci-runs.json"
   ```
   `ci-runs.json`のうち`conclusion`が`success`のrunについて`updatedAt - startedAt`の中央値を`metric=ci_duration,unit=s,stat=p50`で記録し、localの追加時間を`metric=ci_added_duration,unit=s`で記録する。GitHub以外のCIは、取得方法を対象環境で確認し、確認できなければuserからjob時間を受け取る。
7. 二重workflowがないか確認する。CIに既にlint jobがあれば、新しいtoolはその中に入れ、別のjobを増やさない。QMLのformatterは`qmlformat`の1つにする。
8. team向け手順を`$EV/howto.md`に書く。install手順、command、CIへの組み込み方（例: `all_qmllint` targetをlint jobへ追加）、既知の制約（Qt version、OS）を含める。
9. 設定file（`.qmllint.ini`、`.qmlformat.ini`、CI設定）をrepositoryへ追加する場合は、承認を得てから実行する。
10. 導入費用と、年間に削減できる時間の見込みを`$EV/cost-benefit.md`に表で書く。金額は人（user）が社内単価と見積もりで入れ、agentは時間と件数だけを書く。
    - 初期費用: 商用licenseが要るtoolの購入費（要／不要／未確定と見積もり依頼先）、導入作業（step 8と9の工数、人日）、教育（`howto.md`の学習時間×toolを使う人数）。評価licenseで試した場合は、その期間と、評価中の成果物を製品に使う条件を契約書で確認する（判断は人）。
    - 年間費用: licenseの更新費、CI資源（`ci_added_duration`×年間のlint job実行回数）、`howto.md`とCI設定の保守（Qt更新ごと）。
    - 年間に削減できる時間: lint系は、hitした割合×年間の同種不具合の件数×その種類の不具合の平均調査時間（issue trackerの記録）から、誤検出の確認時間（`false_positive`1件あたりの確認時間×年間の件数）を引く。profilerとinspectorは、（`without_tool_min`−`with_tool_min`の中央値）×年間の同種問題の件数。
    - 評価した件数が少ないので、削減時間は見込みであり、仮置きの値（件数、平均調査時間）と出典を表に書く。

## 判定基準
- pass（lint系）: 採用するtoolについて、既知不具合3件のうち2件以上が`known_bug_hit=1`で、`false_positive`が`reviewed_warnings`の半数以下。
- pass（profiler、inspector）: 採用するtoolについて、評価した件の過半数で`with_tool_min`が`without_tool_min`の1/2以下で、残りの件でも原因箇所に到達している（`time-to-cause.csv`の`到達した箇所`が`known-bugs.csv`と一致する）。
- pass: toolの出力（log、profile file、screenshot）が`evidence.md`から参照できる。
- fail（lint系）: 採用候補のtoolで`known_bug_hit=1`が1件以下、または`false_positive`が`reviewed_warnings`の半数を超えた。不採用として理由を`decision-log.md`に書く。
- fail（profiler、inspector）: toolありで原因箇所に到達できなかった件が過半数、または全件で`with_tool_min`が`without_tool_min`以上。不採用として理由を`decision-log.md`に書く。
- fail: toolが対象Qt versionで動かない（例: GammaRayがattachできない、qmllintがimportを解決できない）。代替toolか、Qt upgradeの要否を報告する。
- fail: `ci_added_duration`が`ci_duration`を超える（lint jobの所要時間が2倍を超える）。
- 未判定: lint系で、修正commitとfile:lineが分かる既知不具合が3件そろわない。profilerとinspectorで、`without_tool_min`を取れる既知の問題（issue trackerの記録があるか、原因を知らない別の人が担当できるもの）が2件そろわない。件数と理由を報告し、導入手順のみを成果物とする。
- 判定値（既知不具合3件中2件以上、誤検出が半数以下、読むwarningは先頭30件、CI時間が2倍以内、到達時間が1/2以下、評価件数2〜3件）は経験則による仮置きである。userと合意した値を`decision-log.md`に書く。
- 人が確認する3点:
  - lint系は`known-bugs.csv`の各行のfile:lineが`qmllint-<n>.log`の該当行（`grep -n -F`の結果）と一致し、profilerとinspectorは`time-to-cause.csv`の`到達した箇所`が`known-bugs.csv`と一致して、根拠のscreenshotかtraceが開ける。
  - （PMが確認できる点）`cost-benefit.md`の初期費用と年間費用の各行に、金額か「未確定（見積もり依頼先）」があり空欄が無い。年間削減時間の計算に使った件数と時間が、`known-bugs.csv`の件数、`time-to-cause.csv`、`measurements.csv`の値と一致する。
  - `ci-duration.txt`の`local_lint_seconds`と`ci-runs.json`から出した中央値が`measurements.csv`の値と一致する。

## 証拠
- `$EV`（`<evidence-root>/introduce-qt-tools/`）に保存する。
- `environment.yaml`: Qt version、tool名とversion、OS、IDE。
- `evidence.md`: 実行したcommand、各logとprofile file、screenshotへのpath。
- `known-bugs.csv`: 既知不具合と性能・構造の問題のcommit、file:line、tool種別。
- `time-to-cause.csv`: profilerとinspectorの到達時間（toolあり/なし）、担当者、到達した箇所。
- `qmllint-<n>.log`、`qmlprofiler-wait-<n>.log`、`gammaray-<n>.log`、`import-trace-<n>.log`、`heaptrack-<n>*`、`perf-<n>.data`: tool出力。
- `false-positives.md`: 誤検出の判断理由。
- `ci-duration.txt`、`ci-runs.json`: CI時間の取得結果。
- `measurements.csv`: `known_bug_hit`、`false_positive`、`reviewed_warnings`、`time_to_cause`、`ci_duration`、`ci_added_duration`。
- `decision-log.md`: 採用・不採用のtoolと理由、二重workflowの判断、file:lineの許容幅。
- `howto.md`: team向け手順。
- `cost-benefit.md`: 導入費用（初期、年間）と、年間に削減できる時間の見込み。
- 必須: `environment.yaml`、`evidence.md`、`known-bugs.csv`、`time-to-cause.csv`（profilerかinspectorを評価した場合）、`measurements.csv`、`decision-log.md`、`howto.md`、`cost-benefit.md`。

### 根拠（source位置）
- 検証状況: command実行済み（Qt 6.11.2のqmllintの出力形式とexit code、`qmlls`の有無を確認）。
- `qmlls`: qtdeclarativeの`tools/qmlls`はv6.3.0、v6.3.2、v6.4.3、v6.5.3、v6.8.3、v6.9.3、6.10.2にあり、v6.2.4には無い（v6.3.0とv6.2.4は`https://code.qt.io/cgit/qt/qtdeclarative.git/plain/tools/qmlls/CMakeLists.txt?h=<tag>`の取得結果、2026-10-12）。手元のQt 6.11.2の`/usr/lib64/qt6/bin`には無かった。
- qmllint（Qt 6）: v6.10.2 qtdeclarative/tools/qmllint/main.cppの`-I`のoption定義。判定に使う接頭辞`Warning:`: 6.10.2 qtdeclarative/src/qmlcompiler/qcoloroutput.cpp:248。Qt 6.11.2でunqualified accessのwarningが出てもexit 0、出力が`Warning: <path>/<file>:<line>:<col>:`の形であることを確認した。`all_qmllint` target: v6.10.2 qtdeclarative/src/qml/Qt6QmlMacros.cmake。
- qmllint（Qt 5.15）: v5.15.19 qtdeclarative/tools/qmllint/main.cppの`-U`/`--check-unqualified`、`-I`、`-i`のoption定義と、`-U`時にfailにしてexit codeを非0にする処理。判定に使う形式` at <line>:<col>`: 5.15.19 qtdeclarative/tools/qmllint/scopetree.cpp:166-175（接頭辞は:167）。
- 判定に使う文言`QML Debugger: Waiting for connection on port`: 5.15.19 qtdeclarative/src/plugins/qmltooling/qmldbg_tcp/qtcpserverconnection.cpp:161、6.10.2 同:125。
- 判定に使う`addLibraryImport`: 5.15.19 qtdeclarative/src/qml/qml/qqmlimport.cpp:1832（`QQmlImports(<url>)::addLibraryImport: <uri> <maj>.<min> as <prefix>`）、6.10.2 同:1196-1198（category `qt.qml.import`、`addLibraryImport: <url> <uri> version <v> as <prefix>`）。
- `gh run list --json`のfield `startedAt`、`updatedAt`、`conclusion`: gh 2.101.0。
- heaptrackの`-o`/`--output`: heaptrack 1.6.80の`heaptrack --help`。perfの`record -g -o`: perf 7.2。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: toolのinstallに承認が得られない。
- 中断: 対象applicationがDebug buildできず、Profiler・GammaRayを試せない。
- escalation: 商用toolのlicense判断が必要になった。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜12時間（worktreeごとのbuildと候補toolの実行を含む）、人の指示と確認 2〜4時間（誤検出の確認、社内単価と金額の記入）、承認待ちの暦日 1〜5日（tool installとrepositoryへの設定追加の承認）。候補toolの数と既知の不具合のworktree数に比例して延びる。

## 成果物
- `COMMON.md`の報告8項目。
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論: toolごとに採用／不採用／未判定と確度。採否は種類別の基準（lintはfile:lineのhit、profilerとinspectorは原因に着くまでの時間の比較）で判定したことを書く。
  2. この評価が証明しないこと: 評価した件数（2〜3件）の範囲外、評価していない不具合の種類。
  3. 本番との環境差: 評価したQt versionとOS、開発PCで評価した場合はtarget機器との差。
  4. 影響範囲: toolを使う作業と使わない作業、未対応のQt versionとOS、CI時間の増加。
  5. いつといくら: `cost-benefit.md`の初期費用と年間費用、年間に削減できる時間の見込み、商用licenseの要否。
  6. risk上位3: 例: 誤検出で作業が増える、CIが遅くなる、Qtの更新でtoolが動かなくなる。
  7. 決めてほしいこと: 採用するtool、商用licenseを購入するか、CIへ組み込むか。判断者の役割と期限。
  8. 体制と次の報告日: 導入担当、教育の日程、次の報告日（日付）。
- 導入費用と年間に削減できる時間の見込み（`cost-benefit.md`）。
- 導入手順（`howto.md`）。
- 適用task（toolを使う作業と使わない作業の区別）。
- 効果と制約（`measurements.csv`の要約、未対応のQt version/OS）。

## 次のPlaybook
- clazy/clang-tidy等のC++ static analysisを導入する場合は`quality/static-analysis.md`へ。`environment.yaml`を引き継ぐ。
- QML Profilerで性能問題が見つかった場合は`performance/qml-performance.md`へ。profile fileを引き継ぐ。
- Qt Design Studioを導入する場合は`design/qt-design-studio-workflow.md`へ。`environment.yaml`を引き継ぐ。
- workflow全体を見直す場合は`process/modernize-development-workflow.md`へ。`measurements.csv`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
