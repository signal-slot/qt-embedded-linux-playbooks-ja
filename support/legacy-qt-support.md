# EOL/旧Qt製品を保守する

## 目的
supportが終了した、または終了が近いQt versionを使う製品について、正確なQt構成を特定し、toolchain互換・security fix・patchの状態を評価して、保守可能なbuildと移行riskを示す。

## 前提条件
- 製品のsource、build script、使用中のQt（binaryまたはsource）にアクセスできる。
- Qt sourceを取得・buildできる。vendor Qt（Yocto、distribution package）の場合はrecipeまたはpackage情報にアクセスできる。
- licenseに関する判断（商用license、LGPL義務、commercial-only sourceの利用）は行わず、材料を揃えて人へ回す。
- 製品repositoryとtarget機器は変更しない。build確認は自分のbuild directoryで行う。
- 製品binaryの実行は副作用（設定file、network、device操作）がありうるので、実行ごとにuserの承認を得る。承認が無い場合は、実行を伴わない方法（deployされたfileの一覧、`ldd`、`strings`）だけで判定する。
- Qt sourceやtarballのdownloadは承認を得てから行う。

## 入力
- 製品が使うQtのversion（分かる範囲）と取得元。
- 製品のtarget platform、toolchain、OS/BSP。
- 保守の目的（build継続、特定bugの修正、security対応、新compilerへの追従）。
- 既知の製品固有patch一覧があればそれ。

## 実行手順
1. 出力先を初期化し、使用中のQt versionを3つの方法で特定して、結果が一致することを確認する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/legacy-qt-support"; mkdir -p "$EV"
   QMAKE="${QMAKE:?}"                    # 製品のbuildに使うqmakeの絶対path（Qt 6はqmake6の場合もある）
   QT_SRC="${QT_SRC:-}"                  # Qt sourceのgit tree（自前buildや調査用clone）がある場合の絶対path
   # 方法1: qmake -query（`$QMAKE`は絶対pathなので、PATHを通さずに使える）
   "$QMAKE" -query QT_VERSION | tee "$EV/version-qmake.txt"
   # 方法2: qconfig.hのversion定義
   grep -E "define QT_VERSION_STR" "$("$QMAKE" -query QT_INSTALL_HEADERS)/QtCore/qconfig.h" | tee "$EV/version-header.txt"
   # 方法3: QtCore libraryに埋め込まれたbuild文字列
   strings -a "$("$QMAKE" -query QT_INSTALL_LIBS)/libQt5Core.so.5" | grep -m1 "build; by" | tee "$EV/version-strings.txt"   # Qt 6は libQt6Core.so.6
   ```
   方法3の文字列は、Qt 5.15ではlibrary内で`This is the QtCore library version Qt 5.15.x (... build; by ...)`と連結されているが、Qt 6では`This is the QtCore library version %s`とbuild文字列が別になっている。そのため、両方で`grep "build; by"`を使う。Qt 6では`Qt 6.10.2 (x86_64-little_endian-lp64 shared (dynamic) release build; by GCC ...)`の形で出る（根拠節）。target機器上のbinaryは、方法3の行からversion、compiler、build種別を読む。3つの値（`version-qmake.txt`、`version-header.txt`、`version-strings.txt`）を`environment.yaml`に書く。いずれかが空の場合は、その方法を「未判定」とし、一致したとは扱わない。
2. source取得元とpatchの有無を特定する。
   - Yocto: `bitbake -e qtbase | grep -E "^(PV|SRC_URI|SRCREV)="`で版と`.patch`の一覧を取る。recipeのdirectory（`find <layer> -name 'qtbase*.bb'`で探す。meta-qt5は`recipes-qt/qt5/`）にある`.patch`を数える。
   - distribution package: `dpkg -s libqt5core5a | grep Version`または`rpm -q --changelog qt5-qtbase | head -40`。
   - 自前build: `git -C "$QT_SRC/qtbase" describe --tags`と`git -C "$QT_SRC/qtbase" log --oneline v5.15.2..HEAD`でtag以降のcommit数を取る。
   patch数と出典を`patch-inventory.md`に書く。vendor patchがある場合、内容の分類は`support/maintain-private-qt-patchset.md`で行う。
3. 現在のtoolchainでbuildできるかを確認する。製品とQtを現行compilerでbuildし、最初のerror行を記録する。
   ```bash
   c++ --version | head -1
   cmake --build <自分で作ったbuild directoryの絶対path> > "$EV/build.log" 2>&1; echo "build exit=$?"
   grep -m5 -E "error:|error C[0-9]+" "$EV/build.log"
   ```
   古いQtと新しいcompilerの典型は、`std::numeric_limits`等のmissing include（GCC 11以降で`<limits>`を暗黙にincludeしなくなった）、C++17で削除された`std::auto_ptr`/`std::random_shuffle`、`-std=`の既定変更である。各errorについて、upstreamの対応commitを対象branchで探す。
   ```bash
   git -C "$QT_SRC/qtbase" log --oneline v5.15.2..origin/5.15 -- <error行のfile>
   ```
   見つかったcommitは`support/backport-qt-fix.md`の入力にする。製品側で`-std=c++17`を指定している場合、Qt 5.15は`CONFIG += c++17`で、Qt 6はC++17が最低要件である点を`decision-log.md`に書く。
4. 製品が使うQt moduleとpluginを列挙する。security影響の判定に使う。主な根拠は、製品と一緒にdeployされたfileの一覧と、静的linkの一覧にする。
   ```bash
   set -o pipefail
   ldd <製品binary> | grep -i qt | tee "$EV/ldd.txt"
   find <deploy先のplugin directory> -name '*.so*' | sort | tee "$EV/deployed-plugins.txt"     # 例: <install prefix>/plugins
   find <deploy先のlib directory> -name 'libQt*' | sort | tee "$EV/deployed-libs.txt"
   ```
   static buildでは`ldd`にQtが出ないので、製品のbuild設定（`.pro`の`QT +=`、CMakeの`target_link_libraries`、static pluginの`Q_IMPORT_PLUGIN`/`qt_import_plugins`）から静的にlinkしたmoduleとpluginを列挙し、`modules.md`に書く。一覧が0件の場合は、deploy先のpathが正しいかを確認し、0件のままならその方法を「未判定」とする。補助として、userの承認を得た場合にだけ製品binaryを起動し、loadされたpluginを記録する。
   ```bash
   QT_DEBUG_PLUGINS=1 QT_QPA_PLATFORM=offscreen timeout 30 <製品binary> > "$EV/plugin-load.log" 2>&1; echo "exit=$?"
   grep -E "(^|[^n])loaded library" "$EV/plugin-load.log" | sort -u > "$EV/loaded-plugins.txt"
   ```
   `loaded library`の文言はQt 5.15とQt 6の両方にある。語順は、Qt 5.15〜6.3は`loaded library "<path>"`、Qt 6.4以降は`"<path>" loaded library`である。grepは`unloaded library`の行を除く。`loaded library`はdlopenの成功を示すだけで、pluginのintegrationが作られたことや使われたことの証明ではない。Qt 6ではcategory `qt.core.library`に出力され、`QT_DEBUG_PLUGINS`で有効になる（根拠節）。imageformats等のpluginは画像を読むまでloadされないので、この一覧は起動時にloadされたものだけであり、影響範囲の否定には使わない。link先library、deployされたplugin、静的linkの一覧を`modules.md`に書く。QtWebEngine、QtNetwork（TLS）、QtSvg、imageformats（libpng/libjpeg内蔵か外部か）は特に記録する。Qt同梱の第三者component（`src/3rdparty`）は、同じversionのQt sourceの`qt_attribution.json`からnameとversionを、Qtのinstall treeの`mkspecs/modules/qt_lib_core_private.pri`と`qt_lib_gui_private.pri`の`system-*` featureから同梱版かsystem libraryかを記録する（`maintenance/upgrade-dependencies.md`のstep 1と同じcommand）。
5. security fixの必要性を調べる。NVD（`https://nvd.nist.gov/`）でkeyword `qt`と対象moduleで検索し、Qt Projectの一覧 List of known vulnerabilities in Qt products（`https://wiki.qt.io/List_of_known_vulnerabilities_in_Qt_products`。CVEごとにAffected versionsとFixedが載る）と、announce@qt-project.orgのarchive（`https://lists.qt-project.org/`）を確認する。QUIP 15では、security issueはCVE公開後にannounce@qt-project.orgとcommercial licenseeへ通知され、各minor versionで修正されたsecurity issueはその修正を含む最初のpatch releaseのchange fileに載る。fixの提供が保証されるのは最新releaseとその1つ前のminor versionだけで、LTSへの提供は約束されていない（https://code.qt.io/cgit/meta/quips.git/plain/quip-0015-Security-Policy.rst 、いずれも2026-10-14参照）。これはQt Projectとしての約束である。商用LTSでは、保守期間中maintenance releaseとsecurity patchが提供される。OSS版は次のminor releaseまでで、その後は商用releaseの12か月後にdelayed patchとして公開される（`GLOSSARY.md`の「LTS」、maintenance periods page）。CVEごとに、影響module、影響version範囲、fix version、製品がそのmoduleを使うか（step 4の結果）を`cve-assessment.md`に表で書く。参照URLと参照日時を`evidence.md`に書く。使っていないmoduleのCVEは「影響外」とし、その根拠（`deployed-plugins.txt`、`deployed-libs.txt`、静的linkの一覧のどれにも無い）を書く。Qt同梱の第三者component（libpng、libjpeg、zlib、freetype、harfbuzz等）のCVEは、upstream componentのCVEとして別に検索し、`qt_attribution.json`のversionと比べる。対処はQtのpatch release（同梱componentを更新したもの。QUIP 4により`[ChangeLog][Third-Party Code]`に載る）への更新か、configureでsystem library側（例: `-libpng system`、`-zlib system`）へ切り替えてsystem libraryを更新するかのどちらかで、選んだ経路と理由を`decision-log.md`に書く。
6. 必要なfixが新しいbranchにあるかを確認する。
   ```bash
   git -C "$QT_SRC/qtbase" log --oneline --all --grep="CVE-2023-"
   git -C "$QT_SRC/qtbase" log --oneline v5.15.2..origin/5.15 | wc -l
   ```
   Qt 5.15は5.15.3以降がcommercial-onlyとして先に出て、後から`v5.15.<n>-lts-lgpl` tagでOSS公開される。公開の有無は、公開originのbranchかtagにfix commitが含まれるかで判定する（`git -C "$QT_SRC/qtbase" branch -r --contains <fix commit>`と`tag --contains`。手順は`support/backport-qt-fix.md`のstep 3）。公開originのbranchにあれば、公開tagが無くても公開済み（未release）として扱う。公開originで見つからない場合は「公開treeに無い」とだけ記録し、Jiraの「Fix versions」と、userの組織がcommercial licenseeならSupport Center（`GLOSSARY.md`の「Support Center」、https://account.qt.io/support ）での確認経路を示す（`support/backport-qt-fix.md`のstep 4）。licenseeかどうかをuserが知らない場合は、社内のQt license管理者（Qt Accountの管理者）に確認してもらう。licenseeであっても、対象versionがThe Qt Companyの標準supportの期間内か、顧客の契約が標準（Standard、Premium）、Extended Support（ES、EoSのversionの技術support。project別で1 ticket最大5時間）、Extended Security Maintenance（ESM、security patchのみで技術supportを含まない。3年、各開発者にactiveなDeveloper Licenseが要る、第三者libraryは対象外、対象は5.15と6.5）、Premium Security Maintenance（PSM）のどれかを、出典（URLと参照日）付きで`decision-log.md`に書く。条件の出典は`GLOSSARY.md`の「Support Center」にある。Qt 5.15の標準supportは2025-05-26（subscription保有者。legacy licenseは2023-05-26）に、Qt 6.5は2026-04-03に終了した（qt.io blog「Extended Security Maintenance for Qt 5.15 begins May 2025」、2025-03-12、https://www.qt.io/blog/extended-security-maintenance-for-qt-5.15-begins-may-2025 、https://www.qt.io/development/qt-framework/security-maintenance 、2026-10-14参照）。契約が対象versionを含まない場合は、Support Centerを経路の候補から外すか、契約の要否をuserへの確認事項にする。問い合わせはuserが組織の承認（`COMMON.md`の「承認が必要な操作」）を得て行う。公開までの期間は推測せず、tagの日付で確認する。製品のlicense（商用かLGPL/GPLか）と、必要なfixがどのtagに含まれるかを`decision-log.md`に書き、適用可否の判断は人へ回す。KDEのQt 5 patch collection（`invent.kde.org/qt/qt/qtbase`の`kde/5.15` branch）に同等fixがある場合は、その出典も書く。Qt 6のLTS branchも同じ形で、通常tagの後は`-lts-lgpl` tagになる（`GLOSSARY.md`の「LTS」。参照時点のtagの範囲は根拠節）。実行時点の一覧は`git ls-remote --tags https://code.qt.io/qt/qtbase.git`で取り直し、参照日時を書く。
7. 製品固有patchと一般fixを分離する。`patch-inventory.md`の各patchを「製品固有（upstream不適）」「一般fix（upstream済み/未済）」「workaround（upstream fixで不要になる）」に分類する。upstream済みかは`support/maintain-private-qt-patchset.md`の方法（Change-Id検索、`git cherry`）で確認する。
8. 保守可能なbuildを再現する。clean環境でQtと製品をbuildし、既存のtestまたはsmoke実行が通ることを確認する。製品binaryのsmoke実行はuserの承認を得てから行う。
   ```bash
   set -o pipefail
   QT_QPA_PLATFORM=offscreen timeout 30 <製品binary> --version > "$EV/smoke.log" 2>&1; echo "exit=$?" | tee -a "$EV/smoke.log"
   ```
   `exit=124`はtimeoutで、smoke実行の成功とは扱わない。
   build手順、所要時間、必要なhost packageを`build-notes.md`に書く。tarballから取る場合は`sha256sum`の値を書く。
9. 移行riskを列挙する。次の項目ごとに「現状」「放置した場合のrisk」「対応先Playbook」を`migration-risk.md`に書く。
   - security fixが受けられない（CVE一覧の未対応分）。
   - toolchain/OS更新でbuildできなくなる（step 3のerror）。
   - platform変更（X11→Wayland、OpenGL→Vulkan/RHI、HiDPI）で動かない。
   - 依存library（OpenSSL 3、ICU、libpng）の更新に追従できない。
   - 人材・documentationの入手性。
   移行先は`migration/qt5-to-qt6.md`（Qt 5→6）または`migration/qt-version-upgrade.md`（Qt 6内）である。
10. PMと経営が選ぶための比較表を`options.md`に作る。案は「ES/ESMを契約して使い続ける」「Qt 6（または新しいLTS）へ移行する」「自社でpatchを持って保守する」「外部委託」の4つを必須とし、userが求めれば「現状のまま受容する」を足す。ES/ESMの行の前提には`GLOSSARY.md`の「Support Center」の条件を書き、とくに各開発者のDeveloper Licenseの要否を「未確定の費用」に入れる。
   | 案 | 費用の桁と未確定の費用 | 暦日 | 残るsecurity risk | 製品の保守終了まで持つか | 推奨と理由 |
   |---|---|---|---|---|---|
   | ES/ESM継続 | 契約金額はThe Qt Companyの見積もり待ち（未確定）。各開発者のDeveloper Licenseの要否（未確定）。社内工数はpatch適用と再検証の人日 | 契約手続きの期間（未確定） | ESMはsecurity patchだけで技術supportを含まず、第三者libraryは対象外。`cve-assessment.md`の影響ありの件数のうち、契約で修正が届く見込みの件数 | ESMの期間（3年）と製品の保守終了の比較 | |
   | ES/ESMの条件（参考行） | ESM: security patchのみ、3年、各開発者にactiveなDeveloper License、第三者library対象外、対象は5.15と6.5。Extended Support: project別、1 ticket最大5時間。PSMは別契約（`GLOSSARY.md`の「Support Center」） | 該当なし | 該当なし | 該当なし | |
   | Qt 6へ移行 | `consulting/estimate-qt-work.md`の計画値と上限を引き継ぐ。無ければ「未見積もり」 | 同じく引き継ぐか「未見積もり」 | 移行後に残る件数 | 移行先versionのsupport終了と製品の保守終了の比較 | |
   | 自社でpatch保守 | `patch-inventory.md`の件数と、`support/maintain-private-qt-patchset.md`の年間工数（人日）。無ければ「未見積もり」 | 初回のbackportにかかる暦日 | 公開されないfixを自社で追えない分。step 6で「公開treeに無い」とした件数 | 人と知識を保守終了まで維持できるか（userに確認） | |
   | 外部委託（Qt Professional Services、Qt Partner、他のconsultant） | 委託先の見積もり待ち（未確定）。社内工数は委託先との調整と受け入れ検証の人日 | 契約手続きと委託先の着手までの期間（未確定） | 委託範囲に入らない分（委託範囲は委託先と決める） | 委託契約の期間と製品の保守終了の比較 | |
   費用の金額、契約の要否、どの案を採るかはPM・経営と法務が決める。agentの「推奨と理由」は技術的な理由（残る件数、build継続の見込み）に限り、金額の比較を書かない。外部の回答待ち（The Qt Company、vendor）は契約上の応答期限（あれば）を書き、無ければ「未確定（確定に必要な作業、担当、確定予定日）」と書く。ES/ESMと外部委託の相談先は、既存顧客ならSupport Center（https://account.qt.io/support ）かaccount manager、それ以外はContact Sales（https://www.qt.io/contact-us ）。Professional Servicesはhttps://www.qt.io/qt-professional-services 、Qt Partnerはhttps://www.qt.io/contact-us/partners 。問い合わせはuserが組織の承認を得て行う。

## 判定基準
- pass: `environment.yaml`のQt versionが、step 1の3方法（`qmake -query QT_VERSION`、headerの`QT_VERSION_STR`、QtCoreの`build; by`文字列）で一致し、取得元とpatch数が特定されている。
- pass: 現行toolchainでbuildできる、またはbuild失敗の最初のerrorとupstream対応commitが特定されている。
- pass: `cve-assessment.md`に、検索したCVEごとの影響module・影響範囲・製品での使用有無・判定が書かれている。
- pass: `patch-inventory.md`の各patchが3分類（製品固有、一般fix、workaround）のいずれかに入っている。
- pass: `modules.md`の根拠が、deployされたfileの一覧または静的linkの一覧である（起動時のplugin load logだけを根拠にしていない）。
- pass: `options.md`に4案（ES/ESM継続、移行、自社保守、外部委託）とES/ESMの条件の行の比較表があり、金額の欄が見積もり待ちか未見積もりと書かれている（agentが金額を推定していない）。
- pass: `migration-risk.md`の各行に対応先Playbookがあり、license判断を要する項目が`decision-log.md`で「人へ回す」になっている。
- fail: Qt versionが方法間で一致しない（複数のQtが混在している）。混在の内訳を報告する。
- 未判定: target機器のbinaryにアクセスできず、buildに使ったQtだけで判定した。
- 未判定: license判断が必要なfix。材料を揃えて人へ回す。
- 未判定: Support Centerを経路に含めたが、対象versionのsupport状態と契約（標準、ES、ESM、PSM）の出典が`decision-log.md`に無い。
- 人が確認する3点:
  - `version-qmake.txt`、`version-header.txt`、`version-strings.txt`の3つが同じversionを示し、どれも空でないか。
  - `cve-assessment.md`の「影響外」の行それぞれについて、根拠の`deployed-plugins.txt`、`deployed-libs.txt`、静的linkの一覧に該当moduleが無いことを1件は自分で`grep`するか。
  - （PMが確認できる点）`options.md`の4案すべてに費用、暦日、残るsecurity riskの欄があり、空欄が無く「未確定」の欄に担当と確定予定日があるか。残るsecurity riskの件数の合計が`cve-assessment.md`の「影響あり」の件数を超えていないか。

## 証拠
- `<evidence-root>/legacy-qt-support/`
  - `environment.yaml`: Qt version、取得元、compiler、target、使用module。必須。
  - `evidence.md`: command、出力の要点、CVE/advisory/wikiのURLと参照日時。必須。
  - `decision-log.md`: license判断を人へ回した項目、分類の判断、却下した案。必須。
  - `patch-inventory.md`: patch一覧と分類。
  - `modules.md`: link先library、deployされたplugin、静的linkの一覧、（承認時のみ）起動時にloadされたplugin。
  - `version-qmake.txt`、`version-header.txt`、`version-strings.txt`、`ldd.txt`、`deployed-plugins.txt`、`deployed-libs.txt`。
  - `cve-assessment.md`: CVE表。
  - `build-notes.md`: 再現可能なbuild手順。
  - `migration-risk.md`: risk一覧と対応先。
  - `options.md`: 使い続ける案と移行する案の比較表。

### 根拠（source位置）
- 検証状況: command実行済み（6.10.2のlibQt6Coreのbuild文字列を確認）。
- `QT_VERSION_STR`の定義: 5.15.19 gcc_64 `qconfig.h:49`、6.10.2 gcc_64 `qconfig.h:65`。
- QtCoreのbuild文字列: 5.15.19 `qtbase/src/corelib/global/qlibraryinfo.cpp:356, :939`、6.10.2 同file `:220, :850`。6.10.2のlibQt6Core.so.6で`release build; by GCC`の行が出ることを確認した。
- `loaded library`: 5.15.19 `qtbase/src/corelib/plugin/qlibrary.cpp:587`、6.10.2 同file `:540`、category `qt.core.library`と`QT_DEBUG_PLUGINS`は同`:58`。
- `-libpng system`、`-zlib system`: 6.10.2 `qtbase/config_help.txt:277, :344`。
- Qt 5.15の標準supportの終了（2025-05-26）とES/ESMの内容: https://www.qt.io/blog/extended-security-maintenance-for-qt-5.15-begins-may-2025 （2025-03-12、2026-10-14参照）。Qt 6.5の標準supportの終了（2026-04-03）、ESMとPSMの条件、商用LTSの保守期間: `GLOSSARY.md`の「Support Center」と「LTS」（https://www.qt.io/development/qt-framework/security-maintenance 、https://www.qt.io/development/qt-framework/maintenance-periods 、2026-10-14参照）。
- 公開qtbaseのtag（2026-10-14に`git ls-remote --tags https://code.qt.io/qt/qtbase.git`で確認）: 通常tagは5.15が`v5.15.2`、6.2が`v6.2.4`、6.5が`v6.5.3`、6.8が`v6.8.3`まで。`-lts-lgpl` tagは5.15が`v5.15.3-lts-lgpl`〜`v5.15.19-lts-lgpl`、6.2が`v6.2.5-lts-lgpl`〜`v6.2.13-lts-lgpl`、6.5が`v6.5.4-lts-lgpl`〜`v6.5.10-lts-lgpl`、6.8が`v6.8.4-lts-lgpl`のみ。LTSでない6.9は`v6.9.3`、6.10は`v6.10.3`まで。
- security fixの提供範囲と通知: QUIP 15（https://code.qt.io/cgit/meta/quips.git/plain/quip-0015-Security-Policy.rst 、2026-10-14参照）。

## 終了条件
- 完了: 判定基準のpassを満たし、`cve-assessment.md`と`migration-risk.md`が保存されている。
- 中断: Qt sourceもrecipeも取得できず、versionをbinaryからしか判定できない。
- 中断: buildに必要なhost packageのinstallが必要で、承認が得られない。
- escalation: license判断（commercial-only sourceの利用、LGPL義務）。security脆弱性が製品に影響すると判定した。`COMMON-QT.md`の「security案件の扱い」に従い、非公開の報告文を作るまでを行う。送信は組織のsecurity窓口（無ければuser）が行う。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1〜3日（Qtと製品のclean build、CVEの照合、比較表の作成を含む）、人の指示と確認 4〜8時間（比較表の費用欄と判断）、承認待ちの暦日 2〜10日（host packageのinstallの承認。license・securityの判断と外部の回答待ちは`options.md`の暦日として別に数える）。古いQtが現行compilerでbuildできるかどうかで大きく変わる。

## 成果物
- `COMMON.md`の「顧客向け要約」8行と報告8項目。このPlaybookでの読み替え:
  1. 結論は「今のQtで保守を続けられる／条件付き／できない」と確度。
  2. 「この作業が証明しないこと」（例: CVEの影響外は使用moduleの一覧による判定で、攻撃の再現はしていない）。
  3. 当面の対処（build継続のfix、影響ありCVEの暫定策）と検証の有無。
  4. 影響範囲は`cve-assessment.md`の影響あり／影響外／未判定の件数と、対象versionのsupport状態。
  5. いつといくらは`options.md`の案ごとの費用の桁と暦日。外部の回答待ちは契約上の応答期限か「未確定」。
  6. riskは`migration-risk.md`の上位3つを、放置した場合に顧客に起きること（例: 既知の脆弱性が直らない）で書く。
  7. 決めてほしいことは`options.md`のどの案を採るか。判断者はPMと経営、license・契約は法務。
  8. 体制は担当、The Qt Company・vendorへの依頼と回答期限、次の報告日。
- 対象versionのsupport状態と契約（標準、ES、ESM、PSM）と出典。
- Qt構成の特定結果（version、取得元、patch数）。
- toolchain互換の結果と、必要なfix。
- `cve-assessment.md`の要約（影響あり/影響外/未判定の件数）。
- `migration-risk.md`。
- `options.md`（使い続ける案と移行する案の比較）。この要約は、`consulting/estimate-qt-work.md`の「移行しない場合のrisk」の節へ引き継ぐ。

## 次のPlaybook
- 必要なfixがnewer branchに存在する場合は`support/backport-qt-fix.md`へ。fix commit、対象version、`modules.md`を引き継ぐ。
- vendor patchや製品patchの整理が必要な場合は`support/maintain-private-qt-patchset.md`へ。`patch-inventory.md`を引き継ぐ。
- buildが現行toolchainで通らず、原因がQt以外にもある場合は`debugging/investigate-build-failure.md`へ。最初のerror行と`environment.yaml`を引き継ぐ。
- 移行の費用と期間を比べたい場合は`consulting/estimate-qt-work.md`へ。`options.md`、`cve-assessment.md`、`migration-risk.md`を引き継ぎ、見積もりの「移行しない場合のrisk」の節に使う。
- 移行を進める判断になった場合は`migration/qt5-to-qt6.md`または`migration/qt-version-upgrade.md`へ。`migration-risk.md`と`modules.md`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
