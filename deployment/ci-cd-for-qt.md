# Qt projectのCI/CDを構築・修復する

## 目的
configure、build、test、package、artifact保存を、固定したQt/toolchainで決定的に実行できるpipelineを作るか、壊れたpipelineを直す。

## 前提条件
- developer machineで正しいbuild手順が確認済みである。確認できていない場合は手順1で先に確認する。
- CI runnerの種類（GitHub Actions、GitLab CI、Jenkins等）とOS、cross buildの有無が決まっている。
- Qtの入手方法が決まっている。公式installerをCIで使わず、`aqtinstall`、社内mirror、`deployment/create-qt-sdk.md`のSDK、またはcontainer imageを使う。
- `pip install`、`aqt install-qt`、container imageのpullはpackage installまたはdownloadなので、local環境で実行する場合は承認を得てから行う。CI設定fileにこれらを書く変更はuserの依頼範囲に限る。
- CI設定fileの変更はuserの依頼範囲に限る。共用CI runnerへの接続は承認対象である。
- localで再現するときのQt toolとQt prefixは`COMMON-QT.md`の「host上のQt tool」に従う。開発PCでの起動は`COMMON.md`の規則に従う。QPAはoffscreenかvncにし、`timeout`を付ける。

## 入力
- 対象repository、現在のCI設定file、直近のfailしたjobのlog。
- 対象Qt version、toolchain、target platformの一覧。
- 保存すべきartifact（test report、coverage、log、symbol、package）の一覧と保持期間。
- applicationの起動完了を示すlog文言（package jobでの起動確認に使う）。

## 実行手順
0. pathを絶対pathの変数で固定する。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/ci-cd-for-qt"; mkdir -p "$EV"
   WORK=/abs/path/to/scratch            # 対象repository外の自分が作るdirectory
   SRC="$WORK/ci-check"                 # clean checkout
   BUILD="$WORK/build-ci-check"
   QT="${QT_PREFIX:?}"                  # 固定したQt prefix（例: /abs/path/to/Qt/6.8.3/gcc_64。COMMON-QT.md「host上のQt tool」）
   READY_MARKER='app: ready'
   ```
1. developerのbuild手順をclean checkoutで再現し、commandを`evidence.md`に書く。
   ```bash
   git clone --depth 1 <url> "$SRC"
   cmake -S "$SRC" -B "$BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$QT" 2>&1 | tee "$EV/configure.log"
   cmake --build "$BUILD" --parallel 2>&1 | tee "$EV/build.log"; echo "exit=${PIPESTATUS[0]}" | tee "$EV/build-exit.txt"
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$BUILD" --output-on-failure --output-junit "$EV/test-results.xml" 2>&1 | tee "$EV/ctest.log"
   ```
2. Qtを固定versionで入れる。`aqt`はversion、arch、moduleを明示する。下のsubcommandとoption（`list-qt --arch`、`list-qt --modules`、`install-qt`の`-m`/`--modules`と`-O`/`--outputdir`）はaqtinstall 3.3.0の`--help`で確認した。同versionで`aqt list-qt linux desktop --arch 6.8.3`は`linux_gcc_64`を返す（5.15.2は`gcc_64`。2026-10-12実行）。localで実行する場合は承認を得てから行う。
   ```bash
   pip install "aqtinstall==<固定version>"   # pipのlock fileかrequirementsで固定する
   aqt list-qt linux desktop --arch 6.8.3
   aqt list-qt linux desktop --modules 6.8.3 <arch>
   aqt install-qt linux desktop 6.8.3 <arch> -m qtmultimedia qtshadertools --outputdir /abs/path/to/Qt
   "$QT/bin/qtpaths6" --qt-version     # Qt 6（6.11.2で確認）。Qt 5は "$QT/bin/qmake" -query QT_VERSION
   ```
   Qt 5は`aqt install-qt linux desktop 5.15.2 gcc_64 --outputdir /abs/path/to/Qt`のように同じ形で入れる。install後のtreeを記録する。
   ```bash
   (cd "$QT" && find . -type f -exec sha256sum {} + | sort -k2) > "$EV/qt-install.sha256"
   wc -l < "$EV/qt-install.sha256"
   ```
3. toolchainとbuild toolのversionをlogに出し、`environment.yaml`に固定する。
   ```bash
   set -o pipefail
   { cmake --version | head -1; ninja --version; c++ --version | head -1; python3 --version; } | tee "$EV/tool-versions.txt"
   ```
4. cacheの範囲を決める。compiler cacheは安全、build directoryのcacheは危険である。
   ```bash
   set -o pipefail
   cmake -S "$SRC" -B "$BUILD" -G Ninja -DCMAKE_CXX_COMPILER_LAUNCHER=ccache -DCMAKE_C_COMPILER_LAUNCHER=ccache
   ccache -z && cmake --build "$BUILD" --parallel && ccache -s | tee "$EV/ccache-stats.txt"
   ```
   `sccache`も同じlauncher変数で使える。build directoryをcacheすると`CMakeCache.txt`の絶対pathとAUTOMOCの生成物が別runnerで食い違うので、cacheしない。Qt installとccache directoryだけをcacheし、cache keyにQt version、toolchain version、lock fileのhashを含める。
5. host buildとcross buildをjobに分ける。cross buildはQt 6なら`-DCMAKE_TOOLCHAIN_FILE=<target-qt>/lib/cmake/Qt6/qt.toolchain.cmake -DQT_HOST_PATH=<host-qt>`、Qt 5なら`-DCMAKE_TOOLCHAIN_FILE=<toolchain>.cmake -DCMAKE_PREFIX_PATH=<target-qt>`で行い、host側testをcross jobで実行しない。cross jobのartifactは、build treeのbinaryではなく`DESTDIR`付きの`cmake --install`の結果にする。deploy scriptはcross buildではQt runtimeを配置しないので、QML moduleを持つappは`qt_generate_deploy_qml_app_script(... NO_UNSUPPORTED_PLATFORM_ERROR DEPLOY_USER_QML_MODULES_ON_UNSUPPORTED_PLATFORM)`でuserのQML moduleだけを入れ、Qt本体はtarget image側が持つ（`deployment/qt-application-deployment.md`の手順1）。
6. GUI testをheadlessで実行する。QPAを`offscreen`に固定し、ctestのtimeoutを設定する。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=offscreen QT_FORCE_STDERR_LOGGING=1 \
     ctest --test-dir "$BUILD" --output-on-failure --output-junit "$EV/test-results.xml" --timeout 600 2>&1 | tee "$EV/ctest.log"
   ```
   `--timeout 600`は経験則による仮置きで、最長のtest executableの実測に余裕を足した値にする。userと合意して`decision-log.md`に書く。
   - `QT_LOGGING_TO_CONSOLE`は非推奨のwarningを出すので使わない。代わりに`QT_FORCE_STDERR_LOGGING=1`を使う（Qt 5.15とQt 6で同じ。根拠R1）。
   - `QTEST_FUNCTION_TIMEOUT`の単位はmsで、未設定時の既定は300000（5分）である（Qt 5.15〜6.10、根拠R2）。test関数がこれを超えると、QtTestはstack traceを出してから`qFatal("Test function timed out")`で止まる。ctestのtimeout（`--timeout`かtestの`TIMEOUT` property）がこれより短いと、ctestが先にprocessをkillし、どの関数で止まったかとstackが残らない。
   - そのため、labelごとに`QTEST_FUNCTION_TIMEOUT`をctestのtimeoutより短く設定し、QtTestのwatchdogが先に発火するようにする。ctestのtimeoutはexecutable全体、`QTEST_FUNCTION_TIMEOUT`は関数1つに掛かるので、前の関数の実行時間を見込んで半分程度にする（「半分」は経験則による仮置き。userと合意して`decision-log.md`に書く）。
     ```cmake
     set_tests_properties(tst_target PROPERTIES LABELS "unit" TIMEOUT 120 ENVIRONMENT "QTEST_FUNCTION_TIMEOUT=60000")
     ```
     Qt 6.11.2とctest 4.3.5で、`TIMEOUT 20`と`QTEST_FUNCTION_TIMEOUT=5000`の組で60秒sleepする関数が`QFATAL : ... Test function timed out`とstack traceを出して止まることを確認した。hangしたtestの`ctest.log`に`Test function timed out`が無く、ctestの`Timeout`だけがある場合は、この設定が効いていないので直す。
   - `offscreen`で通らないtestはX11依存なので、CI runner上の`xvfb-run -a ctest ...`のjobへ分け、理由を`decision-log.md`に書く。開発PCでの再現は前提条件のとおり`COMMON.md`の規則に従う。
7. flaky testを検出し、quarantineする。blind retryを設定しない。検出（固定回数N回の独立実行、test単位のfail数、既定N=20）と隔離の方式は`quality/test-automation-framework.md`の手順8を正本とし、このPlaybookでは再定義しない。結果はその手順どおり`results/repeat-fail-counts.txt`と`quarantine.md`に書く。ここではCI設定の書き方だけを決める。
   - 隔離したtestは、既存のlabelに`quarantine`を足す（例: `set_tests_properties(tst_suspect PROPERTIES LABELS "unit;quarantine")`。元のlabelを消さない）。
   - 通常jobでは`ctest -LE quarantine`を実行する。nightly等の別jobで`ctest -L quarantine`を実行して結果をartifactに残し、fail率の推移を追う。
   - N回の独立実行は、nightlyかPR前の別jobに置く（`ctest --output-junit`でrunごとにfileを分ける）。通常jobの所要時間に入れない。
   - `ctest --repeat until-pass`とCI側のjob retryは設定しない。`DISABLED` propertyはbuild自体ができないtestに限る。
   quarantineしたtestは`testing/investigate-test-failures.md`の入力にする。
8. artifactを保存する。保存対象と名前を固定する。CI上ではworkspace内の固定pathへ出力し、artifact機構でuploadする。install treeは、`deployment/qt-application-deployment.md`の手順1のdeploy script（Qt 6.5以降のshared Qtでnative buildなら`install(TARGETS)`、`qt_generate_deploy_qml_app_script`か`qt_generate_deploy_app_script`、`install(SCRIPT)`）を含む`cmake --install`の結果にする。deploy scriptが無いと、treeにQtのlibraryもpluginも入らず、後の検査がrunnerに入っているQtで決まってしまう。
   ```bash
   INSTALL="$WORK/install-ci"
   cmake --install "$BUILD" --prefix "$INSTALL" 2>&1 | tee "$EV/install.log"; echo "exit=${PIPESTATUS[0]}" | tee "$EV/install-exit.txt"
   grep -nE 'Writing .*qt\.conf|Running generic Qt deploy tool' "$EV/install.log" | tee "$EV/deploy-ran.txt"   # 0行ならdeploy scriptが動いていない（Qt 6.5以降、文言の位置はqt-application-deployment.mdの手順1）
   tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -C "$INSTALL" -cf "$EV/app-$(git -C "$SRC" rev-parse --short HEAD).tar" .
   OBJCOPY="${OBJCOPY:-${CROSS_COMPILE:-}objcopy}"   # cross build jobではYocto SDKの$OBJCOPYか${CROSS_COMPILE}objcopy（qt-application-deployment.mdの手順11）
   mkdir -p "$EV/symbols"; $OBJCOPY --only-keep-debug "$BUILD/app" "$EV/symbols/app.debug"
   readelf -n "$BUILD/app" | grep "Build ID" | tee "$EV/build-id.txt"
   (cd "$INSTALL" && find . -type f -exec sha256sum {} + | sort -k2) > "$EV/hashes-1.txt"
   ```
   cross buildのjobでhostの`objcopy`を使うと、targetのELF（AArch64等）を扱えないか、扱えても版の違うbinutilsになる。Yocto recipeでbuildするjobでは、debug情報は`-dbg` packageに分割済みなので`objcopy`を行わず、`packages-split/<recipe>-dbg/`を保存対象にする（`PACKAGE_DEBUG_SPLIT_STYLE`の扱いは`deployment/qt-application-deployment.md`の手順11、量産firmwareでの保存は`embedded/yocto-app-integration-ota.md`）。
   保存対象: `test-results.xml`、build log、`ccache -s`の出力、coverage report（`quality/code-coverage.md`）、symbol、install tarballとそのsha256、`hashes-1.txt`、`environment.yaml`、CIのjob IDとcommit hash。保存はCI systemのartifact機構（GitHub Actionsの`actions/upload-artifact`、GitLab CIの`artifacts:`）で行う。job ID、commit、artifact hashの記録は`deployment/release-readiness.md`のprovenance gateの入力になる。
9. package jobでは、手順8のdeploy後のtreeに対して`deployment/qt-application-deployment.md`の手順2（ldd）、手順4（QML import scan）、手順5（pluginの依存）を実行する。起動確認とlddは、Qt prefix（`$QT`）が見えないcontainerの中で行う。runnerの上で直接実行すると、配布漏れのlibraryがrunnerのQt（aqtで入れた`$QT`やsystem Qt）に解決され、結果がrunnerの環境で決まる。起動はheadlessのQPAで行い、`QT_QPA_PLATFORM=offscreen`を指定する（同Playbookの手順3の`xcb`はCIで使わない）。Qt 6.10以降のdeploy scriptでは、`offscreen`のpluginは`INCLUDE_PLUGINS qoffscreen`を付けたときだけtreeに入る（同Playbookの手順1）。
   ```bash
   CLEAN_IMAGE=<Qtを含まないimage>   # runnerと同じOSのbase image。pullはdownloadなのでlocalでは承認を得る
   docker run --rm -v "$INSTALL:/opt/app:ro" -e QT_QPA_PLATFORM=offscreen -e QT_DEBUG_PLUGINS=1 "$CLEAN_IMAGE" \
     timeout 30s /opt/app/bin/app > "$EV/package-plugin-load.log" 2>&1; echo "exit=$?" >> "$EV/package-plugin-load.log"
   docker run --rm -v "$INSTALL:/opt/app:ro" "$CLEAN_IMAGE" sh -c 'ldd /opt/app/bin/app; for f in $(find /opt/app -name "*.so*" -type f); do ldd "$f"; done' > "$EV/package-ldd.txt" 2>&1
   grep -c -- "$READY_MARKER" "$EV/package-plugin-load.log"          # 0ならjobをfailにする
   grep -c "not found" "$EV/package-ldd.txt"                          # 1以上ならjobをfailにする
   grep -c "=> /opt/app/" "$EV/package-ldd.txt"                       # 0ならtree内へ解決していない。passにしない
   # Qt 5.15とQt 6で同じ文言（deployment/qt-application-deployment.md の根拠R10）
   grep -c "Could not find the Qt platform plugin" "$EV/package-plugin-load.log"   # 1以上ならjobをfailにする
   ```
10. 再現性を確認する。同じcommitを、同じbuilder imageを使う別のclean job（新しいrunner、空のbuild directory、同じbuild path）でもう1回buildし、install treeのhashを`hashes-2.txt`として保存する。
    ```bash
    set -o pipefail
    # 別jobの中で（手順1と同じ $SRC $BUILD $INSTALL のpathを使う）
    git clone <url> "$SRC" && git -C "$SRC" checkout <同じcommit>
    cmake -S "$SRC" -B "$BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$QT"
    cmake --build "$BUILD" --parallel && cmake --install "$BUILD" --prefix "$INSTALL"
    (cd "$INSTALL" && find . -type f -exec sha256sum {} + | sort -k2) > "$EV/hashes-2.txt"
    # 両jobのartifactを取得した後
    wc -l < "$EV/hashes-1.txt"   # 0ならinstallが空。passにしない
    diff "$EV/hashes-1.txt" "$EV/hashes-2.txt" | tee "$EV/hashes.diff"
    ```
    ccacheは2回目のjobで無効にする（`CCACHE_DISABLE=1`）か、cacheが無い状態で実行し、cache経由で同じobjectが使われる状態を避ける。
11. 壊れたpipelineを直す場合は、失敗jobのlogから最初のerror行を特定し、手順1のlocal再現と突き合わせる。Qt versionやrunner imageの変更が原因なら、手順2と3のversion固定で直す。

## 判定基準
- pass: Qt、toolchain、build toolのversionがlogと`environment.yaml`に一致して記録される。
- pass: 手順10で`hashes-1.txt`が1行以上あり、別jobの`hashes-2.txt`との`hashes.diff`が0行、または差分の原因が`decision-log.md`にある。
- pass: `test-results.xml`が生成され、test数が1以上、failが0、quarantine labelのtestが別jobで実行されている。`DISABLED`のtestは、build自体ができない理由が`decision-log.md`にある。
- pass: hangしたtestがある場合、その`ctest.log`に`Test function timed out`とstack traceがある（ctestのtimeoutより先にQtTestのwatchdogが発火している）。
- pass: cacheがQt installとcompiler cacheに限られ、cache keyにversionが含まれる。
- pass: 手順8のartifactがすべて保存され、symbolのBuild IDとjob ID、commit、artifact hashが記録されている。
- pass: 手順8の`deploy-ran.txt`が1行以上（Qt 6.5以降のshared Qtでnative build）。deploy APIを使えない構成では、代わりに使ったdeploy手段が`pipeline-design.md`にある。
- pass: 手順9のpackage jobで、Qt prefixの見えないcontainerの中で`READY_MARKER`が1件以上、`not found`と`Could not find the Qt platform plugin`が0件、`=> /opt/app/`が1件以上である。
- fail: job retryや`--repeat until-pass`が設定されている。
- fail: build directoryやCMakeCache.txtがcacheされている。
- 未判定: 共用runnerへ接続できず、local再現のみで確認した。CI上の結果を「未検証」として報告する。
- 人が確認する3点:
  - `test-results.xml`の`tests`が1以上で`failures`が0、quarantine labelのtestの別jobの結果がartifactにある。
  - （PMが確認できる点）quarantine一覧の件数が要約4行目の件数と一致し、各testに独立実行の結果（N回中に落ちた回数）が書かれている。`hashes.diff`が空か、残る差分ごとに`decision-log.md`に原因がある。
  - `package-plugin-load.log`に`READY_MARKER`の行があり、`package-ldd.txt`に`not found`が無く`=> /opt/app/`があること（Qt prefixの見えないcontainerで配布treeだけから解決している）。

## 証拠
- `<evidence-root>/ci-cd-for-qt/`に保存する。
- `pipeline-design.md`: job構成、cache範囲、artifact一覧、timeout、使用するQPA。
- `test-results.xml`、`build.log`、`ctest.log`、`ccache-stats.txt`、`tool-versions.txt`、`qt-install.sha256`、`hashes-1.txt`、`hashes-2.txt`、`hashes.diff`、`build-id.txt`、`install.log`、`deploy-ran.txt`、`package-plugin-load.log`、`package-ldd.txt`、`results/repeat-fail-counts.txt`、`quarantine.md`（`quality/test-automation-framework.md`の手順8の形式）。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- R1 `QT_LOGGING_TO_CONSOLE`の非推奨warning: 6.10 qtbase/src/corelib/global/qlogging.cpp:293-295、5.15 同:269-271。`QT_FORCE_STDERR_LOGGING`: 6.10 同:342、5.15 同:318。
- R2 `QTEST_FUNCTION_TIMEOUT`の既定300000 ms: 6.10.2 qtbase/src/testlib/qtestcase.cpp:525-528、6.8.3 同:496、6.5.3 同:590、5.15.19 同:412-415。`Test function timed out`: 6.10.2 同:1257-1258、5.15.19 同:1099-1100。
- 20回すべてpassのときのfail率の上限: 0件/20回の片側95%上限は 1 − 0.05^(1/20) ≈ 0.139（二項分布）。

## 終了条件
- 完了: 判定基準のpassをすべて満たし、証拠が保存されている。
- 中断: 共用runnerや社内mirrorへのアクセス承認、またはpackage installの承認が得られない。
- 中断: 同じjob failureに同じ手段で3回失敗した。
- escalation: runner自体のGPU/driver構成やsecret管理の変更が必要な場合は人へ相談する。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜12時間（flaky判定の20回独立実行と、clean jobでの2回目のbuildを含む）、人の指示と確認 2〜4時間、承認待ちの暦日 1〜5日（runnerとsecretの追加の承認）。1回のpipelineの所要時間が支配的で、Qt本体をpipeline内でbuildする場合は各回+1〜4時間になる。

## 成果物
- `COMMON.md`の報告8項目。
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論: 変更したpipelineで何が自動で止まるようになったか（例: testが落ちたら成果物を作らない）と確度。
  2. この作業が証明しないこと: pipelineで実行していないtest（実機が要るもの）、quarantineしたtest。
  3. 本番との環境差: CIのcontainerやrunnerと、製品のbuildに使う環境の差。
  4. 影響範囲: quarantineしたtestの件数と製品への影響、成果物の作り方が変わるか。
  5. いつといくら: 変更の工数、runnerやsecretの追加費用（要／不要／未確定）、1回のpipelineの所要時間。
  6. risk上位3: 例: quarantineしたtestの不具合を見逃す、runnerの停止で出荷物を作れない。
  7. 決めてほしいこと: runnerやsecretの追加、quarantineの解除の期限。判断者の役割と期限。
  8. 体制と次の報告日: pipelineの保守担当、承認者、次の報告日（日付）。
- CI設定fileのdiff、`pipeline-design.md`。
- quarantine一覧と、各testの固定回数独立実行の結果。

## 次のPlaybook
- quarantineしたtestは`testing/investigate-test-failures.md`へ移る。`test-results.xml`と独立実行summaryを引き継ぐ。
- package jobを配布へ繋げる場合は`deployment/qt-application-deployment.md`へ移る。install tarballと`environment.yaml`を引き継ぐ。
- candidateをrelease判定する場合は`deployment/release-readiness.md`へ移る。job ID、commit、artifact hash、`hashes-*.txt`を引き継ぐ。
- coverageを加える場合は`quality/code-coverage.md`へ移る。`pipeline-design.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
