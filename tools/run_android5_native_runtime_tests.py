"""Run Android runtime CPU tests on the host from the patched upstream source tree.

The Android client gates these modules behind target_os=android, so a normal
host `cargo test -p horizon-android` silently selects zero tests. This creates
a temporary workspace member that compiles the real GLES2 runtime source and
the pure fog-culling function/tests, then verifies that both suites actually ran.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path


MEMBER = "crates/android5-native-tests"
PACKAGE = "pavo-android5-native-tests"


def extract_block(source: str, start_marker: str, end_marker: str, label: str) -> str:
    start = source.find(start_marker)
    if start < 0:
        raise SystemExit(f"Could not find {label} start marker in patched Android source")
    end = source.find(end_marker, start)
    if end < 0:
        raise SystemExit(f"Could not find {label} end marker in patched Android source")
    return source[start : end + 2].strip()


def add_workspace_member(manifest: Path) -> None:
    source = manifest.read_text(encoding="utf-8")
    if f'"{MEMBER}"' in source:
        return
    match = re.search(r"(?ms)^members\s*=\s*\[(?P<body>.*?)^\s*\]", source)
    if not match:
        raise SystemExit(f"Could not find the workspace members array in {manifest}")
    body = match.group("body").rstrip()
    replacement = body + f'\n    "{MEMBER}",\n'
    source = source[: match.start("body")] + replacement + source[match.end("body") :]
    manifest.write_text(source, encoding="utf-8")


def create_harness(root: Path) -> None:
    native_source = root / "crates/horizon-android/gles2_native.rs"
    egl_source = root / "crates/horizon-client/src/android/gles2_egl.rs"
    if not native_source.is_file() or not egl_source.is_file():
        raise SystemExit("Patched GLES2 runtime sources are missing from the upstream checkout")

    egl_text = egl_source.read_text(encoding="utf-8")
    fog_function = extract_block(
        egl_text,
        "fn gles2_fog_culled_section_distance(",
        "\n}\n\n/// Resolve the vanilla fog contract",
        "GLES2 fog-culling function",
    )
    fog_tests = extract_block(
        egl_text,
        "#[cfg(test)]\nmod distant_terrain_fog_culling_tests {",
        "\n}\n\nfn asset_recovery_bytes",
        "distant-terrain fog-culling tests",
    )
    replay_helpers = extract_block(
        egl_text,
        "type ReplayVertex = super::gles2_native::HorizonTerrainVertex;",
        "\n\npub(crate) struct Runtime {",
        "transactional EGL resource replay helper and failure-injection tests",
    )

    crate = root / MEMBER
    (crate / "src").mkdir(parents=True, exist_ok=True)
    (crate / "Cargo.toml").write_text(
        "\n".join(
            [
                "[package]",
                f'name = "{PACKAGE}"',
                'version = "0.1.0"',
                "edition.workspace = true",
                "license.workspace = true",
                "",
                "[dependencies]",
                'horizon-render-api = { path = "../horizon-render-api" }',
                'horizon-client-render = { path = "../horizon-client-render" }',
                'log = "0.4"',
                "",
            ]
        ),
        encoding="utf-8",
    )
    lib = "\n\n".join(
        [
            "#![allow(dead_code)]",
            "extern crate self as horizon_client;",
            "pub use horizon_client_render::mesher;",
            '#[path = "../../horizon-android/gles2_native.rs"]',
            "mod gles2_native;",
            fog_function,
            fog_tests,
            """
mod context_replay_harness {
    use std::sync::Arc;
    use std::time::Instant;
    use horizon_render_api::WindowGeneration;

    struct CachedAssets {
        sprite_pixels: Arc<[u8]>,
        sprite_animations: Vec<horizon_client_render::sprites::SpriteAnimation>,
        forcefield_mips: Arc<[u8]>,
        forcefield_width: u32,
        forcefield_height: u32,
        forcefield_levels: u32,
        layers: usize,
        sprite_size: i32,
        lightmap: Arc<[u8]>,
        lightmap_width: i32,
        lightmap_height: i32,
        uv_steps: f32,
        animated_layers: std::collections::HashMap<u32, Arc<[u8]>>,
    }
    struct CachedSection {
        solid: Vec<super::gles2_native::HorizonTerrainVertex>,
        translucent: Vec<super::gles2_native::HorizonTerrainVertex>,
        ranges: Vec<u32>,
        sprite_layers: Vec<u16>,
        block_entities: Vec<([i32; 3], u32)>,
        visibility: u64,
        uploaded_at: Instant,
    }
    struct CachedLod {
        solid: Vec<super::gles2_native::HorizonTerrainVertex>,
        translucent: Vec<super::gles2_native::HorizonTerrainVertex>,
        sprite_layers: Vec<u16>,
    }

""",
            replay_helpers,
            "\n}\n",
            "",
        ]
    )
    # The #[path] attribute applies to a module declaration, so keep its
    # declaration and module name adjacent rather than splitting the lines.
    lib = lib.replace(
        '#[path = "../../horizon-android/gles2_native.rs"]\n\nmod gles2_native;',
        '#[path = "../../horizon-android/gles2_native.rs"]\nmod gles2_native;',
    )
    (crate / "src/lib.rs").write_text(lib, encoding="utf-8")
    add_workspace_member(root / "Cargo.toml")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream_root", type=Path)
    parser.add_argument("--cargo", default="cargo")
    parser.add_argument("--profile", choices=("debug", "fast", "release"), default="debug")
    args = parser.parse_args()

    root = args.upstream_root.resolve()
    if not (root / "Cargo.toml").is_file():
        raise SystemExit(f"Not an upstream Cargo workspace: {root}")
    create_harness(root)

    command = [
        args.cargo,
        "test",
        "--manifest-path",
        str(root / "Cargo.toml"),
        "-p",
        PACKAGE,
        "--lib",
    ]
    if args.profile == "release":
        command.append("--release")
    elif args.profile != "debug":
        command.extend(["--profile", args.profile])

    result = subprocess.run(command, cwd=root, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    print(result.stdout, end="")
    if result.returncode:
        return result.returncode

    counts = [int(value) for value in re.findall(r"running\s+(\d+)\s+tests?\b", result.stdout)]
    required = (
        "player_camera_decoder_preserves_eye_rotation_and_first_person",
        "opaque_nether_fog_reduces_near_section_distance_conservatively",
        "replay_failure_at_every_stage_preserves_snapshot_and_never_publishes",
        "replay_retry_commits_only_after_all_stages",
        "retiring_lod_is_uploaded_before_removal",
        "title_panorama_replays_even_before_world_atlas_exists",
    )
    missing = [name for name in required if name not in result.stdout]
    if not counts or not any(count > 0 for count in counts) or missing:
        details = ", ".join(missing) if missing else "no non-zero test count was reported"
        print(f"Android runtime test harness did not execute the required tests: {details}", file=sys.stderr)
        return 1

    print(f"Android runtime host tests: PASS ({sum(counts)} tests reported)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
