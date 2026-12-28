from __future__ import annotations

import re


def game_screen_hud_blockers(game: str, backend: str, egl: str) -> list[str]:
    """Verify every in-game screen is carried by the native GLES2 HUD pass."""
    blockers: list[str] = []

    hud_start = game.find("    fn hud(&mut self, size: [u32; 2]) -> HudBatch {")
    layers_start = game.find("    fn hud_layers(&mut self, size: [u32; 2]) -> HudBatch {", hud_start)
    if hud_start < 0 or layers_start < 0:
        return ["Game HUD and screen-layer methods are missing"]
    hud = game[hud_start:layers_start]
    layers_end = game.find("\n        batch\n    }", layers_start)
    if layers_end < 0:
        return ["Game screen-layer HUD method has no complete batch return"]
    layers = game[layers_start:layers_end]

    hud_markers = (
        "self.hud_layers(size)",
        "self.draw_dialog(&mut batch)",
        "self.draw_pack_prompt(&mut batch)",
        "self.draw_code_of_conduct(&mut batch)",
        "self.draw_link_prompt(&mut batch)",
        "self.draw_narrator_toast(&mut batch)",
        "self.draw_debug_overlay(b, safe_size)",
        "self.draw_pad_cursor(&mut batch)",
        "self.resolve_inline_profiles(&batch.inline_profiles)",
    )
    for marker in hud_markers:
        if marker not in hud:
            blockers.append(f"Game HUD wrapper omits {marker}")

    screen_markers = (
        "if self.screen == Screen::Win {",
        "self.draw_win_screen(&mut batch)",
        "if self.screen == Screen::Options && !self.touch_editing() {",
        "self.draw_options(&mut batch)",
        "if self.screen == Screen::Mod && self.title.is_some() {",
        "self.draw_mod_screen(&mut batch)",
        "Screen::Paused if self.pause_menu => self.draw_pause_menu(&mut batch)",
        "Screen::Paused => {",
        "Screen::GameModeSwitcher => self.draw_gamemode_switcher(&mut batch)",
        "Screen::Dead => self.draw_death_screen(&mut batch)",
        "Screen::Stats => self.draw_stats(&mut batch)",
        "Screen::Advancements => self.draw_advancements(&mut batch)",
        "Screen::WorldOptions => self.draw_world_options(&mut batch)",
        "Screen::Friends => self.draw_friends_screen(&mut batch)",
        "Screen::ServerLinks => self.draw_server_links(&mut batch)",
        "Screen::ConfirmLink => self.draw_confirm_link(&mut batch)",
        "Screen::DialogWarning => self.draw_dialog_warning(&mut batch)",
        "Screen::CommandBlock => self.draw_command_block(&mut batch)",
        "Screen::BlockEditor => self.draw_block_editor(&mut batch)",
        "Screen::DebugOptions => self.draw_debug_options(&mut batch)",
        "Screen::Inventory => {",
        "self.draw_inventory(&mut batch)",
        "self.draw_mod_browser(&mut batch)",
        "Screen::Creative => {",
        "self.draw_creative(&mut batch)",
        "Screen::Chat => self.draw_chat_screen(&mut batch)",
        "Screen::Mod => self.draw_mod_screen(&mut batch)",
        "Screen::Playing | Screen::Options | Screen::Win => {}",
        "self.draw_chat(&mut batch)",
        "self.draw_tab_list(&mut batch)",
        "self.draw_saving_indicator(b)",
        "self.draw_toasts(b, !show_hud)",
        "self.draw_pack_toasts(b, !show_hud)",
        "self.draw_tutorial_toasts(b, !show_hud)",
        "self.draw_music_toast(b, !show_hud)",
        "self.remote_hud(&mut batch)",
        "self.draw_sign_editor(&mut batch)",
        "self.draw_book(&mut batch)",
        "crate::documents::draw(&mut batch, &self.gui.atlas)",
    )
    for marker in screen_markers:
        if marker not in layers:
            blockers.append(f"Game screen HUD omits {marker}")

    if not re.search(r"renderer\.render_game_frame\(\s*&frame,\s*&hud,\s*&self\.gui\.atlas", game):
        blockers.append("Game does not submit the completed HudBatch and atlas to the active frame backend")

    backend_start = backend.find("fn render_game_frame(")
    backend_end = backend.find("fn apply_ui_settings(", backend_start)
    if backend_start >= 0 and backend_end < 0:
        backend_end = len(backend)
    backend_method = backend[backend_start:backend_end] if backend_start >= 0 and backend_end > backend_start else ""
    if not re.search(r"hud\s*:\s*&HudBatch", backend_method):
        blockers.append("GLES2 Game backend signature omits the HudBatch")
    if not re.search(r"atlas\s*:\s*&HudAtlas", backend_method):
        blockers.append("GLES2 Game backend signature omits the HUD atlas")
    if not re.search(r"\.render_game_frame\(\s*frame,\s*hud,\s*atlas,", backend_method):
        blockers.append("GLES2 Game backend does not forward the Frame, HudBatch and atlas to EGL Runtime")

    frame_hud = egl.find("rebind_frame_v1(frame_hud_batch, frame_hud)?")
    patch_upload = egl.find("self.renderer.upload_hud_patches(&frame_hud)?", frame_hud)
    begin_frame = egl.find("self.begin_frame(", patch_upload)
    callback_start = egl.find("            12 => {", begin_frame)
    callback_end = egl.find("            13 => {", callback_start)
    callback = egl[callback_start:callback_end] if callback_start >= 0 and callback_end > callback_start else ""
    draw_hud = callback.find("context.renderer.draw_hud(context.frame_hud, context.framebuffer_size)?;")
    animation_commit = callback.find("context.frame_hud.animation_states", draw_hud)
    ready_commit = callback.find("*context.hud_ready = true;", draw_hud)
    if frame_hud < 0 or patch_upload <= frame_hud or begin_frame <= patch_upload:
        blockers.append("GLES2 HUD atlas patches are not uploaded before the frame clear")
    if draw_hud < 0 or animation_commit < draw_hud or ready_commit < draw_hud:
        blockers.append("GLES2 native event 12 does not draw the HUD before committing animation/readiness")

    return blockers
