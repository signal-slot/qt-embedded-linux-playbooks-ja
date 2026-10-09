# AI支援でvisual regression testを作る

## 目的
capture条件を固定したbaselineを作り、意味のあるUI regressionと無害なrendering差を区別できるvisual regression testを作る。このPlaybookの実行者はcoding agentであり、AI固有の安全策は判定基準の「AI生成testに共通の条件」にある。

## 前提条件
- 対象applicationを`QT_QPA_PLATFORM=offscreen`で起動し、`QWidget::grab()`または`QQuickWindow::grabWindow()`で画像を取れる。
- 画像比較に`compare`（ImageMagick）またはQtの`QImage`比較をtest内で実装できる。
- baseline画像とthresholdの決定権はuserにある。agentはbaseline候補と差分を提示し、thresholdを緩めない。
- testとbaselineの追加は対象repositoryの変更なので、userの依頼範囲内で行い、commitは承認を得る。baselineの置き場所（repository内かartifact storeか）はuserが決める。
- product sourceを壊す実験（seeded defect）は、対象working treeでは行わず、`$SCRATCH`配下の`git worktree`で行う。手順は`testing/create-test-strategy.md`の実行手順8に従う。用語（test oracle、seeded defect、quarantine、software adaptation）は`GLOSSARY.md`のとおり。
- 開発PCでの起動は`COMMON.md`の規則に従う。target限定になるのは、effectを含むstateのGPU経路baseline（手順2、手順5）だけである。targetへのdeployと実行は`COMMON.md`の承認が必要な操作で、承認が無ければ該当stateは未判定にする。

## 入力
- userから: 対象画面とstate、pixel差分率やSSIMのthreshold、baseline用のplatform（OS、Qt version、font、DPI）、design fileの場所、baselineとthresholdを承認する人。
- 前のPlaybookから: `testing/ai-generated-gui-tests.md`の`workflows.md`と固定した環境変数、`design/figma-to-qml.md`の対応表（あれば）、`environment.yaml`。

## 実行手順
1. 変数を初期化し、capture条件を固定して`$EV/capture-conditions.md`へ書く。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/ai-visual-regression-tests"; mkdir -p "$EV" "$EV/results" "$EV/baseline"
   SRC="$(git rev-parse --show-toplevel)"; BUILD="${SCRATCH:?}/build-vr"
   git -C "$SRC" status --short > "$EV/status-start.txt"
   export QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software QT_ENABLE_HIGHDPI_SCALING=0 QT_SCALE_FACTOR=1
   export LANG=C.UTF-8 TZ=UTC
   { fc-match sans-serif; fc-match monospace; magick -version | head -1; } | tee "$EV/fonts-and-im.txt"
   ```
   font fallbackを固定するため、applicationが`QFontDatabase::addApplicationFont`でbundle fontを読むか、`FONTCONFIG_FILE`でtest用のfontconfigを指すようにする。`fc-match`の出力がbaseline作成時と同じであることをtestの先頭で確認する。Qt Quick Controlsのstyleは、Qt 6では`QT_QUICK_CONTROLS_STYLE=Basic`、Qt 5.15では`QT_QUICK_CONTROLS_STYLE=Default`で固定する。scene graph backendは`QT_QUICK_BACKEND=software`（RHIを使わないsoftware adaptation）で統一し、RHI backend（`QSG_RHI_BACKEND`）での比較は別baselineとして扱う。software adaptationは`ShaderEffect`、`MultiEffect`、`layer.effect`、particle、`View3D`をwarningも出さずに描かないので、これらを含むstateはsoftwareのbaselineでは空白のまま安定し、effect部分のregressionを検出できない（`GLOSSARY.md`のsoftware adaptation）。
2. 対象stateを選び、`$EV/states.md`へ書く。各stateに、到達手順（`workflows.md`の操作列）、window size、captureのtiming（animation完了の観測方法）、caretとcursorの固定方法、maskする矩形（時刻、乱数、progressなど毎回変わる領域）を書く。caretの点滅は、Widgetsでは`QApplication::setCursorFlashTime(0)`で止め、Qt Quickでは`TextInput`/`TextEdit`の`cursorVisible`を`false`にする。mouse cursorは`grab()`の画像に含まれないので固定は不要である。
   `states.md`には`effect`列（`yes`/`no`）と`backend`列（`software`/`gpu`/`対象外`）を置く。各stateで表示されるQML fileを次のgrepで調べ、1件以上なら`effect=yes`とする。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/ai-visual-regression-tests"; SRC="$(git rev-parse --show-toplevel)"
   grep -rnE 'ShaderEffect|MultiEffect|layer\.effect|ParticleSystem|View3D|GraphicalEffects' --include='*.qml' "$SRC" | tee "$EV/effect-usage.txt" | wc -l
   ```
   0件は、QML fileの場所の指定誤り（`--include`、`$SRC`）が無いことを確かめてから`effect=no`とする。`effect=yes`のstateは、softwareでは`backend=対象外`とするか、effectの描画範囲をmask矩形に加えて残りの領域だけをsoftwareで比較する。effect部分はGPU経路の別baseline（`backend=gpu`、`$EV/baseline-gpu/`）で比較する。GPU経路のbaselineは、targetのQPA（eglfs、wayland）で`QT_QUICK_BACKEND`を設定せずに取ったものだけをsuiteに入れる。開発PCの`vncgl`はupstreamのQtに無いQPAなので、effectが描かれることの事前確認にだけ使い、baselineにもbug reportの再現環境にもしない（`COMMON.md`）。
3. 期待値の出典を`$EV/oracle.md`へ書く。列、「要確認」、重複checkの扱いは`testing/create-test-strategy.md`の実行手順8dに従い、種別固有の列は`state,backend,baseline file,threshold`とする。出典はdesign file、画面仕様、userが承認した現行の見た目のいずれかとする。「現行の見た目」をbaselineにする場合、userが各画像を承認するまでsuiteへ入れない。重複は既存のvisual testで同じstate・同じbackendのものがあるかで判断する。
4. capture codeを書く。test内で`QVERIFY(QTest::qWaitForWindowExposed(...));`の後、animationの`running`が`false`になるのを`QTRY_COMPARE`で待ち、`QQuickWindow::grabWindow()`または`QWidget::grab()`の結果を`QImage::save()`でPNGに保存する。保存先は環境変数`TEST_ARTIFACT_DIR`で受け取る。mask矩形は`QPainter::fillRect`で塗る。captureごとに`QImage::size()`と`devicePixelRatio()`をlogへ出す。生成元のheaderと各関数の`oracle.md`行idは`testing/create-test-strategy.md`の実行手順8dに従い（`<playbook名>`は`ai-visual-regression-tests`）、承認前の関数は先頭に`QSKIP("pending baseline approval");`を入れる。`CMakeLists.txt`で`set_tests_properties(tst_visual PROPERTIES LABELS "visual;ai-generated")`を付け、test executableと`add_test`が無い場合は`testing/ai-generated-unit-tests.md`の手順6の雛形（`qt_add_executable`と`Qt6::Test`、Qt 5は`add_executable`と`Qt5::Test`）で作り、`set_tests_properties`はその後に置く。`ENVIRONMENT`に`QTEST_FUNCTION_TIMEOUT`（QtTestの関数1つあたりのwatchdog、ms。`quality/test-automation-framework.md`の実行手順3）をctestの`TIMEOUT`より短く設定する。`ctest --test-dir "$BUILD" -N -L visual | grep 'Total Tests:'`が1以上であることを確認する。`backend=gpu`のstateは別のtest（例: `tst_visual_gpu`、label `visual-gpu`）にし、`ENVIRONMENT`に`QT_QUICK_BACKEND`を入れない。
5. baselineを同一条件で3回取り、互いに差分が無いことを確認する（3回は経験則による仮置き。userと合意して`decision-log.md`に書く）。
   ```bash
   set -o pipefail
   cmake -S "$SRC" -B "$BUILD" -DCMAKE_BUILD_TYPE=Debug && cmake --build "$BUILD" -j"$(nproc)" 2>&1 | tee "$EV/build.log"
   for r in 1 2 3; do mkdir -p "$EV/baseline/run$r"; timeout 300s env TEST_ARTIFACT_DIR="$EV/baseline/run$r" "$BUILD/tests/tst_visual" -o -,txt > "$EV/baseline/run$r.log" 2>&1; done
   for r in 2 3; do compare -metric AE "$EV/baseline/run1/main.png" "$EV/baseline/run$r/main.png" null: 2>> "$EV/baseline/stability.txt"; echo " run1-run$r exit=$?" >> "$EV/baseline/stability.txt"; done
   cat "$EV/baseline/stability.txt"
   # ImageMagick 7.1.2-32で確認: -metric AEは「差分画素数 (比率)」をstderrへ出し、差が無ければ"0 (0)"でexit 0、差があればexit 1
   ```
   値が`0 (0)`でないstateは、capture条件が固定できていないので手順1と2へ戻る。0になったら採用候補として提示する。`backend=gpu`のstateは、target上で同じ3回取得を行い、`$EV/baseline-gpu/stability.txt`へ同じ形式で書く（target上の`$EV`はhostへ持ち帰る。`COMMON-QT.md`の「target上の道具」）。
6. 比較を実装する。pixel差分率は`compare -metric AE -fuzz <N>%`の括弧内の正規化値で、構造の差は`compare -metric SSIM`で出し、両方を`measurements.csv`へ記録する。ImageMagickの`SSIM`の出力の向きはversionで違いうるので、使うversionで同一画像と1画素違いの画像を比較し、どちらの向き（類似度か非類似度か）かを確かめて、IM versionとともに`oracle.md`へ書く（7.1.2-32では同一画像が`0 (0)`、1画素違いの100x100画像が`201.279 (0.00307132)`で、非類似度を出した）。test内で実装する場合は、`QImage`同士をpixel走査して差分数を数え、差分画像を`TEST_ARTIFACT_DIR`配下の`diff-<state>.png`へ保存する。thresholdはuserが決めた値をsourceの定数（例: `tests/visual/thresholds.h`）に置く。
7. baselineとthresholdの承認を`testing/create-test-strategy.md`の実行手順8eで得る。提示するのは候補画像、差分値、threshold候補、`backend`列である。承認時にthreshold定数の行のhashを記録する。
   ```bash
   set -o pipefail
   grep -hE 'constexpr .*([Tt]hreshold|[Mm]ax[A-Za-z]*Ratio)' "$SRC/tests/visual/thresholds.h" | tee "$EV/threshold-lines-approved.txt" | sha256sum | tee "$EV/threshold-approved.sha256"
   wc -l < "$EV/threshold-lines-approved.txt"   # 1以上であること
   ```
   承認されたstateだけ`QSKIP`を外す。
8. 承認済みのtestを`testing/create-test-strategy.md`の実行手順8aと8fで、`TST=tests/tst_visual`として、手順1の`export`を済ませたshellで実行する。結果は`results/tst_visual.xml`と`results/tst_visual-exit.txt`に出る。`backend=gpu`のtestはtarget上で同じ手順を実行し、8fと8gのcommandの`QT_QPA_PLATFORM=offscreen`をtargetのQPA（例: `eglfs`）に置き換える。
9. 有効性を確認する（seeded defect）。承認済みのtestだけを対象に、scratch worktreeでstylesheetやQMLの色、margin、fontを1箇所変える、widgetを1つ非表示にする、のいずれかを入れ、差分がthresholdを超えてfailすることを確認する。逆に、anti-aliasing noise（同じ図形・glyphのedge画素の階調が数段階違う程度の差）でfailするならthresholdが厳しすぎるので、userへ報告して判断を仰ぐ。
   手順は`testing/create-test-strategy.md`の実行手順8bを`TST=tests/tst_visual`で実行し、`FUNCS`にはseedが影響するstateの関数名（`functions-all.txt`から選ぶ）だけを書いたfileを渡す。defectの入れ方はこのstepの最初に書いたものである。8bの判定（`exit≠0`かつ`failures≥1`で、logに`Unknown test function`が無い）に加えて、`results/seed-<n>/diff-<state>.png`が残れば検出とする。差分率を`measurements.csv`へ`condition=seed-<n>`で書き、`$EV/seeded-defects.md`へ記録する。
10. secret混入を`testing/create-test-strategy.md`の実行手順8cで確認する。画面に表示する名前や住所は合成dataにする。baseline画像に実dataが写っていないことは、画像を開いて確認し、`decision-log.md`へ書く。
11. flaky判定を`testing/create-test-strategy.md`の実行手順8gで、`SEL='-L visual'`、`JOBS=1`、`TAG=repeat`として行い、thresholdの改変を確認する。`backend=gpu`のtestはtarget上で`SEL='-L visual-gpu'`、`TAG=repeat-gpu`として同じ回数を測る。
    ```bash
    EV="${EVIDENCE_ROOT:?}/ai-visual-regression-tests"; SRC="$(git rev-parse --show-toplevel)"
    grep -hE 'constexpr .*([Tt]hreshold|[Mm]ax[A-Za-z]*Ratio)' "$SRC/tests/visual/thresholds.h" | sha256sum | diff "$EV/threshold-approved.sha256" - && echo "threshold unchanged"
    ```
    `quarantine.md`には`state`列と`backend`列を足す。failしたstateは差分画像を見て、caret、animation、時刻表示、font hintingのどれかを特定する。
12. 差分が出た場合の分類表を`$EV/classification.md`へ書く。design変更（意図した）、layout regression、asset/font不足、backend差（software/RHI、Qt 5/6。softwareでeffectが空白になる差を含む）、anti-aliasing noise、functional state差（dataやfocusが違う）の6分類とし、各分類の判断材料（差分の位置、`fc-match`の結果、`environment.yaml`の差）を書く。AIによる画像の読み取りは分類の補助にのみ使い、判定はpixel差分率とSSIMの数値と差分画像で行う。

## 判定基準
- pass: `states.md`の全stateに`effect`列と`backend`列があり、`effect=yes`のstateはGPU経路のbaselineで比較されているか、effectの範囲をmaskしたうえで`backend=対象外`の理由が書かれている。全stateでbaseline 3回取得の`-metric AE`が`0 (0)`。userが承認したbaselineとthresholdが`oracle.md`にあり、`decision-log.md`の承認行idを参照している。手順8で`exit=0`。scratch worktreeのseeded defectでthreshold超過のfail（`failures≥1`）を確認し、手順9の後で`git status --short`が`status-before-seed.txt`と一致する。N回（既定20回）fail 0回かつquarantine 0件。手順11で`threshold unchanged`。差分画像と数値が`results/`に残る。
- fail: `effect=yes`のstateを、effect範囲をmaskしないsoftwareのbaselineだけで比較してpassとしている。同一条件でbaselineが安定しない（3回取得で差分が0にならない）stateが残る。threshold定数のhashが承認時と異なる。承認行の無いbaselineがQSKIP無しでsuiteに入っている。seed後に対象working treeの差分が変わった。
- 未判定: userがthresholdを決めていない（候補値と根拠を提示して判断を待つ）。`ctest -N -L visual`が0件。quarantineが1件以上ある。`threshold-lines-approved.txt`が0行で、threshold定数を特定できない。`effect=yes`のstateでtargetのGPU経路を使えない（該当stateは「effect部分は未検証」として報告する）。
- AI生成testに共通の条件: `testing/create-test-strategy.md`の実行手順8の「AI生成testに共通の条件」を満たす。
- 人が確認する3点:
  - `baseline/stability.txt`（GPU経路があれば`baseline-gpu/stability.txt`も）の各行が`0 (0)`で、`effect-usage.txt`に出たfileを使うstateが`states.md`で`effect=yes`になっているか。
  - （PMが確認できる点）`results/seed-<n>/diff-<state>.png`を開き、わざと変えた箇所に差分が出ているか。要約1行目の画面状態の数が`states.md`の行数と同じか。
  - `threshold-approved.sha256`の承認行が`decision-log.md`にあり、手順11の出力が`threshold unchanged`か。

## 証拠
- `<evidence-root>/ai-visual-regression-tests/`に保存する。
  - `capture-conditions.md`、`fonts-and-im.txt`、`states.md`（`effect`列と`backend`列を含む）、`effect-usage.txt`、`oracle.md`（baseline、threshold、IM versionと値の向き、出典、承認行id）
  - `baseline/run1..3/`、`baseline/stability.txt`、`baseline-gpu/`（GPU経路のstateがある場合）、`threshold-lines-approved.txt`、`threshold-approved.sha256`
  - `results/`（current画像、`diff-*.png`、QtTest XML、`seed-*`、`repeat.log`、`repeat-summary.txt`）
  - `seeded-defects.md`、`seed-*.patch`、`tests-under-review.patch`、`status-*.txt`、`classification.md`、`quarantine.md`、`scanned-files.txt`、`secret-scan-files.txt`
- 必須の共通file: `environment.yaml`（QPA、scene graph backend、font、`fc-match`の出力、DPI、Qt version、ImageMagick version）、`evidence.md`、`measurements.csv`（`metric`はpixel_diff_ratio、ssim、`condition`にstate名、backend、seed有無）、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- `QT_ENABLE_HIGHDPI_SCALING`、`QT_SCALE_FACTOR`: v5.15.19、v6.10.2 qtbase/src/gui/kernel/qhighdpiscaling.cppの環境変数名の定義。
- `QApplication::setCursorFlashTime()`: v5.15.19、v6.10.2 qtbase/src/widgets/kernel/qapplication.h。`TextInput.cursorVisible`: 同2version qtdeclarative/src/quick/items/qquicktextinput_p.hの`Q_PROPERTY`。
- `junitxml`の受理: v5.15.19、v6.10.2 qtbase/src/testlib/qtestcase.cppの`-o`の形式解析。
- software adaptationがshader effectを描かない: v6.10.2 qtdeclarative/src/quick/scenegraph/adaptations/software/qsgsoftwareadaptation.cppの`QSGSoftwareAdaptation::flags()`が`SupportsShaderEffectNode`を返し、shader effect nodeにnullを返す（sourceのcommentは「shader effects not being rendered」）。warningは出ない。
- `MultiEffect`は内部で`QQuickShaderEffect`を作る: v6.10.2 qtdeclarative/src/effects/qquickmultieffect.cpp（`QQuickMultiEffectPrivate`）。particleと`View3D`がsoftwareで描かれないことは`GLOSSARY.md`のdocumentation URLによる。
- offscreenとvncでQt Quickが常にsoftware adaptationになること、`vncgl`の扱い: `COMMON.md`の「証拠の保存」。
- 8d〜8gの共通手順: `testing/create-test-strategy.md`の根拠節。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: baselineまたはthresholdの承認待ちが残り、userから回答が得られない（承認済みの分だけで報告し、残りは`pending`として未判定に数える）。font固定にpackage installが必要で承認が無い。commitの承認が必要になった。seed後に対象working treeの差分が開始前と一致しない。
- escalation: softwareとRHI backendで差分が出て、どちらが正しい描画かを判断できない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜12時間（baselineの3回取得、seeded defect、flaky判定を含む）、人の指示と確認 2〜4時間（baselineとthresholdの承認）、承認待ちの暦日 1〜5日（baseline、threshold、font固定のpackage install、commitの承認）。対象stateの数と、font固定にpackage installが要るかどうかで大きく変わる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=見た目の変化を検出するtestが、無害な描画差で誤検出せずに動くか、2行目=この作業が証明しないこと（対象外の画面状態）、3行目=本番との環境差（撮影環境と実機の描画）、4行目=対象の画面状態の数とCIへの影響、5行目=保守の工数（基準画像の更新）、6行目=risk上位3つ、7行目=このtestと差の許容値を採用するか、判断者と期限、8行目=担当と次の報告日。
- 固有項目: capture条件、state一覧、baselineの承認状態、threshold候補とその根拠、ImageMagickの値の向き、seeded defectとnoiseの差分率、差分の分類表、quarantine一覧、未判定のstate。

## 次のPlaybook
- 差分がbackend差やanti-aliasingではなく描画不具合と判断した → `debugging/investigate-rendering-problem.md`。差分画像と`environment.yaml`を引き継ぐ。
- 差分がfunctional state差で、操作列が期待通りに進んでいない → `testing/investigate-test-failures.md`。`results/`と`states.md`を引き継ぐ。
- design変更が意図したものか確認する → `design/ui-ux-implementation-review.md`。差分画像と`classification.md`を引き継ぐ。
- CIでbaselineと差分画像をartifactとして保存する → `quality/test-automation-framework.md`。`capture-conditions.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
