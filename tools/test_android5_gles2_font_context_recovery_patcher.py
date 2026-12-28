#!/usr/bin/env python3
"""Fixture tests for the fail-closed GLES2 dynamic-glyph recovery patcher."""
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
PATCHER = ROOT / "patches/horizon-078/gles2-font-context-recovery.py"
CHECKER = ROOT / "tools/check_android5_gles2_font_context_recovery.py"


def write(root: Path, relative: str, content: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def fixture(root: Path) -> dict[str, Path]:
    files = {}
    files["font"] = write(root, "crates/horizon-client-render/src/font.rs", """\
impl Font {
    pub fn reset_cache(&self) {
        let mut cache = self.cache.borrow_mut();
        for (_, set) in &mut cache.sets {
            set.glyphs.clear();
            set.by_width = None;
        }
        cache.region.cursor = (0, 0);
        cache.region.row = 0;
        self.generation.set(next_generation());
    }
    pub fn epoch(&self) -> u64 { 0 }
}

#[cfg(test)]
mod tests {
    #[test]
    fn a_rebuilt_atlas_gets_its_glyphs_again() {
        let first = font.glyph('a');
        assert_eq!(font.take_patches().len(), 1);
        font.reset_cache();
        // Nothing is left over: drawing the character again places its pixels.
        assert!(font.take_patches().is_empty());
        assert_eq!(font.glyph('a').advance, first.advance);
        assert_eq!(font.take_patches().len(), 1);
    }
}
""")
    files["hud"] = write(root, "crates/horizon-client-render/src/gles2_hud.rs", """\
use crate::{
    hud::{Blend, EndPortalFill, HudAtlas, HudBatch},
};

pub struct Gles2HudFrame<'a> { _atlas: &'a HudAtlas }

#[cfg(test)]
mod tests {
    use super::*;
    use crate::hud::{rgba, HudAtlas, HudVertex};
}
""")
    files["runtime"] = write(root, "crates/horizon-client/src/android/gles2_egl.rs", """\
struct Runtime {
    context_generation: u64,
    frame_context_generation: u64,
    hud_ready: bool,
    hud_animation_states: Vec<(usize, usize, u32)>,
    renderer: Renderer,
    egl: Egl,
}

impl Runtime {
    fn new() -> Self {
        Self {
            context_generation: 0,
            frame_context_generation: 0,
            hud_ready: false,
            hud_animation_states: Vec::new(),
            renderer: Renderer::new(),
            egl: Egl::new(),
        }
    }

    fn ensure_context_current(&mut self) -> Result<(), String> {
        let generation = self.egl.context_generation()?;
        if generation == self.context_generation {
            return Ok(());
        }
        self.renderer.abandon();
        Ok(())
    }

    fn resume(&mut self) -> Result<(), String> {
        let generation = self.egl.context_generation()?;
        let context_changed = generation != self.context_generation;
        if context_changed {
            self.renderer.abandon();
        }
        Ok(())
    }

    pub(crate) fn draw_hud(
        &mut self,
        generation: WindowGeneration,
        frame: &horizon_client_render::gles2_hud::Gles2HudFrame<'_>,
        framebuffer_size: [u32; 2],
    ) -> Result<(), String> {
        self.ensure_window_generation(generation)?;
        self.ensure_surface_attached()?;
        self.hud_ready = false;
        self.ensure_context_current()?;
        self.renderer.draw_hud(frame, framebuffer_size)?;
        self.hud_ready = true;
        Ok(())
    }

    pub(crate) fn invalidate_hud(&mut self, generation: WindowGeneration) -> Result<(), String> {
        self.ensure_context_current()?;
        self.renderer.invalidate_hud()?;
        self.hud_animation_states.clear();
        Ok(())
    }

    /// Render one launcher's or game's CPU-built HUD page through the native GLES2 path.
    pub(crate) fn draw_pages(
        &mut self,
        generation: WindowGeneration,
        batch: &horizon_client::hud::HudBatch,
        atlas: &horizon_client::hud::HudAtlas,
        framebuffer_size: [u32; 2],
    ) -> Result<(), String> {
        static ANIMATION_EPOCH: std::sync::OnceLock<Instant> = std::sync::OnceLock::new();
        let tick = ANIMATION_EPOCH.get_or_init(Instant::now).elapsed().as_millis() / 50;
        self.draw_pages_at(generation, batch, atlas, framebuffer_size, tick as u64)
    }

    pub(crate) fn draw_pages_at(
        &mut self,
        generation: WindowGeneration,
        batch: &horizon_client::hud::HudBatch,
        atlas: &horizon_client::hud::HudAtlas,
        _framebuffer_size: [u32; 2],
        tick: u64,
    ) -> Result<(), String> {
        self.ensure_window_generation(generation)?;
        self.ensure_surface_attached()?;
        self.hud_ready = false;
        self.ensure_context_current()?;
        if self.title_panorama.is_some() { self.ensure_title_panorama_current()?; }
        self.frame_context_generation = self.context_generation;
        self.egl.begin_frame([0.0, 0.0, 0.0, 1.0])?;
        let framebuffer_size = self.egl.resize()?;
        if self.hud_animation_states.len() != atlas.sprite_animations.len() {
            self.hud_animation_states.resize(atlas.sprite_animations.len(), (usize::MAX, usize::MAX, u32::MAX));
        }
        let frame = horizon_client_render::gles2_hud::prepare_animated(batch, atlas, tick, &self.hud_animation_states);
        self.renderer.draw_hud(&frame, framebuffer_size)?;
        for &(index, state) in &frame.animation_states {
            if let Some(previous) = self.hud_animation_states.get_mut(index) { *previous = state; }
        }
        self.hud_ready = true;
        Ok(())
    }

    pub(crate) fn present(&mut self, generation: WindowGeneration) -> Result<(), String> {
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
        self.egl.present()?
    }
    fn prepare_end_sky(&mut self) -> Result<(), String> { Ok(()) }
}
""")
    files["adapter"] = write(root, "crates/horizon-client/src/android/gles2_game_runtime_adapter.rs", """\
impl Runtime {
    pub(crate) fn render_game_frame(
        &mut self,
        generation: WindowGeneration,
        framebuffer_size: [u32; 2],
        atlas: &horizon_client::hud::HudAtlas,
    ) -> Result<bool, String> {
        if framebuffer_size[0] == 0 || framebuffer_size[1] == 0 {
            return Ok(false);
        }

        if self.hud_animation_states.len() != atlas.sprite_animations.len() {
            self.hud_animation_states.resize(atlas.sprite_animations.len(), (usize::MAX, usize::MAX, u32::MAX));
        }
        let hud_frame = prepare_frame_v1_template(atlas);
        self.render_terrain_and_hud(
            generation,
            clear,
            frame,
            gamma,
            fullbright,
            animated_textures,
            &hud_frame,
        )?;
        Ok(true)
    }
}
""")
    files["launcher"] = write(root, "crates/horizon-client/src/android/launcher_pages.rs", """\
            let result = self.draw_pages_with(width,height,&gui,|batch| {
                r.draw_pages(generation,batch,atlas,[width,height]).map_err(std::io::Error::other)?;
                r.present(generation).map_err(std::io::Error::other)?;
                Ok(true)
            });
""")
    files["game"] = write(root, "crates/horizon-client/src/game.rs", """\
renderer.draw_pages_at(generation, batch, atlas, size, tick)
    .and_then(|()| renderer.present(generation))
""")
    return files


def run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(PATCHER), str(root)], capture_output=True, text=True, check=False)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="android5-gles2-font-recovery-") as temporary:
        root = Path(temporary)
        files = fixture(root)
        first = run(root)
        assert first.returncode == 0, first.stdout + first.stderr
        checked = subprocess.run([sys.executable, str(CHECKER), str(root)], capture_output=True, text=True, check=False)
        assert checked.returncode == 0, checked.stdout + checked.stderr
        patched = {name: path.read_text(encoding="utf-8") for name, path in files.items()}
        second = run(root)
        assert second.returncode == 0, second.stdout + second.stderr
        assert patched == {name: path.read_text(encoding="utf-8") for name, path in files.items()}, "patcher is not idempotent"
        assert "cache.region.pending.clear();" in patched["font"]
        assert "rebuilt_patch.rgba" in patched["font"]
        assert "Gles2HudFontRecovery" in patched["hud"]
        assert "font_recovery_invalidations_coalesce_and_can_retry" in patched["hud"]
        assert "hud_font_recovery.take_invalidated()" in patched["runtime"]
        assert "atlas.font.reset_cache();" in patched["runtime"]
        assert "Result<bool, String>" in patched["runtime"]
        assert "hud_font_recovery.invalidate();" in patched["runtime"]
        assert patched["runtime"].index("self.hud_font_recovery.take_invalidated()") < patched["runtime"].index("self.title_panorama.is_some()") < patched["runtime"].index("self.egl.begin_frame")
        present_start = patched["runtime"].index("pub(crate) fn present(")
        present_end = patched["runtime"].index("fn prepare_end_sky(", present_start)
        present = patched["runtime"][present_start:present_end]
        assert "let result = (|| -> Result<(), String> {" in present
        assert "self.hud_ready = false;" in present
        assert "self.hud_font_recovery.invalidate();" in present
        assert present.index("self.egl.present()?") < present.index("if result.is_err()")
        assert "atlas.font.reset_cache();" in patched["adapter"]
        assert "Ok(false)" in patched["adapter"]
        assert "if drawn { r.present(generation)" in patched["launcher"]
        assert "Ok(drawn)" in patched["launcher"]
        assert patched["game"].count(".and_then(|drawn| if drawn { renderer.present(generation) } else { Ok(()) })") == 1


    with tempfile.TemporaryDirectory(prefix="android5-gles2-font-recovery-fail-closed-") as temporary:
        root = Path(temporary)
        files = fixture(root)
        original = {name: path.read_text(encoding="utf-8") for name, path in files.items()}
        files["game"].write_text("renderer.draw_pages_at(generation, batch, atlas, size, tick)\n", encoding="utf-8")
        failed = run(root)
        assert failed.returncode != 0, "missing Game present anchor must fail closed"
        for name, path in files.items():
            if name != "game":
                assert path.read_text(encoding="utf-8") == original[name], f"partial write to {name} after failed patch"

    print("PASS: GLES2 font recovery patcher is idempotent and fails closed without partial writes")


if __name__ == "__main__":
    main()
