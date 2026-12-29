"""Contract checks for Android 5 source validation and optional native-library builds."""


def workflow_contract_blockers(diagnostic_workflow: str) -> list[str]:
    blockers: list[str] = []
    validation_job_condition = "if: ${{ github.event_name == 'push' || (github.event_name == 'workflow_dispatch' && inputs.run_validation) }}"
    diagnostic_only_condition = "if: github.event_name == 'workflow_dispatch' && inputs.run_validation && inputs.build_diagnostic_apk"
    armv7_push_build_condition = "if: (github.event_name == 'push' && contains(github.event.head_commit.message, '[armv7-validation]')) || (github.event_name == 'workflow_dispatch' && inputs.run_validation && inputs.build_armv7_library)"
    android_sdk_setup_step = "- name: Install API-22 NDK and Rust ARMv7 target for the explicitly requested library build"
    apk_push_build_condition = "github.event_name == 'push' && contains(github.event.head_commit.message, '[android5-apk-validation]')"
    x86_apk_push_condition = "github.event_name == 'push' && contains(github.event.head_commit.message, '[x86-apk-validation]')"
    x86_apk_dispatch_condition = "github.event_name == 'workflow_dispatch' && inputs.run_validation && inputs.build_x86_apk"
    armv7_build_command = 'cargo "+$RUST_TOOLCHAIN" build --release --manifest-path crates/horizon-android/Cargo.toml --target armv7-linux-androideabi --lib --no-default-features --features audio,android5-low-memory'
    x86_push_build_condition = "if: (github.event_name == 'push' && contains(github.event.head_commit.message, '[x86-api22-validation]')) || (github.event_name == 'workflow_dispatch' && inputs.run_validation && inputs.build_x86_library)"
    x86_build_command = 'cargo "+$RUST_TOOLCHAIN" build --release --manifest-path crates/horizon-android/Cargo.toml --target i686-linux-android --lib --no-default-features --features audio,android5-low-memory'
    game_host_compile_step = "Compile the Game WGPU consumer boundary and run section-upload tests"
    game_host_compile_command = "cargo test -p horizon-client --bin horizon-client game::stream_upload::tests"
    touch_release_test_command = "cargo test -p horizon-client --lib touch_ui::tests::release_keys_drains_latched_modifiers_and_held_keys_once"

    if diagnostic_workflow.count(validation_job_condition) != 1:
        blockers.append("Android 5 API-22 source integration must run on pushes or explicit workflow_dispatch validation")
    if "VALIDATION_MODE: static-only" not in diagnostic_workflow:
        blockers.append("Push and non-build workflow runs must default to static-only validation")
    if (
        "build_armv7_library:" not in diagnostic_workflow
        or diagnostic_workflow.count("inputs.run_validation && inputs.build_armv7_library") != 5
        or diagnostic_workflow.count(armv7_push_build_condition) != 3
    ):
        blockers.append("ARMv7 compilation must require either the explicit manual input or the one-shot [armv7-validation] commit marker")
    sdk_setup_start = diagnostic_workflow.find(android_sdk_setup_step)
    sdk_setup_end = diagnostic_workflow.find("\n      - ", sdk_setup_start + 1) if sdk_setup_start >= 0 else -1
    sdk_setup = diagnostic_workflow[sdk_setup_start:sdk_setup_end if sdk_setup_end >= 0 else len(diagnostic_workflow)]
    if apk_push_build_condition not in sdk_setup or "uses: android-actions/setup-android@v3" not in sdk_setup:
        blockers.append("The public APK push path must install Android SDK command-line tools before invoking sdkmanager")
    configure_start = diagnostic_workflow.find("- name: Configure ARMv7 Android API-22 cross-compilation")
    configure_end = diagnostic_workflow.find("\n      - ", configure_start + 1) if configure_start >= 0 else -1
    configure_step = diagnostic_workflow[configure_start:configure_end if configure_end >= 0 else len(diagnostic_workflow)]
    if apk_push_build_condition not in configure_step:
        blockers.append("The public APK push path must install the pinned ARMv7 Rust target and API-22 linker before Cargo packaging")
    if diagnostic_workflow.count(armv7_build_command) != 1:
        blockers.append("The workflow must contain exactly one optimized release-profile API-22 ARMv7 native-library build command with the low-memory Android feature")
    if (
        "build_x86_library:" not in diagnostic_workflow
        or diagnostic_workflow.count("inputs.run_validation && inputs.build_x86_library") != 5
        or diagnostic_workflow.count(x86_push_build_condition) != 3
        or diagnostic_workflow.count(x86_build_command) != 1
    ):
        blockers.append("The x86/API-22 emulator library build and artifact must require the manual input or one-shot [x86-api22-validation] commit marker")

    armv7_apk_start = diagnostic_workflow.find("- name: Build optimized public ARMv7 API-22 GLES2 APK")
    armv7_apk_end = diagnostic_workflow.find("\n      - ", armv7_apk_start + 1) if armv7_apk_start >= 0 else -1
    armv7_apk_step = diagnostic_workflow[armv7_apk_start:armv7_apk_end if armv7_apk_end >= 0 else len(diagnostic_workflow)]
    x86_apk_start = diagnostic_workflow.find("- name: Install x86 Rust target and build API-22 emulator APK")
    x86_apk_end = diagnostic_workflow.find("\n      - ", x86_apk_start + 1) if x86_apk_start >= 0 else -1
    x86_apk_step = diagnostic_workflow[x86_apk_start:x86_apk_end if x86_apk_end >= 0 else len(diagnostic_workflow)]
    x86_apk_input_start = diagnostic_workflow.find("      build_x86_apk:")
    x86_apk_input_end = diagnostic_workflow.find("\npermissions:", x86_apk_input_start + 8) if x86_apk_input_start >= 0 else -1
    x86_apk_input = diagnostic_workflow[x86_apk_input_start:x86_apk_input_end if x86_apk_input_end >= 0 else len(diagnostic_workflow)]
    if "build_x86_apk:" not in diagnostic_workflow or "default: false" not in x86_apk_input:
        blockers.append("The x86 APK and CI emulator smoke must have a separate opt-in input that defaults to false")
    if "Build only the public ARMv7 API-22 GLES2 APK" not in diagnostic_workflow:
        blockers.append("The ARMv7 APK input must explicitly build ARMv7 only")
    if (
        "inputs.build_armv7_apk" not in armv7_apk_step
        or "inputs.build_x86_apk" in armv7_apk_step
        or x86_apk_push_condition in armv7_apk_step
    ):
        blockers.append("The ARMv7 APK step must not build or depend on the x86 APK/emulator path")
    if (
        x86_apk_push_condition not in x86_apk_step
        or x86_apk_dispatch_condition not in x86_apk_step
        or "inputs.build_armv7_apk" in x86_apk_step
    ):
        blockers.append("The x86 APK must require its separate [x86-apk-validation] marker or build_x86_apk input")
    collect_start = diagnostic_workflow.find("- name: Collect APKs and checksums")
    collect_end = diagnostic_workflow.find("\n      - ", collect_start + 1) if collect_start >= 0 else -1
    collect_step = diagnostic_workflow[collect_start:collect_end if collect_end >= 0 else len(diagnostic_workflow)]
    if (
        "BUILD_ARMV7_APK:" not in collect_step
        or "BUILD_X86_APK:" not in collect_step
        or 'if [[ "$BUILD_X86_APK" == "true" ]]' not in collect_step
    ):
        blockers.append("APK collection must include only the ABIs explicitly selected by the corresponding build inputs")

    smoke_start = diagnostic_workflow.find("- name: Smoke-test x86 APK on Android 5.1/API-22 emulator")
    smoke_end = diagnostic_workflow.find("\n      - name:", smoke_start + 1) if smoke_start >= 0 else -1
    smoke_step = diagnostic_workflow[smoke_start:smoke_end if smoke_end >= 0 else len(diagnostic_workflow)]
    if (
        x86_apk_push_condition not in smoke_step
        or x86_apk_dispatch_condition not in smoke_step
        or "inputs.build_armv7_apk" in smoke_step
    ):
        blockers.append("The x86 CI emulator smoke must run only for the separate x86 APK opt-in, never for ARMv7 APK builds")
    evidence_start = diagnostic_workflow.find("- name: Upload Android 5 emulator smoke evidence")
    evidence_end = diagnostic_workflow.find("\n      - name:", evidence_start + 1) if evidence_start >= 0 else -1
    evidence_step = diagnostic_workflow[evidence_start:evidence_end if evidence_end >= 0 else len(diagnostic_workflow)]
    if (
        x86_apk_push_condition not in evidence_step
        or x86_apk_dispatch_condition not in evidence_step
        or "inputs.build_armv7_apk" in evidence_step
    ):
        blockers.append("The x86 emulator evidence upload must be separate from ARMv7-only APK validation")
    if "! grep -E \"FATAL EXCEPTION|Fatal signal [0-9]+|SIGSEGV\"" not in smoke_step:
        blockers.append("The API-22 emulator smoke must use a single-line fail-closed logcat fatal-signal check")
    if "if grep -E \"FATAL EXCEPTION|Fatal signal [0-9]+|SIGSEGV\"" in smoke_step:
        blockers.append("The emulator runner must not split a multiline shell if/then/fi across independent script commands")
    input_start = diagnostic_workflow.find("- name: Close Android API 22 input, permission and haptics compatibility")
    input_end = diagnostic_workflow.find("\n      - name:", input_start + 1) if input_start >= 0 else -1
    input_step = diagnostic_workflow[input_start:input_end if input_end >= 0 else len(diagnostic_workflow)]
    for marker in (
        "patches/horizon-078/android5-touch-release.py",
        "tools/test_android5_touch_release_patcher.py",
        "tools/check_android5_touch_release.py",
    ):
        if marker not in input_step:
            blockers.append("Android API-22 input cleanup must patch, behavior-test and verify latched touch-key releases: " + marker)
    for marker in (
        'source_so="target/armv7-linux-androideabi/release/libhorizon_android.so"',
        'echo "profile=release"',
        'echo "opt_level=3"',
        'echo "lto=thin"',
    ):
        if marker not in diagnostic_workflow:
            blockers.append("The ARMv7 artifact must stage and identify the optimized Cargo release profile: " + marker)
    target_setup = (
        'RUST_TOOLCHAIN="$(awk -F \'"\' \'/^channel[[:space:]]*=/ { print $2; exit }\' "$RUNNER_TEMP/horizon-078/rust-toolchain.toml")"',
        'rustup toolchain install "$RUST_TOOLCHAIN" --profile minimal --target armv7-linux-androideabi',
        'rustup target add --toolchain "$RUST_TOOLCHAIN" armv7-linux-androideabi',
        'rustup target list --toolchain "$RUST_TOOLCHAIN" --installed | grep -Fx armv7-linux-androideabi',
        'echo "RUST_TOOLCHAIN=$RUST_TOOLCHAIN" >> "$GITHUB_ENV"',
    )
    for marker in target_setup:
        if marker not in diagnostic_workflow:
            blockers.append("The ARMv7 build must install and verify the target for Horizon's pinned Rust toolchain: " + marker)
    if (
        "uses: android-actions/setup-android@v3" not in diagnostic_workflow
        or "armv7a-linux-androideabi22-clang" not in diagnostic_workflow
        or "i686-linux-android22-clang" not in diagnostic_workflow
        or "VALIDATION_MODE=armv7-api22-library" not in diagnostic_workflow
        or "VALIDATION_MODE=x86-api22-emulator-library" not in diagnostic_workflow
    ):
        blockers.append("The authorized ARMv7/x86 builds must install the NDK API-22 toolchains and report their build modes")

    live_gate_at = diagnostic_workflow.find("- name: Check live GLES2 integration readiness")
    armv7_build_at = diagnostic_workflow.find("Build the ARMv7 API-22 Android native library (no APK)")
    x86_build_at = diagnostic_workflow.find("Build the x86 API-22 Android native library for emulator testing (no APK)")
    if live_gate_at < 0 or armv7_build_at < 0 or armv7_build_at < live_gate_at or x86_build_at < live_gate_at:
        blockers.append("ARMv7/x86 compilation must occur only after the complete static live-renderer gate")
    game_host_compile_at = diagnostic_workflow.find(game_host_compile_step)
    game_host_compile_command_at = diagnostic_workflow.find(game_host_compile_command)
    if (
        game_host_compile_at < live_gate_at
        or game_host_compile_command_at < game_host_compile_at
        or game_host_compile_at > armv7_build_at
        or game_host_compile_command_at > armv7_build_at
        or game_host_compile_at > x86_build_at
        or game_host_compile_command_at > x86_build_at
    ):
        blockers.append("The complete Game WGPU consumer boundary must compile after all Game adapter patchers and the live gate, before ARMv7/x86 cross-compilation")
    touch_release_patcher_at = diagnostic_workflow.find("patches/horizon-078/android5-touch-release.py")
    touch_release_test_at = diagnostic_workflow.find(touch_release_test_command)
    if touch_release_patcher_at < 0 or touch_release_test_at < game_host_compile_at:
        blockers.append("The Game input cancellation path must be patched before its Rust touch-release regression test runs")
    audio_patcher_at = diagnostic_workflow.find("patches/horizon-078/android-opensl-audio.py")
    audio_pipeline_test = "cargo test -p horizon-client-render --lib audio::opensl::pcm_pipeline_tests -- --nocapture"
    audio_pipeline_test_at = diagnostic_workflow.find(audio_pipeline_test)
    if audio_patcher_at < 0 or audio_pipeline_test_at < audio_patcher_at or audio_pipeline_test_at > game_host_compile_at:
        blockers.append("The OpenSL mixer-to-PCM16 callback regression test must run after its patcher and before Android cross-compilation")

    entity_policy_test = "tools/gles2-hud-prototype/app/src/test/cpp/gles2_frame_v1_entity_pass_policy_test.cpp"
    entity_policy_compile = (
        "c++ -std=c++17 -Wall -Wextra -Werror -pedantic \\\n"
        "            -I tools/gles2-hud-prototype/app/src/main/cpp \\\n"
        "            " + entity_policy_test
    )
    entity_policy_test_at = diagnostic_workflow.find(entity_policy_test)
    entity_policy_compile_at = diagnostic_workflow.find(entity_policy_compile)
    if (
        entity_policy_test_at < 0
        or entity_policy_compile_at < 0
        or entity_policy_test_at < entity_policy_compile_at
        or entity_policy_compile_at > live_gate_at
        or '"$RUNNER_TEMP/entity-pass-policy-test"' not in diagnostic_workflow[entity_policy_compile_at:live_gate_at]
    ):
        blockers.append("The vanilla Frame v1 entity pass table and GL-state policy must compile and run as a host C++ test before the live GLES2 gate")

    font_recovery_patcher = "patches/horizon-078/gles2-font-context-recovery.py"
    font_recovery_test = "tools/test_android5_gles2_font_context_recovery_patcher.py"
    font_recovery_checker = "tools/check_android5_gles2_font_context_recovery.py"
    font_recovery_rust_tests = (
        "cargo test -p horizon-client-render --lib gles2_hud::tests::font_recovery_invalidations_coalesce_and_can_retry",
        "cargo test -p horizon-client-render --lib font::tests::a_rebuilt_atlas_gets_its_glyphs_again",
    )
    font_recovery_patcher_at = diagnostic_workflow.find(font_recovery_patcher)
    font_recovery_test_at = diagnostic_workflow.find(font_recovery_test)
    font_recovery_checker_at = diagnostic_workflow.find(font_recovery_checker)
    launcher_pages_patcher_at = diagnostic_workflow.find("patches/horizon-078/launcher-gles2-ui.py")
    loading_patcher_at = diagnostic_workflow.find("patches/horizon-078/renderer-loading-gles2.py")
    game_backend_patcher_at = diagnostic_workflow.find("patches/horizon-078/renderer-gles2-game-backend.py")
    if (
        font_recovery_patcher_at < 0
        or font_recovery_test_at < font_recovery_patcher_at
        or font_recovery_checker_at < font_recovery_test_at
        or font_recovery_checker_at > live_gate_at
        or min(launcher_pages_patcher_at, loading_patcher_at, game_backend_patcher_at) < 0
        or font_recovery_patcher_at < max(launcher_pages_patcher_at, loading_patcher_at, game_backend_patcher_at)
    ):
        blockers.append("EGL dynamic-glyph recovery must run after launcher/Loading/Game adapter generation, then fixture-test and verify the renderer before the live GLES2 gate")
    for command in font_recovery_rust_tests:
        command_at = diagnostic_workflow.find(command)
        if command_at < font_recovery_checker_at or command_at > live_gate_at:
            blockers.append("Dynamic-glyph recovery must pass its Rust regression test before the live GLES2 gate: " + command)

    metrics_patcher = "patches/horizon-078/android5-runtime-metrics-overlay.py"
    metrics_test = "tools/test_android5_runtime_metrics_overlay_patcher.py"
    metrics_checker = "tools/check_android5_runtime_metrics_overlay.py"
    fps_test = "cargo test -p horizon-client --lib perf_overlay::android5_runtime_metrics_tests::average_fps_uses_completed_frames_and_handles_empty_history"
    metrics_patcher_at = diagnostic_workflow.find(metrics_patcher, font_recovery_checker_at)
    metrics_test_at = diagnostic_workflow.find(metrics_test, font_recovery_checker_at)
    metrics_checker_at = diagnostic_workflow.find(metrics_checker, metrics_test_at)
    fps_test_at = diagnostic_workflow.find(fps_test, metrics_checker_at)
    if (
        metrics_patcher_at < font_recovery_checker_at
        or metrics_test_at < metrics_patcher_at
        or metrics_checker_at < metrics_test_at
        or fps_test_at < metrics_checker_at
        or fps_test_at > live_gate_at
    ):
        blockers.append("The default Android CPU/RAM/FPS overlay and Game/world-open log markers must be patched, fixture-tested, source-checked and FPS-tested before the live GLES2 gate")

    if "gradle" in diagnostic_workflow.lower() and "Build API-22 ARMv7 diagnostic APK" in diagnostic_workflow:
        blockers.append("The source-validation workflow must not build or package an APK")
    diagnostic_steps = (
        "Prepare official game tables and resources",
        "Build API-22 ARMv7 diagnostic APK",
        "Upload API-22 ARMv7 diagnostic APK",
    )
    present_diagnostic_steps = [name for name in diagnostic_steps if name in diagnostic_workflow]
    if present_diagnostic_steps and len(present_diagnostic_steps) != len(diagnostic_steps):
        blockers.append("Diagnostic APK workflow must either omit packaging entirely or include the complete guarded prepare/build/upload sequence")
    if present_diagnostic_steps and diagnostic_workflow.count(diagnostic_only_condition) != 3:
        blockers.append("Diagnostic APK preparation, packaging and upload must require an explicit manual diagnostic dispatch; pushes may only validate")
    for step_name in present_diagnostic_steps:
        step_start = diagnostic_workflow.find(step_name)
        next_step = diagnostic_workflow.find("\n      - ", step_start + 1)
        if diagnostic_workflow.find("if: github.event_name == 'push'", step_start, next_step if next_step >= 0 else len(diagnostic_workflow)) >= 0:
            blockers.append("A source push can still package diagnostic output at step: " + step_name)
    return blockers
