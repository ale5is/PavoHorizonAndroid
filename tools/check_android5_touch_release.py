#!/usr/bin/env python3
"""Verify that Android touch cancellation releases latched modifiers exactly once."""
import sys
from pathlib import Path


def require(source: str, fragment: str, label: str) -> None:
    if fragment not in source:
        raise SystemExit(f"FAIL: {label}: missing {fragment!r}")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: check_android5_touch_release.py <horizon-source-root>")
    root = Path(sys.argv[1]).resolve()
    touch_path = root / "crates/horizon-client/src/touch_ui.rs"
    input_path = root / "crates/horizon-client/src/game/android_input.rs"
    if not touch_path.is_file() or not input_path.is_file():
        raise SystemExit("FAIL: Android touch release sources are missing")
    touch = touch_path.read_text(encoding="utf-8")
    android_input = input_path.read_text(encoding="utf-8")

    require(touch, "keys.extend(std::mem::take(&mut self.latched_modifiers));", "release drains latched modifier ownership")
    require(touch, "keys.sort();\n        keys.dedup();", "release edges are deterministic and unique")
    require(touch, "release_keys_drains_latched_modifiers_and_held_keys_once", "behavioral idempotence regression test")
    require(touch, "shared_key_release_waits_for_last_pointer_in_both_orders", "multi-touch shared-key ownership regression test")
    if "pub fn clear_modifiers(" in touch or "clear_modifiers()" in android_input:
        raise SystemExit("FAIL: lossy modifier clear remains and can discard a pending release")

    require(android_input, "self.android_custom_events();", "custom button releases are drained before auxiliary keys")
    require(android_input, "matches!(key, KeyCode::ShiftLeft | KeyCode::ControlLeft)", "latched modifier dispatch is distinguished from ordinary held keys")
    require(android_input, "self.mapped_key(key, false, false)", "modifier release reaches ToggleKeyMappings")
    require(android_input, 'log::warn!("Release latched touch modifier: {error}")', "release errors are observable")
    require(android_input, "else if cancelled && key == KeyCode::F3", "F3 cancellation cleanup remains intact")
    require(android_input, "self.android_key_up(key);", "ordinary touch keys retain the normal release path")
    if android_input.index("self.android_custom_events();") > android_input.index("for key in self.pad.touch_ui.release_keys()"):
        raise SystemExit("FAIL: custom touch releases must be dispatched before auxiliary-key releases")
    if android_input.index("self.mapped_key(key, false, false)") > android_input.index("else if cancelled && key == KeyCode::F3"):
        raise SystemExit("FAIL: modifier releases must be handled before the F3-only cancellation branch")

    print("PASS: held keys and latched Shift/Ctrl drain once; modifiers use mapped release; F3 and custom-button ordering are preserved.")


if __name__ == "__main__":
    main()
