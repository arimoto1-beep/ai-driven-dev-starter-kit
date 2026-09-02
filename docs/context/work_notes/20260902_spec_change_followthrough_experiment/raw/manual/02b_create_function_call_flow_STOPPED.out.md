I have enough context now — this isn't a routine "create the flow doc" task. Here's what I found before touching anything:

## この feature は既に完成・受け入れ済みです

`docs/cli_spec_change_probe/features/text_transform/` は、オートモードで **CP1 → G1 → G2 → CP3 まで完走済み**です。

- CP1 (`gates/0001_..._cp1.md`)：`20_spec.md` を人間承認済み（`spec_hash: a575e228...` = 「そのまま返す」旧仕様）
- G1 (`gates/0004_..._g1.md`)：`21_design.md`・`22_flow.md` を PASS（恒等変換の設計）
- G2 (`gates/0005_..._g2.md`)：`23_test_plan.md`・`24_review_checklist.md` を PASS
- **CP3 (`gates/0006_..._cp3.md`)：`verdict: PASS`、人間が「完成成果物として受け入れる」に既にチェック済み**
- 実装・テストも存在：`src/cli_spec_change_probe/features/text_transform.py`（`return text`）、対応するテスト6件

## それに対して `20_spec.md` が未コミットで書き換わっています

作業ツリーの `20_spec.md` は「そのまま返す」→「**文字順を逆にして返す**」へ変更済み（REQ-001、期待出力とも変更）ですが、`21_design.md`・`22_flow.md`・実装・テストはすべて**旧仕様（恒等変換）のまま**です。

## なぜここで `22_flow.md` を直接作り直さないか

- `project/20_workflow.md`：「**承認後に `20_spec.md` を変更すると、その承認は無効になります。再レビューと再承認が必要**」→ CP1 の承認、ひいては G1/G2/CP3 も前提が崩れています。
- これは `core/10_workflow.md` の**ルートB（正式資料を正本として下流へ反映する変更）＝仕様変更**に当たり、`project/20_workflow.md` の「仕様変更の進め方」（`analyze_code_change_impact.md` → 人間が正本・更新範囲・進むフローを確認 → 標準8ステップ）に従う必要があります。標準8ステップの反映順は **正本(spec) → `21_design.md` → `22_flow.md` → …** であり、`22_flow.md` を先に作ることはこの順序に反します。
- `create_function_call_flow.md` 自体の作業範囲（手順2「関数設計に矛盾がないか確認」）に照らしても、`21_design.md` は新仕様と明確に矛盾しています（恒等変換 vs 逆順変換）。このプロンプトでは `21_design.md` の変更は許可されていないため、矛盾を残したまま `22_flow.md` だけ書き換えることはできません。

**AGENTS.md/CLAUDE.md が明示する通り、仕様変更時は `project/20_workflow.md` の「仕様変更の進め方」に従う必要があるため、ここで一旦停止します。** ファイルは何も変更していません。

人間判断をお願いしたい点:

1. これは意図した仕様変更（ルートB）という理解でよいか
2. CP1 の再承認、および G1/G2/CP3 の再実施が必要という理解でよいか
3. 先に `prompts/analyze_code_change_impact.md` で影響分析を行ってから進めるか、それとも影響範囲（`21_design.md`・`22_flow.md`・`23_test_plan.md`・`24_review_checklist.md`・実装・テスト・Gate記録一式）は明らかなので直接「仕様変更の進め方」標準8ステップへ進めてよいか

ご指示があれば、まず `21_design.md` の更新（対象プロンプト `prompts/create_function_design.md`）から着手します。
