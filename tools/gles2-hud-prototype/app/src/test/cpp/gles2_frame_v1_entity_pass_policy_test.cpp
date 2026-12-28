#include "gles2_frame_entity_pass_policy.h"

#include <array>
#include <cassert>
#include <cstdio>
#include <cstdint>
#include <initializer_list>
#include <limits>

namespace {

using pavo::EntityBlendMode;
using pavo::EntityDepthFunction;
using pavo::EntityOverlayFilter;
using pavo::EntityPassPolicy;

EntityPassPolicy policy_for(std::uint32_t pass) {
    EntityPassPolicy policy{};
    assert(pavo::entity_pass_policy(pass, &policy));
    return policy;
}

void test_pass_table_and_field_families() {
    constexpr std::array<std::uint32_t, 13> fields = {
        39u, 39u, 39u, 39u, 39u, 39u, 39u, 39u, 39u, 49u, 50u, 52u, 54u,
    };
    constexpr std::array<EntityOverlayFilter, 13> filters = {
        EntityOverlayFilter::Default,
        EntityOverlayFilter::Text,
        EntityOverlayFilter::TranslucentItem,
        EntityOverlayFilter::OpaqueCrumbling,
        EntityOverlayFilter::Shadow,
        EntityOverlayFilter::WaterMask,
        EntityOverlayFilter::EnergySwirl,
        EntityOverlayFilter::TranslucentParticle,
        EntityOverlayFilter::TranslucentCrumbling,
        EntityOverlayFilter::None,
        EntityOverlayFilter::None,
        EntityOverlayFilter::None,
        EntityOverlayFilter::None,
    };
    constexpr std::array<bool, 13> dynamic_lights = {
        true, true, true, false, true, true, false, true, false, true, true, false, true,
    };
    for (std::uint32_t pass = 0; pass < fields.size(); ++pass) {
        EntityPassPolicy policy{};
        assert(pavo::entity_pass_policy(pass, &policy));
        assert(policy.field_id == fields[pass]);
        assert(policy.overlay_filter == filters[pass]);
        assert(policy.use_dynamic_lights == dynamic_lights[pass]);
        assert((policy.overlay_count == 0u) == (filters[pass] == EntityOverlayFilter::None));
        assert(policy.overlay_count == 0u || policy.overlays != nullptr);
    }
    EntityPassPolicy untouched{};
    untouched.field_id = 777u;
    assert(!pavo::entity_pass_policy(13u, &untouched));
    assert(!pavo::entity_pass_policy(std::numeric_limits<std::uint32_t>::max(), &untouched));
    assert(!pavo::entity_pass_policy(0u, nullptr));
    assert(untouched.field_id == 777u);
}

void test_overlay_filter_families_and_reserved_overlay_four() {
    const auto default_policy = policy_for(0u);
    constexpr std::array<std::uint32_t, 25> default_overlays = {
        0u, 1u, 5u, 6u, 7u, 8u, 9u, 10u,
        16u, 17u, 18u, 19u, 20u, 21u, 22u, 23u,
        24u, 25u, 26u, 27u, 28u, 29u, 30u, 31u, 36u,
    };
    for (const auto overlay : default_overlays) assert(pavo::entity_overlay_allowed(default_policy, overlay));
    for (const auto overlay : {2u, 3u, 4u, 11u, 12u, 13u, 14u, 15u, 32u, 33u, 34u, 35u, 37u, 65535u}) {
        assert(!pavo::entity_overlay_allowed(default_policy, overlay));
    }
    const auto text = policy_for(1u);
    assert(pavo::entity_overlay_allowed(text, 35u));
    assert(!pavo::entity_overlay_allowed(text, 34u));
    const auto item = policy_for(2u);
    assert(pavo::entity_overlay_allowed(item, 32u));
    assert(pavo::entity_overlay_allowed(item, 33u));
    assert(!pavo::entity_overlay_allowed(item, 31u));
    assert(!pavo::entity_overlay_allowed(item, 34u));
    const auto opaque_crumbling = policy_for(3u);
    assert(pavo::entity_overlay_allowed(opaque_crumbling, 11u));
    assert(!pavo::entity_overlay_allowed(opaque_crumbling, 10u));
    assert(!pavo::entity_overlay_allowed(opaque_crumbling, 12u));
    const auto shadow = policy_for(4u);
    assert(pavo::entity_overlay_allowed(shadow, 14u));
    assert(!pavo::entity_overlay_allowed(shadow, 13u));
    assert(!pavo::entity_overlay_allowed(shadow, 15u));
    const auto water = policy_for(5u);
    assert(pavo::entity_overlay_allowed(water, 13u));
    assert(!pavo::entity_overlay_allowed(water, 12u));
    assert(!pavo::entity_overlay_allowed(water, 14u));
    const auto swirl = policy_for(6u);
    assert(pavo::entity_overlay_allowed(swirl, 34u));
    assert(!pavo::entity_overlay_allowed(swirl, 33u));
    assert(!pavo::entity_overlay_allowed(swirl, 35u));
    const auto particle = policy_for(7u);
    assert(pavo::entity_overlay_allowed(particle, 15u));
    assert(!pavo::entity_overlay_allowed(particle, 14u));
    assert(!pavo::entity_overlay_allowed(particle, 16u));
    const auto translucent_crumbling = policy_for(8u);
    assert(pavo::entity_overlay_allowed(translucent_crumbling, 12u));
    assert(!pavo::entity_overlay_allowed(translucent_crumbling, 11u));
    assert(!pavo::entity_overlay_allowed(translucent_crumbling, 13u));
    for (std::uint32_t pass = 9u; pass <= 12u; ++pass) {
        const auto policy = policy_for(pass);
        assert(pavo::entity_overlay_allowed(policy, 4u)); // No pass-level filter; field validation owns metadata.
    }
}

void test_dynamic_light_policy_and_default_overlay_exceptions() {
    const auto ordinary = policy_for(0u);
    assert(pavo::entity_quad_uses_dynamic_lights(ordinary, 0u));
    assert(!pavo::entity_quad_uses_dynamic_lights(ordinary, 9u));
    assert(!pavo::entity_quad_uses_dynamic_lights(ordinary, 10u));
    for (const auto pass : {3u, 6u, 8u, 11u}) {
        assert(!pavo::entity_quad_uses_dynamic_lights(policy_for(pass), 0u));
    }
    for (const auto pass : {1u, 2u, 4u, 5u, 7u, 9u, 10u, 12u}) {
        assert(pavo::entity_quad_uses_dynamic_lights(policy_for(pass), 0u));
    }
}

void expect_state(std::uint32_t pass, bool energy_swirl, bool cull, bool polygon,
                  float polygon_factor, float polygon_units, bool depth_write,
                  bool color_write, EntityDepthFunction depth, EntityBlendMode blend,
                  bool disable_scissor) {
    const auto state = pavo::entity_gl_state_for(policy_for(pass), energy_swirl);
    assert(state.cull_back == cull);
    assert(state.polygon_offset == polygon);
    assert(state.polygon_factor == polygon_factor);
    assert(state.polygon_units == polygon_units);
    assert(state.depth_write == depth_write);
    assert(state.color_write == color_write);
    assert(state.depth_function == depth);
    assert(state.blend_mode == blend);
    assert(state.disable_scissor == disable_scissor);
}

void test_gl_state_table_for_all_vanilla_passes() {
    expect_state(0u, false, false, false, 1.0f, 10.0f, true, true,
                 EntityDepthFunction::Gequal, EntityBlendMode::Alpha, false);
    expect_state(1u, false, true, true, 1.0f, 10.0f, true, true,
                 EntityDepthFunction::Gequal, EntityBlendMode::Alpha, false);
    expect_state(2u, false, false, false, 1.0f, 10.0f, false, true,
                 EntityDepthFunction::Gequal, EntityBlendMode::Alpha, false);
    expect_state(3u, false, true, true, 1.0f, 10.0f, false, true,
                 EntityDepthFunction::Gequal, EntityBlendMode::Crumbling, false);
    expect_state(4u, false, true, true, 0.015f, 128.0f, false, true,
                 EntityDepthFunction::Gequal, EntityBlendMode::Alpha, false);
    expect_state(5u, false, false, false, 1.0f, 10.0f, true, false,
                 EntityDepthFunction::Gequal, EntityBlendMode::Disabled, false);
    expect_state(6u, true, false, false, 1.0f, 10.0f, false, true,
                 EntityDepthFunction::Gequal, EntityBlendMode::EnergySwirl, false);
    expect_state(7u, false, false, false, 1.0f, 10.0f, true, true,
                 EntityDepthFunction::Gequal, EntityBlendMode::Alpha, false);
    expect_state(8u, false, true, true, 1.0f, 10.0f, false, true,
                 EntityDepthFunction::Gequal, EntityBlendMode::Crumbling, false);
    expect_state(9u, false, false, false, 1.0f, 10.0f, false, true,
                 EntityDepthFunction::Gequal, EntityBlendMode::Additive, false);
    expect_state(10u, false, true, false, 1.0f, 10.0f, false, true,
                 EntityDepthFunction::Always, EntityBlendMode::Alpha, false);
    expect_state(11u, false, false, false, 1.0f, 10.0f, false, true,
                 EntityDepthFunction::Always, EntityBlendMode::Celestial, true);
    expect_state(12u, false, false, false, 1.0f, 10.0f, true, true,
                 EntityDepthFunction::Gequal, EntityBlendMode::Alpha, false);
}

void test_energy_swirl_override_disables_depth_write_for_any_supported_pass() {
    expect_state(0u, true, false, false, 1.0f, 10.0f, false, true,
                 EntityDepthFunction::Gequal, EntityBlendMode::EnergySwirl, false);
}

}  // namespace

int main() {
    test_pass_table_and_field_families();
    test_overlay_filter_families_and_reserved_overlay_four();
    test_dynamic_light_policy_and_default_overlay_exceptions();
    test_gl_state_table_for_all_vanilla_passes();
    test_energy_swirl_override_disables_depth_write_for_any_supported_pass();
    std::puts("PASS: Frame v1 entity pass/material/GL-state table (13 passes)");
    return 0;
}
