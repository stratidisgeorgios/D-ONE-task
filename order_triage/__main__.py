"""Command line: python -m order_triage PATH [PATH ...] [--data-dir DIR]

PATH is a .msg file or a folder of .msg files. One file prints pretty JSON;
several files print one compact JSON object per line (JSON Lines).
Exit code: 0 = processed, 1 = at least one "error" result, 2 = ERP not loadable.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .erp import ErpDataError, load_erp
from .pipeline import error_result, process_file

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "internship"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m order_triage", description=__doc__.split("\n\n")[0])
    parser.add_argument("paths", nargs="+", type=Path, help=".msg files or folders containing .msg files")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="folder holding erp/customers.csv and erp/products.csv (default: %(default)s)",
    )
    args = parser.parse_args(argv)

    try:
        erp = load_erp(args.data_dir)
    except ErpDataError as exc:
        print(json.dumps(error_result("erp_load", exc), ensure_ascii=False, indent=2))
        return 2

    files = []
    for path in args.paths:
        files.extend(sorted(path.glob("*.msg")) if path.is_dir() else [path])
    if not files:
        print("No .msg files found.", file=sys.stderr)
        return 1

    results = [process_file(path, erp) for path in files]
    if len(results) == 1 and not args.paths[0].is_dir():
        print(json.dumps(results[0], ensure_ascii=False, indent=2))
    else:
        for result in results:
            print(json.dumps(result, ensure_ascii=False))
    return 1 if any(result["decision"] == "error" for result in results) else 0


if __name__ == "__main__":
    sys.exit(main())
