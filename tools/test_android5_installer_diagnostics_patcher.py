#!/usr/bin/env python3
"""Validate the per-file installer patch after the workflow applies it to pinned Horizon."""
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
        raise SystemExit("usage: test_android5_installer_diagnostics_patcher.py PINNED_HORIZON_SOURCE_ROOT")
    source_root = Path(sys.argv[1]).resolve()
    relatives = [
        "crates/horizon-client/src/official_install.rs",
        "crates/horizon-client/src/official_install_cache.rs",
        "crates/horizon-client/src/lib.rs",
        "crates/horizon-client/src/diagnostics.rs",
    ]
    with tempfile.TemporaryDirectory(prefix="pavo-installer-diagnostics-") as temp:
        root = Path(temp)
        for relative in relatives:
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_root / relative, target)

        install_path = root / relatives[0]
        cache_path = root / relatives[1]
        lib_path = root / relatives[2]
        diagnostics_path = root / relatives[3]
        before_install = install_path.read_bytes()
        before_cache = cache_path.read_bytes()
        already_patched = b"ANDROID5_INSTALL_EVENT event=file_check_begin" in before_install
        changed = MODULE.apply(root)
        if already_patched and changed:
            raise AssertionError("idempotent patcher rewrote an already-patched source")
        if not already_patched and not changed:
            raise AssertionError("pristine pinned source was not patched")
        install = install_path.read_text(encoding="utf-8")
        cache = cache_path.read_text(encoding="utf-8")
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
            "event=client_jar_open_failed",
            "event=client_entry_mkdir_failed",
            "event=client_entry_create_failed",
            "event=client_entry_read_failed",
            "event=client_entry_write_failed",
            "event=asset_extracted",
            "event=engine_data_extract_failed",
            "fn diagnostic_fs",
            "activate_prepared_install",
            "write_prepared_asset_index",
            "filesystem_operation_failed",
            "create_download_cache_root",
            "migrate_legacy_download_cache",
        ]
        missing = [marker for marker in required if marker not in install]
        if missing:
            raise AssertionError(f"installer patch missing markers: {missing}")
        library = lib_path.read_text(encoding="utf-8")
        diagnostics = diagnostics_path.read_text(encoding="utf-8")
        library_missing = [marker for marker in ("pub mod diagnostics;",) if marker not in library]
        diagnostics_missing = [marker for marker in ("pub fn record_operation_error(", "pub fn redact(", "raw_os_error") if marker not in diagnostics]
        if library_missing or diagnostics_missing:
            raise AssertionError(f"library diagnostics API missing: lib={library_missing}, module={diagnostics_missing}")
        if "event=cache_input_open_failed" not in cache or "open_installation_input" not in cache:
            raise AssertionError("cache input failures do not preserve operation and path")
        patched_install = install_path.read_bytes()
        patched_cache = cache_path.read_bytes()
        patched_lib = lib_path.read_bytes()
        patched_diagnostics = diagnostics_path.read_bytes()
        if MODULE.apply(root):
            raise AssertionError("second patch application changed the source")
        if (install_path.read_bytes() != patched_install or cache_path.read_bytes() != patched_cache
                or lib_path.read_bytes() != patched_lib or diagnostics_path.read_bytes() != patched_diagnostics):
            raise AssertionError("second patch application was not byte-identical")
        if patched_install == before_install and not already_patched:
            raise AssertionError("fresh patch application did not modify installer source")
        if patched_cache == before_cache and not already_patched:
            raise AssertionError("fresh patch application did not modify cache source")
        print("PASS: pinned installer diagnostics, required file events, original OS error capture and idempotence")

if __name__ == "__main__":
    main()
