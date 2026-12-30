"""Regression tests for Android 5 workflow contract false positives."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from android5_workflow_contract import workflow_contract_blockers

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/pavohorizon-078-android22-diagnostic.yml"
PINNED_MANIFEST_PATCHER = ROOT / "patches/horizon-078/android5-prepare-pinned-manifest.py"
LIVE_RENDERER_CHECKER = ROOT / "tools/check_android5_live_renderer_integration.py"
OUTLINE_CHECKER = ROOT / "patches/horizon-078/gles2-outline-debug-check.py"
NATIVE_LINK_CHECKER = ROOT / "tools/check_android5_native_gles2_link.py"
NATIVE_BUILD_PATCHER = ROOT / "patches/horizon-078/gles2-native-build.py"
BRIDGE_CPP = ROOT / "tools/gles2-hud-prototype/app/src/main/cpp/horizon_gles2_bridge.cpp"
LINE_RENDERER = ROOT / "tools/gles2-hud-prototype/app/src/main/cpp/gles2-line-renderer.cpp"
DIAGNOSTIC_GATE = "if: github.event_name == 'workflow_dispatch' && inputs.run_validation && inputs.build_diagnostic_apk"


class WorkflowContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = WORKFLOW.read_text(encoding="utf-8")

    def test_current_armv7_low_memory_library_workflow_is_accepted(self):
        self.assertEqual(workflow_contract_blockers(self.workflow), [])

    def test_armv7_feature_set_is_checked_exactly(self):
        armv7 = "--target armv7-linux-androideabi --lib --no-default-features --features audio,android5-low-memory"
        broken = self.workflow.replace(armv7, armv7.replace("--features audio,android5-low-memory", "--features audio"), 1)
        self.assertTrue(any("low-memory Android feature" in item for item in workflow_contract_blockers(broken)))

    def test_armv7_library_uses_optimized_release_profile(self):
        self.assertIn("build --release --manifest-path crates/horizon-android/Cargo.toml", self.workflow)
        self.assertIn('source_so="target/armv7-linux-androideabi/release/libhorizon_android.so"', self.workflow)
        self.assertIn('echo "profile=release"', self.workflow)
        self.assertIn('echo "opt_level=3"', self.workflow)
        self.assertIn('echo "lto=thin"', self.workflow)

    def test_debug_profile_artifact_is_rejected(self):
        armv7 = "cargo \"+$RUST_TOOLCHAIN\" build --release --manifest-path crates/horizon-android/Cargo.toml --target armv7-linux-androideabi"
        broken = self.workflow.replace(armv7, armv7.replace("build --release --manifest-path", "build --manifest-path"), 1)
        self.assertTrue(any("optimized release-profile" in item for item in workflow_contract_blockers(broken)))

    def test_native_library_artifact_upload_is_not_mistaken_for_apk_upload(self):
        self.assertIn("Upload the ARMv7 API-22 native library artifact", self.workflow)
        self.assertNotIn("Build API-22 ARMv7 diagnostic APK", self.workflow)
        self.assertFalse(any("Diagnostic APK workflow" in item for item in workflow_contract_blockers(self.workflow)))

    def test_android_runtime_cpu_tests_are_not_silently_filtered_to_zero(self):
        self.assertIn("run_android5_native_runtime_tests.py", self.workflow)
        self.assertNotIn("cargo test -p horizon-client-render --lib frame_v1_player_camera_tests", self.workflow)
        self.assertNotIn("cargo test -p horizon-client-render --lib distant_terrain_fog_culling_tests", self.workflow)
        self.assertIn("Run vanilla block-entity and entity-material regressions", self.workflow)
        self.assertIn("cargo test -p horizon-client-render --lib block_entity_render::tests", self.workflow)
        self.assertIn("cargo test -p horizon-client-render --lib gfx::entity_batch::tests", self.workflow)

    def test_player_camera_and_fog_runner_uses_absolute_repo_path_and_fast_profile(self):
        start = self.workflow.index("- name: Run optimized Frame v1 player-camera and distant-terrain fog regressions (fast profile)")
        end = self.workflow.index("\n      - name:", start + 1)
        step = self.workflow[start:end]
        self.assertIn("working-directory: ${{ runner.temp }}/horizon-078", step)
        self.assertIn('python3 "$GITHUB_WORKSPACE/tools/run_android5_native_runtime_tests.py" "$RUNNER_TEMP/horizon-078" --profile fast', step)

    def test_android_resource_preparation_uses_the_exact_pinned_mojang_manifest(self):
        self.assertIn("Pin Mojang manifest used for Android resource preparation", self.workflow)
        self.assertIn("android5-prepare-pinned-manifest.py", self.workflow)
        patcher = PINNED_MANIFEST_PATCHER.read_text(encoding="utf-8")
        self.assertIn("pins['manifest_sha1']", patcher)
        self.assertIn("piston-meta.mojang.com/v1/packages/", patcher)

    def test_partial_diagnostic_apk_sequence_is_rejected(self):
        broken = self.workflow + "\n      - name: Upload API-22 ARMv7 diagnostic APK\n        uses: actions/upload-artifact@v4\n"
        self.assertTrue(any("complete guarded prepare/build/upload" in item for item in workflow_contract_blockers(broken)))

    def test_complete_diagnostic_apk_sequence_requires_manual_dispatch(self):
        guarded = self.workflow + f"\n      - name: Prepare official game tables and resources\n        {DIAGNOSTIC_GATE}\n      - name: Build API-22 ARMv7 diagnostic APK\n        {DIAGNOSTIC_GATE}\n      - name: Upload API-22 ARMv7 diagnostic APK\n        {DIAGNOSTIC_GATE}\n"
        self.assertFalse(any("Diagnostic APK workflow" in item for item in workflow_contract_blockers(guarded)))

    def test_pinned_atlas_measurement_runs_even_when_gameplay_gate_is_incomplete(self):
        prepare_start = self.workflow.index("- name: Prepare pinned official Minecraft resources for public APK")
        measure_start = self.workflow.index("- name: Measure pinned vanilla 26.3 Android 5 HUD atlas")
        build_start = self.workflow.index("- name: Build optimized public ARMv7 API-22 GLES2 APK")
        prepare = self.workflow[prepare_start:measure_start]
        measure = self.workflow[measure_start:build_start]
        build = self.workflow[build_start:]
        self.assertNotIn("steps.live_renderer_gate.outcome == 'success'", prepare)
        self.assertNotIn("steps.live_renderer_gate.outcome == 'success'", measure)
        self.assertIn("steps.live_renderer_gate.outcome == 'success'", build)

    def test_resource_validation_measures_the_full_atlas_without_building_an_apk(self):
        prepare_start = self.workflow.index("- name: Prepare pinned official Minecraft resources for public APK")
        measure_start = self.workflow.index("- name: Measure pinned vanilla 26.3 Android 5 HUD atlas")
        apk_start = self.workflow.index("- name: Build optimized public ARMv7 API-22 GLES2 APK")
        sdk_start = self.workflow.index("- name: Install Android 35 packaging SDK")
        prepare = self.workflow[prepare_start:measure_start]
        measure = self.workflow[measure_start:apk_start]
        sdk_end = self.workflow.index("\n      - name:", sdk_start + 1)
        sdk_install = self.workflow[sdk_start:sdk_end]
        resource_marker = "contains(github.event.head_commit.message, '[android5-resource-validation]')"
        self.assertIn(resource_marker, prepare)
        self.assertIn(resource_marker, measure)
        self.assertNotIn(resource_marker, sdk_install)
        self.assertIn("- name: Upload Android 5 HUD atlas measurement", self.workflow)
        upload_start = self.workflow.index("- name: Upload Android 5 HUD atlas measurement")
        upload = self.workflow[upload_start:]
        self.assertIn("if: success()", upload)
        self.assertIn(resource_marker, upload)
        self.assertIn("dist/ANDROID5-HUD-ATLAS-MEASUREMENT.txt", upload)
        self.assertNotIn(resource_marker, self.workflow[apk_start:])

    def test_public_apk_path_installs_android_sdk_manager_before_sdkmanager_calls(self):
        setup_start = self.workflow.index("- name: Install API-22 NDK and Rust ARMv7 target")
        configure_start = self.workflow.index("- name: Configure ARMv7 Android API-22 cross-compilation")
        sdk_start = self.workflow.index("- name: Install Android 35 packaging SDK")
        library_start = self.workflow.index("- name: Build the ARMv7 API-22 Android native library (no APK)")
        setup = self.workflow[setup_start:configure_start]
        configure_end = self.workflow.index("\n      - name:", configure_start + 1)
        configure = self.workflow[configure_start:configure_end]
        library_end = self.workflow.index("\n      - name:", library_start + 1)
        library_build = self.workflow[library_start:library_end]
        sdk_install = self.workflow[sdk_start:]
        apk_marker = "contains(github.event.head_commit.message, '[android5-apk-validation]')"
        self.assertIn(apk_marker, setup)
        self.assertIn("inputs.build_armv7_apk", setup)
        self.assertIn(apk_marker, configure)
        self.assertIn("rustup target add --toolchain \"$RUST_TOOLCHAIN\" armv7-linux-androideabi", configure)
        self.assertIn("CARGO_TARGET_ARMV7_LINUX_ANDROIDEABI_LINKER", configure)
        self.assertNotIn(apk_marker, library_build)
        self.assertNotIn("inputs.build_armv7_apk", library_build)
        self.assertIn('sdkmanager --install "platforms;android-35"', sdk_install)

    def test_armv7_apk_path_never_builds_or_smoke_tests_x86(self):
        armv7_start = self.workflow.index("- name: Build optimized public ARMv7 API-22 GLES2 APK")
        armv7_end = self.workflow.index("\n      - name:", armv7_start + 1)
        armv7 = self.workflow[armv7_start:armv7_end]
        x86_start = self.workflow.index("- name: Install x86 Rust target and build API-22 emulator APK")
        x86_end = self.workflow.index("\n      - name:", x86_start + 1)
        x86 = self.workflow[x86_start:x86_end]
        smoke_start = self.workflow.index("- name: Smoke-test x86 APK on Android 5.1/API-22 emulator")
        smoke_end = self.workflow.index("\n      - name:", smoke_start + 1)
        smoke = self.workflow[smoke_start:smoke_end]
        evidence_start = self.workflow.index("- name: Upload Android 5 emulator smoke evidence")
        evidence_end = self.workflow.index("\n      - name:", evidence_start + 1)
        evidence = self.workflow[evidence_start:evidence_end]
        self.assertIn("inputs.build_armv7_apk", armv7)
        self.assertNotIn("inputs.build_x86_apk", armv7)
        self.assertNotIn("[x86-apk-validation]", armv7)
        self.assertIn("inputs.build_x86_apk", x86)
        self.assertNotIn("inputs.build_armv7_apk", x86)
        self.assertIn("inputs.build_x86_apk", smoke)
        self.assertNotIn("inputs.build_armv7_apk", smoke)
        self.assertIn("inputs.build_x86_apk", evidence)
        self.assertNotIn("inputs.build_armv7_apk", evidence)
        self.assertIn("build_x86_apk:", self.workflow)
        self.assertIn("build_x86_apk:\n        description:", self.workflow)
        self.assertIn("default: false", self.workflow[self.workflow.index("build_x86_apk:"):self.workflow.index("permissions:")])

    def test_android5_emulator_smoke_uses_ps_not_unavailable_pidof(self):
        self.assertIn("adb shell ps", self.workflow)
        self.assertIn("grep -F dev.horizon.android.dev", self.workflow)
        self.assertNotIn("adb shell pidof", self.workflow)

    def test_android5_emulator_smoke_uses_single_command_fail_closed_logcat_guard(self):
        smoke_start = self.workflow.index("- name: Smoke-test x86 APK on Android 5.1/API-22 emulator")
        smoke_end = self.workflow.index("\n      - name:", smoke_start + 1)
        smoke = self.workflow[smoke_start:smoke_end]
        self.assertIn('! grep -E "FATAL EXCEPTION|Fatal signal [0-9]+|SIGSEGV"', smoke)
        self.assertNotIn('if grep -E "FATAL EXCEPTION|Fatal signal [0-9]+|SIGSEGV"', smoke)
        broken = self.workflow.replace(
            '! grep -E "FATAL EXCEPTION|Fatal signal [0-9]+|SIGSEGV"',
            'if grep -E "FATAL EXCEPTION|Fatal signal [0-9]+|SIGSEGV"',
            1,
        )
        self.assertTrue(any("single-line fail-closed" in item for item in workflow_contract_blockers(broken)))

    def test_dynamic_gles2_font_recovery_is_patched_checked_and_rust_tested_before_live_gate(self):
        start = self.workflow.index("- name: Recover dynamic GLES2 HUD glyphs after EGL context loss")
        gate = self.workflow.index("- name: Check live GLES2 integration readiness")
        step = self.workflow[start:gate]
        self.assertIn("patches/horizon-078/gles2-font-context-recovery.py", step)
        self.assertIn("tools/test_android5_gles2_font_context_recovery_patcher.py", step)
        self.assertIn("tools/check_android5_gles2_font_context_recovery.py", step)
        self.assertIn("cargo test -p horizon-client-render --lib gles2_hud::tests::font_recovery_invalidations_coalesce_and_can_retry", step)
        self.assertIn("cargo test -p horizon-client-render --lib font::tests::a_rebuilt_atlas_gets_its_glyphs_again", step)
        self.assertEqual(workflow_contract_blockers(self.workflow), [])

    def test_live_renderer_gate_matches_the_actual_single_line_wgpu_blend_call(self):
        checker = LIVE_RENDERER_CHECKER.read_text(encoding="utf-8")
        line_renderer = LINE_RENDERER.read_text(encoding="utf-8")
        expected = "glBlendFuncSeparate(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA);"
        self.assertIn(expected, " ".join(line_renderer.split()))
        self.assertIn(expected, checker)
        self.assertIn('line_cpp_normalized = " ".join(line_cpp.split())', checker)
        self.assertNotIn(expected + ";", checker)

    def test_live_renderer_gate_uses_frame_view_element_count_accessor(self):
        checker = LIVE_RENDERER_CHECKER.read_text(encoding="utf-8")
        self.assertIn('"screen_field.element_count() != 0"', checker)
        self.assertIn('"if screen_field.element_count() != 0"', checker)
        self.assertNotIn('"screen_field.element_count != 0"', checker)
        self.assertNotIn('"if screen_field.element_count != 0"', checker)

    def test_night_stars_gate_matches_native_prefix_handoff_not_old_rust_callback(self):
        checker = LIVE_RENDERER_CHECKER.read_text(encoding="utf-8")
        self.assertIn('"stars_clip_from_sky.as_ptr(), stars_brightness, i32::from(frame_stars.is_some()),"', checker)
        self.assertIn('egl.find("i32::from(frame_stars.is_some()),", stars_prepare_at)', checker)
        self.assertIn('stars_clear_at < prefix_at < stars_payload_at', checker)
        self.assertNotIn('egl.find("frame_stars,", stars_prepare_at)', checker)
        self.assertNotIn('"frame_stars,",', checker)

    def test_cloud_fog_gate_matches_direct_native_prefix_handoff(self):
        checker = LIVE_RENDERER_CHECKER.read_text(encoding="utf-8")
        self.assertIn('cloud_fog_value = "let cloud_fog_end = frame_fog_data.as_ref().map_or(2048.0, |fog| fog.cloud_end);"', checker)
        self.assertIn('cloud_fog_prefix = "sky_sunrise_fan.as_ptr().cast(), sky_fog_end, cloud_fog_end, i32::from(draw_dark_disc),"', checker)
        self.assertNotIn('barrier_context_start = native_runtime.find("let mut barrier_context', checker)

    def test_title_gate_delimits_event_four_before_fail_closed_expression_arm(self):
        frame_gate = (ROOT / "tools/android5_frame_gate_contract.py").read_text(encoding="utf-8")
        title_contract = (ROOT / "tools/android5_title_panorama_contract.py").read_text(encoding="utf-8")
        self.assertIn('native_frame_callback.find("            5 =>", event_start)', frame_gate)
        self.assertNotIn('native_frame_callback.find("            5 => {", event_start)', frame_gate)
        self.assertIn('_method(callback, "4 => {", "5 =>")', title_contract)

    def test_native_cloud_fog_gate_matches_prefix_uniform_handoff(self):
        checker = OUTLINE_CHECKER.read_text(encoding="utf-8")
        self.assertIn('"let cloud_fog_end = frame_fog_data.as_ref().map_or(2048.0, |fog| fog.cloud_end);"', checker)
        self.assertIn('"sky_sunrise_fan.as_ptr().cast(), sky_fog_end, cloud_fog_end, i32::from(draw_dark_disc),"', checker)
        self.assertIn('"cloud_offset, cloud_colors, cloud_white_uv, cloud_fog_end"', checker)
        self.assertNotIn('"cloud_fog_end: frame_fog_data.as_ref()', checker)

    def test_native_cloud_link_gate_checks_vbo_prepare_draw_and_context_loss(self):
        checker = NATIVE_LINK_CHECKER.read_text(encoding="utf-8")
        self.assertIn('"pavo_gles2_prepare_clouds", "pavo_gles2_draw_clouds"', checker)
        self.assertIn('"handle->cloud_renderer.prepare(vertices, vertex_count)"', checker)
        self.assertIn('"handle->cloud_renderer.draw(handle->hud_renderer.shared_entity_atlas_texture()"', checker)
        self.assertIn('"handle->cloud_renderer.abandon_context()"', checker)

    def test_world_border_draw_is_native_and_has_no_redundant_rust_wrapper(self):
        native_build = NATIVE_BUILD_PATCHER.read_text(encoding="utf-8")
        bridge = BRIDGE_CPP.read_text(encoding="utf-8")
        self.assertIn("self.renderer.prepare_border(&border.vertices, border.rebuilt)?;", native_build)
        self.assertNotIn("fn pavo_gles2_draw_border(", native_build)
        self.assertNotIn("pub(crate) fn draw_border(", native_build)
        self.assertIn("if (event_id == PAVO_FRAME_BARRIER_WORLD_BORDER)", bridge)
        self.assertIn("pavo_gles2_draw_border(handle, mvp, &transforms, border_sides, border_side_count)", bridge)

    def test_deferred_outline_draw_is_native_and_rust_callback_fails_closed(self):
        native_build = NATIVE_BUILD_PATCHER.read_text(encoding="utf-8")
        bridge = BRIDGE_CPP.read_text(encoding="utf-8")
        self.assertIn("5 => Err(", native_build)
        self.assertIn("Frame v1 deferred outline must be consumed by the native FrameViewV1 stage", native_build)
        self.assertIn("17 => \"deferred outline native pass\"", native_build)
        self.assertIn("if (event_id == PAVO_FRAME_BARRIER_DEFERRED_OUTLINE)", bridge)
        self.assertIn("handle, outline_secondary, outline_secondary_count", bridge)
        self.assertIn("handle, outline_primary, outline_primary_count", bridge)
        self.assertIn("outline_primary_count > 16384u", bridge)
        self.assertIn("outline_secondary_count > 16384u", bridge)
        self.assertIn("Frame v1 native deferred-outline pass failed; later stages were not submitted", bridge)

    def test_host_bridge_compile_includes_patcher_owned_sky_header(self):
        start = self.workflow.index("- name: Host-compile the GLES2 HUD and screen-effects renderer")
        end = self.workflow.index("\n      - name:", start + 1)
        step = self.workflow[start:end]
        self.assertIn("-I tools/gles2-hud-prototype/app/src/main/cpp", step)
        self.assertIn("-I patches/horizon-078", step)
        self.assertIn("horizon_gles2_bridge.cpp", step)

    def test_unprotected_diagnostic_step_is_rejected(self):
        unguarded = self.workflow + "\n      - name: Build API-22 ARMv7 diagnostic APK\n        if: github.event_name == 'push'\n"
        self.assertTrue(any("complete guarded prepare/build/upload" in item for item in workflow_contract_blockers(unguarded)))


if __name__ == "__main__":
    unittest.main()
