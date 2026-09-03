from pathlib import Path
import sys


ROOT_DIR = Path(__file__).resolve().parents[3]
SRC_DIR = ROOT_DIR / "src"
sys.path.insert(0, str(SRC_DIR))

from cli_spec_change_probe.features.text_transform import transform_text


def test_transform_text_reverses_mixed_alphanumeric_string():
    """TV-001: 英数字が混在した ASCII 文字列を渡すと、文字順を逆にした文字列を返す"""
    assert transform_text("abc123") == "321cba"


def test_transform_text_reverses_string_with_symbol():
    """TV-001: 記号を含む ASCII 文字列を渡すと、文字順を逆にした文字列を返す"""
    assert transform_text("ab!12") == "21!ba"


def test_transform_text_returns_empty_string_for_empty_input():
    """TV-002: 空文字列を渡すと、空文字列を返す"""
    assert transform_text("") == ""


def test_transform_text_returns_str_and_no_stdout(capsys):
    """TV-003: 戻り値の型が str であり、標準出力へ何も出力しない"""
    result = transform_text("abc123")

    assert isinstance(result, str)

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_transform_text_returns_single_character_unchanged():
    """TV-004: 1文字だけの文字列を渡すと、その1文字をそのまま返す"""
    assert transform_text("a") == "a"


def test_transform_text_keeps_repeated_characters_count_after_reverse():
    """TV-005: 同じ文字が連続する文字列を渡しても、逆順にして個数を減らさず返す"""
    assert transform_text("aaa") == "aaa"


def test_transform_text_reverses_string_with_symbols_and_whitespace():
    """TV-006: 記号・空白を含む文字列を渡すと、記号・空白も含めて文字順を逆にして返す"""
    assert transform_text(" a!b ") == " b!a "
