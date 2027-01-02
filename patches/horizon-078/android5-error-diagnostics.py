#!/usr/bin/env python3
"""Install contextual Android 5 Play/filesystem diagnostics before the runtime metrics overlay.

The checked-in patch follows the generated GLES2 probe and Launcher/Game lifecycle.
It keeps session writes nonblocking and the metrics overlay runs afterward, layering
its heartbeat/device/FPS additions onto the initialized diagnostics state."""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

PATCH = Path(__file__).with_suffix(".patch")
MARKERS = {
    "crates/horizon-client/src/android/diagnostics.rs": (
        "pub fn record_operation_error(",
        "pub fn error_report(",
        "fn queue_session(",
        "sender.try_send(Event::Session(session.clone()))",
        "DROPPED_SESSION_UPDATES",
        '"android-error.txt"',
    ),
    "crates/horizon-client/src/android/launcher.rs": (
        '"play_repair_transforms"',
        '"play_prepare_wardrobe"',
        "diagnostics::error_report(&message)",
        "record_operation_message(",
        '"generation":generation.get()',
    ),
    "crates/horizon-client/src/android/game_launch.rs": (
        '"play_set_game_working_directory"',
    ),
    "crates/horizon-client/src/android_resources.rs": (
        "pub struct StructureTransformRepairError",
        '"stat_transform_target"',
        '"publish_transform_file"',
    ),
    "crates/horizon-client/src/android/catalog.rs": (
        '"write_launcher_config_temp"',
    ),
    "crates/horizon-client/src/game.rs": (
        '"play_load_resources"',
        "diagnostics::error_report(&message)",
        "error.as_ref(),",
    ),
    "crates/horizon-client/src/android_main.rs": (
        "diagnostics::error_report(&message)",
    ),
}


def _state(root: Path) -> tuple[bool, bool]:
    found = []
    for relative, markers in MARKERS.items():
        path = root / relative
        if not path.is_file():
            found.append(False)
            continue
        source = path.read_text(encoding="utf-8")
        found.append(all(marker in source for marker in markers))
    return all(found), any(found)


def apply(root: Path) -> bool:
    root = root.resolve()
    complete, partial = _state(root)
    if complete:
        return False
    if partial:
        raise SystemExit("Android 5 error-diagnostics patch is only partially present; refusing to layer another copy")
    if not PATCH.is_file():
        raise SystemExit(f"Missing diagnostics patch: {PATCH}")
    # This patch is authored against the generated source *after* the preceding
    # Android/GLES2 overlays. Its index blob IDs are not objects in the clean
    # pinned Horizon clone for files those overlays have already rewritten.
    # Apply directly to that exact generated worktree; do not ask Git for a
    # three-way merge against unavailable pre-overlay blobs.
    subprocess.run(
        ["git", "apply", "--check", "--whitespace=error", str(PATCH)],
        cwd=root,
        check=True,
    )
    subprocess.run(
        ["git", "apply", "--whitespace=error", str(PATCH)],
        cwd=root,
        check=True,
    )
    complete, _ = _state(root)
    if not complete:
        raise SystemExit("Android 5 error-diagnostics patch applied without all expected markers")
    return True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    changed = apply(args.source)
    print("Applied Android 5 Play/filesystem error diagnostics." if changed else "Android 5 error diagnostics already present.")


if __name__ == "__main__":
    main()
