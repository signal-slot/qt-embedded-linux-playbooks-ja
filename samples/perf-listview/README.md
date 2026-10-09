# perf-listview: 性能調査の回帰試験用sample

`performance/measurement-harness.md`の計装（`main.cpp`に同Playbookの実行手順1をそのまま入れてある）と、`performance/performance-investigation.md`の「根拠（source位置）」に書いた欠陥5つを持つListViewのapplicationです。`--fixed`を付けると5つを直した状態で動きます。

- 欠陥: 16 msのTimerから全delegateへのbinding fan-out（`Main.qml`の`tick`）、delegateごとの`layer.enabled`と`MultiEffect`の影、`sourceSize`なしの2400×1600画像、`reuseItems`なし、型注釈なしのJS関数（`Card.qml`）。
- 画像（`assets/photo.jpg`）は`gen-photo.py`で生成します（Pillowが要る）。repositoryにbinaryは置きません（`assets/`は`.gitignore`に入れてあります）。`scripts/regression/run.sh`はsampleをwork directoryへcopyしてから生成するので、source treeには書きません。
- 起動: `--perf-run`で500 ms待ってからscrollのanimationを3.2秒動かし、`headroom ...`と`op_end`を出して終了します。`--perf-reference`は環境の安定性を測る基準画面です。
- 実行方法は`scripts/regression/README.md`にあります。
