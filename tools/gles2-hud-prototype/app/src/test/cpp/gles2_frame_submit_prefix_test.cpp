#include "gles2_frame_submit_prefix.h"

#include <cassert>
#include <cstdint>
#include <limits>
#include <vector>

using pavo::gles2::abi_v1::FrameSubmitPrefixStageV1;
using pavo::gles2::abi_v1::execute_frame_submit_prefix_v1;
using pavo::gles2::abi_v1::execute_hand_depth_clear_v1;
using pavo::gles2::abi_v1::execute_hand_pass_v1;
using pavo::gles2::abi_v1::hand_mvp_is_valid_v1;

namespace {

void test_exact_prefix_order() {
    std::vector<std::uint32_t> trace;
    std::uint32_t failed_stage = 99u;
    const bool ok = execute_frame_submit_prefix_v1(
        [&]() { trace.push_back(100u); return true; },
        [&](std::uint32_t pass) { trace.push_back(200u + pass); return true; },
        [&](std::uint32_t event) { trace.push_back(300u + event); return true; },
        &failed_stage);

    const std::vector<std::uint32_t> expected{
        100u,       // cached descriptor/frame/generation identity
        211u,       // Celestial
        302u,       // synchronous NIGHT_STARS callback
        303u,       // synchronous DARK_DISC callback
        301u,       // synchronous OPAQUE_TERRAIN callback
        200u, 201u, 202u, 203u, 204u, 205u, 212u, 206u, 209u,
        304u,       // synchronous post-Additive early-outline/debug/translucent-terrain callback
        207u,       // native TranslucentParticle after the callback
        305u,       // deferred outline Rust barrier
        208u,       // native CrumblingTranslucent
        306u,       // cloud Rust barrier
        307u,       // weather Rust barrier
        308u,       // world-border Rust barrier
        210u,       // native SeeThrough
        213u,       // native Hand depth clear and field-54 draw
        309u,       // post-hand glowing outline
        310u,       // screen effects
        311u,       // debug crosshair
        312u,       // HUD draw and animation-state commit
        313u,       // EGL present
    };
    assert(ok);
    assert(trace == expected);
    assert(failed_stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::None));
}

void test_callback_failure_stops_every_later_entity_pass() {
    struct FailureCase {
        std::uint32_t event;
        FrameSubmitPrefixStageV1 stage;
        std::vector<std::uint32_t> expected;
    };
    const FailureCase cases[]{
        {2u, FrameSubmitPrefixStageV1::NightStarsBarrier, {100u, 211u, 302u}},
        {3u, FrameSubmitPrefixStageV1::DarkDiscBarrier, {100u, 211u, 302u, 303u}},
        {1u, FrameSubmitPrefixStageV1::OpaqueTerrainBarrier, {100u, 211u, 302u, 303u, 301u}},
        {4u, FrameSubmitPrefixStageV1::PostAdditiveTerrainBarrier,
            {100u, 211u, 302u, 303u, 301u, 200u, 201u, 202u, 203u, 204u, 205u, 212u, 206u, 209u, 304u}},
        {5u, FrameSubmitPrefixStageV1::DeferredOutlineBarrier,
            {100u, 211u, 302u, 303u, 301u, 200u, 201u, 202u, 203u, 204u, 205u, 212u, 206u, 209u, 304u, 207u, 305u}},
        {6u, FrameSubmitPrefixStageV1::CloudsBarrier,
            {100u, 211u, 302u, 303u, 301u, 200u, 201u, 202u, 203u, 204u, 205u, 212u, 206u, 209u, 304u, 207u, 305u, 208u, 306u}},
        {7u, FrameSubmitPrefixStageV1::WeatherBarrier,
            {100u, 211u, 302u, 303u, 301u, 200u, 201u, 202u, 203u, 204u, 205u, 212u, 206u, 209u, 304u, 207u, 305u, 208u, 306u, 307u}},
        {8u, FrameSubmitPrefixStageV1::BorderBarrier,
            {100u, 211u, 302u, 303u, 301u, 200u, 201u, 202u, 203u, 204u, 205u, 212u, 206u, 209u, 304u, 207u, 305u, 208u, 306u, 307u, 308u}},
    };
    for (const auto& failure : cases) {
        std::vector<std::uint32_t> trace;
        std::uint32_t failed_stage = 0u;
        const bool ok = execute_frame_submit_prefix_v1(
            [&]() { trace.push_back(100u); return true; },
            [&](std::uint32_t pass) { trace.push_back(200u + pass); return true; },
            [&](std::uint32_t event) {
                trace.push_back(300u + event);
                return event != failure.event;
            },
            &failed_stage);
        assert(!ok);
        assert(trace == failure.expected);
        assert(failed_stage == static_cast<std::uint32_t>(failure.stage));
    }
}

void test_cache_identity_mismatch_fails_before_any_pass_or_callback() {
    std::vector<std::uint32_t> trace;
    std::uint32_t failed_stage = 0u;
    const bool ok = execute_frame_submit_prefix_v1(
        [&]() { trace.push_back(100u); return false; },
        [&](std::uint32_t pass) { trace.push_back(200u + pass); return true; },
        [&](std::uint32_t event) { trace.push_back(300u + event); return true; },
        &failed_stage);

    assert(!ok);
    assert(trace == std::vector<std::uint32_t>{100u});
    assert(failed_stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::CacheIdentity));
}

void test_entity_pass_failure_stops_every_later_pass() {
    std::vector<std::uint32_t> trace;
    std::uint32_t failed_stage = 0u;
    const bool ok = execute_frame_submit_prefix_v1(
        [&]() { trace.push_back(100u); return true; },
        [&](std::uint32_t pass) {
            trace.push_back(200u + pass);
            return pass != 3u;
        },
        [&](std::uint32_t event) { trace.push_back(300u + event); return true; },
        &failed_stage);

    const std::vector<std::uint32_t> expected{
        100u, 211u, 302u, 303u, 301u, 200u, 201u, 202u, 203u,
    };
    assert(!ok);
    assert(trace == expected);
    assert(failed_stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::CrumblingOpaque));
}

void test_new_native_pass_failures_stop_the_remaining_transaction() {
    struct FailureCase {
        std::uint32_t pass;
        FrameSubmitPrefixStageV1 stage;
        std::vector<std::uint32_t> expected;
    };
    const FailureCase cases[]{
        {12u, FrameSubmitPrefixStageV1::Lightning,
            {100u, 211u, 302u, 303u, 301u, 200u, 201u, 202u, 203u, 204u, 205u, 212u}},
        {6u, FrameSubmitPrefixStageV1::EnergySwirl,
            {100u, 211u, 302u, 303u, 301u, 200u, 201u, 202u, 203u, 204u, 205u, 212u, 206u}},
        {9u, FrameSubmitPrefixStageV1::Additive,
            {100u, 211u, 302u, 303u, 301u, 200u, 201u, 202u, 203u, 204u, 205u, 212u, 206u, 209u}},
        {7u, FrameSubmitPrefixStageV1::TranslucentParticle,
            {100u, 211u, 302u, 303u, 301u, 200u, 201u, 202u, 203u, 204u, 205u, 212u, 206u, 209u, 304u, 207u}},
        {8u, FrameSubmitPrefixStageV1::CrumblingTranslucent,
            {100u, 211u, 302u, 303u, 301u, 200u, 201u, 202u, 203u, 204u, 205u, 212u, 206u, 209u, 304u, 207u, 305u, 208u}},
        {10u, FrameSubmitPrefixStageV1::SeeThrough,
            {100u, 211u, 302u, 303u, 301u, 200u, 201u, 202u, 203u, 204u, 205u, 212u, 206u, 209u, 304u, 207u, 305u, 208u, 306u, 307u, 308u, 210u}},
        {13u, FrameSubmitPrefixStageV1::Hand,
            {100u, 211u, 302u, 303u, 301u, 200u, 201u, 202u, 203u, 204u, 205u, 212u, 206u, 209u, 304u, 207u, 305u, 208u, 306u, 307u, 308u, 210u, 213u}},
    };
    for (const auto& failure : cases) {
        std::vector<std::uint32_t> trace;
        std::uint32_t failed_stage = 0u;
        const bool ok = execute_frame_submit_prefix_v1(
            [&]() { trace.push_back(100u); return true; },
            [&](std::uint32_t pass) {
                trace.push_back(200u + pass);
                return pass != failure.pass;
            },
            [&](std::uint32_t event) { trace.push_back(300u + event); return true; },
            &failed_stage);
        assert(!ok);
        assert(trace == failure.expected);
        assert(failed_stage == static_cast<std::uint32_t>(failure.stage));
    }
}

void test_post_hand_callbacks_fail_closed_in_order() {
    struct FailureCase {
        std::uint32_t event;
        FrameSubmitPrefixStageV1 stage;
    };
    const FailureCase cases[]{
        {9u, FrameSubmitPrefixStageV1::PostHandOutlineBarrier},
        {10u, FrameSubmitPrefixStageV1::ScreenEffectsBarrier},
        {11u, FrameSubmitPrefixStageV1::CrosshairBarrier},
        {12u, FrameSubmitPrefixStageV1::HudBarrier},
        {13u, FrameSubmitPrefixStageV1::PresentBarrier},
    };
    const std::vector<std::uint32_t> through_hand{
        100u, 211u, 302u, 303u, 301u, 200u, 201u, 202u, 203u, 204u,
        205u, 212u, 206u, 209u, 304u, 207u, 305u, 208u, 306u, 307u,
        308u, 210u, 213u,
    };
    for (const auto& failure : cases) {
        std::vector<std::uint32_t> trace;
        std::uint32_t failed_stage = 0u;
        const bool ok = execute_frame_submit_prefix_v1(
            [&]() { trace.push_back(100u); return true; },
            [&](std::uint32_t pass) { trace.push_back(200u + pass); return true; },
            [&](std::uint32_t event) {
                trace.push_back(300u + event);
                return event != failure.event;
            },
            &failed_stage);
        auto expected = through_hand;
        for (std::uint32_t event = 9u; event <= failure.event; ++event) {
            expected.push_back(300u + event);
        }
        assert(!ok);
        assert(trace == expected);
        assert(failed_stage == static_cast<std::uint32_t>(failure.stage));
    }
}

void test_empty_and_mixed_hand_clear_draw_order() {
    std::vector<std::uint32_t> empty_trace;
    assert(execute_hand_pass_v1(0u,
        [&]() { empty_trace.push_back(1u); return true; },
        [&](std::uint32_t) { empty_trace.push_back(2u); return true; }));
    assert(empty_trace.empty());

    std::vector<std::uint32_t> mixed_trace;
    assert(execute_hand_pass_v1(12u,
        [&]() { mixed_trace.push_back(1u); return true; },
        [&](std::uint32_t quad_count) {
            assert(quad_count == 3u); // Mixed hand materials stay in one ordered field-54 draw.
            mixed_trace.push_back(2u);
            return true;
        }));
    assert(mixed_trace == std::vector<std::uint32_t>({1u, 2u}));

    mixed_trace.clear();
    assert(!execute_hand_pass_v1(4u,
        [&]() { mixed_trace.push_back(3u); return false; },
        [&](std::uint32_t) { mixed_trace.push_back(4u); return true; }));
    assert(mixed_trace == std::vector<std::uint32_t>{3u});

    mixed_trace.clear();
    assert(!execute_hand_pass_v1(5u,
        [&]() { mixed_trace.push_back(5u); return true; },
        [&](std::uint32_t) { mixed_trace.push_back(6u); return true; }));
    assert(mixed_trace.empty()); // Malformed non-quad vertex count fails before clear.
}

void test_hand_mvp_must_be_finite_and_present() {
    float matrix[16]{};
    assert(hand_mvp_is_valid_v1(matrix));
    assert(!hand_mvp_is_valid_v1(nullptr));
    matrix[9] = std::numeric_limits<float>::quiet_NaN();
    assert(!hand_mvp_is_valid_v1(matrix));
    matrix[9] = std::numeric_limits<float>::infinity();
    assert(!hand_mvp_is_valid_v1(matrix));
}

void test_hand_depth_clear_uses_full_surface_and_restores_state_after_errors() {
    bool scissor = true;
    bool depth_mask = false;
    float clear_depth = 0.75f;
    std::vector<std::uint32_t> trace;
    int error_checks = 0;
    const bool ok = execute_hand_depth_clear_v1(
        scissor, depth_mask, clear_depth,
        [&]() { trace.push_back(1u); scissor = false; },
        [&](bool enabled) { trace.push_back(enabled ? 2u : 7u); depth_mask = enabled; },
        [&](float value) { trace.push_back(value == 0.0f ? 3u : 6u); clear_depth = value; },
        [&]() {
            assert(!scissor);
            assert(depth_mask);
            assert(clear_depth == 0.0f);
            trace.push_back(4u);
        },
        [&]() { trace.push_back(5u); return ++error_checks != 1; },
        [&](bool enabled) { trace.push_back(enabled ? 8u : 9u); scissor = enabled; });
    assert(!ok); // Simulate a GL error during the clear; restoration must still run.
    assert(trace == std::vector<std::uint32_t>({1u, 2u, 3u, 4u, 5u, 6u, 7u, 8u, 5u}));
    assert(scissor);
    assert(!depth_mask);
    assert(clear_depth == 0.75f);
}

} // namespace

int main() {
    test_exact_prefix_order();
    test_callback_failure_stops_every_later_entity_pass();
    test_cache_identity_mismatch_fails_before_any_pass_or_callback();
    test_entity_pass_failure_stops_every_later_pass();
    test_new_native_pass_failures_stop_the_remaining_transaction();
    test_post_hand_callbacks_fail_closed_in_order();
    test_empty_and_mixed_hand_clear_draw_order();
    test_hand_mvp_must_be_finite_and_present();
    test_hand_depth_clear_uses_full_surface_and_restores_state_after_errors();
    return 0;
}
