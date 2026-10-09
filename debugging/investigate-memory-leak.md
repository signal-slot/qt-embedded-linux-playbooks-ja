# Qt applicationのmemory増加を調査する

## 目的
memory増加が真のleak、cache、保持されたobject graph、allocatorの保持、QML JS heap、GPU resourceのどれかを測定で切り分け、retention pathをsource位置付きで示す。

## 前提条件
- 増加を再現できるworkload（操作列または自動化script）がある。無い場合は、userから操作列を得るまで測定を始めない。GUI操作で起きる増加は、`COMMON-QT.md`の「製品binaryがtarget向けのとき」（GUI操作で起きる症状をoffscreenで再現する項）に従い、操作をcodeから駆動する（step 1の例）。
- `/proc`が読める（Linux）。Windows/macOSの場合は、RSS相当をOS toolで取り、tool名を`evidence.md`に書く。
- heap profilerは`heaptrack`、`valgrind --tool=massif`、ASan LeakSanitizerのいずれかが使える。どれも使えない場合はRSS/PSS推移とQObject数だけで判定し、retention pathは未検証として報告する。heaptrackのflagは対象環境で`heaptrack --help`で確認する。
- debug symbolがある。無い場合は`debugging/investigate-crash.md`のstep 3と同じ方法で用意する。Yocto imageにheaptrack、valgrind、debug symbolが無い場合は`COMMON-QT.md`の「target上の道具」（`tools-debug`/`tools-profile`/`dbg-pkgs`）に従う。
- heap profileのfile（heaptrackの`.zst`、massifの出力）はuser dataを含み得るため、evidence外の`$SCRATCH`（`COMMON.md`の既定）配下に置く。
- `$APP`がtarget向けのbinaryなら、`COMMON-QT.md`の「製品binaryがtarget向けのとき」に従う。host向けbuildを作れない製品では、hardware非依存のlibraryとtestだけをhost buildの対象にし、残りはtargetで行う。
- 開発PCでの起動は`COMMON.md`の規則に従う。GPU resourceの増加（step 7）はoffscreen/vncでは測れない。
- 調査の時間上限（例: 2日。経験則による仮置き）を、作業開始前にuserと決めて`decision-log.md`に書く。上限の50%と100%で途中報告し（`COMMON.md`の「停止条件」）、上限に達したら、確定したこと、仮説、次に要る作業と時間を報告して止める。延長するかはuser（予算を持つPM）が決める。

## 入力
- 増加の症状（増加量、時間、操作）、観測した環境、既存の測定値。`performance/memory-performance.md`から来た場合は`raw/mem-*.csv`をbaselineの参考にし、step 2の周期測定は取り直す。
- 対象のQML/Widgets構成、Loader/Component/`createObject`の使用箇所、image/textureの扱い。
- 目標値がある場合はその値（例: 8時間で+50 MB以内）。顧客の要求か仕様書から取り、無ければPMが顧客と合意する。合意までは判定基準の値を仮置きとして使い、仮置きの値を顧客へ出す前にPMの確認を取る。出典を`decision-log.md`に書く。

## 実行手順
1. 変数を初期化し、測定条件を固定して`environment.yaml`へ書く。Qt version、allocator（glibc malloc、jemalloc等）、`QT_QPA_PLATFORM`、render loop、画面解像度、workloadの1周期の定義を含める。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/investigate-memory-leak"; mkdir -p "$EV"
   DUMPS="${SCRATCH:?}/investigate-memory-leak-profiles"; mkdir -p "$DUMPS"
   SRC=/abs/path/to/repo
   APP=/abs/path/to/app
   export QT_QPA_PLATFORM=offscreen         # COMMON.mdの規則。描画を見るstepだけ vnc:port=5901
   WORKLOAD=/abs/path/to/workload.sh       # 1周期を実行し、終了codeで成否を返すscript
   ```

   `START-HERE.md`の「症状別の初動（最初の5分）」のmemoryの行の道具も試し、結果を`evidence.md`に書く。leakでの使いどころは次の2つである。
   - `QML_IMPORT_TRACE=1`（Qt 6.2以降は`QT_LOGGING_RULES=qt.qml.import=true`と同じcategoryを有効にする。6.10.2で確認）: 周期ごとに同じQML moduleやpluginの読み込みが繰り返されていないか（`Loader`の`source`を毎回別URLで与えている等）を見る。
   - `strace -f -e trace=openat <app>`: 周期ごとに同じ画像、font、QML fileを読み直していないか（cacheが効いていないか、URLの違いで別entryになっていないか）を見る。

   `WORKLOAD`は、起動中のapplicationに外から1周期の操作をさせるscriptである。applicationがD-Bus、local socket、HTTPなどの操作口を持つならそれを呼ぶ（例: `#!/bin/sh`に`exec dbus-send --session --print-reply --dest=com.example.App /App com.example.App.openAndCloseSettings`）。操作口が無いGUIの操作は、外からは駆動できないので、harnessの中で周期を回す。製品のQMLを`QQuickView`で読み、`QTest::qWaitForWindowExposed(&view)`の後に、1周期の操作（例: `QTest::mouseClick(&view, Qt::LeftButton, {}, QPoint(100, 200))`で設定画面を開き、`QTest::qWait(500)`、閉じるボタンを押す）を行い、周期の終わりに`/proc/self/smaps_rollup`の`Rss:`を読んで`cycle,<c>,rss_kb,<値>`を1行出すharness（`Qt::Test`をlinkする）をscratchのworktreeに置く。この場合はstep 2のloopの代わりにharnessを`timeout`付きで3回実行し、出力を`measurements.csv`の形に変換する。
2. baselineを取る。applicationを`timeout`付きで背景起動し、起動を確認してから、warm-upとして1周期を実行し、その後N周期（最低10周期）ごとにRSSとPSSを記録する。同一条件で3試行する。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-memory-leak"; APP=/abs/path/to/app; WORKLOAD=/abs/path/to/workload.sh
   timeout 4h "$APP" > "$EV/run-trial1.log" 2>&1 &
   sleep 5; PID=$(pgrep -n -f "^$APP"); test -n "$PID" || echo "未判定: 起動を確認できない"
   "$WORKLOAD"                                        # warm-up
   for c in $(seq 1 10); do
     "$WORKLOAD" || echo "workload失敗: cycle $c" >> "$EV/decision-log.md"
     rss=$(awk '/^Rss:/{print $2}' /proc/$PID/smaps_rollup); pss=$(awk '/^Pss:/{print $2}' /proc/$PID/smaps_rollup)
     echo "rss_kb,kB,$c,$rss,trial1,raw,$(date -Is)" >> "$EV/measurements.csv"
     echo "pss_kb,kB,$c,$pss,trial1,raw,$(date -Is)" >> "$EV/measurements.csv"
   done
   ```

   試行iの増加率`g_i`を「周期ごとの増分（RSS[c]−RSS[c−1]）の中央値」と定義し、`growth_kb_per_cycle,kB,trial<i>,<g_i>,<条件>,median,<timestamp>`として書く。3試行すべてで`g_i > 0`のときだけ「増加を再現した」とする。
3. 増加がallocatorの保持かを除外する。glibcの場合、`MALLOC_ARENA_MAX=2`と`MALLOC_TRIM_THRESHOLD_=131072`を付けて起動し直し、step 2と同じ手順で3試行する。3試行の`g_i`がすべて、step 2の3試行の最小値より小さければallocator側の保持が含まれると記録する。glibc以外のallocatorは、そのallocatorの統計APIでheap使用量とRSSの差を記録する。
4. QObjectの数を周期ごとに記録する。`QObject::dumpObjectTree()`は呼び出したobjectの子孫しか出力しないため、parentを持たずにleakしたQObjectは数えられない。次のどちらかを使う。
   - GammaRayが使える場合は`gammaray "$APP"`で起動し、Objects viewの件数を周期ごとに記録する。
   - 承認を得て、QObjectの生成数と破棄数を数える一時的なhookを入れる。対象classのconstructor/destructorにcounterを置くのが第一候補である。全QObjectを数える場合は`qtHookData[QHooks::AddQObject]`と`qtHookData[QHooks::RemoveQObject]`にcallbackを登録する。`qtHookData`はprivate API（`_p.h`）で、versionの互換は保証されない。slotはhookごとに1つしかなく、GammaRayや他のinstrumentation（heaptrackのQt向けtool等）も同じslotを使うため、登録前の値を保存して自分のcallbackから連鎖して呼ぶ。GammaRayとは同時に使わない（GammaRayの数え方と自分のcounterが干渉する）。callbackは任意のthreadのQObject constructor/destructorから呼ばれるので、counterはatomicにする。

     ```cpp
     #include <QtCore/private/qhooks_p.h>   // private API。CMakeは Qt::CorePrivate をlinkする
     #include <atomic>
     static std::atomic<qint64> g_added{0}, g_removed{0};
     static QHooks::AddQObjectCallback g_prevAdd = nullptr;
     static QHooks::RemoveQObjectCallback g_prevRemove = nullptr;
     static void onAdd(QObject *o) { ++g_added; if (g_prevAdd) g_prevAdd(o); }
     static void onRemove(QObject *o) { ++g_removed; if (g_prevRemove) g_prevRemove(o); }
     void installCountingHooks()   // QCoreApplication生成前に呼ぶ
     {
         g_prevAdd = reinterpret_cast<QHooks::AddQObjectCallback>(qtHookData[QHooks::AddQObject]);
         g_prevRemove = reinterpret_cast<QHooks::RemoveQObjectCallback>(qtHookData[QHooks::RemoveQObject]);
         qtHookData[QHooks::AddQObject] = reinterpret_cast<quintptr>(&onAdd);
         qtHookData[QHooks::RemoveQObject] = reinterpret_cast<quintptr>(&onRemove);
     }
     ```

     周期の終わりに「生成数−破棄数」を`measurements.csv`へ`qobject_live,count,<周期>,<値>,<条件>,raw,<timestamp>`として書く。確認後にhookを外す（保存した値へ戻す）。
   - どちらも使えない場合は、parent無しobjectの数を未検証として報告する。
5. QML側を確認する。QV4 memory managerの統計をlogに出し、GC前後のJS heapの使用量を読む。RSSはmallocやQV4がchunkをOSへ返さない場合に下がらないため、JS heapとC++側の切り分けにはRSSを使わない。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-memory-leak"; APP=/abs/path/to/app
   # GCごと: "Used memory before GC:" / "Used memory after GC:"（qt.qml.gc.allocatorStats）
   # engine破棄時: "Qml GC memory allocation statistics:" と "Max memory used after a GC run:"（qt.qml.gc.statistics）
   timeout 4h env QT_LOGGING_RULES="qt.qml.gc.statistics=true;qt.qml.gc.allocatorStats=true" "$APP" > "$EV/qml-gc.log" 2>&1 &
   grep -E "Used memory (before|after) GC:" "$EV/qml-gc.log" | tail -20
   ```

   `qt.qml.gc.allocatorStats`を有効にするとGCの実行方法が変わる（段階的なGCではなくその場で全体を回収する）ため、この起動はRSSの測定（step 2）とは別に行う。周期ごとの「Used memory after GC」が増え続けるならJS heapの保持、横ばいでRSSだけが増えるならC++側またはallocatorの保持とする。`Used memory`の行が0件なら、GCが走っていないかQMLを使っていないため未判定とする。次の箇所を`grep`で列挙し、`decision-log.md`に確認結果を書く。
   - `Loader`の`active: false`または`sourceComponent: undefined`で破棄しているか。
   - `Component.createObject`で作ったobjectを`destroy()`しているか、parentを与えているか。
   - `QQmlEngine::setObjectOwnership(obj, QQmlEngine::CppOwnership)`のobjectをC++で解放しているか。
   - `Image`の`cache: false`の有無と、`QQuickImageProvider`が返すimageの寿命。
   - `QQmlEngine::trimComponentCache()`でcomponent cacheを捨てた後も増え続けるか。
6. heap profilerでretention pathを取る。profileのfileは`$DUMPS`に置き、evidenceにはtextの要約だけを置く。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-memory-leak"; DUMPS="${SCRATCH:?}/investigate-memory-leak-profiles"; APP=/abs/path/to/app
   timeout 4h heaptrack --record-only -o "$DUMPS/heaptrack.app" "$APP"   # --record-only: 記録後にheaptrack_guiを開かない            # 終了後 $DUMPS に heaptrack.app で始まるfileが残る。名前の規則はversionで異なる
   heaptrack_print "$(ls -t "$DUMPS"/heaptrack.app* | head -1)" > "$EV/heaptrack.txt"   # "PEAK MEMORY CONSUMERS" と末尾の "total memory leaked" を読む
   heaptrack -p "$PID"                                               # 実行中processへattachする場合
   timeout 4h valgrind --tool=massif --massif-out-file="$DUMPS/massif.out" "$APP"
   ms_print "$DUMPS/massif.out" > "$EV/massif.txt"
   ```

   周期ごとの差分は、同じworkloadを10周期と20周期で1回ずつheaptrackの下で実行し、`heaptrack_print -d <10周期のfile> <20周期のfile> > "$EV/heaptrack-diff.txt"`で比べる（`-d`/`--diff`は対象環境の`heaptrack_print --help`で確認する。heaptrack 1.6系にある）。差分に残り、周期数に比例して増えるstackが、周期ごとの増分に対応するallocationである。`heaptrack -p "$PID"`のattachは`ptrace_scope`の制限を受けるので、起動から記録する方を使う。周期を進めるほど増える上位3つのallocation stackを、application frameまで含めて`evidence.md`へ写す。text化した出力に含まれるpathやuser名はmaskする。ASanが使える場合は`-fsanitize=address`でbuildし、`ASAN_OPTIONS=detect_leaks=1:fast_unwind_on_malloc=0`で終了時の`SUMMARY: AddressSanitizer: N byte(s) leaked in M allocation(s)`と直前のstackを`$EV/lsan.log`へ保存する。LeakSanitizerは到達不能なblockだけを報告するため、保持されたobject graph（到達可能）は検出しない。
7. GPU resourceを確認する。`offscreen`と`vnc`ではGPUを使わないため、このstepはhostの画面（userの許可が必要）かtarget機器で行う。

   ```bash
   EV="${EVIDENCE_ROOT:?}/investigate-memory-leak"; APP=/abs/path/to/app; PID=$(pgrep -n -f "^$APP")
   timeout 4h env QSG_INFO=1 QT_LOGGING_RULES="qt.scenegraph.general=true" "$APP" > "$EV/sg.log" 2>&1 &
   nvidia-smi --query-gpu=memory.used --format=csv -l 5 > "$EV/nvidia-smi.csv" &   # NVIDIAの場合。測定後に停止する
   # amdgpu/i915等でfdinfoが出る場合。keyごとにKiBで合計する。同じdrm-client-idは1回だけ数える（GNU awk）
   awk -F'[:[:space:]]+' '
     FNR==1 { id="" }
     $1=="drm-client-id" { id=$2 }
     $1 ~ /^drm-(memory|total|resident)-/ { v=$2; u=$3; if (u=="MiB") v*=1024; else if (u=="GiB") v*=1048576; else if (u=="") v/=1024; buf[FILENAME, $1]=v; keys[FILENAME]=keys[FILENAME] " " $1 }
     ENDFILE { if (id!="" && !(id in seen)) { seen[id]=1; n=split(keys[FILENAME], ks, " "); for (i=1;i<=n;i++) sum[ks[i]]+=buf[FILENAME, ks[i]] } }
     END { for (k in sum) printf "%s,%d\n", k, sum[k] }' /proc/$PID/fdinfo/* > "$EV/gpu-fdinfo-cycle<c>.txt"
   ```

   fdinfoの出力が0行なら、そのdriverはfdinfoで量を出さないため未判定とする（keyの名前はkernel versionで`drm-memory-*`、`drm-total-*`、`drm-resident-*`のいずれかになる）。周期ごとのGPU memoryを`measurements.csv`に`gpu_mem_kb,kB,<周期>,<値>,<条件>,raw,<timestamp>`として書く。texture増加が疑われる場合、`layer.enabled: true`のItem数、`ShaderEffectSource`、`Canvas`、`QQuickWindow::grabWindow`の呼び出し箇所を列挙する。Qt 6は`QSG_RHI_BACKEND`を変えて増加率を比較し、backend固有かを判定する。Qt 5.15の既定はOpenGL直接であり、`QT_QUICK_BACKEND=software`との比較を行う。`QSG_RHI=1`でRHI経路も比較できるが、tech previewであり製品の経路と異なるため、結果は参考扱いとして表に残す。
8. 分類を確定する。先に「cache（Qt内部）」かを見分ける。顧客が「leak」と言う増加の多くは、上限まで増えて止まるQt内部のcacheである（経験則）。
   - 対象: `Image`/`QQuickPixmap`のpixmap cache（参照中のimageは保持され、参照の切れたimageは合計2 MBまで30秒保持される）、`QPixmapCache`（既定の上限10240 KB）、distance fieldのglyph cache（`Text`のdistance field描画で、表示した文字の種類数に応じてtextureが増える。日本語UIでは文字種が多い）、QML engineのcomponent cache。
   - 見分け方: workloadを「すべての画面を一巡し、表示しうる文字と画像を一通り出す」周期に変え、step 2と同じ方法で3周以上回す。1周目で増え、2周目以降の周期ごとの増分の中央値が0付近（1周目の10%以下。経験則による仮置き）に下がればcacheとする。下がらなければcacheではない。
   - 補助: `QT_LOGGING_RULES="qt.quick.image=true"`の`had cost ... of total unreferenced`でpixmap cacheの保持量を、`QML_DISABLE_DISTANCEFIELD=1`で起動したときの増分の差でglyph cacheの寄与を見る（どちらも判定の一次指標にしない）。
   - cacheと分類した場合は「上限があるか」「上限が製品のmemory予算に収まるか」をuserに確認する。上限の追加や変更（`QPixmapCache::setCacheLimit`、`Image`の`cache: false`）は仕様変更として扱う。

   その後、step 3で増加率が下がるならallocator保持、step 5の「Used memory after GC」が増え続けるならJS heap、step 6のstackがcache実装（`QCache`、`QPixmapCache`、独自cache）に行き着き一巡後も増え続けるならapplicationのcacheの上限欠如、step 4の生存数が増え続け`QObject`派生でparent無し・`deleteLater`無しに行き着くなら保持されたobject graph、LeakSanitizerに出るなら真のleak、step 7だけ増えるならGPU resourceとする。複数に該当する場合はすべて記録する。
9. 修正がuserの依頼範囲にある場合のみ、retention pathの1箇所を直し、step 2と同条件で再測定する。修正前後とも周期ごとの増分（RSS[c]−RSS[c−1]）を`growth_kb_per_cycle_raw,kB,<周期>,<値>,<条件>,raw,<timestamp>`として集める。cache上限の追加は仕様変更にあたるため、上限値をuserへ確認する。採否は`COMMON-QT.md`の「修正の採否の2段階」で決める。増分の中央値が200 KBから0付近になるような差の大きい修正（範囲が重ならず中央値の差が10倍以上）は、step 2の3試行×10周期（30個）の範囲を`decision-log.md`に書いて採用する。差が小さい場合は30個以上を集め、次のcommandで判定し、出力2行を`decision-log.md`にそのまま貼る。`PLAYBOOKS`はこのPlaybook集のroot directoryである。

   ```bash
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/investigate-memory-leak"
   python3 -I "${PLAYBOOKS:?}/scripts/compare_runs.py" "$EV/measurements.csv" growth_kb_per_cycle_raw raw before after-<変更名> | tee -a "$EV/compare.txt"
   ```
10. 原因をCOMMON.mdの5分類（Confirmed root cause / Strong hypothesis / Ruled-out causes / Unknowns / Confidence）で`decision-log.md`へ書く。

## 判定基準
- pass: `measurements.csv`に3試行×10周期以上のRSS/PSSがあり、3試行すべてで`g_i > 0`であり、増加率（kB/周期、3試行の中央値）と分類（allocator / JS heap / cache（Qt内部） / cache（application） / object graph / leak / GPU）が記録され、分類ごとにretention pathまたは除外根拠（cache（Qt内部）なら一巡後の増分）があり、原因をCOMMON.mdの5分類で記録している。修正した場合は、修正前後とも周期ごとの増分があり、`COMMON-QT.md`の「修正の採否の2段階」の条件（差が大きければ範囲が重ならず中央値の差が10倍以上、小さければ30個以上で`compare.txt`に`採用可`）を満たし、かつ修正後の増分の中央値が目標値以下（目標値が無ければ修正前の中央値の10%以下。経験則による仮置きで、PMが顧客と合意するまでの値。仮置きのまま顧客へ出す前にPMの確認を取り、`decision-log.md`に書く）である。
- fail: 修正前後とも周期ごとの増分が30個以上あり（差が小さい場合）、`compare.txt`が`採用不可`か`悪化`であるか、減少は有意でも修正後の中央値が目標値（目標値が無ければ修正前の中央値の10%）を超える。
- 未判定: 3試行のうち1つ以上で`g_i ≤ 0`（増加を再現しない）。または差が小さい場合に、修正前後のどちらかで増分が30個未満。増加を再現しない場合は「再現せず」と書き、userのworkloadとの差分を列挙して停止・報告する。
- 人が確認する3点:
  - `measurements.csv`の`growth_kb_per_cycle`の3行（試行ごとの`g_i`）がすべて正であることを見る。1つでも0以下なら、agentの「leak」は再現していない。
  - `heaptrack.txt`（またはmassif）で、周期とともに増えるallocation stackにapplicationのfile:lineがあるかを見る。終了時のLSan報告だけしか無ければ、分類の根拠として弱い。
  - （PMが確認できる点）要約に書かれた増加量（例: 1時間あたり、1操作あたりのMB）と修正前後の数字が、`measurements.csv`の値と一致すること。機器の連続稼働時間で何日後にmemoryが尽きるかの見込みと、目標値の出典が`decision-log.md`にあること。

## 証拠
- `<evidence-root>/investigate-memory-leak/`に次を保存する。
  - `heaptrack.txt`、`heaptrack-diff.txt`または`massif.txt`、`lsan.log`、`compare.txt`（すべてtext、mask後）。heaptrack/massifのprofile本体はevidenceに置かず、`$DUMPS`のpathを`evidence.md`に書く。
  - `qml-gc.log`、`sg.log`、GPU memoryの出力、GammaRayのscreenshotまたは`qobject_live`の測定値。
  - `workload.md`: 1周期の操作列と自動化script。
- 必須の共通file: `environment.yaml`、`evidence.md`、`measurements.csv`、`decision-log.md`。

### 根拠（source位置）
- 検証状況: command実行済み（2026-10-14、Qt 6.11.2、offscreen）。
- `dumpObjectTree()`が子孫だけを出す: 6.10.2 qobject.cpp:4542-4544（`dumpRecursive(0, this)`だけを呼ぶ）。
- `qtHookData`の`AddQObject`/`RemoveQObject`: 5.15.19 qtbase/src/corelib/global/qhooks_p.h:67-68、6.10.2 同:31-32。
- V4のcategory: 5.15.19 qv4mm.cpp:97,99、6.10.2 qv4mm.cpp:60-61。`Used memory before GC:`/`Used memory after GC:`: 5.15.19 qv4mm.cpp:1111-1112、6.10.2 qv4mm.cpp:1385-1386。`Qml GC memory allocation statistics:`/`Max memory used after a GC run:`: 5.15.19 qv4mm.cpp:1203,1206、6.10.2 qv4mm.cpp:1497,1500。`allocatorStats`でGCの方法が変わる: 6.10.2 qv4mm.cpp:1330。
- `QML_IMPORT_TRACE`: 5.15.19 qtdeclarative/src/qml/qml/qqmlimport.cpp:67、6.10.2 同:34（Qt 6.2以降は`qt.qml.import` categoryを有効にする。v6.2.0 同:77、6.10.2 同:41-46）。
- `QSG_RHI`（Qt 5.15）: 5.15.19 qsgrhisupport.cpp:147。
- pixmap cacheの上限と保持時間: `QQuickPixmapCache`の`cache_limit = 2048 * 1024`と`CACHE_EXPIRE_TIME 30`は5.15.19 qtdeclarative/src/quick/util/qquickpixmapcache.cpp:96、:80、6.10.2 同:106、:45。`qt.quick.image`の`had cost`は6.10.2 同:100、:1319。`QPixmapCache`の既定上限10240 KBは6.10.2 qtbase/src/gui/image/qpixmapcache.cpp:60。
- distance fieldのglyph cache: 6.10.2 qtdeclarative/src/quick/scenegraph/qsgrhidistancefieldglyphcache.cpp（`QSGRhiDistanceFieldGlyphCache`）。`QML_DISABLE_DISTANCEFIELD`は6.10.2 qtdeclarative/src/quick/scenegraph/qsgdefaultcontext.cpp:52。
- harnessの`QTest::mouseClick(QWindow *, ...)`と`QTest::qWaitForWindowExposed`: 6.10.2 qtbase/src/testlib/qtestmouse.h:139、qtbase/src/gui/kernel/qtestsupport_gui.h:35。Qt 6.11.2のoffscreenで、harnessがclickごとに`cycle,<c>,rss_kb,<値>`を出すことを確認した（2026-10-14）。

## 終了条件
- 完了: 判定基準のpassを満たす。retention pathが取れなくても、分類と増加率、試した計測手段と失敗理由が記録されていれば、Strong hypothesisとして報告してよい。
- 中断: heap profilerの導入にpackage installが必要で承認が無い。計測用の一時的なcode変更に承認が無く、QObject数を取れない。step 2の3試行で増加を再現しない。
- escalation: 増加がGPU driver内のallocationだけで、vendor toolなしに内訳を取れない。QtのcacheがQt内部で解放されず、Qt sourceで意図かbugか判断できない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 3〜10時間、人の指示と確認 1〜2時間、承認待ちの暦日 0〜1日。入力で決めた調査の時間上限を超える場合は上限の規則に従って止める。1周期の長さ×3試行×10周期以上の測定時間が支配的で、周期が長い操作ほど延びる。

## 成果物
- `COMMON.md`の「顧客向け要約」8行。cache（Qt内部）と分類した場合は「leakではなく上限まで増えて止まるcacheであり、上限はN MB」と書き、24時間稼働等で上限が予算を超える場合のseverityの引き上げは`COMMON.md`の「severityの尺度」に従う。
  このPlaybookでの読み替え:
  1. 結論: 直ったか、直るか、暫定策で回避できるか。確度は顧客向けに「高（再現と修正で確認済み）」「中（再現済み、修正は未確認）」「低（推定）」と言い換える。
  2. 原因の側: 現時点の見立てとして確度付きで書く。社外へ出す前に帰属の書き方は組織の承認を取る（`COMMON.md`の「作業終了時の報告」）。
  3. 暫定策: 再起動の周期を決める、cacheの上限を下げる等の回避策と、その副作用、検証済みか未検証かを書く。
  4. 影響範囲: 症状が出るversion、製品、条件と、修正をOTAで配れるか、image再buildが要るか。連続稼働の機器では、memoryが尽きるまでの日数の見込みも書く。
  5. いつといくら: 調査の時間上限と使った時間。「直る時期」が未確定なら「＿月＿日までに見通しを出す」と日付で書き、「未確定」だけにしない。
  6. risk上位3: 起きた場合に顧客に起きること（例: 画面が止まる、dataが消える）で書く。
  7. 決めてほしいこと: 暫定策で出荷するか恒久策を待つか、調査を延長するか、修正の目標値（仮置きの場合）。判断者の役割と期限。
  8. 体制と次の報告日: 担当、承認者、vendorや顧客への依頼と回答期限、次の報告日（日付）。
- `COMMON.md`の報告8項目。判定を決めた証拠の抜粋（3試行の`g_i`、増分に対応するallocation stackの3行、修正前後の増分）は本文に直接載せる。
- 分類と増加率（kB/周期、中央値と試行ごとの値）、測定条件（周期の定義、warm-up、試行回数）。
- retention path（allocation stack、application frame、source位置）。
- 修正した場合はdiffの要約、修正前後の増加率、採用した統計判定と結果。

## 次のPlaybook
- Qt内部のcacheやobjectが解放されず、`debugging/investigate-qt-framework-bug.md`の入口条件1〜5（前提条件）を満たす場合 → `debugging/investigate-qt-framework-bug.md`。このPlaybookでの条件は次のとおり。入口条件1は、`ASAN_OPTIONS=detect_leaks=0:fast_unwind_on_malloc=0`でのASan/UBSanのclean、またはLSanの報告が調査対象のallocationだけであることで満たす。最小reproducerで、step 2と同じ定義の周期ごとの増分`g_i > 0`が3試行で再現し、増分に対応するallocation stack（step 6の`heaptrack-diff.txt`）がQt内部である。終了時のLSan報告だけでは移らない（Qtのglobal static、fontconfig、Mesaのようにprocess寿命で一度だけ確保されるallocationも終了時に報告されるため）。Qt標準のclass/Itemだけの最小reproducerでも再現する。ASan（LeakSanitizer）のleak報告の確保側stackにapplication frameが無いか、application frameがQtのdocumentedな所有権の規則に従っている。documentedな制約（例: cacheの上限やprocess終了まで保持されると書かれたobject）に該当しない。step 8の一巡の周期でも増え続ける（cache（Qt内部）でない）。同じLTS系列の最新patch release（商用を含む）で再現する（未検証ならframework-bugのstep 6で確認する。公開trackerへ出すには最新releaseかdevでの再現も要る）。windowを使う症状はtargetのQPA（offscreen/vnc/vncglは不可）で再現する。stackがQt内部で止まることだけでは移らない。製品codeに依存する場合は先に`upstream/prepare-minimal-reproducer.md`で製品非依存のreproducerを作る。commercial licenseeは入口条件の途中でもSupport Centerへ問い合わせてよい。引き継ぐ証拠: `heaptrack.txt`、`heaptrack-diff.txt`、reproducer、`measurements.csv`。
- leakではなく定常のfootprintを下げたい → `performance/memory-performance.md`。引き継ぐ証拠: `measurements.csv`、分類結果。
- GPU resourceの増加でdriver依存が疑われる → `embedded/gpu-driver-investigation.md`。引き継ぐ証拠: `sg.log`、GPU memory推移。
- QML/C++のownership設計が原因 → `architecture/review-qml-cpp-boundary.md`。引き継ぐ証拠: retention path一覧。
- 修正した（再発防止） → `testing/ai-test-generation-from-bug-history.md`で周期ごとの増分（またはQObjectの生存数）を検査するregression testを足し、`quality/static-analysis.md`で同じ型（parent無しの`new`、`createObject`の`destroy()`漏れ）を検出するcheckをCIに入れる。引き継ぐ証拠: 修正のdiff、`measurements.csv`、retention path。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
