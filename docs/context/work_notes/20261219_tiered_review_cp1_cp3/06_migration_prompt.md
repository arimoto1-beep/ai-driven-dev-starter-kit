# 分岐済みの利用環境への移植用プロンプト

作成日: 2026-12-19（2026-12-20 に、最終実装に合わせて全体を見直した）

> **対象の版:** 第5回独立レビューで GO となった最終実装（改訂C案と、第4回レビューの指摘 F-08・F-09 の修正を含む）。
> 判断シート、例外操作（`--proceed-to-full-review` / `--override-reason`）、`pre_tier_not_passed`、
> 事前レビューの合否（`result` を AI が書く方式）は、**最終実装には存在しません。** 移植先にも作らないでください。
> 仕様の正本は、移植元の `docs/rules/project/70_feature_loop.md`「多段階レビュー」です。この文書と食い違う場合は、正本を優先してください。

**この文書は、このキットから分岐して運用している環境へ、多段階レビュー（CP1・CP3）を移植するときに、移植先で作業する AI へ渡す指示文です。** 正式な task プロンプト（`prompts/`）ではありません。移植先の事情に合わせて、人間が書き換えて使ってください。

- 移植元: `ai-driven-dev-starter-kit`（多段階レビューを入れた版）
- 前提: 移植先が、gate 境界の第1段階（コミット `74157ce` 相当。runner ロック、保護対象、新しい Gate記録の検証 V0〜V10）を取り込み済みであること
- **移植先が `74157ce` より前の版から分岐している場合、このプロンプトは使えません。** 先に第1段階の移植が必要です（下の「着手前の確認」で停止します）

---

## 使い方

1. 移植元のレビュー用 ZIP と差分（`git_diff_HEAD.patch`、`untracked_files.patch`）を、移植先の AI が読める場所に置く
2. 下の「プロンプト本文」の `<...>` を埋める
3. 移植先のリポジトリで、AI へ渡す
4. **AI は第1段階（調査と計画）で必ず停止します。** 人間が計画を承認してから、第2段階へ進めてください

---

## プロンプト本文

```text
このリポジトリへ、「CP1・CP3 の多段階レビュー」を移植してください。

移植元の資料:
- 差分（既存ファイルの変更）: <git_diff_HEAD.patch のパス>
- 差分（新規ファイル）: <untracked_files.patch のパス>
- 移植元の全体（参照用）: <展開した ZIP のパス>

このリポジトリは、移植元から分岐して独自に変更されています。
差分をそのまま適用（git apply）しないでください。必ず内容を読み、このリポジトリの現状に合わせて移植します。

作業は2段階で行います。第1段階の報告の後は、人間の承認を待って停止してください。

## 着手前の確認（1つでも満たさなければ、何も変更せずに停止して報告する）

1. AGENTS.md と docs/rules/project/00_project_policy.md を読む
2. tools/feature_runner.py に、次がすべて存在することを確認する
   - RunnerLock クラスと write_record メソッド
   - PROTECTED_GATE_RECORDS / PROTECTED_DIRS / PROTECTED_FILES
   - validate_new_record（V0〜V10）
   - write_runner_record
   存在しない場合、このリポジトリは前提の版より古い。移植せずに報告する
3. git status が clean であること（未コミットの変更がある場合は報告して停止）
4. 既存のテストを実行し、結果を記録する（移植前の基準。失敗があれば、その内容を報告に含める）
5. 実行中の runner がないこと（.feature_runner.lock/ が存在しないこと）

## 第1段階: 調査と計画（ファイルを変更しない）

移植元の差分と、このリポジトリの現状を比較し、次を報告してください。

A. ファイルごとの移植方針
   - 新規ファイル（そのまま追加できるか、このリポジトリに合わせた変更が必要か）
       tools/review_tiers.py
       prompts/prereview_stage.md
       docs/templates/review_tier_draft_template.md
       tests/tools/test_review_tiers.py
   - 既存ファイルの変更（移植元の変更箇所ごとに、このリポジトリの該当箇所が
     「同じ」「変更されている」「存在しない」のどれか）
       tools/feature_runner.py
       tools/cp3_review_html.py（pytest の起動直後に pid を通知する引数の追加。機械チェックの保護に使う）
       tools/claude_cost.py（このリポジトリに無ければ、費用集計は移植対象外として報告する）
       prompts/review_stage.md
       prompts/run_stage.md
       docs/templates/gate_record_template.md
       docs/rules/project/70_feature_loop.md
       docs/rules/project/10_document_structure.md
       docs/rules/project/15_document_templates.md
       docs/rules/project/20_workflow.md
       docs/rules/project/50_ai_permissions.md
       tools/README.md / prompts/README.md / docs/templates/README.md
   - 移植しないもの（スターターキット本体の保守用。移植先の運用で必要かは人間が決める）
       KNOWN_ISSUES.md、docs/kit_issues/、docs/context/kit_development/、docs/context/work_notes/、
       README.md・docs/README.md・docs/context/README.md のうち、上記への案内の行

B. このリポジトリ固有の差異と、その影響
   - stages / human_gates / spec_stage が既定（CP1, G1, G2, CP3）と違う場合
     → 多段階レビューの対象は「仕様 stage」と「最後の stage」だけ。それ以外には設定できない
   - stage_<最後の stage>_artifacts の内容
     → 機械チェックの pytest は、ここに書かれたテストファイルだけを実行する。
       テストファイルが含まれていない場合、機械チェックは「判定不能」で必ず停止する
   - 仕様書テンプレート（docs/templates/20_spec_template.md）の場所と見出し
     → CP1 の機械チェックは、このテンプレートの「## 」見出しがすべて残っていることを確認する。
       テンプレートの場所や見出しの運用が違う場合は、合否の項目を見直す必要がある（人間判断）
   - 要求 ID の形式が REQ-001 と違う場合（人間判断）
   - 検証コマンドが python -m pytest と違う場合（人間判断）
   - prompts/review_stage.md と prompts/run_stage.md が、このリポジトリで書き換えられている場合
   - Gate記録テンプレートの front matter が違う場合
     → 移植元は review_flow と pre_findings を追加している。本文には「事前レビューからの申し送り」の節と、
       正式な FINDING を書く「## FINDING」の節が必要（runner は、採用先の FINDING をこの節の中だけで探す）
   - Gate記録の FINDING の見出し（### F-001）と状態の行（| 状態 | <値> |）の書き方が違う場合
     → 申し送りの検証（V11）は、この書き方を前提にしている（人間判断）
   - 保護対象の一覧が違う場合

C. 人間に判断してほしいこと（AI が決めない）
   - 上の B で「人間判断」とした事項
   - 移植元と矛盾する、このリポジトリ固有のルール
   - 移植しない部分を作る場合、その範囲

D. 移植の手順と、各手順の後に実行する確認

ここで停止し、人間の承認を待ってください。

## 第2段階: 移植（人間が計画を承認した後）

次の順序で行ってください。順序には理由があります（途中で止まっても、既存の動作を壊さないため）。

1. tools/review_tiers.py を追加する
2. tools/feature_runner.py を変更する
3. tests/tools/test_review_tiers.py を追加し、既存のテストと合わせて全件実行する
   → 既存のテストが、移植前と同じ結果であること
4. prompts/prereview_stage.md と docs/templates/review_tier_draft_template.md を追加する
5. prompts/review_stage.md、prompts/run_stage.md、docs/templates/gate_record_template.md を変更する
6. docs/rules/ と各 README を変更する
7. tools/claude_cost.py を変更する（存在する場合）
8. テストを全件実行する

最終実装の要点（移植の結果が、これと同じ動作になること）:

- 多段階にするのはレビューであり、Gate ではない。CP1・CP3 の意味、人間の停止・再開・承認の方法は変えない
- 事前レビューAIは合否を書かない。指摘ごとに状態（未対応 / 対応済み / 取り下げ）と対応先（stage内 / 上流の stage 名 / 人間判断）を書く。
  結果（PASS / FINDINGS / CARRIED）は runner が導く
- 事前レビューでは止めない。stage内 の指摘は Worker に直させ、残った未対応の指摘は、未検証の情報として本格レビューへ申し送る
  （pre_findings / pre_findings_record / pre_findings_kept）。事前レビューの結果や、問題なしとした観点は渡さない
- 前段で止まるのは、客観的に続行できない場合だけ（機械チェックの不合格・判定不能、ガード違反、下書きを受理できない、AI の異常終了）。
  停止理由は既存の blocked_reason（state_error / non_convergence / guard_violation）を使う
- 本格レビューは、申し送りの有無に関係なく全観点を確認し、申し送りの採否（採用（F-...） / 不採用）と根拠を Gate記録に書く
- runner は、申し送りの欠落・重複・未判定・根拠の未記入、採否の重複・定義外の形、採用先が「## FINDING」の節にないこと、
  採用した指摘が未解決のままの PASS を受け入れない（V11）
- 同じ試行の修正ループで、未対応の指摘を理由なく消させない。事前レビューは「前回の未対応の指摘」を同じ ID で書き直す。
  本格レビューは、前の回の申し送りの記載と採用を残す。申し送りの ID は、同じ試行の中で指摘ごとに変わらない
- 人間が読む・記入するのは gates/ 直下の最新の Gate記録だけ。事前レビューのために人間が記入するファイルや、専用のコマンドは作らない
- 受理しなかった事前レビューの下書きは、証跡として残す。人間に削除させない

守ること:

- 設定ブロックへ追加する多段階レビューの項目は、コメントのまま（無効）にする。
  有効にするかどうかは、人間が決める
- tools/feature_loop.local は変更しない（利用者のローカル設定）
- 既存の保護対象、変更範囲ガード、runner ロック、復旧の処理を、削除・緩和しない。
  移植元の変更は、これらへの「追加」だけである。削除が必要に見えたら、停止して報告する
- 設定がない場合の動作を変えない。次を必ず確認する
    - 多段階レビューを設定していない状態で、Worker と Reviewer への指示文が、移植前と1文字も変わらないこと
    - gates/tiers/ が作成されないこと
- 本格レビュー（Reviewer）と人間承認を省略する経路を作らない
- 事前レビューの結果だけで、Gate の通過や人間承認を成立させる経路を作らない
- 移植元で廃止した仕組み（判断シート、例外操作のコマンド、pre_tier_not_passed、PRE_REVIEW_OVERRIDE、
  human_decisions、NEEDS_HUMAN、状態「要人間判断」）を作らない。移植先に旧方式が入っている場合は、停止して報告する
- 承認欄にチェックを入れない
- 既存の Gate記録、既存の feature の成果物を変更しない
- このリポジトリ固有の変更と衝突した箇所は、どちらを優先するかを AI が決めない。
  両方の内容と影響を示して、人間へ確認する
- 移植元に無い改善を、ついでに入れない
- コミット、タグ作成、push は行わない

## 移植後の確認（報告に、コマンドと結果を含める）

1. テストを全件実行する（移植前の結果との比較を示す）
2. 多段階レビューを設定していない状態で、次を確認する
     python tools/feature_runner.py --feature <既存の feature> --status
     python tools/feature_runner.py --feature <既存の feature> --dry-run
   → 表示が移植前と同じであること（「多段階レビュー」の行が出ないこと）
3. リポジトリの外に複製を作り、複製の側でだけ多段階レビューを有効にして、--dry-run を確認する
   → 「多段階レビュー: mech → pre → full」が表示されること
4. 廃止した仕組みが残っていないことを確認する
     python tools/feature_runner.py --help
   → --proceed-to-full-review、--override-reason が表示されないこと
   tools/、prompts/、docs/rules/、docs/templates/ を、次の語で検索し、0件であること
     pre_tier_not_passed / proceed-to-full-review / override-reason / PRE_REVIEW_OVERRIDE /
     判断シート / human_decisions / NEEDS_HUMAN / 要人間判断 / tiered_override
5. 実際の AI での確認は、人間の指示があった場合だけ、複製の側で行う

## 報告

docs/rules/core/50_records_and_reporting.md に従い、次を報告してください。

- 変更したファイルと、ファイルごとの理由
- 移植元と違う形で移植した箇所と、その理由
- 移植しなかった箇所と、その理由
- 実施した確認（コマンドと結果）
- 人間判断が必要な事項
- 残っている課題（下の「移植元で分かっている制約」のうち、このリポジトリにも当てはまるもの）
```

---

## 移植元で分かっている制約（移植先にも引き継がれる）

移植しても解消しない事項です。移植先の人間へ伝えてください。

- 事前レビューの内容の正しさは保証しない。低コストAIの見落としは、本格レビューと人間承認で確認する前提
- 機械チェックの pytest は feature 単体の試験だけ。結合試験やシステム全体は対象外
- `max_rounds` を起動をまたいで数えるのは、多段階レビューを設定した stage だけ。G1・G2 と従来方式は、従来どおり1回の起動の中で数える
- 設定上のモデル名（別名）が同じまま実際のモデルが変わっても、事前レビューの `PASS`（未対応の指摘も未確認の観点もない結果）を再利用する
- 事前レビューの結果を再利用するのは `PASS` だけ。同じ試行に未対応の指摘が残っている間は、`PASS` も再利用しない
- 費用は、AI CLI のセッション記録から読む。CLI が出力する使用量とは数値が一致しないことがある
- `max_pre_rounds = 2` は暫定値。実績を見て調整する
- 多段階レビューの設定は `tools/feature_loop.local` でも上書きできる（外せるのは前段だけ。本格レビューと人間承認は外せない）
- 事前レビューは合否を判定せず、Gate を止めない。未対応のまま残った指摘は、runner が本格レビューへ申し送る（`pre_findings` / `pre_findings_record`）。事前レビューの結果や、問題なしとした観点は渡さない
- 本格レビューは、申し送りの有無に関係なく全観点を確認し、申し送られた指摘の採否と根拠を Gate記録に書く。runner は、欠落・重複・未判定・根拠の未記入、採否の重複と定義外の形、「## FINDING」の節にない採用先、採用した指摘が未解決のままの `PASS` を受け入れない
- runner が確認するのは形式と記録の中の整合だけ。採否や根拠が妥当か、事前レビューが `対応済み`・`取り下げ` とした判断が正しいかは確認しない（本格レビューと人間承認の役割）
- 本格レビューの Reviewer が、事前レビューの段階記録を読むことを防ぐ仕組みはない（プロンプトで禁じているだけ）。申し送りが Reviewer の判断に与える影響は、移植元でも未測定（実験課題 EXP-02）
- 同じ試行の中で、採用した申し送りの指摘は取り消せない。解決・対象外は、FINDING を残したまま状態（`対応済み` / `今回スコープ外`）で示す
- 多段階レビューによる費用削減の効果は、移植元でも未確認（実験課題 EXP-01）。実AIでの確認では、事前レビューの分だけ費用が増えた例がある
- **人間が読む・記入するのは、`gates/` 直下の最新の Gate記録だけ。** 事前レビューのために人間が記入するファイルや、専用のコマンドは置かない
- 事前レビューの下書きの受理条件（schema、必須の節、指摘の状態と対応先の値、合否を書かないこと）を緩めない

## 移植先で起きやすい問題

| 症状 | 原因 | 対処 |
|---|---|---|
| CP3 の機械チェックが必ず「判定不能」で止まる | `stage_<最後の stage>_artifacts` にテストファイルが無い、またはテストが1件も収集されない | 成果物の設定にテストファイルを含める。変更は人間が判断する |
| CP1 の機械チェックが「見出しが欠けている」で不合格になる | 仕様書テンプレートの見出しを、移植先の運用で削っている | テンプレートと仕様書の運用をそろえる。合否の項目を変える場合は人間が判断する |
| 事前レビューの下書きが受理されない（`state_error`） | 低コストAIが、件数と本文を食い違わせている、状態・対応先に定義外の値を書いている、合否を書いている、必須の節を省いている、前回の未対応の指摘を省いている | 受理条件は緩めない。下書きを確認し、モデルクラス（`review_pre_class_*`）の変更を検討する。下書きは削除しなくてよい。従来の `--retry-blocked` / `--review-current` で再開する |
| 修正ループの本格レビューの Gate記録が V11 で受け入れられない（今回の申し送りが 0 件なのに） | Reviewer が、前の回の申し送りの記載や採用した FINDING を消した。または `pre_findings_kept` を Reviewer へ渡す処理を移植し忘れた | 移植元の `prompts/review_stage.md`「前の回の申し送りを消さない」と、`feature_runner.py` の `pre_findings_kept` を移植する |
| 本格レビューの Gate記録が `pre_findings` の不一致、または「事前レビューからの申し送り」の不備で受け入れられない | 移植先の `prompts/review_stage.md` と Gate記録テンプレートに、`pre_findings` と「事前レビューからの申し送り」を移植し忘れた | 移植元と同じ記述を追加する |
| 既存のテストが「保護対象の一覧」の不一致で失敗する | 移植先のテストが、保護対象の一覧を固定値で比較している | テストの期待値へ、追加した保護対象を足す（保護対象は減らさない） |
| `import review_tiers` で二重にモジュールが読み込まれる | `feature_runner.py` 冒頭の `sys.modules.setdefault("feature_runner", ...)` を移植し忘れた | 移植元と同じ位置へ追加する |
