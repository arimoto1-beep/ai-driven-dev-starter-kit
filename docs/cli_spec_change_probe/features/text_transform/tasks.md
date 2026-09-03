# tasks

## 目的

`cli_spec_change_probe` / `text_transform` の作業状態を、人間とAIが引き継ぎやすくするための現在地メモです。

このファイルは作業中の現在地を示すために使います。
仕様、設計、テスト計画、レビュー結果の代わりにはしません。
作業後は、参照した `prompts/*.md` のルールに従って、必要最小限だけ更新します。

## 現在の状態

- command/app: `cli_spec_change_probe`
- feature: `text_transform`
- 状態: `gates/` の未解決 BLOCKED は `--retry-blocked` により解消済み（`gates/0010_20260903T065815_g1.md`、G1 verdict: PASS）。これを受けて G2（`23_test_plan.md` / `24_review_checklist.md`）を再確認済み（本作業）。G2 の Gate レビュー待ち
- 最終更新: 2026-09-03

## 作業メモ

- [x] CP1（旧仕様「そのまま返す」）: `gates/0001_20260902T230144_cp1.md`、verdict: PASS（`gates/0007` により置き換え）
- [x] G1（旧仕様向け）: `gates/0004_20260902T231537_g1.md`、verdict: PASS（新仕様のため要再実行）
- [x] G2（旧仕様向け）: `23_test_plan.md` / `24_review_checklist.md` 作成（`gates/0005`）
- [x] CP3（旧仕様向け）: 実装・テスト作成（`gates/0006`、恒等変換の実装）
- [x] CP1 再承認（新仕様「文字順を逆にする」）: `gates/0007_20260903T002036_cp1.md`、verdict: PASS
- [x] G1 再実行: `21_design.md` / `22_flow.md` を新仕様に合わせて更新、`gates/0008_20260903T050920_g1.md` で verdict: PASS
- [x] G2 再実行: `23_test_plan.md` を新仕様（文字順を逆にする）向けに更新。`24_review_checklist.md` は仕様固有の記述を含まない汎用チェックリストのため変更不要と判断
- [ ] G2 レビュー実行時に `BLOCKED(state_error)`（`gates/0009_20260903T051323_g2.md`）。原因は、全stage横断で最新の Gate記録が `gates/0009_20260903T051528_g1.md`（runner記録、`BLOCKED(guard_violation)`）であり自動再開できないこと、両記録が `run_seq: 9` を重複して名乗っていること、`triggered_by_record` の参照先ファイルが存在しないこと
- [x] G1 再確認（mode: create）: 承認済み `20_spec.md` を基準に `21_design.md` / `22_flow.md` を精読。REQ-001〜004 すべて対応づいており、テンプレート見出し構成とも一致。更新は不要と判断し、ファイルは変更していない
- [x] `--retry-blocked` による G1 再々実行: `gates/0009_20260903T051528_g1.md`（BLOCKED）を解消。`gates/0010_20260903T065815_g1.md` で verdict: PASS（`artifacts_hash` は `gates/0008` と同一）
- [x] G2 再確認（本作業、stage: G2、mode: create）: 現行 baseline（`20_spec.md` gates/0007、`21_design.md`/`22_flow.md` gates/0010）を基準に `23_test_plan.md`・`24_review_checklist.md` を精読。REQ-001〜004 すべて TV-001〜006 または設計対応づけでカバー済み、テンプレート見出し構成とも一致、矛盾・不足なし。**両ファイルとも変更不要と判断し、ファイルは変更していない**

## 次に確認すること

- G2 の Gate レビュー（`23_test_plan.md` の観点が新仕様・`21_design.md` / `22_flow.md` と矛盾しないかの独立判定）。実行時は `run_seq` が `gates/0010` の次（11以降）になることを確認すること
- G2 PASS 後、CP3（実装・テスト）を新仕様に合わせて再実行する必要がある（現状の `src/cli_spec_change_probe/features/text_transform.py` ほかは旧仕様＝恒等変換の実装のまま）

## 注意点

- `tasks.md` には現在の状態、作業メモ、次に確認すること、引き継ぎに必要な短い注意点だけを書きます。
- 仕様の詳細は `20_spec.md`、設計の詳細は `21_design.md`、テスト計画の詳細は `23_test_plan.md` や `11_integration_test_plan.md` に書きます。
- レビュー結果は `25_review_result.md` または `12_command_review_result.md` に記録します。
- 長いテストログは書きません。
