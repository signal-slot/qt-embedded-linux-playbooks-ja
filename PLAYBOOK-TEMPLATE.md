# Playbookの書式

すべてのPlaybookは、この書式に従います。Playbookを追加・改訂するときは、この書式を守ってください。

## 書式

```markdown
# <タイトル>

## 目的
1〜2文。何を判断・達成するか。

## 前提条件
- 実行に必要な環境、権限、tool。満たせない場合の代替手段。

## 入力
- userから受け取る情報。前のPlaybookから引き継ぐ証拠。

## 実行手順
1. 番号付きのstep。各stepに、実行するcommandの例と、確認する出力を書く。
2. 分岐がある場合は「〜なら〜へ」と書く。
3. Qt 5とQt 6で手順が異なる場合は両方書く。

## 判定基準
- pass: このPlaybookが完了したと言える条件。
- fail: 失敗と判定する条件。
- 未判定: pass/failを判定できない条件と、その場合の扱い。
- 人が確認する3点:
  - agentの報告を受け取ったuserが自分で開く証拠file（例: `measurements.csv`の列、`decision-log.md`の表、log行）と、その見方。
  - 2点目。
  - （PMが確認できる点）engineerでない人が確かめられる点（件数の一致、承認者と日時の記録、未検証の件数と担当、内訳の和と合計）。3点のうち少なくとも1点をこの形にする。

## 証拠
- `<evidence-root>/<playbook名>/` に保存するfileと内容。
- `COMMON.md`の共通file（environment.yaml、request.md、evidence.md、measurements.csv（作業時間metricを含む）、decision-log.md）のうち、このPlaybookで必須のもの。

### 根拠（source位置）
- 検証状況: <scenario実行済み | command実行済み | source照合済み | 未検証>（`COMMON-ORG.md`の「Playbookの検証状況」。実行した場合は日付と環境）。
- 本文で使ったlog文言、環境変数、内部symbolの所在を、関数名（またはfile名）とversion tagで書く。例: `QSGPlainTexture::commitTextureOperations`（6.10.2 qtdeclarative/src/quick/scenegraph/util/qsgplaintexture.cpp）。
- 行番号は、判定に使う文言（grepするlog文言、warning）の位置にだけ付ける。
- 手元で動かして確かめたことと、その環境と日付。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 作業を止めてuserへ報告する条件。
- escalation: 人間の専門家へ相談する条件。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 X、人の指示と確認 Y、承認待ちの暦日 Z。投稿を伴うPlaybookは4区分目「投稿後のreview対応の暦日」を足してよい。

## 成果物
- `COMMON.md`の「顧客向け要約」8行。このPlaybookでの各行の読み替えを1〜8の番号で書く。読み替えに書かない項目は`COMMON.md`の定義のまま残る。
- `COMMON.md`の「報告8項目」。判定を決めた証拠の抜粋（stackの3行、修正前後の数値）は添付の冒頭に載せ、fileのpathだけで済ませない。
- このPlaybook固有の項目。

## 次のPlaybook
- 移行条件 → `<分野>/<playbook>.md`。引き継ぐ証拠: file名。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
```

## 執筆ルール

- commandは実在するものだけを書く。flagや環境変数名を推測で書かない。
- 環境変数は名前と値の例を書く。例: `QT_LOGGING_RULES="qt.qpa.*=true"`。
- 判定基準は、出力やlogの具体的な文言、数値、fileの有無で書く。「正常に動く」のような判定不能な基準を書かない。
- 性能・memoryの測定は、測定方法、clock、試行回数、warm-up、分布（p50/p95/p99）を指定する。
- Qt 5.15、Qt 6.5〜6.9、Qt 6.10以降で名前、挙動、log文言が異なる項目は、それぞれ書く。例: `QSG_RENDER_LOOP`は全versionで有効、`QSG_RHI_BACKEND`はQt 6では常に有効でQt 5.15では`QSG_RHI=1`のときだけ有効、`QSG_INFO=1`のbackend生成logは、Qt 5.15の既定（OpenGL直接）では`GL_RENDERER:`、Qt 5.15で`QSG_RHI=1`のときとQt 6.0〜6.4は`Using QRhi with backend`、Qt 6.5以降は`Creating QRhi with backend`。
- 判定に使うlog文言、環境変数、logging categoryは、対象versionのsourceを`grep`して確認したものだけを書く。
- 確認したsource位置は本文やcommand blockに書かず、「証拠」節の末尾の「### 根拠（source位置）」の小見出しにまとめる。小見出しの最初の項目は「検証状況: <区分>」で、区分は`COMMON-ORG.md`の「Playbookの検証状況」の4つから選び、`INDEX.md`の同じPlaybookの行にも付ける。小見出しの名前は変えず、URLの参照日は小見出しの下に書く。source位置を使わないPlaybookは「該当なし」と書く。本文には文言だけを残す。根拠は関数名とversion tagを主にし、行番号はpatch releaseごとにずれるので、判定に使う文言の位置だけに付ける。agentは、関数名とtagで見つからない場合にだけ行番号を再照合する。
- 判定基準の末尾に「人が確認する3点」を置き、小項目は「-」で3つ、PM向けの1点の先頭に「（PMが確認できる点）」と書く（`COMMON.md`の「人が確認する点」）。本文に`COMMON.md`への参照は書かない。判定に使う数値には、出典か「経験則による仮置き。userと合意して`decision-log.md`に書く」を付ける。
- 用語は`GLOSSARY.md`を参照し、本文で定義を繰り返さない。開発PCでの起動規則、`pipefail`、`SCRATCH`の既定、Qt toolのPATHのように`COMMON.md`にある規則は、「開発PCでの起動は`COMMON.md`の規則に従う」のような1行にする。`COMMON.md`の節を指すときは「`COMMON.md`の「節名」」と書く。
- 「次のPlaybook」は「移行条件 → `path`。引き継ぐ証拠: …」の形を基本にする。Qt本体のbugへ送る行は`debugging/investigate-qt-framework-bug.md`の入口条件1〜5を参照し、version条件を独自に書かない。
- command blockはそれぞれ単独で実行できるように、先頭で`EV`等の変数を定義し直す。
- log文言は分類の補助に限り、pass条件の一次指標はpublic API（`QQuickWindow::frameSwapped`、`QQuickWindow::afterAnimating`、`QGuiApplication::platformName()`、`QQuickWindow::graphicsApi()`、Qt 6.6以降の`QQuickGraphicsConfiguration::setTimestamps()`と`QRhiCommandBuffer::lastCompletedGpuTime()`、`QQuickRenderControl`）とdocumentedな手段（QML Profilerのtrace）に置く。
- `QSG_RENDER_TIMING`、`QSG_RENDERER_DEBUG`、`qt.scenegraph.*`、`qt.qml.gc.*`の文言と内部switch（例: `QSG_TRANSIENT_IMAGES`）はpatch releaseでも予告なく変わるので、複数versionで一致していても判定基準やproduction設定の根拠にしない。
- log行の0件は、passにも「対象なし」にもせず、version差の可能性を含む「未判定」として扱う。fileや対象の検索の0件は`COMMON.md`の「基本原則」に従い、対象が存在することを先に確かめてから「対象なし」と「未判定」を区別する。
- GUI applicationの起動には`timeout`と、起動完了を示すlog文言の確認を付ける。
- commandの出力先は`$EV`配下の絶対pathにする。`cd`の結果に依存するpathを書かない。
- severityは`COMMON.md`の尺度を使い、指摘は`findings.md`の列に従う。
- 「可能なら」「必要に応じて」を使う場合は、省略してよい条件を書く。
- 「成果物」はFormal（`COMMON.md`の「作業の深さ」）の全量で書き、QuickとStandardでの省略をPlaybookごとに書かない。
- 成果物名は`COMMON.md`の用語に合わせる。原因は「Confirmed root cause / Strong hypothesis / Ruled-out causes / Unknowns / Confidence」の5分類、測定値は`measurements.csv`、判断は`decision-log.md`。
- 箇条書きの項目は1文にする。実行手順のstepは複数文でよいが、1 stepに1つの目的だけを持たせる。空句（「適切に」「しっかり」「柔軟に」）を使わない。
