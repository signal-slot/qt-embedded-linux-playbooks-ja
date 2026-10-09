# 再現可能なQt SDKを作る

## 目的
application developerが同じheader、library、tool、sysroot、toolchainでbuildできるSDKを作り、SDK build tree外のclean環境でbuildできることを示す。

## 前提条件
- 配布するQt runtimeが決まっている。無ければ`deployment/build-custom-qt-runtime.md`を先に実行する。
- cross SDKの場合、target sysrootとcross toolchainがある。Qt 6ではtargetと同じversionのhost Qtがある。用語（host Qt、`QT_HOST_PATH`、`-prefix`/`-extprefix`、toolchain file、sysroot）は`GLOSSARY.md`を参照する。
- host上のQt toolは`COMMON-QT.md`の「host上のQt tool」に従って決める。
- SDKを受け取る側のbuild環境（OS、CMake version、qmake利用の有無、pkg-config利用の有無）が分かっている。
- Yoctoを使う場合は`environment/setup-yocto-qt.md`の環境がある。
- SDKの置き場所は自分が作るdirectoryにする。`/opt`のようにroot権限が要るpathへの書込みは承認を得てから行う。
- Qt本体のbuildは1時間を超える見込みが高いので、開始前に見積もりを示して承認を得る。

## 入力
- Qt version、configure command、`config.summary`、`environment.yaml`（`deployment/build-custom-qt-runtime.md`から引き継ぐ）。
- SDK利用者のsample projectまたは実application。
- SDKの配布形式（tarball、installer script、container image）とversioning規則。

## 実行手順
0. pathを絶対pathの変数で固定する。stepの間で`cd`に依存しない。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/create-qt-sdk"; mkdir -p "$EV"
   SDK=/abs/path/to/sdk              # SDKのroot。手順6で別名へ移す
   SRC=/abs/path/to/qt-src           # 前Playbookと同じQt source（同じcommit）
   BUILD=/abs/path/to/qt-sdk-build   # SDK用Qtのbuild directory
   SAMPLE=/abs/path/to/sample        # SDK利用者のsample project
   WORK=/abs/path/to/scratch         # 自分が作るbuild directoryの置き場（repository外）
   PREV_EV="${EVIDENCE_ROOT:?}/build-custom-qt-runtime"   # 前Playbookの証拠
   ```
1. SDKに含めるものを`sdk-contents.md`に列挙する。Qt 6とQt 5で異なる点を書く。
   - 共通: `include/`、`lib/`（`.so`/`.a`、`.prl`）、`lib/cmake/Qt6*`または`lib/cmake/Qt5*`、`lib/pkgconfig/*.pc`、`mkspecs/`、`plugins/`、`qml/`、`translations/`。
   - Qt 6のhost tool: 別prefixのhost Qtに入る。user向けtoolは`bin/`（`qmake6`、`qtpaths6`、`qmllint`、`lupdate`、`lrelease`、`qt-cmake`等）、build時にCMakeが呼ぶtoolは`libexec/`（`moc`、`rcc`、`uic`、`qmlcachegen`、`qmltyperegistrar`、`qmlimportscanner`）にある（6.11.2の`/usr/lib64/qt6/bin`と`libexec`で確認）。target側は`bin/qt-cmake`と`lib/cmake/Qt6/qt.toolchain.cmake`でhostへ繋ぐ。
   - Qt 6のtarget側`bin/qmake`: cross buildではhost qmakeを`-qtconf <target>/bin/target_qt.conf`付きで呼ぶwrapper scriptが生成される（根拠R1）。wrapperにはhost Qtの`bin`の絶対pathが埋め込まれる。
   - Qt 5: `-hostprefix`に入ったhost tool（`moc`、`rcc`、`uic`、`qmake`、`qmlimportscanner`等。Qt 5は`bin/`）と、`bin/qt.conf`の`[Paths]`にある`Sysroot`、`HostPrefix`、`HostData`、`TargetSpec`、`HostSpec`。
   - deploy tool: Linux向けSDKには`windeployqt`/`macdeployqt`/`androiddeployqt`を入れない。target platformのものだけを入れる。
   - cross: sysroot、toolchain、toolchain file、environment setup script。
2. cross toolchainとtoolchain fileをSDKへ配置する。Qt 6のconfigureとSDK利用者が同じtoolchain fileを使うようにする。
   ```bash
   set -o pipefail
   mkdir -p "$SDK/toolchain" "$SDK/sysroot"
   cp -a /abs/path/to/cross-toolchain/. "$SDK/toolchain/"     # 例: aarch64-linux-gnu-gcc 等を含むtree
   cp -a /abs/path/to/target-sysroot/. "$SDK/sysroot/"
   cat > "$SDK/toolchain.cmake" <<'EOS'
   get_filename_component(_sdk "${CMAKE_CURRENT_LIST_DIR}" ABSOLUTE)
   set(CMAKE_SYSTEM_NAME Linux)
   set(CMAKE_SYSTEM_PROCESSOR aarch64)
   set(CMAKE_SYSROOT "${_sdk}/sysroot")
   set(CMAKE_C_COMPILER "${_sdk}/toolchain/bin/aarch64-linux-gnu-gcc")
   set(CMAKE_CXX_COMPILER "${_sdk}/toolchain/bin/aarch64-linux-gnu-g++")
   set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
   set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
   set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
   set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)
   EOS
   "$SDK/toolchain/bin/aarch64-linux-gnu-g++" --version | head -1 | tee "$EV/toolchain-version.txt"
   ```
   toolchain fileは`CMAKE_CURRENT_LIST_DIR`からの相対で書き、SDKのpathを埋め込まない。
3. target Qtをstaging prefixへinstallする。configure commandは前Playbookの`configure.log`の先頭にあるcommandをそのまま使い、prefixの指定だけを変える。featureの指定（`-no-feature-*`、`-skip`、`-submodules`）は変えない。
   - Qt 6: `-prefix`はtarget上のpath、`-extprefix`はhost上の置き場所である。compilerとsysrootは`--`の後ろの`-DCMAKE_TOOLCHAIN_FILE`で渡す。
   ```bash
   mkdir -p "$BUILD"
   # 前Playbookのcommandに、-prefix /usr -extprefix "$SDK/sysroot/usr" -qt-host-path "$SDK/host-qt" と
   # -- -DCMAKE_TOOLCHAIN_FILE="$SDK/toolchain.cmake" を足す（-sysroot/-device/-device-optionは使わない）
   # Qt 6の -sysroot は効果なし（warningのみ。deployment/build-custom-qt-runtime.md の根拠R4）
   (cd "$BUILD" && "$SRC/configure" <前Playbookのfeature指定> \
     -prefix /usr -extprefix "$SDK/sysroot/usr" -qt-host-path "$SDK/host-qt" \
     -- -DCMAKE_TOOLCHAIN_FILE="$SDK/toolchain.cmake") 2>&1 | tee "$EV/configure.log"
   cmake --build "$BUILD" --parallel 2>&1 | tee "$EV/build.log"; echo "exit=${PIPESTATUS[0]}" | tee "$EV/build-exit.txt"
   cmake --install "$BUILD"
   ls "$SDK/sysroot/usr/lib/cmake/Qt6/Qt6Config.cmake" "$SDK/sysroot/usr/bin/qt-cmake" "$SDK/sysroot/usr/lib/cmake/Qt6/qt.toolchain.cmake"
   ```
   - Qt 5: 前Playbookのcommandに`-prefix /usr -extprefix "$SDK/sysroot/usr" -hostprefix "$SDK/host-qt" -sysroot "$SDK/sysroot"`を足す（`-device`と`-device-option CROSS_COMPILE=`は前Playbookのものを使う）。`make -C "$BUILD" -j"$(nproc)" && make -C "$BUILD" install`のあと`ls "$SDK/host-qt/bin/qmake" "$SDK/sysroot/usr/lib/cmake/Qt5/Qt5Config.cmake"`で確認する。
   - feature setが前Playbookと同じであることを確認する。prefixを含む行を除いて比較する。
   ```bash
   set -o pipefail
   cp "$BUILD/config.summary" "$EV/config.summary"
   diff <(grep -viE 'prefix|install' "$PREV_EV/config.summary") <(grep -viE 'prefix|install' "$EV/config.summary") | tee "$EV/config-summary.diff"
   ```
4. host toolのversionがtargetと一致することを確認する。Qt 6とQt 5で別のblockを使う。
   Qt 6:
   ```bash
   set -o pipefail
   "$SDK/host-qt/bin/qtpaths6" --qt-version | tee "$EV/host-qt-version.txt"   # 6.11.2で "6.11.2" を出力することを確認。名前が qtpaths のbuildもある
   strings -a "$SDK/sysroot/usr/lib/libQt6Core.so.6" | grep -E "^Qt 6\.[0-9]+\.[0-9]+ \(" | tee "$EV/target-qt-version.txt"   # 形は根拠R2
   ```
   Qt 5:
   ```bash
   set -o pipefail
   "$SDK/host-qt/bin/qmake" -query QT_VERSION | tee "$EV/host-qt-version.txt"
   strings -a "$SDK/sysroot/usr/lib/libQt5Core.so.5" | grep -E "^Qt 5\.[0-9]+\.[0-9]+ \(" | tee "$EV/target-qt-version.txt"
   ```
5. environment setup scriptを書き、CMake、qmake、pkg-configの入口を固定する。scriptは自分の場所からSDK rootを求め、絶対pathを埋め込まない。scriptは`BASH_SOURCE`を使うので、SDK利用者のhostにbashが要る（`sdk-contents.md`に書く）。
   ```bash
   cat > "$SDK/environment-setup.sh" <<'EOS'
   SDKROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
   export SDKROOT
   export PATH="$SDKROOT/toolchain/bin:$SDKROOT/host-qt/bin:$PATH"
   export QT_HOST_PATH="$SDKROOT/host-qt"
   export PKG_CONFIG_SYSROOT_DIR="$SDKROOT/sysroot"
   export PKG_CONFIG_LIBDIR="$SDKROOT/sysroot/usr/lib/pkgconfig"
   EOS
   bash -c '. "$1/environment-setup.sh" && pkg-config --modversion Qt6Core' _ "$SDK"   # Qt 5は Qt5Core
   ```
   Yoctoの場合は、meta-qt6ではimageのrecipeに`inherit populate_sdk_qt6`を足して`bitbake <image> -c populate_sdk`とするか、imageを変えられない場合は`bitbake meta-toolchain-qt6`を使う。meta-qt5では`bitbake meta-toolchain-qt5`を使う。生成された`environment-setup-*`を使う。`populate_sdk_qt6`は`TOOLCHAIN_HOST_TASK`に`nativesdk-packagegroup-qt6-toolchain-host`、`TOOLCHAIN_TARGET_TASK`に`packagegroup-qt6-modules`を足し、`meta-toolchain-qt6`はこのclassを使う（根拠R3）。
6. SDK build tree外のclean環境で、sampleと実applicationをbuildする。
   ```bash
   set -o pipefail
   B="$WORK/sample-build"
   bash -c '. "$1/environment-setup.sh" &&
     cmake -S "$2" -B "$3" -G Ninja \
       -DCMAKE_TOOLCHAIN_FILE="$SDKROOT/sysroot/usr/lib/cmake/Qt6/qt.toolchain.cmake" \
       -DQT_CHAINLOAD_TOOLCHAIN_FILE="$SDKROOT/toolchain.cmake" -DQT_HOST_PATH="$QT_HOST_PATH" &&
     cmake --build "$3" --parallel' _ "$SDK" "$SAMPLE" "$B" 2>&1 | tee "$EV/sample-build.log"   # Qt 6
   # Qt 5: -DCMAKE_TOOLCHAIN_FILE="$SDKROOT/toolchain.cmake" -DCMAKE_PREFIX_PATH="$SDKROOT/sysroot/usr"
   file "$B/sample" | tee "$EV/sample-file.txt"
   grep -E "^Qt6_DIR|^Qt5_DIR|^QT_HOST_PATH" "$B/CMakeCache.txt" | tee "$EV/sample-cmakecache.txt"
   ```
   `QT_CHAINLOAD_TOOLCHAIN_FILE`はqt.toolchain.cmakeが埋め込んだchainload toolchainのpathを上書きする（根拠R4）。`file`の出力がtarget arch（例: `ARM aarch64`）であること、`Qt6_DIR`がSDK内を指すことを確認する。
   qmake利用者がいる場合、Qt 6はtarget側のwrapper `"$SDK/sysroot/usr/bin/qmake" "$SAMPLE/sample.pro"`を使う（host Qtの`host-qt/bin/qmake`はhost向けのbinaryを作る）。Qt 5は`"$SDK/host-qt/bin/qmake"`を使う。出力先は自分が作るbuild directoryにする。
7. SDKを別のpathへ移して再buildし、relocatableであることを確認する。元のdirectoryをrenameしてから行い、旧pathを参照し続けても成功する状態を作らない。
   ```bash
   mv "$SDK" "$SDK-orig-hidden"                      # 元のpathを消す
   cp -a "$SDK-orig-hidden" "$SDK-moved"
   test ! -e "$SDK" && echo "original path absent" | tee "$EV/relocate.txt"
   B2="$WORK/sample-build-moved"
   bash -c '. "$1/environment-setup.sh" &&
     cmake -S "$2" -B "$3" -G Ninja \
       -DCMAKE_TOOLCHAIN_FILE="$SDKROOT/sysroot/usr/lib/cmake/Qt6/qt.toolchain.cmake" \
       -DQT_CHAINLOAD_TOOLCHAIN_FILE="$SDKROOT/toolchain.cmake" -DQT_HOST_PATH="$QT_HOST_PATH" &&
     cmake --build "$3" --parallel' _ "$SDK-moved" "$SAMPLE" "$B2" 2>&1 | tee -a "$EV/relocate.txt"
   echo "exit=${PIPESTATUS[0]}" | tee -a "$EV/relocate.txt"
   grep -rlF "$SDK/" "$SDK-moved/sysroot/usr/lib/cmake" "$SDK-moved/sysroot/usr/bin" "$SDK-moved/host-qt" "$SDK-moved/environment-setup.sh" | tee "$EV/absolute-paths.txt"
   mv "$SDK-orig-hidden" "$SDK"                       # 確認後に戻す
   ```
   別containerへSDKだけをcopyして同じbuildを行う方法でもよい。`absolute-paths.txt`に出たfileを`decision-log.md`に書く。Qt 6のtarget側`bin/qmake` wrapperはhost Qtの絶対pathを含むので、qmake利用者がいる場合はinstall後に書き換える手順を`sdk-update.md`に書く。
8. SDKのmanifestを作り、再現性を確認する。同じ`$BUILD`のpathで、新しく空にしたbuild directoryからQtをもう1回buildし、install treeのhashを比較する。同じtreeを2回tarにするだけでは確認にならない。
   ```bash
   set -o pipefail
   find "$SDK/sysroot/usr" -type f -exec sha256sum {} + | sed "s#$SDK/##" | sort -k2 > "$EV/sdk-manifest-1.sha256"
   mv "$BUILD" "$BUILD-run1"; mv "$SDK/sysroot/usr" "$SDK/sysroot/usr-run1"; mkdir -p "$BUILD"
   # 手順3のconfigure、build、installを同じcommandで再実行する
   find "$SDK/sysroot/usr" -type f -exec sha256sum {} + | sed "s#$SDK/##" | sort -k2 > "$EV/sdk-manifest-2.sha256"
   diff "$EV/sdk-manifest-1.sha256" "$EV/sdk-manifest-2.sha256" | tee "$EV/sdk-rebuild.diff"
   tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -C "$(dirname "$SDK")" -cf "$EV/qt-sdk-6.8.3-aarch64-r1.tar" "$(basename "$SDK")"
   sha256sum "$EV/qt-sdk-6.8.3-aarch64-r1.tar" | tee "$EV/sdk-tar.sha256"
   ```
   2回目のbuildは1時間を超える見込みなので（`COMMON.md`の停止条件の基準）、承認を得てから行う。差分が出たfileは`strings`でtimestampやbuild pathの埋め込みかを確認し、`decision-log.md`に書く。file名にQt version、target、SDK revisionを含める。
9. update手順を`sdk-update.md`に書く。新SDKは新directoryへ展開し、旧SDKと並置する。切り替えはenvironment setup scriptの差し替えで行い、applicationの`environment.yaml`にSDK revisionを書く。

## 判定基準
- pass: 手順3の`config-summary.diff`が0行、または各差分行に理由がある（prefix以外のfeatureが前Playbookと同じ）。
- pass: 手順6でsampleと実applicationがclean環境でbuildでき、`file`のarchと`Qt6_DIR`/`Qt5_DIR`が期待どおりである。
- pass: 手順4でhost toolとtarget libraryのQt versionが一致する。
- pass: 手順7で元のpathが存在しない状態（`original path absent`）でbuildのexit codeが0で、`absolute-paths.txt`の各fileに理由がある。
- pass: 手順8で2回のQt buildの`sdk-manifest-*.sha256`が一致する、または差分の各fileに原因が記録されuserが受容している。
- pass: `sdk-contents.md`、`sdk-manifest-1.sha256`、`sdk-update.md`がある。
- fail: 上記のいずれかが満たされない、またはSDK build treeの中でしかbuildを確認していない。
- fail: Qt 6のcross configureを`-DCMAKE_TOOLCHAIN_FILE`なしで行った。
- 未判定: clean環境が無い。SDK作成machineでの結果を「未検証」として報告する。
- 未判定: 2回目のQt buildの承認が得られない。再現性gateを「未検証」として報告する。
- 人が確認する3点:
  - `relocate.txt`に`original path absent`の行があり、末尾が`exit=0`であること（元のpathが無い状態で移動先のSDKだけでbuildできた）。
  - `sample-file.txt`のarchがtarget（例: `ARM aarch64`）で、`sample-cmakecache.txt`の`Qt6_DIR`（Qt 5は`Qt5_DIR`）がSDK内を指すこと。
  - （PMが確認できる点）`host-qt-version.txt`と`target-qt-version.txt`の2つのfileに書かれたversionの数字が同じであること。`sdk-rebuild.diff`が空か、残る差分ごとに`decision-log.md`に原因と受容者があること。

## 証拠
- `<evidence-root>/create-qt-sdk/`に保存する。
- `sdk-contents.md`、`sdk-manifest-1.sha256`、`sdk-manifest-2.sha256`、`sdk-rebuild.diff`、`sdk-tar.sha256`、`sdk-update.md`、`configure.log`、`config.summary`（copy）、`config-summary.diff`、`toolchain-version.txt`、`sample-build.log`、`sample-file.txt`、`sample-cmakecache.txt`、`relocate.txt`、`absolute-paths.txt`。
- `host-qt-version.txt`、`target-qt-version.txt`。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- R1 Qt 6のtarget側qmake wrapper: 6.10 qtbase/cmake/QtQmakeHelpers.cmake:82-90、qtbase/bin/qmake-and-qtpaths-wrapper.in。
- R2 Qt Coreのbuild文字列: 6.10 qtbase/src/corelib/global/qlibraryinfo.cpp:220、5.15 同:356。
- R3 `populate_sdk_qt6`の`TOOLCHAIN_HOST_TASK`/`TOOLCHAIN_TARGET_TASK`: meta-qt6 branch 6.8（2a9a0070）とtag v6.10.2のclasses/populate_sdk_qt6.bbclass:4-5。`meta-toolchain-qt6`の`inherit populate_sdk populate_sdk_qt6`: 同 recipes-qt/meta/meta-toolchain-qt6.bb:6。
- R4 `QT_CHAINLOAD_TOOLCHAIN_FILE`: 6.10 qtbase/cmake/qt.toolchain.cmake.in:26-28、埋め込みは qtbase/cmake/QtToolchainHelpers.cmake:7-14。

## 終了条件
- 完了: 判定基準のpassをすべて満たし、証拠が保存されている。
- 中断: host Qtとtarget Qtのversionが一致せず、Qt 6のcross configureが通らない。
- 中断: sysrootまたはtoolchainの入手に承認が必要で得られない。
- escalation: 商用Qt moduleをSDKに含める場合のlicense条件、vendor BSPの再配布条件は人へ回す。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 4〜12時間（それぞれ1時間を超えるQt本体のbuild 2回を含む）、人の指示と確認 1〜3時間、承認待ちの暦日 1〜3日（2回のQt buildの承認）。build machineのcore数とbuildするmoduleの数でQt本体のbuild時間が数倍変わる。

## 成果物
- `COMMON.md`の報告8項目。
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論: SDKだけでbuildできたか、SDKが対象のimage（Qt version、BSP release）と一致しているか。確度。
  2. この作業が証明しないこと: 試したsampleと実applicationの外、試していない開発PCのOS。
  3. 本番との環境差: SDKを試した開発PCとapplication developerの実際の環境の差。
  4. 影響範囲: SDKの更新がimageの更新と同期して必要になる条件、SDKに含めたQt moduleにGPL-onlyのmodule（`GLOSSARY.md`）や商用moduleがあり人の判断待ちか。
  5. いつといくら: SDKの作成と更新1回あたりの工数、外部費用の要／不要／未確定。
  6. risk上位3: 例: imageと違うSDKでbuildした製品が機器で動かない、SDKの配布先でlicense条件を満たさない。
  7. 決めてほしいこと: SDKの配布先と配布方法、licenseの確認を法務へ回すか。判断者の役割と期限。
  8. 体制と次の報告日: SDKの保守担当、承認者、次の報告日（日付）。
- SDK tarballとhash、`sdk-contents.md`、`sdk-update.md`。
- validation結果（sample、実application、relocatable確認、rebuildの再現性）。

## 次のPlaybook
- SDKを使うCIを作る場合は`deployment/ci-cd-for-qt.md`へ移る。tarballのhash、environment setup script、`environment.yaml`を引き継ぐ。
- SDKで作ったapplicationを配布する場合は`deployment/qt-application-deployment.md`へ移る。`sdk-contents.md`を引き継ぐ。
- Yocto SDKのpackaging問題は`embedded/yocto-qt-integration.md`へ移る。bitbake logを引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
