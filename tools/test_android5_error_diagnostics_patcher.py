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
            target.write_bytes((prefix + source).encode("utf-8"))
            with tempfile.NamedTemporaryFile("wb", suffix=".patch", delete=False) as handle:
                handle.write((section + "\n").encode("utf-8"))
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





def test_patch_hunks_are_ordered_and_non_overlapping() -> None:
    import re

    current_file = None
    previous = None
    for line_number, line in enumerate(PATCH.read_text(encoding="utf-8").splitlines(), 1):
        if line.startswith("diff --git "):
            current_file = line
            previous = None
            continue
        match = re.match(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
        if not match:
            continue
        old_start, old_count, new_start, new_count = match.groups()
        old_start, new_start = int(old_start), int(new_start)
        old_count = int(old_count) if old_count is not None else 1
        new_count = int(new_count) if new_count is not None else 1
        if previous is not None:
            if old_start < previous[0] + previous[1] or new_start < previous[2] + previous[3]:
                raise AssertionError(
                    f"overlapping/out-of-order hunk at patch line {line_number} in {current_file}: "
                    f"previous={previous}, current={(old_start, old_count, new_start, new_count)}"
                )
        previous = (old_start, old_count, new_start, new_count)


def test_direct_patch_round_trips_generated_worktree(source_root: Path) -> None:
    # The diagnostic patch is authored against the source after the preceding
    # Android/GLES2 overlays. It must apply directly and must not depend on Git
    # objects from the local port snapshot being present in the pinned clone.
    with tempfile.TemporaryDirectory(prefix="pavo-direct-diagnostics-") as temporary:
        root = Path(temporary)
        expected: dict[str, bytes] = {}
        for relative in MODULE.MARKERS:
            source = source_root / relative
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            data = source.read_bytes().replace(b"\r\n", b"\n")
            target.write_bytes(data)
            expected[relative] = data
        patch = root.parent / f"{root.name}.patch"
        patch.write_bytes(PATCH.read_bytes().replace(b"\r\n", b"\n"))
        try:
            subprocess.run(
                ["git", "apply", "--reverse", "--check", "--whitespace=error", str(patch)],
                cwd=root, check=True, capture_output=True, text=True,
            )
            subprocess.run(
                ["git", "apply", "--reverse", "--whitespace=error", str(patch)],
                cwd=root, check=True, capture_output=True, text=True,
            )
            subprocess.run(
                ["git", "apply", "--check", "--whitespace=error", str(patch)],
                cwd=root, check=True, capture_output=True, text=True,
            )
            subprocess.run(
                ["git", "apply", "--whitespace=error", str(patch)],
                cwd=root, check=True, capture_output=True, text=True,
            )
            for relative, data in expected.items():
                actual = (root / relative).read_bytes().replace(b"\r\n", b"\n")
                if actual != data:
                    raise AssertionError(f"direct diagnostics patch round-trip changed {relative}")
        finally:
            patch.unlink(missing_ok=True)


def test_diagnostics_patch_matches_pinned_upstream_mutex_anchor() -> None:
    patch_text = PATCH.read_text(encoding="utf-8")
    expected = " static EARLY: Mutex<VecDeque<String>> = Mutex::new(VecDeque::new());"
    stale = " static EARLY: Mutex<VecDeque<String>> = VecDeque::new();"
    if expected not in patch_text or stale in patch_text:
        raise AssertionError("diagnostics patch base context must match pinned Horizon 0.7.8")


def test_diagnostics_patch_respects_real_error_and_generation_types(source_root: Path) -> None:
    patch_text = PATCH.read_text(encoding="utf-8")
    account = (source_root / "launcher/src/account.rs").read_text(encoding="utf-8")
    render_api = (source_root / "crates/horizon-render-api/src/lib.rs").read_text(encoding="utf-8")
    if ") -> Result<PathBuf, String>" not in account:
        raise AssertionError("pinned account session writer signature changed; re-audit diagnostics error handling")
    if "pub const fn get(self) -> u64" not in render_api:
        raise AssertionError("pinned WindowGeneration numeric accessor changed; re-audit JSON diagnostics")
    if '"write_account_session"' not in patch_text or "record_operation_message(" not in patch_text:
        raise AssertionError("String account-session errors must use record_operation_message")
    if '"generation":generation.get()' not in patch_text:
        raise AssertionError("WindowGeneration must be serialized through its u64 accessor")
    if patch_text.count("error.as_ref(),") < 3:
        raise AssertionError("boxed dyn Error values in Launcher/Game must be passed through as_ref()")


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
    test_patch_hunks_are_ordered_and_non_overlapping()
    test_direct_patch_round_trips_generated_worktree(root)
    test_session_queue_is_nonblocking()
    test_diagnostics_patch_respects_real_error_and_generation_types(root)
    print("Android 5 error-diagnostics patcher idempotence and event-loop integration: PASS")


if __name__ == "__main__":
    main()
