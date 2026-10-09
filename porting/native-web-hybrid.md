# QtとWebのhybrid構成を設計・実装する

## 目的
native QtとWeb contentの責任境界を決め、Web側をuntrusted contentとして扱うthreat modelの上で、navigation、bridge、storage、certificate、sandbox、remote debugging、updateの各security項目をpass/failで判定できる状態にする。

## 前提条件
- 対象applicationが使うWeb module（Qt WebEngine、Qt WebView）とQt versionを特定できる。
- 開発PCでの起動は`COMMON.md`の規則に従う。offscreenかvncを使い、`timeout`を付ける。
- 実行時確認には、検証用環境でapplicationを`QTWEBENGINE_REMOTE_DEBUGGING=127.0.0.1:<port>`付きで起動し、DevToolsに接続できる必要がある。この変数は`ip:port`を受け付けて任意のaddressにbindできる（Qt 5.15で確認）ので、必ず`127.0.0.1`を指定し、production機器では使わない。接続できない場合はsourceとlogの確認のみで判定し、実行時確認を「未検証」とする。
- security上の欠陥を見つけた場合は公開の場に書かず、userへ非公開で報告する（`COMMON.md`）。
- Qt 6固有のWebEngine API名は、qtwebengineのv6.5.3、v6.8.3、v6.9.3のsourceで照合した。`QWebEngineCertificateError::acceptCertificate()`は3版にある。`QWebEnginePage::permissionRequested(QWebEnginePermission)`は6.8.0で追加され、同時に`featurePermissionRequested`が`QT_DEPRECATED_VERSION_X_6_8`になった（6.7.3以前には`featurePermissionRequested`だけがある）。

## 入力
- 表示するWeb contentの一覧（URL、qrc/file/custom schemeの別、第三者contentか自社contentか）。
- native↔Web間で必要な機能（呼び出し方向、data、頻度）。
- 認証方式、cookie/credentialの保持要件、download要件。
- 配布経路とupdate方式（package形式、署名方式、配布server）。

## 実行手順
1. moduleを選ぶ。判断を`decision-log.md`へ書く。

   | 条件 | 選択 |
   |---|---|
   | OS標準のWeb viewを使い、QML `WebView`の機能範囲（URL表示、JavaScript実行、基本navigation）で足りる | Qt WebView（`QtWebView::initialize()`を`QGuiApplication`構築前に呼ぶ）。backendは下の表で確認する |
   | request interception、profile/cookie制御、QWebChannel、download制御、certificate handlingのいずれかが必要 | Qt WebEngine |
   | targetがembedded Linuxで、ChromiumのCPU/memory costを許容できない | Web contentを使わない設計を`decision-log.md`に代替案として書き、userへ提示する |

   Qt WebViewのbackendは、`QT_WEBVIEW_PLUGIN`で指定したplugin、なければ`native`のkeyを持つplugin、それも無ければ最初に見つかったpluginになる（Qt 5.15、Qt 6.10とも）。

   | Qt version | plugin（source directory） | keys |
   |---|---|---|
   | Qt 5.15 | android、darwin（iOS/macOS）、winrt | `native` |
   | Qt 5.15 | webengine | `webengine`。macOSでは既定名が`webengine`。Linux/Windowsには`native`のpluginが無いので、webengine pluginがbuildされていればそれが使われる |
   | Qt 6.10 | android（`qtwebview_android`）、darwin（`qtwebview_darwin`）、windows（WebView2、`qtwebview_webview2`）、winrt（`qtwebview_winrt`）、wasm（`qtwebview_wasm`） | `native`と各名前（`android_view`、`webkit`、`webview2`、`winrt`） |
   | Qt 6.10 | webengine（`qtwebview_webengine`） | `webengine`。Linuxでは`native`のpluginが無いので、buildされていればこれが使われる |
   | Qt 6.5 | android（`qtwebview_android`）、darwin（`qtwebview_darwin`）、winrt（`qtwebview_winrt`） | `native`のみ |
   | Qt 6.8、6.9 | 6.5に加えてwasm（`qtwebview_wasm`） | `native`のみ。Windowsのwebview2 pluginは無い |
   | Qt 6.5〜6.9 | webengine（`qtwebview_webengine`） | `webengine`。Linuxでは`native`のpluginが無いので、buildされていればこれが使われる |

   実際にloadされたpluginは`QT_DEBUG_PLUGINS=1`の`loaded library`の行（`grep -E '(^|[^n])loaded library' <log> | grep -i webview`）で確認する。語順はQt 5.15〜6.3（`loaded library "<path>"`）とQt 6.4以降（`"<path>" loaded library`）で違い、`unloaded library`の行を除く（`COMMON-QT.md`の「plugin loadの判定」）。この行はdlopenの成功であり、WebViewのbackendが使われた証明ではない（backendは表示結果で確かめる）。platform plugin（QPA）のloadの判定は`sh "${PLAYBOOKS:?}/scripts/check_plugin_load.sh" <log> <QPA> <Qt version>`で行う。
2. contentを分類する。remote（https）、local（`qrc:`、`file:`、custom scheme）、第三者（広告、外部login）に分け、各contentの信頼度を`decision-log.md`の表に書く。local contentでもWeb側から読む外部dataがあれば、そのcontentはuntrustedとして扱う。
3. 実装中の設定を棚卸しする。結果は判定表の各行の根拠として`evidence.md`へ保存する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/native-web-hybrid"; mkdir -p "$EV"
   # 設定（判定表: download / file access、update channel）
   grep -rnE 'QWebEngineSettings::|setAttribute\(' --include=*.cpp --include=*.h --include=*.qml "$SRC" | grep -E 'LocalContentCanAccess|JavascriptCan|AllowRunningInsecureContent|PluginsEnabled|LocalStorageEnabled|AllowGeolocationOnInsecureOrigins' > "$EV/grep-settings.txt"
   # navigation、interceptor、download、permission（判定表: navigation allowlist、download、permission要求）
   grep -rnE 'acceptNavigationRequest|setUrlRequestInterceptor|interceptRequest|downloadRequested|featurePermissionRequested|permissionRequested' --include=*.cpp --include=*.h --include=*.qml "$SRC" > "$EV/grep-navigation.txt"
   # certificate（判定表: certificate validation）。Qt 5.15: QWebEngineCertificateError::defer()、ignoreCertificateError()
   grep -rnE 'certificateError|acceptCertificate|ignoreCertificateError|rejectCertificate|defer\(\)|ignore-certificate-errors' --include=*.cpp --include=*.h --include=*.qml "$SRC" > "$EV/grep-certificate.txt"
   # cookie / storage（判定表: cookie / credential保護）
   grep -rnE 'isOffTheRecord|offTheRecord|setOffTheRecord|persistentCookiesPolicy|setPersistentCookiesPolicy|persistentStoragePath|setPersistentStoragePath|defaultProfile' --include=*.cpp --include=*.h --include=*.qml "$SRC" > "$EV/grep-cookie.txt"
   # bridge（判定表: JavaScript bridge最小化、bridgeのworld分離）。Qt 5.15: QWebEnginePage::setWebChannel(QWebChannel*, uint worldId)、QML WebEngineView.webChannelWorld
   grep -rnE 'registerObject|setWebChannel|webChannelWorld|QWebEngineScript::(MainWorld|ApplicationWorld|UserWorld)' --include=*.cpp --include=*.h --include=*.qml "$SRC" > "$EV/grep-bridge.txt"
   # sandboxとremote debugging（判定表: WebEngine sandbox、remote debugging無効）。source、起動script、service file、環境設定fileを対象にする
   grep -rnE 'no-sandbox|QTWEBENGINE_DISABLE_SANDBOX|ignore-certificate-errors|QTWEBENGINE_CHROMIUM_FLAGS|QTWEBENGINE_REMOTE_DEBUGGING|remote-debugging-port' "$SRC" "$DEPLOY_DIR" > "$EV/grep-flags.txt"
   wc -l "$EV"/grep-*.txt
   ```
   `$SRC`は対象repository、`$DEPLOY_DIR`は起動script、systemd unit、環境設定fileを含むdirectory（target imageのrootfsや配布package展開先）である。targetのservice fileを直接読む場合は`systemctl cat <unit>`の出力を`$EV/unit.txt`に保存して同じgrepを掛ける。`grep-navigation.txt`が0件なら「navigation制御が無い」と判定し、grepの0件をpassにはしない。Qt 5では`QWebEngineSettings::defaultSettings()`で全体設定を変えられるが、Qt 6（6.5.3、6.8.3、6.9.3で確認）では`QWebEngineSettings::defaultSettings()`が無く、`QWebEngineProfile::settings()`または`QWebEnginePage::settings()`で設定する。両方の呼び出し箇所を記録する。
4. 実行時の状態を確認する。検証用環境で行う。
   ```bash
   timeout 120s env QTWEBENGINE_REMOTE_DEBUGGING=127.0.0.1:9222 "$APP" > "$EV/app-run.log" 2>&1 & TPID=$!
   for n in $(seq 1 150); do pgrep -f 'QtWebEngineProcess.*--type=renderer' > /dev/null && break; sleep 0.2; done
   ps -eo pid,args | grep '[Q]tWebEngineProcess' | grep -- '--type=renderer' > "$EV/renderer-ps.txt"
   for p in $(pgrep -f 'QtWebEngineProcess.*--type=renderer'); do echo "pid=$p $(grep Seccomp /proc/$p/status) $(tr '\0' ' ' < /proc/$p/cmdline | grep -o -- '--no-sandbox')"; done > "$EV/renderer-sandbox.txt"
   wc -l < "$EV/renderer-sandbox.txt"          # 0ならrenderer processが起動していないので未判定
   ```
   `Seccomp: 2`（filter mode）が各renderer processに出ること、`--no-sandbox`が出ないことを確認する。Chromiumで`http://127.0.0.1:9222`を開き、各pageのConsoleで`document.querySelector('meta[http-equiv="Content-Security-Policy"]')`と、Networkタブのresponse headerの`Content-Security-Policy`を確認する。確認後に`kill "$TPID"`で終了する。
5. Chromium versionとsecurity patchの追従状況を確認する。
   ```bash
   # applicationに QWebEngineProfile::httpUserAgent() を出す測定用option（--print-user-agent）を置く
   timeout 60s "$APP" --print-user-agent > "$EV/user-agent.txt" 2>&1; echo "exit=$?" >> "$EV/user-agent.txt"
   grep -o 'Chrome/[0-9.]*' "$EV/user-agent.txt"
   ```
   Qt 5、Qt 6ともに`QWebEngineProfile::httpUserAgent()`に`Chrome/<version>`が含まれる。Qt 6（6.5.3、6.8.3、6.9.3で確認）では`qWebEngineChromiumVersion()`と`qWebEngineChromiumSecurityPatchVersion()`も使える。対象Qt versionのrelease notes（qt.io、またはqtwebengineの`dist/changes-<version>`）で「Security fixes from Chromium up to version <X>」の記述を確認し、Chromium versionと取り込み済みCVEの範囲を`evidence.md`へ参照日時付きで書く。Qt 5.15系のsecurity fixはOSS releaseと商用releaseで提供状況が異なるので、どちらの情報かを区別して記録する。
6. update channelと署名検証を確認する。
   ```bash
   # 配布packageの署名を検証する（形式に合わせて1つ選ぶ）
   rpm -K <package>.rpm > "$EV/package-verify.txt" 2>&1
   dpkg-sig --verify <package>.deb > "$EV/package-verify.txt" 2>&1        # dpkg-sigを使う配布の場合
   gpg --verify <archive>.sig <archive> > "$EV/package-verify.txt" 2>&1    # 分離署名の場合
   # remote contentの取得元がhttpsだけか
   grep -rnoE '(http|https)://[^"'"'"' )]+' --include=*.cpp --include=*.h --include=*.qml --include=*.json "$SRC" | grep -v 'https://' > "$EV/grep-http.txt"
   ```
   署名検証のcommandは配布形式で決まる。`rpm -K`はpopt aliasで`rpmkeys --checksig`を実行し、digestと署名をすべて検査する（rpmkeys(8)）。`dpkg-sig --verify`（`-c`）はDebian bullseyeのdpkg-sig(1)にあるが、bookwormのmanpages.debian.orgにはdpkg-sigのpageが無いので、配布側がdpkg-sigを使い続けているかをuserに確認する。`gpg --verify <sig> <file>`は手元のgpgの`--help`に`--verify`がある（2026-10-12参照）。署名検証の仕組みが配布経路に無い場合は「fail」とする。`grep-http.txt`に残る`http://`のうち、remote contentの取得元であるものをfailの根拠にする（namespace URI等は除外し、除外理由を書く）。
7. bridgeの公開APIを最小化する。`QWebChannel::registerObject`で公開するQObjectは、public slot、`Q_INVOKABLE`、property、signalがすべてJavaScriptから使える。
   ```bash
   grep -rn 'registerObject' --include=*.cpp "$SRC"
   grep -nE 'Q_INVOKABLE|public slots|Q_PROPERTY|signals:|Q_SIGNALS' <facade.h>
   ```
   公開objectは専用のfacade classとし、`QWebEnginePage`や`QNetworkAccessManager`、file pathを受け取るAPIを公開しない。signalの引数で内部dataが漏れないかも確認する。`QWebEnginePage::setWebChannel(channel, worldId)`（Qt 5.15）またはQMLの`webChannelWorld`で、channelを`QWebEngineScript::MainWorld`（値0）以外のworld（例: `ApplicationWorld`）に置き、page自身のscriptからbridgeへ触れないようにする。`qwebchannel.js`を注入する`QWebEngineScript`は同じworldIdにし、`setRunsOnSubFrames(false)`とし、注入先originを`acceptNavigationRequest`のallowlistと一致させる。
8. 判定基準の表の各項目を確認し、pass/failを`decision-log.md`へ書く。failの項目は修正候補と影響範囲を書き、修正はuserの依頼範囲で行う。修正しないfailは、userが残存riskを受け入れた場合に限り「accepted risk」として、承認者、日付、理由を書く。
9. performance costを測る。WebEngineは複数process（`QtWebEngineProcess`）で動くので、PSSは全processを合計する。
   ```bash
   timeout 120s "$APP" > "$EV/app-perf.log" 2>&1 & TPID=$!
   sleep 20
   smem -P 'QtWebEngineProcess|'"$(basename "$APP")" -c "pid command pss" > "$EV/smem.txt"
   kill "$TPID"
   ```
   `smem`の`-P`はprocess名とcommand lineに対する正規表現filter、`-c`は表示column（既定は`pid user command swap uss pss rss`）で、`pid`、`command`、`pss`は有効なcolumn名である（smem(8)）。全processのPSS合計は`-t`（`--totals`）で出る。起動時間、PSS合計、frame timeは`performance/startup-performance.md`、`performance/memory-performance.md`、`performance/rendering-performance.md`の方法で測り、`measurements.csv`へ保存する。`QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu"`はGPU不安定時の比較実験に限り、production設定にする場合は理由を`decision-log.md`に書く。
10. threat modelを文書化する。攻撃者（第三者content、改ざんされたremote content、ネットワーク上の中間者、端末内の他application）、資産（credential、local file、native API）、境界（process sandbox、origin allowlist、bridge facade、channelのworld）、残存risk を`decision-log.md`に表で書く。

## 判定基準

| 項目 | 確認方法 | pass条件 |
|---|---|---|
| remote/local contentの区別 | 実行手順2の表。`QWebEngineUrlScheme`の登録（`QGuiApplication`構築前）とflag | すべてのcontentに信頼度が付き、custom schemeは`SecureScheme`と`LocalScheme`を持ち、`LocalAccessAllowed`は必要なschemeのみ |
| navigation allowlist | `grep-navigation.txt`の`acceptNavigationRequest`の実装、`QWebEngineUrlRequestInterceptor::interceptRequest`の`block(true)`条件 | allowlist外のoriginへのmain frame navigationがfalse/blockになり、DevToolsで外部URLへの遷移が拒否される |
| JavaScript bridge最小化 | 実行手順7 | facade以外の`registerObject`がなく、公開メンバー（slot、`Q_INVOKABLE`、property、signal）が要件一覧と1対1で対応する |
| bridgeのworld分離 | `grep-bridge.txt`の`setWebChannel`/`webChannelWorld` | worldIdが`MainWorld`（0）以外で、`qwebchannel.js`の注入scriptも同じworldIdである |
| privilege separation | file/network/native APIの呼び出しがnative側（facade内）にあり、Web側に判断を委ねていない | facadeが引数（path、URL）をallowlistで検証している箇所をfile:lineで示せる |
| CSP | 実行手順4のmetaまたはheader | 自社contentに`default-src`を含むCSPがあり、`unsafe-eval`がない（`unsafe-inline`は理由付きで許容） |
| certificate validation | `grep-certificate.txt`。Qt 5: `QWebEnginePage::certificateError()`のoverride、`QWebEngineCertificateError::ignoreCertificateError()`、`defer()`。Qt 6: `certificateError`signalへの接続 | 無条件に`true`を返す、`ignoreCertificateError()`／`acceptCertificate()`を無条件に呼ぶ、`defer()`した後に検証せず許可する、のいずれのcodeもなく、`--ignore-certificate-errors`がない。独自CAはOSのcertificate storeで配布し、Qt側でvalidationを無効化していない |
| download / file access | `grep-navigation.txt`の`downloadRequested`（Qt 5: `QWebEngineDownloadItem*`、Qt 6: `QWebEngineDownloadRequest*`）、`grep-settings.txt`の`LocalContentCanAccessFileUrls`、`LocalContentCanAccessRemoteUrls` | downloadは要件にある場合のみ`accept()`し、保存先を`setDownloadDirectory`で固定している。`LocalContentCanAccessFileUrls`（Qt 5.15で既定true）はlocal contentがfile accessを必要としない限りfalse |
| cookie / credential保護 | `grep-cookie.txt`と、`persistentStoragePath()`のdirectoryに対する`stat -c %a <path>` | 使っているprofileが永続（disk保存）かoff-the-recordかがsource上で確定しており、永続化が要件にない場合は`NoPersistentCookies`またはoff-the-record、ある場合はstorage directoryが`700`。`defaultProfile()`の既定はQt 5とQt 6で異なり、Qt 5.15はstorage名`Default`の永続profile、Qt 6（6.5〜6.9で確認）はstorage名が空のoff-the-record profileなので、既定に頼らず明示設定を確認する |
| WebEngine sandbox | `renderer-sandbox.txt`と`grep-flags.txt` | renderer processが`Seccomp: 2`で、`--no-sandbox`と`QTWEBENGINE_DISABLE_SANDBOX`がsource、起動script、service fileのいずれにもない |
| remote debugging無効 | `grep-flags.txt`、`unit.txt` | `QTWEBENGINE_REMOTE_DEBUGGING`と`--remote-debugging-port`がsource、起動script、service file、`QTWEBENGINE_CHROMIUM_FLAGS`の値のいずれにもない |
| permission要求 | `grep-navigation.txt`。Qt 5/6.7以前: `featurePermissionRequested`、Qt 6.8以降: `permissionRequested`（6.8では`featurePermissionRequested`もdeprecatedとして残る） | camera、microphone、geolocationの要求がorigin allowlistで判定され、未実装（＝自動拒否）か明示拒否のどちらかである |
| untrusted content threat model | 実行手順10 | 攻撃者、資産、境界、残存riskが表にあり、userが残存riskを確認している |
| update channelと署名検証 | 実行手順6の`package-verify.txt`、`grep-http.txt`、`grep-settings.txt` | applicationとlocal contentの配布packageの署名検証が成功し、remote contentはhttpsのみで、`AllowRunningInsecureContent`がfalse |
| Chromium security update追従 | 実行手順5 | 使用Qt versionのChromium versionと取り込み済みsecurity fixの範囲が記録され、未適用のCVEへの対処方針が`decision-log.md`にある |

- pass: 表の全項目がpass。
- fail: 1項目でもfail。userが未修正で受け入れたfail項目は「accepted risk」として記録するが、passには数えない。
- 未判定: 実行時確認（手順4、5）ができない項目、またはQt 6でAPI名を照合できない項目。source確認のみの結果は「未検証（実行時）」と書き、passには数えない。
- 人が確認する3点:
  - （PMが確認できる点）`decision-log.md`の判定表でpass・fail・accepted risk・未検証の数の和が15で要約1行目と同じか、各行に根拠のfileがあるか。accepted riskの各行に受容した人の名前と日付があるか。
  - `renderer-sandbox.txt`が1行以上あり、各行の`Seccomp:`の値が`2`で、`--no-sandbox`が無い。
  - `grep-flags.txt`に`QTWEBENGINE_REMOTE_DEBUGGING`、`--remote-debugging-port`、`--no-sandbox`、`--ignore-certificate-errors`の行が無い（0件の場合は、`$SRC`と`$DEPLOY_DIR`に起動scriptとunitが含まれていることを`evidence.md`で確認する）。

## 証拠
- `<evidence-root>/native-web-hybrid/`に保存する。
- `environment.yaml`（必須）: Qt version、Qt WebEngine/WebViewの別、WebView backend plugin、Chromium version、`QTWEBENGINE_CHROMIUM_FLAGS`の値。
- `evidence.md`（必須）: `grep-*.txt`、`unit.txt`、`renderer-sandbox.txt`、DevToolsのCSP確認結果、`user-agent.txt`、`package-verify.txt`、release notesの参照URLと日時。
- `measurements.csv`: 起動時間、PSS合計、frame time（性能確認を行った場合は必須）。
- `decision-log.md`（必須）: module選択、content分類表、判定表、threat model、accepted riskの一覧（項目、承認者、日付、理由）。

### 根拠（source位置）
- 検証状況: source照合済み。
- `QTWEBENGINE_REMOTE_DEBUGGING`の`ip:port`: Qt 5.15 qtwebengine/src/core/devtools_manager_delegate_qt.cpp:117-127。
- `acceptCertificate()`: 6.5.3 src/core/api/qwebenginecertificateerror.h:63、6.8.3 同:65、6.9.3 同:69。Qt 5.15の`defer()`、`ignoreCertificateError()`: qwebenginecertificateerror.h:87,91。
- `permissionRequested`と`featurePermissionRequested`の`QT_DEPRECATED_VERSION_X_6_8`: 6.8.0/6.8.3 qwebenginepage.h:345-355、6.9.3 同:349-356。6.7.3/6.8.0 qwebenginepage.h:315/:355。6.5.3、6.6.3、6.7.3には`featurePermissionRequested`だけがある。
- Qt WebViewのplugin選択: Qt 5.15 qtwebview/src/webview/qwebviewfactory.cpp:48-53、Qt 6.10 同:15-17,112-114。
- Qt 5.15の`setWebChannel(QWebChannel*, uint worldId)`: qwebenginepage.h:299。`MainWorld`の値0: qwebenginescript.h:63。
- Qt 6に`QWebEngineSettings::defaultSettings()`が無い: 6.5.3、6.8.3、6.9.3 src/core/api/qwebenginesettings.hでgrep 0件。`QWebEngineProfile::settings()`: 6.5.3 qwebengineprofile.h:82、6.8.3 同:94、6.9.3 同:95。`QWebEnginePage::settings()`: 6.5.3 qwebenginepage.h:259、6.8.3 同:291、6.9.3 同:292。
- `qWebEngineChromiumVersion()`等: 6.5.3 src/core/api/qtwebenginecoreglobal.h:22-23、6.8.3 同:24-25、6.9.3 同:25-26。
- `LocalContentCanAccessFileUrls`の既定true: Qt 5.15 web_engine_settings.cpp:255。
- `defaultProfile()`: 5.15.19 qtwebengine/src/core/web_engine_context.cpp:463（storage名`Default`）。6.5.3 web_engine_context.cpp:549、6.8.3 同:768、6.9.3 同:689の`new ProfileAdapter()`と、profile_adapter.cppの`m_offTheRecord(storageName.isEmpty())`。
- `rpm -K`: rpm 4.18.0 rpmpopt.in:171-172。smemのcolumn名: smem 1.5（Debian 1.5-3 source）smem:255、:276-297。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: failの項目が残り、修正が依頼範囲外であるかuserが修正しないと決めた。accepted riskとfail項目を一覧にして報告し、passとは書かない。Web contentの一覧やupdate方式をuserから得られず信頼度を付けられない場合も中断する。
- escalation: 脆弱性の可能性（sandbox無効、certificate validation無効、remote debuggingの有効化、任意URLからのbridge呼び出し）を見つけた。userへ非公開で報告する。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1〜3日（設定の棚卸し、実行時の確認、PSSの測定を含む）、人の指示と確認 4〜12時間（contentの信頼度とaccepted riskの判断）、承認待ちの暦日 1〜5日（accepted riskの承認者の判断）。Web contentの数とupdate方式の情報がuserから得られるかで大きく変わる。

## 成果物
- `COMMON.md`の報告8項目。
- `COMMON.md`の顧客向け要約8行。このPlaybookでの読み替え: 1行目=判定表のpass・fail・受容したrisk（accepted risk）の件数、2行目=この作業が証明しないこと（未検証の項目、侵入試験ではないこと）、3行目=暫定策の有無と検証済みか、4行目=出荷前に直すsecurity項目と、Web contentの更新で直せるかapplication/imageの更新が要るか、5行目=修正の工数と暦日、6行目=risk上位3つ、7行目=userに受容を決めてもらうriskと期限、判断者、8行目=担当と次の報告日。security案件に当たる項目は要約にも詳細を書かず、`COMMON-QT.md`の「security案件の扱い」に従う。
- hybrid architecture（process構成、content分類、bridge方向、channelのworld）。
- bridge仕様（facadeの公開メンバー一覧と対応要件）。
- 判定表（15項目のpass/fail/accepted risk/未検証と根拠）。
- performance確認値（起動時間、PSS合計、frame time）。

## 次のPlaybook
- 起動時間、memory、描画のcostが要件を超えるなら`performance/startup-performance.md`、`performance/memory-performance.md`、`performance/rendering-performance.md`へ。`measurements.csv`を渡す。
- WebEngineのhelper process、resources、sandboxを含む配布を作るなら`deployment/qt-application-deployment.md`へ。`environment.yaml`と判定表を渡す。
- releaseの可否判断には`deployment/release-readiness.md`へ。判定表、accepted riskの一覧、threat modelを渡す。
- bridge facadeの設計がQML/C++境界に関わるなら`architecture/review-qml-cpp-boundary.md`へ。bridge仕様を渡す。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
