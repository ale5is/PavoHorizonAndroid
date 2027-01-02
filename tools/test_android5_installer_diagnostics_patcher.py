#!/usr/bin/env python3
"""Apply the installer diagnostics to the exact pinned upstream files in isolation."""
from __future__ import annotations
import importlib.util
import shutil
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "patches/horizon-078/android5-installer-diagnostics.py"
SPEC = importlib.util.spec_from_file_location("android5_installer_diagnostics", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)

def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_android5_installer_diagnostics_patcher.py PINNED_UPSTREAM_ROOT")
    upstream = Path(sys.argv[1]).resolve()
    relatives = [
        "crates/horizon-client/src/official_install.rs",
        "crates/horizon-client/src/official_install_cache.rs",
    ]
    with tempfile.TemporaryDirectory(prefix="pavo-installer-diagnostics-") as temp:
        root = Path(temp)
        for relative in relatives:
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(upstream / relative, target)
        if not MODULE.apply(root):
            raise AssertionError("fresh pinned source unexpectedly appeared patched")
        install = (root / relatives[0]).read_text(encoding="utf-8")
        cache = (root / relatives[1]).read_text(encoding="utf-8")
        required = [
            "ANDROID5_INSTALL_EVENT event=file_check_begin",
            "event=cache_hit",
            "event=download_attempt_begin",
            "event=http_response",
            "event=verification_failed",
            "event=file_downloaded",
            "record_operation_error(",
            "worker={}",
            "download_worker_file",
            "install_plan",
            "sync_partial_file",
            "rename_verified_partial",
        ]
        missing = [marker for marker in required if marker not in install]
        if missing:
            raise AssertionError(f"installer patch missing markers: {missing}")
        if "event=cache_input_open_failed" not in cache or "open_installation_input" not in cache:
            raise AssertionError("cache input failures do not preserve operation and path")
        if MODULE.apply(root):
            raise AssertionError("installer patch is not idempotent")
        if install.count("fn get(&self) -> Result<()>") != 1:
            raise AssertionError("Download::get was duplicated")
        print("PASS: exact pinned installer patch, file-level events, errno capture and idempotence")

if __name__ == "__main__":
    main()
