# license相談のための技術的事実をまとめる

## 目的
「LGPLで出荷してよいか」「商用licenseへ切り替えるべきか」という相談に対し、法務が判断するための技術的事実を1枚にまとめる。agentは結論を書かず、事実と根拠file、法務への問いだけを渡す。

## 前提条件
- license、契約、義務の解釈と、出荷可否と切り替えの判断は、法務・知財担当とThe Qt Companyが行う（`COMMON.md`の「人間の専門家へ相談すべき条件」）。agentは「出荷してよい」「LGPLで問題ない」「商用へ切り替えればよい」「義務を満たしている」「該当しない」と書かない。userから結論を求められた場合も、事実の表と法務への問いを渡して止める。
- 用語（LGPL、GPL-onlyのmodule、Installation Information、LTS、Support Center）は`GLOSSARY.md`を参照する。
- 製品のbuild tree、配布するimage（Yoctoのimage、配布tree、installer）、target機器のいずれかにアクセスできる。どれにも無い場合は、userから受け取った資料だけで表を作り、各行を「未確認（資料のみ）」にする。
- target機器への接続はuserの承認を得て行い、読み取りのcommandだけを使う（`COMMON.md`の「承認が必要な操作」）。flash、rootfsの書き換え、鍵の読み出しはしない。鍵file、証明書の秘密鍵、tokenは開かない。
- Qt sourceやtarballの取得はdownloadに当たるので承認を得る。`git ls-remote`とcode.qt.ioのcgit pageの閲覧は読み取りとして扱う。
- 成果物を顧客、法務、The Qt Companyへ送るのはuserであり、組織の承認（`COMMON.md`の「承認が必要な操作」）の記録が要る。顧客名、製品名、SoC名は`COMMON.md`の「秘密情報のmask」に従う。

## 入力
- 相談の原文（誰が、何を不安に思っているか）。
- 製品のQt version、取得元（installer、distribution、Yocto、自前build）、OSS版か商用版か。
- 製品binaryのpath（`APP`）、build directoryとbuild log、配布tree、Yoctoのbuild directory（`IMAGE`、`DEPLOY_DIR_IMAGE`）。
- Qt本体への改変があれば、その所在（`support/maintain-private-qt-patchset.md`の`patch-inventory.md`、`.bbappend`、patch file、Qt sourceのgit tree）。
- target機器の有無と、secure boot、署名付きupdate、read-only rootfsの設計資料。
- Yoctoのimageの場合は、`embedded/yocto-app-integration-ota.md`の手順5の`license.manifest`と`qt-licenses.tsv`（Qt packageごとのlicense）。あれば手順2でそのまま使う。
- 移行を検討している場合は移行先のQt version（`consulting/estimate-qt-work.md`や`consulting/technical-discovery.md`の成果物）。
- 量産開始日と出荷判定日、法務の回答が必要な期限。不明なら「未確定」として要約に書く。
- commercial licenseの見積もりを依頼する場合にPMが埋める数（Qtを使う人数（developer、UI designer、test automation engineerを含む。`GLOSSARY.md`の「OSSから商用への切り替え」）、OSS版で開発している人の有無、年間出荷台数、製品の出荷終了と保守終了の時期）。agentは推測で埋めない。

## 実行手順
1. 出力先を初期化し、相談の範囲を固定する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/license-technical-facts"; mkdir -p "$EV"
   APP="${APP:?}"                  # 製品binaryの絶対path（target向けならhost上のcopy）
   QT_PREFIX="${QT_PREFIX:?}"      # 製品のbuildに使ったQtのprefix
   { "$QT_PREFIX/bin/qtpaths" --qt-version 2>/dev/null || "$QT_PREFIX/bin/qmake" -query QT_VERSION; } | tee "$EV/qt-version.txt"
   ```
   `license-facts.md`（engineer向けの根拠表）を作り、表の列を「事実」「値」「根拠file」「取得command」「未確認の点」にする。法務に渡す1枚は手順12で別に作る。相談の原文と、userが法務に聞きたいことを`decision-log.md`の先頭に書く。
2. 事実1: 使っているQt moduleとlicenseを列挙する。dynamic linkならlink先と、pluginを含む配布物から取る。
   ```bash
   set -o pipefail
   readelf -d "$APP" | grep -E "NEEDED.*libQt" | tee "$EV/needed-qt.txt"
   find <配布treeかrootfsのlib directory> -name 'libQt*.so*' | sort | tee "$EV/deployed-qt-libs.txt"
   find <配布treeかrootfsのplugin directory> -name '*.so' | sort | tee "$EV/deployed-qt-plugins.txt"
   find <配布treeかrootfsのqml directory> -name qmldir | sort | tee "$EV/deployed-qml-modules.txt"
   ```
   Yoctoのimageでは、image manifest（`${DEPLOY_DIR_IMAGE}/<image名>.manifest`）とlicense manifestから`qt`で始まるpackageを抜き出し、`image-qt-packages.txt`に保存する。license manifestの場所（`LICENSE_DIRECTORY`。`tmp`のdirectory名は決め打ちしない）と抽出のcommandは、`embedded/yocto-app-integration-ota.md`の手順5を正本とする。otaの`qt-licenses.tsv`があればそれを使い、無ければ同じcommandで作る。static linkの場合は`needed-qt.txt`が0件になるので、build logのlink行（`libQt6Core.a`等）と、`.pro`の`QT +=`、CMakeの`target_link_libraries`、`Q_IMPORT_PLUGIN`/`qt_import_plugins`からmoduleを列挙する。各moduleのlicenseは、同じversionのQt sourceの`src/`のSPDX headerで取る。
   ```bash
   set -o pipefail
   QT_SRC="${QT_SRC:?}"            # 製品と同じversionのQt source（Qt 6）
   for m in qtbase qtdeclarative qtvirtualkeyboard qtcharts qtgraphs qtlottie qtquicktimeline qtquick3d qtwayland qtmultimedia; do
     [ -d "$QT_SRC/$m/src" ] || continue
     printf '%s\t' "$m"; grep -rhoE "SPDX-License-Identifier: .*" "$QT_SRC/$m/src" --include=*.cpp --include=*.h | sort | uniq -c | sort -rn | head -3 | tr '\n' ';'; echo
   done | tee "$EV/module-spdx.txt"
   ```
   GPL-onlyの分類（module単位ではなく、directoryとfileのSPDXで数える方法）は、このPlaybookが正本である。`consulting/technical-discovery.md`と`deployment/release-readiness.md`はこの手順を参照する。
   moduleの一覧は使っているものに替える。`LicenseRef-Qt-Commercial OR GPL-3.0-only`だけのmodule（LGPLの選択肢が無い、`GLOSSARY.md`の「GPL-onlyのmodule」）と、`LicenseRef-Qt-Commercial`だけのfileがあるかを、moduleごとに`license-facts.md`に書く。同じmoduleの中でもdirectoryでlicenseが違う（例: qtwaylandはclient側がLGPLを含み、`src/compositor`はGPL-only。qtbaseの`src/tools/moc`等のbuild toolは`GPL-3.0-only WITH Qt-GPL-exception-1.0`）ので、製品が使うlibraryとpluginのdirectoryで確かめる。Qt 5ではSPDX headerが無く、各fileの先頭のlicense節（`$QT_BEGIN_LICENSE:LGPL21$`等）とmoduleのtopの`LICENSE.*` fileで取る。0件の行は「未判定」とし、対象のsourceがあることを`find`で確かめる。
3. 事実2: link形態と、再linkできる形の提供の可否を記録する。
   - link形態: `needed-qt.txt`が1件以上ならdynamic、0件でbuild logに`libQt*.a`があればstatic。両方が混ざる（Qt本体はdynamic、一部のpluginをstatic）場合は内訳を書く。
   - 再linkできる形: static linkの場合、application側のobject file（`*.o`）かstatic archiveをbuild systemが作れるか、build手順書と一緒に渡せる形にできるか（第三者のproprietary libraryや鍵が混ざらないか）を、build directoryの一覧とuserへの確認で記録する。
   - Qt本体がstaticかどうか: `ls "$QT_PREFIX"/lib/libQt*Core*`（`.a`か`.so`か）。
   提供するかどうか、提供が必要かどうかは書かない。
4. 事実3: Qt本体の改変の範囲と、改変sourceの提供体制を記録する。
   ```bash
   set -o pipefail
   git -C "$QT_SRC/qtbase" describe --tags | tee "$EV/qt-src-describe.txt"
   git -C "$QT_SRC/qtbase" diff --stat "<基にしたtag>" HEAD -- . | tee "$EV/qt-modified-files.txt"
   ```
   moduleごとに同じcommandを実行する。Yoctoではrecipeのpatch（`bitbake -e qtbase | grep "^SRC_URI="`と`bitbake-layers show-appends | grep -i qt`）を一覧にする。`support/maintain-private-qt-patchset.md`の`patch-inventory.md`があれば、それを根拠fileにする。改変sourceを誰が、どの形（tarball、git、書面の申し出）で、どれだけの期間保管して渡せるかは、userに確認して書く。確認できなければ「未確認」とする。
5. 事実4: 機器上で利用者がQt libraryを差し替えられるかを、技術的な条件として記録する。LGPLv3 4(e)はGPLv3 section 6の「Installation Information」を参照し、GPLv3は「User Product」について定義している（根拠節）。製品がUser Productに当たるか、何を提供するかは法務が判断する。agentは次の事実だけを集める。
   ```bash
   set -o pipefail
   bitbake -e "<image名>" | grep -E "^(IMAGE_FEATURES|DISTRO_FEATURES|UBOOT_SIGN_ENABLE)=" | tee "$EV/image-security-vars.txt"
   bitbake -e "<update bundleのrecipe名>" | grep -E "^(SWUPDATE_SIGNING|RAUC_KEY_FILE|RAUC_CERT_FILE)=" | tee -a "$EV/image-security-vars.txt"
   ```
   `UBOOT_SIGN_ENABLE`はbootloaderのrecipe側、`SWUPDATE_SIGNING`（meta-swupdate）と`RAUC_KEY_FILE`（meta-rauc）はupdate bundleのrecipe側で設定されるので、image以外のrecipeでも`bitbake -e`を取る。変数の値がpathなら、pathだけを記録し、fileは開かない。
   target機器で（承認後、読み取りだけ）:
   ```bash
   set -o pipefail
   mount | grep -E " on / | on /usr " | tee "$EV/target-mounts.txt"
   cat /proc/cmdline | tee "$EV/target-cmdline.txt"
   ls -l /usr/lib/libQt*Core* 2>/dev/null | tee "$EV/target-qt-libs.txt"
   ```
   記録する項目は、secure boot（bootloaderでのimage署名の検証の有無）、rootfsのread-onlyとdm-verity（`/proc/cmdline`の`ro`、`root=/dev/dm-`等）、update経路（swupdate、RAUC、package manager）と署名の検証、利用者が改変したQt libraryを置ける書込み可能な場所と、そこからQt libraryを読ませる手段（`LD_LIBRARY_PATH`を設定できるか、起動unitを変えられるか）、の4つである。各項目は「有／無／不明」と根拠fileで書き、「差し替えられる／られない」の結論は書かない。値をmaskする必要がある行（serial、hostname）は`COMMON.md`に従う。
6. 事実5: OSS版のLTSの保守の実態を、公開tagで記録する。
   ```bash
   set -o pipefail
   git ls-remote --tags https://code.qt.io/qt/qtbase.git | grep -v '\^{}' | sed 's|.*refs/tags/||' | grep -E "^v<major>\.<minor>\." | sort -V | tee "$EV/qtbase-tags.txt"
   ```
   製品のminor version（と移行先のminor version）について、通常tagの最後（例: `v6.8.3`）、最初の`-lts-lgpl` tag（例: `v6.8.4-lts-lgpl`）、最新の`-lts-lgpl` tagを書く。tagの日付は、code.qt.ioのtag一覧（https://code.qt.io/cgit/qt/qtbase.git/refs/tags ）か、承認を得て取得したcloneの`git for-each-ref --format='%(refname:short) %(creatordate:short)' refs/tags`で取り、通常tagの最後から最初の`-lts-lgpl` tagまでの間隔と、`-lts-lgpl` tag同士の間隔を書く。商用版のpatch releaseの日付は公開tagからは分からないので「未確認（商用release noteかSupport Centerで確認）」とする。The Qt Companyの標準supportの期間と契約（標準、ES、ESM、PSM）は`support/legacy-qt-support.md`のstep 6と同じく出典付きで書く。
7. 商用のみのtoolとmoduleの使用有無を記録する。製品のbuild設定とimageで、商用licenseでだけ提供されるとされるtoolやmodule（例は`GLOSSARY.md`の「商用のみのtool・module」）を使っているかを調べる。
   ```bash
   set -o pipefail
   grep -rnE "qtquickcompiler|qmlsc|InsightTracker|VncServer|qtvncserver|SafeRenderer|saferenderer|boot2qt|b2qt" --include=*.pro --include=*.pri --include=CMakeLists.txt --include=*.cmake --include=*.bb --include=*.bbappend --include=*.conf <製品repositoryとlayerのpath> | tee "$EV/commercial-only-candidates.txt"
   grep -rlE "SPDX-License-Identifier: LicenseRef-Qt-Commercial *$" "$QT_SRC" --include=*.cpp --include=*.h | sed "s|^$QT_SRC/||" | cut -d/ -f1-3 | sort -u | tee "$EV/commercial-only-files.txt"
   grep -cE "(^|[/ ])qmlsc( |$)" <build log> | tee "$EV/qmlsc-invocations.txt"   # build中のqmlscの呼び出し回数。0ならqmlcachegenだけ
   ```
   build logは、qmlscとqmlcachegenのどちらが呼ばれたかが残る詳細出力（`cmake --build <dir> --verbose`等）で取る。hitした行ごとに、そのtoolやmoduleが製品のbuildやimageに実際に入っているかを書く。そのtoolやmoduleの現在の提供条件は、The Qt Companyの資料で確かめる事項として`legal-questions.md`の確認事項に回し、agentは推測しない。0件の行は「未判定」とし、検索したpathが正しいことを確かめる。
8. 現行と移行先のlicense条件の差を並べる。両versionのQt sourceで、moduleのtopのlicense fileとsource fileのlicense表記を取る。
   ```bash
   set -o pipefail
   ls "$QT_SRC_CURRENT/qtbase"/LICENSE* "$QT_SRC_CURRENT/qtbase"/LICENSES 2>/dev/null | tee "$EV/license-files-current.txt"
   ls "$QT_SRC_TARGET/qtbase"/LICENSE* "$QT_SRC_TARGET/qtbase"/LICENSES 2>/dev/null | tee "$EV/license-files-target.txt"
   ```
   例えば、Qt 5.6.3のqtbaseには`LICENSE.LGPLv21`と`LICENSE.LGPLv3`があり、source fileは「LGPL version 2.1 or version 3」としている。Qt 6.10.2のqtbaseのsource fileは`LicenseRef-Qt-Commercial OR LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`である（根拠節）。この差を表にし、差が製品に何を求めるかは書かない。
9. OSSから商用licenseへの切り替えについて、公開FAQの記述と製品の事実を分けて記録する。
   - 公開FAQの記述: `GLOSSARY.md`の「OSSから商用への切り替え」にある3点（OSS版で始めた開発を商用へ移すにはThe Qt Companyの書面の同意が要る、1つのproject/productでOSS版と商用版の開発者を混ぜることは認められていない、Qtを使う人ごとにlicenseが要る）を、出典URLと参照日を付けて`legal-questions.md`に引用する。agentに許すのは引用までで、製品に当てはめた解釈（「同意が要る」「混在している」等）は書かない。
   - 製品の事実: 開発がどちらのlicense（OSS版、商用版）で始まったか、開発者ごとのlicense、Qtを使う人数（developer、UI designer、test automation engineerを含む）、OSS版で開発している人の有無を、userかQt Accountの管理者に確かめて`license-facts.md`に書く。確かめられなければ「未確認」とする。
   既存のcodeの扱い、遡及の有無、人数と台数の数え方は、法務とThe Qt Companyに確認する事項として`legal-questions.md`に書く。
10. `legal-questions.md`を作る。法務への問いを次の4つに固定し、それぞれに関係する`license-facts.md`の行を参照として付ける。
    1. staticで出荷する場合（または現在staticである部分について）、何をする必要があるか（事実1、2）。
    2. Qt本体の改変sourceを、誰に、どの形で、どの期間提供する必要があるか（事実3）。
    3. 製品が機器上での差し替え（Installation Information）を求められる製品に当たるか、当たる場合にsecure bootや署名付きupdateとどう両立するか（事実4）。
    4. 商用licenseへ切り替える場合の条件（既存codeの扱い、遡及、費用の数え方）と、切り替えなかった場合のsecurity fixの入手（事実5、手順7〜9）。
    各問いの後に、法務が判断に使う事実で「未確認」のものを列挙する。問い1と問い3には「商用licenseの場合の公開FAQの記述」の欄を置き、`GLOSSARY.md`の「OSSから商用への切り替え」のうち該当する記述（問い1はstatic link、問い3は機器のlock（tivoization））を出典付きで引用する。引用だけにし、製品に当てはめた解釈は書かない。
11. 技術的な選択肢を`options.md`の表にする。行は、dynamic linkへの変更、再linkできる形（object fileとbuild手順）の用意、Qt本体のpatchのupstream化による改変の削減、機器上で差し替えられる領域の用意、GPL-onlyのmoduleの置き換え、commercial licenseへの切り替え、とし、該当しない行は理由を書いて残す。
    列は、選択肢、関係する事実（事実1〜5）、工数の桁（数人日／数人週／数人月）、暦日、性能や起動時間への影響の見込み（測っていなければ「未測定」とし、測るPlaybookを書く）、出荷済み機器への適用方法（OTAで配れるか、image再buildか、現地作業か。再認証の要否は規制担当に確認する事項として書く）、再試験の範囲、外部費用（要／不要／未確定）とする。commercial licenseへの切り替えの行の費用は「The Qt Companyの見積もり待ち」とし、工数の列には商用版のQtへのbuildの切り替えと再試験を書く。この行にだけ次の欄を足し、内容は `GLOSSARY.md`の「OSSから商用への切り替え」と「商用のみのtool・module」の引用にする: 商用licenseで許されること（static link、機器のlock（tivoization）、改変を含むsourceの提供）、商用でも残る義務（FFmpegやChromium等の第三者LGPL component）、subscriptionが切れた後の扱い（License Agreement 4.4以降は配布を続けられるが変更は加えられない。Agreementのversionは Qt Account（https://account.qt.io/ ）で確認）、qmlscの有無による性能影響（手順7の `qmlsc-invocations.txt` が1以上でOSSへ移る場合、またはOSSから商用へ移ってqmlscを使う場合の起動時間とbindingの差。測っていなければ「未測定」）。どの選択肢を採るかは書かない。
12. 法務とPMに渡す材料を作る。
    - `legal-summary.md`（法務に渡す1枚）: 列を「事実」「値」「意味（平易な1文）」「未確認の点」にし、commandとfile名を書かない。意味の文は事実の言い換えに留め、義務や結論を書かない（例: 「製品のprogramはQtの部品を別fileとして読み込む形で作られている」）。行は`license-facts.md`の行と1対1にする。
    - `legal-questions.md`に「回答の型と検討する選択肢」の表を足す。4つの問いそれぞれについて、法務の回答が「対応が必要」「不要」「条件付き」の場合に検討する`options.md`の行を書く。判断は法務とPMが行うと書く。
    - `legal-questions.md`に「commercial licenseの見積もり依頼に添える情報」の欄を足す。Qtを使う人数（developer、UI designer、test automation engineerを含め、Qtを使う人ごとに数える。`GLOSSARY.md`の「OSSから商用への切り替え」）、OSS版で開発している人の有無、年間出荷台数、製品の出荷終了と保守終了の時期はPMが埋める欄として空けておき、使っているmodule（事実1）、商用のみのtoolとmodule（手順7）、対象のQt versionと必要なsupport期間（事実5）はagentが根拠file付きで埋める。
    - 量産開始日、出荷判定日、法務の回答期限を`legal-questions.md`の先頭に書き、回答期限が出荷判定日より後か、未確定なら、その旨を要約の6行目に書く。
13. 結論の文言が混ざっていないかを確かめる。
    ```bash
    grep -n -E "出荷してよい|問題ない|問題ありません|切り替えればよい|切り替えるべき|義務を満たして|該当しない|該当しません|違反" "$EV/license-facts.md" "$EV/legal-questions.md" "$EV/legal-summary.md" "$EV/options.md"; echo "grep exit=$?"   # 1=hit無し
    ```
    hitした行は、事実の記述（例: 「`needed-qt.txt` は0件」）に書き直すか、問いの形にする。

## 判定基準
- pass: `license-facts.md`に事実1〜5の行があり、各行に値、根拠file、取得commandがあるか、「未確認」とその理由がある。
- pass: 使っているmoduleごとにSPDX（Qt 5はlicense節）があり、GPL-onlyのmoduleと`LicenseRef-Qt-Commercial`だけのfileの有無が書かれている。
- pass: 商用のみのtoolとmoduleの使用有無、現行と移行先のlicense条件の差（移行を検討している場合）、商用への切り替えの確認事項が`license-facts.md`か`legal-questions.md`にある。
- pass: `legal-questions.md`に4つの問いがあり、それぞれに参照する事実と未確認の事実がある。問い1と問い3に「商用licenseの場合の公開FAQの記述」の欄がある。
- pass: 手順9の公開FAQの引用に出典URLと参照日があり、製品に当てはめた解釈が無い。`license-facts.md`に、開発がどちらのlicenseで始まったか、開発者ごとのlicense、Qtを使う人数、OSS版で開発している人の有無の行がある（値か「未確認」）。
- pass: `options.md`に手順11の6行があり、各行に工数の桁、暦日、性能影響（または「未測定」）、出荷済み機器への適用方法、再試験の範囲、外部費用がある。
- pass: `legal-summary.md`の行が`license-facts.md`の行と1対1で、`legal-questions.md`に回答の型と選択肢の表、見積もり依頼に添える情報の欄、量産開始日と法務の回答期限（または「未確定」）がある。
- pass: 手順13のgrepがhit無し（`grep exit=1`）。
- fail: 成果物に出荷可否、切り替えの要否、義務の充足についての結論がある。
- fail: 根拠fileの無い事実の行がある（「おそらくdynamic」等）。
- 未判定: 配布物にもbuild treeにもtargetにもアクセスできず、userの資料だけで表を作った。各行を「未確認（資料のみ）」にして報告する。
- 未判定: 0件のgrepやfindの結果だけで「使っていない」とした行がある。検索pathが正しいことを確かめるまで未判定にする。
- 人が確認する3点:
  - `license-facts.md`のmoduleの行を1つ選び、`module-spdx.txt`（または`needed-qt.txt`、`image-qt-packages.txt`）に同じmoduleとSPDXがあるか。GPL-onlyのmoduleが`deployed-qt-libs.txt`や`image-qt-packages.txt`に1件でもあれば、その行が表で目立つ位置にあるか。
  - 事実4の各項目が「有／無／不明」と根拠file（`image-security-vars.txt`、`target-mounts.txt`、`target-cmdline.txt`）で書かれ、「差し替えられる」「該当しない」のような結論が無いか。`legal-questions.md`の4つの問いが相談の原文（`decision-log.md`の先頭）に答える形で、手順13が`grep exit=1`か。
  - （PMが確認できる点）`legal-summary.md`の行数が`license-facts.md`の行数と一致し、「未確認」の行の数と、それぞれを確かめる担当と期限が書かれているか。法務の回答期限が出荷判定日より前か。見積もり依頼に添える情報のうちPMが埋める欄が空のままでないか。

## 証拠
- `<evidence-root>/license-technical-facts/`
  - `license-facts.md`: 事実の表と根拠file。必須。
  - `legal-questions.md`: 法務への4つの問い、参照する事実、未確認の事実、回答の型と検討する選択肢、commercial licenseの見積もり依頼に添える情報、量産開始日と法務の回答期限。必須。
  - `legal-summary.md`: 法務に渡す1枚（事実、値、平易な意味）。必須。
  - `options.md`: 技術的な選択肢とcommercial licenseへの切り替えの比較。必須。
  - `qt-version.txt`、`needed-qt.txt`、`deployed-qt-libs.txt`、`deployed-qt-plugins.txt`、`deployed-qml-modules.txt`、`image-qt-packages.txt`、`qt-licenses.tsv`（otaから受け取った場合）、`module-spdx.txt`: 事実1。
  - `qt-src-describe.txt`、`qt-modified-files.txt`: 事実3。
  - `image-security-vars.txt`、`target-mounts.txt`、`target-cmdline.txt`、`target-qt-libs.txt`: 事実4。
  - `qtbase-tags.txt`: 事実5。
  - `commercial-only-candidates.txt`、`commercial-only-files.txt`、`qmlsc-invocations.txt`、`license-files-current.txt`、`license-files-target.txt`。
  - 共通file: `environment.yaml`、`evidence.md`（参照URLと参照日）、`decision-log.md`（相談の原文、userへの確認事項と回答、送付の承認記録）。必須。

### 根拠（source位置）
- 検証状況: source照合済み（2026-10-14に6.10.2のsourceをgrepして集計）。
- LGPLv3 4(e)のInstallation Information: 6.10.2 `qtbase/LICENSES/LGPL-3.0-only.txt:116-122`（「Provide Installation Information, but only if you would otherwise be required to provide such information under section 6 of the GNU GPL」）。User ProductとInstallation Informationの定義: 6.10.2 `qtbase/LICENSES/GPL-3.0-only.txt:297-312`。
- module別のSPDX（6.10.2のSrcの`<module>/src`を`grep`で集計、2026-10-14）: qtbaseとqtdeclarativeの大半は`LicenseRef-Qt-Commercial OR LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`。qtvirtualkeyboard、qtcharts、qtgraphs、qtlottie、qtquicktimeline、qtquick3d（Apache-2.0等の第三者部分を除く）、qtquick3dphysics、qtdatavis3d、qtnetworkauth、qthttpserver、qtcoap、qtmqttは`LicenseRef-Qt-Commercial OR GPL-3.0-only`。qtwaylandは`src/compositor`、`src/hardwareintegration/compositor`等がGPL-onlyで、client側はLGPLを含む。qtbaseの`src/plugins/platforms/wasm`はGPL-only。qtbaseの`src/tools/moc`、`uic`等は`LicenseRef-Qt-Commercial OR GPL-3.0-only WITH Qt-GPL-exception-1.0`。
- Qt 5.6.3のqtbase: topに`LICENSE.FDL`、`LICENSE.GPLv3`、`LICENSE.LGPLv21`、`LICENSE.LGPLv3`、`LICENSE.PREVIEW.COMMERCIAL`があり、`src/corelib/io/qurl.cpp`は`$QT_BEGIN_LICENSE:LGPL21$`で「GNU Lesser General Public License version 2.1 or version 3」としている（https://code.qt.io/cgit/qt/qtbase.git/tree/?h=v5.6.3 、https://code.qt.io/cgit/qt/qtbase.git/plain/src/corelib/io/qurl.cpp?h=v5.6.3 、2026-10-14参照）。Qt 6.10.2のqtbase: `qtbase/src/corelib/io/qurl.cpp:3`。
- 公開qtbaseのtagと日付（`git ls-remote --tags https://code.qt.io/qt/qtbase.git`とhttps://code.qt.io/cgit/qt/qtbase.git/refs/tags 、2026-10-14参照）: 6.5は`v6.5.3`（2023-09-28）の次が`v6.5.4-lts-lgpl`（2025-01-09）で、最新は`v6.5.10-lts-lgpl`（2026-09-03）。6.8は`v6.8.3`（2025-03-26）の次が`v6.8.4-lts-lgpl`（2025-10-15）で、2026-10-14時点でこれが最新。5.15は`v5.15.2`（2020-11-13）の次が`v5.15.3-lts-lgpl`（2021-11-08）で、最新は`v5.15.19-lts-lgpl`（2026-01-09）。日付はcgitのtag一覧の表示である。
- LTSのstable期間と商用のみのstrict期間: QUIP 16（https://code.qt.io/cgit/meta/quips.git/plain/quip-0016-branch-policy.rst 、2026-10-14参照）。商用LTSの保守期間とOSS版のdelayed patch: `GLOSSARY.md`の「LTS」（maintenance periods page）。OSSから商用への切り替え、商用で許されること、評価license: `GLOSSARY.md`の「OSSから商用への切り替え」（https://www.qt.io/faq/qt-commercial-licensing 、https://www.qt.io/faq/qt-open-source-licensing 、2026-10-14参照）。Qt 5.15の標準supportの終了とES/ESM: https://www.qt.io/blog/extended-security-maintenance-for-qt-5.15-begins-may-2025 （2025-03-12、2026-10-14参照）。Qt 6.5の標準supportの終了（2026-04-03）、ESM/PSM: `GLOSSARY.md`の「Support Center」。
- Yoctoの変数名: `UBOOT_SIGN_ENABLE`（OE-core scarthgap `meta/classes-recipe/uboot-sign.bbclass:94`）、`SWUPDATE_SIGNING`（meta-swupdate scarthgap `classes-recipe/swupdate-common.bbclass:184`）、`RAUC_KEY_FILE`（meta-rauc scarthgap `classes-recipe/bundle.bbclass:179`）。2026-10-14に各layerのscarthgap branchで確認した。layerのversionで変わりうるので、実行時に`bitbake -e`の出力で確かめる。

## 終了条件
- 完了: 判定基準のpassを満たし、`license-facts.md`と`legal-questions.md`が保存されている。
- 中断: userが結論（出荷可否、切り替えの要否）だけを求め、事実の収集を望まない。法務への相談が要ることと、このPlaybookで作れる材料を示して止める。
- 中断: target機器への接続や配布物の取得が承認されない。取れた事実だけで表を作り、残りを「未確認」にして報告する。
- escalation: すべての成果物は法務・知財担当へ渡す（`COMMON.md`の「人間の専門家へ相談すべき条件」）。商用licenseの条件、見積もり、OSSからの切り替えはThe Qt Companyへ、userが組織の承認を得て問い合わせる。窓口はContact Sales（https://www.qt.io/contact-us ）、既存顧客ならaccount managerで、契約とLicense Agreementのversionは Qt Account（https://account.qt.io/ ）で確かめる（`GLOSSARY.md`の「Support Center」）。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜6時間、人の指示と確認 2〜4時間、承認待ちの暦日 2〜10日（target機器への接続、Qt sourceの取得、送付の承認と、法務の回答待ち）。法務とThe Qt Companyの回答待ちは作業時間に含めず、暦日として別に書く。

## 成果物
- `COMMON.md`の「顧客向け要約」8行と報告8項目。このPlaybookでの読み替えは次のとおり。license上の結論はどの行にも書かない。
  1. 結論: 「法務の判断待ち。技術的事実をまとめた」と、「未確認」の事実の件数。
  2. 「この作業が証明しないこと」: 義務の有無、出荷の可否、切り替えの要否（法務とThe Qt Companyが答える）。
  3. 確認した対象と出荷物との差（build tree、配布image、実機、資料のみ、のどれで確かめたか）。
  4. 影響範囲: GPL-onlyのmoduleの有無、static linkの有無、Qt本体の改変の有無、機器上での差し替えに関わる設計（起動時の署名の検証、署名付きupdate、書き換えできないrootfs）の有無を事実として書き、確認の段階（sourceで確認済／資料のみ／未確認）を添える。
  5. `options.md`の選択肢ごとの工数の桁と暦日、外部費用（commercial licenseはThe Qt Companyの見積もり待ち）、量産開始日と法務の回答期限。
  6. risk上位3つ: 法務の回答が出荷判定に間に合わない、未確認の事実が判断を変えうる、出荷済み機器へ適用しにくい選択肢しか無い、等。
  7. 決めてほしいこと: 法務への相談とThe Qt Companyへの見積もり依頼を出すか（送付は組織の承認）、見積もり依頼に添える数を誰が埋めるか、判断者（法務、PM）、期限。
  8. 法務の担当、The Qt Companyの窓口、各回答期限、次の報告日。
- `license-facts.md`: 事実1〜5の表、商用のみのtoolとmoduleの使用有無、現行と移行先のlicense条件の差、根拠file。
- `legal-summary.md`: 法務に渡す1枚。
- `legal-questions.md`: 法務への4つの問い（staticで出荷する場合の義務、改変sourceの提供、機器上での差し替えが必要か、商用への切り替え条件）、回答の型と検討する選択肢、The Qt Companyに確認する事項と見積もり依頼に添える情報。
- `options.md`: 技術的な選択肢とcommercial licenseへの切り替えの比較（工数の桁、暦日、性能影響の見込み、出荷済み機器への適用方法、再試験の範囲、外部費用）。性能影響を「未測定」とした行は、次のPlaybookで測る。
- 商用licenseにした場合に技術的に変わることの一覧は`consulting/estimate-qt-work.md`のstep 12にあり、見積もりと一緒に渡す場合はそれを参照する。

## 次のPlaybook
- static linkをdynamic linkへ変える選択肢を検討する場合は`performance/startup-performance.md`へ。起動時間とsizeへの影響を測る。`license-facts.md`の事実2とbuild logを引き継ぐ。
- Qt本体の改変を減らすために、patchをupstreamへ出す場合は`upstream/prepare-qt-patch.md`へ。`qt-modified-files.txt`と`patch-inventory.md`を引き継ぐ。
- 法務の判断を受けて、出荷前のlicenseの確認をrelease gateに入れる場合は`deployment/release-readiness.md`へ。`license-facts.md`、`legal-questions.md`、法務の回答の記録を引き継ぐ。
- Qt本体のpatchを製品側で持ち続ける場合は`support/maintain-private-qt-patchset.md`へ。事実3の一覧を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
