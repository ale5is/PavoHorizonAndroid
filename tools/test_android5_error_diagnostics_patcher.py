#!/usr/bin/env python3
"""Verify diagnostics patch idempotence and its Android event-loop integration hunk."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "patches/horizon-078/android5-error-diagnostics.py"
PATCH = SCRIPT.with_suffix(".patch")
SPEC = importlib.util.spec_from_file_location("android5_error_diagnostics", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


def test_android_main_hunk_accepts_generated_event_loop_shapes() -> None:
    patch_text = PATCH.read_text(encoding="utf-8")
    start = patch_text.index("diff --git a/crates/horizon-client/src/android_main.rs")
    end = patch_text.find("\ndiff --git ", start + 1)
    section = patch_text[start:] if end < 0 else patch_text[start:end]
    if ".and_then(|events| events.run_app(&mut launcher)" in section:
        raise AssertionError("android_main diagnostics hunk must not depend on a pre-bootstrap event-loop shape")
    if "if let Err(error) = result {" not in section:
        raise AssertionError("android_main diagnostics hunk must anchor to the stable result handler")

    variants = (
        """    let result = android_event_loop()
        .and_then(|events| events.run_app(&mut launcher));
    if let Err(error) = result {
        log::error!("Horizon: {error}");
        diagnostics::record_error(&error.to_string());
        horizon_client::crash::report_error(&home, "client", &*error);
        let _ = std::fs::write(home.join("android-error.txt"), error.to_string());
    }
    // Winit permits one EventLoop per process. NativeActivity otherwise keeps
    // this process cached after Quit, making the next launch fail. run_app's
""",
        """    let result = android_event_loop()
        .and_then(|events| {
            if home.join(".pavo-gles2-probe").is_file() {
                let mut probe = gles2_probe::Probe::default();
                events.run_app(&mut probe)
            } else {
                let mut launcher = launcher::Launcher::new(home.clone());
                events.run_app(&mut launcher)
            }
        });
    if let Err(error) = result {
        log::error!("Horizon: {error}");
        diagnostics::record_error(&error.to_string());
        horizon_client::crash::report_error(&home, "client", &*error);
        let _ = std::fs::write(home.join("android-error.txt"), error.to_string());
    }
    // Winit permits one EventLoop per process. NativeActivity otherwise keeps
    // this process cached after Quit, making the next launch fail. run_app's
""",
    )
    with tempfile.TemporaryDirectory(prefix="pavo-diagnostics-hunk-") as temporary:
        root = Path(temporary)
        relative = Path("crates/horizon-client/src/android_main.rs")
        target = root / relative
        target.parent.mkdir(parents=True)
        for index, source in enumerate(variants):
            prefix = "\n".join(f"// fixture padding {line}" for line in range(1, 275)) + "\n"
            target.write_text(prefix + source, encoding="utf-8")
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".patch", delete=False) as handle:
                handle.write(section + "\n")
                patch_file = Path(handle.name)
            try:
                subprocess.run(
                    ["git", "apply", "--check", "--whitespace=error", str(patch_file)],
                    cwd=root,
                    check=True,
                    capture_output=True,
                    text=True,
                )
                subprocess.run(
                    ["git", "apply", "--whitespace=error", str(patch_file)],
                    cwd=root,
                    check=True,
                    capture_output=True,
                    text=True,
                )
            finally:
                patch_file.unlink(missing_ok=True)
            applied = target.read_text(encoding="utf-8")
            if "diagnostics::error_report(&message)" not in applied:
                raise AssertionError(f"diagnostics hunk did not apply to event-loop variant {index}")




def test_session_queue_is_nonblocking() -> None:
    patch_text = PATCH.read_text(encoding="utf-8")
    start = patch_text.index("diff --git a/crates/horizon-client/src/android/diagnostics.rs")
    end = patch_text.find("\ndiff --git ", start + 1)
    section = patch_text[start:] if end < 0 else patch_text[start:end]
    if "state.sender.send(Event::Session" in section:
        raise AssertionError("diagnostic session events must never use blocking send")
    if "sender.try_send(Event::Session(session.clone()))" not in section:
        raise AssertionError("diagnostic session queue must use try_send")
    if "DROPPED_SESSION_UPDATES.fetch_add(1, Ordering::Relaxed)" not in section:
        raise AssertionError("dropped diagnostic session updates must be counted")
    if "full_sender" not in section:
        raise AssertionError("diagnostics patch must include a saturated-queue regression test")

def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_android5_error_diagnostics_patcher.py SOURCE_ROOT")
    root = Path(sys.argv[1]).resolve()
    paths = [root / relative for relative in MODULE.MARKERS]
    before = {path: path.read_bytes() for path in paths}
    assert MODULE.apply(root) is False, "second patcher run must be a no-op"
    after = {path: path.read_bytes() for path in paths}
    assert before == after, "second patcher run changed source bytes"
    test_android_main_hunk_accepts_generated_event_loop_shapes()
    test_session_queue_is_nonblocking()
    print("Android 5 error-diagnostics patcher idempotence and event-loop integration: PASS")


if __name__ == "__main__":
    main()
