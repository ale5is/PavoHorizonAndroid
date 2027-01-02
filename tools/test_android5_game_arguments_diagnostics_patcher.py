#!/usr/bin/env python3
"""Validate granular filesystem diagnostics in the pinned Android game arguments path."""
from __future__ import annotations
import importlib.util
import shutil
import sys
import tempfile
from pathlib import Path

SCRIPT=Path(__file__).resolve().parents[1]/"patches/horizon-078/android5-game-arguments-diagnostics.py"
SPEC=importlib.util.spec_from_file_location("android5_game_arguments_diagnostics",SCRIPT)
MODULE=importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)

def main() -> None:
    if len(sys.argv)!=2:
        raise SystemExit("usage: test_android5_game_arguments_diagnostics_patcher.py PINNED_HORIZON_SOURCE_ROOT")
    source_root=Path(sys.argv[1]).resolve()
    relatives=("crates/horizon-client/src/game.rs","crates/horizon-client-render/src/skins/appearance.rs")
    with tempfile.TemporaryDirectory(prefix="pavo-game-arguments-") as temp:
        root=Path(temp)
        targets=[]
        for relative in relatives:
            target=root/relative
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(source_root/relative,target)
            targets.append(target)
        target,appearance_target=targets
        before=target.read_bytes()
        already=b"ANDROID5_ARGS_EVENT event=read_arguments_begin" in before
        changed=MODULE.apply(root)
        if already and changed: raise AssertionError("patcher rewrote already-patched source")
        if not already and not changed: raise AssertionError("pinned source was not patched")
        source=target.read_text(encoding="utf-8")
        appearance=appearance_target.read_text(encoding="utf-8")
        if "event=appearance_handoff_read_failed" not in appearance or "event=appearance_png_read_failed" not in appearance:
            raise AssertionError("appearance I/O errors still lose ErrorKind/raw_os_error")
        required=[
            "event=read_arguments_begin","event=parse_arguments_failed",
            "event=absolute_resources_failed","event=absolute_report_failed",
            "event=absolute_control_failed","event=create_game_directory_failed",
            "event=set_game_directory_failed","event=appearance_configure_failed",
            "event=quick_play_current_dir_failed","event=current_exe_failed",
            "absolute_resources_path","create_game_directory","set_game_directory",
            "record_operation_error(",
        ]
        missing=[item for item in required if item not in source]
        if missing: raise AssertionError(f"missing argument diagnostic markers: {missing}")
        patched=target.read_bytes()
        patched_appearance=appearance_target.read_bytes()
        if MODULE.apply(root): raise AssertionError("second application changed the source")
        if target.read_bytes()!=patched or appearance_target.read_bytes()!=patched_appearance:
            raise AssertionError("patcher is not byte-idempotent")
        if not already and patched==before: raise AssertionError("patcher made no source change")
        print("PASS: argument parsing, path resolution, mkdir/chdir, skin config and quick-play filesystem diagnostics")

if __name__=="__main__": main()
