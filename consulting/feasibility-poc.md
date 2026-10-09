# Qtの実現性PoCを作る

## 目的
特定の技術的疑問を、本番と同じQt version・backend・target上の最小実装と測定で、事前に定めた基準に対してpass/failで判断できるようにする。

## 前提条件
- PoCが答える疑問と、pass/failの閾値をuserと合意している。閾値が決まらない場合は、agentが案を出してuserの合意を得るまで実装を始めない。
- PoC全体の時間上限（例: 1日、または作業step数）をuserと合意し、`decision-log.md`に書いている。合意が無い場合は実装を始めない。
- 本番と同じQt version、QPA plugin、graphics/media backend、主要dependencyにアクセスできる。一致させられない項目は制約として記録する。受注前で評価boardしか無い場合は、本番boardとの差（SoC、GPUとdriver、memory、display、Qt version、BSP）を`environment.yaml`に列挙し、その差を条件として結論を「条件付き」で報告してよいかをuserと合意してから始める。
- PoCはscratch directory内の新規projectとして作る。対象repositoryは変更せず、製品codeをcopyしない。interface定義などcopyが必要な場合はfile名と理由を記録する。
- 測定を行う場合、`PLAYBOOK-TEMPLATE.md`の規則どおりclock、試行回数、warm-up、分布を事前に決める。
- 顧客の仕様書、画面一覧、BSP資料をagentに読ませてよいかの確認記録（`COMMON.md`の「禁止」「承認が必要な操作」。確認した人の役割と日付）が`decision-log.md`にある。無い場合は、人が非機密に要約した入力（顧客名、製品のcodename、未発表hardwareの名前を一般化したもの）だけを渡し、原資料を読ませない。確認にかかる暦日を提案の計画に入れる。

## 入力
- 答えるべき疑問（1つ以上）と、各疑問の成功基準・失敗基準。
- PoC全体の時間上限。受注前の連鎖（`consulting/technical-discovery.md` → `embedded/bring-up-new-board.md` → このPlaybook → `consulting/estimate-qt-work.md`）では`START-HERE.md`の配分で決め、営業日10日なら3日を既定とする。
- 対象のQt version、Qt prefix（`QT_PREFIX`）、target platform、QPA、graphics backend、media backend。
- 製品の制約（memory上限、起動時間上限、frame rate、latency）。
- 前のPlaybook（`consulting/technical-discovery.md`、`consulting/estimate-qt-work.md`）から引き継ぐ`unknowns.md`、`work-breakdown.md`。
- 受注前の評価の結果: `embedded/bring-up-new-board.md`の`stage-results.md`（Stage 8（最小Qt Quick）まで）、`environment.yaml`、BSPのknown issues。

## 実行手順
1. 疑問、基準、時間上限を書く。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/feasibility-poc"; mkdir -p "$EV"
   POC="${SCRATCH:?}/poc"                     # PoCのsource directory。SCRATCHの既定はCOMMON.md
   BUILD="$SCRATCH/build-feasibility-poc"
   export PATH="${QT_PREFIX:?}/bin:$PATH"
   export QT_QPA_PLATFORM=offscreen           # COMMON.mdの規則。描画を見る場合はvnc:port=5901
   ```
   `$EV/questions.md`の列は、疑問、測る指標、単位、pass閾値、fail閾値、測定方法とする。
   「動くか」ではなく、「`QT_QPA_PLATFORM=eglfs`でQt 6.x上でvideo 1080p30を再生し、GUI threadのframe間隔p95が40 ms以下か」のように書く。
   開発PCで検証する間は`offscreen`か`vnc`を使い、描画はuserがVNC viewerで確認する。本番targetで測定する場合は`QT_QPA_PLATFORM`を本番のQPA（`eglfs`等）に置き換え、置き換えた値を`environment.yaml`に書く。offscreenとvncでの測定値は描画性能の判定に使わない。
   合意した時間上限と開始時刻を`decision-log.md`に書く。
2. 本番環境のQt versionを記録する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/feasibility-poc"
   QMAKE="${QT_PREFIX:?}/bin/qmake"; test -x "$QMAKE" || QMAKE=qmake6   # COMMON.mdのPATH規則
   "$QMAKE" -query QT_VERSION QT_INSTALL_PREFIX > "$EV/qt-version.txt" || echo "未判定: qmakeが無い" >> "$EV/qt-version.txt"
   ```
   本番と一致しない項目（Qt patch version、driver、kernel）を`environment.yaml`に「差分」として列挙する。backendの確認はstep 4のbuild後に行う。
3. scratch directoryにPoC projectを作る。
   CMakeの雛形（Qt 6.5以降、Qt 6.3/6.4、Qt 5.15）とversion別の注意（`SUPPORTS_UP_TO`とQt policy、`loadFromModule`の有無、resource prefix）は、`consulting/sample-program.md`のstep 3を使う。project名とtarget名を`sample`から`poc`に、QML moduleのURIを`Sample`から`Poc`に読み替え、`main.cpp`では`engine.loadFromModule("Poc", "Main");`（Qt 6.5以降）、Qt 6.3/6.4では`engine.load(QUrl(QStringLiteral("qrc:/Poc/Main.qml")))`で読み込む。build typeは本番と同じにするので、step 4の`-DCMAKE_BUILD_TYPE`を使う。
4. PoCをbuildし、backendを確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/feasibility-poc"; POC="${SCRATCH:?}/poc"; BUILD="$SCRATCH/build-feasibility-poc"
   cmake -S "$POC" -B "$BUILD" -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="${QT_PREFIX:?}" > "$EV/configure.log" 2>&1
   cmake --build "$BUILD" > "$EV/build.log" 2>&1; echo "exit=$?" > "$EV/build.exit"
   QSG_INFO=1 timeout 30s "$BUILD/poc" --quit-after-first-frame > "$EV/qsg-info.log" 2>&1
   echo "exit=$?" > "$EV/qsg-info.exit"     # 124はtimeoutによる終了で、起動成功を意味しない
   # 起動確認。開発PC（offscreen/vnc）では "Loading backend software" だけが出る
   # target: Qt 6.5以降は "Creating QRhi with backend <名前>"、Qt 6.0〜6.4とQt 5.15（QSG_RHI=1）は "Using QRhi with backend <名前>"、Qt 5.15のOpenGLは "GL_RENDERER:"
   grep -E '(Creating|Using) QRhi with backend|GL_RENDERER:|Loading backend software' "$EV/qsg-info.log"
   grep -c 'poc: first frame' "$EV/qsg-info.log"
   ```
   `--quit-after-first-frame`はPoC側で実装するoptionの例である。最初の`QQuickWindow::frameSwapped`で`qInfo("poc: first frame")`を出し、`QCoreApplication::quit()`を呼ぶ形で実装する。
   `poc: first frame`が0件の場合は、PoCが描画に到達していないので、backendの確認を「未判定」とし、以降の測定に進まない。
   開発PC（offscreen/vnc）ではQt Quickは必ずsoftware adaptationで描くので（`COMMON.md`）、`QRhi with backend`と`GL_RENDERER:`は必ず0件になる。開発PCでの起動確認は`Loading backend software`か、PoCに`QGuiApplication::platformName()`を1回出力させるprobeで行い、backendが本番と一致するかの判定は対象外とする（`architecture/review-threading.md`のstep 8と同じ扱い）。本番targetではbackend生成logの行を`environment.yaml`に記録し、本番と同じbackendであることを確認する。targetでbackend生成logが0件の場合はpassにしない。
   backendを本番に合わせるには`QSG_RHI_BACKEND=opengl`（または`vulkan`、`d3d11`、`metal`）を使う。Qt 5.15では`QSG_RHI=1`を同時に設定したときだけ有効である。
   `CMAKE_BUILD_TYPE`は本番と同じにする。Debug buildで性能を測らない。
5. 疑問に答えるのに必要な最小経路だけ実装する。
   実装中に、`questions.md`のどの疑問にも寄与しないfileや機能を見つけたら削除する。
   製品の要件（design、localization、settings、error dialog）は入れない。入れる場合は、疑問に必要な理由を`decision-log.md`に書く。
   実装を変えたら、step 4のbuildと`poc: first frame`の確認をやり直す。
6. 測定を行う。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/feasibility-poc"; BUILD="${SCRATCH:?}/build-feasibility-poc"
   for i in $(seq 1 33); do
     /usr/bin/time -f '%e %M' -o "$EV/time-$i.txt" timeout 60s "$BUILD/poc" --quit-after-first-frame > "$EV/run-$i.log" 2>&1
     echo "$i exit=$?" >> "$EV/runs.exit"
   done
   ```
   `/usr/bin/time -f '%e %M' -o <file>`はGNU timeの経過秒とmax RSS（KB）をfileへ出す。
   最初の3回をwarm-upとして捨て、残り30回を使う。exitが0でない回と、`run-$i.log`に`poc: first frame`が無い回は、測定値に使わず、件数を記録する。
   raw sampleを`measurements.csv`へ書き、列は`COMMON.md`の`metric,unit,run,value,condition,stat,timestamp`とする。raw sampleの行は`stat`を`raw`とし、集約値の行は`p50`、`p95`、`max`とする。
   p95はnearest-rank法（小さい順にceil(0.95 × n)番目）で求める。n=30では29番目の値になる。有効なrunが20未満になった場合、p95は最大値と一致するので、`max`として記録し、p95としては報告しない。
   2つの条件（backend、設定）の差を判断に使う場合は、`COMMON-QT.md`の「修正の採否の2段階」に従う。2条件の分布が重ならず中央値の比が10倍以上なら、各10 run（既定。最低5 run）で判断してよい。値は`measurements.csv`、判断は`decision-log.md`に書く。差が小さい場合は各30 run以上を取り、Mann-Whitney U検定で次のcommandで判定して出力2行を`decision-log.md`に貼る。`PLAYBOOKS`はこのPlaybook集のroot directoryである。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/feasibility-poc"
   python3 -I "${PLAYBOOKS:?}/scripts/compare_runs.py" "$EV/measurements.csv" <metric> raw <条件A> <条件B> | tee -a "$EV/compare.txt"
   ```
   frame間隔は`QSG_RENDER_TIMING=1`（Qt 5/6）の出力か、PoC内の`QElapsedTimer`（monotonic clock）で測る。
   latencyは`QElapsedTimer`で入力eventの受信から描画完了までを測り、`QElapsedTimer::isMonotonic()`が`true`であることを記録する。
7. 互換性と条件差を確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/feasibility-poc"; BUILD="${SCRATCH:?}/build-feasibility-poc"
   # Qt 6のQT_DEBUG_PLUGINSはqtlogging.iniやQT_LOGGING_RULESのruleに上書きされるので、ruleを明示し、読み込まれたrule fileをQT_LOGGING_DEBUG=1で記録する
   QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 QT_LOGGING_RULES="qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.plugin.debug=true" \
     timeout 30s "$BUILD/poc" --quit-after-first-frame > "$EV/plugins-run.log" 2>&1
   # 判定はscripts/check_plugin_load.sh（COMMON-QT.mdの「plugin loadの判定」）。exit 0=pass、1=fail、2=未判定
   QPA="${QT_QPA_PLATFORM:?}"; QPA="${QPA%%:*}"     # vnc:port=5901 → vnc
   QT_VER=$(head -n 1 "$EV/qt-version.txt" | sed 's/^QT_VERSION://')   # 例: 6.8.3、5.15.19（step 2は2項目を問うので「QT_VERSION:」が付く）
   sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" "$EV/plugins-run.log" "$QPA" "$QT_VER" > "$EV/plugins.log"; echo "check=$?" >> "$EV/plugins.log"
   QT_QPA_PLATFORM=offscreen timeout 30s "$BUILD/poc" --quit-after-first-frame > "$EV/offscreen.log" 2>&1; echo "exit=$?" > "$EV/offscreen.exit"
   ```
   本番のQPAで`plugins.log`が`result=pass`（`check=0`）であることを確認する。`result=fail`はfail、`result=undetermined`（ruleが効いていない、起動していない等）は「未判定」とする。独自のgrepでpassにしない。
   `QT_DEBUG_PLUGINS=1`の`loaded library`の語順は、Qt 5.15〜6.3が`loaded library "<path>"`、Qt 6.4以降が`"<path>" loaded library`である。scriptは両方を受け、`unloaded library`の行を除外する。
   headless環境ではoffscreenで動作確認するが、描画性能の測定値には使わない。
8. 各疑問をpass/failで判定する。
   測定値がpass閾値を満たせばpass、fail閾値を超えればfail、どちらでもなければ「未判定」とし、閾値の見直しか追加測定をuserに提案する。
9. PoCが証明しないことを書く。
   除外した製品要件、本番との環境差、測定しなかった条件（長時間実行、低温・高温、低速storage）を`$EV/limitations.md`に列挙する。
10. 再現手順を`README.md`としてPoC directoryに書き、PoCを証拠へcopyする。
    build command、実行command、環境変数、期待する出力（`poc: first frame`とbackend生成log）、測定手順を書く。
    ```bash
    EV="${EVIDENCE_ROOT:?}/feasibility-poc"; POC="${SCRATCH:?}/poc"
    mkdir -p "$EV/poc" && cp -r "$POC"/. "$EV/poc/"
    ```
11. failか未判定の疑問があれば、PMが次を決めるための選択肢を`$EV/options.md`に書く。
    案は、要件の緩和（閾値や画面の仕様を変える）、別の方式（別のQt moduleや描画方式、hardwareの変更）、商用module・商用toolの利用、追加のPoC、中止の5つとし、該当しない案は理由を書いて残す。
    各案に、追加工数の桁（数人日／数人週／数人月）、外部費用の有無（要／不要／未確定）、顧客に見える違い、確かめに要る作業を書く。追加工数は詳細な見積もりではなく、詳細は`consulting/estimate-qt-work.md`で出すと書く。案を選ぶのはPMであり、agentは技術的な理由に限って推奨を書く。商用moduleの案のlicense判断は人へ回す。商用module・商用toolの案には、評価licenseは10日で製品開発には使えないこと（公開FAQ。`GLOSSARY.md`の「OSSから商用への切り替え」）と、PoCの成果を製品へ移す前にlicenseを確定することを書く。

## 判定基準
- pass: `questions.md`の各疑問にpass/fail/未判定が付き、測定を伴う疑問のraw sampleと集約値が`measurements.csv`にあり、step 4で起動確認（targetではbackend生成log、開発PCでは`Loading backend software`かprobeの`platformName()`）と`poc: first frame`を確認している。開発PCではbackendが本番と一致するかの判定は対象外である。
- pass: 条件差を判断に使った疑問には、差が大きい場合は各条件の範囲と中央値、差が小さい場合は`compare.txt`の出力2行が`decision-log.md`にある。
- pass: PoCが別のcleanなshellで`README.md`の手順どおりにbuildと実行ができる。
- fail: 本番と同じQt major versionかQPAを用意できず、疑問に対する測定が本番条件を代表しない。ただし評価boardで行うことをuserと合意し、本番boardとの差を`environment.yaml`に列挙し、差が結果を変えうる疑問ごとにその差を`limitations.md`に書いた場合は、failにせず「条件付き」の結論として報告してよい（条件は「本番boardで＿＿を確かめること」の形で書く）。
- 未判定: 測定値がpass閾値とfail閾値の間にある場合。追加の試行や条件固定（CPU governor、background load）を提案する。
- 未判定: 差が小さい条件差の判断で、有効なrunが30未満のため`COMMON-QT.md`の「修正の採否の2段階」の検定を適用できない場合（`compare_runs.py`は`未判定`を出す）。
- 人が確認する3点:
  - `questions.md`の各閾値に、出典（製品要求、規格）か「経験則による仮置き。userと合意」のどちらかが書かれているかを見る。
  - （PMが確認できる点）`questions.md`の疑問の数と、pass・fail・未判定の数の和が一致するか。failと未判定の疑問の数だけ`options.md`に選択肢の表があり、「条件付き」の結論には条件と確かめる担当が書かれているか。
  - `measurements.csv`のraw sampleの行数（warm-up 3回を除いて30回）と、除外したrunの件数（`runs.exit`）を見る。`environment.yaml`の「差分」も読み、開発PCで測った値が描画性能の判定に使われていないかを見る。

## 証拠
- `<evidence-root>/feasibility-poc/questions.md`: 疑問、指標、閾値、判定。
- `<evidence-root>/feasibility-poc/limitations.md`: PoCが証明しないこと。
- `<evidence-root>/feasibility-poc/options.md`: failと未判定の疑問ごとの選択肢、追加工数の桁、外部費用、顧客に見える違い（該当する場合）。
- `<evidence-root>/feasibility-poc/poc/`: PoCのsourceと`README.md`（scratchからcopy）。
- `<evidence-root>/feasibility-poc/qsg-info.log`、`plugins.log`、`time-*.txt`、`run-*.log`、`runs.exit`、`compare.txt`。
- 必須の共通file: `environment.yaml`（本番との差分を含む）、`evidence.md`、`measurements.csv`、`decision-log.md`（時間上限を含む）。

### 根拠（source位置）
- 検証状況: command実行済み（Qt 6.11.2、offscreen）。
- CMakeの雛形とversion別の注意（`QT_SUPPORTED_MIN_CMAKE_VERSION_FOR_USING_QT_SHARED`、Qt policy、`REQUIRES`、`loadFromModule`、resource prefix）の根拠: `consulting/sample-program.md`の「根拠」。
- `QT_DEBUG_PLUGINS`の文言: 成功は5.15.19 qlibrary.cpp:587、6.10.2 qlibrary.cpp:537-540（6.5.3:524-526、6.8.3〜6.10.2:538-540）。失敗は5.15.19 qlibrary_unix.cpp:281、6.10.2 qlibrary.cpp:540、qlibrary_unix.cpp:245。Qt 6.11.2の出力に`unloaded library`の行が混ざることを確認した。`"<path>" loaded library`の語順はv6.4.0 qtbase qlibrary.cpp:520から。plugin loadの判定規則は`scripts/check_plugin_load.sh`の冒頭comment。
- 起動確認の文言: `Using QRhi with backend`は5.15.19 qsgrhisupport.cpp:197、v6.4.0 qtdeclarative 同:147（v6.5.0から`Creating`）、`GL_RENDERER:`は5.15.19 qsgdefaultcontext.cpp:169、`Creating QRhi with backend`は6.5.3 qsgrhisupport.cpp:1103、6.8.3 同:1130、6.9.3/6.10.2 同:1134、`Loading backend software`は6.10.2 qsgcontextplugin.cpp:127。Qt 6.11.2のoffscreenで`QRhi with backend`が0件、`Loading backend software`だけが出ることを確認した。`QSG_RHI_BACKEND`（Qt 5.15）は5.15.19 qsgrhisupport.cpp:147-148。vnc portの指定は5.15.19 qvncintegration.cpp:65、6.10.2 同:30。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: 疑問の閾値または時間上限についてuserと合意できない。本番と同じbackendやhardwareを用意できず、userが代替条件を認めない。step 1で合意した時間上限に達した。
- escalation: GPUやvendor driver固有の挙動が結果を左右し、PoCでは切り分けられない。結果が商用Qt moduleの有無で変わり、license判断が必要になる。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 合意した時間上限の範囲（例: 1〜3日）、人の指示と確認 1〜3人日（閾値の合意、targetでの確認、結果のreview）、承認待ちの暦日 数日〜2週間（評価boardの手配、target操作と顧客資料の確認）。

## 成果物
- `COMMON.md`の報告8項目。
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替えは次のとおり。
  1. 結論: できる／できない／条件付きでできる、と確度。
  2. 「PoCが証明しないこと」（`limitations.md`の要点）。
  3. 「本番との環境差」（評価boardか本番boardか、Qt version、GPU driver。開発PCで測った値を性能の判断に使っていないこと）。
  4. 影響範囲: 結論が依存する製品要件と、商用moduleを使う場合のlicense上の懸念と確認の段階。
  5. PoCに使った工数と暦日、次の段階（見積もり、追加PoC、本番boardでの確認）の工数の桁と外部費用の要／不要／未確定。
  6. risk上位3つ（本番で結論が変わりうる条件）。
  7. 決めてほしいこと: failと未判定があれば`options.md`の案、推奨と理由、判断者、期限。
  8. 担当、評価boardや本番boardの入手とvendorへの問い合わせの回答期限、次の報告日。
- 実行可能なPoCと再現手順。
- 疑問ごとの判定と測定値（raw sampleの扱い、p50/p95またはmax、試行回数、条件）。
- 本番との環境差と、PoCが証明しないこと。
- failか未判定の場合の選択肢（`options.md`）。
- 根拠付きの実現性判断。「できる／できない／条件付きでできる」のいずれかと、条件。

## 次のPlaybook
- 判定がpassか条件付きで製品実装に進む場合は`consulting/estimate-qt-work.md`へ移る。`questions.md`、`measurements.csv`、条件付きの場合は`limitations.md`の条件を引き継ぐ。
- 判定がfailの場合は、PMが`options.md`から選んだ案に応じて、閾値を変えて再判定するか、別方式で追加PoCを行うか、`consulting/estimate-qt-work.md`で選んだ案を見積もる。
- 判定が未判定で性能が論点の場合は`performance/performance-investigation.md`へ移る。PoCと`measurements.csv`を引き継ぐ。
- PoCでQt本体の不具合が疑われ、`debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合は`debugging/investigate-qt-framework-bug.md`へ移る。version条件は、同じLTS系列の最新patch release（商用を含む）で再現すること。公開trackerへ出すには最新releaseかdevでの再現も要る。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。PoCが製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。
- PoCを診断用sampleとして残す場合は`consulting/sample-program.md`へ移る。PoC sourceと`README.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
