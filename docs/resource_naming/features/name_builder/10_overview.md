# 機能概要

## 対象機能

`resource_naming` / `name_builder`

## 概要

入力された文字列に prefix を付け、リソース名として返す。

prefix の具体的な値は機能設計で定める。
この feature は文字列の組み立てのみを担当し、CLI処理や外部I/Oは行わない。
