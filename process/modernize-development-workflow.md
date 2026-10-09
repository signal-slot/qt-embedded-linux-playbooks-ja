# Qt開発workflowをmodernizeする

## 目的
build、test、review、releaseのmanual stepと待ち時間を測り、効果の大きいbottleneckから改善して、local/CIで同じ結果が出る短いfeedback loopを作る。

## 前提条件
- 対象repositoryとCI設定（`.github/workflows/`、`.gitlab-ci.yml`、Jenkinsfile等）を読める。
- localでbuild/testを実行できる。
- CIのjob実行時間とPR/MRの作成・merge時刻を参照できる。GitHubなら`gh`（`gh auth status`で認証済み）を使う。参照できない場合は、CI logとPR一覧をuserから受け取る。
- repositoryやCI設定の変更は、userが承認したstepに限る。それまでは`$EV`に案を書く。

## 入力
- 対象repositoryのpath（以下`$SRC`）と、作業用のscratch directory（以下`$SCRATCH`）。
- 現在のbuild手順（README、wiki、口頭伝承を含む）。
- 直近90日のPR/MRの一覧とCI結果。
- teamが感じているbottleneck（userからの聞き取り）。
- `process/introduce-qt-tools.md`や`process/ai-assisted-qt-development.md`を先に実行した場合は、その`measurements.csv`。

## 実行手順
1. 現状をmap化する。build、test、review、releaseの各stepについて、manualか自動か、担当がroleとして固定か、待ち時間を`$EV/current-map.md`に表で書く。担当は個人名ではなくrole（例: release担当、reviewer A）で書く。
   ```bash
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/modernize-development-workflow"; mkdir -p "$EV"
   SRC="${SRC:?}"; SCRATCH="${SCRATCH:?}"
   git -C "$SRC" log --merges --since="90 days ago" --format='%cd' | wc -l
   # 著者数だけを出し、名前は出力しない（COMMON.md「秘密情報のmask」）
   git -C "$SRC" log --since="90 days ago" --format='%an' | sort -u | wc -l
   git -C "$SRC" ls-files | grep -E '^\.github/workflows/|^\.gitlab-ci\.yml$|Jenkinsfile|^\.ci/'
   ```
   review待ち時間（PR作成からmergeまで）をGitHubから取る。著者のfieldは取得しない。
   ```bash
   (cd "$SRC" && gh pr list --state merged --limit 500 --json number,createdAt,mergedAt) > "$EV/prs.json"
   # 出力: 件数、中央値（時間）、最大（時間）
   python3 -I -c 'import json,sys,statistics as s,datetime as d
   p=lambda t:d.datetime.fromisoformat(t.replace("Z","+00:00"))
   c=d.datetime.now(d.timezone.utc)-d.timedelta(days=90)
   h=[(p(x["mergedAt"])-p(x["createdAt"])).total_seconds()/3600 for x in json.load(open(sys.argv[1])) if x.get("mergedAt") and p(x["mergedAt"])>=c]
   print(len(h), round(s.median(h),1) if h else "NA", round(max(h),1) if h else "NA")' "$EV/prs.json"
   ```
   件数が0なら待ち時間は「未測定」と書く。GitLab、Gerrit、Jenkinsの場合の取得commandは対象環境で確認し、確認できなければuserから一覧を受け取る。
2. buildのbaselineを測る。clean buildとincremental buildを各5回測り、`measurements.csv`へ書く（`metric=clean_build_time`/`incremental_build_time`、`unit=s`、`stat=raw`）。build directoryは`$SCRATCH/build-measure`で、自分が作成したものなので削除してよい。時間はbash 5の`EPOCHREALTIME`で測り、GNU timeに依存しない。回数を5回にするのは、clean build 1回が数分〜数十分かかり、applicationの実行時性能で使う各30 run（`performance/performance-investigation.md`）は現実的でないためである。そのため採否は判定基準の「after中央値 < before最小値」で決め、検定は使わない（`COMMON-QT.md`の「修正の採否の2段階」の例外で、1 runが長い指標は各Playbookの基準による）。判定は`measurements.csv`の`clean_build_time`行で行い、`build-times.csv`は生logとして残す。
   ```bash
   # build-times.csv（生log）の列: kind,run,exit,秒,condition
   COND=before                                  # step 9の再測定ではafter
   tm() { local k=$1 i=$2 s e rc; shift 2; s=$EPOCHREALTIME; "$@"; rc=$?; e=$EPOCHREALTIME
          echo "$k,$i,$rc,$(LC_ALL=C awk -v s="$s" -v e="$e" 'BEGIN{printf "%.2f", e-s}'),${COND:?}" >> "$EV/build-times.csv"; }
   ```
   Qt 6（CMake）:
   ```bash
   for i in 1 2 3 4 5; do
     rm -rf "$SCRATCH/build-measure"
     cmake -S "$SRC" -B "$SCRATCH/build-measure" -G Ninja -DCMAKE_PREFIX_PATH=<Qt prefix> > "$EV/configure-$i.log" 2>&1
     tm clean "$i" cmake --build "$SCRATCH/build-measure" -j"$(nproc)" > "$EV/build-clean-$i.log" 2>&1
     touch "$SRC/<代表的なheader>"
     tm incremental "$i" cmake --build "$SCRATCH/build-measure" -j"$(nproc)" > "$EV/build-incr-$i.log" 2>&1
   done
   ```
   `touch`はsourceの内容を変えないが、mtimeを変える。対象repositoryのmtime変更をuserが許可しない場合は、incremental buildの測定を省略し、理由を`decision-log.md`に書く。`build-times.csv`のexit列が0でない行は測定値に数えない。
   Qt 5.15（qmake、shadow build）:
   ```bash
   for i in 1 2 3 4 5; do
     rm -rf "$SCRATCH/build-measure" && mkdir -p "$SCRATCH/build-measure"
     tm clean "$i" sh -c 'cd "$1" && qmake "$2" && make -j"$(nproc)"' _ "$SCRATCH/build-measure" "$SRC/<project>.pro" > "$EV/build-clean-$i.log" 2>&1
   done
   ```
   どちらの構成でも、測り終えたらexit列が0の行だけを`measurements.csv`へ写す。判定には写した行を使う。
   ```bash
   awk -F, -v c="${COND:?}" -v ts="$(date -Iseconds)" '$3==0 && $5==c {m=($1=="clean")?"clean_build_time":"incremental_build_time"; print m ",s," $2 "," $4 "," c ",raw," ts}' "$EV/build-times.csv" >> "$EV/measurements.csv"
   ```
3. local/CI環境差を記録する。compiler、CMake、Qt、NinjaのversionをlocalとCI logで比較し、差を`environment.yaml`に書く。
   ```bash
   c++ --version | head -1
   cmake --version | head -1
   ninja --version
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   qtpaths --qt-version 2>/dev/null || qmake -query QT_VERSION
   ```
   差がある場合、CMake 3.19以降なら`CMakePresets.json`でconfigure optionを統一する案を書く。
4. testの実行時間とflaky testを測る。flakyの判定は他のPlaybookと同じN=20回の独立実行とし（N回fail 0回から言える上限は`quality/test-automation-framework.md`のquarantineの手順にある3/Nの式に従う）、実行時間はそのうち最初の5回の値を使う。
   ```bash
   for i in $(seq 1 20); do
     QT_QPA_PLATFORM=offscreen ctest --test-dir "$SCRATCH/build-measure" -j"$(nproc)" --output-on-failure \
       --output-junit "$EV/test-results-$i.xml" > "$EV/ctest-$i.log" 2>&1
   done
   grep -h -E 'tests passed|No tests were found' "$EV"/ctest-*.log
   ```
   `--output-junit`はCMake 3.21以降にある。`No tests were found!!!`なら「testなし」として記録し、passに数えない。offscreen QPAはdisplay無しで動くが、OpenGL/RHIのcontext、window activation、clipboard、実際のinput deviceに依存するtestは失敗するか挙動が変わる。offscreenで失敗したtestは、GUIの起動を`COMMON.md`に従って`vnc`に替え、同じ20回だけ再実行し、どちらでも20回中のpassとfailが混在するtestだけをflakyとして`evidence.md`に`test,fail数/20`の形で列挙する。offscreen固有の失敗は別に列挙する。flakyを見つけたら、`quality/test-automation-framework.md`のquarantineの手順で通常jobから外す案を`decision-log.md`に書く（適用は承認後）。
5. compile cacheの効果を測る。user既存のcacheとstatisticsを変えないため、`CCACHE_DIR`を`$SCRATCH`配下にする。ccacheが無い場合、installは承認を得てから行う。
   ```bash
   set -o pipefail
   export CCACHE_DIR="$SCRATCH/ccache"
   ccache --zero-stats
   cmake -S "$SRC" -B "$SCRATCH/build-ccache" -G Ninja -DCMAKE_CXX_COMPILER_LAUNCHER=ccache -DCMAKE_PREFIX_PATH=<Qt prefix>
   cmake --build "$SCRATCH/build-ccache" -j"$(nproc)" && rm -rf "$SCRATCH/build-ccache"
   cmake -S "$SRC" -B "$SCRATCH/build-ccache" -G Ninja -DCMAKE_CXX_COMPILER_LAUNCHER=ccache -DCMAKE_PREFIX_PATH=<Qt prefix>
   tm ccache_warm 1 cmake --build "$SCRATCH/build-ccache" -j"$(nproc)" > "$EV/build-ccache-warm.log" 2>&1
   ccache --print-stats | grep -E '^(direct_cache_hit|preprocessed_cache_hit|cache_miss)\b' | tee "$EV/ccache-stats.txt"
   ```
   2回目のbuild時間とhit数を`measurements.csv`へ書く（`condition=ccache_warm`）。`--print-stats`が無い古いccacheでは`ccache --show-stats`の出力を保存し、行名を`evidence.md`に書く。
6. artifactとreleaseのstepを確認する。CIがbuild成果物（installer、package、symbol file）を保存しているか、release手順がscript化されているかを`current-map.md`に書く。詳細な検証は`deployment/ci-cd-for-qt.md`と`deployment/qt-application-deployment.md`に委ねる。
7. 改善候補を列挙し、「削減できる待ち時間（分/週）」と「導入コスト（人日）」を見積もって並べる。候補はbuild cache、CI並列化、`CMakePresets.json`、static analysis、coding agent導入、qmakeからCMakeへの移行から選ぶ。static analysisの導入手順は`quality/static-analysis.md`、coding agentは`process/ai-assisted-qt-development.md`、CMake移行は`migration/qmake-to-cmake.md`に委ね、このPlaybookでは見積もりだけを行う。一度に全部置換しない。
8. 上位1〜2件をroadmapとして`decision-log.md`に書く。repositoryまたはCI設定へ適用する場合は、承認を得てから実行する。
9. 適用後、step 2・4・5と同じcommandで再測定し、`measurements.csv`へ`condition=after`で追記する。

## 判定基準
- pass: `current-map.md`に全stepの自動/manual、担当role、待ち時間（または「未測定」と理由）が書かれ、個人名が含まれない。
- pass: `measurements.csv`にbefore（各5回）があり、適用した改善にはafter（各5回）がある。
- pass: 適用した改善のafter中央値が、beforeの最小値より小さい。同分布なら偶然この順序になる確率は約8%（5回対5回で、小さい方から3つがすべてafterになる組合せ21/252）である。
- fail: after中央値がbefore最小値以上。改善を戻し、`decision-log.md`に記録する。
- fail: 改善後にtestが失敗する、またはflaky testが増えた（20回の独立実行でのfail数で比べる）。
- 未判定: CIのlogやjob時間、PR一覧にaccessできない。local測定のみで報告し、CI側と待ち時間を未検証と書く。
- 人が確認する3点:
  - `measurements.csv`の`clean_build_time`行で、beforeとafterが各5行あり、afterの中央値がbeforeの最小値より小さい。行数が5に満たない条件は、`build-times.csv`でexit列が0でない回を見る。
  - （PMが確認できる点）`decision-log.md`の改善候補の各行に「削減できる待ち時間（分/週）」と「導入コスト（人日）」があり、roadmapの順がその比の大きい順か、違う場合は理由がある。適用した改善に承認者の役割と日付があり、要約のbefore/afterの数字が`measurements.csv`の中央値と一致する。
  - `current-map.md`と`prs.json`に個人名と著者fieldが無い。

## 証拠
- `$EV`（`<evidence-root>/modernize-development-workflow/`）に保存する。
- `environment.yaml`: localとCIのcompiler、CMake、Qt、Ninja version。
- `evidence.md`: 実行したcommand、flaky testとoffscreen固有失敗の一覧、`test-results-<i>.xml`へのpath。
- `prs.json`: PR番号、作成時刻、merge時刻（著者を含めない）。
- `build-times.csv`、`ccache-stats.txt`、`ctest-<i>.log`、`test-results-<i>.xml`: 測定の生data。
- `measurements.csv`: build時間、test時間、ccache hit、CI時間、review待ち時間。
- `decision-log.md`: 改善候補の見積もり、採用順、却下理由、承認記録。
- `current-map.md`: 現状map。
- 必須: `environment.yaml`、`evidence.md`、`measurements.csv`、`decision-log.md`、`current-map.md`、`build-times.csv`。

### 根拠（source位置）
- 検証状況: command実行済み（bash 5.3の`tm`関数とPR待ち時間の集計をscratchで確認）。
- `gh pr list --json`のfield `number`、`createdAt`、`mergedAt`: gh 2.101.0の`gh pr list --json`のfield一覧。PR待ち時間のpython行は、scratchのsample JSON（90日以内2件、範囲外1件）で`2 21.0 36.0`を出すことを確認した。
- `tm`関数: bash 5.3で0.3秒のsleepに`clean,1,0,0.30`を出すことを確認した。
- `ccache --print-stats`の行名`direct_cache_hit`、`preprocessed_cache_hit`、`cache_miss`: ccache 4.14。
- `ctest --output-junit`: CMake 3.21以降。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: repository/CI設定の変更に承認が得られない。案を成果物として終える。
- 中断: baselineのばらつきが大きく（5回の最大と最小の差が中央値の20%超。20%は経験則による仮置き。userと合意して`decision-log.md`に書く）、効果を判定できない環境である。
- escalation: build systemの全面移行やmonorepo化など、architectureに影響する選択肢しか残らない。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 1〜3日（clean build・incremental build各5回とflaky判定N=20回の測定を、適用前後で2度行う）、人の指示と確認 4〜8時間（現状mapと改善候補の確認）、承認待ちの暦日 2〜10日（repositoryとCI設定の変更の承認）。clean build 1回の時間で大きく変わる（前後で計10回以上測る）。

## 成果物
- `COMMON.md`の報告8項目。
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論: 適用した改善で待ち時間が減ったか（減った／減らない／未適用）と確度。before/afterの中央値を1つ添える。
  2. この作業が証明しないこと: 測った回数（各5回）の範囲外、CIを測れなかった場合はその旨、未適用の候補の効果。
  3. 本番との環境差: localとCIのmachineの差、測定した期間と通常の負荷の差。
  4. 影響範囲: 変えたbuild、test、review、releaseのstep。製品の出荷物に影響するか（しない場合はその旨）。
  5. いつといくら: 改善候補ごとの「削減できる待ち時間（分/週）」と「導入コスト（人日）」（step 7）、外部費用（CI runner、tool）の要／不要／未確定。
  6. risk上位3: 例: 改善でtestが不安定になる、CI費用が増える、手順が変わり作業者が混乱する。
  7. 決めてほしいこと: 次に適用する改善（roadmapの上位）と、repositoryやCI設定を変える承認。判断者の役割と期限。
  8. 体制と次の報告日: 改善の担当、承認者、次の報告日（日付）。
- 現状map（`current-map.md`）。
- 改善roadmap（順序、見積もり、承認状況）。
- 導入後の指標（before/afterの`measurements.csv`要約）。

## 次のPlaybook
- CIが存在しないか壊れている場合は`deployment/ci-cd-for-qt.md`へ。`environment.yaml`と`current-map.md`を引き継ぐ。
- qmake projectでbuild時間がbottleneckなら`migration/qmake-to-cmake.md`へ。`measurements.csv`を引き継ぐ。
- static analysisを組み込む場合は`quality/static-analysis.md`へ。`environment.yaml`と`decision-log.md`の見積もりを引き継ぐ。
- coding agentを組み込む場合は`process/ai-assisted-qt-development.md`へ。`current-map.md`を引き継ぐ。
- flaky testが見つかった場合は`testing/investigate-test-failures.md`へ。flaky testの一覧を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
