# Qt問題の最小reproducerを作る

## 目的
製品codeやassetに依存せず、Qt SDKだけでbuild・実行でき、問題だけが残るstandalone project（QMLだけで再現する場合は`qml` runtimeで実行できるQML file 1つ）を作る。形式はReporting Bugs（https://wiki.qt.io/Reporting_Bugs 、2026-10-14参照）の推奨に合わせる。最小reproducerはStandard Supportが求める「minimal reproducer applications」（`GLOSSARY.md`の「Support Center」）にも合うので、commercial licenseeがSupport Centerへ出す材料にもなる。

## 前提条件
- 問題が製品applicationで再現し、再現手順が`evidence.md`に記録されている。再現していない場合は、先に該当する`debugging/*` Playbookで再現率を計測する。
- 対象Qt versionのSDK（installer版または自前build）と、そのQt versionが要求するCMakeがある。Qt 6では、CMakeの最低versionを対象Qtの`qtbase/.cmake.conf`の`QT_SUPPORTED_MIN_CMAKE_VERSION_FOR_USING_QT_SHARED`で確認する（6.10.2は`"3.22"`）。Qt 5.15でqmakeしか無い場合は`.pro`で同じ構成を作る。
- 製品repositoryは変更しない。reproducerはscratch directoryまたはuser指定のdirectoryに作る。
- 製品のasset、文字列、識別子をreproducerへ持ち込まない。必要なものは置き換える。
- 製品code由来の行を含むreproducerを公開tracker/Gerritへ出すかどうかはuserが決める。userが組織に属する場合は、userの承認に加えて`COMMON.md`の「承認が必要な操作」にある組織の承認（上長、法務・知財、必要なら顧客とSoC vendor）の記録が要る。このPlaybookは開示可否の承認を記録するところまでを行い、投稿はしない。
- memory leakのreproducerでは、step 1の判定方法を「周期ごとの増分」にする。前Playbook（`debugging/investigate-memory-leak.md`）と同じ周期の定義で、増分`g_i > 0`が3試行で再現することと、増分に対応するallocation stack（heaptrackの周期ごとの差分）を残す。leakの報告には、この最小reproducerでの周期ごとの増分（3試行）とheaptrackの差分を添える。終了時のLSan報告だけでは報告しない。LSanはprocess寿命で一度だけ確保されるallocation（Qtのglobal static、fontconfig、Mesa）も終了時に報告するからである。

## 入力
- 前Playbook（`debugging/investigate-qt-framework-bug.md`等）の報告と、`environment.yaml`、`evidence.md`、`measurements.csv`。
- 再現手順、再現率、再現に関わると分かっているcode位置（QML file、class、signal）。
- 問題を観測する方法（crash、assert、log文言、描画結果、数値）。
- Qt 5とQt 6の両方で確認する必要があるか（user指示。未指定ならQt 6のみ）。
- 対象QtのSDK path（例: `QT_PREFIX=/opt/Qt/6.8.1/gcc_64`）。
- targetのQPAとgraphics backend（例: target機器のeglfs + OpenGL ES、Wayland compositor上のwayland）と、target機器かhostの画面で実行できるか。

## 実行手順
1. 出力先と変数を初期化し、判定方法を1つの観測可能な出力に固定する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/prepare-minimal-reproducer"; mkdir -p "$EV"
   : "${SCRATCH:?}" "${QT_PREFIX:?}"              # 絶対path
   REPRO="$SCRATCH/repro"; REPRO_BUILD="$SCRATCH/repro-build"; mkdir -p "$REPRO"
   ```
   crashならexit codeとbacktrace、挙動なら`qWarning()`等のlog文言、描画なら`QQuickWindow::grabWindow()`の画像の特定pixel値、leakなら同じ操作をN周期繰り返したときの周期ごとのRSSかheaptrackの確保量の増分にする。判定方法を`$EV/reduction-log.md`の先頭に書く。
2. standalone projectの骨格を作る。先に、QML file 1つを`qml` runtimeで実行して再現するかを確かめる。Reporting Bugsは「If a single QML file is sufficient to reproduce the bug using the qml runtime (e.g. qml myfile.qml), just attach that.」としている。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=offscreen timeout 60 "$QT_PREFIX/bin/qml" "$REPRO/Main.qml" > "$EV/qml-runtime.log" 2>&1; echo "exit=$?"
   "$QT_PREFIX/bin/qml" --version | tee -a "$EV/qml-runtime.log"
   ```
   QML単体で再現する場合は、reproducerを`Main.qml` 1つと`README.md`にし、以降のstepの`"$REPRO_BUILD/repro"`を`"$QT_PREFIX/bin/qml" "$REPRO/Main.qml"`に読み替え、CMakeの骨格とstep 11のbuildは省く。Qt versionは`qml --version`の出力を`README.md`に書く。C++が必要な場合は次の骨格にする。version別の注意（6.8以降の`SUPPORTS_UP_TO`等）は`consulting/sample-program.md`のstep 3を参照する。Qt 6.5以降は次のとおりにする。
   ```cmake
   cmake_minimum_required(VERSION 3.22)   # 対象Qtの .cmake.conf の値に合わせる
   project(repro LANGUAGES CXX)
   set(CMAKE_CXX_STANDARD 17)
   find_package(Qt6 REQUIRED COMPONENTS Core Gui Quick)
   qt_standard_project_setup(REQUIRES 6.5)
   qt_add_executable(repro main.cpp)
   qt_add_qml_module(repro URI Repro VERSION 1.0 QML_FILES Main.qml)
   target_link_libraries(repro PRIVATE Qt6::Quick)
   ```
   project名と実行file名は作業中は`repro`とし、bug reportの番号が決まった後にstep 13で`QTBUG-<番号>`へ改名する。`main.cpp`は最初に`qDebug() << "Qt" << QT_VERSION_STR << "runtime" << qVersion();`でcompile時とrun時のQt versionを出力し（Reporting Bugs「Start by outputting the Qt version by qDebug() << QT_VERSION_STR」）、windowを作る場合はwindow titleにも`QT_VERSION_STR`を入れる。そのうえで`QGuiApplication`と`QQmlApplicationEngine`を作り、`engine.loadFromModule("Repro", "Main")`（6.5以降）でQMLを読むだけにする。`REQUIRES 6.5`を付けるとQTP0001がNEWになり、resource prefixが`/qt/qml`になる。`REQUIRES`が無いとpolicyの判定versionが6.0.0になり、prefixは`/`のままなので、`qrc:/qt/qml/Repro/Main.qml`は存在しない。
   - Qt 6.3〜6.4: `REQUIRES`は6.5からの引数なので、`qt_standard_project_setup()`だけを書き、`engine.load(QUrl(QStringLiteral("qrc:/Repro/Main.qml")))`で読む。
   - Qt 6.2: `qt_standard_project_setup`は6.3からのcommandなので、この骨格の対象外とし、step 3の書き方を使う。
   - Widgetsの問題なら`Quick`を`Widgets`に替え、QML関連の行を消す。
3. Qt 5とQt 6の両方で確認する場合と、Qt 6.2の場合は、version非依存の書き方にする。
   ```cmake
   cmake_minimum_required(VERSION 3.16)   # Qt 6で使う場合は対象Qtの .cmake.conf の値に上げる
   project(repro LANGUAGES CXX)
   set(CMAKE_CXX_STANDARD 17)
   set(CMAKE_AUTOMOC ON)
   set(CMAKE_AUTORCC ON)
   find_package(QT NAMES Qt6 Qt5 REQUIRED COMPONENTS Core)
   find_package(Qt${QT_VERSION_MAJOR} REQUIRED COMPONENTS Core Gui Quick)
   add_executable(repro main.cpp qml.qrc)
   target_link_libraries(repro PRIVATE Qt${QT_VERSION_MAJOR}::Quick)
   ```
   QMLは`qml.qrc`に入れ、`engine.load(QUrl(QStringLiteral("qrc:/main.qml")))`で読む。`main.cpp`の先頭で`QT_VERSION_STR`と`qVersion()`を出力するのはstep 2と同じである。C++の差は`#if QT_VERSION >= QT_VERSION_CHECK(6, 0, 0)`で分ける。Qt 5.15の`qt_add_qml_module`は使えない。
4. 製品から再現に関わる部分だけを写し、buildして再現することを確認する。写した行の出所（製品のfile:line）を`$EV/copied-from-product.md`に記録する。この記録はstep 9の開示可否の判断に使う。
   ```bash
   cmake -S "$REPRO" -B "$REPRO_BUILD" -DCMAKE_PREFIX_PATH="$QT_PREFIX" 2>&1 | tee "$EV/configure.log"
   cmake --build "$REPRO_BUILD" 2>&1 | tee "$EV/build.log"; echo "build exit=${PIPESTATUS[0]}"
   QT_QPA_PLATFORM=offscreen QT_LOGGING_RULES="qt.qpa.*=true" timeout 60 "$REPRO_BUILD/repro" > "$EV/first-run.log" 2>&1; echo "exit=$?"
   ```
   `exit=124`はtimeoutであり、判定方法に従って再現か非再現かを別に判定する。Qt 5.15でqmakeを使う場合は`"$QT_PREFIX/bin/qmake" -o "$REPRO_BUILD/Makefile" "$REPRO/repro.pro" && make -C "$REPRO_BUILD"`にする。再現しない場合は写した範囲を広げ、再現するまで`reduction-log.md`に試行を書く。製品と同じQt build（自前buildやvendor Qt）で確認したかを`environment.yaml`に書く。
5. 二分法で削減する。削減1回ごとに「削ったもの」「再現したか」「所要時間」を`reduction-log.md`に1行書く。
   - QML: Itemの半分を削り、再現しなければ戻して残りの半分を削る。
   - C++: class、signal/slot接続、thread、timerを1つずつ外す。
   - asset: 画像は`Rectangle`、fontはdefault、動画やmodelは固定値へ置き換える。
   - 依存: 製品libraryへの`find_package`/`target_link_libraries`をすべて外す。
   削ってもmain.cpp 1 fileとQML 1 fileになるまで続ける。削ると再現しなくなる要素は、その要素名を`reduction-log.md`に「必須」と書く。
6. 環境依存を切り分け、再現率を測る。先に症状で順序を決める。
   - 症状が描画、GPU、render thread、eglfs/KMS、compositorに関わる場合: 開発PCの3条件は省き、下の「targetのQPAとbackendで20回」を先に行う。offscreenとvncはsoftware adaptationで描くので、この種の症状の再現環境にならない（`COMMON.md`の「証拠の保存」）。省いたことと理由を`decision-log.md`に書く。開発PCで回すのは、targetで再現した後に、windowを作らない部分の切り分けが要る場合だけにする。
   - windowを作らない症状と論理的な挙動（model、signal順序、文字列処理、file/network処理）: 開発PCの3条件を先に行い、その後でtargetで確かめる。
   開発PCの3条件は次のとおりで、各条件で20回実行する。
   ```bash
   for cond in "QT_QPA_PLATFORM=offscreen" "QT_QPA_PLATFORM=vnc:port=5901" "QT_QPA_PLATFORM=offscreen QSG_RENDER_LOOP=basic"; do   # 開発PCでの切り分け
     for i in $(seq 1 20); do
       tag=$(echo "$cond" | tr ' =:' '___')
       env $cond timeout 60 "$REPRO_BUILD/repro" > "$EV/run-$tag-$i.log" 2>&1
       echo "repro,count,$i,$?,$cond,raw,$(date -Is)" >> "$EV/measurements.csv"
     done
   done
   ```
   開発PCでの起動は`COMMON.md`の規則に従う。hostの画面（xcb、wayland）を使わない。logだけで判定できる場合は`offscreen`、描画を見る必要がある場合は`vnc`（userがVNC viewerで`localhost:5901`を見る）を使う。offscreenとvnc pluginではQt Quickはsoftware adaptationで描く（`COMMON.md`の「証拠の保存」、`GLOSSARY.md`の「software adaptation」）。上の3条件はこのため開発PCでの切り分けであり、bug reportの再現環境にはならない。
   続けて、targetのQPAとbackendで同じreproducerを20回実行する。target機器（eglfs、wayland）か、userがhostの画面の使用を許可した場合のxcb、waylandで行い、条件名（例: `QT_QPA_PLATFORM=eglfs QSG_RHI_BACKEND=opengl`）を`condition`列に書く。target機器への接続とdeployは`COMMON.md`の承認が必要な操作である。`vncgl`のようにupstreamのQtに無いQPA pluginは、開発PCで描画を確かめる補助にだけ使い、`measurements.csv`の再現条件にもreproducerの`README.md`にも書かない。targetで実行できなかった場合は、`README.md`と`evidence.md`に「targetのQPAでは未検証」と書き、`upstream/prepare-qt-bug-report.md`ではDescriptionの`Environment:`に`reproduced only with QT_QPA_PLATFORM=<plugin>`と書く前提で引き継ぐ。
   `measurements.csv`の列は`COMMON.md`の`metric,unit,run,value,condition,stat,timestamp`で、`value`にはexit codeを書く。再現か非再現かは判定方法に従って各runのlogから判定し、条件ごとの再現回数を`evidence.md`に書く。`QSG_RHI_BACKEND`はQt 6では常に有効で、Qt 5.15では`QSG_RHI=1`のときだけ有効である。`QSG_RENDER_LOOP`はQt 5.15とQt 6の両方で使える。
7. 環境を記録する。
   ```bash
   "$QT_PREFIX/bin/qtpaths" --qt-version            # Qt 6
   "$QT_PREFIX/bin/qmake" -query QT_VERSION         # Qt 5.15（Qt 6はqmake6の場合もある）
   c++ --version | head -1
   uname -srm; head -2 /etc/os-release
   QT_QPA_PLATFORM=offscreen QSG_INFO=1 QT_LOGGING_RULES="qt.qpa.*=true;qt.scenegraph.general=true" timeout 60 "$REPRO_BUILD/repro" 2> "$EV/repro-env.log"; echo "exit=$?"
   ```
   targetで実行した場合は、target上で`qtdiag`と、`QSG_INFO=1`付きのreproducerの出力も取り、`$EV/target-env.log`に保存する。出力を`environment.yaml`に書き、`repro-env.log`と`target-env.log`をmaskする。SoC、BSP、未発表hardwareの名前とversion、NDA下のvendor driverの情報（`GL_RENDERER`、`GL_VERSION`、`qtdiag`のGPU行）は、`COMMON.md`の「秘密情報のmask」に従い「ARM Mali系GPU」のように一般化した写しを公開用に別に作り、一般化した旨を`README.md`に書く。一般化前のfileはevidence directoryにだけ置く。
8. 製品依存を点検する。
   ```bash
   grep -rn -i -E "<製品名>|<顧客名>|<codename>|<SoC名>|<BSP名>|<vendor名>" "$REPRO" > "$EV/product-names.txt"; echo "names grep exit=$?"       # 1=hit無し
   grep -rn -E "#include <.*_p\.h>|private/" "$REPRO" > "$EV/private-headers.txt"; echo "private grep exit=$?"    # 1=hit無し
   grep -rn -c "" "$REPRO" --include='*.cpp' --include='*.qml' | head   # 点検対象のfileがあること
   ```
   grepの対象fileが0件の場合は点検していないので、passにしない。名前のgrepがhitした行は置き換える。private headerが必須なら、その理由（使うprivate APIと、public APIで代替できない理由）を`README.md`に書く。
9. 製品code由来の行の開示可否をuserに承認してもらう。名前のgrepは固有名詞しか検出できず、写したcodeの権利は判定できない。`copied-from-product.md`と、reproducerの全fileの一覧をuserへ示し、公開tracker/Gerritへ出してよいかを確認する。承認者、日時、発言の引用を`decision-log.md`に書く。userが組織に属する場合は、組織の承認（`COMMON.md`の「承認が必要な操作」）の承認者と日付も書き、無ければ承認済みとして扱わない。承認が得られない行は、Qt APIだけで書き直すか、書き直せなければ非公開のまま扱う。
10. `README.md`を書く。build command、実行command、期待結果、実際の結果、再現率（`measurements.csv`の条件ごとの試行回数と再現回数）、確認したQt version/platform/compiler/backend、必須要素、private headerを使う場合はその理由を書く。
11. 別環境でbuildできることを確認する。README.mdを含むreproducerのdirectoryを別の場所にcopyし、製品treeを参照せずにbuildする。
    ```bash
    cp -r "$REPRO" "$SCRATCH/repro-standalone"
    cmake -S "$SCRATCH/repro-standalone" -B "$SCRATCH/repro-standalone-build" -DCMAKE_PREFIX_PATH="$QT_PREFIX" && cmake --build "$SCRATCH/repro-standalone-build"; echo "exit=$?"
    test -f "$SCRATCH/repro-standalone/README.md" && echo "README present"
    ```
12. archiveを作る。
    ```bash
    set -o pipefail
    tar -czf "$EV/repro.tar.gz" -C "$SCRATCH" repro-standalone
    tar -tzf "$EV/repro.tar.gz" | tee "$EV/repro-tar-list.txt"
    grep -c "README.md" "$EV/repro-tar-list.txt"    # 1以上
    ```
13. bug reportの番号が決まった後（`upstream/prepare-qt-bug-report.md`で投稿した後）に、directory名、project名、実行file名、archive名を`QTBUG-<番号>`へ揃える。Reporting Bugsは「The archive has to contain a directory also named exactly like the bug report, containing a Qt project named like the bug report as well.」としている。
    ```bash
    N=QTBUG-<番号>
    cp -r "$SCRATCH/repro-standalone" "$SCRATCH/$N"
    sed -i "s/\brepro\b/$N/g" "$SCRATCH/$N/CMakeLists.txt" "$SCRATCH/$N/README.md"   # Qt 5.15のqmakeは repro.pro を $N.pro に改名する
    cmake -S "$SCRATCH/$N" -B "$SCRATCH/$N-build" -DCMAKE_PREFIX_PATH="$QT_PREFIX" && cmake --build "$SCRATCH/$N-build"; echo "exit=$?"
    tar -czf "$EV/$N.tgz" -C "$SCRATCH" "$N"; tar -tzf "$EV/$N.tgz" | head
    ```
    改名後もbuildでき、archiveにbuild treeが含まれないことを確認する。QML単体の場合はfile名を `$N.qml` にする。

## 判定基準
- pass: reproducerが製品treeを参照せずにbuildでき、`README.md`の手順で問題が再現し、条件ごとの再現回数が`measurements.csv`と`evidence.md`にある。
- pass: source fileがmain.cpp 1 fileとQML 1 file（または`.cpp` 2 file以内）で、削れない要素がすべて「必須」として記録されている。
- pass: step 8の名前のgrepがhit無し（exit 1）で、private headerのgrepもhit無し、またはhitしたprivate headerごとに必須の理由が`README.md`にある。
- pass: 製品code由来の行が無い、またはその開示可否についてuserの承認記録（userが組織に属する場合は組織の承認者と日付を含む）が`decision-log.md`にある。
- pass: leakのreproducerでは、周期ごとの増分`g_i > 0`が3試行で再現した記録が`measurements.csv`にあり、heaptrackの周期ごとの差分が保存されている。
- pass: `repro-tar-list.txt`に`README.md`がある（QML単体の場合は`.qml` file 1つと`README.md`）。
- pass: `main.cpp`が`QT_VERSION_STR`と`qVersion()`を出力する、またはQML単体で`qml --version`の出力が`README.md`にある。
- pass: targetのQPA/backendでの再現回数が`measurements.csv`にある。無い場合は`README.md`に「targetのQPAでは未検証」と書かれている。
- pass: 症状が描画、GPU、render thread、eglfs/KMS、compositorに関わる場合に、開発PCの3条件を省いたか先にtargetで行ったかと、その理由が`decision-log.md`にある。
- fail: 削減の結果、再現しなくなり、戻しても再現しない（再現が環境やtimingに依存している）。再現率と条件を報告する。
- 未判定: 製品のprivate libraryやvendor Qtのpatchが「必須」に残る。製品非依存にできない理由を報告し、`upstream/prepare-qt-bug-report.md`ではなく人へ相談する。
- 未判定: userが開示可否を決めていない。公開の場へ出す前提のPlaybookへは移らない。
- 未判定: leakで、終了時のLSan報告しか無く、周期ごとの増分が最小reproducerで再現していない。Qt本体のleakとして`upstream/prepare-qt-bug-report.md`へは移らない。
- 人が確認する3点:
  - `README.md`の手順を自分で1回実行し、判定方法（exit code、log文言、増分）どおりの結果が出るか。
  - `measurements.csv`の`condition`列に、targetのQPA（eglfs、wayland等）の行があるか。無ければ`README.md`に「targetのQPAでは未検証」とあるか。
  - （PMが確認できる点）`product-names.txt`が空（exit 1）で、`decision-log.md`にuserと組織の承認者・日付があるか。

## 証拠
- `<evidence-root>/prepare-minimal-reproducer/`
  - `environment.yaml`: Qt version、取得元（installer/自前build/vendor）、compiler、OS、QPA、RHI backend、render loop。必須。
  - `evidence.md`: 各条件での再現回数、exit code、command。必須。
  - `measurements.csv`: 各runの結果（再現率の元data）。必須。
  - `decision-log.md`: 置き換えた要素と理由、削れなかった要素の判断、開示可否の承認記録。必須。
  - `reduction-log.md`: 削減の各試行。
  - `copied-from-product.md`: 製品から写した行の出所。
  - `repro-env.log`: `QT_LOGGING_RULES`付き実行のlog（mask済み）。
  - `target-env.log`: targetでの`qtdiag`と`QSG_INFO=1`の出力（mask済み）。targetで実行した場合のみ。
  - `product-names.txt`、`private-headers.txt`: step 8のgrep結果。
  - `repro.tar.gz`、`repro-tar-list.txt`: reproducer本体と、その中身の一覧。
  - `README.md`: reproducer内に置き、archiveに含める。
  - leakの場合: 周期ごとの増分の表（3試行）とheaptrackの周期ごとの差分。

### 根拠（source位置）
- 検証状況: source照合済み。
- CMakeの最低version: 6.10.2 `qtbase/.cmake.conf:23`（`QT_SUPPORTED_MIN_CMAKE_VERSION_FOR_USING_QT_SHARED "3.22"`）。
- `QQmlApplicationEngine::loadFromModule`: 6.10.2 `qtdeclarative/src/qml/qml/qqmlapplicationengine.cpp:409`。
- QTP0001とresource prefix: 6.10.2 `qtbase/src/corelib/Qt6CoreMacros.cmake:3526, :3567, :3583`、`qtdeclarative/src/qml/Qt6QmlMacros.cmake:741-748`。
- `qt_standard_project_setup`の版: `qt_standard_project_setup.qdoc:15`（6.3から）、`:55-58`（`REQUIRES`は6.5から）。
- offscreen/vncの`RhiBasedRendering`: 6.10.2 `qtbase/src/plugins/platforms/vnc/qvncintegration.cpp:73`、`offscreen/qoffscreenintegration.cpp:324`。
- Qt 5.15の`QSG_RHI_BACKEND`と`QSG_RENDER_LOOP`: 5.15.19 `qtdeclarative/src/quick/scenegraph/qsgrhisupport.cpp:147-148`、`qsgrenderloop.cpp:288`。
- reproducerの形式と命名: Reporting Bugs（https://wiki.qt.io/Reporting_Bugs 、2026-10-14参照）。

## 終了条件
- 完了: 判定基準のpassを満たし、`repro.tar.gz`と`reduction-log.md`が保存されている。
- 中断: 製品の一部を写しても再現せず、3回の構成変更で再現に至らない。
- 中断: 再現率が20回中1回未満になり、二分法の判定ができない。
- 中断: userが製品code由来の行の開示を承認せず、Qt APIだけで書き直せない。
- escalation: vendor Qtのpatchや非公開platformでしか再現しない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜16時間（二分法の削減、Qt 5/6や環境別の再現率測定、別環境でのbuild確認を含む）、人の指示と確認 1〜3時間、承認待ちの暦日 1〜5日（製品code由来の行の開示可否の承認）、投稿後のreview対応の暦日 0日（このPlaybookは投稿しない。投稿後は`upstream/prepare-qt-bug-report.md`の目安に従う）。再現率が低いと削減1回ごとの判定回数が増え、比例して延びる。

## 成果物
- `COMMON.md`の顧客向け要約8行と報告8項目。このPlaybookでの読み替え: 1行目=Qtだけで再現する最小の例ができたか（再現率）、2行目=Qt本体のbugと言える根拠の段階、3行目=製品側の暫定策、4行目=targetの画面出力方式（QPA）で確かめたか、影響するQt version、5行目=工数と暦日、6行目=risk上位3つ（製品情報の流出、再現しない）、7行目=社外へ出すか（組織の承認者）、8行目=担当と次の報告日。
- reproducerのpathとbuild/実行手順。
- 必須要素の一覧と、削減の経過。
- 環境ごとの再現有無の表（QPA、backend、render loop）。開発PCのoffscreen/vncとtargetのQPAを別の行にする。
- 開示可否の承認状況。

## 次のPlaybook
- 製品非依存でbuildでき、開示の承認があり、Qt本体の問題と判断している場合は`upstream/prepare-qt-bug-report.md`へ。`repro.tar.gz`、`README.md`、`environment.yaml`、`repro-env.log`、`measurements.csv`、`decision-log.md`を引き継ぐ。
- 別のQt versionでは再現しないことが分かった場合は`upstream/investigate-upstream-regression.md`へ。reproducerとexit codeによる判定方法を引き継ぐ。
- root causeがQt sourceで特定済みで、fixを作る場合は`upstream/prepare-qt-patch.md`へ。reproducerと`environment.yaml`を引き継ぐ。
- Qt本体の問題かがまだ判定されていない場合は`debugging/investigate-qt-framework-bug.md`へ。reproducer、`measurements.csv`、`environment.yaml`を引き継ぐ。
- 削減の過程でapplication側の原因が分かった場合は、元の`debugging/*` Playbookへ戻る。`reduction-log.md`の該当行を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
