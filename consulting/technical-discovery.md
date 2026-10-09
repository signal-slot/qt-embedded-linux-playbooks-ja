# Qt案件の技術調査を行う

## 目的
曖昧な依頼を、repository・target・制約の証拠に基づく要件一覧、unknown一覧、risk一覧、次のstepに変換し、判断を`decision-log.md`に残す。

## 前提条件
- 対象repositoryのsourceとgit履歴を読める。読めない場合は、依頼文とuserへの質問だけで行い、repositoryで確かめる項目の確認状態を「未確認」とする。
- 受注前でrepositoryが無い案件（新しいboardでの新規開発）では、step 2〜4のrepositoryの棚卸しを「対象なし（受注前）」とし、代わりに入力の受注前の資料で確かめられる項目を出典付きで「確認済」にする。全項目を「未確認」にしない。
- 対象のtarget環境（OS、Qt version、hardware）の情報をuserから得られる。
- 小実験を行う場合、userと上限（時間またはstep数）を合意している。
- 受注前の連鎖（technical-discovery → `embedded/bring-up-new-board.md`のStage 8まで → `consulting/feasibility-poc.md` → `consulting/estimate-qt-work.md`）では、4本の時間上限を`START-HERE.md`の配分（営業日10日なら2日・2日・3日・3日）で決め、`decision-log.md`に書く。
- 対象repositoryは変更しない。configureは自分が作る`build-technical-discovery`で行い、実験はscratch directoryで行う。
- 顧客の仕様書、画面一覧、BSP資料をagentに読ませてよいかの確認記録（`COMMON.md`の「禁止」「承認が必要な操作」。確認した人の役割と日付）が`decision-log.md`にある。無い場合は、人が非機密に要約した入力（顧客名、製品のcodename、未発表hardwareの名前を一般化したもの）だけを渡し、原資料を読ませない。確認にかかる暦日を提案の計画に入れる。

## 入力
- userからの依頼文、既存のdocumentation、既知の問題一覧。
- 対象repositoryのpath、Qt prefix（`QT_PREFIX`）、target hardware、release process。
- 製品の制約（memory、起動時間、認証、license、supportするplatform）。
- 既に存在する`decision-log.md`があれば受け取り、追記する。
- 受注前の案件では、顧客の仕様書と画面一覧、BSP vendorが検証したQt versionとそのQPA（vendorのrelease note、BSPの資料）、GPU driverのknown issues（vendorの資料、errata）、評価boardの有無と本番boardとの差（SoC、GPU、memory、display）。資料が無い項目は「未確認」とし、vendorへの問い合わせを`unknowns.md`に入れる。

## 実行手順
1. 依頼文を要件に分解し、`requirements.md`の表を作る。
   列は、ID、要件の文、種別（明示／推定）、出典（依頼文の箇所、user回答、document）、確認状態（確認済／未確認／矛盾）とする。
   依頼文に書かれていないがagentが補った内容は、すべて「推定」とする。
2. 変数を定義し、環境を記録する。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/technical-discovery"; mkdir -p "$EV"
   SRC="${SRC:?}"                             # 対象repositoryの絶対path
   BUILD="${SCRATCH:?}/build-technical-discovery"   # SCRATCHの既定はCOMMON.md
   export PATH="${QT_PREFIX:?}/bin:$PATH"
   git -C "$SRC" log -1 --format='%H %ci' > "$EV/head.txt"
   QMAKE="$QT_PREFIX/bin/qmake"; test -x "$QMAKE" || QMAKE=qmake6   # COMMON.mdのPATH規則
   "$QMAKE" -query QT_VERSION QT_INSTALL_PREFIX >> "$EV/head.txt" || echo "未判定: qmakeが無い" >> "$EV/head.txt"
   ls "$SRC"/CMakeLists.txt "$SRC"/*.pro 2>/dev/null > "$EV/build-system.txt"
   ```
   Qtをsource buildしている場合はそのcommit hashも`environment.yaml`に書く。
3. repositoryを棚卸しする。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/technical-discovery"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-technical-discovery"
   git -C "$SRC" ls-files -z -- '*.cpp' '*.h' '*.hpp' '*.qml' '*.js' | sed -z "s|^|$SRC/|" | xargs -0 -r cat | wc -l > "$EV/total-lines.txt"
   grep -rhoE 'Qt[56]?::[A-Za-z0-9]+' --include='CMakeLists.txt' --include='*.cmake' "$SRC" | sort | uniq -c | sort -rn > "$EV/qt-modules-cmake.txt"
   grep -rhE '^\s*QT\s*\+?=' --include='*.pro' --include='*.pri' "$SRC" | sort | uniq -c | sort -rn > "$EV/qt-modules-qmake.txt"     # qmake
   git -C "$SRC" log --since='1 year ago' --format= --name-only | sort | uniq -c | sort -rn | head -20 > "$EV/hotspot-commits.txt"
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_PREFIX_PATH="${QT_PREFIX:?}" > "$EV/configure.log" 2>&1; echo "exit=$?" > "$EV/configure.exit"
   ctest --test-dir "$BUILD" -N > "$EV/ctest-list.txt" 2>&1; tail -1 "$EV/ctest-list.txt"     # buildは不要。--test-dirはCMake 3.20以降
   ls -d "$SRC"/.gitlab-ci.yml "$SRC"/.github/workflows "$SRC"/Jenkinsfile 2>/dev/null > "$EV/ci.txt"
   ```
   規模、使用Qt module、変更頻度上位file、test数、CIの有無を`inventory.md`に書く。
   `qt-modules-cmake.txt`と`qt-modules-qmake.txt`が両方0行の場合は、Qt moduleを別の変数やfileで指定している可能性があるので、build設定を読むまでmodule一覧を「未確認」とする。
   configureできない場合はtest数を「未確認」とし、`ctest-list.txt`の`Total Tests: 0`と区別する。
   Qt 5.15とQt 6が同じ環境に両方ある場合は、`cmake`が選ぶQtを`-DCMAKE_PREFIX_PATH`で固定し、固定した値を`environment.yaml`に書く。
4. 製品制約とrelease processを確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/technical-discovery"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-technical-discovery"
   git -C "$SRC" tag --sort=-creatordate | head -5 > "$EV/tags.txt"
   find "$SRC" -name '*.bb' -o -name '*.bbappend' > "$EV/yocto-recipes.txt"      # Yocto recipeの有無
   grep -rnEi 'TODO|FIXME|HACK|workaround' --include='*.cpp' --include='*.h' --include='*.qml' "$SRC" | wc -l > "$EV/todo-count.txt"
   ```
   tagの間隔からrelease周期を推定し、「推定」として書く。
   既知の問題はuserから受け取ったissue一覧を`evidence.md`に番号で記録する。
   次の3点をuserに確認し、`requirements.md`に出典付きで書く。確認できない場合は「未確認」とし、推定で埋めない。
   - 製品の寿命: 出荷開始と出荷終了（または保守終了）の予定年。Qt versionのsupport終了日とstep 7で比べる。
   - 規制の有無と区分: 医療機器（IEC 62304のsoftware safety class）、車載（ISO 26262のASIL、UNECE R155/R156）、産業機器（IEC 61508のSIL）、無線・セキュリティ（EU Cyber Resilience Act）等のどれが適用されるか。適用される場合は、Qtをthird-party software（SOUP/OTS）として扱う文書と、version変更時の再評価・再試験の範囲を誰が決めるかを書く。区分の判断はagentがせず、userの品質・規制の担当者の回答を記録する。
   - 顧客が要求するprocess評価（Automotive SPICE等）の有無と対象level。要求がある場合は、agentの作業を開発processにどう位置づけるかを安全担当者と品質保証責任者が決める（`COMMON.md`の「人間の専門家へ相談すべき条件」）。決まるまでagentの作業は調査と提案に限ると`risks.md`に書く。有無の判断はagentがせず、顧客と品質保証責任者の回答を記録する。
5. unknownを洗い出し、`unknowns.md`の表を作る。
   列は、ID、unknown、影響する判断（工数／実現性／性能／安全／license／platform support）、解消手段（code inspection／小実験／documentation・source調査／測定）、見込み時間、状態とする。
6. unknownを解消する。
   - code inspection: 該当箇所をgrepし、file:lineを`evidence.md`に書く。
   - documentation・source調査: 対象Qt versionのdocumentationかQt sourceを参照し、URL、commit hash、参照日時を`evidence.md`に書く。blogやforumは手がかりにのみ使う。
   - 小実験: userと合意した上限内で、scratch directoryに最小codeを書いて確認する。上限に達したら結果が出ていなくても止める。GUIを起動する場合は`QT_QPA_PLATFORM=offscreen`、描画を見る場合は`QT_QPA_PLATFORM=vnc:port=5901`を付け、hostの画面を使わない。
     ```bash
     set -o pipefail; EV="${EVIDENCE_ROOT:?}/technical-discovery"; SRC="${SRC:?}"; BUILD="${SCRATCH:?}/build-technical-discovery"
     git clone "$SRC" "${SCRATCH:?}/discovery-<unknown ID>"
     ```
   - 測定: 条件、試行回数、分布を決めて`measurements.csv`に書く。
   解消できたunknownは状態を「解消」にし、根拠を`evidence.md`へのpathで示す。
7. licenseとplatform supportに関わる項目を確認する。
   step 3のmodule一覧の各moduleについて、LGPLで使えるか、GPL/商用だけかを、対象versionのQt sourceで判定する。module名の固定一覧では判定しない。
   GPL-onlyの分類の方法（directoryとfileのSPDXで数える。同じmoduleの中でもdirectoryでlicenseが違う）の正本は`consulting/license-technical-facts.md`の手順2である。このPlaybookではその手順をstep 3のmodule一覧に当て、GPL/商用のみの候補と使用箇所を`evidence.md`に記録し、license判断は人へ回す。
   商用licenseのsource treeでは、file headerが商用licenseだけを示す場合がある。その場合は同じversionのOSS source treeで判定し、どちらのtreeを見たかを`evidence.md`に書く。
   Qt sourceが手元に無い場合は、対象versionのdoc.qt.ioの各module pageの「Licenses」節（例: https://doc.qt.io/qt-6/qtcharts-index.html ）の記述で一次判定し、「documentationによる一次判定」として出典URLと参照日時を`evidence.md`に書く。sourceでの確認は、Qt installerやdistroのsource package、Yoctoの`bitbake -c unpack`で得たtree（いずれもdownloadは承認対象）があるときに行う。どちらも無い場合はlicense区分を「未確認」とし、推測で埋めない。
   法務へ渡す技術的事実（moduleごとのSPDX、link形態、Qt本体の改変、機器上でQt libraryを差し替えられるか）の一覧は、`consulting/license-technical-facts.md`で作る。
   Qt versionの移行や継続が論点の場合は、現行と移行先の候補ごとに次を`risks.md`の根拠として`evidence.md`に記録する。出典を確認できない項目は「未確認」と書き、断定しない。
   - 標準supportの終了日（Qt公式の出典のURLと参照日時）と、step 4で確認した製品の寿命との比較。候補versionごとの表を`$EV/support-vs-lifetime.md`に書く（`consulting/estimate-qt-work.md`がこのfile名で引き継ぐ）。製品寿命がsupport終了日を越える場合は、Extended Support等の別契約、次のLTSへの再移行、自社での保守のどれを前提にするかを未決定事項にする。表には候補に加えて少なくともQt 5.15（subscription保有者の標準supportは2025-05-26に終了）、Qt 6.5（2026-04-03に終了、以降はESMの対象）、Qt 6.8（商用LTSの保守は5年で2029年10月まで）の行を置く（`GLOSSARY.md`の「LTS」と「Support Center」）。終了日は値を写さず、実行時にmaintenance periods page（https://www.qt.io/development/qt-framework/maintenance-periods ）で取り直し、参照日を書く。
   - OSS版LTSの保守の実態: OSS版のpatch releaseは次のminor release（約6か月後）までで、strictとvery strictの期間の修正は商用releaseにだけ入る（QUIP 16）。OSS版には、商用releaseの12か月後にdelayed patchとして公開される（The Qt Companyのmaintenance periods page）。公開tagの名前は`-lts-lgpl`である（`git ls-remote`で確認）。出典はどちらも`GLOSSARY.md`の「LTS」にある。候補versionのqtbaseで`git ls-remote --tags https://code.qt.io/qt/qtbase.git 'v<major>.<minor>*'`を実行し、通常tagの最後（例: `v6.8.3`）と`-lts-lgpl` tagの一覧を記録する。公開間隔が要る場合は、各tagを`git fetch --depth 1 origin tag <tag>`で取り（downloadにあたるので承認を得る）、`git log -1 --format=%ci <tag>`の日付を並べる。
   - 現行と移行先のlicense条件の差: moduleごとのlicense表記をstep 7の上の方法で、現行versionと移行先versionの両方について取る。例えば、Qt 5.6のqtbaseはLGPLv2.1とLGPLv3の両方を選べる（`LICENSE.LGPLv21`、file headerの`$QT_BEGIN_LICENSE:LGPL21$`）が、Qt 6のqtbaseはLGPL-3.0-onlyである。LGPLv2.1で出荷していた製品がLGPLv3へ移ると、Installation Information（`GLOSSARY.md`）の要求が新たに生じうるので、差を`risks.md`に書き、判断は法務へ回す。
   target platformが対象Qt versionのsupported platformに含まれるかを、対象versionのdocumentationで確認し、URLと参照日時を記録する。
8. 技術riskを`risks.md`に書く。
   列は、risk、発生条件、影響、根拠（evidenceへのpath）、軽減策、残るunknownのIDとする。
9. 選択肢を提示する。
   選択肢を書くのは、2つ以上の案に意味のあるtrade-off（工数、性能、license、移行risk）がある場合に限る。
   各案に、前提、利点、欠点、確定に必要な実験、工数の桁（数人日／数人週／数人月）、外部費用の有無（商用license、Extended Support、機材、外注。要／不要／未確定）、顧客に見える違い（画面、性能、出荷時期、再試験の範囲）、推奨と理由を書く。工数の桁は詳細な見積もりではなく、詳細は`consulting/estimate-qt-work.md`で出すと書く。推奨は技術的な理由に限り、採否はuserとPMが決める。
   採用案、根拠、却下した案とその理由、未決定事項を`decision-log.md`に書く。
10. 次のstepを決める。
    各次stepに、対応するPlaybookのpath、着手条件、引き継ぐ証拠を書く。
    順番は、原因究明、変更、検証の順になるように決め、`decision-log.md`に書く。

## 判定基準
- pass: `requirements.md`の全行に種別と確認状態があり、`unknowns.md`の全行に影響と解消手段があり、`decision-log.md`に判断、根拠、却下した選択肢、未決定事項の4区分が書かれ、次のstepに実在するPlaybookのpathが付いている。
- fail: 依頼文を要件に分解できない、またはrepositoryもuserからの情報も得られず、全要件が「未確認」のまま残る。
- 未判定: unknownのうち、target環境がなく解消できないものが残る場合は、その項目を「未決定事項」として`decision-log.md`に書き、残りで判定する。
- 人が確認する3点:
  - （PMが確認できる点）`requirements.md`の「推定」と「未確認」の行数を数え、`unknowns.md`の未解消行に担当と見込み時間が空欄なく書かれているか。選択肢の各案に工数の桁と外部費用の要／不要／未確定が書かれているか。依頼文に無い要件（「推定」の行）をagentが足していないかも読む。
  - `unknowns.md`で「解消」とされた行の根拠pathを2〜3件開き、documentationのURLやfile:lineが実在するかを見る。
  - license区分が「documentationによる一次判定」か「sourceで確認」か「未確認」かを`evidence.md`で見る。license判断そのものは人が行う。

## 証拠
- `<evidence-root>/technical-discovery/requirements.md`: 要件一覧。
- `<evidence-root>/technical-discovery/inventory.md`: repository棚卸し。
- `<evidence-root>/technical-discovery/unknowns.md`、`risks.md`。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。`measurements.csv`は測定を行った場合。

### 根拠（source位置）
- 検証状況: source照合済み（2026-10-14のqtbaseのls-remote）。
- SPDX表記の例: 6.10.2 qtbase/srcはLGPL-3.0-onlyを含み、qtcharts/srcは"LicenseRef-Qt-Commercial OR GPL-3.0-only"だけである。Qt 5.15.19 qtbaseにはLICENSE.LGPL3があり、qtchartsにはLICENSE.GPL3だけがある。
- Qt 5.6のlicense: qtbaseの`v5.6.3` tagのtopに`LICENSE.LGPLv21`、`LICENSE.LGPLv3`、`LICENSE.GPLv3`があり、src/corelib/kernel/qobject.cppのheaderは`$QT_BEGIN_LICENSE:LGPL21$`（「version 2.1 or version 3」）である（`git clone --depth 1 --branch v5.6.3 https://code.qt.io/qt/qtbase.git`で確認、2026-10-14）。
- OSS版LTSのtag: `git ls-remote --tags https://code.qt.io/qt/qtbase.git`で、6.5系は`v6.5.3`の次が`v6.5.4-lts-lgpl`〜`v6.5.10-lts-lgpl`、6.8系は`v6.8.3`の次が`v6.8.4-lts-lgpl`であった（2026-10-14）。
- module pageの「Licenses」節: 6.10.2 qtcharts/src/charts/doc/src/index.qdoc:69（page名 qtcharts-index.html は同:6）。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 小実験が合意した上限に達した。要件の矛盾がuserの回答なしに解消できない。対象環境にアクセスできない。
- escalation: 複数のarchitecture案に大きなtrade-offがあり製品方針なしに選べない。license解釈が必要。security脆弱性の可能性がある場合は非公開でuserへ報告する。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 半日〜1日、人の指示と確認 1〜2人日（質問への回答、要件の確認）、承認待ちの暦日 数日〜2週間（顧客資料の確認、vendorへの問い合わせ、規制区分とprocess評価の回答）。受注前の連鎖では前提条件の配分に収める。

## 成果物
- `COMMON.md`の「顧客向け要約」8行。このPlaybookでの読み替えは次のとおり。
  1. 結論: 依頼が技術的に進められるか（できる／できない／条件付き）と、確度を下げているunknownの数。
  2. 「この調査が証明しないこと」（targetでの性能、未入手のvendor資料、PoCで確かめる項目）。
  3. 調査した環境と本番の環境の差（評価boardか本番boardか、Qt version、受注前でrepositoryが無いか）。
  4. 影響範囲: 製品寿命とsupport終了日の比較、規制区分とprocess評価の要求の確認状態、license上の懸念と確認の段階（sourceで確認済／documentationによる一次判定／未確認）。
  5. 次の段階（見積もり、PoC）に要る工数の桁と暦日、外部費用の要／不要／未確定。
  6. risk上位3つ（`risks.md`から、顧客に起きることを平易に）。
  7. 決めてほしいこと: 選択肢（step 9の工数の桁、外部費用、顧客に見える違い）、推奨と理由、判断者、期限。
  8. 担当、vendorと顧客への問い合わせと回答期限（契約上の応答期限が無ければ「未確定」）、次の報告日。
- `COMMON.md`の報告8項目。
- 現状整理（`inventory.md`）。
- 確認済み制約と推定した前提（`requirements.md`）。
- 未解決事項（`unknowns.md`の未解消行）。
- 技術risk（`risks.md`）。
- 選択肢の比較（step 9。工数の桁、外部費用、顧客に見える違い、推奨と理由）。
- 次の検証または実装step。Playbookのpath付き。
- `decision-log.md`。判断、根拠、却下した選択肢、未決定事項。

## 次のPlaybook
- 工数が必要な場合は`consulting/estimate-qt-work.md`へ移る。`requirements.md`、`unknowns.md`、`decision-log.md`を引き継ぐ。
- 実現性が主なunknownの場合は`consulting/feasibility-poc.md`へ移る。`unknowns.md`の該当行と閾値案を引き継ぐ。
- 受注前で新しいboardが論点の場合は、`embedded/bring-up-new-board.md`で評価boardを確かめてから`consulting/feasibility-poc.md`へ移る（`START-HERE.md`の受注前の行）。bring-upはStage 8（最小Qt Quick）で止める。BSP vendorの検証済みQt versionとGPU driverのknown issuesの確認結果を引き継ぐ。
- 既存architectureのriskが主な論点の場合は`architecture/review-qt-architecture.md`へ移る。`inventory.md`と`risks.md`を引き継ぐ。
- Qt 5からQt 6への移行が依頼の中心の場合は`migration/qt5-to-qt6.md`へ移る。`inventory.md`のmodule一覧を引き継ぐ。
- 既知のbug調査が依頼の中心の場合は、症状に応じて`debugging/`のPlaybookへ移る。issue番号と再現条件を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
