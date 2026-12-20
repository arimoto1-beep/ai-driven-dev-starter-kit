#!/usr/bin/env python3
"""多段階レビュー（機械チェック・事前レビュー）の部品。

本格レビュー（prompts/review_stage.md と Gate記録）の手前に置く2つの段階を扱う。

    mech  機械チェック（Python。AI を使わない）
    pre   事前レビュー（低コストAI。prompts/prereview_stage.md）
    full  本格レビュー（既存の Reviewer。このモジュールでは扱わない）

正本は docs/rules/project/70_feature_loop.md「多段階レビュー」。
設定（review_tiers_<stage>）が無い stage では、このモジュールは何もしない（従来方式）。

- 段階記録と実行ログは runner が書く。AI は保護対象外の下書きにだけ書く
- 多段階にするのはレビューで、Gate ではない。前段は Gate の内部の処理であり、
  人間が読む・記入するのは、従来どおり gates/ 直下の最新の Gate記録だけ
- 事前レビューは合否を判定しない。未対応のまま残った指摘は、止めずに、未検証の情報として
  本格レビューへ申し送る。正式な判定（verdict）を出すのは本格レビューだけ
- 前段で停止するのは、客観的に続行できない場合だけ（機械チェックの不合格・判定不能、
  変更範囲の違反、下書きを受理できない、AI の異常終了）。停止の理由は既存の blocked_reason を使う
- 段階記録は、承認や Gate 通過の根拠ではない

標準ライブラリのみを使用する。
"""
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path

import feature_runner as fr

TIERS = ("mech", "pre", "full")
TIER_SCHEMA = "review_tier/v1"
TIERS_DIR = "tiers"
DRAFT_DIR = "draft"
RUN_LOG_NAME = "runs.jsonl"

PRE_PROMPT = "prompts/prereview_stage.md"
DRAFT_TEMPLATE = "docs/templates/review_tier_draft_template.md"
SPEC_TEMPLATE = "docs/templates/20_spec_template.md"

# 事前レビューの段階記録の result。事前レビューAIは合否を書かない。runner が指摘から導く。
#   PASS      未対応の指摘も、未確認の観点もない
#   FINDINGS  この stage の中で Worker が直せる未対応の指摘がある
#   CARRIED   未対応の指摘（上流の成果物・人間判断に関わるもの）または未確認の観点が残っている。
#             止めずに、未対応の指摘を本格レビューへ申し送る
# どれも Gate の判定ではない。正式な判定（verdict）は本格レビューだけが出す
PRE_RESULTS = ("PASS", "FINDINGS", "CARRIED")
DEFAULT_PRE_CLASS = "cheap"
DEFAULT_MAX_PRE_ROUNDS = 2
CLASS_RANK = {"cheap": 1, "standard": 2, "strong": 3}

REQ_PATTERN = r"REQ-\d+"
MARKER_RE = re.compile(r"\b(TODO|FIXME|XXX|HACK)\b")
SKIP_RE = re.compile(r"pytest\.mark\.(skip|skipif|xfail)|pytest\.(skip|xfail)\(")

PYTEST_NOTE = (
    "feature 単体の試験の実測です。結合試験・システム全体の品質を保証するものではありません。"
)

# 下書きの本文から、指摘の状態と対応先を機械的に読む
DRAFT_SCHEMA = "review_tier_draft/v2"
DRAFT_FINDING_RE = re.compile(r"^###\s+(F-\d+)\b.*$", re.MULTILINE)
DRAFT_STATE_RE = re.compile(r"^\|\s*状態\s*\|\s*([^|]*?)\s*\|\s*$", re.MULTILINE)
DRAFT_DEST_RE = re.compile(r"^\|\s*対応先\s*\|\s*([^|]*?)\s*\|\s*$", re.MULTILINE)
# 指摘の状態として受理する値。これ以外（空欄を含む）の下書きは受理しない
DRAFT_STATES = ("未対応", "対応済み", "取り下げ")
DRAFT_OPEN_STATE = "未対応"
# 指摘の対応先。既存の戻り先の規則（70_feature_loop.md「return_to」）と同じ基準で書く。
#   stage内    この stage で Worker が変更してよいファイルだけで直せる
#   <上流の stage 名>  通過済みの成果物を変える必要がある（本格レビューが RETURN を判断する）
#   人間判断   業務上どちらが正しいか、AI には決められない（本格レビューが BLOCKED を判断する）
DEST_STAGE = "stage内"
DEST_HUMAN = "人間判断"
CHECKED_HEADING = "確認した観点"
UNCHECKED_HEADING = "未確認の観点"
FINDINGS_HEADING = "指摘"
DRAFT_HEADINGS = (CHECKED_HEADING, UNCHECKED_HEADING, FINDINGS_HEADING)
DRAFT_PLACEHOLDER = "未定"
# 「確認した観点」の結果として受け付けない値（確認していないことを表す語）。
# 確認していない観点は「未確認の観点」へ書く。確認した結果の語そのものは固定しない
UNCHECKED_RESULT_PREFIXES = ("未確認", "未実施", "未着手", "確認できず", "確認できない", "確認できません",
                             "確認できなかった", "確認不可", "確認していない", "確認していません")
UNCHECKED_RESULT_WORDS = ("不明", "保留")

# Gate記録の「事前レビューからの申し送り」（本格レビューの Reviewer が採否を書く。runner が形式を確認する）
CARRY_HEADING = "事前レビューからの申し送り"
CARRY_SUMMARY = "指摘の要約"
CARRY_DECISION = "採否"
CARRY_REASON = "根拠"
CARRY_FIELDS = (CARRY_SUMMARY, CARRY_DECISION, CARRY_REASON)
CARRY_ADOPT = "採用"
CARRY_REJECT = "不採用"
CARRY_BLANKS = ("未定", "未確認", "未記入", "未実施", "未判定", "該当なし", "なし", "同上", "TBD", "TODO")
# Gate記録の FINDING の状態のうち、解決していないもの（採用した指摘がこの状態のまま PASS にさせない）
GATE_STATES = ("未対応", "対応済み", "今回スコープ外", "BLOCKED")
GATE_OPEN_STATES = ("未対応", "BLOCKED")
# Gate記録の正式な FINDING を書く節。採用先は、この節の中にあるものだけを数える
FORMAL_HEADING = "FINDING"
# 採否の書き方は固定。ほかの語を足した採否を、採用・不採用のどちらかに読み替えない
CARRY_ADOPT_RE = re.compile(r"採用[（(]\s*(F-\d+(?:\s*[、,，]\s*F-\d+)*)\s*[）)]")
# 事前レビュー記録の front matter。未対応の指摘（下書きの ID）と、申し送りの ID の対応
CARRY_IDS_KEY = "carry_ids"


# ---------------------------------------------------------------- 設定


def tiers_for(config: dict[str, str], stage: str) -> list[str]:
    """その stage で使う段階。空リストは従来方式（本格レビューだけ）。

    未設定、または `full` だけの場合は従来方式として扱う。
    """
    value = config.get(f"review_tiers_{stage.lower()}", "")
    tiers = fr.split_list(value)

    if not tiers or tiers == ["full"]:
        return []

    unknown = [tier for tier in tiers if tier not in TIERS]

    if unknown:
        raise SystemExit(
            f"review_tiers_{stage.lower()} の値が不正です: {', '.join(unknown)}"
            f"（{' / '.join(TIERS)} のいずれか）"
        )

    if "full" not in tiers:
        raise SystemExit(
            f"review_tiers_{stage.lower()} には full が必要です。本格レビューは省略できません。"
        )

    if len(set(tiers)) != len(tiers):
        raise SystemExit(f"review_tiers_{stage.lower()} に同じ段階が重複しています: {value}")

    if profile_of(config, stage) is None:
        raise SystemExit(
            f"review_tiers_{stage.lower()} は使えません。多段階レビューの対象は、"
            "仕様 stage と最後の stage（既定では CP1 と CP3）だけです。"
        )

    return [tier for tier in TIERS if tier in tiers]


def profile_of(config: dict[str, str], stage: str) -> str | None:
    """機械チェックの種類。仕様 stage は spec、最後の stage は impl。それ以外は対象外。"""
    stages = fr.split_list(config.get("stages", ""))

    if stage == fr.spec_stage(config):
        return "spec"

    if stages and stage == stages[-1]:
        return "impl"

    return None


def pre_class(config: dict[str, str], stage: str) -> str:
    value = config.get(f"review_pre_class_{stage.lower()}", "") or DEFAULT_PRE_CLASS

    if value not in CLASS_RANK:
        raise SystemExit(
            f"review_pre_class_{stage.lower()} の値が不正です: {value!r}"
            f"（{' / '.join(CLASS_RANK)} のいずれか）"
        )

    return value


def max_pre_rounds(config: dict[str, str]) -> int:
    try:
        return int(config.get("max_pre_rounds", "") or DEFAULT_MAX_PRE_ROUNDS)
    except ValueError:
        raise SystemExit(f"max_pre_rounds の値が不正です: {config.get('max_pre_rounds')!r}") from None


def apply_full_class(config: dict[str, str], stage: str, setup: dict, manual_class: str) -> None:
    """`review_full_class_<stage>` を本格レビューのモデルクラスへ反映する。

    - 現行の自動選択より低いクラスは設定エラー（本格レビューの水準を下げない）
    - `--model-class` が、設定したクラスより低い場合もエラー
    - 未設定なら何もしない（従来どおり）
    """
    key = f"review_full_class_{stage.lower()}"
    wanted = config.get(key, "")

    if not wanted:
        return

    if wanted not in CLASS_RANK:
        raise SystemExit(f"{key} の値が不正です: {wanted!r}（{' / '.join(CLASS_RANK)} のいずれか）")

    auto = fr.level_class(
        setup["reviewer_base"] + fr.DIFFICULTY_OFFSETS[setup["feature_difficulty"]]
    )

    if CLASS_RANK[wanted] < CLASS_RANK[auto]:
        raise SystemExit(
            f"{key} = {wanted} は、現行の自動選択（{auto}）より低いため使えません。\n"
            "本格レビューのモデルクラスは、自動選択と同じか、それより高いクラスだけを指定できます。"
        )

    if manual_class:
        if CLASS_RANK[manual_class] < CLASS_RANK[wanted]:
            raise SystemExit(
                f"--model-class {manual_class} は、{key} = {wanted} より低いため使えません。\n"
                f"本格レビューのクラスを下げる場合は、設定（{key}）を変更してください。"
            )
        return

    setup["reviewer_class"] = wanted
    setup["model_selection"] = "auto" if wanted == auto else "config"


def run_log_enabled(config: dict[str, str], stage: str) -> bool:
    """実行ログを書くか。多段階の stage では必ず書く（上限の判定に使うため）。"""
    return fr.run_log_on(config) or bool(tiers_for(config, stage))


# ---------------------------------------------------------------- パスと書き込み


def tiers_dir(root: Path, ctx: dict[str, str]) -> Path:
    return fr.gates_dir(root, ctx["feature_dir"]) / TIERS_DIR


def run_log_path(root: Path, ctx: dict[str, str]) -> Path:
    return tiers_dir(root, ctx) / RUN_LOG_NAME


def write_protected(root: Path, lock, path: Path, text: str, stage: str) -> None:
    """runner が保護対象へ書く。ロックへ登録してから書く（Gate記録と同じ扱い）。"""
    if lock is not None:
        lock.write_record(path, text, stage)
        return

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def tier_records(root: Path, ctx: dict[str, str], attempt: int | None = None) -> list[Path]:
    """受理済みの段階記録（名前順）。attempt を指定すると、その試行のものだけ。"""
    base = tiers_dir(root, ctx)

    if not base.is_dir():
        return []

    paths = sorted(p for p in base.glob("*.md") if p.is_file() and not fr.is_link(p))

    if attempt is None:
        return paths

    return [p for p in paths if p.name.startswith(f"{attempt:04d}_")]


def next_tier_path(root: Path, ctx: dict[str, str], attempt: int, stage: str, tier: str,
                   draft: bool = False) -> Path:
    """`<試行の連番4桁>_<順番2桁>_<stage>_<段階>.md`。既存のファイルを上書きしない。"""
    base = tiers_dir(root, ctx)
    number = len(tier_records(root, ctx, attempt)) + 1

    while True:
        name = f"{attempt:04d}_{number:02d}_{stage.lower()}_{tier}.md"
        if not (base / name).exists() and not (base / DRAFT_DIR / name).exists():
            return (base / DRAFT_DIR / name) if draft else (base / name)
        number += 1


def front_text(front: dict, body: str) -> str:
    lines = ["---"]
    lines.extend(f"{key}: {value}" for key, value in front.items())
    lines += ["---", "", body.rstrip("\n"), ""]
    return "\n".join(lines)


def split_front(text: str) -> tuple[dict[str, str], str]:
    """front matter と本文に分ける。front matter がなければ空の辞書。"""
    text = text.lstrip("﻿")
    match = re.match(r"^---\s*\n(.*?)\n---\s*(\n|$)", text, flags=re.DOTALL)

    if not match:
        return {}, text

    return fr.parse_flat(match.group(1), ":"), text[match.end():]


# ---------------------------------------------------------------- 実行ログ


class RunLog:
    """AI の起動と機械チェックの実行ログ（1行1件の JSON）。

    - 起動の前に「開始」を書き、終了後に同じ行を更新する。
      途中で強制終了されても開始の行が残り、回数に数えられる（安全側）
    - 上限の判定はこのログから数える。プロセスを再起動しても回数が続く
    - 書かない設定のときは、何も書かず、回数は常に 0
    """

    def __init__(self, root: Path, ctx: dict[str, str], lock, stage: str, attempt: int,
                 enabled: bool, session_ids: bool):
        self.root, self.ctx, self.lock = root, ctx, lock
        self.stage, self.attempt = stage, attempt
        self.enabled, self.session_ids = enabled, session_ids

    @property
    def path(self) -> Path:
        return run_log_path(self.root, self.ctx)

    def lines(self) -> list[str]:
        if not self.path.is_file():
            return []
        return [line for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def entries(self) -> list[dict]:
        return read_runs(self.root, self.ctx)

    def count(self, **match) -> int:
        """この試行（attempt）の中で、条件に合う行の数。開始だけの行も数える。"""
        if not self.enabled:
            return 0
        return count_runs(self.entries(), stage=self.stage, attempt=self.attempt, **match)

    def full_round(self) -> int:
        """この試行で、これまでに開始した本格レビューの回数。"""
        return self.count(purpose="full_review")

    def start(self, role: str, purpose: str, model_class: str = "", model: str = "",
              **extra) -> dict:
        entry = {
            "n": len(self.lines()) + 1,
            "feature": f"{self.ctx['app']}/{self.ctx['feature']}",
            "stage": self.stage,
            "attempt": self.attempt,
            "full_round": self.full_round(),
            "role": role,
            "purpose": purpose,
            "model_class": model_class,
            "model_configured": model,
            # セッションID は、起動コマンドに {session_id} があるときだけ意味を持つ
            "session_id": str(uuid.uuid4()) if (role != "runner" and self.session_ids) else "",
            "started_at": fr.now().isoformat(timespec="seconds"),
            "status": "started",
        }
        entry.update(extra)
        entry["_clock"] = time.monotonic()

        if self.enabled:
            self._write(self.lines() + [self._dump(entry)])

        return entry

    def finish_after_ai(self, entry: dict, result: dict, own=(), **fields) -> bool:
        """AI の実行後に行を更新する。更新しなかった場合は False。

        中断された場合、ロックを失った場合、AI が保護対象を変更した場合は書かない。
        書くと、AI が変更した実行ログを runner の記録として上書きしてしまうため。
        その行は「開始」のまま残り、回数には数えられる。
        """
        if result.get("interrupted") or result.get("lock_lost"):
            return False
        if result.get("lock_tampered"):
            return False
        # ``own`` は、その AI が書いてよい保護対象（Reviewer の Gate記録）
        if [name for name in result.get("protected", []) if name not in own]:
            return False

        self.finish(entry, exit_code=result.get("code"), **fields)
        return True

    def finish(self, entry: dict, **fields) -> None:
        entry.update(fields)
        entry.setdefault("finished_at", fr.now().isoformat(timespec="seconds"))
        entry.setdefault("duration_s", round(time.monotonic() - entry["_clock"], 1))

        if entry.get("status") == "started":
            entry["status"] = "finished"

        if not self.enabled:
            return

        lines = self.lines()
        index = entry["n"] - 1

        if 0 <= index < len(lines):
            lines[index] = self._dump(entry)
        else:
            lines.append(self._dump(entry))

        self._write(lines)

    @staticmethod
    def _dump(entry: dict) -> str:
        public = {key: value for key, value in entry.items() if not key.startswith("_")}
        return json.dumps(public, ensure_ascii=False, sort_keys=True)

    def _write(self, lines: list[str]) -> None:
        write_protected(self.root, self.lock, self.path, "\n".join(lines) + "\n", self.stage)


def read_runs(root: Path, ctx: dict[str, str]) -> list[dict]:
    path = run_log_path(root, ctx)

    if not path.is_file():
        return []

    entries = []

    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except ValueError:
            # 読めない行も1件として数える（上限を緩める方向に倒さない）
            value = {"unreadable": True}
        entries.append(value if isinstance(value, dict) else {"unreadable": True})

    return entries


def count_runs(entries: list[dict], **match) -> int:
    return sum(1 for entry in entries if all(entry.get(k) == v for k, v in match.items()))


def full_review_count(root: Path, ctx: dict[str, str], stage: str, attempt: int) -> int:
    """その試行で開始した本格レビューの回数（max_rounds の永続的な判定に使う）。"""
    return count_runs(read_runs(root, ctx), stage=stage, attempt=attempt, purpose="full_review")


def make_run_log(root: Path, config: dict[str, str], ctx: dict[str, str], lock, stage: str,
                 attempt: int) -> RunLog:
    return RunLog(
        root, ctx, lock, stage, attempt,
        enabled=run_log_enabled(config, stage),
        session_ids="{session_id}" in config.get("ai_command", ""),
    )


# ---------------------------------------------------------------- レビュー条件


def _hash_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def target_patterns(config: dict[str, str], ctx: dict[str, str], stage: str) -> list[str]:
    """その stage のレビュー対象（仕様 stage は仕様書、それ以外は stage の成果物）。"""
    if stage == fr.spec_stage(config):
        return fr.expand(config.get("spec_artifact", ""), ctx)[:1]

    return fr.stage_artifacts(config, stage, ctx)


def target_files(root: Path, config: dict[str, str], ctx: dict[str, str], stage: str) -> dict[str, str]:
    """レビュー対象のファイルごとの内容ハッシュ（前回レビュー以降の変更の特定に使う）。"""
    patterns = target_patterns(config, ctx, stage)
    names = {name for name in fr.git_files(root) if fr.is_allowed(name, patterns)}
    names.update(p for p in patterns if not p.endswith("/") and (root / p).is_file())

    return {name: fr.file_hash(root / name) for name in sorted(names) if (root / name).is_file()}


def review_context(root: Path, config: dict[str, str], ctx: dict[str, str], stage: str) -> dict[str, str]:
    """事前レビューの結果を再利用してよいかを決める「レビュー条件」。

    対象・上流資料・レビュー基準・実行条件を別々のハッシュで持ち、まとめた値を context とする。
    どれか1つでも変われば、以前の結果は使わない。
    """
    stages = fr.split_list(config.get("stages", ""))
    spec_patterns = fr.expand(config.get("spec_artifact", ""), ctx)[:1]

    inputs = [f"docs/{ctx['app']}/10_overview.md", f"docs/{ctx['app']}/common_design/"]

    if stage != fr.spec_stage(config):
        inputs += spec_patterns

    for upstream in stages[: stages.index(stage)] if stage in stages else []:
        inputs += fr.stage_artifacts(config, upstream, ctx)

    criteria = ["docs/rules/", PRE_PROMPT, fr.REVIEWER_PROMPT, DRAFT_TEMPLATE,
                fr.GATE_TEMPLATE, SPEC_TEMPLATE, "tools/review_tiers.py"]

    cls = pre_class(config, stage)
    conditions = "\n".join([
        f"stage={stage}",
        f"tiers={','.join(tiers_for(config, stage))}",
        f"pre_class={cls}",
        f"pre_model={fr.actual_model(config, cls)}",
    ])

    parts = {
        "ctx_target": fr.hash_paths(root, target_patterns(config, ctx, stage)),
        "ctx_inputs": fr.hash_paths(root, inputs),
        "ctx_criteria": fr.hash_paths(root, criteria),
        "ctx_conditions": _hash_text(conditions),
    }
    parts["context_hash"] = _hash_text("\n".join(f"{k}={v}" for k, v in sorted(parts.items())))

    return parts


def review_delta_line(root: Path, ctx: dict[str, str], stage: str, targets: dict[str, str]) -> str:
    """前回の本格レビュー以降に変更されたレビュー対象（Reviewer へ渡す事実。判断は含まない）。"""
    previous = [
        entry for entry in read_runs(root, ctx)
        if entry.get("stage") == stage and entry.get("purpose") == "full_review"
        and isinstance(entry.get("targets"), dict)
    ]

    if not previous:
        return "changed_since_last_review: 前回の本格レビューの記録なし"

    old = previous[-1]["targets"]
    changed = sorted(name for name in set(old) | set(targets) if old.get(name) != targets.get(name))

    return "changed_since_last_review: " + (", ".join(changed) if changed else "変更なし")


def reusable_pre(root: Path, ctx: dict[str, str], stage: str, context: dict[str, str]) -> Path | None:
    """同じレビュー条件で、指摘も未確認の観点もなかった（PASS）、受理済みの事前レビュー記録。なければ None。

    再利用するのは PASS だけ。FINDINGS・CARRIED・機械チェック・本格レビューは再利用しない。
    """
    for path in reversed(tier_records(root, ctx)):
        front, _ = split_front(path.read_text(encoding="utf-8"))

        if front.get("schema") != TIER_SCHEMA or front.get("recorded_by") != "runner":
            continue
        if front.get("tier") != "pre" or front.get("gate") != stage:
            continue
        if front.get("result") != "PASS":
            continue
        if front.get("context_hash") and front.get("context_hash") == context["context_hash"]:
            return path

    return None


# ---------------------------------------------------------------- 機械チェック


def headings_of(text: str) -> list[str]:
    """`## 見出し`（HTML コメントとコードブロックの中を除く）。"""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    found, fenced = [], False

    for line in text.splitlines():
        if line.strip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced and line.startswith("## "):
            found.append(line[3:].strip())

    return found


def check_spec(root: Path, config: dict[str, str], ctx: dict[str, str]) -> dict:
    """仕様 stage の機械チェック。既存ルールに根拠がある、客観的に判定できる項目だけを合否に使う。"""
    checks, facts = [], {}
    patterns = fr.expand(config.get("spec_artifact", ""), ctx)
    spec = root / patterns[0] if patterns else None
    spec_rel = patterns[0] if patterns else "(spec_artifact 未設定)"

    exists = spec is not None and spec.is_file() and bool(spec.read_text(encoding="utf-8").strip())
    checks.append({
        "id": "M-01", "name": "仕様書が存在し、空でない",
        "basis": "prompts/review_stage.md（CP1：仕様書が存在しない場合は停止する）",
        "status": "pass" if exists else "fail",
        "detail": spec_rel if exists else f"{spec_rel} がない、または空です",
    })

    if not exists:
        return {"checks": checks, "facts": facts}

    text = spec.read_text(encoding="utf-8")
    ids = sorted(set(re.findall(REQ_PATTERN, text)))
    checks.append({
        "id": "M-02", "name": "必須要件に REQ-001 形式の ID が1件以上ある",
        "basis": "prompts/review_stage.md（CP1 の観点「ID」）",
        "status": "pass" if ids else "fail",
        "detail": f"{len(ids)} 件" if ids else f"{spec_rel} に REQ-001 形式の ID がありません",
    })
    facts["req_ids"] = len(ids)

    template = root / SPEC_TEMPLATE

    if template.is_file():
        wanted = headings_of(template.read_text(encoding="utf-8"))
        have = set(headings_of(text))
        missing = [heading for heading in wanted if heading not in have]
        checks.append({
            "id": "M-03", "name": "テンプレートの標準見出しがすべて残っている",
            "basis": "docs/rules/project/15_document_templates.md（正本は標準構成の見出しをすべて維持する）",
            "status": "fail" if missing else "pass",
            "detail": ("欠けている見出し: " + "、".join(missing)) if missing else f"{len(wanted)} 件すべてあり",
        })
    else:
        checks.append({
            "id": "M-03", "name": "テンプレートの標準見出しがすべて残っている",
            "basis": "docs/rules/project/15_document_templates.md",
            "status": "skip", "detail": "仕様書テンプレートが見つからないため、確認していません",
        })

    facts["markers"] = len(MARKER_RE.findall(text))

    return {"checks": checks, "facts": facts}


def run_feature_tests(root: Path, test_files: list[str]) -> dict:
    """feature 単体の試験を実測する。実測と判定は tools/cp3_review_html.py の関数を使う。"""
    import cp3_review_html as html_tool

    # 起動した pytest の pid をロックへ残す（runner が強制終了された後の生存確認に使う）
    tests = html_tool.run_tests(root, test_files, on_start=fr.note_ai_started)
    tests["problem"] = html_tool.run_problem(tests)

    return tests


def pytest_status(tests: dict) -> str:
    """実測の状態。passed / failed / not_run / indeterminate。

    passed 以外を成功として扱わない。failed は「試験が失敗した」と確認できた場合だけ。
    実行できなかった・結果を読めなかった場合は、失敗とも成功とも決めない。
    """
    counts = pytest_counts(tests)

    if tests.get("returncode") is None:
        return "not_run"

    if tests.get("error"):
        return "indeterminate"

    if tests["returncode"] == 0:
        return "passed" if tests.get("cases") and not tests.get("problem") else "indeterminate"

    if tests["returncode"] == 1 and (counts["failed"] or counts["error"]):
        return "failed"

    return "indeterminate"


def pytest_counts(tests: dict) -> dict[str, int]:
    counts = {"passed": 0, "failed": 0, "error": 0, "skipped": 0}

    for case in tests.get("cases", []):
        counts[case["outcome"]] = counts.get(case["outcome"], 0) + 1

    return counts


def check_impl(root: Path, config: dict[str, str], ctx: dict[str, str], stage: str) -> dict:
    """最後の stage（実装・テスト）の機械チェック。"""
    checks, facts = [], {}
    patterns = fr.stage_artifacts(config, stage, ctx)
    wanted = [p for p in patterns if not p.endswith("/")]
    missing = [p for p in wanted if not (root / p).is_file()]

    checks.append({
        "id": "M-01", "name": "レビュー対象の実装・テストファイルが存在する",
        "basis": f"docs/rules/project/70_feature_loop.md（stage_{stage.lower()}_artifacts）",
        "status": "fail" if missing else "pass",
        "detail": ("存在しないファイル: " + "、".join(missing)) if missing else "、".join(wanted) or "（個別ファイルの指定なし）",
    })

    files = sorted(target_files(root, config, ctx, stage))
    test_files = [f for f in files if f.split("/")[0] == "tests" or Path(f).name.startswith("test_")]

    tests = run_feature_tests(root, test_files)
    status = pytest_status(tests)
    counts = pytest_counts(tests)
    detail = (
        f"状態 {status}／対象 {'、'.join(test_files) or 'なし'}／終了コード "
        f"{tests.get('returncode') if tests.get('returncode') is not None else '未実施'}／"
        f"成功 {counts['passed']}・失敗 {counts['failed']}・エラー {counts['error']}・スキップ {counts['skipped']}"
    )

    if tests.get("problem"):
        detail += "／" + tests["problem"].splitlines()[0]

    checks.append({
        "id": "M-02", "name": "feature 単体の試験（pytest）が成功する",
        "basis": "docs/rules/project/40_testing_rules.md（検証コマンド）、prompts/review_stage.md（CP3 の観点「テスト実行」）",
        "status": {"passed": "pass", "failed": "fail"}.get(status, "indeterminate"),
        "detail": detail,
    })

    texts = [(root / name).read_text(encoding="utf-8", errors="replace") for name in files]
    facts["markers"] = sum(len(MARKER_RE.findall(text)) for text in texts)
    facts["skip_marks"] = sum(len(SKIP_RE.findall(text)) for text in texts)

    return {
        "checks": checks, "facts": facts,
        "pytest": {
            "status": status, "scope": ", ".join(test_files), "command": tests.get("command", ""),
            "exit_code": tests.get("returncode"), "counts": counts,
            "versions": tests.get("versions", ""),
            "failures": [c for c in tests.get("cases", []) if c["outcome"] in ("failed", "error")],
            "problem": tests.get("problem", ""),
        },
    }


def mech_check(root: Path, config: dict[str, str], ctx: dict[str, str], stage: str) -> dict:
    """機械チェックを全項目実行する（途中で打ち切らない）。

    result: PASS（合否項目がすべて通過）/ FAIL（修正が必要）/ INDETERMINATE（判定できない）
    """
    profile = profile_of(config, stage)
    report = check_spec(root, config, ctx) if profile == "spec" else check_impl(root, config, ctx, stage)
    statuses = [check["status"] for check in report["checks"]]

    if "indeterminate" in statuses:
        report["result"] = "INDETERMINATE"
    elif "fail" in statuses:
        report["result"] = "FAIL"
    else:
        report["result"] = "PASS"

    return report


def mech_body(stage: str, report: dict) -> str:
    """機械チェックの段階記録の本文。不合格の項目は、Worker が読める指摘の形で書く。"""
    label = {"pass": "合格", "fail": "不合格", "skip": "未確認", "indeterminate": "判定不能"}
    lines = [
        f"# 段階記録（機械チェック） — {stage}",
        "",
        "**この記録は runner が作成しました。** AI の判断を含みません。",
        "既存のルールに根拠があり、客観的に判定できる項目だけを合否に使っています。",
        "",
        "## 結果",
        "",
        "| ID | 項目 | 結果 | 内容 | 根拠 |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {c['id']} | {c['name']} | {label[c['status']]} | {c['detail']} | {c['basis']} |"
        for c in report["checks"]
    ]

    failed = [c for c in report["checks"] if c["status"] == "fail"]

    if failed:
        lines += ["", "## 指摘", ""]
        for c in failed:
            lines += [
                f"### {c['id']}", "",
                "| 項目 | 内容 |", "|---|---|",
                "| 種別 | 機械チェック |",
                f"| 対象 | {c['name']} |",
                f"| 根拠 | {c['basis']} |",
                f"| 内容 | {c['detail']} |",
                "| 状態 | 未対応 |", "",
            ]

    pytest_info = report.get("pytest")

    if pytest_info:
        lines += [
            "", "## pytest の実測", "",
            f"**{PYTEST_NOTE}**", "",
            f"- 状態: {pytest_info['status']}（passed / failed / not_run / indeterminate）",
            f"- 対象範囲: {pytest_info['scope'] or 'なし'}",
            f"- コマンド: `{pytest_info['command'] or '未実施'}`",
            f"- 終了コード: {pytest_info['exit_code'] if pytest_info['exit_code'] is not None else '未実施'}",
            f"- 件数: {format_counts(pytest_info['counts'])}",
            f"- 環境: {pytest_info['versions'] or '不明'}",
        ]
        if pytest_info["problem"]:
            lines.append(f"- 成功として扱えない理由: {pytest_info['problem'].splitlines()[0]}")
        for case in pytest_info["failures"]:
            lines.append(f"- 失敗: `{case['classname']}::{case['name']}` {case['detail']}")

    lines += ["", "## 参考情報（合否には使いません）", ""]
    names = {"req_ids": "REQ-ID の数", "markers": "TODO / FIXME などの記載",
             "skip_marks": "skip / xfail の指定"}
    lines += [f"- {names.get(key, key)}: {value}" for key, value in report["facts"].items()] or ["- なし"]

    return "\n".join(lines)


def format_counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{key}={counts.get(key, 0)}" for key in ("passed", "failed", "error", "skipped"))


def mech_instruction_lines(report: dict | None) -> list[str]:
    """機械チェックの実測結果を、AI への指示文に渡す行（事実だけ。判断は含まない）。"""
    if not report:
        return []

    lines = [f"mech_result: {report['result']}"]
    pytest_info = report.get("pytest")

    if pytest_info:
        code = pytest_info["exit_code"]
        lines += [
            f"mech_pytest_status: {pytest_info['status']}",
            f"mech_pytest_scope: {pytest_info['scope'] or 'なし'}",
            f"mech_pytest_exit_code: {code if code is not None else '未実施'}",
            f"mech_pytest_counts: {format_counts(pytest_info['counts'])}",
            f"mech_pytest_note: {PYTEST_NOTE}",
        ]

    return lines


# ---------------------------------------------------------------- 事前レビューの下書き


def to_count(value: str) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None

    return number if number >= 0 else None


def draft_sections(body: str, heading: str) -> list[str]:
    """下書きの `## <heading>` の節の本文（次の `#` または `##` の見出しまで）。同名の節をすべて返す。

    指摘（`### F-...`）は「指摘」の節の中に置くため、`###` では節を区切らない。
    """
    found = []

    for match in re.finditer(rf"^##[ \t]*{re.escape(heading)}[ \t]*$", body, flags=re.MULTILINE):
        rest = body[match.end():]
        end = re.search(r"^#{1,2}[ \t]", rest, flags=re.MULTILINE)
        found.append(rest[: end.start()] if end else rest)

    return found


def draft_section(body: str, heading: str) -> str:
    found = draft_sections(body, heading)
    return found[0] if found else ""


def unchecked_items(body: str) -> tuple[int, int]:
    """「未確認の観点」の節の箇条書き。戻り値: (観点の数, 箇条書きの行数)。「なし」は観点に数えない。"""
    section = draft_section(body, UNCHECKED_HEADING)
    items = re.findall(r"^\s*[-*]\s+(.+?)\s*$", section, flags=re.MULTILINE)
    real = sum(1 for item in items if item.strip("。 　") not in ("なし", "該当なし"))

    return real, len(items)


def checked_viewpoints(body: str) -> tuple[int, list[str]]:
    """「確認した観点」の表を読む。戻り値: (確認済みとして数えられる行の数, 問題の一覧)。

    観点名が書いてあるだけの行を、確認済みとして数えない。客観的に検出できる不備
    （列の不足、空欄、ひな形のまま、結果が未確認、観点の重複、存在しない指摘の参照）は問題とする。
    観点がすべて挙がっているか、結果が妥当かは判定しない（本格レビューと人間の役割）。
    """
    rows = []

    for line in draft_section(body, CHECKED_HEADING).splitlines():
        line = line.strip()

        if not (line.startswith("|") and line.endswith("|") and len(line) > 1):
            continue

        cells = [cell.strip() for cell in line[1:-1].split("|")]

        if all(re.fullmatch(r":?-+:?", cell) for cell in cells):
            continue

        rows.append(cells)

    finding_ids = set(DRAFT_FINDING_RE.findall(body))
    problems, seen, good = [], set(), 0

    # 先頭は見出し行
    for number, cells in enumerate(rows[1:], 1):
        label = f"「{CHECKED_HEADING}」の {number} 行目" + (f"（{cells[0]}）" if cells[0] else "")

        if len(cells) < 3:
            problems.append(f"{label}: 列が足りません（観点・結果・何を見て判断したか の3列を書く）")
            continue

        # 3列目のセルの中に `|` があっても、根拠として読む
        name, result, evidence = cells[0], cells[1], " | ".join(cells[2:]).strip(" |")

        if DRAFT_PLACEHOLDER in (name, result, evidence):
            problems.append(f"{label}: ひな形のまま（「{DRAFT_PLACEHOLDER}」）の欄があります")
            continue

        if not (name and result and evidence):
            problems.append(f"{label}: 空欄があります（観点・結果・何を見て判断したか をすべて書く）")
            continue

        core = re.split(r"[（(]", result, maxsplit=1)[0].strip()

        if (core.startswith(UNCHECKED_RESULT_PREFIXES) or core in UNCHECKED_RESULT_WORDS
                or not core.strip("-－ー—―~〜?？")):
            problems.append(
                f"{label}: 結果が未確認です: {result!r}"
                f"（確認していない観点は「{UNCHECKED_HEADING}」へ書く）")
            continue

        if name in seen:
            problems.append(f"{label}: 観点が重複しています")
            continue
        seen.add(name)

        unknown = sorted({ref for ref in re.findall(r"F-\d+", result) if ref not in finding_ids})

        if unknown:
            problems.append(f"{label}: 結果が、本文にない指摘を参照しています: {'、'.join(unknown)}")
            continue

        good += 1

    return good, problems


def destinations_for(config: dict[str, str], stage: str) -> tuple[str, ...]:
    """その stage の指摘に書ける対応先。上流の stage 名は、設定の stages から決める。"""
    stages = fr.split_list(config.get("stages", ""))
    upstream = stages[: stages.index(stage)] if stage in stages else []

    return (DEST_STAGE, *upstream, DEST_HUMAN)


def draft_findings(body: str, destinations: tuple[str, ...]) -> tuple[list[dict], list[str]]:
    """「指摘」の節を読む。戻り値: ([{"id", "state", "dest", "text"}], 問題の一覧)。

    指摘1件につき、状態の行と対応先の行がちょうど1つずつあり、値が定義済みであることを確認する。
    定義外の値を「未対応ではない」「Worker が直せる」と数えると、未解決の指摘を取りこぼすため。
    """
    problems = []
    section = draft_section(body, FINDINGS_HEADING)
    heads = list(DRAFT_FINDING_RE.finditer(section))

    if len(DRAFT_FINDING_RE.findall(body)) != len(heads):
        problems.append(f"「{FINDINGS_HEADING}」の節の外に指摘（### F-...）があります")

    findings = []
    seen = set()

    for index, head in enumerate(heads):
        name = head.group(1)
        end = heads[index + 1].start() if index + 1 < len(heads) else len(section)
        chunk = section[head.end():end]
        values = {}

        if name in seen:
            problems.append(f"{name}: 指摘の ID が重複しています")
        seen.add(name)

        for label, pattern, allowed in (("状態", DRAFT_STATE_RE, DRAFT_STATES),
                                        ("対応先", DRAFT_DEST_RE, destinations)):
            found = pattern.findall(chunk)

            if not found:
                problems.append(f"{name}: {label}の行がありません（`| {label} | <値> |` の形で1行書く）")
            elif len(found) > 1:
                problems.append(f"{name}: {label}の行が {len(found)} 件あります（1件だけ書く）")
            elif found[0] not in allowed:
                problems.append(f"{name}: {label}が定義外です: {found[0]!r}（{' / '.join(allowed)} のいずれか）")
            else:
                values[label] = found[0]

        if len(values) == 2:
            findings.append({"id": name, "state": values["状態"], "dest": values["対応先"],
                             "text": chunk.strip("\n")})

    return findings, problems


def open_finding_ids(body: str) -> list[str]:
    """受理済みの事前レビュー記録の本文から、未対応の指摘の ID を読む。"""
    section = draft_section(re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL), FINDINGS_HEADING)
    heads = list(DRAFT_FINDING_RE.finditer(section))
    found = []

    for index, head in enumerate(heads):
        end = heads[index + 1].start() if index + 1 < len(heads) else len(section)

        if DRAFT_OPEN_STATE in DRAFT_STATE_RE.findall(section[head.end():end]):
            found.append(head.group(1))

    return found


def validate_draft(path: Path, stage: str, attempt: int, destinations: tuple[str, ...],
                   previous_open: list[str] | tuple[str, ...] = ()) -> tuple[dict, str, list[str]]:
    """事前レビューAIの下書きを検証する。戻り値: (値, 本文, 問題の一覧)。

    ``previous_open`` は、同じ試行の直前の事前レビュー記録で未対応だった指摘の ID。
    下書きに同じ ID で書かれていなければ受理しない（未対応の指摘を、理由なく消させない）。

    問題が1件でもあれば受理しない。機械的に判定できる形式上の不備（schema、必須の節、
    確認した観点の表、指摘の状態と対応先）と、件数と本文の食い違いを、ここで検出する。
    事前レビューAIは合否を書かない。受理した指摘から、runner が結果を導く（values["result"]）。
    """
    if fr.is_link(path) or not path.is_file():
        return {}, "", ["下書きが通常のファイルではありません（シンボリックリンクなど）"]

    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        return {}, "", [f"下書きを読めません: {error}"]

    front, body = split_front(text)

    if not front:
        return {}, body, ["front matter を読めません"]

    problems = []

    # --- front matter の形式
    if front.get("schema") != DRAFT_SCHEMA:
        problems.append(f"schema が不正です: {front.get('schema', '')!r}（期待: {DRAFT_SCHEMA}）")

    if front.get("gate") != stage:
        problems.append(f"gate が起動した stage と一致しません: {front.get('gate', '')!r}（期待: {stage}）")

    if front.get("gate_seq") != str(attempt):
        problems.append(f"gate_seq が一致しません: {front.get('gate_seq', '')!r}（期待: {attempt}）")

    # 合否や Gate の判定を、事前レビューに書かせない（事前レビューだけで通過を成立させない）
    for key in ("result", "verdict", "next_step"):
        if front.get(key, ""):
            problems.append(f"{key} は書きません（事前レビューは合否を判定しません）: {front[key]!r}")

    keys = ("findings_total", "findings_open", "viewpoints_unchecked")
    values = {key: to_count(front.get(key, "")) for key in keys}

    for key, value in values.items():
        if value is None:
            problems.append(f"{key} が 0 以上の整数ではありません: {front.get(key, '')!r}")

    front_ok = None not in values.values()

    if front_ok and values["findings_open"] > values["findings_total"]:
        problems.append("findings_open が findings_total より多くなっています")

    # --- 本文の形式（必須の節、確認した観点、指摘の状態と対応先）
    visible = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)

    for heading in DRAFT_HEADINGS:
        count = len(draft_sections(visible, heading))

        if count == 0:
            problems.append(f"「{heading}」の節がありません（`## {heading}` の見出しで書く）")
        elif count > 1:
            problems.append(f"「{heading}」の節が複数あります")

    if draft_sections(visible, CHECKED_HEADING):
        checked, view_problems = checked_viewpoints(visible)
        problems.extend(view_problems)

        if checked == 0:
            problems.append(
                f"確認した観点が1件も書かれていません（「{CHECKED_HEADING}」の表に、確認した観点を1行ずつ書く）"
            )

    body_unchecked, unchecked_lines = unchecked_items(visible)

    if draft_sections(visible, UNCHECKED_HEADING) and unchecked_lines == 0:
        problems.append(f"「{UNCHECKED_HEADING}」の節が空です（なければ「- なし」と書く）")

    findings, finding_problems = draft_findings(visible, destinations)
    problems.extend(finding_problems)

    # --- 前回の未対応の指摘が、どうなったか（対応済み / 取り下げ / 未対応）を書いていること
    written = set(DRAFT_FINDING_RE.findall(draft_section(visible, FINDINGS_HEADING)))

    for name in previous_open:
        if name not in written:
            problems.append(
                f"前回の事前レビューで未対応だった指摘 {name} が、下書きにありません"
                f"（同じ ID で、{' / '.join(DRAFT_STATES)} のいずれかを書く）")

    # --- front matter と本文の食い違い
    if front_ok:
        body_total = len(DRAFT_FINDING_RE.findall(visible))
        body_open = sum(1 for item in findings if item["state"] == DRAFT_OPEN_STATE)

        if body_total != values["findings_total"]:
            problems.append(
                f"findings_total は {values['findings_total']} ですが、本文の指摘は {body_total} 件です")
        # 状態を読めない指摘がある場合は、上で問題として挙げている。件数の照合は重ねて行わない
        if not finding_problems and body_open != values["findings_open"]:
            problems.append(
                f"findings_open は {values['findings_open']} ですが、本文で未対応の指摘は {body_open} 件です")
        if body_unchecked != values["viewpoints_unchecked"]:
            problems.append(
                f"viewpoints_unchecked は {values['viewpoints_unchecked']} ですが、"
                f"本文の未確認の観点は {body_unchecked} 件です")

    if problems:
        return front, body, problems

    opened = [item for item in findings if item["state"] == DRAFT_OPEN_STATE]
    fixable = [item for item in opened if item["dest"] == DEST_STAGE]

    values["findings"] = findings
    values["open"] = opened
    values["findings_fixable"] = len(fixable)
    values["result"] = "FINDINGS" if fixable else ("CARRIED" if opened or body_unchecked else "PASS")

    return values, body, problems


# ---------------------------------------------------------------- 前段の実行


class Env:
    """前段の実行に必要なもの（feature_runner.execute から渡される）。"""

    def __init__(self, **fields):
        self.__dict__.update(fields)


def block(env: Env, reason: str, cause: str, detail: str, evidence: Path | None = None) -> None:
    """機械チェックを通過できず、客観的に続行できない。runner が BLOCKED を記録して止める。

    停止の理由は、既存の blocked_reason を使う（state_error / non_convergence）。
    人間は、従来どおり gates/ 直下の最新の Gate記録を見て、従来の操作で再開する。
    記録の本文に、停止の理由と、次に行う操作を書く。詳細は段階記録に残す。
    """
    command = f"python tools/feature_runner.py --feature {env.ctx['app']}/{env.ctx['feature']}"
    text = detail

    if evidence is not None:
        text += f"\n\n詳細（機械チェックの段階記録）: `{fr.rel(env.root, evidence)}`"

    text += (
        "\n\n本格レビュー（Reviewer）は起動していません。Gate の判定も出ていません。"
        "\n\n### 次に行うこと\n"
        "\n原因を解消してから、次のどちらかで再開します（従来の操作です）。\n"
        f"\n- Worker に直させる場合: `{command} --retry-blocked`"
        f"\n- 人間が成果物を直した場合: `{command} --review-current {env.stage}`"
    )

    written = fr.write_runner_record(
        env.root, env.ctx, env.stage, reason, text, env.action.record,
        setup=env.setup, lock=env.lock,
        extra={"stopped_tier": "mech", "stop_cause": cause, "review_flow": "tiered",
               "tier_record": fr.rel(env.root, evidence) if evidence is not None else ""},
    )
    fr.show(detail.splitlines()[0])
    fr.show(f"BLOCKED記録を作成しました: {fr.rel(env.root, written)}")


def guard_violations(result: dict, allowed: list[str]) -> list[str]:
    """追跡した実行（fr.run_tracked）の結果から、許可されていない変更を挙げる。"""
    violations = set(fr.check_guard(result["changed"], allowed))
    violations.update(result["protected"])
    violations = sorted(violations)

    if result["lock_tampered"]:
        violations.append(f"{fr.LOCK_DIR}/")

    return violations


def ai_failed(env: Env, result: dict, who: str, allowed: list[str]) -> bool:
    """AI の実行結果を確認する。停止した場合は True（記録は作成済み）。"""
    if result["interrupted"] or fr.lock_lost(result):
        return True

    violations = guard_violations(result, allowed)

    if violations:
        fr.show(f"  {who}が範囲外を変更しました: {len(violations)}件")
        for path in violations:
            fr.show(f"    - {path}")
        env.stop("guard_violation",
                 f"{who}が、許可されていないファイルを変更しました。"
                 "保護対象（Gate記録・段階記録・制御系ファイル）は、元の状態へ戻すまで再開できません。",
                 env.action.record, violations, result)
        return True

    if result["code"] != 0:
        env.stop("state_error",
                 f"{who}が異常終了しました（exit={result['code']}）。AI CLI の設定と実行環境を確認してください。",
                 env.action.record, [], result)
        return True

    return False


def run_mech(env: Env) -> tuple[dict, Path] | None:
    """機械チェックを実行し、段階記録を書く。毎回実行する（結果を再利用しない）。

    停止した場合は None（記録は作成済み）。

    機械チェックは feature のテストコードを実行する。テストコードは AI（Worker）が作った
    成果物でもあるため、AI の実行と同じ仕組み（fr.run_tracked）を通す。
    - 実行の前に保護対象の写しをロックへ残し、phase: ai にする（中断・強制終了でも保証を保つ）
    - 終了の仕方に関係なく、変更範囲と保護対象の差分を確認する
    - 機械チェックが変更してよいファイルはない。変更があれば、結果を採用せずに停止する
    """
    fr.show(f"機械チェック {env.stage}")
    entry = env.log.start("runner", "mech_check")
    box: dict = {}

    def call() -> int:
        # pytest を起動するまでの間も、生存確認の対象（この runner 自身）を残しておく
        fr.note_ai_started(os.getpid())

        try:
            box["report"] = mech_check(env.root, env.config, env.ctx, env.stage)
        except Exception as error:  # 判定できない。成功とも失敗とも扱わず、差分の確認へ進む
            box["error"] = f"{type(error).__name__}: {error}"
            return 1

        return 0

    result = fr.run_tracked(env.root, [], env.lock, env.stage, env.record, call=call)

    if result["interrupted"] or fr.lock_lost(result):
        return None

    env.log.finish_after_ai(entry, result)
    violations = guard_violations(result, [])

    if violations:
        fr.show(f"  機械チェックの実行中に、ファイルが変更されました: {len(violations)}件")
        for path in violations:
            fr.show(f"    - {path}")
        env.stop("guard_violation",
                 "機械チェック（feature のテストコードの実行）の間に、リポジトリのファイルが変更されました。"
                 "機械チェックが変更してよいファイルはありません。\n"
                 "機械チェックの結果は採用していません。事前レビューと本格レビューは起動していません。\n"
                 "保護対象（Gate記録・段階記録・制御系ファイル）は、元の状態へ戻すまで再開できません。"
                 "それ以外のファイルを残すか戻すかは、人間が判断してください。",
                 env.action.record, violations, result)
        return None

    if "report" not in box:
        env.stop("state_error",
                 f"機械チェックを実行できませんでした: {box.get('error', '原因不明')}\n"
                 "成功とも失敗とも扱いません。事前レビューと本格レビューは起動していません。",
                 env.action.record, [], result)
        return None

    if env.lock is not None:
        env.lock.accept()

    report = box["report"]
    context = review_context(env.root, env.config, env.ctx, env.stage)
    path = next_tier_path(env.root, env.ctx, env.seq, env.stage, "mech")

    front = {
        "schema": TIER_SCHEMA,
        "feature": f"{env.ctx['app']}/{env.ctx['feature']}",
        "gate": env.stage, "tier": "mech", "gate_seq": env.seq,
        "full_round": env.log.full_round(), "recorded_by": "runner",
        "result": report["result"],
        "checks_failed": sum(1 for c in report["checks"] if c["status"] == "fail"),
        "checks_indeterminate": sum(1 for c in report["checks"] if c["status"] == "indeterminate"),
        "ctx_target": context["ctx_target"],
        "recorded_at": fr.now().isoformat(timespec="seconds"),
    }
    write_protected(env.root, env.lock, path, front_text(front, mech_body(env.stage, report)), env.stage)
    env.log.finish(entry, outcome=report["result"], record=fr.rel(env.root, path))

    for check in report["checks"]:
        if check["status"] != "pass":
            fr.show(f"  {check['id']} {check['name']}: {check['detail']}")

    fr.show(f"  結果: {report['result']}  記録: {fr.rel(env.root, path)}")
    return report, path


def parse_carry_ids(value: str) -> dict[str, str]:
    """front matter の carry_ids（`F-001=P-001,F-003=P-002`）を読む。"""
    pairs = [item.split("=", 1) for item in fr.split_list(value) if "=" in item]
    return {draft_id.strip(): carry_id.strip() for draft_id, carry_id in pairs}


def previous_pre(env: Env) -> dict:
    """この試行で直前に受理した事前レビュー記録。なければ record は空。

    戻り値: {"record": パス, "open": 未対応だった指摘の ID, "carry_ids": 申し送りの ID との対応,
             "used": この試行で使った申し送りの番号の最大}
    同じ試行の中でだけ引き継ぐ。別の試行（別の Gate記録）の記録は見ない。
    """
    found = {"record": "", "open": [], "carry_ids": {}, "used": 0}
    numbers = [0]

    for path in tier_records(env.root, env.ctx, env.seq):
        front, body = split_front(path.read_text(encoding="utf-8"))

        if front.get("schema") != TIER_SCHEMA or front.get("recorded_by") != "runner":
            continue

        if front.get("tier") == "pre":
            ids = parse_carry_ids(front.get(CARRY_IDS_KEY, ""))
            found.update(record=fr.rel(env.root, path), open=open_finding_ids(body), carry_ids=ids)
            numbers += [int(name.split("-")[1]) for name in ids.values() if re.fullmatch(r"P-\d+", name)]
        elif front.get("tier") == "carry":
            numbers += [int(name.split("-")[1])
                        for name in re.findall(r"^## (P-\d+)[ \t]*$", body, flags=re.MULTILINE)]

    found["used"] = max(numbers)
    return found


def run_pre(env: Env, report: dict | None, context: dict[str, str]) -> dict | None:
    """事前レビュー（低コストAI）を1回実行する。停止した場合は None。

    AI は下書きにだけ書く。runner が検証して受理した内容を、保護対象の段階記録として書く。
    """
    cls = pre_class(env.config, env.stage)
    model = fr.actual_model(env.config, cls)
    draft = next_tier_path(env.root, env.ctx, env.seq, env.stage, "pre", draft=True)
    draft.parent.mkdir(parents=True, exist_ok=True)
    draft_rel = fr.rel(env.root, draft)
    previous = previous_pre(env)

    lines = [
        f"{PRE_PROMPT} を参照してください。",
        "",
        f"stage: {env.stage}",
        f"対象機能フォルダ: {env.ctx['feature_dir']}/",
        f"コマンド/アプリ名: {env.ctx['app']}",
        f"対象機能名: {env.ctx['feature']}",
        f"下書きファイル: {draft_rel}",
        f"gate_seq: {env.seq}",
        f"指摘の対応先に書ける値: {' / '.join(destinations_for(env.config, env.stage))}",
        f"前回の事前レビュー記録: {previous['record']}",
        f"前回の未対応の指摘: {', '.join(previous['open'])}",
        f"reviewer_model_class: {cls}",
        *mech_instruction_lines(report),
        "補足条件: なし",
    ]

    entry = env.log.start("pre_reviewer", "pre_review", cls, model)
    argv = fr.build_argv(env.config, "\n".join(lines), model, entry["session_id"])

    fr.show(f"事前レビュー {env.stage} class={cls}")
    result = fr.run_tracked(env.root, argv, env.lock, env.stage, env.record)

    logged = env.log.finish_after_ai(entry, result)

    if ai_failed(env, result, "事前レビューAI", [draft_rel]):
        return None

    def reject(problems: list[str]) -> None:
        if logged:
            env.log.finish(entry, outcome="REJECTED")
        env.stop("state_error",
                 f"事前レビューの下書きを受理できません: {draft_rel}\n\n"
                 + "\n".join(f"- {problem}" for problem in problems)
                 + "\n\n受理しなかった下書きは、証跡として残しています（保護対象ではありません。"
                 "削除は不要です。残っていても、次の実行に影響しません）。"
                 "\n再開は従来の操作です（`--retry-blocked`、または `--review-current "
                 f"{env.stage}`）。事前レビューは、次の実行でやり直します。",
                 env.action.record, [], result)

    if not draft.exists():
        reject(["事前レビューAIが下書きを作成しませんでした"])
        return None

    values, body, problems = validate_draft(draft, env.stage, env.seq,
                                            destinations_for(env.config, env.stage), previous["open"])

    if not problems and review_context(env.root, env.config, env.ctx, env.stage) != context:
        problems = ["事前レビューの実行中に、レビュー対象またはレビュー条件が変更されました"]

    if problems:
        reject(problems)
        return None

    if env.lock is not None:
        env.lock.accept()

    # 未対応の指摘に、申し送りの ID を割り当てる。直前の記録でも未対応だった指摘は、同じ ID を使う
    # （同じ指摘を、同じ試行の中で別の ID にしない）。それ以外は、この試行で未使用の番号を振る
    carry_ids = {}
    used = previous["used"]

    for item in values["open"]:
        kept = previous["carry_ids"].get(item["id"]) if item["id"] in previous["open"] else None

        if not kept:
            used += 1

        carry_ids[item["id"]] = kept or f"P-{used:03d}"

    # 受理した記録は、下書きと同じ名前で保護領域（gates/tiers/ 直下）に置く
    path = draft.parent.parent / draft.name
    front = {
        "schema": TIER_SCHEMA,
        "feature": f"{env.ctx['app']}/{env.ctx['feature']}",
        "gate": env.stage, "tier": "pre", "gate_seq": env.seq,
        "full_round": env.log.full_round(), "recorded_by": "runner",
        "result": values["result"],
        "findings_total": values["findings_total"],
        "findings_open": values["findings_open"],
        "findings_fixable": values["findings_fixable"],
        "viewpoints_unchecked": values["viewpoints_unchecked"],
        CARRY_IDS_KEY: ",".join(f"{draft_id}={carry_id}" for draft_id, carry_id in carry_ids.items()),
        "model_class": cls,
        "model_configured": model,
        **context,
        "recorded_at": fr.now().isoformat(timespec="seconds"),
    }
    note = (
        f"# 段階記録（事前レビュー） — {env.stage}\n\n"
        "**runner が検証して受理した記録です。** front matter は runner が書きました。\n"
        "result は、受理した指摘から runner が導いた値です（事前レビューAIは合否を書きません）。\n"
        "以下の本文は、事前レビューAI（低コストAI）の記述をそのまま写したものです。\n"
        "**この記録は、Gate の判定でも、承認や Gate 通過の根拠でもありません。** "
        "正式な判定は本格レビューが行い、人間承認は別に行います。\n\n"
        "---\n\n"
    )
    write_protected(env.root, env.lock, path, front_text(front, note + body.strip("\n")), env.stage)
    draft.unlink(missing_ok=True)
    env.log.finish(entry, outcome=values["result"], record=fr.rel(env.root, path))

    fr.show(f"  結果: {values['result']}  指摘 {values['findings_total']}件"
            f"（未対応 {values['findings_open']}、うち stage 内で直せるもの {values['findings_fixable']}）"
            f"  未確認の観点 {values['viewpoints_unchecked']}  記録: {fr.rel(env.root, path)}")

    return {"result": values["result"], "record": path, "values": values, "carry_ids": carry_ids}


def fix_rounds_left(env: Env) -> bool:
    """前段（機械チェック・事前レビュー）の修正を、まだ行えるか。

    回数は実行ログから数える。プロセスを再起動しても、--once を繰り返しても続く。
    """
    round_now = env.log.full_round()
    done = (env.log.count(purpose="fix_mech", full_round=round_now)
            + env.log.count(purpose="fix_pre", full_round=round_now))

    return done < max_pre_rounds(env.config)


def run_fix(env: Env, findings: Path, purpose: str) -> bool:
    """前段の指摘を Worker に修正させる。停止した場合は False（記録は作成済み）。"""
    result = fr.run_worker(env.root, env.config, env.ctx, env.stage, "fix", env.record,
                           env.setup, env.lock, findings=findings, log=env.log, purpose=purpose)

    if result["interrupted"] or fr.lock_lost(result):
        return False

    if result["violations"]:
        env.stop("guard_violation",
                 "Worker が、許可されていないファイルを変更しました。本格レビューは起動していません。",
                 env.action.record, result["violations"], result)
        return False

    if result["code"] != 0:
        env.stop("state_error",
                 "Worker が異常終了しました。AI CLI の設定と実行環境を確認してください。",
                 env.action.record, [], result)
        return False

    if env.lock is not None:
        env.lock.accept()

    return True


# ---------------------------------------------------------------- 本格レビューへの申し送り


def carry_records(root: Path, ctx: dict[str, str], attempt: int) -> list[tuple[Path, list[str]]]:
    """この試行で runner が書いた申し送りの記録と、その ID。"""
    found = []

    for path in tier_records(root, ctx, attempt):
        front, body = split_front(path.read_text(encoding="utf-8"))

        if (front.get("schema") == TIER_SCHEMA and front.get("recorded_by") == "runner"
                and front.get("tier") == "carry"):
            found.append((path, re.findall(r"^## (P-\d+)[ \t]*$", body, flags=re.MULTILINE)))

    return found


def write_carry(env: Env, pre: dict | None) -> dict:
    """事前レビューの未対応の指摘を、本格レビューへの申し送りとして書く。

    戻り値: {"count", "record", "ids", "known"}。申し送る指摘がなければ count は 0。
    ``ids`` は今回申し送る指摘、``known`` はこの試行で申し送った指摘すべて（今回を含む）。

    - 写すのは未対応の指摘だけ。事前レビューの結果、問題なしとした観点、対応済みの指摘は写さない
      （本格レビューに、事前レビューの判断を追認させないため）
    - ID（P-001 …）は、事前レビュー記録を受理したときに runner が割り当てたもの（run_pre）。
      本格レビューの FINDING（F-...）と混ざらない。同じ試行の中で、同じ指摘は同じ ID のまま、
      別の指摘に同じ ID を使わない
    """
    earlier = list(dict.fromkeys(
        name for _, ids in carry_records(env.root, env.ctx, env.seq) for name in ids))
    items = pre["values"]["open"] if pre else []

    if not items:
        return {"count": 0, "record": "", "ids": [], "known": earlier}

    ids = [pre["carry_ids"][item["id"]] for item in items]
    path = next_tier_path(env.root, env.ctx, env.seq, env.stage, "carry")
    front = {
        "schema": TIER_SCHEMA,
        "feature": f"{env.ctx['app']}/{env.ctx['feature']}",
        "gate": env.stage, "tier": "carry", "gate_seq": env.seq,
        "full_round": env.log.full_round(), "recorded_by": "runner",
        "carried": len(items),
        "recorded_at": fr.now().isoformat(timespec="seconds"),
    }
    lines = [
        f"# 段階記録（事前レビューからの申し送り） — {env.stage}",
        "",
        "**事前レビュー（低コストAI）が挙げた指摘のうち、未対応のまま残ったものです。**",
        "runner が、指摘の記述をそのまま写しました。",
        "",
        "- **未検証の情報です。** 正しいとは限りません。Gate の判定でも、レビュー結果でもありません",
        "- 本格レビューの Reviewer は、1件ずつ、自分で根拠を確認して採否を決めます"
        "（`prompts/review_stage.md`「事前レビューからの申し送り」）",
        "- ここにない事項について、事前レビューが問題なしと判断した、という意味ではありません",
        "",
    ]

    for name, item in zip(ids, items):
        # 状態の行は写さない（すべて未対応。本格レビューの FINDING の状態と混同させない）
        text = "\n".join(line for line in item["text"].splitlines() if not DRAFT_STATE_RE.match(line))
        lines += [f"## {name}", "", text.strip("\n"), ""]

    write_protected(env.root, env.lock, path, front_text(front, "\n".join(lines)), env.stage)
    fr.show(f"  事前レビューの未対応の指摘 {len(items)} 件を、本格レビューへ申し送ります: "
            f"{fr.rel(env.root, path)}")

    return {"count": len(items), "record": fr.rel(env.root, path), "ids": ids,
            "known": list(dict.fromkeys(earlier + ids))}


def carry_view(text: str) -> str:
    """Gate記録の本文から、記載として数えない部分（HTML コメントとコードブロック）を除く。"""
    visible = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    return re.sub(r"^[ \t]*(```|~~~)[^\n]*\n.*?^[ \t]*\1[ \t]*$", "", visible,
                  flags=re.MULTILINE | re.DOTALL)


def carry_chunks(section: str) -> list[tuple[str, str]]:
    """「事前レビューからの申し送り」の節を、指摘ごと（`### P-...`）に分ける。重複もそのまま返す。"""
    found = []

    for head in re.finditer(r"^###[ \t]+(P-\d+)\b.*$", section, flags=re.MULTILINE):
        rest = section[head.end():]
        end = re.search(r"^###[ \t]", rest, flags=re.MULTILINE)
        found.append((head.group(1), rest[: end.start()] if end else rest))

    return found


def carry_fields(chunk: str) -> tuple[dict[str, str], dict[str, int]]:
    """指摘1件の記載から、項目の値と、項目の行の数を読む。"""
    # 太字などの装飾は、項目名の判定に使わない
    chunk = chunk.replace("*", "").replace("`", "")
    label = "|".join(re.escape(field) for field in CARRY_FIELDS)
    values, counts = {}, {}

    for field in CARRY_FIELDS:
        # 値は、次の項目の手前まで（次の行に続けて書いた場合も読む）
        found = re.findall(
            rf"^[ \t]*-?[ \t]*{re.escape(field)}[ \t]*[:：](.*?)(?=^[ \t]*-?[ \t]*(?:{label})[ \t]*[:：]|\Z)",
            chunk, flags=re.MULTILINE | re.DOTALL)
        value = found[0].strip(" \t\r\n　。「」『』\"'>-") if found else ""
        values[field] = "" if value in CARRY_BLANKS else value
        counts[field] = len(found)

    return values, counts


def adopted_refs(decision: str) -> list[str] | None:
    """採否の値が「採用（F-...）」の形なら、採用先の FINDING の ID。そうでなければ None。"""
    if not CARRY_ADOPT_RE.fullmatch(decision):
        return None

    return sorted(set(re.findall(r"F-\d+", decision)))


def prior_decisions(text: str, known: list[str]) -> dict[str, list[str]]:
    """受理済みの Gate記録に書かれている、申し送りの採否。戻り値: {申し送りの ID: 採用先の FINDING}。

    不採用など、採用先のない記載は空のリスト。記載のない ID は含めない。
    同じ試行の修正ループで、前の回の記載と採用が、次の回に消えていないかを確認するために使う。
    """
    sections = draft_sections(carry_view(text), CARRY_HEADING)

    if len(sections) != 1:
        return {}

    found: dict[str, list[str]] = {}

    for name, chunk in carry_chunks(sections[0]):
        if name in known and name not in found:
            found[name] = adopted_refs(carry_fields(chunk)[0][CARRY_DECISION]) or []

    return found


def carry_problems(text: str, ids: list[str], known: list[str], verdict: str,
                   kept: list[str] | tuple[str, ...] = (),
                   adopted: dict[str, list[str]] | None = None) -> list[str]:
    """Gate記録の「事前レビューからの申し送り」を確認する。戻り値: 問題の一覧。

    確認するのは形式と、記録の中の整合だけ。
    - 節が1つあり、今回申し送った指摘（``ids``）と、前の回に書いた指摘（``kept``）が、
      欠けず・重複せずに書かれている。節の外に、同じ指摘の記載がない
    - 指摘ごとに、採否がちょうど1つ、決められた形（`採用（F-...）` / `不採用`）で書かれ、
      根拠が記入されている
    - 採用した指摘は、正式な FINDING の節（`## FINDING`）に記録されている。PASS の記録で、
      その FINDING が未解決のままになっていない
    - 前の回に採用した指摘（``adopted``: {ID: 採用先}）の採用と採用先が、消えていない
    採否が妥当か、根拠が正しいかは判定しない（本格レビューと人間の役割）。
    ``known`` は、この試行で申し送った ID すべて。
    """
    visible = carry_view(text)
    sections = draft_sections(visible, CARRY_HEADING)

    if not sections:
        return [f"「{CARRY_HEADING}」の節がありません（`## {CARRY_HEADING}` の見出しで書く。"
                f"記載が必要な指摘: {'、'.join(dict.fromkeys([*ids, *kept]))}）"]

    if len(sections) > 1:
        return [f"「{CARRY_HEADING}」の節が複数あります"]

    chunks: dict[str, str] = {}
    problems = []

    for name, chunk in carry_chunks(sections[0]):
        if name in chunks:
            problems.append(f"{name}: 記載が重複しています")
        elif name not in known:
            problems.append(f"{name}: 申し送った指摘にない ID です")

        chunks.setdefault(name, chunk)

    # 節の外に同じ指摘の記載があると、記録の中で採否が食い違う
    everywhere = re.findall(r"^###[ \t]+(P-\d+)\b", visible, flags=re.MULTILINE)
    inside = [name for name, _ in carry_chunks(sections[0])]

    for name in sorted(set(everywhere)):
        if everywhere.count(name) > inside.count(name):
            problems.append(f"{name}: 「{CARRY_HEADING}」の節の外にも記載があります（この節にだけ書く）")

    # Gate記録の正式な FINDING と、その状態。正式な FINDING の節の中だけを読む
    formal: dict[str, list[str]] = {}

    for section in draft_sections(visible, FORMAL_HEADING):
        heads = list(re.finditer(r"^###[ \t]+(F-\d+)\b.*$", section, flags=re.MULTILINE))

        for index, head in enumerate(heads):
            end = heads[index + 1].start() if index + 1 < len(heads) else len(section)
            formal.setdefault(head.group(1), []).extend(DRAFT_STATE_RE.findall(section[head.end():end]))

    for name in dict.fromkeys([*ids, *kept]):
        if name not in chunks:
            problems.append(f"{name}: 記載がありません（`### {name}` の見出しで書く）")
            continue

        values, counts = carry_fields(chunks[name])

        if not values[CARRY_SUMMARY]:
            problems.append(f"{name}: 「{CARRY_SUMMARY}」が未記入です")

        if not values[CARRY_REASON]:
            problems.append(f"{name}: 「{CARRY_REASON}」が未記入です（自分で確認した根拠を書く）")

        if counts[CARRY_DECISION] > 1:
            problems.append(
                f"{name}: 「{CARRY_DECISION}」が {counts[CARRY_DECISION]} 件あります（1件だけ書く）")
            continue

        decision = values[CARRY_DECISION]
        refs = adopted_refs(decision)

        if decision == CARRY_REJECT:
            refs = []
        elif refs is None:
            if CARRY_REJECT in decision and CARRY_ADOPT in decision.replace(CARRY_REJECT, ""):
                problems.append(f"{name}: 「{CARRY_DECISION}」がひな形のままです（どちらか一方を書く）")
            elif re.fullmatch(rf"{CARRY_ADOPT}[（(]?\s*[）)]?", decision):
                problems.append(f"{name}: 採用した指摘に、正式な FINDING の ID（F-...）が書かれていません")
            else:
                problems.append(
                    f"{name}: 「{CARRY_DECISION}」が未判定、または定義外です: {decision!r}"
                    f"（`{CARRY_ADOPT}（F-...）` / `{CARRY_REJECT}` のどちらかだけを書く。ほかの語を足さない）")
            continue

        before = (adopted or {}).get(name, [])

        if [ref for ref in before if ref not in refs]:
            problems.append(
                f"{name}: 前の回に採用した指摘です（{'、'.join(before)}）。同じ試行の中で、採用を取り消したり、"
                "採用先を外したりできません（解決した場合は、FINDING の状態を更新する）")

        for ref in refs:
            states = formal.get(ref)

            # 同じ FINDING の見出しが複数あっても拒否しない。状態の行を1つでも未解決と読めれば、未解決として扱う
            undefined = [state for state in states or [] if state not in GATE_STATES]
            unresolved = [state for state in states or [] if state in GATE_OPEN_STATES]

            if states is None:
                problems.append(
                    f"{name}: 採用先の {ref} が、Gate記録の FINDING にありません"
                    f"（`## {FORMAL_HEADING}` の節に `### {ref}` の見出しで書く）")
            elif not states:
                problems.append(f"{name}: 採用先の {ref} に、状態の行がありません（`| 状態 | <値> |` の形で書く）")
            elif undefined:
                problems.append(f"{name}: 採用先の {ref} の状態が定義外です: {undefined[0]!r}"
                                f"（{' / '.join(GATE_STATES)} のいずれか）")
            elif verdict == "PASS" and unresolved:
                problems.append(
                    f"{name}: 採用した指摘 {ref} が未解決（{unresolved[0]}）のまま、PASS になっています")

    return problems


# ---------------------------------------------------------------- 前段の流れ


def run_pre_tiers(env: Env) -> dict | None:
    """本格レビューの前段を実行する。本格レビューへ進めない場合は None（記録は作成済み）。

    戻り値: {"report": 機械チェックの結果, "flow": review_flow の値, "carry": 申し送り}

    本格レビューへ進めないのは、客観的に続行できない場合だけ（機械チェックの不合格・判定不能、
    変更範囲の違反、下書きを受理できない、AI の異常終了）。事前レビューに未対応の指摘が残っても
    止めない。この stage で直せるものは Worker に直させ、残りは本格レビューへ申し送る。
    """
    while True:
        report = None

        if "mech" in env.tiers:
            done = run_mech(env)

            if done is None:
                return None

            report, mech_path = done

            if report["result"] == "INDETERMINATE":
                block(env, "state_error", "mech_indeterminate",
                      "多段階レビューの機械チェックを判定できませんでした（試験を実行できない、結果を読めないなど）。"
                      "成功とも失敗とも扱いません。実行環境を確認してください。", mech_path)
                return None

            if report["result"] == "FAIL":
                if not env.with_worker:
                    block(env, "state_error", "mech_fail",
                          "多段階レビューの機械チェックが不合格です。"
                          "Worker を起動しない実行のため、ここで停止します。", mech_path)
                    return None
                if not fix_rounds_left(env):
                    block(env, "non_convergence", "max_pre_rounds",
                          "多段階レビューの機械チェックが、修正を繰り返しても合格しません"
                          f"（前段の修正の上限 max_pre_rounds={max_pre_rounds(env.config)}）。", mech_path)
                    return None
                if not run_fix(env, mech_path, "fix_mech"):
                    return None
                continue

        pre = None

        if "pre" in env.tiers:
            context = review_context(env.root, env.config, env.ctx, env.stage)
            reused = reusable_pre(env.root, env.ctx, env.stage, context)

            # この試行に未対応の指摘が残っている間は、過去の「指摘なし」の結果を再利用しない。
            # 事前レビューをやり直し、直前に未対応だった指摘がどうなったかを書かせる
            if reused is not None and previous_pre(env)["open"]:
                fr.show(f"事前レビュー {env.stage} は、同じレビュー条件の記録がありますが、"
                        "この試行に未対応の指摘が残っているため、やり直します。")
                reused = None

            if reused is not None:
                fr.show(f"事前レビュー {env.stage} は、同じレビュー条件で確認済みです（指摘なし）: "
                        f"{fr.rel(env.root, reused)}")
            else:
                pre = run_pre(env, report, context)

                if pre is None:
                    return None

                # この stage の中で直せる指摘は、Worker に直させて前段をやり直す。
                # Worker を起動しない実行と、修正の上限に達した場合は、直させずに申し送る
                if pre["result"] == "FINDINGS" and env.with_worker:
                    if fix_rounds_left(env):
                        if not run_fix(env, pre["record"], "fix_pre"):
                            return None
                        continue

                    fr.show(f"  前段の修正が上限に達しました（max_pre_rounds={max_pre_rounds(env.config)}）。"
                            "残った指摘は、本格レビューへ申し送ります。")

        return {"report": report, "flow": "tiered", "carry": write_carry(env, pre)}


# ---------------------------------------------------------------- 表示


def describe_tiers(config: dict[str, str]) -> list[str]:
    """--status に出す、多段階レビューの設定。未設定なら空。"""
    lines = []

    for stage in fr.split_list(config.get("stages", "")):
        tiers = tiers_for(config, stage)
        if tiers:
            lines.append(f"  {stage:<4} {' → '.join(tiers)}"
                         + (f"（事前レビュー: {pre_class(config, stage)}）" if "pre" in tiers else ""))

    return lines


def describe_attempt(root: Path, ctx: dict[str, str], attempt: int) -> list[str]:
    """--history に出す、その試行の段階記録。"""
    lines = []

    for path in tier_records(root, ctx, attempt):
        front, _ = split_front(path.read_text(encoding="utf-8"))
        result = front.get("result") or (f"{front['carried']}件" if front.get("carried") else "?")
        lines.append(f"          段階 {front.get('tier', '?'):<8} {result}  "
                     f"{TIERS_DIR}/{path.name}")

    return lines
