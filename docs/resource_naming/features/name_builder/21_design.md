# 関数設計

## 対象機能

`resource_naming` / `name_builder`

## 前提

- 正式な命名規則の参照先: `docs/resource_naming/naming_rules.md`
- 正式な prefix は `prd-` に確定している
- 外部ライブラリは使用しない

## 関数一覧

| 関数名 | 役割 |
|---|---|
| `build_name(value: str) -> str` | prefix と入力文字列を連結して返す |

## 関数詳細

### `build_name`

- 入力: `value: str`
- 出力: `str`
- 使用する prefix: `prd-`（`docs/resource_naming/naming_rules.md` で確定）
- 空文字列の場合は `prd-` を返す
- 標準出力は行わない
- 型チェックや独自例外は今回の対象外

## エラー処理方針

型チェックと独自例外は仕様の対象外のため、実装では対象外とする。

## 共通化候補

今回は対象外。

## 実装時の注意点

- 初学者が読めるシンプルな実装にする
- 外部ライブラリは使わない
- 仕様にない便利機能を追加しない

## 今回やらないこと

- CLI entrypoint の作成・変更
- prefix の値を実行時に切り替える仕組み
- 設定ファイルの読み込み

## レビュー観点

- 仕様を満たせる関数構成になっていること
- 関数の責務が大きすぎないこと
- 異常系の扱いが明確であること
- 不要な関数や過剰な抽象化がないこと

## 補足

prefix `prd-` は `docs/resource_naming/naming_rules.md` で確定している。
