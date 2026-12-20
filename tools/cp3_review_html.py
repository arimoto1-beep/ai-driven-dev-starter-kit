#!/usr/bin/env python3
"""CP3 人間レビュー用 HTML の生成ツール（MVP）。

対象 feature の既存成果物（仕様・設計・テスト計画・実装・テスト・Gate記録）と
git の履歴から、人間が CP3 の受け入れ判断を行うための入口となる HTML を作る。

- HTML は閲覧用の派生資料であり、正本ではない
- 既存のファイル（Gate記録、成果物、承認欄）を一切変更しない。読むだけ
- AI を呼び出さない。表示するのは次の4種類だけで、HTML 上でも区別する
    機械抽出  このツールがファイルと git から取得・再計算した事実
    実測      このツールが HTML 生成時に実行したテストの結果（--run-tests 指定時）
    記録値    Gate記録の front matter などに書かれている値（書いたのは Reviewer AI）
    AI記述    Gate記録や 25_review_result.md の本文からの引用
- 確認できない対応関係・変更前の状態は「記載なし」「特定できません」と表示し、推測しない

状態の判定（成果物ハッシュ、仕様承認、承認欄）は tools/feature_runner.py の
読み取り関数をそのまま使う。runner と別の判定基準を持たない。

使い方:
    python tools/cp3_review_html.py --feature <command_or_app_name>/<feature_name>
    python tools/cp3_review_html.py --feature <app>/<feature> --run-tests
    python tools/cp3_review_html.py --feature <app>/<feature> --check

標準ライブラリのみを使用する（--run-tests はプロジェクトの pytest を起動する）。
"""
import argparse
import ast
import difflib
import hashlib
import html
import os
import platform
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))

import feature_runner as fr  # noqa: E402

STAGE = "CP3"
DEFAULT_OUTPUT_DIR = "review_html"
OUTPUT_NAME = "cp3_review.html"

DEFAULT_REQ_PATTERN = r"REQ-\d+"
DEFAULT_VIEWPOINT_PATTERN = r"TV-\d+"
MARKER_RE = re.compile(r"\b(TODO|FIXME|XXX|HACK)\b")
SKIP_RE = re.compile(r"pytest\.mark\.(skip|skipif|xfail)|pytest\.(skip|xfail)\(")

DIFF_CONTEXT = 3
MAX_DIFF_ROWS = 1500
MAX_LISTING_LINES = 5000

# 実行のたびに書き換わる記録。baseline ではないため、差分は畳んで表示し、ID の集計から除く。
NON_BASELINE_DOCS = ("25_review_result.md", "tasks.md")

CONTENT_ID_RE = re.compile(r'<meta name="cp3-review-content-id" content="([0-9a-f]{64})">')
GENERATED_AT_RE = re.compile(r'<meta name="cp3-review-generated-at" content="([^"]*)">')

# pytest の終了コードの意味（0 以外は、成功として扱わない）
PYTEST_EXIT_CODES = {
    1: "失敗したテストがある",
    2: "実行が中断された",
    3: "pytest の内部エラー",
    4: "pytest の使い方の誤り",
    5: "テストが1件も収集されなかった",
}

BADGES = {
    "fact": "機械抽出",
    "measured": "実測",
    "record": "記録値",
    "ai": "AI記述",
    "human": "人間記入",
}

# Gate記録の「## 見出し」を、HTML のどの章へ引用するか。上から順に最初に一致したものを使う。
# 見出しは Reviewer AI が追加することがあるため、どれにも一致しない節は「その他」へ出す。
GATE_ROUTES = [
    ("overview", ("判定サマリ", "レビュー対象", "feature 要約")),
    ("changes", ("変更", "修正の確認")),
    ("trace", ("カバレッジ", "保証範囲", "トレース")),
    ("tests", ("作業後報告", "テスト")),
    ("open", ("FINDING", "差し戻し", "停止", "人間確認欄", "残課題", "リスク")),
    ("reason", ("理由", "委任", "背景", "経緯")),
]

# 25_review_result.md の節を引用する章。
REVIEW_ROUTES = [
    ("tests", ("テスト実行結果",)),
    ("open", ("指摘事項", "改善候補", "仕様変更", "指定外変更")),
]


# ---------------------------------------------------------------- 基本ユーティリティ


def esc(value) -> str:
    return html.escape(str(value), quote=True)


def git(root: Path, *args: str) -> subprocess.CompletedProcess:
    """git を読み取り目的で実行する。失敗しても例外にしない。"""
    try:
        return subprocess.run(
            ["git", "-c", "core.quotepath=false", *args],
            cwd=root, capture_output=True,
        )
    except FileNotFoundError:
        return subprocess.CompletedProcess(args, 1, b"", b"")


def git_text(root: Path, *args: str) -> str:
    out = git(root, *args)
    return out.stdout.decode("utf-8", errors="replace") if out.returncode == 0 else ""


def decode(data: bytes) -> str:
    return data.decode("utf-8", errors="replace").lstrip("﻿")


def read_text(path: Path) -> str | None:
    try:
        return decode(path.read_bytes())
    except OSError:
        return None


def to_int(value: str) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def anchor(path: str, line: int | None = None) -> str:
    """ファイル（と行）に対するページ内アンカー名。"""
    slug = re.sub(r"[^A-Za-z0-9]+", "-", path).strip("-")
    name = f"f-{slug}-{hashlib.sha1(path.encode('utf-8')).hexdigest()[:6]}"
    return name if line is None else f"{name}-L{line}"


# ---------------------------------------------------------------- Gate記録


def load_records(root: Path, feature_dir: str) -> list[dict]:
    return [
        {"path": path, "rel": fr.rel(root, path), "name": path.name,
         "front": fr.read_front_matter(path)}
        for path in fr.list_records(root, feature_dir)
    ]


def pick_target(records: list[dict], name: str) -> dict | None:
    """対象の CP3 Gate記録。指定がなければ最新の CP3 記録（verdict は問わない）。

    名前で指定された場合も、`gate: CP3` の記録だけを対象にする。
    G1 / G2 などの記録を CP3 のレビュー資料として扱わない。
    """
    if name:
        for record in records:
            if record["name"] == Path(name).name and record["front"].get("gate") == STAGE:
                return record
        return None

    for record in reversed(records):
        if record["front"].get("gate") == STAGE:
            return record

    return None


def previous_pass(records: list[dict], target: dict, stage: str) -> dict | None:
    """対象記録より前にある、その stage の直近の PASS 記録。"""
    found = None

    for record in records:
        if record["name"] == target["name"]:
            break
        front = record["front"]
        if front.get("gate") == stage and front.get("verdict") == "PASS":
            found = record

    return found


def checkboxes(text: str, heading: str) -> list[tuple[bool, str]]:
    """承認セクションのチェックボックスと、その文言。"""
    body = fr.section_body(text, heading) if heading else ""
    found = re.findall(r"^\s*-\s*\[([ xX])\]\s*(.*)$", body, flags=re.MULTILINE)
    return [(mark.lower() == "x", label.strip()) for mark, label in found]


def split_sections(text: str) -> list[tuple[str, str]]:
    """Markdown を `## 見出し` 単位に分ける。front matter と HTML コメントは除く。"""
    text = re.sub(r"^---\s*\n.*?\n---\s*(\n|$)", "", text, count=1, flags=re.DOTALL)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)

    sections: list[tuple[str, str]] = []
    title = ""
    buffer: list[str] = []
    in_fence = False

    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence

        match = None if in_fence else re.match(r"^##\s+(.*)$", line)

        if match:
            if title:
                sections.append((title, "\n".join(buffer).strip()))
            title = match.group(1).strip()
            buffer = []
        else:
            buffer.append(line)

    if title:
        sections.append((title, "\n".join(buffer).strip()))

    return sections


def route(title: str, routes: list) -> str:
    for key, keywords in routes:
        if any(word in title for word in keywords):
            return key
    return "other"


def single_value(text: str, heading: str) -> str:
    """`## 見出し` 直下の最初の非空行（25_review_result.md の判定値）。"""
    for title, body in split_sections(text):
        if title == heading:
            lines = [line.strip() for line in body.splitlines() if line.strip()]
            return lines[0] if lines else ""
    return ""


# ---------------------------------------------------------------- 成果物ハッシュ


def artifact_files(root: Path, patterns: list[str]) -> list[str]:
    """stage_cp3_artifacts が指すファイル。選び方は runner の hash_paths と同じ。"""
    names = {name for name in fr.git_files(root) if fr.is_allowed(name, patterns)}
    names.update(
        pattern for pattern in patterns
        if not pattern.endswith("/") and (root / pattern).is_file()
    )
    return sorted(names)


def hash_names(names: list[str], reader) -> str:
    """runner の hash_paths と同じ形式のハッシュ。内容の取得方法だけ差し替える。"""
    digest = hashlib.sha256()

    for name in sorted(names):
        digest.update(name.encode("utf-8") + b"\0")
        digest.update(reader(name))
        digest.update(b"\0")

    return digest.hexdigest()


def hashes_at_commit(root: Path, commit: str, patterns: list[str]) -> list[str]:
    """あるコミット時点の成果物ハッシュ。Gate記録の artifacts_hash と照合するために使う。

    [コミットされた内容そのままのハッシュ, 改行を CRLF にした場合のハッシュ] を返す。
    git が checkout 時に改行を CRLF へ変換する環境（core.autocrlf=true）では、
    runner は CRLF の作業ツリーからハッシュを計算しているため、後者と一致する。
    対象ファイルがなければ空リスト。
    """
    if not patterns:
        return []

    listed = git_text(root, "ls-tree", "-r", "--name-only", "-z", commit, "--", *patterns)
    names = [name for name in listed.split("\0") if name and fr.is_allowed(name, patterns)]

    if not names:
        return []

    blobs = {name: git(root, "show", f"{commit}:{name}").stdout for name in names}

    def as_crlf(name: str) -> bytes:
        return blobs[name].replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")

    return [hash_names(names, blobs.get), hash_names(names, as_crlf)]


def worktree_state(root: Path, patterns: list[str], recorded: str) -> str:
    """現在の作業ツリーが、記録された artifacts_hash と一致するか。

    match     一致（runner と同じ計算）
    eol_only  改行コード（CRLF/LF）を揃えると一致する。内容は同じ
    changed   一致しない
    unknown   判定材料がない（設定なし、または記録に artifacts_hash がない）
    """
    if not patterns or not recorded:
        return "unknown"

    if fr.hash_paths(root, patterns) == recorded:
        return "match"

    names = artifact_files(root, patterns)

    def as_lf(name: str) -> bytes:
        return (root / name).read_bytes().replace(b"\r\n", b"\n")

    def as_crlf(name: str) -> bytes:
        return as_lf(name).replace(b"\n", b"\r\n")

    try:
        if recorded in (hash_names(names, as_lf), hash_names(names, as_crlf)):
            return "eol_only"
    except OSError:
        pass

    return "changed"


# ---------------------------------------------------------------- 比較基準（変更前の状態）


def find_base(root: Path, patterns: list[str], records: list[dict], target: dict,
              base_arg: str) -> dict:
    """「今回の変更」の比較基準にするコミットを決める。

    kind:
      specified  人間が --base で指定した
      verified   直前の CP3 PASS 記録の artifacts_hash と内容が一致するコミットを特定できた
      initial    これより前に CP3 PASS 記録がない（初回）
      unknown    特定できない。この場合は差分を表示しない（変更前を推測しない）
    """
    prev = previous_pass(records, target, STAGE)
    base = {"kind": "unknown", "commit": "", "prev": prev, "note": "", "how": "", "eol": False}

    if base_arg:
        commit = git_text(root, "rev-parse", "--verify", "--quiet", f"{base_arg}^{{commit}}").strip()
        if not commit:
            raise SystemExit(f"--base のコミットを解決できません: {base_arg}")
        base.update(kind="specified", commit=commit, note=f"--base {base_arg}")
        return base

    if prev is None:
        base.update(kind="initial")
        return base

    recorded = prev["front"].get("artifacts_hash", "")

    if not recorded:
        base["note"] = f"直前の CP3 PASS 記録（{prev['name']}）に artifacts_hash がありません。"
        return base

    # まず「その Gate記録を追加したコミット」を見る。そこが Gate判定時の状態に最も近い。
    added = git_text(root, "log", "--diff-filter=A", "--format=%H", "--", prev["rel"]).split()
    history = git_text(root, "log", "--format=%H", "--", *patterns).split()
    seen: set[str] = set()

    for how, commit in [("record", c) for c in added[-1:]] + [("history", c) for c in history]:
        if commit in seen:
            continue
        seen.add(commit)

        found = hashes_at_commit(root, commit, patterns)

        if recorded in found:
            base.update(kind="verified", commit=commit, how=how, eol=found[0] != recorded)
            return base

    base["note"] = (
        f"直前の CP3 PASS 記録（{prev['name']}）の artifacts_hash と一致するコミットが"
        "見つかりません（判定時の内容がコミットされていない、など）。"
    )
    return base


def name_status(root: Path, *args: str) -> list[tuple[str, str]]:
    """`git diff --name-status -z` の結果を (状態, パス) にする。"""
    parts = git_text(root, "diff", "--name-status", "--no-renames", "-z", *args).split("\0")
    return [(parts[i], parts[i + 1]) for i in range(0, len(parts) - 1, 2)]


def uncommitted(root: Path) -> list[tuple[str, str]]:
    """未コミットの変更（未追跡を含む）。

    未追跡のディレクトリも、ファイル単位で列挙する。まだ一度もコミットされていない
    実装・テストを、対象ファイルの未コミット変更として数え漏らさないためである。
    """
    out = git_text(root, "status", "--porcelain", "--no-renames", "--untracked-files=all", "-z")
    return [(item[:2].strip() or "?", item[3:]) for item in out.split("\0") if len(item) > 3]


def diff_file(old: str | None, new: str | None) -> dict:
    """1ファイルぶんの差分。行は改行コードを除いて比較する。"""
    result = {"status": "same", "added": 0, "removed": 0, "hunks": [], "truncated": False}

    if old is None and new is None:
        result["status"] = "absent"
        return result

    old_lines = [] if old is None else old.splitlines()
    new_lines = [] if new is None else new.splitlines()
    result["status"] = "added" if old is None else "deleted" if new is None else "modified"

    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    rows = 0

    for group in matcher.get_grouped_opcodes(DIFF_CONTEXT):
        hunk = []

        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                hunk += [(" ", i + 1, j + 1, old_lines[i])
                         for i, j in zip(range(i1, i2), range(j1, j2))]
                continue
            hunk += [("-", i + 1, None, old_lines[i]) for i in range(i1, i2)]
            hunk += [("+", None, j + 1, new_lines[j]) for j in range(j1, j2)]

        result["removed"] += sum(1 for row in hunk if row[0] == "-")
        result["added"] += sum(1 for row in hunk if row[0] == "+")

        if rows + len(hunk) > MAX_DIFF_ROWS:
            result["truncated"] = True
            hunk = hunk[: max(0, MAX_DIFF_ROWS - rows)]

        rows += len(hunk)
        if hunk:
            result["hunks"].append(hunk)

    if result["status"] == "modified" and not result["added"] and not result["removed"]:
        result["status"] = "same"

    return result


# ---------------------------------------------------------------- ID の機械抽出


def id_lines(text: str, pattern: str) -> dict[str, list[int]]:
    """ID -> 出現した行番号（初出順）。"""
    found: dict[str, list[int]] = {}

    for number, line in enumerate(text.splitlines(), start=1):
        for match in re.finditer(pattern, line):
            lines = found.setdefault(match.group(0), [])
            if number not in lines:
                lines.append(number)

    return found


def excerpt_at(text: str, line: int) -> str:
    """ID 初出行の抜粋。見出し行なら、直後の最初の非空行も添える。"""
    lines = text.splitlines()
    here = lines[line - 1].strip()

    if here.startswith("#"):
        following = next((item.strip() for item in lines[line:] if item.strip()), "")
        if following and not following.startswith("#"):
            return following

    return re.sub(r"^[#\-*\s]+", "", here)


def viewpoint_rows(text: str, vp_pattern: str, req_pattern: str) -> dict[str, dict]:
    """テスト計画の表の行から、観点ID -> 対応REQ を読む。

    同じ表の行に書かれている、という事実だけを使う。意味の解釈はしない。
    """
    rows: dict[str, dict] = {}

    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue

        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        ids = re.findall(vp_pattern, cells[0]) if cells else []

        for vp in ids:
            if vp in rows:
                continue
            rows[vp] = {
                "line": number,
                "reqs": list(dict.fromkeys(re.findall(req_pattern, stripped))),
                "text": " / ".join(cell for cell in cells[1:] if cell),
            }

    return rows


def test_functions(path: str, text: str, vp_pattern: str, req_pattern: str) -> list[dict] | None:
    """テスト関数ごとに、その定義範囲（デコレータ〜末尾）へ書かれている ID を集める。"""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None

    lines = text.splitlines()
    module = path[:-3].replace("/", ".") if path.endswith(".py") else path
    found = []

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.name.startswith("test"):
            continue

        start = min([node.lineno] + [item.lineno for item in node.decorator_list])
        body = "\n".join(lines[start - 1: node.end_lineno])
        found.append({
            "path": path, "module": module, "name": node.name,
            "line": node.lineno, "start": start, "end": node.end_lineno,
            "viewpoints": list(dict.fromkeys(re.findall(vp_pattern, body))),
            "reqs": list(dict.fromkeys(re.findall(req_pattern, body))),
            "skip": bool(SKIP_RE.search(body)),
        })

    return sorted(found, key=lambda item: item["start"])


# ---------------------------------------------------------------- テストの実測


def run_and_report_pid(argv: list[str], root: Path, env: dict, timeout: int,
                       on_start) -> subprocess.CompletedProcess:
    """subprocess.run と同じ条件で実行し、起動した直後に pid を ``on_start`` へ渡す。

    時間切れ・中断などで待てなくなった場合は、起動したプロセスを残さない（subprocess.run と同じ）。
    """
    with subprocess.Popen(argv, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=env) as process:
        try:
            on_start(process.pid)
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise
        except BaseException:
            process.kill()
            raise

    return subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)


def run_tests(root: Path, test_files: list[str], on_start=None) -> dict:
    """対象 feature のテストを実行し、テストケース単位の結果を返す。

    リポジトリへ何も書かないよう、pytest のキャッシュと .pyc の生成を止める。
    pytest の一時ディレクトリ（--basetemp）も、結果ファイルと同じ一時領域の下に置く。
    既定の場所（OS の一時領域の pytest-of-<user>）は、作成者以外が開けない権限に
    なっていることがあり、`tmp_path` を使うテストが PermissionError で落ちるためである。

    ここでは成功・失敗を判断しない。成功として扱ってよいかは run_problem で判定する。

    ``on_start`` を渡すと、pytest を起動した直後に、その pid を渡して呼ぶ
    （runner が、強制終了された後の生存確認に使う）。
    """
    result = {"command": "", "returncode": None, "cases": [], "error": "", "versions": ""}

    if not test_files:
        result["error"] = "stage_cp3_artifacts にテストファイルがありません。"
        return result

    result["command"] = (
        "python -m pytest " + " ".join(test_files)
        + " -q -p no:cacheprovider --basetemp=<一時ディレクトリ> --junitxml=<一時ファイル>"
    )

    try:
        from importlib.metadata import version
        result["versions"] = f"Python {platform.python_version()} / pytest {version('pytest')}"
    except Exception:  # pytest が無い環境でも、理由を表示して続行する
        result["versions"] = f"Python {platform.python_version()} / pytest 不明"

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        report = Path(tmp) / "junit.xml"
        basetemp = Path(tmp) / "basetemp"
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")

        argv = [sys.executable, "-m", "pytest", *test_files, "-q",
                "-p", "no:cacheprovider", f"--basetemp={basetemp}", f"--junitxml={report}"]

        try:
            if on_start is None:
                done = subprocess.run(argv, cwd=root, capture_output=True, env=env, timeout=600)
            else:
                done = run_and_report_pid(argv, root, env, 600, on_start)
        except (OSError, subprocess.TimeoutExpired) as error:
            result["error"] = f"テストを実行できませんでした: {error}"
            return result

        result["returncode"] = done.returncode

        if not report.exists():
            tail = decode(done.stdout + done.stderr).strip().splitlines()[-15:]
            result["error"] = "pytest が結果ファイルを出力しませんでした。\n" + "\n".join(tail)
            return result

        try:
            cases = list(ET.parse(report).getroot().iter("testcase"))
        except (ET.ParseError, OSError) as error:
            result["error"] = f"pytest の結果ファイル（JUnit XML）を解析できませんでした: {error}"
            return result

        for case in cases:
            outcome, detail = "passed", ""

            for child in case:
                if child.tag in ("failure", "error", "skipped"):
                    outcome = {"failure": "failed"}.get(child.tag, child.tag)
                    detail = (child.get("message") or "").strip()[:300]
                    break

            result["cases"].append({
                "classname": case.get("classname", ""), "name": case.get("name", ""),
                "outcome": outcome, "detail": detail,
            })

    return result


def run_problem(tests: dict) -> str:
    """実測結果を「成功」と表示してはいけない理由。問題がなければ空文字。

    テストケースの結果だけでは判断しない。pytest が異常終了した場合や、
    テストが1件も実行されなかった場合に「0件すべて成功」と表示しないためである。
    """
    if tests["error"]:
        return tests["error"]

    code = tests["returncode"]

    if code != 0:
        meaning = PYTEST_EXIT_CODES.get(code, "意味は不明")
        return f"pytest の終了コードが 0 ではありません（{code}: {meaning}）。"

    if not tests["cases"]:
        return "テストケースが1件も記録されていません。"

    return ""


def outcomes_for(tests: dict | None, function: dict) -> dict[str, int]:
    """テスト関数に対応する実測結果の件数（parameterized は複数件になる）。"""
    counts: dict[str, int] = {}

    if not tests:
        return counts

    for case in tests["cases"]:
        if case["name"].split("[", 1)[0] != function["name"]:
            continue
        if not case["classname"].startswith(function["module"]):
            continue
        counts[case["outcome"]] = counts.get(case["outcome"], 0) + 1

    return counts


# ---------------------------------------------------------------- 情報の収集


def collect(root: Path, config: dict[str, str], ctx: dict[str, str], args) -> dict:
    """HTML に必要な情報を集める。ここではファイルを一切書き換えない。"""
    feature_dir = ctx["feature_dir"]
    records = load_records(root, feature_dir)
    target = pick_target(records, args.record)

    if target is None:
        named = [r for r in records if args.record and r["name"] == Path(args.record).name]
        if named:
            raise SystemExit(
                f"{named[0]['name']} は {STAGE} の Gate記録ではありません"
                f"（gate: {named[0]['front'].get('gate', '') or '未記入'}）。\n"
                f"--record には {STAGE} の Gate記録を指定してください。"
            )
        wanted = args.record or f"{STAGE} の Gate記録"
        raise SystemExit(
            f"{wanted} が見つかりません: {feature_dir}/gates/\n"
            "この資料は CP3 の Gate記録がある feature を対象にします。"
        )

    patterns = fr.stage_artifacts(config, STAGE, ctx)
    files = artifact_files(root, patterns)
    test_files = [f for f in files if f.split("/")[0] == "tests" or Path(f).name.startswith("test_")]
    impl_files = [f for f in files if f not in test_files]
    doc_files = sorted(fr.rel(root, p) for p in (root / feature_dir).glob("*.md"))

    texts: dict[str, str] = {}
    for path in doc_files + files + [target["rel"]]:
        text = read_text(root / path)
        if text is not None:
            texts[path] = text

    target_text = texts.get(target["rel"], "")
    base = find_base(root, patterns, records, target, args.base)
    dirty = dict((path, status) for status, path in uncommitted(root))

    data = {
        "ctx": ctx, "config": config, "records": records, "target": target,
        "patterns": patterns, "files": files, "test_files": test_files,
        "impl_files": impl_files, "doc_files": doc_files, "texts": texts,
        "base": base, "dirty": dirty, "args": args,
        "head": git_text(root, "rev-parse", "HEAD").strip(),
        "branch": git_text(root, "rev-parse", "--abbrev-ref", "HEAD").strip(),
        "is_latest": bool(records) and records[-1]["name"] == target["name"],
        "state": worktree_state(root, patterns, target["front"].get("artifacts_hash", "")),
    }

    # --- 上流の状態（runner と同じ関数で判定する）
    stages = fr.split_list(config.get("stages", ""))
    data["upstream"] = []

    for stage in stages:
        if stage in (STAGE, fr.spec_stage(config)):
            continue
        state = fr.stage_baseline_state(root, config, ctx, stage)
        record = fr.latest_pass_of_stage(root, feature_dir, stage)
        if state == "changed" and record is not None:
            recorded = fr.read_front_matter(record).get("artifacts_hash", "")
            state = worktree_state(root, fr.stage_artifacts(config, stage, ctx), recorded)
        data["upstream"].append((stage, state, record.name if record else ""))

    spec_ok, spec_message = fr.check_spec_baseline(root, config, ctx)
    spec_record, _ = fr.find_spec_approval(root, config, feature_dir)
    data["spec"] = {"ok": spec_ok, "message": spec_message,
                    "record": spec_record.name if spec_record else ""}

    # --- 人間確認欄
    heading = config.get(f"approval_heading_{STAGE.lower()}", "")
    data["approval"] = checkboxes(target_text, heading)
    data["approval_heading"] = heading
    data["human_note"] = fr.read_human_note(target["path"], config.get("human_note_heading", ""))
    data["note_processed"] = bool(data["human_note"]) and fr.is_note_processed(
        root, feature_dir, target["path"])

    # --- Gate記録と 25_review_result.md の本文（AI記述として引用する）
    data["gate_sections"] = split_sections(target_text)
    review_path = f"{feature_dir}/25_review_result.md"
    review_text = texts.get(review_path)
    data["review"] = {
        "path": review_path, "exists": review_text is not None,
        "sections": split_sections(review_text or ""),
        "final": single_value(review_text or "", "最終判定"),
        "next_step": single_value(review_text or "", "次工程移行判定"),
        "mentions_target": target["name"] in (review_text or ""),
    }

    # --- 変更の把握
    commit = base["commit"]
    data["committed"] = name_status(root, commit, "HEAD") if commit else []
    data["base_subject"] = git_text(root, "log", "-1", "--format=%h %ad %s", "--date=short",
                                    commit).strip() if commit else ""
    data["base_checks"] = []

    if commit and base["prev"] is not None:
        for stage in stages:
            if stage == fr.spec_stage(config):
                continue
            # CP3 は直前の CP3 PASS 記録そのもの、上流はそれより前の直近の PASS 記録と照合する
            record = base["prev"] if stage == STAGE else previous_pass(records, base["prev"], stage)
            recorded = record["front"].get("artifacts_hash", "") if record else ""
            actual = hashes_at_commit(root, commit, fr.stage_artifacts(config, stage, ctx))
            verdict = "判定不能" if not recorded or not actual else (
                "一致" if recorded == actual[0] else
                "一致（改行を CRLF として計算）" if recorded == actual[1] else "不一致")
            data["base_checks"].append((stage, record["name"] if record else "", verdict))

    def old_text(path: str) -> str | None:
        out = git(root, "show", f"{commit}:{path}")
        return decode(out.stdout) if out.returncode == 0 else None

    data["code_diffs"] = {}
    data["doc_diffs"] = {}
    data["ref_diffs"] = {}

    if commit:
        old_code = git_text(root, "ls-tree", "-r", "--name-only", "-z", commit, "--", *patterns)
        code_paths = sorted(set(files) | {n for n in old_code.split("\0") if n})
        for path in code_paths:
            data["code_diffs"][path] = diff_file(old_text(path), read_text(root / path))

        old_docs = git_text(root, "ls-tree", "--name-only", "-z", commit, feature_dir + "/")
        doc_paths = sorted(set(doc_files) | {n for n in old_docs.split("\0") if n.endswith(".md")})
        for path in doc_paths:
            data["doc_diffs"][path] = diff_file(old_text(path), read_text(root / path))

        # feature 外で変更され、かつ feature 文書の中でパスが言及されているファイル
        doc_text = "\n".join(texts.get(path, "") for path in doc_files)
        outside = {path for _, path in data["committed"]} | set(dirty)
        for path in sorted(outside):
            if path.startswith(feature_dir + "/") or path in files:
                continue
            if path in doc_text:
                current = (root / path).read_bytes() if (root / path).is_file() else b""
                if b"\0" not in current:
                    data["ref_diffs"][path] = diff_file(old_text(path), read_text(root / path))

    # --- 要求ID の対応（文字列としての出現だけを使う）
    req_re, vp_re = args.req_pattern, args.viewpoint_pattern
    spec_file = fr.spec_path(root, config, ctx)
    spec_path = fr.rel(root, spec_file) if spec_file else f"{feature_dir}/20_spec.md"
    plan_path = f"{feature_dir}/23_test_plan.md"
    spec_text = texts.get(spec_path, "")
    design_paths = [f"{feature_dir}/21_design.md", f"{feature_dir}/22_flow.md"]

    functions: list[dict] = []
    unparsed: list[str] = []
    for path in test_files:
        parsed = test_functions(path, texts.get(path, ""), vp_re, req_re)
        if parsed is None:
            unparsed.append(path)
        else:
            functions += parsed

    data["trace"] = {
        "spec_path": spec_path, "plan_path": plan_path,
        "plan_exists": plan_path in texts,
        "reqs": id_lines(spec_text, req_re), "spec_text": spec_text,
        "design": {p: id_lines(texts[p], req_re) for p in design_paths if p in texts},
        "impl": {p: id_lines(texts[p], req_re) for p in impl_files if p in texts},
        "viewpoints": viewpoint_rows(texts.get(plan_path, ""), vp_re, req_re),
        "plan_reqs": id_lines(texts.get(plan_path, ""), req_re),
        "functions": functions, "unparsed": unparsed,
    }

    # --- 注意を引く文字列
    data["markers"] = [
        (path, number, line.strip())
        for path in impl_files + test_files + doc_files
        if not path.endswith(NON_BASELINE_DOCS)
        for number, line in enumerate(texts.get(path, "").splitlines(), start=1)
        if MARKER_RE.search(line)
    ]

    data["tests"] = run_tests(root, test_files) if args.run_tests else None

    # --- 参照元の一覧
    data["sources"] = []
    for path in doc_files + impl_files + test_files + [r["rel"] for r in records]:
        file = root / path
        if file.is_file():
            data["sources"].append((path, fr.file_hash(file), dirty.get(path, "")))

    data["checks"] = build_checks(data)
    return data


def build_checks(d: dict) -> list[dict]:
    """人間が重点的に確認すべき点を、規則で機械的に挙げる。合否は判定しない。

    各項目は {level, text, href, ask, links}。
      level  warn  規則上、確認が必要な状態
             ask   事実は把握したが、問題かどうかを機械では決められない（人間判断）
             info  参考情報
             ok    問題を検出しなかった確認
      text   機械が把握した事実
      ask    人間が判断すること（ある場合だけ）
      links  事実の根拠になる行への直接リンク [(表示名, リンク先)]
    """
    checks: list[dict] = []
    front = d["target"]["front"]
    trace = d["trace"]

    def add(level: str, text: str, href: str = "", ask: str = "", links=()) -> None:
        checks.append({"level": level, "text": text, "href": href, "ask": ask, "links": list(links)})

    verdict = front.get("verdict", "")
    if verdict != "PASS":
        add("warn", f"対象 Gate記録の verdict は PASS ではありません（{verdict or '未記入'}）。", "#sec-overview")
    if front.get("next_step", "") == "条件付きGO":
        add("warn", "next_step が 条件付きGO です。Gate記録に書かれた条件を確認してください。", "#sec-open")
    if not d["is_latest"]:
        add("warn", f"この記録より後に Gate記録があります（最新: {d['records'][-1]['name']}）。"
            "最新の状態ではない可能性があります。", "#sec-changes")

    state_text = {
        "changed": ("warn", "実装・テストが、対象 Gate記録の判定時（artifacts_hash）から変更されています。"
                            "この資料は現在の作業ツリーを表示しています。"),
        "eol_only": ("info", "実装・テストは判定時と改行コード（CRLF/LF）だけが異なります。内容は同じです。"
                             "runner は「通過後に変更あり」と判定します。"),
        "unknown": ("warn", "対象 Gate記録に artifacts_hash がなく、判定時と現在の実装が同じかを機械的に確認できません。"),
    }
    if d["state"] in state_text:
        add(*state_text[d["state"]], "#sec-overview")

    for stage, state, _ in d["upstream"]:
        if state == "changed":
            add("warn", f"上流 {stage} の成果物が、{stage} の PASS 後に変更されています。", "#sec-overview")
    if not d["spec"]["ok"]:
        add("warn", "現在の仕様書に一致する人間の仕様承認を確認できません。", "#sec-overview")

    for key, label, level in (
        ("findings_open", "未解決の FINDING", "warn"),
        ("human_decision_required", "人間判断が必要な事項", "warn"),
        ("guard_violations", "変更範囲ガードの違反", "warn"),
    ):
        value = to_int(front.get(key, ""))
        if value:
            add(level, f"{label}が {value} 件と記録されています。", "#sec-open")

    rounds = to_int(front.get("review_rounds", ""))
    if rounds and rounds > 1:
        add("info", f"修正ループを {rounds} ラウンド経ています。「修正の確認」を見てください。", "#sec-changes")

    for covered, total, label in (("req_covered", "req_total", "要求"),
                                  ("viewpoint_covered", "viewpoint_total", "テスト観点")):
        a, b = to_int(front.get(covered, "")), to_int(front.get(total, ""))
        if a is not None and b is not None and a < b:
            add("warn", f"{label}カバレッジが {a} / {b} と記録されています。", "#sec-trace")

    recorded_reqs = to_int(front.get("req_total", ""))
    if recorded_reqs is not None and recorded_reqs != len(trace["reqs"]):
        add("warn", f"記録値 req_total（{recorded_reqs}）と、仕様書から機械抽出した要求ID数"
            f"（{len(trace['reqs'])}）が一致しません。", "#sec-trace")
    recorded_vps = to_int(front.get("viewpoint_total", ""))
    if recorded_vps is not None and trace["plan_exists"] and recorded_vps != len(trace["viewpoints"]):
        add("warn", f"記録値 viewpoint_total（{recorded_vps}）と、テスト計画の表から機械抽出した観点ID数"
            f"（{len(trace['viewpoints'])}）が一致しません。", "#sec-trace")

    if trace["viewpoints"]:
        covered_reqs = {req for row in trace["viewpoints"].values() for req in row["reqs"]}
        # 観点表に対応がない要求。対応がないこと自体は事実だが、不備かどうかは決めない。
        # 本文に言及があっても、その内容は解釈しない（解決済みとは扱わない）。
        for req in trace["reqs"]:
            if req in covered_reqs:
                continue
            mentions = trace["plan_reqs"].get(req, [])
            if mentions:
                add("ask", f"{req} は、テスト計画の観点表では観点IDと対応づいていません。"
                    f"テスト計画の本文には {req} への言及が {len(mentions)} 箇所あります。", "#sec-trace",
                    ask="本文の記述が、専用のテスト観点を設けない理由として妥当か。"
                        "その要求を別の方法（実装レビューなど）で確認できているか。"
                        "このツールは本文の内容を解釈していません。",
                    links=[(f"テスト計画 L{n}", "#" + anchor(trace["plan_path"], n)) for n in mentions])
            else:
                add("warn", f"{req} は、テスト計画の観点表で観点IDと対応づいておらず、"
                    "テスト計画の本文にも記載がありません。", "#sec-trace",
                    ask="この要求を、どのテストまたはレビューで確認するのか。")

        used = {vp for function in trace["functions"] for vp in function["viewpoints"]}
        unused = [vp for vp in trace["viewpoints"] if vp not in used]
        if unused and not trace["unparsed"]:
            add("warn", "どのテスト関数にも ID の記載がない観点: " + ", ".join(unused), "#sec-trace")

    no_ids = [f["name"] for f in trace["functions"] if not f["viewpoints"] and not f["reqs"]]
    if no_ids:
        add("info", f"要求ID・観点ID の記載がないテスト関数が {len(no_ids)} 件あります。", "#sec-trace")
    if any(function["skip"] for function in trace["functions"]):
        add("warn", "skip / xfail の指定を持つテスト関数があります。", "#sec-tests")

    base = d["base"]
    if base["kind"] == "unknown":
        add("warn", "変更前の状態を特定できないため、差分を表示していません。", "#sec-changes")
    elif base["kind"] == "initial":
        add("info", "これより前に CP3 PASS 記録がありません（初回）。実装・テストの全体がレビュー対象です。", "#sec-code")

    for path, diff in d["code_diffs"].items():
        if diff["status"] != "same":
            add("info", f"変更された実装・テスト: {path}（+{diff['added']} / -{diff['removed']}）", "#sec-code")
    if d["doc_diffs"].get(trace["spec_path"], {}).get("status", "same") != "same":
        add("warn", "比較基準から仕様書（20_spec.md）が変更されています。", "#sec-reason")
    if d["ref_diffs"]:
        add("info", "feature 文書が参照している feature 外のファイルが変更されています: "
            + ", ".join(d["ref_diffs"]), "#sec-reason")

    relevant = [p for p in d["files"] + d["doc_files"] if p in d["dirty"]]
    if relevant:
        add("warn", "未コミットの変更があります: " + ", ".join(relevant), "#sec-changes")
    if d["markers"]:
        add("warn", f"TODO / FIXME などの記載が {len(d['markers'])} 箇所あります。", "#sec-open")

    tests = d["tests"]
    if tests is None:
        add("info", "この資料の生成時にテストを実行していません（--run-tests で実測結果を埋め込めます）。", "#sec-tests")
    else:
        problem = run_problem(tests)
        bad = [c for c in tests["cases"] if c["outcome"] in ("failed", "error")]
        skipped = [c for c in tests["cases"] if c["outcome"] == "skipped"]
        if bad:
            add("warn", f"実測でテストが {len(bad)} 件失敗しました。", "#sec-tests")
        if skipped:
            add("warn", f"実測でテストが {len(skipped)} 件スキップされました。", "#sec-tests")
        # 終了コード 1 で失敗ケースがある場合は、上の「失敗」がその理由を表している
        if problem and not (tests["returncode"] == 1 and bad):
            add("warn", "テストの実測結果を成功として扱えません: " + problem.splitlines()[0], "#sec-tests")
        if not problem and not bad and not skipped:
            add("ok", f"実測でテスト {len(tests['cases'])} 件がすべて成功しました。", "#sec-tests")

    review = d["review"]
    if not review["exists"]:
        add("warn", "25_review_result.md がありません。", "#sec-overview")
    else:
        if review["final"] and review["final"] != "OK":
            add("warn", f"25_review_result.md の最終判定は「{review['final']}」です。", "#sec-open")
        if not review["mentions_target"]:
            add("info", "25_review_result.md に対象 Gate記録のファイル名が書かれていません。"
                "別の実行時の結果である可能性があります。", "#sec-overview")

    if d["approval"] and all(checked for checked, _ in d["approval"]):
        add("info", "受け入れ判断はすでに全項目チェック済みです。", "#sec-overview")
    if d["human_note"] and not d["note_processed"]:
        add("warn", "「気になる点」に未処理の記入があります。", "#sec-open")
    if front.get("review_independence", "") == "same_context":
        add("info", "レビュー独立性は same_context（同一セッションでのレビュー）と記録されています。", "#sec-overview")

    order = {"warn": 0, "ask": 1, "info": 2, "ok": 3}
    return sorted(checks, key=lambda item: order[item["level"]])


# ---------------------------------------------------------------- Markdown の簡易表示


def inline(text: str) -> str:
    """エスケープしてから、`code` と **強調** だけを装飾する。"""
    out = esc(text)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)


def md_table(rows: list[str]) -> str:
    cells = [[cell.strip() for cell in row.strip("|").split("|")] for row in rows]

    def is_separator(row: list[str]) -> bool:
        return bool(row) and all(re.fullmatch(r":?-{2,}:?", cell) for cell in row)

    header = cells[0] if len(cells) > 1 and is_separator(cells[1]) else None
    body = [row for row in (cells[1:] if header else cells) if not is_separator(row)]
    out = ['<table class="grid">']

    if header:
        out.append("<thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in header) + "</tr></thead>")

    out.append("<tbody>")
    out += ["<tr>" + "".join(f"<td>{inline(c)}</td>" for c in row) + "</tr>" for row in body]
    out.append("</tbody></table>")
    return "".join(out)


def md_to_html(text: str) -> str:
    """Gate記録などの引用を読みやすくするための、最小限の Markdown 表示。

    表・箇条書き・コードブロック・見出し・段落だけを扱う。入力はすべてエスケープする。
    正確な内容は、常に元のファイルを正とする。
    """
    lines = text.splitlines()
    out: list[str] = []
    paragraph: list[str] = []
    items: list[str] = []

    def flush() -> None:
        if paragraph:
            out.append("<p>" + "<br>".join(inline(item) for item in paragraph) + "</p>")
            paragraph.clear()
        if items:
            out.append('<ul class="md">' + "".join(items) + "</ul>")
            items.clear()

    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()

        if stripped.startswith("```"):
            flush()
            block = []
            index += 1
            while index < len(lines) and not lines[index].strip().startswith("```"):
                block.append(lines[index])
                index += 1
            out.append('<pre class="code">' + esc("\n".join(block)) + "</pre>")
            index += 1
            continue

        if stripped.startswith("|"):
            flush()
            rows = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                rows.append(lines[index].strip())
                index += 1
            out.append(md_table(rows))
            continue

        heading = re.match(r"^#{1,6}\s+(.*)$", stripped)
        if heading:
            flush()
            out.append(f'<p class="md-h">{inline(heading.group(1))}</p>')
            index += 1
            continue

        item = re.match(r"^(\s*)([-*+]|\d+\.)\s+(.*)$", line)
        if item:
            if paragraph:
                flush()
            level = min(len(item.group(1).replace("\t", "  ")) // 2, 3)
            content = item.group(3)
            if item.group(2)[0].isdigit():  # 番号つきリストは番号を本文に残す
                content = f"{item.group(2)} {content}"
            box = re.match(r"^\[([ xX])\]\s*(.*)$", content)
            mark = ""
            if box:
                checked = box.group(1).lower() == "x"
                mark = f'<span class="box{" on" if checked else ""}">{"☑" if checked else "☐"}</span> '
                content = box.group(2)
            items.append(f'<li class="lv{level}">{mark}{inline(content)}</li>')
            index += 1
            continue

        if not stripped:
            flush()
        else:
            if items:
                flush()
            paragraph.append(stripped)
        index += 1

    flush()
    return "".join(out)


# ---------------------------------------------------------------- HTML の部品


def badge(kind: str) -> str:
    return f'<span class="badge {kind}">{BADGES[kind]}</span>'


def table(headers: list[str], rows: list[list[str]], cls: str = "grid") -> str:
    """セルは HTML として渡す（呼び出し側でエスケープ済みであること）。"""
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return f'<table class="{cls}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def none(text: str = "記載なし") -> str:
    return f'<span class="none">{esc(text)}</span>'


def file_href(d: dict, path: str) -> str:
    """HTML の場所から見た、実ファイルへの相対リンク。"""
    try:
        relative = os.path.relpath(d["root"] / path, d["out_dir"]).replace(os.sep, "/")
        return quote(relative)
    except ValueError:  # 別ドライブなど、相対パスにできない場合
        return (d["root"] / path).as_uri()


def ref(d: dict, path: str, line: int | None = None, label: str = "") -> str:
    """ファイル（と行）への参照。本文を埋め込んでいればページ内、なければ実ファイルへ。"""
    text = label or (Path(path).name if line is None else f"{Path(path).name}:{line}")
    if path in d["embedded"]:
        return f'<a href="#{anchor(path, line)}" title="{esc(path)}">{esc(text)}</a>'
    return f'<a href="{esc(file_href(d, path))}" title="{esc(path)}">{esc(text)}</a>'


def line_refs(d: dict, path: str, lines: list[int]) -> str:
    return " ".join(ref(d, path, n, f"L{n}") for n in lines)


def quote_block(kind: str, source: str, title: str, body: str) -> str:
    """Gate記録などの本文の引用。誰が書いたものかを必ず示す。"""
    label = "AI記述＋人間記入" if kind == "mixed" else BADGES[kind]
    css = "ai" if kind == "mixed" else kind
    return (
        f'<div class="quote {css}"><div class="quote-head"><span class="badge {css}">{label}</span> '
        f'{esc(source)}「{esc(title)}」</div>{md_to_html(body) or none("（本文なし）")}</div>'
    )


def gate_quotes(d: dict, key: str) -> str:
    """対象 Gate記録の節のうち、この章へ割り当てられたものを引用する。"""
    out = []
    for title, body in d["gate_sections"]:
        if route(title, GATE_ROUTES) == key:
            kind = "mixed" if "人間確認欄" in title else "ai"
            out.append(quote_block(kind, f"Gate記録 {d['target']['name']}", title, body))
    return "".join(out)


def review_quotes(d: dict, key: str) -> str:
    out = []
    for title, body in d["review"]["sections"]:
        if route(title, REVIEW_ROUTES) == key:
            out.append(quote_block("ai", "25_review_result.md", title, body))
    return "".join(out)


def listing(path: str, text: str) -> str:
    """行番号つきの全文。行ごとにアンカーを持つ。"""
    lines = text.splitlines()
    shown = lines[:MAX_LISTING_LINES]
    rows = "\n".join(
        f'<span class="l" id="{anchor(path, n)}" data-n="{n}">{esc(line)}</span>'
        for n, line in enumerate(shown, start=1)
    )
    more = "" if len(lines) <= MAX_LISTING_LINES else (
        f'<p class="note">{MAX_LISTING_LINES} 行を超えるため、以降は省略しました。実ファイルを参照してください。</p>')
    return f'<pre class="src">{rows}</pre>{more}'


def diff_html(d: dict, path: str, diff: dict, opened: bool = True, anchor_id: str = "") -> str:
    ident = f' id="{anchor_id}"' if anchor_id else ""
    status = {
        "added": "比較基準には存在しない（追加）", "deleted": "現在は存在しない（削除）",
        "modified": "変更あり", "same": "変更なし", "absent": "存在しない",
    }[diff["status"]]
    head = (f'<summary><code>{esc(path)}</code> — {status}'
            f'（+{diff["added"]} / -{diff["removed"]}）</summary>')

    if diff["status"] == "same":
        return f'<details class="file"{ident}><summary><code>{esc(path)}</code> — 変更なし</summary></details>'

    rows = []
    for hunk in diff["hunks"]:
        rows.append('<tr class="hunk"><td colspan="4">⋯</td></tr>')
        for sign, old_no, new_no, text in hunk:
            css = {"+": "add", "-": "del", " ": ""}[sign]
            new_cell = "" if new_no is None else (
                f'<a href="#{anchor(path, new_no)}">{new_no}</a>' if path in d["embedded"] else str(new_no))
            rows.append(
                f'<tr class="{css}"><td class="n">{old_no or ""}</td><td class="n">{new_cell}</td>'
                f'<td class="s">{esc(sign)}</td><td class="c">{esc(text)}</td></tr>'
            )

    note = '<p class="note">差分が長いため途中で省略しました。実ファイルを参照してください。</p>' if diff["truncated"] else ""
    return (f'<details class="file"{ident}{" open" if opened else ""}>{head}<table class="diff"><tbody>{"".join(rows)}</tbody></table>'
            f'{note}</details>')


def status_list(d: dict, entries: list[tuple[str, str]]) -> str:
    """変更ファイルを、feature との関係で分けて表示する。

    対象 feature と関係のない変更は、目立たないよう畳んで表示する（消しはしない）。
    """
    feature_dir = d["ctx"]["feature_dir"]
    referenced = "feature 文書が参照している feature 外ファイル"
    outside = "対象 feature 以外（このレビューの対象外）"
    groups: dict[str, list[str]] = {
        "実装・テスト（CP3 の成果物）": [], "feature 文書": [], "Gate記録": [], referenced: [], outside: [],
    }

    for status, path in sorted(entries, key=lambda item: item[1]):
        if path in d["files"] or fr.is_allowed(path, d["patterns"]):
            key = "実装・テスト（CP3 の成果物）"
        elif path.startswith(feature_dir + "/gates/"):
            key = "Gate記録"
        elif path.startswith(feature_dir + "/"):
            key = "feature 文書"
        elif path in d["ref_diffs"]:
            key = referenced
        else:
            key = outside
        groups[key].append(f"<li><code>{esc(status)}</code> {esc(path)}</li>")

    out = []
    for name, items in groups.items():
        if not items:
            continue
        body = f'<ul class="files">{"".join(items)}</ul>'
        if name == outside:
            out.append(f'<details class="minor"><summary>{esc(name)}: {len(items)} 件</summary>{body}</details>')
        else:
            out.append(f"<h4>{esc(name)}（{len(items)}）</h4>{body}")

    related = sum(len(items) for name, items in groups.items() if name != outside)
    if not related:
        out.insert(0, f"<p>{none('対象 feature に関係する変更はありません。')}</p>")

    return "".join(out)


# ---------------------------------------------------------------- 各章


def section_overview(d: dict) -> str:
    front = d["target"]["front"]
    keys = ["gate", "verdict", "next_step", "return_to", "blocked_reason", "recorded_by", "mode",
            "triggered_by", "triggered_by_record", "supersedes", "started_at", "finished_at",
            "review_rounds", "findings_total", "findings_open", "guard_violations",
            "req_covered", "req_total", "viewpoint_covered", "viewpoint_total",
            "human_decision_required", "review_independence", "feature_difficulty",
            "worker_model_class", "reviewer_model_class", "model_selection", "artifacts_hash"]
    rows = [[f"<code>{esc(k)}</code>", esc(front[k]) if front.get(k) else none("空")]
            for k in keys if k in front]

    state_label = {
        "match": "判定時と同じ", "eol_only": "改行コードのみ相違（内容は同じ）",
        "changed": "判定後に変更あり", "unknown": "判定不能（artifacts_hash なし）",
        "no_pass": "PASS 記録なし",
    }
    approval = d["approval"]
    checked = sum(1 for done, _ in approval if done)
    approval_text = none("承認欄が見つかりません") if not approval else (
        f'{checked} / {len(approval)} 項目がチェック済み'
        + ("（全項目チェック済み）" if checked == len(approval) else "（未承認）"))
    review = d["review"]

    facts = [
        ["対象 Gate記録", ref(d, d["target"]["rel"], label=d["target"]["rel"]) + " " + badge("fact")],
        ["feature の最新 Gate記録か", ("はい" if d["is_latest"] else
                                  f"いいえ（最新: {esc(d['records'][-1]['name'])}）") + " " + badge("fact")],
        ["実装・テストの現在の状態", f'<strong>{state_label[d["state"]]}</strong>（対象記録の artifacts_hash と'
                           "現在の作業ツリーを照合） " + badge("fact")],
    ]
    for stage, state, name in d["upstream"]:
        facts.append([f"上流 {esc(stage)} の成果物",
                      f'{state_label.get(state, state)}（{esc(name) or "記録なし"}） ' + badge("fact")])
    facts += [
        ["仕様承認（CP1）", ("現在の 20_spec.md と一致する人間承認あり" if d["spec"]["ok"]
                        else "確認できません: " + esc(d["spec"]["message"]).replace("\n", "<br>"))
         + f'（{esc(d["spec"]["record"]) or "承認記録なし"}） ' + badge("fact")],
        [f"人間確認欄「{esc(d['approval_heading'])}」", approval_text + " " + badge("human")],
        ["25_review_result.md",
         (f'最終判定: <strong>{esc(review["final"]) or "記載なし"}</strong> ／ 次工程移行判定: '
          f'<strong>{esc(review["next_step"]) or "記載なし"}</strong> ' + badge("record")
          + ("" if review["mentions_target"] else " ／ 対象 Gate記録名の記載なし " + badge("fact")))
         if review["exists"] else none("ファイルなし")],
    ]

    boxes = "".join(
        f'<li><span class="box{" on" if done else ""}">{"☑" if done else "☐"}</span> {esc(label)}</li>'
        for done, label in approval)

    return (
        '<section id="sec-overview"><h2>1. 対象と状態</h2>'
        + table(["確認項目", "結果"], facts)
        + (f'<h3>受け入れ判断のチェック状態 {badge("human")}</h3><ul class="md">{boxes}</ul>' if boxes else "")
        + f'<details><summary>Gate記録の front matter {badge("record")}</summary>'
        + '<p class="note">Reviewer AI が記録した値です。<code>artifacts_hash</code> などは runner が計算した値の転記です。</p>'
        + table(["項目", "値"], rows) + "</details>"
        + gate_quotes(d, "overview")
        + "</section>"
    )


def section_changes(d: dict) -> str:
    base = d["base"]
    prev = base["prev"]
    kind_text = {
        "specified": f"人間が指定したコミット（{esc(base['note'])}）",
        "verified": ("直前の CP3 PASS 記録の artifacts_hash と、実装・テストの内容が一致するコミットを特定しました"
                     + ("（その Gate記録を追加したコミット）" if base["how"] == "record"
                        else "（成果物の履歴から、内容が一致する最も新しいコミット）")
                     + ("。改行を CRLF として計算した場合に一致しました" if base["eol"] else "")),
        "initial": "これより前に CP3 PASS 記録がありません。比較基準はありません（初回）。",
        "unknown": "特定できません。" + esc(base["note"]),
    }[base["kind"]]

    rows = [["比較基準の決め方", kind_text + " " + badge("fact")]]
    if prev is not None:
        rows.append(["直前の CP3 PASS 記録", ref(d, prev["rel"], label=prev["name"])])
    if base["commit"]:
        rows.append(["比較基準コミット", f'<code>{esc(d["base_subject"])}</code>'])
        rows.append(["比較先", "現在の作業ツリー（未コミットの変更を含む）"])

    out = ['<section id="sec-changes"><h2>2. 今回の変更</h2>', table(["項目", "内容"], rows)]

    if base["kind"] == "unknown":
        out.append('<p class="alert">変更前の状態を特定できないため、差分は表示しません（推測しません）。'
                   "比較したいコミットが分かっている場合は <code>--base &lt;コミット&gt;</code> を指定してください。</p>")

    if d["base_checks"]:
        out.append(f"<h3>比較基準コミットの検証 {badge('fact')}</h3>"
                   '<p class="note">比較基準コミット時点の成果物ハッシュを計算し、当時の PASS 記録の artifacts_hash と照合した結果です。</p>')
        out.append(table(["stage", "照合した Gate記録", "結果"],
                         [[esc(s), esc(n) or none(), esc(v)] for s, n, v in d["base_checks"]]))

    # Gate記録の経過（直前の CP3 PASS より後〜対象記録）
    start = 0
    if prev is not None:
        start = next(i for i, r in enumerate(d["records"]) if r["name"] == prev["name"])
    history = []
    for record in d["records"][start:]:
        front = record["front"]
        mark = " ◀ 対象" if record["name"] == d["target"]["name"] else (
            " （比較基準）" if prev is not None and record["name"] == prev["name"] else "")
        history.append([
            ref(d, record["rel"], label=record["name"]) + esc(mark), esc(front.get("gate", "")),
            esc(front.get("verdict", "")), esc(front.get("next_step", "")),
            esc(front.get("triggered_by", "")),
            esc(Path(front.get("supersedes", "")).name) or "—",
            esc(front.get("review_rounds", "")), esc(front.get("findings_total", "")),
            esc(front.get("finished_at", "")),
        ])
    out.append(f"<h3>Gate記録の経過 {badge('record')}</h3>")
    out.append(table(["Gate記録", "stage", "verdict", "next_step", "triggered_by", "supersedes",
                      "ラウンド", "FINDING", "finished_at"], history))

    if base["commit"]:
        out.append(f"<h3>変更されたファイル：比較基準 → HEAD {badge('fact')}</h3>")
        out.append(status_list(d, d["committed"]))

    out.append(f"<h3>未コミットの変更 {badge('fact')}</h3>")
    out.append(status_list(d, [(s, p) for p, s in d["dirty"].items()]))
    out.append(gate_quotes(d, "changes"))
    out.append("</section>")
    return "".join(out)


def section_reason(d: dict) -> str:
    out = ['<section id="sec-reason"><h2>3. 変更の理由と、対応する要求・設計</h2>',
           '<p class="note">このツールは変更の理由を推測しません。理由を追うための材料として、'
           "上流文書（仕様・設計・テスト計画）の差分と、Gate記録の記述を並べます。"
           "Gate記録の因果（<code>triggered_by</code> / <code>supersedes</code>）は 2章の「Gate記録の経過」にあります。</p>"]

    if not d["base"]["commit"]:
        out.append(f"<p>{none('比較基準がないため、文書の差分は表示しません。')}</p>")
    else:
        req_re, vp_re = d["args"].req_pattern, d["args"].viewpoint_pattern
        touched: dict[str, set[str]] = {}

        for path, diff in d["doc_diffs"].items():
            if path.endswith(NON_BASELINE_DOCS):
                continue
            for hunk in diff["hunks"]:
                for sign, _, _, text in hunk:
                    if sign == " ":
                        continue
                    for found in re.findall(f"{req_re}|{vp_re}", text):
                        touched.setdefault(found, set()).add(Path(path).name)

        if touched:
            out.append(f"<h3>変更された行に現れる要求ID・観点ID {badge('fact')}</h3>")
            out.append(table(["ID", "変更行に ID が現れた文書"],
                             [[esc(i), esc(", ".join(sorted(touched[i])))] for i in sorted(touched)]))

        out.append(f"<h3>feature 文書の差分 {badge('fact')}</h3>"
                   '<p class="note"><code>25_review_result.md</code> と <code>tasks.md</code> は実行のたびに'
                   "書き換わる記録のため、畳んで表示します。</p>")
        out += [diff_html(d, path, diff, not path.endswith(NON_BASELINE_DOCS))
                for path, diff in d["doc_diffs"].items()]

        if d["ref_diffs"]:
            out.append(f"<h3>feature 文書が参照している feature 外ファイルの差分 {badge('fact')}</h3>"
                       '<p class="note">feature 文書の本文にパスが書かれており、かつ比較基準から変更されたファイルです。</p>')
            out += [diff_html(d, path, diff) for path, diff in d["ref_diffs"].items()]

    out.append(gate_quotes(d, "reason"))
    out.append("</section>")
    return "".join(out)


CHECK_LABELS = {"warn": "要確認", "ask": "人間判断", "info": "情報", "ok": "OK"}


def check_counts(d: dict) -> dict[str, int]:
    return {level: sum(1 for item in d["checks"] if item["level"] == level) for level in CHECK_LABELS}


def section_checks(d: dict) -> str:
    items = []
    for item in d["checks"]:
        links = "".join(f' <a href="{esc(href)}">{esc(label)}</a>' for label, href in item["links"])
        where = f' <a href="{esc(item["href"])}">→ 該当箇所</a>' if item["href"] else ""
        fact = "<strong>事実:</strong> " if item["ask"] else ""
        ask = (f'<div class="ask"><strong>人間が判断すること:</strong> {esc(item["ask"])}</div>'
               if item["ask"] else "")
        items.append(
            f'<li class="{item["level"]}"><span class="lvl">{CHECK_LABELS[item["level"]]}</span> '
            f'{fact}{esc(item["text"])}{links}{where}{ask}</li>')

    return (
        f'<section id="sec-checks"><h2>4. 重点的に確認する箇所 {badge("fact")}</h2>'
        '<p class="note">固定の規則で機械的に挙げた確認点です。合否の判定ではありません。'
        "<strong>ここに挙がっていないことは、問題がないことを意味しません。</strong></p>"
        '<p class="note"><strong>要確認</strong>: 規則上、確認が必要な状態 ／ '
        "<strong>人間判断</strong>: 事実は把握したが、問題かどうかを機械では決められない事項"
        "（不備とは限りません。解決済みとも判定していません） ／ <strong>情報</strong>: 参考情報</p>"
        f'<ul class="checks">{"".join(items)}</ul></section>'
    )


def outcome_cell(d: dict, function: dict) -> str:
    if d["tests"] is None:
        return none("未実行")
    if d["tests"]["error"]:
        return none("実測できず")
    counts = outcomes_for(d["tests"], function)
    if not counts:
        return none("結果なし")
    return " ".join(f'<span class="out {name}">{esc(name)} ×{count}</span>'
                    for name, count in sorted(counts.items()))


def section_trace(d: dict) -> str:
    trace = d["trace"]
    out = ['<section id="sec-trace"><h2>5. 要求IDから設計・実装・テストへの対応</h2>',
           f'<p class="note">{badge("fact")} ID の文字列がファイルのどこに書かれているかだけを機械的に拾った表です。'
           "「対応している」ことの意味的な正しさは確認していません。</p>",
           '<p class="note">「要求ID の記載なし」は、そのファイルに要求ID の文字列（例: <code>REQ-001</code>）が'
           "書かれていないという事実だけを表します。<strong>設計や実装が存在しない、対応していない、という意味ではありません。</strong>"
           '実装は <a href="#sec-code">6章のソースコード</a>、設計は <a href="#sec-sources">9章の全文</a>で確認してください。</p>']

    if not trace["reqs"]:
        out.append(f'<p>{none("仕様書から要求ID（" + d["args"].req_pattern + "）を抽出できませんでした。")}</p>')

    rows = []
    for req, lines in trace["reqs"].items():
        design = " ／ ".join(
            f"{esc(Path(p).name)} {line_refs(d, p, ids[req])}"
            for p, ids in trace["design"].items() if req in ids)
        impl = " ／ ".join(
            f"{esc(Path(p).name)} {line_refs(d, p, ids[req])}"
            for p, ids in trace["impl"].items() if req in ids)
        vps = [vp for vp, row in trace["viewpoints"].items() if req in row["reqs"]]
        functions = [f for f in trace["functions"]
                     if req in f["reqs"] or any(vp in f["viewpoints"] for vp in vps)]
        # 表で観点と対応づいていない要求は、テスト計画の本文で言及している行を示す
        mentions = trace["plan_reqs"].get(req, [])
        plan_cell = " ".join(ref(d, trace["plan_path"], trace["viewpoints"][vp]["line"], vp) for vp in vps)
        if not plan_cell:
            plan_cell = none("観点表に対応なし") + "<br>" + (
                "本文に言及あり: " + line_refs(d, trace["plan_path"], mentions) + "（内容は未解釈）"
                if mentions else none("本文にも記載なし"))
        rows.append([
            f"<strong>{esc(req)}</strong>",
            ref(d, trace["spec_path"], lines[0], f"L{lines[0]}") + " "
            + esc(excerpt_at(trace["spec_text"], lines[0])),
            design or none("要求ID の記載なし"),
            plan_cell,
            "<br>".join(ref(d, f["path"], f["line"], f["name"]) for f in functions) or none("該当するテスト関数なし"),
            "<br>".join(outcome_cell(d, f) for f in functions) or none("—"),
            impl or none("要求ID の記載なし"),
        ])
    if rows:
        out.append(table(["要求ID", "仕様（初出行の抜粋）", "設計・フロー内の要求ID の記載", "テスト観点（テスト計画の表）",
                          "ID を記載しているテスト関数", "実測結果", "実装コード内の要求ID の記載"], rows))
        if not any(trace["impl"].values()):
            out.append('<p class="note">実装ファイルには要求ID の文字列が 1 件も書かれていません。'
                       "そのため、この表では要求から実装コードの行へはたどれません。"
                       "<strong>実装されていないという意味ではありません。</strong>"
                       '実装の確認は、上の表のテスト関数と <a href="#sec-code">6章のソースコード</a>から行ってください。</p>')

    if trace["viewpoints"]:
        vp_rows = []
        for vp, row in trace["viewpoints"].items():
            functions = [f for f in trace["functions"] if vp in f["viewpoints"]]
            vp_rows.append([
                ref(d, trace["plan_path"], row["line"], vp), esc(row["text"]),
                esc(", ".join(row["reqs"])) or none(),
                "<br>".join(ref(d, f["path"], f["line"], f["name"]) for f in functions) or none("該当するテスト関数なし"),
                "<br>".join(outcome_cell(d, f) for f in functions) or none("—"),
            ])
        out.append(f"<h3>テスト観点ごとの対応 {badge('fact')}</h3>")
        out.append(table(["観点ID", "テスト計画の行", "同じ行の要求ID", "ID を記載しているテスト関数", "実測結果"], vp_rows))
    elif trace["plan_exists"]:
        out.append(f'<p>{none("テスト計画の表から観点ID（" + d["args"].viewpoint_pattern + "）を抽出できませんでした。")}</p>')

    orphans = [f for f in trace["functions"] if not f["viewpoints"] and not f["reqs"]]
    if orphans:
        out.append(f"<h3>要求ID・観点ID の記載がないテスト関数 {badge('fact')}</h3><ul class='files'>"
                   + "".join(f"<li>{ref(d, f['path'], f['line'], f['name'])}</li>" for f in orphans) + "</ul>")
    if trace["unparsed"]:
        out.append('<p class="alert">次のテストファイルは Python として解析できず、テスト関数を抽出していません: '
                   + esc(", ".join(trace["unparsed"])) + "</p>")

    out.append(gate_quotes(d, "trace"))
    out.append("</section>")
    return "".join(out)


def code_links(d: dict, path: str) -> str:
    """コード1ファイルぶんの「差分」「全文」へのリンク。"""
    diff = d["code_diffs"].get(path)
    parts = []

    if diff is not None and diff["status"] != "same":
        parts.append(f'<a href="#{anchor(path)}-diff">差分（+{diff["added"]} / -{diff["removed"]}）</a>')
    elif diff is not None:
        parts.append("変更なし")

    parts.append(f'<a href="#{anchor(path)}">全文</a>')
    return " ・ ".join(parts)


def review_target_text(d: dict) -> str:
    """ソースコードのどこがレビュー対象かの案内。比較基準の有無で変わる。"""
    kind = d["base"]["kind"]

    if d["base"]["commit"]:
        return "比較基準からの<strong>変更箇所</strong>がレビュー対象です。変更のない部分も全文で確認できます。"
    if kind == "initial":
        return ("これより前に CP3 PASS 記録がなく、比較基準がありません。"
                "実装・テストの<strong>全文</strong>がレビュー対象です。")
    return ("変更前の状態を特定できないため、差分は表示しません（推測しません）。"
            "実装・テストの<strong>全文</strong>がレビュー対象です。")


def section_code(d: dict) -> str:
    has_base = bool(d["base"]["commit"])
    out = ['<section id="sec-code"><h2>6. ソースコードとコード差分</h2>',
           f'<p class="alert">{review_target_text(d)}</p>']

    groups = [("実装", d["impl_files"]), ("テスト", d["test_files"])]
    rows = [[label, f"<code>{esc(path)}</code>", code_links(d, path),
             f'<a href="{esc(file_href(d, path))}">実ファイルを開く</a>']
            for label, paths in groups for path in paths]
    if rows:
        out.append(table(["種別", "ファイル", "ページ内の移動先", "正本"], rows))
    else:
        out.append(f"<p>{none('stage_cp3_artifacts に該当するファイルがありません。')}</p>")

    if has_base:
        out.append(f'<p class="note">{badge("fact")} 差分は、比較基準コミットの内容と現在の作業ツリーを行単位で比較した結果です。'
                   "差分の右側の行番号は、同じファイルの全文の該当行へのリンクです。</p>")

    for label, paths in groups:
        if not paths:
            continue
        out.append(f"<h3>{label}コード</h3>")
        for path in paths:
            if has_base and path in d["code_diffs"]:
                out.append(diff_html(d, path, d["code_diffs"][path], anchor_id=f"{anchor(path)}-diff"))
            if path in d["texts"]:
                lines = len(d["texts"][path].splitlines())
                # 比較基準がないときは全文がレビュー対象なので、開いた状態で表示する
                out.append(
                    f'<details class="file" id="{anchor(path)}"{"" if has_base else " open"}>'
                    f'<summary><code>{esc(path)}</code> の全文（現在の作業ツリー・{lines} 行）</summary>'
                    f'{listing(path, d["texts"][path])}</details>')

    removed = [path for path in d["code_diffs"] if path not in d["files"]]
    if removed:
        out.append("<h3>現在は存在しないファイル</h3>")
        out += [diff_html(d, path, d["code_diffs"][path]) for path in removed]

    out.append("</section>")
    return "".join(out)


def section_tests(d: dict) -> str:
    out = ['<section id="sec-tests"><h2>7. テスト結果と、その根拠</h2>']
    tests = d["tests"]

    out.append(f"<h3>この資料の生成時に実行した結果 {badge('measured')}</h3>")
    if tests is None:
        out.append('<p class="alert">この資料の生成時にはテストを実行していません。下の「AI記述」は Reviewer AI の報告であり、'
                   "このツールは再現を確認していません。<code>--run-tests</code> を付けて生成すると実測結果を埋め込みます。</p>")
    else:
        problem = run_problem(tests)
        if problem:
            out.append('<p class="alert"><strong>この実測結果は、成功として扱えません。</strong><br>'
                       + esc(problem).replace(chr(10), "<br>") + "</p>")

        if tests["returncode"] is not None:
            code = tests["returncode"]
            counts: dict[str, int] = {}
            for case in tests["cases"]:
                counts[case["outcome"]] = counts.get(case["outcome"], 0) + 1
            summary = "、".join(f"{name} {count} 件" for name, count in sorted(counts.items()))
            out.append(table(["項目", "内容"], [
                ["実行コマンド", f"<code>{esc(tests['command'])}</code>"],
                ["実行環境", esc(tests["versions"])],
                ["終了コード", esc(code) + ("（正常終了）" if code == 0 else
                                       f"（{esc(PYTEST_EXIT_CODES.get(code, '意味は不明'))}）")],
                ["結果", f"<strong>{esc(summary)}</strong>（合計 {len(tests['cases'])} 件）" if summary
                 else none("テストケースの記録なし")],
                ["実行対象", "現在の作業ツリー（1章の「実装・テストの現在の状態」を参照）"],
            ]))

        if tests["cases"]:
            out.append(table(["テストケース", "結果", "詳細"], [
                [esc(case["classname"].rsplit(".", 1)[-1] + "::" + case["name"]),
                 f'<span class="out {esc(case["outcome"])}">{esc(case["outcome"])}</span>', esc(case["detail"])]
                for case in tests["cases"]]))

    functions = d["trace"]["functions"]
    if functions:
        out.append(f"<h3>テスト関数の一覧（根拠となるコード） {badge('fact')}</h3>")
        out.append(table(["テスト関数", "定義位置", "記載されている ID", "skip / xfail", "実測結果"], [
            [esc(f["name"]), ref(d, f["path"], f["line"]),
             esc(", ".join(f["viewpoints"] + f["reqs"])) or none(),
             "あり" if f["skip"] else "—", outcome_cell(d, f)]
            for f in functions]))

    out.append(gate_quotes(d, "tests"))
    out.append(review_quotes(d, "tests"))
    out.append("</section>")
    return "".join(out)


def section_open(d: dict) -> str:
    front = d["target"]["front"]
    rows = [[f"<code>{k}</code>", esc(front.get(k, "")) or none("空")]
            for k in ("findings_total", "findings_open", "human_decision_required",
                      "guard_violations", "blocked_reason", "return_to")]
    out = ['<section id="sec-open"><h2>8. 未解決事項・未確認事項・残存リスク</h2>',
           f"<h3>Gate記録の記録値 {badge('record')}</h3>", table(["項目", "値"], rows)]

    out.append(f"<h3>TODO / FIXME などの記載 {badge('fact')}</h3>")
    if d["markers"]:
        out.append(table(["位置", "行の内容"],
                         [[ref(d, p, n), f"<code>{esc(text)}</code>"] for p, n, text in d["markers"]]))
    else:
        out.append(f"<p>{none('実装・テスト・feature 文書（25_review_result.md と tasks.md を除く）に該当する記載はありません。')}</p>")

    out.append(f"<h3>「気になる点」の記入 {badge('human')}</h3>")
    if d["human_note"]:
        state = "後続の Gate記録で処理済み" if d["note_processed"] else "未処理"
        out.append(f'<pre class="code">{esc(d["human_note"])}</pre><p class="note">{state}</p>')
    else:
        out.append(f"<p>{none('記入なし')}</p>")

    out.append("<h3>このツールが確認していないこと</h3><ul class='md'>"
               "<li>実装が仕様・設計の<strong>意味</strong>どおりであるか（ID の文字列の出現しか見ていません）</li>"
               "<li>テストのアサーションが要求を十分に検証しているか</li>"
               "<li>「AI記述」として引用した内容が事実かどうか</li>"
               "<li>feature 文書に書かれていない依存関係や、他の feature への影響</li>"
               "<li>entrypoint・結合試験など、CP3 の成果物（<code>stage_cp3_artifacts</code>）以外のコード</li></ul>")

    out.append(gate_quotes(d, "open"))
    out.append(review_quotes(d, "open"))
    others = gate_quotes(d, "other")
    if others:
        out.append("<h3>Gate記録のその他の節</h3>" + others)
    out.append("</section>")
    return "".join(out)


def section_sources(d: dict) -> str:
    rows = []
    for path, digest, status in d["sources"]:
        code = path in d["impl_files"] + d["test_files"]
        inpage = (f'<a href="#{anchor(path)}">{"全文（6章）" if code else "本文"}</a>'
                  if path in d["embedded"] else "—")
        rows.append([
            f'<a href="{esc(file_href(d, path))}">{esc(path)}</a>', inpage,
            f"<code>{digest[:12]}</code>",
            f"<code>{esc(status)}</code> 未コミットの変更あり" if status else "未コミットの変更なし",
        ])

    out = ['<section id="sec-sources"><h2>9. 参照元（正式資料と実際のコード）</h2>',
           f'<p class="note">{badge("fact")} この資料は下記ファイルの生成時点の内容から作りました。'
           "判断の根拠は、必ずリンク先の実ファイルを正としてください。"
           "SHA-256 が現在のファイルと異なる場合、この資料は古くなっています。</p>",
           table(["ファイル（実ファイルへのリンク）", "ページ内", "SHA-256（先頭12桁）", "git の状態"], rows)]

    out.append('<p class="note">実装・テストの全文は <a href="#sec-code">6章</a>にあります。</p>')

    for path in d["embedded"]:
        if path in d["impl_files"] + d["test_files"]:
            continue
        out.append(
            f'<details class="file" id="{anchor(path)}"><summary><code>{esc(path)}</code> の全文</summary>'
            f'{listing(path, d["texts"][path])}</details>')

    out.append("</section>")
    return "".join(out)


# ---------------------------------------------------------------- ページ全体

CSS = """
:root{--fg:#1f2328;--muted:#59636e;--bg:#fff;--panel:#f6f8fa;--line:#d1d9e0;--link:#0969da;
--warn:#9a6700;--warn-bg:#fff8c5;--ok:#1a7f37;--add:#dafbe1;--del:#ffebe9;--ai:#8250df;--human:#bc4c00}
@media(prefers-color-scheme:dark){:root{--fg:#e6edf3;--muted:#9198a1;--bg:#0d1117;--panel:#161b22;
--line:#3d444d;--link:#4493f8;--warn:#d29922;--warn-bg:#2e2a1c;--ok:#3fb950;--add:#12261e;--del:#2d1517;
--ai:#b083f0;--human:#f0883e}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.65 "Segoe UI","Hiragino Sans","Yu Gothic UI",Meiryo,sans-serif}
main{max-width:1180px;margin:0 auto;padding:16px}
a{color:var(--link)}
h1{font-size:22px;margin:8px 0}
h2{font-size:19px;margin:36px 0 10px;padding-bottom:6px;border-bottom:2px solid var(--line)}
h3{font-size:16px;margin:22px 0 8px}
h4{font-size:14px;margin:14px 0 4px}
code,pre{font-family:Consolas,"Cascadia Mono",Menlo,monospace;font-size:13px}
code{background:var(--panel);padding:1px 4px;border-radius:4px}
nav{position:sticky;top:0;background:var(--bg);border-bottom:1px solid var(--line);padding:8px 16px;font-size:13px;z-index:2}
nav a{margin-right:12px;white-space:nowrap;display:inline-block}
.banner{background:var(--warn-bg);border:1px solid var(--warn);border-radius:6px;padding:10px 14px;margin:12px 0}
.meta{color:var(--muted);font-size:13px}
.note{color:var(--muted);font-size:13px;margin:6px 0}
.alert{border-left:4px solid var(--warn);background:var(--warn-bg);padding:8px 12px;margin:10px 0}
.none{color:var(--muted);font-style:italic}
.badge{display:inline-block;font-size:11px;font-weight:600;padding:0 7px;border-radius:10px;border:1px solid;vertical-align:middle;white-space:nowrap}
.badge.fact,.badge.measured{color:var(--ok)}
.badge.record{color:var(--muted)}
.badge.ai{color:var(--ai)}
.badge.human{color:var(--human)}
.table-wrap,table{max-width:100%}
table.grid{border-collapse:collapse;margin:8px 0;display:block;overflow-x:auto}
table.grid th,table.grid td{border:1px solid var(--line);padding:5px 9px;text-align:left;vertical-align:top}
table.grid th{background:var(--panel);font-weight:600;white-space:nowrap}
.quote{border:1px solid var(--line);border-left:4px solid var(--ai);border-radius:6px;padding:8px 14px;margin:12px 0}
.quote-head{font-size:13px;color:var(--muted);margin-bottom:4px}
.md-h{font-weight:700;margin:12px 0 4px}
ul.md,ul.files,ul.checks{margin:6px 0;padding-left:22px}
ul.md li.lv1{margin-left:20px}
ul.md li.lv2{margin-left:40px}
ul.md li.lv3{margin-left:60px}
ul.files{list-style:none;padding-left:4px;font-size:13px}
ul.checks{list-style:none;padding:0}
ul.checks li{border:1px solid var(--line);border-left-width:5px;border-radius:6px;padding:7px 12px;margin:6px 0}
ul.checks li.warn{border-left-color:var(--warn);background:var(--warn-bg)}
ul.checks li.ok{border-left-color:var(--ok)}
ul.checks li.ask{border-left-color:var(--ai)}
.ask{margin-top:4px;font-size:14px}
.start{border:2px solid var(--link);border-radius:8px;padding:4px 16px 8px;margin:14px 0}
.start h2{margin-top:10px;border-bottom:none}
.sub{display:block;color:var(--muted);font-size:13px}
ol.steps{margin:6px 0;padding-left:26px}
ol.steps li{margin:8px 0}
.step{font-weight:700;font-size:16px}
details.minor{color:var(--muted);font-size:13px}
.lvl{font-weight:700;margin-right:6px}
.box{font-size:16px}
.box.on{color:var(--ok)}
.out{font-weight:600;white-space:nowrap}
.out.passed{color:var(--ok)}
.out.failed,.out.error,.out.skipped{color:var(--warn)}
details{margin:8px 0}
details.file{border:1px solid var(--line);border-radius:6px}
details.file>summary{background:var(--panel);padding:6px 10px;cursor:pointer;border-radius:6px}
summary{cursor:pointer}
pre.code{background:var(--panel);padding:10px;border-radius:6px;overflow-x:auto;white-space:pre-wrap;word-break:break-all}
pre.src{margin:0;padding:8px 0;overflow-x:auto;line-height:1.5}
pre.src .l::before{content:attr(data-n);display:inline-block;width:4em;margin-right:12px;padding-right:8px;
text-align:right;color:var(--muted);border-right:1px solid var(--line);user-select:none}
pre.src .l:target{background:var(--warn-bg)}
table.diff{border-collapse:collapse;width:100%;font-family:Consolas,"Cascadia Mono",Menlo,monospace;font-size:13px}
table.diff td{padding:0 6px;vertical-align:top}
table.diff td.n{width:1%;text-align:right;color:var(--muted);user-select:none;white-space:nowrap}
table.diff td.s{width:1%;user-select:none}
table.diff td.c{white-space:pre-wrap;word-break:break-all}
table.diff tr.add{background:var(--add)}
table.diff tr.del{background:var(--del)}
table.diff tr.hunk td{color:var(--muted);background:var(--panel);text-align:center}
[id]{scroll-margin-top:52px}
@media print{nav{position:static}details.file{break-inside:avoid}}
"""

# 閉じている <details> の中の行へリンクしたとき、その <details> を開く。外部リソースは読まない。
SCRIPT = """
function openTarget(){var e=document.getElementById(decodeURIComponent(location.hash.slice(1)));
for(var n=e;n;n=n.parentElement){if(n.tagName==="DETAILS"){n.open=true}}if(e){e.scrollIntoView()}}
window.addEventListener("hashchange",openTarget);window.addEventListener("DOMContentLoaded",openTarget);
"""

NAV = [
    ("start", "レビュー開始"), ("sec-overview", "1 対象と状態"), ("sec-changes", "2 今回の変更"), ("sec-reason", "3 理由と要求・設計"),
    ("sec-checks", "4 重点確認"), ("sec-trace", "5 要求トレース"), ("sec-code", "6 ソースコード"),
    ("sec-tests", "7 テスト"), ("sec-open", "8 未解決・リスク"), ("sec-sources", "9 参照元"),
]


def measured_summary(d: dict) -> str:
    """生成時のテスト実行結果の一行表示。実行していなければ、そう書く。"""
    tests = d["tests"]

    if tests is None:
        return "<strong>未実行</strong>（この資料の生成時にテストを実行していません）"

    problem = run_problem(tests)
    bad = sum(1 for case in tests["cases"] if case["outcome"] in ("failed", "error"))
    skipped = sum(1 for case in tests["cases"] if case["outcome"] == "skipped")
    total = len(tests["cases"])

    if bad:
        text = f"<strong>{total} 件中 {bad} 件が失敗</strong>"
    elif problem:
        text = "<strong>成功として扱えません</strong>（" + esc(problem.splitlines()[0]) + "）"
    elif skipped:
        text = f"<strong>{total} 件中 {skipped} 件がスキップ</strong>（失敗なし）"
    else:
        text = f"<strong>{total} 件すべて成功</strong>（終了コード 0）"

    return text + " " + badge("measured")


def start_area(d: dict) -> str:
    """ページ先頭の「レビュー開始」エリア。

    既存の情報を並べ、読む順番と移動先を示すだけ。新しい合否判定はしない。
    """
    ctx, front, base = d["ctx"], d["target"]["front"], d["base"]
    counts = check_counts(d)
    approval = d["approval"]
    checked = sum(1 for done, _ in approval if done)

    if not approval:
        approval_text = none("承認欄が見つかりません")
    elif checked == len(approval):
        approval_text = f"<strong>チェック済み</strong>（{checked} / {len(approval)} 項目）"
    else:
        approval_text = f"<strong>未承認</strong>（{checked} / {len(approval)} 項目がチェック済み）"

    # 比較基準は「直前の CP3 PASS 記録」から決める。何と比べているかを、ここでも明示する。
    prev_name = esc(base["prev"]["name"]) if base["prev"] else ""

    if base["kind"] == "specified":
        base_text = f'<strong>あり</strong>（<code>{esc(d["base_subject"])}</code>）'
        base_sub = "人間が --base で指定したコミットです"
    elif base["commit"]:
        base_text = f'<strong>あり</strong>（<code>{esc(d["base_subject"])}</code>）'
        base_sub = f"直前の CP3 PASS 記録（{prev_name}）の時点と、実装・テストの内容が一致するコミットです"
    elif base["kind"] == "initial":
        base_text = "<strong>なし</strong>（これより前に CP3 PASS 記録がない）"
        base_sub = "比較基準は、直前の CP3 PASS 記録から決めます"
    else:
        base_text = "<strong>特定できません</strong>（差分は表示しません）"
        base_sub = f"直前の CP3 PASS 記録（{prev_name}）の時点のコミットを特定できませんでした"

    rows = [
        ["対象 feature", f"<strong>{esc(ctx['app'])}/{esc(ctx['feature'])}</strong>"],
        ["CP3 判定", f'<strong>verdict: {esc(front.get("verdict", "")) or "未記入"} ／ next_step: '
                   f'{esc(front.get("next_step", "")) or "未記入"}</strong> {badge("record")}'
                   f'<span class="sub">Reviewer AI が Gate記録（{esc(d["target"]["name"])}）に記録した値です</span>'],
        ["人間の承認状況", f'{approval_text} {badge("human")}'
                    f'<span class="sub">Gate記録の「{esc(d["approval_heading"])}」のチェック状態です</span>'],
        ["機械抽出による確認点", f'<strong>要確認 {counts["warn"]} 件</strong> ／ 人間判断 {counts["ask"]} 件 ／ '
                       f'情報 {counts["info"]} 件 {badge("fact")}'],
        ["生成時のテスト実行結果", measured_summary(d)],
        ["比較基準", f'{base_text} {badge("fact")}<span class="sub">{base_sub}</span>'],
    ]

    code = " ／ ".join(
        f"{label} <code>{esc(Path(path).name)}</code>（{code_links(d, path)}）"
        for label, paths in (("実装", d["impl_files"]), ("テスト", d["test_files"])) for path in paths)
    trace = d["trace"]
    opens = [f"{label} {esc(front.get(key, '')) or '記載なし'}"
             for key, label in (("findings_open", "未解決の FINDING"),
                                ("human_decision_required", "人間判断が必要な事項"))]

    steps = [
        (f'<a href="#sec-checks">重点的に確認する箇所</a>（4章）',
         f'<strong>まずここを見ます。</strong>要確認 {counts["warn"]} 件、人間判断 {counts["ask"]} 件。'
         "各項目から該当箇所へ移動できます。"),
        (f'<a href="#sec-code">ソースコード・コード差分</a>（6章）',
         review_target_text(d) + (f"<br>{code}" if code else "")),
        (f'<a href="#sec-trace">要求とテストの対応</a>（5章）',
         f'要求ID {len(trace["reqs"])} 件、テスト観点 {len(trace["viewpoints"])} 件、'
         f'テスト関数 {len(trace["functions"])} 件の対応を、行リンクつきで確認できます。'),
        (f'<a href="#sec-tests">テスト結果</a>（7章）', measured_summary(d)),
        (f'<a href="#sec-open">未解決事項・残存リスク</a>（8章）',
         "Gate記録の記録値: " + "、".join(opens) + "。保証していない範囲と残課題もここにあります。"),
    ]
    items = "".join(f"<li><span class=\"step\">{head}</span><span class=\"sub\">{text}</span></li>"
                    for head, text in steps)

    return (
        '<section id="start" class="start"><h2>レビュー開始</h2>'
        + table(["項目", "現在の状態"], rows)
        + "<h3>レビューの進め方</h3>"
        '<p class="note">最初に 1 の重点確認を見て、必要に応じて 2 以降のソースコード・テストを確認します。</p>'
        f'<ol class="steps">{items}</ol>'
        '<p class="note">このエリアは、資料内の情報を整理して並べたものです。<strong>新しい合否判定ではありません。</strong>'
        "受け入れるかどうかは、人間が判断します。</p></section>"
    )


def render_body(d: dict) -> str:
    """生成日時を含まない本文。同じ入力からは、必ず同じ文字列になる。"""
    ctx = d["ctx"]
    feature = f"{ctx['app']}/{ctx['feature']}"
    options = " ".join(filter(None, [
        "--run-tests" if d["args"].run_tests else "",
        f"--base {d['args'].base}" if d["args"].base else "",
        f"--record {d['args'].record}" if d["args"].record else "",
    ])) or "なし"

    head = (
        f"<h1>CP3 人間レビュー用資料：{esc(feature)}</h1>"
        '<div class="banner"><strong>この HTML は閲覧用の派生資料です。正本ではありません。</strong>'
        "正本は仕様書・設計書・コード・テスト・Gate記録です。受け入れ判断は、この HTML ではなく "
        f"Gate記録（<code>{esc(d['target']['rel'])}</code>）の「{esc(d['approval_heading'])}」に記入してください。</div>"
        + start_area(d) +
        f'<p class="meta">参照元の状態: ブランチ <code>{esc(d["branch"]) or "不明"}</code> ／ HEAD '
        f'<code>{esc(d["head"][:12]) or "不明"}</code> ／ 対象ファイルの未コミット変更 '
        f'{sum(1 for p, _, s in d["sources"] if s)} 件 ／ 生成オプション: <code>{esc(options)}</code></p>'
        '<p class="meta">表示の区別: '
        f'{badge("fact")} このツールがファイルと git から取得・再計算した事実 ／ '
        f'{badge("measured")} 生成時に実行したテストの結果 ／ '
        f'{badge("record")} Gate記録などに書かれている値（Reviewer AI が記録） ／ '
        f'{badge("ai")} Gate記録・レビュー結果の本文の引用 ／ '
        f'{badge("human")} 人間が記入した欄</p>'
    )

    sections = [section_overview, section_changes, section_reason, section_checks, section_trace,
                section_code, section_tests, section_open, section_sources]
    return head + "".join(build(d) for build in sections)


def render_page(d: dict, body: str, generated_at: str, content_id: str) -> str:
    feature = f"{d['ctx']['app']}/{d['ctx']['feature']}"
    nav = "".join(f'<a href="#{key}">{esc(label)}</a>' for key, label in NAV)
    return (
        '<!DOCTYPE html>\n<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<meta name="cp3-review-content-id" content="{content_id}">\n'
        f'<meta name="cp3-review-generated-at" content="{esc(generated_at)}">\n'
        f"<title>CP3 レビュー用資料 {esc(feature)}</title>\n<style>{CSS}</style>\n</head>\n<body>\n"
        f"<nav>{nav}</nav>\n<main>\n"
        f'<p class="meta">生成日時: {esc(generated_at)}（この内容を最初に生成した時刻。内容が変わらない再生成では'
        f"更新しません） ／ 内容ID: <code>{content_id[:12]}</code> ／ 生成ツール: <code>tools/cp3_review_html.py</code></p>\n"
        f"{body}\n</main>\n<script>{SCRIPT}</script>\n</body>\n</html>\n"
    )


# ---------------------------------------------------------------- 出力先


def resolve_output(root: Path, config: dict[str, str], ctx: dict[str, str],
                   output: str) -> tuple[Path, str]:
    """出力先を決める。Gate や変更範囲ガードの対象になる場所へは出力しない。

    戻り値の2つ目は出力先の種類。default（既定）/ inside（リポジトリ内）/ outside（リポジトリ外）。
    """
    if not output:
        return root / DEFAULT_OUTPUT_DIR / ctx["app"] / ctx["feature"] / OUTPUT_NAME, "default"

    path = Path(output)
    path = path if path.is_absolute() else Path.cwd() / path
    path = path.resolve()

    try:
        relative = path.relative_to(root.resolve()).as_posix()
    except ValueError:
        return path, "outside"  # Gate には影響しない

    scopes = [f"{ctx['feature_dir']}/gates/"]
    for key, value in config.items():
        if key.startswith("stage_") and key.endswith(("_worker", "_reviewer", "_artifacts")):
            scopes += fr.expand(value, ctx)

    if fr.is_allowed(relative, scopes):
        raise SystemExit(
            f"出力先 {relative} は、Worker / Reviewer の変更範囲または Gate の成果物に含まれます。\n"
            "Gate の判定や変更範囲ガードへ影響するため、別の場所を指定してください。"
        )

    return path, "inside"


def output_state(path: Path, content_id: str, render) -> str:
    """既存の HTML が、いま生成される内容と一致するか。

    missing   まだ無い（または読めない）
    stale     内容ID が違う。参照元が変わっている
    modified  内容ID は同じだが、本文が生成時の内容と一致しない（生成後に書き換えられた）
    current   生成日時を除いて完全に一致する

    内容ID だけを信用しない。既存の HTML に記録された生成日時を使ってページ全体を
    作り直し、ファイルの内容と一致するかを確認する。``render`` は生成日時を受け取り、
    ページ全体を返す関数。
    """
    try:
        existing = path.read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n")
    except OSError:
        return "missing"

    found = CONTENT_ID_RE.search(existing)

    if not found or found.group(1) != content_id:
        return "stale"

    stamp = GENERATED_AT_RE.search(existing)

    if stamp and existing == render(html.unescape(stamp.group(1))):
        return "current"

    return "modified"


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description="CP3 の人間レビュー用 HTML を、既存の成果物と Gate記録から生成する。"
        "既存のファイルは変更しない。"
    )
    parser.add_argument("--feature", required=True, help="<command_or_app_name>/<feature_name>")
    parser.add_argument("--record", default="", help="対象にする CP3 Gate記録のファイル名（既定: 最新の CP3 記録）")
    parser.add_argument("--base", default="", help="比較基準にするコミット（既定: 直前の CP3 PASS 記録から特定する）")
    parser.add_argument(
        "--output", default="",
        help=f"出力先の HTML（既定: {DEFAULT_OUTPUT_DIR}/<app>/<feature>/{OUTPUT_NAME}。git の無視対象にする）",
    )
    parser.add_argument("--run-tests", action="store_true",
                        help="対象 feature のテストを実行し、実測結果を埋め込む")
    parser.add_argument("--check", action="store_true",
                        help="書き込まず、既存の HTML が現在の状態と一致するかだけを確認する（不一致なら終了コード 1）")
    parser.add_argument("--req-pattern", default=DEFAULT_REQ_PATTERN, help="要求ID の正規表現")
    parser.add_argument("--viewpoint-pattern", default=DEFAULT_VIEWPOINT_PATTERN, help="テスト観点ID の正規表現")
    args = parser.parse_args()

    root = fr.repo_root()
    config = fr.read_config(root)
    ctx = fr.build_context(root, args.feature)

    # runner のロックが残っている間（保護対象の復元待ちなど）は、記録を信頼できないため生成しない
    lock_status, _ = fr.read_lock(root)

    if lock_status != "none":
        for line in fr.describe_lock(root):
            print(line, file=sys.stderr)
        raise SystemExit(
            f"runner のロック（{fr.LOCK_DIR}/）が残っているため、レビュー用 HTML を生成しません。\n"
            "保護対象を元の状態へ戻し、runner を再実行してロックを解除してから実行してください。"
        )

    out_path, out_kind = resolve_output(root, config, ctx, args.output)

    data = collect(root, config, ctx, args)
    data["root"] = root
    data["out_dir"] = out_path.parent
    data["embedded"] = [
        path for path in data["doc_files"] + data["impl_files"] + data["test_files"] + [data["target"]["rel"]]
        if path in data["texts"]
    ]

    body = render_body(data)
    # 内容ID は、生成日時と内容ID 自身を空にしたページ全体のハッシュ
    content_id = hashlib.sha256(render_page(data, body, "", "").encode("utf-8")).hexdigest()
    state = output_state(out_path, content_id,
                         lambda stamp: render_page(data, body, stamp, content_id))
    counts = check_counts(data)

    print(f"対象 Gate記録: {data['target']['rel']}")
    print(f"比較基準: {data['base']['kind']} {data['base']['commit'][:12]}".rstrip())
    print(f"要確認の項目: {counts['warn']} 件（人間判断: {counts['ask']} 件）")

    if args.check:
        message = {
            "current": "最新です",
            "stale": "古くなっています（参照元の内容が変わっています）",
            "modified": "内容ID は一致しますが、本文が生成時の内容と一致しません（生成後に書き換えられています）",
            "missing": "まだ生成されていません",
        }[state]
        print(f"{message}: {out_path}")
        raise SystemExit(0 if state == "current" else 1)

    if state == "current":
        print(f"変更なし（書き込みを省略）: {out_path}")
        return

    out_path.parent.mkdir(parents=True, exist_ok=True)

    if out_kind == "default":
        # 既定の出力先は git から見えないようにする。runner の変更範囲ガードと
        # 成果物ハッシュは、git が見ているファイルだけを対象にするため影響しなくなる。
        ignore = root / DEFAULT_OUTPUT_DIR / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")
    elif out_kind == "inside" and git(root, "check-ignore", "-q", str(out_path)).returncode != 0:
        print("注意: この出力先は git の無視対象ではありません。"
              "runner の実行中に再生成すると、変更範囲ガードが変更として検出します。", file=sys.stderr)

    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    out_path.write_text(render_page(data, body, generated_at, content_id),
                        encoding="utf-8", newline="\n")
    print(("生成後に書き換えられていたため、生成し直しました: " if state == "modified" else "生成しました: ")
          + str(out_path))


if __name__ == "__main__":
    main()
