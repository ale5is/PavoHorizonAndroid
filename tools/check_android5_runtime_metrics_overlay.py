#!/usr/bin/env python3
"""Verify the generated Android default runtime metrics HUD and startup logs."""
from pathlib import Path
import sys


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def read(root: Path, relative: str) -> str:
    path = root / relative
    if not path.is_file():
        raise SystemExit(f"missing Android runtime metrics source: {relative}")
    return path.read_text(encoding="utf-8")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: check_android5_runtime_metrics_overlay.py <patched-horizon-078-root>")
    root = Path(sys.argv[1]).resolve()
    game = read(root, "crates/horizon-client/src/game.rs")
    native = read(root, "crates/horizon-client/src/game/android_bundled/smartf3/native.rs")
    frame_graph = read(root, "crates/horizon-client/src/perf_overlay.rs")

    require("pub fn average_fps(&self) -> Option<f32>" in frame_graph,
            "Android HUD must read FPS from the existing rolling frame history")
    require("mod android5_runtime_metrics_tests" in frame_graph
            and "average_fps_uses_completed_frames_and_handles_empty_history" in frame_graph,
            "FPS calculation must have a regression test for warm-up and changing frame times")
    require("fn cpu_usage_percent() -> Option<f32>" in native
            and '"/proc/self/stat"' in native
            and '"/proc/stat"' in native
            and "system_delta > 0" in native,
            "CPU must be sampled from process and aggregate kernel ticks, not guessed from a CPU model name")
    require("fn total_memory_bytes() -> Option<u64>" in native
            and '"/proc/meminfo"' in native
            and "memory()" in native,
            "RAM HUD must show process RSS and physical-memory capacity")
    require("android_runtime_metrics_overlay" in native
            and 'format!("FPS {fps}")' in native
            and 'format!("CPU {cpu}")' in native
            and 'format!("RAM {ram}")' in native
            and "batch.fill(" in native
            and "batch.text(" in native,
            "Android metrics must be rendered as a visible HUD, not only written to logs")
    require("self.android_runtime_metrics_overlay(&mut batch);" in game
            and "self.android_runtime_metrics_overlay(b);" in game,
            "metrics must stay visible both with SmartF3 and with the ordinary HUD")
    require("ANDROID5_GAME_OPEN" in game and "ANDROID5_WORLD_OPEN" in game,
            "Game initialization and local world entry must emit diagnostic log markers")
    require(game.find("ANDROID5_GAME_OPEN") < game.find("let root = options.resources.clone()")
            and game.find("ANDROID5_WORLD_OPEN") < game.find("openWorldLoadLevelData"),
            "startup log markers must execute at the actual Game/world entry points")

    print("PASS: Android HUD displays rolling FPS, measured app CPU and RSS/total RAM by default; Game/world startup markers are installed")


if __name__ == "__main__":
    main()
