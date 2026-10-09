# Qt性能測定の共通harnessを作る

## 目的
frame間隔とheadroom（GUI threadとrender threadの余裕）を同じ計装で測り、修正の採否を`COMMON-QT.md`の「修正の採否の2段階」の規則で決めるための、計装、`measure.sh`、`compare.py`、環境の固定、採否の規則を1か所にまとめる。performance系の6本、`graphics/opengl-to-vulkan-assessment.md`、`graphics/qt-quick-3d-investigation.md`、`design/figma-to-qml.md`、`design/hmi-concept-prototype.md`はこのPlaybookの手順を参照し、各Playbookには固有の差分だけを書く。

## 前提条件
- 測定用の計装（実行手順1）と、操作をcodeから駆動して操作後に自分で終了する測定用option（例: `--perf-run`）をapplicationへ追加できる。追加できない場合は呼び出し元Playbookの段階logだけで分類し、採否を「未判定」とする。
- 計装の`clock_gettime(CLOCK_THREAD_CPUTIME_ID)`はPOSIXの関数で、Linuxのtargetで使える。使えないplatformではheadroomを`QSG_RENDER_TIMING`の段階時間（実行手順2の補助指標）で代替し、整数msの分解能であることを報告に書く。
- 開発PCでの起動は`COMMON.md`の規則に従う。offscreenとvncはsoftware adaptationで描くので、採否に使う測定はtargetで行い、開発PCでは計装とscriptの動作確認だけを行う。
- hostで`python3`を使え、このPlaybook集のpathを`PLAYBOOKS`に設定できる（実行手順3で`scripts/compare_runs.py`をcopyする）。
- CPU governorの変更とbackground processの停止はuserの承認を得てから行う。
- 所要時間: 1条件 ≈ (起動 + `op_begin`前の待ち + 操作 + 終了) × run数。run数は1段目がwarm-up 3 + 10、2段目が30以上である。開発PCのoffscreenで起動0.5秒、待ち0.5秒、操作3.2秒のappは13 runで約50秒だった。targetで起動5秒、操作10秒なら1段目で1条件約3.5分、2段目で約9分になる。見積もりを`decision-log.md`に書き、1時間を超えるなら`COMMON.md`の停止条件に従って承認を得る。

## 入力
- 呼び出し元Playbookの名前（`PLAYBOOK_NAME`）と、対象binaryの絶対path（`APP`）。
- 測る操作（`perfTargetAnimation`を付けた連続animation、または`perfTargetList`のscroll）と、操作時間`opMs`。
- `performance/performance-investigation.md`の実行手順0で書いた仮説と、仮説に関係する指標。

## 実行手順
1. 計装を入れる。次のcodeを`main.cpp`等に測定用optionの下で置く。clockはframe間隔と操作時間が`QElapsedTimer`（Linuxでは`CLOCK_MONOTONIC`）、headroomがthread CPU時間（`CLOCK_THREAD_CPUTIME_ID`）である。
   ```cpp
   // 測定用。production buildでは無効にする。
   // include: <QQuickWindow> <QElapsedTimer> <QScreen> <QThread> <QTimer> <atomic> <cstdio> <ctime>
   static qint64 perfThreadCpuNs()          // 呼んだthread自身のCPU時間（POSIX、CLOCK_THREAD_CPUTIME_ID）
   {
       timespec ts;
       clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
       return qint64(ts.tv_sec) * 1000000000 + ts.tv_nsec;
   }
   static QElapsedTimer perfFrameClock;
   static std::atomic_bool perfAnimActive{false};
   static std::atomic_bool perfInOp{false};
   static std::atomic_int perfOpFrames{0};
   static std::atomic<qint64> perfRenderCpuNs{-1};   // frameSwappedを出すthread（threaded loopではrender thread）の最新CPU時間
   static Qt::HANDLE perfGuiThread = nullptr;
   static qint64 perfGuiCpu0 = 0, perfRenderCpu0 = -1;
   static QElapsedTimer perfOpClock;

   static void perfInstall(QQuickWindow *window)
   {
       perfGuiThread = QThread::currentThreadId();
       QObject *anim = window->findChild<QObject *>(QStringLiteral("perfTargetAnimation"));
       QObject::connect(window, &QQuickWindow::afterAnimating, window, [anim] {
           perfAnimActive = anim && anim->property("running").toBool();
       });
       QObject::connect(window, &QQuickWindow::frameSwapped, window, [window] {
           if (QThread::currentThreadId() != perfGuiThread)
               perfRenderCpuNs = perfThreadCpuNs();
           if (perfInOp)
               ++perfOpFrames;
           if (!perfFrameClock.isValid()) {
               perfFrameClock.start();
               fprintf(stderr, "READY\nrefresh_hz %.3f\n", window->screen() ? window->screen()->refreshRate() : 0.0);
               return;
           }
           static bool wasActive = false;       // frameSwappedを出すthreadだけが触る
           const qint64 ns = perfFrameClock.nsecsElapsed();
           perfFrameClock.start();
           const bool active = perfAnimActive;
           if (active && wasActive)             // animation開始frameの間隔（前のidle時間を含む）は出さない
               fprintf(stderr, "frame_interval_ns %lld\n", (long long)ns);
           wasActive = active;
       }, Qt::DirectConnection);
   }
   static void perfOpBegin(int waitMs)          // GUI threadから呼ぶ。waitMsはREADY後に待った時間
   {
       perfOpFrames = 0;
       perfGuiCpu0 = perfThreadCpuNs();
       perfRenderCpu0 = perfRenderCpuNs;
       perfOpClock.start();
       perfInOp = true;
       fprintf(stderr, "op_begin\nop_wait_ms %d\n", waitMs);
   }
   static void perfOpEnd()                      // GUI threadから呼ぶ
   {
       perfInOp = false;
       const qint64 gui = perfThreadCpuNs() - perfGuiCpu0;
       const qint64 r1 = perfRenderCpuNs;
       const qint64 render = (perfRenderCpu0 >= 0 && r1 >= 0) ? r1 - perfRenderCpu0 : -1;   // -1: render threadが無い（basic、software）
       fprintf(stderr, "headroom op_ns %lld gui_cpu_ns %lld render_cpu_ns %lld frames %d\nop_end\n",
               (long long)perfOpClock.nsecsElapsed(), (long long)gui, (long long)render, int(perfOpFrames));
   }
   ```
   `perfInstall(window)`はwindowの生成直後に1回呼ぶ。`frameSwapped`はthreaded render loopではrender threadからemitされるので`Qt::DirectConnection`で受け、queueの遅れを含めない。`afterAnimating`はGUI threadで毎frame emitされるので、animationの実行中かは、QML側のAnimationに`objectName: "perfTargetAnimation"`を付け、その`running`で判定する。操作は次のようにcodeから駆動する（`COMMON-QT.md`の「製品binaryがtarget向けのとき」）。
   ```cpp
   const int waitMs = 500, opMs = 3200;   // 条件間で固定する
   QObject *anim = window->findChild<QObject *>(QStringLiteral("perfTargetAnimation"));
   QTimer::singleShot(waitMs, [anim, waitMs] { perfOpBegin(waitMs); QMetaObject::invokeMethod(anim, "start"); });          // Animation.start()
   // scrollの場合: QObject *list = window->findChild<QObject *>(QStringLiteral("perfTargetList"));
   //   QMetaObject::invokeMethod(list, "flick", Q_ARG(qreal, 0), Q_ARG(qreal, -4000));
   QTimer::singleShot(waitMs + opMs, [] { perfOpEnd(); QCoreApplication::quit(); });
   ```
   `positionViewAtIndex(int, int)`は即時の位置合わせでanimationにならないので、`frame_time`には使わない。`perfTargetAnimation`が見つからない（`anim`がnull）と`frame_interval_ns`が出ず、`measure.sh`はsample 0件で未判定を返す。連続animationだけを`op_begin`〜`op_end`で囲める操作なら`perfAnimActive`の条件を外してよく、外したことを`decision-log.md`に書く。
   `perfOpEnd()`はGUI threadで呼ばれ、render threadで進行中のframeの完了を待たないので、`render_cpu_ns`は`op_begin`〜`op_end`の間に`frameSwapped`まで到達したframeの累積CPU時間であり、最後のframeの一部を含まないことがある。`opMs`を条件間で固定して同じ誤差にし、frame単位の値としては使わない。`frameSwapped`がGUI threadから来た場合（basic、software）は`render_cpu_ns`が-1になり、計装の前提が崩れたことが分かる。
   環境の安定性を測る軽い基準画面（実行手順4）のために、測定用option`--perf-reference`で、矩形1つを`perfTargetAnimation`で動かすだけのQMLを製品画面の代わりにloadする。
   ```cpp
   if (app.arguments().contains("--perf-reference"))
       engine.loadData("import QtQuick\nWindow { width: 800; height: 480; visible: true\n"
                       "  Rectangle { id: r; width: 100; height: 100; color: \"red\"\n"
                       "    NumberAnimation on x { objectName: \"perfTargetAnimation\"; running: false; from: 0; to: 700; duration: 3000 } } }");
   else
       engine.loadFromModule("<URI>", "Main");   // 製品のload（Qt 5.15は engine.load(QUrl("qrc:/main.qml"))、import文は"import QtQuick 2.15\nimport QtQuick.Window 2.15"）
   ```
   warm-upの方針: 1 run = 1 processなので、各runの最初の操作にはshader compile、glyph cache、pipeline cacheの初回costが毎回入る。userが体験するのは起動後の初回の操作なので、既定は初回costを含めて測る（cold）。2回目以降の操作を見たい場合は同じ操作を1回行ってから`perfOpBegin`を呼び（warm）、どちらで測ったかを`condition`名と`decision-log.md`に書く。baselineとafterで方針を変えない。
2. `measure.sh`を置く。1回の呼び出しで1 runを測り、`measurements.csv`（`COMMON.md`の7列）へ書く。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/${PLAYBOOK_NAME:?}"; mkdir -p "$EV"
   cat > "$EV/measure.sh" <<'SH'
   #!/bin/bash
   # 使い方: measure.sh <metric> <run> <condition>   例: measure.sh frame_time 1 baseline
   # 1 run = appを1回起動し、op_begin〜op_endの操作を1回行って終了するまで
   set -o pipefail
   EV="${EVIDENCE_ROOT:?}/${PLAYBOOK_NAME:-performance-investigation}"; mkdir -p "$EV/raw"
   metric=$1; run=$2; cond=$3; log="$EV/raw/$metric-$cond-$run.log"; vals="$EV/raw/$metric-$cond-$run.vals"
   timeout 120s "${APP:?}" --perf-run ${PERF_ARGS:-} 2> "$log"; rc=$?   # PERF_ARGSは測定用の追加option（空白区切り）
   echo "$metric,$cond,$run,exit=$rc" >> "$EV/run-exit.txt"
   grep -q '^READY' "$log" || { echo "run $run: READYなし（起動未確認）" >&2; exit 2; }
   grep -q '^op_end' "$log" || { echo "run $run: op_endなし（操作未完了、rc=$rc）" >&2; exit 3; }
   # op_endの後の異常終了（timeout=124、signal=128+番号、その他の非0）。既定ではrunを捨てる
   if [ "$rc" -ne 0 ] && [ "${ALLOW_ABNORMAL_EXIT:-0}" != 1 ]; then
     case $rc in 124) why=timeout;; 12[89]|1[3-9][0-9]|2[0-9][0-9]) why="signal $((rc-128))";; *) why="exit code";; esac
     echo "run $run: 異常終了（rc=$rc、$why）。測定値として使わない。終了処理だけの既知のcrashなら、影響が無いことを確かめて ALLOW_ABNORMAL_EXIT=1" >&2; exit 6
   fi
   awk '/^op_begin/{on=1;next} /^op_end/{on=0;next} on && $1=="frame_interval_ns"{printf "%.3f\n", $2/1e6}' "$log" > "$vals"
   [ -s "$vals" ] || { echo "run $run: sample 0件（未判定）" >&2; exit 4; }
   hz=$(awk '$1=="refresh_hz"{print $2; exit}' "$log"); wait_ms=$(awk '$1=="op_wait_ms"{print $2; exit}' "$log"); first=$(head -1 "$vals")
   # 初回sample: op_begin前の待ち時間の半分を超える値は、idle時間が混ざった計装の誤り。runを捨てる
   if awk -v f="$first" -v w="${wait_ms:-0}" 'BEGIN{exit !(w+0 > 0 && f+0 > w/2)}'; then
     echo "$metric,$cond,$run,first_ms=$first,wait_ms=$wait_ms,計装の誤り" >> "$EV/first-sample.txt"
     echo "run $run: 初回sample ${first} ms > op_wait_ms/2（計装の誤り）" >&2; exit 5
   fi
   echo "$metric,$cond,$run,first_ms=$first,wait_ms=${wait_ms:-NA}" >> "$EV/first-sample.txt"
   ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
   awk -v m="$metric" -v r="$run" -v c="$cond" -v ts="$ts" '{printf "%s,ms,%s,%s,%s,raw,%s\n", m, r, $1, c, ts}' "$vals" >> "$EV/measurements.csv"
   p95=$(sort -n "$vals" | awk '{a[NR]=$1} END{print a[int((NR*95+99)/100)]}')
   echo "$metric,ms,$run,$p95,$cond,run_p95,$ts" >> "$EV/measurements.csv"
   echo "$metric,ms,$run,$first,$cond,run_first,$ts" >> "$EV/measurements.csv"
   if awk -v h="$hz" 'BEGIN{exit !(h+0 > 0)}'; then
     over=$(awk -v lim="$(awk -v h="$hz" 'BEGIN{printf "%.3f", 1.5*1000/h}')" '$1+0 > lim+0 {n++} END{print n+0}' "$vals")
     echo "$metric,count,$run,$over,$cond,run_over15,$ts" >> "$EV/measurements.csv"
     # headroom: op中のthread CPU時間を、refresh間隔1つあたりに換算する（frame数が変わっても比べられる）
     awk -v h="$hz" -v r="$run" -v c="$cond" -v ts="$ts" '$1=="headroom" {
         for (i = 2; i < NF; i += 2) v[$i] = $(i+1)
         periods = v["op_ns"] / (1e9 / h); if (periods <= 0) exit
         printf "gui_frame_ms,ms,%s,%.4f,%s,run_mean,%s\n", r, v["gui_cpu_ns"] / 1e6 / periods, c, ts
         if (v["render_cpu_ns"] >= 0) printf "render_frame_ms,ms,%s,%.4f,%s,run_mean,%s\n", r, v["render_cpu_ns"] / 1e6 / periods, c, ts
       }' "$log" >> "$EV/measurements.csv"
     grep -q '^headroom ' "$log" || echo "run $run: headroom行なし（headroomは未判定）" >&2
   else
     echo "run $run: refresh_hz不明（run_over15とheadroomは未判定）" >&2
   fi
   # 補助: QSG_RENDER_TIMING=1で測った場合の段階時間（op中のframeの平均、整数ms）
   awk -v r="$run" -v c="$cond" -v ts="$ts" '/^op_begin/{on=1;next} /^op_end/{on=0;next}
       on && /Frame prepared/ && match($0, /polish=[0-9]+/) {p=substr($0,RSTART+7,RLENGTH-7); match($0, /animations=[0-9]+/); g+=p+substr($0,RSTART+11,RLENGTH-11); ng++}
       on && /frame rendered in/ && match($0, / render=[0-9]+/) {rs+=substr($0,RSTART+8,RLENGTH-8); nr++}
       END{if (ng) printf "qsg_gui_ms,ms,%s,%.4f,%s,run_mean,%s\n", r, g/ng, c, ts; if (nr) printf "qsg_render_ms,ms,%s,%.4f,%s,run_mean,%s\n", r, rs/nr, c, ts}' "$log" >> "$EV/measurements.csv"
   # 補助: QSG_RENDERER_DEBUG=renderで測った場合の、window本体のrenderer 1 frameあたりのrenderer.render()の数
   awk -v r="$run" -v c="$cond" -v ts="$ts" '/^op_begin/{on=1;next} /^op_end/{on=0;next}
       on && /Renderer::render\(\) QSGAbstractRenderer\(/ {match($0, /0x[0-9a-f]+/); a=substr($0,RSTART,RLENGTH); n[a]++; calls++; last=a}
       END{if (calls && n[last]) printf "renderers_per_frame,count,%s,%.4f,%s,run_mean,%s\n", r, calls/n[last], c, ts}' "$log" >> "$EV/measurements.csv"
   exit 0
   SH
   chmod +x "$EV/measure.sh"
   [ -f "$EV/measurements.csv" ] || echo 'metric,unit,run,value,condition,stat,timestamp' > "$EV/measurements.csv"
   ```
   `measure.sh`が書く行は次のとおり。`PERF_ARGS`は測定用の追加option（`--perf-reference`等）で、`APP`をwrapper scriptにせずに渡せる。

   | metric | stat | 内容 | 用途 |
   |---|---|---|---|
   | `frame_time` | `raw` | 対象animationの実行中に出た`frameSwapped`間隔（ms） | 分布の要約 |
   | `frame_time` | `run_over15` | 1.5×refresh間隔を超えたframeの数 | frame間隔の一次指標 |
   | `frame_time` | `run_p95` | そのrunのframe間隔のp95（nearest-rank。小さい順で⌈0.95×sample数⌉番目の値。`compare.py`の`--boot-stat p95`と同じ定義） | 補助。基準画面ではCVの算出 |
   | `frame_time` | `run_first` | 最初のsample（ms） | 初回frameのjankの数え上げ |
   | `gui_frame_ms` | `run_mean` | 操作中のGUI threadのCPU時間 ÷ 操作時間中のrefresh間隔の数 | headroomの一次指標 |
   | `render_frame_ms` | `run_mean` | `frameSwapped`を出すthread（threaded loopのrender thread）のCPU時間 ÷ 同上。basic loopとsoftware adaptationでは出ない | headroomの一次指標 |
   | `qsg_gui_ms` | `run_mean` | `QSG_RENDER_TIMING=1`で測ったrunの`Frame prepared`行の`polish=`+`animations=`の平均 | headroomの補助 |
   | `qsg_render_ms` | `run_mean` | 同じrunのrender thread側の`render=`の平均 | headroomの補助 |
   | `renderers_per_frame` | `run_mean` | `QSG_RENDERER_DEBUG=render`で測ったrunの、window本体のrenderer 1回あたりの`Renderer::render()`の数（offscreen passを含むrendererの数） | headroomの補助 |

   headroomはrefresh間隔1つあたりのCPU時間に換算するので、修正でframe数が変わっても比べられる。値がrefresh間隔（60 Hzで16.7 ms）に近いほど余裕が無い。CPU時間はvsyncやsyncの待ちを含まないので、frame間隔がvsync、compositor、表示経路で頭打ちになっていても、修正による負荷の減少が残る。`gui_frame_ms`は`Timer`から起きるbindingの再評価のように`polishAndSync`の外で走る処理も含む。`QSG_RENDER_TIMING`の`animations=`は`QSGThreadedRenderLoop::polishAndSync()`の中のanimation driverの`advance()`だけを測るので、これを含まない。driverがswapの中でbusy waitする場合は`render_frame_ms`にその時間が入るので、`QSG_NO_VSYNC=1`のrunと比べて確かめる。`qsg_*`と`renderers_per_frame`はlog出力のcostでframe間隔が変わるので、`condition=qsg-baseline`、`rdebug-baseline`のように別の条件名で測り、frame間隔の比較には使わない。
   各runの最初のsampleは次のように扱う。`op_begin`の直前の待ち時間（`op_wait_ms`）の半分を超える値は、animation開始前のidle時間が混ざった計装の誤りであり、`measure.sh`がexit 5でrunを捨て、`first-sample.txt`に「計装の誤り」と書く。計装の`wasActive`の条件が入っているかを確かめ、直してから測り直す。1.5×refresh間隔を超えるが待ち時間の半分以下の値は、animation開始直後の実際に重いframe（delegateの一斉生成等。初回frameのjank）なので、sampleに残し、`run_first`として記録する。超えたrunの数を報告に書く。
   `measure.sh`がexit 2〜6を返したrunは欠測として`run-failures.txt`に残し、必要なrun数に足りるまで追加する。各runのframe間隔はstderrの行順で`op_begin`〜`op_end`に入ったものを使い、GUI threadとrender threadの出力順が前後しうることを`decision-log.md`に書く。`READY`と`op_end`があっても、appが0以外で終わったrun（`run-exit.txt`のexit 124はtimeout、139等の128以上はsignal、その他は異常終了）は、`measure.sh`がexit 6で捨てる。測定区間の後のcrashでも、区間中の処理が壊れていた可能性を除外できないからである。終了処理だけが落ちる既知の不具合を持つappで、その不具合が測定区間に影響しないことを別に確かめた場合に限り、`ALLOW_ABNORMAL_EXIT=1`を付けて測定値として使い、crashの内容、確かめた方法、該当runを`decision-log.md`に書く。baselineとafterで設定を変えない。
3. `compare.py`を置く。このPlaybook集の`scripts/compare_runs.py`をcopyして使う。
   ```bash
   EV="${EVIDENCE_ROOT:?}/${PLAYBOOK_NAME:?}"
   cp "${PLAYBOOKS:?}/scripts/compare_runs.py" "$EV/compare.py"
   python3 -I "$EV/compare.py" --help | head -3
   ```
   使い方は2つある。値が小さいほど良い指標（時間、数、memory）を前提とする。
   - 単一指標: `python3 -I "$EV/compare.py" "$EV/measurements.csv" <metric> <stat> <base> <after> --k <K> [--stage1]`。改善は各30 run以上ならMann-Whitney U検定（α=0.05/K）で検出し、`--stage1`を付けると、各5〜29 run（1段目の既定は10 run）では分布が重ならず中央値の比が閾値（headroom指標は5、その他は10）以上のときだけ`採用可`を出す。悪化は`[非劣性]`の行で、margin（`--margin 1.10`、`--margin-abs`。既定はbaselineの中央値の10%）とbootstrapの片側95%信頼区間で判定する。最後の行は`採用可`（改善が有意で、`[非劣性]`が悪化なし、`[最小効果量]`の行の改善幅がmargin以上。3つとも要る）、`採用不可`（改善が有意でないか改善幅がmargin未満で、悪化はmargin内）、`悪化`（下限がmarginを超える）、`未判定`（非劣性が未確立。`[非劣性]`の行の目安までrunを足す）である。
   - frame間隔とheadroom: `python3 -I "$EV/compare.py" "$EV/measurements.csv" frame headroom <base> <after> --k <K>`。`frame_time`の`run_over15`の非劣性（margin: `--margin-abs`の既定1 frame/runと`--margin`の既定10%の大きい方。bootstrapの片側95%上限がmargin以内で`悪化なし`）と、headroom指標（`gui_frame_ms`、`render_frame_ms`、`qsg_gui_ms`、`qsg_render_ms`、`renderers_per_frame`のうち両条件にあるもの）の減少を1行ずつ出し、`[判定の種類]`（探索的か正式か）を挟んで、最後の行に判定（`採用可`/`採用不可`/`悪化`/`要判断`/`未判定`）を出す。
   Kは「同じbaselineに対して試した変更の数 × 同じ変更で採否の根拠にする指標の数」である。`frame headroom`では試した変更の数だけを渡す。scriptが、`run_over15`の改善と各headroom指標の減少を1つの族として、α=0.05/(K×(headroom指標の数＋1))を使う（`COMMON-QT.md`の「修正の採否の2段階」）。bootstrapの両側95%信頼区間は改善幅の報告に使い、片側95%上限は非劣性の判定に使う。marginは測る前にuserと合意して`decision-log.md`に書く（既定は経験則による仮置き）。
4. 測定環境を固定し、軽い基準画面で安定性を判定する。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/${PLAYBOOK_NAME:?}"; mkdir -p "$EV"
   cat /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor | sort | uniq -c | tee "$EV/governor.txt"
   for z in /sys/class/thermal/thermal_zone*; do echo "$(cat $z/type) $(cat $z/temp)"; done | tee "$EV/thermal.txt"
   uptime; nproc
   export APP PLAYBOOK_NAME
   for i in 1 2 3; do PERF_ARGS=--perf-reference "$EV/measure.sh" frame_time "$i" warmup-reference; done
   for i in $(seq 1 10); do PERF_ARGS=--perf-reference "$EV/measure.sh" frame_time "$i" reference || echo "reference run $i rc=$?" >> "$EV/run-failures.txt"; done
   awk -F, '$1=="frame_time" && $5=="reference" && $6=="run_p95"{n++; s+=$4; ss+=$4*$4} END{if (n<5) {print "reference n=" n " 未判定"; exit} m=s/n; printf "reference run_p95 n=%d mean=%.3f cv=%.3f\n", n, m, sqrt(ss/n-m*m)/m}' "$EV/measurements.csv" | tee "$EV/reference-cv.txt"
   ```
   governorが`performance`でない場合、固定するかをuserへ確認し、固定する場合は承認を得てから`echo performance | sudo tee /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor`を実行する（root権限）。固定しない場合はその旨を記録し、測定前後でgovernorが変わっていないことを確かめる。`uptime`のload averageが`nproc`の0.5倍を超えるなら、background loadの原因processを記録する。baselineと改善後の測定でthermal zoneの温度差が5°C以内であることを確かめる。
   環境の安定性は基準画面の`run_p95`のCV（標準偏差/平均）で判定し、0.1以下なら安定とする。超える場合は環境（governor、thermal、background load）を見直して測り直す。load averageの0.5倍、温度差5°C、CV 0.1は経験則による仮置きであり、userと合意して`decision-log.md`に書く。問題の画面のCVは、jank（GC、delegate生成、decode）が間欠的に起きるので大きくて当然であり、環境の判定に使わず、症状の性質として報告に書く。開発PCでの計装の動作確認での観察では、基準画面のCVはoffscreenで0.003、vncglで0.032だった。採否に使う測定はtargetで行う。
5. baselineを測る。run数は`COMMON.md`の2段階に従い、1段目として各10 runを取る。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/${PLAYBOOK_NAME:?}"; export APP PLAYBOOK_NAME
   for i in 1 2 3; do "$EV/measure.sh" frame_time "$i" warmup; done
   for i in $(seq 1 10); do "$EV/measure.sh" frame_time "$i" baseline || echo "baseline run $i rc=$?" >> "$EV/run-failures.txt"; done
   # 2段目が要る場合（compare.pyが「差が小さい」で未判定を出した場合）は、同じ条件名で11〜30を追加する
   # for i in $(seq 11 30); do "$EV/measure.sh" frame_time "$i" baseline || echo "baseline run $i rc=$?" >> "$EV/run-failures.txt"; done
   awk -F, '$1=="frame_time" && $5=="baseline" && $6=="run_p95"{print $4}' "$EV/measurements.csv" | sort -n \
     | awk '{a[NR]=$1; s+=$1; ss+=$1*$1} END{if (!NR) {print "n=0 未判定"; exit} m=s/NR; printf "run_p95 n=%d p50=%s p95=%s max=%s cv=%.3f\n", NR, a[int(NR*0.50+0.5)], a[int(NR*0.95+0.5)], a[NR], sqrt(ss/NR-m*m)/m}' | tee "$EV/baseline-summary.txt"
   awk -F, '$1=="frame_time" && $5=="baseline" && $6=="run_over15"{n++; s+=$4; if ($4>0) k++} END{printf "run_over15 n=%d 合計=%d 1件以上のrun=%d\n", n, s, k}' "$EV/measurements.csv" | tee -a "$EV/baseline-summary.txt"
   for m in gui_frame_ms render_frame_ms; do awk -F, -v m="$m" '$1==m && $5=="baseline"{print $4}' "$EV/measurements.csv" | sort -n | awk -v m="$m" '{a[NR]=$1} END{if (NR) printf "%s n=%d p50=%s max=%s\n", m, NR, a[int(NR*0.5+0.5)], a[NR]; else print m " n=0（basic loop、software、または計装なし）"}'; done | tee -a "$EV/baseline-summary.txt"
   HZ=$(awk '$1=="refresh_hz"{print $2; exit}' "$EV"/raw/frame_time-baseline-1.log)
   awk -F, -v h="${HZ:-0}" '$1=="frame_time" && $5=="baseline" && $6=="run_first"{n++; if (h>0 && $4>1.5*1000/h) j++} END{printf "初回frameのjank: %d/%d run\n", j, n}' "$EV/measurements.csv" | tee -a "$EV/baseline-summary.txt"
   ```
   百分位の式`a[int(NR*q+0.5)]`は、p95ではn≤10、p99ではn≤50でmaxと同じ値を返すので、p99を判断に使う場合は51 run以上、または1 run内のsample数51以上の値に限る。`baseline-summary.txt`の値を`run=all`の行（`stat=p50|p95|max`）として`measurements.csv`へ、同じ値を`decision-log.md`へ書く。
6. 変更を1つずつ当てる。変更ごとにwarm-up 3 runを`condition=warmup`で捨て、baselineと同じrun数を`condition=after-<変更名>`で追記する。変更の効果の帰属は次の規則で決める。
   - 既定は、採用した変更を残し、採用のたびにその状態を新しいbaseline（`baseline-2`、`baseline-3`）として測り直す。次の変更は直前のbaselineと比べ、Kは新しいbaselineごとに1から数え直す。採用した変更の`after-<変更名>`のrunを測り直さずに`baseline-2`として使ってよいのは、同じsession（再起動、governorの変更なし）で、実行手順4の基準画面のCVを測り直して0.1以下の場合に限る。
   - 変更どうしが同じ箇所に効き、順序で効果が変わる場合（例: delegateの軽量化と`reuseItems`）は、各変更を元のbaselineへ独立に当てて比べ、最後に採用した変更の組み合わせを測る方法を使ってよい。どちらにしたかを`decision-log.md`に書く。
   - どちらの方法でも、最後に採用した変更をすべて当てた状態（`condition=final`）を元の`baseline`と各30 run以上で測り、frame間隔が悪化していないことと、顧客向け要約の数値（落ちたframeの数、headroom）をこの比較から取る。
7. 採否を判定する。frame間隔の指標では、frame間隔の非劣性とheadroomの減少の2本で決める。
   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/${PLAYBOOK_NAME:?}"; K=1   # 同じbaselineに対して試した変更の数
   python3 -I "$EV/compare.py" "$EV/measurements.csv" frame headroom baseline after-<変更名> --k "$K" | tee -a "$EV/compare.txt"
   ```
   最後の行の読み方は次のとおり。
   - `採用可`: frame間隔が悪化しておらず、frame間隔が改善したか、headroom指標のどれかが減った（改善と減少は、有意でかつ改善幅がmargin以上のもの）。変更を残す。
   - `悪化`: frame間隔が悪化した、またはheadroom指標が増えて減ったものが無い。変更を戻し、出力を`decision-log.md`に書く。
   - `要判断`: headroom指標の一方が減り、他方が増えた（例: GUI threadの処理をrender threadへ移した）。両方の行を`decision-log.md`に書いてuserに判断を求める。
   - `未判定`: run数が各5未満、frame間隔の非劣性が未確立（`[frame非劣性]`の行に、同じばらつきなら必要なrun数の目安が出る。点推定がmarginを超えていればrunを足しても非劣性にならないので変更を戻す）、または差が小さく1段目では決まらない。目安のrun数（最低でも各30 run）まで追加して判定し直す。
   - `採用不可`: 各30 run以上でも、frame間隔もheadroomも有意に動かない。変更を戻す。
   frame間隔だけで`採用不可`にしない。frame間隔が頭打ち（vsync、compositor、表示経路。開発PCのvncglでの頭打ちは計装の動作確認での観察）でも、headroomが減った変更は採用する。frame間隔の非劣性は、有意な悪化が無いことではなく、`run_over15`の差のbootstrap片側95%上限がmargin以内であることで示す（`COMMON-QT.md`の「修正の採否の2段階」）。30 run未満の判定は`[判定の種類] 探索的`で、開発中に変更を残すか戻すかを決めるためのものである。正式な採用は、実行手順6の`final`と`baseline`の30 runの比較（`[判定の種類] 正式`）で確かめ直す。frame間隔以外の指標（起動時間、入力遅延、memory、freeze時間）は単一指標の使い方で、1段目は`--stage1`を付けて判定する。
8. 採用する前に副作用を確かめ、`decision-log.md`に書く。
   - memory: `performance/memory-performance.md`の実行手順2で`pss`の`run_peak`を変更前後で測り、`compare.py`が`悪化`を出さない。`cacheBuffer`の拡大、imageの事前load、`reuseItems`のpoolはpeakを増やしうる。
   - 見た目: 変更した画面のscreenshotを`testing/ai-visual-regression-tests.md`の手順で変更前後に取り、差分の領域を記録する。`reuseItems`では、前のdelegateの状態（model以外のproperty、animation）が残っていないかをscreenshotで見る。
   - designerの承認: layer、effect、影、antialiasing、`sourceSize`のように見た目が変わる変更は、変更前後のscreenshotをdesignerに見せ、承認者、日付、対象画面を`decision-log.md`に書く。承認が無い変更は採用しない。

## 判定基準
- pass: 実行手順4の`reference-cv.txt`のCVが0.1以下で、baselineと各変更後の`frame_time`と`gui_frame_ms`（threaded loopでは`render_frame_ms`も）が`measurements.csv`にwarm-upを除いて1段目は各5 run以上（既定10）、2段目は各30 run以上あり、`first-sample.txt`に「計装の誤り」の行が無いか、その行のrunが捨てられて追加されており、採用した変更に`compare.txt`の`採用可`の行と実行手順8の3点の記録があり、`final`と`baseline`の30 runの比較が`[判定の種類] 正式`で`[frame非劣性]`が`悪化なし`か`改善`である。
- fail: 問題の画面のCVで環境の安定性を判定した、frame間隔だけで採否を決めた、baselineを取り直さずに複数の変更の効果を最初のbaselineとの比較で帰属させた、または見た目が変わる変更をdesignerの承認なしに採用した。
- 未判定: 計装を入れられない、`refresh_hz`が0で`run_over15`とheadroomを計算できない（displayの仕様値をuserに確認して`decision-log.md`に書けば判定できる）、`measure.sh`がsample 0件を返す、または基準画面のCVが0.1を超えたまま下がらない。
- 人が確認する3点:
  - `compare.txt`: 採用した変更の最後の行が`採用可`で、`[frame非劣性]`の行が`悪化なし`か`改善`、`[headroom]`の行のどれかが`減少`、`k=`が`decision-log.md`の試行数と一致する。
  - （PMが確認できる点）要約1行目の数値（落ちたframe等）が`compare.txt`の`final`と`baseline`の値と同じで、測定回数（1段目は各5 run以上、2段目は各30 run以上）が書かれているか。
  - `decision-log.md`の採用の記録: 変更ごとに比べたbaselineの名前（`baseline`、`baseline-2`）、`run_peak`の比較、screenshotのpath、見た目が変わる変更のdesignerの承認行がある。

## 証拠
- `<evidence-root>/<呼び出し元のPlaybook名>/`に保存する。
- `environment.yaml`（必須）: Qt version、QPA、backend、render loop、refresh rate、governor、thermal、load average、warm-upの方針（cold/warm）。
- `measurements.csv`（必須）: 実行手順2の表の行。`condition`列でwarmup、reference、baseline、baseline-N、after-*、finalを区別する。
- `evidence.md`（必須）: `measure.sh`、`compare.py`、`raw/`、`run-exit.txt`、`run-failures.txt`、`first-sample.txt`、`reference-cv.txt`、`baseline-summary.txt`、`compare.txt`へのpath。
- `decision-log.md`（必須）: 経験則の閾値の合意、帰属の方法、Kの値、各変更の`compare.txt`の行、副作用の3点、designerの承認。

### 根拠（source位置）
- 検証状況: scenario実行済み（2026-10-14、Qt 6.11.2、offscreenとvncgl各30 run）。
- `QQuickWindow::frameSwapped()`と`QQuickWindow::afterAnimating()`: v5.15.19とv6.10.2のqtdeclarative src/quick/items/qquickwindow.h。threaded loopでの`frameSwapped`のemitは`QSGRenderThread::syncAndRender()`、`afterAnimating`は`QSGThreadedRenderLoop::polishAndSync()`（v6.10.2 qsgthreadedrenderloop.cpp）。
- `animations=`の範囲: v6.10.2 qsgthreadedrenderloop.cpp `QSGThreadedRenderLoop::polishAndSync()`で、`syncTime`の後の`m_animation_driver->advance()`から"Frame prepared"の出力（:1759）までを測る。
- `Renderer::render()`のdebug行（`QSG_RENDERER_DEBUG=render`）: qsgbatchrenderer.cpp `QSGBatchRenderer::Renderer::render()`の`qDebug() << "Renderer::render()" << this << type`、v5.15.19:4216、v6.5.3:3583、v6.8.3:3741、v6.9.3:3736、v6.10.2:3736。layerのrendererがwindow本体のrendererより先に出て、各frameの最後がwindow本体である（2026-10-14、Qt 6.11.2のvncglで取ったlogで確認）。
- "frame rendered in"、"Frame prepared"の文言と位置は`performance/performance-investigation.md`の「根拠（source位置）」。
- `clock_gettime(CLOCK_THREAD_CPUTIME_ID)`: POSIX.1-2008、Linuxのclock_gettime(2)。`QThread::currentThreadId()`、`QScreen::refreshRate()`、`QElapsedTimer`はQt 5.15とQt 6のpublic API。
- `QQmlApplicationEngine::loadData()`、`loadFromModule()`（6.5以降）: v6.10.2 qtdeclarative src/qml/qml/qqmlapplicationengine.h。
- 手元で通した結果（2026-10-14、Qt 6.11.2、/usr/lib64/qt6）: 欠陥5つを入れたListViewのapp（binding fan-out、delegateごとの`layer.enabled`と`MultiEffect`、`sourceSize`なしの画像、`reuseItems`なし）と、5つを直した版を、この計装と`measure.sh`、`compare.py`で測った。結果は`performance/performance-investigation.md`の「根拠（source位置）」に書いた。

## 終了条件
- 完了: 判定基準のpassを満たし、採用した変更ごとに`compare.txt`の行と副作用の記録がある。
- 中断: governor固定やprocess停止の承認が得られず、基準画面のCVが0.1を超えたまま下がらない。環境固定を依頼して止める。
- escalation: headroomが減るがframe間隔が悪化する（`悪化`）変更しか候補が無く、driver、compositor、表示経路の挙動が疑われる。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 2〜8時間（前提条件の式のとおり1条件は1段目で約50秒〜3.5分、2段目で約9分の例がある。計装と環境固定を含む）、人の指示と確認 1〜2時間、承認待ちの暦日 0〜1日（governor固定、process停止、測定が1時間を超える場合の承認）。1 runの長さと試す変更の数に比例して延びる。

## 成果物
- `COMMON.md`の報告8項目と、報告の先頭の顧客向け要約8行。このPlaybookでの読み替え: 1行目=測る仕組みが使える状態か（基準画面のばらつきが閾値以下か）と、`final`と`baseline`の比較の数値と採否、2行目=この作業が証明しないこと（測っていない画面、測定に使った機器以外）、3行目=本番との環境差（固定した測定環境と量産機・実際の使い方との差）、4行目=効く画面と、見た目の変更があればdesignerの承認、5行目=測定1回の所要時間と、残りの測定の工数、6行目=risk上位3つ（副作用: memory、起動時間、見た目を含む）、7行目=変更を採用するか戻すか、判断者と期限、8行目=担当と次の報告日。1行目の例:「3秒のscrollで落ちたframe 23→2。変更はCard.qmlの3点。memoryと起動時間は悪化なし。Cardを使う4画面に効く。影の見た目が変わるのでdesignerの承認を得た」。p値と信頼区間は付録に回す。
- before/after表（指標、条件、run数、`run_over15`の合計、`run_p95`のp50/p95、`gui_frame_ms`と`render_frame_ms`のp50、`compare.txt`の判定、bootstrapの95%信頼区間）。
- 採用前の副作用の3点の記録と、却下した変更と数値。

## 次のPlaybook
- このPlaybookは単独では使わず、呼び出し元のPlaybookへ戻る。測定結果（`measurements.csv`、`compare.txt`、`baseline-summary.txt`）を呼び出し元の`$EV`に置く。
- 支配要因がまだ分かっていない場合は`performance/performance-investigation.md`の実行手順0へ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
