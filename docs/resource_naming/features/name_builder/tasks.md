# tasks

## 目的

`resource_naming` / `name_builder` の作業状態を、人間とAIが引き継ぎやすくするための現在地メモです。

このファイルは作業中の現在地を示すために使います。
仕様、設計、テスト計画、レビュー結果の代わりにはしません。

## 現在の状態

- command/app: `resource_naming`
- feature: `name_builder`
- 状態: G2 Worker 完了（23_test_plan.md、24_review_checklist.md を prd- prefix で更新）。G2 Reviewer のレビュー待ち
- 最終更新: 2026-09-08

## 作業メモ

- [x] CP1: 仕様承認済み（gates/0001_20260906T135003_cp1.md）
- [x] G1: 設計レビュー PASS（gates/0006_20260907T084357_g1.md）。prefix `prd-` 確定
- [x] G2 Worker: 23_test_plan.md、24_review_checklist.md の tmp- 参照を prd- に更新

## 次に確認すること

- G2 Reviewer によるレビュー（review_stage.md）
- G2 PASS 後に CP3（実装・テスト）へ進む

## 注意点

- prefix は `prd-` と確定済み（G1 PASS gate 0006）
- 実装開始条件は `auto` 方式（CP1 仕様承認 AND G2 Gate PASS）
