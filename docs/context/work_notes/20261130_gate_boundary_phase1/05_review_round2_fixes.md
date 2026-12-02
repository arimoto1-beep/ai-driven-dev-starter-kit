# 実装レビュー（2回目）の指摘への対応

この文書は、独立した再レビュー（判定 RETURN）の指摘 F-05 への対応経緯を残すためのものです。**仕様の正本ではありません。**

- レビュー日: 2026-12-01（ChatGPT による独立再レビュー。Linux で 453 件 PASS、スキップなし。F-01〜F-04 の修正を確認。新たに F-05 を再現）
- レビューでの判断: F-01〜F-04 の修正方針は採用。報告した残存リスクは、今回の保証範囲と制約を前提として許容。今回は F-05 の修正に限定する（大きな設計変更、リファクタリング、新機能の追加はしない）
- 対応日: 2026-12-01
- 再現スクリプトは共有されていないため、指摘の再現手順をもとに回帰テストを作成した

## 進め方

1. 指摘の再現手順と確認項目に沿って、回帰テストを `tests/tools/test_feature_runner.py` の末尾に追加した
2. 修正前の実装で FAIL することを確認した（6件中5件 FAIL。同じ feature の従来の復旧を確認する1件は、修正前も PASS）
3. 必要最小限の修正を行った
4. 正本（`70_feature_loop.md`「起動時の確認」）と `tools/README.md` を、修正後の動作に合わせて更新した

## F-05：別 feature へのロック引き継ぎ後、異常終了の記録が誤った feature に作成される（高）

### 再現（修正前、事実）

- feature A の Worker 実行中に中断 → feature B を指定して起動 → A の復旧（A に BLOCKED）→ B の Worker 実行中に中断
- このとき、ロックの `feature` は `demo_app/demo`（A）のままで、`record` だけが B のパスだった（`assert 'demo_app/demo' == 'demo_app/other'`）
- 記録先の feature を確定できない状態（ロックの feature が存在しない、feature と記録のパスが一致しない）でも、A または現在の feature に BLOCKED記録が作られた
- `begin_ai` は、ロックの feature 以外の Gate記録でも AI を起動する状態にした

### 原因

- `RunnerLock.reset()` が、引き継いだロックを新しい実行に使う際に `feature` を更新していなかった。`begin_ai()` も `stage` と `record` だけを更新していた
- そのため、B の異常終了後の復旧（`enter_lock()`）が、ロックの `feature`（A）を記録先にした
- `lock_context()` は、ロックの feature を確認できない場合に**現在の feature を代わりに使っていた**（別 feature に停止記録を作る経路）

### 修正

- `reset(ctx)`: 復元を確認してロックを引き継いだ後、ロックの `feature` を今回の実行の feature に更新する
- `begin_ai()`: Gate記録のパスがロックの feature の `gates/` 配下でなければ、AI を起動する状態にせず停止する（feature・stage・記録パスの整合性を保つ）
- `recovery_context()`（`lock_context()` を置き換え）: 異常終了の記録先は、ロックに残した feature。feature が存在しない、またはロック内の Gate記録のパス（`record`、書き直しが必要な `allowed` の記録）がその feature のものでなければ、記録先を確定できないとして None を返す。**現在の feature への代替はしない**
- `enter_lock()`: 記録先の確認を、ロックを引き継ぐ前（読み取り専用）に行う。確定できなければ、どの feature にも記録を作らず、ロックにも書かずに停止する
- 異常終了した feature には BLOCKED が記録されるため、通常実行では進まず、`--retry-blocked` で再開する（既存の仕組みのまま）

### 追加した回帰テスト（4関数、6件）

| テスト | 確認すること |
|---|---|
| `test_interrupt_after_taking_over_another_features_lock_is_recorded_in_own_feature` | A の復旧後に B の作業を開始できる。ロックの feature が B に更新される。B の異常終了後は B に BLOCKED が作られ、A には追加されない。B は通常実行では再開せず、`--retry-blocked` で再開できる |
| `test_recovery_target_that_cannot_be_determined_writes_nothing`（3件: feature が存在しない／記録パスが別 feature／書き直す記録が別 feature） | 記録先を確定できない場合、A・B のどちらを指定しても、ファイルもロックも変更せずに停止する |
| `test_recovery_in_the_same_feature_keeps_previous_behavior` | 同じ feature の従来の復旧（記録して停止、`--retry-blocked` で再開）を壊さない |
| `test_lock_never_starts_ai_for_a_record_outside_its_feature` | ロックの feature 以外の Gate記録では、AI を起動する状態（`phase: ai`）にしない |

## 実行結果（事実）

- 修正前: 新しい回帰テスト6件のうち5件が FAIL（同じ feature の復旧の1件は修正前も PASS）
- 修正後: 新しい回帰テスト6件すべて PASS
- リポジトリ全体 `python -m pytest`: 456 passed, 3 skipped（スキップはシンボリックリンクを作成するテスト。この Windows 環境では権限不足。Linux の再レビューでは PASS 済み）
- 実リポジトリのサンプル（`ascii_digit_masker`）の `--status` は `done` のまま
- 既存テストの期待値の変更はない

## 最終レビュー（独立再レビュー3回目）の結果

- レビュー日: 2026-12-03（ChatGPT による独立再レビュー）
- 判定: **GO**（第1段階の成果物を人間が承認）
- 確認範囲: round2 から round3 への差分、F-05 の修正内容、F-05 の回帰テスト6件、独立再現スクリプトによる F-05 の修正確認、F-01〜F-04 の修正の維持、旧形式の実サンプルとの互換性
- Linux でのリポジトリ全体のテスト: 459 passed、スキップなし（Windows でスキップされるシンボリックリンクの3件も PASS）
- 今回の仕様範囲で、追加修正を要する重大な問題はなし
- 既知の残存リスクは、これまでに定めた保証範囲と制約を前提として受け入れる
