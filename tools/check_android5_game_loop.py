#!/usr/bin/env python3
"""Guard the pinned Horizon game-loop and Android surface lifecycle seams."""
import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("usage: check_android5_game_loop.py <horizon-source-root>")

root = Path(sys.argv[1])
game_path = root / "crates/horizon-client/src/game.rs"
launcher_path = root / "crates/horizon-client/src/android/launcher.rs"
stream_upload_path = root / "crates/horizon-client/src/game/stream_upload.rs"
game = game_path.read_text(encoding="utf-8")
launcher = launcher_path.read_text(encoding="utf-8")
stream_upload = stream_upload_path.read_text(encoding="utf-8")

def require(source: str, label: str, markers: tuple[str, ...]) -> None:
    missing = [marker for marker in markers if marker not in source]
    if missing:
        raise SystemExit(f"FAIL: {label}: missing markers: {missing}")
    print(f"PASS: {label}")

def require_order(source: str, label: str, markers: tuple[str, ...]) -> None:
    positions = [source.find(marker) for marker in markers]
    if any(position < 0 for position in positions):
        missing = [marker for marker, position in zip(markers, positions) if position < 0]
        raise SystemExit(f"FAIL: {label}: missing markers: {missing}")
    if positions != sorted(positions):
        raise SystemExit(f"FAIL: {label}: expected source order {markers}")
    print(f"PASS: {label}")

require(
    game,
    "Game retains a CPU-side pending mesh queue",
    ("pending_uploads: Vec<((i32, i32, i32), horizon_client::mesher::SectionMesh)>",),
)
require(
    game,
    "Android clients enter the budgeted upload path",
    (
        "let mobile_uploads =",
        "cfg!(target_os = \"android\") && self.options.execution_role.is_client()",
        "let budgeted = g.chunk_updates > 0 || g.upload_budget_kib > 0 || mobile_uploads;",
        "UploadBudget::with_frame_state(",
    ),
)
require_order(
    game,
    "Game delegates section uploads and evictions to the backend-neutral scheduler",
    (
        "stream_upload::drain(",
        "&mut self.pending_uploads,",
        "GameRendererBackend::upload_section(renderer, key, mesh, eye_in_section)",
        "self.streaming.free(outcome.free);",
        "self.pending_column_evictions.extend(unloaded.iter().map(|c| (c.x, c.z)));",
    ),
)
require(
    game,
    "Unloaded columns are evicted through the active renderer backend",
    (
        "GameRendererBackend::evict_columns(renderer, &pending_columns)",
        "self.pending_column_evictions.clear();",
    ),
)
require_order(
    stream_upload,
    "Upload scheduler preserves source-mesh ownership on failure and bounds queue residency",
    (
        "const MAX_PENDING_SECTION_UPLOADS: usize = 512;",
        "const MAX_PENDING_SECTION_UPLOAD_BYTES: u64 = 32 * 1024 * 1024;",
        "if fast_path {",
        "if let Err(error) = upload(key, &mesh) {",
        "pending.push((key, mesh));",
        "free.push((key, mesh));",
        "pending.sort_unstable_by_key",
    ),
)
drain_start = stream_upload.find("let budget = budget.expect")
if drain_start < 0:
    raise SystemExit("FAIL: upload scheduler lost its required bounded UploadBudget drain")
require_order(
    stream_upload[drain_start:],
    "Budgeted drain retains the source mesh when the backend upload fails",
    (
        "let (key, mesh) = pending.pop().expect(\"checked above\");",
        "if let Err(error) = upload(key, &mesh) {",
        "pending.push((key, mesh));",
        "return DrainOutcome",
    ),
)
require(
    game,
    "Android game suspension releases the active renderer surface",
    (
        "fn suspended(&mut self, event_loop: &ActiveEventLoop)",
        "self.surface_lost = true;",
        "horizon_render_api::RenderBackend::suspend_surface(renderer);",
    ),
)
require_order(
    game,
    "Android resume restores size before recreating and resizing the surface",
    (
        "fn resumed(&mut self, event_loop: &ActiveEventLoop)",
        "horizon_render_api::RenderBackend::resize(renderer, size[0], size[1])",
        "horizon_render_api::RenderBackend::recreate_surface(renderer)",
        "horizon_render_api::RenderBackend::resize(renderer, size.width, size.height)",
    ),
)
require(
    launcher,
    "Android launcher delegates lifecycle to the active game",
    (
        "game.resumed(events);",
        "return game.suspended(events);",
        "self.game = Some(game);",
        "game.resumed(events);",
    ),
)

print("Pinned Horizon game-loop/lifecycle contract passed; no renderer integration is implied.")
