#!/usr/bin/env python3
"""Create a machine-readable profile for the Android 5 APK build."""
from __future__ import annotations
import argparse, hashlib, json, os, platform, re, shutil, subprocess, time
from pathlib import Path

def output(command: list[str]) -> str:
    try:
        return subprocess.run(command, check=False, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout.strip()[:4000]
    except OSError as error:
        return f"unavailable: {error}"

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--time-file", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--started", type=float, required=True)
    args = parser.parse_args()
    apk = args.apk.resolve()
    timing = args.time_file.read_text(encoding="utf-8", errors="replace")
    metrics = {}
    for label, pattern in {
        "elapsed": r"Elapsed \(wall clock\) time .*?: ([^\n]+)",
        "max_rss_kib": r"Maximum resident set size \(kbytes\): (\d+)",
        "cpu_percent": r"Percent of CPU this job got: ([^\n]+)",
        "filesystem_inputs": r"File system inputs: (\d+)",
        "filesystem_outputs": r"File system outputs: (\d+)",
        "minor_page_faults": r"Minor \(reclaiming a frame\) page faults: (\d+)",
        "major_page_faults": r"Major \(requiring I/O\) page faults: (\d+)",
    }.items():
        match = re.search(pattern, timing)
        if match:
            metrics[label] = int(match.group(1)) if label not in ("elapsed", "cpu_percent") else match.group(1).strip()
    sha = hashlib.sha256(apk.read_bytes()).hexdigest()
    disk = shutil.disk_usage(apk.parent)
    profile = {
        "schema": 1,
        "repository_revision": os.environ.get("GITHUB_SHA"),
        "workflow_run_id": os.environ.get("GITHUB_RUN_ID"),
        "workflow_run_number": os.environ.get("GITHUB_RUN_NUMBER"),
        "upstream_revision": os.environ.get("HORIZON_REV"),
        "target": "armv7-linux-androideabi",
        "abi": "armeabi-v7a",
        "android_api": 22,
        "min_sdk": 22,
        "gles": "2.0",
        "profile": "release",
        "features": ["audio", "android5-low-memory"],
        "runner": {
            "os": os.environ.get("RUNNER_OS"),
            "arch": os.environ.get("RUNNER_ARCH"),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "kernel": platform.release(),
        },
        "toolchain": {
            "rustc": output(["rustc", "--version"]),
            "cargo": output(["cargo", "--version"]),
            "java": output(["java", "-version"]),
            "gradle": output(["gradle", "--version"]),
            "ndk": os.environ.get("ANDROID_NDK_HOME", "").split("/")[-1],
            "build_tools": "35.0.0",
            "cargo_build_jobs": os.environ.get("CARGO_BUILD_JOBS"),
        },
        "build": {
            "started_unix": args.started,
            "finished_unix": time.time(),
            "duration_seconds": round(time.time() - args.started, 3),
            "resource_metrics": metrics,
            "apk_bytes": apk.stat().st_size,
            "apk_sha256": sha,
        },
        "runner_disk_after_build": {
            "total_bytes": disk.total,
            "used_bytes": disk.used,
            "free_bytes": disk.free,
        },
        "reproducibility_note": "Record for comparison only; does not assert bit-for-bit reproducibility.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(profile, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"BUILD_PROFILE {args.output} apk_sha256={sha} duration_s={profile['build']['duration_seconds']}")

if __name__ == "__main__":
    main()
