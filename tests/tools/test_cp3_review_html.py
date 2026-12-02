"""tools/cp3_review_html.py の単体テスト。

一時 git リポジトリに最小の feature を作り、HTML を実際に生成して確認する。
AI CLI は起動しない。
"""
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))

import cp3_review_html as tool  # noqa: E402
import feature_runner as fr  # noqa: E402

FEATURE = "demo_app/demo"
FEATURE_DIR = "docs/demo_app/features/demo"
IMPL = "src/demo_app/features/demo.py"
TEST = "tests/demo_app/features/test_demo.py"
PATTERNS = [IMPL, TEST]
OUTPUT = "review_html/demo_app/demo/cp3_review.html"

CONFIG_DOC = """# 設定

```feature_loop
stages               = CP1, G1, G2, CP3
human_gates          = CP1, CP3
spec_stage           = CP1
spec_artifact        = {feature_dir}/20_spec.md
approval_heading_cp1 = 仕様承認（CP1 のみ）
approval_heading_cp3 = 受け入れ判断（CP3 のみ）
human_note_heading   = 気になる点（任意）
stage_cp3_worker     = src/{app}/features/, tests/{app}/
stage_cp3_reviewer   = {feature_dir}/gates/, {feature_dir}/25_review_result.md
stage_cp3_artifacts  = src/{app}/features/{feature}.py, tests/{app}/features/test_{feature}.py
```
"""

SPEC = """# 機能仕様

## 必須要件

- REQ-001: `greet(name)` は挨拶文を返す。
- REQ-002: 空文字列のときは既定の挨拶文を返す。
- REQ-003: 外部ライブラリを使用しない。
"""

TEST_PLAN = """# テスト設計

| 観点ID | 区分 | 観点 | 対応REQ |
|---|---|---|---|
| TV-001 | 正常系 | 名前つきの挨拶文が返る | REQ-001 |
| TV-002 | 境界値 | 空文字列で既定の挨拶文が返る | REQ-002 |

## 補足

- REQ-003 は実装制約のため、専用の観点を設けない
"""

IMPL_V1 = 'def greet(name):\n    return "Hi, " + name\n'
IMPL_V2 = 'def greet(name):\n    if not name:\n        return "Hello"\n    return "Hello, " + name\n'

TEST_CODE = '''import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))

from demo_app.features.demo import greet


def test_greet_with_name():
    """TV-001: 名前つきの挨拶文が返る"""
    assert greet("A").endswith("A")


def test_greet_empty():
    """TV-002: 空文字列で既定の挨拶文が返る"""
    assert greet("") != ""


def test_without_id():
    assert True
'''

GATE_BODY = """
# Gate記録

## 判定サマリ

問題は <b>ありません</b>。

## 人間確認欄

### 受け入れ判断（CP3 のみ）

- [ ] feature 要約を読み、内容を理解した
- [ ] この feature を完成成果物として受け入れる

### 気になる点（任意）

```text

```

## feature 要約（CP3 のみ）

- 残課題: なし
"""


def git(root: Path, *args: str) -> str:
    out = subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)
    return out.stdout.strip()


def write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def write_gate(root: Path, name: str, body: str = GATE_BODY, **fields) -> None:
    front = "\n".join(f"{key}: {value}" for key, value in fields.items())
    write(root, f"{FEATURE_DIR}/gates/{name}", f"---\n{front}\n---\n{body}")


def commit(root: Path, message: str) -> str:
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    """CP3 を2回通過した feature を持つ一時リポジトリ。

    1回目の CP3 PASS（0004）のあと実装を変更し、2回目の CP3 PASS（0007）を記録した状態。
    """
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "user.name", "t")
    git(tmp_path, "config", "core.autocrlf", "false")

    write(tmp_path, fr.CONFIG_DOC, CONFIG_DOC)
    write(tmp_path, f"{FEATURE_DIR}/20_spec.md", SPEC)
    write(tmp_path, f"{FEATURE_DIR}/23_test_plan.md", TEST_PLAN)
    write(tmp_path, IMPL, IMPL_V1)
    write(tmp_path, TEST, TEST_CODE)
    write_gate(tmp_path, "0004_20260101T000000_cp3.md", gate="CP3", verdict="PASS",
               next_step="GO", artifacts_hash=fr.hash_paths(tmp_path, PATTERNS))
    first = commit(tmp_path, "first pass")

    write(tmp_path, IMPL, IMPL_V2)
    write_gate(tmp_path, "0007_20260102T000000_cp3.md", gate="CP3", verdict="PASS",
               next_step="GO", req_total="3", viewpoint_total="2",
               artifacts_hash=fr.hash_paths(tmp_path, PATTERNS))
    commit(tmp_path, "second pass")

    return SimpleNamespace(root=tmp_path, first=first)


def run(repo, monkeypatch, *argv: str) -> int:
    """リポジトリ直下でツールを実行し、終了コードを返す。"""
    monkeypatch.chdir(repo.root)
    monkeypatch.setattr(sys, "argv", ["cp3_review_html.py", "--feature", FEATURE, *argv])

    try:
        tool.main()
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else 1

    return 0


def read_output(repo) -> str:
    return (repo.root / OUTPUT).read_text(encoding="utf-8")


# ---------------------------------------------------------------- Markdown の簡易表示


def test_md_to_html_escapes_markup():
    rendered = tool.md_to_html("本文 <script>alert(1)</script>\n\n| a | <img src=x> |\n|---|---|\n| `<b>` | 1 |")

    assert "<script>" not in rendered
    assert "<img" not in rendered
    assert "&lt;script&gt;" in rendered
    assert "<code>&lt;b&gt;</code>" in rendered


def test_md_to_html_renders_table_list_and_checkbox():
    rendered = tool.md_to_html("| 項目 | 値 |\n|---|---|\n| verdict | PASS |\n\n- [x] 済み\n- [ ] 未")

    assert "<th>項目</th>" in rendered
    assert "<td>PASS</td>" in rendered
    assert "☑" in rendered and "☐" in rendered


def test_split_sections_ignores_headings_inside_code_fence():
    text = "---\ngate: CP3\n---\n# 題\n\n## A\n\n```text\n## コード内\n```\n\n## B\n\n本文\n"

    assert [title for title, _ in tool.split_sections(text)] == ["A", "B"]


# ---------------------------------------------------------------- ID の機械抽出


def test_viewpoint_rows_reads_only_table_rows():
    rows = tool.viewpoint_rows(TEST_PLAN, tool.DEFAULT_VIEWPOINT_PATTERN, tool.DEFAULT_REQ_PATTERN)

    assert list(rows) == ["TV-001", "TV-002"]
    assert rows["TV-002"]["reqs"] == ["REQ-002"]


def test_test_functions_collects_ids_per_function():
    found = tool.test_functions(TEST, TEST_CODE, tool.DEFAULT_VIEWPOINT_PATTERN, tool.DEFAULT_REQ_PATTERN)

    assert [item["name"] for item in found] == ["test_greet_with_name", "test_greet_empty", "test_without_id"]
    assert found[0]["viewpoints"] == ["TV-001"]
    assert found[2]["viewpoints"] == [] and found[2]["reqs"] == []


def test_test_functions_returns_none_for_unparsable_source():
    assert tool.test_functions(TEST, "def broken(:\n", "TV-\\d+", "REQ-\\d+") is None


# ---------------------------------------------------------------- 比較基準


def test_find_base_identifies_commit_matching_previous_pass(repo):
    records = tool.load_records(repo.root, FEATURE_DIR)
    base = tool.find_base(repo.root, PATTERNS, records, records[-1], "")

    assert base["kind"] == "verified"
    assert base["commit"] == repo.first
    assert base["prev"]["name"] == "0004_20260101T000000_cp3.md"


def test_find_base_is_initial_without_previous_pass(repo):
    records = tool.load_records(repo.root, FEATURE_DIR)
    base = tool.find_base(repo.root, PATTERNS, records, records[0], "")

    assert base["kind"] == "initial"
    assert base["commit"] == ""


def test_find_base_does_not_guess_without_artifacts_hash(repo):
    """直前の PASS 記録に artifacts_hash がなければ、変更前の状態を決めない。"""
    write_gate(repo.root, "0004_20260101T000000_cp3.md", gate="CP3", verdict="PASS")
    records = tool.load_records(repo.root, FEATURE_DIR)
    base = tool.find_base(repo.root, PATTERNS, records, records[-1], "")

    assert base["kind"] == "unknown"
    assert base["commit"] == ""


def test_find_base_does_not_guess_when_no_commit_matches(repo):
    write_gate(repo.root, "0004_20260101T000000_cp3.md", gate="CP3", verdict="PASS",
               artifacts_hash="0" * 64)
    records = tool.load_records(repo.root, FEATURE_DIR)

    assert tool.find_base(repo.root, PATTERNS, records, records[-1], "")["kind"] == "unknown"


def test_find_base_matches_crlf_checkout_of_lf_commit(repo):
    """作業ツリーが CRLF の環境で記録された artifacts_hash でも、コミットを特定できること。"""
    for name in PATTERNS:
        path = repo.root / name
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    crlf_hash = fr.hash_paths(repo.root, PATTERNS)
    git(repo.root, "checkout", "-q", "--", ".")

    write_gate(repo.root, "0008_20260103T000000_cp3.md", gate="CP3", verdict="PASS",
               artifacts_hash=crlf_hash)
    write_gate(repo.root, "0009_20260104T000000_cp3.md", gate="CP3", verdict="PASS")
    records = tool.load_records(repo.root, FEATURE_DIR)
    base = tool.find_base(repo.root, PATTERNS, records, records[-1], "")

    assert base["kind"] == "verified"
    assert base["eol"] is True


def test_worktree_state_distinguishes_eol_only_from_real_change(repo):
    recorded = fr.hash_paths(repo.root, PATTERNS)
    assert tool.worktree_state(repo.root, PATTERNS, recorded) == "match"

    impl = repo.root / IMPL
    impl.write_bytes(impl.read_bytes().replace(b"\n", b"\r\n"))
    assert tool.worktree_state(repo.root, PATTERNS, recorded) == "eol_only"

    impl.write_bytes(b"def greet(name):\n    return name\n")
    assert tool.worktree_state(repo.root, PATTERNS, recorded) == "changed"
    assert tool.worktree_state(repo.root, PATTERNS, "") == "unknown"


def test_diff_file_reports_added_and_removed_lines():
    diff = tool.diff_file(IMPL_V1, IMPL_V2)

    assert diff["status"] == "modified"
    assert (diff["added"], diff["removed"]) == (3, 1)
    assert tool.diff_file("a\r\nb\r\n", "a\nb\n")["status"] == "same"
    assert tool.diff_file(None, "a\n")["status"] == "added"


# ---------------------------------------------------------------- 生成


def test_generate_writes_html_with_diff_and_trace(repo, monkeypatch):
    assert run(repo, monkeypatch) == 0
    page = read_output(repo)

    assert "CP3 人間レビュー用資料：demo_app/demo" in page
    assert "0007_20260102T000000_cp3.md" in page
    # 変更前（V1）と変更後（V2）の行が差分として出ていること
    assert "return &quot;Hi, &quot; + name" in page
    assert "return &quot;Hello, &quot; + name" in page
    # 表で観点と対応づいていない要求を、問題なしと扱わないこと
    assert "REQ-003 は、テスト計画の観点表では観点IDと対応づいていません" in page
    # テストを実行していない場合に、結果を作らないこと
    assert "この資料の生成時にはテストを実行していません" in page
    assert 'class="out passed"' not in page


def test_generate_escapes_embedded_source_and_gate_text(repo, monkeypatch):
    write(repo.root, IMPL, IMPL_V2 + '# </pre><script>alert("x")</script>\n')

    assert run(repo, monkeypatch) == 0
    page = read_output(repo)

    assert '<script>alert("x")</script>' not in page
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in page
    assert "<b>ありません</b>" not in page  # Gate記録の本文もエスケープする
    assert page.count("<script>") == 1  # ツール自身の小さなスクリプトだけ


def test_generate_does_not_change_repository(repo, monkeypatch):
    """HTML 生成で、Gate記録・成果物・git の状態が変わらないこと。"""
    before = fr.snapshot(repo.root)
    status = git(repo.root, "status", "--porcelain")
    artifacts = fr.hash_paths(repo.root, PATTERNS)

    assert run(repo, monkeypatch, "--run-tests") == 0

    assert fr.snapshot(repo.root) == before
    assert git(repo.root, "status", "--porcelain") == status
    assert fr.hash_paths(repo.root, PATTERNS) == artifacts
    assert (repo.root / OUTPUT).exists()


def test_generate_is_stable_when_nothing_changed(repo, monkeypatch, capsys):
    assert run(repo, monkeypatch) == 0
    output = repo.root / OUTPUT
    first = output.read_bytes()
    os.utime(output, (1_000_000_000, 1_000_000_000))  # 書き直されたかを更新時刻で見分ける

    assert run(repo, monkeypatch) == 0

    assert output.read_bytes() == first  # 生成日時を含めて同じ
    assert output.stat().st_mtime == 1_000_000_000  # 内容が同じなら書き直さない
    assert "変更なし" in capsys.readouterr().out


def test_check_detects_stale_html(repo, monkeypatch):
    assert run(repo, monkeypatch, "--check") == 1  # まだ生成していない
    assert not (repo.root / OUTPUT).exists()

    assert run(repo, monkeypatch) == 0
    assert run(repo, monkeypatch, "--check") == 0

    write(repo.root, IMPL, IMPL_V2 + "# 変更\n")
    assert run(repo, monkeypatch, "--check") == 1


def test_generate_shows_no_diff_when_base_is_unknown(repo, monkeypatch):
    """変更前の状態を特定できない場合、変更前の内容を表示しないこと。"""
    write_gate(repo.root, "0004_20260101T000000_cp3.md", gate="CP3", verdict="PASS")

    assert run(repo, monkeypatch) == 0
    page = read_output(repo)

    assert "変更前の状態を特定できないため、差分は表示しません" in page
    assert "return &quot;Hi, &quot; + name" not in page


def test_generate_warns_when_artifacts_changed_after_gate(repo, monkeypatch):
    write(repo.root, IMPL, IMPL_V2 + "# TODO: あとで直す\n")

    assert run(repo, monkeypatch) == 0
    page = read_output(repo)

    assert "判定後に変更あり" in page
    assert "TODO / FIXME などの記載が 1 箇所あります" in page


def test_generate_embeds_measured_test_results(repo, monkeypatch):
    assert run(repo, monkeypatch, "--run-tests") == 0
    page = read_output(repo)

    assert "実測でテスト 3 件がすべて成功しました" in page
    assert "test_demo::test_greet_with_name" in page


def test_generate_reports_failing_tests(repo, monkeypatch):
    write(repo.root, IMPL, 'def greet(name):\n    return ""\n')

    assert run(repo, monkeypatch, "--run-tests") == 0
    assert "実測でテストが 2 件失敗しました" in read_output(repo)


def test_approval_state_is_read_but_not_written(repo, monkeypatch):
    record = repo.root / FEATURE_DIR / "gates" / "0007_20260102T000000_cp3.md"
    record.write_text(record.read_text(encoding="utf-8").replace("- [ ]", "- [x]"),
                      encoding="utf-8", newline="\n")
    content = record.read_bytes()

    assert run(repo, monkeypatch) == 0

    assert "2 / 2 項目がチェック済み" in read_output(repo)
    assert record.read_bytes() == content


def test_output_inside_gate_scope_is_rejected(repo, monkeypatch):
    for target in (f"{FEATURE_DIR}/gates/review.html", "src/demo_app/features/review.html"):
        assert run(repo, monkeypatch, "--output", target) == 1
        assert not (repo.root / target).exists()


def test_feature_without_cp3_record_is_rejected(repo, monkeypatch):
    for record in (repo.root / FEATURE_DIR / "gates").glob("*.md"):
        record.unlink()

    assert run(repo, monkeypatch) == 1
    assert not (repo.root / OUTPUT).exists()


@pytest.mark.parametrize("check", [False, True])
def test_generation_is_refused_while_runner_lock_remains(repo, monkeypatch, check):
    """runner のロックが残っている間（保護対象の復元待ちなど）は、生成も確認もしないこと。"""
    lock = repo.root / ".feature_runner.lock"
    lock.mkdir()
    (lock / "lock.json").write_text("{}", encoding="utf-8")

    assert run(repo, monkeypatch, *(["--check"] if check else [])) == 1
    assert not (repo.root / OUTPUT).exists()


# ---------------------------------------------------------------- pytest の異常終了


def test_run_problem_requires_zero_exit_code_and_at_least_one_case():
    passed = [{"classname": "m", "name": "test_a", "outcome": "passed", "detail": ""}]

    def result(returncode, cases=(), error=""):
        return {"returncode": returncode, "cases": list(cases), "error": error}

    assert tool.run_problem(result(0, passed)) == ""
    assert "5" in tool.run_problem(result(5))  # テストが1件も収集されなかった
    assert tool.run_problem(result(0)) != ""  # 終了コード 0 でも 0件は成功にしない
    assert "3" in tool.run_problem(result(3, passed))  # ケースが全件 passed でも異常終了は成功にしない
    assert tool.run_problem(result(None, error="実行できません")) == "実行できません"


def fake_pytest(monkeypatch, returncode: int, junit: str | None) -> list[list[str]]:
    """pytest の起動だけを差し替える。git の呼び出しは本物を使う。

    junit が None なら結果ファイルを作らない。起動時の argv を返す。
    """
    real_run = subprocess.run
    calls: list[list[str]] = []

    def fake(argv, **kwargs):
        if argv[0] == "git":
            return real_run(argv, **kwargs)

        calls.append(list(argv))
        if junit is not None:
            target = next(arg for arg in argv if arg.startswith("--junitxml=")).split("=", 1)[1]
            Path(target).write_text(junit, encoding="utf-8")
        return subprocess.CompletedProcess(argv, returncode, b"", b"")

    monkeypatch.setattr(tool.subprocess, "run", fake)
    return calls


PASSED_XML = ('<testsuites><testsuite><testcase classname="tests.demo_app.features.test_demo" '
              'name="test_greet_with_name"/></testsuite></testsuites>')


def test_no_collected_tests_is_not_reported_as_success(repo, monkeypatch):
    """テスト0件（pytest 終了コード 5）を「0件すべて成功」と表示しないこと。"""
    write(repo.root, TEST, "def helper():\n    return 1\n")

    assert run(repo, monkeypatch, "--run-tests") == 0
    page = read_output(repo)

    assert "すべて成功しました" not in page
    assert "この実測結果は、成功として扱えません" in page
    assert "テストの実測結果を成功として扱えません: pytest の終了コードが 0 ではありません（5: " in page


def test_nonzero_exit_code_is_not_reported_as_success(repo, monkeypatch):
    """ケースが全件 passed でも、pytest が異常終了していれば成功にしないこと。"""
    fake_pytest(monkeypatch, 3, PASSED_XML)

    assert run(repo, monkeypatch, "--run-tests") == 0
    page = read_output(repo)

    assert "すべて成功しました" not in page
    assert "テストの実測結果を成功として扱えません: pytest の終了コードが 0 ではありません（3: " in page


def test_zero_cases_with_zero_exit_code_is_not_reported_as_success(repo, monkeypatch):
    fake_pytest(monkeypatch, 0, "<testsuites><testsuite/></testsuites>")

    assert run(repo, monkeypatch, "--run-tests") == 0
    page = read_output(repo)

    assert "すべて成功しました" not in page
    assert "テストの実測結果を成功として扱えません: テストケースが1件も記録されていません" in page


@pytest.mark.parametrize("junit", ["<testsuites><testsuite>", "", "これは XML ではありません"])
def test_broken_junit_xml_is_not_reported_as_success(repo, monkeypatch, junit):
    fake_pytest(monkeypatch, 0, junit)

    assert run(repo, monkeypatch, "--run-tests") == 0
    page = read_output(repo)

    assert "すべて成功しました" not in page
    assert "JUnit XML）を解析できませんでした" in page
    assert 'class="out passed"' not in page


def test_missing_junit_xml_is_not_reported_as_success(repo, monkeypatch):
    fake_pytest(monkeypatch, 0, None)

    assert run(repo, monkeypatch, "--run-tests") == 0
    page = read_output(repo)

    assert "すべて成功しました" not in page
    assert "pytest が結果ファイルを出力しませんでした" in page


def test_failed_run_is_reported_once_as_failure(repo, monkeypatch):
    """通常の失敗（終了コード 1）は「失敗」として出し、成功表示をしないこと。"""
    write(repo.root, IMPL, 'def greet(name):\n    return ""\n')

    assert run(repo, monkeypatch, "--run-tests") == 0
    page = read_output(repo)

    assert "実測でテストが 2 件失敗しました" in page
    assert "すべて成功しました" not in page
    assert "テストの実測結果を成功として扱えません" not in page  # 失敗の表示と重複させない


# ---------------------------------------------------------------- pytest の一時ディレクトリ


def test_run_tests_puts_basetemp_next_to_junit_xml(repo, monkeypatch):
    calls = fake_pytest(monkeypatch, 0, PASSED_XML)

    assert run(repo, monkeypatch, "--run-tests") == 0

    options = dict(arg.split("=", 1) for arg in calls[0] if arg.startswith("--") and "=" in arg)
    assert Path(options["--basetemp"]).parent == Path(options["--junitxml"]).parent
    assert not Path(options["--basetemp"]).parent.exists()  # 実行後に片付けている


TMP_PATH_TEST = '''

def test_uses_tmp_path(tmp_path):
    """TV-001: 一時ファイルを使う"""
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "x"
'''


def test_run_tests_works_for_tests_using_tmp_path(repo, monkeypatch):
    """tmp_path を使うテストが、既定の一時ディレクトリの権限に左右されず動くこと。"""
    write(repo.root, TEST, TEST_CODE + TMP_PATH_TEST)

    assert run(repo, monkeypatch, "--run-tests") == 0
    page = read_output(repo)

    assert "実測でテスト 4 件がすべて成功しました" in page
    assert "PermissionError" not in page


# ---------------------------------------------------------------- --record


def test_record_must_be_a_cp3_record(repo, monkeypatch):
    write_gate(repo.root, "0005_20260101T120000_g1.md", gate="G1", verdict="PASS")

    assert run(repo, monkeypatch, "--record", "0005_20260101T120000_g1.md") == 1
    assert not (repo.root / OUTPUT).exists()


def test_pick_target_ignores_non_cp3_record_even_when_named(repo):
    write_gate(repo.root, "0005_20260101T120000_g1.md", gate="G1", verdict="PASS")
    records = tool.load_records(repo.root, FEATURE_DIR)

    assert tool.pick_target(records, "0005_20260101T120000_g1.md") is None
    assert tool.pick_target(records, "0004_20260101T000000_cp3.md")["name"] == "0004_20260101T000000_cp3.md"
    assert tool.pick_target(records, "")["name"] == "0007_20260102T000000_cp3.md"


def test_record_selects_an_older_cp3_record(repo, monkeypatch):
    assert run(repo, monkeypatch, "--record", "0004_20260101T000000_cp3.md") == 0
    page = read_output(repo)

    assert "これより前に CP3 PASS 記録がありません" in page
    assert "この記録より後に Gate記録があります" in page


# ---------------------------------------------------------------- --check の信頼性


def test_check_detects_body_rewritten_with_content_id_kept(repo, monkeypatch, capsys):
    """内容ID を残したまま本文を書き換えた HTML を、一致扱いにしないこと。"""
    assert run(repo, monkeypatch) == 0
    output = repo.root / OUTPUT
    original = output.read_text(encoding="utf-8")
    tampered = original.replace("verdict: PASS", "verdict: BLOCKED", 1)
    assert tampered != original
    output.write_text(tampered, encoding="utf-8", newline="\n")
    capsys.readouterr()

    assert run(repo, monkeypatch, "--check") == 1
    assert "生成後に書き換えられています" in capsys.readouterr().out
    assert output.read_text(encoding="utf-8") == tampered  # --check は書き込まない

    assert run(repo, monkeypatch) == 0  # 生成し直すと元の内容に戻る
    assert "verdict: BLOCKED" not in output.read_text(encoding="utf-8")
    assert run(repo, monkeypatch, "--check") == 0


@pytest.mark.parametrize("old,new", [
    ("</main>", "<p>追記</p></main>"),  # 本文の末尾への追記
    ('name="cp3-review-generated-at" content="', 'name="cp3-review-generated-at" content="1999-'),  # 生成日時の改ざん
])
def test_check_detects_any_edit_outside_content_id(repo, monkeypatch, old, new):
    assert run(repo, monkeypatch) == 0
    output = repo.root / OUTPUT
    page = output.read_text(encoding="utf-8")
    assert old in page
    output.write_text(page.replace(old, new, 1), encoding="utf-8", newline="\n")

    assert run(repo, monkeypatch, "--check") == 1


def test_check_ignores_newline_conversion_of_html(repo, monkeypatch):
    """HTML の改行が CRLF に変換されただけなら、書き換えとは扱わないこと。"""
    assert run(repo, monkeypatch) == 0
    output = repo.root / OUTPUT
    output.write_bytes(output.read_bytes().replace(b"\n", b"\r\n"))

    assert run(repo, monkeypatch, "--check") == 0


# ---------------------------------------------------------------- レビュー開始エリアと導線


def start_area_of(page: str) -> str:
    start = page.index('<section id="start"')
    return page[start: page.index("</section>", start)]


def test_start_area_comes_first_and_links_to_review_steps_in_order(repo, monkeypatch):
    assert run(repo, monkeypatch) == 0
    page = read_output(repo)
    area = start_area_of(page)

    assert page.index('<section id="start"') < page.index('<section id="sec-overview"')
    targets = ["#sec-checks", "#sec-code", "#sec-trace", "#sec-tests", "#sec-open"]
    positions = [area.index(f'href="{target}"') for target in targets]
    assert positions == sorted(positions)  # 重点確認 → コード → 要求とテスト → テスト結果 → 未解決
    assert "まずここを見ます" in area[positions[0]: positions[1]]


def test_start_area_shows_existing_state_without_new_verdict(repo, monkeypatch):
    assert run(repo, monkeypatch) == 0
    area = start_area_of(read_output(repo))

    assert "demo_app/demo" in area
    assert "verdict: PASS" in area and "Reviewer AI が Gate記録" in area  # 記録値であることを示す
    assert "未承認</strong>（0 / 2 項目がチェック済み）" in area
    assert "要確認" in area and "人間判断" in area
    assert "未実行" in area  # テストを実行していないことを明示する
    assert "<strong>あり</strong>" in area  # 比較基準
    assert "新しい合否判定ではありません" in area


def test_start_area_reports_measured_tests_and_approval(repo, monkeypatch):
    record = repo.root / FEATURE_DIR / "gates" / "0007_20260102T000000_cp3.md"
    record.write_text(record.read_text(encoding="utf-8").replace("- [ ]", "- [x]"),
                      encoding="utf-8", newline="\n")

    assert run(repo, monkeypatch, "--run-tests") == 0
    area = start_area_of(read_output(repo))

    assert "チェック済み</strong>（2 / 2 項目）" in area
    assert "3 件すべて成功" in area


def test_start_area_does_not_report_abnormal_test_run_as_success(repo, monkeypatch):
    fake_pytest(monkeypatch, 5, "<testsuites><testsuite/></testsuites>")

    assert run(repo, monkeypatch, "--run-tests") == 0
    area = start_area_of(read_output(repo))

    assert "すべて成功" not in area
    assert "成功として扱えません" in area


def test_code_review_links_point_to_diff_and_full_source_when_base_exists(repo, monkeypatch):
    assert run(repo, monkeypatch) == 0
    page = read_output(repo)
    area = start_area_of(page)
    diff_id, full_id = f"{tool.anchor(IMPL)}-diff", tool.anchor(IMPL)

    assert "<strong>変更箇所</strong>がレビュー対象です" in area
    assert f'href="#{diff_id}">差分（+3 / -1）</a>' in area
    assert f'href="#{full_id}">全文</a>' in area
    assert f'<details class="file" id="{diff_id}" open>' in page
    assert f'<details class="file" id="{full_id}">' in page  # 比較基準があれば、全文は畳んでおく
    # 差分の行番号から、全文の該当行へ移動できること
    assert f'<a href="#{tool.anchor(IMPL, 2)}">2</a>' in page
    assert page.count(f'id="{tool.anchor(IMPL, 2)}"') == 1


def test_full_source_is_review_target_when_base_is_missing(repo, monkeypatch):
    """比較基準がなければ、実装・テストの全文をレビュー対象として開いて見せること。"""
    assert run(repo, monkeypatch, "--record", "0004_20260101T000000_cp3.md") == 0
    page = read_output(repo)
    area = start_area_of(page)

    assert "<strong>なし</strong>" in area
    assert "<strong>全文</strong>がレビュー対象です" in area
    assert "差分（" not in area
    for path in (IMPL, TEST):
        assert f'href="#{tool.anchor(path)}">全文</a>' in area
        assert f'<details class="file" id="{tool.anchor(path)}" open>' in page


def test_internal_links_resolve_and_ids_are_unique(repo, monkeypatch):
    assert run(repo, monkeypatch, "--run-tests") == 0
    page = read_output(repo)
    ids = re.findall(r'\sid="([^"]+)"', page)
    links = set(re.findall(r'href="#([^"]+)"', page))

    assert len(ids) == len(set(ids))
    assert links <= set(ids)


# ---------------------------------------------------------------- 表現（事実と人間判断の区別）


def checks_of(page: str) -> str:
    start = page.index('<section id="sec-checks"')
    return page[start: page.index("</section>", start)]


def test_requirement_explained_in_plan_body_is_human_judgement_not_defect(repo, monkeypatch):
    """観点表に対応がなく本文に言及がある要求を、不備とも解決済みとも扱わないこと。"""
    assert run(repo, monkeypatch) == 0
    page = read_output(repo)
    item = next(li for li in checks_of(page).split("<li ") if "REQ-003 は" in li)
    line = TEST_PLAN.splitlines().index("- REQ-003 は実装制約のため、専用の観点を設けない") + 1

    assert item.startswith('class="ask"')  # 「要確認」ではなく「人間判断」
    assert "観点表では観点IDと対応づいていません" in item  # 対応がない事実は残す
    assert "言及が 1 箇所あります" in item
    assert f'href="#{tool.anchor(f"{FEATURE_DIR}/23_test_plan.md", line)}"' in item  # 本文の行へ直接移動
    assert "人間が判断すること" in item and "解釈していません" in item


def test_requirement_missing_from_plan_entirely_needs_confirmation(repo, monkeypatch):
    write(repo.root, f"{FEATURE_DIR}/23_test_plan.md", TEST_PLAN.split("## 補足")[0])

    assert run(repo, monkeypatch) == 0
    item = next(li for li in checks_of(read_output(repo)).split("<li ") if "REQ-003 は" in li)

    assert item.startswith('class="warn"')
    assert "本文にも記載がありません" in item


def test_missing_requirement_id_in_code_is_not_presented_as_missing_implementation(repo, monkeypatch):
    assert run(repo, monkeypatch) == 0
    page = read_output(repo)

    assert "要求ID の記載なし" in page
    assert "設計や実装が存在しない、対応していない、という意味ではありません" in page
    assert "実装されていないという意味ではありません" in page


def test_unrelated_uncommitted_changes_are_collapsed(repo, monkeypatch):
    write(repo.root, "other_app/notes.txt", "無関係な変更\n")

    assert run(repo, monkeypatch) == 0
    page = read_output(repo)
    position = page.index("other_app/notes.txt")
    opened = page.rindex("<details", 0, position)

    assert page[opened:].startswith('<details class="minor"><summary>対象 feature 以外（このレビューの対象外）: 1 件')
    assert "other_app/notes.txt" not in checks_of(page)
    assert "other_app/notes.txt" not in start_area_of(page)


def test_start_area_states_what_the_base_is(repo, monkeypatch):
    """比較基準が「直前の CP3 PASS 記録」であることを、開始エリアで明示すること。"""
    assert run(repo, monkeypatch) == 0
    assert "直前の CP3 PASS 記録（0004_20260101T000000_cp3.md）の時点と" in start_area_of(read_output(repo))

    assert run(repo, monkeypatch, "--base", repo.first) == 0
    assert "人間が --base で指定したコミットです" in start_area_of(read_output(repo))


# ---------------------------------------------------------------- 未追跡ファイルの検出


def uncommitted_group_of(page: str, path: str) -> str:
    """2章「未コミットの変更」で、そのパスが表示されている分類の見出し。"""
    start = page.index("<h3>未コミットの変更")
    block = page[start: page.index("</section>", start)]
    position = block.index(f"</code> {path}</li>")
    heading = max(block.rfind("<h4>", 0, position), block.rfind('<details class="minor"><summary>', 0, position))
    return re.sub(r"<[^>]+>", "", block[heading: block.index("<ul", heading)])


def test_uncommitted_lists_each_file_inside_untracked_directory(repo):
    write(repo.root, "new_dir/a.txt", "a\n")
    write(repo.root, "new_dir/sub/b.txt", "b\n")
    found = {path: status for status, path in tool.uncommitted(repo.root)}

    assert found == {"new_dir/a.txt": "??", "new_dir/sub/b.txt": "??"}  # ディレクトリ単位でまとめない


def test_untracked_files_inside_feature_are_shown_as_feature_changes(repo, monkeypatch):
    """一度もコミットされていない実装・テストや feature 文書を、対象 feature の変更として出すこと。"""
    git(repo.root, "rm", "-r", "-q", "--cached", "src", "tests")
    git(repo.root, "commit", "-q", "-m", "untrack code")  # src/ と tests/ が、丸ごと未追跡ディレクトリになる
    write(repo.root, f"{FEATURE_DIR}/notes/memo.md", "# メモ\n")

    assert run(repo, monkeypatch) == 0
    page = read_output(repo)

    assert uncommitted_group_of(page, IMPL).startswith("実装・テスト（CP3 の成果物）（2）")
    assert uncommitted_group_of(page, TEST).startswith("実装・テスト（CP3 の成果物）（2）")
    assert uncommitted_group_of(page, f"{FEATURE_DIR}/notes/memo.md").startswith("feature 文書（1）")
    # 対象ファイルの未コミット変更として、確認点にも挙がること
    assert f"未コミットの変更があります: {IMPL}, {TEST}" in checks_of(page)


def test_untracked_files_outside_feature_are_shown_as_out_of_scope(repo, monkeypatch):
    write(repo.root, "other_app/deep/dir/x.txt", "x\n")
    write(repo.root, "docs/other_app/features/other/20_spec.md", "# 別の feature\n")

    assert run(repo, monkeypatch) == 0
    page = read_output(repo)

    for path in ("other_app/deep/dir/x.txt", "docs/other_app/features/other/20_spec.md"):
        assert uncommitted_group_of(page, path).startswith("対象 feature 以外（このレビューの対象外）: 2 件")
    assert "未コミットの変更があります" not in checks_of(page)


def test_tracked_file_changes_are_still_detected(repo, monkeypatch):
    """未追跡ファイルの列挙を変えても、追跡済みファイルの変更・削除・追加の検出が変わらないこと。"""
    plan = f"{FEATURE_DIR}/23_test_plan.md"
    write(repo.root, IMPL, IMPL_V2 + "# 変更\n")
    (repo.root / plan).unlink()
    write(repo.root, "staged.txt", "staged\n")
    git(repo.root, "add", "staged.txt")
    found = {path: status for status, path in tool.uncommitted(repo.root)}

    assert found == {IMPL: "M", plan: "D", "staged.txt": "A"}

    assert run(repo, monkeypatch) == 0
    page = read_output(repo)

    assert uncommitted_group_of(page, IMPL).startswith("実装・テスト（CP3 の成果物）（1）")
    assert uncommitted_group_of(page, plan).startswith("feature 文書（1）")
    assert uncommitted_group_of(page, "staged.txt").startswith("対象 feature 以外（このレビューの対象外）: 1 件")
    assert f"未コミットの変更があります: {IMPL}" in checks_of(page)
