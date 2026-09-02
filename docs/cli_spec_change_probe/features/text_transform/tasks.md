# tasks

## 目的

`cli_spec_change_probe` / `text_transform` の作業状態を、人間とAIが引き継ぎやすくするための現在地メモです。

このファイルは作業中の現在地を示すために使います。
仕様、設計、テスト計画、レビュー結果の代わりにはしません。
作業後は、参照した `prompts/*.md` のルールに従って、必要最小限だけ更新します。

## 現在の状態

- command/app: `cli_spec_change_probe`
- feature: `text_transform`
- 状態: 仕様変更（REQ-001: 恒等変換 → 文字順反転、変更ルートB、正本 `20_spec.md`）を反映し、`21_design.md`・`22_flow.md`・`23_test_plan.md`・`24_review_checklist.md`・実装（`src/cli_spec_change_probe/features/text_transform.py`）・テスト（`tests/cli_spec_change_probe/features/test_text_transform.py`）を更新済み。`python -m pytest tests/cli_spec_change_probe/features/test_text_transform.py -v` で7件成功を確認済み（`25_review_result.md` 参照）。CP1／CP3 Gate記録は恒等変換時点のままで、再承認・再受け入れ判断は未着手
- 最終更新: 2026-09-03

## 作業メモ

- [x] CP1: `20_spec.md`（旧仕様・恒等変換）承認済み（`gates/0001_20260902T230144_cp1.md`、verdict: PASS）
- [x] G1: `21_design.md`（関数設計）、`22_flow.md`（関数呼び出し定義）を旧仕様で作成・PASS（`gates/0004_20260902T231537_g1.md`）
- [x] G2: `23_test_plan.md`、`24_review_checklist.md` を旧仕様で作成（実装開始条件: 方式 `auto`）
- [x] 仕様変更: `20_spec.md` の REQ-001 を「文字順を反転」に変更（人間確認済み、影響分析実施済み・変更ルートB）
- [x] `21_design.md` を変更後の `20_spec.md` に合わせて更新
- [x] `22_flow.md` を変更後の `20_spec.md`／`21_design.md`（文字順反転）に合わせて更新
- [x] `23_test_plan.md` を変更後の `20_spec.md`／`21_design.md`／`22_flow.md`（文字順反転）に合わせて更新（反転順序を実際に確認する観点TV-001・回文/連続文字などの境界値TV-004〜007を追加）
- [x] `24_review_checklist.md` を更新（今回の作業範囲。`20_spec.md`〜`23_test_plan.md` の整合を確認し不足・矛盾なしと確認。実装開始条件の方式を `auto` → `manual` に変更。理由は `24_review_checklist.md` の「実装開始条件」節を参照）
- [x] 実装・テストを新仕様（文字順反転）に合わせて更新済み（実施時期不明。本セッションでは既に更新済みの状態を確認した）
- [x] feature 単体レビュー（`prompts/review_feature.md`）を再実施し、`25_review_result.md` を上書き更新（最終判定: 軽微な指摘あり、次工程移行判定: STOP。理由は `25_review_result.md` を参照）

## 次に確認すること

- Gate記録の再承認（人間が別途実施）。CP1（`20_spec.md` の現行内容に対する仕様承認）と CP3（現行の実装・テストに対する完成成果物としての受け入れ判断）の両方が、現時点では恒等変換時点の内容のまま人間承認済みになっており、文字順反転版に対する再承認・再受け入れが未実施（`25_review_result.md` の「指摘事項」参照）
- 再承認後にオートモードへ復帰する場合、`24_review_checklist.md` の方式欄は次回 G2 で再度更新され得る

## 注意点

- `tasks.md` には現在の状態、作業メモ、次に確認すること、引き継ぎに必要な短い注意点だけを書きます。
- 仕様の詳細は `20_spec.md`、設計の詳細は `21_design.md`、テスト計画の詳細は `23_test_plan.md` や `11_integration_test_plan.md` に書きます。
- レビュー結果は `25_review_result.md` または `12_command_review_result.md` に記録します。
- 長いテストログは書きません。
