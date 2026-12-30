#!/usr/bin/env python3
"""Fixture tests for the always-on Android runtime metrics overlay patcher."""
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
PATCHER = ROOT / "patches/horizon-078/android5-runtime-metrics-overlay.py"
CHECKER = ROOT / "tools/check_android5_runtime_metrics_overlay.py"


def write(root: Path, relative: str, content: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def fixture(root: Path) -> dict[str, Path]:
    return {
        "game": write(root, "crates/horizon-client/src/game.rs", """\
impl Game<'_> {
    fn hud(&mut self, size: [u32; 2]) -> HudBatch {
        if let Some(batch) = self.smartf3_hud(size) {
            return batch;
        }
        let mut batch = self.hud_layers(size);
        horizon_client::hud::inset_overlay(&mut batch, margins, |b| {
            self.draw_debug_overlay(b, safe_size);
            self.frame_graph
                .draw(self.settings.horizon.overlay, b, &self.gui.atlas);
        });
        batch
    }
    fn android_touch(&mut self) {
            let overlay_point = [
                touch.location.x as f32 / size.width.max(1) as f32,
                touch.location.y as f32 / size.height.max(1) as f32,
            ];
            let in_menu = self.pad_in_menu();
            let waiting_for_key = self.screen == Screen::Options && self.options_waiting_for_key();
    }
    fn open_world(
        &mut self,
        folder: &str,
        name: Option<&str>,
        seed: Option<i64>,
        creative: bool,
        create: Option<&WorldOptions>,
    ) -> Result<()> {
        // openWorldLoadLevelData: an existing world whose level data does not read opens
        Ok(())
    }
    fn new(
        res: &Arc<Resources>,
        pack: PackResources,
        gui: UiResources,
        options: Options,
        settings: Settings,
        audio: Audio,
        prepared: Option<GameCpuResources>,
    ) -> Result<Self> {
        let root = options.resources.clone();
        Ok(Self {})
    }
}
""") ,
        "native": write(root, "crates/horizon-client/src/game/android_bundled/smartf3/native.rs", """\
use std::sync::{Mutex, OnceLock, PoisonError};
use std::time::{Duration, Instant};
fn memory() -> Option<u64> { None }
#[cfg(not(windows))]
fn resident_bytes() -> Option<u64> {
    horizon_bench::rss_bytes(std::process::id())
}

impl Game<'_> {
    pub(in crate::game) fn smartf3_hud(&mut self, size: [u32; 2]) -> Option<HudBatch> {
        None
    }
}
""") ,
        "frame_graph": write(root, "crates/horizon-client/src/perf_overlay.rs", """\
pub struct FrameGraph { frames: VecDeque<(f32, f32, f32)> }
impl FrameGraph {
    pub fn record(&mut self, frame_ms: f32, cpu_ms: f32, gpu_ms: Option<f32>) {
        let gpu = gpu_ms.unwrap_or_else(|| self.frames.back().map_or(0.0, |f| f.2));
        if self.frames.len() == HISTORY { self.frames.pop_front(); }
        self.frames.push_back((frame_ms, cpu_ms, gpu));
    }
    pub fn draw(&self, mode: Overlay, batch: &mut HudBatch, atlas: &HudAtlas) {
    }
}
""") ,
        "diagnostics": write(root, "crates/horizon-client/src/android/diagnostics.rs", """\
pub fn heartbeat(phase: &str, context: impl FnOnce() -> Value) {
    if let Some(state) = STATE.lock().unwrap().as_mut() {
        state.session["context"] = context();
        let _ = state.sender.try_send(Event::Session(state.session.clone()));
    }
}
#[cfg(test)]
mod tests {
    fn writer_survives_errors_and_heartbeat_is_lazy() {
        assert!(text.contains("before initialization"));
    }
}
""") ,
        "android_main": write(root, "crates/horizon-client/src/android_main.rs", """\
#[unsafe(no_mangle)]
fn android_main(app: AndroidApp) {
    if let Err(error) = diagnostics::initialize(&home, serde_json::json!({})) {
        log::error!("Cannot initialize local diagnostics: {error}");
    }
    if let Ok(vm) = unsafe { jni::JavaVM::from_raw(app.vm_as_ptr().cast()) } {
        secure_store::initialize(vm);
    }
}
""") ,
        "launcher_pages": write(root, "crates/horizon-client/src/android/launcher_pages.rs", """\
"Export ZIP"
"Open Reports"
Action::ExportDiagnostics
Action::OpenReportsFolder
crate::diagnostics::export(&home)
crate::diagnostics::summary(&self.home)
""") ,
    }


def run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(PATCHER), str(root)], capture_output=True, text=True, check=False)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="android5-runtime-metrics-") as temporary:
        root = Path(temporary)
        files = fixture(root)
        first = run(root)
        assert first.returncode == 0, first.stdout + first.stderr
        checked = subprocess.run([sys.executable, str(CHECKER), str(root)], capture_output=True, text=True, check=False)
        assert checked.returncode == 0, checked.stdout + checked.stderr
        patched = {name: path.read_text(encoding="utf-8") for name, path in files.items()}
        second = run(root)
        assert second.returncode == 0, second.stdout + second.stderr
        assert patched == {name: path.read_text(encoding="utf-8") for name, path in files.items()}, "patcher is not idempotent"

    with tempfile.TemporaryDirectory(prefix="android5-runtime-metrics-fail-closed-") as temporary:
        root = Path(temporary)
        files = fixture(root)
        original = {name: path.read_text(encoding="utf-8") for name, path in files.items()}
        broken_game = original["game"].replace("self.draw_debug_overlay(b, safe_size);", "self.draw_debug_overlay(b, wrong_size);")
        files["game"].write_text(broken_game, encoding="utf-8")
        failed = run(root)
        assert failed.returncode != 0, "missing HUD overlay anchor must fail closed"
        expected = dict(original)
        expected["game"] = broken_game
        assert {name: path.read_text(encoding="utf-8") for name, path in files.items()} == expected

    print("PASS: Android runtime metrics patcher is idempotent, fail-closed, and covers FPS/CPU/RAM/uptime/renderer, touch toggle, device diagnostics and periodic metric logs")


if __name__ == "__main__":
    main()
