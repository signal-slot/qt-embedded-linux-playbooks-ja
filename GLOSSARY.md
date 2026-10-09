# 用語集

Playbookの判定条件に出てくる語を、1語1行で説明する。Qtに1年、組込みLinuxに1年の経験を想定する。各Playbookは語を定義せず、この用語集を参照する。出典は原則としてdoc.qt.ioの該当ページで、参照日は2026-10-14。

## 判断する人のための用語

- **coding agent**: Claude Code、Codex、Cursor等の、sourceを読み、buildし、testを実行できるAI。製品によっては読ませたsourceやlogが提供会社のserverへ送られる。
- **evidence（証拠）**: agentが保存するlog、測定値、screenshot、判断の記録。報告の根拠で、人がこれを見て検算する。
- **commit / push**: 変更を正式な履歴に記録する／共有のserverへ送る。取り消しはできるが記録は残る。
- **flash / deploy**: 機器のsoftwareを書き換える／配置する。失敗すると機器が起動しなくなるriskがある。
- **OTA（Over The Air）**: 出荷済みの機器のsoftwareを通信で更新する仕組み。「OTAで直せる」は現地作業なしに修正を配布できること。**A/B update**は、rootfsを2面持ち、使っていない面へ書いて切り替える方式（swupdate、RAUCが対応する）。失敗したら前の面へ戻せる。
- **SBOM**: 製品に含まれるsoftware部品の一覧。licenseと脆弱性の確認に使う。
- **gate / blocker**: 出荷前に満たすべき確認項目／満たしていないためreleaseを止める項目。
- **known limitation（既知の制限）**: 直さずに出荷する不具合。顧客に伝える文面と承認者が要る。
- **LGPL / 商用license**: LGPLはQtを無償で使う条件（libraryの差し替え可能性、改変source の提供など）。商用licenseはThe Qt Companyと契約して使う形で、開発者ごとのdeveloper license（Qt for Application Development / Qt for Device Creation、各Professional/Enterprise）と、機器ごとのDistribution licenseからなる。大半にStandard SupportとLTSの保守releaseが含まれ、subscriptionは1年か3年（https://www.qt.io/development/qt-framework/commercial-qt 、2026-10-14参照）。どちらを選ぶかは法務の判断。
- **CC BY**: このPlaybook集のlicense。出典を表示すれば利用・改変できる。無保証。
- **workaround（暫定策）**: root causeの修正を待たずに症状を回避する処置（設定変更、機能の回避、application側の迂回）。顧客への報告では恒久策より先に出す。
- **spike**: 見積もりの前に、最も不確かな1点を短時間で試して確かめる作業。
- **contingency（予備）**: 見積もりに上乗せする不確実性のための工数。
- **pilot**: 本格導入の前に、案件の種類を絞って事前に決めた判断基準で試すこと。
- **transcript**: agentとの会話の記録。顧客codeの断片を含むので顧客資料と同じ情報分類で扱う。
- **instruction file**: agentに渡す作業規則のfile（`CLAUDE.md`、`AGENTS.md`等）。納品するrepositoryに置くかは開示方針が決まってから。
- **境界の表**: agentに許す操作と許さない操作、承認者を並べた表。
- **Confirmed / Strong hypothesis / Confidence（確度）**: 再現と修正で確認済み／証拠はあるが未確認／報告の確からしさ（高、中、低）。原因の分類は`COMMON.md`の「作業終了時の報告」の5分類（Confirmed root cause、Strong hypothesis、Ruled-out causes、Unknowns、Confidence）。
- **作業の深さ（Quick / Standard / Formal）**: 依頼の重みに合わせて報告と記録の量を決める3段階。判定基準と安全境界は変わらない。既定はStandard（`COMMON.md`の「作業の深さ」）。
- **検証状況**: 各Playbookを公開者がどこまで確かめたかの区分（scenario実行済み、command実行済み、source照合済み、未検証）。各Playbookの「根拠（source位置）」の最初の項目と`INDEX.md`にある（`COMMON-ORG.md`の「Playbookの検証状況」）。
- **未判定 / 未検証 / 未確認**: 未判定は、手順を実行したがpassともfailとも決められない状態（log 0件、道具が無い等）。未検証は、手順や条件をまだ実行していない項目（他のQt version、target機器）。未確認は、資料や回答がまだ無い項目（契約の種類、法務の回答）。報告では3語を区別して使う。
- **pass / 合格基準**: passはPlaybookの判定基準を満たしたこと。合格基準は顧客やuserと合意した受け入れの条件で、passの条件に含めて`decision-log.md`に書く。
- **target（実機）**: 製品のQtが動く組込み機器。評価boardと本番boardを区別する箇所だけ「board」と書く。

## QtのGUIの層

- **QPA（Qt Platform Abstraction）**: 画面と入力をOSへつなぐplugin層。`QT_QPA_PLATFORM`で`eglfs`、`wayland`、`xcb`、`linuxfb`、`offscreen`、`vnc`から選ぶ。pluginは`<Qt prefix>/plugins/platforms/libq<名前>.so`。製品がどれを使っているかは、起動unitの`Environment=`、`cat /proc/<pid>/environ | tr '\0' '\n' | grep QT_`、compositor processの有無で決める。https://doc.qt.io/qt-6/qpa.html
- **eglfs**: compositorを介さず、EGLで画面を直接使うQPA。1つのfull screen windowだけを前提にする。https://doc.qt.io/qt-6/embedded-linux.html
- **device integration（eglfs）**: eglfsの中で、EGL displayとwindow surfaceの取り方をGPUやBSPごとに差し替える部品。`plugins/egldeviceintegrations/`にある。DRM/KMSを持つboardは`eglfs_kms`、NVIDIAのEGLDeviceは`eglfs_kms_egldevice`、Vivanteのfbdevは`eglfs_viv`、Maliのfbdevは`eglfs_mali`。`QT_QPA_EGLFS_INTEGRATION`で指定する。
- **linuxfb**: GPUを使わず`/dev/fb0`へCPUで描くQPA。
- **offscreen / vnc**: 開発PCでhostの画面を使わずに起動するQPA。両方ともQt Quickは必ずsoftware adaptation（後述）で描くので、GPU経路の性能や描画の差はここでは測れない。`vnc`はVNC viewerで見える。
- **vncgl**: upstreamのQtに無い、この作者環境固有のQPA。無い環境では`vnc`を使う。reproducerや報告の再現環境にはしない。
- **compositor（Wayland）**: 複数のwindowを1つの画面に合成するserver（weston等）。Qt appはclientとして`WAYLAND_DISPLAY`のsocket（Yoctoのwestonでは`/run/wayland-0`）へ接続する。compositorが`wl_registry`で公開する機能の一覧が**global**で、Qtは無いglobalを作れない。**xdg-shell**と**ivi-shell**はwindowの管理方法を決めるprotocolの名前。https://doc.qt.io/qt-6/wayland-and-qt.html
- **DRM/KMS**: Linux kernelのdisplay driver。**connector**は物理出力（HDMI-A-1等）、**plane**は画面に重ねる層、**mode**は解像度とrefresh rate、**atomic**はこれらの変更を1回で適用するAPI。**DRM master**は画面出力を握れるprocessで、同時に1つだけ。eglfsもkmscubeもcompositorもこれを取り合うので、片方を止めないともう片方は動かない。
- **GBM**: Mesa系driverがDRMの上にEGLのbufferを作る仕組み。kmscubeはGBM前提なので、Vivante/Maliのfbdev構成では動かない。
- **EGLDevice/EGLStream**: NVIDIA等がGBMの代わりに使う仕組み。

## Qt Quickの描画

- **scene graph**: Qt QuickのItem treeから作られる描画用のnode tree。https://doc.qt.io/qt-6/qtquick-visualcanvas-scenegraph.html
- **render loop**: 1 frameを回す仕組み。**threaded**は描画を別のrender threadで行い、**basic**はGUI threadで行う。`QSG_RENDER_LOOP`で切り替える。既定はplatformとdriverで決まる。
- **polish / sync / render / swap**: 1 frameの4段階。polishはGUI threadでItemの配置を計算する。syncはGUI threadを止めてItemの状態をrender threadへ写す。renderはGPU命令を発行する（GPUの実行時間ではない）。swapは表示bufferを交換し、vsync有効なら次のrefreshまで待つ。
- **vsync throttling**: swapで次のrefreshまで待つためにthreadが止まること。`QSG_NO_VSYNC=1`（Qt 6.4以降。Qt 6.0〜6.3とQt 5.15は測定用optionとして`QSurfaceFormat::setSwapInterval(0)`を使う）で待ちを外すと、待ちが原因かどうかを切り分けられる。
- **RHI（Rendering Hardware Interface）**: Qt 6のQt QuickがOpenGL、Vulkan、Metal、Direct3Dを同じcodeで扱う抽象層。**backend**はその下のAPIで、`QSG_RHI_BACKEND`で選ぶ。Qt 5.15ではOpenGLが既定で、`QSG_RHI=1`のときだけRHIを使う。https://doc.qt.io/qt-6/qrhi.html
- **software adaptation**: GPUを使わずCPUで描くQt Quickの実装。`QT_QUICK_BACKEND=software`で明示できる。offscreen/vncでは常にこれになる。ShaderEffect、`layer.effect`、MultiEffect、particle、View3Dは動かない。https://doc.qt.io/qt-6/qtquick-visualcanvas-adaptations.html
- **batch**: 複数のItemを1回のdraw callにまとめた単位。**unmerged**はまとめられなかったもの。`QSG_VISUALIZE=batches`で色分けして見える。https://doc.qt.io/qt-6/qtquick-visualcanvas-scenegraph-renderer.html
- **atlas**: 小さな画像を1枚にまとめたtexture。
- **offscreen pass**: 一度別のtextureへ描いてから合成する描画。`layer.enabled`や`ShaderEffectSource`で発生する。
- **overdraw**: 同じpixelを複数回描くこと。`QSG_VISUALIZE=overdraw`で見える。
- **llvmpipe / lavapipe**: MesaのCPU実装（OpenGL / Vulkan）。GPU driverを外した参照環境として使う。vendor GPU blobのtarget imageには通常入っていない。
- **QML Profiler**: QMLのbinding、signal、scene graphの各段階の時間を記録するtool。applicationを`-qmljsdebugger=port:<port>`で起動し、`qmlprofiler`かQt Creatorで接続する。trace fileは`.qtd`。https://doc.qt.io/qtcreator/creator-qml-performance-monitor.html
- **GammaRay**: 実行中のQt appのobject tree、signal、propertyを見るKDABのtool。https://github.com/KDAB/GammaRay
- **Hotspot**: `perf record`の`perf.data`をflame graph、caller/callee、timelineで見るKDABのGUI tool。`perf report`の表で足りないときの閲覧に使い、判定は`perf report`の出力で行う。targetで取った`perf.data`は、targetのsysrootと`/proc/kallsyms`のcopy（rootで取る。一般userのcopyはaddressが0で使えない）を`--sysroot`と`--kallsyms`で渡してhostで開く。Qt applicationなので`QT_QPA_PLATFORM`が効く。https://github.com/KDAB/hotspot
- **LTTng**: Linux kernelのtracepoint（`sched_switch`、`sched_wakeup`、system call）を低overheadで記録するtracer。GUI threadがどのthreadやprocessに待たされたかを、`strace`では分からないときに見る。kernel側のmodule（`lttng-modules`。kernelのversionに対応したreleaseが要り、対応前のreleaseはbuildできない）が要り、Yoctoでは`tools-profile`（`lttng-tools`、`lttng-modules`、`babeltrace2`）で入る。traceは`babeltrace2`で読む。https://lttng.org/docs/

## QML engine

- **V4**: QMLのJavaScript engine。**JS heap**はQMLのJS objectを置く領域で、mallocではなくmmapで確保され、GC後もOSへpageを返さないことがある。**GC**はその回収。
- **AOT / qmlcachegen / qmlc / disk cache**: qmlcachegenがbuild時にQMLをbytecodeとC++へ変換したもの（AOT）がbinaryに入る。使えないと実行時にcompileし、結果をqmlc fileとしてdiskに保存する（disk cache）。https://doc.qt.io/qt-6/qtquick-deployment.html#ahead-of-time-compilation
- **qmllint**: QMLの静的検査tool。`--json`で機械可読に出す。
- **context property / singleton / required property**: C++の値をQMLへ渡す3つの方法。context propertyは型情報が無く非推奨で、singletonと`required property`が推奨。

## QObjectとC++の違い

- **parent-child ownership**: `QObject`は親が破棄されると子を`delete`する。子の`~QObject`は親の子listから自分を外す。子が親より先に破棄されれば安全で、逆なら二重破棄になる。https://doc.qt.io/qt-6/objecttrees.html
- **identity**: `QObject`は親子、connection、thread affinity、objectNameを持つのでcopyもmoveもできない。値として扱うdataは`QObject`の外に置く。https://doc.qt.io/qt-6/object.html
- **thread affinity**: `QObject`は作られたthreadに属する。queued connectionのslotは属するthreadのevent loopで実行されるので、event loopの無いthread（`std::thread`、`run()`をoverrideした`QThread`）ではslotが走らない。`QThread` object自体は作ったthreadに属する。https://doc.qt.io/qt-6/threads-qobject.html
- **deleteLater**: `deleteLater()`を呼んだときのevent loopへ制御が戻ったときに削除する。そこからさらに入ったnested event loop（modal dialogの`exec()`等）の中では削除されず、元のloopへ制御が戻るまで残る。例外として、すでに終わったnested event loopの中で呼ばれて残っていたobjectは、次のnested event loopが始まるときに削除される。event loopが動いていないthreadのobjectは、threadの終了時に削除される。
- **moc**: `Q_OBJECT`が宣言する`metaObject()`等の実装を生成するtool。生成fileがlinkされないと`undefined reference to 'vtable for ...'`になる。https://doc.qt.io/qt-6/metaobjects.html
- **implicit sharing / detach**: `QString`や`QList`は参照countで共有され、書き込み時に参照countが2以上ならcopyする（detach）。range-forでは`std::as_const`で防ぐ。https://doc.qt.io/qt-6/implicit-sharing.html
- **QPointer**: `QObject`の破棄を追跡するweak pointer。thread-safeではない（nullの確認と使用の間に別threadで破棄されうる）。

## buildと配置

- **host Qt / target Qt**: Qt 6のcross buildでは、moc、rcc、qmlcachegen等をhostで実行するため、targetと同じversionのhost向けQtが別に要る。`QT_HOST_PATH`で指す。https://doc.qt.io/qt-6/configure-options.html#cross-compilation-options
- **`-prefix` / `-extprefix`**: configureの`-prefix`はtarget上のinstall先、`-extprefix`はhost上でそのtreeを置く場所。
- **toolchain file**: CMakeにcross compilerとsysrootを教えるfile。Yocto SDKでは`environment-setup-*`をsourceすると`cmake`が自動で渡す。
- **sysroot**: targetのheaderとlibraryをhost上に置いたtree。
- **`DESTDIR`**: `cmake --install`のinstall先の前に付けるstaging用のprefix。targetへ送るtreeをhost上に作るときに使う。
- **RPATH / RUNPATH / `$ORIGIN`**: binaryに埋め込んだlibraryの探索path。`$ORIGIN`はbinaryの置き場所。build treeのbinaryはhostのQtを指すbuild RPATHを持つので、targetへ送るのはinstall後のbinaryにする。
- **`qt.conf`**: binaryの隣に置き、Qtのplugin、QML、翻訳の探索pathを上書きするfile。https://doc.qt.io/qt-6/qt-conf.html
- **deploy API**: Qt 6.5以降の`qt_generate_deploy_app_script`/`qt_generate_deploy_qml_app_script`。installに必要なQt library、plugin、QML moduleを揃える。https://doc.qt.io/qt-6/qt-generate-deploy-qml-app-script.html
- **Qt policy（QTP000N）**: CMakeのpolicyと同じ仕組みで、Qtの既定挙動をversionごとに切り替える。`qt_standard_project_setup(REQUIRES 6.5 SUPPORTS_UP_TO 6.8)`で指定する。https://doc.qt.io/qt-6/qt-cmake-policies.html
- **`QT_FEATURE_qml_debug` / `QT_QML_DEBUG`**: 前者はQt本体のbuildにdebug serviceが入っているか、後者はapplicationがそれを有効にするか。QML Profilerには両方が要る。
- **qtdiag**: Qt Toolsの診断tool。Qt version、QPA、OpenGL情報を出す。embedded imageには通常入らない（meta-qt6では`qttools-tools`）。
- **qtpaths**: Qtのinstall pathを出すtool（Qt 5は`qmake -query`）。distroによって`qtpaths6`、`qmake6`という名前になる。

## Yocto

- **layer / recipe / `bitbake -e`**: layerはrecipeの集まり、recipeは1 packageのbuild手順。`bitbake -e <recipe>`は変数をすべて展開して出し、`#   set <変数> in <file>`の行でどのfileが値を決めたかが分かる。
- **`PACKAGECONFIG`**: recipeの機能の有効/無効の一覧。Qtのmoduleやbackend（gstreamer、ffmpeg）もこれで決まる。
- **`-tools` / `-qmlplugins` / `-plugins` package**: meta-qt6は各moduleのbinaryを`<recipe>-tools`に、QML moduleを`<recipe>-qmlplugins`に、pluginを`<recipe>-plugins`に分ける。imageに`qml`やQtQuick.Controlsが無いときはこの分割が原因のことが多い。
- **`RRECOMMENDS` / `BAD_RECOMMENDATIONS`**: 推奨依存。imageに入らない場合は`BAD_RECOMMENDATIONS`で外されていないかを見る。
- **`tools-debug` / `dbg-pkgs`（`EXTRA_IMAGE_FEATURES`）**: gdb、strace、debug symbolをimageに入れる機能。
- **busyboxの`timeout`**: GNU coreutilsの`timeout`と違い、時間切れのexit codeは124ではなくPROGがsignalで終わった値（SIGTERMなら143）。
- **license manifest / `create-spdx`**: Yoctoがimage生成時に書き出す、imageに入ったpackageとlicenseの一覧（`${LICENSE_DIRECTORY}`の下の`license.manifest`。場所はYocto releaseで違う）。`create-spdx`はSPDX形式のSBOMを出すclass（`INHERIT += "create-spdx"`）。どちらもrelease gateのlicense確認の入力になる。

## Qt Project

- **QUIP（Qt's Utilitarian Improvement Proposal）**: Qt Projectの設計提案と運用規則の文書。PythonのPEPに当たる。本文は https://code.qt.io/cgit/meta/quips.git/tree/
- **Gerrit / change / patchset / +2 / staging**: Qt Projectのcode review system（https://codereview.qt-project.org）。changeはreview単位の1 commit。更新はamendして同じChange-Idで再push（新patchset）。+2はapproverの承認。stagingは+2後にauthorがGerrit画面で押してCIへ送る操作で、CIが通るとmergeされる。**EWS/Sanity bot**は投稿直後の自動checkで、-1が付いたら直して再pushする。https://wiki.qt.io/Qt_Contribution_Guidelines
- **`Pick-to:`**: commit messageのfooterで、mergeと同時にcherry-pickするbranchを指定する。https://wiki.qt.io/Branch_Guidelines
- **CLA（Contribution Agreement）**: Qt Projectへ貢献するために結ぶ契約。個人と企業（Corporate）がある。業務での貢献は雇用契約の確認かemployerとの相談が要る。https://www.qt.io/community/legal-contribution-agreement-qt
- **LTS / strict / very strict / commercial-only**: Qt Projectとしては、LTS branchのlifecycleは約12か月ずつのstable→strict→very strictの3期間（約3年）。OSS版のpatch releaseが出るのはstable期間だけで、stable期間は次のminor releaseが出た時点（通常6か月後）で終わり、strictとvery strictの修正は商用releaseにだけ入る（QUIP 16: https://code.qt.io/cgit/meta/quips.git/plain/quip-0016-branch-policy.rst ）。The Qt Companyの商用LTSの保守期間は、Qt 6.8以降5年（6.8は2029年10月まで）、6.5までは3年で、LTSでないminor releaseは12か月。OSS版には、商用releaseの12か月後にdelayed patchとして公開される（maintenance periods: https://www.qt.io/development/qt-framework/maintenance-periods 、LTS: https://www.qt.io/development/qt-framework/qt-lts ）。公開tagの名前は`-lts-lgpl`（例: qtbaseの`v6.8.3`の次のOSS tagは`v6.8.4-lts-lgpl`。`git ls-remote`で確認）。商用LTSでは保守期間中、maintenance releaseとsecurity patchが提供される。終了日は実行時に上のpageで取り直す。いずれも2026-10-14参照。
- **backport / cherry-pick**: 新しいbranchの修正を古いbranchへ持ってくること。
- **Support Center**: commercial licenseeがThe Qt Companyへ問い合わせる窓口（https://account.qt.io/support ）。利用には有効な商用契約が要る。licenseeかどうかと契約の種類は社内のQt Account管理者に聞く。Standard Supportの範囲はminimal reproducer applicationの解析と、Tier 1 deviceのpre-built imageで、source build、Tier 2 device、改変したQt、application全体の解析はPremium Supportの範囲。公開されている応答時間はStandard 2営業日、Premium 1営業日。Install Support（Educational、Application Development Professional等）、Qt for Small Business（年5 ticket）もある（https://www.qt.io/qt-support 、2026-10-14参照）。対象versionが標準supportの期間内かも確認する。Qt 5.15の標準supportはsubscription保有者で2025-05-26（legacy licenseは2023-05-26）に、Qt 6.5は2026-04-03に終了し、以降はExtended Support（EoS version向け、project別、1 ticket最大5時間）、Extended Security Maintenance（ESM。security patchのみ3年、各開発者にactiveなDeveloper Licenseが要る、第三者libraryは対象外、対象は5.15と6.5）、Premium Security Maintenance（PSM）の別契約（https://www.qt.io/development/qt-framework/security-maintenance 、https://www.qt.io/blog/extended-security-maintenance-for-qt-5.15-begins-may-2025 ）。Supportの範囲を超える作業（custom BSP、設計review、移行）はQt Professional Services（https://www.qt.io/qt-professional-services ）やQt Partnerの範囲。license、見積もり、OSSからの切り替えの相談はContact Sales（https://www.qt.io/contact-us ）か既存顧客のaccount manager。契約とLicense Agreementの版はQt Account（https://account.qt.io/ ）で確認できる。Support Centerへは入口条件の途中でも問い合わせてよい。
- **Installation Information（LGPLv3 4(e)、GPLv3 6）**: 「User Product」に組み込んだLGPL libraryについて、利用者が改変版をその機器にinstallして実行するために必要な情報。secure boot、署名付きimage、read-only rootfsと衝突しうる。機器が該当するか、何を提供するかは法務が判断する。
- **GPL-onlyのmodule**: Qt 6の一部module（Virtual Keyboard、Charts、Graphs、Data Visualization、Lottie、Quick Timeline、Quick 3D（第三者のApache-2.0部分を除く）、Quick 3D Physics、Wayland Compositor、HTTP Server、CoAP、MQTT、Network Authorization、Qt GRPC（`src/grpc`と`src/grpcquick`。Qt Protobufは除く）、Qt Quick Effect Maker、Qt Quick Studio Components（qt-labs/qtquickdesigner-components。Qt Design Studioが生成するQMLが使う））は`LicenseRef-Qt-Commercial OR GPL-3.0-only`で、LGPLの選択肢が無い。一覧はversionで増えるので例にとどめ、判定は対象versionの各moduleの`src/`のSPDX headerで行う（https://doc.qt.io/qt-6/licensing.html 、2026-10-14参照）。
- **商用のみのtool・module**: Qt 5.11以前のQt Quick Compiler、Qt 6のQt Quick Compiler Extensions（qmlsc。`LicenseRef-Qt-Commercial`のみ）、Qt Commercial Modules（Qt Insight Tracker、Qt VNC Server）、Boot to Qt（Qt for Device Creation）、Qt Safe Renderer（Qt for Device Creation Enterprise）、Qt for MCUs、Squish、Coco、Axivion、Test Center。OSSへ移るとqmlscが使えなくなり、起動時間やbinding性能が変わりうる（https://doc.qt.io/qt-6/qtqml-qml-script-compiler.html 、https://doc.qt.io/qt-6/qtmodules.html ）。
- **OSSから商用への切り替え**: The Qt Companyの公開FAQは、OSS版で始めた開発を後から商用licenseへ移すにはThe Qt Companyの書面の同意が要るとし、1つのproject/productでOSS版と商用版の開発者を混ぜることも認めていない。Qtを使う人（developer、UI designer、test automation engineerを含む）ごとにlicenseが要る。商用licenseではstatic linkと機器のlock（tivoization）が許され、改変を含むsourceが提供される。商用でもFFmpegやChromium等の第三者LGPL componentの義務は残る。License Agreement 4.4以降では、subscriptionが切れた後も配布は続けられるが、変更（bug fix、security update）は加えられない。評価licenseは10日で製品開発には使えない（https://www.qt.io/faq/qt-commercial-licensing 、https://www.qt.io/faq/qt-open-source-licensing 、https://www.qt.io/faq/ 、2026-10-14参照）。可否と条件の判断は法務とThe Qt Company。
- **Qt Group製品（商用）とその公式page**: 用途が合うときの候補。評価版の有無と入手はhttps://www.qt.io/development/download （10日、Business Evaluation）と各製品pageで確認し、購入や評価の相談はuserが組織の承認を得て行う。Qt Design Studio（UI design。Community/Professional/Enterpriseの区分、Communityは OSS版Qtとだけ。https://www.qt.io/development/ui-design-tools ）、Figma to Qt（Figmaから QMLを出力する無料plugin。https://www.qt.io/development/gui-design-figma ）、Squish（GUI test。https://www.qt.io/quality-assurance/squish ）、Coco（coverage、MC/DC、target対応。https://www.qt.io/quality-assurance/coco ）、Axivion Suite（static analysis、MISRA/AUTOSAR、architecture verification。https://www.qt.io/quality-assurance/axivion-suite ）、Test Center（test結果管理。https://www.qt.io/quality-assurance/test-center ）、Boot to Qt（組込みの評価用stackと製品化の経路。https://www.qt.io/development/develop-embedded-devices 、https://doc.qt.io/Boot2Qt/ ）、Qt Safe Renderer（安全に関わる表示の分離。https://www.qt.io/development/qt-framework/functional-safety-and-qt ）、Qt Academy（無料のonline course。https://www.qt.io/academy ）、公式training（https://www.qt.io/qt-training ）、Professional Services（https://www.qt.io/qt-professional-services ）。第三者のtoolも同じ基準で評価する（例: GammaRay（KDAB）、clazy、clang-tidy、cppcheck、gcovr、QtTest、Robot Framework）。
- **Jira（bugreports.qt.io）**: Qtのbug tracker。投稿にはQt Accountが要る。
- **quilt / `series`**: patchを順に当てるtoolと、その適用順を書くfile。Yoctoのrecipeもpatchをこれで当てる。

## 測定と統計

- **frame間隔とfps**: 60 Hzでは1 frame = 16.7 ms。1 frame落ちると間隔は33.3 msになる。fps = 1000 / 間隔(ms)。
- **p50 / p95**: 中央値と95百分位。vsync有効の環境ではframe間隔が16.7 msか33.3 msに量子化されるので、落ちたframeが5%未満のうちはp95が動かない。
- **run_over15 / run_p95**: 1 runのうち、refresh間隔の1.5倍を超えたframeの数（`run_over15`）と、その runのframe間隔の95百分位（`run_p95`）。`run_over15`はp95が動かない範囲の改善を見る一次指標で、`run_p95`は補助。
- **headroom**: GUI threadとrender threadの、1 frameあたりの処理時間の余裕。指標は`gui_frame_ms`、`render_frame_ms`、`qsg_gui_ms`、`qsg_render_ms`、`renderers_per_frame`（`performance/measurement-harness.md`の実行手順2の表）。frame間隔がvsyncで頭打ちでも、headroomが減れば改善と見なす。
- **非劣性（frame非劣性）**: 変更後の指標の悪化が、測る前に決めたmargin（許容する悪化の幅）以内であること。有意な悪化が無いことではなく、bootstrapの片側95%信頼区間の上限がmargin以内であることで示す。frame間隔の指標では、非劣性とheadroomの減少の2本で採否を決める（`COMMON-QT.md`の「修正の採否の2段階」）。
- **最小効果量**: 改善を採用するために要る改善幅の下限。このPlaybook集では非劣性marginと同じ値（既定はbaselineの中央値の10%）を使い、有意でもこれより小さい改善は採用不可とする（`scripts/compare_runs.py`の`[最小効果量]`の行）。
- **Mann-Whitney U検定 / bootstrap信頼区間**: 2群の分布の差を見る検定と、差の幅の推定。採否はMWU（α=0.05/k。悪化の検出はkで割らない）で決め、bootstrapは効果量の報告に使い、採否には使わない。
- **test oracle**: testの期待値と、その出典。
- **seeded defect**: testが検出できるかを確かめるために、わざと入れる欠陥。
- **quarantine**: 不安定なtestを通常jobから外し、別jobで回し続けること。ctestでは`LABELS quarantine`と`-LE`/`-L`で分ける。
