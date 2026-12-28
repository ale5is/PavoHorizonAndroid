from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from android5_game_screen_hud_contract import game_screen_hud_blockers

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "upstream/horizon-078/crates/horizon-client/src/game.rs"
GAME_MODULES = ROOT / "upstream/horizon-078/crates/horizon-client/src/game"
MODULE_NAMES = (
    "tweaks.rs", "mount_menu.rs", "pad_menu.rs", "recipe_book.rs",
    "debug_options.rs", "native_panel.rs",
)
SLOT = ROOT / "patches/horizon-078/renderer-game-native-slot.py"
PATCHER = ROOT / "patches/horizon-078/renderer-game-active-inventory-ui.py"
CHECKER = ROOT / "tools/check_android5_game_active_inventory_ui.py"


def verify_module_marker_coverage() -> None:
    patcher = PATCHER.read_text(encoding="utf-8")
    marker_block_start = patcher.index("method_markers = {")
    marker_block_end = patcher.index("\n}\nfor name, path in module_paths.items():", marker_block_start)
    marker_block = patcher[marker_block_start:marker_block_end]
    for filename in MODULE_NAMES:
        name = Path(filename).stem
        if f'"{name}":' not in marker_block:
            raise SystemExit(f"Patcher method_markers is missing the {filename} module")
    if '"debug_options": "    fn cycle_debug_gui_scale(&mut self, back: bool) {"' not in marker_block:
        raise SystemExit("Debug-options method marker must identify cycle_debug_gui_scale")


def verify_screen_hud_contract() -> None:
    game = """    fn hud(&mut self, size: [u32; 2]) -> HudBatch {
    let mut batch = self.hud_layers(size);
    self.draw_dialog(&mut batch);
    self.draw_pack_prompt(&mut batch);
    self.draw_code_of_conduct(&mut batch);
    self.draw_link_prompt(&mut batch);
    self.draw_narrator_toast(&mut batch);
    self.draw_debug_overlay(b, safe_size);
    self.draw_pad_cursor(&mut batch);
    self.resolve_inline_profiles(&batch.inline_profiles);
    batch
}
    fn hud_layers(&mut self, size: [u32; 2]) -> HudBatch {
    if self.screen == Screen::Win { self.draw_win_screen(&mut batch); }
    if self.screen == Screen::Options && !self.touch_editing() { self.draw_options(&mut batch); }
    if self.screen == Screen::Mod && self.title.is_some() { self.draw_mod_screen(&mut batch); }
    Screen::Paused if self.pause_menu => self.draw_pause_menu(&mut batch),
    Screen::Paused => { let title = self.translate("menu.paused", "Game Paused"); batch.text(&self.gui.atlas, &title, 0.0, 0.0, u32::MAX, true); }
    Screen::GameModeSwitcher => self.draw_gamemode_switcher(&mut batch),
    Screen::Dead => self.draw_death_screen(&mut batch),
    Screen::Stats => self.draw_stats(&mut batch),
    Screen::Advancements => self.draw_advancements(&mut batch),
    Screen::WorldOptions => self.draw_world_options(&mut batch),
    Screen::Friends => self.draw_friends_screen(&mut batch),
    Screen::ServerLinks => self.draw_server_links(&mut batch),
    Screen::ConfirmLink => self.draw_confirm_link(&mut batch),
    Screen::DialogWarning => self.draw_dialog_warning(&mut batch),
    Screen::CommandBlock => self.draw_command_block(&mut batch),
    Screen::BlockEditor => self.draw_block_editor(&mut batch),
    Screen::DebugOptions => self.draw_debug_options(&mut batch),
    Screen::Inventory => { self.draw_inventory(&mut batch); self.draw_mod_browser(&mut batch); }
    Screen::Creative => { self.draw_creative(&mut batch); }
    Screen::Chat => self.draw_chat_screen(&mut batch),
    Screen::Mod => self.draw_mod_screen(&mut batch),
    Screen::Playing | Screen::Options | Screen::Win => {},
    self.draw_chat(&mut batch); self.draw_tab_list(&mut batch);
    self.draw_saving_indicator(b); self.draw_toasts(b, !show_hud);
    self.draw_pack_toasts(b, !show_hud); self.draw_tutorial_toasts(b, !show_hud);
    self.draw_music_toast(b, !show_hud); self.remote_hud(&mut batch); self.draw_sign_editor(&mut batch);
    self.draw_book(&mut batch); crate::documents::draw(&mut batch, &self.gui.atlas);
        batch
    }
renderer.render_game_frame(
    &frame, &hud, &self.gui.atlas,
)
"""
    backend = """fn render_game_frame(
    hud: &HudBatch,
    atlas: &HudAtlas,
) {
    self.runtime
        .render_game_frame(
                frame,
                hud,
                atlas,
        )
}
"""
    egl = """let frame_hud = rebind_frame_v1(frame_hud_batch, frame_hud)?;
self.renderer.upload_hud_patches(&frame_hud)?;
self.begin_frame(generation, clear)?;
            12 => {
                *context.hud_ready = false;
                context.renderer.draw_hud(context.frame_hud, context.framebuffer_size)?;
                for &(index, state) in &context.frame_hud.animation_states { commit(index, state); }
                *context.hud_ready = true;
                Ok(())
            }
            13 => { present(); }
"""
    if game_screen_hud_blockers(game, backend, egl):
        raise SystemExit("Valid native Game screen/HUD source fixture was rejected")
    broken_game = game.replace("self.draw_inventory(&mut batch);", "", 1)
    if not any("draw_inventory" in item for item in game_screen_hud_blockers(broken_game, backend, egl)):
        raise SystemExit("Screen/HUD contract did not reject a missing inventory screen route")
    broken_egl = egl.replace("context.renderer.draw_hud(context.frame_hud, context.framebuffer_size)?;", "", 1)
    if not any("event 12" in item for item in game_screen_hud_blockers(game, backend, broken_egl)):
        raise SystemExit("Screen/HUD contract did not reject a missing native HUD draw")


def run(*args: str, success: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(args, capture_output=True, text=True)
    if (result.returncode == 0) != success:
        raise SystemExit(f"Unexpected result for {' '.join(args)}\nstdout={result.stdout}\nstderr={result.stderr}")
    return result


def main() -> None:
    verify_module_marker_coverage()
    verify_screen_hud_contract()
    with tempfile.TemporaryDirectory(prefix="android5-game-active-inventory-ui-") as temp:
        root = Path(temp)
        game_path = root / "crates/horizon-client/src/game.rs"
        game_path.parent.mkdir(parents=True, exist_ok=True)
        game_path.write_text(SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
        game_modules = game_path.parent / "game"
        game_modules.mkdir(parents=True, exist_ok=True)
        for name in MODULE_NAMES:
            (game_modules / name).write_text((GAME_MODULES / name).read_text(encoding="utf-8"), encoding="utf-8")
        run(sys.executable, str(SLOT), str(root))

        red = run(sys.executable, str(CHECKER), str(root), "--allow-missing-native-hud", success=False)
        if "concrete WGPU renderer" not in red.stderr:
            raise SystemExit("TDD RED did not detect the concrete inventory renderer")
        print("TDD RED: concrete inventory/touch viewport sizing correctly fails the active-backend checker")

        run(sys.executable, str(PATCHER), str(root))
        run(sys.executable, str(CHECKER), str(root), "--allow-missing-native-hud")
        migrated = game_path.read_text(encoding="utf-8")
        migrated_modules = {name: (game_modules / name).read_text(encoding="utf-8") for name in MODULE_NAMES}
        run(sys.executable, str(PATCHER), str(root))
        if game_path.read_text(encoding="utf-8") != migrated or any(
            (game_modules / name).read_text(encoding="utf-8") != migrated_modules[name]
            for name in MODULE_NAMES
        ):
            raise SystemExit("Active inventory UI patcher is not byte-idempotent across Game and child modules")

        conflict = root / "conflict"
        conflict_game = conflict / "crates/horizon-client/src/game.rs"
        conflict_game.parent.mkdir(parents=True, exist_ok=True)
        conflict_game.write_text(migrated.replace(
            "let Some(r) = Self::game_backend_from(&self.renderer, &self.native_backend) else {",
            "let Some(r) = Self::game_backend_from(&self.renderer, &self.native_backend).or_else(|| Self::game_backend_from(&self.renderer, &self.native_backend)) else {", 1), encoding="utf-8")
        conflict_modules = conflict_game.parent / "game"
        conflict_modules.mkdir(parents=True, exist_ok=True)
        for name in MODULE_NAMES:
            (conflict_modules / name).write_text(migrated_modules[name], encoding="utf-8")
        run(sys.executable, str(PATCHER), str(conflict), success=False)

        module_conflict = root / "module-conflict"
        module_conflict_game = module_conflict / "crates/horizon-client/src/game.rs"
        module_conflict_game.parent.mkdir(parents=True, exist_ok=True)
        module_conflict_game.write_text(migrated, encoding="utf-8")
        module_conflict_modules = module_conflict_game.parent / "game"
        module_conflict_modules.mkdir(parents=True, exist_ok=True)
        for name in MODULE_NAMES:
            contents = migrated_modules[name]
            if name == "tweaks.rs":
                contents = contents.replace(
                    "self.game_backend()",
                    "self.game_backend().or_else(|| self.game_backend())",
                    1,
                )
            (module_conflict_modules / name).write_text(contents, encoding="utf-8")
        run(sys.executable, str(PATCHER), str(module_conflict), success=False)

    print("Game active inventory UI patcher TDD, sizing parity, idempotence and conflict rejection: PASS")


if __name__ == "__main__":
    main()
