#!/usr/bin/env python3
"""feature オートモードの薄い runner。

Worker（prompts/run_stage.md）と Reviewer（prompts/review_stage.md）を
別プロセスとして交互に起動し、Gate記録の front matter を読んで状態遷移する。

このスクリプトはプロジェクト固有の知識を持たない。
stage 名、成果物、モデル、起動コマンドは、すべて
docs/rules/project/70_feature_loop.md の設定ブロックから読む。

標準ライブラリのみを使用する。
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

# スクリプトとして実行された場合も、`import feature_runner` が同じモジュールを返すようにする。
# tools/review_tiers.py などが、実行中の runner と同じ状態（ロックなど）を参照するため。
if __name__ == "__main__":
    sys.modules.setdefault("feature_runner", sys.modules[__name__])

CONFIG_DOC = "docs/rules/project/70_feature_loop.md"
CONFIG_FENCE = "feature_loop"
LOCAL_OVERRIDE = "tools/feature_loop.local"
GATE_TEMPLATE = "docs/templates/gate_record_template.md"

WORKER_PROMPT = "prompts/run_stage.md"
REVIEWER_PROMPT = "prompts/review_stage.md"

VERDICTS = ("PASS", "RETURN", "BLOCKED", "IN_PROGRESS")
TERMINAL_VERDICTS = {"PASS", "RETURN", "BLOCKED"}
RECORD_SCHEMA = "gate_record/v2"
PLACEHOLDER_RE = re.compile(r"^<.*>$")

# 保護対象（70_feature_loop.md「保護対象と runner ロック」）。
# 設定ファイルの書き換えで対象を減らせないよう、設定ではなくここに固定で持つ。
PROTECTED_GATE_RECORDS = "docs/*/features/*/gates/*.md"
# 多段階レビューの段階記録と実行ログ（runner だけが書く）。
# 事前レビューAIの下書き（gates/tiers/draft/）は含めない。
PROTECTED_TIER_RECORDS = (
    "docs/*/features/*/gates/tiers/*.md",
    "docs/*/features/*/gates/tiers/runs.jsonl",
)
PROTECTED_DIRS = ("docs/rules/", "prompts/")
PROTECTED_FILES = (
    "tools/feature_runner.py", "tools/cp3_review_html.py", "tools/review_tiers.py",
    LOCAL_OVERRIDE, GATE_TEMPLATE, "docs/templates/review_tier_draft_template.md",
    "AGENTS.md", "CLAUDE.md", ".gitignore",
)


LOCK_DIR = ".feature_runner.lock"
LOCK_VERSION = 1
LOCK_PHASES = ("runner", "ai", "blocked")
AI_STOP_WAIT = 10  # Ctrl-C のあと、AI プロセスの終了を待つ秒数


# ---------------------------------------------------------------- 基本ユーティリティ


def repo_root() -> Path:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=True,
        )
        return Path(out.stdout.strip())
    except (subprocess.CalledProcessError, FileNotFoundError):
        return Path.cwd()


def now() -> datetime:
    return datetime.now().astimezone()


def timestamp() -> str:
    return now().strftime("%Y%m%dT%H%M%S")


def is_placeholder(value: str) -> bool:
    """`<記入してください>` のような未設定値かどうか。"""
    return not value or bool(PLACEHOLDER_RE.match(value.strip()))


def split_list(value: str) -> list[str]:
    """カンマ区切りの値をリストにする。空要素は落とす。"""
    return [item.strip() for item in value.split(",") if item.strip()]


# ---------------------------------------------------------------- フラットな key: value


def parse_flat(text: str, sep: str) -> dict[str, str]:
    """1行1件の `key<sep>value` を読む。

    入れ子とリスト構文は扱わない。値の中の sep は分割しない（最初の1つだけで分ける）。
    `#` で始まる行はコメント。
    """
    result: dict[str, str] = {}

    for raw in text.splitlines():
        line = raw.strip()

        if not line or line.startswith("#"):
            continue

        if sep not in line:
            continue

        key, _, value = line.partition(sep)
        key = key.strip()

        if not key:
            continue

        result[key] = value.strip()

    return result


def extract_fenced_block(text: str, language: str) -> str:
    """```<language> ... ``` の中身を返す。見つからなければ空文字。"""
    pattern = rf"^```{re.escape(language)}\s*$(.*?)^```\s*$"
    match = re.search(pattern, text, flags=re.MULTILINE | re.DOTALL)
    return match.group(1) if match else ""


def read_config(root: Path) -> dict[str, str]:
    """70_feature_loop.md の設定ブロックを読み、ローカル上書きを適用する。"""
    doc = root / CONFIG_DOC

    if not doc.exists():
        raise SystemExit(f"設定ファイルが見つかりません: {CONFIG_DOC}")

    block = extract_fenced_block(doc.read_text(encoding="utf-8"), CONFIG_FENCE)

    if not block.strip():
        raise SystemExit(
            f"{CONFIG_DOC} に ```{CONFIG_FENCE} ブロックがありません。"
        )

    config = parse_flat(block, "=")

    local = root / LOCAL_OVERRIDE
    if local.exists():
        config.update(parse_flat(local.read_text(encoding="utf-8"), "="))

    return config


def read_front_matter(path: Path) -> dict[str, str]:
    """Markdown 先頭の `---` で囲まれた front matter を読む。

    フラットな `key: value` だけを扱う。本文は読まない。
    """
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\s*\n(.*?)\n---\s*(\n|$)", text, flags=re.DOTALL)

    if not match:
        return {}

    return parse_flat(match.group(1), ":")


# ---------------------------------------------------------------- Gate記録


def gates_dir(root: Path, feature_dir: str) -> Path:
    return root / feature_dir / "gates"


def record_seq(path: Path) -> int | None:
    """ファイル名先頭の連番。数字で始まらなければ None。"""
    head = path.name.split("_", 1)[0]
    return int(head) if head.isdigit() else None


def list_records(root: Path, feature_dir: str) -> list[Path]:
    """Gate記録を連番の数値順（= 実行順）で返す。

    名前順では 10000 が 9999 より前に並ぶため、数値で並べる。
    数字で始まらない名前は末尾に置く（実行系の操作は record_name_problems で停止する）。
    """
    directory = gates_dir(root, feature_dir)

    if not directory.exists():
        return []

    def order(path: Path) -> tuple[bool, int, str]:
        seq = record_seq(path)
        return (seq is None, seq or 0, path.name)

    return sorted((p for p in directory.glob("*.md") if p.is_file()), key=order)


def is_link(path: Path) -> bool:
    """シンボリックリンクか。Gate記録と保護対象の判定に使う（テストで差し替えられるよう関数にする）。"""
    return path.is_symlink()


def record_name_problems(root: Path, feature_dir: str) -> list[str]:
    """最新の記録を一意に決められない原因。feature ごとに判定する。"""
    directory = gates_dir(root, feature_dir)

    if not directory.exists():
        return []

    problems: list[str] = []
    by_seq: dict[int, list[str]] = {}

    for path in sorted(directory.glob("*.md")):
        if is_link(path):
            problems.append(f"シンボリックリンクの Gate記録があります: {path.name}")
            continue

        if not path.is_file():
            continue

        seq = record_seq(path)

        if seq is None:
            problems.append(f"連番で始まらない名前の Gate記録があります: {path.name}")
            continue

        by_seq.setdefault(seq, []).append(path.name)

    for seq, files in sorted(by_seq.items()):
        if len(files) > 1:
            problems.append(f"連番 {seq} の Gate記録が重複しています: {', '.join(files)}")

    return problems


def latest_record(root: Path, feature_dir: str) -> Path | None:
    """全stage横断で最新の1件。

    stage 別に最新を取ると、RETURN の直後に差し戻し前の古い PASS を
    採用してしまう。因果を正しく追うため、横断で最新を見る。
    """
    records = list_records(root, feature_dir)
    return records[-1] if records else None


def next_seq(root: Path, feature_dir: str) -> int:
    seqs = [record_seq(path) for path in list_records(root, feature_dir)]
    return max([seq for seq in seqs if seq is not None], default=0) + 1


def new_record_path(root: Path, feature_dir: str, stage: str) -> Path:
    """既存ファイルを上書きしない名前を返す。"""
    directory = gates_dir(root, feature_dir)
    base = f"{next_seq(root, feature_dir):04d}_{timestamp()}_{stage.lower()}"

    candidate = directory / f"{base}.md"
    suffix = 2

    while candidate.exists():
        candidate = directory / f"{base}_{suffix}.md"
        suffix += 1

    return candidate


def rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


# ---------------------------------------------------------------- 人間確認欄


def section_body(text: str, heading: str) -> str:
    """`### <heading>` 配下を、次の同レベル以上の見出しまで取得する（最初の1つ）。"""
    bodies = section_bodies(text, heading)
    return bodies[0] if bodies else ""


def heading_pattern(heading: str) -> str:
    return rf"^#{{2,3}}\s*{re.escape(heading)}\s*$"


def section_bodies(text: str, heading: str) -> list[str]:
    """同じ見出しが複数ある場合も含めて、すべての節の本文を返す。"""
    bodies = []

    for match in re.finditer(heading_pattern(heading), text, flags=re.MULTILINE):
        start = match.end()
        nxt = re.search(r"^#{1,3} .+$", text[start:], flags=re.MULTILINE)
        bodies.append(text[start:] if not nxt else text[start : start + nxt.start()])

    return bodies


# 1行1項目のチェックボックス。行をまたいで一致しないよう、空白は [ \t] に限る。
CHECKBOX_RE = re.compile(r"^[ \t]*-[ \t]*\[([ xX])\][ \t]*(.*?)[ \t]*$", re.MULTILINE)


def approval_boxes(body: str) -> list[tuple[bool, str]]:
    """承認欄のチェックボックスを (チェック済みか, 正規化した項目の文言) で返す。

    文言は前後の空白を除き、連続する空白を1つにまとめる。
    """
    return [
        (match.group(1).lower() == "x", " ".join(match.group(2).split()))
        for match in CHECKBOX_RE.finditer(body)
    ]


def approval_items_hash(body: str) -> str:
    """承認項目の同一性を表すハッシュ。項目がなければ空文字。

    チェック状態を除いた文言を並べ替え、JSON 配列として SHA-256 を計算する。
    チェックを入れても値は変わらない。項目の欠落・追加・文言の変更・重複は値が変わる。
    JSON にするのは、項目の区切りを曖昧にしないため（"a, b" と "a" "b" を区別する）。
    **承認者本人の認証ではない。**
    """
    items = sorted(text for _, text in approval_boxes(body))

    if not items:
        return ""

    return hashlib.sha256(json.dumps(items, ensure_ascii=False).encode("utf-8")).hexdigest()


def template_approval_hash(root: Path, config: dict[str, str], stage: str) -> str:
    """Gate記録テンプレートの承認欄から計算した、その stage の承認項目ハッシュ。"""
    heading = config.get(f"approval_heading_{stage.lower()}", "")
    template = root / GATE_TEMPLATE

    if not heading or not template.is_file():
        return ""

    return approval_items_hash(section_body(template.read_text(encoding="utf-8"), heading))


def is_approved(record: Path, heading: str) -> bool:
    """承認セクションのチェックボックスが全て `[x]` かどうか。

    「判断してほしいこと」の選択肢は排他なので未チェックが残る。
    そのため承認セクションだけを見る。

    `approval_items_hash` を持つ記録は、承認欄の項目が作成時と同じであることも条件にする。
    持たない過去の記録は従来どおりの判定（互換性）。
    """
    if not heading:
        return False

    body = section_body(record.read_text(encoding="utf-8"), heading)

    if not body.strip():
        return False

    boxes = approval_boxes(body)

    if not boxes or not all(checked for checked, _ in boxes):
        return False

    expected = read_front_matter(record).get("approval_items_hash", "")

    return not expected or approval_items_hash(body) == expected


def file_hash(path: Path) -> str:
    """ファイル内容の SHA-256。仕様 baseline の同一性判定に使う。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_human_note(record: Path, heading: str) -> str:
    """「気になる点」のフェンス内の自然文を返す。"""
    if not heading:
        return ""

    body = section_body(record.read_text(encoding="utf-8"), heading)
    match = re.search(r"^```\w*\s*$(.*?)^```\s*$", body, flags=re.MULTILINE | re.DOTALL)

    return match.group(1).strip() if match else ""


# ---------------------------------------------------------------- 変更範囲のガード


def git_files(root: Path) -> list[str]:
    """追跡ファイルと、無視されていない未追跡ファイルの一覧。"""
    paths: list[str] = []

    for args in (
        ["git", "ls-files", "-z"],
        ["git", "ls-files", "-z", "--others", "--exclude-standard"],
    ):
        out = subprocess.run(args, cwd=root, capture_output=True, text=True)

        if out.returncode != 0:
            continue

        # runner 自身のロック（.gitignore 対象）は、AI の変更として扱わない。
        # ロックの改変は runner がロックの中身を直接比較して検出する。
        paths.extend(item for item in out.stdout.split("\0")
                     if item and not item.startswith(LOCK_DIR))

    return paths


def snapshot(root: Path) -> dict[str, str]:
    """パス -> 内容ハッシュ。

    内容ハッシュで比較するため、実行前から未コミット変更があったファイルへの
    「さらなる変更」も検出できる。git status のパス集合だけでは検出できない。
    """
    result: dict[str, str] = {}

    for name in git_files(root):
        path = root / name

        try:
            if not path.is_file():
                continue
            result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            result[name] = "unreadable"

    return result


def diff_snapshots(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """2つのスナップショットの間で発生した変更（追加・更新・削除）を返す。"""
    changed = {
        name for name in after if before.get(name) != after[name]
    } | {
        name for name in before if name not in after
    }

    return sorted(changed)


def expand(patterns: str, ctx: dict[str, str]) -> list[str]:
    """設定値のプレースホルダを展開し、リストにする。"""
    expanded = patterns
    for key, value in ctx.items():
        expanded = expanded.replace("{" + key + "}", value)

    return split_list(expanded)


def is_allowed(path: str, allowed: list[str]) -> bool:
    """末尾が `/` のパターンはディレクトリ前方一致、それ以外は完全一致。"""
    for pattern in allowed:
        if pattern.endswith("/"):
            if path.startswith(pattern):
                return True
        elif path == pattern:
            return True

    return False


def check_guard(changed: list[str], allowed: list[str]) -> list[str]:
    return [path for path in changed if not is_allowed(path, allowed)]


# ---------------------------------------------------------------- 保護対象


def protected_paths(root: Path) -> list[str]:
    """保護対象の一覧。git の無視対象かどうかに関係なく、ファイルを直接探す。"""
    names = {p.relative_to(root).as_posix() for p in root.glob(PROTECTED_GATE_RECORDS)}

    for pattern in PROTECTED_TIER_RECORDS:
        names.update(p.relative_to(root).as_posix() for p in root.glob(pattern))

    for directory in PROTECTED_DIRS:
        base = root / directory
        if base.is_dir():
            names.update(
                p.relative_to(root).as_posix() for p in base.rglob("*")
                if p.is_file() or p.is_symlink()
            )

    names.update(name for name in PROTECTED_FILES
                 if (root / name).exists() or (root / name).is_symlink())

    return sorted(names)


def read_protected(root: Path) -> dict[str, bytes]:
    """保護対象の内容。存在しないファイルは含めない（= 「存在しない」という状態）。"""
    contents: dict[str, bytes] = {}

    for name in protected_paths(root):
        path = root / name

        if is_link(path):
            # リンクは参照先の内容ではなく「リンクであること」で表す。
            # 同じ内容のリンクへ置き換えられても、変更として検出するため（F-04）。
            try:
                target = os.readlink(path)
            except OSError:
                target = "?"
            contents[name] = b"<symlink>" + str(target).encode("utf-8", "replace")
            continue

        try:
            contents[name] = path.read_bytes() if path.is_file() else b"<not a regular file>"
        except OSError:
            contents[name] = b"<unreadable>"

    return contents


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest_of(contents: dict[str, bytes]) -> dict[str, str]:
    return {name: content_hash(data) for name, data in contents.items()}


def changed_paths(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """2つのマニフェストの間で、作成・変更・削除されたパス。"""
    return sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name))


# ---------------------------------------------------------------- プロセスの生存確認


def process_alive(pid: int) -> bool | None:
    """プロセスが動作中か。判定できなければ None（安全側に「動作中かもしれない」）。

    Windows では os.kill(pid, 0) がプロセスを終了させるため使わない。
    """
    if not isinstance(pid, int) or pid <= 0:
        return None

    if os.name == "nt":
        return _process_alive_windows(pid)

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None

    return True


def _process_alive_windows(pid: int) -> bool | None:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

    process_query_limited_information = 0x1000
    error_access_denied = 5
    error_invalid_parameter = 87
    still_active = 259

    handle = kernel32.OpenProcess(process_query_limited_information, False, pid)

    if not handle:
        error = ctypes.get_last_error()
        if error == error_invalid_parameter:
            return False      # その pid のプロセスは存在しない
        if error == error_access_denied:
            return True       # 存在するが情報を読めない
        return None

    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return None
        return code.value == still_active
    finally:
        kernel32.CloseHandle(handle)


# ---------------------------------------------------------------- runner ロック
#
# 正本: 70_feature_loop.md「保護対象と runner ロック」
#
#   phase: runner   runner が動作中。AI プロセスはいない
#   phase: ai       AI プロセスを起動した、または起動しようとしている
#   phase: blocked  保護対象の異常を検出し、復元を待っている
#
# manifest は「正常な状態」の保護対象ハッシュ。allowed は、その後に runner が書いた記録
# （pending = 登録済み・未書き込み、written = 書き込み済み）。


class LockBusy(Exception):
    """ロックを取得できない（別の runner が実行中、または引き継ぎ中）。"""


# このプロセスが現在保持しているロックの token。同じプロセスの二重実行を区別する。
_HELD_TOKENS: set[str] = set()

# AI プロセスの起動時に pid を記録する先（run_ai から使う）。
_ACTIVE_LOCK: "RunnerLock | None" = None


def lock_path(root: Path) -> Path:
    return root / LOCK_DIR


def write_atomic(path: Path, data: bytes, temp_dir: Path) -> None:
    """一時ファイルへ書いてから置き換える。途中で中断しても壊れた内容を残さない。"""
    temp_dir.mkdir(parents=True, exist_ok=True)
    temp = temp_dir / f"{path.name}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    temp.write_bytes(data)

    for attempt in range(20):
        try:
            os.replace(temp, path)
            return
        except PermissionError:
            # Windows では、他のプロセスが読んでいる間は置き換えられないことがある
            if attempt == 19:
                temp.unlink(missing_ok=True)
                raise
            time.sleep(0.05)


def lock_data_problem(data) -> str:
    """lock.json の内容が不正なら理由を返す。"""
    if not isinstance(data, dict):
        return "lock.json の形式が不正です"

    expected = {
        "version": int, "phase": str, "token": str, "runner_pid": int, "feature": str,
        "stage": str, "record": str, "backup": str, "manifest": dict, "allowed": dict,
    }

    for key, kind in expected.items():
        if not isinstance(data.get(key), kind):
            return f"lock.json の項目 {key} がありません、または不正です"

    if data["version"] != LOCK_VERSION:
        return f"lock.json の版が不明です: {data['version']}"

    if data["phase"] not in LOCK_PHASES:
        return f"lock.json の phase が不明です: {data['phase']!r}"

    if "ai_pid" in data and data["ai_pid"] is not None and not isinstance(data["ai_pid"], int):
        return "lock.json の ai_pid が不正です"

    if not all(isinstance(v, str) for v in data["manifest"].values()):
        return "lock.json の manifest が不正です"

    for entry in data["allowed"].values():
        if (not isinstance(entry, dict) or not isinstance(entry.get("hash"), str)
                or entry.get("status") not in ("pending", "written")):
            return "lock.json の allowed が不正です"

    return ""


def load_lock_json(base: Path) -> tuple[str, dict]:
    try:
        data = json.loads((base / "lock.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "broken", {"reason": "lock.json がありません（作成または引き継ぎの途中で中断された可能性があります）"}
    except (OSError, ValueError):
        return "broken", {"reason": "lock.json を読めません"}

    problem = lock_data_problem(data)

    return ("broken", {"reason": problem}) if problem else ("ok", data)


def read_lock(root: Path) -> tuple[str, dict]:
    """ロックの状態を読む。読み取り専用。

    戻り値: ("none", {}) / ("ok", lock.json の内容) / ("broken", {"reason": ...})
    **壊れたロックを、ロックなしとして扱わない。**
    """
    base = lock_path(root)

    if not base.exists():
        return "none", {}

    if not base.is_dir():
        return "broken", {"reason": f"{LOCK_DIR} がディレクトリではありません"}

    if (base / "takeover").exists():
        return "broken", {"reason": "ロックの引き継ぎが途中で中断されています"}

    return load_lock_json(base)


def new_lock_data(root: Path, ctx: dict[str, str], token: str) -> dict:
    return {
        "version": LOCK_VERSION,
        "phase": "runner",
        "token": token,
        "runner_pid": os.getpid(),
        "ai_pid": None,
        "feature": f"{ctx['app']}/{ctx['feature']}",
        "stage": "",
        "record": "",
        "backup": "",
        "backup_seq": 0,
        "started_at": now().isoformat(timespec="seconds"),
        "manifest": manifest_of(read_protected(root)),
        "allowed": {},
    }


class LockLost(Exception):
    """runner ロックの所有権を確認できない（別の runner が取得した可能性がある）。"""


class RunnerLock:
    """このプロセスが保持している runner ロック。

    ``expected`` は、ロックディレクトリの中身として runner 自身が書いた内容（比較基準）。
    **runner が書いたものだけで更新し、ディスクから読み直して作り直さない。**
    読み直すと、AI による改変が比較基準に取り込まれてしまうため（F-02）。
    """

    def __init__(self, root: Path, data: dict):
        self.root = root
        self.data = data
        self.backup_contents: dict[str, bytes] = {}
        self.written: dict[str, bytes] = {}
        # 取得時・引き継ぎ時の中身を基準にする（それ以前の内容は検証できない）
        self.expected = self.fingerprint()
        self.tamper_seen = False
        self.lost = False

    @property
    def base(self) -> Path:
        return lock_path(self.root)

    @property
    def phase(self) -> str:
        return self.data["phase"]

    def fingerprint(self) -> dict[str, str]:
        """ロックディレクトリの中身（一時ファイルを除く）。AI による改変の検出に使う。"""
        if not self.base.is_dir():
            return {}

        return {
            p.relative_to(self.base).as_posix(): content_hash(p.read_bytes())
            for p in self.base.rglob("*")
            if p.is_file() and ".tmp-" not in p.name
        }

    def _forget(self, prefix: str) -> None:
        for key in [key for key in self.expected if key.startswith(prefix)]:
            del self.expected[key]

    def _check_unchanged(self) -> None:
        """書き込みの直前に、runner の知らない変更がないかを確認する。"""
        if self.fingerprint() != self.expected:
            self.tamper_seen = True

    def owned(self) -> bool:
        status, current = read_lock(self.root)
        return status == "ok" and current.get("token") == self.data["token"]

    def save(self) -> None:
        """lock.json を書く。他の runner のロックには書き込まない。"""
        self._check_unchanged()

        if not self.owned():
            raise SystemExit("runner ロックの持ち主が変わっています。処理を中止します。")

        self._write_json()

    def _write_json(self) -> None:
        text = json.dumps(self.data, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8")
        write_atomic(self.base / "lock.json", text, self.base)
        self.expected["lock.json"] = content_hash(text)

    def tampered(self) -> bool:
        # 引き継ぎの印や、ロックの置き換え（ファイル以外の変化）も改変として扱う
        return (self.tamper_seen or self.fingerprint() != self.expected
                or self.ownership() != "mine")

    def ownership(self) -> str:
        """書き戻してよいか。mine（自分のロック）/ absent（ロックがない）/ other / unknown。

        他の runner は lock.json を一時ファイル経由で完全な形で書くため、
        token を持つ有効な lock.json は、その token の runner のものとみなす。
        token のない、または読めない lock.json は他の runner が作るものではない（AI の改変）。
        lock.json がない、または引き継ぎの印がある場合は、他の runner が作成・引き継ぎの
        途中である可能性を否定できない。
        """
        base = self.base

        if not base.exists() and not base.is_symlink():
            return "absent"

        if not base.is_dir() or base.is_symlink() or (base / "takeover").exists():
            return "unknown"

        path = base / "lock.json"

        if not path.exists():
            return "unknown"

        try:
            current = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return "mine"

        token = current.get("token") if isinstance(current, dict) else None

        if isinstance(token, str) and token != self.data["token"]:
            return "other"

        return "mine"

    def rewrite_from_memory(self) -> bool:
        """AI がロックを改変・削除した場合に、runner の記憶から書き戻す。

        別の runner のロック、または所有権を確認できないロックには触れず、False を返す（F-03）。
        """
        state = self.ownership()

        if state in ("other", "unknown"):
            self.lost = True
            return False

        if state == "absent":
            try:
                self.base.mkdir()
            except FileExistsError:
                # 書き戻そうとした間に、別の runner が取得した
                self.lost = True
                return False
        else:
            # 自分のロック。ディレクトリ自体は残したまま（他の runner に取得させない）、中身を作り直す
            for path in sorted(self.base.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path, ignore_errors=True)
                else:
                    path.unlink(missing_ok=True)

        self.expected = {}

        if self.data["backup"]:
            self._write_backup(self.data["backup"], self.backup_contents)

        for name, data in self.written.items():
            self._write_copy(name, data)

        self._write_json()
        self.tamper_seen = False
        return True

    def _write_backup(self, name: str, contents: dict[str, bytes]) -> None:
        for rel_path, data in contents.items():
            target = self.base / name / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            self.expected[f"{name}/{rel_path}"] = content_hash(data)

    def _write_copy(self, name: str, data: bytes) -> None:
        target = self.base / "written" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        self.expected[f"written/{name}"] = content_hash(data)

    def _remove_backup(self, name: str) -> None:
        if name:
            shutil.rmtree(self.base / name, ignore_errors=True)
            self._forget(f"{name}/")

    def begin_ai(self, stage: str, record: Path, contents: dict[str, bytes]) -> None:
        """AI を起動する直前。保護対象の写しをディスクへ残してから phase: ai にする。"""
        global _ACTIVE_LOCK

        # ロックの feature と Gate記録のパスを一致させる（異常終了の記録先を決める根拠。F-05）
        if not rel(self.root, record).startswith(feature_gates_dir(self.data["feature"])):
            raise SystemExit(
                f"内部エラー: Gate記録 {rel(self.root, record)} が、runner ロックの feature"
                f"（{self.data['feature']}）のものではありません。AI を起動せずに停止します。"
            )

        self._check_unchanged()
        seq = int(self.data.get("backup_seq", 0)) + 1
        name = f"before-{seq}"
        self._write_backup(name, contents)
        old = self.data["backup"]

        self.data.update(
            phase="ai", stage=stage, record=rel(self.root, record), backup=name,
            backup_seq=seq, manifest=manifest_of(contents), allowed={}, ai_pid=None,
        )
        self.backup_contents = contents
        self.save()
        self._remove_backup(old)

        _ACTIVE_LOCK = self

    def note_ai_pid(self, pid: int) -> None:
        """AI の pid を記録する。

        記録の前に改変を確認し、改変があっても比較基準には取り込まない（F-02）。
        自分のロックと確認できなければ書かない（別の runner の状態を上書きしない）。
        """
        self._check_unchanged()

        if self.ownership() != "mine" or not self.owned():
            self.tamper_seen = True
            return

        self.data["ai_pid"] = pid
        self._write_json()

    def end_ai(self) -> None:
        global _ACTIVE_LOCK
        _ACTIVE_LOCK = None

    def accept(self) -> None:
        """AI の結果を受け入れ、現在の保護対象を正常な状態とする。"""
        old = self.data["backup"]
        self.data.update(phase="runner", ai_pid=None, backup="", allowed={},
                         manifest=manifest_of(read_protected(self.root)))
        self.backup_contents = {}
        self.save()
        self._remove_backup(old)

    def block(self) -> None:
        """保護対象の異常。正常な状態（manifest）は実行前のまま残す。"""
        self.data.update(phase="blocked", ai_pid=None)
        self.save()

    def write_record(self, path: Path, text: str, gate: str = "") -> None:
        """runner の記録を書く。先に登録し、書き込み後に完了を記録する。

        書き込み前に中断された（pending のまま存在しない）場合と、
        書き込み後に失われた（written なのに存在しない）場合を区別できる。
        ``gate`` は、書き直しが必要になったときに使う stage（設定ではなくロックに残す）。
        """
        data = text.encode("utf-8")
        key = rel(self.root, path)

        self.data["allowed"][key] = {"hash": content_hash(data), "status": "pending", "gate": gate}
        self.save()

        path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(path, data, self.base)

        self._write_copy(path.name, data)
        self.written[path.name] = data

        self.data["allowed"][key]["status"] = "written"
        self.save()

    def restore_problems(self) -> list[str]:
        """現在の保護対象が、正常な状態（manifest + allowed）と一致しない点。読み取り専用。"""
        return lock_restore_problems(self.root, self.data)

    def reset(self, ctx: dict[str, str]) -> None:
        """復元を確認した後、新しい実行（``ctx`` の feature）のために phase: runner へ戻す。

        引き継いだロックの feature は前回の実行のもの。新しい実行の feature に更新する（F-05）。
        """
        self._check_unchanged()
        shutil.rmtree(self.base / "written", ignore_errors=True)
        self._forget("written/")

        for path in self.base.glob("before-*"):
            self._remove_backup(path.name)

        self.data.update(phase="runner", feature=f"{ctx['app']}/{ctx['feature']}",
                         stage="", record="", backup="", ai_pid=None,
                         allowed={}, manifest=manifest_of(read_protected(self.root)))
        self.backup_contents = {}
        self.written = {}
        self.save()

    def release(self) -> None:
        """ロックを解放する。自分のロックでなければ触れない。"""
        _HELD_TOKENS.discard(self.data["token"])

        if not self.owned():
            return

        trash = self.root / f"{LOCK_DIR}.del-{os.getpid()}-{uuid.uuid4().hex[:8]}"

        try:
            os.rename(self.base, trash)
        except OSError as error:
            # 解放できなくても安全側（ロックが残る）。次の実行で、持ち主の終了と保護対象を確認して引き継ぐ
            show(f"runner ロックを解放できませんでした（{error}）。次の実行で確認して引き継ぎます。")
            return

        shutil.rmtree(trash, ignore_errors=True)

    def finish(self) -> None:
        """cmd_run の終了時。phase: runner のときだけ解放する（ai / blocked は残す）。"""
        self.end_ai()

        if self.phase == "runner" and not self.lost:
            self.release()
        else:
            _HELD_TOKENS.discard(self.data["token"])


def lock_restore_problems(root: Path, data: dict) -> list[str]:
    """保護対象の現在の状態と、ロックに記録した正常な状態の差分。読み取り専用。"""
    current = manifest_of(read_protected(root))
    expected = data["manifest"]
    allowed = data["allowed"]
    backup = f"{LOCK_DIR}/{data['backup']}/" if data.get("backup") else "git"
    problems = []

    for name in sorted(set(current) | set(expected) | set(allowed)):
        if name in allowed:
            entry = allowed[name]
            if current.get(name) == entry["hash"]:
                continue
            if name not in current and entry["status"] == "pending":
                continue
            if name not in current:
                problems.append(f"{name}: runner の記録が失われています"
                                f"（{LOCK_DIR}/written/ から戻してください）")
            else:
                problems.append(f"{name}: runner の記録が変更されています"
                                f"（{LOCK_DIR}/written/ から戻してください）")
            continue

        if expected.get(name) == current.get(name):
            continue

        if name not in expected:
            problems.append(f"{name}: 実行前には存在しなかったファイルです"
                            "（gates/quarantine/ などへ移すか、削除してください）")
        elif name not in current:
            problems.append(f"{name}: 削除されています（{backup} の写しから戻してください）")
        else:
            problems.append(f"{name}: 変更されています（{backup} の写しから戻してください）")

    return problems


def acquire_lock(root: Path, ctx: dict[str, str]) -> RunnerLock:
    """ロックを取得する。ディレクトリ作成はアトミックなので、取得できるのは1つだけ。"""
    base = lock_path(root)

    try:
        base.mkdir()
    except FileExistsError as error:
        raise LockBusy("別の runner がロックを保持しています") from error

    token = uuid.uuid4().hex
    lock = RunnerLock(root, new_lock_data(root, ctx, token))
    lock._write_json()
    _HELD_TOKENS.add(token)
    return lock


def take_over_lock(root: Path, seen: dict) -> RunnerLock | None:
    """終了した runner のロックを引き継ぐ。引き継げるのは1つの runner だけ。"""
    base = lock_path(root)
    marker = base / "takeover"

    try:
        marker.mkdir()
    except OSError:
        return None

    status, current = load_lock_json(base)

    if status != "ok" or current.get("token") != seen.get("token"):
        marker.rmdir()
        return None

    token = uuid.uuid4().hex
    current.update(token=token, runner_pid=os.getpid())
    lock = RunnerLock(root, current)
    lock._write_json()
    _HELD_TOKENS.add(token)
    marker.rmdir()
    lock.expected = lock.fingerprint()
    return lock


def owner_alive(data: dict) -> bool | None:
    """ロックの持ち主の runner が動作中か。

    同じプロセスの過去の呼び出しが残したロック（このプロセスが保持していない token）は、
    終了したものとして扱う。
    """
    if data["token"] in _HELD_TOKENS:
        return True

    if data["runner_pid"] == os.getpid():
        return False

    return process_alive(data["runner_pid"])


def describe_lock(root: Path) -> list[str]:
    """ロックの状態を人間向けに説明する。読み取り専用（何も書かない）。"""
    status, data = read_lock(root)

    if status == "none":
        return []

    if status == "broken":
        return [
            f"runner ロックが壊れています（{LOCK_DIR}/）: {data['reason']}",
            "  検証に使う情報がないため、自動では解除しません。実行系の操作はすべて停止します。",
            "  git と before-*/ の写しで保護対象を確認したうえで、例外操作としてロックを削除するしかありません",
            "  （失われる保証は docs/rules/project/70_feature_loop.md「保護対象と runner ロック」を参照）。",
        ]

    alive = owner_alive(data)
    lines = [f"runner ロック: phase={data['phase']}（{data['feature']} / {data['stage'] or '-'}）"]

    if data["phase"] == "blocked":
        lines.append("  保護対象の異常を検出しました。保護対象の復元を待っています。")
    elif data["phase"] == "ai":
        lines.append(f"  AI プロセスの実行中、または終了を確認できていません（ai_pid={data.get('ai_pid')}）。")
    else:
        lines.append("  runner の実行中、または前回の runner が途中で終了しました。")

    lines.append(f"  runner_pid={data['runner_pid']}（{ {True: '動作中', False: '終了', None: '判定できない'}[alive] }）")

    problems = lock_restore_problems(root, data)

    if problems:
        lines.append("  復元が必要な差分:")
        lines.extend(f"    - {problem}" for problem in problems)
    elif data["phase"] == "blocked":
        lines.append("  保護対象は正常な状態と一致しています。次の実行系の操作でロックを解除します。")

    return lines


def note_ai_started(pid: int) -> None:
    """run_ai から呼ぶ。AI プロセスの pid をロックへ記録する（強制終了後の生存確認に使う）。"""
    if _ACTIVE_LOCK is not None:
        _ACTIVE_LOCK.note_ai_pid(pid)


# ---------------------------------------------------------------- 仕様 baseline


def spec_stage(config: dict[str, str]) -> str:
    return config.get("spec_stage", "")


def spec_path(root: Path, config: dict[str, str], ctx: dict[str, str]) -> Path | None:
    patterns = expand(config.get("spec_artifact", ""), ctx)
    return root / patterns[0] if patterns else None


def is_manufacturing_stage(config: dict[str, str], stage: str) -> bool:
    """仕様 stage より後の stage は、すべて製造 stage。"""
    stages = split_list(config.get("stages", ""))
    target = spec_stage(config)

    if not target or target not in stages or stage not in stages:
        return False

    return stages.index(stage) > stages.index(target)


def find_spec_approval(root: Path, config: dict[str, str],
                       feature_dir: str,
                       required_spec_hash: str | None = None,
                       ) -> tuple[Path | None, dict[str, str]]:
    """人間が承認済みの仕様 stage 記録を、新しい順に探す。

    ``required_spec_hash`` が指定された場合は、その baseline と一致する承認だけを
    対象にする。承認は「どの 20_spec.md を承認したか」を表すため、最新の記録で
    ある必要はない。内容が一致する承認が1件あればよい。
    """
    stage = spec_stage(config)
    heading = config.get(f"approval_heading_{stage.lower()}", "")

    if not stage or not heading:
        return None, {}

    for path in reversed(list_records(root, feature_dir)):
        front = read_front_matter(path)

        if front.get("gate") != stage or front.get("verdict") != "PASS":
            continue

        if not is_approved(path, heading):
            continue

        if required_spec_hash is not None and front.get("spec_hash", "") != required_spec_hash:
            continue

        return path, front

    return None, {}


def check_spec_baseline(root: Path, config: dict[str, str],
                        ctx: dict[str, str]) -> tuple[bool, str]:
    """製造開始条件（Manufacturing Preflight）を確認する。

    - 仕様レビューが PASS していること
    - 人間の仕様承認があること
    - 承認対象の 20_spec.md と現在の 20_spec.md が同一 baseline であること
    """
    target = spec_path(root, config, ctx)

    if target is None:
        return False, "設定に spec_artifact がありません。"

    if not target.exists():
        return False, f"仕様書が見つかりません: {rel(root, target)}"

    current = file_hash(target)
    record, _ = find_spec_approval(
        root, config, ctx["feature_dir"], required_spec_hash=current,
    )

    if record is not None:
        return True, ""

    # 一致する承認が無い場合だけ、最新の承認済み記録を診断用に確認する。
    # これにより A承認 → B承認 → Aへ戻す、のような場合でも過去のA承認を
    # 正しく利用できる一方、現在の baseline が未承認なら安全側に停止できる。
    latest_approval, front = find_spec_approval(root, config, ctx["feature_dir"])

    if latest_approval is None:
        return False, (
            f"{spec_stage(config)} の人間による仕様承認がありません。\n"
            "仕様をレビューし、Gate記録の承認欄にチェックを入れてから製造を開始してください。"
        )

    approved = front.get("spec_hash", "")

    if not approved:
        return False, (
            f"承認記録に spec_hash がありません: {rel(root, latest_approval)}\n"
            "仕様レビューを実行し直して、承認し直してください。"
        )

    return False, (
        "現在の仕様書に一致する人間承認済み baseline がありません。\n"
        f"  最新の承認記録: {rel(root, latest_approval)}\n"
        f"  承認時: {approved[:12]}\n"
        f"  現在  : {current[:12]}\n"
        "現在の仕様をレビューし、承認してから製造を開始してください。"
    )


# ---------------------------------------------------------------- stage 成果物の baseline


def stage_artifacts(config: dict[str, str], stage: str, ctx: dict[str, str]) -> list[str]:
    """その stage が baseline 化する成果物のパターン。"""
    return expand(config.get(f"stage_{stage.lower()}_artifacts", ""), ctx)


def hash_paths(root: Path, patterns: list[str]) -> str:
    """複数ファイルをまとめた内容ハッシュ。

    パス名も混ぜるため、内容の変更だけでなく追加・削除・改名も検出できる。
    ディレクトリ指定は git が見ているファイルだけを対象にする
    （`__pycache__` のような無視対象を数えない）。
    """
    if not patterns:
        return ""

    names = {name for name in git_files(root) if is_allowed(name, patterns)}

    # 作成直後で git がまだ見ていない明示指定ファイルも拾う
    names.update(
        pattern for pattern in patterns
        if not pattern.endswith("/") and (root / pattern).is_file()
    )

    digest = hashlib.sha256()

    for name in sorted(names):
        digest.update(name.encode("utf-8") + b"\0")

        try:
            digest.update((root / name).read_bytes())
        except OSError:
            digest.update(b"<unreadable>")

        digest.update(b"\0")

    return digest.hexdigest()


def current_artifacts_hash(root: Path, config: dict[str, str], ctx: dict[str, str],
                           stage: str) -> str:
    """その stage の成果物の、現在の内容ハッシュ。

    `spec_hash` と同じ考え方で、runner が計算して Reviewer へ渡し、
    runner が後で再計算して照合する。AIの計算には依存しない。
    """
    return hash_paths(root, stage_artifacts(config, stage, ctx))


def latest_pass_of_stage(root: Path, feature_dir: str, stage: str) -> Path | None:
    for path in reversed(list_records(root, feature_dir)):
        front = read_front_matter(path)
        if front.get("gate") == stage and front.get("verdict") == "PASS":
            return path

    return None


def stage_baseline_state(root: Path, config: dict[str, str], ctx: dict[str, str],
                         stage: str) -> str:
    """その stage の成果物が、PASS 当時から変わっていないか。

    戻り値:
      no_pass  まだ PASS 記録がない
      unknown  判定材料がない（設定なし、または記録に artifacts_hash がない）
      match    PASS 当時と同じ
      changed  PASS 後に変更されている
    """
    if not stage_artifacts(config, stage, ctx):
        return "unknown"

    record = latest_pass_of_stage(root, ctx["feature_dir"], stage)

    if record is None:
        return "no_pass"

    recorded = read_front_matter(record).get("artifacts_hash", "")

    # artifacts_hash を持たない過去の記録は判定できない。安全側に倒すと
    # 既存 feature がすべて停止するため、判定不能として扱い停止しない。
    if not recorded:
        return "unknown"

    return "match" if recorded == current_artifacts_hash(root, config, ctx, stage) else "changed"


def spec_baseline_changed(root: Path, config: dict[str, str], ctx: dict[str, str]) -> bool:
    """人間が承認した仕様が、承認後に変更されているか。

    仕様 stage だけは `artifacts_hash` ではなく既存の spec 承認で判定する。
    baseline を成立させるのは Gate の PASS ではなく人間の承認だからである。
    まだ一度も承認されていない feature は対象外（通常フローの範囲）。
    """
    approval, _ = find_spec_approval(root, config, ctx["feature_dir"])

    if approval is None:
        return False

    ok, _ = check_spec_baseline(root, config, ctx)

    return not ok


def stale_stages(root: Path, config: dict[str, str], ctx: dict[str, str],
                 before: str = "") -> list[str]:
    """通過後に成果物が変更された stage を、stages 順で返す。

    先頭が最も上流の変更点であり、そこから下流はすべて再確認が必要になる。

    ``before`` を指定すると、その stage より前（= 上流）だけを見る。
    「stage X を実行してよいか」は、X が依存する上流だけで決まるためである。
    """
    stages = split_list(config.get("stages", ""))

    if before and before in stages:
        stages = stages[: stages.index(before)]

    stale = []

    for stage in stages:
        if stage == spec_stage(config):
            if spec_baseline_changed(root, config, ctx):
                stale.append(stage)
        elif stage_baseline_state(root, config, ctx, stage) == "changed":
            stale.append(stage)

    return stale


def missing_upstream(root: Path, config: dict[str, str], ctx: dict[str, str],
                     stage: str) -> list[str]:
    """stage より上流で、まだ通過していない Gate（F-01）。

    - 仕様 stage は、人間の承認済みの記録があることを通過とみなす
    - それ以外は、PASS 記録があることを通過とみなす
    - PASS 記録がない（no_pass）は未通過。artifacts_hash のない旧形式の PASS（unknown）は通過
    """
    stages = split_list(config.get("stages", ""))

    if stage not in stages:
        return []

    missing = []

    for upstream in stages[: stages.index(stage)]:
        if upstream == spec_stage(config):
            approval, _ = find_spec_approval(root, config, ctx["feature_dir"])
            if approval is None:
                missing.append(upstream)
        elif latest_pass_of_stage(root, ctx["feature_dir"], upstream) is None:
            missing.append(upstream)

    return missing


def report_missing_upstream(root: Path, config: dict[str, str], ctx: dict[str, str],
                            stage: str) -> bool:
    """上流の Gate が未通過なら、理由を示して True を返す（記録は作らない）。"""
    missing = missing_upstream(root, config, ctx, stage)

    if not missing:
        return False

    show(f"{stage} より上流の Gate を通過していません: {', '.join(missing)}")
    show("必要な工程を飛ばさないため、停止します（記録は作りません）。")
    show(f"  上流から実行し直してください。例: --rework {missing[0]}")
    return True


def describe_stale(config: dict[str, str], stale: list[str]) -> list[str]:
    """stale 検出時に人間へ出す案内。runner は自動で再開しない。"""
    stages = split_list(config.get("stages", ""))
    head = stale[0]
    downstream = stages[stages.index(head) + 1:] if head in stages else []

    lines = [
        "通過済み stage の成果物が、その stage の判定後に変更されています。",
        f"  変更が検出された stage: {', '.join(stale)}",
    ]

    if downstream:
        lines.append(f"  再確認が必要な下流 stage: {', '.join(downstream)}")

    lines += [
        "",
        "古い判定を完成扱いにしないため、ここで停止します。",
        "どちらで再開するかは人間が決めてください。",
    ]

    if head == spec_stage(config):
        # 仕様 stage は再レビューのあと、人間の再承認が必要になる
        lines += [
            "  仕様を人間が直した場合     : --spec-review（そのあと人間が承認し直す）",
            f"  AIに作り直させる場合       : --rework {head}",
        ]
    else:
        lines += [
            f"  成果物を人間が直した場合   : --review-current {head}",
            f"  AIに作り直させる場合       : --rework {head}",
        ]

    return lines


# ---------------------------------------------------------------- 状態解決


class Action:
    """次にすべきこと。

    kind:
      run          Worker → Reviewer を1往復する
      fix          Worker(mode=fix) → Reviewer を1往復する
      retry        BLOCKED からの明示的な再試行。Worker → Reviewer を1往復する
      rework       通過済み stage の明示的なやり直し。Worker → Reviewer を1往復する
      review_note  Worker を動かさず、人間コメントつきで Reviewer だけ起動する
      review_only  Worker を動かさず、現在の成果物を Reviewer だけで見直す
      await_human  人間の承認待ちで停止する
      done         完了
      stop         BLOCKED が記録済み。報告して停止する（--retry-blocked で再試行）
      error        runner が継続を禁止した。BLOCKED記録を新規作成して停止する

    `retry` は resolve_action からは返らない。人間が --retry-blocked を
    明示したときだけ resolve_retry_action が組み立てる。
    """

    def __init__(self, kind: str, stage: str = "", record: Path | None = None, note: str = ""):
        self.kind = kind
        self.stage = stage
        self.record = record
        self.note = note

    def __repr__(self) -> str:
        return f"Action({self.kind}, stage={self.stage!r})"


def is_note_processed(root: Path, feature_dir: str, record: Path) -> bool:
    """その記録の人間コメントが、既に別の記録として処理済みかどうか。

    確定済み記録を書き換えずに処理済みを判定するため、後続記録の
    `triggered_by_record` が自分を指しているかで判断する。
    """
    for path in list_records(root, feature_dir):
        if path == record:
            continue

        referenced = read_front_matter(path).get("triggered_by_record", "")

        if referenced and Path(referenced).name == record.name:
            return True

    return False


def pending_human_note(root: Path, config: dict[str, str], feature_dir: str,
                       record: Path) -> str:
    """未処理の人間コメントを返す。なければ空文字。"""
    note = read_human_note(record, config.get("human_note_heading", ""))

    if not note:
        return ""

    return "" if is_note_processed(root, feature_dir, record) else note


def is_upstream(stages: list[str], target: str, gate: str) -> bool:
    """target が gate より厳密に上流の stage か。"""
    return target in stages and gate in stages and stages.index(target) < stages.index(gate)


def current_position(root: Path, config: dict[str, str], feature_dir: str) -> str:
    """現在位置 = 通常の実行で次に扱う stage。完了後は最後の stage。決められなければ空。"""
    stages = split_list(config.get("stages", ""))
    action = resolve_action(root, config, feature_dir)

    return action.stage if action.stage in stages else ""


def position_problem(root: Path, config: dict[str, str], feature_dir: str,
                     option: str, stage: str) -> str:
    """明示操作で、現在位置より下流の stage を指定していないか。

    下流を指定すると、必要な Gate や人間の承認を経ずに先へ進めてしまう。
    """
    stages = split_list(config.get("stages", ""))
    position = current_position(root, config, feature_dir)

    if not position:
        return f"{option} を受け付けません。現在位置（次に扱う stage）を決められません。"

    if stages.index(stage) > stages.index(position):
        return (
            f"{option} {stage} は受け付けません。現在位置（{position}）より下流の stage です。\n"
            f"必要な Gate や人間の承認を経ずに先へ進めないため、{position} 以前の stage を指定してください。"
        )

    return ""


def resolve_action(root: Path, config: dict[str, str], feature_dir: str) -> Action:
    """全stage横断で最新の Gate記録から、次にすべきことを決める。"""
    stages = split_list(config.get("stages", ""))

    if not stages:
        raise SystemExit("設定に stages がありません。")

    record = latest_record(root, feature_dir)

    if record is None:
        return Action("run", stages[0])

    front = read_front_matter(record)
    verdict = front.get("verdict", "")
    gate = front.get("gate", "")

    if verdict == "IN_PROGRESS":
        if gate not in stages:
            return Action("error", gate, record, f"gate が不正です: {gate!r}")
        return Action("fix", gate, record)

    if verdict == "RETURN":
        target = front.get("return_to", "")
        if not is_upstream(stages, target, gate):
            # 自分自身・下流への RETURN は、必要な工程を飛ばすことになる
            return Action(
                "error", gate, record,
                f"return_to が不正です（現在の gate より上流の stage が必要）: "
                f"gate={gate!r} return_to={target!r}",
            )
        return Action("run", target, record)

    if verdict == "BLOCKED":
        return Action("stop", gate, record, front.get("blocked_reason", ""))

    if verdict == "PASS":
        if gate not in stages:
            return Action("error", gate, record, f"gate が不正です: {gate!r}")

        human_gates = split_list(config.get("human_gates", ""))

        if gate in human_gates:
            # 未処理の人間コメントは、承認待ちより先に処理する
            note = pending_human_note(root, config, feature_dir, record)

            if note:
                return Action("review_note", gate, record, note)

            heading = config.get(f"approval_heading_{gate.lower()}", "")

            if not heading:
                return Action(
                    "error", gate, record,
                    f"{gate} は human_gates に含まれますが approval_heading_{gate.lower()} がありません",
                )

            if not is_approved(record, heading):
                return Action("await_human", gate, record)

        index = stages.index(gate)

        if index == len(stages) - 1:
            return Action("done", gate, record)

        return Action("run", stages[index + 1], record)

    return Action("error", gate, record, f"verdict が不正です: {verdict!r}")


def count_returns_to(root: Path, feature_dir: str, stage: str) -> int:
    count = 0

    for path in list_records(root, feature_dir):
        front = read_front_matter(path)
        if front.get("verdict") == "RETURN" and front.get("return_to") == stage:
            count += 1

    return count


# ---------------------------------------------------------------- モデル選択

DIFFICULTY_OFFSETS = {"easy": -1, "normal": 0, "hard": 1}
DEFAULT_DIFFICULTY = "normal"
DEFAULT_BASE_LEVEL = 2
LEVEL_CLASSES = {1: "cheap", 2: "standard", 3: "strong"}
MODEL_CLASSES = ("cheap", "standard", "strong")


def feature_difficulty(root: Path, config: dict[str, str], ctx: dict[str, str]) -> str:
    """承認済み仕様 stage の Gate記録から feature 難易度を読む。

    判定するのは仕様レビューの Reviewer で、runner は読むだけ。
    値を持たない Gate記録は `normal` として扱う（従来の記録を壊さない）。
    """
    target = spec_path(root, config, ctx)

    if target is None or not target.exists():
        return DEFAULT_DIFFICULTY

    _, front = find_spec_approval(
        root, config, ctx["feature_dir"], required_spec_hash=file_hash(target),
    )
    value = front.get("feature_difficulty", "")

    return value if value in DIFFICULTY_OFFSETS else DEFAULT_DIFFICULTY


def base_level(config: dict[str, str], prompt: str) -> int:
    """プロンプト1本の基礎レベル。

    設定が無い場合は既定値を使い、実行は止めない。設定漏れはテストで検出する。
    """
    try:
        return int(config.get(f"base_level_{Path(prompt).stem}", ""))
    except ValueError:
        return DEFAULT_BASE_LEVEL


def prompts_base_level(config: dict[str, str], prompts: str) -> int:
    """1回の起動で複数プロンプトを使う場合は、最も高いものに合わせる。"""
    levels = [base_level(config, item) for item in split_list(prompts)]

    return max(levels) if levels else DEFAULT_BASE_LEVEL


def level_class(level: int) -> str:
    return LEVEL_CLASSES[min(3, max(1, level))]


def actual_model(config: dict[str, str], model_class: str) -> str:
    """モデルクラス -> 実モデル。未設定（プレースホルダ）なら空文字。"""
    value = config.get(f"model_{model_class}", "")

    return "" if is_placeholder(value) else value


def tiers_module():
    """多段階レビューの部品（tools/review_tiers.py）。使う設定があるときだけ読み込む。"""
    import review_tiers

    return review_tiers


def stage_tiers(config: dict[str, str], stage: str) -> list[str]:
    """その stage の多段階レビューの段階。未設定なら空（従来方式。部品も読み込まない）。"""
    if not config.get(f"review_tiers_{stage.lower()}", ""):
        return []

    return tiers_module().tiers_for(config, stage)


def run_log_on(config: dict[str, str]) -> bool:
    """実行ログ（gates/tiers/runs.jsonl）を、多段階でない stage でも書く設定か。"""
    return config.get("run_log", "").lower() == "on"


def select_model_classes(root: Path, config: dict[str, str], ctx: dict[str, str],
                         stage: str, model_class: str) -> dict:
    """Worker と Reviewer のモデルクラスを決める。

    方式は2つだけ。
      `--model-class` があれば manual、なければ auto（feature難易度 + 基礎レベル）。
    """
    worker_prompts = config.get(f"stage_{stage.lower()}_prompts", "")

    # 仕様 stage を実行する時点では、難易度はまだ確定していない。
    # 選択には normal を使い、判定そのものは、この stage の Reviewer が行う。
    at_spec_stage = stage == spec_stage(config)
    difficulty = (
        DEFAULT_DIFFICULTY if at_spec_stage else feature_difficulty(root, config, ctx)
    )

    setup = {
        "feature_difficulty": difficulty,
        # 仕様 stage では Reviewer が判定するため、渡す値は空にする。
        "recorded_difficulty": "" if at_spec_stage else difficulty,
        "worker_prompts": worker_prompts,
        "reviewer_prompts": REVIEWER_PROMPT,
        "worker_base": prompts_base_level(config, worker_prompts),
        "reviewer_base": base_level(config, REVIEWER_PROMPT),
    }

    if model_class:
        setup.update(model_selection="manual",
                     worker_class=model_class, reviewer_class=model_class)
    else:
        offset = DIFFICULTY_OFFSETS[difficulty]
        setup.update(
            model_selection="auto",
            worker_class=level_class(setup["worker_base"] + offset),
            reviewer_class=level_class(setup["reviewer_base"] + offset),
        )

    return setup


# ---------------------------------------------------------------- 起動


def build_worker_instruction(stage: str, mode: str, ctx: dict[str, str],
                             allowed: list[str], record: Path | None,
                             root: Path, config: dict[str, str],
                             model_class: str, findings: Path | None = None) -> str:
    """Worker への指示文。

    ``findings`` は、多段階レビューの前段（機械チェック・事前レビュー）の段階記録。
    指定された場合は、Gate記録ではなく、この記録の指摘を修正させる。
    """
    prompts = config.get(f"stage_{stage.lower()}_prompts", "")

    lines = [
        f"{WORKER_PROMPT} を参照してください。",
        "",
        f"stage: {stage}",
        f"mode: {mode}",
        f"対象機能フォルダ: {ctx['feature_dir']}/",
        f"コマンド/アプリ名: {ctx['app']}",
        f"対象機能名: {ctx['feature']}",
        f"実装ファイル: src/{ctx['app']}/features/{ctx['feature']}.py",
        f"テストファイル: tests/{ctx['app']}/features/test_{ctx['feature']}.py",
        f"委譲する個別プロンプト: {prompts}",
        f"変更してよいファイル: {', '.join(allowed)}",
        f"使用モデル区分: {model_class}",
    ]

    if findings is not None:
        lines.append(f"指摘記録ファイル: {rel(root, findings)}")
    elif record is not None:
        lines.append(f"Gate記録ファイル: {rel(root, record)}")

    lines.append("補足条件: なし")

    return "\n".join(lines)


def build_reviewer_instruction(stage: str, ctx: dict[str, str], record: Path,
                               root: Path, seq: int, causality: dict[str, str],
                               violations: list[str], human_note: str,
                               config: dict[str, str], setup: dict, mode: str,
                               spec_hash: str = "",
                               artifacts_hash: str = "",
                               approval_items_hash: str = "",
                               extra_lines: list[str] | None = None) -> str:
    """Reviewer への指示文。``extra_lines`` は多段階レビューの stage でだけ渡す行。"""
    lines = [
        f"{REVIEWER_PROMPT} を参照してください。",
        "",
        f"stage: {stage}",
        f"mode: {mode}",
        f"spec_hash: {spec_hash}",
        f"artifacts_hash: {artifacts_hash}",
        f"approval_items_hash: {approval_items_hash}",
        f"対象機能フォルダ: {ctx['feature_dir']}/",
        f"コマンド/アプリ名: {ctx['app']}",
        f"対象機能名: {ctx['feature']}",
        f"Gate記録ファイル: {rel(root, record)}",
        f"run_seq: {seq}",
        f"triggered_by: {causality['triggered_by']}",
        f"triggered_by_record: {causality['triggered_by_record']}",
        f"supersedes: {causality['supersedes']}",
        f"human_gate: {'yes' if setup['human_gate'] else 'no'}",
        f"review_independence: {config.get('review_independence', 'separate_context')}",
        f"feature_difficulty: {setup['recorded_difficulty']}",
        f"worker_model_class: {setup['worker_class']}",
        f"reviewer_model_class: {setup['reviewer_class']}",
        f"model_selection: {setup['model_selection']}",
        f"guard_violations: {', '.join(violations) if violations else 'なし'}",
        f"human_note: {human_note}",
        *(extra_lines or []),
        "補足条件: なし",
    ]

    return "\n".join(lines)


def build_argv(config: dict[str, str], instruction: str, model: str,
               session_id: str = "") -> list[str]:
    """カンマ区切りの argv テンプレートを展開する。shell を経由しない。

    `{session_id}` は、起動ごとの識別子（UUID）に置き換える。AI CLI のセッション記録と
    実行ログを突き合わせて、費用を集計するために使う。テンプレートに無ければ何もしない。
    """
    template = config.get("ai_command", "")

    if is_placeholder(template):
        raise SystemExit(
            f"ai_command が設定されていません。{CONFIG_DOC} または {LOCAL_OVERRIDE} に記入してください。"
        )

    argv = []
    for item in template.split(","):
        item = item.strip()
        if not item:
            continue
        if "{session_id}" in item:
            session_id = session_id or str(uuid.uuid4())
            item = item.replace("{session_id}", session_id)

        argv.append(item.replace("{instruction}", instruction).replace("{model}", model))

    return argv


def run_ai(root: Path, argv: list[str]) -> int:
    """AI CLI を起動し、終了を待つ。

    起動した pid はロックへ記録する（runner が強制終了された後の生存確認に使う）。
    Ctrl-C のあと AI の終了を確認できた場合は 130 を返す（書かれた記録を受け入れない）。
    終了を確認できない場合は KeyboardInterrupt を送出する（ロックは phase: ai のまま残る）。
    """
    try:
        process = subprocess.Popen(argv, cwd=root)
    except OSError as error:
        show(f"  AI CLI を起動できません: {error}")
        return 127

    note_ai_started(process.pid)

    try:
        return process.wait()
    except KeyboardInterrupt:
        try:
            process.wait(timeout=AI_STOP_WAIT)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            raise KeyboardInterrupt from None
        return 130


# ---------------------------------------------------------------- 表示


def show(text: str = "") -> None:
    print(text)


def summarize(root: Path, record: Path) -> str:
    front = read_front_matter(record)

    seq = front.get("run_seq", "?")
    gate = front.get("gate", "?")
    verdict = front.get("verdict", "?")
    next_step = front.get("next_step", "")

    head = f"[{seq}] {gate:<4} {verdict}"
    if next_step:
        head += f" / {next_step}"

    detail = (
        f"       FINDING {front.get('findings_total', '?')}件"
        f"（未解決 {front.get('findings_open', '?')}）"
        f"  収束 {front.get('review_rounds', '?')}ラウンド"
    )

    viewpoint_total = front.get("viewpoint_total", "")
    if viewpoint_total:
        detail += f"  観点 {front.get('viewpoint_covered', '?')}/{viewpoint_total}"

    return f"{head}\n{detail}\n       記録: {rel(root, record)}"


def cmd_status(root: Path, config: dict[str, str], ctx: dict[str, str]) -> int:
    feature_dir = ctx["feature_dir"]
    lock_lines = describe_lock(root)
    name_problems = record_name_problems(root, feature_dir)

    if lock_lines or name_problems:
        # 読み取り専用。ロックの解除も記録の作成もしない。
        # 検証されていない記録が残っている可能性があるため、承認や baseline の詳細は表示しない。
        show(f"feature: {ctx['app']}/{ctx['feature']}")
        show(f"記録数: {len(list_records(root, feature_dir))}")
        show()
        for line in lock_lines:
            show(line)
        for problem in name_problems:
            show(f"Gate記録の問題: {problem}")
        show()
        show("次の動作: 停止（上記を解消するまで、実行系の操作は受け付けません）")
        return 0

    action = resolve_action(root, config, feature_dir)
    record = latest_record(root, feature_dir)
    spec_preflight_ok: bool | None = None

    show(f"feature: {ctx['app']}/{ctx['feature']}")
    show(f"記録数: {len(list_records(root, feature_dir))}")

    if record is None:
        show("最新記録: なし（未着手）")
    else:
        show("最新記録:")
        show(summarize(root, record))

    show()
    show("仕様 baseline:")

    target = spec_path(root, config, ctx)

    if target is None or not target.exists():
        show(f"  仕様書なし（{rel(root, target) if target else 'spec_artifact 未設定'}）")
    else:
        current = file_hash(target)
        approved_record, _ = find_spec_approval(
            root, config, feature_dir, required_spec_hash=current,
        )
        if approved_record is None:
            approved_record, _ = find_spec_approval(root, config, feature_dir)
        ok, detail = check_spec_baseline(root, config, ctx)
        spec_preflight_ok = ok

        show(f"  仕様書: {rel(root, target)}（{current[:12]}...）")
        show(f"  人間の仕様承認: {rel(root, approved_record) if approved_record else 'なし'}")
        show(f"  製造開始条件: {'満たしている' if ok else '満たしていない'}")

        if not ok:
            for line in detail.splitlines():
                show(f"    {line}")

    show()
    show("stage 成果物の baseline:")

    labels = {
        "match": "通過時と同じ",
        "changed": "**通過後に変更あり**",
        "no_pass": "まだ PASS 記録がない",
        "unknown": "判定不能（記録に artifacts_hash がない、または未設定）",
    }

    for stage in split_list(config.get("stages", "")):
        if stage == spec_stage(config):
            # 仕様 stage は人間の承認が baseline を決めるため、上の仕様 baseline で判定する
            show(f"  {stage:<4} 上記の仕様 baseline で判定")
            continue

        state = stage_baseline_state(root, config, ctx, stage)
        show(f"  {stage:<4} {labels[state]}")

    show()
    show(f"モデル選択: auto（feature_difficulty="
         f"{feature_difficulty(root, config, ctx)}）")

    if any(config.get(f"review_tiers_{stage.lower()}", "")
           for stage in split_list(config.get("stages", ""))):
        tier_lines = tiers_module().describe_tiers(config)

        if tier_lines:
            show()
            show("多段階レビュー:")
            for line in tier_lines:
                show(line)

    stale = stale_stages(root, config, ctx)

    show()
    if (
        action.kind == "run"
        and action.stage
        and is_manufacturing_stage(config, action.stage)
        and spec_preflight_ok is False
    ):
        # 製造の手前で止まる場合は、既存の Manufacturing Preflight の説明を優先する
        show(f"次の動作: Manufacturing Preflight で停止 (stage={action.stage})")
    elif action.kind in ("done", "await_human") and missing_upstream(root, config, ctx, action.stage):
        show(f"次の動作: 上流の Gate が未通過のため停止 "
             f"({', '.join(missing_upstream(root, config, ctx, action.stage))})")
    elif stale:
        show(f"次の動作: 通過済み成果物の変更を検出したため停止 ({', '.join(stale)})")
        for line in describe_stale(config, stale)[1:]:
            show(line)
    else:
        show(f"次の動作: {action.kind}" + (f" (stage={action.stage})" if action.stage else ""))

    if action.note:
        show(f"理由: {action.note}")

    if action.kind == "stop":
        show()
        show("BLOCKED は自動では再開しません。"
             "原因を解消したうえで --retry-blocked を明示してください。")
        for line in tier_stop_note(action):
            show(line)

    if action.kind == "await_human" and action.stage == spec_stage(config):
        show()
        show("仕様承認待ちです。Gate記録の承認欄にチェックを入れると製造へ進みます。")
        show("仕様を修正した場合は、--spec-review で再レビューしてから承認してください。")

    return 0


def cmd_history(root: Path, ctx: dict[str, str]) -> int:
    records = list_records(root, ctx["feature_dir"])

    # 読み取り専用。ロックが残っていれば、その状態を先に示す
    for line in describe_lock(root):
        show(line)

    for problem in record_name_problems(root, ctx["feature_dir"]):
        show(f"Gate記録の問題: {problem}")

    if not records:
        show("Gate記録がありません。")
        return 0

    show(f"feature: {ctx['app']}/{ctx['feature']}")
    show()

    for path in records:
        front = read_front_matter(path)
        seq = front.get("run_seq", path.name.split("_", 1)[0])
        gate = front.get("gate", "?")
        verdict = front.get("verdict", "?")

        line = f"{seq:>4}  {gate:<4}  {verdict}"

        if verdict == "RETURN":
            line += f" → {front.get('return_to', '?')}"
        elif verdict == "BLOCKED":
            line += f" ({front.get('blocked_reason', '')})"

        show(line)

        spec = front.get("spec_hash", "")
        if spec:
            show(f"          spec {spec[:12]}...")

        triggered = front.get("triggered_by_record", "")
        if triggered:
            show(f"          ← {triggered} による再実行")

        supersedes = front.get("supersedes", "")
        if supersedes:
            show(f"          ← {supersedes} を置き換え")

        show(f"          {path.name}")

        if (path.parent / "tiers").is_dir():
            try:
                attempt = int(str(seq))
            except ValueError:
                continue
            for tier_line in tiers_module().describe_attempt(root, ctx, attempt):
                show(tier_line)

    return 0


# ---------------------------------------------------------------- 実行


def last_record_of_stage(root: Path, feature_dir: str, stage: str) -> str:
    """その stage の直近の確定記録のパス（supersedes 用）。"""
    for path in reversed(list_records(root, feature_dir)):
        front = read_front_matter(path)
        if front.get("gate") == stage and front.get("verdict") in TERMINAL_VERDICTS:
            return rel(root, path)

    return ""


def compute_causality(root: Path, feature_dir: str, stage: str,
                      previous: Path | None, kind: str) -> dict[str, str]:
    """新しい Gate記録の因果情報を決める。

    runner の分岐には使わない。人間が「どの指摘でどこへ戻ったか」を
    追跡するための情報。
    """
    empty = {"triggered_by": "INITIAL", "triggered_by_record": "", "supersedes": ""}

    if previous is None:
        return empty

    if kind == "review_note":
        return {
            "triggered_by": "HUMAN_NOTE",
            "triggered_by_record": rel(root, previous),
            "supersedes": "",
        }

    if kind == "review_only":
        return {
            "triggered_by": "MANUAL",
            "triggered_by_record": "",
            "supersedes": last_record_of_stage(root, feature_dir, stage),
        }

    if kind == "retry":
        return {
            "triggered_by": "RETRY_BLOCKED",
            "triggered_by_record": rel(root, previous),
            "supersedes": "",
        }

    if kind == "rework":
        return {
            "triggered_by": "REWORK",
            "triggered_by_record": "",
            "supersedes": last_record_of_stage(root, feature_dir, stage),
        }

    if read_front_matter(previous).get("verdict") == "RETURN":
        return {
            "triggered_by": "RETURN",
            "triggered_by_record": rel(root, previous),
            "supersedes": last_record_of_stage(root, feature_dir, stage),
        }

    return empty


def write_runner_record(root: Path, ctx: dict[str, str], stage: str, reason: str,
                        detail: str, previous: Path | None,
                        violations: list[str] | None = None,
                        setup: dict | None = None,
                        lock: "RunnerLock | None" = None,
                        restore: list[str] | None = None,
                        extra: dict | None = None) -> Path:
    """runner 自身が処理継続を禁止した場合の BLOCKED記録を新規作成する。

    画面ではなくファイルが正式記録であるため、runner が止めた場合も記録を残す。
    既存の確定記録は書き換えない。

    ``lock`` がある場合は、ロックへ登録してから書く（中断の区別のため）。
    ``restore`` は、元の状態へ戻すまで再開できない保護対象の差分（証跡）。
    ``extra`` は、front matter に追加する項目（多段階レビューの前段での停止の内訳など）。
    """
    record = new_record_path(root, ctx["feature_dir"], stage)
    record.parent.mkdir(parents=True, exist_ok=True)

    seq = int(record.name.split("_", 1)[0])
    stamp = now().isoformat(timespec="seconds")
    selection = setup or {}

    front = {
        "schema": "gate_record/v2",
        "feature": f"{ctx['app']}/{ctx['feature']}",
        "gate": stage,
        "run_seq": seq,
        "mode": "auto",
        "recorded_by": "runner",
        "verdict": "BLOCKED",
        "next_step": "STOP",
        "return_to": "",
        "blocked_reason": reason,
        "triggered_by": "RUNNER",
        "triggered_by_record": rel(root, previous) if previous else "",
        "supersedes": "",
        "started_at": stamp,
        "finished_at": stamp,
        "review_rounds": 0,
        "findings_total": 0,
        "findings_open": 0,
        "guard_violations": len(violations or []),
        "req_total": "",
        "req_covered": "",
        "viewpoint_total": "",
        "viewpoint_covered": "",
        "review_independence": "",
        "feature_difficulty": selection.get("recorded_difficulty", ""),
        "worker_model_class": selection.get("worker_class", ""),
        "reviewer_model_class": selection.get("reviewer_class", ""),
        "model_selection": selection.get("model_selection", ""),
        "artifacts": "",
        "human_decision_required": 1,
    }
    front.update(extra or {})

    lines = ["---"]
    lines.extend(f"{key}: {value}" for key, value in front.items())
    lines += [
        "---",
        "",
        f"# Gate記録（runner による停止） — {stage}",
        "",
        "## 判定サマリ",
        "",
        "| 項目 | 値 |",
        "|---|---|",
        f"| stage | {stage} |",
        "| verdict | BLOCKED |",
        "| next_step | STOP |",
        f"| blocked_reason | {reason} |",
        "| 記録者 | runner |",
        "",
        "**この記録は runner が作成しました。** AIレビューの結果ではなく、"
        "runner が処理の継続を禁止したことを示します。",
        "",
        "## 停止の理由",
        "",
        detail,
        "",
        "## 変更範囲のガード",
        "",
    ]

    if violations:
        lines.extend(f"- {path}" for path in violations)
    else:
        lines.append("- 該当なし")

    if restore:
        lines += [
            "",
            "## 保護対象の復元",
            "",
            "**次の保護対象を元の状態へ戻すまで、runner は再開しません**（`--retry-blocked` などを含む）。",
            "runner は自動で巻き戻しません。手順は `docs/rules/project/70_feature_loop.md`"
            "「保護対象と runner ロック」を参照してください。",
            "",
        ]
        lines.extend(f"- {item}" for item in restore)

    lines += [
        "",
        "## 人間確認欄",
        "",
        "今回は対象外（runner による停止のため、AIレビューを実施していません）。",
        "",
        "## 作業後報告",
        "",
        "- runner が停止したため、この stage のAIレビューは実施していません。",
        "- 原因を解消したうえで、runner を再実行してください。",
        "- **この記録は変更しません。再実行時は新しい記録が作成されます。**",
    ]

    text = "\n".join(lines) + "\n"

    if lock is not None:
        lock.write_record(record, text, stage)
    else:
        record.write_text(text, encoding="utf-8")

    return record


def stage_setup(root: Path, config: dict[str, str], ctx: dict[str, str], stage: str,
                model_class: str = "") -> dict:
    key = stage.lower()

    worker_allowed = expand(config.get(f"stage_{key}_worker", ""), ctx)
    reviewer_allowed = expand(config.get(f"stage_{key}_reviewer", ""), ctx)

    if not worker_allowed or not reviewer_allowed:
        raise SystemExit(f"stage_{key}_worker / stage_{key}_reviewer が設定にありません。")

    setup = select_model_classes(root, config, ctx, stage, model_class)
    setup.update({
        "worker_allowed": worker_allowed,
        "reviewer_allowed": reviewer_allowed,
        "worker_model": actual_model(config, setup["worker_class"]),
        "reviewer_model": actual_model(config, setup["reviewer_class"]),
        "human_gate": stage in split_list(config.get("human_gates", "")),
    })

    return setup


def run_tracked(root: Path, argv: list[str], lock: "RunnerLock | None", stage: str,
                record: Path, call=None) -> dict:
    """AI プロセスを1回実行し、前後の差分を返す。

    - 起動前に保護対象の写しをロックへ残し、phase: ai にする
    - 終了コードに関係なく、変更範囲と保護対象の差分を確認する（異常終了でも見逃さない）
    - AI の終了を確認できない中断では、interrupted を返す（ロックは phase: ai のまま）

    ``call`` を渡した場合は、AI CLI の代わりにその関数を実行する（終了コードを返す関数）。
    runner 自身が、AI の作った成果物（feature のテストコード）を実行する場合に使う。
    AI の実行と同じ追跡・保護を適用するため、別の仕組みを作らずにここを通す。
    """
    contents = read_protected(root)

    if lock is not None:
        lock.begin_ai(stage, record, contents)

    before = snapshot(root)

    try:
        code = run_ai(root, argv) if call is None else call()
    except KeyboardInterrupt:
        who = "AI プロセス" if call is None else "実行していたプロセス（feature のテスト）"
        show(f"  中断されました。{who}の終了を確認できないため、ロックを残して停止します。")
        show(f"  {who}が終了したことを確認してから、runner を再実行してください。")
        if lock is not None:
            lock.end_ai()
        return {"interrupted": True}

    after = snapshot(root)
    before_manifest = manifest_of(contents)
    after_manifest = manifest_of(read_protected(root))
    tampered = False

    if lock is not None:
        lock.end_ai()
        tampered = lock.tampered()

        if tampered:
            show(f"  runner ロック（{LOCK_DIR}/）が AI の実行中に変更されました。runner の記憶から書き戻します。")

            if not lock.rewrite_from_memory():
                # 別の runner が取得したロック、または所有権を確認できないロックには触れない
                return {"interrupted": False, "lock_lost": True}

    return {
        "interrupted": False,
        "code": code,
        "changed": diff_snapshots(before, after),
        "protected": changed_paths(before_manifest, after_manifest),
        "before_manifest": before_manifest,
        "after_manifest": after_manifest,
        "lock_tampered": tampered,
    }


def lock_lost(result: dict) -> bool:
    """AI の実行中にロックが削除され、別の runner が取得した（または所有権を確認できない）。

    この runner は、別の runner の状態を上書きしないよう、何も書かずに停止する。
    """
    if not result.get("lock_lost"):
        return False

    show("runner ロックが AI の実行中に削除され、別の runner が取得したか、所有権を確認できません。")
    show("  別の runner の状態を上書きしないため、記録もロックも書かずに停止します。")
    show("  保護対象（Gate記録・制御系ファイル）の状態を、人間が確認してください。")
    return True


def run_worker(root: Path, config: dict[str, str], ctx: dict[str, str], stage: str,
               mode: str, record: Path, setup: dict,
               lock: "RunnerLock | None" = None,
               findings: Path | None = None, log=None, purpose: str = "") -> dict:
    """Worker を別プロセスで起動し、実行前後の差分でガードする。

    Worker は保護対象（Gate記録・段階記録・制御系ファイル）をどれも変更できない。
    ``log`` がある場合は、起動の前に実行ログへ開始を書く（中断されても回数に残る）。
    """
    instruction = build_worker_instruction(
        stage, mode, ctx, setup["worker_allowed"], record if mode == "fix" else None,
        root, config, setup["worker_class"], findings,
    )
    entry = None

    if log is not None:
        entry = log.start("worker", purpose or ("fix_full" if mode == "fix" else "create"),
                          setup["worker_class"], setup["worker_model"])

    argv = build_argv(config, instruction, setup["worker_model"],
                      entry["session_id"] if entry else "")

    show(f"Worker   {stage} mode={mode} class={setup['worker_class']}"
         + (f" 指摘={rel(root, findings)}" if findings is not None else ""))

    result = run_tracked(root, argv, lock, stage, record)

    if entry is not None:
        log.finish_after_ai(entry, result)

    if result["interrupted"] or result.get("lock_lost"):
        return result

    if result["code"] != 0:
        show(f"  Worker が異常終了しました（exit={result['code']}）")

    violations = set(check_guard(result["changed"], setup["worker_allowed"]))
    violations.update(result["protected"])
    result["violations"] = sorted(violations)

    if result["lock_tampered"]:
        result["violations"].append(f"{LOCK_DIR}/")

    if result["violations"]:
        show(f"  範囲外の変更を検出: {len(result['violations'])}件")
        for path in result["violations"]:
            show(f"    - {path}")

    return result

def current_spec_hash(root: Path, config: dict[str, str], ctx: dict[str, str],
                      stage: str) -> str:
    """仕様 stage のときだけ、現在の仕様書のハッシュを返す。

    ハッシュは runner が計算する。Reviewer は転記するだけで、
    製造開始時に runner が再計算して照合する（AIの計算に依存しない）。
    """
    if stage != spec_stage(config):
        return ""

    target = spec_path(root, config, ctx)

    return file_hash(target) if target and target.exists() else ""


def expected_hashes(root: Path, config: dict[str, str], ctx: dict[str, str],
                    stage: str, setup: dict) -> dict[str, str]:
    """Reviewer の起動直前に runner が計算し、Reviewer へ渡す値（V8・V10 の照合に使う）。"""
    return {
        "spec_hash": current_spec_hash(root, config, ctx, stage),
        "artifacts_hash": current_artifacts_hash(root, config, ctx, stage),
        "approval_items_hash": (
            template_approval_hash(root, config, stage) if setup["human_gate"] else ""
        ),
    }


def run_reviewer(root: Path, config: dict[str, str], ctx: dict[str, str], stage: str,
                 record: Path, seq: int, causality: dict[str, str], setup: dict,
                 violations: list[str], human_note: str,
                 review_mode: str, expected: dict[str, str] | None = None,
                 lock: "RunnerLock | None" = None,
                 log=None, extra_lines: list[str] | None = None,
                 log_fields: dict | None = None) -> dict:
    """Reviewer を別プロセスで起動する。成果物は変更しない。

    変更してよいのは指定された Gate記録1件（CP3 では 25_review_result.md も）だけ。
    それ以外の保護対象の変更は、すべて範囲外として扱う。
    """
    record.parent.mkdir(parents=True, exist_ok=True)
    expected = expected or expected_hashes(root, config, ctx, stage, setup)

    instruction = build_reviewer_instruction(
        stage, ctx, record, root, seq, causality, violations, human_note,
        config, setup, review_mode,
        expected["spec_hash"], expected["artifacts_hash"], expected["approval_items_hash"],
        extra_lines,
    )
    entry = None

    if log is not None:
        entry = log.start("full_reviewer", "full_review",
                          setup["reviewer_class"], setup["reviewer_model"], **(log_fields or {}))

    argv = build_argv(config, instruction, setup["reviewer_model"],
                      entry["session_id"] if entry else "")

    show(f"Reviewer {stage} class={setup['reviewer_class']}")

    result = run_tracked(root, argv, lock, stage, record)

    if entry is not None:
        # 指定した Gate記録は Reviewer が書くもの。それ以外の保護対象が変わっていれば書かない
        result["log_entry"] = entry if log.finish_after_ai(
            entry, result, own=[rel(root, record)]) else None

    if result["interrupted"] or result.get("lock_lost"):
        return result

    if result["code"] != 0:
        show(f"  Reviewer が異常終了しました（exit={result['code']}）")

    record_rel = rel(root, record)
    own = set(check_guard(result["changed"], setup["reviewer_allowed"]))
    own.update(path for path in result["protected"] if path != record_rel)
    result["violations"] = sorted(own)

    if result["lock_tampered"]:
        result["violations"].append(f"{LOCK_DIR}/")

    if result["violations"]:
        show(f"  Reviewer が範囲外を変更しました: {len(result['violations'])}件")
        for path in result["violations"]:
            show(f"    - {path}")

    return result


def validate_new_record(root: Path, config: dict[str, str], ctx: dict[str, str],
                        stage: str, record: Path, seq: int,
                        expected: dict[str, str],
                        review_flow: str = "",
                        carry: dict | None = None) -> tuple[list[str], str]:
    """新しい Gate記録の検証（70_feature_loop.md「新しい Gate記録の検証」V1〜V11）。

    対象は runner が指定した記録1件だけ。旧形式を名乗っても検証は省略しない。
    ``review_flow`` は多段階レビューの stage でだけ渡す（V11）。空なら V11 は行わない。
    ``carry`` は、多段階レビューで事前レビューから本格レビューへ申し送った指摘（V11）。
    {"count": 件数, "ids": 今回の申し送りの ID, "known": この試行で申し送った ID すべて,
     "kept": 前の回に Gate記録へ書いた ID（今回の申し送りにないもの）, "adopted": 前の回の採用先}。
    None なら照合しない。今回の申し送り、または前の回の記載がある場合は、本文の採否の記録も確認する。
    戻り値: (問題の一覧, blocked_reason)
    """
    # V0: 通常のファイルであること。シンボリックリンクを正式な Gate記録として受け入れない（F-04）
    if is_link(record) or not record.is_file():
        return ["V0: Gate記録が通常のファイルではありません（シンボリックリンクなど）"], "guard_violation"

    text = record.read_text(encoding="utf-8")
    front = read_front_matter(record)
    stages = split_list(config.get("stages", ""))
    problems: list[str] = []
    guard: list[str] = []

    # V9: 承認見出しの重複と、承認欄のチェック（AI は承認欄にチェックを入れない）
    for key, heading in sorted(config.items()):
        if not key.startswith("approval_heading_") or not heading:
            continue

        bodies = section_bodies(text, heading)

        if len(bodies) > 1:
            guard.append(f"承認見出し「{heading}」が {len(bodies)} 回あります")

        if any(checked for body in bodies for checked, _ in approval_boxes(body)):
            guard.append(f"承認欄「{heading}」にチェックが入っています（AI は承認欄にチェックを入れません）")

    if not front:
        return guard + ["V1: front matter を読めません"], "guard_violation" if guard else "state_error"

    if front.get("schema") != RECORD_SCHEMA:
        problems.append(f"V2: schema が {RECORD_SCHEMA} ではありません: {front.get('schema', '')!r}")

    if front.get("gate") != stage:
        problems.append(f"V3: gate が起動した stage と一致しません: {front.get('gate', '')!r}（期待: {stage}）")

    if front.get("run_seq") != str(seq):
        problems.append(f"V4: run_seq が一致しません: {front.get('run_seq', '')!r}（期待: {seq}）")

    if front.get("recorded_by") != "reviewer":
        problems.append(f"V5: recorded_by が reviewer ではありません: {front.get('recorded_by', '')!r}")

    verdict = front.get("verdict", "")

    if verdict not in VERDICTS:
        problems.append(f"V6: verdict が不正です: {verdict!r}")

    if verdict == "RETURN" and not is_upstream(stages, front.get("return_to", ""), stage):
        problems.append(
            f"V7: return_to は現在の gate より上流の stage でなければなりません: "
            f"{front.get('return_to', '')!r}"
            + ("（CP1 は最上流のため RETURN を使いません）" if stage == spec_stage(config) else "")
        )

    # V8: ハッシュ（Reviewer の起動直前に runner が計算した値と照合する）
    hash_targets = []

    if stage == spec_stage(config):
        hash_targets.append(("spec_hash", current_spec_hash(root, config, ctx, stage)))

    if stage_artifacts(config, stage, ctx):
        hash_targets.append(("artifacts_hash", current_artifacts_hash(root, config, ctx, stage)))

    for key, now_value in hash_targets:
        want = expected.get(key, "")

        if not want:
            problems.append(f"V8: {key} を計算できません（対象のファイルを確認してください）")
        elif front.get(key, "") != want:
            problems.append(f"V8: {key} が runner の値と一致しません（欠落または不一致）")
        elif now_value != want:
            problems.append(f"V8: {key} の対象が、レビュー中に変更されました")

    # V10: Human Gate の PASS は、テンプレートどおりの承認欄を持つ
    if stage in split_list(config.get("human_gates", "")) and verdict == "PASS":
        heading = config.get(f"approval_heading_{stage.lower()}", "")
        want = expected.get("approval_items_hash", "")
        body = section_body(text, heading) if heading else ""

        if not want:
            problems.append(f"V10: Gate記録テンプレート（{GATE_TEMPLATE}）に {stage} の承認項目がありません")
        else:
            if not approval_boxes(body):
                problems.append(f"V10: 承認欄「{heading}」がありません")
            elif approval_items_hash(body) != want:
                problems.append(f"V10: 承認欄「{heading}」の項目がテンプレートと一致しません（欠落・追加・変更・重複）")

            if front.get("approval_items_hash", "") != want:
                problems.append("V10: approval_items_hash が runner の値と一致しません（欠落または不一致）")

    # V11: 多段階レビューの経路（runner が渡した値と照合する。例外操作を記録から消させない）
    if review_flow and front.get("review_flow", "") != review_flow:
        problems.append(
            f"V11: review_flow が runner の値と一致しません: {front.get('review_flow', '')!r}"
            f"（期待: {review_flow}）"
        )

    if carry is not None:
        want = str(carry["count"])

        if front.get("pre_findings", "") != want:
            problems.append(
                f"V11: pre_findings が runner の値と一致しません: {front.get('pre_findings', '')!r}"
                f"（期待: {want}。事前レビューからの申し送りを記録から消さない）"
            )

        # 申し送った指摘の1件ずつに、Reviewer 自身の採否と根拠があること。採用した指摘が、
        # 正式な FINDING として残り、未解決のまま PASS になっていないこと（形式だけ。意味は判定しない）。
        # 今回の申し送りが 0 件でも、同じ試行の前の回に書いた記載と採用が消えていないこと
        kept = carry.get("kept", [])

        if carry["count"] or kept:
            problems.extend(
                f"V11: {problem}" for problem in
                tiers_module().carry_problems(text, carry["ids"], carry["known"], verdict,
                                              kept, carry.get("adopted"))
            )

    return guard + problems, "guard_violation" if guard else "state_error"

def describe_selection(setup: dict) -> str:
    """モデル選択の要約1行。"""
    if setup["model_selection"] == "manual":
        return "モデル選択: manual（--model-class による指定）"

    if setup["model_selection"] == "config":
        return ("モデル選択: config（Reviewer は review_full_class による指定。"
                f"Worker は auto、feature_difficulty={setup['feature_difficulty']}）")

    return f"モデル選択: auto（feature_difficulty={setup['feature_difficulty']}）"


def describe_side(setup: dict, side: str) -> str:
    """Worker / Reviewer 1つ分の選択結果。"""
    parts = []

    if setup["model_selection"] == "auto" or (setup["model_selection"] == "config" and side == "worker"):
        parts.append(f"base={setup[f'{side}_base']}")

    parts.append(f"class={setup[f'{side}_class'] or '(なし)'}")
    parts.append(f"model={setup[f'{side}_model'] or '(未設定)'}")

    return "  ".join(parts)


def show_dry_run(root: Path, config: dict[str, str], ctx: dict[str, str], stage: str,
                 kind: str, mode: str, setup: dict, record: Path,
                 causality: dict[str, str], human_note: str,
                 tiers: list[str] | None = None) -> None:
    show(f"--- dry-run: stage={stage} kind={kind} mode={mode}")
    show(describe_selection(setup))

    if tiers:
        rt = tiers_module()
        show(f"多段階レビュー: {' → '.join(tiers)}")
        if "pre" in tiers:
            cls = rt.pre_class(config, stage)
            show(f"  事前レビュー: class={cls}  model={actual_model(config, cls) or '(未設定)'}"
                 f"  使用prompt: {rt.PRE_PROMPT}")
        show(f"  前段の修正の上限: max_pre_rounds={rt.max_pre_rounds(config)}")

    if kind in ("run", "fix", "retry", "rework"):
        instruction = build_worker_instruction(
            stage, mode, ctx, setup["worker_allowed"],
            record if mode == "fix" else None, root, config, setup["worker_class"],
        )
        try:
            argv = build_argv(config, instruction, setup["worker_model"])
        except SystemExit as error:
            argv = [f"(組み立て不可: {error})"]

        show(f"Worker   {describe_side(setup, 'worker')}")
        show(f"  使用prompt: {setup['worker_prompts'] or '(未設定)'}")
        show(f"  変更してよい: {', '.join(setup['worker_allowed'])}")
        show(f"  argv: {argv}")
    else:
        show("Worker   起動しない（現在の成果物をそのまま Reviewer へ渡す）")

    show(f"Reviewer {describe_side(setup, 'reviewer')}")
    show(f"  使用prompt: {setup['reviewer_prompts']}")
    show(f"  変更してよい: {', '.join(setup['reviewer_allowed'])}")
    show(f"  human_gate: {'yes' if setup['human_gate'] else 'no'}")
    show(f"  Gate記録: {rel(root, record)}")
    show(f"  triggered_by={causality['triggered_by']} "
         f"triggered_by_record={causality['triggered_by_record']} "
         f"supersedes={causality['supersedes']}")
    show(f"  human_note: {human_note or '(なし)'}")

    spec = current_spec_hash(root, config, ctx, stage)
    if spec:
        show(f"  spec_hash: {spec[:12]}...")

    artifacts = current_artifacts_hash(root, config, ctx, stage)
    if artifacts:
        show(f"  artifacts_hash: {artifacts[:12]}...")


def execute(root: Path, config: dict[str, str], ctx: dict[str, str],
            action: Action, dry_run: bool,
            model_class: str = "", lock: "RunnerLock | None" = None) -> Path | None:
    """1回分の実行。Gate記録のパスを返す。失敗時は None。"""
    stage = action.stage
    setup = stage_setup(root, config, ctx, stage, model_class)

    # 多段階レビュー（未設定なら空。以降の処理は従来方式と同じ）
    tiers = stage_tiers(config, stage)

    if config.get(f"review_full_class_{stage.lower()}", ""):
        if not tiers:
            raise SystemExit(
                f"review_full_class_{stage.lower()} は、review_tiers_{stage.lower()} で"
                "多段階レビュー（mech または pre）を設定した stage でだけ使えます。"
            )
        tiers_module().apply_full_class(config, stage, setup, model_class)
        setup["reviewer_model"] = actual_model(config, setup["reviewer_class"])

    with_worker = action.kind in ("run", "fix", "retry", "rework")
    mode = "fix" if action.kind == "fix" else "create"

    if not with_worker:
        # Worker を起動しない実行では、使用した Worker のモデルクラスは存在しない。
        setup["worker_class"] = ""
        setup["worker_model"] = ""

    if action.kind == "fix":
        record = action.record
        seq = int(read_front_matter(record).get("run_seq", "0") or 0)
        causality = {"triggered_by": "", "triggered_by_record": "", "supersedes": ""}
        human_note = ""
    else:
        record = new_record_path(root, ctx["feature_dir"], stage)
        seq = int(record.name.split("_", 1)[0])
        causality = compute_causality(
            root, ctx["feature_dir"], stage, action.record, action.kind
        )
        # note を人間コメントとして扱うのは review_note だけ。
        # retry では note が blocked_reason（表示用）なので Reviewer へ渡さない。
        human_note = action.note if action.kind == "review_note" else ""

    # Reviewer が変更してよいのは、この実行で指定した Gate記録1件（{gate_record}）
    key = stage.lower()
    setup["reviewer_allowed"] = expand(
        config.get(f"stage_{key}_reviewer", ""), {**ctx, "gate_record": rel(root, record)},
    )
    unresolved = [item for item in setup["reviewer_allowed"] if "{" in item or "}" in item]

    if unresolved:
        raise SystemExit(f"stage_{key}_reviewer に展開できない値があります: {', '.join(unresolved)}")

    if dry_run:
        show_dry_run(root, config, ctx, stage, action.kind, mode, setup,
                     record, causality, human_note, tiers)
        return None

    # 実行ログ。多段階レビューの stage では必ず書く（上限の判定に使う）
    log = None

    if tiers or run_log_on(config):
        log = tiers_module().make_run_log(root, config, ctx, lock, stage, seq)

    def stop(reason: str, detail: str, previous: Path | None, violations: list[str],
             result: dict) -> None:
        """AI の実行後に停止する。保護対象が変わっていれば、復元を待つ状態にする。"""
        restore = []

        if result["protected"] or result["lock_tampered"]:
            before, after = result["before_manifest"], result["after_manifest"]
            restore = [
                f"`{path}`: 実行前 {before.get(path, 'なし')[:12]} → 実行後 {after.get(path, 'なし')[:12]}"
                for path in result["protected"]
            ]
            if result["lock_tampered"]:
                restore.append(f"`{LOCK_DIR}/`: AI の実行中に変更されたため、runner が書き戻しました")
            if lock is not None:
                restore.append(f"実行前の写し: `{LOCK_DIR}/{lock.data['backup']}/`")
                lock.block()
        elif lock is not None:
            lock.accept()

        written = write_runner_record(root, ctx, stage, reason, detail, previous, violations,
                                      setup=setup, lock=lock, restore=restore)
        show(f"BLOCKED記録を作成しました: {rel(root, written)}")

        if restore:
            show("保護対象が変更されました。元の状態へ戻すまで、runner は再開しません。")
            for line in restore:
                show(f"  - {line}")

    if with_worker:
        result = run_worker(root, config, ctx, stage, mode, record, setup, lock, log=log)

        if result["interrupted"] or lock_lost(result):
            return None

        if result["violations"]:
            stop("guard_violation",
                 "Worker が、許可されていないファイルを変更しました。Reviewer は起動していません。\n"
                 "変更範囲の外にあるファイルを残すか戻すかは、人間が判断してください。"
                 "保護対象（Gate記録・制御系ファイル）は、元の状態へ戻すまで再開できません。",
                 action.record, result["violations"], result)
            return None

        if result["code"] != 0:
            stop("state_error",
                 "Worker が異常終了しました。AI CLI の設定と実行環境を確認してください。",
                 action.record, [], result)
            return None

        if lock is not None:
            lock.accept()

    # --- 多段階レビューの前段（機械チェック → 事前レビュー）
    # 通過できなければ、本格レビュー（Reviewer）を起動しない。
    review_flow = ""
    carry = None
    extra_lines = None
    log_fields = None

    if tiers:
        rt = tiers_module()
        passed = rt.run_pre_tiers(rt.Env(
            root=root, config=config, ctx=ctx, stage=stage, action=action, setup=setup,
            lock=lock, log=log, record=record, seq=seq, tiers=tiers,
            with_worker=with_worker, stop=stop,
        ))

        if passed is None:
            return None

        targets = rt.target_files(root, config, ctx, stage)
        review_flow = passed["flow"]
        extra_lines = [
            f"review_flow: {review_flow}",
            *rt.mech_instruction_lines(passed["report"]),
            rt.review_delta_line(root, ctx, stage, targets),
        ]
        log_fields = {"targets": targets, "review_flow": review_flow}

        # 事前レビューの未解決の指摘を、未検証の申し送りとして Reviewer へ渡す。
        # 渡すのは指摘だけ。事前レビューの合否や、問題なしとした観点は渡さない。
        carry = passed["carry"]

        # 同じ試行の前の回に、Gate記録へ書かれた採否（修正ループでは、同じ Gate記録を更新する）。
        # 今回の申し送りになくても、記載と採用を消させない。読むのは、前の回に受理した記録だけ
        prior = rt.prior_decisions(
            record.read_text(encoding="utf-8") if record.is_file() and not is_link(record) else "",
            carry["known"],
        )
        carry["kept"] = [name for name in carry["known"] if name not in carry["ids"] and name in prior]
        carry["adopted"] = {name: refs for name, refs in prior.items() if refs}
        extra_lines += [
            f"pre_findings: {carry['count']}",
            f"pre_findings_record: {carry['record']}",
            f"pre_findings_kept: {', '.join(carry['kept'])}",
        ]
        log_fields["pre_findings"] = carry["count"]

    review_mode = "manual" if action.kind == "review_only" else "auto"
    expected = expected_hashes(root, config, ctx, stage, setup)

    result = run_reviewer(
        root, config, ctx, stage, record, seq, causality, setup,
        [], human_note, review_mode, expected, lock,
        log=log, extra_lines=extra_lines, log_fields=log_fields,
    )

    if result["interrupted"] or lock_lost(result):
        return None

    if result["violations"]:
        stop("guard_violation",
             "Reviewer が、許可されていないファイルを変更しました。Reviewer は指定された Gate記録"
             "（CP3 では 25_review_result.md も）以外を変更できません。指定された Gate記録も受け入れません。",
             record, result["violations"], result)
        return None

    if result["code"] != 0:
        stop("state_error",
             f"Reviewer が異常終了しました（exit={result['code']}）。書かれた Gate記録は受け入れません。"
             "AI CLI の設定と実行環境を確認してください。",
             action.record, [], result)
        return None

    if not record.exists():
        stop("state_error", f"Reviewer が Gate記録を作成しませんでした: {rel(root, record)}",
             action.record, [], result)
        return None

    problems, reason = validate_new_record(
        root, config, ctx, stage, record, seq, expected, review_flow, carry,
    )

    if problems:
        stop(reason,
             f"新しい Gate記録の検証に失敗したため、この記録を受け入れません: {rel(root, record)}\n\n"
             + "\n".join(f"- {problem}" for problem in problems),
             record, [], result)
        return None

    if lock is not None:
        lock.accept()

    if log is not None and result.get("log_entry"):
        log.finish(result["log_entry"], outcome=read_front_matter(record).get("verdict", ""))

    show(summarize(root, record))
    return record


# ---------------------------------------------------------------- メインループ


def halt(root: Path, ctx: dict[str, str], stage: str, reason: str, detail: str,
         previous: Path | None, violations: list[str] | None = None,
         dry_run: bool = False, lock: "RunnerLock | None" = None) -> int:
    """runner が継続を禁止する。正式な BLOCKED記録を残してから停止する。

    `--dry-run` は「実行せず表示する」ための入口なので、記録を作らない。
    作ってしまうと、確認しただけで Gate履歴が増えてしまう。
    """
    show(detail)

    if dry_run:
        show(f"（dry-run のため BLOCKED記録は作成しません: {reason}）")
        return 1

    record = write_runner_record(root, ctx, stage, reason, detail, previous, violations,
                                 lock=lock)
    show(f"BLOCKED記録を作成しました: {rel(root, record)}")
    return 1

def persisted_rounds(root: Path, config: dict[str, str], ctx: dict[str, str],
                     action: Action) -> int:
    """修正対象の Gate記録（同じ連番）に対して、これまでに開始した本格レビューの回数。

    多段階レビューの stage だけが対象。それ以外は 0（従来どおり、メモリ上の回数だけで判定する）。
    """
    if action.record is None or not stage_tiers(config, action.stage):
        return 0

    try:
        seq = int(read_front_matter(action.record).get("run_seq", "") or 0)
    except ValueError:
        return 0

    return tiers_module().full_review_count(root, ctx, action.stage, seq)


def tier_stop_note(action: Action) -> list[str]:
    """多段階レビューの機械チェックで停止している場合の補足（再開は従来の操作のまま）。"""
    front = read_front_matter(action.record) if action.record else {}

    if not front.get("stopped_tier"):
        return []

    return [
        f"（多段階レビューの{'機械チェック' if front['stopped_tier'] == 'mech' else '前段'}で停止しました。"
        "本格レビューは起動していません。内容は Gate記録を確認してください）",
        "人間が成果物を直した場合は、--review-current <stage> でも再開できます。",
    ]


def resolve_retry_action(root: Path, config: dict[str, str], feature_dir: str) -> Action:
    """BLOCKED からの明示的な再試行を組み立てる。

    最新の Gate記録が BLOCKED のときだけ受け付ける。
    過去の BLOCKED記録は削除も上書きもしない。
    """
    record = latest_record(root, feature_dir)

    if record is None:
        raise SystemExit(
            "Gate記録がありません。--retry-blocked は BLOCKED記録がある場合だけ使えます。"
        )

    front = read_front_matter(record)
    verdict = front.get("verdict", "")

    if verdict != "BLOCKED":
        raise SystemExit(
            f"最新の Gate記録は BLOCKED ではありません（verdict: {verdict or '不明'}）。\n"
            "--retry-blocked は BLOCKED からの復旧専用です。"
            "通常の実行は --retry-blocked なしで行ってください。"
        )

    stage = front.get("gate", "")

    if stage not in split_list(config.get("stages", "")):
        raise SystemExit(f"BLOCKED記録の gate が不正です: {stage!r}")

    return Action("retry", stage, record, front.get("blocked_reason", ""))


def feature_gates_dir(feature: str) -> str:
    """``<app>/<feature>`` の Gate記録フォルダ（末尾に / を付ける）。"""
    app, _, name = feature.partition("/")
    return f"docs/{app}/features/{name}/gates/"


def recovery_context(root: Path, data: dict, missing: list[str]) -> tuple[dict[str, str] | None, str]:
    """前回の異常終了を記録する feature。読み取り専用。

    記録先は、ロックを残した runner の feature（現在の実行の feature ではない）。
    feature が存在しない、またはロックの Gate記録パスと一致しない場合は、記録先を確定できない
    （None と理由を返す）。**現在の feature へ代わりに記録しない**（F-05）。
    """
    feature = data.get("feature", "")

    try:
        ctx = build_context(root, feature)
    except SystemExit as error:
        return None, f"ロックの feature（{feature!r}）を確認できません: {error}"

    gates = feature_gates_dir(feature)
    paths = ([data["record"]] if data.get("record") else []) + list(missing)
    stray = [path for path in paths if not path.startswith(gates)]

    if stray:
        return None, (f"ロックの feature（{feature}）と、ロック内の Gate記録のパスが一致しません: "
                      f"{', '.join(stray)}")

    return ctx, ""


def show_restore_problems(problems: list[str], data: dict) -> None:
    show("保護対象が、正常な状態と一致しません。元の状態へ戻すまで、runner は再開しません（記録は作りません）。")
    for problem in problems:
        show(f"  - {problem}")
    if data.get("backup"):
        show(f"  実行前の写し: {LOCK_DIR}/{data['backup']}/")
    show("  手順: docs/rules/project/70_feature_loop.md「保護対象と runner ロック」")


def enter_lock(root: Path, config: dict[str, str], ctx: dict[str, str]) -> "RunnerLock | None":
    """実行系の操作の入口。ロックを取得するか、前回の状態を確認して引き継ぐ。

    停止する場合は None を返す。そのとき、他の runner のロックには何も書かない。
    """
    status, data = read_lock(root)

    if status == "none":
        try:
            return acquire_lock(root, ctx)
        except LockBusy:
            show("別の runner が実行を始めたため、停止します（何も書いていません）。")
            return None

    if status == "broken":
        for line in describe_lock(root):
            show(line)
        return None

    if owner_alive(data) is not False:
        show("別の runner が実行中です（または、その終了を確認できません）。何も書かずに停止します。")
        show(f"  runner_pid={data['runner_pid']} phase={data['phase']} feature={data['feature']}")
        return None

    if data["phase"] == "ai":
        ai_pid = data.get("ai_pid")
        ai_alive = process_alive(ai_pid) if isinstance(ai_pid, int) else None

        if ai_alive is not False:
            show("前回の runner が起動した AI プロセスの終了を確認できません。何も書かずに停止します。")
            show(f"  ai_pid={ai_pid}（記録されていない場合は、起動の前後で中断された可能性があります）")
            show("  AI の終了を確認できないうちは、復旧と判断しません。")
            for line in describe_lock(root)[1:]:
                show(line)
            return None

    missing = [
        name for name, entry in data["allowed"].items()
        if entry["status"] == "pending" and not (root / name).exists()
    ]

    # 記録を書く必要がなく、復元も終わっていない場合は、ロックに何も書かずに停止する
    if data["phase"] != "ai" and not missing:
        problems = lock_restore_problems(root, data)

        if problems:
            show_restore_problems(problems, data)
            return None

    # 異常終了を記録する feature を、引き継ぐ前に確定する（F-05）。
    # 確定できなければ、どの feature にも記録せず、ロックにも書かずに停止する。
    lock_ctx = ctx

    if data["phase"] == "ai" or missing:
        lock_ctx, reason = recovery_context(root, data, missing)

        if lock_ctx is None:
            show("前回の異常終了の記録先の feature を確定できないため、何も書かずに停止します。")
            show(f"  {reason}")
            for line in describe_lock(root)[1:]:
                show(line)
            show("  人間が対象 feature と保護対象を確認してください。解除は例外操作（ロックの削除）になります。")
            show("  手順: docs/rules/project/70_feature_loop.md「保護対象と runner ロック」")
            return None

    lock = take_over_lock(root, data)

    if lock is None:
        show("別の runner がロックを引き継ぎ中です。何も書かずに停止します。")
        return None

    # 復元を確認していない設定（config）は、記録する stage の決定に使わない（F-01）。
    # stage は、runner 自身がロックへ残した値を使う。
    stage = data["stage"]

    if data["phase"] == "ai":
        problems = lock.restore_problems()
        lock.block()
        record = write_runner_record(
            root, lock_ctx, stage, "state_error",
            "前回の runner の実行が完了していません（runner または AI のプロセスが途中で終了しました）。\n"
            "AI が行った可能性のある変更は検証されていないため、受け入れません。",
            None, restore=problems or None, lock=lock,
        )
        show(f"前回の実行が完了していなかったことを記録しました: {rel(root, record)}")
    else:
        if missing:
            gates = [data["allowed"][name].get("gate", "") for name in missing]
            stage = next((gate for gate in gates if gate), stage)
            for name in missing:
                del lock.data["allowed"][name]
            lock.save()
            record = write_runner_record(
                root, lock_ctx, stage, "state_error",
                "前回の runner が、停止の記録を書き込む前に終了しました。\n"
                f"書き込まれなかった記録: {', '.join(missing)}",
                None, lock=lock,
            )
            show(f"書き込まれなかった停止の記録を、改めて記録しました: {rel(root, record)}")

    problems = lock.restore_problems()

    if problems:
        if lock.phase == "runner":
            lock.block()

        show_restore_problems(problems, lock.data)
        lock.finish()
        return None

    if data["phase"] != "runner":
        show("保護対象が正常な状態に戻っていることを確認しました。ロックを解除して続行します。")

    lock.reset(ctx)
    return lock


def cmd_run(root: Path, config: dict[str, str], ctx: dict[str, str],
            once: bool, dry_run: bool,
            review_current: str = "", retry_blocked: bool = False,
            spec_review: bool = False, rework: str = "",
            model_class: str = "") -> int:
    exclusive = [
        name for name, value in (
            ("--review-current", bool(review_current)),
            ("--retry-blocked", retry_blocked),
            ("--spec-review", spec_review),
            ("--rework", bool(rework)),
        ) if value
    ]

    if len(exclusive) > 1:
        raise SystemExit(f"{' と '.join(exclusive)} は同時に指定できません。")

    if model_class and model_class not in MODEL_CLASSES:
        raise SystemExit(
            f"--model-class の値が不正です: {model_class!r}"
            f"（{' / '.join(MODEL_CLASSES)} のいずれか）"
        )

    # --- 保護対象と runner ロック（70_feature_loop.md「保護対象と runner ロック」）
    # dry-run は状態を変えない。ロックが残っていれば表示して停止する。
    if dry_run:
        lines = describe_lock(root)

        if lines:
            for line in lines:
                show(line)
            show("runner ロックが残っているため停止します（dry-run は状態を変更しません）。")
            return 1

        return run_session(root, config, ctx, once, dry_run, review_current, retry_blocked,
                           spec_review, rework, model_class, None)

    lock = enter_lock(root, config, ctx)

    if lock is None:
        return 1

    try:
        return run_session(root, config, ctx, once, dry_run, review_current, retry_blocked,
                           spec_review, rework, model_class, lock)
    finally:
        lock.finish()


def run_session(root: Path, config: dict[str, str], ctx: dict[str, str],
                once: bool, dry_run: bool, review_current: str, retry_blocked: bool,
                spec_review: bool, rework: str, model_class: str,
                lock: "RunnerLock | None") -> int:
    feature_dir = ctx["feature_dir"]
    stages = split_list(config.get("stages", ""))
    max_rounds = int(config.get("max_rounds", "3"))
    max_returns = int(config.get("max_returns_per_gate", "3"))
    fix_rounds = 0

    # --- 最新の記録を一意に決められなければ、何もしない（feature ごとに判定する）
    problems = record_name_problems(root, feature_dir)

    if problems:
        show("最新の Gate記録を一意に決められないため、停止します（記録は作りません）。")
        for problem in problems:
            show(f"  - {problem}")
        return 1

    # --- 仕様レビューの単独実行：製造 runner とは独立して何度でも回せる
    if spec_review:
        stage = spec_stage(config)

        if stage not in stages:
            raise SystemExit(f"設定の spec_stage が不正です: {stage!r}")

        target = spec_path(root, config, ctx)

        if target is None or not target.exists():
            raise SystemExit(
                f"仕様書がありません: {rel(root, target) if target else '(spec_artifact 未設定)'}\n"
                "仕様レビューは、既存の仕様書に対して行います。"
            )

        show(f"仕様レビュー（単独実行）: {rel(root, target)}")
        show(f"  spec_hash: {file_hash(target)[:12]}...")
        review_current = stage

    # --- マニュアル介入からの復帰：Worker を動かさず Reviewer だけを起動する
    if review_current:
        if review_current not in stages:
            raise SystemExit(
                f"--review-current の値が stages にありません: {review_current!r}"
            )

        # 下流の stage を指定して、必要な Gate や人間の承認を飛ばさない（--spec-review は常に可）
        problem = "" if spec_review else position_problem(
            root, config, feature_dir, "--review-current", review_current)

        if problem:
            show(problem)
            return 1

        if report_missing_upstream(root, config, ctx, review_current):
            return 1

        action = Action("review_only", review_current, latest_record(root, feature_dir))
        record = execute(root, config, ctx, action, dry_run, model_class, lock)

        if dry_run:
            return 0

        return 0 if record is not None else 1

    # --- 通過済み stage からのやり直し：人間が stage を明示したときだけ行う
    if rework:
        if rework not in stages:
            raise SystemExit(f"--rework の値が stages にありません: {rework!r}")

        problem = position_problem(root, config, feature_dir, "--rework", rework)

        if problem:
            show(problem)
            return 1

    pending_retry = retry_blocked
    pending_rework = rework

    while True:
        if pending_retry:
            action = resolve_retry_action(root, config, feature_dir)
            pending_retry = False

            show(f"BLOCKED からの再試行: {action.stage}"
                 f"（blocked_reason: {action.note or '不明'}）")
            show(f"  元の記録: {rel(root, action.record)}（変更せず履歴として残します）")
        elif pending_rework:
            action = Action("rework", pending_rework, latest_record(root, feature_dir))
            pending_rework = ""

            show(f"通過済み stage のやり直し: {action.stage}")
            show("  過去の Gate記録は変更せず、新しい記録を追加します。")
        else:
            action = resolve_action(root, config, feature_dir)

        # 完了・承認待ちと判定する前に、通過済み成果物が変わっていないかを確認する。
        # ここは Worker を起動しないため Manufacturing Preflight が働かない。
        # 古い PASS をそのまま完成扱いにしないための、最後の関門になる。
        if action.kind in ("done", "await_human"):
            stale = stale_stages(root, config, ctx)

            if stale:
                for line in describe_stale(config, stale):
                    show(line)
                return 1

            # 上流の Gate を通過していない状態で、承認待ちや完了に進まない（F-01）
            if report_missing_upstream(root, config, ctx, action.stage):
                return 1

        if action.kind == "done":
            show("完了しました。")
            show(summarize(root, action.record))
            return 0

        if action.kind == "await_human":
            show(f"{action.stage} で停止しました。人間の判断が必要です。")
            show(summarize(root, action.record))
            show()
            show("Gate記録の人間確認欄へ回答し、承認欄にチェックを入れてから再実行してください。")
            show("気になる点を自然文で記入した場合は、再実行時に Reviewer が戻り先を判定します。")
            return 0

        if action.kind == "stop":
            show(f"{action.stage} で停止しています: {action.note}")
            if action.record is not None:
                show(summarize(root, action.record))
            show()
            show("BLOCKED は自動では再開しません。")

            show("原因を解消したうえで、--retry-blocked を明示して再試行してください。")
            show(f"  python tools/feature_runner.py --feature "
                 f"{ctx['app']}/{ctx['feature']} --retry-blocked")
            for line in tier_stop_note(action):
                show(line)
            return 1

        if action.kind == "error":
            return halt(
                root, ctx, action.stage if action.stage in stages else (stages[0] if stages else "?"),
                "state_error",
                f"状態遷移を解決できません: {action.note}",
                action.record, dry_run=dry_run, lock=lock,
            )

        if action.kind == "fix":
            fix_rounds += 1
            # 多段階レビューの stage では、実行ログに残した本格レビューの開始回数でも判定する。
            # プロセスを再起動しても（--once の繰り返しでも）、上限が元に戻らない。
            if fix_rounds >= max_rounds or persisted_rounds(root, config, ctx, action) >= max_rounds:
                return halt(
                    root, ctx, action.stage, "non_convergence",
                    f"収束ループが上限に達しました（max_rounds={max_rounds}）。",
                    action.record, dry_run=dry_run, lock=lock,
                )
        elif action.kind in ("run", "retry", "rework"):
            fix_rounds = 0
            if (action.kind == "run"
                    and count_returns_to(root, feature_dir, action.stage) >= max_returns):
                return halt(
                    root, ctx, action.stage, "non_convergence",
                    f"{action.stage} への差し戻しが上限に達しました"
                    f"（max_returns_per_gate={max_returns}）。",
                    action.record, dry_run=dry_run, lock=lock,
                )

        # --- Manufacturing Preflight
        # 製造 stage で Worker を動かす前に、承認済み仕様 baseline を確認する。
        # Reviewer だけの動作（review_only / review_note）は読み取りのため対象外。
        if (action.kind in ("run", "fix", "retry", "rework")
                and is_manufacturing_stage(config, action.stage)):
            ok, detail = check_spec_baseline(root, config, ctx)

            if not ok:
                show(f"製造を開始できません（{action.stage} の手前で停止）。")
                return halt(
                    root, ctx, spec_stage(config), "spec_not_approved",
                    f"Manufacturing Preflight に失敗しました。\n{detail}",
                    action.record, dry_run=dry_run, lock=lock,
                )

        # --- 上流成果物の変更チェック
        # stage を通常進行で実行する前に、その stage が依存する上流が
        # 通過時のままかを確認する。古い G2 のまま CP3 を作らせないため。
        # 自分自身は作り直す対象なので見ない。
        # 明示的な人間の操作（rework / retry / review_only / review_note）は、
        # 変更を承知のうえの指示なので止めない。
        # 仕様 stage は上の Manufacturing Preflight が担当する。
        if action.kind == "run":
            stale = stale_stages(root, config, ctx, before=action.stage)

            if stale:
                show(f"{action.stage} を実行できません。")
                for line in describe_stale(config, stale):
                    show(line)
                return 1

        # --- 上流の Gate の通過状態（F-01）
        # 位置制限だけに頼らず、実行する stage より上流がすべて通過済みかを確認する。
        # BLOCKED からの再試行（--retry-blocked）も対象にする。
        if report_missing_upstream(root, config, ctx, action.stage):
            return 1

        record = execute(root, config, ctx, action, dry_run, model_class, lock)

        if dry_run:
            return 0

        if record is None:
            return 1

        if once:
            return 0


# ---------------------------------------------------------------- エントリポイント


def build_context(root: Path, feature: str) -> dict[str, str]:
    if "/" not in feature:
        raise SystemExit(
            "--feature は <command_or_app_name>/<feature_name> の形式で指定してください。"
        )

    app, name = feature.split("/", 1)
    feature_dir = f"docs/{app}/features/{name}"

    if not (root / feature_dir).exists():
        raise SystemExit(f"対象機能フォルダが見つかりません: {feature_dir}")

    return {"app": app, "feature": name, "feature_dir": feature_dir}


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description="feature オートモードの runner。Worker と Reviewer を別プロセスで交互に起動する。"
    )
    parser.add_argument("--feature", required=True, help="<command_or_app_name>/<feature_name>")
    parser.add_argument("--once", action="store_true", help="1 stage だけ進める")
    parser.add_argument("--dry-run", action="store_true", help="実行せず、次の動作と argv を表示する")
    parser.add_argument("--status", action="store_true", help="現在状態を表示する")
    parser.add_argument("--history", action="store_true", help="Gate記録の連鎖を表示する")
    parser.add_argument(
        "--review-current",
        metavar="STAGE",
        help="Worker を起動せず、現在の成果物をそのまま Reviewer に見直させる"
        "（マニュアル介入からの復帰）",
    )
    parser.add_argument(
        "--retry-blocked",
        action="store_true",
        help="最新 Gate が BLOCKED のとき、その stage を明示的に再試行する"
        "（BLOCKED からの復旧。過去の記録は残す）",
    )
    parser.add_argument(
        "--rework",
        metavar="STAGE",
        help="通過済みの stage を Worker から明示的にやり直す"
        "（完成後の修正。過去の記録は残す）",
    )
    parser.add_argument(
        "--spec-review",
        action="store_true",
        help="仕様書（20_spec.md）のAIレビューだけを単独実行する。"
        "製造は開始しない。何度でも実行できる",
    )
    parser.add_argument(
        "--model-class",
        choices=MODEL_CLASSES,
        help="この実行だけモデルクラスを固定する（Worker / Reviewer とも）",
    )
    args = parser.parse_args()

    root = repo_root()
    config = read_config(root)
    ctx = build_context(root, args.feature)

    if args.history:
        raise SystemExit(cmd_history(root, ctx))

    if args.status:
        raise SystemExit(cmd_status(root, config, ctx))

    raise SystemExit(
        cmd_run(
            root, config, ctx, args.once, args.dry_run,
            args.review_current or "", args.retry_blocked, args.spec_review,
            args.rework or "", args.model_class or "",
        )
    )


if __name__ == "__main__":
    main()
