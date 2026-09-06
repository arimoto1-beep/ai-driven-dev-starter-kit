# tasks

## 目的

`cli_spec_change_probe` / `text_transform` の作業状態を、人間とAIが引き継ぎやすくするための現在地メモです。

このファイルは作業中の現在地を示すために使います。
仕様、設計、テスト計画、レビュー結果の代わりにはしません。
作業後は、参照した `prompts/*.md` のルールに従って、必要最小限だけ更新します。

## 現在の状態

- command/app: `cli_spec_change_probe`
- feature: `text_transform`
- 状態: G2（`23_test_plan.md` / `24_review_checklist.md`）作成済み・G2 Gate レビュー待ち
- 最終更新: 2026-09-05

## 作業メモ

- [x] CP1（旧）: `20_spec.md` 承認済み（`gates/0001_20260902T230144_cp1.md`、verdict: PASS）— 旧仕様（恒等変換）
- [x] G1〜CP3（旧）: 旧仕様で製造済み（`gates/0002〜0006`）— 仕様変更により無効
- [x] CP1（新）: 新仕様（逆順変換）承認済み（`gates/0007_20260905T112925_cp1.md`、verdict: PASS）
- [x] G1（新）: `21_design.md`（関数設計）、`22_flow.md`（関数呼び出し定義）を新仕様で再作成・G1 Gate PASS（`gates/0008_20260905T113641_g1.md`）
- [x] G2（新）: `23_test_plan.md`（テスト設計）、`24_review_checklist.md`（レビュー観点）を新仕様（逆順変換）に合わせて更新

## 次に確認すること

- `23_test_plan.md` / `24_review_checklist.md` の G2 Gate レビュー（Reviewer による判定）

## 注意点

- `tasks.md` には現在の状態、作業メモ、次に確認すること、引き継ぎに必要な短い注意点だけを書きます。
- 仕様の詳細は `20_spec.md`、設計の詳細は `21_design.md`、テスト計画の詳細は `23_test_plan.md` や `11_integration_test_plan.md` に書きます。
- レビュー結果は `25_review_result.md` または `12_command_review_result.md` に記録します。
- 長いテストログは書きません。
