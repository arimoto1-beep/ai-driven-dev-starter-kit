This spec change isn't a fresh design task — it modifies an already-completed, human-accepted feature. Before touching `21_design.md`, here's what I found:

**What changed** (uncommitted diff in `20_spec.md`):
- REQ-001 and the expected behavior changed from **identity transform** ("return the string as-is") to **reverse the string**.

**Current state of this feature** (all committed, per `gates/` and `tasks.md`):
- CP1 (仕様承認) — human approved the *old* spec (`spec_hash: a575e228...`), `gates/0001_..._cp1.md`
- G1 (`21_design.md`/`22_flow.md`) — PASS
- G2 (`23_test_plan.md`/`24_review_checklist.md`) — PASS
- CP3 — **human already accepted this feature as a completed deliverable** (`gates/0006_..._cp3.md`, checked "この feature を完成成果物として受け入れる"), with implementation (`src/cli_spec_change_probe/features/text_transform.py`, `return text`) and 6 passing tests, all built for the identity-transform behavior.

**Why I'm stopping here instead of just editing `21_design.md`:**

Per `docs/rules/project/20_workflow.md`:
> 承認後に `20_spec.md` を変更すると、その承認は無効になります。再レビューと再承認が必要です。

This is a ルートB spec change (external behavior changes: REQ-001, expected output) against a feature that already has a **human-accepted** baseline. CLAUDE.md explicitly directs me to follow "仕様変更の進め方" for spec changes, and that flow's entry point is `prompts/analyze_code_change_impact.md` (impact analysis, no file changes) → human confirms 正本・更新範囲・進むフロー → *then* the standard 8-step reflection (which does include updating `21_design.md`, but also `22_flow.md`, `23_test_plan.md`, `24_review_checklist.md`, implementation, and tests — not just design in isolation). Jumping straight to `create_function_design.md` would skip that impact/scope confirmation and would leave the CP1 approval and CP3 acceptance silently invalidated without anyone deciding how to handle the already-accepted implementation.

**How would you like to proceed?**
1. Run `prompts/analyze_code_change_impact.md` first (recommended — matches the documented flow), or
2. Confirm you've already decided the scope and want me to proceed directly to updating `21_design.md` now (understanding that `22_flow.md`, `23_test_plan.md`, `24_review_checklist.md`, the implementation, and tests will all need follow-up updates, and CP1/CP3 will need re-approval).
