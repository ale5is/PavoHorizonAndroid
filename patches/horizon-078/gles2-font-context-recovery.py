#!/usr/bin/env python3
"""Replay dynamic HUD glyphs after GLES2 EGL context loss or failed upload."""
from pathlib import Path
import sys


def replace_once(source: str, old: str, new: str, label: str) -> str:
    if new in source:
        return source
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected one source anchor, found {count}")
    return source.replace(old, new, 1)


def replace_exactly(source: str, old: str, new: str, expected: int, label: str) -> str:
    if source.count(new) == expected:
        return source
    count = source.count(old)
    if count != expected:
        raise SystemExit(f"{label}: expected {expected} source anchors, found {count}")
    return source.replace(old, new)


def wrap_page_transaction(source: str) -> str:
    start = source.find("    pub(crate) fn draw_pages_at(")
    end = source.find("    pub(crate) fn present(", start)
    if start < 0 or end < 0:
        raise SystemExit("Could not isolate Runtime::draw_pages_at for transactional glyph recovery")
    method = source[start:end]
    marker = "let result = (|| -> Result<bool, String> {"
    if marker in method:
        return source
    signature = ") -> Result<(), String> {"
    if method.count(signature) != 1:
        raise SystemExit(f"draw_pages_at return signature: expected one anchor, found {method.count(signature)}")
    method = method.replace(signature, ") -> Result<bool, String> {\n        let result = (|| -> Result<bool, String> {", 1)
    context_anchor = "        self.ensure_context_current()?;\n"
    if method.count(context_anchor) != 1:
        raise SystemExit(f"draw_pages_at context anchor: expected one source anchor, found {method.count(context_anchor)}")
    method = method.replace(
        context_anchor,
        context_anchor + "        if self.hud_font_recovery.take_invalidated() {\n            atlas.font.reset_cache();\n            return Ok(false);\n        }\n",
        1,
    )
    finish = "        self.hud_ready = true;\n        Ok(())\n    }\n"
    if method.count(finish) != 1:
        raise SystemExit(f"draw_pages_at completion anchor: expected one source anchor, found {method.count(finish)}")
    method = method.replace(
        finish,
        "        self.hud_ready = true;\n        Ok(true)\n        })();\n        if result.is_err() {\n            self.hud_ready = false;\n            self.hud_font_recovery.invalidate();\n        }\n        result\n    }\n",
        1,
    )
    body_start = method.index("        let result = (|| -> Result<bool, String> {\n") + len("        let result = (|| -> Result<bool, String> {\n")
    body_end = method.index("        })();\n        if result.is_err()", body_start)
    body = method[body_start:body_end]
    body = "".join(("    " + line if line.strip() else line) for line in body.splitlines(keepends=True))
    method = method[:body_start] + body + method[body_end:]
    return source[:start] + method + source[end:]


def wrap_present_transaction(source: str) -> str:
    marker = "pub(crate) fn present(&mut self, generation: WindowGeneration) -> Result<(), String> {\n        let result = (|| -> Result<(), String> {"
    if marker in source:
        return source
    return replace_once(
        source,
        """    pub(crate) fn present(&mut self, generation: WindowGeneration) -> Result<(), String> {
        self.ensure_window_generation(generation)?;
        self.ensure_surface_attached()?;
        if !self.hud_ready {
            return Err("GLES2 frame has no successfully drawn HUD; refusing to present a stale or incomplete back buffer".to_owned());
        }
        self.hud_ready = false;
        self.ensure_context_current()?;
        // Compare with the generation recorded when this frame's back buffer
        // was cleared, not merely the generation at entry to present(). Recovery
        // may already have happened during an upload or draw earlier this frame.
        if self.context_generation != self.frame_context_generation {
            return Err("GLES2 context changed before presentation; redraw the complete frame on the restored context".to_owned());
        }
        self.egl.present()
    }
""",
        """    pub(crate) fn present(&mut self, generation: WindowGeneration) -> Result<(), String> {
        let result = (|| -> Result<(), String> {
            self.ensure_window_generation(generation)?;
            self.ensure_surface_attached()?;
            if !self.hud_ready {
                return Err("GLES2 frame has no successfully drawn HUD; refusing to present a stale or incomplete back buffer".to_owned());
            }
            self.hud_ready = false;
            self.ensure_context_current()?;
            // Compare with the generation recorded when this frame's back buffer
            // was cleared, not merely the generation at entry to present(). Recovery
            // may already have happened during an upload or draw earlier this frame.
            if self.context_generation != self.frame_context_generation {
                return Err("GLES2 context changed before presentation; redraw the complete frame on the restored context".to_owned());
            }
            self.egl.present()
        })();
        if result.is_err() {
            self.hud_font_recovery.invalidate();
        }
        result
    }
""",
        "wrap EGL presentation so every failed swap schedules dynamic glyph replay",
    )


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: gles2-font-context-recovery.py <patched-horizon-078-root>")
    root = Path(sys.argv[1]).resolve()
    paths = {
        "font": root / "crates/horizon-client-render/src/font.rs",
        "hud": root / "crates/horizon-client-render/src/gles2_hud.rs",
        "runtime": root / "crates/horizon-client/src/android/gles2_egl.rs",
        "adapter": root / "crates/horizon-client/src/android/gles2_game_runtime_adapter.rs",
        "launcher": root / "crates/horizon-client/src/android/launcher_pages.rs",
        "game": root / "crates/horizon-client/src/game.rs",
    }
    missing = [str(path.relative_to(root)) for path in paths.values() if not path.is_file()]
    if missing:
        raise SystemExit("GLES2 font recovery requires the complete generated renderer tree; missing: " + ", ".join(missing))
    source = {name: path.read_text(encoding="utf-8") for name, path in paths.items()}

    source["font"] = replace_once(
        source["font"],
        """        cache.region.cursor = (0, 0);
        cache.region.row = 0;
        self.generation.set(next_generation());
""",
        """        cache.region.cursor = (0, 0);
        cache.region.row = 0;
        cache.region.pending.clear();
        self.generation.set(next_generation());
""",
        "clear stale pending glyph patches when resetting the atlas cache",
    )
    source["font"] = replace_once(
        source["font"],
        """        let first = font.glyph('a');
        assert_eq!(font.take_patches().len(), 1);
        font.reset_cache();
        // Nothing is left over: drawing the character again places its pixels.
        assert!(font.take_patches().is_empty());
        assert_eq!(font.glyph('a').advance, first.advance);
        assert_eq!(font.take_patches().len(), 1);
""",
        """        let first = font.glyph('a');
        let first_patch = font.take_patches().pop().unwrap();
        let _pending = font.glyph('b');
        font.reset_cache();
        // A reset discards never-uploaded patches as well as cached UVs.
        assert!(font.take_patches().is_empty());
        let rebuilt = font.glyph('a');
        assert_eq!(rebuilt.advance, first.advance);
        let rebuilt_patch = font.take_patches().pop().unwrap();
        assert_eq!(
            (rebuilt_patch.x, rebuilt_patch.y, rebuilt_patch.width, rebuilt_patch.height),
            (first_patch.x, first_patch.y, first_patch.width, first_patch.height),
        );
        assert_eq!(rebuilt_patch.rgba, first_patch.rgba);
        assert!(font.take_patches().is_empty());
""",
        "verify reset discards pending glyphs and deterministically re-rasterizes visible glyphs",
    )

    helper = """/// Coalesces EGL/HUD invalidations until the next frame rebuilds its font atlas.
#[derive(Default)]
pub struct Gles2HudFontRecovery {
    invalidated: bool,
}

impl Gles2HudFontRecovery {
    pub fn invalidate(&mut self) {
        self.invalidated = true;
    }

    pub fn take_invalidated(&mut self) -> bool {
        std::mem::take(&mut self.invalidated)
    }
}

"""
    source["hud"] = replace_once(
        source["hud"],
        """use crate::{
    hud::{Blend, EndPortalFill, HudAtlas, HudBatch},
};
""",
        """use crate::{
    hud::{Blend, EndPortalFill, HudAtlas, HudBatch},
};

""" + helper,
        "install testable GLES2 HUD font recovery state",
    )
    source["hud"] = replace_once(
        source["hud"],
        "    use crate::hud::{rgba, HudAtlas, HudVertex};\n",
        """    use crate::hud::{rgba, HudAtlas, HudVertex};

    #[test]
    fn font_recovery_invalidations_coalesce_and_can_retry() {
        let mut recovery = Gles2HudFontRecovery::default();
        assert!(!recovery.take_invalidated());
        recovery.invalidate();
        recovery.invalidate();
        assert!(recovery.take_invalidated());
        assert!(!recovery.take_invalidated());
        // A failed replay can invalidate again; the next complete frame retries.
        recovery.invalidate();
        assert!(recovery.take_invalidated());
        assert!(!recovery.take_invalidated());
    }
""",
        "add font recovery invalidation regression test",
    )

    source["runtime"] = replace_once(
        source["runtime"],
        "    hud_animation_states: Vec<(usize, usize, u32)>,\n",
        "    hud_animation_states: Vec<(usize, usize, u32)>,\n    hud_font_recovery: horizon_client_render::gles2_hud::Gles2HudFontRecovery,\n",
        "add Runtime font recovery state",
    )
    source["runtime"] = replace_once(
        source["runtime"],
        "            hud_animation_states: Vec::new(),\n",
        "            hud_animation_states: Vec::new(),\n            hud_font_recovery: Default::default(),\n",
        "initialize Runtime font recovery state",
    )
    source["runtime"] = replace_once(
        source["runtime"],
        """        if generation == self.context_generation {
            return Ok(());
        }
        self.renderer.abandon();
""",
        """        if generation == self.context_generation {
            return Ok(());
        }
        self.hud_font_recovery.invalidate();
        self.renderer.abandon();
""",
        "invalidate glyph cache on detected EGL context generation change",
    )
    source["runtime"] = replace_once(
        source["runtime"],
        """        let context_changed = generation != self.context_generation;
        if context_changed {
            self.renderer.abandon();
""",
        """        let context_changed = generation != self.context_generation;
        if context_changed {
            self.hud_font_recovery.invalidate();
            self.renderer.abandon();
""",
        "invalidate glyph cache on Android EGL resume/context replacement",
    )
    source["runtime"] = replace_once(
        source["runtime"],
        """        self.ensure_context_current()?;
        self.renderer.invalidate_hud()?;
        self.hud_animation_states.clear();
        Ok(())
    }

    /// Render one launcher's or game's CPU-built HUD page through the native GLES2 path.
""",
        """        self.hud_font_recovery.invalidate();
        self.ensure_context_current()?;
        self.renderer.invalidate_hud()?;
        self.hud_animation_states.clear();
        Ok(())
    }

    /// Render one launcher's or game's CPU-built HUD page through the native GLES2 path.
""",
        "invalidate dynamic glyph cache when the resource-pack HUD atlas is replaced",
    )
    source["runtime"] = replace_once(
        source["runtime"],
        """        self.renderer.draw_hud(frame, framebuffer_size)?;
""",
        """        if let Err(error) = self.renderer.draw_hud(frame, framebuffer_size) {
            self.hud_font_recovery.invalidate();
            return Err(error);
        }
""",
        "invalidate glyph cache after failed native HUD upload/draw",
    )
    source["runtime"] = replace_once(
        source["runtime"],
        """    ) -> Result<(), String> {
        static ANIMATION_EPOCH: std::sync::OnceLock<Instant> = std::sync::OnceLock::new();
""",
        """    ) -> Result<bool, String> {
        static ANIMATION_EPOCH: std::sync::OnceLock<Instant> = std::sync::OnceLock::new();
""",
        "return draw_pages readiness to its caller",
    )
    source["runtime"] = wrap_page_transaction(source["runtime"])
    source["runtime"] = wrap_present_transaction(source["runtime"])

    source["adapter"] = replace_once(
        source["adapter"],
        """        if framebuffer_size[0] == 0 || framebuffer_size[1] == 0 {
            return Ok(false);
        }

        if self.hud_animation_states.len() != atlas.sprite_animations.len() {
""",
        """        if framebuffer_size[0] == 0 || framebuffer_size[1] == 0 {
            return Ok(false);
        }
        if let Err(error) = self.ensure_context_current() {
            self.hud_font_recovery.invalidate();
            return Err(error);
        }
        if self.hud_font_recovery.take_invalidated() {
            atlas.font.reset_cache();
            return Ok(false);
        }

        if self.hud_animation_states.len() != atlas.sprite_animations.len() {
""",
        "reset dynamic glyph cache and skip stale Game HUD batches after EGL recovery",
    )
    source["adapter"] = replace_once(
        source["adapter"],
        """        self.render_terrain_and_hud(
            generation,
            clear,
            frame,
            gamma,
            fullbright,
            animated_textures,
            &hud_frame,
        )?;
        Ok(true)
""",
        """        if let Err(error) = self.render_terrain_and_hud(
            generation,
            clear,
            frame,
            gamma,
            fullbright,
            animated_textures,
            &hud_frame,
        ) {
            self.hud_font_recovery.invalidate();
            return Err(error);
        }
        Ok(true)
""",
        "invalidate glyph cache after failed Game frame transaction",
    )

    source["launcher"] = replace_once(
        source["launcher"],
        """            let result = self.draw_pages_with(width,height,&gui,|batch| {
                r.draw_pages(generation,batch,atlas,[width,height]).map_err(std::io::Error::other)?;
                r.present(generation).map_err(std::io::Error::other)?;
                Ok(true)
            });
""",
        """            let result = self.draw_pages_with(width,height,&gui,|batch| {
                let drawn = r.draw_pages(generation,batch,atlas,[width,height]).map_err(std::io::Error::other)?;
                if drawn { r.present(generation).map_err(std::io::Error::other)?; }
                Ok(drawn)
            });
""",
        "skip launcher presentation when a stale HUD batch is intentionally discarded",
    )
    source["game"] = replace_exactly(
        source["game"],
        ".and_then(|()| renderer.present(generation))",
        ".and_then(|drawn| if drawn { renderer.present(generation) } else { Ok(()) })",
        1,
        "skip Game presentation when a stale HUD batch is intentionally discarded",
    )

    for name, content in source.items():
        paths[name].write_text(content, encoding="utf-8")
    print("Installed transactional dynamic-glyph replay for EGL context loss and failed GLES2 HUD frames.")


if __name__ == "__main__":
    main()
