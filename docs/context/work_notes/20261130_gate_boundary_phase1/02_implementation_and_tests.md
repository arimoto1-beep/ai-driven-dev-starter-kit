# 実装とテストの記録

この文書は、実装とテストの経緯を残すためのものです。**仕様の正本ではありません。**

## 進め方（ルートB）

`docs/rules/project/20_workflow.md` の「仕様変更の進め方」に従いました。

1. 正本の更新: `70_feature_loop.md`、`50_ai_permissions.md`
2. 下流の更新: `prompts/review_stage.md`、`prompts/run_stage.md`、`docs/templates/gate_record_template.md`、`tools/README.md`、`.gitignore`
3. テストの作成（仕様から先に作成し、修正前の実装で FAIL することを確認）
4. 実装: `tools/feature_runner.py`、`tools/cp3_review_html.py`
5. 整合の確認と全テストの実行

## テストを先に作った方法

- 新しいテストは `tests/tools/test_feature_runner.py` の末尾「Gate と人間承認の境界（第1段階）」にまとめた
- 異常な記録は `ScriptedAI` と `write_exact` で**補完せずにそのまま**書く。`FakeAI` の既定値補完には頼らない
- `FakeAI` は、指定されていない項目だけを runner から渡された値で補うように変更した（正しく振る舞う Reviewer の擬似）。値に `None` を指定すると、その項目を出力しない

### 修正前の実装での確認（事実）

修正前の `tools/feature_runner.py` に対し、リポジトリ外の一時ディレクトリへテストを複製して実行した。

- 新しい関数がないことによる `AttributeError` と、動作の違いを区別するため、新しい関数を「旧来の動作のまま」埋める最小の受け皿（一時コード）を置いた。検出・停止の機能は何も追加していない
- sandbox の設定は、修正前の runner が展開できる `{feature_dir}/gates/` に戻して実行した
- 結果: **95 failed, 306 passed, 1 skipped, 6 deselected**
  - FAIL した 95 件は、すべて新しいテストまたは仕様変更で期待値を変えたテスト
  - 修正前の実装でも PASS したのは、互換性・正常系を守るためのテスト（例: 別 feature の同じ連番、完了後の再作業、v1 サンプルの互換）
  - deselected の 6 件は `KeyboardInterrupt` を送出するテスト。修正前の実装は中断を処理しないため、**pytest のセッション自体が途中で止まった**（これ自体が問題の再現）

## 既存テストの期待値の変更

| テスト | 区分 | 内容 |
|---|---|---|
| `test_stage_role_scopes_differ_at_cp3` | 仕様変更 | Reviewer の範囲が `gates/` 全体から、指定された Gate記録1件になった |
| `test_reviewer_scope_is_gates_only_before_cp3` → `test_reviewer_scope_is_the_designated_record_before_cp3` | 仕様変更 | 同上 |
| `test_manufacturing_worker_cannot_touch_approved_spec` | 仕様変更 | Worker の違反は Reviewer へ渡さず、runner が `BLOCKED(guard_violation)` として記録する |
| `test_rework_blocked_by_manufacturing_preflight` | 仕様変更 | 仕様未承認での `--rework G1` は、明示操作の位置制限で記録を作らずに拒否する。Preflight の確認は、位置制限を通る状態（完了後に仕様を変更）で行うよう追加した |
| sandbox の設定（`SANDBOX_CONFIG`） | 仕様変更 | `stage_*_reviewer` を `{gate_record}` にした（実際の設定と同じ） |
| sandbox のテンプレート | テストの不備 | V10 の基準となる Gate記録テンプレートが sandbox になかったため追加した |
| `assert_rejected`（新しいテスト内） | テストの不備 | 不正な記録が残っている間に `check_spec_baseline` が False になることを期待していたが、承認した設計は「復元まですべての入口で停止し、復元後はその記録を使えない」こと。入口の拒否と復元後の確認に書き直した |

## 実行結果（事実）

- `python -m pytest`（リポジトリ全体）: **434 passed, 1 skipped**
- `tests/tools`: 407 passed, 1 skipped
- skip の 1 件は `test_symlinked_record_refuses_run`。この Windows 環境ではシンボリックリンクを作成する権限がない

pytest は `--basetemp` をリポジトリ外に指定して実行した（既知の PermissionError の回避）。

## Windows での確認（事実）

この作業は Windows 11 上で行った。

- `process_alive`: 自分自身・動作中の子プロセスは True、終了した子プロセスは False（`test_process_alive_on_this_platform`）。Windows では `os.kill(pid, 0)` がプロセスを終了させるため、`OpenProcess` と `GetExitCodeProcess` を使う
- 別プロセスの runner がロックを保持している間は、何も書かずに停止する。そのプロセスを終了させると、引き継いで続行する（`test_lock_held_by_another_running_runner_refuses`。実際に子プロセスでロックを取得して確認）
- 8 スレッドで同時にロックを取得し、1 つだけが成功する（`test_lock_can_be_acquired_by_only_one_contender`）
- AI が実行中のプロセスを起動したまま runner が中断された状態では、再開しない（`test_previous_ai_still_running_refuses_and_keeps_lock`。実際の子プロセスで確認）

**未確認**: Linux / macOS では実行していない。シンボリックリンクのテストは、この環境では実行できていない。

## 旧形式との互換性（事実）

- 実サンプル `docs/cli_text_masker/features/ascii_digit_masker`（v1 記録 7 件）を一時環境へ複製し、状態判定が `done` のまま、AI を起動せず「完了しました」となり、ロックが残らないことを確認した（`test_actual_sample_v1_records_remain_compatible`）
- 実リポジトリで `--status` / `--history` / `--dry-run` を実行し、表示が従来どおり（`done`、G1/G2/CP3 は判定不能）で、`git status` が変わらず、ロックが作られないことを確認した
- `approval_items_hash` を持たない記録は、従来どおりの承認判定（`test_legacy_record_without_items_hash_keeps_old_rule`）
