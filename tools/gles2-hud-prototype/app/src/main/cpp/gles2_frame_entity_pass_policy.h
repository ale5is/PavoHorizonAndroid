#pragma once

#include <cstddef>
#include <cstdint>

namespace pavo {

enum class EntityOverlayFilter : std::uint8_t {
    None,
    Default,
    Text,
    TranslucentItem,
    OpaqueCrumbling,
    Shadow,
    WaterMask,
    EnergySwirl,
    TranslucentParticle,
    TranslucentCrumbling,
};

// GLES2 enum values are part of the pure state contract. The renderer casts
// these values directly to GLenum, so host tests verify the exact GL mapping.
enum class EntityDepthFunction : std::uint32_t { Gequal = 0x0206u, Always = 0x0207u };
enum class EntityBlendEquation : std::uint32_t { Add = 0x8006u };
enum class EntityBlendFactor : std::uint32_t {
    Zero = 0u,
    One = 1u,
    SrcColor = 0x0300u,
    SrcAlpha = 0x0302u,
    OneMinusSrcAlpha = 0x0303u,
    DstColor = 0x0306u,
};

struct EntityPassPolicy {
    std::uint32_t field_id = 39u;
    EntityOverlayFilter overlay_filter = EntityOverlayFilter::Default;
    const std::uint16_t* overlays = nullptr;
    std::size_t overlay_count = 0u;
    bool use_dynamic_lights = true;
    bool additive = false;
    bool see_through = false;
    bool polygon_offset = false;
    bool water_mask = false;
    bool entity_shadow = false;
    bool translucent_item = false;
    bool celestial = false;
    bool crumbling = false;
    bool translucent_crumbling = false;
};

struct EntityGlState {
    bool cull_back = false;
    bool polygon_offset = false;
    float polygon_factor = 1.0f;
    float polygon_units = 10.0f;
    bool depth_write = true;
    bool color_write = true;
    bool disable_scissor = false;
    EntityDepthFunction depth_function = EntityDepthFunction::Gequal;
    bool blend_enabled = true;
    EntityBlendEquation blend_equation = EntityBlendEquation::Add;
    EntityBlendFactor src_rgb = EntityBlendFactor::SrcAlpha;
    EntityBlendFactor dst_rgb = EntityBlendFactor::OneMinusSrcAlpha;
    EntityBlendFactor src_alpha = EntityBlendFactor::One;
    EntityBlendFactor dst_alpha = EntityBlendFactor::OneMinusSrcAlpha;
};

inline constexpr std::uint16_t kEntityDefaultOverlays[] = {
    0u, 1u, 5u, 6u, 7u, 8u, 9u, 10u,
    16u, 17u, 18u, 19u, 20u, 21u, 22u, 23u,
    24u, 25u, 26u, 27u, 28u, 29u, 30u, 31u, 36u,
};
inline constexpr std::uint16_t kEntityTextOverlays[] = {35u};
inline constexpr std::uint16_t kEntityTranslucentItemOverlays[] = {32u, 33u};
inline constexpr std::uint16_t kEntityOpaqueCrumblingOverlays[] = {11u};
inline constexpr std::uint16_t kEntityShadowOverlays[] = {14u};
inline constexpr std::uint16_t kEntityWaterMaskOverlays[] = {13u};
inline constexpr std::uint16_t kEntityEnergySwirlOverlays[] = {34u};
inline constexpr std::uint16_t kEntityTranslucentParticleOverlays[] = {15u};
inline constexpr std::uint16_t kEntityTranslucentCrumblingOverlays[] = {12u};

// Frame v1 entity pass IDs are stable ABI values 0..12.
inline bool entity_pass_policy(std::uint32_t pass_id, EntityPassPolicy* out) noexcept {
    if (!out) return false;
    EntityPassPolicy policy{};
    switch (pass_id) {
        case 0u:
            policy.overlay_filter = EntityOverlayFilter::Default;
            policy.overlays = kEntityDefaultOverlays;
            policy.overlay_count = sizeof(kEntityDefaultOverlays) / sizeof(kEntityDefaultOverlays[0]);
            break;
        case 1u:
            policy.overlay_filter = EntityOverlayFilter::Text;
            policy.overlays = kEntityTextOverlays;
            policy.overlay_count = sizeof(kEntityTextOverlays) / sizeof(kEntityTextOverlays[0]);
            policy.polygon_offset = true;
            break;
        case 2u:
            policy.overlay_filter = EntityOverlayFilter::TranslucentItem;
            policy.overlays = kEntityTranslucentItemOverlays;
            policy.overlay_count = sizeof(kEntityTranslucentItemOverlays) / sizeof(kEntityTranslucentItemOverlays[0]);
            policy.translucent_item = true;
            break;
        case 3u:
            policy.overlay_filter = EntityOverlayFilter::OpaqueCrumbling;
            policy.overlays = kEntityOpaqueCrumblingOverlays;
            policy.overlay_count = sizeof(kEntityOpaqueCrumblingOverlays) / sizeof(kEntityOpaqueCrumblingOverlays[0]);
            policy.use_dynamic_lights = false;
            policy.crumbling = true;
            break;
        case 4u:
            policy.overlay_filter = EntityOverlayFilter::Shadow;
            policy.overlays = kEntityShadowOverlays;
            policy.overlay_count = sizeof(kEntityShadowOverlays) / sizeof(kEntityShadowOverlays[0]);
            policy.entity_shadow = true;
            break;
        case 5u:
            policy.overlay_filter = EntityOverlayFilter::WaterMask;
            policy.overlays = kEntityWaterMaskOverlays;
            policy.overlay_count = sizeof(kEntityWaterMaskOverlays) / sizeof(kEntityWaterMaskOverlays[0]);
            policy.water_mask = true;
            break;
        case 6u:
            policy.overlay_filter = EntityOverlayFilter::EnergySwirl;
            policy.overlays = kEntityEnergySwirlOverlays;
            policy.overlay_count = sizeof(kEntityEnergySwirlOverlays) / sizeof(kEntityEnergySwirlOverlays[0]);
            policy.use_dynamic_lights = false;
            break;
        case 7u:
            policy.overlay_filter = EntityOverlayFilter::TranslucentParticle;
            policy.overlays = kEntityTranslucentParticleOverlays;
            policy.overlay_count = sizeof(kEntityTranslucentParticleOverlays) / sizeof(kEntityTranslucentParticleOverlays[0]);
            break;
        case 8u:
            policy.overlay_filter = EntityOverlayFilter::TranslucentCrumbling;
            policy.overlays = kEntityTranslucentCrumblingOverlays;
            policy.overlay_count = sizeof(kEntityTranslucentCrumblingOverlays) / sizeof(kEntityTranslucentCrumblingOverlays[0]);
            policy.use_dynamic_lights = false;
            policy.crumbling = true;
            policy.translucent_crumbling = true;
            break;
        case 9u:
            policy.field_id = 49u;
            policy.overlay_filter = EntityOverlayFilter::None;
            policy.overlays = nullptr;
            policy.overlay_count = 0u;
            policy.additive = true;
            break;
        case 10u:
            policy.field_id = 50u;
            policy.overlay_filter = EntityOverlayFilter::None;
            policy.overlays = nullptr;
            policy.overlay_count = 0u;
            policy.see_through = true;
            break;
        case 11u:
            policy.field_id = 52u;
            policy.overlay_filter = EntityOverlayFilter::None;
            policy.overlays = nullptr;
            policy.overlay_count = 0u;
            policy.use_dynamic_lights = false;
            policy.celestial = true;
            break;
        case 12u:
            policy.field_id = 54u;
            policy.overlay_filter = EntityOverlayFilter::None;
            policy.overlays = nullptr;
            policy.overlay_count = 0u;
            break;
        default:
            return false;
    }
    *out = policy;
    return true;
}

inline bool entity_overlay_allowed(const EntityPassPolicy& policy, std::uint32_t overlay) noexcept {
    if (policy.overlay_count == 0u) return true;
    if (!policy.overlays) return false;
    for (std::size_t index = 0u; index < policy.overlay_count; ++index) {
        if (policy.overlays[index] == overlay) return true;
    }
    return false;
}

inline bool entity_quad_uses_dynamic_lights(const EntityPassPolicy& policy, std::uint32_t overlay) noexcept {
    return policy.use_dynamic_lights && !(policy.field_id == 39u && (overlay == 9u || overlay == 10u));
}

inline EntityGlState entity_gl_state_for(const EntityPassPolicy& policy, bool has_energy_swirl) noexcept {
    EntityGlState state{};
    state.cull_back = policy.see_through || policy.polygon_offset || policy.entity_shadow || policy.crumbling;
    state.polygon_offset = policy.polygon_offset || policy.entity_shadow || policy.crumbling;
    state.polygon_factor = policy.entity_shadow ? 0.015f : 1.0f;
    state.polygon_units = policy.entity_shadow ? 128.0f : 10.0f;
    state.depth_write = !policy.additive && !policy.see_through && !policy.entity_shadow &&
        !policy.translucent_item && !policy.celestial && !policy.crumbling && !has_energy_swirl;
    state.color_write = !policy.water_mask;
    state.disable_scissor = policy.celestial;
    state.depth_function = (policy.see_through || policy.celestial)
        ? EntityDepthFunction::Always : EntityDepthFunction::Gequal;
    if (has_energy_swirl) {
        state.src_rgb = EntityBlendFactor::One;
        state.dst_rgb = EntityBlendFactor::One;
        state.src_alpha = EntityBlendFactor::One;
        state.dst_alpha = EntityBlendFactor::One;
    } else if (policy.celestial) {
        state.src_rgb = EntityBlendFactor::One;
        state.dst_rgb = EntityBlendFactor::One;
        state.src_alpha = EntityBlendFactor::Zero;
        state.dst_alpha = EntityBlendFactor::OneMinusSrcAlpha;
    } else if (policy.crumbling) {
        state.src_rgb = EntityBlendFactor::DstColor;
        state.dst_rgb = EntityBlendFactor::SrcColor;
        state.src_alpha = EntityBlendFactor::One;
        state.dst_alpha = EntityBlendFactor::Zero;
    } else if (policy.water_mask) {
        state.blend_enabled = false;
    } else if (policy.additive) {
        state.src_rgb = EntityBlendFactor::SrcAlpha;
        state.dst_rgb = EntityBlendFactor::One;
        state.src_alpha = EntityBlendFactor::SrcAlpha;
        state.dst_alpha = EntityBlendFactor::One;
    }
    return state;
}

}  // namespace pavo
