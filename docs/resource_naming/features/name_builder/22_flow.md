# 関数呼び出し定義

## 対象機能

`resource_naming` / `name_builder`

## 処理の入口

`build_name(value: str) -> str`

## 参照する命名規則

正式なprefixは `docs/resource_naming/naming_rules.md` に従う。未確定の間は `tmp-` を使用する。

## 処理の流れ

1. `value` を受け取る
2. 現在の設計で定められた prefix `tmp-` を先頭へ付ける
3. 連結した文字列を `str` として返す
4. 標準出力は行わない

## 呼び出し関係

```text
呼び出し元
  ↓
build_name(value)
  ↓
"tmp-" + value
  ↓
戻り値
````

## エラー時の流れ

今回は対象外。
