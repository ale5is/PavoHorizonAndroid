#!/usr/bin/env python3
"""Install exact vanilla skybox and dark-disc GLES2 passes after native build."""
import argparse
from pathlib import Path
import shutil

parser = argparse.ArgumentParser()
parser.add_argument("source", type=Path)
root = parser.parse_args().source.resolve()
native = root / "crates/horizon-android/gles2-native"
runtime = root / "crates/horizon-client/src/android/gles2_egl.rs"
native_rs = root / "crates/horizon-android/gles2_native.rs"
build_rs = root / "crates/horizon-android/build.rs"
bridge_h = native / "horizon_gles2_bridge.h"
bridge_cpp = native / "horizon_gles2_bridge.cpp"
if not all(p.exists() for p in (native, runtime, native_rs, build_rs, bridge_h, bridge_cpp)):
    raise SystemExit("Run gles2-native-build.py first; generated GLES2 backend is incomplete")

def once(source, old, new, label):
    if new in source:
        if source.count(new) != 1:
            raise SystemExit(f"{label}: duplicate installed block")
        return source
    if source.count(old) != 1:
        raise SystemExit(f"{label}: expected one insertion anchor, found {source.count(old)}")
    return source.replace(old, new, 1)

for name in ("gles2-sky-background.h", "gles2-sky-background.cpp"):
    src = Path(__file__).with_name(name)
    dst = native / name
    if dst.exists() and dst.read_bytes() != src.read_bytes():
        # Later title-panorama work extends this renderer. Preserve that
        # implementation when it still contains the canonical sky pass;
        # never replace a richer generated source with the older base file.
        current = dst.read_text(encoding="utf-8")
        required = (
            ("class Gles2SkyBackground", "bool draw(", "void release()", "void abandon_context()")
            if name.endswith(".h") else
            ("bool Gles2SkyBackground::initialize()", "bool Gles2SkyBackground::draw(",
             "void Gles2SkyBackground::release()", "void Gles2SkyBackground::abandon_context()")
        )
        if not all(marker in current for marker in required):
            raise SystemExit(f"Existing {name} differs from the canonical sky renderer; refusing to overwrite")
        canonical = src.read_text(encoding="utf-8")
        panorama_markers = (
            ("bool initialize_title_panorama();", "bool set_title_panorama(", "bool draw_title_panorama(")
            if name.endswith(".h") else
            ("bool Gles2SkyBackground::initialize_title_panorama()",
             "bool Gles2SkyBackground::set_title_panorama(",
             "bool Gles2SkyBackground::draw_title_panorama(")
        )
        if (all(marker in canonical for marker in panorama_markers)
                and not all(marker in current for marker in panorama_markers)):
            dst.write_bytes(src.read_bytes())
    if not dst.exists():
        shutil.copyfile(src, dst)

h = bridge_h.read_text(encoding="utf-8")
sky_header_markers = (
    "int pavo_gles2_initialize_sky_background(",
    "int pavo_gles2_draw_sky_background(",
)
sky_header_counts = tuple(h.count(marker) for marker in sky_header_markers)
if sky_header_counts == (0, 0):
    h = once(h, "int pavo_gles2_draw_sections(\n", """int pavo_gles2_initialize_sky_background(PavoGles2Handle* handle);
int pavo_gles2_draw_sky_background(
    PavoGles2Handle* handle, const float inverse_view[16], float aspect,
    float tan_half_fov, const float fog_color[4], const float sky_color[3],
    const float sunrise[4], const float sunrise_fan[128], float sky_fog_end,
    float cloud_fog_end, int dark_disc);
int pavo_gles2_draw_sections(
""", "bridge declarations")
elif sky_header_counts != (1, 1):
    raise SystemExit(f"bridge declarations: expected one sky declaration each, found {sky_header_counts}")
bridge_h.write_text(h, encoding="utf-8")

cpp = bridge_cpp.read_text(encoding="utf-8")
if '#include "gles2-sky-background.h"' not in cpp:
    cpp = once(cpp, '#include "gles2_hud_renderer.h"\n', '#include "gles2_hud_renderer.h"\n#include "gles2-sky-background.h"\n', "bridge include")
if "pavo::Gles2SkyBackground sky_background;" not in cpp:
    cpp = once(cpp, "    pavo::Gles2HudRenderer hud_renderer;\n", "    pavo::Gles2HudRenderer hud_renderer;\n    pavo::Gles2SkyBackground sky_background;\n", "bridge owner")
if "handle->sky_background.release();" not in cpp:
    cpp = once(cpp, "    delete handle;", "    handle->sky_background.release();\n    delete handle;", "bridge release")
if "handle->sky_background.abandon_context();" not in cpp:
    cpp = once(cpp, "    handle->initialized = false;", "    handle->sky_background.abandon_context();\n    handle->initialized = false;", "bridge context loss")
sky_api = r'''extern "C" int pavo_gles2_initialize_sky_background(PavoGles2Handle* handle) {
    if (!handle || !handle->initialized) { set_error(handle, "GLES2 sky requires initialized backend"); return 0; }
    if (!handle->sky_background.initialize()) { set_error(handle, handle->sky_background.last_error()); return 0; }
    handle->error.clear();
    return 1;
}
extern "C" int pavo_gles2_draw_sky_background(
    PavoGles2Handle* handle, const float inverse_view[16], float aspect,
    float tan_half_fov, const float fog_color[4], const float sky_color[3],
    const float sunrise[4], const float sunrise_fan[128], float sky_fog_end,
    float cloud_fog_end, int dark_disc) {
    if (!handle || !handle->initialized || !inverse_view || !fog_color || !sky_color || !sunrise || !sunrise_fan) {
        set_error(handle, "Invalid GLES2 sky frame"); return 0;
    }
    const auto* fan = reinterpret_cast<const float (*)[4]>(sunrise_fan);
    if (!handle->sky_background.draw(inverse_view, aspect, tan_half_fov, fog_color,
            sky_color, sunrise, fan, sky_fog_end, cloud_fog_end, dark_disc != 0)) {
        set_error(handle, handle->sky_background.last_error()); return 0;
    }
    handle->error.clear();
    return 1;
}

'''
sky_cpp_markers = (
    'extern "C" int pavo_gles2_initialize_sky_background(',
    'extern "C" int pavo_gles2_draw_sky_background(',
)
sky_cpp_counts = tuple(cpp.count(marker) for marker in sky_cpp_markers)
if sky_cpp_counts == (0, 0):
    cpp = once(cpp, 'extern "C" int pavo_gles2_draw_sections(\n', sky_api + 'extern "C" int pavo_gles2_draw_sections(\n', "bridge sky API")
elif sky_cpp_counts != (1, 1):
    raise SystemExit(f"bridge sky API: expected one definition each, found {sky_cpp_counts}")
bridge_cpp.write_text(cpp, encoding="utf-8")

build = build_rs.read_text(encoding="utf-8")
build = once(build, '        "gles2_terrain_renderer.cpp",\n', '        "gles2_terrain_renderer.cpp",\n        "gles2-sky-background.h",\n        "gles2-sky-background.cpp",\n', "Cargo rerun list")
build = once(build, '        .file(native.join("gles2_terrain_renderer.cpp"))\n', '        .file(native.join("gles2_terrain_renderer.cpp"))\n        .file(native.join("gles2-sky-background.cpp"))\n', "Cargo C++ source")
build_rs.write_text(build, encoding="utf-8")

rs = native_rs.read_text(encoding="utf-8")
sky_ffi_markers = (
    "fn pavo_gles2_initialize_sky_background(",
    "fn pavo_gles2_draw_sky_background(",
)
sky_ffi_counts = tuple(rs.count(marker) for marker in sky_ffi_markers)
if sky_ffi_counts == (0, 0):
    rs = once(rs, '    fn pavo_gles2_draw_sections(\n', '''    fn pavo_gles2_initialize_sky_background(handle: *mut c_void) -> i32;
    fn pavo_gles2_draw_sky_background(
        handle: *mut c_void, inverse_view: *const f32, aspect: f32, tan_half_fov: f32,
        fog_color: *const f32, sky_color: *const f32, sunrise: *const f32,
        sunrise_fan: *const f32, sky_fog_end: f32, cloud_fog_end: f32, dark_disc: i32,
    ) -> i32;
    fn pavo_gles2_draw_sections(
''', "Rust FFI")
elif sky_ffi_counts != (1, 1):
    raise SystemExit(f"Rust FFI: expected one sky declaration each, found {sky_ffi_counts}")

sky_method_markers = (
    "pub(crate) fn ensure_sky_initialized(",
    "pub(crate) fn draw_sky_background(",
)
sky_method_counts = tuple(rs.count(marker) for marker in sky_method_markers)
if sky_method_counts == (0, 0):
    rs = once(rs, '    pub(crate) fn draw_sections(\n', '''    pub(crate) fn ensure_sky_initialized(&mut self) -> Result<(), String> {
        let handle = self.check_owner()?;
        let ok = unsafe { pavo_gles2_initialize_sky_background(handle) };
        if ok == 1 { Ok(()) } else { Err(self.native_error()) }
    }
    pub(crate) fn draw_sky_background(
        &mut self, inverse_view: &[f32; 16], aspect: f32, tan_half_fov: f32,
        fog_color: &[f32; 4], sky_color: &[f32; 3], sunrise: &[f32; 4],
        fan: &[[f32; 4]; 32], sky_fog_end: f32, cloud_fog_end: f32, dark_disc: bool,
    ) -> Result<(), String> {
        let handle = self.check_owner()?;
        let ok = unsafe { pavo_gles2_draw_sky_background(handle, inverse_view.as_ptr(), aspect,
            tan_half_fov, fog_color.as_ptr(), sky_color.as_ptr(), sunrise.as_ptr(),
            fan.as_ptr().cast(), sky_fog_end, cloud_fog_end, i32::from(dark_disc)) };
        if ok == 1 { Ok(()) } else { Err(self.native_error()) }
    }
    pub(crate) fn draw_sections(
''', "Rust sky methods")
elif sky_method_counts != (1, 1):
    raise SystemExit(f"Rust sky methods: expected one method each, found {sky_method_counts}")
native_rs.write_text(rs, encoding="utf-8")

helper = Path(__file__).with_name("gles2-sky-fan-helper.rs").read_text(encoding="utf-8") + "\n"
rt = runtime.read_text(encoding="utf-8")
helper_count = rt.count("fn gles2_sunrise_fan_normals(")
if helper_count == 0:
    rt = once(rt, 'impl Runtime {\n', helper + 'impl Runtime {\n', "sunrise fan helper")
elif helper_count != 1:
    raise SystemExit(f"sunrise fan helper: expected one definition, found {helper_count}")
# The background and sunrise pass supports daytime Overworld frames. The
# generated Runtime skips sky/celestial passes when sky_blocked and submits the
# dark-disc pass after the stars pass, matching the upstream order.
if rt.count("let frame_underwater =") == 0:
    rt = once(rt, '        let frame_end_sky = super::gles2_native::decode_frame_v1_bool32(native_frame_fields.field(23)?, 23)?;\n',
              '        let frame_underwater = super::gles2_native::decode_frame_v1_bool32(native_frame_fields.field(17)?, 17)?;\n        let frame_end_sky = super::gles2_native::decode_frame_v1_bool32(native_frame_fields.field(23)?, 23)?;\n', "underwater visibility flag")
elif rt.count("let frame_underwater =") != 1:
    raise SystemExit("underwater visibility flag: expected one decoder, found duplicates")

sky_visibility = (
    "        let frame_sky_blocked = super::gles2_native::decode_frame_v1_bool32(native_frame_fields.field(21)?, 21)?;\n",
    "        let frame_skybox = super::gles2_native::decode_frame_v1_bool32(native_frame_fields.field(22)?, 22)?;\n",
)
visibility_counts = tuple(rt.count(line) for line in sky_visibility)
if visibility_counts == (0, 0):
    end_sky = '        let frame_end_sky = super::gles2_native::decode_frame_v1_bool32(native_frame_fields.field(23)?, 23)?;\n'
    rt = once(rt, end_sky, "".join(sky_visibility) + end_sky, "sky visibility flags")
elif visibility_counts != (1, 1):
    raise SystemExit(f"sky visibility flags: expected one decoder each, found {visibility_counts}")
dark_disc = "        let frame_dark_disc = super::gles2_native::decode_frame_v1_bool32(native_frame_fields.field(28)?, 28)?;\n"
if rt.count(dark_disc) == 0:
    rt = once(rt, '        let frame_end_sky = super::gles2_native::decode_frame_v1_bool32(native_frame_fields.field(23)?, 23)?;\n',
              dark_disc + '        let frame_end_sky = super::gles2_native::decode_frame_v1_bool32(native_frame_fields.field(23)?, 23)?;\n', "dark-disc flag")
elif rt.count(dark_disc) != 1:
    raise SystemExit("dark-disc flag: expected one decoder, found duplicates")
rt = once(rt, "let frame_clear = if frame_end_sky && !frame_sky_blocked",
          "let frame_clear = if frame_end_sky && !frame_underwater && !frame_sky_blocked",
          "underwater End clear")
rt = once(rt, "        if frame_end_sky && !frame_sky_blocked {",
          "        if frame_end_sky && !frame_underwater && !frame_sky_blocked {",
          "underwater End sky visibility")
celestial_gate = "        if !frame_sky_blocked && !frame_celestial.is_empty() {"
celestial_gate_with_water = "        if !frame_underwater && !frame_sky_blocked && !frame_celestial.is_empty() {"
native_celestial_gate = "        let draw_celestial = !frame_underwater && !frame_sky_blocked"
native_celestial_if_gate = "        if !frame_underwater && !frame_sky_blocked\n            && native_frame_fields.field(52)?.element_count > 0"
if celestial_gate in rt:
    rt = once(rt, celestial_gate, celestial_gate_with_water, "underwater celestial visibility")
elif (native_celestial_gate in rt and "pavo_gles2_submit_frame_prefix_v1(" in rt):
    # The Frame submit prefix owns Celestial; its boolean is passed into C++.
    pass
elif (native_celestial_if_gate in rt and "NativeFrameEntityPassV1::Celestial" in rt):
    # Native Frame v1 owns the celestial draw. The existing bool is the
    # pre-clear/submit gate; do not resurrect the removed Rust Vec batch.
    pass
elif celestial_gate_with_water not in rt:
    raise SystemExit("underwater celestial visibility: native Frame gate or legacy Rust gate is missing")
fog_end_markers = (
    "let sky_fog_end = frame_fog_data.map_or(frame_distance.min(512.0), |fog| fog.sky_end);",
    "let cloud_fog_end = frame_fog_data.map_or(2048.0, |fog| fog.cloud_end);",
)
fog_end_counts = tuple(rt.count(marker) for marker in fog_end_markers)
if fog_end_counts == (0, 0):
    rt = once(rt, '        let frame_fog_data = super::gles2_native::decode_frame_v1_optional_fogdata(native_frame_fields.field(27)?, 27)?;\n',
              '        let frame_fog_data = super::gles2_native::decode_frame_v1_optional_fogdata(native_frame_fields.field(27)?, 27)?;\n        let sky_fog_end = frame_fog_data.map_or(frame_distance.min(512.0), |fog| fog.sky_end);\n        let cloud_fog_end = frame_fog_data.map_or(2048.0, |fog| fog.cloud_end);\n', "sky fog ends")
elif fog_end_counts != (1, 1):
    raise SystemExit(f"sky fog ends: expected one decoder each, found {fog_end_counts}")
pre_draw = """        let native_fog_color = resolved_frame_fog.color;
        let draw_vanilla_sky = frame_skybox && !frame_underwater && !frame_sky_blocked && !frame_end_sky;
        let draw_dark_disc = frame_dark_disc && frame_skybox && !frame_underwater && !frame_sky_blocked && !frame_end_sky;
        let sky_inverse_view = frame_view.view.inverse().to_cols_array();
        let sky_sun_angle = frame_sky.sun_angle.to_radians();
        let sky_sun = glam::Vec3::new(0.0, sky_sun_angle.cos(), -sky_sun_angle.sin());
        let sky_sunrise_fan = gles2_sunrise_fan_normals(frame_sky.sunrise_color[3], sky_sun);
        if draw_vanilla_sky || draw_dark_disc {
            if !sky_inverse_view.iter().all(|v| v.is_finite())
                || !sky_sunrise_fan.iter().flatten().all(|v| v.is_finite())
                || !native_fog_color.iter().all(|v| v.is_finite())
                || !frame_sky.sky_color.iter().all(|v| v.is_finite())
                || !frame_sky.sunrise_color.iter().all(|v| v.is_finite())
                || !sky_fog_end.is_finite() || sky_fog_end < 0.0
                || !cloud_fog_end.is_finite() || cloud_fog_end < 0.0
            { return Err("Vanilla GLES2 sky inputs are invalid".to_owned()); }
            self.renderer.ensure_sky_initialized()?;
        }
"""
rt = once(rt, '        let native_fog_color = resolved_frame_fog.color;\n', pre_draw, "sky pre-clear validation")
draw = """        let framebuffer_size = self.begin_frame(generation, frame_clear)?;
        if draw_vanilla_sky {
            self.renderer.draw_sky_background(&sky_inverse_view, aspect, frame_view.tan_half_fov,
                &native_fog_color, &frame_sky.sky_color, &frame_sky.sunrise_color,
                &sky_sunrise_fan, sky_fog_end, cloud_fog_end, false)?;
        }
"""
rt = once(rt, '        let framebuffer_size = self.begin_frame(generation, frame_clear)?;\n', draw, "sky post-clear draw")
dark_disc_gate = '        } else if frame.dark_disc {\n            Some("the dark disc")\n'
if dark_disc_gate in rt:
    if rt.count(dark_disc_gate) != 1:
        raise SystemExit("dark-disc preflight gate is duplicated")
    rt = rt.replace(dark_disc_gate, "", 1)
elif 'Some("the dark disc")' in rt:
    raise SystemExit("dark-disc preflight gate changed; refusing to remove an unknown branch")
dark_disc_draw = """        // Horizon draws the dark disc after celestial bodies and night stars.
        if draw_dark_disc {
            self.renderer.draw_sky_background(&sky_inverse_view, aspect, frame_view.tan_half_fov,
                &native_fog_color, &frame_sky.sky_color, &frame_sky.sunrise_color,
                &sky_sunrise_fan, sky_fog_end, cloud_fog_end, true)?;
        }
"""
dark_disc_anchor = '        // Match Horizon\'s entity ordering around the opaque and translucent terrain passes.\n'
if "pavo_gles2_submit_frame_prefix_v1(" in rt:
    native_dark_disc_args = "sky_inverse_view.as_ptr(), aspect, frame_view.tan_half_fov,"
    native_dark_disc_tail = "sky_sunrise_fan.as_ptr().cast(), sky_fog_end, cloud_fog_end, i32::from(draw_dark_disc),"
    if native_dark_disc_args not in rt or native_dark_disc_tail not in rt or "3 => Err(" not in rt:
        raise SystemExit("Native Frame prefix DARK_DISC matrix/fog handoff or Rust fail-closed route is missing")
elif "fn frame_prefix_dark_disc_barrier(" in rt:
    context_defaults = (
        ("            draw_dark_disc: false,\n", "            draw_dark_disc,\n"),
        ("            sky_inverse_view: [0.0; 16],\n", "            sky_inverse_view,\n"),
        ("            aspect: 1.0,\n", "            aspect,\n"),
        ("            tan_half_fov: 1.0,\n", "            tan_half_fov: frame_view.tan_half_fov,\n"),
        ("            sky_color: [0.0; 3],\n", "            sky_color: frame_sky.sky_color,\n"),
        ("            sunrise_color: [0.0; 4],\n", "            sunrise_color: frame_sky.sunrise_color,\n"),
        ("            sky_sunrise_fan: [[0.0; 4]; 32],\n", "            sky_sunrise_fan,\n"),
        ("            sky_fog_end: 0.0,\n", "            sky_fog_end,\n"),
        ("            cloud_fog_end: 0.0,\n", "            cloud_fog_end: frame_fog_data.as_ref().map_or(2048.0, |fog| fog.cloud_end),\n"),
    )
    for old, new in context_defaults:
        rt = once(rt, old, new, "Frame submit prefix dark-disc payload")
    if "context.renderer.draw_sky_background(" not in rt:
        raise SystemExit("Frame submit prefix DARK_DISC callback hook is missing")
else:
    rt = once(rt, dark_disc_anchor, dark_disc_anchor + dark_disc_draw, "ordered dark-disc draw")
runtime.write_text(rt, encoding="utf-8")

print("Installed GLES2 sky background and ordered dark-disc pass; unsupported sky variants remain fail-closed.")
