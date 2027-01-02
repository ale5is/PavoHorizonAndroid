#!/usr/bin/env python3
"""Static contract checks for contextual Android 5 launch/filesystem diagnostics."""
from __future__ import annotations

import argparse
from pathlib import Path


def require(source: str, markers: tuple[str, ...], label: str) -> None:
    missing = [marker for marker in markers if marker not in source]
    if missing:
        raise SystemExit(f"{label}: missing required diagnostics contract: {missing}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    root = parser.parse_args().source.resolve()
    read = lambda path: (root / path).read_text(encoding="utf-8")

    diagnostics = read("crates/horizon-client/src/android/diagnostics.rs")
    require(
        diagnostics,
        (
            "pub fn set_phase(",
            "pub fn record_operation_error(",
            "pub fn record_operation_message(",
            "pub fn error_report(",
            "fn queue_session(",
            "sender.try_send(Event::Session(session.clone()))",
            "DROPPED_SESSION_UPDATES",
            '"dropped_session_updates"',
            "queue_session(&state.sender, &mut state.session);",
            "current.downcast_ref::<io::Error>()",
            '"last_error_raw_os_error"',
            '"android-error.txt"',
        ),
        "diagnostics.rs",
    )
    if "state.sender.send(Event::Session" in diagnostics:
        raise SystemExit("diagnostics.rs: blocking session sends are forbidden on the Android event thread")
    require(
        diagnostics,
        ("if level > log::Level::Info",),
        "diagnostic log severity filter",
    )

    launcher = read("crates/horizon-client/src/android/launcher.rs")
    require(
        launcher,
        (
            '"play_repair_transforms"',
            '"play_save_config"',
            '"play_create_profile"',
            '"play_prepare_wardrobe"',
            '"play_read_launch_arguments"',
            '"play_start_performance_recording"',
            '"play_suspend_egl"',
            "diagnostics::error_report(&message)",
        ),
        "launcher Play path",
    )
    if '"write_account_session"' not in launcher or "record_operation_message(" not in launcher:
        raise SystemExit("account session errors are String values and must use record_operation_message")
    if '"generation":generation.get()' not in launcher:
        raise SystemExit("EGL diagnostics must serialize the WindowGeneration numeric value, not the domain type")
    require(
        read("crates/horizon-client/src/android_resources.rs"),
        (
            "pub struct StructureTransformRepairError",
            "pub fn operation(&self)",
            "pub fn path(&self)",
            '"stat_transform_target"',
            '"open_engine_archive"',
            '"read_transform_entry"',
            '"create_transform_directory"',
            '"write_transform_temp"',
            '"publish_transform_file"',
            '"open_engine_archive"',
        ),
        "structure-transform repair",
    )
    require(
        read("crates/horizon-client/src/android/catalog.rs"),
        (
            '"write_launcher_config_temp"',
            '"publish_launcher_config"',
        ),
        "launcher config persistence",
    )
    require(
        read("crates/horizon-client/src/android/game_launch.rs"),
        (
            '"play_capture_previous_working_directory"',
            '"play_set_game_working_directory"',
            '"play_construct_loading"',
        ),
        "game working-directory handoff",
    )
    require(
        read("crates/horizon-client/src/game.rs"),
        (
            '"play_read_game_arguments"',
            '"play_resolve_game_directory"',
            '"play_load_resources"',
            "diagnostics::error_report(&message)",
        ),
        "Loading construction and exit report",
    )
    game = read("crates/horizon-client/src/game.rs")
    if game.count("error.as_ref(),") < 2:
        raise SystemExit("boxed game-construction errors must be passed as their inner dyn Error")
    require(
        read("crates/horizon-client/src/android_main.rs"),
        ("diagnostics::error_report(&message)",),
        "Android startup error report",
    )
    print("Android 5 contextual launch/filesystem diagnostics contract: PASS")


if __name__ == "__main__":
    main()
