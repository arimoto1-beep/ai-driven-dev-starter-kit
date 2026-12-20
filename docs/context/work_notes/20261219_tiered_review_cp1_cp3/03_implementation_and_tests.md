# 実装と自動テストの記録

作成日: 2026-12-19

**第1回独立レビューの指摘（F-01〜F-03）への修正は、`07_review1_fixes.md` に記録しています。** この文書は、第1回独立レビューの前の時点の記録です。下書きの受理条件と例外操作については、`07_review1_fixes.md` の内容が新しい状態です。

**この文書は作業の記録です。仕様の正本ではありません。** 現在有効な仕様は `docs/rules/project/70_feature_loop.md`「多段階レビュー」を確認してください。

- 対象: HEAD `74157ce`（main）からの未コミットの変更
- 設計: `01_approved_design.md`、テスト計画: `02_test_plan.md`

---

## 変更したファイル

### 新規

| ファイル | 内容 |
|---|---|
| `tools/review_tiers.py` | 多段階レビューの前段。設定の解釈、機械チェック、事前レビューの起動と下書きの検証、段階記録と実行ログの書き込み、再利用の判定、例外操作の受け付け条件 |
| `prompts/prereview_stage.md` | 事前レビューAIへの指示。Gate を判定しない、成果物を直さない、下書きだけを書く |
| `docs/templates/review_tier_draft_template.md` | 事前レビューの下書きのひな形 |
| `tests/tools/test_review_tiers.py` | 回帰テスト |

### 変更

| ファイル | 内容 |
|---|---|
| `tools/feature_runner.py` | 差し込み口。保護対象の追加、`execute` の前段、`--proceed-to-full-review` / `--override-reason`、本格レビューのクラスの下限、起動をまたぐ `max_rounds`、V11、`{session_id}`、`--status` / `--history` / `--dry-run` の表示 |
| `tools/claude_cost.py` | `--runner-log`、料金表への追記（確認日つき）、Haiku 5.5 の2段階の単価 |
| `prompts/review_stage.md` | `review_flow` の転記、機械チェックの実測の扱い、`gates/tiers/` を読まない、指摘を1回でまとめて報告する、発生区分 |
| `prompts/run_stage.md` | 「指摘記録ファイル」を読む修正、`gates/tiers/` を変更しない |
| `docs/templates/gate_record_template.md` | `review_flow`、`triggered_by` の値、`model_selection` の値、FINDING の発生区分 |
| `docs/rules/project/70_feature_loop.md` | 「多段階レビュー」の節を追加。`blocked_reason`、runner の記録、stage × role、V11、`triggered_by`、保護対象、設定ブロック（コメントのまま＝無効） |
| `docs/rules/project/10_document_structure.md`、`15_document_templates.md`、`20_workflow.md`、`50_ai_permissions.md` | 置き場、テンプレートとの対応、役割、更新権限へ1行ずつ追加 |
| `tools/README.md`、`prompts/README.md`、`docs/templates/README.md` | 使い方と索引 |

`docs/rules/project/20_workflow.md` は、作業ツリー上で改行が CRLF になっていました（git の記録は LF）。1行を追加した結果、差分が全行に広がったため、git の記録と同じ LF で保存し直しました。内容の変更は1行だけです。

### 変更しなかったもの

- `tests/tools/test_feature_runner.py`、`tests/tools/test_cp3_review_html.py`（既存テストは1件も変更していない）
- `tools/cp3_review_html.py`（pytest の実測の関数を、変更せずに呼び出している）
- `tools/feature_loop.local`（利用者のローカル設定）
- `docs/rules/core/` 配下
- 既存の feature の成果物と Gate記録

---

## 実装中に決めたこと（設計の記録からの具体化・差異）

`01_approved_design.md` に書かれていない細部を、実装の中で次のように決めました。**人間に確認してほしい点です。**

| # | 決めたこと | 理由 |
|---|---|---|
| 1 | 事前レビューの `NEEDS_HUMAN` に、「指摘はないが、確認できなかった観点がある」場合を含めた | 未確認の観点は Worker には直せない。`FINDINGS` にすると、直すものがないまま Worker を起動してしまう |
| 2 | `review_full_class_<stage>` は、多段階レビューを設定した stage でだけ使える（それ以外は設定エラー） | 設計上、多段階レビューの設定項目として定義した。黙って無視すると、設定したつもりで効いていない状態になる |
| 3 | `review_full_class_<stage>` を設定していない場合、`--model-class` の動作は従来のまま（自動選択より低いクラスも指定できる） | 「設定未指定時の互換性」を優先した。決定1の「低いクラスは設定エラー」は、設定項目に対して適用した。**`--model-class` 自体を制限するかは人間の判断** |
| 4 | AI が保護対象を変更した実行では、runner は実行ログを更新しない（その行は「開始」のまま残る） | 更新すると、AI が書き換えた実行ログを runner の記録で上書きし、証跡を消してしまう。「開始」の行は回数に数えるため、上限は緩まない |
| 5 | 受理した事前レビューの段階記録は、下書きと同じ名前で `gates/tiers/` 直下に置く | 下書きと記録の対応が名前で分かる |
| 6 | 前段の修正で Worker を起動するとき、指示文には「指摘記録ファイル」だけを渡し、「Gate記録ファイル」は渡さない | 直す対象を1つにする。修正ループの途中では Gate記録の FINDING は前の Worker が対応済みで、二重に渡すと対象が曖昧になる |
| 7 | `changed_since_last_review` は、ファイル名だけを渡す（差分の内容は渡さない） | 指示文を小さく保つ。Reviewer は現在のファイルを自分で読む |
| 8 | 機械チェックの pytest で、テストが1件も実行されなかった場合は「判定不能」（停止）とし、Worker には直させない | 成功とも失敗とも決められない。環境の問題の可能性があり、Worker に渡すと的外れな修正を誘発する |
| 9 | `run_log` の値は `on` だけを有効とする | 設定値の解釈を1通りにする |
| 10 | 例外操作の後の本格レビューは `mode: manual`（Worker を起動していない実行）として Reviewer へ渡す | `--review-current` と同じ扱い。Worker を起動していないため |
| 11 | 仕様書テンプレートの場所は `docs/templates/20_spec_template.md` に固定した | 既存ルール（`15_document_templates.md`）の対応表どおり。設定項目を増やさない |

---

## 追加で確認する事項への回答

### 1. Gate記録の連番とレビュー試行の関係

- **試行の番号は、その実行の Gate記録の連番（`run_seq`）と同じにしました。** 段階記録のファイル名の先頭4桁と、実行ログの `attempt` がこれです
- 修正ループ（`IN_PROGRESS` → Worker の修正 → 再レビュー）では、Reviewer が**同じ Gate記録を更新する**ため、連番は変わりません。回数は同じ試行に積み上がります
  - テスト: `test_fix_rounds_keep_the_same_attempt_number`
- 連番が変わるのは次の2つだけです
  1. runner が `BLOCKED` を記録して**自動進行が止まった後**、人間が明示操作（`--retry-blocked` / `--review-current` / `--proceed-to-full-review` / `--rework`）で再開した場合
  2. `RETURN` による差し戻しの後、その stage へ戻ってきた場合（既存の `max_returns_per_gate` が回数を抑える）
- つまり、**自動で進行している間に、連番が変わって上限が元に戻る経路はありません**
- 1 の場合に回数が新しく数え直されるのは、人間が再開を明示したためです。これは既存の `--retry-blocked` と同じ扱いです
- `max_rounds` は、従来 runner のメモリ上だけで数えていたため、`--once` を繰り返すと働きませんでした（監査 L1）。多段階レビューを設定した stage では、実行ログから数えるようにしました
  - テスト: `test_review_rounds_limit_survives_restarts`
- `max_pre_rounds` は「1回の本格レビューの前」ごとに数えます（本格レビューを1回行うと、次の回の分として 0 から数える）。最悪の場合の Worker の修正回数は `max_pre_rounds × max_rounds` 回です
  - テスト: `test_pre_fix_limit_is_counted_per_full_review_round`

### 2. AI 起動中の異常終了・強制終了

- **AI を起動する前に、実行ログへ「開始」の行を書きます。** 終了後に同じ行を更新します
- AI や runner が途中で強制終了された場合、「開始」の行だけが残ります。**回数の集計は「開始」の行も数える**ため、上限は緩みません
  - テスト: `test_started_fix_counts_even_if_it_never_finished`、`test_interrupted_ai_leaves_started_entry`
- 実行ログの行が壊れて読めない場合も、1件として数えます（上限を緩める方向に倒さない）
  - テスト: `test_unreadable_log_lines_are_still_counted`
- 実行ログは保護対象です。AI の実行中の変更は、既存の保護機構（実行前の写しとの比較）で検出されます
- runner が AI の実行中に強制終了された場合の復旧（ロックの引き継ぎ、`state_error` の記録、保護対象の復元の確認）は、**既存の処理をそのまま使っています。** 実行ログと段階記録は保護対象に含まれるため、復元の確認の対象になります
- **確認していないこと**: 実際に runner のプロセスを強制終了させる試験は、今回追加していません（既存の復旧のテストが、保護対象一般について確認しています）

### 3. 矛盾のある事前レビュー記録を受理しない

- 下書きの front matter の件数と、本文から数えた件数を照合します。`PASS` なのに未対応の指摘や未確認の観点がある下書きは受理しません
  - テスト: `test_contradictory_draft_is_not_accepted`（16通り）
- **runner が確認するのは、記録の内部の整合性だけです。** 指摘の内容が正しいか、観点を本当に確認したかは確認していません

### 4. 既存の保護の保証範囲を弱めない

| 既存の仕組み | 今回の変更 |
|---|---|
| 保護対象の一覧 | **追加だけ。** 段階記録、実行ログ、`tools/review_tiers.py`、下書きテンプレート |
| 変更範囲ガード（実行前後の比較） | 変更なし。事前レビューAIにも同じ関数（`run_tracked`）を使う。許可するのは下書き1件だけ |
| Reviewer の変更範囲 | 変更なし |
| runner ロックと記録の登録 | 変更なし。段階記録と実行ログは、Gate記録と同じ `lock.write_record` で書く |
| 新しい Gate記録の検証 V0〜V10 | 変更なし。V11（`review_flow`）を追加。多段階レビューを設定した stage でだけ確認する |
| 停止の記録（`stop` / `halt`） | 変更なし。前段での停止も、同じ `write_runner_record` で `BLOCKED` を記録する |
| 復旧（`--retry-blocked`、ロックの引き継ぎ） | 変更なし |

- 既存のテスト 456件は、変更せずにすべて成功しています
- テスト: `test_pre_reviewer_cannot_change_anything_but_its_draft`、`test_forged_tier_record_blocks_until_restored`、`test_run_log_is_not_overwritten_when_ai_tampered_with_it`、`test_lock_is_released_cleanly_after_tiered_run`

### 5. 設定未指定時の互換性

- 多段階レビューの設定がない場合、`tools/review_tiers.py` は読み込まれません（`--status` / `--history` / 実行のいずれでも）
- Worker と Reviewer への指示文は、従来と同じです（行の追加なし）
- `gates/tiers/` は作成されません
- 配布する設定ブロックでは、追加した項目はすべてコメントです
  - テスト: `test_tiers_are_off_by_default_in_the_rule_document`、`test_legacy_run_is_unchanged_without_tier_settings`、`test_legacy_record_without_review_flow_is_accepted`、`test_status_is_unchanged_without_tier_settings`、`test_build_argv_without_session_placeholder_is_unchanged`
- Gate記録テンプレートに `review_flow:` の行を追加しました。従来方式では空のままです。**runner は、従来方式ではこの値を確認しません**

---

## 自動テスト

### 実行方法

```bash
python -m pytest -q -p no:cacheprovider --basetemp=<書き込める一時ディレクトリ>
```

`--basetemp` を付けない場合、この環境では既定の一時ディレクトリの権限の問題で失敗します（今回の変更とは無関係の、既知の事象）。

### 結果

| 時点 | 結果 |
|---|---|
| 変更前（HEAD `74157ce`） | 456 passed, 3 skipped |
| 変更後（第1回独立レビューの前） | 574 passed, 4 skipped（414.79 秒。2026-12-19 に実行） |
| 第1回独立レビューの指摘の修正後 | `07_review1_fixes.md` を参照 |

### 追加したテスト（`tests/tools/test_review_tiers.py`）

| 分類 | 確認していること |
|---|---|
| 設定と互換性 | 既定で無効、未設定と `full` だけは従来方式、不正な設定はエラー、従来方式の指示文と記録が変わらない、`{session_id}` |
| モデルクラス | 事前レビューは `cheap`、本格レビューは自動選択のまま、設定で上げられる、自動選択より低い設定はエラー、`--model-class` との整合 |
| 機械チェック | 仕様書の3項目、TODO を合否に使わない、pytest の成功・失敗・判定不能、成果物の欠落、Worker による修正、Worker なしでの停止 |
| 事前レビュー | 段階の順序、実測の受け渡し、V11、指摘 → 修正 → 再確認、人間判断での停止、上限、開始だけ残った実行の扱い |
| 下書きの検証 | 矛盾する下書き16通り、受理しない下書きを残す、コメント内の記入例を数えない、リンクを受理しない |
| 保護と変更範囲 | 段階記録と実行ログが保護対象、下書きは対象外、事前レビューAIの範囲外の変更、偽造した合格の記録、実行ログの改変 |
| 再利用と無効化 | 合格だけを再利用、対象・ルール・プロンプト・モデル設定・ツールの変更で無効、不合格は再利用しない |
| 例外操作 | 理由つきで進む、Reviewer が隠せない、理由が必須、受け付け条件、機械チェックは省略しない、修正ループへ持ち越さない、排他 |
| 収束の上限 | 再起動をまたぐ `max_rounds`、連番の維持、回ごとの `max_pre_rounds`、中断・異常終了の記録 |
| 表示 | `--dry-run` が何も書かない、`--status` / `--history` |
| 費用の集計 | 2段階の単価、単価不明・記録なし・セッションIDなしをゼロにしない、実行ログとの突き合わせ |

### 自動テストで確認していないこと

- 実際の AI の振る舞い（`04_real_ai_validation.md` で一部を確認）
- runner のプロセスを実際に強制終了させた場合の、実行ログを含む復旧（既存の復旧テストは保護対象一般について確認している）
- シンボリックリンクの下書き（この Windows 環境ではリンクを作成できず、該当テストはスキップされる）
- Linux / macOS での実行
- `claude_cost.py --runner-log` の、実際のセッション記録との突き合わせ（`04_real_ai_validation.md` で確認）
