from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[3]
SRC_DIR = ROOT_DIR / "src"
sys.path.insert(0, str(SRC_DIR))

import pytest

from resource_naming.features.name_builder import build_name


@pytest.mark.parametrize("value,expected", [
    ("abc", "prd-abc"),
    ("hello-world", "prd-hello-world"),
])
def test_build_name_returns_prefixed_string(value, expected):
    """TV-001: 通常の文字列を入力すると prefix と連結した文字列が返る"""
    assert build_name(value) == expected


def test_build_name_returns_prefix_only_for_empty_string():
    """TV-002: 空文字列を入力すると prefix のみが返る"""
    assert build_name("") == "prd-"


def test_build_name_returns_str_type():
    """TV-003: 戻り値の型が str である"""
    assert isinstance(build_name("abc"), str)


def test_build_name_produces_no_stdout(capsys):
    """TV-004: 実行後に標準出力が行われない"""
    build_name("abc")
    captured = capsys.readouterr()
    assert captured.out == ""


def test_no_external_library_imports():
    """TV-005: 外部ライブラリへの依存がない（import 文の存在をコード検査で確認）"""
    import ast
    impl_file = SRC_DIR / "resource_naming" / "features" / "name_builder.py"
    tree = ast.parse(impl_file.read_text(encoding="utf-8"))
    imports = [
        node for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
    ]
    assert imports == [], f"予期しない import が検出された: {[ast.dump(n) for n in imports]}"
