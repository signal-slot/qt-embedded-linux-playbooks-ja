# Qt projectのdependencyを安全に更新する

## 目的
第三者libraryを、無関係な変更を増やさず、logical group単位で更新し、各段階のbuild/test結果とrollback pointを記録する。

## 前提条件
- 現在のdependency一覧とその取得方法（system package、vcpkg、Conan、FetchContent、git submodule、Yocto recipe）が分かる。Yocto recipeの場合は手順11の分岐を使う。
- 更新前のbuildとtestが通り、pass数を記録できる。
- package install、system libraryの変更、新versionのsource/packageのdownload、対象repositoryへのcommitは`COMMON.md`の承認対象である。project内のmanifest（`vcpkg.json`、`conanfile.*`、`CMakeLists.txt`）の変更は依頼範囲に限る。
- license変更を伴う更新、脆弱性を受容して更新しない判断、更新結果の顧客やvendorへの送付は、userだけでは決めない。userが組織に属する場合は、`COMMON.md`の「承認が必要な操作」にある組織の承認（上長、法務・知財、必要なら顧客とSoC vendor）の承認者と日付を`decision-log.md`に書く。agentは材料（license文言の差、CVEと影響範囲）を揃えるところまでにする。
- 作業は、対象repositoryから`git worktree add`で作ったscratchのworktreeで行う。そこでのlocal commitは承認不要である（`COMMON.md`）。
- Qt本体のversion変更は対象外である。`migration/qt-version-upgrade.md`または`migration/qt5-to-qt6.md`を使う。Qtに同梱された第三者component（qtbaseの`src/3rdparty`のlibpng、libjpeg、zlib、freetype、harfbuzz、pcre2等）も、このPlaybookでは更新しない。同梱componentにCVEが出た場合の対処は、Qtのpatch releaseへの更新か、Qtのconfigureを`-libpng system`のようなsystem library側へ切り替えることになるので、step 1の棚卸しで識別し、`support/legacy-qt-support.md`（旧Qtの場合）か`migration/qt-version-upgrade.md`へ回す。QUIP 4は、Qtの各release前にmaintainerが同梱componentの更新を確認し、更新を`[ChangeLog][Third-Party Code]`に書くと定め、QUIP 15はCore Security Teamが同梱componentのCVEを監視するとしている（https://code.qt.io/cgit/meta/quips.git/plain/quip-0004.rst 、https://code.qt.io/cgit/meta/quips.git/plain/quip-0015-Security-Policy.rst 、2026-10-14参照）。

## 入力
- 更新対象のlibraryと理由（脆弱性、機能、EOL、Qt version制約）。
- `deployment/release-readiness.md`または`maintenance/triage-qt-technical-debt.md`から来た場合は`grype.txt`、`sbom-components.txt`または`debt-register.md`。
- 対象platformとtoolchainの一覧、使用するQt prefix。

## 実行手順
0. pathを絶対pathの変数で固定し、scratchのworktreeを作る。
   ```bash
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/upgrade-dependencies"; mkdir -p "$EV"
   REPO=/abs/path/to/repository
   WT=/abs/path/to/scratch/dep-upgrade-wt          # 対象repository外
   QT=/abs/path/to/Qt/6.8.3/gcc_64
   git -C "$REPO" worktree add "$WT" -b dep-upgrade-scratch
   git -C "$WT" rev-parse HEAD | tee "$EV/rollback-point.txt"
   printf 'stage-0 %s\n' "$(git -C "$WT" rev-parse HEAD)" | tee "$EV/stage-commits.txt"
   ```
1. dependencyを棚卸しし、`dependency-inventory.md`に現在version、取得方法、直接/transitive、使用箇所を書く。
   ```bash
   set -o pipefail
   grep -rnE "find_package\(|pkg_check_modules\(|FetchContent_Declare\(|ExternalProject_Add\(|find_library\(" "$WT/CMakeLists.txt" "$WT/cmake/" | grep -v "Qt[56]" | tee "$EV/cmake-deps.txt"
   git -C "$WT" submodule status | tee "$EV/submodules.txt"
   conan graph info "$WT" --format=json > "$EV/conan-graph.json"     # Conan 2。pathはconanfileのあるdirectory
   vcpkg depend-info <package>                                         # vcpkg
   ```
   あわせて、使っているQtに同梱された第三者componentと、そのcomponentをQtが同梱版とsystem libraryのどちらで使っているかを記録する。
   ```bash
   set -o pipefail
   QTSRC=/abs/path/to/qt-source-of-the-same-version                    # 使っているQtと同じversionのsource（無い場合は承認を得て取得）
   find "$QTSRC" -name qt_attribution.json -path '*3rdparty*' -exec grep -H -E '"(Name|Version)"' {} + | tee "$EV/qt-bundled-3rdparty.txt"
   grep -h -o "system-[a-z0-9]*" "$QT/mkspecs/modules/qt_lib_core_private.pri" "$QT/mkspecs/modules/qt_lib_gui_private.pri" | sort -u | tee "$EV/qt-system-libs.txt"
   ```
   `qt-system-libs.txt`に`system-png`のようにある componentはsystem library（このPlaybookの更新対象になりうる）、無いcomponentはQt同梱版である（feature名とfileの根拠は根拠節）。Qt同梱版は`dependency-inventory.md`に「Qt同梱（対象外）」と書き、CVEがあれば上記の経路へ回す。
2. 更新前のbaselineを、新しく作ったbuild directoryのclean buildで取る。既存のbuild directoryのincremental buildは、warningが再出力されず件数が0になるので使わない。
   ```bash
   B0=/abs/path/to/scratch/build-dep-stage-0
   cmake -S "$WT" -B "$B0" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$QT"
   cmake --build "$B0" --parallel 2>&1 | tee "$EV/build-before.log"; echo "exit=${PIPESTATUS[0]}" | tee "$EV/build-before-exit.txt"
   grep -ci "warning:" "$EV/build-before.log" | tee "$EV/warnings-before.txt"
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$B0" --output-on-failure --output-junit "$EV/ctest-before.xml" 2>&1 | tee "$EV/ctest-before.log"
   ctest --test-dir "$B0" -N | tail -1    # "Total Tests: 0" なら比較の基準が無い。passにしない
   ldd "$B0/app" | grep -vE "libQt|libc\.|libstdc|libm\.|ld-linux|linux-vdso" | sort | tee "$EV/ldd-before.txt"
   ```
   warningの0件は、`build-before-exit.txt`が`exit=0`で、`build-before.log`にcompile行がある場合に限り「warning無し」と記録する。build logが空なら未判定とする。
3. 各libraryについて、新versionのchangelog、ABI/API変更、Qt versionとcompilerの制約、license変更を調べ、参照URLと参照日時を`evidence.md`に書く。license変更がある場合は、判断を法務・知財担当へ回し（`COMMON.md`の組織の承認）、回答を得るまでそのlibraryを更新しない。
4. 更新をlogical groupに分ける。同じmaintainerや同じ機能領域（例: 画像codec群、TLS関連）を1 groupとし、groupごとに手順5〜8を行う。1 groupの中でも1 libraryずつ更新する。stage番号`n`は1 libraryの更新ごとに1つ増やす。
5. 1 libraryを更新し、新しいbuild directoryでclean buildする。
   ```bash
   # $WT のmanifestを編集したあと（新versionのdownloadは承認を得てから）
   Bn=/abs/path/to/scratch/build-dep-stage-<n>
   cmake -S "$WT" -B "$Bn" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$QT"
   cmake --build "$Bn" --parallel 2>&1 | tee "$EV/build-<lib>-<ver>.log"; echo "exit=${PIPESTATUS[0]}" | tee -a "$EV/build-<lib>-<ver>.log"
   grep -ci "warning:" "$EV/build-<lib>-<ver>.log"
   ```
   build errorがAPI変更によるものなら、修正はそのlibraryの呼び出し箇所に限る。
6. ABIとlink依存の差分を確認する。shared libraryを配布している場合は`abidiff`を使う。
   ```bash
   ldd "$Bn/app" | grep -vE "libQt|libc\.|libstdc|libm\.|ld-linux|linux-vdso" | sort > "$EV/ldd-stage-<n>.txt"
   diff "$EV/ldd-before.txt" "$EV/ldd-stage-<n>.txt" | tee "$EV/ldd-stage-<n>.diff"
   abidiff /abs/path/to/old/libfoo.so.1 /abs/path/to/new/libfoo.so.1 | tee "$EV/abidiff-<lib>.txt"; echo "abidiff exit=${PIPESTATUS[0]}" | tee -a "$EV/abidiff-<lib>.txt"
   # libabigailのexit codeはbit field: 1=error、2=usage error、4=ABI変更、8=非互換なABI変更
   ```
7. testを実行し、behavior changeを記録する。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=offscreen ctest --test-dir "$Bn" --output-on-failure --output-junit "$EV/ctest-<lib>-<ver>.xml" 2>&1 | tee "$EV/ctest-<lib>-<ver>.log"
   timeout 30s env QT_QPA_PLATFORM=offscreen "$Bn/app" --version > "$EV/version-<lib>-<ver>.txt" 2>&1
   ```
   `--version`はapplication固有のoptionに置き換える。pass数が減ったら、そのlibraryの更新を戻し（`git -C "$WT" checkout <stage-(n-1)のcommit> -- .`。commitは`stage-commits.txt`にある）、原因を`decision-log.md`に書いてから次へ進むかuserに確認する。
8. stageをscratchのworktreeでlocal commitし、前のstageとの差分だけをpatchとして保存する。各patchは前のstageからの差分なので、逆順に`git apply -R`すれば1 stageずつ戻せる。tagは対象repositoryと共有されるので作らず、commit hashを`stage-commits.txt`に記録する。
   ```bash
   set -o pipefail
   PREV=$(tail -1 "$EV/stage-commits.txt" | cut -d' ' -f2)
   git -C "$WT" add -A && git -C "$WT" commit -m "deps: <lib> <old> -> <new>"
   CUR=$(git -C "$WT" rev-parse HEAD); printf 'stage-<n> %s\n' "$CUR" | tee -a "$EV/stage-commits.txt"
   git -C "$WT" diff "$PREV..$CUR" > "$EV/stage-<n>-<lib>-<ver>.patch"
   git -C "$WT" diff --stat "$PREV..$CUR" | tee "$EV/stage-<n>-<lib>-<ver>.patch.stat"
   ```
   `rollback.md`には、rollback point（`rollback-point.txt`のcommit hash）、各stageのpatch file、戻す順序（stageの逆順）、lock fileの旧内容を書く。対象repositoryへのcommitはuserの承認を得てから行う。
9. 脆弱性が理由の更新では、更新後のinstall treeでSBOMとscanを再実行する。
   ```bash
   INST=/abs/path/to/scratch/install-dep-stage-<n>
   cmake --install "$Bn" --prefix "$INST"
   syft dir:"$INST" -o spdx-json > "$EV/sbom-after.spdx.json"     # SPDX 2.3 JSON
   python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); [print(p.get("name"), p.get("versionInfo")) for p in d.get("packages",[])]' "$EV/sbom-after.spdx.json" | sort -u > "$EV/sbom-after-components.txt"
   grep -i "<lib>" "$EV/sbom-after-components.txt"    # 更新したlibraryが新versionで載っていること
   grype "sbom:$EV/sbom-after.spdx.json" --fail-on high > "$EV/grype-after.txt" 2>&1; echo "exit=$?" >> "$EV/grype-after.txt"   # --fail-on はseverity以上があるとexit 2
   ```
   更新したlibraryがSBOMに載っていない場合（static linkやFetchContentで検出されない場合）、grypeの結果はそのlibraryについて何も示さない。その場合は対象CVEの修正versionと`sbom-after-components.txt`以外の根拠（lock file、`FetchContent_Declare`の`GIT_TAG`）で確認し、`decision-log.md`に書く。
10. 対象platformごとに手順5〜7を繰り返す。CIで行う場合は`deployment/ci-cd-for-qt.md`のjobを使い、job logを証拠にする。
11. 依存をYoctoのrecipeで管理している場合（製品image内のlibrary）は、手順1、2、5〜9を次に読み替える。Qt本体のrecipe（meta-qt5/meta-qt6）の更新は対象外で、`embedded/yocto-qt-integration.md`を使う。recipe、`.bbappend`、`local.conf`、layerの変更は対象repository（製品のlayer）の変更なので、依頼範囲に限り、build directoryは新しく作る。image buildは1時間を超える見込みなので、`COMMON.md`の停止条件に従い見積もりを示して承認を得る。
    ```bash
    set -o pipefail; EV="${EVIDENCE_ROOT:?}/upgrade-dependencies"; mkdir -p "$EV"
    PN=<recipe名>; IMAGE=<image名>                                   # 例: PN=libpng IMAGE=core-image-weston
    bitbake-layers show-layers | tee "$EV/yocto-layers.txt"
    bitbake-layers show-recipes "$PN" | tee "$EV/yocto-recipe-$PN.txt"           # 候補versionと提供layer
    bitbake-layers show-appends | grep -A3 "^$PN" | tee "$EV/yocto-appends-$PN.txt"
    bitbake -e "$PN" | grep -E "^(PV|SRCREV|SRC_URI|LICENSE|LIC_FILES_CHKSUM)=" | tee "$EV/yocto-env-$PN-before.txt"
    ```
    更新の方法は次の3つから選び、選んだ理由を `decision-log.md` に書く。
    - layerのbranchを、同じYocto releaseの新しいcommitへ更新する（stable releaseのpoint release）。他のrecipeも同時に変わるので、`git -C <layer> log --oneline <旧commit>..<新commit> -- recipes-*/`で変わるrecipeを列挙し、1 groupとして扱う。
    - 製品のlayerの`.bbappend`で`SRCREV`（gitのrecipe）か、新しいversionのrecipe（`<pn>_<新version>.bb`）を製品のlayerに置き、`PREFERRED_VERSION_<pn>`で選ぶ。tarballのrecipeは`PV`だけを変えても`SRC_URI[sha256sum]`が合わないので、新しいversionのrecipeを置く。
    - 修正patchだけを`.bbappend`の`SRC_URI += "file://<patch>"`で当てる。patchの管理は`support/maintain-private-qt-patchset.md`と同じ規則（`Upstream-Status:`、外す条件）にする。
    1 recipeずつ、`bitbake -c patch "$PN"`でpatchが当たることを確かめ、`bitbake "$PN"`と`bitbake "$IMAGE"`を実行し、exit codeを`evidence.md`に書く。`bitbake -e "$PN"`を`yocto-env-$PN-after.txt`に取り、`LICENSE`と`LIC_FILES_CHKSUM`の差を確かめる。差があればlicense変更として手順3と同じく法務・知財担当へ回す。
    脆弱性が理由の更新では、image単位で確かめる。Yocto 5.3（whinlatter）以前は `cve-check` class（`local.conf` に `INHERIT += "cve-check"`）を使い、`bitbake "$IMAGE"` の後に `${DEPLOY_DIR_IMAGE}` の `<IMAGE_NAME>.json` と `${LOG_DIR}/cve/cve-summary.json` を見る。Yocto 6.0（wrynose）以降のOE-coreには `cve-check` classが無く、`sbom-cve-check`（`OE_FRAGMENTS += "core/yocto/sbom-cve-check"`）がimageのSPDXを検査する。SBOMは `create-spdx` class（`INHERIT += "create-spdx"`。distroで既に有効なことがあるので `bitbake -e "$IMAGE" | grep "^INHERIT="` で確かめる）で作り、scarthgapはSPDX 2.2、styhead以降はSPDX 3.0になる。更新前後のimageで対象CVEの状態（`Unpatched`/`Patched`/`Ignored`）を比べ、`decision-log.md` に書く。image manifest（`${DEPLOY_DIR_IMAGE}/<IMAGE_NAME>.manifest`）の更新前後の差も保存する。
    testはtarget上で行う（`COMMON-QT.md`の「target上の道具」。flashとdeployは承認対象）。target上でtestを実行できない場合は、`bitbake -c testimage "$IMAGE"`（`testimage` classが有効な場合）か、未検証として報告する。rollbackは、layerのcommitと `.bbappend` の変更をstageごとに `stage-commits.txt` に記録する方法で、手順8と同じに扱う。

## 判定基準
- pass: `ctest-before.xml`のtest数が1以上で、全stageで`ctest`のpass数がbaseline以上である。減った場合は戻してある。
- pass: 各stageの`ldd-stage-<n>.diff`が更新対象libraryとそのtransitiveに限られている。
- pass: 各stageのpatchが前のstageとの差分であり（`stage-commits.txt`の連続する2つのcommitの間の`git diff`）、`rollback.md`が保存されている。
- pass: 脆弱性対応の場合、更新したlibraryが`sbom-after-components.txt`に新versionで載り、`grype-after.txt`で対象CVEが消えている。SBOMに載らないlibraryは、手順9の別の根拠が`decision-log.md`にある。
- pass: 変更fileが manifest、lock file、API変更の呼び出し箇所に限られている。
- fail: 無関係なrefactorが混ざっている、または複数libraryを同時に更新してtestが落ちた。
- 未判定: 対象platformの一部でbuild/testできない。該当platformを「未検証」として報告する。
- pass（Yoctoの場合）: 更新したrecipeごとに`yocto-env-<pn>-before.txt`と`-after.txt`があり、`LICENSE`/`LIC_FILES_CHKSUM`の差の有無と、脆弱性対応なら更新前後のimageでの対象CVEの状態が`decision-log.md`にある。
- 人が確認する3点:
  - `ctest-before.xml`と各`ctest-<lib>-<ver>.xml`のtest数とpass数を並べ、baseline以上か（test数0のstageが無いか）。
  - `stage-commits.txt`の連続する2 commitの`git diff --stat`を1つ自分で実行し、manifest、lock file、呼び出し箇所以外のfileが無いか。脆弱性対応なら`sbom-after-components.txt`に更新したlibraryが新versionで載り、`grype-after.txt`に対象CVEが無いか。license変更があれば法務・知財担当の回答が`decision-log.md`にあるか。
  - （PMが確認できる点）報告のupgrade結果の表で更新したlibraryがすべて`rollback.md`のいずれかのstageに載っていて（1 stageで複数を更新した場合も漏れが無く）、未検証のplatformの件数と担当が報告にあるか。license変更、脆弱性を受容して更新しない判断、外部への送付のそれぞれに、承認者と日付が`decision-log.md`にあるか。

## 証拠
- `<evidence-root>/upgrade-dependencies/`に保存する。
- `dependency-inventory.md`、`cmake-deps.txt`、`rollback-point.txt`、`stage-commits.txt`、`rollback.md`、`build-before.log`、`warnings-before.txt`、`ctest-before.xml`、`ldd-before.txt`、`ctest-<lib>-<ver>.xml`、`build-<lib>-<ver>.log`、`ldd-stage-*.diff`、`stage-*.patch`、`sbom-after.spdx.json`、`sbom-after-components.txt`、`grype-after.txt`、`abidiff`出力。
- Yoctoの場合: `yocto-layers.txt`、`yocto-recipe-<pn>.txt`、`yocto-appends-<pn>.txt`、`yocto-env-<pn>-before.txt`、`yocto-env-<pn>-after.txt`、更新前後のimage manifestとCVEの結果（`cve-summary.json`か`sbom-cve-check`の出力）。
- 必須の共通file: `environment.yaml`、`evidence.md`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: source照合済み。
- Qt 6のsystem library feature名: 6.10.2 `qtbase/src/gui/configure.cmake:1176`（`system-png`等）。enabled featureの一覧が`mkspecs/modules/qt_lib_<module>_private.pri`に入ることはQt 6.11.2のinstall treeで確認した。
- QUIP 4（https://code.qt.io/cgit/meta/quips.git/plain/quip-0004.rst ）とQUIP 15（https://code.qt.io/cgit/meta/quips.git/plain/quip-0015-Security-Policy.rst ）、2026-10-14参照。
- `conan graph info`: https://docs.conan.io/2/reference/commands/graph/info.html （2026-10-12参照。formatはhtml/json/dot）。`vcpkg depend-info`: https://learn.microsoft.com/en-us/vcpkg/commands/depend-info （2026-10-12参照）。
- abidiffのexit code: https://sourceware.org/libabigail/manual/abidiff.html "Return values"（2026-10-12参照）。
- Yoctoの`cve-check` classと変数: OE-core scarthgap `meta/classes/cve-check.bbclass:41-56`（`CVE_CHECK_SUMMARY_DIR ?= "${LOG_DIR}/cve"`、`CVE_CHECK_MANIFEST_JSON ?= "${IMGDEPLOYDIR}/${IMAGE_NAME}.${CVE_CHECK_MANIFEST_JSON_SUFFIX}"`）。kirkstone〜whinlatterには`meta/classes/cve-check.bbclass`があり、wrynoseとmasterには無く、代わりに`meta/classes-recipe/sbom-cve-check.bbclass`（`OE_FRAGMENTS += "core/yocto/sbom-cve-check"`）がある。`meta/classes/create-spdx.bbclass`はscarthgapで`inherit create-spdx-2.2`、styhead以降は`inherit create-spdx-3.0`。いずれも https://git.openembedded.org/openembedded-core/plain/ の各branchで2026-10-14に確認した。
- syft 1.54.1とgrype 0.120.1の`--help`（`syft [SOURCE]`、`dir:<path>`、`-o spdx-json`、`sbom:<path>`、`--fail-on`）。

## 終了条件
- 完了: 判定基準のpassをすべて満たし、証拠が保存されている。
- 中断: 新versionが対象Qt versionまたはcompilerに対応していない。代替versionを列挙して報告する。
- 中断: system packageの変更、またはdownloadの承認が得られない。
- escalation: license変更、ABI互換に影響する公開libraryの更新、脆弱性の受容判断は人へ回す。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1 libraryあたり1〜3時間（clean build、ABI差分、test。platformごとに繰り返す）、人の指示と確認 1 groupあたり0.5〜2時間、承認待ちの暦日 1〜5日（downloadとsystem packageの承認。license変更の法務・vendorの回答待ちは別に契約上の応答期限で数える）。更新するlibrary数と対象platform数に比例して延びる。

## 成果物
- `COMMON.md`の「顧客向け要約」8行と報告8項目。このPlaybookでの読み替え:
  1. 結論は「更新できた／一部だけ／できない」と、更新したlibraryの数と確度。
  2. 「この作業が証明しないこと」（例: testの無い機能の動作、未検証のplatform）。
  3. 戻し方（`rollback.md`）の有無。
  4. 影響範囲は製品とplatform、image再buildとOTAでの配布の要否、再試験の範囲、license条件の変化と法務の確認の段階。
  5. いつといくらは、残りの更新の人日と暦日。法務やvendorの回答待ちは契約上の応答期限（あれば）、無ければ「未確定（確定に必要な作業、担当、確定予定日）」。
  6. riskは振る舞いが変わった箇所と、更新しなかった脆弱性で顧客に起きること。
  7. 決めてほしいことは、license変更を伴う更新を進めるか、更新しない脆弱性を受容するか。判断者はPMと法務・知財。
  8. 体制は担当、承認者、法務・vendorへの依頼と回答期限、次の報告日。
- upgrade結果（library、旧version、新version、stage、test結果）。
- compatibility差分（API変更で直した箇所、behavior change）。
- `rollback.md`。

## 次のPlaybook
- 更新後にtestが落ち、原因がlibrary側か不明な場合は`testing/investigate-test-failures.md`へ移る。`ctest-<lib>-<ver>.xml`とbuild logを引き継ぐ。
- 更新後に配布treeへ反映する場合は`deployment/qt-application-deployment.md`へ移る。`ldd-stage-*.diff`と`sbom-after.spdx.json`を引き継ぐ。
- release判定へ戻る場合は`deployment/release-readiness.md`へ移る。`grype-after.txt`と`sbom-after-components.txt`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
