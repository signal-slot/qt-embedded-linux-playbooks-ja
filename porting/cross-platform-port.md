# Qt applicationを別platformへ移植する

## 目的
platform依存codeを棚卸しして、Qt abstractionで吸収できる部分とnative layerが必要な部分を分け、target platform上でminimal application→vertical slice→主要workflowの順に最小変更で動かす。

## 前提条件
- target platform向けのQt（同じmajor version）とtoolchainがある。ない場合は`environment/setup-development-environment.md`または`environment/setup-cross-compilation.md`を先に実行する。
- 開発PCでの起動は`COMMON.md`の規則に従う。offscreenかvncを使い、`timeout`を付ける。移植先のplatformでの挙動の確認は、移植先のQPAで行う。
- targetがembedded Linuxなら、target上で実行するstepの前に`COMMON-QT.md`の「target上の道具」（`timeout`の実装、`ldd`の代替、転送、`$EV`の持ち帰り）を確認する。
- 現行platformで対象applicationをbuildし、既存testを実行できる。testがない場合は`testing/create-test-strategy.md`で比較用の最小testを先に決める。
- target実機またはVMでapplicationを実行できる。

## 入力
- 現行platformとtarget platform（OS、architecture、display stack、Qt version）。
- 移植対象の機能範囲と、最初に動かすべきworkflow。
- `porting/base-porting.md`を実行済みなら、選んだQPAと未対応feature。

## 実行手順
1. platform依存codeを抽出し、`evidence.md`へ件数と一覧を書く。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/cross-platform-port"; mkdir -p "$EV"
   grep -rnoE 'Q_OS_[A-Z0-9_]+' --include=*.cpp --include=*.h --include=*.mm --include=*.pro --include=*.pri --include=CMakeLists.txt --include=*.cmake "$SRC" | awk -F: '{print $NF}' | sort | uniq -c | sort -rn
   grep -rnE '^\s*#\s*if(def|ndef)?\b.*\b(WIN32|_WIN32|__linux__|__APPLE__|__ANDROID__|Q_OS_)' --include=*.cpp --include=*.h "$SRC" | wc -l
   grep -rnE '#include <(windows|winsock2|shlobj|sys/ioctl|sys/inotify|linux/|CoreFoundation|Cocoa|jni)' --include=*.cpp --include=*.h --include=*.mm "$SRC"
   grep -rnE '\b(dlopen|LoadLibrary|CreateFile|RegOpenKey|ioctl|fork\(|popen\()' --include=*.cpp --include=*.h "$SRC"
   grep -rnE 'QProcess::start|QProcess::execute|QSettings\(.*(NativeFormat|Registry)|QLibrary\(' --include=*.cpp "$SRC"
   ```
   `$SRC`は対象repositoryの絶対path、`$BUILD`は現行platformのbuild directory、`$WORK`はrepository外に作る作業directoryである。`Q_OS_*`の出現が0でもnative headerの直接includeは残るので、両方の結果を使う。
2. 依存libraryとpackagingを棚卸しする。
   ```bash
   readelf -d "$BUILD/app" | grep NEEDED    # Linux。macOSは otool -L、Windowsは dumpbin /dependents
   grep -rnE 'find_package|pkg_check_modules|target_link_libraries' --include=CMakeLists.txt "$SRC" | grep -viE 'Qt[56]'
   grep -rnE '^(LIBS|PKGCONFIG)\s*\+?=' --include=*.pro --include=*.pri "$SRC"
   ```
   Qt以外の各libraryについて、target platformでの入手手段（package、source build、代替）を`decision-log.md`の表に書く。
3. 依存箇所を分類する。`decision-log.md`に表で書く。

   | 分類 | 例 | 対応 |
   |---|---|---|
   | Qt abstractionで吸収 | path（`QDir::separator`不要、`/`で統一）、`QStandardPaths`、`QProcess`、`QSettings`（`IniFormat`）、`QLibrary`、`QFileSystemWatcher`、`QTimeZone`、`QLocale` | native呼び出しをQt APIに置き換える |
   | QPA/backendの設定で吸収 | font（fontconfigを使うbuildでは`fonts.conf`、fontconfigなしのbuildに限り`QT_QPA_FONTDIR`）、high-DPI（`QT_SCALE_FACTOR`、`QT_ENABLE_HIGHDPI_SCALING`）、render backend（Qt 6: `QSG_RHI_BACKEND`。Qt 5.15は`QSG_RHI=1`のときだけ有効） | 環境変数と`QSurfaceFormat`で調整し、`environment.yaml`へ書く |
   | native layerが必要 | hardware API、OS固有service、特定driverのioctl | interface classを切り、platformごとの実装fileに分ける（`CMake`: `if(LINUX)`/`if(WIN32)`で`target_sources`を分岐） |
   | target未対応 | 現行platform固有の機能 | 代替案か「未対応」として記録する |
4. minimal applicationをtargetで動かす。対象applicationと同じQt module、同じCMake構成で`QGuiApplication`+1 windowのsampleをbuildし、実行する。
   ```bash
   set -o pipefail
   cmake -S "$SRC" -B "$WORK/build-cpp-<target>" -DCMAKE_PREFIX_PATH=<target-qt> [-DCMAKE_TOOLCHAIN_FILE=<toolchain.cmake>]
   cmake --build "$WORK/build-cpp-<target>" --target minimal-sample 2>&1 | tee "$EV/build-minimal.log"
   # targetで実行する。sampleは初回の表示後に "sample_ready" を出して終了する
   timeout 30s env QT_LOGGING_RULES="qt.qpa.*=true" "$WORK/build-cpp-<target>/minimal-sample" 2> "$EV/qpa.log"; echo "exit=$?" > "$EV/minimal.exit"
   grep -c 'sample_ready' "$EV/qpa.log"
   grep -E 'Could not find the Qt platform plugin|could not be initialized' "$EV/qpa.log"
   ```
   `sample_ready`が1件以上あり、`Could not find the Qt platform plugin`が出ないこと。timeoutのexit code（124、busyboxでは143。`COMMON-QT.md`の「target上の道具」）は起動成功と扱わない。Qt 5の`qmake`構成では`qmake -spec <mkspec>`で同じ確認を行う。
5. vertical sliceを選ぶ。選択基準は、(a) userが最初に必要とするworkflowであること、(b) step 3の全分類（Qt吸収、QPA設定、native layer）を少なくとも1箇所ずつ通ること、(c) 既存testまたは比較可能な出力（file、screenshot）があること。選んだsliceと理由を`decision-log.md`へ書く。
6. vertical sliceをbuildし、compile errorを分類する。
   ```bash
   cmake --build "$WORK/build-cpp-<target>" 2>&1 | tee "$EV/build-slice.log"; echo "exit=${PIPESTATUS[0]}" > "$EV/build-slice.exit"
   grep -E 'error:|error C[0-9]+' "$EV/build-slice.log" | wc -l
   grep -E 'error:|error C[0-9]+' "$EV/build-slice.log" | sed -E 's/.*error[: ]+//' | sort | uniq -c | sort -rn | head -20
   ```
   errorをstep 3の分類に対応付け、native layerのstub実装（`Q_UNIMPLEMENTED()`を呼ぶ）で先にlinkを通す。`Q_UNIMPLEMENTED()`は`qWarning("Unimplemented code.")`だけを出す（Qt 5.15、Qt 6.10とも）。file:lineと関数名は`QT_MESSAGE_PATTERN="%{file}:%{line} %{function}: %{message}"`を設定した場合だけ付き、release buildではfile/line情報が空になりうるので、stubの一覧は`grep -rn 'Q_UNIMPLEMENTED' "$SRC"`で作り`decision-log.md`へ書く。
7. behaviorを比較する。現行platformとtargetで同じ入力を与え、出力を比較する。
   ```bash
   set -o pipefail
   # unit/integration test（両platformで同じtest suiteを実行）
   # cross buildしたtestはhostで直接実行できない。configure時に -DCMAKE_CROSSCOMPILING_EMULATOR=<qemu-user等> を指定した場合だけhostのctestで動く
   ctest --test-dir "$WORK/build-cpp-<target>" -N | tail -1          # "Total Tests: N" のNが1以上であること
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$WORK/build-cpp-<target>" --timeout 300 --output-on-failure 2>&1 | tee "$EV/ctest-target.log"
   grep -E 'tests passed|tests failed' "$EV/ctest-target.log"
   # emulatorを使えない場合は、test binaryをtargetへ転送し（承認を得てから）、target上で各testを timeout 300s で実行して出力を保存する
   # 画面比較（applicationに QQuickWindow::grabWindow() / QWidget::grab() で保存する測定用optionを置く）
   compare -metric AE "$EV/shot-source.png" "$EV/shot-target.png" "$EV/shot-diff.png" 2> "$EV/compare-ae.txt"; echo "exit=$?" >> "$EV/compare-ae.txt"
   ```
   `ctest -N`の件数が0なら比較は未判定とする。`compare`はAEの値（差分画素数。ImageMagick 7.1.2で確認）をstderrへ出し、差があるとexit 1を返す。`ctest`のfail一覧を両platformで比較し、target側のみfailするtestを移植regressionとする。screenshot比較はfont renderingとDPIで差が出るので、同じresolutionと`QT_SCALE_FACTOR`に揃え、AEの閾値（例: 総画素の1%。経験則による仮置きで、userと合意する）を`decision-log.md`に書いたうえで使う。`testing/ai-visual-regression-tests.md`の方法で閾値を決めてもよい。file出力（export、保存data）は`diff`または`cmp`でbyte比較し、改行codeと文字codeの差は`file`で確認する。
8. 残りのworkflowへ広げる。step 5〜7をworkflowごとに繰り返し、各回のcompile error数、test pass数、残stub数を`measurements.csv`（`metric=compile_errors|tests_failed|stubs_remaining`）へ記録する。
9. packagingの差分を記録する。plugin、QML import、font、translation、設定fileの配置をtargetで確認し、`deployment/qt-application-deployment.md`へ引き継ぐ項目を`decision-log.md`に書く。

## 判定基準
- pass: step 1、2の棚卸しが件数付きで`evidence.md`にあり、step 3の分類表が全依存箇所を含み、vertical sliceがtargetでbuild・実行でき、両platformで同じtestが1件以上実行され、`ctest`結果の差分（target側のみのfail）が0件か、各failに原因分類が付いている。
- fail: 棚卸しをせずにcompile errorの修正だけで進めた、または`#ifdef`で既存codeを複製してplatform分岐を増やした（interface分離をしていない）。
- 未判定: target実機/VMがなくcross buildまでしか確認できない。その場合は`build-slice.log`までを報告し、実行確認を「未検証」とする。
- 人が確認する3点:
  - （PMが確認できる点）`decision-log.md`の分類表で、Qtで吸収・native layerが必要・stubの件数の和が全件数と合い、stubの件数が要約4行目と同じか。
  - `qpa.log`に`sample_ready`があり、`Could not find the Qt platform plugin`が無い。
  - `ctest-target.log`の`tests passed`/`tests failed`の行と、`ctest -N`の`Total Tests`が1以上で、target側だけのfailに原因分類が付いている。

## 証拠
- `<evidence-root>/cross-platform-port/`に保存する。
- `environment.yaml`（必須）: 現行/targetのOS、architecture、Qt version、QPA、toolchain、DPI設定。
- `evidence.md`（必須）: 棚卸しのgrep結果、`build-*.log`、`qpa.log`、`ctest-*.log`（またはtarget上のtest出力）、`compare-ae.txt`へのpath。
- `measurements.csv`: workflowごとのcompile error数、test fail数、stub数（step 8で必須）。
- `decision-log.md`（必須）: 分類表、library対応表、vertical sliceの選択理由、stub一覧、閾値。

### 根拠（source位置）
- 検証状況: source照合済み。
- `QT_QPA_FONTDIR`はfontconfigなしのbuildで使う: Qt 6.10 qfreetypefontdatabase.cpp:33。
- `Q_UNIMPLEMENTED()`: Qt 5.15 qglobal.h:902、Qt 6.10 qtpreprocessorsupport.h:23。

## 終了条件
- 完了: 判定基準のpassを満たし、残るnative依存とstubの一覧がある。
- 中断: targetで必要なlibraryが入手できず、代替の判断がuserに必要。
- escalation: native layerの設計がarchitecture全体（thread、ownership）に影響する、またはtarget未対応の機能が主要workflowに含まれる。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜10日（vertical slice 1本は1〜3日。残りのworkflowごとに加算）、人の指示と確認 1〜3日、承認待ちの暦日 1〜5日（target libraryの代替とslice選択の判断）。native依存の件数と、広げるworkflowの数に比例して延びる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=target platformで主要workflowが動いたか、2行目=この作業が証明しないこと（試していないworkflow、性能）、3行目=仮の実装（stub）で動かしている部分、4行目=残るnative依存とstubの件数と、それが出荷を止めるか、5行目=残りの移植の工数と暦日、6行目=risk上位3つ、7行目=どのstubを出荷前に本実装するか、判断者と期限、8行目=担当と次の報告日。
- platform差分一覧（分類表、件数、file:line）。
- target build（build手順、環境変数、`environment.yaml`）。
- 残るnative依存とstubの一覧、各workflowのtest結果。

## 次のPlaybook
- QPA自体が動かないなら`porting/base-porting.md`へ。`qpa.log`を渡す。
- target側のみfailするtestが残るなら`testing/investigate-test-failures.md`へ。`ctest-*.log`と分類表を渡す。
- 配布を作るなら`deployment/qt-application-deployment.md`へ。step 9の記録と`readelf`結果を渡す。
- native layerの設計判断が必要なら`architecture/review-qt-architecture.md`へ。分類表とstub一覧を渡す。
- 工数を見積もるなら`consulting/estimate-qt-work.md`へ。`measurements.csv`の推移を渡す。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
