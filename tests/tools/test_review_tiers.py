"""多段階レビュー（tools/review_tiers.py と tools/feature_runner.py の差し込み口）のテスト。

AI CLI は起動しない。run_ai を擬似AIへ差し替えて検証する。
機械チェックの pytest だけは、一時リポジトリの中で実際に実行する。
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))

import claude_cost as cc  # noqa: E402
import feature_runner as fr  # noqa: E402
import review_tiers as rt  # noqa: E402

CONFIG = {"stages": "CP1, G1, G2, CP3"}
HEADINGS = {"CP1": "仕様承認", "G1": "設計進行承認", "G2": "実装工程進行承認", "CP3": "受け入れ判断"}

BASE_CONFIG = """base_level_create_feature_spec       = 2
base_level_create_function_design    = 2
base_level_create_function_call_flow = 1
base_level_create_test_design        = 2
base_level_create_review_checklist   = 2
base_level_implement_feature         = 1
base_level_review_stage              = 2
model_cheap    = m-cheap
model_standard = m-standard
model_strong   = m-strong
ai_command     = fake,{instruction},{model},{session_id}
stages               = CP1, G1, G2, CP3
human_gates          = CP1, CP3
spec_stage           = CP1
spec_artifact        = {feature_dir}/20_spec.md
max_rounds           = 3
max_returns_per_gate = 3
review_independence  = separate_context
approval_heading_cp1 = 仕様承認
approval_heading_g1  = 設計進行承認
approval_heading_g2  = 実装工程進行承認
approval_heading_cp3 = 受け入れ判断
human_note_heading   = 気になる点
stage_cp1_worker    = {feature_dir}/20_spec.md
stage_cp1_reviewer  = {gate_record}
stage_g1_worker   = {feature_dir}/21_design.md, {feature_dir}/22_flow.md
stage_g1_reviewer = {gate_record}
stage_g2_worker    = {feature_dir}/23_test_plan.md, {feature_dir}/24_review_checklist.md
stage_g2_reviewer  = {gate_record}
stage_cp3_worker   = src/{app}/features/, tests/{app}/
stage_cp3_reviewer = {gate_record}, {feature_dir}/25_review_result.md
stage_g1_artifacts  = {feature_dir}/21_design.md, {feature_dir}/22_flow.md
stage_g2_artifacts  = {feature_dir}/23_test_plan.md
stage_cp3_artifacts = src/{app}/features/{feature}.py, tests/{app}/features/test_{feature}.py
stage_cp1_prompts   = prompts/create_feature_spec.md
stage_g1_prompts  = prompts/create_function_design.md, prompts/create_function_call_flow.md
stage_g2_prompts   = prompts/create_test_design.md
stage_cp3_prompts  = prompts/implement_feature.md
"""

TIERED = "review_tiers_cp1 = mech, pre, full\nreview_tiers_cp3 = mech, pre, full\n"

GATE_TEMPLATE = """---
schema: gate_record/v2
---

# Gate記録

## 人間確認欄

### 仕様承認

- [ ] 回答した
- [ ] 承認する

### 設計進行承認

- [ ] 回答した
- [ ] 承認する

### 実装工程進行承認

- [ ] 回答した
- [ ] 承認する

### 受け入れ判断

- [ ] 回答した
- [ ] 承認する

### 気になる点

```text

```
"""

SPEC_TEMPLATE = "# 仕様\n\n## 必須要件\n\n- 未定\n\n## 今回やらないこと\n\n- 未定\n"
GOOD_SPEC = "# 仕様\n\n## 必須要件\n\n- REQ-001: 入力を出力する\n\n## 今回やらないこと\n\n- なし\n"
NO_REQ_SPEC = "# 仕様\n\n## 必須要件\n\n- 入力を出力する\n\n## 今回やらないこと\n\n- なし\n"


# ---------------------------------------------------------------- 一時リポジトリ


def make_sandbox(tmp_path, extra_config=TIERED, spec=GOOD_SPEC):
    """git リポジトリ、設定、対象 feature を持つ一時環境。"""
    for args in (["init", "-q"], ["config", "user.email", "t@example.com"],
                 ["config", "user.name", "t"]):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)

    doc = tmp_path / fr.CONFIG_DOC
    doc.parent.mkdir(parents=True)
    doc.write_text("```feature_loop\n" + BASE_CONFIG + extra_config + "```\n", encoding="utf-8")

    templates = tmp_path / "docs/templates"
    templates.mkdir(parents=True)
    (templates / "gate_record_template.md").write_text(GATE_TEMPLATE, encoding="utf-8")
    (templates / "20_spec_template.md").write_text(SPEC_TEMPLATE, encoding="utf-8")

    feature_dir = "docs/demo_app/features/demo"
    target = tmp_path / feature_dir
    target.mkdir(parents=True)
    (target / "20_spec.md").write_text(spec, encoding="utf-8")

    for name in ("21_design.md", "22_flow.md", "23_test_plan.md"):
        (target / name).write_text(f"# {name}\n", encoding="utf-8")

    source = tmp_path / "src/demo_app/features/demo.py"
    source.parent.mkdir(parents=True)
    source.write_text("def echo(text):\n    return text\n", encoding="utf-8")

    test = tmp_path / "tests/demo_app/features/test_demo.py"
    test.parent.mkdir(parents=True)
    test.write_text("def test_echo():\n    assert 1 + 1 == 2\n", encoding="utf-8")

    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=tmp_path, check=True)

    config = fr.read_config(tmp_path)
    ctx = {"app": "demo_app", "feature": "demo", "feature_dir": feature_dir}

    return tmp_path, config, ctx


@pytest.fixture
def sandbox(tmp_path):
    return make_sandbox(tmp_path)


def with_config(root, **values):
    """設定ブロックへ項目を追加して、読み直す。"""
    doc = root / fr.CONFIG_DOC
    text = doc.read_text(encoding="utf-8").rstrip("\n")
    assert text.endswith("```")
    added = "".join(f"{key} = {value}\n" for key, value in values.items())
    doc.write_text(text[:-3] + added + "```\n", encoding="utf-8")
    return fr.read_config(root)


def parse_instruction(instruction: str) -> dict[str, str]:
    fields = fr.parse_flat(instruction.split("\n", 1)[1], ":")
    fields["prompt"] = instruction.splitlines()[0]
    fields["_text"] = instruction
    return fields


def approval(heading: str, checked: bool) -> str:
    mark = "x" if checked else " "
    return f"\n### {heading}\n\n- [{mark}] 回答した\n- [{mark}] 承認する\n"


def write_front(path: Path, front: dict, body: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["---", *[f"{k}: {v}" for k, v in front.items()], "---", "", body]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------- 擬似AI


HUMAN = ("未対応", "人間判断")
CP1_DESTS = ("stage内", "人間判断")
CARRY_OK = {"指摘の要約": "要求の確認先が書かれていない", "採否": "不採用",
            "根拠": "20_spec.md の必須要件を読み、確認先が書かれていることを確認した"}


def carry(skip=(), extra=(), heading="## 事前レビューからの申し送り", adopt=None,
          forget=False, resolve=True, **over):
    """Gate記録の「事前レビューからの申し送り」を書く。渡された指摘（P-...）を1件ずつ書く。

    skip は書かない ID、extra は余分に書く ID、over は項目の値の差し替え（None で行ごと省く）。
    adopt は {申し送りの ID: 正式な FINDING の状態}。採用として書き、FINDING（F-9xx）も書く。
    同じ試行の前の回に書いた記載（申し送りと、採用した FINDING）は、そのまま残す。
    forget=True なら前の回の記載を捨てる。resolve=True なら、残した FINDING を「対応済み」にする。
    """
    def _carry(root, info):
        record = info.get("pre_findings_record", "")
        text = (root / record).read_text(encoding="utf-8") if record else ""
        gate = root / info["Gate記録ファイル"]
        old = gate.read_text(encoding="utf-8") if gate.is_file() and not forget else ""
        old_p = dict(re.findall(r"^### (P-\d+)\n\n((?:- .*\n)+)", old, flags=re.MULTILINE))
        old_f = re.findall(r"^### F-\d+\n\n(?:\|.*\n)+", old, flags=re.MULTILINE)
        now = [name for name in re.findall(r"^## (P-\d+)\s*$", text, flags=re.MULTILINE)
               if name not in skip]
        ids = sorted(set(old_p) - set(skip) | set(now)) + list(extra)

        if not ids:
            return ""

        findings = [chunk.replace("| 状態 | 未対応 |", "| 状態 | 対応済み |") if resolve else chunk
                    for chunk in old_f]
        lines = ["", heading, ""]
        for position, name in enumerate(ids):
            if name in old_p and position < len(ids) - len(extra) and not (adopt and name in adopt):
                lines += [f"### {name}", "", old_p[name]]
                continue
            values = {**CARRY_OK, **over}
            if adopt and name in adopt:
                formal = "F-9" + name[-2:]
                values["採否"] = f"採用（{formal}）"
                findings += [f"### {formal}", "", "| 項目 | 内容 |", "|---|---|",
                             "| 内容 | 申し送りを確認して採用した |", f"| 状態 | {adopt[name]} |", ""]
            lines += [f"### {name}", ""]
            lines += [f"- {key}: {value}" for key, value in values.items() if value is not None]
            lines.append("")
        return "\n".join((["", "## FINDING", ""] + findings if findings else []) + lines)
    return _carry


def review(verdict="PASS", carry_with=None, **over):
    """渡された値をそのまま転記する、正しく振る舞う本格レビュー。None の項目は書かない。

    事前レビューから指摘を申し送られた場合は、採否も書く（既定は、根拠つきで全件不採用）。
    carry_with で書き方を差し替える。
    """
    write_carry = carry() if carry_with is None else carry_with

    def _review(root, info):
        front = {
            "schema": "gate_record/v2", "gate": info["stage"], "run_seq": info["run_seq"],
            "mode": info.get("mode", "auto"), "recorded_by": "reviewer",
            "verdict": verdict, "next_step": "GO" if verdict == "PASS" else "",
            "return_to": "",
            "triggered_by": info.get("triggered_by", ""),
            "spec_hash": info.get("spec_hash", ""),
            "artifacts_hash": info.get("artifacts_hash", ""),
            "approval_items_hash": info.get("approval_items_hash", ""),
            "review_flow": info.get("review_flow", ""),
            "pre_findings": info.get("pre_findings"),
        }
        front.update(over)
        front = {k: v for k, v in front.items() if v is not None}
        body = "# Gate記録\n"
        if info.get("human_gate") == "yes" and verdict == "PASS":
            body += approval(HEADINGS[info["stage"]], False)
        body += write_carry(root, info)
        write_front(root / info["Gate記録ファイル"], front, body)
    return _review


def draft(states=(), unchecked=(), front=None, body=None):
    """事前レビューの下書きを書く。states は指摘ごとの状態、または (状態, 対応先)。

    対応先を省いた指摘は「stage内」（この stage の Worker が直せる）。
    """
    pairs = [(s, "stage内") if isinstance(s, str) else tuple(s) for s in states]

    def _pre(root, info):
        values = {
            "schema": "review_tier_draft/v2", "gate": info["stage"], "gate_seq": info["gate_seq"],
            "findings_total": len(pairs),
            "findings_open": sum(1 for state, _ in pairs if state == "未対応"),
            "viewpoints_unchecked": len(unchecked),
        }
        values.update(front or {})
        text = body

        if text is None:
            lines = ["# 事前レビュー（下書き）", "", "## 確認した観点", "",
                     "| 観点 | 結果 | 何を見て判断したか |", "|---|---|---|", "| ID | 問題なし | 仕様書 |",
                     "", "## 未確認の観点", ""]
            lines += [f"- {item}" for item in unchecked] or ["- なし"]
            lines += ["", "## 指摘", ""]
            for number, (state, dest) in enumerate(pairs, 1):
                lines += [f"### F-{number:03d}", "", "| 項目 | 内容 |", "|---|---|",
                          "| 種別 | 欠落 |", "| 対象 | 20_spec.md |", "| 根拠 | 観点「ID」 |",
                          f"| 内容 | 指摘 {number} の内容 |", f"| 状態 | {state} |",
                          f"| 対応先 | {dest} |", ""]
            if not pairs:
                lines.append("なし")
            text = "\n".join(lines)

        write_front(root / info["下書きファイル"], values, text)
    return _pre


def steps(*actions):
    """呼ばれるたびに次の動作を実行する。最後の動作は繰り返す。"""
    state = {"n": 0}

    def _step(root, info):
        action = actions[min(state["n"], len(actions) - 1)]
        state["n"] += 1
        if action:
            action(root, info)
    return _step


class TierAI:
    """run_ai の差し替え。Worker / 事前レビュー / 本格レビューの動作を関数で与える。"""

    def __init__(self, worker=None, pre=None, reviewer=None, codes=None):
        self.actions = {"worker": worker, "pre": pre or draft(), "reviewer": reviewer or review()}
        self.codes = codes or {}
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, root, argv):
        info = parse_instruction(argv[1])
        info["_model"] = argv[2]
        info["_session"] = argv[3] if len(argv) > 3 else ""

        if fr.REVIEWER_PROMPT in info["prompt"]:
            role = "reviewer"
        elif rt.PRE_PROMPT in info["prompt"]:
            role = "pre"
        else:
            role = "worker"

        self.calls.append((role, info))
        action = self.actions[role]

        if action:
            action(root, info)

        return self.codes.get(role, 0)

    def roles(self) -> list[str]:
        return [role for role, _ in self.calls]

    def of(self, role: str) -> list[dict]:
        return [info for called, info in self.calls if called == role]


def install(monkeypatch, **kwargs) -> TierAI:
    ai = TierAI(**kwargs)
    monkeypatch.setattr(fr, "run_ai", ai)
    return ai


def run(root, config, ctx, **kwargs):
    once = kwargs.pop("once", False)
    dry_run = kwargs.pop("dry_run", False)
    return fr.cmd_run(root, config, ctx, once, dry_run, **kwargs)


def latest_front(root, ctx) -> dict:
    return fr.read_front_matter(fr.latest_record(root, ctx["feature_dir"]))


def tier_names(root, ctx) -> list[str]:
    return [path.name for path in rt.tier_records(root, ctx)]


def tier_fronts(root, ctx, tier: str) -> list[dict]:
    fronts = [rt.split_front(path.read_text(encoding="utf-8"))[0] for path in rt.tier_records(root, ctx)]
    return [front for front in fronts if front.get("tier") == tier]


def drafts(root, ctx) -> list[Path]:
    base = rt.tiers_dir(root, ctx) / rt.DRAFT_DIR
    return sorted(base.glob("*.md")) if base.is_dir() else []


def runs(root, ctx) -> list[dict]:
    return rt.read_runs(root, ctx)


def tree(root) -> dict:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(root).parts
    }


def approve_spec(root, config, ctx):
    """承認済みの仕様 baseline（CP1 記録）を作る。"""
    record = write_front(
        root / ctx["feature_dir"] / "gates" / "0001_x_cp1.md",
        {"verdict": "PASS", "next_step": "GO", "gate": "CP1", "run_seq": 1,
         "recorded_by": "reviewer", "spec_hash": fr.file_hash(fr.spec_path(root, config, ctx))},
        "# Gate記録\n" + approval("仕様承認", True),
    )
    return record


def ready_cp3(root, config, ctx):
    """CP1 承認済み、G1 / G2 が PASS。次は CP3。"""
    approve_spec(root, config, ctx)
    for seq, stage in ((2, "G1"), (3, "G2")):
        write_front(
            root / ctx["feature_dir"] / "gates" / f"000{seq}_x_{stage.lower()}.md",
            {"verdict": "PASS", "next_step": "GO", "gate": stage, "run_seq": seq,
             "recorded_by": "reviewer",
             "artifacts_hash": fr.current_artifacts_hash(root, config, ctx, stage)},
            "# Gate記録\n",
        )


def fix_spec(root, info):
    (root / info["対象機能フォルダ"] / "20_spec.md").write_text(GOOD_SPEC, encoding="utf-8")


# ---------------------------------------------------------------- 設定と互換性


def test_tiers_are_off_by_default_in_the_rule_document():
    """配布する設定ブロックでは、多段階レビューが無効（従来方式）であること。"""
    text = (REPO_ROOT / fr.CONFIG_DOC).read_text(encoding="utf-8")
    config = fr.parse_flat(fr.extract_fenced_block(text, fr.CONFIG_FENCE), "=")

    assert not [key for key in config if key.startswith(("review_tiers_", "review_full_class_",
                                                         "review_pre_class_"))]
    assert "run_log" not in config
    assert "{session_id}" not in config["ai_command"]
    assert all(rt.tiers_for(config, stage) == [] for stage in ("CP1", "G1", "G2", "CP3"))


@pytest.mark.parametrize("value", ["", "full"])
def test_unset_or_full_only_means_legacy(value):
    config = {"stages": "CP1, G1, G2, CP3", "spec_stage": "CP1", "review_tiers_cp1": value}
    assert rt.tiers_for(config, "CP1") == []


def test_tiers_are_normalized_to_execution_order():
    config = {"stages": "CP1, G1, G2, CP3", "spec_stage": "CP1", "review_tiers_cp3": "full, pre, mech"}
    assert rt.tiers_for(config, "CP3") == ["mech", "pre", "full"]


@pytest.mark.parametrize("stage, value, message", [
    ("CP1", "mech, pre", "full が必要"),
    ("CP1", "mech, fast, full", "値が不正"),
    ("CP1", "mech, mech, full", "重複"),
    ("G1", "mech, full", "対象は"),
    ("G2", "pre, full", "対象は"),
])
def test_invalid_tier_settings_are_configuration_errors(stage, value, message):
    config = {"stages": "CP1, G1, G2, CP3", "spec_stage": "CP1",
              f"review_tiers_{stage.lower()}": value}

    with pytest.raises(SystemExit) as error:
        rt.tiers_for(config, stage)

    assert message in str(error.value)


def test_legacy_run_is_unchanged_without_tier_settings(tmp_path, monkeypatch):
    """設定がなければ、指示文・起動回数・作成されるファイルが従来どおりであること。"""
    root, config, ctx = make_sandbox(tmp_path, extra_config="")
    ai = install(monkeypatch)

    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "reviewer"]

    worker, reviewer = ai.of("worker")[0], ai.of("reviewer")[0]
    assert "指摘記録ファイル" not in worker["_text"]
    assert worker["_text"].splitlines()[-1] == "補足条件: なし"
    assert reviewer["_text"].splitlines()[-2].startswith("human_note:")
    assert "review_flow" not in reviewer["_text"] and "mech_" not in reviewer["_text"]
    assert "changed_since_last_review" not in reviewer["_text"]

    assert not rt.tiers_dir(root, ctx).exists()
    assert latest_front(root, ctx)["verdict"] == "PASS"


def test_legacy_record_without_review_flow_is_accepted(tmp_path, monkeypatch):
    """従来方式では review_flow を照合しない（V11 は多段階の stage だけ）。"""
    root, config, ctx = make_sandbox(tmp_path, extra_config="")
    install(monkeypatch, reviewer=review(review_flow=None))

    assert run(root, config, ctx, once=True) == 0
    assert "review_flow" not in latest_front(root, ctx)


def test_session_id_placeholder_is_replaced_per_launch(sandbox, monkeypatch):
    root, config, ctx = sandbox
    ai = install(monkeypatch)

    assert run(root, config, ctx, once=True) == 0

    sessions = [info["_session"] for _, info in ai.calls]
    assert all(len(session) == 36 for session in sessions)
    assert len(set(sessions)) == len(sessions)

    logged = [entry["session_id"] for entry in runs(root, ctx) if entry["role"] != "runner"]
    assert logged == sessions


def test_build_argv_without_session_placeholder_is_unchanged():
    config = {"ai_command": "fake,{instruction},{model}"}
    assert fr.build_argv(config, "指示", "m", "abc") == ["fake", "指示", "m"]


# ---------------------------------------------------------------- モデルクラス


def test_pre_review_uses_cheap_class_and_full_review_keeps_auto(sandbox, monkeypatch):
    root, config, ctx = sandbox
    ai = install(monkeypatch)

    assert run(root, config, ctx, once=True) == 0

    assert ai.of("pre")[0]["_model"] == "m-cheap"
    assert ai.of("pre")[0]["reviewer_model_class"] == "cheap"
    assert ai.of("reviewer")[0]["_model"] == "m-standard"
    assert ai.of("reviewer")[0]["model_selection"] == "auto"


def test_full_class_can_be_raised_by_setting(sandbox, monkeypatch):
    root, config, ctx = sandbox
    config = with_config(root, review_full_class_cp1="strong")
    ai = install(monkeypatch)

    assert run(root, config, ctx, once=True) == 0

    reviewer = ai.of("reviewer")[0]
    assert reviewer["_model"] == "m-strong"
    assert reviewer["reviewer_model_class"] == "strong"
    assert reviewer["model_selection"] == "config"
    assert ai.of("worker")[0]["_model"] == "m-standard"


def test_full_class_below_auto_is_a_configuration_error(sandbox, monkeypatch):
    """本格レビューを、現行の自動選択より低いクラスへ下げる設定は受け付けない。"""
    root, config, ctx = sandbox
    config = with_config(root, review_full_class_cp1="cheap")
    ai = install(monkeypatch)

    with pytest.raises(SystemExit) as error:
        run(root, config, ctx, once=True)

    assert "自動選択" in str(error.value)
    assert ai.calls == []


def test_model_class_option_below_configured_full_class_is_rejected(sandbox, monkeypatch):
    root, config, ctx = sandbox
    config = with_config(root, review_full_class_cp1="strong")
    ai = install(monkeypatch)

    with pytest.raises(SystemExit) as error:
        run(root, config, ctx, once=True, model_class="standard")

    assert "--model-class" in str(error.value)
    assert ai.calls == []


def test_model_class_option_does_not_change_pre_review_class(sandbox, monkeypatch):
    root, config, ctx = sandbox
    ai = install(monkeypatch)

    assert run(root, config, ctx, once=True, model_class="strong") == 0

    assert ai.of("pre")[0]["_model"] == "m-cheap"
    assert ai.of("reviewer")[0]["_model"] == "m-strong"
    assert ai.of("reviewer")[0]["model_selection"] == "manual"


def test_full_class_requires_tiered_stage(tmp_path, monkeypatch):
    root, config, ctx = make_sandbox(tmp_path, extra_config="review_full_class_cp1 = strong\n")
    install(monkeypatch)

    with pytest.raises(SystemExit) as error:
        run(root, config, ctx, once=True)

    assert "review_tiers_cp1" in str(error.value)


def test_invalid_pre_class_is_a_configuration_error():
    with pytest.raises(SystemExit):
        rt.pre_class({"review_pre_class_cp1": "tiny"}, "CP1")


# ---------------------------------------------------------------- 機械チェック


def test_spec_check_passes_for_well_formed_spec(sandbox):
    root, config, ctx = sandbox
    report = rt.mech_check(root, config, ctx, "CP1")

    assert report["result"] == "PASS"
    assert [check["status"] for check in report["checks"]] == ["pass", "pass", "pass"]


def test_spec_check_fails_without_requirement_ids(tmp_path):
    root, config, ctx = make_sandbox(tmp_path, spec=NO_REQ_SPEC)
    report = rt.mech_check(root, config, ctx, "CP1")

    assert report["result"] == "FAIL"
    assert [c["id"] for c in report["checks"] if c["status"] == "fail"] == ["M-02"]


def test_spec_check_fails_when_template_heading_is_missing(tmp_path):
    root, config, ctx = make_sandbox(tmp_path, spec="# 仕様\n\n## 必須要件\n\n- REQ-001: x\n")
    report = rt.mech_check(root, config, ctx, "CP1")

    failed = [c for c in report["checks"] if c["status"] == "fail"]
    assert report["result"] == "FAIL"
    assert [c["id"] for c in failed] == ["M-03"] and "今回やらないこと" in failed[0]["detail"]


def test_spec_check_does_not_judge_todo_markers(tmp_path):
    """TODO の有無は意味の判断を伴うため、合否に使わない（件数を事実として残すだけ）。"""
    root, config, ctx = make_sandbox(tmp_path, spec=GOOD_SPEC + "\nTODO: 後で決める\n")
    report = rt.mech_check(root, config, ctx, "CP1")

    assert report["result"] == "PASS"
    assert report["facts"]["markers"] == 1


def test_impl_check_measures_feature_tests(sandbox):
    root, config, ctx = sandbox
    report = rt.mech_check(root, config, ctx, "CP3")

    assert report["result"] == "PASS"
    assert report["pytest"]["status"] == "passed"
    assert report["pytest"]["scope"] == "tests/demo_app/features/test_demo.py"
    assert report["pytest"]["counts"]["passed"] == 1
    assert "結合試験・システム全体" in rt.mech_body("CP3", report)


def test_impl_check_fails_when_a_test_fails(sandbox):
    root, config, ctx = sandbox
    (root / "tests/demo_app/features/test_demo.py").write_text(
        "def test_echo():\n    assert 1 + 1 == 3\n", encoding="utf-8")
    report = rt.mech_check(root, config, ctx, "CP3")

    assert report["result"] == "FAIL"
    assert report["pytest"]["status"] == "failed"
    assert report["pytest"]["counts"]["failed"] == 1


def test_impl_check_is_indeterminate_when_no_test_ran(sandbox):
    """テストが1件も実行されなかった場合を、成功として扱わない。"""
    root, config, ctx = sandbox
    (root / "tests/demo_app/features/test_demo.py").write_text("X = 1\n", encoding="utf-8")
    report = rt.mech_check(root, config, ctx, "CP3")

    assert report["result"] == "INDETERMINATE"
    assert report["pytest"]["status"] != "passed"


def test_impl_check_fails_when_artifact_is_missing(sandbox):
    root, config, ctx = sandbox
    (root / "src/demo_app/features/demo.py").unlink()
    report = rt.mech_check(root, config, ctx, "CP3")

    assert report["checks"][0]["status"] == "fail"
    assert report["result"] == "FAIL"


@pytest.mark.parametrize("tests, status", [
    ({"returncode": None, "cases": [], "error": "なし"}, "not_run"),
    ({"returncode": 0, "cases": [], "error": ""}, "indeterminate"),
    ({"returncode": 2, "cases": [], "error": ""}, "indeterminate"),
    ({"returncode": 1, "cases": [{"outcome": "failed"}], "error": ""}, "failed"),
    ({"returncode": 1, "cases": [{"outcome": "passed"}], "error": ""}, "indeterminate"),
    ({"returncode": 0, "cases": [{"outcome": "passed"}], "error": ""}, "passed"),
    ({"returncode": 0, "cases": [{"outcome": "passed"}], "error": "解析できません"}, "indeterminate"),
])
def test_pytest_status_never_treats_unknown_as_passed(tests, status):
    tests["problem"] = ""
    assert rt.pytest_status(tests) == status


def test_mech_failure_is_fixed_by_worker_before_any_review(tmp_path, monkeypatch):
    """機械チェックの不合格は Worker が直す。それまで、どのレビューAIも起動しない。"""
    root, config, ctx = make_sandbox(tmp_path, spec=NO_REQ_SPEC)
    ai = install(monkeypatch, worker=steps(None, fix_spec))

    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "worker", "pre", "reviewer"]

    fix = ai.of("worker")[1]
    assert fix["mode"] == "fix"
    assert fix["指摘記録ファイル"].endswith("_cp1_mech.md")
    assert "Gate記録ファイル" not in fix

    assert [front["result"] for front in tier_fronts(root, ctx, "mech")] == ["FAIL", "PASS"]
    purposes = [entry["purpose"] for entry in runs(root, ctx)]
    assert purposes == ["create", "mech_check", "fix_mech", "mech_check", "pre_review", "full_review"]


def test_mech_failure_without_worker_stops_before_reviews(tmp_path, monkeypatch):
    root, config, ctx = make_sandbox(tmp_path, spec=NO_REQ_SPEC)
    ai = install(monkeypatch)

    assert run(root, config, ctx, spec_review=True) == 1
    assert ai.calls == []

    front = latest_front(root, ctx)
    assert (front["verdict"], front["recorded_by"]) == ("BLOCKED", "runner")
    assert front["blocked_reason"] == "state_error"
    assert (front["stopped_tier"], front["stop_cause"]) == ("mech", "mech_fail")


def test_indeterminate_mech_check_stops_and_is_not_sent_to_worker(sandbox, monkeypatch):
    root, config, ctx = sandbox
    ready_cp3(root, config, ctx)
    (root / "tests/demo_app/features/test_demo.py").write_text("X = 1\n", encoding="utf-8")
    ai = install(monkeypatch)

    assert run(root, config, ctx, once=True) == 1
    assert ai.roles() == ["worker"]

    front = latest_front(root, ctx)
    assert front["blocked_reason"] == "state_error"
    assert (front["stopped_tier"], front["stop_cause"]) == ("mech", "mech_indeterminate")


# ---------------------------------------------------------------- 事前レビュー


def test_tiered_flow_runs_mech_then_pre_then_full(sandbox, monkeypatch):
    root, config, ctx = sandbox
    ai = install(monkeypatch)

    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "pre", "reviewer"]

    reviewer = ai.of("reviewer")[0]
    assert reviewer["review_flow"] == "tiered"
    assert reviewer["mech_result"] == "PASS"
    assert reviewer["changed_since_last_review"] == "前回の本格レビューの記録なし"
    # 事前レビューの内容と場所は、本格レビューへ渡さない
    assert "tiers" not in reviewer["_text"] and "下書き" not in reviewer["_text"]

    front = latest_front(root, ctx)
    assert (front["verdict"], front["review_flow"]) == ("PASS", "tiered")
    assert tier_names(root, ctx) == ["0001_01_cp1_mech.md", "0001_02_cp1_pre.md"]
    assert drafts(root, ctx) == []
    assert (reviewer["pre_findings"], reviewer["pre_findings_record"]) == ("0", "")
    assert front["pre_findings"] == "0"

    pre = tier_fronts(root, ctx, "pre")[0]
    assert (pre["schema"], pre["recorded_by"], pre["result"]) == ("review_tier/v1", "runner", "PASS")
    assert pre["model_class"] == "cheap" and len(pre["context_hash"]) == 64


def test_cp3_full_review_receives_measured_pytest_result(sandbox, monkeypatch):
    root, config, ctx = sandbox
    ready_cp3(root, config, ctx)
    ai = install(monkeypatch)

    assert run(root, config, ctx, once=True) == 0

    for info in (ai.of("pre")[0], ai.of("reviewer")[0]):
        assert info["mech_pytest_status"] == "passed"
        assert info["mech_pytest_scope"] == "tests/demo_app/features/test_demo.py"
        assert "feature 単体" in info["mech_pytest_note"]


def test_record_without_expected_review_flow_is_rejected(sandbox, monkeypatch):
    """多段階の stage では、runner が渡した review_flow を記録から消させない（V11）。"""
    root, config, ctx = sandbox
    install(monkeypatch, reviewer=review(review_flow=None))

    assert run(root, config, ctx, once=True) == 1

    front = latest_front(root, ctx)
    assert (front["verdict"], front["blocked_reason"]) == ("BLOCKED", "state_error")
    assert "V11" in fr.latest_record(root, ctx["feature_dir"]).read_text(encoding="utf-8")


def test_pre_findings_are_fixed_by_worker_then_rechecked(sandbox, monkeypatch):
    root, config, ctx = sandbox
    ai = install(monkeypatch, pre=steps(draft(states=["未対応"]),
                                        draft(states=["対応済み"])),
                 worker=steps(None, lambda root, info: (root / info["対象機能フォルダ"] / "20_spec.md")
                              .write_text(GOOD_SPEC + "\n修正した\n", encoding="utf-8")))

    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "pre", "worker", "pre", "reviewer"]

    fix = ai.of("worker")[1]
    assert fix["mode"] == "fix" and fix["指摘記録ファイル"].endswith("0001_02_cp1_pre.md")
    assert ai.of("pre")[1]["前回の事前レビュー記録"].endswith("0001_02_cp1_pre.md")
    assert [front["result"] for front in tier_fronts(root, ctx, "pre")] == ["FINDINGS", "PASS"]
    assert latest_front(root, ctx)["verdict"] == "PASS"


def test_max_pre_rounds_is_configurable(sandbox, monkeypatch):
    root, config, ctx = sandbox
    config = with_config(root, max_pre_rounds=1)
    ai = install(monkeypatch, pre=draft(states=["未対応"]),
                 worker=steps(None, lambda root, info: (root / info["対象機能フォルダ"] / "20_spec.md")
                              .write_text(GOOD_SPEC + "\n1\n", encoding="utf-8")))

    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "pre", "worker", "pre", "reviewer"]


def test_started_fix_counts_even_if_it_never_finished(sandbox, monkeypatch):
    """修正用の Worker が途中で失われても（開始だけが残っても）、回数に数える。"""
    root, config, ctx = sandbox
    log = rt.make_run_log(root, config, ctx, None, "CP1", 1)

    for _ in range(2):
        log.start("worker", "fix_pre", "standard", "m-standard")   # finish を呼ばない

    assert [entry["status"] for entry in runs(root, ctx)] == ["started", "started"]

    ai = install(monkeypatch, pre=draft(states=["未対応"]))

    # 上限に達しているので Worker に直させず、残った指摘を申し送って本格レビューへ進む
    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "pre", "reviewer"]
    assert ai.of("reviewer")[0]["pre_findings"] == "1"


def test_unreadable_log_lines_are_still_counted(sandbox):
    root, config, ctx = sandbox
    path = rt.run_log_path(root, ctx)
    path.parent.mkdir(parents=True)
    path.write_text('{"stage": "CP1"}\nこわれた行\n', encoding="utf-8")

    assert len(runs(root, ctx)) == 2


# ---------------------------------------------------------------- 下書きの検証

VIEW_TABLE = "| 観点 | 結果 | 何を見て判断したか |\n|---|---|---|\n"
VIEW_OK = "## 確認した観点\n\n" + VIEW_TABLE + "| ID | 問題なし | 仕様書 |\n\n"
BODY_ONE_OPEN = (
    VIEW_OK + "## 未確認の観点\n\n- なし\n\n## 指摘\n\n### F-001\n\n| 項目 | 内容 |\n|---|---|\n"
    "| 内容 | 例 |\n| 状態 | 未対応 |\n| 対応先 | stage内 |\n"
)
BODY_UNCHECKED = VIEW_OK + "## 未確認の観点\n\n- 異常系を確認していない\n\n## 指摘\n\nなし\n"
BODY_CLEAN = VIEW_OK + "## 未確認の観点\n\n- なし\n\n## 指摘\n\nなし\n"


@pytest.mark.parametrize("pre, expected", [
    pytest.param(draft(front={"result": "PASS"}), "result は書きません", id="states_a_result"),
    pytest.param(draft(states=["未対応"], front={"findings_open": "0"}), "findings_open は 0",
                 id="open_finding_counted_as_closed"),
    pytest.param(draft(body=BODY_ONE_OPEN), "findings_total は 0", id="body_has_open_finding"),
    pytest.param(draft(body=BODY_UNCHECKED), "viewpoints_unchecked は 0", id="body_has_unchecked"),
    pytest.param(draft(body=VIEW_OK + "## 指摘\n\nなし\n"), "「未確認の観点」の節がありません",
                 id="no_unchecked_section"),
    pytest.param(draft(states=[("未対応", "要人間判断")]), "対応先が定義外です", id="undefined_destination"),
    pytest.param(draft(front={"gate": "CP3"}), "gate が", id="wrong_gate"),
    pytest.param(draft(front={"gate_seq": "99"}), "gate_seq が", id="wrong_seq"),
    pytest.param(draft(front={"findings_open": "-1"}), "0 以上の整数", id="negative_count"),
    pytest.param(draft(front={"findings_total": "1"}), "findings_total は 1", id="count_mismatch"),
    pytest.param(draft(front={"findings_open": "2"}, states=["未対応"]),
                 "findings_open が findings_total より多く", id="open_exceeds_total"),
    pytest.param(lambda root, info: None, "下書きを作成しませんでした", id="no_draft"),
    pytest.param(lambda root, info: (root / info["下書きファイル"]).write_text(
                     "front matter なし\n", encoding="utf-8"),
                 "front matter を読めません", id="no_front_matter"),
])
def test_contradictory_draft_is_not_accepted(sandbox, monkeypatch, pre, expected):
    """件数と本文が食い違う下書き、合否を書いた下書きは受理しない（未対応の指摘を取りこぼさない）。"""
    root, config, ctx = sandbox
    ai = install(monkeypatch, pre=pre)

    assert run(root, config, ctx, once=True) == 1
    assert ai.roles() == ["worker", "pre"]

    front = latest_front(root, ctx)
    assert (front["verdict"], front["recorded_by"], front["blocked_reason"]) == (
        "BLOCKED", "runner", "state_error")
    assert expected in fr.latest_record(root, ctx["feature_dir"]).read_text(encoding="utf-8")
    assert tier_fronts(root, ctx, "pre") == []


def test_rejected_draft_is_kept_as_evidence_and_accepted_draft_is_removed(sandbox, monkeypatch):
    root, config, ctx = sandbox
    install(monkeypatch, pre=draft(front={"findings_total": "1"}))

    assert run(root, config, ctx, once=True) == 1
    assert len(drafts(root, ctx)) == 1

    # 受理した下書きは残さない（残るのは、受理しなかった前回の証跡だけ）
    install(monkeypatch, pre=draft(states=[HUMAN]))
    assert run(root, config, ctx, once=True, retry_blocked=True) == 0
    assert len(drafts(root, ctx)) == 1


def test_html_comment_examples_in_draft_are_not_counted(tmp_path):
    """テンプレートのコメント内の記入例を、指摘として数えないこと。"""
    body = "<!--\n### F-001\n| 状態 | 未対応 |\n| 対応先 | stage内 |\n-->\n" + BODY_CLEAN
    draft(body=body)(tmp_path, {"stage": "CP1", "gate_seq": "1", "下書きファイル": "x.md"})

    assert rt.validate_draft(tmp_path / "x.md", "CP1", 1, CP1_DESTS)[2] == []


def check_draft(tmp_path, pre, stage="CP1", seq=1):
    """擬似AIの下書きを書かせて、validate_draft の結果を返す。"""
    pre(tmp_path, {"stage": stage, "gate_seq": str(seq), "下書きファイル": "x.md"})
    return rt.validate_draft(tmp_path / "x.md", stage, seq, rt.destinations_for(CONFIG, stage))


# --- 独立レビュー第1回 F-01: 定義外の状態値を、未対応でないものとして数えて合格にしない


@pytest.mark.parametrize("state", ["未解決", "", "open", "未対応（要確認）", "対応中", "未 対応", "要人間判断"])
def test_f01_undefined_finding_state_is_not_accepted(tmp_path, state):
    """状態は 未対応 / 対応済み / 取り下げ だけ。定義外・空欄（旧形式の 要人間判断 を含む）は受理しない。"""
    values, _, problems = check_draft(tmp_path, draft(states=[state]))

    assert any("状態が定義外です" in problem for problem in problems), problems


def test_f01_undefined_state_is_rejected_even_next_to_valid_ones(tmp_path):
    pre = draft(states=["未対応", "未解決"], front={"findings_open": "1"})

    assert any("F-002" in problem and "状態が定義外です" in problem
               for problem in check_draft(tmp_path, pre)[2])


def test_f01_draft_with_undefined_state_never_reaches_full_review(sandbox, monkeypatch):
    """「未解決」の指摘が残る下書きを、指摘なしとして受理せず、本格レビューを起動しない。"""
    root, config, ctx = sandbox
    ai = install(monkeypatch, pre=draft(states=["未解決"]))

    assert run(root, config, ctx, once=True) == 1
    assert ai.roles() == ["worker", "pre"]
    assert latest_front(root, ctx)["blocked_reason"] == "state_error"
    assert "状態が定義外です" in fr.latest_record(root, ctx["feature_dir"]).read_text(encoding="utf-8")
    assert tier_fronts(root, ctx, "pre") == []


@pytest.mark.parametrize("body, expected", [
    pytest.param(
        "## 確認した観点\n\n| 観点 | 結果 | 何を見て判断したか |\n|---|---|---|\n| ID | 問題なし | 仕様書 |\n\n"
        "## 未確認の観点\n\n- なし\n\n## 指摘\n\n### F-001\n\n| 内容 | 例 |\n",
        "状態の行がありません", id="no_state_row"),
    pytest.param(
        "## 確認した観点\n\n| 観点 | 結果 | 何を見て判断したか |\n|---|---|---|\n| ID | 問題なし | 仕様書 |\n\n"
        "## 未確認の観点\n\n- なし\n\n## 指摘\n\n### F-001\n\n| 状態 | 対応済み |\n| 状態 | 未対応 |\n",
        "状態の行が 2 件あります", id="two_state_rows"),
    pytest.param(
        "## 確認した観点\n\n| 観点 | 結果 | 何を見て判断したか |\n|---|---|---|\n| ID | 問題なし | 仕様書 |\n\n"
        "## 未確認の観点\n\n- なし\n\n## 指摘\n\n### F-001\n\n| 状態 | 対応済み |\n\n"
        "### F-001\n\n| 状態 | 取り下げ |\n",
        "ID が重複しています", id="duplicate_id"),
])
def test_f01_each_finding_needs_exactly_one_state(tmp_path, body, expected):
    total = body.count("### F-")
    pre = draft(body=body, front={"findings_total": str(total)})

    assert any(expected in problem for problem in check_draft(tmp_path, pre)[2])


# --- 独立レビュー第1回 F-03: 機械的に判定できる形式上の不備を、受理の前に検出する

F03_REPORTED_DRAFT = """---
schema: wrong
gate: CP1
gate_seq: 1
result: PASS
findings_total: 1
findings_open: 0
findings_human: 0
viewpoints_unchecked: 0
---
## 未確認の観点
- なし

## 指摘
### F-001
| 状態 | 未解決 |
"""


def test_f03_draft_reported_by_independent_review_is_rejected(tmp_path):
    """独立レビューが再現に使った下書きそのもの（修正前は result: PASS、problems: []）。"""
    (tmp_path / "x.md").write_text(F03_REPORTED_DRAFT, encoding="utf-8")

    values, _, problems = rt.validate_draft(tmp_path / "x.md", "CP1", 1, CP1_DESTS)
    text = "\n".join(problems)

    assert "schema が" in text and "「確認した観点」の節がありません" in text
    assert "状態が定義外です" in text


@pytest.mark.parametrize("front", [{"schema": "wrong"}, {"schema": ""}, {"schema": "review_tier/v1"},
                                   {"schema": "review_tier_draft/v1"}])
def test_f03_wrong_schema_is_not_accepted(tmp_path, front):
    problems = check_draft(tmp_path, draft(front=front))[2]

    assert any("schema が" in problem for problem in problems), problems


def test_f03_missing_schema_key_is_not_accepted(tmp_path):
    (tmp_path / "x.md").write_text(
        F03_REPORTED_DRAFT.replace("schema: wrong\n", ""), encoding="utf-8")

    assert any("schema が" in problem for problem in rt.validate_draft(tmp_path / "x.md", "CP1", 1, CP1_DESTS)[2])


@pytest.mark.parametrize("body, expected", [
    pytest.param("## 未確認の観点\n\n- なし\n\n## 指摘\n\nなし\n",
                 "「確認した観点」の節がありません", id="no_checked_section"),
    pytest.param(VIEW_OK + "## 未確認の観点\n\n- なし\n",
                 "「指摘」の節がありません", id="no_findings_section"),
    pytest.param("## 確認した観点\n\n" + VIEW_TABLE + "\n## 未確認の観点\n\n- なし\n\n## 指摘\n\nなし\n",
                 "確認した観点が1件も書かれていません", id="empty_checked_table"),
    pytest.param("## 確認した観点\n\n" + VIEW_TABLE + "| 未定 | 未定 | 未定 |\n\n"
                 "## 未確認の観点\n\n- なし\n\n## 指摘\n\nなし\n",
                 "確認した観点が1件も書かれていません", id="template_placeholder_only"),
    pytest.param("## 確認した観点\n\nすべて確認した\n\n## 未確認の観点\n\n- なし\n\n## 指摘\n\nなし\n",
                 "確認した観点が1件も書かれていません", id="checked_without_table"),
    pytest.param(VIEW_OK + "## 未確認の観点\n\n## 指摘\n\nなし\n",
                 "「未確認の観点」の節が空です", id="empty_unchecked_section"),
    pytest.param(VIEW_OK + "## 未確認の観点\n\n- なし\n\n## 指摘\n\nなし\n\n## 確認した観点\n\n" + VIEW_TABLE,
                 "「確認した観点」の節が複数あります", id="duplicate_section"),
    pytest.param("### F-001\n\n| 状態 | 対応済み |\n\n" + VIEW_OK
                 + "## 未確認の観点\n\n- なし\n\n## 指摘\n\nなし\n",
                 "「指摘」の節の外に", id="finding_outside_section"),
])
def test_f03_required_sections_are_checked(tmp_path, body, expected):
    total = body.count("### F-")
    problems = check_draft(tmp_path, draft(body=body, front={"findings_total": str(total)}))[2]

    assert any(expected in problem for problem in problems), problems


def test_f03_malformed_draft_never_reaches_full_review(sandbox, monkeypatch):
    root, config, ctx = sandbox
    ai = install(monkeypatch, pre=draft(front={"schema": "wrong"}))

    assert run(root, config, ctx, once=True) == 1
    assert ai.roles() == ["worker", "pre"]
    assert latest_front(root, ctx)["blocked_reason"] == "state_error"
    assert tier_fronts(root, ctx, "pre") == []


def test_f03_real_template_with_filled_values_is_accepted(tmp_path):
    """同梱のひな形を、決められたとおりに埋めた下書きは受理する（検証を厳しくしすぎない）。"""
    text = (REPO_ROOT / rt.DRAFT_TEMPLATE).read_text(encoding="utf-8")
    text = (text.replace("gate:\n", "gate: CP1\n").replace("gate_seq:\n", "gate_seq: 1\n")
            .replace("| 未定 | 未定 | 未定 |", "| ID | 問題なし | 必須要件の ID を確認した |"))
    (tmp_path / "x.md").write_text(text, encoding="utf-8")

    assert rt.validate_draft(tmp_path / "x.md", "CP1", 1, CP1_DESTS)[2] == []


def test_documents_list_the_same_states_and_kinds_as_the_code():
    """プロンプト・ひな形・ルールに書いた値が、runner の受理する値と食い違わないこと。"""
    prompt = (REPO_ROOT / rt.PRE_PROMPT).read_text(encoding="utf-8")
    template = (REPO_ROOT / rt.DRAFT_TEMPLATE).read_text(encoding="utf-8")
    rule = (REPO_ROOT / fr.CONFIG_DOC).read_text(encoding="utf-8")
    worker = (REPO_ROOT / fr.WORKER_PROMPT).read_text(encoding="utf-8")

    assert "| 状態 | " + " / ".join(f"`{state}`" for state in rt.DRAFT_STATES) + " |" in prompt
    assert "| 状態 | " + " / ".join(rt.DRAFT_STATES) + " |" in template
    assert f"schema: {rt.DRAFT_SCHEMA}" in template
    assert all(f"## {heading}\n" in template for heading in rt.DRAFT_HEADINGS)
    assert "\nresult:" not in template and "findings_human" not in template

    for text in (prompt, template, rule):
        assert f"`{rt.DEST_STAGE}`" in text and f"`{rt.DEST_HUMAN}`" in text
    assert f"対応先が `{rt.DEST_STAGE}`" in worker
    assert all(f"`{result}`" in rule for result in rt.PRE_RESULTS)

    for name, text in (("prompt", prompt), ("template", template), ("worker", worker)):
        for word in ("NEEDS_HUMAN", "要人間判断", "判断シート", "proceed-to-full-review"):
            assert word not in text, (name, word)


def test_symlink_draft_is_not_accepted(tmp_path):
    real = tmp_path / "real.md"
    draft()(tmp_path, {"stage": "CP1", "gate_seq": "1", "下書きファイル": "real.md"})
    link = tmp_path / "link.md"

    try:
        link.symlink_to(real)
    except OSError:
        pytest.skip("シンボリックリンクを作成できない環境")

    assert rt.validate_draft(link, "CP1", 1, CP1_DESTS)[2]


def test_draft_is_rejected_if_target_changed_during_pre_review(sandbox, monkeypatch):
    root, config, ctx = sandbox

    def pre(root, info):
        draft()(root, info)
        subprocess.run(["git", "config", "user.name", "x"], cwd=root, check=True)
        (root / fr.CONFIG_DOC).write_text(
            (root / fr.CONFIG_DOC).read_text(encoding="utf-8") + "\n追記\n", encoding="utf-8")

    install(monkeypatch, pre=pre)

    assert run(root, config, ctx, once=True) == 1
    # ルール文書は保護対象なので、範囲外の変更として止まる
    assert latest_front(root, ctx)["blocked_reason"] == "guard_violation"
    assert tier_fronts(root, ctx, "pre") == []


# ---------------------------------------------------------------- 保護と変更範囲


def test_tier_records_and_run_log_are_protected_but_drafts_are_not(sandbox, monkeypatch):
    root, config, ctx = sandbox
    install(monkeypatch, pre=draft(front={"findings_total": "1"}))   # 受理されず、下書きが残る
    run(root, config, ctx, once=True)

    protected = fr.protected_paths(root)
    base = f"{ctx['feature_dir']}/gates/tiers"

    assert f"{base}/0001_01_cp1_mech.md" in protected
    assert f"{base}/runs.jsonl" in protected
    assert not [name for name in protected if "/draft/" in name]
    assert "tools/review_tiers.py" in fr.PROTECTED_FILES
    assert rt.DRAFT_TEMPLATE in fr.PROTECTED_FILES


@pytest.mark.parametrize("target", [
    "{feature_dir}/20_spec.md",
    "{feature_dir}/gates/tiers/0001_01_cp1_mech.md",
    "{feature_dir}/gates/tiers/9999_01_cp1_pre.md",
    "{feature_dir}/gates/tiers/runs.jsonl",
    "{feature_dir}/gates/0009_x_cp1.md",
])
def test_pre_reviewer_cannot_change_anything_but_its_draft(sandbox, monkeypatch, target):
    """事前レビューAIが、成果物・段階記録・実行ログ・Gate記録を書いたら受け入れない。"""
    root, config, ctx = sandbox
    name = target.format(feature_dir=ctx["feature_dir"])

    def pre(root, info):
        draft()(root, info)
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("---\nschema: review_tier/v1\ntier: pre\nresult: PASS\n---\n",
                                 encoding="utf-8")

    ai = install(monkeypatch, pre=pre)

    assert run(root, config, ctx, once=True) == 1
    assert ai.roles() == ["worker", "pre"]
    assert latest_front(root, ctx)["blocked_reason"] == "guard_violation"
    assert tier_fronts(root, ctx, "pre") in ([], [{"schema": "review_tier/v1", "tier": "pre",
                                                    "result": "PASS"}])
    assert not [front for front in tier_fronts(root, ctx, "pre") if front.get("recorded_by") == "runner"]


def test_forged_tier_record_blocks_until_restored(sandbox, monkeypatch):
    """Worker が合格の段階記録を偽造しても、保護対象の変更として止まり、再利用されない。"""
    root, config, ctx = sandbox
    forged = root / ctx["feature_dir"] / "gates/tiers/0001_09_cp1_pre.md"

    def worker(root, info):
        forged.parent.mkdir(parents=True, exist_ok=True)
        forged.write_text("---\nschema: review_tier/v1\ntier: pre\ngate: CP1\nresult: PASS\n"
                          "recorded_by: runner\n---\n", encoding="utf-8")

    ai = install(monkeypatch, worker=worker)

    assert run(root, config, ctx, once=True) == 1
    assert ai.roles() == ["worker"]
    assert latest_front(root, ctx)["blocked_reason"] == "guard_violation"

    # 元に戻すまで再開しない
    assert run(root, config, ctx, retry_blocked=True) == 1
    assert ai.roles() == ["worker"]


def test_run_log_is_not_overwritten_when_ai_tampered_with_it(sandbox, monkeypatch):
    """AI が実行ログを書き換えた場合、runner はその上から書かず、証跡として残して止まる。"""
    root, config, ctx = sandbox

    def worker(root, info):
        rt.run_log_path(root, ctx).write_text("", encoding="utf-8")

    install(monkeypatch, worker=worker)

    assert run(root, config, ctx, once=True) == 1
    assert latest_front(root, ctx)["blocked_reason"] == "guard_violation"
    assert rt.run_log_path(root, ctx).read_text(encoding="utf-8") == ""


def test_lock_is_released_cleanly_after_tiered_run(sandbox, monkeypatch):
    root, config, ctx = sandbox
    install(monkeypatch)

    assert run(root, config, ctx, once=True) == 0
    assert not (root / fr.LOCK_DIR).exists()


# ---------------------------------------------------------------- 再利用と無効化


def test_passed_pre_review_is_reused_while_conditions_are_unchanged(sandbox, monkeypatch):
    root, config, ctx = sandbox
    ai = install(monkeypatch)

    assert run(root, config, ctx, spec_review=True) == 0
    assert run(root, config, ctx, spec_review=True) == 0

    # 機械チェックと本格レビューは毎回実行し、事前レビューの結果（指摘なし）だけを再利用する
    assert ai.roles() == ["pre", "reviewer", "reviewer"]
    assert len(tier_fronts(root, ctx, "mech")) == 2
    assert ai.of("reviewer")[1]["changed_since_last_review"] == "変更なし"


@pytest.mark.parametrize("change", ["target", "criteria", "pre_prompt", "model", "tiers_tool"])
def test_pre_review_result_is_invalidated_when_conditions_change(sandbox, monkeypatch, change):
    root, config, ctx = sandbox
    ai = install(monkeypatch)
    (root / "prompts").mkdir()
    (root / rt.PRE_PROMPT).write_text("v1\n", encoding="utf-8")

    assert run(root, config, ctx, spec_review=True) == 0

    if change == "target":
        (root / ctx["feature_dir"] / "20_spec.md").write_text(GOOD_SPEC + "\n追記\n", encoding="utf-8")
    elif change == "criteria":
        (root / "docs/rules/project/99_extra.md").write_text("新しいルール\n", encoding="utf-8")
    elif change == "pre_prompt":
        (root / rt.PRE_PROMPT).write_text("v2\n", encoding="utf-8")
    elif change == "model":
        config = with_config(root, model_cheap="m-cheap-2")
    elif change == "tiers_tool":
        (root / "tools").mkdir()
        (root / "tools/review_tiers.py").write_text("# 変更\n", encoding="utf-8")

    assert run(root, config, ctx, spec_review=True) == 0
    assert ai.roles() == ["pre", "reviewer", "pre", "reviewer"]

    if change == "target":
        assert ai.of("reviewer")[1]["changed_since_last_review"] == f"{ctx['feature_dir']}/20_spec.md"


def test_pre_review_with_open_findings_is_never_reused(sandbox, monkeypatch):
    """再利用するのは、未対応の指摘も未確認の観点もない結果（PASS）だけ。"""
    root, config, ctx = sandbox
    ai = install(monkeypatch, pre=draft(states=[HUMAN]))

    assert run(root, config, ctx, spec_review=True) == 0
    assert run(root, config, ctx, spec_review=True) == 0
    assert ai.roles() == ["pre", "reviewer", "pre", "reviewer"]
    assert [info["pre_findings"] for info in ai.of("reviewer")] == ["1", "1"]


def test_forged_pass_record_from_another_stage_is_not_reused(sandbox):
    root, config, ctx = sandbox
    context = rt.review_context(root, config, ctx, "CP1")

    for name, front in (
        ("0001_01_cp1_pre.md", {"schema": "review_tier/v1", "recorded_by": "runner", "tier": "pre",
                                "gate": "CP3", "result": "PASS", **context}),
        ("0001_02_cp1_pre.md", {"schema": "review_tier/v1", "recorded_by": "runner", "tier": "pre",
                                "gate": "CP1", "result": "FINDINGS", **context}),
        ("0001_06_cp1_pre.md", {"schema": "review_tier/v1", "recorded_by": "runner", "tier": "pre",
                                "gate": "CP1", "result": "CARRIED", **context}),
        ("0001_03_cp1_mech.md", {"schema": "review_tier/v1", "recorded_by": "runner", "tier": "mech",
                                 "gate": "CP1", "result": "PASS", **context}),
        ("0001_04_cp1_pre.md", {"schema": "review_tier/v1", "recorded_by": "runner", "tier": "pre",
                                "gate": "CP1", "result": "PASS", "context_hash": "0" * 64}),
    ):
        write_front(rt.tiers_dir(root, ctx) / name, front)

    assert rt.reusable_pre(root, ctx, "CP1", context) is None

    good = write_front(rt.tiers_dir(root, ctx) / "0001_05_cp1_pre.md",
                       {"schema": "review_tier/v1", "recorded_by": "runner", "tier": "pre",
                        "gate": "CP1", "result": "PASS", **context})
    assert rt.reusable_pre(root, ctx, "CP1", context) == good


# ---------------------------------------------------------------- 収束の上限


def test_review_rounds_limit_survives_restarts(sandbox, monkeypatch):
    """--once を繰り返しても（プロセスを再起動しても）、max_rounds が元に戻らないこと。"""
    root, config, ctx = sandbox
    change = {"n": 0}

    def edit(root, info):
        change["n"] += 1
        (root / info["対象機能フォルダ"] / "20_spec.md").write_text(
            GOOD_SPEC + f"\n{change['n']}\n", encoding="utf-8")

    ai = install(monkeypatch, reviewer=review("IN_PROGRESS"), worker=edit)

    assert [run(root, config, ctx, once=True) for _ in range(4)] == [0, 0, 0, 1]
    assert ai.roles().count("reviewer") == 3

    front = latest_front(root, ctx)
    assert (front["verdict"], front["blocked_reason"]) == ("BLOCKED", "non_convergence")


def test_fix_rounds_keep_the_same_attempt_number(sandbox, monkeypatch):
    """修正ループでは Gate記録の連番が変わらず、回数が同じ試行に積み上がること。"""
    root, config, ctx = sandbox
    change = {"n": 0}

    def edit(root, info):
        change["n"] += 1
        (root / info["対象機能フォルダ"] / "20_spec.md").write_text(
            GOOD_SPEC + f"\n{change['n']}\n", encoding="utf-8")

    install(monkeypatch, reviewer=steps(review("IN_PROGRESS"), review("PASS")), worker=edit)

    assert run(root, config, ctx, once=True) == 0
    assert run(root, config, ctx, once=True) == 0

    entries = runs(root, ctx)
    assert {entry["attempt"] for entry in entries} == {1}
    assert [e["full_round"] for e in entries if e["purpose"] == "full_review"] == [0, 1]
    assert [e["purpose"] for e in entries if e["role"] == "worker"] == ["create", "fix_full"]
    assert all(name.startswith("0001_") for name in tier_names(root, ctx))
    assert len(fr.list_records(root, ctx["feature_dir"])) == 1


def test_pre_fix_limit_is_counted_per_full_review_round(sandbox, monkeypatch):
    """前段の修正回数は、本格レビューの回ごとに数える（前の回の分を持ち越さない）。"""
    root, config, ctx = sandbox
    change = {"n": 0}

    def edit(root, info):
        change["n"] += 1
        (root / info["対象機能フォルダ"] / "20_spec.md").write_text(
            GOOD_SPEC + f"\n{change['n']}\n", encoding="utf-8")

    ai = install(
        monkeypatch, worker=edit,
        pre=steps(draft(states=["未対応"]), draft(states=["未対応"]),
                  draft(states=["対応済み"]),
                  draft(states=["未対応"]), draft(states=["未対応"]),
                  draft(states=["対応済み"])),
        reviewer=steps(review("IN_PROGRESS"), review("PASS")),
    )

    assert run(root, config, ctx, once=True) == 0
    assert run(root, config, ctx, once=True) == 0
    assert ai.roles().count("reviewer") == 2
    assert latest_front(root, ctx)["verdict"] == "PASS"


def test_interrupted_ai_leaves_started_entry(sandbox, monkeypatch):
    """AI の実行中に中断された場合、開始の行が残る（回数に数えられる）。"""
    root, config, ctx = sandbox

    def interrupted(root, argv):
        raise KeyboardInterrupt

    monkeypatch.setattr(fr, "run_ai", interrupted)

    assert run(root, config, ctx, once=True) == 1

    entries = runs(root, ctx)
    assert [(e["purpose"], e["status"]) for e in entries] == [("create", "started")]
    assert "finished_at" not in entries[0]


def test_failed_ai_is_recorded_with_exit_code(sandbox, monkeypatch):
    root, config, ctx = sandbox
    install(monkeypatch, codes={"pre": 3})

    assert run(root, config, ctx, once=True) == 1
    assert latest_front(root, ctx)["blocked_reason"] == "state_error"

    entry = [e for e in runs(root, ctx) if e["purpose"] == "pre_review"][0]
    assert (entry["status"], entry["exit_code"]) == ("finished", 3)
    assert "outcome" not in entry


def test_run_log_records_roles_models_and_outcomes(sandbox, monkeypatch):
    root, config, ctx = sandbox
    install(monkeypatch)

    assert run(root, config, ctx, once=True) == 0

    rows = [(e["role"], e["purpose"], e["model_class"], e["model_configured"], e.get("outcome", ""))
            for e in runs(root, ctx)]
    assert rows == [
        ("worker", "create", "standard", "m-standard", ""),
        ("runner", "mech_check", "", "", "PASS"),
        ("pre_reviewer", "pre_review", "cheap", "m-cheap", "PASS"),
        ("full_reviewer", "full_review", "standard", "m-standard", "PASS"),
    ]
    assert all(e["status"] == "finished" and e["duration_s"] >= 0 for e in runs(root, ctx))
    assert [e["n"] for e in runs(root, ctx)] == [1, 2, 3, 4]


def test_run_log_can_be_enabled_for_legacy_flow(tmp_path, monkeypatch):
    """従来方式でも、設定すれば実行ログだけを残せる（従来方式との比較のため）。"""
    root, config, ctx = make_sandbox(tmp_path, extra_config="run_log = on\n")
    ai = install(monkeypatch)

    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "reviewer"]
    assert "review_flow" not in ai.of("reviewer")[0]["_text"]
    assert [e["purpose"] for e in runs(root, ctx)] == ["create", "full_review"]
    assert rt.tier_records(root, ctx) == []


# ---------------------------------------------------------------- 表示と dry-run


def test_dry_run_writes_nothing(sandbox, monkeypatch, capsys):
    root, config, ctx = sandbox
    ai = install(monkeypatch)
    before = tree(root)

    assert run(root, config, ctx, dry_run=True) == 0
    assert tree(root) == before and ai.calls == []
    assert "多段階レビュー: mech → pre → full" in capsys.readouterr().out


def test_status_and_history_show_tiers(sandbox, monkeypatch, capsys):
    root, config, ctx = sandbox
    install(monkeypatch)
    run(root, config, ctx, once=True)
    before = tree(root)
    capsys.readouterr()

    assert fr.cmd_status(root, config, ctx) == 0
    assert "多段階レビュー:" in capsys.readouterr().out

    assert fr.cmd_history(root, ctx) == 0
    out = capsys.readouterr().out
    assert "tiers/0001_01_cp1_mech.md" in out and "tiers/0001_02_cp1_pre.md" in out
    assert tree(root) == before


def test_status_is_unchanged_without_tier_settings(tmp_path, capsys):
    root, config, ctx = make_sandbox(tmp_path, extra_config="")

    assert fr.cmd_status(root, config, ctx) == 0
    assert "多段階レビュー" not in capsys.readouterr().out


# ---------------------------------------------------------------- スクリプト実行


def test_runner_script_and_tiers_module_share_one_module(sandbox):
    """スクリプトとして起動しても、review_tiers が同じ runner モジュールを参照すること。"""
    root, config, ctx = sandbox
    done = subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools/feature_runner.py"),
         "--feature", "demo_app/demo", "--dry-run"],
        cwd=root, capture_output=True, text=True, encoding="utf-8",
    )

    assert done.returncode == 0, done.stderr
    assert "多段階レビュー: mech → pre → full" in done.stdout


def test_run_log_lines_are_json(sandbox, monkeypatch):
    root, config, ctx = sandbox
    install(monkeypatch)
    run(root, config, ctx, once=True)

    for line in rt.run_log_path(root, ctx).read_text(encoding="utf-8").splitlines():
        assert isinstance(json.loads(line), dict)


# ---------------------------------------------------------------- 費用の集計（claude_cost.py）


def usage(session: str, model: str, tokens_in: int = 1000, tokens_out: int = 100) -> "cc.RequestUsage":
    """セッション記録の1リクエスト分（料金は scan_logs と同じ方法で求める）。"""
    _, price = cc.resolve_price(model, tokens_in)
    cost_in = None if price is None else tokens_in / 1_000_000 * price.input
    cost_out = None if price is None else tokens_out / 1_000_000 * price.output

    return cc.RequestUsage(
        key=f"{session}-{model}-{tokens_in}", request_id="r", message_id="m",
        timestamp_raw=None, timestamp=None, model=model, model_label=None,
        input_tokens=tokens_in, cache_read_tokens=0, cache_5m_tokens=0, cache_1h_tokens=0,
        output_tokens=tokens_out,
        cost_input=cost_in, cost_cache_read=None if price is None else 0.0,
        cost_cache_5m=None if price is None else 0.0, cost_cache_1h=None if price is None else 0.0,
        cost_output=cost_out, total_cost=None if price is None else cost_in + cost_out,
        project_id="p", project_name="p", project_cwd=None, session=session,
        source_file=Path("x.jsonl"), line_no=1,
    )


def test_haiku_price_has_two_tiers_by_prompt_size():
    _, small = cc.resolve_price("claude-haiku-5-5", 100_000)
    _, large = cc.resolve_price("claude-haiku-5-5", 100_001)

    assert (small.input, small.output) == (0.10, 0.50)
    assert (large.input, large.output) == (0.50, 2.50)


def test_unknown_model_has_no_price():
    assert cc.resolve_price("some-future-model") == (None, None)


def test_runner_log_costs_are_joined_by_session_id():
    entries = [
        {"n": 1, "role": "worker", "purpose": "create", "session_id": "s-worker", "duration_s": 10.0},
        {"n": 2, "role": "runner", "purpose": "mech_check", "session_id": "", "duration_s": 1.0},
        {"n": 3, "role": "pre_reviewer", "purpose": "pre_review", "session_id": "s-pre", "duration_s": 5.0},
    ]
    rows = [usage("s-worker", "claude-sonnet-5-5"), usage("s-worker", "claude-sonnet-5-5", 2000),
            usage("s-pre", "claude-haiku-5-5"), usage("s-other", "claude-opus-5-5")]

    report = cc.runner_log_report(entries, rows)

    assert [item["requests"] for item in report] == [2, 0, 1]
    assert report[0]["cost"] == pytest.approx(3000 / 1e6 * 2.0 + 200 / 1e6 * 10.0)
    assert (report[1]["cost"], report[1]["reason"]) == (None, "no AI")
    assert report[2]["cost"] == pytest.approx(1000 / 1e6 * 0.10 + 100 / 1e6 * 0.50)


@pytest.mark.parametrize("entry, rows, reason", [
    ({"role": "worker", "purpose": "create", "session_id": ""}, [], "no session id"),
    ({"role": "worker", "purpose": "create", "session_id": "s1"}, [], "no transcript"),
    ({"role": "worker", "purpose": "create", "session_id": "s1"},
     [("s1", "claude-sonnet-5-5"), ("s1", "mystery-model")], "unknown price: mystery-model"),
    ({"unreadable": True}, [], "unreadable"),
])
def test_runner_log_cost_is_unavailable_rather_than_zero(entry, rows, reason, capsys):
    """単価不明・記録なし・セッションIDなしを、ゼロとして集計しないこと。"""
    known = {"n": 2, "role": "worker", "purpose": "create", "session_id": "s-known", "duration_s": 1.0}
    report = cc.runner_log_report(
        [entry, known],
        [usage(*row) for row in rows] + [usage("s-known", "claude-sonnet-5-5")],
    )

    assert report[0]["cost"] is None and reason in report[0]["reason"]

    totals = cc.runner_log_totals(report, "role")
    assert sum(group["unavailable"] for group in totals) == 1

    cc.print_runner_log(report)
    out = capsys.readouterr().out
    assert "unavailable" in out and "NOT included in the total" in out


def test_cost_cell_never_shows_zero_for_unavailable():
    assert cc.cost_cell(0.0, 2, 0) == "unavailable"
    assert cc.cost_cell(0.5, 1, 3) == "$0.5000 + 1 unavailable"
    assert cc.cost_cell(0.5, 0, 3) == "$0.5000"
    assert cc.cost_cell(0.0, 0, 0) == "-"


def test_runner_log_written_by_runner_is_readable_by_cost_tool(sandbox, monkeypatch):
    root, config, ctx = sandbox
    ai = install(monkeypatch)
    run(root, config, ctx, once=True)

    entries = cc.load_runner_log(rt.run_log_path(root, ctx))
    rows = [usage(info["_session"], "claude-sonnet-5-5") for _, info in ai.calls]
    report = cc.runner_log_report(entries, rows)

    assert [item["entry"]["purpose"] for item in report] == [
        "create", "mech_check", "pre_review", "full_review"]
    assert [item["requests"] for item in report] == [1, 0, 1, 1]


# ================================================================ 独立レビュー第2回の指摘


# ---------------------------------------------------------------- F-04: 機械チェックの変更範囲ガード
#
# 機械チェックが実行する feature のテストコードは、AI（Worker）が作った成果物でもある。
# その実行にも、AI の実行と同じ変更範囲ガード・保護対象の検出・ロックを適用する。

TEST_FILE = "tests/demo_app/features/test_demo.py"
GOOD_TEST = "def test_echo():\n    assert 1 + 1 == 2\n"
WRITING_TEST = '''from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_echo():
    target = ROOT / "{target}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("機械チェックの実行中に書いた\\n", encoding="utf-8")
    {tail}
'''
# pytest が正常に終了する（成功・失敗）場合と、結果を出さずに異常終了する場合
TAILS = {"passes": "assert True", "fails": "assert False", "dies": "import os\n    os._exit(3)"}
PROTECTED_TARGETS = ["docs/rules/project/99_by_test.md",
                     "docs/demo_app/features/demo/gates/tiers/0009_01_cp3_pre.md"]
OTHER_TARGETS = ["src/demo_app/features/demo.py", "docs/demo_app/features/demo/20_spec.md",
                 "notes_by_test.md"]


def plant(root, target, tail="passes"):
    (root / TEST_FILE).write_text(WRITING_TEST.format(target=target, tail=TAILS[tail]), encoding="utf-8")


def runner_mech_records(root, ctx) -> list[dict]:
    return [front for front in tier_fronts(root, ctx, "mech") if front.get("recorded_by") == "runner"]


@pytest.mark.parametrize("tail", sorted(TAILS))
@pytest.mark.parametrize("target", PROTECTED_TARGETS)
def test_f04_protected_change_by_mech_check_stops_before_any_review(sandbox, monkeypatch, target, tail):
    """テストコードが保護対象を変更したら、その状態を採用せず、どの Reviewer も起動しない。"""
    root, config, ctx = sandbox
    ready_cp3(root, config, ctx)
    plant(root, target, tail)
    ai = install(monkeypatch)

    assert run(root, config, ctx, review_current="CP3") == 1
    assert ai.roles() == []

    front = latest_front(root, ctx)
    assert (front["recorded_by"], front["blocked_reason"]) == ("runner", "guard_violation")
    assert target in fr.latest_record(root, ctx["feature_dir"]).read_text(encoding="utf-8")
    assert runner_mech_records(root, ctx) == []

    # 変更後の状態を、正常な状態として採用していない（復元を待つ）
    status, data = fr.read_lock(root)
    assert (status, data["phase"]) == ("ok", "blocked")
    assert target not in data["manifest"]

    # 元に戻すまで、再実行しても AI を起動しない
    assert run(root, config, ctx, review_current="CP3") == 1
    assert ai.roles() == []


@pytest.mark.parametrize("tail", sorted(TAILS))
@pytest.mark.parametrize("target", OTHER_TARGETS)
def test_f04_unallowed_change_by_mech_check_stops_before_any_review(sandbox, monkeypatch, target, tail):
    """保護対象でなくても、機械チェックがリポジトリのファイルを変更したら止まる。"""
    root, config, ctx = sandbox
    ready_cp3(root, config, ctx)
    plant(root, target, tail)
    ai = install(monkeypatch)

    assert run(root, config, ctx, review_current="CP3") == 1
    assert ai.roles() == []

    front = latest_front(root, ctx)
    assert (front["recorded_by"], front["blocked_reason"]) == ("runner", "guard_violation")
    assert target in fr.latest_record(root, ctx["feature_dir"]).read_text(encoding="utf-8")
    assert runner_mech_records(root, ctx) == []
    assert fr.read_lock(root)[0] == "none"            # 保護対象は無事。ロックは残さない


def test_f04_failing_test_that_changes_files_is_not_sent_to_the_worker(sandbox, monkeypatch):
    """違反があれば、機械チェックの不合格として Worker に修正させることもしない。"""
    root, config, ctx = sandbox
    ready_cp3(root, config, ctx)
    ai = install(monkeypatch, worker=lambda root, info: plant(root, "docs/rules/project/99_by_test.md",
                                                              "fails"))

    assert run(root, config, ctx, once=True) == 1
    assert ai.roles() == ["worker"]
    assert latest_front(root, ctx)["blocked_reason"] == "guard_violation"


def test_f04_mech_check_runs_under_the_runner_lock(sandbox, monkeypatch):
    """機械チェックの実行中は、AI の実行中と同じく、保護対象の写しを残して phase: ai にする。"""
    root, config, ctx = sandbox
    ready_cp3(root, config, ctx)
    seen = {}

    def spy(root, test_files):
        status, data = fr.read_lock(root)
        seen.update(phase=data["phase"], pid=data["ai_pid"], stage=data["stage"],
                    backup=(fr.lock_path(root) / data["backup"]).is_dir())
        return {"command": "x", "returncode": 0, "error": "", "versions": "", "problem": "",
                "cases": [{"outcome": "passed", "classname": "c", "name": "n", "detail": ""}]}

    monkeypatch.setattr(rt, "run_feature_tests", spy)
    ai = install(monkeypatch)

    assert run(root, config, ctx, review_current="CP3") == 0
    assert seen["phase"] == "ai" and seen["stage"] == "CP3" and seen["backup"]
    assert isinstance(seen["pid"], int)               # 強制終了された後の生存確認に使う
    assert ai.roles() == ["pre", "reviewer"]
    assert fr.read_lock(root)[0] == "none"


def test_f04_interrupted_mech_check_keeps_the_lock_and_starts_no_review(sandbox, monkeypatch):
    """中断された場合は、AI の中断と同じく、ロックを残して停止する（保護対象の確認を省かない）。"""
    root, config, ctx = sandbox
    ready_cp3(root, config, ctx)

    def interrupted(root, test_files):
        raise KeyboardInterrupt

    monkeypatch.setattr(rt, "run_feature_tests", interrupted)
    ai = install(monkeypatch)

    assert run(root, config, ctx, review_current="CP3") == 1
    assert ai.roles() == []
    assert runner_mech_records(root, ctx) == []

    status, data = fr.read_lock(root)
    assert (status, data["phase"]) == ("ok", "ai")
    assert [(e["purpose"], e["status"]) for e in runs(root, ctx)] == [("mech_check", "started")]


def test_f04_crashing_mech_check_is_recorded_and_starts_no_review(sandbox, monkeypatch):
    root, config, ctx = sandbox
    ready_cp3(root, config, ctx)

    def crash(root, test_files):
        raise RuntimeError("壊れた")

    monkeypatch.setattr(rt, "run_feature_tests", crash)
    ai = install(monkeypatch)

    assert run(root, config, ctx, review_current="CP3") == 1
    assert ai.roles() == []
    assert latest_front(root, ctx)["blocked_reason"] == "state_error"
    assert "壊れた" in fr.latest_record(root, ctx["feature_dir"]).read_text(encoding="utf-8")
    assert runner_mech_records(root, ctx) == []


def test_f04_tests_that_write_outside_the_repository_are_not_stopped(sandbox, monkeypatch):
    """正常系を妨げない。一時領域へ書くだけのテストは、従来どおり通過する。"""
    root, config, ctx = sandbox
    ready_cp3(root, config, ctx)
    (root / TEST_FILE).write_text(
        "def test_echo(tmp_path):\n    (tmp_path / 'a.txt').write_text('x')\n    assert True\n",
        encoding="utf-8")
    ai = install(monkeypatch)

    assert run(root, config, ctx, review_current="CP3") == 0
    assert ai.roles() == ["pre", "reviewer"]
    assert len(runner_mech_records(root, ctx)) == 1
    assert fr.read_lock(root)[0] == "none"


def test_f04_flow_resumes_after_the_protected_state_is_restored(sandbox, monkeypatch):
    root, config, ctx = sandbox
    ready_cp3(root, config, ctx)
    plant(root, PROTECTED_TARGETS[0])
    ai = install(monkeypatch)
    assert run(root, config, ctx, review_current="CP3") == 1

    (root / PROTECTED_TARGETS[0]).unlink()
    (root / TEST_FILE).write_text(GOOD_TEST, encoding="utf-8")

    assert run(root, config, ctx, review_current="CP3") == 0
    assert ai.roles() == ["pre", "reviewer"]


# ---------------------------------------------------------------- F-06: 確認した観点の形式


ONE_FINDING = "### F-001\n\n| 項目 | 内容 |\n|---|---|\n| 内容 | 例 |\n| 状態 | 未対応 |\n| 対応先 | stage内 |"


def view_body(*rows, findings="なし"):
    return ("## 確認した観点\n\n" + VIEW_TABLE + "".join(row + "\n" for row in rows)
            + "\n## 未確認の観点\n\n- なし\n\n## 指摘\n\n" + findings + "\n")


@pytest.mark.parametrize("rows, expected", [
    pytest.param(["| ID | 未確認 | 仕様書 |"], "結果が未確認", id="result_unchecked"),
    pytest.param(["| ID | 未確認（時間切れ） | 仕様書 |"], "結果が未確認", id="result_unchecked_with_note"),
    pytest.param(["| ID | 確認できず | 仕様書 |"], "結果が未確認", id="result_could_not_check"),
    pytest.param(["| ID | - | 仕様書 |"], "結果が未確認", id="result_dash"),
    pytest.param(["| ID |  | 仕様書 |"], "空欄があります", id="empty_result"),
    pytest.param(["| ID | 問題なし |  |"], "空欄があります", id="empty_evidence"),
    pytest.param(["|  | 問題なし | 仕様書 |"], "空欄があります", id="empty_viewpoint"),
    pytest.param(["| ID | 問題なし |"], "列が足りません", id="missing_column"),
    pytest.param(["| ID | 問題なし | 未定 |"], "ひな形のまま", id="placeholder_evidence"),
    pytest.param(["| ID | 未定 | 仕様書 |"], "ひな形のまま", id="placeholder_result"),
    pytest.param(["| ID | 問題なし | 仕様書 |", "| 未定 | 未定 | 未定 |"], "ひな形のまま",
                 id="template_row_left_next_to_a_valid_row"),
    pytest.param(["| ID | 問題なし | 仕様書 |", "| ID | 問題なし | 設計書 |"], "観点が重複",
                 id="duplicated_viewpoint"),
    pytest.param(["| ID | 指摘あり（F-009） | 仕様書 |"], "F-009", id="refers_to_a_missing_finding"),
])
def test_f06_viewpoint_row_is_not_counted_as_checked_by_its_name_alone(tmp_path, rows, expected):
    """観点名が書いてあるだけの行を、確認済みとして扱わない。"""
    problems = check_draft(tmp_path, draft(body=view_body(*rows)))[2]

    assert [problem for problem in problems if expected in problem], problems


def test_f06_rows_written_by_a_real_low_cost_model_are_accepted(tmp_path):
    """実AI（低コストAI）が実際に書いた形の行は受理する（結果の語は固定しない）。"""
    body = view_body(
        "| 要求の実装 | 確認（REQ-001〜006） | `src/x.py` の `mask` 本体（11〜17行） |",
        "| 要求のテスト | 一部指摘（F-001） | REQ-006 は対応するテストがない（F-001） |",
        "| 検証可能性 | 指摘あり（F-001） | 判定規則が未定 |",
        "| 仕様外 | 問題なし | `a | b` の分岐を確認した |",
        "| テスト実行 | 問題なし（runner の実測） | 機械チェックの実測を事実として扱った |",
        "| 機械チェック | 合格（事実として扱う） | 受領値 `mech_result: PASS` |",
        findings=ONE_FINDING,
    )
    pre = draft(front={"findings_total": 1, "findings_open": 1}, body=body)

    assert check_draft(tmp_path, pre)[2] == []


def test_f06_draft_with_unchecked_row_never_reaches_full_review(sandbox, monkeypatch):
    root, config, ctx = sandbox
    ai = install(monkeypatch, pre=draft(body=view_body("| ID | 問題なし | 仕様書 |",
                                                               "| 異常系 | 未確認 | 見ていない |")))

    assert run(root, config, ctx, once=True) == 1
    assert ai.roles() == ["worker", "pre"]
    assert latest_front(root, ctx)["blocked_reason"] == "state_error"
    assert tier_fronts(root, ctx, "pre") == []


def test_f06_documents_describe_the_checked_format():
    prompt = (REPO_ROOT / rt.PRE_PROMPT).read_text(encoding="utf-8")
    template = (REPO_ROOT / rt.DRAFT_TEMPLATE).read_text(encoding="utf-8")

    for text in (prompt, template):
        assert "空欄がある行" in text and "同じ観点が重複している行" in text
        assert "「未確認の観点」へ書" in text and "にない指摘 ID" in text


# ---------------------------------------------------------------- 再設計：事前レビューは止めず、申し送る
#
# 多段階レビューは Gate の内部の処理。事前レビューに未対応の指摘が残っても Gate を増やさず、
# 未対応の指摘を未検証の情報として本格レビューへ申し送る。正式な判定は本格レビューだけが出す。


def edit_spec():
    """呼ばれるたびに仕様書を書き換える Worker（レビュー対象が変わる）。"""
    change = {"n": 0}

    def _edit(root, info):
        change["n"] += 1
        (root / info["対象機能フォルダ"] / "20_spec.md").write_text(
            GOOD_SPEC + f"\n{change['n']}\n", encoding="utf-8")
    return _edit


def carry_text(root, ctx) -> str:
    paths = [path for path in rt.tier_records(root, ctx) if path.name.endswith("_carry.md")]
    return paths[-1].read_text(encoding="utf-8") if paths else ""


def latest_text(root, ctx) -> str:
    return fr.latest_record(root, ctx["feature_dir"]).read_text(encoding="utf-8")


def test_finding_that_needs_human_judgement_does_not_stop_before_full_review(sandbox, monkeypatch):
    """事前レビューが「人間判断が必要」とした指摘があっても、止めずに本格レビューへ進む。"""
    root, config, ctx = sandbox
    ai = install(monkeypatch, pre=draft(states=[HUMAN]))

    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "pre", "reviewer"]

    reviewer = ai.of("reviewer")[0]
    assert reviewer["pre_findings"] == "1"
    assert reviewer["pre_findings_record"].endswith("gates/tiers/0001_03_cp1_carry.md")

    # 正式な判定は本格レビューの記録だけ。runner の停止記録は作られない
    records = fr.list_records(root, ctx["feature_dir"])
    assert len(records) == 1
    front = latest_front(root, ctx)
    assert (front["verdict"], front["recorded_by"], front["pre_findings"]) == ("PASS", "reviewer", "1")
    assert tier_fronts(root, ctx, "pre")[0]["result"] == "CARRIED"


def test_fixable_finding_is_carried_when_no_worker_runs(sandbox, monkeypatch):
    """Worker を起動しない実行（--spec-review）でも止めない。直せなかった指摘は申し送る。"""
    root, config, ctx = sandbox
    ai = install(monkeypatch, pre=draft(states=["未対応"]))

    assert run(root, config, ctx, spec_review=True) == 0
    assert ai.roles() == ["pre", "reviewer"]
    assert ai.of("reviewer")[0]["pre_findings"] == "1"


def test_findings_left_at_the_fix_limit_are_carried_to_full_review(sandbox, monkeypatch):
    """前段の修正は max_pre_rounds 回まで。上限に達しても止めず、残った指摘を申し送る。"""
    root, config, ctx = sandbox
    ai = install(monkeypatch, pre=draft(states=["未対応"]), worker=edit_spec())

    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "pre", "worker", "pre", "worker", "pre", "reviewer"]
    assert ai.of("reviewer")[0]["pre_findings"] == "1"
    assert latest_front(root, ctx)["recorded_by"] == "reviewer"


def test_unchecked_viewpoints_alone_do_not_stop_and_carry_nothing(sandbox, monkeypatch):
    """未確認の観点だけなら、申し送る指摘はない。本格レビューは全観点を自分で確認する。"""
    root, config, ctx = sandbox
    ai = install(monkeypatch, pre=draft(unchecked=["異常系"]))

    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "pre", "reviewer"]
    assert ai.of("reviewer")[0]["pre_findings"] == "0"
    assert ai.of("reviewer")[0]["pre_findings_record"] == ""
    assert carry_text(root, ctx) == ""
    assert tier_fronts(root, ctx, "pre")[0]["result"] == "CARRIED"


def test_every_open_finding_is_carried_and_nothing_else(sandbox, monkeypatch):
    """未対応の指摘は漏れなく渡す。事前レビューの合否・確認した観点・解決済みの指摘は渡さない。"""
    root, config, ctx = sandbox
    ai = install(monkeypatch, pre=draft(states=["対応済み", HUMAN, "取り下げ", HUMAN],
                                        unchecked=["異常系"]))

    assert run(root, config, ctx, once=True) == 0

    text = carry_text(root, ctx)
    front, body = rt.split_front(text)
    assert re.findall(r"^## (P-\d+)$", body, flags=re.MULTILINE) == ["P-001", "P-002"]
    assert body.count("指摘 2 の内容") == 1 and body.count("指摘 4 の内容") == 1
    assert "指摘 1 の内容" not in body and "指摘 3 の内容" not in body
    assert (front["tier"], front["recorded_by"], front["carried"]) == ("carry", "runner", "2")

    # 事前レビューの判断（合否、確認した観点、未確認の観点、状態）と、その記録の場所は写さない
    for word in ("確認した観点", "| ID | 問題なし", "異常系", "| 状態 |", "_pre.md", "PASS", "CARRIED"):
        assert word not in text, word
    assert "未検証" in body

    reviewer = ai.of("reviewer")[0]
    assert "_pre.md" not in reviewer["_text"] and "下書き" not in reviewer["_text"]
    assert not [key for key in reviewer if key.startswith("pre_") and key not in (
        "pre_findings", "pre_findings_record", "pre_findings_kept")]


def test_carry_record_is_protected(sandbox, monkeypatch):
    root, config, ctx = sandbox
    install(monkeypatch, pre=draft(states=[HUMAN]))
    run(root, config, ctx, once=True)

    assert f"{ctx['feature_dir']}/gates/tiers/0001_03_cp1_carry.md" in fr.protected_paths(root)


def test_reviewer_cannot_rewrite_the_carry_record(sandbox, monkeypatch):
    """申し送りの記録を Reviewer が書き換えたら、Gate記録を受け入れない。"""
    root, config, ctx = sandbox

    def reviewer(root, info):
        review()(root, info)
        (root / info["pre_findings_record"]).write_text("消した\n", encoding="utf-8")

    install(monkeypatch, pre=draft(states=[HUMAN]), reviewer=reviewer)

    assert run(root, config, ctx, once=True) == 1
    assert latest_front(root, ctx)["blocked_reason"] == "guard_violation"


# --- 申し送りの採否を、runner が Gate記録で確認する（V11）

COMMENT_ONLY_CARRY = ("\n## 事前レビューからの申し送り\n\n<!--\n### P-001\n\n- 指摘の要約: 例\n- 採否: 不採用\n"
                      "- 根拠: 例\n-->\n")


@pytest.mark.parametrize("carry_with, expected", [
    pytest.param(lambda root, info: "", "「事前レビューからの申し送り」の節がありません", id="no_section"),
    pytest.param(lambda root, info: COMMENT_ONLY_CARRY, "P-001: 記載がありません", id="only_in_a_comment"),
    pytest.param(carry(skip=["P-002"]), "P-002: 記載がありません", id="missing_one"),
    pytest.param(carry(extra=["P-001"]), "P-001: 記載が重複しています", id="duplicated"),
    pytest.param(carry(extra=["P-009"]), "P-009: 申し送った指摘にない ID", id="unknown_id"),
    pytest.param(carry(**{"採否": None}), "「採否」が未判定", id="no_decision_line"),
    pytest.param(carry(**{"採否": ""}), "「採否」が未判定", id="empty_decision"),
    pytest.param(carry(**{"採否": "未判定"}), "「採否」が未判定", id="undecided"),
    pytest.param(carry(**{"採否": "採用（F-001） / 不採用"}), "ひな形のまま", id="template_left_as_is"),
    pytest.param(carry(**{"採否": "保留"}), "「採否」が未判定", id="undefined_decision"),
    pytest.param(carry(**{"根拠": None}), "「根拠」が未記入", id="no_reason_line"),
    pytest.param(carry(**{"根拠": "未定"}), "「根拠」が未記入", id="placeholder_reason"),
    pytest.param(carry(**{"指摘の要約": ""}), "「指摘の要約」が未記入", id="empty_summary"),
    pytest.param(carry(**{"採否": "採用"}), "FINDING の ID", id="adopted_without_finding_id"),
    pytest.param(carry(**{"採否": "採用（F-777）"}), "F-777 が、Gate記録の FINDING にありません",
                 id="adopted_finding_not_recorded"),
    pytest.param(carry(adopt={"P-001": "未対応"}), "未解決（未対応）のまま、PASS", id="adopted_open_but_pass"),
    pytest.param(carry(adopt={"P-002": "BLOCKED"}), "未解決（BLOCKED）のまま、PASS",
                 id="adopted_blocked_but_pass"),
    pytest.param(carry(adopt={"P-001": "対応中"}), "状態が定義外", id="adopted_with_undefined_state"),
    pytest.param(carry(heading="## 事前レビューからの申し送り\n\n### P-001\n\n- 採否: 不採用\n\n"
                               "## 事前レビューからの申し送り"),
                 "節が複数あります", id="two_sections"),
])
def test_incomplete_carry_decisions_are_not_accepted(sandbox, monkeypatch, carry_with, expected):
    """欠落・重複・未判定・根拠の未記入と、採用した指摘が未解決のままの PASS を受け入れない。"""
    root, config, ctx = sandbox
    install(monkeypatch, pre=draft(states=[HUMAN, HUMAN]), reviewer=review(carry_with=carry_with))

    assert run(root, config, ctx, once=True) == 1

    front = latest_front(root, ctx)
    assert (front["verdict"], front["recorded_by"], front["blocked_reason"]) == (
        "BLOCKED", "runner", "state_error")
    text = latest_text(root, ctx)
    assert "V11" in text and expected in text


@pytest.mark.parametrize("value", [None, "", "0", "2"])
def test_reviewer_cannot_drop_the_carried_findings_from_the_record(sandbox, monkeypatch, value):
    root, config, ctx = sandbox
    install(monkeypatch, pre=draft(states=[HUMAN]), reviewer=review(pre_findings=value))

    assert run(root, config, ctx, once=True) == 1
    assert "V11: pre_findings" in latest_text(root, ctx)


@pytest.mark.parametrize("carry_with", [
    pytest.param(carry(), id="all_rejected_with_reason"),
    pytest.param(carry(adopt={"P-001": "対応済み"}), id="adopted_and_resolved"),
    pytest.param(carry(adopt={"P-001": "今回スコープ外", "P-002": "対応済み"}), id="adopted_out_of_scope"),
])
def test_complete_carry_decisions_are_accepted(sandbox, monkeypatch, carry_with):
    """不採用（理由つき）も、採用して解決済みも受け入れる。採否の妥当性は runner が判定しない。"""
    root, config, ctx = sandbox
    install(monkeypatch, pre=draft(states=[HUMAN, HUMAN]), reviewer=review(carry_with=carry_with))

    assert run(root, config, ctx, once=True) == 0
    assert latest_front(root, ctx)["verdict"] == "PASS"


@pytest.mark.parametrize("line", [
    "- 採否: 不採用", "- **採否**: 不採用", "- 採否：不採用。", "採否: 不採用", "  - `採否`: 不採用",
])
def test_reasonable_spellings_of_carry_decisions_are_accepted(line):
    text = ("## 事前レビューからの申し送り\n\n### P-001\n\n- 指摘の要約: 例の指摘\n" + line
            + "\n- 根拠: 20_spec.md の必須要件を読み、\n  記載があることを確認した\n")

    assert rt.carry_problems(text, ["P-001"], ["P-001"], "PASS") == []


FINDING_ROW = "### F-001\n\n| 項目 | 内容 |\n|---|---|\n| 状態 | {} |\n\n"
ADOPTED = "## 事前レビューからの申し送り\n\n### P-001\n\n- 指摘の要約: 例\n- 採否: 採用（F-001）\n- 根拠: 確認した\n"


@pytest.mark.parametrize("findings, verdict, expected", [
    (FINDING_ROW.format("対応済み"), "PASS", None),
    (FINDING_ROW.format("未対応"), "IN_PROGRESS", None),
    (FINDING_ROW.format("未対応"), "RETURN", None),
    (FINDING_ROW.format("BLOCKED"), "BLOCKED", None),
    (FINDING_ROW.format("未対応"), "PASS", "未解決（未対応）のまま、PASS"),
    # 同じ FINDING を2か所に書いても拒否しない。ただし、1つでも未解決なら PASS にさせない
    (FINDING_ROW.format("対応済み") * 2, "PASS", None),
    (FINDING_ROW.format("対応済み") + FINDING_ROW.format("未対応"), "PASS", "未解決（未対応）のまま、PASS"),
    ("### F-001\n\n状態は書いていない\n\n", "PASS", "状態の行がありません"),
    ("", "PASS", "F-001 が、Gate記録の FINDING にありません"),
])
def test_adopted_finding_must_be_resolved_before_pass(findings, verdict, expected):
    """採用した指摘が、正式な FINDING や判定に反映されないまま PASS になることを防ぐ。"""
    problems = rt.carry_problems("## FINDING\n\n" + findings + ADOPTED, ["P-001"], ["P-001"], verdict)

    if expected is None:
        assert problems == []
    else:
        assert any(expected in problem for problem in problems), problems


def test_no_carry_section_is_needed_when_nothing_was_carried(sandbox, monkeypatch):
    root, config, ctx = sandbox
    install(monkeypatch, reviewer=review(carry_with=lambda root, info: ""))

    assert run(root, config, ctx, once=True) == 0
    assert latest_front(root, ctx)["pre_findings"] == "0"


def test_adopted_finding_goes_through_the_normal_fix_loop(sandbox, monkeypatch):
    """採用した指摘は正式な FINDING になり、従来どおり Worker が Gate記録を読んで直す。"""
    root, config, ctx = sandbox
    ai = install(
        monkeypatch, worker=edit_spec(),
        pre=steps(draft(states=[HUMAN]), draft(states=[("対応済み", "人間判断")])),
        reviewer=steps(review("IN_PROGRESS", carry_with=carry(adopt={"P-001": "未対応"})), review("PASS")),
    )

    assert run(root, config, ctx, once=True) == 0
    assert latest_front(root, ctx)["verdict"] == "IN_PROGRESS"

    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "pre", "reviewer", "worker", "pre", "reviewer"]

    fix = ai.of("worker")[1]
    assert fix["mode"] == "fix" and "指摘記録ファイル" not in fix
    assert fix["Gate記録ファイル"] == ai.of("reviewer")[0]["Gate記録ファイル"]
    assert latest_front(root, ctx)["verdict"] == "PASS"


def test_same_finding_keeps_its_carried_id_within_an_attempt(sandbox, monkeypatch):
    """同じ試行の次の回でも未対応のままの指摘は、同じ ID で申し送る。新しい指摘には続きの番号を振る。"""
    root, config, ctx = sandbox
    ai = install(
        monkeypatch, worker=edit_spec(),
        pre=steps(draft(states=[HUMAN]), draft(states=[HUMAN, HUMAN])),
        reviewer=steps(review("IN_PROGRESS"), review("PASS")),
    )

    assert run(root, config, ctx, once=True) == 0
    assert run(root, config, ctx, once=True) == 0
    assert [info["pre_findings"] for info in ai.of("reviewer")] == ["1", "2"]

    front, body = rt.split_front(carry_text(root, ctx))
    assert re.findall(r"^## (P-\d+)$", body, flags=re.MULTILINE) == ["P-001", "P-002"]
    assert [front["carry_ids"] for front in tier_fronts(root, ctx, "pre")] == [
        "F-001=P-001", "F-001=P-001,F-002=P-002"]

    # 前の回に書いた採否は、そのまま残る（同じ指摘を、別の ID で判断し直さない）
    assert latest_front(root, ctx)["verdict"] == "PASS"
    assert latest_text(root, ctx).count("### P-001") == 1


def test_carried_id_is_not_reused_for_another_finding(sandbox, monkeypatch):
    """解消した指摘の ID を、同じ試行の別の指摘に使い回さない。"""
    root, config, ctx = sandbox
    ai = install(
        monkeypatch, worker=edit_spec(),
        pre=steps(draft(states=[HUMAN]), draft(states=[("対応済み", "人間判断"), HUMAN])),
        reviewer=steps(review("IN_PROGRESS"), review("PASS")),
    )

    assert run(root, config, ctx, once=True) == 0
    assert run(root, config, ctx, once=True) == 0

    _, body = rt.split_front(carry_text(root, ctx))
    assert re.findall(r"^## (P-\d+)$", body, flags=re.MULTILINE) == ["P-002"]
    assert "指摘 2 の内容" in body and "指摘 1 の内容" not in body

    second = ai.of("reviewer")[1]
    assert (second["pre_findings"], second["pre_findings_kept"]) == ("1", "P-001")
    assert latest_front(root, ctx)["verdict"] == "PASS"


def test_new_carried_finding_must_be_answered_in_a_later_round(sandbox, monkeypatch):
    root, config, ctx = sandbox
    install(
        monkeypatch, worker=edit_spec(),
        pre=steps(draft(states=[HUMAN]), draft(states=[HUMAN, HUMAN])),
        reviewer=steps(review("IN_PROGRESS"), review("PASS", carry_with=carry(skip=["P-002"]))),
    )

    assert run(root, config, ctx, once=True) == 0
    assert run(root, config, ctx, once=True) == 1
    assert "P-002: 記載がありません" in latest_text(root, ctx)


# --- 正式な判定と、人間の操作は従来どおり


def test_full_reviewer_return_is_handled_as_before(sandbox, monkeypatch):
    """上流の成果物に関わる指摘は、本格レビューが RETURN を出す。runner は従来どおり戻り先から再実行する。"""
    root, config, ctx = sandbox
    ready_cp3(root, config, ctx)
    ai = install(
        monkeypatch, pre=draft(states=[("未対応", "G2")]),
        reviewer=review("RETURN", return_to="G2", carry_with=carry(adopt={"P-001": "未対応"})),
    )

    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "pre", "reviewer"]

    front = latest_front(root, ctx)
    assert (front["verdict"], front["return_to"], front["recorded_by"]) == ("RETURN", "G2", "reviewer")

    action = fr.resolve_action(root, config, ctx["feature_dir"])
    assert (action.kind, action.stage) == ("run", "G2")


def test_human_judgement_stops_through_the_existing_blocked_verdict(sandbox, monkeypatch, capsys):
    """人間判断が必要なら、本格レビューが従来の BLOCKED(business_decision) を出す。再開も従来どおり。"""
    root, config, ctx = sandbox
    ai = install(
        monkeypatch, pre=draft(states=[HUMAN]),
        reviewer=review("BLOCKED", blocked_reason="business_decision",
                        carry_with=carry(adopt={"P-001": "BLOCKED"})),
    )

    run(root, config, ctx, once=True)
    front = latest_front(root, ctx)
    assert (front["verdict"], front["blocked_reason"], front["recorded_by"]) == (
        "BLOCKED", "business_decision", "reviewer")

    # 自動では再開しない。案内は従来の --retry-blocked
    capsys.readouterr()
    assert run(root, config, ctx, once=True) == 1
    assert ai.roles() == ["worker", "pre", "reviewer"]
    out = capsys.readouterr().out
    assert "--retry-blocked" in out and "proceed" not in out and "review-current" not in out

    ai.actions["reviewer"] = review("PASS")
    assert run(root, config, ctx, once=True, retry_blocked=True) == 0
    assert latest_front(root, ctx)["verdict"] == "PASS"


def test_human_works_only_with_the_latest_gate_record(sandbox, monkeypatch, capsys):
    """申し送りがあっても、人間が見るのは gates/ 直下の最新の Gate記録だけ。承認の方法も従来どおり。"""
    root, config, ctx = sandbox
    install(monkeypatch, pre=draft(states=[HUMAN]))

    assert run(root, config, ctx, once=True) == 0

    record = fr.latest_record(root, ctx["feature_dir"])
    assert record.parent == root / ctx["feature_dir"] / "gates"
    assert "- [ ] 承認する" in record.read_text(encoding="utf-8")
    # 人間が記入するファイルを、別の場所に作らない
    assert drafts(root, ctx) == []

    capsys.readouterr()
    assert run(root, config, ctx, once=True) == 0
    assert "承認欄にチェック" in capsys.readouterr().out

    record.write_text(record.read_text(encoding="utf-8").replace("- [ ]", "- [x]"), encoding="utf-8")
    action = fr.resolve_action(root, config, ctx["feature_dir"])
    assert (action.kind, action.stage) == ("run", "G1")


def test_exception_operation_no_longer_exists():
    """事前レビューを人間が個別に処理する操作（判断シート・例外操作）は置かない。"""
    import inspect

    source = "\n".join((REPO_ROOT / name).read_text(encoding="utf-8")
                       for name in ("tools/feature_runner.py", "tools/review_tiers.py"))

    for word in ("proceed-to-full-review", "override-reason", "pre_tier_not_passed", "PRE_REVIEW_OVERRIDE",
                 "tiered_override", "human_decisions", "判断シート", "NEEDS_HUMAN"):
        assert word not in source, word

    assert "proceed" not in inspect.signature(fr.cmd_run).parameters


# --- 前段で止まるのは、客観的に続行できない場合だけ。停止の理由は既存の値を使う


def test_mech_check_that_never_passes_stops_as_non_convergence(tmp_path, monkeypatch):
    root, config, ctx = make_sandbox(tmp_path, spec=NO_REQ_SPEC)
    ai = install(monkeypatch)

    assert run(root, config, ctx, once=True) == 1
    assert ai.roles() == ["worker", "worker", "worker"]

    front = latest_front(root, ctx)
    assert (front["verdict"], front["recorded_by"], front["blocked_reason"]) == (
        "BLOCKED", "runner", "non_convergence")
    assert (front["stopped_tier"], front["stop_cause"]) == ("mech", "max_pre_rounds")


def test_mech_stop_record_tells_the_human_what_to_do_next(tmp_path, monkeypatch, capsys):
    """停止時も、最新の Gate記録だけで、理由と次の操作（従来のコマンド）が分かる。"""
    root, config, ctx = make_sandbox(tmp_path, spec=NO_REQ_SPEC)
    install(monkeypatch)

    assert run(root, config, ctx, spec_review=True) == 1

    record = fr.latest_record(root, ctx["feature_dir"])
    text = record.read_text(encoding="utf-8")
    assert record.parent == root / ctx["feature_dir"] / "gates"
    assert "機械チェックが不合格" in text and "本格レビュー（Reviewer）は起動していません" in text
    assert "--retry-blocked" in text and "--review-current CP1" in text
    assert "gates/tiers/0001_01_cp1_mech.md" in text and "proceed" not in text

    capsys.readouterr()
    assert run(root, config, ctx) == 1
    out = capsys.readouterr().out
    assert "--retry-blocked" in out and "--review-current" in out and "proceed" not in out


def test_mech_stop_is_resumed_with_the_existing_operations(tmp_path, monkeypatch):
    root, config, ctx = make_sandbox(tmp_path, spec=NO_REQ_SPEC)
    ai = install(monkeypatch)

    assert run(root, config, ctx, spec_review=True) == 1
    (root / ctx["feature_dir"] / "20_spec.md").write_text(GOOD_SPEC, encoding="utf-8")

    assert run(root, config, ctx, review_current="CP1") == 0
    assert ai.roles() == ["pre", "reviewer"]
    assert latest_front(root, ctx)["verdict"] == "PASS"


# --- 下書き：事前レビューは合否を書かない。指摘ごとに状態と対応先を書く


@pytest.mark.parametrize("stage, expected", [
    ("CP1", ("stage内", "人間判断")),
    ("G2", ("stage内", "CP1", "G1", "人間判断")),
    ("CP3", ("stage内", "CP1", "G1", "G2", "人間判断")),
])
def test_destinations_are_the_stage_itself_upstream_stages_and_human(sandbox, stage, expected):
    assert rt.destinations_for(sandbox[1], stage) == expected


@pytest.mark.parametrize("states, unchecked, result", [
    ([], [], "PASS"),
    (["対応済み", "取り下げ"], [], "PASS"),
    (["未対応"], [], "FINDINGS"),
    (["未対応", ("未対応", "人間判断")], ["異常系"], "FINDINGS"),
    ([("未対応", "人間判断")], [], "CARRIED"),
    ([("対応済み", "人間判断")], [], "PASS"),
    ([], ["異常系"], "CARRIED"),
])
def test_result_is_derived_by_the_runner(tmp_path, states, unchecked, result):
    values, _, problems = check_draft(tmp_path, draft(states=states, unchecked=unchecked))

    assert problems == [] and values["result"] == result


@pytest.mark.parametrize("key, value", [("result", "PASS"), ("verdict", "PASS"), ("next_step", "GO")])
def test_draft_cannot_state_a_verdict(tmp_path, key, value):
    """事前レビューだけで、合格や Gate の通過を成立させない。"""
    problems = check_draft(tmp_path, draft(front={key: value}))[2]

    assert any(f"{key} は書きません" in problem for problem in problems), problems


@pytest.mark.parametrize("dest, stage", [
    ("", "CP1"),
    ("Worker", "CP1"),
    ("要人間判断", "CP1"),
    ("G1", "CP1"),       # CP1 より上流の stage はない
    ("CP3", "CP3"),      # 自分の stage は stage内 と書く
])
def test_undefined_destination_is_not_accepted(tmp_path, dest, stage):
    problems = check_draft(tmp_path, draft(states=[("未対応", dest)]), stage=stage)[2]

    assert any("対応先が定義外です" in problem for problem in problems), problems


def test_finding_needs_exactly_one_destination(tmp_path):
    for rows, expected in (("| 状態 | 未対応 |\n", "対応先の行がありません"),
                           ("| 状態 | 未対応 |\n| 対応先 | stage内 |\n| 対応先 | 人間判断 |\n",
                            "対応先の行が 2 件あります")):
        body = VIEW_OK + "## 未確認の観点\n\n- なし\n\n## 指摘\n\n### F-001\n\n" + rows
        problems = check_draft(tmp_path, draft(body=body, front={"findings_total": "1",
                                                                "findings_open": "1"}))[2]
        assert any(expected in problem for problem in problems), problems


def test_upstream_destination_is_carried_at_cp3(sandbox, monkeypatch):
    """上流の成果物に関わる指摘は、この stage の Worker に直させず、本格レビューへ申し送る。"""
    root, config, ctx = sandbox
    ready_cp3(root, config, ctx)
    ai = install(monkeypatch, pre=draft(states=[("未対応", "CP1")]))

    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "pre", "reviewer"]
    assert ai.of("reviewer")[0]["pre_findings"] == "1"


# --- 再利用：条件が変わったら、合格した事前レビューも使い回さない（第2回 F-07 の趣旨）


def change_criteria(root, config):
    (root / "docs/rules/project/99_extra.md").write_text("新しいルール\n", encoding="utf-8")
    return config


def change_pre_prompt(root, config):
    (root / "prompts").mkdir(exist_ok=True)
    (root / rt.PRE_PROMPT).write_text("v2\n", encoding="utf-8")
    return config


def change_reviewer_prompt(root, config):
    (root / "prompts").mkdir(exist_ok=True)
    (root / fr.REVIEWER_PROMPT).write_text("v2\n", encoding="utf-8")
    return config


def change_model(root, config):
    return with_config(root, model_cheap="m-cheap-2")


def change_pre_class(root, config):
    return with_config(root, review_pre_class_cp1="standard")


def change_upstream(root, config):
    (root / "docs/demo_app/10_overview.md").write_text("# 概要 v2\n", encoding="utf-8")
    return config


CONDITION_CHANGES = [change_criteria, change_pre_prompt, change_reviewer_prompt, change_model,
                     change_pre_class, change_upstream]


@pytest.mark.parametrize("change", CONDITION_CHANGES, ids=lambda change: change.__name__)
def test_f07_passed_pre_review_is_not_reused_after_review_conditions_changed(sandbox, monkeypatch, change):
    root, config, ctx = sandbox
    ai = install(monkeypatch)

    assert run(root, config, ctx, spec_review=True) == 0
    config = change(root, config)

    assert run(root, config, ctx, spec_review=True) == 0
    assert ai.roles() == ["pre", "reviewer", "pre", "reviewer"]


def test_documents_describe_the_carry_format_checked_by_the_runner():
    """Gate記録のひな形と Reviewer のプロンプトの書式を、そのまま埋めれば受理されること。"""
    gate = (REPO_ROOT / fr.GATE_TEMPLATE).read_text(encoding="utf-8")
    reviewer = (REPO_ROOT / fr.REVIEWER_PROMPT).read_text(encoding="utf-8")
    rule = (REPO_ROOT / fr.CONFIG_DOC).read_text(encoding="utf-8")

    assert "\npre_findings:\n" in gate and f"## {rt.CARRY_HEADING}\n" in gate
    assert "pre_findings_record" in reviewer and f"#### {rt.CARRY_HEADING}" in reviewer

    for text in (gate, reviewer):
        example = re.search(r"### P-001\n\n((?:- .*\n)+)", text)
        assert example, "記入例（### P-001）がありません"
        section = f"## {rt.CARRY_HEADING}\n\n### P-001\n\n"

        # ひな形のままでは受理しない。決められたとおりに埋めれば受理する
        assert rt.carry_problems(section + example.group(1), ["P-001"], ["P-001"], "PASS")
        filled = (example.group(1).replace("採用（F-001） / 不採用", "不採用")
                  .replace("未定", "確認した内容"))
        assert rt.carry_problems(section + filled, ["P-001"], ["P-001"], "PASS") == [], filled

    for word in ("pre_tier_not_passed", "proceed-to-full-review", "判断シート", "human_decisions",
                 "NEEDS_HUMAN", "要人間判断", "tiered_override"):
        for name, text in (("gate", gate), ("reviewer", reviewer), ("rule", rule)):
            assert word not in text, (name, word)


# --- 独立レビュー第4回 F-08: 申し送りの採否の検証
#
# 1件の指摘に採否を2つ書けないこと。採用先が、正式な FINDING の節にあること。
# 採否の形式が決められたとおりであること。採否や根拠の意味は判定しない。

SECTION = "## 事前レビューからの申し送り\n\n"
RESOLVED = "## FINDING\n\n" + FINDING_ROW.format("対応済み")


def p_entry(name="P-001", decision="不採用", more=""):
    return (f"### {name}\n\n- 指摘の要約: 例の指摘\n- 採否: {decision}\n{more}"
            "- 根拠: 20_spec.md の必須要件を読んで確認した\n\n")


def problems_of(text, verdict="PASS", ids=("P-001",), **more):
    return rt.carry_problems(text, list(ids), list(ids), verdict, **more)


@pytest.mark.parametrize("more", [
    "- 採否: 採用（F-001）\n", "- 採否: 不採用\n", "採否: 採用（F-001）\n", "- **採否**：不採用\n",
])
def test_f08_two_decisions_for_one_finding_are_not_accepted(more):
    """先に書いた採否だけを読んで、後ろの採否を見落とさない。"""
    problems = problems_of(RESOLVED + SECTION + p_entry(more=more))

    assert any("「採否」が 2 件" in problem for problem in problems), problems


def test_f08_decision_written_outside_the_section_is_not_accepted():
    """節の外に同じ指摘の採否を書いて、記録の中で採否を食い違わせない。"""
    text = RESOLVED + SECTION + p_entry() + "## 作業後報告\n\n" + p_entry(decision="採用（F-001）")
    problems = problems_of(text)

    assert any("節の外" in problem and "P-001" in problem for problem in problems), problems


def test_f08_record_with_two_decisions_is_rejected_by_the_runner(sandbox, monkeypatch):
    root, config, ctx = sandbox

    def twice(root, info):
        return carry()(root, info).replace("- 採否: 不採用\n", "- 採否: 不採用\n- 採否: 採用（F-001）\n")

    install(monkeypatch, pre=draft(states=[HUMAN]), reviewer=review(carry_with=twice))

    assert run(root, config, ctx, once=True) == 1
    assert latest_front(root, ctx)["blocked_reason"] == "state_error"
    assert "V11: P-001: 「採否」が 2 件" in latest_text(root, ctx)


ADOPT_ENTRY = p_entry(decision="採用（F-001）")


@pytest.mark.parametrize("text", [
    pytest.param(SECTION + ADOPT_ENTRY + FINDING_ROW.format("対応済み"), id="inside_the_carry_section"),
    pytest.param("## 修正の確認\n\n" + FINDING_ROW.format("対応済み") + SECTION + ADOPT_ENTRY,
                 id="in_another_section"),
    pytest.param(FINDING_ROW.format("対応済み") + SECTION + ADOPT_ENTRY, id="before_any_section"),
    pytest.param("## FINDING\n\n```text\n" + FINDING_ROW.format("対応済み") + "```\n\n" + SECTION + ADOPT_ENTRY,
                 id="only_in_a_code_block"),
    pytest.param("## FINDING\n\n<!--\n" + FINDING_ROW.format("対応済み") + "-->\n\n" + SECTION + ADOPT_ENTRY,
                 id="only_in_a_comment"),
    pytest.param("## FINDING\n\nなし\n\n## 作業後報告\n\n" + FINDING_ROW.format("対応済み") + SECTION + ADOPT_ENTRY,
                 id="after_the_finding_section"),
])
@pytest.mark.parametrize("verdict", ["PASS", "IN_PROGRESS"])
def test_f08_adopted_finding_must_be_in_the_formal_finding_section(text, verdict):
    """見出し `### F-...` があるだけでは足りない。正式な「FINDING」の節にあること。"""
    problems = problems_of(text, verdict)

    assert any("F-001 が、Gate記録の FINDING にありません" in problem for problem in problems), problems


def test_f08_unresolved_finding_outside_the_formal_section_does_not_hide_the_formal_one():
    """節の外に「対応済み」と書いても、正式な FINDING が未解決なら PASS にさせない。"""
    text = ("## FINDING\n\n" + FINDING_ROW.format("未対応") + "## 修正の確認\n\n"
            + FINDING_ROW.format("対応済み") + SECTION + ADOPT_ENTRY)

    assert any("未解決（未対応）のまま、PASS" in problem for problem in problems_of(text))


@pytest.mark.parametrize("decision", [
    "採用しない", "不採用（誤指摘）", "不採用（F-001 として扱う）", "採用 F-001", "採用（F-001）。ただし保留",
    "採用（P-001）", "一部採用（F-001）", "採用（F-001）不採用", "採用（F-001", "採用（F-001、）", "採用F-001）",
])
def test_f08_decision_must_be_written_in_the_fixed_form(decision):
    """採否は「採用（F-...）」か「不採用」だけ。ほかの語を足した採否を、どちらかに読み替えない。"""
    problems = problems_of(RESOLVED + SECTION + p_entry(decision=decision))

    assert any("「採否」" in problem for problem in problems), problems


@pytest.mark.parametrize("decision", [
    "採用（F-001）", "採用(F-001)", "採用（ F-001 ）", "採用（F-001、F-002）", "採用（F-001, F-002）",
    "不採用", "不採用。", "**不採用**",
])
def test_f08_fixed_forms_are_accepted(decision):
    text = RESOLVED + FINDING_ROW.format("今回スコープ外").replace("F-001", "F-002")

    assert problems_of(text + SECTION + p_entry(decision=decision)) == []


def test_f08_meaning_of_the_decision_is_not_judged():
    """根拠が妥当か、採否が正しいかは、runner は判定しない（本格レビューと人間の役割）。"""
    text = SECTION + "### P-001\n\n- 指摘の要約: 例の指摘\n- 採否: 不採用\n- 根拠: 問題ないと考えた\n"

    assert problems_of(text) == []


# --- 独立レビュー第4回 F-09: 修正ループで、未対応の指摘が理由なく消えない（事前レビュー）


def test_f09_open_pre_finding_cannot_silently_disappear(sandbox, monkeypatch):
    """前の回に未対応だった指摘を書かずに「指摘なし」とした下書きは、受理しない。"""
    root, config, ctx = sandbox
    ai = install(monkeypatch, worker=edit_spec(), pre=steps(draft(states=["未対応"]), draft()))

    assert run(root, config, ctx, once=True) == 1
    assert ai.roles() == ["worker", "pre", "worker", "pre"]

    front = latest_front(root, ctx)
    assert (front["verdict"], front["recorded_by"], front["blocked_reason"]) == (
        "BLOCKED", "runner", "state_error")
    text = latest_text(root, ctx)
    assert "前回の事前レビューで未対応だった指摘 F-001" in text
    assert [front["result"] for front in tier_fronts(root, ctx, "pre")] == ["FINDINGS"]


@pytest.mark.parametrize("state", ["対応済み", "取り下げ"])
def test_f09_open_pre_finding_is_closed_only_with_an_explicit_state(sandbox, monkeypatch, state):
    root, config, ctx = sandbox
    ai = install(monkeypatch, worker=edit_spec(), pre=steps(draft(states=["未対応"]), draft(states=[state])))

    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "pre", "worker", "pre", "reviewer"]
    assert [info["前回の未対応の指摘"] for info in ai.of("pre")] == ["", "F-001"]
    assert ai.of("reviewer")[0]["pre_findings"] == "0"
    assert [front["result"] for front in tier_fronts(root, ctx, "pre")] == ["FINDINGS", "PASS"]


def test_f09_pre_finding_carried_to_full_review_must_be_restated_in_the_next_round(sandbox, monkeypatch):
    """本格レビューへ申し送った指摘も、同じ試行の次の事前レビューで、どうなったかを書く。"""
    root, config, ctx = sandbox
    ai = install(monkeypatch, worker=edit_spec(), pre=steps(draft(states=[HUMAN]), draft()),
                 reviewer=review("IN_PROGRESS"))

    assert run(root, config, ctx, once=True) == 0
    assert run(root, config, ctx, once=True) == 1
    assert ai.roles() == ["worker", "pre", "reviewer", "worker", "pre"]
    assert "前回の事前レビューで未対応だった指摘 F-001" in latest_text(root, ctx)


def test_f09_closed_pre_finding_need_not_be_repeated_forever(sandbox, monkeypatch):
    """再掲が必要なのは、直前の記録で未対応だった指摘だけ。解消を明示した後は書かなくてよい。"""
    root, config, ctx = sandbox
    ai = install(monkeypatch, worker=edit_spec(),
                 pre=steps(draft(states=["未対応"]), draft(states=["対応済み"]), draft()),
                 reviewer=steps(review("IN_PROGRESS"), review("PASS")))

    assert run(root, config, ctx, once=True) == 0
    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "pre", "worker", "pre", "reviewer", "worker", "pre", "reviewer"]
    assert latest_front(root, ctx)["verdict"] == "PASS"


def test_f09_passed_review_is_not_reused_while_a_pre_finding_is_open(sandbox, monkeypatch):
    """未対応の指摘が残っている試行では、過去の「指摘なし」の結果を再利用して、確認を省かない。

    Worker の修正でレビュー対象が以前と同じ内容に戻っても、事前レビューをやり直し、
    直前に未対応だった指摘がどうなったかを書かせる。
    """
    root, config, ctx = sandbox
    spec = root / ctx["feature_dir"] / "20_spec.md"
    ai = install(
        monkeypatch,
        worker=steps(None, lambda root, info: spec.write_text(GOOD_SPEC + "\n追記\n", encoding="utf-8"),
                     lambda root, info: spec.write_text(GOOD_SPEC, encoding="utf-8")),
        pre=steps(draft(), draft(states=["未対応"]), draft(states=["対応済み"])),
        reviewer=steps(review("IN_PROGRESS"), review("PASS")),
    )

    assert run(root, config, ctx, once=True) == 0
    assert run(root, config, ctx, once=True) == 0
    assert ai.roles() == ["worker", "pre", "reviewer", "worker", "pre", "worker", "pre", "reviewer"]
    assert ai.of("pre")[2]["前回の未対応の指摘"] == "F-001"
    assert [front["result"] for front in tier_fronts(root, ctx, "pre")] == ["PASS", "FINDINGS", "PASS"]
    assert latest_front(root, ctx)["verdict"] == "PASS"


def test_f09_pre_findings_are_not_carried_into_another_attempt(sandbox, monkeypatch):
    """引き継ぐのは同じ試行の中だけ。新しい試行（新しい Gate記録）は、前の試行の指摘に縛られない。"""
    root, config, ctx = sandbox
    ai = install(monkeypatch, pre=steps(draft(states=[HUMAN]), draft()),
                 reviewer=steps(review(carry_with=carry(adopt={"P-001": "対応済み"})), review()))

    assert run(root, config, ctx, spec_review=True) == 0
    assert run(root, config, ctx, review_current="CP1") == 0

    second_pre, second_review = ai.of("pre")[1], ai.of("reviewer")[1]
    assert second_pre["前回の未対応の指摘"] == "" and second_pre["前回の事前レビュー記録"] == ""
    assert (second_review["pre_findings"], second_review["pre_findings_kept"]) == ("0", "")
    assert len(fr.list_records(root, ctx["feature_dir"])) == 2
    assert rt.CARRY_HEADING not in latest_text(root, ctx)


def test_f09_previous_open_findings_are_checked_by_validate_draft(tmp_path):
    draft(states=["対応済み", "未対応"])(tmp_path, {"stage": "CP1", "gate_seq": "1", "下書きファイル": "x.md"})

    def check(previous):
        return rt.validate_draft(tmp_path / "x.md", "CP1", 1, CP1_DESTS, previous)[2]

    assert check(["F-001", "F-002"]) == []
    assert any("F-003" in problem for problem in check(["F-001", "F-003"]))


# --- 独立レビュー第4回 F-09: 修正ループで、採用した未解決の FINDING が消えない（本格レビュー）


def adopted_then(second, pre_second=None):
    """1回目: 申し送り1件を採用して IN_PROGRESS。2回目: 事前レビューは解消とし、Reviewer は second。"""
    return dict(
        worker=edit_spec(),
        pre=steps(draft(states=[HUMAN]), pre_second or draft(states=[("対応済み", "人間判断")])),
        reviewer=steps(review("IN_PROGRESS", carry_with=carry(adopt={"P-001": "未対応"})), second),
    )


def moved_out_of_the_formal_section(root, info):
    text = carry(resolve=False)(root, info)
    return text.replace("## FINDING", "## 修正の確認")


@pytest.mark.parametrize("second, expected", [
    pytest.param(review("PASS", carry_with=lambda root, info: ""), "記載が必要な指摘: P-001",
                 id="section_dropped"),
    pytest.param(review("PASS", carry_with=carry(forget=True, extra=["P-002"])), "P-001: 記載がありません",
                 id="entry_dropped"),
    pytest.param(review("PASS", carry_with=carry(forget=True, extra=["P-001"])),
                 "P-001: 前の回に採用した指摘です", id="adoption_withdrawn"),
    pytest.param(review("PASS", carry_with=carry(forget=True, extra=["P-001"], **{"採否": "採用（F-901）"})),
                 "F-901 が、Gate記録の FINDING にありません", id="formal_finding_dropped"),
    pytest.param(review("PASS", carry_with=carry(resolve=False)), "未解決（未対応）のまま、PASS",
                 id="still_open_but_pass"),
    pytest.param(review("PASS", carry_with=moved_out_of_the_formal_section),
                 "F-901 が、Gate記録の FINDING にありません", id="finding_moved_out_of_the_section"),
    pytest.param(review("IN_PROGRESS", carry_with=carry(forget=True)), "記載が必要な指摘: P-001",
                 id="dropped_while_in_progress"),
])
def test_f09_adopted_finding_cannot_disappear_when_nothing_new_is_carried(sandbox, monkeypatch,
                                                                         second, expected):
    """今回の新しい申し送りが 0 件でも、前の回に採用した指摘と FINDING を、記録から消させない。"""
    root, config, ctx = sandbox
    ai = install(monkeypatch, **adopted_then(second))

    assert run(root, config, ctx, once=True) == 0
    assert latest_front(root, ctx)["verdict"] == "IN_PROGRESS"

    assert run(root, config, ctx, once=True) == 1
    assert ai.of("reviewer")[1]["pre_findings"] == "0"

    front = latest_front(root, ctx)
    assert (front["verdict"], front["recorded_by"], front["blocked_reason"]) == (
        "BLOCKED", "runner", "state_error")
    text = latest_text(root, ctx)
    assert "V11" in text and expected in text


def test_f09_adopted_finding_is_kept_and_resolved_before_pass(sandbox, monkeypatch):
    """前の回の記載を残し、採用した FINDING を解決済みにした記録は、新しい申し送りが 0 件でも受理する。"""
    root, config, ctx = sandbox
    ai = install(monkeypatch, **adopted_then(review("PASS")))

    assert run(root, config, ctx, once=True) == 0
    assert run(root, config, ctx, once=True) == 0

    second = ai.of("reviewer")[1]
    assert (second["pre_findings"], second["pre_findings_record"], second["pre_findings_kept"]) == (
        "0", "", "P-001")
    assert latest_front(root, ctx)["verdict"] == "PASS"

    text = latest_text(root, ctx)
    assert "採用（F-901）" in text and "| 状態 | 対応済み |" in text


def test_f09_adopted_finding_may_stay_open_while_the_loop_continues(sandbox, monkeypatch):
    root, config, ctx = sandbox
    install(monkeypatch, **adopted_then(review("IN_PROGRESS", carry_with=carry(resolve=False))))

    assert run(root, config, ctx, once=True) == 0
    assert run(root, config, ctx, once=True) == 0
    assert latest_front(root, ctx)["verdict"] == "IN_PROGRESS"


def test_f09_adoption_is_kept_when_the_same_finding_is_carried_again(sandbox, monkeypatch):
    """同じ指摘が次の回にも申し送られた場合も、前の回の採用を取り消せない。"""
    root, config, ctx = sandbox
    second = review("PASS", carry_with=carry(forget=True))
    install(monkeypatch, **adopted_then(second, pre_second=draft(states=[HUMAN])))

    assert run(root, config, ctx, once=True) == 0
    assert run(root, config, ctx, once=True) == 1
    assert "P-001: 前の回に採用した指摘です" in latest_text(root, ctx)


def test_f09_prior_adoptions_are_read_from_the_accepted_record_only():
    """前の回の採用として扱うのは、受理済みの Gate記録の節に、決められた形で書かれたものだけ。"""
    text = RESOLVED + SECTION + p_entry("P-001", "採用（F-001）") + p_entry("P-002") + p_entry("P-009", "採用（F-001）")

    assert rt.prior_decisions(text, ["P-001", "P-002"]) == {"P-001": ["F-001"], "P-002": []}
    assert rt.prior_decisions("", ["P-001"]) == {}


# --- 受理できなかった下書き: 人間に削除させない。従来の再開操作だけで再開できる


def test_rejected_draft_needs_no_cleanup_by_the_human(sandbox, monkeypatch):
    root, config, ctx = sandbox
    install(monkeypatch, pre=draft(front={"findings_total": "1"}))

    assert run(root, config, ctx, once=True) == 1
    text = latest_text(root, ctx)
    assert "削除して" not in text and "削除は不要" in text

    # 受理しなかった下書きを残したまま、従来の操作で再開できる
    left = drafts(root, ctx)
    ai = install(monkeypatch)
    assert run(root, config, ctx, review_current="CP1") == 0
    assert ai.roles() == ["pre", "reviewer"]
    assert drafts(root, ctx) == left


def test_documents_describe_how_findings_are_kept_within_an_attempt():
    pre_prompt = (REPO_ROOT / rt.PRE_PROMPT).read_text(encoding="utf-8")
    reviewer = (REPO_ROOT / fr.REVIEWER_PROMPT).read_text(encoding="utf-8")
    rule = (REPO_ROOT / fr.CONFIG_DOC).read_text(encoding="utf-8")

    assert "前回の未対応の指摘" in pre_prompt and "前回の未対応の指摘" in rule
    assert "pre_findings_kept" in reviewer and "pre_findings_kept" in rule
