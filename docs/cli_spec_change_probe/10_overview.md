# cli_spec_change_probe 概要

## 目的

入力された ASCII 文字列を1つ受け取り、決められた変換を行った文字列を標準出力へ返す CLI。

## 背景

文字列変換を1つだけ持つ最小構成の CLI として用意する。

## 想定する利用者

- コマンドラインから短い文字列を変換したい利用者

## 実行単位

- コマンド/アプリ名: `cli_spec_change_probe`
- 種別: `cli`
- 入口ファイル: `src/cli_spec_change_probe/entrypoint.py`

## 実行イメージ

    python src/cli_spec_change_probe/entrypoint.py --text abc123

## このコマンド/アプリが担当すること

- ASCII 文字列1つを受け取り、`text_transform` feature へ渡す
- 変換結果を標準出力へ1行で出力する

## このコマンド/アプリが担当しないこと

- ファイル入出力
- 外部API連携
- 複数文字列の一括処理
- 設定ファイルの読み込み

## Boundary

### 入力境界

- CLI引数 `--text` で受け取る ASCII 文字列1つ

### 出力境界

- 標準出力へ変換結果を1行（末尾に改行1つ）で出力する
- 終了コード 0

### 外部依存

- なし（標準ライブラリのみ）

### 変更してよい範囲

- `docs/cli_spec_change_probe/`
- `src/cli_spec_change_probe/`
- `tests/cli_spec_change_probe/`

### 原則として変更しない範囲

- `AGENTS.md`
- `prompts/`
- `docs/templates/`
- `src/common/`
- 他のコマンド/アプリ配下

## 機能一覧

| feature | 役割 | ドキュメント | 状態 |
|---|---|---|---|
| `text_transform` | ASCII 文字列を仕様どおりに変換して返す | `docs/cli_spec_change_probe/features/text_transform/` | 未着手 |

## 共通設計書

今回は対象外。

| 設計書 | 内容 | 利用する feature | 状態 |
|---|---|---|---|
| `common_design/30_common_design_index.md` | 共通設計書一覧 | 全体 | 今回は対象外 |
| `common_design/31_file_design.md` | ファイル設計 | 今回は対象外 | 今回は対象外 |
| `common_design/32_data_design.md` | 共通データ設計 | 今回は対象外 | 今回は対象外 |
| `common_design/33_db_design.md` | DB設計 | 今回は対象外 | 今回は対象外 |

## feature 分割方針

文字列変換のロジックを `text_transform` feature に閉じ込め、`entrypoint.py` には引数受け取りと出力だけを置く。
feature は1つだけとし、分割しない。

## entrypoint の責務

- CLI引数 `--text` を受け取る
- `text_transform` feature を呼び出す
- 戻り値を標準出力へ1行で出力する
- 終了コード 0 を返す

## entrypoint に入れないこと

- 文字列変換ロジック本体
- feature 固有の判断
- 共通化候補の実装
- 仕様にない便利機能

## features 配下の責務

- ASCII 文字列に対する変換処理
- 単体テスト可能なロジック

## common の扱い

`src/common/` は共通処理置き場だが、AIは人間の明示指示なしに作成・更新しない。
共通化候補がある場合は、実装せず提案として記録する。

## 今回やらないこと

- 複数 feature への分割
- ファイル入出力
- 対話モード

## 未決事項

| 項目 | 内容 | 判断が必要な理由 |
|---|---|---|
| なし | | |

## 仕様変更時の扱い

実装中に仕様変更が必要だと判断した場合は、実装で勝手に吸収しない。
まず作業を止め、変更が必要だと判断した理由、影響を受ける feature、修正が必要なドキュメント、
実装への影響、テストへの影響を整理する。
必要に応じて、対象 feature の `20_spec.md` に戻って見直す。

## 変更時の注意点

- `entrypoint.py` を厚くしない
- feature の責務を曖昧にしない
- `src/common/` へ勝手に共通化しない
- 他のコマンド/アプリ配下を変更しない
- 仕様にない便利機能を追加しない

## 補足

該当なし
