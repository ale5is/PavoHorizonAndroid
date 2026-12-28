#!/usr/bin/env python3
"""Verify the generated GLES2 dynamic-glyph replay and stale-frame guards."""
from pathlib import Path
import sys


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def read(root: Path, relative: str) -> str:
    path = root / relative
    if not path.is_file():
        raise SystemExit(f"missing GLES2 font recovery source: {relative}")
    return path.read_text(encoding="utf-8")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: check_android5_gles2_font_context_recovery.py <patched-horizon-078-root>")
    root = Path(sys.argv[1]).resolve()
    font = read(root, "crates/horizon-client-render/src/font.rs")
    hud = read(root, "crates/horizon-client-render/src/gles2_hud.rs")
    runtime = read(root, "crates/horizon-client/src/android/gles2_egl.rs")
    adapter = read(root, "crates/horizon-client/src/android/gles2_game_runtime_adapter.rs")
    launcher = read(root, "crates/horizon-client/src/android/launcher_pages.rs")
    game = read(root, "crates/horizon-client/src/game.rs")

    reset_start = font.find("pub fn reset_cache(&self)")
    reset_end = font.find("pub fn epoch(&self)", reset_start)
    reset_body = font[reset_start:reset_end] if reset_start >= 0 and reset_end > reset_start else ""
    require("cache.region.pending.clear();" in reset_body,
            "Font::reset_cache must discard stale unuploaded glyph patches")
    require("let _pending = font.glyph('b');" in font and "rebuilt_patch.rgba" in font,
            "Font reset regression must cover pending-patch discard and deterministic pixel replay")

    require("pub struct Gles2HudFontRecovery" in hud
            and "pub fn invalidate(&mut self)" in hud
            and "pub fn take_invalidated(&mut self) -> bool" in hud
            and "font_recovery_invalidations_coalesce_and_can_retry" in hud,
            "GLES2 HUD must expose tested, coalescing font invalidation state")

    require("hud_font_recovery: horizon_client_render::gles2_hud::Gles2HudFontRecovery" in runtime
            and "hud_font_recovery: Default::default()" in runtime,
            "Runtime must own initialized HUD font recovery state")
    require(runtime.count("self.hud_font_recovery.invalidate();") >= 5,
            "EGL generation/resume, HUD replacement, draw failure and presentation failure must invalidate glyph replay")

    pages_start = runtime.find("pub(crate) fn draw_pages_at(")
    pages_end = runtime.find("pub(crate) fn present(", pages_start)
    pages = runtime[pages_start:pages_end] if pages_start >= 0 and pages_end > pages_start else ""
    require(") -> Result<bool, String>" in pages
            and "self.hud_font_recovery.take_invalidated()" in pages
            and "atlas.font.reset_cache();" in pages
            and "return Ok(false);" in pages,
            "draw_pages_at must reset the font cache and skip an already-built stale batch")
    require(pages.find("self.hud_font_recovery.take_invalidated()") < pages.find("self.egl.begin_frame"),
            "stale page batches must be discarded before clearing the back buffer")
    require("if result.is_err()" in pages and "self.hud_font_recovery.invalidate();" in pages,
            "failed page frame transactions must schedule a glyph replay")
    draw_pages_start = runtime.find("pub(crate) fn draw_pages(")
    draw_pages_end = runtime.find("pub(crate) fn draw_pages_at(", draw_pages_start)
    draw_pages = runtime[draw_pages_start:draw_pages_end] if draw_pages_start >= 0 and draw_pages_end > draw_pages_start else ""
    require(") -> Result<bool, String>" in draw_pages,
            "draw_pages must propagate the stale-frame skip result")
    present_start = runtime.find("pub(crate) fn present(&mut self, generation: WindowGeneration)")
    present_end = runtime.find("\n    }", present_start)
    present = runtime[present_start:present_end] if present_start >= 0 and present_end > present_start else ""
    require("self.hud_font_recovery.invalidate();" in present,
            "failed EGL presentation must schedule glyph replay")

    require("self.ensure_context_current()" in adapter
            and "self.hud_font_recovery.take_invalidated()" in adapter
            and "atlas.font.reset_cache();" in adapter
            and "return Ok(false);" in adapter
            and "self.hud_font_recovery.invalidate();" in adapter,
            "Game frame adapter must reset and skip stale HUD batches, and invalidate on frame errors")
    require(adapter.find("self.ensure_context_current()") < adapter.find("self.hud_font_recovery.take_invalidated()")
            < adapter.find("prepare_frame_v1_template"),
            "Game must detect EGL recovery and discard the old HUD batch before preparing the next native frame")
    require("let drawn = r.draw_pages(generation,batch,atlas,[width,height])" in launcher
            and "if drawn { r.present(generation)" in launcher
            and "Ok(drawn)" in launcher,
            "launcher must not present when draw_pages discarded a stale batch")
    require(game.count(".and_then(|drawn| if drawn { renderer.present(generation) } else { Ok(()) })") == 1,
            "Loading/Game source must not present when draw_pages_at discarded a stale batch")

    print("PASS: EGL context recovery replays dynamic glyphs and never presents stale HUD batches")


if __name__ == "__main__":
    main()
