#!/usr/bin/env python3
"""Install contextual Android 5 Play/filesystem diagnostics after the full generated-source chain.

The checked-in patch is based on the final Launcher/Game lifecycle and metrics-overlay
state; it must be applied once after those patchers and before packaging."""
from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

PATCH = Path(__file__).with_suffix(".patch")
MARKERS = {
    "crates/horizon-client/src/android/diagnostics.rs": (
        "pub fn record_operation_error(",
        "pub fn error_report(",
        '"android-error.txt"',
    ),
    "crates/horizon-client/src/android/launcher.rs": (
        '"play_repair_transforms"',
        '"play_prepare_wardrobe"',
        "diagnostics::error_report(&message)",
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
    # Apply only after the workflow's complete generated-source chain. The
    # patch preimages include Launcher/Game lifecycle and runtime-metrics edits;
    # moving this step earlier causes deterministic hunk failures.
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
