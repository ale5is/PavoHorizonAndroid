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
fn resident_bytes() -> Option<u64> { None }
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
        files["game"].write_text(original["game"].replace("self.draw_debug_overlay(b, safe_size);", "self.draw_debug_overlay(b, wrong_size);"), encoding="utf-8")
        failed = run(root)
        assert failed.returncode != 0, "missing HUD overlay anchor must fail closed"
        assert files["native"].read_text(encoding="utf-8") == original["native"]
        assert files["frame_graph"].read_text(encoding="utf-8") == original["frame_graph"]

    print("PASS: Android runtime metrics patcher is idempotent, fail-closed, and covers FPS/CPU/RAM plus Game-open logs")


if __name__ == "__main__":
    main()
