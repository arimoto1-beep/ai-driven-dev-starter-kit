# TODO: prefix は暫定値。正式な命名規則が確定したら _PREFIX を更新すること（21_design.md 参照）
_PREFIX = "tmp-"


def build_name(value: str) -> str:
    return _PREFIX + value
