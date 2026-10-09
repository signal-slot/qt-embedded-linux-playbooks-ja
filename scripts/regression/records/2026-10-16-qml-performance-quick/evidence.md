# evidence (qml-performance, Quick)

作業日時: 2026-10-16 19:12〜 JST。全実行は `QT_QPA_PLATFORM=offscreen`、`timeout`付き。`$EV`=evidence-root/qml-performance。

## build
- `cmake -S samples/perf-listview -B $SCRATCH/build-qml-performance-{qmldbg,prod} -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCMAKE_PREFIX_PATH=/usr/lib64/qt6 -DVET_QML_DEBUG={ON,OFF} -DCMAKE_EXPORT_COMPILE_COMMANDS=ON` → 両方exit 0（`build-qmldbg.log`、`build-prod.log`）
- `QT_QML_DEBUG`のcompile_commands.json内件数: qmldbg=9、prod=0
- `QT_FEATURE_qml_debug 1`（/usr/include/qt6/QtQml/qtqml-config.h:8、`qt-feature-qml-debug.txt`）

## 実行手順0相当（QSG_INFO）
- `timeout 30s env QSG_INFO=1 $APP --perf-run` exit=0（起動完了: `READY`あり）。`threaded|basic render loop`=0件 → software adaptation（`qsg-info.log`）

## 実行手順1（baseline）
- measure.sh/compare.pyは未作成（Quick・修正なしのため採否判定を行わない）。代わりにprod buildで3 run（`run-baseline-{1,2,3}.log`、全exit 0）の計装出力を集計し`measurements.csv`へ。
- 3 runとも frame_interval p50≈5.6–5.8 ms、p95≈11.4–11.6 ms、max≈16.8–17.2 ms、run_over15=0、gui_frame_ms(run_mean)=2.13–2.24 ms、frames≈379/3.2 s。
- offscreenは60 Hzに同期しないので（約118 fps）、この値はtargetのframe timeではない。開発PCでは症状（frame drop）は再現していない。

## 実行手順2（QSG_RENDER_TIMING）
- `timeout 60s env QSG_RENDER_TIMING=1 $APP --perf-run` exit=0、READY=1件、`Frame prepared`=0件、`frame rendered in`=0件 → n=0 未判定（software adaptation）。`qsg-timing-baseline.log`、`qsg-timing-summary.txt`
- QSG_NO_VSYNC比較: 分類行が0件のため実施せず（未判定）

## 実行手順3（QML Profiler、qmldbg build）
- `timeout 120s qmlprofiler --output $EV/profile.qtd $APPD --perf-run` exit=0（`qmlprofiler.log`）
- `QML_FORCE_DISK_CACHE=1`で同じく → `profile-forcecache.qtd` exit=0
- 集計: `profile-top.txt`、`profile-forcecache-top.txt`。上位5件の顔ぶれと順位は両traceで同じ（入れ替わり無し）
- 上位（profile.qtd、総時間/回数）:
  - Binding Card.qml:33（2行目Textの`text`）171.9 ms / n=1899
  - Binding Main.qml:19（delegateの`tick: win.tick`）135.1 ms / n=1899
  - JavaScript Card.qml:33 expression for text 168.1 ms / n=1899、Card.qml:12 `score` 164.2 ms / n=1899
  - JavaScript/HandlingSignal Main.qml:10 Timer `onTriggered` 135.6–135.8 ms / n=230
  - Creating Main.qml:19 Card n=405（18.0 ms）、Card.qml:19 Image n=810（42.3 ms）、Card.qml:13 Rectangle n=810（38.6 ms）、Card.qml:31 Text n=810（38.5 ms）、ListView 56.4 ms / n=2
  - Compiling: BlurItem.qml（MultiEffect内部）がloadされている
- PixmapCache（`profile-other.txt`）: photo.jpg 2400×1600で1回load、cache hit 803回。表示は120×80（`photo-size.txt`）

## 実行手順4（binding loop、qmllint）
- `timeout 60s $APP --perf-run` exit=0、`Binding loop detected` 0件（`binding-loops.txt`は空。logにREADYとop_endがあり、実行自体は行われたことを確認）
- `qmllint -I $SCRATCH/build-qml-performance-prod --compiler warning --json $EV/qmllint.json Main.qml Card.qml` exit=0（samples/perf-listviewをcwdで実行）
- categories（`qmllint-categories.txt`）: unqualified 2、missing-property 0、incompatible-type 0、import 0、unresolved-type 0、compiler 8
- compilerの主な行（`qmllint-list.txt`）: Card.qml:12 `score`「Functions without type annotations won't be compiled」、Main.qml:19 `tick`/`fixed`のbinding「Could not compile binding … Cannot access value for name win」（unqualified）、Main.qml:7 `fixed`

## 実行手順5（delegate churn）: Profilerから判定（上記Creating）。追加run無し
## 実行手順6（strace）
- `timeout 120s strace -f -T -e trace=read,openat,recvfrom -o $EV/strace.log $APP --perf-run` exit=0。GUI thread（tid=pid）行 905件（対象あり）、10 ms以上 0件、最大0.77 ms（`strace-slow.txt`は空）
## 実行手順7（image）: 静的確認のみ（Card.qml:19–26、`sourceSize`はfixed時以外undefined、`asynchronous`はfixed時以外false）
## 実行手順8（QSG_VISUALIZE）: target限定、かつoffscreenはsoftware adaptationでlayer.effect/ShaderEffectを描かないため未実施（未判定）
## 実行手順9（compile cache）: steady stateのscrollの問いと無関係のため未実施（Quick）
## 実行手順10、11: 修正しない依頼のため対象外

## 参照
- Playbook: COMMON.md、COMMON-QT.md「host上のQt tool」、GLOSSARY.md（QT_FEATURE_qml_debug）、performance/qml-performance.md、performance/performance-investigation.md 実行手順0、performance/measurement-harness.md（run_over15の定義行のみ）。commit 51fedb2、参照 2026-10-16
- 外部URL: なし
