#!/usr/bin/env python3
"""Install the Android performance HUD, touch toggle and persistent runtime diagnostics."""
from pathlib import Path
import sys


def once(source: str, old: str, new: str, label: str) -> str:
    if new in source:
        return source
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected one source anchor, found {count}")
    return source.replace(old, new, 1)


def replace_region(source: str, start: str, end: str, replacement: str, label: str) -> str:
    if replacement in source:
        return source
    if source.count(start) != 1 or source.count(end) != 1:
        raise SystemExit(f"{label}: expected unique region anchors")
    first = source.index(start)
    last = source.index(end, first)
    if last <= first:
        raise SystemExit(f"{label}: region anchors are out of order")
    return source[:first] + replacement + source[last:]


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: android5-runtime-metrics-overlay.py <patched-horizon-078-root>")
    root = Path(sys.argv[1]).resolve()
    paths = {
        "game": root / "crates/horizon-client/src/game.rs",
        "native": root / "crates/horizon-client/src/game/android_bundled/smartf3/native.rs",
        "frame_graph": root / "crates/horizon-client/src/perf_overlay.rs",
        "diagnostics": root / "crates/horizon-client/src/android/diagnostics.rs",
        "android_main": root / "crates/horizon-client/src/android_main.rs",
    }
    missing = [str(path.relative_to(root)) for path in paths.values() if not path.is_file()]
    if missing:
        raise SystemExit("Android runtime metrics require the generated Game/SmartF3 tree; missing: " + ", ".join(missing))
    source = {name: path.read_text(encoding="utf-8") for name, path in paths.items()}

    source["diagnostics"] = once(
        source["diagnostics"],
        """        state.session["context"] = context();
        let _ = state.sender.try_send(Event::Session(state.session.clone()));
""",
        """        state.session["context"] = context();
        let snapshot = state.session.clone();
        let _ = state.sender.try_send(Event::Session(snapshot.clone()));
        let record = serde_json::json!({
            "device": snapshot["device"].clone(),
            "phase": snapshot["phase"].clone(),
            "updated_ms": snapshot["updated_ms"].clone(),
            "context": snapshot["context"].clone(),
        });
        let record = serde_json::to_string(&record).unwrap_or_else(|_| "{}".into());
        if state.sender.try_send(Event::Log(format!("ANDROID5_METRICS {record}"))).is_err() {
            DROPPED_LOGS.fetch_add(1, Ordering::Relaxed);
        }
""",
        "append bounded periodic session metrics to the persistent diagnostic log",
    )
    source["diagnostics"] = once(
        source["diagnostics"],
        '        assert!(text.contains("before initialization"));\n',
        '        assert!(text.contains("before initialization"));\n        assert!(text.contains("ANDROID5_METRICS"));\n        assert!(text.contains("Vulkan"));\n',
        "verify periodic metric heartbeats are retained in diagnostic.log",
    )

    device_info_helper = """fn android_device_diagnostics(vm: &jni::JavaVM) -> serde_json::Value {
    use jni::objects::JString;
    let mut device = serde_json::json!({
        "abi": std::env::consts::ARCH,
        "target_os": "android",
    });
    let Ok(mut env) = vm.get_env() else { return device; };
    match env.get_static_field("android/os/Build$VERSION", "SDK_INT", "I").and_then(|v| v.i()) {
        Ok(value) => device["sdk"] = value.into(),
        Err(_) => { let _ = env.exception_clear(); }
    }
    for (field, key, class) in [
        ("RELEASE", "release", "android/os/Build$VERSION"),
        ("MANUFACTURER", "manufacturer", "android/os/Build"),
        ("MODEL", "model", "android/os/Build"),
        ("HARDWARE", "hardware", "android/os/Build"),
        ("BRAND", "brand", "android/os/Build"),
        ("DEVICE", "device", "android/os/Build"),
        ("CPU_ABI", "cpu_abi", "android/os/Build"),
        ("CPU_ABI2", "cpu_abi2", "android/os/Build"),
    ] {
        let object = match env.get_static_field(class, field, "Ljava/lang/String;").and_then(|v| v.l()) {
            Ok(object) => object,
            Err(_) => { let _ = env.exception_clear(); continue; }
        };
        if object.is_null() { continue; }
        match env.get_string(&JString::from(object)) {
            Ok(value) => device[key] = value.to_string_lossy().into_owned().into(),
            Err(_) => { let _ = env.exception_clear(); }
        }
    }
    device
}

"""
    source["android_main"] = once(
        source["android_main"],
        "#[unsafe(no_mangle)]\nfn android_main(app: AndroidApp) {\n",
        device_info_helper + "#[unsafe(no_mangle)]\nfn android_main(app: AndroidApp) {\n",
        "collect privacy-safe Android Build and ABI details for the diagnostic session",
    )
    source["android_main"] = once(
        source["android_main"],
        """    if let Err(error) = diagnostics::initialize(&home, serde_json::json!({})) {
        log::error!("Cannot initialize local diagnostics: {error}");
    }
    if let Ok(vm) = unsafe { jni::JavaVM::from_raw(app.vm_as_ptr().cast()) } {
        secure_store::initialize(vm);
    }
""",
        """    let vm = unsafe { jni::JavaVM::from_raw(app.vm_as_ptr().cast()) }.ok();
    let device = vm.as_ref().map(android_device_diagnostics).unwrap_or_else(|| serde_json::json!({
        "abi": std::env::consts::ARCH,
        "target_os": "android",
    }));
    if let Err(error) = diagnostics::initialize(&home, device) {
        log::error!("Cannot initialize local diagnostics: {error}");
    }
    if let Some(vm) = vm {
        secure_store::initialize(vm);
    }
""",
        "initialize diagnostics with device/API/ABI details before handing the Java VM to secure storage",
    )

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

    if "ANDROID_METRICS_VISIBLE" not in source["native"]:
        source["native"] = once(
            source["native"],
            "use std::sync::{Mutex, OnceLock, PoisonError};\nuse std::time::{Duration, Instant};\n",
            "use std::{\n    sync::{\n        atomic::{AtomicBool, Ordering},\n        Mutex, OnceLock, PoisonError,\n    },\n    time::{Duration, Instant},\n};\nstatic ANDROID_METRICS_VISIBLE: AtomicBool = AtomicBool::new(true);\n",
            "add an atomic show/hide state for the Android metrics HUD",
        )
    cpu_function = """fn cpu_usage_percent() -> Option<f32> {
    let now = Instant::now();
    let mut previous = CPU_USAGE.lock().unwrap_or_else(PoisonError::into_inner);
    if let Some(sample) = previous.as_ref() {
        if sample.at.elapsed() < Duration::from_secs(1) {
            return sample.percent;
        }
    }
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
"""
    if "fn cpu_usage_percent() -> Option<f32> {" in source["native"]:
        source["native"] = replace_region(
            source["native"],
            "fn cpu_usage_percent() -> Option<f32> {",
            "\nfn total_memory_bytes()",
            cpu_function,
            "cache process-CPU samples before reading procfs on each rendered frame",
        )
    else:
        cpu_helpers = """#[derive(Clone, Copy)]
struct CpuUsageSample {
    at: Instant,
    process_ticks: u64,
    system_ticks: u64,
    percent: Option<f32>,
}
static CPU_USAGE: Mutex<Option<CpuUsageSample>> = Mutex::new(None);
static TOTAL_MEMORY: OnceLock<Option<u64>> = OnceLock::new();

""" + cpu_function + """

fn total_memory_bytes() -> Option<u64> {
    *TOTAL_MEMORY.get_or_init(|| {
        let info = std::fs::read_to_string("/proc/meminfo").ok()?;
        let kib = info.lines().find_map(|line| {
            Some(line.strip_prefix("MemTotal:")?.split_whitespace().next()?.parse::<u64>().ok()?)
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

""" + cpu_helpers + "impl Game<'_> {\n",
            "install bounded CPU and total-RAM samplers before the Android HUD methods",
        )
    overlay_method = """    pub(in crate::game) fn android_runtime_metrics_toggle(&self) {
        ANDROID_METRICS_VISIBLE.fetch_xor(true, Ordering::Relaxed);
    }

    /// Always-on, bounded Android test HUD; the small top-right pill remains as its toggle.
    pub(in crate::game) fn android_runtime_metrics_overlay(&self, batch: &mut HudBatch) {
        if self.screen != Screen::Playing || self.title.is_some() {
            return;
        }
        let fps_value = self.frame_graph.average_fps();
        let cpu_value = cpu_usage_percent();
        let rss_bytes = memory();
        let total_bytes = total_memory_bytes();
        let uptime = self.started.elapsed();
        let renderer_status = self.game_backend().map_or_else(
            || "unavailable".to_owned(),
            |backend| backend.backend_name(),
        );
        #[cfg(target_os = "android")]
        crate::diagnostics::heartbeat("game", || {
            serde_json::json!({
                "uptime_seconds": uptime.as_secs(),
                "fps": fps_value,
                "cpu_percent": cpu_value,
                "rss_bytes": rss_bytes,
                "total_memory_bytes": total_bytes,
                "renderer": renderer_status,
            })
        });

        let atlas = &self.gui.atlas;
        let visible = ANDROID_METRICS_VISIBLE.load(Ordering::Relaxed);
        let toggle = if visible { "HIDE" } else { "METRICS" };
        let toggle_width = atlas.font.width(toggle) + 8.0;
        let toggle_x = (batch.width - toggle_width - 2.0).max(2.0);
        batch.fill(
            atlas,
            toggle_x,
            2.0,
            toggle_width,
            10.0,
            horizon_client::hud::rgba(0, 0, 0, 208),
        );
        batch.text(
            atlas,
            toggle,
            toggle_x + 4.0,
            3.0,
            horizon_client::hud::rgba(245, 245, 245, 255),
            true,
        );
        if !visible {
            return;
        }

        let fps = fps_value.map_or_else(|| "--".to_owned(), |value| format!("{value:.0}"));
        let cpu = cpu_value.map_or_else(|| "--".to_owned(), |value| format!("{value:.0}%"));
        let ram = match (rss_bytes, total_bytes) {
            (Some(used), Some(total)) => format!(
                "{:.0}/{:.0} MB",
                used as f64 / 1_048_576.0,
                total as f64 / 1_048_576.0
            ),
            (Some(used), None) => format!("{:.0} MB", used as f64 / 1_048_576.0),
            _ => "--".to_owned(),
        };
        let uptime_text = format!(
            "{:02}:{:02}:{:02}",
            uptime.as_secs() / 3600,
            (uptime.as_secs() / 60) % 60,
            uptime.as_secs() % 60,
        );
        let lines = [
            format!("FPS {fps}"),
            format!("CPU {cpu}"),
            format!("RAM {ram}"),
            format!("UPTIME {uptime_text}"),
            format!("RENDERER {renderer_status}"),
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
            14.0,
            width,
            54.0,
            horizon_client::hud::rgba(0, 0, 0, 176),
        );
        for (index, line) in lines.iter().enumerate() {
            batch.text(
                atlas,
                line,
                x + 4.0,
                16.0 + index as f32 * 10.0,
                horizon_client::hud::rgba(245, 245, 245, 255),
                true,
            );
        }
    }

"""
    old_overlay = "    /// Small, always-visible Android test HUD"
    if old_overlay in source["native"]:
        source["native"] = replace_region(
            source["native"],
            old_overlay,
            "    pub(in crate::game) fn smartf3_hud(&mut self, size: [u32; 2]) -> Option<HudBatch> {",
            overlay_method,
            "extend the existing Android HUD with uptime, active renderer, heartbeat and touch toggle",
        )
    else:
        source["native"] = once(
            source["native"],
            "    pub(in crate::game) fn smartf3_hud(&mut self, size: [u32; 2]) -> Option<HudBatch> {",
            overlay_method + "    pub(in crate::game) fn smartf3_hud(&mut self, size: [u32; 2]) -> Option<HudBatch> {",
            "install the Android metrics HUD before the existing SmartF3 HUD",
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
        """            let overlay_point = [
                touch.location.x as f32 / size.width.max(1) as f32,
                touch.location.y as f32 / size.height.max(1) as f32,
            ];
            let in_menu = self.pad_in_menu();
            let waiting_for_key = self.screen == Screen::Options && self.options_waiting_for_key();
""",
        """            let overlay_point = [
                touch.location.x as f32 / size.width.max(1) as f32,
                touch.location.y as f32 / size.height.max(1) as f32,
            ];
            let in_menu = self.pad_in_menu();
            if self.screen == Screen::Playing
                && self.title.is_none()
                && touch.phase == TouchPhase::Started
                && overlay_point[0] >= 0.88
                && overlay_point[1] <= 0.06
            {
                self.android_runtime_metrics_toggle();
                self.audio.play_button_click();
                self.pad.touch.ignore(touch.id);
                return;
            }
            let waiting_for_key = self.screen == Screen::Options && self.options_waiting_for_key();
""",
        "add a visible touch toggle for the Android metrics HUD without consuming world controls elsewhere",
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

    source["diagnostics"] = once(
        source["diagnostics"],
        """        state.session["context"] = context();
        let _ = state.sender.try_send(Event::Session(state.session.clone()));
""",
        """        state.session["context"] = context();
        let snapshot = state.session.clone();
        let _ = state.sender.try_send(Event::Session(snapshot.clone()));
        let record = serde_json::json!({
            "device": snapshot["device"].clone(),
            "phase": snapshot["phase"].clone(),
            "updated_ms": snapshot["updated_ms"].clone(),
            "context": snapshot["context"].clone(),
        });
        let record = serde_json::to_string(&record).unwrap_or_else(|_| "{}".into());
        if state.sender.try_send(Event::Log(format!("ANDROID5_METRICS {record}"))).is_err() {
            DROPPED_LOGS.fetch_add(1, Ordering::Relaxed);
        }
""",
        "append bounded periodic session metrics to the persistent diagnostic log",
    )
    source["diagnostics"] = once(
        source["diagnostics"],
        '        assert!(text.contains("before initialization"));\n',
        '        assert!(text.contains("before initialization"));\n        assert!(text.contains("ANDROID5_METRICS"));\n        assert!(text.contains("Vulkan"));\n',
        "verify periodic metric heartbeats are retained in diagnostic.log",
    )

    device_info_helper = """fn android_device_diagnostics(vm: &jni::JavaVM) -> serde_json::Value {
    use jni::objects::JString;
    let mut device = serde_json::json!({
        "abi": std::env::consts::ARCH,
        "target_os": "android",
    });
    let Ok(mut env) = vm.get_env() else { return device; };
    match env.get_static_field("android/os/Build$VERSION", "SDK_INT", "I").and_then(|v| v.i()) {
        Ok(value) => device["sdk"] = value.into(),
        Err(_) => { let _ = env.exception_clear(); }
    }
    for (field, key, class) in [
        ("RELEASE", "release", "android/os/Build$VERSION"),
        ("MANUFACTURER", "manufacturer", "android/os/Build"),
        ("MODEL", "model", "android/os/Build"),
        ("HARDWARE", "hardware", "android/os/Build"),
        ("BRAND", "brand", "android/os/Build"),
        ("DEVICE", "device", "android/os/Build"),
        ("CPU_ABI", "cpu_abi", "android/os/Build"),
        ("CPU_ABI2", "cpu_abi2", "android/os/Build"),
    ] {
        let object = match env.get_static_field(class, field, "Ljava/lang/String;").and_then(|v| v.l()) {
            Ok(object) => object,
            Err(_) => { let _ = env.exception_clear(); continue; }
        };
        if object.is_null() { continue; }
        match env.get_string(&JString::from(object)) {
            Ok(value) => device[key] = value.to_string_lossy().into_owned().into(),
            Err(_) => { let _ = env.exception_clear(); }
        }
    }
    device
}

"""
    source["android_main"] = once(
        source["android_main"],
        "#[unsafe(no_mangle)]\nfn android_main(app: AndroidApp) {\n",
        device_info_helper + "#[unsafe(no_mangle)]\nfn android_main(app: AndroidApp) {\n",
        "collect privacy-safe Android Build and ABI details for the diagnostic session",
    )
    source["android_main"] = once(
        source["android_main"],
        """    if let Err(error) = diagnostics::initialize(&home, serde_json::json!({})) {
        log::error!("Cannot initialize local diagnostics: {error}");
    }
    if let Ok(vm) = unsafe { jni::JavaVM::from_raw(app.vm_as_ptr().cast()) } {
        secure_store::initialize(vm);
    }
""",
        """    let vm = unsafe { jni::JavaVM::from_raw(app.vm_as_ptr().cast()) }.ok();
    let device = vm.as_ref().map(android_device_diagnostics).unwrap_or_else(|| serde_json::json!({
        "abi": std::env::consts::ARCH,
        "target_os": "android",
    }));
    if let Err(error) = diagnostics::initialize(&home, device) {
        log::error!("Cannot initialize local diagnostics: {error}");
    }
    if let Some(vm) = vm {
        secure_store::initialize(vm);
    }
""",
        "initialize diagnostics with device/API/ABI details before handing the Java VM to secure storage",
    )

    for name, content in source.items():
        paths[name].write_text(content, encoding="utf-8")
    print("Installed the Android FPS/CPU/RAM/uptime/renderer HUD, touch toggle, periodic diagnostic metrics and device metadata.")


if __name__ == "__main__":
    main()
