# SquishによるQt GUI testを構築・改善する

## 目的
Squishが利用可能な環境で、object識別と同期が安定し、CIで結果とartifactを回収できるQt GUI testを作る、または既存testのflakinessを下げる。

## 前提条件
- Squish for Qtがinstallされ、licenseが有効である。`squishrunner --version`が応答する。
- Squish for Qtのbinary packageは、package名に示されたQt version（例: `qt62x`）に合うものを使う。Qt 5.15用packageでQt 6のAUTは操作できない。逆も同じ。合うpackageが無い、またはQtのdebug buildを使う場合は、Squishをsourceから対象Qtに対してbuildする（https://doc.qt.io/squish/installing-from-binary-packages.html 、https://doc.qt.io/squish/installing-squish-for-qt.html 、2026-10-14参照）。
- AUT（application under test）がlocalでbuild・起動できる。
- test suiteの追加・変更は対象repositoryの変更なので、userの依頼範囲内で行い、commitは承認を得る。
- CI runnerへの接続は共用runnerの場合、承認を得る。
- 開発PCでの起動は`COMMON.md`の規則に従う。開発PCではAUTとsquishserverを`xvfb-run`で包むか、`QT_QPA_PLATFORM=vnc`で起動する。このPlaybookでtarget限定になるstepは無いが、AUTがtarget向けのcross buildだけの場合は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従い、Squishのremote実行（targetでsquishserver、hostでsquishrunner）が使えるかをSquishのdocumentationで確かめる。target（組込みLinux）では、Squishのtoolをsourceからbuildしてremote testingで使う。Westonを使う場合は、Squish Embeddedのsource packageにあるWeston extensionが要る（https://doc.qt.io/squish/installing-extension-for-weston.html 、2026-10-14参照）。必要なeditionはSquishの提供元に確認する。用語（quarantine）は`GLOSSARY.md`のとおり。

## 入力
- userから: AUTのpath、既存Squish suiteの場所、優先するuser workflow（起動、主要操作、destructive action、dialog、error recovery）、使用言語（Python/JavaScript）、CIの種類。
- 前のPlaybookから: `testing/ai-generated-gui-tests.md`のworkflow一覧、`testing/investigate-test-failures.md`のflaky test一覧（あれば）、`environment.yaml`。

## 実行手順
1. 変数を初期化し、Squishと環境を記録する。Squishは手元で照合していないので、以下のcommandとflagは対象環境の`squishrunner --help`と`squishserver --help`で存在を確認してから使い、確認結果を`evidence.md`へ書く。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/squish-test-automation"; mkdir -p "$EV" "$EV/repeat"
   SUITE=/path/to/suite_app
   squishrunner --version; squishserver --version
   squishrunner --help > "$EV/squishrunner-help.txt" 2>&1; squishserver --help > "$EV/squishserver-help.txt" 2>&1
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   qtpaths --qt-version 2>/dev/null || qmake -query QT_VERSION   # Qt 6はqtpaths、Qt 5はqmake
   ```
   Squish version、Qt version、AUTのbuild構成（debug/release、static/shared）を`environment.yaml`へ書く。
2. AUTをsquishserverへ登録する。
   ```bash
   squishserver --config addAUT myapp /path/to/build/bin
   squishserver --config setAUTTimeout 60
   squishserver --config setResponseTimeout 300
   timeout 4h squishserver --verbose > "$EV/squishserver.log" 2>&1 &
   ```
   `squishserver --verbose`はforegroundで動き続けるので、backgroundで起動し、作業の最後に`squishserver --stop`で止める。登録内容はSquishの`server.ini`に書かれる。
3. 既存suiteがあれば、まず現状を1回実行して基準を作る。
   ```bash
   set -o pipefail
   timeout 2h squishrunner --host localhost --port 4322 --testsuite "$SUITE" \
     --reportgen xml3.4,"$EV/report-baseline" --reportgen junit,"$EV/report-baseline-junit.xml" --exitCodeOnFail 1
   echo "exit=$?" | tee "$EV/report-baseline-exit.txt"
   ```
   report directoryにXML fileが生成されることを確認し、test case数とpass/fail数を`measurements.csv`へ書く。test case数が0なら、suiteのpathかAUT登録が誤っているので未判定とする。
4. object識別を安定化する。object mapの各entryを確認し、次の順で見直す。
   - symbolic name（`:OK_QPushButton`等）をscriptで使い、real name（`{type='QPushButton' text='OK' visible='1'}`）をscriptに直書きしない。
   - real nameのpropertyから、`text`（翻訳で変わる）、`occurrence`、座標、window titleのversion文字列を外し、`objectName`、`id`（QML）、`name`、`type`、`container`で識別する。`objectName`が未設定のwidget/itemは、userの承認を得てsourceに`setObjectName`またはQMLの`objectName`を追加する。
   - Qt 6のQt Quick Controlsでは`type`が`Button_QMLTYPE_12`のようにsuffix付きになることがあるので、`type`ではなく`objectName`または`id`で識別する。
   変更前後のobject mapを`$EV/objectmap-before/`、`$EV/objectmap-after/`へcopyする。
5. 同期を状態待ちにする。`snooze()`をgrepし、すべてを`waitForObject`、`waitForObjectExists`、`waitFor`へ置き換える。
   ```bash
   set -o pipefail
   grep -rn 'snooze(' "$SUITE" | tee "$EV/snooze-before.txt" | wc -l
   ```
   置換例（Python）:
   ```python
   clickButton(waitForObject(names.save_button, 20000))
   waitFor(lambda: findObject(names.status_label).text == "Saved", 20000)
   test.compare(findObject(names.status_label).text, "Saved")
   ```
   `waitForObject`のtimeoutはmillisecond指定で、既定は`testSettings.waitForObjectTimeout`に従う。置換後に`grep -rn 'snooze(' "$SUITE" | tee "$EV/snooze-after.txt" | wc -l`が0であることを確認する。残す場合は理由をcommentに書き、`decision-log.md`へ列挙する。
6. test dataと初期化を再現可能にする。各test caseの`main()`の冒頭で設定file、DB、作業directoryを初期化し、AUTを`startApplication("myapp")`で毎回起動する。前のtestのAUTへ`attachToApplication`で相乗りしない。AUTの設定を環境変数で切り替える場合は、`squishserver --config addAUT`で登録したpathをwrapper scriptにして環境変数を渡す。
7. 検証をscreenshot差分だけにしない。`test.vp`はverification pointを実行するAPIで、property VPもscreenshot VPも扱う。このうちscreenshot VPを`test.vp`で呼ぶ箇所は、`test.compare`でpropertyを検証したうえで、layoutやrenderingの確認が目的の箇所にだけ使う。screenshot VPがあるtestは、その目的を`test.log`で記録する。
8. 安定性を測る。`quality/test-automation-framework.md`の実行手順8に従い、同じsuiteをN回（既定20回）実行し、各runのJUnit reportからtest caseごとのfail数を集計する。
   ```bash
   N=20; for i in $(seq 1 "$N"); do
     timeout 2h squishrunner --host localhost --port 4322 --testsuite "$SUITE" \
       --reportgen xml3.4,"$EV/repeat/run-$i" --reportgen junit,"$EV/repeat/run-$i.xml" --exitCodeOnFail 1 \
       || echo "run $i exit=$?" >> "$EV/repeat-failures.txt"
   done
   python3 -I - "$EV/repeat" > "$EV/repeat-testcase-fail-counts.txt" <<'EOF'
   import sys, glob, collections, xml.etree.ElementTree as ET
   runs = collections.Counter(); fails = collections.Counter()
   for f in sorted(glob.glob(sys.argv[1] + "/run-*.xml")):
       for tc in ET.parse(f).iter("testcase"):
           name = tc.get("classname", "") + "::" + tc.get("name", "")
           runs[name] += 1
           if tc.find("failure") is not None or tc.find("error") is not None:
               fails[name] += 1
   for name in sorted(runs):
       print(f"{name} runs={runs[name]} failures={fails[name]}")
   EOF
   wc -l < "$EV/repeat-testcase-fail-counts.txt"   # 1以上であること
   ```
   SquishのJUnit reportの要素名（`testcase`、`failure`、`error`）は対象versionで生成したfileを開いて確認する。fail数の解釈と、suiteをctestから実行している場合の隔離（label `quarantine`）は`quality/test-automation-framework.md`の実行手順8のとおり。1回でも非決定的にfailしたtest caseは、原因が分かるまで隔離する。squishrunnerを直接呼ぶ場合は、隔離したtest caseを通常のjobの`--testcase`指定から外し（`--testcase`の有無は手順1の`squishrunner-help.txt`で確認する）、別jobで隔離したtest caseだけを実行してfail数を記録する。`suite.conf`の`TEST_CASES`から外す方式は、test caseを実行しなくなるのでfail率を追えないため使わない。`$EV/quarantine.md`へ`quality/test-automation-framework.md`の実行手順8と同じ列に`symptom`を足した`test case,fail数/N,jobs,方式,設定箇所file:line,解除手順,所有者,隔離期限,原因の仮説,symptom`を書く。`symptom`は観測した症状である。
9. CIでの実行と回収を設定する。CI設定の変更はuserの依頼範囲内で行う。
   ```bash
   timeout 4h squishserver --verbose > "$CI_PROJECT_DIR/squishserver.log" 2>&1 &
   timeout 2h squishrunner --host localhost --port 4322 --testsuite "$SUITE" \
     --reportgen xml3.4,"$CI_PROJECT_DIR/squish-report" --reportgen junit,"$CI_PROJECT_DIR/squish-junit.xml" \
     --exitCodeOnFail 1
   squishserver --stop
   ```
   headless CI runnerでは`xvfb-run -a --server-args="-screen 0 1920x1080x24"`でsquishserverとAUTを包む。`squish-report/`、`squish-junit.xml`、`squishserver.log`、AUTのstdout/stderrをCI artifactとして保存する。

## 判定基準
- pass: 手順3と同じsuiteが手順8のN回（既定20回）実行で全test caseのfail数0（`repeat-testcase-fail-counts.txt`が1行以上）、quarantine 0件、`snooze(`が0件または理由付きで列挙され、object mapの各entryが`objectName`/`id`/`name`/`type`/`container`のみで構成され、CI実行でreportとlogがartifactとして回収できる。flaky以外のfailはproduct bugとして別に記録する。
- fail: AUTがsquishserver経由で起動しない（`squishserver.log`に`AUT ... not found`またはwrapper libraryのload失敗がある）、またはSquish packageとQt major versionが一致していない。
- 未判定: license serverへ接続できず、Squishが起動しない（licenseの状態をuserへ確認する）。test case数が0。quarantineが1件以上ある。使ったflagが対象環境の`--help`に無い。
- 人が確認する3点:
  - `repeat-testcase-fail-counts.txt`の全行が`runs=20 failures=0`か。
  - （PMが確認できる点）`repeat-testcase-fail-counts.txt`のtest数が要約1行目のtest数と同じで、固定待ち（snooze）が残ったtestの数と理由が要約2行目に書かれているか。
  - `objectmap-after/`をgrepし、`text=`、`occurrence=`、座標を含むentryが残っていないか。

## 証拠
- `<evidence-root>/squish-test-automation/`に保存する。
  - `report-baseline/`、`report-baseline-junit.xml`、`repeat/run-*`、`repeat-failures.txt`、`repeat-testcase-fail-counts.txt`
  - `objectmap-before/`、`objectmap-after/`（`objects.map`または`names.py`）
  - `snooze-before.txt`、`snooze-after.txt`、`squishserver.log`、`squishrunner-help.txt`、`squishserver-help.txt`、AUTのstdout/stderr
  - `quarantine.md`（隔離したtest case、fail数/N、方式、解除手順、観測したsymptom）
- 必須の共通file: `environment.yaml`（Squish version、Qt version、display server）、`evidence.md`、`measurements.csv`（`metric`はpass_count、fail_count、fail_rate、run_time、`condition`にtest case名とN）、`decision-log.md`。

### 根拠（source位置）
- 検証状況: 未検証（Squishは商用toolで手元に無く、command、flag、report要素名は照合していない）。
- Squishは商用toolで、このPlaybookのcommand、flag、JUnit reportの要素名は手元で照合していない。対象環境の`squishrunner-help.txt`、`squishserver-help.txt`、生成したreport fileを根拠にし、参照したSquish documentationのURLと参照日を`evidence.md`へ書く。
- `QT_QPA_PLATFORM=vnc`の扱いとoffscreen/vncでのsoftware adaptation: `COMMON.md`の「証拠の保存」。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: AUT側に`objectName`を追加する必要があり、承認が得られない。CI設定の変更が依頼範囲外。licenseが無効。
- escalation: Squishのwrapper libraryがAUTのQt buildに対応していない（custom build Qt、static link、非対応platform）。組込みtargetやWestonで使うためのSquishのedition（Embedded等）の確認が要る。
- escalation: 複数のCIやbranchの結果を一元管理したい。Squish Test Centerと他のtest管理tool（JUnit reportを読むCIの機能等）を候補として人へ回す（`GLOSSARY.md`の「Qt Group製品（商用）とその公式page」）。評価licenseで作ったsuiteを製品のtestに使う場合は、その条件を契約書で確認する（判断は人）。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1〜3日（suiteのN回（既定20回）実行を含む）、人の指示と確認 4〜8時間、承認待ちの暦日 1〜5日（AUTへの`objectName`追加、CI設定、licenseの確認）。suite 1回の実行時間で大きく変わる（安定性の測定で20回実行する）。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=GUI testが安定して通るか（20回中のfailの数）、2行目=この作業が証明しないこと（testしていない操作）、3行目=本番との環境差（CIの画面環境と実機）、4行目=影響するtestの数とCI、5行目=工数と暦日、Squishのlicense費用の要否、6行目=risk上位3つ、7行目=このtestをCIに入れるか、判断者と期限、8行目=担当と次の報告日。
- 固有項目: 自動化したworkflow一覧、object map変更の要約、`snooze`置換の件数、test caseごとのfail数/N、quarantineしたtestと解除手順、CI実行手順とartifactのpath、`--help`で存在を確認できなかったflag。

## 次のPlaybook
- 20回実行で非決定的なfailが1つのtest caseにあった → `testing/investigate-test-failures.md`。複数のtest caseにあれば、suite全体の同期とdataの問題として手順4〜6を見直す。`repeat/`、`repeat-testcase-fail-counts.txt`、`quarantine.md`、`squishserver.log`を引き継ぐ。
- CI基盤（artifact保存、core dump、screenshot）が未整備 → `quality/test-automation-framework.md`。CI実行手順を引き継ぐ。
- 自動化するworkflowの選定からやり直す → `testing/ai-generated-gui-tests.md`。workflow一覧を引き継ぐ。
- screenshot差分で意味のあるregressionと無害な差を区別したい → `testing/ai-visual-regression-tests.md`。verification pointの一覧を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
