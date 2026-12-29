#!/usr/bin/env python3
# Exercise native Frame v1 field-56 screen patch insertion and idempotence.
from pathlib import Path
import json
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PATCHER = ROOT / "patches/horizon-078/gles2-screen-pass.py"


def fixture(root: Path, *, existing_screen_gate: bool = False, existing_rust_decoder: bool = False):
    native = root / "crates/horizon-android/gles2_native.rs"
    runtime = root / "crates/horizon-client/src/android/gles2_egl.rs"
    native.parent.mkdir(parents=True)
    runtime.parent.mkdir(parents=True)
    native_source = '''unsafe extern "C" {
    fn pavo_gles2_draw_hud(
}
impl Backend {
    pub(crate) fn draw_hud(
}
'''
    if existing_rust_decoder:
        native_source += '''pub(crate) fn decode_frame_v1_screen_quads(_field: &NativeFrameFieldViewV1) {}
fn pavo_gles2_draw_screen_quads() {}
'''
    native.write_text(native_source, encoding="utf-8")
    gate = (
        '''        } else if !frame.post_effects.effects.is_empty() || frame.menu_blur.is_some() {
            Some("post-processing or menu blur")
        '''
        if existing_screen_gate
        else '''        } else if !frame.screen.is_empty() || !frame.post_effects.effects.is_empty()
            || frame.menu_blur.is_some()
        {
            Some("screen effects, post-processing, or menu blur")
        '''
    )
    runtime.write_text(
        gate + '''        let native_frame_fields = self.renderer.validate_frame_v1(packet.descriptor(), generation)?;
        self.renderer.ensure_hud_initialized(&frame_hud)?;
        self.begin_frame(generation, frame_clear)?;
        // The C++ bridge intercepts prefix barrier event 10 and consumes field 56.
        10 => Err("Frame v1 screen field 56 must be consumed by the native FrameViewV1 stage".to_owned()),
''',
        encoding="utf-8",
    )
    return native, runtime


def run_patcher(root: Path, expected: bool = True):
    result = subprocess.run([sys.executable, str(PATCHER), str(root)], capture_output=True, text=True, check=False)
    if expected and result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    if not expected and result.returncode == 0:
        raise AssertionError("patcher accepted a conflicting generated native source")
    return result


def main() -> None:
    schema = json.loads((ROOT / "patches/horizon-078/android5-frame-v1-wire-schema.json").read_text(encoding="utf-8"))
    field = next(item for item in schema["fields"] if item.get("id") == 56)
    assert field.get("max_count") == 256 and field.get("value_type_id") == 33

    with tempfile.TemporaryDirectory(prefix="pavo-screen-native-") as temporary:
        root = Path(temporary)
        native, runtime = fixture(root)
        run_patcher(root)
        once_native, once_runtime = native.read_bytes(), runtime.read_bytes()
        run_patcher(root)
        assert native.read_bytes() == once_native, "native capability FFI patch is not idempotent"
        assert runtime.read_bytes() == once_runtime, "runtime field-56 preflight patch is not idempotent"
        native_text = native.read_text(encoding="utf-8")
        runtime_text = runtime.read_text(encoding="utf-8")
        for marker in ("pavo_gles2_supports_screen_quads(", "pub(crate) fn ensure_screen_quads_supported("):
            assert marker in native_text, marker
        for forbidden in ("decode_frame_v1_screen_quads", "pavo_gles2_draw_screen_quads", "pub(crate) fn draw_screen_quads("):
            assert forbidden not in native_text, forbidden
        for marker in (
            "let screen_field = native_frame_fields.field(56)?;",
            "if screen_field.element_count() != 0", "ensure_screen_quads_supported(",
            "frame.menu_blur.is_some_and(|radius| radius > 0.0)", "frame.menu_blur_cache",
            'Some("post-processing or menu blur")',
            "Frame v1 screen field 56 must be consumed by the native FrameViewV1 stage",
        ):
            assert marker in runtime_text, marker
        for forbidden in ("frame_screen_quads", "decode_frame_v1_screen_quads", "context.renderer.draw_screen_quads"):
            assert forbidden not in runtime_text, forbidden
        assert runtime_text.index("ensure_hud_initialized(&frame_hud)") < runtime_text.index(
            "ensure_screen_quads_supported"
        ) < runtime_text.index("self.begin_frame(generation, frame_clear)")

    with tempfile.TemporaryDirectory(prefix="pavo-screen-native-prior-gate-") as temporary:
        root = Path(temporary)
        _, runtime = fixture(root, existing_screen_gate=True)
        run_patcher(root)
        text = runtime.read_text(encoding="utf-8")
        assert "frame.menu_blur.is_some_and(|radius| radius > 0.0)" in text
        assert "frame.menu_blur_cache" in text
        assert "frame.menu_blur.is_some()" not in text
        run_patcher(root)

    with tempfile.TemporaryDirectory(prefix="pavo-screen-native-conflict-") as temporary:
        root = Path(temporary)
        native, _ = fixture(root, existing_rust_decoder=True)
        result = run_patcher(root, expected=False)
        assert "Rust Frame v1 screen decoder" in result.stderr
        assert native.exists()

    with tempfile.TemporaryDirectory(prefix="pavo-screen-native-missing-anchor-") as temporary:
        root = Path(temporary)
        native, _ = fixture(root)
        native.write_text("missing generated insertion anchors", encoding="utf-8")
        run_patcher(root, expected=False)

    print("Native Frame v1 field-56 screen-pass patcher tests passed.")


if __name__ == "__main__":
    main()

