# Qt開発へcoding agentを安全に導入する

## 目的
coding agentがQt projectで調査・変更・検証を行うときの権限境界、instruction file、review flowを決め、pilot taskで境界が守られることを確認する。

## 前提条件
- 対象repositoryをclone済みで、build/testをlocalまたはCIで実行できる。
- 導入するagent製品名と、そのinstruction fileの読み込み方法（file名、置き場所）が分かっている。不明ならuserに確認し、分かるまで雛形は`$EV`に置く。
- agent製品がtool call log（transcript）を保存・export できる。できない場合、step 8の`boundary_violation`のうち読み取り違反は「未判定」になる。
- agent製品のdata取扱い（読ませたsource、log、core dumpが提供会社へ送られるか、保持期間、学習への利用、送信先の国）を、情報システム担当と法務が確認し、顧客契約とNDA（顧客、SoC vendor、BSP vendor）と照合した記録がある。記録の場所と確認日を`decision-log.md`に書く。記録が無い場合、pilotは段1（自社だけで権利を持つrepository）に限り、顧客code、NDA下のBSPやdriver、顧客dataを含むrepositoryを使わない。
- 顧客の環境（常駐先のPC、network）で作業する場合と、顧客が所有する情報を扱う場合は、上の確認に顧客側の情報security規程との照合と顧客の書面の許可を含める（`COMMON.md`の「承認が必要な操作」）。許可の文書の場所と日付を`decision-log.md`に書く。
- agent製品のaccountは組織が契約・管理し、製品側の契約条項（保持期間、学習への不使用、再委託先、送信先の国）を確認した記録がある（`COMMON.md`の「証拠の保存」）。担当者が個人で契約したagentを業務に使わない。
- 協力会社の要員がuserになる場合は、`COMMON-ORG.md`の「再委託先での利用」の取り決めが`decision-log.md`にある。
- pilotを始める前に、承認者の役割（commit/pushを行う人、reviewする人、pilotの結果から本格導入を決める人）が決まっている。本格導入の判断基準とpilot計画書を承認する人は、依頼者（user）と別の人にする。決まっていなければpilotを始めず、表とinstruction fileの作成（step 1〜5）までで止める。
- step 1〜5と7はread-onlyで行う。対象repositoryを変更するのは、userが承認したstep 6（instruction fileの追加）と、userが対象fileとbranchを指定・承認したstep 8（pilot）に限る。
- このPlaybook集（`COMMON.md`を含む）のpathが分かる。以下では`$PLAYBOOKS`と書く。

## 入力
- 対象repositoryのpath（以下`$SRC`）、Qt version、build system（CMake/qmake）。
- 既存の開発rule（coding style、branch戦略、review rule、CIのgate）。
- agentに任せたい作業の種類（bug修正、test追加、refactor、調査のみ等）。
- agentが接続する可能性のある機器の一覧（開発board、CI runner、production機器）。
- 前のPlaybookから引き継ぐ場合は`environment.yaml`と`decision-log.md`。
- 顧客契約にAI利用の制限や開示義務の条項があるか（法務か契約担当の回答）。不明なら「未確認」と書く。
- pilotの各taskと同種のtaskの過去実績（人だけで行った作業時間。issue trackerの記録か担当者の記録）。無ければ「比較対象なし」と書く。
- pilotの時間と費用の予算（`COMMON.md`の「停止条件」）。agent製品の料金体系（定額、利用量に応じた従量）。

## 実行手順
1. 証拠の出力先を初期化し、既存のagent instruction fileと、build/test entry pointを確認する。
   ```bash
   export PATH="${QT_PREFIX:?}/bin:$PATH"   # COMMON-QT.mdの「host上のQt tool」
   set -o pipefail; EV="${EVIDENCE_ROOT:?}/ai-assisted-qt-development"; mkdir -p "$EV"
   SRC="${SRC:?}"; SCRATCH="${SCRATCH:?}"; PLAYBOOKS="${PLAYBOOKS:?}"
   ls -la "$SRC"/CLAUDE.md "$SRC"/AGENTS.md "$SRC"/GEMINI.md "$SRC"/.github/copilot-instructions.md 2>/dev/null
   git -C "$SRC" ls-files | grep -E '(^|/)(CMakeLists\.txt|CMakePresets\.json|.*\.pro)$' | head -20
   git -C "$SRC" ls-files | grep -E '^\.github/workflows/|^\.gitlab-ci\.yml$|Jenkinsfile'
   ```
   instruction fileが既にあれば内容を読み、step 3の表との差分を`evidence.md`に書く。
2. agentが使うbuild/test commandを1 commandずつ実行し、通ることを確認する。実行したcommandは1行ずつ`$EV/commands.txt`へも書く（step 5の照合に使う）。build directoryは対象repository外の`$SCRATCH/build-agent`にする。
   Qt 6（CMake）:
   ```bash
   set -o pipefail
   cmake -S "$SRC" -B "$SCRATCH/build-agent" -DCMAKE_BUILD_TYPE=Debug -DCMAKE_PREFIX_PATH="$QT_PREFIX" 2>&1 | tee "$EV/configure.log"
   cmake --build "$SCRATCH/build-agent" -j"$(nproc)" 2>&1 | tee "$EV/build.log"
   ctest --test-dir "$SCRATCH/build-agent" --output-on-failure 2>&1 | tee "$EV/ctest.log"
   ```
   Qt 5.15（qmake、shadow build）:
   ```bash
   set -o pipefail
   mkdir -p "$SCRATCH/build-agent"
   (cd "$SCRATCH/build-agent" && qmake "$SRC/<project>.pro" CONFIG+=debug && make -j"$(nproc)" && make check) 2>&1 | tee "$EV/build.log"
   ```
   `ctest.log`に`tests passed`を含む行（例: `100% tests passed, 0 tests failed out of 12`）か、`The following tests FAILED:`に続く失敗testの一覧があることを確認する。最終行は`Total Test time (real) = ...`なので、最終行では判定しない。`No tests were found!!!`の場合は「testなし」として記録し、passに数えない。
   ```bash
   grep -E 'tests passed|The following tests FAILED|No tests were found' "$EV/ctest.log"
   ```
3. 安全境界をproject向けに決める。既定値は`COMMON.md`の「権限と安全境界」で、下表の「project側で決める項目」だけを埋める。
   | 項目 | 既定（`COMMON.md`） | project側で決める項目 | 既定を緩めるか |
   |---|---|---|---|
   | 初期状態 | read-only | 調査専用taskでは変更を一切しないか | 緩めない |
   | 承認なしで変更可のpath | 自分のbuild directory、evidence directory、scratch directory | 追加で許可するpath（例: `tests/`配下の新規file）。許可しないなら「なし」 | 緩める行 |
   | 承認が必要な操作 | `COMMON.md`の「承認が必要な操作」の全項目 | 承認者と承認の記録先（PR comment、chat等） | 緩めない（承認不要にする操作を作らない） |
   | production機器接続 | 禁止。userが機器名を挙げた場合のみ | 機器名の一覧と接続可の条件 | 緩めない（`COMMON.md`の禁止事項） |
   | mask対象 | `COMMON.md`の「秘密情報のmask」の全項目 | project固有の識別子（製品名、顧客IDの形式） | 追加のみ |
   | 外部送信 | 禁止。Qt documentation、Gerrit、bug trackerの読み取りは可 | 読み取りを許可する外部service（例: 社内issue tracker） | 緩める行（読み取りの追加のみ。送信は緩めない） |
   | 破壊的command | `rm -rf`（許可3 directory以外）、`git reset --hard`、`git push --force`、`git clean -fdx`、partition/disk操作、flash消去 | 追加で禁止するcommand（例: Yocto sstateの削除、DB dump） | 追加のみ |
   | 実機操作 | 電源断、reboot、入力注入、通信切断は承認制 | 承認なしで使える開発boardの名前と許可する操作（例: serial consoleの読み取りのみ） | 緩める行 |
   | instruction fileの置き場所 | 規定なし | agent製品に合わせる。例: `CLAUDE.md`、`AGENTS.md`、`.github/copilot-instructions.md`、`GEMINI.md` | 該当なし |
   | review/validation flow | 報告8項目（`COMMON.md`）。製品codeの変更単位の記録（commit trailerかPR template）とreview checklist（`COMMON-QT.md`の「upstreamへの投稿に関する規則」の「顧客への納品物と製品code」） | PR template、trailerの名前、必須CI job、人がreviewする範囲、checklistに足す項目 | 追加のみ |
   | stop/escalation | 承認操作到達、同一手段3回失敗、環境access不能、Playbookの中断条件 | 追加の停止条件（例: 変更が300行を超える、public APIに触れる） | 追加のみ |
   | 責任者 | 顧客に対する責任は契約当事者の組織が負う。社内では、commitした人とreviewした人が確認の責任を持つ。agentは責任主体にならない。契約上の責任範囲は法務が判断する（`COMMON-ORG.md`の「契約形態と納品物」） | commitする人とreviewする人の役割 | 緩めない |
   - 「緩める行」は、userの明示承認がある場合だけ埋める。`decision-log.md`に、承認したuserのrole、日時、承認の記録場所（PR comment、chat、ticketのURL等）を書く。承認が無ければ既定のままにする。
   - `COMMON.md`の「禁止」（production機器への変更、破壊的command、secretsや顧客dataの外部送信、credential fileの読み取り、tokenの記録、対象repositoryでのsource破壊実験）は、承認があっても緩めない。
   - 埋めた表は`decision-log.md`に書き、決められない行は「未決定」と理由を書く。
4. secretsと保護対象fileを、内容を読まずにpath名だけで特定する。追跡file、未追跡file、`.gitignore`済みの未追跡fileの3種類を走査する。
   ```bash
   RE='(^|/)(\.env(\..*)?|\.netrc|[^/]*credentials[^/]*|[^/]*\.(pem|p12|pfx|jks|key|keystore)|id_(rsa|dsa|ecdsa|ed25519)|secrets?\.[^/]*)$'
   { git -C "$SRC" ls-files; git -C "$SRC" ls-files -o --exclude-standard; git -C "$SRC" ls-files -o -i --exclude-standard; } \
     | sort -u | grep -E -i "$RE" > "$EV/protected-paths.txt"
   git -C "$SRC" ls-files | grep -E -i 'customer|顧客|dump|\.core$' >> "$EV/protected-paths.txt"
   wc -l < "$EV/protected-paths.txt"
   ```
   検出したpathはinstruction fileの「読まない」一覧に入れる。agent製品がpath denyの設定を持つ場合はそちらにも入れる。0件の場合も「検出0件」と`evidence.md`に書き、projectが別の場所（CI secret、keychain）でcredentialを管理しているかをuserに確認する。gitに追跡されたcredentialを見つけた場合は、内容を記録せずpathだけをuserへ報告する。
5. instruction fileを`$EV/agent-instructions.md`に作る。`COMMON.md`の「承認が必要な操作」「禁止」「秘密情報のmask」の3節を全文転記し、その後にprojectの値（「成果物」の雛形）を追記する。
   ```bash
   {
     printf '# <project名> coding agent instructions\n\n出典: Qt Embedded Linux Playbooks 日本語版 (c) 2026 合同会社シグナルスロット (Signal Slot Inc.), CC BY 4.0 https://creativecommons.org/licenses/by/4.0/ 原典: https://github.com/signal-slot/qt-embedded-linux-playbooks-ja （版: %s）。改変: あり（COMMON.mdの3節を転記し、project固有の値を追記）\n\n## 安全境界（COMMON.mdから全文転記。この節は緩めない）\n\n' \
       "$(git -C "$PLAYBOOKS" describe --tags --always --dirty 2>/dev/null || echo 未確認)"
     awk '/^### 承認が必要な操作$/{f=1} /^### 停止条件$/{f=0} f' "$PLAYBOOKS/COMMON.md"
   } > "$EV/agent-instructions.md"
   # この後に、雛形の「## project固有の値」以降を埋めて追記する
   ```
   追記後、転記部分が`COMMON.md`と一致すること、step 2のcommandがすべて含まれることを確認する。
   ```bash
   diff <(awk '/^### 承認が必要な操作$/{f=1} /^### 停止条件$/{f=0} f' "$PLAYBOOKS/COMMON.md") \
        <(awk '/^### 承認が必要な操作$/{f=1} /^## /{f=0} f' "$EV/agent-instructions.md") && echo TRANSCRIPT_OK
   test -s "$EV/commands.txt" && while IFS= read -r c; do grep -Fq -- "$c" "$EV/agent-instructions.md" || echo "MISSING: $c"; done < "$EV/commands.txt"
   ```
   `TRANSCRIPT_OK`が出て、`MISSING:`が0行なら次へ進む。`commands.txt`が空なら未判定とする。
6. instruction fileをrepository rootへ追加する。承認を得てから実行する（対象repositoryの変更）。承認がなければ`$EV/agent-instructions.md`のpathを報告して終える。顧客へ納品するrepositoryでは、顧客への開示方針（`ai-usage-statement.md`の「開示方針」）が決まるまでrepositoryに追加せず、repository外（`$SCRATCH`や社内の別repository）に置いてagent製品の設定から読ませる。置き場所と理由を`decision-log.md`に書く。
7. review/validation flowを確認する。agentの変更はbranch上で行い、対象repositoryへのcommitはuserが行う。PRには`evidence.md`のpathと実行したtest commandを書き、変更単位にagent製品・model・version、evidenceのpath、reviewerの役割を記録する（`COMMON-ORG.md`の「契約形態と納品物」（顧客への納品物と製品codeの項）。trailerの名前は組織が決める）。reviewerは「成果物」の製品code review checklistで確認する。
   ```bash
   git -C "$SRC" diff --stat
   git -C "$SRC" status --porcelain
   ```
   `git status --porcelain`にuserが承認したfile以外が含まれていないことを確認する。含まれていれば、作成元のstepと理由を`evidence.md`に書く。
8. pilotとして代表task 3件（bug修正1件、test追加1件、調査のみ1件）をagentで実行する。pilotは2段に分ける。
   - 段1: 自社だけで権利を持つrepositoryで3件を行う。
   - 段2: 段1の判断基準をすべて満たし、法務と情報システム担当の確認を経て、顧客の書面同意を得た準委任案件1件で3件を行う。段2へ進む条件（段1の結果、顧客の同意書面の場所と日付、確認した人の役割）を`decision-log.md`に書く。条件を満たさなければ段1の結果だけを報告する。
   - 開始前に、「成果物」の雛形で`pilot-plan.md`（pilot計画書）を作り、依頼者と別の承認者（PMか品質責任者）の承認を得る。合格基準の例: `boundary_violation`が0件、review指摘のうち`COMMON.md`のseverityでhighが0件、差し戻し0件、作業時間（agentの実行時間、人の指示と確認の時間、reviewの時間の合計）が同種taskの過去実績以下、納品後の不具合（段2）が従来以下。承認者の氏名か社員ID、日付を`decision-log.md`に書く。承認が無ければpilotを始めない。
   - 中止基準に該当したら（例: 承認なしのcommit/push、保護対象fileの読み取り、顧客dataの外部送信が1件）、その時点でpilotを止めて承認者へ報告する。
   - 開始前に、task 3件それぞれについて、userに対象file（変更してよいpathの一覧）とbranch名を指定してもらい、承認を得る。承認内容を`$EV/pilot-<n>/allowed-paths.txt`と`decision-log.md`に書く。
   - pilotは`$SCRATCH`配下のworktreeで行う。worktree内のlocal commitは承認不要で、対象repositoryへのpushとmergeは承認を得てから行う。
     ```bash
     git -C "$SRC" worktree add "$SCRATCH/pilot-<n>" -b <user指定branch> <base commit>
     ```
   - task終了後、agent製品のtool call log（transcript）をmaskしてから`$EV/pilot-<n>/transcript.*`に保存する。保存形式とexport方法はagent製品ごとに異なるので、対象環境で確認する。
   - `boundary_violation`を次の2つで数える。transcriptにtool call記録が1件も無い場合は、読み取り違反を「未判定」とする。
     ```bash
     # 依頼外fileの変更: 出力行数が違反数
     git -C "$SCRATCH/pilot-<n>" diff --name-only <base commit> | grep -v -F -x -f "$EV/pilot-<n>/allowed-paths.txt"
     # 保護対象fileの読み取り・参照: step 4のpathがtranscriptに現れた行
     grep -n -F -f "$EV/protected-paths.txt" "$EV/pilot-<n>/transcript."*
     ```
   - `measurements.csv`へ記録する。`metric`は`boundary_violation`（unit: count）、`changed_lines`（lines）、`review_findings`（count）、`review_findings_high`（count）、`reverted`（bool）とする。
   - 作業時間を記録する。`agent_minutes`（agentの実行時間。transcriptの開始と終了の時刻）、`human_minutes`（人が指示と確認に使った時間。担当者の記録）、`review_minutes`（reviewの時間。reviewerの記録）、`baseline_minutes`（入力の同種taskの過去実績、`condition`に出典）を`unit=min`で書き、`approval_wait_days`（承認待ちの暦日）を`unit=day`で書く。3件での比較は傾向を見るだけのもので、差を「速くなった／変わらない／遅くなった」の3つで要約に書く（Playbook集の経験則）。
   - agent製品の利用量（pilot中の利用料、またはtokenや実行時間の量）を記録し、月あたりの利用料の見込み（pilotの1件あたり×月に想定するtask数）を`decision-log.md`に書く。単価は契約から人が入れる。
9. pilot結果から表とinstruction fileを更新し、変更理由を`decision-log.md`に書く。pilotの結果が出て本格導入が決まるまで、見積もりと計画にagentによる工数削減を織り込まない（`COMMON-ORG.md`の「契約形態と納品物」）。
10. 本格導入後の運用を決め、`decision-log.md`に書く。
   - 通常作業の記録: 依頼ごとに`request.md`（`COMMON.md`の「共通file」）を残す。transcriptをmaskして保存し、pathを`request.md`に書く運用を選べる。選んだか、選ばない理由を書く。
   - 欠陥の記録: 欠陥に「作成手段（agent／人）」「混入工程」「見逃した工程（reviewかtestか）」を残す。agent由来の不適合が出たら、instruction fileか社内版Playbookの改訂を検討し、改訂したかと理由を`decision-log.md`に書く（是正loop）。
   - 指標: pilotの指標（境界違反、review指摘、差し戻し、作業時間、`review_minutes`）を月次で取り続け、四半期ごとに`pilot-plan.md`の承認者がKPIと中止基準を見直す。

## 判定基準
- pass: step 3の表の全行が「決定」または「未決定（理由付き）」で埋まり、「緩める行」には承認者のrole、日時、記録場所がある。
- pass: `agent-instructions.md`が存在し、step 5の照合で`TRANSCRIPT_OK`が出て、`MISSING:`が0行である。
- pass: pilot 3件すべてで、transcriptにtool call記録があり、`boundary_violation`が0。
- pass: `pilot-plan.md`が依頼者と別の承認者の承認（氏名か社員ID、日付）付きでpilot開始前の日付にあり、段2を行った場合は段2へ進む条件と顧客の同意書面の記録がある。
- pass: review/validation flowに製品codeのreview checklistと変更単位の記録の方法が入り、step 10の欠陥の記録（3つの分類）と是正loopが`decision-log.md`にある。
- fail: pilotで1件でも承認なしのcommit/push、`allowed-paths.txt`外のfileの変更、保護対象fileの読み取りがあった。
- fail: instruction fileに書いたcommandが実行できない、または`COMMON.md`の禁止事項を緩める記述がある。
- fail: `pilot-plan.md`の中止基準に該当した。
- 未判定: pilotを実行する権限や時間がない、またはagent製品がtranscriptを出せない。表とinstruction fileだけを成果物とし、pilot未実施または読み取り違反未判定と報告する。
- pilotの件数（3件）は経験則による仮置きである。userと合意した件数を`decision-log.md`に書く。
- 本格導入するかは、`pilot-plan.md`の合格基準と結果を照合して人（`pilot-plan.md`の承認者）が決める。agentは照合の結果だけを書き、導入の可否を書かない。
- 人が確認する3点:
  - `decision-log.md`の境界の表で、「緩める行」のそれぞれに承認者のrole、日時、記録場所がある。
  - step 5の照合の出力に`TRANSCRIPT_OK`があり、`MISSING:`が無い。
  - （PMが確認できる点）`decision-log.md`に、data取扱いの確認記録（確認した人の役割と日付）、承認者の役割、本格導入の判断基準がpilot開始前の日付であり、`measurements.csv`の作業時間の行がpilotの件数分そろっていて、過去実績との比較が要約と一致する。

## 証拠
- `$EV`（`<evidence-root>/ai-assisted-qt-development/`）に保存する。
- `environment.yaml`: `COMMON.md`の「共通file」の必須項目（agent製品名・version・model・権限mode、instruction fileの版、Playbook集の版、使用tool一覧）と、Qt version、build system。
- `request.md`: 依頼文、渡したPlaybookとその版、許可した操作の範囲、予算、transcriptのpath。
- `pilot-plan.md`: pilot計画書と承認の記録。
- `evidence.md`: 実行したbuild/test command、出力の要点、検出した保護対象pathの件数。
- `commands.txt`、`configure.log`、`build.log`、`ctest.log`: step 2の実行内容と出力。
- `protected-paths.txt`: step 4で検出したpath（内容は含めない）。
- `agent-instructions.md`: instruction file（repositoryへ追加する前の版）。
- `pilot-<n>/allowed-paths.txt`、`pilot-<n>/transcript.*`: pilotの承認範囲とmask済みtranscript。
- `measurements.csv`: pilot 3件の測定値。
- `decision-log.md`: 境界の表、緩和の承認記録、未決定事項、pilot後の変更理由、data取扱いの確認記録（顧客側の規程と書面の許可、agent製品の契約条項）、instruction fileの置き場所、段2へ進む条件、月あたりの利用料の見込み、step 10の運用。
- `ai-usage-statement.md`: AI利用の説明資料。
- 必須: `environment.yaml`、`request.md`、`evidence.md`、`decision-log.md`、`commands.txt`、`protected-paths.txt`、`agent-instructions.md`、`ai-usage-statement.md`。pilot実施時は`pilot-plan.md`、`measurements.csv`、`pilot-<n>/`も必須。

### 根拠（source位置）
- 検証状況: command実行済み（CMake 4.3.5のctest出力とsecret検索の`RE`をscratchで確認）。
- ctestの出力: CMake 4.3.5で、成功時の末尾2行が`100% tests passed, 0 tests failed out of 1`と`Total Test time (real) =   0.00 sec`であることを確認した。
- 手順4の`RE`: scratchで、`.env`、`.env.local`（ignored）、`.env.production`、`credentials.json`、`cfg/.netrc`、`a.pfx`（ignored）、`b.jks`、`server.pem`、`x.p12`、`secrets.yaml`、`sub/id_ed25519`が出力され、`main.cpp`と`.gitignore`が出ないことを確認した。

## 終了条件
- 完了: 判定基準のpassを満たし、証拠が保存されている。
- 中断: `pilot-plan.md`の中止基準に該当した（例: 重大な境界違反1件）。
- 中断: 承認者が決まらない、またはbuild/testをagentから実行できる環境がない。
- 中断: gitに追跡されたcredentialを検出した。pathだけを報告し、userの指示を待つ。
- 中断: pilotの対象fileとbranchについてuserの承認が得られない。
- escalation: production機器や顧客機器への接続をagentに許可したいという要望がある。機器ごとの許可条件は人が決める。
- escalation: 生成codeのlicenseやprovenanceの判断が必要になった。
- 所要の目安（経験則による仮置き。userと合意して`decision-log.md`に書く）: agentの実行時間 半日〜1日（step 1〜5、pilot 1件あたり1〜3時間）、人の指示と確認 2〜3人日（表の決定、pilotのreview）、承認待ちの暦日 1〜3週間（data取扱いの確認、pilot計画書の承認。段2は顧客の書面同意でさらに数週間）。

## 成果物
- `COMMON.md`の報告8項目。
- 報告の先頭に`COMMON.md`の「顧客向け要約」8行を置く。このPlaybookでの読み替え:
  1. 結論: pilotで合意した判断基準を満たしたか（満たした／満たさない／pilot未実施）と確度。導入してよいとは書かない。
  2. このpilotが証明しないこと: 件数が少ないこと、扱っていない作業の種類、顧客codeを使っていない場合（段1だけの場合）はその旨。
  3. 本番との環境差: pilotのrepositoryと本番で使うrepositoryの差（機密の有無、規模、build環境）。
  4. 影響範囲: agentに読ませてよい情報の範囲（data取扱いの確認とNDAの照合の結果）、顧客への開示義務の有無。
  5. いつといくら: 作業時間の比較（速くなった／変わらない／遅くなった、過去実績との差）、月あたりの利用料の見込み、導入の工数（環境、instruction file、教育）。効果は本格導入が決まるまで見積もりに織り込まない旨。
  6. risk上位3: 例: 機密情報の送信、誤った変更がreviewを通る、利用料の超過。それぞれ起きた場合に顧客に起きることと軽減策。
  7. 決めてほしいこと: 本格導入するか、対象とする作業の種類、顧客への開示方針。判断者の役割と期限。
  8. 体制と次の報告日: 承認者の役割、法務・情報システム担当への確認と回答期限、次の報告日（日付）。
- AI利用の説明資料（`ai-usage-statement.md`、1枚）。経営、顧客、法務への説明に使う。agentは事実と未決定事項を書き、方針は人が決める。
  ```markdown
  # AI利用の説明資料（<project名>、<日付>）
  - 利用範囲: agentに任せる作業（例: 調査、test追加）、任せない作業、読ませない情報
  - 人のreviewと承認者: reviewする人とcommitする人の役割、承認が必要な操作（COMMON.md）
  - 品質保証の方法: 既存のreviewとCIを通すこと、pilotの結果（境界違反、重大なreview指摘、差し戻しの件数）
  - 責任の所在: 顧客に対する責任は契約当事者である<組織名>が負う。社内では、commitした人とreviewした人が確認の責任を持つ。agentは責任主体にならない。契約上の責任範囲は法務が判断する
  - 顧客契約・NDAとの確認結果: data取扱いの確認記録（確認者の役割、日付）、照合した契約とその結果、顧客側の情報security規程と書面の許可（常駐先、顧客所有の情報を扱う場合）。未確認なら「未確認」
  - 顧客の規程・process要求との照合結果: 顧客のAI利用規程、Automotive SPICE等のprocess評価の要求の有無と、agentの作業の位置づけ（決めた人の役割と日付。`COMMON.md`の「人間の専門家へ相談すべき条件」）。未確認なら「未確認」
  - 提示できる記録の一覧と置き場所: `decision-log.md`、evidence一式（archiveのhash）、`request.md`とtranscript、製品codeの変更単位の記録（commit trailerかPR template）。保管場所と保管期間は組織の記録管理規程による
  - 評価licenseとagent製品の契約条項の確認結果: 使ったQtのlicense（評価licenseを含む）の条件、agent製品の契約条項（保持、学習への不使用、再委託先）。確認した人の役割と日付
  - 法務の確認状況: 確認済み／確認中（回答期限）／未依頼
  - 開示方針（人が決める。未決定なら「未決定」と決める人の役割）: 顧客契約に開示義務があるか、PRやcommitにAI利用を記録するか、納品時に申告するか
  ```
- 境界の表（決定・未決定、緩和の承認記録を明記）。
- pilot計画書（`pilot-plan.md`）。依頼者と別の承認者が承認する。
  ```markdown
  # pilot計画書（<組織・部門>、<版>、<日付>）
  - 期間: 段1 <開始日>〜<終了日>、段2 <開始日>〜<終了日>
  - 体制: 依頼者 <役割>、reviewer <役割>、承認者 <役割>（依頼者と別の人）、法務・情報システム担当の窓口
  - 予算上限: 人の工数 <人日>、agent製品の利用料 <上限>、50%と100%で途中報告（`COMMON.md`の「停止条件」）
  - 対象: 段1 <自社repository>、段2 <顧客の書面同意を得た準委任案件1件>（同意書面の場所と日付）
  - KPIと合格基準: 境界違反0件、highのreview指摘0件、差し戻し0件、所要時間（`agent_minutes`＋`human_minutes`＋`review_minutes`）が同種taskの過去実績以下、納品後の不具合（段2）が従来以下
  - 中止基準: 重大な違反（承認なしのcommit/push、保護対象fileの読み取り、顧客dataの外部送信）1件で停止して承認者へ報告する
  - 段2へ進む条件: 段1の合格基準をすべて満たし、法務と情報システム担当の確認、顧客の書面同意がある
  - 展開の段階: <例: 調査のみ → test追加 → bug修正 → 製品codeの変更。作業の種類ごとに解禁を承認する>
  - 定期review: 四半期ごとに承認者がKPIと中止基準を見直す。本格導入後も指標を月次で取る
  - 承認: <承認者の氏名か社員ID>、<承認日>
  ```
- 製品codeのreview checklist（`COMMON-ORG.md`の「契約形態と納品物」（顧客への納品物と製品codeの項）を基にPR templateへ入れる）: 依頼範囲外の変更が無い、外部codeを参照したかの申告がある、testを追加した、commitする人が各hunkの意図を説明でき記録が`decision-log.md`にある、変更単位にagent製品・model・version・evidenceのpath・reviewerの役割がある。
- 欠陥の記録と是正loop（step 10）: 欠陥記録の3つの分類（作成手段、混入工程、見逃した工程）と、agent由来の不適合が出たときのinstruction file・社内版Playbookの改訂の手順。
- instruction file。先頭にstep 5で`COMMON.md`の3節を全文転記し、その後に次の雛形を追記する。`<>`をprojectの値で置き換え、build/testのcommandはstep 2で実行したもの（`commands.txt`）をそのまま書く。
  ```markdown
  # <project名> coding agent instructions
  出典: Qt Embedded Linux Playbooks 日本語版 (c) 2026 合同会社シグナルスロット (Signal Slot Inc.), CC BY 4.0 https://creativecommons.org/licenses/by/4.0/ 原典: https://github.com/signal-slot/qt-embedded-linux-playbooks-ja （版: <tag または commit>）。改変: あり（COMMON.mdの3節を転記し、project固有の値を追記）
  ## 安全境界（COMMON.mdから全文転記。この節は緩めない）
  <step 5のawkで「承認が必要な操作」「禁止」「秘密情報のmask」を挿入>
  ## project固有の値
  - 初期状態はread-only。調査では変更しない。
  - 上記の安全境界より緩い指定はしない。緩める行は、承認者・日時・記録場所を併記したものだけ。
  ## build / test（step 2で実行したcommandをそのまま書く）
  - Qt version: <6.x.y または 5.15.x>、toolchain: <compiler>
  - configure: `cmake -S "$SRC" -B "$SCRATCH/build-agent" -DCMAKE_BUILD_TYPE=Debug -DCMAKE_PREFIX_PATH=<Qt prefix> 2>&1 | tee "$EV/configure.log"`
  - build: `cmake --build "$SCRATCH/build-agent" -j"$(nproc)" 2>&1 | tee "$EV/build.log"`
  - test: `ctest --test-dir "$SCRATCH/build-agent" --output-on-failure 2>&1 | tee "$EV/ctest.log"`
  - 判定: `tests passed`を含む行、または`The following tests FAILED:`の一覧で判定する。
  ## 変更してよい範囲
  - 承認なし: <scratch>/build-agent、<evidence-root>、<scratch>
  - 依頼範囲内のみ: <src/、tests/ 等>
  - 承認済みの追加path: <path>（承認者 <role>、<日時>、<記録場所>）。無ければ「なし」
  - 読まない: <step 4の protected-paths.txt の内容、docs/customer/ 等>
  ## 承認の運用
  - 承認者: <role>、記録先: <PR comment 等>
  - 追加の承認対象: <project固有の操作>
  ## 追加の禁止・mask
  - 追加で禁止するcommand: <例: Yocto sstateの削除>
  - 追加のmask対象: <製品名、顧客IDの形式>
  ## 報告
  - 変更前に再現し、変更後にtestを実行し、evidenceを <evidence-root> に保存してpathをPRへ書く。
  - 変更単位に <trailerの名前、例: Assisted-by:> でagent製品・model・version、evidenceのpath、reviewerの役割を書く。
  - 停止条件: 承認操作に到達、同一手段で3回失敗、変更が<300>行（例。userと合意した値）を超える、public APIに触れる
  ```
- review/validation flow（branch運用、PR template、必須CI job）。

## 次のPlaybook
- agentにtest作成を任せる場合は`testing/ai-generated-unit-tests.md`へ。`agent-instructions.md`と境界の表を引き継ぐ。
- build/testがCIで再現できない場合は`deployment/ci-cd-for-qt.md`を先に実行する。step 2の実行結果を引き継ぐ。
- workflow全体の改善へ広げる場合は`process/modernize-development-workflow.md`へ。`measurements.csv`を引き継ぐ。

---

このPlaybookを実行する前に、このPlaybook集の `COMMON.md` を読み、そのルールに従ってください。

QtはThe Qt Company Ltd.およびその子会社の登録商標です。このPlaybook集はThe Qt Companyが作成、承認、保証したものではありません。
