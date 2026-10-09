| id | 日時 | 記入者区分 | 記入者ID | 対象 | 判断 | 根拠(証拠path) | 承認者ID | 承認手段 |
|---|---|---|---|---|---|---|---|---|
| D1 | 2026-10-16 19:15 | agent | claude-opus-5-5 | samples/perf-listview @51fedb2 | 支配要因の側: CPU側（QML、GUI thread）の仮説。QSG_RENDER_TIMINGはsoftware adaptationで0件のため分類は未判定 | profile-top.txt, qsg-timing-summary.txt | 未記録 | 未記録 |
| D2 | 2026-10-16 19:15 | agent | claude-opus-5-5 | 同上 | 典型pattern「Timer→property→全delegateのbinding（fan-out）」に該当: onTriggered n=230、Card.qml:33/Main.qml:19のbinding n=1899≈230×約8.3（表示中delegate数） | profile-top.txt | 未記録 | 未記録 |
| D3 | 2026-10-16 19:15 | agent | claude-opus-5-5 | 同上 | compiler warningとProfiler上位の照合: 一致2件（Card.qml:12 score = JS上位2位、Main.qml:19 tickのbinding = Binding上位2位）。compiler 8件中 | qmllint-list.txt, profile-top.txt | 未記録 | 未記録 |
| D4 | 2026-10-16 19:15 | agent | claude-opus-5-5 | 同上 | delegate churn: Card Creating n=405 ≈ scroll距離40000/行高100（reuseItems false、cacheBuffer 0） | profile-top.txt, Main.qml:17-18 | 未記録 | 未記録 |
| D5 | 2026-10-16 19:15 | agent | claude-opus-5-5 | 同上 | QML_FORCE_DISK_CACHE=1の有無で上位5件の入れ替わり無し | profile-top.txt, profile-forcecache-top.txt | 未記録 | 未記録 |
| D6 | 2026-10-16 19:15 | agent | claude-opus-5-5 | 同上 | 試した変更 K=0（修正しない依頼）。採否判定は対象外。strace 10 ms閾値は仮置き（Playbook既定）、userとの合意は未記録 | strace-slow.txt | 未記録 | 未記録 |
