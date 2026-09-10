# tasks

## 目的

`resource_naming` / `name_builder` の作業状態を、人間とAIが引き継ぎやすくするための現在地メモです。

このファイルは作業中の現在地を示すために使います。
仕様、設計、テスト計画、レビュー結果の代わりにはしません。

## 現在の状態

- command/app: `resource_naming`
- feature: `name_builder`
- 状態: G2 テスト設計・レビュー観点更新完了。G2 Reviewer のレビュー待ち
- 最終更新: 2026-09-09

## 作業メモ

- [x] CP1: 仕様承認済み（gates/0001_20260906T135003_cp1.md）
- [x] G1: 設計ドキュメント更新完了
  - 21_design.md: prefix を `tmp-` から `prd-` へ更新
  - 22_flow.md: prefix を `tmp-` から `prd-` へ更新
- [x] G2: テスト設計・レビュー観点更新完了
  - 23_test_plan.md: テスト例を `tmp-` から `prd-` へ修正
  - 24_review_checklist.md: 方式は `auto` で確定、暫定 prefix 注記を削除

## 次に確認すること

- G2 Reviewer によるレビュー（G1 設計と G2 テスト・レビュー観点の整合性を確認）
- G2 PASS 後に CP3（実装・テスト）へ進行

## 注意点

- naming_rules.md が更新され、prefix が `prd-` に確定した
- 実装ファイルとテストファイルも prefix を `prd-` へ更新する必要がある
- 実装開始条件は `auto` 方式（CP1 仕様承認 AND G2 Gate PASS）
