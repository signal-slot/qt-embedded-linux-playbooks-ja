# Qt Design Studioの開発workflowを整える

## 目的
Qt Design Studioが生成する`.ui.qml`とassetを、developerの手書きlogicやCMake buildと衝突させずにversion controlする手順を決め、design変更が製品buildまで通ることを確認する。

## 前提条件
- Qt Design Studioのedition（Community／Professional／Enterprise）を記録する。Community EditionはOSS版Qtとだけ組み合わせられる（`GLOSSARY.md`の「Qt Group製品（商用）とその公式page」）。区分と、配布に必要なQtのlicenseは製品pageで確認し、判断は人へ回す。
- Qt Design Studioがinstallされ、versionが分かる。Design Studio自体の挙動（保存時の書き換え範囲等）はこのPlaybookでは照合していないので、対象環境で確認する。
- 製品のQt version（5.15または6.x）とbuild system（CMake/qmake）が分かる。Design Studio同梱のQtと製品のQtは別物として扱う。
- `qmlimportscanner`が製品Qtにある。Qt 6は`$(qtpaths --query QT_INSTALL_LIBEXECS)`、Qt 5.15は`$(qmake -query QT_INSTALL_BINS)`にある。Qt toolのPATHは`COMMON-QT.md`の「host上のQt tool」に従う。
- repositoryへの設定追加（`.gitignore`、`.gitattributes`）はuserの承認後に行う。build directoryは`$SCRATCH`配下に作る。
- 開発PCでの起動は`COMMON.md`の規則に従う。このPlaybookにtarget限定のstepは無い。起動確認には`QT_LOGGING_RULES="qt.scenegraph.time.renderloop=true"`で出るrender loopの行を使う（offscreen/vncではsoftware adaptationの`Frame rendered with 'software' renderloop in`）。

## 入力
- 対象repository（`SRC`）と、Design Studioで編集するdirectory。
- designerとdeveloperの役割分担（誰が`.ui.qml`を編集するか）。
- 製品のQML import path、`qt_add_qml_module`または`.qrc`の構成。
- deploy先（desktop/embedded）とQt Quick Studio Componentsの同梱可否。

## 実行手順
1. 証拠の出力先を初期化し、Design Studio関連fileとimportを棚卸しする。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/qt-design-studio-workflow"; mkdir -p "$EV"
   SRC="${SRC:?}"; SCRATCH="${SCRATCH:?}"
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   git -C "$SRC" ls-files '*.qmlproject' '*.ui.qml' '*.qml' | sed 's|/[^/]*$||' | sort | uniq -c | tee "$EV/qml-dirs.txt"
   grep -rhoE --include='*.qml' '^import QtQuick\.(Studio\.[A-Za-z]+|Timeline).*' "$SRC" | sort | uniq -c | tee "$EV/studio-imports.txt"
   git -C "$SRC" ls-files '*.qmlproject.user' '*.pro.user' 'CMakeLists.txt.user' | tee "$EV/tracked-user-files.txt"
   ```
   `.user` fileが追跡されていれば`.gitignore`への追加を提案する。Qt 5.15 projectは`import QtQuick.Studio.Components 1.0`のようにversion付き、Qt 6 projectはversionなしのimportになる。
2. `.qmlproject`とCMake/qmakeの関係を確認する。`.qmlproject`はDesign Studioが読むproject記述で、製品buildはCMake/qmakeが行うので、両方に同じQML fileとimport pathが書かれている必要がある。
   ```bash
   set -o pipefail
   grep -rnE --include='*.qmlproject' 'importPaths|mainFile|directory:' "$SRC" | tee "$EV/qmlproject-settings.txt"
   grep -rnE --include='CMakeLists.txt' 'qt_add_qml_module|QML_FILES|RESOURCES|IMPORT_PATH' "$SRC" | tee "$EV/cmake-qml-settings.txt"
   ```
   Qt 6は`qt_add_qml_module`の`QML_FILES`に`.ui.qml`も列挙する。Qt 5.15は`.qrc`に列挙する。
3. `.qmlproject`の`QmlFiles { directory: ... }`をfile一覧に展開し、buildのQML file一覧と比較する。
   ```bash
   set -o pipefail
   python3 -I - "$SRC" <<'PY' | sort -u > "$EV/qmlproject-files.txt"
   import re, sys, pathlib
   root = pathlib.Path(sys.argv[1])
   dirs = []
   for qp in root.rglob("*.qmlproject"):
       t = qp.read_text(encoding="utf-8", errors="replace")
       for m in re.finditer(r"QmlFiles\s*\{([^}]*)\}", t):
           d = re.search(r'directory\s*:\s*"([^"]*)"', m.group(1))
           dirs.append(qp.parent / (d.group(1) if d else "."))
   if not dirs: sys.exit("no QmlFiles directory in .qmlproject: 未判定")
   for d in dirs:
       for f in sorted(d.rglob("*.qml")):
           print(f.relative_to(root).as_posix())
   PY
   # Qt 6（CMake）: QML_FILESの引数を、各CMakeLists.txtのdirectory基準のpathにする。変数とglobはUNRESOLVEDとしてstderrへ出す。
   python3 -I - "$SRC" <<'PY' 2> "$EV/cmake-qml-unresolved.txt" | sort -u > "$EV/build-qml-files.txt"
   import re, sys, pathlib
   root = pathlib.Path(sys.argv[1]).resolve()
   KW = r"URI|VERSION|SOURCES|RESOURCES|IMPORTS|DEPENDENCIES|OUTPUT_DIRECTORY|RESOURCE_PREFIX|NO_\w+|PLUGIN_TARGET|CLASS_NAME|OPTIONAL_IMPORTS|DEFAULT_IMPORTS|TYPEINFO|ENABLE_TYPE_COMPILER"
   n = 0
   for cm in root.rglob("CMakeLists.txt"):
       t = re.sub(r"#[^\n]*", "", cm.read_text(encoding="utf-8", errors="replace"))
       for m in re.finditer(r"\bQML_FILES\s+(.*?)(?=\s(?:%s)\b|\))" % KW, t, re.S):
           for tok in m.group(1).split():
               if "${" in tok or "*" in tok:
                   print(f"UNRESOLVED {cm.relative_to(root)}: {tok}", file=sys.stderr); continue
               print((cm.parent / tok).resolve().relative_to(root).as_posix()); n += 1
   if n == 0: sys.exit("no QML_FILES entry found: 未判定")
   PY
   # Qt 5.15（qmake/.qrc）の場合は上のcommandの代わりに次を使う。
   # python3 -I -c 'import sys,pathlib,xml.etree.ElementTree as ET; r=pathlib.Path(sys.argv[1]).resolve(); [print((q.parent/f.text.strip()).resolve().relative_to(r).as_posix()) for q in r.rglob("*.qrc") for f in ET.parse(q).iter("file") if f.text and f.text.strip().endswith(".qml")]' "$SRC" | sort -u > "$EV/build-qml-files.txt"
   wc -l "$EV/qmlproject-files.txt" "$EV/build-qml-files.txt"
   comm -23 "$EV/qmlproject-files.txt" "$EV/build-qml-files.txt" | tee "$EV/only-in-qmlproject.txt"
   comm -13 "$EV/qmlproject-files.txt" "$EV/build-qml-files.txt" | tee "$EV/only-in-build.txt"
   # 実行確認: content/{App,Extra}.qml、content/Screen01.ui.qml、imports/Ui/Button.qmlを持つ.qmlprojectと、
   #   App.qml・Screen01.ui.qml・imports/Ui/Button.qmlを列挙したCMakeLists.txt 2本で、only-in-qmlproject=content/Extra.qml。
   #   .qrc版も<file>と<file alias=...>の2件を抽出した。
   ```
   2つの一覧のどちらかが0行、または`cmake-qml-unresolved.txt`が空でない場合は、比較を「未判定」とし、該当の変数やglobを手で展開して`evidence.md`に書く。
4. `QtQuick.Studio.*`と`QtQuick.Timeline`のruntime依存を確認する。
   ```bash
   set -o pipefail
   "$(qtpaths --query QT_INSTALL_LIBEXECS)/qmlimportscanner" -rootPath "$SRC/<QML directory>" -importPath "$(qtpaths --query QT_INSTALL_QML)" > "$EV/imports.json"   # Qt 5.15は qmake -query QT_INSTALL_BINS / QT_INSTALL_QML
   python3 -I -c 'import json,sys; [print(i.get("name"), i.get("path","UNRESOLVED")) for i in json.load(open(sys.argv[1])) if i.get("type")=="module"]' "$EV/imports.json" | tee "$EV/imports.txt"
   # 実行確認（6.10.2 libexec/qmlimportscanner）: import QtQuick.Studio.Components 1.0 と import Backend 1.0 は
   #   "QtQuick.Studio.Components UNRESOLVED"、"Backend UNRESOLVED"と出力された。
   ```
   `UNRESOLVED`の`QtQuick.Studio.*`は製品Qtに入っていない。Qt Quick Studio Componentsはqtquickdesigner-components（code.qt.ioの`qt-labs/qtquickdesigner-components`。`qt/`の下には無い）をsourceから製品Qt向けにbuildするか、該当importを使わない実装に置き換える。`QtQuick.Timeline`はQt 5.15/6ともにQt Quick Timeline moduleが必要で、installerの追加moduleとして入る。
   Qt Quick Studio ComponentsとQt Quick Timelineは`LicenseRef-Qt-Commercial OR GPL-3.0-only`で、LGPLの選択肢が無い（`GLOSSARY.md`の「GPL-onlyのmodule」）。`imports.txt`に`QtQuick.Studio.*`か`QtQuick.Timeline`があれば、「GPL-onlyの候補」として`decision-log.md`に記録する。同梱する場合は`consulting/license-technical-facts.md`の手順で事実をまとめ、法務へ回す。LGPLで出荷するなら、該当importを使わない実装に置き換える。
   実行時の確認は、代表画面を起動して読み込みerrorを探す。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=offscreen QML_IMPORT_TRACE=1 timeout 30s "${APP:?}" > "$EV/import-trace.log" 2>&1; echo "exit=$?" >> "$EV/import-trace.log"
   grep -E 'module "[^"]+"( version [0-9]+\.[0-9x]+)? is not installed' "$EV/import-trace.log" | tee "$EV/not-installed.txt"
   grep -c 'addLibraryImport' "$EV/import-trace.log"   # 1以上であることを確認する。0ならtraceが出ていないので未判定
   # error文言は5.15と6.10で同じ2形式。traceの形式はQt 6.10が"addLibraryImport: ..."、Qt 5.15が"QQmlImports(<url>)::addLibraryImport: ..."。根拠は末尾
   ```
   `not-installed.txt`が0行で、`addLibraryImport`が1件以上あることを確認する。
5. `.ui.qml`の制約を確認する。Qt Design StudioとQt Creatorの`.ui.qml`は、function定義、JavaScript block、Connections外のsignal handlerと関数呼び出しを受け付けない。型については、Qt 6.10のqmllintのQtDesignStudio pluginが、要素としての`ApplicationWindow`、`Drawer`、`Package`、`ShaderEffect`と、rootとしての`ListModel`、`Package`、`Timer`（と、rootに書いた`QtObject`そのもの）を拒む。`Behavior`はこの一覧に無い。logicは`.qml`側（`.ui.qml`を継承またはinstance化するfile）に書く。
   ```bash
   set -o pipefail
   find "$SRC" -name '*.ui.qml' | tee "$EV/ui-qml-files.txt" | wc -l     # 1以上を確認する
   # 制約違反の候補: function定義、signal handler（Component.onCompletedを含む）、JS block（"prop: {"）
   grep -rnE --include='*.ui.qml' '^\s*function\s|\bon[A-Z]\w*\s*:|:\s*\{' "$SRC" | tee "$EV/ui-qml-violations.txt"
   # import検査: Qt/QtQuick系以外のimport（製品C++ backend等）を出す
   grep -rnE --include='*.ui.qml' '^\s*import\s+[A-Za-z][[:alnum:]_.]*' "$SRC" | grep -vE ':\s*import\s+Qt[[:alnum:]_.]*(\s+[0-9.]+)?\s*$' | tee "$EV/ui-qml-nonqt-imports.txt"
   # 実行確認: function doIt()、onClicked: console.log()、Component.onCompleted: {..}、width: { return 3 } の4行が出て、
   #   anchors { fill: parent } と contentItem: Rectangle { } は出なかった。import検査は"import Backend 1.0"だけを出した。
   ```
   `ui-qml-violations.txt`のうち、`Connections { }`の内側にあるsignal handlerは制約違反から除く。Qt 6.10以降では、qmllintのQtDesignStudio pluginでも検査する。pluginの有無は`qmllint --list-plugins`で確認する（6.10.2と6.11.2に`QtDesignStudio`がある）。Qt 6.5、6.8、6.9にはQtDesignStudio pluginが無いが`--list-plugins`自体はあるので、6.9以前ではpluginによる検査を行わず、上のgrepの結果だけで判定する。
   ```bash
   set -o pipefail
   qmllint --list-plugins | tee "$EV/qmllint-plugins.txt"
   find "$SRC" -name '*.ui.qml' -print0 | xargs -0 -r qmllint -I "$SRC/<import dir>" 2>&1 | grep -E '^(Warning|Error):.*\[QtDesignStudio\.' | tee "$EV/qmllint-qds.txt"
   # 実行確認（6.10.2）: function定義と、Connections外のconsole.log呼び出しが
   #   "... are not supported in a UI file (.ui.qml) [QtDesignStudio.FunctionsNotSupportedInQmlUi]" として出た。exit codeは0なので出力行で判定する。
   # 実行確認（6.11.2 qmllint）: Item内のShaderEffectは"This type (ShaderEffect) is not supported in a UI file (.ui.qml). [QtDesignStudio.UnsupportedTypeInQmlUi]"、
   #   rootのTimerは"[QtDesignStudio.UnsupportedRootTypeInQmlUi]"として出た。同じfileの"Behavior on width"は出なかった。
   ```
   Qt 5.15のqmllintにはpluginが無い（`--help`に`-U`、`-I`、`-i`のみ）ので、grepの結果だけで判定する。`ui-qml-nonqt-imports.txt`に製品のC++ backend module（例: `import Backend`）があれば、Design Studio用のsimulated data moduleへ差し替える対象として記録する。
6. ownership boundaryを`ownership.md`に表で書く。列は`path pattern,owner（designer/developer）,編集tool,再生成されるか`とする。例: `*.ui.qml`はdesigner・Design Studio、`*.qml`はdeveloper・editor、`assets/`はdesigner・export。「再生成されるか」はstep 8でDesign Studioの保存前後のdiffを見て埋め、未確認なら「未確認」と書く。
7. version control方針を決める。生成されるbitmap assetは`.gitattributes`で`binary`を指定し、`.qmlproject.user`は無視する。`.ui.qml`と`.qml`の同時変更があるcommitはdeveloperがreviewする。
   ```bash
   git -C "$SRC" check-attr -a -- assets/<file>.png
   git -C "$SRC" check-ignore -v <project>.qmlproject.user
   ```
8. 代表画面で変更を通す。designerがDesign Studioで代表画面の`.ui.qml`を1箇所変更して保存し、developerが製品buildを`$SCRATCH`のbuild directoryで実行して確認する。
   ```bash
   set -o pipefail
   git -C "$SRC" diff --stat -- '*.ui.qml' | tee "$EV/step8-diff.txt"
   git -C "$SRC" diff -- '*.ui.qml' > "$EV/step8.diff"
   cmake -S "$SRC" -B "$SCRATCH/build-qds" -DCMAKE_PREFIX_PATH=<製品Qt prefix> 2>&1 | tee "$EV/configure.log"
   cmake --build "$SCRATCH/build-qds" -j"$(nproc)" 2>&1 | tee "$EV/build.log"
   # 画面への反映はuserがVNC viewerで確認する。
   QT_QPA_PLATFORM=vnc:size=<W>x<H>:port=5901 QT_LOGGING_RULES="qt.scenegraph.time.renderloop=true" timeout 120s "$SCRATCH/build-qds/<app>" > "$EV/run-after.log" 2>&1; echo "exit=$?" >> "$EV/run-after.log"
   grep -m1 -E 'frame rendered in|Frame rendered with' "$EV/run-after.log" || echo "frame文言0件: 未判定（software adaptationで文言が違う、frame未描画、文言の変更のいずれか。exit codeとVNCの画面で起動を確かめる）"
   # 起動確認: vnc（software adaptation）では"Frame rendered with 'software' renderloop in"。exit=124はtimeoutによる終了。
   ```
   Qt 5.15 qmakeは`mkdir -p "$SCRATCH/build-qds" && (cd "$SCRATCH/build-qds" && qmake "$SRC/<project>.pro" && make -j"$(nproc)")`のshadow buildにし、`.qrc`の再処理が走ることを`build.log`で確認する。変更が`.ui.qml`だけに留まり、buildが通り、変更が画面に出ることをscreenshotで記録する。保存によってDesign Studioが変更箇所以外を書き換えたかを`step8.diff`で確認し、`ownership.md`の「再生成されるか」に反映する。
9. 手順を`workflow.md`に書き、evidence-rootへ保存する。`.gitignore`や`.gitattributes`の変更は、userの承認を得てから実行する。

## 判定基準
- pass: `qmlproject-files.txt`と`build-qml-files.txt`がともに1行以上あり、`only-in-qmlproject.txt`と`only-in-build.txt`が0行か、差の理由が`decision-log.md`にある。
- pass: `imports.txt`に`UNRESOLVED`の`QtQuick.Studio.*`がなく、`not-installed.txt`が0行（`addLibraryImport`が1件以上の状態で）か、置き換え方針が`decision-log.md`にある。
- pass: `imports.txt`の`QtQuick.Studio.*`と`QtQuick.Timeline`がすべて「GPL-onlyの候補」として`decision-log.md`に記録され、同梱するか置き換えるかの方針がある（同梱する場合は法務の判断待ちでよい）。
- pass: `ui-qml-files.txt`が1行以上で、`ui-qml-violations.txt`（Connections内を除く）と`qmllint-qds.txt`（Qt 6）が0行であり、`ownership.md`の全path patternにownerがある。
- pass: step 8で`.ui.qml`のみの変更が製品buildを通り、画面に反映された。
- fail: `.ui.qml`に制約違反（function定義、JS block、Connections外のsignal handlerや関数呼び出し、`qmllint-qds.txt`の`UnsupportedTypeInQmlUi`/`UnsupportedRootTypeInQmlUi`）がある。
- fail: 製品Qtに`QtQuick.Studio.*`がなく、同梱もできない。
- 未判定: Design Studioを操作できる人がいない。step 8を未実施として報告する。
- 未判定: file一覧の比較で変数やglobが展開できない、または一覧が0行。
- 人が確認する3点:
  - `only-in-qmlproject.txt`と`only-in-build.txt`が0行か、差の理由が`decision-log.md`にあるか。
  - `imports.txt`に`UNRESOLVED`の`QtQuick.Studio.*`が無く、`not-installed.txt`が0行か。
  - （PMが確認できる点）step 8のscreenshotを開き、designerが変えた1箇所（色や文言）が製品の画面に出ているか。`decision-log.md`にdesignerとdeveloperの双方が手順に合意した記録（名前と日付）があるか。

## 証拠
- `<evidence-root>/qt-design-studio-workflow/environment.yaml`: Design Studio version、製品Qt version、build system。
- `evidence.md`: 実行したcommand、棚卸し結果、`imports.json`へのpath、step 8のscreenshotとdiff。
- `decision-log.md`: Design Studioのedition、ownership、Studio ComponentsとTimelineの扱い（GPL-onlyの候補）、version control方針、file一覧の差の理由。
- `qmlproject-files.txt`、`build-qml-files.txt`、`only-in-*.txt`、`imports.txt`、`not-installed.txt`、`ui-qml-violations.txt`、`qmllint-qds.txt`、`step8.diff`、`build.log`。
- `ownership.md`、`workflow.md`。
- 必須: `environment.yaml`、`evidence.md`、`decision-log.md`、`ownership.md`、`workflow.md`、`only-in-qmlproject.txt`、`only-in-build.txt`、`ui-qml-violations.txt`、`imports.txt`。

### 根拠（source位置）
- 検証状況: source照合済み。
判定に使うlog・warningの文言だけをfile:lineで書き、それ以外はfile名と関数名で書く。文言はversionで変わるので、0件は未判定とする。
- `qmlimportscanner`の置き場所: 6.10.2 gcc_64は`libexec`、5.15.19 gcc_64は`bin`。
- import errorの文言: 6.10.2 qtdeclarative/src/qml/qml/qqmlimport.cpp:173 "module \"%1\" version %2.%3 is not installed"、:179 "module \"%1\" is not installed"。5.15.19 qqmlimport.cpp:1501、1589、1591に同じ2形式。
- import traceの形式: 6.10.2 qqmlimport.cpp:1196-1198（category `qt.qml.import`の"addLibraryImport:"）、5.15.19 qqmlimport.cpp:1832（`QQmlImports(<url>)::addLibraryImport`）。
- qmllintのQtDesignStudio plugin: 6.10.2 qtdeclarative/src/plugins/qmllint/qds/plugin.jsonの`"name": "QtDesignStudio"`。6.5.3、6.8.3、6.9.3の`src/plugins/qmllint/`には`quick`しか無い。`--list-plugins`は6.5.3、6.8.3、6.9.3のtools/qmllint/main.cppにある。
- 拒む型の一覧: 6.10.2 qtdeclarative/src/plugins/qmllint/qds/qdslintplugin.cppの`QdsElementValidator`の`s_unsupportedElementNames`（`QtQuick.Controls`の`ApplicationWindow`/`Drawer`、`QtQml.Models`の`Package`、`QtQuick`の`ShaderEffect`）と`s_unsupportedRootNames`（`QtQml.Models`の`ListModel`/`Package`、`QtQml`の`Timer`）、および`QdsElementValidator::run()`の、base typeが`QtObject`のrootを拒む特例。
- 判定に使うqmllintの文言: 6.10.2 qdslintplugin.cpp:353 "This type (%1) is not supported in a UI file (.ui.qml)."、:354 "... is not supported as a root element of a UI file (.ui.qml)."、:329-331 "Arbitrary functions and function calls outside of a Connections object are not supported in a UI file (.ui.qml)"。
- 起動確認の文言: 6.10.2 qtdeclarative/src/quick/scenegraph/adaptations/software/qsgsoftwarerenderloop.cpp:180、5.15.19 :208の"Frame rendered with 'software' renderloop in"。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: Design Studioがinstallされていない、または製品Qt versionに対応するDesign Studioがない。
- 中断: `.gitignore`や`.gitattributes`の変更に承認が得られない。
- escalation: Qt Quick Studio ComponentsやQt Quick Timeline（GPL-only）を同梱する必要があり、LGPLで出荷するか商用licenseにするかの判断が要る。どのmodule（`imports.txt`のimport名）がなぜ（`LicenseRef-Qt-Commercial OR GPL-3.0-only`でLGPLの選択肢が無い）判断を要するかを添えて法務へ回す。
- escalation: `.ui.qml`の制約で実現できないUIがあり、design側のworkflow変更が必要。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜6時間、人の指示と確認 1〜3時間（designerとの分担の確認を含む）、承認待ちの暦日 0〜2日。対象の`.ui.qml`とcomponentの数に比例して延びる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=designの変更が手作業の書き写しなしに製品のbuildまで通るか、2行目=この作業が証明しないこと（試した画面以外、今後のDesign Studioのversion）、3行目=本番との環境差（designerとdeveloperの環境のversion差）、4行目=designerとdeveloperの作業手順の変更点と、Design Studioのedition（Community版はOSS版Qtとだけ使える）と、使う機能（Figma連携等）が要るedition、5行目=導入の工数と暦日、licenseの外部費用の要否、6行目=risk上位3つ（designerの変更がdeveloperのcodeを上書きする等）、7行目=この手順を採用するか、判断者と期限、8行目=担当と次の報告日。
- workflow手順（`workflow.md`）。
- ownership rule（`ownership.md`）。
- 検証結果（step 8のdiff、build log、screenshot）。

## 次のPlaybook
- Studio Componentsのdeployが問題なら`deployment/qt-application-deployment.md`へ。`imports.json`を引き継ぐ。
- 実装画面の品質をreviewする場合は`design/ui-ux-implementation-review.md`へ。代表画面のscreenshotを引き継ぐ。
- Figma assetの取り込みが先なら`design/figma-to-qml.md`へ。`ownership.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
