All other feature/entrypoint/integration tests pass with no regressions.

## 作業完了報告

**変更したファイルと理由**
- `src/cli_spec_change_probe/features/text_transform.py` — 恒等変換 → 文字順反転（`text[::-1]`）へ変更。`20_spec.md` REQ-001（仕様変更済み）・`21_design.md` の関数定義に合わせた。
- `tests/cli_spec_change_probe/features/test_text_transform.py` — `23_test_plan.md` の TV-001〜007 全観点に対応させて更新（TV-001 の期待値を反転結果に修正、TV-006 の期待値を反転結果に修正、TV-007 回文テストを新規追加）。

**実装内容**: `transform_text(text: str) -> str` は標準ライブラリのスライスのみで文字順を反転して返す。外部ライブラリ不使用（REQ-004）、標準出力なし（REQ-003）、型チェック・独自例外なし（仕様の対象外）。

**実施した検証**
```
python -m pytest tests/cli_spec_change_probe/features/test_text_transform.py -v
→ 7 passed
python -m pytest --ignore=tests/tools
→ 34 passed（全 feature/entrypoint/結合試験、回帰なし）
```
`tests/tools/` は `PermissionError: WinError 5`（`pytest-of-aricy` 一時ディレクトリへのアクセス拒否）で 173件エラー。今回の変更や `tools/` の内容とは無関係な、この環境固有の既存事象（`tools/` は保護対象で今回の変更範囲外）と判断。

**上流資料との整合確認**: `20_spec.md`→`21_design.md`→`22_flow.md`→`23_test_plan.md`→`24_review_checklist.md` の対応を確認済み。実装は各資料と矛盾なし。

**未対応事項・残課題**
- Gate記録の再承認（人間が別途実施、`tasks.md` に記載済み）
- `tasks.md` 更新候補: 「実装（`src/`）が旧仕様のままのため、更新要否の確認」の行を「実装済み（`transform_text` が文字順反転に更新済み。テストも更新済み、`python -m pytest` で確認済み）」に更新することを提案。実際の更新は人間が判断。

**更新しなかった資料と理由**: `20_spec.md`〜`24_review_checklist.md` は今回の作業範囲外（指定は実装ファイルとテストファイルのみ）のため未更新。

### レビュー補助メモ
1. 判断が分かれそうだった点: なし
2. 採用した判断と理由: `21_design.md` の「実装時の注意点」が指定するスライス（`text[::-1]`）をそのまま採用。標準ライブラリ範囲で最も単純な実装のため。
3. 採用しなかった案: なし（設計書が実装方式を明示していたため他案は検討していない）
4. 仮置きした前提: なし
5. 人間に確認してほしい点: `tests/tools/` の `PermissionError` はこの環境固有の事象と判断したが、CI等の別環境で `tools/` のテスト状況を確認いただきたい（今回の変更対象外のため深追いしていない）。
