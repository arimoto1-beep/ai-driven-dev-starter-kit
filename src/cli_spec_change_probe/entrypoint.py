"""cli_spec_change_probe の入口。

CLI引数を受け取り、text_transform feature を呼び出して結果を標準出力へ1行で出力する。
変換ロジックは持たない。
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_spec_change_probe.features.text_transform import transform_text


def main() -> int:
    parser = argparse.ArgumentParser(prog="cli_spec_change_probe")
    parser.add_argument("--text", required=True)
    args = parser.parse_args()

    print(transform_text(args.text))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
