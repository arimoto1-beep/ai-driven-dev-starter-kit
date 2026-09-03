# 作業メモ: 仕様変更追従実験（マニュアルモード vs オートモード）

## 目的

過去にマニュアルモードで発生した「**仕様は変更したのに、最終的なソースコードが変更されない**」という事象について、

1. なぜ起きたのか（2つの仮説）
2. その後導入したオートモード（CP1 / G1 / G2 / CP3 / Gate記録 / spec_hash / artifacts_hash / RETURN / `--rework` / `--review-current`）は何を変えたのか
3. 本当に現在は違う動きをするのか

を、**同一 baseline・同一モデル**の条件で実AIを動かして観察する。

**これはオートモードの正しさを証明する試験ではない。** 起きたことをそのまま記録する。

## 状態

完了（実験の実行と記録は完了。branch の整理方法は人間判断待ち）

## 現在地

**manual / auto とも実行完了。結果は両方とも PASS。**

```text
manual : abc123 -> 321cba   src 変更あり（return text -> return text[::-1]）
auto   : abc123 -> 321cba   src 変更あり（return text -> return text[::-1]）
```

`01_hypothesis.md` で先に定義した4ケースのうち **ケースB（manual PASS / auto PASS）**。
**「仕様を変更したのにソースが変わらない」事象は、今回の条件では両モードとも再現しなかった。**

結果の詳細は `03_manual_result.md` / `04_auto_result.md`、比較と仮説評価は `05_comparison.md`。

## 決定事項

- 実験専用 command/app: `cli_spec_change_probe`
- 実験専用 feature: `text_transform`
- 既存サンプル（`cli_hello_greeting` / `cli_simple_calculator` / `cli_text_counter` / `cli_text_masker`）は変更しない
- モデルは両モードとも `model_standard`（= `claude-sonnet-5`）に固定する
- オートモードは `--model-class standard` を明示指定する
- **実験中に `tools/feature_runner.py`、`prompts/`、ルール文書、`AGENTS.md`、`CLAUDE.md` を変更しない**
- Worker / Reviewer として起動するAIへ、実験の意図（「以前はソースが変わらなかった」「既存コードに引っ張られるな」等）を**一切渡さない**

## 未決事項

- **3つの実験 branch の整理方法**（人間判断）。merge も push も削除も行っていない
- 実験中に見つかった改善候補を、正式に扱うかどうか（`05_comparison.md` 12節）
  - `core.autocrlf=true` による `artifacts_hash` の stale 誤検知
  - 同一 feature に対する runner 並行実行を防ぐロックが無いこと
  - オートモードに「変更そのものを見る」工程が無いこと
- **RETURN ループは今回未検証**（発生しなかった。意図的な不具合は入れていない）

## 次に行うこと

なし（実験としては完了）。

再実験する場合の候補は `05_comparison.md` 15節「同条件で複数回試す価値がある」を参照。

## 付随ファイル

| ファイル | 内容 |
|---|---|
| `01_hypothesis.md` | 当時の事故と2つの原因仮説、検証設計 |
| `02_baseline.md` | 仕様A の完成までの実行記録と baseline commit |
| `03_manual_result.md` | マニュアルモードでの仕様B追従結果 |
| `04_auto_result.md` | オートモードでの仕様B追従結果 |
| `05_comparison.md` | 比較・仮説評価・限界 |
| `raw/manual/` | マニュアルモード各工程の生出力と、渡した指示文の全文 |
| `raw/auto/` | オートモードの実行ログ、`--history` / `--status` の生出力 |

## 作業期間

- 開始: 2026-09-02
- 終了: 2026-09-03

## 関連する正式文書

- `docs/rules/project/70_feature_loop.md`（オートモードの正本）
- `docs/rules/project/20_workflow.md`（工程とマニュアルモードの仕様変更8ステップ）
- `docs/tutorials/005_automode_first_feature.md`
- `docs/tutorials/030_update_existing_feature.md`
- `tools/README.md`

## branch 構成

| branch | 内容 |
|---|---|
| `experiment/spec-change-baseline` | 仕様A を完成させた baseline |
| `experiment/spec-change-manual` | baseline から仕様B へ、マニュアルモードで追従 |
| `experiment/spec-change-auto` | baseline から仕様B へ、オートモードで追従 |

**いずれも main へ merge しない。push しない。削除しない。**

作業メモの配置上の注意: `README.md` / `01` / `02` は baseline branch で作成し、両 branch が継承する。
`03_manual_result.md` は manual branch、`04_auto_result.md` は auto branch で作成する。
`05_comparison.md` は両方の結果が揃った後に auto branch で作成し、そのとき `03_manual_result.md` を
参照用に auto branch へも複製する（feature 成果物は複製しない）。
