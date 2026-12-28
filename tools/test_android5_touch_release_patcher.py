#!/usr/bin/env python3
"""Test touch-key release patching, idempotence and fail-closed anchors."""
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PATCHER = ROOT / "patches/horizon-078/android5-touch-release.py"


def run(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(PATCHER), str(root)], text=True, capture_output=True)


def fixture(root: Path) -> tuple[Path, Path]:
    touch_ui = root / "crates/horizon-client/src/touch_ui.rs"
    android_input = root / "crates/horizon-client/src/game/android_input.rs"
    touch_ui.parent.mkdir(parents=True, exist_ok=True)
    android_input.parent.mkdir(parents=True, exist_ok=True)
    touch_ui.write_text(
        """use std::collections::{BTreeMap, HashSet};
use winit::keyboard::KeyCode;
#[derive(Default)]
pub struct TouchUi {
    held_keys: BTreeMap<u64, KeyCode>,
    latched_modifiers: HashSet<KeyCode>,
    f3_latched: bool,
}
impl TouchUi {
    pub fn clear_modifiers(&mut self) {
        self.latched_modifiers.clear();
    }

    pub fn toggle_modifier(&mut self, key: KeyCode) -> bool {
        if self.latched_modifiers.remove(&key) { false } else { self.latched_modifiers.insert(key); true }
    }
    pub fn modifier_latched(&self, key: KeyCode) -> bool { self.latched_modifiers.contains(&key) }
    pub fn key_down(&mut self, id: u64, key: KeyCode) -> bool {
        let first = !self.held_keys.values().any(|held| *held == key);
        self.held_keys.insert(id, key);
        first
    }
    pub fn key_up(&mut self, id: u64) -> Option<KeyCode> {
        let key = self.held_keys.remove(&id)?;
        (!self.key_held(key)).then_some(key)
    }
    pub fn key_held(&self, key: KeyCode) -> bool {
        (key == KeyCode::F3 && self.f3_latched) || self.held_keys.values().any(|held| *held == key)
    }
    pub fn owns_key(&self, id: u64) -> bool { self.held_keys.contains_key(&id) }
    pub fn release_keys(&mut self) -> Vec<KeyCode> {
        let mut keys: Vec<_> = std::mem::take(&mut self.held_keys).into_values().collect();
        if self.f3_latched {
            keys.push(KeyCode::F3);
        }
        self.f3_latched = false;
        keys.sort();
        keys.dedup();
        keys
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn simultaneous_f3_f4_and_f6_release_independently() {
    }
}
""",
        encoding="utf-8",
    )
    android_input.write_text(
        """impl Game {
    pub(super) fn android_release_touch_keys(&mut self, cancelled: bool) {
        self.pad.touch_ui.clear_modifiers();
        self.android_custom_events();
        for key in self.pad.touch_ui.release_keys() {
            if cancelled && key == KeyCode::F3 {
                self.physical_keys.remove(&key);
                self.debug_keys.modifier_down = false;
            } else {
                self.android_key_up(key);
            }
        }
    }
}
""",
        encoding="utf-8",
    )
    return touch_ui, android_input


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="pavo-touch-release-") as temporary:
        root = Path(temporary)
        touch_ui, android_input = fixture(root)
        first = run(root)
        assert first.returncode == 0, first.stdout + first.stderr
        touch_after = touch_ui.read_text(encoding="utf-8")
        input_after = android_input.read_text(encoding="utf-8")
        assert "keys.extend(std::mem::take(&mut self.latched_modifiers));" in touch_after
        assert "release_keys_drains_latched_modifiers_and_held_keys_once" in touch_after
        assert "shared_key_release_waits_for_last_pointer_in_both_orders" in touch_after
        assert "    #[test]\n    fn release_keys_drains_latched_modifiers_and_held_keys_once()" in touch_after
        assert "    #[test]\n    fn simultaneous_f3_f4_and_f6_release_independently()" in touch_after
        assert "clear_modifiers" not in touch_after
        assert "self.pad.touch_ui.clear_modifiers()" not in input_after
        assert "self.mapped_key(key, false, false)" in input_after
        assert input_after.index("self.android_custom_events();") < input_after.index("self.pad.touch_ui.release_keys()")
        assert input_after.index("self.mapped_key(key, false, false)") < input_after.index("cancelled && key == KeyCode::F3")

        before = (touch_after, input_after)
        second = run(root)
        assert second.returncode == 0, second.stdout + second.stderr
        assert (touch_ui.read_text(encoding="utf-8"), android_input.read_text(encoding="utf-8")) == before

        broken_root = Path(temporary) / "broken"
        broken_touch, broken_input = fixture(broken_root)
        broken_input.write_text(
            broken_input.read_text(encoding="utf-8").replace(
                "for key in self.pad.touch_ui.release_keys() {",
                "for key in self.pad.touch_ui.drain_keys() {",
            ),
            encoding="utf-8",
        )
        failed = run(broken_root)
        assert failed.returncode != 0
        assert "expected one source anchor" in failed.stderr

    print("PASS: latched touch modifiers are drained, released through mapped_key, and the patch is idempotent/fail-closed.")


if __name__ == "__main__":
    main()
