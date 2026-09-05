# tasks

## 目的

`cli_spec_change_probe` / `text_transform` の作業状態を、人間とAIが引き継ぎやすくするための現在地メモです。

このファイルは作業中の現在地を示すために使います。
仕様、設計、テスト計画、レビュー結果の代わりにはしません。
作業後は、参照した `prompts/*.md` のルールに従って、必要最小限だけ更新します。

## 現在の状態

- command/app: `cli_spec_change_probe`
- feature: `text_transform`
- 状態: G2（テスト設計・レビュー観点）完成。新仕様（逆順変換）向けに更新完了
- 最終更新: 2026-09-04

## 作業メモ

- [x] CP1 baseline（初版）: `20_spec.md` 承認済み（`gates/0001_20260902T230144_cp1.md`、verdict: PASS） — 仕様：恒等変換（そのまま返す）
- [x] G1: `21_design.md` / `22_flow.md` 作成・PASS（`gates/0004_20260902T231537_g1.md`） — 恒等変換向け
- [x] G2: `23_test_plan.md` / `24_review_checklist.md` 作成（`gates/0005_20260902T232119_g2.md`、PASS） — 恒等変換向け
- [x] CP3: 実装・テスト完成（`gates/0006_20260902T232707_cp3.md`、PASS） — 恒等変換実装（`return text`）
- [x] CP1 仕様変更（2件目）: `20_spec.md` を「逆順変換」へ変更、Gate 0007 で人間が「案A：新仕様で進む」と判断・承認
- [x] CP1 仕様承認（baseline化）: 新仕様（逆順変換）の内部一貫性を確認、Gate 0008 PASS
- [x] G2 やり直し: 新仕様向けに `23_test_plan.md` / `24_review_checklist.md` を更新。TV-001 ほか観点記述を「逆順」に修正

## 次に確認すること

- G2 レビュー：Reviewer が `23_test_plan.md` / `24_review_checklist.md` の正確性を確認（verdict: PASS/RETURN/BLOCKED）
- CP3 下流工程全やり直し：新仕様向けに実装・テストを書き換え

## 注意点

- `tasks.md` には現在の状態、作業メモ、次に確認すること、引き継ぎに必要な短い注意点だけを書きます。
- 仕様の詳細は `20_spec.md`、設計の詳細は `21_design.md`、テスト計画の詳細は `23_test_plan.md` や `11_integration_test_plan.md` に書きます。
- レビュー結果は `25_review_result.md` または `12_command_review_result.md` に記録します。
- 長いテストログは書きません。
