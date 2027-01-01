#!/usr/bin/env python3
"""Verify the generated Android 5 diagnostics patch is idempotent on the CI source tree."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "patches/horizon-078/android5-error-diagnostics.py"
SPEC = importlib.util.spec_from_file_location("android5_error_diagnostics", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_android5_error_diagnostics_patcher.py SOURCE_ROOT")
    root = Path(sys.argv[1]).resolve()
    paths = [root / relative for relative in MODULE.MARKERS]
    before = {path: path.read_bytes() for path in paths}
    assert MODULE.apply(root) is False, "second patcher run must be a no-op"
    after = {path: path.read_bytes() for path in paths}
    assert before == after, "second patcher run changed source bytes"
    print("Android 5 error-diagnostics patcher idempotence: PASS")


if __name__ == "__main__":
    main()
