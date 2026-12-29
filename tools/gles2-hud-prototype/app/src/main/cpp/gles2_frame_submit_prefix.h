#pragma once

#include <cstdint>
#include <cmath>

namespace pavo::gles2::abi_v1 {

enum class FrameSubmitPrefixStageV1 : std::uint32_t {
    None = 0u,
    CacheIdentity = 1u,
    Celestial = 2u,
    NightStarsBarrier = 3u,
    DarkDiscBarrier = 4u,
    OpaqueTerrainBarrier = 5u,
    Default = 6u,
    Text = 7u,
    TranslucentItem = 8u,
    CrumblingOpaque = 9u,
    Shadow = 10u,
    WaterMask = 11u,
    Lightning = 12u,
    EnergySwirl = 13u,
    Additive = 14u,
    PostAdditiveTerrainBarrier = 15u,
    TranslucentParticle = 16u,
    DeferredOutlineBarrier = 17u,
    CrumblingTranslucent = 18u,
    CloudsBarrier = 19u,
    WeatherBarrier = 20u,
    BorderBarrier = 21u,
    SeeThrough = 22u,
    Hand = 23u,
    PostHandOutlineBarrier = 24u,
    ScreenEffectsBarrier = 25u,
    CrosshairBarrier = 26u,
    HudBarrier = 27u,
    PresentBarrier = 28u,
};

inline bool hand_mvp_is_valid_v1(const float* hand_mvp) noexcept {
    if (!hand_mvp) return false;
    for (std::uint32_t index = 0u; index < 16u; ++index) {
        if (!std::isfinite(hand_mvp[index])) return false;
    }
    return true;
}

// This is intentionally a tiny ordered transaction primitive. The barrier
// dispatcher is synchronous and each stage advances only after the previous
// stage succeeds. Events 2/3/5/6/7/8/9/10/11 are native stars/dark-disc/
// deferred-outline/clouds/weather/world-border/post-Hand/screen/crosshair draws; remaining events dispatch synchronously to
// Rust. The Hand stage owns only its explicit depth clear; frame clear/prelude
// still stay outside.
template <typename CacheIdentity, typename DrawPass, typename Barrier>
bool execute_frame_submit_prefix_v1(
    CacheIdentity&& cache_identity,
    DrawPass&& draw_pass,
    Barrier&& barrier,
    std::uint32_t* failed_stage) {
    const auto fail = [failed_stage](FrameSubmitPrefixStageV1 stage) {
        if (failed_stage) *failed_stage = static_cast<std::uint32_t>(stage);
        return false;
    };
    if (failed_stage) *failed_stage = static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::None);

    if (!cache_identity()) return fail(FrameSubmitPrefixStageV1::CacheIdentity);
    if (!draw_pass(11u)) return fail(FrameSubmitPrefixStageV1::Celestial);
    if (!barrier(2u)) return fail(FrameSubmitPrefixStageV1::NightStarsBarrier);
    if (!barrier(3u)) return fail(FrameSubmitPrefixStageV1::DarkDiscBarrier);
    if (!barrier(1u)) return fail(FrameSubmitPrefixStageV1::OpaqueTerrainBarrier);
    if (!draw_pass(0u)) return fail(FrameSubmitPrefixStageV1::Default);
    if (!draw_pass(1u)) return fail(FrameSubmitPrefixStageV1::Text);
    if (!draw_pass(2u)) return fail(FrameSubmitPrefixStageV1::TranslucentItem);
    if (!draw_pass(3u)) return fail(FrameSubmitPrefixStageV1::CrumblingOpaque);
    if (!draw_pass(4u)) return fail(FrameSubmitPrefixStageV1::Shadow);
    if (!draw_pass(5u)) return fail(FrameSubmitPrefixStageV1::WaterMask);
    if (!draw_pass(12u)) return fail(FrameSubmitPrefixStageV1::Lightning);
    if (!draw_pass(6u)) return fail(FrameSubmitPrefixStageV1::EnergySwirl);
    if (!draw_pass(9u)) return fail(FrameSubmitPrefixStageV1::Additive);
    if (!barrier(4u)) return fail(FrameSubmitPrefixStageV1::PostAdditiveTerrainBarrier);
    if (!draw_pass(7u)) return fail(FrameSubmitPrefixStageV1::TranslucentParticle);
    if (!barrier(5u)) return fail(FrameSubmitPrefixStageV1::DeferredOutlineBarrier);
    if (!draw_pass(8u)) return fail(FrameSubmitPrefixStageV1::CrumblingTranslucent);
    if (!barrier(6u)) return fail(FrameSubmitPrefixStageV1::CloudsBarrier);
    if (!barrier(7u)) return fail(FrameSubmitPrefixStageV1::WeatherBarrier);
    if (!barrier(8u)) return fail(FrameSubmitPrefixStageV1::BorderBarrier);
    if (!draw_pass(10u)) return fail(FrameSubmitPrefixStageV1::SeeThrough);
    // Prefix command 13 is distinct from entity material pass 12, which is
    // already used by the Lightning command in this transaction.
    if (!draw_pass(13u)) return fail(FrameSubmitPrefixStageV1::Hand);
    if (!barrier(9u)) return fail(FrameSubmitPrefixStageV1::PostHandOutlineBarrier);
    if (!barrier(10u)) return fail(FrameSubmitPrefixStageV1::ScreenEffectsBarrier);
    if (!barrier(11u)) return fail(FrameSubmitPrefixStageV1::CrosshairBarrier);
    if (!barrier(12u)) return fail(FrameSubmitPrefixStageV1::HudBarrier);
    if (!barrier(13u)) return fail(FrameSubmitPrefixStageV1::PresentBarrier);
    return true;
}

// The WGPU hand pass clears reversed-Z depth over the complete surface before
// drawing. Keep restoration unconditional, including when the clear reports
// an error, so post-hand outline/crosshair/HUD stages see the prior state.
template <typename DisableScissor, typename SetDepthMask, typename SetClearDepth,
          typename ClearDepthBuffer, typename CheckErrors, typename RestoreScissor>
bool execute_hand_depth_clear_v1(
    bool previous_scissor, bool previous_depth_mask, float previous_clear_depth,
    DisableScissor&& disable_scissor, SetDepthMask&& set_depth_mask,
    SetClearDepth&& set_clear_depth, ClearDepthBuffer&& clear_depth_buffer,
    CheckErrors&& check_errors, RestoreScissor&& restore_scissor) {
    disable_scissor();
    set_depth_mask(true);
    set_clear_depth(0.0f);
    clear_depth_buffer();
    const bool clear_ok = check_errors();
    set_clear_depth(previous_clear_depth);
    set_depth_mask(previous_depth_mask);
    restore_scissor(previous_scissor);
    const bool restore_ok = check_errors();
    return clear_ok && restore_ok;
}

template <typename ClearDepth, typename DrawHand>
bool execute_hand_pass_v1(std::uint32_t hand_vertex_count, ClearDepth&& clear_depth, DrawHand&& draw_hand) {
    if (hand_vertex_count == 0u) return true;
    if (hand_vertex_count % 4u != 0u) return false;
    if (!clear_depth()) return false;
    return draw_hand(hand_vertex_count / 4u);
}

} // namespace pavo::gles2::abi_v1
