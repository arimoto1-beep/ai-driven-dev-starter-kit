def build_name(value: str) -> str:
    """
    Build a resource name by adding the prefix to the input value.

    Args:
        value: The input string to be prefixed.

    Returns:
        A string with the prefix 'prd-' prepended to the input value.
        If the input is an empty string, returns only the prefix.
    """
    prefix = "prd-"
    return prefix + value
