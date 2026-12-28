#!/usr/bin/env python3
"""Drain latched Android touch modifiers through the normal mapped-key release path."""
from pathlib import Path
import sys


def replace_once(source: str, old: str, new: str, label: str) -> str:
    if new:
        if source.count(new) == 1:
            return source
    elif old not in source:
        return source
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected one source anchor, found {count}")
    return source.replace(old, new, 1)


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: android5-touch-release.py <horizon-source-root>")
    root = Path(sys.argv[1]).resolve()
    touch_ui = root / "crates/horizon-client/src/touch_ui.rs"
    android_input = root / "crates/horizon-client/src/game/android_input.rs"
    if not touch_ui.is_file() or not android_input.is_file():
        raise SystemExit("Android touch release patch: required upstream input source is missing")

    touch_source = touch_ui.read_text(encoding="utf-8")
    input_source = android_input.read_text(encoding="utf-8")

    touch_source = replace_once(
        touch_source,
        """    pub fn clear_modifiers(&mut self) {
        self.latched_modifiers.clear();
    }

""",
        "",
        "remove the lossy modifier clear API",
    )
    touch_source = replace_once(
        touch_source,
        """    pub fn release_keys(&mut self) -> Vec<KeyCode> {
        let mut keys: Vec<_> = std::mem::take(&mut self.held_keys).into_values().collect();
        if self.f3_latched {
            keys.push(KeyCode::F3);
        }
        self.f3_latched = false;
        keys.sort();
        keys.dedup();
        keys
    }
""",
        """    pub fn release_keys(&mut self) -> Vec<KeyCode> {
        let mut keys: Vec<_> = std::mem::take(&mut self.held_keys).into_values().collect();
        keys.extend(std::mem::take(&mut self.latched_modifiers));
        if self.f3_latched {
            keys.push(KeyCode::F3);
        }
        self.f3_latched = false;
        keys.sort();
        keys.dedup();
        keys
    }
""",
        "drain held and latched touch keys together",
    )
    touch_test = """    #[test]
    fn release_keys_drains_latched_modifiers_and_held_keys_once() {
        let mut ui = TouchUi::default();
        assert!(ui.toggle_modifier(KeyCode::ShiftLeft));
        assert!(ui.toggle_modifier(KeyCode::ControlLeft));
        assert!(ui.key_down(10, KeyCode::KeyE));
        assert!(!ui.key_down(11, KeyCode::KeyE));
        ui.f3_latched = true;

        let mut expected = vec![KeyCode::ShiftLeft, KeyCode::ControlLeft, KeyCode::KeyE, KeyCode::F3];
        expected.sort();
        assert_eq!(ui.release_keys(), expected);
        assert!(!ui.modifier_latched(KeyCode::ShiftLeft));
        assert!(!ui.modifier_latched(KeyCode::ControlLeft));
        assert!(!ui.key_held(KeyCode::KeyE));
        assert!(!ui.key_held(KeyCode::F3));
        assert!(!ui.owns_key(10));
        assert!(!ui.owns_key(11));
        assert!(ui.release_keys().is_empty());
    }

    #[test]
    fn shared_key_release_waits_for_last_pointer_in_both_orders() {
        for (first, second) in [(10, 11), (11, 10)] {
            let mut ui = TouchUi::default();
            assert!(ui.key_down(10, KeyCode::KeyE));
            assert!(!ui.key_down(11, KeyCode::KeyE));
            assert!(ui.key_held(KeyCode::KeyE));
            assert_eq!(ui.key_up(first), None);
            assert!(ui.key_held(KeyCode::KeyE));
            assert_eq!(ui.key_up(second), Some(KeyCode::KeyE));
            assert!(!ui.key_held(KeyCode::KeyE));
            assert!(!ui.owns_key(10));
            assert!(!ui.owns_key(11));
        }
    }

"""
    touch_source = replace_once(
        touch_source,
        "    #[test]\n    fn simultaneous_f3_f4_and_f6_release_independently() {\n",
        touch_test + "    #[test]\n    fn simultaneous_f3_f4_and_f6_release_independently() {\n",
        "latched touch release regression test",
    )

    input_source = replace_once(
        input_source,
        "        self.pad.touch_ui.clear_modifiers();\n",
        "",
        "preserve latched modifier ownership until release dispatch",
    )
    input_source = replace_once(
        input_source,
        """        for key in self.pad.touch_ui.release_keys() {
            if cancelled && key == KeyCode::F3 {
""",
        """        for key in self.pad.touch_ui.release_keys() {
            if matches!(key, KeyCode::ShiftLeft | KeyCode::ControlLeft) {
                if let Err(error) = self.mapped_key(key, false, false) {
                    log::warn!("Release latched touch modifier: {error}");
                }
            } else if cancelled && key == KeyCode::F3 {
""",
        "dispatch latched modifiers through ToggleKeyMappings release",
    )

    if "clear_modifiers()" in input_source or "pub fn clear_modifiers(" in touch_source:
        raise SystemExit("Android touch release patch left a lossy modifier clear path")
    if touch_source.count("release_keys_drains_latched_modifiers_and_held_keys_once") != 1:
        raise SystemExit("Android touch release patch must install exactly one behavioral regression test")

    touch_ui.write_text(touch_source, encoding="utf-8")
    android_input.write_text(input_source, encoding="utf-8")
    print("Installed idempotent touch-key release for held keys, F3 and latched Shift/Ctrl modifiers.")


if __name__ == "__main__":
    main()
