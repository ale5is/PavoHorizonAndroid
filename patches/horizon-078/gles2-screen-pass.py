#!/usr/bin/env python3
"""Route Frame v1 field 56 directly to the native ordered GLES2 screen pass."""
import argparse
import json
import re
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("source", type=Path)
root = parser.parse_args().source.resolve()
repo_root = Path(__file__).resolve().parents[2]
schema = json.loads((repo_root / "patches/horizon-078/android5-frame-v1-wire-schema.json").read_text(encoding="utf-8"))
screen_field = next((field for field in schema.get("fields", []) if field.get("id") == 56), None)
max_screen_quads = screen_field.get("max_count") if screen_field else None
if max_screen_quads != 256:
    raise SystemExit("Frame v1 field 56 must retain the bounded 256-quad ABI")
native = root / "crates/horizon-android/gles2_native.rs"
runtime = root / "crates/horizon-client/src/android/gles2_egl.rs"
if not native.is_file() or not runtime.is_file():
    raise SystemExit("The generated native backend and GLES2 Game Runtime must exist before the screen pass")


def once(text: str, needle: str, replacement: str, label: str) -> str:
    if replacement in text:
        if text.count(replacement) != 1:
            raise SystemExit(f"{label}: duplicate installed block")
        return text
    count = text.count(needle)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one insertion anchor, found {count}")
    return text.replace(needle, replacement, 1)


native_source = native.read_text(encoding="utf-8")
runtime_source = runtime.read_text(encoding="utf-8")

# The upstream Rust bridge may still contain the earlier field-56 decoder,
# its unit-test module, and draw FFI. Remove that whole route before adding the
# single native FrameView consumer. Keep this migration repeatable after the
# native source generator refreshes the file.
native_source, decoder_count = re.subn(
    r"(?ms)^/// (?:Decode Frame v1 field 56 into owned, ABI-identical screen quads\.|The FrameArena remains borrowed only).*?(?=^pub\(crate\) fn decode_frame_v1_f64x6_records)",
    "",
    native_source,
)
if decoder_count not in (0, 1):
    raise SystemExit("Frame v1 Rust screen decoder migration matched more than once")
native_source, ffi_count = re.subn(
    r"(?ms)^    fn pavo_gles2_draw_screen_quads\(\n.*?^    \) -> i32;\n",
    "",
    native_source,
)
if ffi_count not in (0, 1):
    raise SystemExit("Rust screen draw FFI migration matched more than once")
native_source, method_count = re.subn(
    r"(?ms)^    pub\(crate\) fn draw_screen_quads\(\n.*?^    }\n\n(?=    pub\(crate\) fn draw_hud\()",
    "",
    native_source,
)
if method_count not in (0, 1):
    raise SystemExit("Rust screen draw method migration matched more than once")

runtime_source, runtime_decode_count = re.subn(
    r"(?m)^\s*let frame_screen_quads = super::gles2_native::decode_frame_v1_screen_quads\(native_frame_fields\.field\(56\)\?\)\?;\n",
    "",
    runtime_source,
)
if runtime_decode_count not in (0, 1):
    raise SystemExit("Rust field-56 Runtime Vec binding migration matched more than once")
runtime_source, runtime_draw_count = re.subn(
    r"(?m)^\s*self\.renderer\.draw_screen_quads\(&frame_screen_quads, framebuffer_size\)\?;\n",
    "",
    runtime_source,
)
if runtime_draw_count not in (0, 1):
    raise SystemExit("Rust field-56 Runtime draw migration matched more than once")

# The native bridge owns field-56 decoding and drawing. Rust retains only the
# pre-clear capability query; no per-frame Rust Vec or draw FFI is generated.
ffi_decl = """    fn pavo_gles2_supports_screen_quads(
        handle: *mut c_void, atlas_width: i32, atlas_height: i32,
    ) -> i32;
"""
native_source = once(
    native_source,
    "    fn pavo_gles2_draw_hud(\n",
    ffi_decl + "    fn pavo_gles2_draw_hud(\n",
    "Frame v1 native screen capability FFI declaration",
)

support_method = """    pub(crate) fn ensure_screen_quads_supported(
        &mut self, atlas_width: u32, atlas_height: u32,
    ) -> Result<(), String> {
        let handle = self.check_owner()?;
        let atlas_width = i32::try_from(atlas_width)
            .map_err(|_| "Screen-effects atlas width exceeds the GLES2 range".to_owned())?;
        let atlas_height = i32::try_from(atlas_height)
            .map_err(|_| "Screen-effects atlas height exceeds the GLES2 range".to_owned())?;
        let ok = unsafe { pavo_gles2_supports_screen_quads(handle, atlas_width, atlas_height) };
        if ok == 1 { Ok(()) } else { Err(self.native_error()) }
    }

"""
native_source = once(
    native_source,
    "    pub(crate) fn draw_hud(\n",
    support_method + "    pub(crate) fn draw_hud(\n",
    "Frame v1 native screen capability method",
)

# Admit only the implemented field-56 pass. Positive-radius menu blur and
# post-processing remain fail-closed; zero-radius blur is the stationary HUD sentinel.
gate_old = """        } else if !frame.screen.is_empty() || !frame.post_effects.effects.is_empty()
            || frame.menu_blur.is_some()
        {
            Some("screen effects, post-processing, or menu blur")
"""
gate_old_screen_pass = """        } else if !frame.post_effects.effects.is_empty() || frame.menu_blur.is_some() {
            Some("post-processing or menu blur")
"""
gate_new = """        } else if !frame.post_effects.effects.is_empty()
            || frame.menu_blur.is_some_and(|radius| radius > 0.0)
            || frame.menu_blur_cache
        {
            Some("post-processing or menu blur")
"""
if gate_new in runtime_source:
    if runtime_source.count(gate_new) != 1:
        raise SystemExit("Frame v1 unsupported-pass gate: duplicate installed block")
elif runtime_source.count(gate_old) == 1:
    runtime_source = runtime_source.replace(gate_old, gate_new, 1)
elif runtime_source.count(gate_old_screen_pass) == 1:
    runtime_source = runtime_source.replace(gate_old_screen_pass, gate_new, 1)
else:
    raise SystemExit("Frame v1 unsupported-pass gate: expected one original or prior screen-pass gate")

screen_field_binding = (
    "        let native_frame_fields = self.renderer.validate_frame_v1(packet.descriptor(), generation)?;\n"
    "        let screen_field = native_frame_fields.field(56)?;\n"
)
runtime_source = once(
    runtime_source,
    "        let native_frame_fields = self.renderer.validate_frame_v1(packet.descriptor(), generation)?;\n",
    screen_field_binding,
    "Frame v1 field-56 native view binding",
)

screen_preflight = """        // Check the mediump atlas-size fallback before any frame clear or world draw.
        if screen_field.element_count() != 0 {
            self.renderer.ensure_screen_quads_supported(
                frame_hud.atlas_width, frame_hud.atlas_height,
            )?;
        }
"""
runtime_source = once(
    runtime_source,
    "        self.renderer.ensure_hud_initialized(&frame_hud)?;\n",
    "        self.renderer.ensure_hud_initialized(&frame_hud)?;\n" + screen_preflight,
    "Frame v1 screen precision preflight",
)

for marker in (
    "native_frame_fields.field(56)?;",
    "screen_field.element_count() != 0",
    "pavo_gles2_supports_screen_quads(",
    "ensure_screen_quads_supported(",
    "frame.menu_blur.is_some_and(|radius| radius > 0.0)",
    "frame.menu_blur_cache",
    'Some("post-processing or menu blur")',
):
    if marker not in native_source + runtime_source:
        raise SystemExit("Frame v1 native screen pass postcondition missing: " + marker)
for forbidden, label in (
    ("decode_frame_v1_screen_quads", "Rust Frame v1 screen decoder"),
    ("pavo_gles2_draw_screen_quads", "Rust screen draw FFI"),
):
    if forbidden in native_source:
        raise SystemExit(f"{label} must not remain after native field-56 migration")
for forbidden, label in (
    ("frame_screen_quads", "Rust-owned screen-quad Vec"),
    ("context.renderer.draw_screen_quads", "Rust screen draw callback"),
):
    if forbidden in runtime_source:
        raise SystemExit(f"{label} must not remain after native field-56 migration")
if "Frame v1 screen field 56 must be consumed by the native FrameViewV1 stage" not in runtime_source:
    raise SystemExit("Rust screen barrier must fail closed if the native FrameViewV1 stage is bypassed")
if "!frame.screen.is_empty()" in runtime_source:
    raise SystemExit("Frame v1 field 56 is still rejected by the GLES2 pass gate")

runtime.write_text(runtime_source, encoding="utf-8")
native.write_text(native_source, encoding="utf-8")
print("Installed native Frame v1 field-56 screen decoding/draw dispatch and pre-clear atlas capability gate.")
