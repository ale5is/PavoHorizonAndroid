#!/usr/bin/env python3
"""Install the default Android CPU/RAM/FPS HUD and game-open diagnostics."""
from pathlib import Path
import sys


def once(source: str, old: str, new: str, label: str) -> str:
    if new in source:
        return source
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected one source anchor, found {count}")
    return source.replace(old, new, 1)


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: android5-runtime-metrics-overlay.py <patched-horizon-078-root>")
    root = Path(sys.argv[1]).resolve()
    paths = {
        "game": root / "crates/horizon-client/src/game.rs",
        "native": root / "crates/horizon-client/src/game/android_bundled/smartf3/native.rs",
        "frame_graph": root / "crates/horizon-client/src/perf_overlay.rs",
    }
    missing = [str(path.relative_to(root)) for path in paths.values() if not path.is_file()]
    if missing:
        raise SystemExit("Android runtime metrics require the generated Game/SmartF3 tree; missing: " + ", ".join(missing))
    source = {name: path.read_text(encoding="utf-8") for name, path in paths.items()}

    source["frame_graph"] = once(
        source["frame_graph"],
        "    pub fn draw(&self, mode: Overlay, batch: &mut HudBatch, atlas: &HudAtlas) {\n",
        """    /// Average completed-frame rate, independent of the optional graph setting.
    pub fn average_fps(&self) -> Option<f32> {
        if self.frames.is_empty() { return None; }
        let frame_ms = self.frames.iter().map(|frame| frame.0).sum::<f32>() / self.frames.len() as f32;
        (frame_ms.is_finite() && frame_ms > 0.0).then_some(1000.0 / frame_ms)
    }
    pub fn draw(&self, mode: Overlay, batch: &mut HudBatch, atlas: &HudAtlas) {
""",
        "expose the existing rolling frame history for the always-on Android FPS indicator",
    )
    fps_tests = """
#[cfg(test)]
mod android5_runtime_metrics_tests {
    use super::FrameGraph;

    #[test]
    fn average_fps_uses_completed_frames_and_handles_empty_history() {
        let mut graph = FrameGraph::default();
        assert_eq!(graph.average_fps(), None);
        graph.record(16.0, 3.0, None);
        assert!((graph.average_fps().unwrap() - 62.5).abs() < 0.01);
        graph.record(32.0, 4.0, None);
        assert!((graph.average_fps().unwrap() - (1000.0 / 24.0)).abs() < 0.01);
    }
}
"""
    if "mod android5_runtime_metrics_tests" not in source["frame_graph"]:
        source["frame_graph"] += fps_tests

    cpu_helpers = """#[derive(Clone, Copy)]
struct CpuUsageSample {
    at: Instant,
    process_ticks: u64,
    system_ticks: u64,
    percent: Option<f32>,
}
static CPU_USAGE: Mutex<Option<CpuUsageSample>> = Mutex::new(None);
static TOTAL_MEMORY: OnceLock<Option<u64>> = OnceLock::new();

fn cpu_usage_percent() -> Option<f32> {
    let process = std::fs::read_to_string("/proc/self/stat").ok()?;
    let fields: Vec<_> = process.rsplit_once(')')?.1.split_whitespace().collect();
    let process_ticks = fields
        .get(11)?
        .parse::<u64>()
        .ok()?
        .saturating_add(fields.get(12)?.parse::<u64>().ok()?);
    let system = std::fs::read_to_string("/proc/stat").ok()?;
    let mut lines = system.lines();
    let total = lines
        .next()?
        .strip_prefix("cpu ")?
        .split_whitespace()
        .take(8)
        .map(str::parse::<u64>)
        .collect::<Result<Vec<_>, _>>()
        .ok()?
        .into_iter()
        .sum::<u64>();
    let cores = lines
        .filter(|line| {
            line.strip_prefix("cpu")
                .and_then(|name| name.chars().next())
                .is_some_and(|digit| digit.is_ascii_digit())
        })
        .count()
        .max(1) as f32;
    let now = Instant::now();
    let mut previous = CPU_USAGE.lock().unwrap_or_else(PoisonError::into_inner);
    if let Some(sample) = previous.as_ref() {
        if sample.at.elapsed() < Duration::from_secs(1) {
            return sample.percent;
        }
    }
    let percent = previous.as_ref().and_then(|sample| {
        let process_delta = process_ticks.checked_sub(sample.process_ticks)?;
        let system_delta = total.checked_sub(sample.system_ticks)?;
        (system_delta > 0).then_some(
            (process_delta as f32 / system_delta as f32 * cores * 100.0).clamp(0.0, cores * 100.0),
        )
    });
    *previous = Some(CpuUsageSample {
        at: now,
        process_ticks,
        system_ticks: total,
        percent,
    });
    percent
}

fn total_memory_bytes() -> Option<u64> {
    *TOTAL_MEMORY.get_or_init(|| {
        let info = std::fs::read_to_string("/proc/meminfo").ok()?;
        let kib = info.lines().find_map(|line| {
            let value = line
                .strip_prefix("MemTotal:")?
                .split_whitespace()
                .next()?
                .parse::<u64>()
                .ok()?;
            Some(value)
        })?;
        kib.checked_mul(1024)
    })
}

"""
    source["native"] = once(
        source["native"],
        """#[cfg(not(windows))]
fn resident_bytes() -> Option<u64> {
    horizon_bench::rss_bytes(std::process::id())
}

impl Game<'_> {
""",
        """#[cfg(not(windows))]
fn resident_bytes() -> Option<u64> {
    horizon_bench::rss_bytes(std::process::id())
}

""" + cpu_helpers + """impl Game<'_> {
""",
        "add bounded /proc CPU and physical-memory sampling beside the existing asynchronous RSS sampler",
    )
    overlay_method = """    /// Small, always-visible Android test HUD; memory reads are cached off-thread.
    pub(in crate::game) fn android_runtime_metrics_overlay(&self, batch: &mut HudBatch) {
        let atlas = &self.gui.atlas;
        let fps = self
            .frame_graph
            .average_fps()
            .map_or_else(|| "--".to_owned(), |value| format!("{value:.0}"));
        let cpu =
            cpu_usage_percent().map_or_else(|| "--".to_owned(), |value| format!("{value:.0}%"));
        let ram = match (memory(), total_memory_bytes()) {
            (Some(used), Some(total)) => format!(
                "{:.0}/{:.0} MB",
                used as f64 / 1_048_576.0,
                total as f64 / 1_048_576.0
            ),
            (Some(used), None) => format!("{:.0} MB", used as f64 / 1_048_576.0),
            _ => "--".to_owned(),
        };
        let lines = [
            format!("FPS {fps}"),
            format!("CPU {cpu}"),
            format!("RAM {ram}"),
        ];
        let width = lines
            .iter()
            .map(|line| atlas.font.width(line))
            .fold(0.0f32, f32::max)
            + 10.0;
        let x = (batch.width - width - 2.0).max(2.0);
        batch.fill(
            atlas,
            x,
            2.0,
            width,
            34.0,
            horizon_client::hud::rgba(0, 0, 0, 176),
        );
        for (index, line) in lines.iter().enumerate() {
            batch.text(
                atlas,
                line,
                x + 4.0,
                4.0 + index as f32 * 10.0,
                horizon_client::hud::rgba(245, 245, 245, 255),
                true,
            );
        }
    }

"""
    source["native"] = once(
        source["native"],
        """    pub(in crate::game) fn smartf3_hud(&mut self, size: [u32; 2]) -> Option<HudBatch> {
""",
        overlay_method + """    pub(in crate::game) fn smartf3_hud(&mut self, size: [u32; 2]) -> Option<HudBatch> {
""",
        "add default CPU/RAM/FPS overlay renderer to the Android Game adapter",
    )

    source["game"] = once(
        source["game"],
        """        if let Some(batch) = self.smartf3_hud(size) {
            return batch;
        }
""",
        """        if let Some(mut batch) = self.smartf3_hud(size) {
            #[cfg(target_os = "android")]
            self.android_runtime_metrics_overlay(&mut batch);
            return batch;
        }
""",
        "show runtime metrics even when SmartF3 replaces the vanilla debug HUD",
    )
    source["game"] = once(
        source["game"],
        """            self.draw_debug_overlay(b, safe_size);
            self.frame_graph
""",
        """            self.draw_debug_overlay(b, safe_size);
            #[cfg(target_os = "android")]
            self.android_runtime_metrics_overlay(b);
            self.frame_graph
""",
        "draw runtime metrics over normal Android menus and gameplay",
    )
    source["game"] = once(
        source["game"],
        """    ) -> Result<Self> {
        let root = options.resources.clone();
""",
        """    ) -> Result<Self> {
        #[cfg(target_os = "android")]
        log::info!("ANDROID5_GAME_OPEN: Horizon Game initialized; CPU/RAM/FPS HUD enabled");
        let root = options.resources.clone();
""",
        "log Android Game initialization for emulator test sessions",
    )
    source["game"] = once(
        source["game"],
        """    ) -> Result<()> {
        // openWorldLoadLevelData: an existing world whose level data does not read opens
""",
        """    ) -> Result<()> {
        #[cfg(target_os = "android")]
        log::info!("ANDROID5_WORLD_OPEN: local world entry requested");
        // openWorldLoadLevelData: an existing world whose level data does not read opens
""",
        "log local world-open entry without recording world names or paths",
    )

    for name, content in source.items():
        paths[name].write_text(content, encoding="utf-8")
    print("Installed the default Android CPU/RAM/FPS HUD and Game/world-open diagnostic markers.")


if __name__ == "__main__":
    main()
