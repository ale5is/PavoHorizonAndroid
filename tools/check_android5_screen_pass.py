#!/usr/bin/env python3
"""Check the Frame v1 field-56 GLES2 pass against the pinned upstream contract."""
from pathlib import Path
import argparse
import ast
import json
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CPP = ROOT / "tools/gles2-hud-prototype/app/src/main/cpp"
PATCHES = ROOT / "patches/horizon-078"


def require(source: str, markers: tuple[str, ...], label: str) -> None:
    missing = [marker for marker in markers if marker not in source]
    if missing:
        raise SystemExit(f"{label} missing required contract markers: {missing}")


def function_body(source: str, signature: str, label: str) -> str:
    start = source.find(signature)
    if start < 0:
        raise SystemExit(f"{label}: missing {signature}")
    brace = source.find("{", start)
    if brace < 0:
        raise SystemExit(f"{label}: missing function body")
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[brace + 1:index]
    raise SystemExit(f"{label}: unterminated function body")


def cpp_string_initializer(source: str, name: str) -> str:
    marker = f"const char* {name} ="
    start = source.find(marker)
    if start < 0:
        raise SystemExit(f"Missing native shader initializer {name}")
    position = start + len(marker)
    pieces: list[str] = []
    while position < len(source):
        while position < len(source) and source[position].isspace():
            position += 1
        if position >= len(source):
            break
        if source[position] == ";":
            return "".join(pieces)
        if source[position] != '"':
            raise SystemExit(f"Unexpected token in native shader initializer {name}")
        end = position + 1
        escaped = False
        while end < len(source):
            char = source[end]
            if char == '"' and not escaped:
                break
            if char == "\\" and not escaped:
                escaped = True
            else:
                escaped = False
            end += 1
        if end >= len(source):
            raise SystemExit(f"Unterminated C++ shader string {name}")
        pieces.append(ast.literal_eval(source[position:end + 1]))
        position = end + 1
    raise SystemExit(f"Unterminated native shader initializer {name}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--upstream-root", type=Path, default=ROOT / "upstream/horizon-078")
    parser.add_argument("--require-glslang", action="store_true")
    args = parser.parse_args()
    schema = json.loads((PATCHES / "android5-frame-v1-wire-schema.json").read_text(encoding="utf-8"))
    screen_field = next((field for field in schema.get("fields", []) if field.get("id") == 56), None)
    max_screen_quads = screen_field.get("max_count") if screen_field else None
    if max_screen_quads != 256 or screen_field.get("value_type_id") != 33:
        raise SystemExit("Frame v1 field 56 must remain a 200-byte record with a 256-quad bound")

    header = (CPP / "gles2_hud_renderer.h").read_text(encoding="utf-8")
    renderer = (CPP / "gles2_hud_renderer.cpp").read_text(encoding="utf-8")
    bridge_h = (CPP / "horizon_gles2_bridge.h").read_text(encoding="utf-8")
    bridge_cpp = (CPP / "horizon_gles2_bridge.cpp").read_text(encoding="utf-8")
    abi = (CPP / "horizon_gles2_frame_v1.h").read_text(encoding="utf-8")
    abi_test = (ROOT / "tools/gles2-hud-prototype/app/src/test/cpp/horizon_gles2_frame_v1_test.cpp").read_text(encoding="utf-8")
    patcher = (PATCHES / "gles2-screen-pass.py").read_text(encoding="utf-8")
    frame_patcher = (PATCHES / "gles2-native-build.py").read_text(encoding="utf-8")
    shader = (args.upstream_root / "crates/horizon-client-render/src/screen.wgsl").read_text(encoding="utf-8")
    native_rust = (args.upstream_root / "crates/horizon-android/gles2_native.rs").read_text(encoding="utf-8")
    runtime = (args.upstream_root / "crates/horizon-client/src/android/gles2_egl.rs").read_text(encoding="utf-8")

    require(header, (
        "struct Gles2ScreenVertex", "sizeof(Gles2ScreenVertex) == 48",
        "offsetof(Gles2ScreenVertex, uv) == 8", "offsetof(Gles2ScreenVertex, rect) == 16",
        "offsetof(Gles2ScreenVertex, color) == 32",
        "struct Gles2ScreenQuad", "sizeof(Gles2ScreenQuad) == 200",
        "offsetof(Gles2ScreenQuad, blend_tag) == 192", "offsetof(Gles2ScreenQuad, sampling) == 196",
        "draw_screen_quads(", "supports_screen_quads(int atlas_width, int atlas_height) const", "screen_program_",
    ), "C++ screen ABI")
    require(abi, (
        "struct ScreenVertexV1", "struct ScreenQuadV1",
        "sizeof(ScreenVertexV1) == 48", "sizeof(ScreenQuadV1) == 200",
        "kMaxFrameV1ScreenQuads = 256u", "decode_frame_v1_screen_quads(",
        "field.field_id != kScreenFieldId", "field.element_stride != sizeof(ScreenQuadV1)",
        "field.payload_bytes != expected_bytes", "screen_has_nonfinite(field.data, field.payload_bytes)",
        "validate_screen_quads(field.data, field.payload_bytes)", "rect[0] >= rect[2]", "std::memcpy(output, field.data",
    ), "Frame v1 native screen decoder")
    require(abi_test, (
        "decode_frame_v1_screen_quads(", "decoded_screen_count == 1u",
        "Empty field 56 is canonical", "Native decoding rejects malformed metadata",
        "bad_screen_field.element_count = kMaxFrameV1ScreenQuads + 1u",
        "nonfinite_screen_value", "invalid_screen_quad.vertices[0].rect[2]",
    ), "Frame v1 native screen decoder tests")
    require(bridge_h, (
        "using PavoGles2ScreenQuad", "pavo_gles2_supports_screen_quads(",
    ), "C bridge declarations")
    if "pavo_gles2_draw_screen_quads(" in bridge_h:
        raise SystemExit("Rust-facing screen draw export must be removed after native field-56 migration")
    require(bridge_cpp, (
        "frame_screen_scratch", "PAVO_FRAME_BARRIER_SCREEN_EFFECTS",
        "FrameFieldBytesV1 screen_field", "decode_frame_v1_screen_quads(",
        "handle->hud_renderer.draw_screen_quads(",
        "Frame v1 native screen field 56 failed bounded decode",
        "Frame v1 native field-56 screen pass failed",
    ), "native ordered field-56 bridge dispatch")
    if "extern \"C\" int pavo_gles2_draw_screen_quads(" in bridge_cpp:
        raise SystemExit("C bridge must not expose a Rust-owned screen draw function")

    draw = function_body(renderer, "bool Gles2HudRenderer::draw_screen_quads(", "native screen draw")
    require(draw, (
        "check_owner_thread", f"quad_count > {max_screen_quads}u", "quad.blend_tag > 1", "quad.sampling & ~std::uint32_t{3}",
        "std::isfinite", "HudDrawState", "HudDrawTextureState",
        "HudTextureParametersState", "screen_vertex_buffer_", "glBufferSubData",
        "atlas_texture_", "GL_TEXTURE_MIN_FILTER", "GL_LINEAR", "GL_NEAREST",
        "GL_ZERO, GL_ONE_MINUS_SRC_COLOR, GL_ZERO, GL_ONE",
        "GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA", "GL_TRIANGLE_FAN",
    ), "native screen draw")
    if "glGenTextures" in draw or "glTexImage2D" in draw:
        raise SystemExit("Screen pass must borrow the one resident HudAtlas, not allocate a duplicate texture")
    if "glBufferData(" in draw:
        raise SystemExit("Screen pass must reuse its preallocated bounded VBO, not resize it during a frame")
    supports = function_body(renderer, "bool Gles2HudRenderer::supports_screen_quads(", "screen capability preflight")
    require(supports, (
        "screen_program_ != 0", "screen_vertex_buffer_ != 0", "atlas_texture_ != 0",
        "atlas_width_ == atlas_width", "atlas_height_ == atlas_height",
        "screen_fragment_highp_ || (atlas_width <= 512 && atlas_height <= 512)",
    ), "screen capability preflight")
    initialize = function_body(renderer, "bool Gles2HudRenderer::initialize(", "HUD/screen initialization")
    require(initialize, (
        "glGenBuffers(1, &screen_vertex_buffer_)", f"{max_screen_quads}u * sizeof(Gles2ScreenQuad)",
        "glBufferData(GL_ARRAY_BUFFER", "HudArrayBufferState",
    ), "bounded screen VBO initialization")
    release = function_body(renderer, "void Gles2HudRenderer::release()", "HUD/screen release")
    require(release, (
        "if (screen_vertex_buffer_) glDeleteBuffers(1, &screen_vertex_buffer_)",
        "if (screen_program_) glDeleteProgram(screen_program_)", "screen_fragment_highp_ = false",
    ), "screen resource release")
    abandon = function_body(renderer, "void Gles2HudRenderer::abandon_context()", "HUD/screen context loss")
    require(abandon, (
        "vertex_buffer_ = screen_vertex_buffer_ = atlas_texture_", "screen_program_ = 0",
        "screen_fragment_highp_ = false",
    ), "screen context-loss cleanup")
    require(renderer, (
        "a_rect.xy+half_texel", "fract(f)", "clamp(uv,v_edges.xy,v_edges.zw)",
        "SCREEN_VARYING_PRECISION highp", "SCREEN_VARYING_PRECISION mediump",
        "if(c.a<=0.0) discard", "u_vignette>0.5",
    ), "GLES2 screen shader")
    create_program = function_body(renderer, "bool Gles2HudRenderer::create_program()", "HUD/screen shader setup")
    require(create_program, (
        "glGetShaderPrecisionFormat(GL_FRAGMENT_SHADER, GL_HIGH_FLOAT",
        "screen_fragment_highp_ = highp_precision > 0", "#define SCREEN_HIGHP 1", "#define SCREEN_HIGHP 0",
    ), "fragment precision negotiation")
    require(draw, ("!screen_fragment_highp_ && (atlas_width_ > 512 || atlas_height_ > 512)",), "mediump atlas safety gate")
    empty_return = draw.find("if (quad_count == 0) { error_.clear(); return true; }")
    precision_gate = draw.find("!screen_fragment_highp_ && (atlas_width_ > 512 || atlas_height_ > 512)")
    if empty_return < 0 or precision_gate < 0 or empty_return > precision_gate:
        raise SystemExit("Empty screen frames must not fail the highp atlas-size capability gate")
    require(shader, (
        "out.clip = vec4(pos, 0.0, 1.0)", "f = fract(f)",
        "return clamp(uv, in.edges.xy, in.edges.zw)", "fs_screen_blur", "fs_vignette", "fs_vignette_blur",
    ), "upstream screen shader")

    validator = shutil.which("glslangValidator")
    if args.require_glslang and not validator:
        raise SystemExit("glslangValidator is required for the Android 5 screen shader validation")
    if validator:
        with tempfile.TemporaryDirectory(prefix="pavo-screen-shader-") as temporary:
            temporary_path = Path(temporary)
            for highp in (0, 1):
                for name, stage in (("kScreenVertexShader", "vert"), ("kScreenFragmentShader", "frag")):
                    source = f"#version 100\n#define SCREEN_HIGHP {highp}\n" + cpp_string_initializer(renderer, name)
                    shader_path = temporary_path / f"screen-{highp}.{stage}"
                    shader_path.write_text(source, encoding="utf-8")
                    result = subprocess.run([validator, "-S", stage, str(shader_path)], capture_output=True, text=True, check=False)
                    if result.returncode != 0:
                        raise SystemExit(f"GLSL ES 1.00 {stage} shader (SCREEN_HIGHP={highp}) validation failed:\n{result.stdout}{result.stderr}")
        print("PASS: native screen shaders compile as GLSL ES 1.00 in highp and mediump variants.")

    require(patcher, (
        "native_frame_fields.field(56)?", "screen_field.element_count() != 0",
        "pavo_gles2_supports_screen_quads", "ensure_screen_quads_supported",
        "frame.menu_blur.is_some_and(|radius| radius > 0.0)", "frame.menu_blur_cache",
        "post-processing or menu blur",
    ), "native screen pass patcher")
    # The patcher source names forbidden legacy symbols in its own fail-closed
    # guard. Its generated output is covered by the patcher fixture and by the
    # generated native_rust/runtime checks below; scanning the patcher source
    # itself would reject those intentional guard strings.
    if "!frame.screen.is_empty()" not in patcher:
        raise SystemExit("Patcher must explicitly remove the obsolete field-56 rejection")

    require(native_rust, (
        "fn pavo_gles2_supports_screen_quads(", "ensure_screen_quads_supported(",
    ), "generated Rust native capability preflight")
    for forbidden in ("decode_frame_v1_screen_quads", "pavo_gles2_draw_screen_quads", "pub(crate) fn draw_screen_quads("):
        if forbidden in native_rust:
            raise SystemExit(f"Generated Rust native backend still owns field 56: {forbidden}")
    require(runtime, (
        "let screen_field = native_frame_fields.field(56)?;", "if screen_field.element_count() != 0",
        "self.renderer.ensure_screen_quads_supported(",
        "Frame v1 screen field 56 must be consumed by the native FrameViewV1 stage",
        "frame.menu_blur_cache", 'Some("post-processing or menu blur")',
    ), "generated Game Runtime native screen handoff")
    for forbidden in ("frame_screen_quads", "context.renderer.draw_screen_quads", "decode_frame_v1_screen_quads"):
        if forbidden in runtime:
            raise SystemExit(f"Game Runtime still owns screen field 56: {forbidden}")
    require(frame_patcher, (
        "Frame v1 screen field 56 must be consumed by the native FrameViewV1 stage",
        '25 => "screen-effects native field-56 pass"',
    ), "native Frame-body fail-closed screen barrier")
    for forbidden in ("frame_screen_quads", "context.renderer.draw_screen_quads"):
        if forbidden in frame_patcher:
            raise SystemExit(f"Native-build template still routes field 56 through Rust: {forbidden}")

    prefix = (CPP / "gles2_frame_submit_prefix.h").read_text(encoding="utf-8")
    require(prefix, (
        "ScreenEffectsBarrier = 25u",
        "if (!barrier(10u)) return fail(FrameSubmitPrefixStageV1::ScreenEffectsBarrier);",
        "if (!barrier(11u)) return fail(FrameSubmitPrefixStageV1::CrosshairBarrier);",
        "if (!barrier(12u)) return fail(FrameSubmitPrefixStageV1::HudBarrier);",
        "if (!barrier(13u)) return fail(FrameSubmitPrefixStageV1::PresentBarrier);",
    ), "native Frame-body screen ordering")
    hand = prefix.find("if (!draw_pass(13u)) return fail(FrameSubmitPrefixStageV1::Hand);")
    see_through = prefix.find("if (!draw_pass(10u)) return fail(FrameSubmitPrefixStageV1::SeeThrough);")
    screen = prefix.find("if (!barrier(10u)) return fail(FrameSubmitPrefixStageV1::ScreenEffectsBarrier);")
    crosshair = prefix.find("if (!barrier(11u)) return fail(FrameSubmitPrefixStageV1::CrosshairBarrier);")
    hud = prefix.find("if (!barrier(12u)) return fail(FrameSubmitPrefixStageV1::HudBarrier);")
    present = prefix.find("if (!barrier(13u)) return fail(FrameSubmitPrefixStageV1::PresentBarrier);")
    submit = runtime.find("pavo_gles2_submit_frame_prefix_v1(")
    hud_init = runtime.find("self.renderer.ensure_hud_initialized(&frame_hud)?;")
    preflight = runtime.find("ensure_screen_quads_supported(")
    begin_frame = runtime.find("self.begin_frame(generation, frame_clear)?;")
    if min(hand, see_through, screen, crosshair, hud, present, submit) < 0 or not (
        see_through < hand < screen < crosshair < hud < present
    ):
        raise SystemExit("Game pass order must remain see-through -> Hand -> native screen -> crosshair -> HUD -> present")
    if min(hud_init, preflight, begin_frame) < 0 or not hud_init < preflight < begin_frame:
        raise SystemExit("Screen fragment precision and HudAtlas capability must be checked before begin_frame clears the surface")
    if runtime.find("self.renderer.upload_hud_patches(&frame_hud)?;") > submit:
        raise SystemExit("HUD atlas glyph/animation patches must be uploaded before native screen sampling")

    print("Frame v1 field-56 native screen pass contract checks passed.")


if __name__ == "__main__":
    main()


