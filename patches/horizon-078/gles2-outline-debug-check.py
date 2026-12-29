#!/usr/bin/env python3
"""Source-level contract checker for the Frame v1 GLES2 outline/debug passes."""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[2]
PATCHES = ROOT / "patches/horizon-078"
CPP = ROOT / "tools/gles2-hud-prototype/app/src/main/cpp"
UPSTREAM = ROOT / "upstream/horizon-078/crates/horizon-client-render/src"


def read(path: Path) -> str:
    if not path.is_file():
        raise SystemExit(f"Missing required source: {path}")
    return path.read_text(encoding="utf-8")


def require(source: str, needle: str, label: str) -> None:
    if needle not in source:
        raise SystemExit(f"Disconnected or incorrect {label}: missing {needle!r}")


def ordered(source: str, needles: list[str], label: str) -> None:
    cursor = -1
    for needle in needles:
        found = source.find(needle, cursor + 1)
        if found < 0:
            raise SystemExit(f"Incorrect {label}: {needle!r} is missing or out of order")
        cursor = found


schema = json.loads(read(PATCHES / "android5-frame-v1-wire-schema.json"))
fields = {field["id"]: field for field in schema["fields"]}
expected_types = {29: "SLICE_F64X6", 30: "BOOL32", 31: "BOOL32",
                  32: "SLICE_F32X8", 33: "SLICE_F32X8", 34: "SLICE_F32X8"}
for field_id, value_type in expected_types.items():
    if fields[field_id]["value_type"] != value_type:
        raise SystemExit(f"Frame v1 field {field_id} no longer has {value_type}")
for field_id in (32, 33, 34):
    spans = schema["finite_validation"]["fields"][str(field_id)]
    expected = [{"offset": 0, "width": 24, "kind": "f32"},
                {"offset": 28, "width": 4, "kind": "f32"}]
    if spans.get("element_stride") != 32 or spans.get("spans") != expected:
        raise SystemExit(f"Frame v1 field {field_id} finite validation must skip packed ARGB bytes [24,28)")
abi_header = read(CPP / "horizon_gles2_frame_v1.h")
for field_id in (32, 33, 34):
    require(abi_header, f"{{{field_id}u, 0u, 24u, 4u}}", f"native Frame v1 field {field_id} endpoint finite span")
    require(abi_header, f"{{{field_id}u, 28u, 4u, 4u}}", f"native Frame v1 field {field_id} width finite span")
abi_generator = read(PATCHES / "renderer-frame-v1-abi.py")
require(abi_generator, 'finite_entries = schema.get("finite_validation", {}).get("fields", {})', "schema-derived Rust finite-span generation")

wgsl = read(UPSTREAM / "terrain.wgsl")
for expression, label in (
    ("let position = select(start, end, vertex >= 2u);", "line endpoint selection"),
    ("let normal = normalize(end - start);", "outline normal"),
    ("let view_shrink = 1.0 - 1.0 / 256.0;", "perspective view shrink"),
    ("globals.outline_params.w", "outline projection layering"),
    ("let screen = globals.outline_params.xy;", "framebuffer-space width"),
    ("vec2(-direction.y, direction.x) * width / screen", "pixel-width expansion"),
    ("if offset.x < 0.0 { offset = -offset; }", "line offset orientation"),
    ("if vertex % 2u != 0u { offset = -offset; }", "alternating quad edges"),
    ("out.color = argb.zyxw;", "little-endian ARGB swizzle"),
    ("return apply_fog(in.color, in.spherical, in.cylindrical);", "line fog"),
):
    require(wgsl, expression, label)
for entry in ("fn outline_clip(", "@vertex fn vs_line(", "@vertex fn vs_debug_line(",
              "@fragment fn fs_line(", "@fragment fn fs_debug_line("):
    require(wgsl, entry, "vanilla line shader entry point")

gfx = read(UPSTREAM / "gfx.rs")
for expression, label in (
    ("2.5f32.max(width as f32 / 1920.0 * 2.5)", "vanilla outline width"),
    ("1.0 - 1.0 / 4096.0", "outline layer scale"),
    ("stroke(0xff00_0000, 7.0)", "high-contrast black stroke"),
    ("stroke(0xff57_ffe1, width)", "high-contrast teal stroke"),
    ("stroke(0x6600_0000, width)", "ordinary translucent black stroke"),
    ("const MAX_OUTLINE_EDGES: u64 = 256;", "outline edge cap"),
    ("wgpu::CompareFunction::GreaterEqual", "reversed-Z depth compare"),
):
    require(gfx, expression, label)
ordered(gfx, [
    "pass.set_pipeline(&self.lines_secondary);",
    "pass.set_pipeline(&self.lines);",
], "high-contrast outline stroke order")
ordered(gfx, [
    "if outline_edges > 0 && !frame.outline_after_terrain",
    "if debug_depth > 0",
    "if debug_top > 0",
    "if outline_edges > 0 && frame.outline_after_terrain",
], "outline/debug/translucent pass ordering")
ordered(gfx, [
    "if translucent_particle_quads > 0 && !oit_on",
    "if outline_edges > 0 && frame.outline_after_terrain",
], "deferred outline after translucent particles")
require(gfx, "let crosshair_globals = Globals {", "crosshair globals")
require(gfx, "hand_projection * view", "crosshair hand projection without bob")
require(gfx, "fog_color: [0.0; 4]", "crosshair no-fog configuration")
ordered(gfx, [
    "// GameRenderer.render3dHud: the debug crosshair after the hand and",
    "if crosshair > 0 {",
    "pass.set_pipeline(&self.debug_lines_on_top);",
    "self.hud.draw_range(",
], "crosshair-after-world-before-HUD ordering")

line_h = read(CPP / "gles2-line-renderer.h")
line_cpp = read(CPP / "gles2-line-renderer.cpp")
for expression, label in (
    ("constexpr float corners[6] = {0.0f, 1.0f, 2.0f, 2.0f, 1.0f, 3.0f};", "TriangleStrip to triangle-list expansion"),
    ("glDrawArrays(GL_TRIANGLES", "portable triangle drawing"),
    ("glDepthFunc(GL_GEQUAL);", "reversed-Z GLES2 depth compare"),
    ("glDepthMask(depth_write ? GL_TRUE : GL_FALSE);", "per-pass depth writes"),
    ("glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE);", "line color writes"),
    ("glBlendFuncSeparate(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA);", "WGPU alpha blend factors"),
    ("a_argb.bgra", "GLES2 little-endian ARGB swizzle"),
    ("linear_fog(v_spherical", "spherical/cylindrical fog"),
    ("1.0 - 1.0 / 256.0", "line shader view shrink"),
    ("staging_.capacity() < line_count * 54u", "pre-clear CPU triangle reservation"),
    ("staging_.reserve(line_count * 54u)", "bounded triangle staging"),
    ("kMaxLineRecords = 16'384", "native per-pass allocation limit"),
):
    require(line_cpp, expression, label)
if "GL_LINES" in line_cpp or "glLineWidth" in line_cpp or "glLineWidth" in line_h:
    raise SystemExit("GLES2 line renderer must not rely on GL_LINES or nonportable wide lines")
require(line_h, "bool reserve(std::size_t line_count);", "pre-clear line reservation API")

bridge_h = read(CPP / "horizon_gles2_bridge.h")
bridge_cpp = read(CPP / "horizon_gles2_bridge.cpp")
cmake = read(CPP / "CMakeLists.txt")
for symbol in ("pavo_gles2_initialize_lines", "pavo_gles2_reserve_lines", "pavo_gles2_draw_lines"):
    require(bridge_h, symbol, f"C++ bridge declaration {symbol}")
    require(bridge_cpp, f'extern "C" int {symbol}', f"C++ bridge implementation {symbol}")
for lifecycle in ("line_renderer.release()", "line_renderer.abandon_context()"):
    require(bridge_cpp, lifecycle, f"line renderer lifecycle {lifecycle}")
require(cmake, "gles2-line-renderer.cpp", "prototype CMake source list")

# The same world-frame transaction now includes the camera-relative hand after
# see-through text. Its depth clear must be full-surface reversed-Z and restore
# the scissor, depth write mask and clear value before the entity draw.
terrain_h = read(CPP / "gles2_terrain_renderer.h")
terrain_cpp = read(CPP / "gles2_terrain_renderer.cpp")
entity_pass_policy = read(CPP / "gles2_frame_entity_pass_policy.h")
for expression, label in (
    ("bool clear_depth_for_hand();", "first-person depth-clear API"),
):
    require(terrain_h, expression, label)
for expression, label in (
    ("bool Gles2TerrainRenderer::clear_depth_for_hand()", "first-person depth-clear implementation"),
    ("glDisable(GL_SCISSOR_TEST)", "full-surface first-person depth clear"),
    ("glDepthMask(GL_TRUE)", "writable first-person depth clear"),
    ("glClear(GL_DEPTH_BUFFER_BIT)", "depth-only first-person clear"),
    ("execute_hand_depth_clear_v1(", "unconditional first-person clear-state restoration"),
    ("glClearDepthf(value)", "parameterized clear-depth restore"),
    ("glDepthMask(enabled ? GL_TRUE : GL_FALSE)", "parameterized depth-mask restore"),
):
    require(terrain_cpp, expression, label)
require(bridge_cpp, "handle->renderer.clear_depth_for_hand()", "native-prefix first-person depth clear")
require(bridge_h, "const float mvp[16], const float hand_mvp[16], const float crosshair_mvp[16]", "validated hand and crosshair MVP C ABI inputs")
require(read(CPP / "gles2_frame_submit_prefix.h"), "set_clear_depth(0.0f)", "reversed-Z first-person depth value")

# End sky and End flash share Horizon's celestial shader/blend/depth contract.
for expression, label in (
    ("bool celestial = false", "celestial batch mode API"),
    ("uniform float u_celestial;", "celestial shader selector"),
    ("vec4 celestial_color = texel * v_color * vec4(light, 1.0);", "vanilla celestial texture/light equation"),
    ("vec3 added = celestial_color.rgb * celestial_color.a;", "premultiplied celestial addition"),
    ("float mark = 1.0 - 0.7 * (4.0 - effective_tier) / 4.0;", "celestial HDR tier mark"),
    ("glBlendFuncSeparate(static_cast<GLenum>(entity_gl_state.src_rgb),", "shared celestial/entity blend-state application"),
    ("glDepthFunc(entity_gl_state.depth_function == EntityDepthFunction::Always ? GL_ALWAYS : GL_GEQUAL);", "shared entity/celestial depth-function application"),
    ("glDepthMask(entity_gl_state.depth_write);", "shared entity/celestial depth-write application"),
    ("celestial_mode, false, nullptr, 1.0f,", "celestial uniform propagation and default section visibility"),
):
    require(terrain_h + terrain_cpp, expression, label)
for expression, label in (
    ("state.depth_function = (policy.see_through || policy.celestial)", "celestial and see-through always-pass depth policy"),
    ("!policy.translucent_item && !policy.celestial", "celestial depth-write disable policy"),
    ("EntityDepthFunction::Always : EntityDepthFunction::Gequal", "reversed-Z celestial/see-through comparison policy"),
    ("} else if (policy.celestial) {", "celestial blend policy branch"),
    ("state.src_rgb = EntityBlendFactor::One;", "celestial additive RGB source factor"),
    ("state.dst_rgb = EntityBlendFactor::One;", "celestial additive RGB destination factor"),
    ("state.src_alpha = EntityBlendFactor::Zero;", "celestial destination-alpha preservation factor"),
    ("state.dst_alpha = EntityBlendFactor::OneMinusSrcAlpha;", "celestial destination-alpha factor"),
):
    require(entity_pass_policy, expression, label)
require(bridge_h, "pavo_gles2_draw_celestial_batch", "celestial C ABI declaration")
require(bridge_cpp, 'extern "C" int pavo_gles2_draw_celestial_batch', "celestial C ABI implementation")
require(terrain_cpp, "std::fabs(overlay - 2.0f) > 0.001f", "celestial batches require the vanilla unlit overlay")
require(terrain_cpp, "vertices[i].light[0] != 0 || vertices[i].light[1] != 0", "celestial batches reject nonzero packed light")
vertex_start = terrain_cpp.find('const char* kVertexShader = R"GLSL(')
fragment_start = terrain_cpp.find('const char* kTranslucentFragmentShader = R"GLSL(', vertex_start)
if vertex_start < 0 or fragment_start <= vertex_start:
    raise SystemExit("Could not isolate the GLES2 entity vertex shader")
celestial_vertex_shader = terrain_cpp[vertex_start:fragment_start]
if "u_celestial" in celestial_vertex_shader or "gl_Position = vec4(clip.xy, 0.0, clip.w)" in celestial_vertex_shader:
    raise SystemExit("Celestial vertices must use the same vs_entity transform as the pinned WGPU pipeline")
celestial_start = gfx.find("let celestial_descriptor = wgpu::RenderPipelineDescriptor {")
celestial_end = gfx.find("let celestial_pipeline = device.create_render_pipeline(&celestial_descriptor);", celestial_start)
if celestial_start < 0 or celestial_end <= celestial_start:
    raise SystemExit("Could not isolate the pinned WGPU celestial pipeline descriptor")
require(gfx[celestial_start:celestial_end], 'entry_point: Some("vs_entity")', "upstream celestial vertex entry point")
require(gfx[celestial_start:celestial_end], 'entry_point: Some("fs_sky_celestial")', "upstream celestial fragment entry point")

native_build = read(PATCHES / "gles2-native-build.py")
frame_abi_patcher = read(PATCHES / "renderer-frame-v1-abi.py")
require(frame_abi_patcher, "layer: 2,", "End sky uses the vanilla unlit celestial overlay")
require(frame_abi_patcher, "light: 0,", "End sky does not sample the lightmap")
require(frame_abi_patcher, "assert_eq!(vertices[0].layer, 2);", "End sky overlay regression assertion")
require(frame_abi_patcher, "assert_eq!(vertices[0].light, 0);", "End sky lightmap bypass regression assertion")
require(frame_abi_patcher, "vertex.layer == 2 && vertex.light == 0", "all End sky vertices use the unlit overlay")
require(frame_abi_patcher, "end_sky_mesh_matches_upstream_full_vertex_snapshots", "three pinned upstream full-mesh SHA-256 snapshots")
for symbol in (
    "decode_frame_v1_f64x6_records", "decode_frame_v1_line_records",
    "pavo_gles2_initialize_lines", "pavo_gles2_reserve_lines", "pavo_gles2_draw_lines",
    "self.renderer.ensure_lines_initialized(line_capacity)",
):
    require(native_build, symbol, f"Rust/Runtime connection {symbol}")
for field_id in (29, 30, 31, 32, 33, 34):
    require(native_build, f"native_frame_fields.field({field_id})?", f"Frame v1 field {field_id} consumer")
for draw in (
    "context.renderer.draw_lines(\n                    context.debug_lines,",
    "context.renderer.draw_lines(\n                    context.debug_lines_on_top,",
):
    require(native_build, draw, "runtime GLES2 line draw call")
require(native_build, "5 => Err(", "deferred outline Rust callback fails closed")
require(native_build, "Frame v1 deferred outline must be consumed by the native FrameViewV1 stage", "deferred outline Rust callback fails closed")
require(native_build, "17 => \"deferred outline native pass\"", "deferred outline native stage failure reporting")
require(bridge_cpp, "if (event_id == PAVO_FRAME_BARRIER_DEFERRED_OUTLINE)", "native deferred outline Frame barrier")
require(bridge_cpp, "pavo_gles2_draw_lines(\n                            handle, outline_secondary, outline_secondary_count", "native secondary outline draw")
require(bridge_cpp, "pavo_gles2_draw_lines(\n                        handle, outline_primary, outline_primary_count", "native primary outline draw")

require(native_build, "pub(crate) const MAX_GLOWING_OUTLINE_VERTICES: usize = 65_536;", "bounded Frame v1 field-40 outline budget")
require(native_build, "decode_frame_v1_entity_outline_vertices_into(", "direct four-vertex Frame v1 field-40 decoder")
require(native_build, "native_frame_fields.field(40)?, &mut self.glowing_scratch", "Frame v1 field-40 native outline decode")
require(native_build, "self.renderer.prepare_entity_outline(&self.glowing_scratch, drawable_size, &native_mvp)?;", "pre-clear field-40 outline resource/VBO preparation")
require(native_build, "!super::gles2_native::entity_quad_metadata_is_valid(frame.hand)", "hand quad metadata preflight")
require(native_build, "!super::gles2_native::hand_layers_supported(frame.hand)", "unsupported hand material preflight")
require(native_build, "hand_materials_accept_vanilla_hurt_white_flash_and_glint_overlays", "hand material regression tests")
require(native_build, "let hand_mvp = (hand_projection * frame_bob * frame_view.view).to_cols_array();", "vanilla hand projection with bob")
require(native_build, "hand_mvp.as_ptr(), crosshair_mvp.as_ptr(), relative_origin.as_ptr(),", "hand MVP and camera-relative origin passed to native prefix")
require(native_build, "pub(crate) fn celestial_layers_supported(", "End flash layer preflight")
require(native_build, "&& vertex.light == 0", "End flash uses the vanilla zero-light vertex payload")
require(native_build, "let invalid_light = horizon_client_render::mesher::Vertex { light: 0x0f0f, ..valid };", "End flash nonzero-light rejection fixture")
require(native_build, "pub(crate) fn end_sky_uv_supported(", "End sky atlas UV preflight")
require(native_build, "celestial_materials_accept_only_sky_body_overlay_and_known_tiers", "End flash tier/OIT/normal regression tests")
require(native_build, "end_sky_atlas_uv_must_be_a_finite_normalized_rectangle", "End sky UV regression tests")
require(native_build, "self.draw_end_sky(uv, &native_mvp)?;", "End sky dome draw before native prefix")
require(native_build, "vertex.layer != 2 || vertex.light != 0 || vertex.normal != [0; 4]", "End sky source mesh material preflight")
require(native_build, "frame.end_sky && frame.end_sky_sprite.is_none() && !frame.celestial.is_empty()", "End flash requires a resident End sky sprite")
require(native_build, "self.end_sky_cache = None;", "release stale End sky CPU mesh when its sprite is absent")
preflight_start = native_build.find("let unsupported = if frame.title")
preflight_end = native_build.find("if let Some(pass) = unsupported", preflight_start)
if preflight_start < 0 or preflight_end < 0:
    raise SystemExit("Could not isolate the Frame preflight before the native field decoders")
preflight = native_build[preflight_start:preflight_end]
if "frame_end_sky" in preflight:
    raise SystemExit("Frame preflight references a decoded local before its declaration")
require(native_build, "self.renderer.draw_celestial_batch(", "End flash celestial pass")
require(native_build, "self.renderer.draw_celestial_batch(vertices, mvp, &[0.0; 3], false)", "End sky dome celestial pass")
require(native_build, "frame.dark_disc", "dark-disc fail-closed gate")
stars_patcher = read(PATCHES / "gles2-stars.py")
require(stars_patcher,
        "if frame_skybox && !frame_underwater && !frame_sky_blocked && !frame_end_sky",
        "vanilla stars pass visibility gate")
for marker, label in (
    ("decode_frame_v1_bool32(native_frame_fields.field(21)?, 21)", "Frame v1 sky-blocked decoder"),
    ("decode_frame_v1_bool32(native_frame_fields.field(22)?, 22)", "Frame v1 skybox decoder"),
):
    require(stars_patcher, marker, label)
for stale in ("frame.skybox", "frame.underwater", "frame.sky_blocked", "frame.end_sky"):
    if stale in stars_patcher:
        raise SystemExit(f"Stars patcher must not use pre-bind Frame visibility field {stale}")
require(stars_patcher, "self.renderer.draw_stars(&matrix, brightness)?", "vanilla stars pass draw")
require(native_build, "if frame_end_sky && !frame_underwater && !frame_sky_blocked", "underwater and sky-blocked frames suppress the End sky dome")
ordered(native_build, [
    "self.renderer.prepare_weather(&self.weather_scratch)?;",
    "let framebuffer_size = self.begin_frame(generation, frame_clear)?;",
    "self.draw_end_sky(uv, &native_mvp)?;",
    "let draw_celestial = !frame_underwater && !frame_sky_blocked",
    "let submit_code = unsafe {",
], "End sky/flash and native Frame prefix order")
if "self.renderer.clear_depth_for_hand()?;" in native_build or "NativeFrameEntityPassV1::Hand" in native_build:
    raise SystemExit("First-person Hand clear/draw must be owned by the native Frame prefix")
require(native_build, "!frame.screen.is_empty() || !frame.post_effects.effects.is_empty()", "screen/post fail-closed guard")
require(native_build, "horizon_client_render::gfx::outline_vertices(\n            &frame_outline[..outline_edges], glam::DVec3::from_array(frame_camera)", "camera-relative outline conversion")
require(native_build, "frame_outline_after_terrain", "outline-after-translucent selector")
require(native_build, "frame_outline_high_contrast", "high-contrast selector")
require(native_build, "outline_primary.as_ptr().cast::<f32>()", "deferred outline primary batch passed to native prefix")
require(native_build, "outline_secondary.as_ptr().cast::<f32>()", "deferred outline secondary batch passed to native prefix")
require(native_build, "i32::from(frame_outline_after_terrain)", "deferred outline draw selector passed to native prefix")
require(native_build, "i32::from(frame_outline_high_contrast)", "deferred outline high-contrast selector passed to native prefix")
require(native_build, "if lines.is_empty() { return Ok(()); }", "empty line slices do not require GL initialization")
require(native_build, "const MAX_DEBUG_LINE_RECORDS: usize = 16_384;", "Frame debug line allocation limit")
require(native_build, "count > MAX_DEBUG_LINE_RECORDS", "oversized debug line frame rejected before clear")
require(native_build, "frame_outline.len().min(256)", "upstream outline edge cap")
require(native_build, "native_frame_fields.field(55)", "crosshair hand-FOV Frame v1 decode")
require(native_build, "hand_projection * frame_view.view", "crosshair matrix without bob or spin")
require(bridge_cpp, "1.0f - 1.0f / 4096.0f,\n                            1, 1, 0, 1", "secondary outline flags")
require(bridge_cpp, "1.0f - 1.0f / 4096.0f,\n                        1, 1, 1, 1", "primary outline flags")
require(native_build, "1.0, false, true, false, true", "depth-tested debug line flags")
require(native_build, "1.0, false, false, false, true", "debug on-top flags")
require(native_build, "1.0 - 1.0 / 4096.0, true, true, false, true", "early secondary outline flags")
require(native_build, "1.0 - 1.0 / 4096.0, true, true, true, true", "early primary outline flags")
require(bridge_cpp, "if (event_id == PAVO_FRAME_BARRIER_DEFERRED_OUTLINE)", "native deferred outline event 5")
require(bridge_cpp, "pavo_gles2_draw_lines(\n                            handle, outline_secondary, outline_secondary_count", "native secondary deferred outline draw")
require(bridge_cpp, "pavo_gles2_draw_lines(\n                        handle, outline_primary, outline_primary_count", "native primary deferred outline draw")
require(bridge_cpp, "outline_primary_count > 16384u", "native deferred outline primary count cap")
require(bridge_cpp, "outline_secondary_count > 16384u", "native deferred outline secondary count cap")
require(bridge_cpp, "Frame v1 native deferred-outline pass failed; later stages were not submitted", "native deferred outline fail-stop")
require(bridge_h, "const float* outline_primary, std::size_t outline_primary_count", "native prefix primary outline arguments")
require(bridge_h, "const float* outline_secondary, std::size_t outline_secondary_count", "native prefix secondary outline arguments")
require(bridge_cpp, "1.0f, false, false, false, false", "native crosshair no-depth/no-fog flags")
if line_cpp.index("if (line_count == 0) return true;") > line_cpp.index("if (!program_ || !vbo_"):
    raise SystemExit("empty native line draws must return before requiring GL objects")
ordered(native_build, [
    "self.renderer.ensure_hud_initialized(&frame_hud)?;",
    "self.renderer.prepare_entity_outline(&self.glowing_scratch, drawable_size, &native_mvp)?;",
    "self.begin_frame(generation, frame_clear)?;",
], "field-40 outline allocation/upload before the frame clear")
ordered(native_build, [
    "native_frame_fields.field(55)",
    "let hand_projection = glam::Mat4::from_cols_array(",
    "let crosshair_mvp = (hand_projection * frame_view.view).to_cols_array();",
], "crosshair hand-FOV decode and projection")

build_list = native_build[native_build.find('for name in ('):native_build.find('):', native_build.find('for name in ('))]
require(build_list, '"gles2-line-renderer.cpp"', "native source copy list")
require(native_build, '.file(native.join("gles2-line-renderer.cpp"))', "Android C++ build source")


# Keep the sky/stars and native Frame-prefix callback topology connected to the
# generated Rust Runtime and to the synchronous C++ transaction.
prefix_header = read(CPP / "gles2_frame_submit_prefix.h")
prefix_test = read(ROOT / "tools/gles2-hud-prototype/app/src/test/cpp/gles2_frame_submit_prefix_test.cpp")
sky_patcher = read(PATCHES / "gles2-sky-background.py")
require(bridge_cpp, "const auto& hand_field = fields[53u]", "Frame v1 native hand field-54 dispatch")
require(bridge_cpp, "execute_hand_pass_v1(", "empty/mixed hand clear-and-draw dispatch")
require(bridge_cpp, "hand_mvp_is_valid_v1(hand_mvp)", "finite hand MVP C ABI validation")
require(bridge_cpp, "PAVO_FRAME_ENTITY_PASS_HAND", "Frame v1 native hand material pass")
require(native_build, "native_frame_fields.field(52)?.element_count() > 0", "End flash Frame v1 field 52 presence gate")
require(native_build, "if let Some(uv) = frame_end_sky_sprite", "optional End sky sprite gate")
require(native_build, "self.draw_end_sky(uv, &native_mvp)?;", "End sky dome draw before native prefix")
require(sky_patcher, "frame.dark_disc", "dark-disc Frame v1 gate")
require(native_build, "3 => Err(", "dark-disc Rust callback fails closed")
require(native_build, "2 => Err(", "night-stars Rust callback fails closed")
require(bridge_cpp, "if (event_id == PAVO_FRAME_BARRIER_DARK_DISC)", "native dark-disc Frame barrier")
require(bridge_cpp, "if (event_id == PAVO_FRAME_BARRIER_NIGHT_STARS)", "native night-stars Frame barrier")
require(stars_patcher, '"            frame_stars: None,\\n", "            frame_stars,\\n"', "stars payload passed into prefix context")
require(native_build, "let draw_celestial = !frame_underwater && !frame_sky_blocked\n            && native_frame_fields.field(52)?.element_count() > 0;", "underwater and sky-blocked frames suppress celestial bodies")
require(native_build, "if frame_end_sky && !frame_underwater && !frame_sky_blocked", "underwater and sky-blocked frames suppress the End sky dome")
ordered(stars_patcher, [
    "let decoded_stars = super::gles2_native::decode_frame_v1_stars(native_frame_fields.field(53)?)?;",
    "self.renderer.prepare_weather(&self.weather_scratch)?;",
    '"            frame_stars: None,\\n", "            frame_stars,\\n"',
], "field-53 decode, pre-clear VBO preparation and prefix payload wiring")
ordered(native_build, [
    "self.renderer.prepare_weather(&self.weather_scratch)?;",
    "let framebuffer_size = self.begin_frame(generation, frame_clear)?;",
], "weather/star preparation anchor before frame clear")
ordered(prefix_header, [
    "if (!draw_pass(11u))",
    "if (!barrier(2u))",
    "if (!barrier(3u))",
    "if (!barrier(1u))",
    "if (!draw_pass(0u))",
    "if (!draw_pass(1u))",
    "if (!draw_pass(2u))",
    "if (!draw_pass(3u))",
    "if (!draw_pass(4u))",
    "if (!draw_pass(5u))",
    "if (!draw_pass(12u))",
    "if (!draw_pass(6u))",
    "if (!draw_pass(9u))",
    "if (!barrier(4u)) return fail(FrameSubmitPrefixStageV1::PostAdditiveTerrainBarrier);",
    "if (!draw_pass(7u)) return fail(FrameSubmitPrefixStageV1::TranslucentParticle);",
    "if (!barrier(5u)) return fail(FrameSubmitPrefixStageV1::DeferredOutlineBarrier);",
    "if (!draw_pass(8u)) return fail(FrameSubmitPrefixStageV1::CrumblingTranslucent);",
    "if (!barrier(6u)) return fail(FrameSubmitPrefixStageV1::CloudsBarrier);",
    "if (!barrier(7u)) return fail(FrameSubmitPrefixStageV1::WeatherBarrier);",
    "if (!barrier(8u)) return fail(FrameSubmitPrefixStageV1::BorderBarrier);",
    "if (!draw_pass(10u)) return fail(FrameSubmitPrefixStageV1::SeeThrough);",
    "if (!draw_pass(13u)) return fail(FrameSubmitPrefixStageV1::Hand);",
], "synchronous native Frame submit prefix pass order")
require(prefix_header, "PostAdditiveTerrainBarrier = 15u", "post-Additive callback failure-stage identity")
require(prefix_header, "if (!draw_pass(11u))", "native celestial prefix pass")
require(prefix_header, "TranslucentParticle = 16u", "native translucent-particle failure-stage identity")
for marker in (
    "DeferredOutlineBarrier = 17u", "CrumblingTranslucent = 18u", "CloudsBarrier = 19u",
    "WeatherBarrier = 20u", "BorderBarrier = 21u", "SeeThrough = 22u", "Hand = 23u",
):
    require(prefix_header, marker, "post-translucent Frame prefix failure-stage identity")
require(bridge_h, "const double frame_camera[3],", "native prefix lightning camera input")
require(bridge_h, "PAVO_FRAME_BARRIER_POST_ADDITIVE_TERRAIN = 4u", "post-Additive callback event")
require(bridge_h, "Remaining callbacks are synchronous on the EGL owner thread and never retained.", "synchronous prefix callback contract")
for marker in (
    "PAVO_FRAME_BARRIER_DEFERRED_OUTLINE = 5u", "PAVO_FRAME_BARRIER_CLOUDS = 6u",
    "PAVO_FRAME_BARRIER_WEATHER = 7u", "PAVO_FRAME_BARRIER_WORLD_BORDER = 8u",
):
    require(bridge_h, marker, "post-translucent Frame barrier event ID")
ordered(bridge_cpp, [
    "if (pass_id == 12u)",
    "pavo_gles2_draw_frame_lightning_v1(",
    "if (pass_id == 13u)",
    "execute_hand_pass_v1(",
    "handle->renderer.clear_depth_for_hand()",
    "PAVO_FRAME_ENTITY_PASS_HAND",
    "return pavo_gles2_draw_frame_entity_pass_v1(",
    "FrameSubmitPrefixStageV1::Lightning",
    "FrameSubmitPrefixStageV1::EnergySwirl",
    "FrameSubmitPrefixStageV1::Additive",
    "FrameSubmitPrefixStageV1::PostAdditiveTerrainBarrier",
    "FrameSubmitPrefixStageV1::TranslucentParticle",
    "FrameSubmitPrefixStageV1::DeferredOutlineBarrier",
    "FrameSubmitPrefixStageV1::CrumblingTranslucent",
    "FrameSubmitPrefixStageV1::CloudsBarrier",
    "FrameSubmitPrefixStageV1::WeatherBarrier",
    "FrameSubmitPrefixStageV1::BorderBarrier",
    "FrameSubmitPrefixStageV1::SeeThrough",
    "FrameSubmitPrefixStageV1::Hand",
], "native prefix lightning and entity pass dispatch/error handling")
ordered(bridge_cpp, [
    "if (event_id == PAVO_FRAME_BARRIER_DARK_DISC)",
    "if (event_id == PAVO_FRAME_BARRIER_DEFERRED_OUTLINE)",
    "handle, outline_secondary, outline_secondary_count",
    "handle, outline_primary, outline_primary_count",
    "if (event_id == PAVO_FRAME_BARRIER_CLOUDS)",
    "pavo_gles2_draw_clouds(",
    "if (event_id == PAVO_FRAME_BARRIER_WEATHER)",
    "handle->weather_renderer.draw(",
    "if (event_id == PAVO_FRAME_BARRIER_WORLD_BORDER)",
    "pavo_gles2_draw_border(handle, mvp, &transforms, border_sides, border_side_count)",
], "native Frame sky/deferred-outline/cloud/weather/border draw order")
ordered(bridge_cpp, [
    "if (event_id == PAVO_FRAME_BARRIER_DEFERRED_OUTLINE)",
    "pavo_gles2_draw_lines(",
    "pavo_gles2_draw_lines(",
    "if (event_id == PAVO_FRAME_BARRIER_CLOUDS)",
], "native deferred outline secondary/primary draws before native clouds")
require(bridge_cpp, "post-Additive Rust outline/debug/translucent-terrain barrier failed", "post-Additive callback failure reporting")
require(bridge_cpp, "Frame v1 native deferred-outline pass failed; later stages were not submitted",
        "native deferred-outline failure reporting")
require(native_build, "frame_camera.as_ptr(),\n                native_mvp.as_ptr()", "borrowed Frame camera passed to native prefix")
require(native_build, "native_mvp.as_ptr(), hand_mvp.as_ptr(), crosshair_mvp.as_ptr(), relative_origin.as_ptr(),", "native Frame prefix hand and crosshair MVP inputs")
for marker in (
    "outline_primary.as_ptr().cast::<f32>()", "outline_primary.len()",
    "outline_secondary.as_ptr().cast::<f32>()", "outline_secondary.len()",
    "i32::from(frame_outline_after_terrain)", "i32::from(frame_outline_high_contrast)",
    "native_fog_color.as_ptr()", "native_fog_range.as_ptr()",
    "framebuffer_size[0] as f32", "framebuffer_size[1] as f32",
):
    require(native_build, marker, "native deferred-outline Frame v1 input handoff")
runtime_prefix_start = native_build.find("let submit_code = unsafe {")
runtime_prefix_end = native_build.find("if submit_code != 1 {", runtime_prefix_start)
if runtime_prefix_start < 0 or runtime_prefix_end < 0:
    raise SystemExit("Could not isolate the native Frame prefix call")
runtime_prefix = native_build[runtime_prefix_start:runtime_prefix_end]
if "self.renderer.draw_frame_lightning_v1(" in runtime_prefix or \
        "NativeFrameEntityPassV1::EnergySwirl" in runtime_prefix or \
        "NativeFrameEntityPassV1::Additive" in runtime_prefix:
    raise SystemExit("Lightning/EnergySwirl/Additive remain split into direct Rust calls after the native prefix")
if "NativeFrameEntityPassV1::TranslucentParticle" in runtime_prefix:
    raise SystemExit("TranslucentParticle must be submitted natively after the post-Additive Rust callback")
for marker in (
    "test_exact_prefix_order()",
    "test_callback_failure_stops_every_later_entity_pass()",
    "test_cache_identity_mismatch_fails_before_any_pass_or_callback()",
    "test_entity_pass_failure_stops_every_later_pass()",
    "302u,       // synchronous NIGHT_STARS callback",
    "303u,       // synchronous DARK_DISC callback",
    "301u,       // synchronous OPAQUE_TERRAIN callback",
    "304u,       // synchronous post-Additive early-outline/debug/translucent-terrain callback",
    "207u,       // native TranslucentParticle after the callback",
    "305u,       // native deferred-outline pass",
    "208u,       // native CrumblingTranslucent",
    "306u,       // native clouds pass",
    "307u,       // native weather pass",
    "308u,       // native world-border pass",
    "210u,       // native SeeThrough",
    "213u,       // native Hand depth clear and field-54 draw",
    "FrameSubmitPrefixStageV1::PostAdditiveTerrainBarrier",
    "FrameSubmitPrefixStageV1::TranslucentParticle",
    "FrameSubmitPrefixStageV1::Hand",
    "test_new_native_pass_failures_stop_the_remaining_transaction()",
    "test_empty_and_mixed_hand_clear_draw_order()",
    "test_hand_mvp_must_be_finite_and_present()",
    "test_hand_depth_clear_uses_full_surface_and_restores_state_after_errors()",
):
    require(prefix_test, marker, "native Frame submit prefix regression fixture")
callback_start = native_build.find("unsafe extern \"C\" fn frame_prefix_opaque_terrain_barrier(")
callback_end = native_build.find("#[cfg(test)]", callback_start)
if callback_start < 0 or callback_end < 0:
    raise SystemExit("Rust Frame prefix callback context is missing")
callback = native_build[callback_start:callback_end]
for marker in (
    "outline_primary: &'a [[f32; 8]],",
    "outline_after_terrain: bool,",
    "debug_lines: &'a [[f32; 8]],",
    "debug_lines_on_top: &'a [[f32; 8]],",
    "glowing_scratch: &'a [super::gles2_native::Gles2EntityVertex],",
    "mvp: &'a [f32; 16],",
    "framebuffer_size: [u32; 2],",
):
    require(native_build, marker, "post-Additive Rust callback context payload")
ordered(callback, [
    "4 => {",
    "if !context.outline_after_terrain && !context.outline_primary.is_empty()",
    "context.renderer.draw_lines(\n                            context.outline_secondary",
    "context.renderer.draw_lines(\n                        context.outline_primary",
    "context.renderer.draw_lines(\n                    context.debug_lines,",
    "context.renderer.draw_lines(\n                    context.debug_lines_on_top,",
    "Runtime::draw_sections_parts(",
    "false,\n                    true,",
    "5 => Err(",
    "Frame v1 deferred outline must be consumed by the native FrameViewV1 stage",
], "post-Additive early outline/debug/translucent terrain callback order")
ordered(callback, ["5 => Err(", "Frame v1 deferred outline must be consumed by the native FrameViewV1 stage", "6 => Err(",
                    "Frame v1 clouds must be consumed by the native FrameViewV1 stage", "7 => Err(",
                    "Frame v1 weather must be consumed by the native FrameViewV1 stage", "8 => Err(",
                    "Frame v1 world border must be consumed by the native FrameViewV1 stage"],
        "deferred outline/cloud/native-weather/native-border callback event order")
for marker in (
    "5 => Err(", "Frame v1 deferred outline must be consumed by the native FrameViewV1 stage",
    "6 => Err(", "Frame v1 clouds must be consumed by the native FrameViewV1 stage", "7 => Err(",
    "Frame v1 weather must be consumed by the native FrameViewV1 stage", "8 => Err(",
    "Frame v1 world border must be consumed by the native FrameViewV1 stage",
):
    require(callback, marker, "post-translucent Rust callback implementation")
require(native_build, "let cloud_fog_end = frame_fog_data.as_ref().map_or(2048.0, |fog| fog.cloud_end);",
        "validated cloud fog end for native dark-disc and cloud passes")
require(native_build, "sky_sunrise_fan.as_ptr().cast(), sky_fog_end, cloud_fog_end, i32::from(draw_dark_disc),",
        "native Frame prefix sky/cloud fog handoff")
require(bridge_cpp, "cloud_offset, cloud_colors, cloud_white_uv, cloud_fog_end",
        "native cloud uniforms and fog handoff")
ordered(callback, [
    # Both post-hand outline and field 56 are native FrameViewV1 stages.
    "9 => Err(",
    "Frame v1 post-Hand outline must be consumed by the native FrameViewV1 stage",
    "10 => Err(",
    "11 => Err(",
    "Frame v1 crosshair field 34 must be consumed by the native FrameViewV1 stage",
    "12 => {",
    "*context.hud_ready = false;",
    "context.renderer.draw_hud(context.frame_hud, context.framebuffer_size)?;",
    "*context.hud_ready = true;",
    "13 => {",
    "context.egl.present()",
], "post-hand outline, screen effects, debug crosshair, HUD draw and EGL present callback order")
require(prefix_header, "if (!barrier(9u)) return fail(FrameSubmitPrefixStageV1::PostHandOutlineBarrier);",
        "native post-Hand outline barrier order")
require(prefix_header, "if (!barrier(10u)) return fail(FrameSubmitPrefixStageV1::ScreenEffectsBarrier);",
        "native Frame v1 field-56 screen barrier order")
require(prefix_header, "if (!barrier(11u)) return fail(FrameSubmitPrefixStageV1::CrosshairBarrier);",
        "native field-34 crosshair barrier order")
for marker in (
    "PAVO_FRAME_BARRIER_POST_HAND_OUTLINE",
    "handle->entity_outline_renderer.draw(mvp)",
    "PAVO_FRAME_BARRIER_SCREEN_EFFECTS",
    "decode_frame_v1_screen_quads(",
    "hud_renderer.draw_screen_quads(",
    "PAVO_FRAME_BARRIER_CROSSHAIR",
    "source.field_id != 34u",
    "handle->line_renderer.draw(",
    "PAVO_FRAME_BARRIER_WEATHER",
    "handle->weather_renderer.draw(",
    "handle->weather_renderer.last_error()",
    "PAVO_FRAME_BARRIER_CLOUDS",
    "pavo_gles2_draw_clouds(",
    "PAVO_FRAME_BARRIER_WORLD_BORDER",
    "pavo_gles2_draw_border(handle, mvp, &transforms, border_sides, border_side_count)",
):
    require(bridge_cpp, marker, "native Frame v1 screen/crosshair dispatch")
require(native_build, "native_mvp.as_ptr(), hand_mvp.as_ptr(), crosshair_mvp.as_ptr(), relative_origin.as_ptr(),",
        "Frame v1 crosshair projection passed directly to the native prefix")
require(native_build, "frame_hud: &frame_hud,", "Frame v1 HUD payload bound into the synchronous callback context")
ordered(gfx, [
    "if additive_quads > 0 && !oit_on",
    "if outline_edges > 0 && !frame.outline_after_terrain",
    "if debug_depth > 0",
    "if debug_top > 0",
    "match self.flat.as_ref().filter(|_| flat_frame)",
    "if translucent_particle_quads > 0 && !oit_on",
    "if outline_edges > 0 && frame.outline_after_terrain",
], "Additive -> early outline -> debug -> translucent terrain -> particles -> deferred outline ordering")
runtime_tail = native_build[runtime_prefix_start:]
ordered(runtime_tail, [
    "if submit_code != 1 {",
    "17 => \"deferred outline native pass\"",
    "18 => \"CrumblingTranslucent entity pass\"",
    "19 => \"clouds native pass\"",
    "20 => \"weather native pass\"",
    "21 => \"world-border native pass\"",
    "22 => \"SeeThrough entity pass\"",
    "23 => \"first-person Hand depth clear/entity pass\"",
    "return Err(format!(\"Native Frame prefix",
], "Runtime native prefix error handling and remaining pass order")

print("GLES2 Frame v1 glowing outline/debug, first-person hand, End sky/flash source, ABI, FFI, shader/blend/depth formulas and Runtime pass-order checks passed.")
