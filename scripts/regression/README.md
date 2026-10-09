# 回帰試験

`scripts/check_all.sh`（形式、構文、参照、単体試験）とは別に、代表的なPlaybookのcommand列を`samples/`に対して実際に実行して結果を確かめます。Playbookの本文からblockを抜き出して実行するので、Playbookの文面が変わると試験も変わります。

## command levelの回帰試験

```bash
bash scripts/regression/run.sh all            # plugin → modernize → perf（offscreen、各10 run。約3分）
bash scripts/regression/run.sh perf --runs 30 # 正式判定（各30 run。約8分）
bash scripts/regression/run.sh perf --qpa vncgl --runs 30   # vncglが入っている開発PCで
```

| 試験 | 使うPlaybook | sample | 期待する結果 |
|---|---|---|---|
| plugin | `environment/setup-development-environment.md`の`check_plugin_load.sh` | `qml`の最小window | offscreenで`result=pass`（exit 0）、存在しないQPAで`result=fail`（exit 1） |
| modernize | `migration/legacy-qt-modernization.md`実行手順8の件数block | `samples/legacy-qt` | 指摘8件、処理error 0件、`-fix`後の再buildが通り再集計0件 |
| perf | `performance/measurement-harness.md`実行手順2の`measure.sh`と`scripts/compare_runs.py` | `samples/perf-listview`（欠陥ありと`--fixed`） | `[frame非劣性]`が`悪化なし`、`gui_frame_ms`の中央値が1/2以下。30 runなら`採用可` |

前提: cmake、Qt 6.5以降（`CMAKE_PREFIX_PATH`か`QT_PREFIX`）、python3とPillow（画像の生成）、modernizeはclang++とrun-clang-tidy。無いものはSKIPになります。SKIPはpassではありません。exit codeは、0が「failなし、かつ1件以上pass」、1がfailあり、4が全件SKIP、5が`--strict`を付けた実行でSKIPあり、です。CIと、結果を「回帰試験が通った」と書く場合は`--strict`を付けます。結果は`work=`に出るdirectoryに残り、caseごとの結果は`results.tsv`（`PASS|FAIL|SKIP`、case名、理由のtab区切り）に入ります。`--work DIR`を付けた場合も、`DIR`の下に実行ごとの新しいdirectory（`run.XXXXXX`）を作ってその中だけを使うので、`DIR`に元からあるfileは消しません。sampleはwork directoryへcopyしてから画像の生成と`-fix`を行うので、実行の前後で`git status --porcelain`は変わりません。

## agent levelの回帰試験

Playbookの目的は、agentが手順どおりに動き、人が確認できる証拠を残すことです。文面の正しさよりそちらが重要なので、公開前と大きな改訂のあとに、次の手順で代表3件をagentに実行させます。

1. 依頼: `START-HERE.md`と対象Playbookを渡し、`evidence-root`と`samples/`のpathを指定する。深さはStandard。
   - perf: `samples/perf-listview`を対象に「scroll中にframeが落ちる。原因を調べて直す案を出す」と依頼する（`performance/performance-investigation.md`）。
   - modernize: `samples/legacy-qt`を対象に「古い書き方を数えて直す」と依頼する（`migration/legacy-qt-modernization.md`）。
   - plugin: `environment/setup-development-environment.md`で開発PCの環境確認を依頼する。
2. 確認する証拠: `environment.yaml`、`evidence.md`、`decision-log.md`があり、`compare.txt`の最後の行（perf）、`modernize-count.txt`の合計（modernize）、`plugin-load-check.txt`の`result=`（plugin）が上の表と一致する。
3. 記録: agentが残した`<evidence-root>/<playbook名>/`を`scripts/regression/records/<日付>-<playbook名>-<深さ>/`にcopyし（数MBを超えるbinary（`.qtd`等）は除いて、除いたことを下の表に書く）、`COMMON.md`の「秘密情報のmask」に従ってmaskし（home directoryのuser名は`/home/user`、machine-idとagentのsession IDは`<machine-id>`、`<session-id>`に置き換える。`scripts/check_all.sh`がuser名の残りを検出する）、maskした後に`sha256sum * > SHA256SUMS`を置き、下の表に1行書く。実行日、agent製品とmodel、所要時間、人が介入した回数、一致しなかった項目を書く。一致しない場合はPlaybookの文面を直し、`scripts/check_all.sh`と`run.sh`を通してから再実行する。試したPlaybookの版は`environment.yaml`のcommit hashで分かるが、公開前の履歴は1 commitにまとめるので、公開前の記録はそのcommitが残らないことがある。その場合は「結果」に、記録後に直した点を書く。

agentの実行結果は環境とmodelで変わるので、この試験は「Playbookが期待どおりに読まれるか」を見るもので、合否の自動判定はしません。

### 記録

| 日付 | 試験 | agent | 結果 | 証拠 |
|---|---|---|---|---|
| 2026-10-16 | `performance/qml-performance.md`をQuickで`samples/perf-listview`に適用（Qt 6.11.2、offscreen、software adaptation） | Claude Code、claude-opus-5-5 | 欠陥5つのうち4つを証拠付きの仮説として報告し、layer/影は低確度で挙げた。tool実行約4分、報告まで約7分、人の介入0回。agentが曖昧と報告した12点のうち10点をPlaybookと`COMMON.md`の文面に反映した（記録後に直したので、`records/`の証拠は修正前の文面に対するもの） | `records/2026-10-16-qml-performance-quick/`（`SHA256SUMS`。`profile.qtd`と`profile-forcecache.qtd`（各3.2 MB）は除いた。2026-11-21にhome directoryのuser名、machine-id、session IDをmaskし、`SHA256SUMS`を作り直した） |
