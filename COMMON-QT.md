# Qt作業の技術規則

`COMMON.md`の「この文書の読み方」の2層目。Playbookがこの文書の節を参照したとき、またはbuild、実行、測定、upstreamへの投稿、security案件を扱うときに、該当する節を読む。

## 実行環境の確認

### host上のQt tool

- Qtのtool（`qmake`、`qtpaths`、`qml`、`qmllint`、`qmlprofiler`、`qtdiag`）はPATHに無いか、`qmake6`、`qtpaths6`、`qml6`のようにsuffix付きのことがある。各Playbookの最初に、userが指定したQt prefix（`QT_PREFIX`）から`export PATH="$QT_PREFIX/bin:$PATH"`を実行し、`QT_PREFIX`が未指定なら`qmake6 -query QT_INSTALL_PREFIX`、`qmake -query QT_INSTALL_PREFIX`、`qtpaths6 --query QT_INSTALL_PREFIX`の順に試して決め、`environment.yaml`に書く。どれも無ければ「Qt toolが無い」として未判定にし、`find / | head -1`のような黙った推測で決めない。
- `qtdiag`と`qml`は無いことがある（meta-qt6では`qttools-tools`、`qtdeclarative-tools`）。無い項目は未判定として記録し、他の項目を続ける。

### target上の道具

targetで実行するstepの前に、次を1回確認して`environment.yaml`に書く。無いものは代替を使い、代替も無ければそのstepを未判定にする。「無い」を「fail」にしない。

- `timeout`の実装: `readlink -f "$(command -v timeout)"`。busyboxなら時間切れのexit codeは124ではなく、PROGがsignalで終わった値（SIGTERMなら143）になる。Playbookの「exit 124」はbusyboxでは143と読み替える。
- `ldd`: oe-coreでは別package。無ければ`LD_TRACE_LOADED_OBJECTS=1 <binary>`を使う。pluginのような`.so`は、hostで`readelf -d`の`NEEDED`を取り、target上で`ls`して確認する。
- shell: Yoctoのcore-imageにはbashが無いことが多い。配列や`[[`を使うscriptはPOSIX shに書き直すか、「bashが要る」と前提条件に書く。
- `scp`: OpenSSH 9.0以降の`scp`はSFTPを使う。targetにsftp-serverが無ければ`scp -O`を使う。
- `WAYLAND_DISPLAY`: Yoctoのwestonは`/run/wayland-0`をsocketにし、`ssh <target> '<command>'`の非login shellではこの変数が設定されない。`ls -l /run/wayland-* $XDG_RUNTIME_DIR/wayland-*`で先に確認し、`export WAYLAND_DISPLAY=/run/wayland-0`してから始める。
- rootfs: read-onlyの製品では`/opt/app`等へ書けない。確認は`/tmp`等のtmpfsで行い、恒久配置はimage更新かupdate機構（swupdate、RAUC）で行う。`mount -o remount,rw`は承認対象。
- `perf sched record`（off-CPUの待ちの記録）はtracefsの権限（多くの環境でroot）が要るので承認対象。`perf record -g`は`perf_event_paranoid`の値によっては一般userで取れる。
- debug tool: gdb、eu-stack、perf、debug symbolがimageに無いときは、`EXTRA_IMAGE_FEATURES += "tools-debug tools-profile dbg-pkgs"`でimageを作り直す（image buildとflashは承認対象）。非Qt tool（kmscube、modetest、eglinfo、evtest、wayland-info）は`IMAGE_INSTALL:append = " kmscube libdrm-tests mesa-demos evtest wayland-utils"`をlayerの管理者に依頼する。
- 証拠の持ち帰り: targetで実行したstepは`$EV`をtarget上に作り、終了時にhostの同名directoryへcopyする。networkが無いboardではUSB storageへ`tar`するか、serial logを`script`で取る。

### plugin loadの判定

- 判定は`scripts/check_plugin_load.sh`で行い、`result=pass`をpass条件にする。規則と実装の正本はこのscriptの冒頭commentで、この節はその要約である。渡す環境変数（`QT_DEBUG_PLUGINS=1`、`QT_LOGGING_DEBUG=1`、`QT_LOGGING_RULES`の3 category）もscriptの冒頭commentのとおりにする。
- platform pluginが使えたかは、Qt 6.4以降は`qt.qpa.plugin`の`Successfully loaded Qt platform plugin "<名前>"`で判定する。`QT_DEBUG_PLUGINS=1`の`loaded library`はdlopenの成功だけを示し、integrationの生成成功は示さないので、pass条件にしない。Qt 5.15〜6.3は`loaded library "<path>"`、Qt 6.4以降は`"<path>" loaded library`と語順が違うので、grepは両方に合わせる。
- failは`even though it was found`（dlopenは成功したが生成に失敗）と、6.8.1以降の`Ignoring QPA plugin due to mismatching Qt versions`で見る（6.8.0はversion checkはあるが文言を出さずに除外する）。
- `QT_DEBUG_PLUGINS`と`QT_LOGGING_RULES`は`qtlogging.ini`（`QT_LOGGING_CONF`、`/etc/xdg/QtProject/qtlogging.ini`等）に上書きされうる。`QT_LOGGING_DEBUG=1`でどのrule fileが読まれたかを記録する。
- `loaded library`のgrepは`unloaded library`にも一致するので、`(^|[^n])loaded library`のように除外する。
- 各Playbookはこの節を参照し、Qt version別の文言の根拠（source位置）は各Playbookの「根拠」節に置く。

### 製品binaryがtarget向けのとき

- `$APP`がcross buildのbinaryで開発PCで起動できない場合は、host向けbuildを別に作る（`build-<playbook名>-host`）か、targetで実行する（承認対象）かを決め、`environment.yaml`に書く。host向けbuildが作れない製品（Yocto SDKでしかbuildできない）では、hardware非依存のlibraryとtestだけをhost buildの対象にし、残りはtargetで行う。
- GUI操作で起きる症状をoffscreenで再現するには、操作をcodeから駆動する（QTestの`mouseClick`/`keyClick`、`QTimer::singleShot`からの`flick()`や`Animation.start()`）。それができない場合は`vnc`で人が操作して回数を減らすか、target機器での手動再現を未判定の条件にする。

## 修正の採否の2段階

- 1段目: 修正前後の差が大きい場合（分布が重ならず、中央値の比が10倍以上（headroom指標は5倍以上）、またはprofilerで支配要因が1/5以下になった場合。経験則による仮置き）は、各10 run（既定。最低5 run）で採用してよい。値とrun数は`measurements.csv`に、判断は`decision-log.md`に書く。
- 2段目: 差が小さい場合だけ、各30 run以上とMann-Whitney U検定（`scripts/compare_runs.py`、α=0.05/k）で判定する。kは、同じbaselineに対して試した変更の数に、同じ変更で採否の根拠にする指標の数を掛けた値である。baselineを取り直したら、kは1から数え直す。改善の採用（`採用可`）には、有意差に加えて、非劣性が「悪化なし」であることと、改善幅（中央値の差）が非劣性margin以上であること（最小効果量）が要る。有意だがmargin未満の改善は`採用不可`とし、変更を残す根拠にしない。
- 非劣性（悪化していないこと）の判定: 有意な悪化が出なかったことを非劣性とはしない（有意差が無いことは、許容を超える悪化が無いことの証明にならない）。測る前に非劣性margin（許容する悪化の幅）を決めて`decision-log.md`に書き、bootstrap（10000回）の片側95%信頼区間で、悪化幅の上限がmargin以内なら「悪化なし」、下限がmarginを超えれば「悪化」、どちらでもなければ「未判定」とする。marginの既定は、baselineの中央値の10%（`--margin 1.10`）と、frame間隔の`run_over15`では1 runあたり1 frame（`--margin-abs 1`）の大きい方（経験則による仮置き。userと合意して`decision-log.md`に書く）。「未判定」のときは、run数を固定値で決めず、`scripts/compare_runs.py`が出す目安（同じばらつきなら必要なrun数）までrunを足すか、点推定がmarginを超えているなら変更を戻す。bootstrapの両側95%信頼区間は効果量（どれだけ変わったか）の報告に使う。移行（Qt 5からQt 6、minor upgrade）の非劣性もこの方法で判定し、margin内の悪化を受容するかは、効果量を添えてuserが決める。
- 例外: build時間のように1 runが長い指標は、各Playbookに書いた基準（run数と比較方法）で判定してよい。
- 採用した変更を残したまま次の変更を測るときは、採用のたびに新しいbaseline（`baseline-2`等）を取り直す。または各変更を独立に元のbaselineへ当て、最後に組み合わせを再測定する。どちらにしたかを`decision-log.md`に書く。
- performanceの採否は、frame間隔が悪化しないこと（非劣性）と、headroom（gui threadの1 frameあたりの時間、render時間、renderer数）が減ることの2本で見る。frame間隔だけで「採用不可」にしない。`scripts/compare_runs.py`の`frame headroom`では、`採用可`がframe間隔（`run_over15`）の改善か、headroom指標のどれかの減少で出るので、この（headroom指標の数＋1）個の検定を1つの族として扱い、α=0.05/(k×(headroom指標の数＋1))を使う。このときの`--k`には試した変更の数だけを渡す（指標の数はscriptが掛ける）。非劣性は採用に必ず要る条件であり、どれか1つが有意ならよい検定ではないので、指標の数では割らず、bootstrapの片側95%上限で判定する。
- 探索的判断と正式判定を分ける。どちらかの群が30 run未満の判定は探索的判断（開発中に変更を残すか戻すかを決める）で、`scripts/compare_runs.py`は`[判定の種類] 探索的`と出す。正式な採用と出荷判定は、両群が30 run以上で非劣性が「悪化なし」になった結果（`[判定の種類] 正式`）だけを根拠にする。

## security案件の扱い

- 次のいずれかに該当する場合はsecurity案件として扱う: untrusted入力（file、network、IPC、外部process、user提供のdata）から到達できるmemory corruption、crash、DoS、権限昇格、情報漏洩、TLSや署名検証の迂回。application自身のcodeからしか到達しないmemory corruption（例: application側のlifetime bug）は通常のbugとして扱う。QUIP 15は「securityに影響しないと判断されたissueは通常のbug reportとして扱う」とし、QUIP 23のcriticalの基準は「dataがtrust boundaryを越える」である（https://code.qt.io/cgit/meta/quips.git/plain/quip-0023-QtSecurity-Header.rst 、2026-10-14参照）。変更するfileの先頭に `Qt-Security score:critical` があるかを判定材料に加える。判断に迷う場合は非公開側に倒す。
- agentが行うのは、再現手順と影響範囲をまとめた非公開の報告文を作るところまでとする。公開のGerrit、bug tracker、forumへ書かない。security@qt-project.orgへの送信や公開可否の判断は、userの組織のsecurity窓口（PSIRT等）があればそこが、無ければuserが行う。
- Qt Projectの規則では、security issueはbugreports.qt.ioではなくsecurity@qt-project.orgへ送る。commercial licenseeはThe Qt CompanyのSupport Centerの「Security Issues」categoryでも報告できる。security@qt-project.orgへの報告には2営業日以内に受領確認が来るとされている（QUIP 15 "Qt Project Security Policy"、https://code.qt.io/cgit/meta/quips.git/plain/quip-0015-Security-Policy.rst 、2026-10-14参照）。
- 報告文はevidence directoryに置き、userへpathを示す。

## upstreamへの投稿に関する規則

- agentが書いた、または書き直したcodeをQt ProjectのGerritへ出すときは、commit messageに `Assisted-by: <tool名> [model名]` footerを付ける。AIをauthor、`Co-authored-by`、file headerのcopyright holderに入れない。根拠はCommit Policy「Do not commit anything you do not understand」と、QUIP 26草案「Use of AI Tools in Qt Contributions」（https://codereview.qt-project.org/c/meta/quips/+/742364 、未merge、2026-10-14参照）。草案が変われば追従する。
- 投稿者（user）が各hunkの意図を自分の言葉で説明できることを、投稿の承認条件にする。説明は`decision-log.md`に書く。
- 投稿後の責任は投稿者にある。reviewerの追加、EWS/Sanity botへの対応、review commentへの返答とpatchsetの更新、+2後のstaging、bug reportの「Need More Info」への「Provide Missing Info」での返答を、agentではなくuserが行う前提で成果物に書く。
- 同じuserのopenなGerrit changeが3件を超えるか、同じcomponentへのopenなbug reportが3件を超えている間は、新しい投稿を作らない（Qt Projectの規則ではなく、このPlaybook集の独自の上限）。1つのchangeの差分は1つの論理的変更に限り、大きい場合は分割案を先に作る。
- 顧客への納品物と製品code: agentが作成または変更した成果物は、`decision-log.md`にその旨と範囲（file、commit、変更の種類）を記録する。製品repositoryへの変更は、変更単位（commit trailerかPR template）に、agent製品・model・version、evidenceのpath、reviewerの役割を書く（trailerの名前は組織が決める。例: `Assisted-by:`、`AI-Evidence:`）。commitする人は各hunkの意図を自分の言葉で説明でき、その記録を`decision-log.md`に残す。reviewのchecklistは、依頼範囲外の変更が無いこと、外部codeを参照したかの申告、testの追加、を含む。顧客への開示は、契約（AI利用の制限や開示義務の条項の有無を作業前に確認する）と組織の方針に従って人が決める。
- security案件については、agentは再現手順と「再現で確認した事実」と「agentの推定」を分けた報告文を作るまでとし、影響評価をAIが作成したことを報告文に明記する。送信と公開可否の判断は、組織のsecurity窓口（無ければuser）が行う（「security案件の扱い」）。

