import pytest
from src.resource_naming.features.name_builder import build_name


class TestBuildName:
    """Test suite for build_name function."""

    # TV-001: Normal case - prefix and value are concatenated
    @pytest.mark.parametrize("value,expected", [
        ("abc", "prd-abc"),
        ("hello-world", "prd-hello-world"),
        ("resource123", "prd-resource123"),
        ("test_name", "prd-test_name"),
    ])
    def test_build_name_with_value(self, value, expected):
        """Test that build_name returns prefix concatenated with input value."""
        result = build_name(value)
        assert result == expected

    # TV-002: Boundary value - empty string returns only prefix
    def test_build_name_with_empty_string(self):
        """Test that build_name with empty string returns only the prefix."""
        result = build_name("")
        assert result == "prd-"

    # TV-003: Return type is str
    def test_build_name_return_type(self):
        """Test that build_name returns a string type."""
        result = build_name("test")
        assert isinstance(result, str)

    # TV-004: No standard output
    def test_build_name_no_stdout(self, capsys):
        """Test that build_name does not produce any standard output."""
        build_name("test")
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""
