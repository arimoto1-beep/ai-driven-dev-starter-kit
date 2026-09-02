from pathlib import Path
import sys


ROOT_DIR = Path(__file__).resolve().parents[3]
SRC_DIR = ROOT_DIR / "src"
sys.path.insert(0, str(SRC_DIR))

from cli_spec_change_probe.features.text_transform import transform_text


def test_transform_text_reverses_mixed_alphanumeric_symbols():
    """TV-001: 英数字と記号が混在した非回文の ASCII 文字列を渡すと、文字順を反転した文字列を返す"""
    result = transform_text("abc123!?")

    assert result == "?!321cba"
    assert result != "abc123!?"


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
    """TV-004: 1文字だけの文字列を渡すと、反転してもその1文字をそのまま返す"""
    assert transform_text("a") == "a"


def test_transform_text_keeps_repeated_characters_count():
    """TV-005: 同じ文字が連続する文字列を渡しても、反転しても文字の種類・個数を変えずに返す"""
    assert transform_text("aaa") == "aaa"


def test_transform_text_reverses_symbols_and_whitespace():
    """TV-006: 記号・空白だけで構成された文字列を渡すと、文字順を反転して返す"""
    assert transform_text("! # $") == "$ # !"


def test_transform_text_returns_same_string_for_palindrome():
    """TV-007: 回文の文字列を渡すと、反転しても同じ文字列を返す"""
    assert transform_text("aba") == "aba"
