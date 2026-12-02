# 作業メモ: Gate と人間承認の境界を守る（第1段階）

## 目的

runner が管理する AI 実行経路で、AI の誤りや指示違反によって、人間承認や必要な工程を飛び越えられないようにする。
対象は、再現確認で見つかった次の問題。

- 1d：Worker が作った偽の Gate記録が、最新の記録として採用される
- 2a：Reviewer が新しい記録の承認欄に自分でチェックを入れ、人間の承認なしに進む
- 2b：Reviewer が過去の承認記録を変更できる
- 3b／3c：RETURN 先や gate 名の不正で、工程を飛ばせる

## 状態

完了（2026-12-03 独立再レビューで GO。第1段階の成果物を人間が承認。マイルストーンタグ `milestone/gate-reliability-phase1`）

## 現在地

- 正本（`docs/rules/project/70_feature_loop.md`、`50_ai_permissions.md`）、プロンプト、テンプレート、runner、テストを同期して変更した
- テストは仕様から先に作成した。修正前の実装で期待どおり FAIL することを確認してから実装した
- 全テスト: 456 passed, 3 skipped（skip はいずれもシンボリックリンクを作成するテスト。この Windows 環境では権限不足。Linux の再レビューでは PASS）
- 2026-12-01: 独立した実装レビュー（RETURN）の指摘 F-01〜F-04 に対応した（`04_review_round1_fixes.md`）
- 2026-12-01: 独立した再レビュー（RETURN）の指摘 F-05 に対応した（`05_review_round2_fixes.md`）。F-01〜F-04 の修正方針と、報告した残存リスクは許容された
- 2026-12-03: 独立再レビューで GO（Linux で 459 passed、スキップなし）。第1段階の成果物を承認し、コミット・マイルストーンタグを作成した

## 第1段階で実現したこと

runner が管理する AI 実行経路で、AI の誤りや指示違反によって人間承認や工程を飛び越えられないようにした。

- **偽の Gate記録（1d）**: Worker の範囲違反を `BLOCKED(guard_violation)` として記録し、Reviewer を起動しない。保護対象（Gate記録と制御系ファイル）の変更は、元の状態へ戻すまで再開しない（runner ロックと実行前の写し）
- **Reviewer の自己承認（2a）**: 新しい Gate記録を V0〜V10 で検証する（通常のファイルであること、front matter、承認欄が未チェックであること、`approval_items_hash` の一致など）。承認項目の同一性を、作成時と人間の承認時に確認する
- **過去の記録の変更（2b）**: Reviewer が変更できるのは、runner が指定した記録（`{gate_record}`）だけ。それ以外の Gate記録の作成・変更・削除は停止して証跡を残す
- **RETURN 先・gate 名の不正（3b／3c）**: `return_to` は厳密に上流だけ。CP1 では RETURN を使わない。不正な gate は `state_error`。明示操作は現在位置以前の stage だけ。実行・再試行・承認待ち・完了の判定で、上流の Gate の通過を確認する
- **中断と復旧**: 強制終了を含む中断は安全側に停止し、AI の終了を確認してから、異常終了した feature に `state_error` を記録する。ロックの改変・別 runner の所有権・シンボリックリンクにも対応した（レビュー指摘 F-01〜F-05）
- 正本（`70_feature_loop.md`、`50_ai_permissions.md`）、プロンプト、Gate記録テンプレート、runner、レビュー HTML、テストを同期して変更した。旧形式の記録との互換性を維持した

## 第2段階以降に残した課題

詳細は `03_open_issues.md`。

- PASS と FINDING 数などの品質判定の整合性検証
- 要求カバレッジ減少の機械的な検証、要求とテストの対応関係の解析
- pytest の実測と記録の自動化
- CP3 Worker の変更許可範囲の再設計（設定とプロンプトの不一致）
- レビュー HTML の機能拡張
- 承認者の本人認証・電子署名
- 複数 feature の並列実行
- `tools/feature_runner.py` の責務分離（レビューで将来の検討事項とされた）

## 決定事項

人間とレビューで決定した事項（詳細と経緯は `01_design_decisions.md`）。

- 不正な記録の管理は、`rejected_records` 方式ではなく「正常な状態へ復旧するまで停止する」方式（案⑤）
- 自動的な巻き戻しはしない。復旧の判断は人間に委ねる
- 強制復旧の対象（保護対象）は、Gate記録と制御系ファイル（runner、Gate設定、ルール文書、プロンプト、Gate記録テンプレートなど）
- Worker の範囲違反は runner が `BLOCKED(guard_violation)` として記録し、Reviewer を起動しない
- グローバルロックを許容する（複数 feature の並列実行はできない）
- ロックの直接削除は例外操作。通常の復旧方法ではない
- 新規記録の検証 V1〜V10 を採用する。承認項目の同一性は `approval_items_hash` で、作成時と人間の承認時に確認する
- 明示操作（`--review-current` / `--rework`）は、現在位置以前の stage だけを指定できる
- CP1 では RETURN を使わない（仕様の明確化）
- 前回の異常終了は、ロックに残した feature（実際に異常終了した feature）に記録する。記録先を確定できなければ何も書かずに停止する（F-05）

## 未決事項

- なし（実装後のレビューで指摘があれば追記する）

## 次に行うこと

- 第2段階の候補（`03_open_issues.md`）の優先順位を決める（人間の判断）

## 付随ファイル

| ファイル | 内容 |
|---|---|
| `01_design_decisions.md` | 設計レビューの経緯、採用案と不採用案、判断理由 |
| `02_implementation_and_tests.md` | 実装の概要、テストの作り方、修正前の FAIL 確認、実行結果、Windows での確認 |
| `03_open_issues.md` | 今回の対象外とした課題、残存リスク、別課題として記録した事項 |
| `04_review_round1_fixes.md` | 実装レビュー1回目（RETURN）の指摘 F-01〜F-04 の再現・原因・修正・テスト |
| `05_review_round2_fixes.md` | 実装レビュー2回目（RETURN）の指摘 F-05 の再現・原因・修正・テスト、最終レビュー（GO）の結果 |

## 作業期間

- 開始: 2026-11-30
- 完了: 2026-12-03

## 関連する正式文書

- `docs/rules/project/70_feature_loop.md`（「新しい Gate記録の検証」「保護対象と runner ロック」「return_to」「3つの操作の使い分け」）
- `docs/rules/project/50_ai_permissions.md`（Gate記録の更新権限）
- `prompts/review_stage.md`、`prompts/run_stage.md`
- `docs/templates/gate_record_template.md`
- `tools/feature_runner.py`、`tools/cp3_review_html.py`、`tools/README.md`
