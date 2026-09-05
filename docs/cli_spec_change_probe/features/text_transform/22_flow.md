# 関数呼び出し定義

## 対象機能

`cli_spec_change_probe` の `text_transform` feature（入力文字列の文字順を逆にして返す機能）

## 処理の入口

- CLI entrypoint から `transform_text()` 関数が直接呼び出される

## CLI実行時の呼び出し流れ

1. entrypoint が CLI 引数から文字列を取得
2. entrypoint が `transform_text(text)` を呼び出す
3. `transform_text()` が文字列を逆順にして返す
4. entrypoint が結果を標準出力に出力
5. entrypoint が終了コードを返す

## 呼び出し関係

```text
entrypoint
  └─ transform_text(text: str) -> str
```

## 責務の分担

| 関数名 | 責務 |
|---|---|
| `entrypoint` | CLI 引数解析、`transform_text()` の呼び出し、結果出力、終了コード管理 |
| `transform_text` | 入力文字列の文字順を逆にして返す（純粋な文字列変換） |

## エラー時の流れ

- 仕様上、feature は `str` 以外の入力型チェックを実装しない
- 入力型チェックが必要な場合、entrypoint で実施
- entrypoint で エラーが発生した場合は、エラーメッセージを出力して終了コード非ゼロで終了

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
