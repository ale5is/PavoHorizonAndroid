#!/usr/bin/env python3
"""TDD, idempotence and conflict checks for automatic Android Downloads logs."""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import tempfile

SCRIPT = Path(__file__).resolve().parents[1] / "patches/horizon-078/android5-download-logs.py"
SPEC = importlib.util.spec_from_file_location("android5_download_logs", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


def fixture(root: Path) -> None:
    diagnostics = root / "crates/horizon-client/src/android/diagnostics.rs"
    diagnostics.parent.mkdir(parents=True)
    diagnostics.write_text(
        """use std::{fs::{self, File}, io::{self, Write}, path::{Path, PathBuf}, sync::mpsc};
use serde_json::Value;
static DROPPED_SESSION_UPDATES: AtomicU64 = AtomicU64::new(0);
enum Event {
    Log(String),
    Session(Value),
    Flush(mpsc::SyncSender<()>),
}
fn worker(dir: PathBuf, receiver: mpsc::Receiver<Event>) {
    std::thread::spawn(move || {
            let mut log = File::create(dir.join("diagnostic.log")).ok();
            let mut size = 0u64;
            for event in receiver {
                match event {
                    Event::Log(line) => {
                        let line = redact(&line);
                        if let Some(file) = log.as_mut() {
                            let _ = writeln!(file, "{line}");
                        }
                        size += line.len() as u64 + 1;
                    }
                    Event::Session(mut value) => {
                        value["memory"] = memory();
                        let _ = atomic_json(&dir.join("current-session.json"), &value);
                    }
                    Event::Flush(done) => {
                        if let Some(file) = log.as_mut() {
                            let _ = file.flush();
                        }
                        let _ = done.send(());
                    }
                }
            }
    });
}
/// Called by the logger; never waits for disk, the state lock or a full queue.
pub fn log_line() {}
pub fn record_error(error: &str) {
    if let Some(state) = STATE.lock().unwrap().as_mut() {
        state.session["last_handled_error"] =
            redact(&error.chars().take(4096).collect::<String>()).into();
        state.session["error_ms"] = timestamp().into();
        queue_session(&state.sender, &mut state.session);
    }
}
fn record_operation_details(phase: &str, operation: &str, chain: Vec<String>) {
    if let Some(state) = STATE.lock().unwrap().as_mut() {
        state.session["last_error_chain"] = json!(chain);
        state.session["error_ms"] = timestamp().into();
        queue_session(&state.sender, &mut state.session);
    }
}
""",
        encoding="utf-8",
    )
    gallery = root / "crates/horizon-client/src/android/gallery.rs"
    gallery.write_text(
        """use jni::{objects::{JObject, JValue}};
use std::path::PathBuf;
static PERMISSION_PENDING: AtomicBool = AtomicBool::new(false);
""",
        encoding="utf-8",
    )
    android_main = root / "crates/horizon-client/src/android_main.rs"
    android_main.parent.mkdir(parents=True, exist_ok=True)
    android_main.write_text(
        """fn android_main(app: AndroidApp) {
    APP.with(|slot| *slot.borrow_mut() = Some(app));
}
""",
        encoding="utf-8",
    )
    manifest = root / "packaging/android/AndroidManifest.xml"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(
        '<uses-permission android:name="android.permission.WRITE_EXTERNAL_STORAGE" android:maxSdkVersion="28" />\n',
        encoding="utf-8",
    )


def verify(root: Path) -> None:
    MODULE.apply(root)
    paths = [
        root / "crates/horizon-client/src/android/diagnostics.rs",
        root / "crates/horizon-client/src/android/gallery.rs",
        root / "crates/horizon-client/src/android_main.rs",
    ]
    before = {path: path.read_bytes() for path in paths}
    MODULE.apply(root)
    after = {path: path.read_bytes() for path in paths}
    assert before == after, "Downloads logging patch is not idempotent"
    diagnostics = paths[0].read_text(encoding="utf-8")
    gallery = paths[1].read_text(encoding="utf-8")
    main = paths[2].read_text(encoding="utf-8")
    assert "Event::Downloads(folder)" in diagnostics
    assert "diagnostic-previous.log" in diagnostics
    assert "previous-diagnostic.log" in diagnostics
    assert "previous-session.json" in diagnostics
    assert "sync_data()" in diagnostics
    assert "{phase}/{operation}: {message}" in diagnostics
    assert "Downloads diagnostics setup" in diagnostics
    assert "sender.send(Event::Downloads(dir))" in diagnostics
    assert "current-session.json" in diagnostics
    assert "pub fn downloads_log_directory()" in gallery
    assert "std::result::Result<PathBuf, String>" in gallery
    assert "if sdk != 22" in gallery
    assert "diagnostics::set_downloads_dir(directory)" in main
    assert "WRITE_EXTERNAL_STORAGE" in (root / "packaging/android/AndroidManifest.xml").read_text(encoding="utf-8")
    rustfmt = shutil.which("rustfmt")
    if rustfmt:
        for path in paths:
            subprocess.run(
                [rustfmt, "--emit", "stdout", "--edition", "2024", "--config", "skip_children=true", str(path)],
                check=True,
                stdout=subprocess.DEVNULL,
            )


def run() -> None:
    workflow = (SCRIPT.parents[2] / ".github/workflows/pavohorizon-078-android22-diagnostic.yml").read_text(encoding="utf-8")
    metrics_at = workflow.index("- name: Show Android FPS CPU RAM uptime and renderer diagnostics in Game")
    mirror_at = workflow.index("- name: Mirror Android 5 diagnostics automatically to Downloads")
    live_gate_at = workflow.index("- name: Check live GLES2 integration readiness", mirror_at)
    assert metrics_at < mirror_at < live_gate_at, "Downloads mirroring must run after diagnostics initialization and before the live GLES2 gate"
    assert 'android5-download-logs.py "$RUNNER_TEMP/horizon-078"' in workflow
    assert "test_android5_download_logs_patcher.py \"$RUNNER_TEMP/horizon-078\"" in workflow

    with tempfile.TemporaryDirectory(prefix="pavo-download-logs-") as temporary:
        root = Path(temporary)
        fixture(root)
        verify(root)

    with tempfile.TemporaryDirectory(prefix="pavo-download-logs-conflict-") as temporary:
        root = Path(temporary)
        fixture(root)
        path = root / "crates/horizon-client/src/android/gallery.rs"
        path.write_text(path.read_text(encoding="utf-8").replace(
            "static PERMISSION_PENDING: AtomicBool = AtomicBool::new(false);",
            "static PERMISSION_PENDING: AtomicBool = AtomicBool::new(true);",
        ), encoding="utf-8")
        try:
            MODULE.apply(root)
        except SystemExit:
            pass
        else:
            raise AssertionError("unknown gallery source must fail closed")


if __name__ == "__main__":
    run()
    print("Android 5 automatic Downloads logging patcher TDD and idempotence: PASS")
