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


def test_three_way_merge_uses_the_generated_worktree_as_ours() -> None:
    # Overlay scripts write the temporary checkout without updating its index.
    # A three-way apply must reject that stale index, then merge cleanly once
    # the generated source is staged as the current side.
    with tempfile.TemporaryDirectory(prefix="pavo-three-way-index-") as temporary:
        root = Path(temporary)
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.email", "pavo@example.invalid"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.name", "Pavo test"], cwd=root, check=True)
        lines = [f"line {index}" for index in range(100)]
        target = root / "sample.rs"
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        subprocess.run(["git", "add", "sample.rs"], cwd=root, check=True)
        base = subprocess.check_output(["git", "hash-object", "sample.rs"], cwd=root, text=True).strip()
        subprocess.run(["git", "commit", "-qm", "base"], cwd=root, check=True)
        lines[90] = "generated overlay change"
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        patched = [f"line {index}" for index in range(100)]
        patched[49] = "patched diagnostics change"
        temporary_target = root / "patched.rs"
        temporary_target.write_text("\n".join(patched) + "\n", encoding="utf-8")
        result = subprocess.check_output(["git", "hash-object", "patched.rs"], cwd=root, text=True).strip()
        patch = root / "change.patch"
        patch.write_text(
            f"diff --git a/sample.rs b/sample.rs\nindex {base}..{result} 100644\n"
            "--- a/sample.rs\n+++ b/sample.rs\n"
            "@@ -47,7 +47,7 @@\n"
            " line 46\n line 47\n line 48\n-line 49\n"
            "+patched diagnostics change\n line 50\n line 51\n line 52\n",
            encoding="utf-8",
        )
        stale = subprocess.run(
            ["git", "apply", "--3way", "--check", str(patch)],
            cwd=root, capture_output=True, text=True,
        )
        if stale.returncode == 0 or "does not match index" not in stale.stderr:
            raise AssertionError("three-way preflight must expose the stale generated-source index")
        subprocess.run(["git", "add", "sample.rs"], cwd=root, check=True)
        subprocess.run(["git", "apply", "--3way", str(patch)], cwd=root, check=True)
        merged = target.read_text(encoding="utf-8")
        if "patched diagnostics change" not in merged or "generated overlay change" not in merged:
            raise AssertionError("three-way merge lost either the diagnostics patch or generated overlay")


def test_diagnostics_patch_matches_pinned_upstream_mutex_anchor() -> None:
    patch_text = PATCH.read_text(encoding="utf-8")
    expected = " static EARLY: Mutex<VecDeque<String>> = Mutex::new(VecDeque::new());"
    stale = " static EARLY: Mutex<VecDeque<String>> = VecDeque::new();"
    if expected not in patch_text or stale in patch_text:
        raise AssertionError("diagnostics patch base context must match pinned Horizon 0.7.8")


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
    test_three_way_merge_uses_the_generated_worktree_as_ours()
    test_session_queue_is_nonblocking()
    print("Android 5 error-diagnostics patcher idempotence and event-loop integration: PASS")


if __name__ == "__main__":
    main()
