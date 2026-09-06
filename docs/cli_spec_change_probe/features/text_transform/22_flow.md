# 関数呼び出し定義

## 対象機能

`cli_spec_change_probe` / `text_transform`

## 処理の入口

- `transform_text(text: str) -> str`（`21_design.md` の関数定義どおり）
- CLI引数解析・標準出力は `entrypoint.py` の責務であり、本 feature の対象外（`10_overview.md` を参照）

## CLI実行時の呼び出し流れ

1. entrypoint（対象外）が CLI引数 `--text` を受け取る
2. entrypoint（対象外）が `transform_text(text)` を呼び出す
3. `transform_text` が入力文字列の文字順を逆にして返す
4. entrypoint（対象外）が戻り値を標準出力へ1行で出力する

## 呼び出し関係

```text
呼び出し元（entrypoint、今回は対象外）
  → transform_text(text: str) -> str
```

## 責務の分担

| 関数名 | 責務 |
|---|---|
| `transform_text` | 入力文字列の文字順を逆にした文字列を返す（逆順変換） |

## エラー時の流れ

- この feature はエラー処理を行わない。`str` 以外の入力に対する挙動は `20_spec.md` の対象外であり、本 flow でも独自の異常系処理を追加しない。

## 実装時の注意点

- 関数設計と矛盾しないようにする
- CLI処理とロジック処理の責務を混ぜない
- 仕様にない処理を追加しない

## レビュー観点

- 関数設計と呼び出し定義に矛盾がないこと
- 処理の流れが追いやすいこと
- エラー時の流れが明確であること
- 不要に複雑な呼び出し構成になっていないこと

## 補足

該当なし
