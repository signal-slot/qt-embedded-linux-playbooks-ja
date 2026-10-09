# 壊れたQt build環境を修復する

## 目的
projectではなく環境側（PATH、CMAKE_PREFIX_PATH、Qt6_DIR/Qt5_DIR、複数Qtの混在、pkg-config、toolchain、libraryの出所）が原因でconfigure/buildできない状態を特定し、再現可能な設定へ戻す。対象projectのbuild error自体の調査は`debugging/investigate-build-failure.md`が担う。

## 前提条件
- `debugging/investigate-build-failure.md`で最初のerrorが環境側と分類されている、またはsymbolがlinkしたQt libraryに存在しないと判定されている。または、同じprojectが別環境ではbuildできることが分かっている。
- shellで環境変数とtoolのpathを確認できる。
- 環境の変更（package install/uninstall、system Qtの変更、toolchainの変更）は承認が必要である。承認前は、自分のshellと自分で作ったbuild directoryの中だけで設定を上書きして検証する。userの既存build directoryは読むだけにする。

## 入力
- `first-error.txt`、`cmake-cache-excerpt.txt`、`environment.yaml`（前のPlaybookから）。link errorから来た場合は`undefined-symbols.txt`、`linked-qt-libs.txt`、`symbol-lookup.txt`。
- 期待するQt version、install元（installer、distro、source build、Yocto SDK）、compiler。
- known-good環境（CI、他の開発者のPC）の情報があればその`environment.yaml`。

## 実行手順
1. 変数を初期化し、現在の環境を記録する。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/fix-qt-build-environment"; mkdir -p "$EV"
   SRC=/abs/path/to/repo
   CHECK="$(dirname "$SRC")/build-env-check"          # このPlaybookで作るbuild directory
   FIXED="$(dirname "$SRC")/build-env-fixed"
   {
     echo "$PATH" | tr ':' '\n'
     env | grep -E '^(CMAKE_PREFIX_PATH|Qt6_DIR|Qt5_DIR|QT_DIR|QTDIR|QT_SELECT|PKG_CONFIG_PATH|PKG_CONFIG_LIBDIR|LD_LIBRARY_PATH|CC|CXX)='
     which -a qmake qmake6 qtpaths qtpaths6 cmake ninja gcc g++ clang clang++
     cmake --version; gcc --version | head -1; clang --version | head -1
   } > "$EV/env-here.txt" 2>&1
   ```
2. 見つかる全てのQtを列挙し、どれが期待するQtかを`decision-log.md`に書く。

   ```bash
   # このblockはPATH上で見つかるQtを列挙するためのものなので、`export PATH="${QT_PREFIX:?}/bin:$PATH"`をここでは置かない。
   # 期待するQtを決めた後のcommandは、手順8のようにQT_PREFIXのPATHを先に通してから実行する
   {
     qmake -query QT_VERSION QT_INSTALL_PREFIX QT_INSTALL_LIBS QMAKE_SPEC      # Qt 5 / Qt 6
     qmake6 -query QT_VERSION QT_INSTALL_PREFIX                                # Qt 6をqmake6で入れたdistro
     qtpaths --qt-version; qtpaths --install-prefix
     qtpaths6 --query QT_VERSION; qtpaths6 --query QT_INSTALL_PREFIX             # distroによってはsuffix付き（COMMON-QT.md「host上のQt tool」）
   } > "$EV/qt-query.txt" 2>&1
   find /usr /opt "$HOME" -name 'Qt6Config.cmake' -o -name 'Qt5Config.cmake' 2>/dev/null > "$EV/qt-configs.txt"
   find /usr /opt "$HOME" -name 'libQt6Core.so*' -o -name 'libQt5Core.so*' 2>/dev/null > "$EV/qt-cores.txt"
   ```

   `qt-configs.txt`が0件ならCMakeから見えるQtが無い、またはQtが上の3箇所以外にあるため、userにinstall先を確認する。`QT_SELECT`（Debian系qtchooser、Qt 5のみ）が設定されていれば値を記録する。結果を`$EV/qt-inventory.md`（prefix、version、用途）にまとめる。
3. CMakeがどのQtを見つけたかを確定する。

   ```bash
   set -o pipefail
   grep -E '^(CMAKE_PREFIX_PATH|Qt6_DIR|Qt5_DIR|Qt6Core_DIR|Qt5Core_DIR|CMAKE_CXX_COMPILER|CMAKE_C_COMPILER):' <userのbuild directory>/CMakeCache.txt > "$EV/cmake-cache-excerpt.txt"
   cmake -S "$SRC" -B "$CHECK" --fresh --debug-find-pkg=Qt6 2>&1 | tee "$EV/find-debug.log"   # CMake 3.24以降（--freshは3.24、--debug-find-pkgは3.23）。Qt 5はQt5
   ```

   CMake 3.23以前は`--fresh`の代わりに自分の`$CHECK`を削除してから`--debug-find`を使う。`find-debug.log`で`Qt6Config.cmake`を探したpathの順と、最初に見つかったpathを`evidence.md`へ書く。CMake 3.26以降は`$CHECK/CMakeFiles/CMakeConfigureLog.yaml`、それ以前は`$CHECK/CMakeFiles/CMakeError.log`からcompiler検出の失敗を抜き出す。
4. headerとlibraryとpluginが同じQtから来ているかを確認する。自分で作った`$CHECK`をconfigureし直し、compile commandとverboseのlink行を対象にする。

   ```bash
   set -o pipefail
   cmake -S "$SRC" -B "$CHECK" --fresh -G Ninja -DCMAKE_EXPORT_COMPILE_COMMANDS=ON 2>&1 | tee "$EV/configure-check.log"
   echo "$?" > "$EV/configure-check-exit-code.txt"
   cmake --build "$CHECK" --verbose 2>&1 | tee "$EV/verbose-build.log" >/dev/null
   # header側。-isystem は次のtokenと結合してから判定する
   jq -r '.[] | (.command // (.arguments|join(" ")))' "$CHECK/compile_commands.json" | tr ' ' '\n' \
     | awk '(prev=="-isystem"||prev=="-I"){print prev" "$0} /^-I./{print} {prev=$0}' | grep -i qt | sort -u > "$EV/include-paths.txt"
   # library側。link行のQt library
   grep -oE '[^ ]*libQt[56][A-Za-z0-9]*\.so[.0-9]*' "$EV/verbose-build.log" | sort -u > "$EV/link-libs.txt"
   ldd "$CHECK/<target>" | grep -i qt > "$EV/ldd.txt"
   ```

   - `configure-check-exit-code.txt`が0以外の場合、compile行は得られない。step 3の`find-debug.log`だけで判定し、このstepは未判定と記録する。
   - `include-paths.txt`または`link-libs.txt`が0件の場合は、混在なしとは判定せず未判定とする（Qtを使うtargetがbuildされていない可能性がある）。
   - headerのdirectoryとlibraryのdirectoryが別のprefixなら混在である。headerのversionは`grep -h "define QT_VERSION_STR" <include>/QtCore/qconfig.h`（Qt 5、Qt 6ともconfigureが生成する）で読み、libraryのbuild文字列（step 5）と比べる。
5. libraryの出所とtoolchainの整合を確認する。

   ```bash
   QTCORE=$(grep -m1 -E 'libQt[56]Core' "$EV/ldd.txt" | awk '{print $3}')
   test -n "$QTCORE" || echo "未判定: QtCoreのpathを取れない"
   strings -a "$QTCORE" | grep -m1 "build; by" > "$EV/qtcore-build-string.txt"   # QtCoreに埋め込まれたbuild文字列
   readelf -p .comment "$QTCORE" | head > "$EV/qtcore-comment.txt"              # Qtをbuildしたcompilerとversion
   g++ -v 2>&1 | tail -1 >> "$EV/env-here.txt"                                  # 今のcompiler
   update-alternatives --display c++ 2>/dev/null >> "$EV/env-here.txt"          # Debian系
   ```

   QtがMSVC/MinGW/clang/gccのどれでbuildされたかと、今のcompilerが一致しない場合は不一致として記録する。Linuxのgcc同士はABI互換であるが、`_GLIBCXX_USE_CXX11_ABI`の指定が`CMAKE_CXX_FLAGS`にある場合はQt側と一致するか確認する。Qt 6はC++17対応compilerが必須である。
6. `debugging/investigate-build-failure.md`からsymbol不在で来た場合は、そこで挙げた4つの候補を照合する。
   - （a） version不一致: `include-paths.txt`にあるQtCore include directoryの`qconfig.h`の`QT_VERSION_STR`と`qtcore-build-string.txt`のversionが異なる。
   - （b） private API: undefinedのsymbolを宣言するheaderが`private/`配下で、`target_link_libraries`に`Qt6::<Module>Private`（Qt 5は`Qt5::<Module>Private`相当のinclude設定）が無い。
   - （c） namespace: `nm -DC --defined-only "$QTCORE" | grep -m1 "QObject::staticMetaObject"`が`<namespace>::QObject::staticMetaObject`の形になる。Qt 5は`qconfig.pri`の`QT_NAMESPACE`、Qt 6は`Qt6CoreTargets.cmake`の`INTERFACE_COMPILE_DEFINITIONS`の`QT_NAMESPACE=`と照合する。
   - （d） feature無効: `grep -h "QT_FEATURE_<feature名>" <include>/Qt<Module>/qt<module>-config.h <include>/QtCore/qconfig.h`の値が`-1`である。
   該当した候補と根拠を`decision-log.md`へ書く。どれにも該当しない場合はUnknownsに書く。
7. pkg-configを確認する（pkg-configを使うbuild、またはautotools/meson連携がある場合）。

   ```bash
   {
     pkg-config --modversion Qt6Core; pkg-config --variable=prefix Qt6Core      # Qt 6.1以降、pkg-config feature有効時のみ.pcがある
     pkg-config --modversion Qt5Core; pkg-config --cflags --libs Qt5Widgets
     pkg-config --list-all | grep -i '^Qt[56]' | head
   } > "$EV/pkg-config.txt" 2>&1
   ```

   `.pc`が複数prefixにある場合は`PKG_CONFIG_PATH`の順を記録する。
8. 自分のshellと自分のbuild directoryだけで、正しいQtへ固定して検証する。環境は変更しない。

   ```bash
   set -o pipefail
   QT_PREFIX=/opt/Qt/6.5.3/gcc_64                    # 期待するQt（Qt 5は例: /opt/Qt/5.15.2/gcc_64）
   export CMAKE_PREFIX_PATH="$QT_PREFIX"; unset Qt6_DIR Qt5_DIR QTDIR
   export PATH="$QT_PREFIX/bin:$PATH"
   cmake -S "$SRC" -B "$FIXED" --fresh -G Ninja -DCMAKE_PREFIX_PATH="$QT_PREFIX" 2>&1 | tee "$EV/configure-fixed.log"
   echo "$?" > "$EV/configure-fixed-exit-code.txt"
   cmake --build "$FIXED" 2>&1 | tee "$EV/build-fixed.log"
   echo "$?" > "$EV/build-fixed-exit-code.txt"
   ctest --test-dir "$FIXED" --output-on-failure 2>&1 | tee "$EV/ctest-fixed.log"   # testがある場合
   echo "$?" > "$EV/ctest-fixed-exit-code.txt"
   ldd "$FIXED/<target>" | grep -i qt > "$EV/ldd-fixed.txt"
   ```

   qmake projectは`mkdir -p "$FIXED-qmake" && (cd "$FIXED-qmake" && "$QT_PREFIX/bin/qmake" "$SRC/project.pro")`のようにfull pathで呼ぶ。`ldd-fixed.txt`のQt libraryがすべて`$QT_PREFIX`配下を指すことを確認する。`ldd-fixed.txt`が0行ならtarget名の誤りなので未判定とする。
9. known-good環境があれば差分を取る。両環境でstep 1〜2の出力を同じfile名で保存し、`diff`する。

   ```bash
   diff <(sort "$EV/env-good.txt") <(sort "$EV/env-here.txt") > "$EV/env-diff.txt"
   ```
10. 恒久的な修正を提案する。次のどれに当たるかを`decision-log.md`に書き、適用には承認を得る。
    - shell profile（`~/.bashrc`等）やCMakePresets.json（`cacheVariables.CMAKE_PREFIX_PATH`）の設定。
    - 不要なQtの削除、またはPATHからの除外（system Qtの変更は承認が必要）。
    - `CMakeLists.txt`の`find_package`のversion指定、`qt.conf`の追加。project fileの変更はuserの依頼範囲に限る。
    - toolchainの入れ替え（承認が必要）。
    userの既存build directoryの削除で直ると判断した場合は、削除はuserに依頼し、理由（cacheに古いprefixが残っていた等）と`CMakeCache.txt`の該当行を証拠に残す。
11. 原因をCOMMON.mdの5分類（Confirmed root cause / Strong hypothesis / Ruled-out causes / Unknowns / Confidence）で`decision-log.md`へ書く。

## 判定基準
- pass: `qt-inventory.md`に見つかった全Qtと期待するQtが記録され、混在/不一致の有無がstep 3〜7の出力（0件の項目は未判定と明記）付きで判定され、`build-fixed-exit-code.txt`が0で、`ldd-fixed.txt`のQt libraryがすべて期待するprefixを指し、原因をCOMMON.mdの5分類で記録している。恒久修正の案と、適用に必要な承認が`decision-log.md`にある。
- fail: step 8で正しいQtへ固定してもbuildが失敗する。この場合は環境側ではなくproject側として`debugging/investigate-build-failure.md`へ戻す。
- 未判定: 環境のshellへaccessできず、logだけで判断している。またはstep 4の抽出結果が0件で、step 8も実行できない。この場合は候補を列挙して停止する。
- 人が確認する3点:
  - （PMが確認できる点）`decision-log.md`で、packageの削除や変更など承認が要る操作すべてに承認者と日時があり、承認待ちの操作の数が要約5行目と合うか。
  - `find-debug.log`で最初に見つかった`Qt6Config.cmake`（Qt 5は`Qt5Config.cmake`）のpathと、`ldd.txt`のQtCoreのpathが同じprefixか。違えば混在である。
  - `ldd-fixed.txt`のQt libraryの行がすべて`$QT_PREFIX`配下を指し、`build-fixed-exit-code.txt`が0であること。

## 証拠
- `<evidence-root>/fix-qt-build-environment/`に次を保存する。
  - `env-here.txt`、`env-good.txt`、`env-diff.txt`、`qt-query.txt`、`qt-configs.txt`、`qt-cores.txt`。
  - `find-debug.log`、`include-paths.txt`、`link-libs.txt`、`ldd.txt`、`qtcore-build-string.txt`、`qtcore-comment.txt`、`pkg-config.txt`。
  - `configure-fixed.log`、`build-fixed.log`、`build-fixed-exit-code.txt`、`ctest-fixed.log`、`ldd-fixed.txt`。
  - `qt-inventory.md`: 見つかったQtのprefix、version、build compiler、用途。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- `QT_VERSION_STR`を`qconfig.h`へ生成: Qt 5は5.15.19 qtbase/configure.pri:1299、Qt 6は6.10.2 qtbase/configure.cmake:1553。
- QtCoreのbuild文字列（`... build; by <compiler>`）: 5.15.19 qtbase/src/corelib/global/qlibraryinfo.cpp:356、6.10.2 同:220。
- `QT_NAMESPACE`: 5.15.19 qtbase/configure.pri:1229（`qconfig.pri`）、6.10.2 qtbase/src/corelib/CMakeLists.txt:394-395（`INTERFACE_COMPILE_DEFINITIONS`）。

## 終了条件
- 完了: 判定基準のpassを満たす。
- 中断: 恒久修正にpackage install/uninstall、system Qtやtoolchainの変更が必要で、承認が無い。環境のshellへaccessできない。
- escalation: compilerとQtのABIが不一致で、どちらを変えるかがproject全体に影響する。vendor提供のtoolchainとQtの組み合わせが文書化されていない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1〜4時間、人の指示と確認 0.5〜2時間、承認待ちの暦日 0〜1日（packageの削除とinstallの承認）。見つかったQtの数と、混在を解くのに再buildが要るかで延びる。

## 成果物
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=何が混在していたか（Qt、compiler、環境変数）と直ったか、2行目=原因の側（OSのpackage、手で入れたQt、shellの設定、CIの設定）の見立て、3行目=暫定策（shell設定による一時的な固定）と検証済みか、4行目=影響する開発者の端末とCI、他のprojectへの影響、5行目=恒久修正の工数、恒久修正の承認待ち（package変更等）、6行目=risk上位3つ（他のprojectが壊れる、戻せるか）、7行目=恒久修正（package変更）を行うか、判断者と期限、8行目=担当と次の報告日。
- `COMMON.md`の報告8項目。
- `qt-inventory.md`と、採用したQt/compilerの組み合わせ。
- symbol不在から来た場合は、4候補の照合結果。
- 一時的な固定方法（shell設定）と、恒久修正の案（承認待ちのもの）。

## 次のPlaybook
- 固定後もproject側のerrorが残る → `debugging/investigate-build-failure.md`。引き継ぐ証拠: `build-fixed.log`、`environment.yaml`。
- 環境を一から作り直す方が早い → `environment/setup-development-environment.md`。引き継ぐ証拠: `qt-inventory.md`、`env-diff.txt`。
- cross compile環境（sysroot、host Qt）の混在 → `environment/setup-cross-compilation.md`。引き継ぐ証拠: `find-debug.log`。
- Yocto SDKの環境変数が原因 → `environment/setup-yocto-qt.md`。
- 他の開発者も同じ問題になる → `deployment/ci-cd-for-qt.md`または`deployment/create-qt-sdk.md`で環境を固定する。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
