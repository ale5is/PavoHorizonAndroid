#include "horizon_gles2_bridge.h"

#include "horizon_terrain_adapter.h"
#include "gles2_hud_renderer.h"
#include "gles2-line-renderer.h"
#include "gles2-stars-renderer.h"
#include "gles2-sky-background.h"
#include "gles2_weather_renderer.h"
#include "gles2_frame_submit_prefix.h"
#include "gles2_frame_v1_lightning.h"
#include "gles2_frame_entity_pass_policy.h"

#include <GLES2/gl2.h>
#include <algorithm>
#include <cmath>
#include <array>
#include <cmath>
#include <cstring>
#include <iterator>
#include <new>
#include <string>

static_assert(static_cast<std::uint32_t>(PAVO_FRAME_ENTITY_PASS_DEFAULT) == 0u &&
              static_cast<std::uint32_t>(PAVO_FRAME_ENTITY_PASS_TEXT) == 1u &&
              static_cast<std::uint32_t>(PAVO_FRAME_ENTITY_PASS_TRANSLUCENT_ITEM) == 2u &&
              static_cast<std::uint32_t>(PAVO_FRAME_ENTITY_PASS_CRUMBLING_OPAQUE) == 3u &&
              static_cast<std::uint32_t>(PAVO_FRAME_ENTITY_PASS_SHADOW) == 4u &&
              static_cast<std::uint32_t>(PAVO_FRAME_ENTITY_PASS_WATER_MASK) == 5u &&
              static_cast<std::uint32_t>(PAVO_FRAME_ENTITY_PASS_ENERGY_SWIRL) == 6u &&
              static_cast<std::uint32_t>(PAVO_FRAME_ENTITY_PASS_TRANSLUCENT_PARTICLE) == 7u &&
              static_cast<std::uint32_t>(PAVO_FRAME_ENTITY_PASS_CRUMBLING_TRANSLUCENT) == 8u &&
              static_cast<std::uint32_t>(PAVO_FRAME_ENTITY_PASS_ADDITIVE) == 9u &&
              static_cast<std::uint32_t>(PAVO_FRAME_ENTITY_PASS_SEE_THROUGH) == 10u &&
              static_cast<std::uint32_t>(PAVO_FRAME_ENTITY_PASS_CELESTIAL) == 11u &&
              static_cast<std::uint32_t>(PAVO_FRAME_ENTITY_PASS_HAND) == 12u,
              "Frame v1 entity pass policy table must match the stable pass ID ABI");
static_assert(sizeof(pavo::gles2::abi_v1::FrameEntityVertexV1Native) == sizeof(PavoGles2EntityVertex),
    "Frame v1 native entity decoder must match the GLES2 renderer vertex ABI");
static_assert(offsetof(PavoGles2EntityVertex, glint_uv) ==
              offsetof(pavo::gles2::abi_v1::FrameEntityVertexV1Native, glint_uv),
    "Frame v1 native entity decoder glint UV offset must match the renderer");
static_assert(sizeof(PavoGles2ScreenQuad) == sizeof(pavo::gles2::abi_v1::ScreenQuadV1),
    "Frame v1 native screen quad must match the 200-byte wire record");
static_assert(offsetof(PavoGles2ScreenQuad, blend_tag) ==
              offsetof(pavo::gles2::abi_v1::ScreenQuadV1, blend_tag),
    "Frame v1 native screen blend tag offset must match the wire record");
static_assert(offsetof(PavoGles2ScreenQuad, sampling) ==
              offsetof(pavo::gles2::abi_v1::ScreenQuadV1, sampling),
    "Frame v1 native screen sampling offset must match the wire record");
static_assert(sizeof(pavo::Gles2ScreenVertex) == sizeof(pavo::gles2::abi_v1::ScreenVertexV1),
    "Frame v1 native screen vertex must match the wire record");

struct PavoGles2Handle {
    static constexpr std::size_t kFrameEntityScratchVertices = 16380u; // 2730 quads, ~0.94 MiB.
    pavo::Gles2TerrainRenderer renderer;
    pavo::Gles2HudRenderer hud_renderer;
    pavo::Gles2LineRenderer line_renderer;
    pavo::Gles2StarsRenderer stars_renderer;
    pavo::Gles2SkyBackground sky_background;
    pavo::Gles2WeatherRenderer weather_renderer;
    pavo::Gles2BorderRenderer border_renderer;
    pavo::Gles2EntityOutlineRenderer entity_outline_renderer;
    pavo::Gles2CloudRenderer cloud_renderer;
    pavo::Gles2TerrainAtlas atlas;
    pavo::gles2::abi_v1::FrameEntityDecodeContextCacheV1 frame_entity_context_cache;
    std::array<PavoGles2EntityVertex, kFrameEntityScratchVertices> frame_entity_scratch{};
    std::array<PavoGles2ScreenQuad, pavo::gles2::abi_v1::kMaxFrameV1ScreenQuads> frame_screen_scratch{};
    std::string error;
    float uv_steps = 32768.0f;
    bool initialized = false;
};

namespace {
void set_error(PavoGles2Handle* handle, const char* message) {
    if (handle) handle->error = message ? message : "Unknown GLES2 bridge error";
}

bool valid_handle(PavoGles2Handle* handle) {
    if (handle) return true;
    return false;
}
}

extern "C" int pavo_gles2_validate_frame_v1(
    const pavo::gles2::abi_v1::PavoGles2FrameV1* frame,
    std::uint32_t expected_window_generation,
    std::uint32_t* error_field_id) {
    const auto result = pavo::gles2::abi_v1::validate_frame(frame, expected_window_generation);
    if (error_field_id) *error_field_id = result.field_id;
    return static_cast<int>(result.error);
}

extern "C" void pavo_gles2_invalidate_frame_v1_cache(PavoGles2Handle* handle) {
    if (handle) handle->frame_entity_context_cache.invalidate();
}

extern "C" int pavo_gles2_frame_v1_read_fields(
    PavoGles2Handle* handle,
    const pavo::gles2::abi_v1::PavoGles2FrameV1* frame,
    std::uint32_t expected_window_generation,
    PavoGles2FrameFieldViewV1* output,
    std::uint32_t output_capacity,
    std::uint32_t* error_field_id) {
    using namespace pavo::gles2::abi_v1;
    if (error_field_id) *error_field_id = 0u;
    if (handle) handle->frame_entity_context_cache.invalidate();
    if (output) {
        const auto clear_count = std::min(output_capacity, kFieldCount);
        for (std::uint32_t index = 0; index < clear_count; ++index)
            output[index] = PavoGles2FrameFieldViewV1{};
    }
    if (!handle || !handle->initialized) {
        if (error_field_id) *error_field_id = 0u;
        set_error(handle, "Frame v1 read requires an initialized GLES2 renderer");
        return static_cast<int>(FrameError::NullFrame);
    }
    if (!output || output_capacity < kFieldCount) {
        if (error_field_id) *error_field_id = output_capacity;
        set_error(handle, "Frame v1 read requires a 71-field output table");
        return static_cast<int>(FrameError::InvalidCount);
    }

    // Validate the complete packet exactly once. Rebinding for every field
    // would repeatedly scan potentially megabytes of nested arena payloads.
    FrameViewV1 view;
    const auto validation = view.bind(frame, expected_window_generation);
    if (!validation) {
        if (error_field_id) *error_field_id = validation.field_id;
        set_error(handle, "Frame v1 descriptor validation failed");
        return static_cast<int>(validation.error);
    }

    // Field 48's bolt cap and camera-relative float range are native pre-clear
    // constraints. Validate the borrowed nested arena while the Frame is bound;
    // the draw path repeats the identity check before consuming the same bytes.
    const std::uint8_t* lightning_arena = nullptr;
    std::uint32_t lightning_arena_bytes = 0u;
    std::array<double, 3> frame_camera{};
    FrameV1LightningView lightning_view{};
    const bool lightning_field_read =
        view.read_composite(FrameFieldId::Lightning, kFrameV1LightningValueType,
                            &lightning_arena, &lightning_arena_bytes) &&
        view.read_scalar_typed(FrameFieldId::Camera, 12u, &frame_camera);
    const auto lightning_decode = lightning_field_read
        ? read_frame_v1_lightning(lightning_arena, lightning_arena_bytes, &lightning_view)
        : FrameV1LightningError::InvalidArena;
    const auto lightning_camera = lightning_decode == FrameV1LightningError::None
        ? validate_frame_v1_lightning_camera(lightning_view, frame_camera.data())
        : lightning_decode;
    if (lightning_camera != FrameV1LightningError::None) {
        if (error_field_id) *error_field_id = 48u;
        if (lightning_camera == FrameV1LightningError::CameraRange ||
            lightning_camera == FrameV1LightningError::NonFinite ||
            lightning_camera == FrameV1LightningError::InvalidUv) {
            set_error(handle, "Frame v1 lightning field 48 contains non-finite, invalid-UV, or out-of-range camera data");
            return static_cast<int>(FrameError::NonFinite);
        }
        set_error(handle, "Frame v1 lightning field 48 has an invalid nested arena or exceeds the 32-bolt limit");
        return static_cast<int>(FrameError::InvalidCount);
    }

    // Reuse the exact FrameView binding above: scanning the potentially large
    // borrowed arena a second time for material preflight would waste frame time.
    FrameEntityDecodeContextV1 entity_context{};
    const auto lights = prepare_frame_entity_decode_context_v1(view, &entity_context);
    if (lights != FrameEntityDecodeError::Ok) {
        if (error_field_id) *error_field_id = 44u;
        set_error(handle, "Frame v1 entity preflight rejected dynamic-light field 44");
        return static_cast<int>(lights);
    }
    const int atlas_width = handle->hud_renderer.shared_entity_atlas_width();
    const int atlas_height = handle->hud_renderer.shared_entity_atlas_height();
    const bool atlas_ready = handle->hud_renderer.shared_entity_atlas_texture() != 0 &&
        atlas_width > 0 && atlas_height > 0;
    const bool energy_supported = atlas_ready &&
        handle->renderer.supports_energy_swirl(atlas_width, atlas_height);
    const auto entity_result = validate_frame_entity_dispatch_v1(
        view, &entity_context,
        atlas_width > 0 ? static_cast<std::uint32_t>(atlas_width) : 0u,
        atlas_height > 0 ? static_cast<std::uint32_t>(atlas_height) : 0u,
        atlas_ready, energy_supported);
    if (entity_result != FrameEntityDecodeError::Ok) {
        if (error_field_id) *error_field_id = entity_context.failed_field_id;
        set_error(handle, "Frame v1 entity/material preflight rejected unsupported material or atlas metadata");
        return static_cast<int>(entity_result);
    }

    std::array<FrameFieldBytesV1, kFieldCount> fields{};
    std::uint32_t failed_field = 0u;
    if (!view.read_all_fields(fields.data(), kFieldCount, &failed_field)) {
        if (error_field_id) *error_field_id = failed_field;
        return static_cast<int>(FrameError::InvalidStride);
    }
    for (std::uint32_t index = 0; index < kFieldCount; ++index) {
        const auto& field = fields[index];
        auto& destination = output[index];
        destination.field_id = field.field_id;
        destination.value_type = field.value_type;
        destination.element_count = field.element_count;
        destination.element_stride = field.element_stride;
        destination.element_type = field.element_type;
        destination.payload_bytes = field.payload_bytes;
        destination.data = field.data;
    }
    if (!handle->frame_entity_context_cache.store(
            frame, view.frame_id(), view.window_generation(), output, kFieldCount, entity_context)) {
        for (std::uint32_t index = 0; index < kFieldCount; ++index)
            output[index] = PavoGles2FrameFieldViewV1{};
        if (error_field_id) *error_field_id = 44u;
        set_error(handle, "Frame v1 entity preflight could not bind its decoded dynamic-light cache to the descriptor");
        return static_cast<int>(FrameError::InvalidStride);
    }
    handle->error.clear();
    return static_cast<int>(FrameError::Ok);
}

extern "C" int pavo_gles2_draw_frame_entity_pass_v1(
    PavoGles2Handle* handle,
    const PavoGles2FrameFieldViewV1* fields,
    std::uint32_t field_count,
    const pavo::gles2::abi_v1::PavoGles2FrameV1* descriptor,
    std::uint64_t frame_id,
    std::uint32_t window_generation,
    std::uint32_t pass_id,
    const float mvp[16], const float camera_position[3],
    const float fog_color[4], const float fog_range[4],
    float glint_alpha, float glint_ticks, int nether_lighting,
    const float end_portal_sprites[8], float shader_game_time,
    const float crumbling_sprite_size[2]) {
    using namespace pavo::gles2::abi_v1;
    if (!handle) {
        set_error(handle, "Frame v1 entity pass requires an initialized renderer and the borrowed 71-field table");
        return 0;
    }
    if (!handle->initialized || !fields || field_count != kFieldCount || !descriptor ||
        !mvp || !camera_position || !fog_color || !fog_range ||
        !end_portal_sprites || !crumbling_sprite_size) {
        handle->frame_entity_context_cache.invalidate();
        set_error(handle, "Frame v1 entity pass requires an initialized renderer and the borrowed 71-field table");
        return 0;
    }

    const auto* cached_context = handle->frame_entity_context_cache.get(
        descriptor, frame_id, window_generation, fields, field_count);
    if (!cached_context) {
        handle->frame_entity_context_cache.invalidate();
        set_error(handle, "Frame v1 entity pass does not match the successful descriptor/frame/generation preflight");
        return 0;
    }

    pavo::EntityPassPolicy pass_policy{};
    if (!pavo::entity_pass_policy(pass_id, &pass_policy)) {
        set_error(handle, "Unknown vanilla Frame v1 entity material pass");
        return 0;
    }
    const std::uint32_t entity_field_id = pass_policy.field_id;
    const std::uint16_t* overlay_filter = pass_policy.overlays;
    const std::size_t overlay_filter_count = pass_policy.overlay_count;
    const bool use_dynamic_lights = pass_policy.use_dynamic_lights;
    const bool additive = pass_policy.additive;
    const bool see_through = pass_policy.see_through;
    const bool polygon_offset = pass_policy.polygon_offset;
    const bool water_mask = pass_policy.water_mask;
    const bool entity_shadow = pass_policy.entity_shadow;
    const bool translucent_item = pass_policy.translucent_item;
    const bool celestial = pass_policy.celestial;
    const bool crumbling = pass_policy.crumbling;
    const bool translucent_crumbling = pass_policy.translucent_crumbling;

    const auto& entity_field = fields[entity_field_id - 1u];
    if (entity_field.field_id != entity_field_id || entity_field.element_stride != 44u ||
        entity_field.element_count % 4u != 0u ||
        entity_field.payload_bytes != static_cast<std::uint64_t>(entity_field.element_count) * 44u ||
        (entity_field.payload_bytes != 0u && !entity_field.data)) {
        set_error(handle, "Frame v1 entity pass received a malformed borrowed vertex field");
        return 0;
    }
    if (entity_field.element_count == 0u) {
        handle->error.clear();
        return 1;
    }

    FrameEntityDecodeContextV1 no_dynamic_lights{};
    const auto& context = use_dynamic_lights ? *cached_context : no_dynamic_lights;

    const auto atlas_width = handle->hud_renderer.shared_entity_atlas_width();
    const auto atlas_height = handle->hud_renderer.shared_entity_atlas_height();
    const auto atlas_texture = handle->hud_renderer.shared_entity_atlas_texture();
    const auto item_glint = handle->hud_renderer.glint_texture();
    const auto armor_glint = handle->hud_renderer.glint_armor_texture();
    if (crumbling && (!std::isfinite(crumbling_sprite_size[0]) ||
                      !std::isfinite(crumbling_sprite_size[1]) ||
                      crumbling_sprite_size[0] <= 0.0f || crumbling_sprite_size[1] <= 0.0f)) {
        set_error(handle, "Frame v1 crumbling pass requires a valid destroy-stage sprite size");
        return 0;
    }

    constexpr std::size_t kDecodedVerticesPerQuad = 6u;
    constexpr std::size_t kDecodedQuadBytes = sizeof(FrameEntityVertexV1Native) * kDecodedVerticesPerQuad;
    std::size_t staged_vertices = 0u;
    const float no_fog_color[4] = {};
    const float no_fog_range[4] = {};
    const float* draw_fog_color = celestial ? no_fog_color : fog_color;
    const float* draw_fog_range = celestial ? no_fog_range : fog_range;
    const auto flush = [&]() {
        if (staged_vertices == 0u) return true;
        const bool drawn = handle->renderer.draw_entity_batch(
            handle->frame_entity_scratch.data(), staged_vertices,
            mvp, camera_position, draw_fog_color, draw_fog_range,
            atlas_texture, atlas_width, atlas_height, item_glint, armor_glint,
            glint_alpha, glint_ticks, additive, see_through, polygon_offset,
            water_mask, entity_shadow, translucent_item, nether_lighting != 0,
            celestial, crumbling, translucent_crumbling, crumbling_sprite_size,
            end_portal_sprites, shader_game_time);
        staged_vertices = 0u;
        return drawn;
    };

    const std::size_t quad_count = entity_field.element_count / 4u;
    for (std::size_t quad = 0u; quad < quad_count; ++quad) {
        const std::uint32_t overlay = read_u32_le(
            entity_field.data + quad * 176u, 20u) & 0xffffu;
        if (overlay_filter_count != 0u) {
            // The same immutable borrowed table already passed the complete
            // pre-clear FrameView material gate. Read only the flat overlay to
            // skip unrelated quads before doing the six-vertex conversion.
            bool selected = false;
            for (std::size_t index = 0u; index < overlay_filter_count; ++index)
                selected = selected || overlay_filter[index] == overlay;
            if (!selected) continue;
        }
        std::array<FrameEntityVertexV1Native, kDecodedVerticesPerQuad> decoded{};
        bool included = false;
        const auto& quad_context = pavo::entity_quad_uses_dynamic_lights(pass_policy, overlay)
            ? context : no_dynamic_lights;
        const auto result = decode_frame_entity_quad_v1(
            entity_field.data, entity_field.payload_bytes, quad, quad_context,
            overlay_filter, overlay_filter_count, &decoded, &included);
        if (result != FrameEntityDecodeError::Ok) {
            set_error(handle, "Frame v1 native entity quad decoder disagreed with the preflight result");
            return 0;
        }
        if (!included) continue;
        if (staged_vertices + kDecodedVerticesPerQuad > handle->frame_entity_scratch.size()) {
            if (!flush()) {
                set_error(handle, handle->renderer.last_error());
                return 0;
            }
        }
        std::memcpy(handle->frame_entity_scratch.data() + staged_vertices,
                    decoded.data(), kDecodedQuadBytes);
        staged_vertices += kDecodedVerticesPerQuad;
    }
    if (!flush()) {
        set_error(handle, handle->renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_draw_frame_lightning_v1(
    PavoGles2Handle* handle,
    const PavoGles2FrameFieldViewV1* fields,
    std::uint32_t field_count,
    const pavo::gles2::abi_v1::PavoGles2FrameV1* descriptor,
    std::uint64_t frame_id,
    std::uint32_t window_generation,
    const double frame_camera[3],
    const float mvp[16], const float camera_position[3],
    const float fog_color[4], const float fog_range[4],
    float glint_alpha, float glint_ticks, int nether_lighting) {
    using namespace pavo::gles2::abi_v1;
    if (!handle) return 0;
    if (!handle->initialized || !fields || field_count != kFieldCount || !descriptor ||
        !frame_camera || !mvp || !camera_position || !fog_color || !fog_range) {
        handle->frame_entity_context_cache.invalidate();
        set_error(handle, "Frame v1 lightning requires an initialized renderer, borrowed 71-field table and finite frame uniforms");
        return 0;
    }
    if (!handle->frame_entity_context_cache.get(
            descriptor, frame_id, window_generation, fields, field_count)) {
        handle->frame_entity_context_cache.invalidate();
        set_error(handle, "Frame v1 lightning does not match the successful descriptor/frame/generation preflight");
        return 0;
    }
    const auto fail_frame_lightning = [handle](const char* message) {
        handle->frame_entity_context_cache.invalidate();
        set_error(handle, message);
        return 0;
    };

    const auto& field = fields[kFrameV1LightningFieldId - 1u];
    if (field.field_id != kFrameV1LightningFieldId ||
        field.value_type != kFrameV1LightningValueType ||
        field.element_type != kFrameV1LightningValueType ||
        field.element_stride != kFrameV1LightningElementStride || field.element_count != 1u ||
        field.payload_bytes < 16u || field.payload_bytes > kMaxFieldBytes || !field.data) {
        return fail_frame_lightning("Frame v1 lightning received a malformed borrowed field-48 descriptor");
    }
    FrameV1LightningView lightning{};
    const auto decoded = read_frame_v1_lightning(field.data, field.payload_bytes, &lightning);
    if (decoded != FrameV1LightningError::None) {
        return fail_frame_lightning("Frame v1 lightning field 48 failed native nested-span, UV or 32-bolt validation");
    }
    const auto camera_check = validate_frame_v1_lightning_camera(lightning, frame_camera);
    if (camera_check != FrameV1LightningError::None) {
        return fail_frame_lightning("Frame v1 lightning camera-relative coordinates exceed the finite GLES2 range");
    }
    if (lightning.bolt_count == 0u) {
        handle->error.clear();
        return 1;
    }

    const auto atlas_width = handle->hud_renderer.shared_entity_atlas_width();
    const auto atlas_height = handle->hud_renderer.shared_entity_atlas_height();
    const auto atlas_texture = handle->hud_renderer.shared_entity_atlas_texture();
    const auto item_glint = handle->hud_renderer.glint_texture();
    const auto armor_glint = handle->hud_renderer.glint_armor_texture();
    if (!atlas_texture || atlas_width <= 0 || atlas_height <= 0 || !item_glint || !armor_glint) {
        return fail_frame_lightning("Frame v1 lightning requires the initialized shared entity atlas and glint textures");
    }

    // Twelve bolts fit in the existing 16,380-vertex reusable scratch. Batch
    // them without allocating a second stream; 13 bolts would exceed capacity.
    constexpr std::size_t kLightningBatchCapacity =
        PavoGles2Handle::kFrameEntityScratchVertices;
    static_assert(kLightningBatchCapacity / kFrameV1LightningVerticesPerBolt == 12u);
    static_assert(kLightningBatchCapacity % 6u == 0u);
    std::size_t staged_vertices = 0u;
    const auto flush = [&]() {
        if (staged_vertices == 0u) return true;
        const bool drawn = handle->renderer.draw_entity_batch(
            handle->frame_entity_scratch.data(), staged_vertices,
            mvp, camera_position, fog_color, fog_range,
            atlas_texture, atlas_width, atlas_height, item_glint, armor_glint,
            glint_alpha, glint_ticks,
            true, false, false, false, false, false, nether_lighting != 0,
            false, false, false, nullptr, nullptr, 0.0f);
        staged_vertices = 0u;
        return drawn;
    };
    for (std::uint32_t bolt = 0u; bolt < lightning.bolt_count; ++bolt) {
        if (staged_vertices + kFrameV1LightningVerticesPerBolt > kLightningBatchCapacity) {
            if (!flush()) return fail_frame_lightning(handle->renderer.last_error());
        }
        std::size_t vertex_count = 0u;
        const auto generated = build_frame_v1_lightning_bolt(
            lightning, bolt, frame_camera,
            handle->frame_entity_scratch.data() + staged_vertices,
            kLightningBatchCapacity - staged_vertices, &vertex_count);
        if (generated != FrameV1LightningError::None ||
            vertex_count != kFrameV1LightningVerticesPerBolt) {
            return fail_frame_lightning("Frame v1 lightning native seeded geometry generation failed");
        }
        staged_vertices += vertex_count;
    }
    if (!flush()) return fail_frame_lightning(handle->renderer.last_error());
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_submit_frame_prefix_v1(
    PavoGles2Handle* handle,
    const PavoGles2FrameFieldViewV1* fields,
    std::uint32_t field_count,
    const pavo::gles2::abi_v1::PavoGles2FrameV1* descriptor,
    std::uint64_t frame_id,
    std::uint32_t window_generation,
    int draw_celestial,
    const float stars_clip_from_sky[16], float stars_brightness, int draw_stars,
    const float sky_inverse_view[16], float sky_aspect, float sky_tan_half_fov,
    const float sky_fog_color[4], const float sky_color[3], const float sky_sunrise[4],
    const float sky_sunrise_fan[128], float sky_fog_end, float cloud_fog_end, int draw_dark_disc,
    const double frame_camera[3],
    const float mvp[16], const float hand_mvp[16], const float crosshair_mvp[16],
    const float camera_position[3], const float fog_color[4], const float fog_range[4],
    float glint_alpha, float glint_ticks, int nether_lighting,
    const float end_portal_sprites[8], float shader_game_time,
    const float crumbling_sprite_size[2],
    const float cloud_offset[3], const float cloud_colors[16], const float cloud_white_uv[2], int draw_clouds,
    const float* outline_primary, std::size_t outline_primary_count,
    const float* outline_secondary, std::size_t outline_secondary_count,
    int draw_outline, int outline_high_contrast,
    const float outline_fog_color[4], const float outline_fog_range[4],
    float framebuffer_width, float framebuffer_height,
    const float border_color[4], const float border_model_offset[3], float border_texture_offset,
    const std::uint32_t* border_sides, std::size_t border_side_count, int draw_border,
    PavoGles2FrameBarrierCallbackV1 callback, void* user_data,
    std::uint32_t* failed_stage) {
    using namespace pavo::gles2::abi_v1;
    if (failed_stage) *failed_stage = static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::None);
    if (!handle || !handle->initialized || !fields || field_count != kFieldCount || !descriptor ||
        !frame_camera || !mvp || !hand_mvp || !crosshair_mvp || !camera_position || !fog_color || !fog_range || !end_portal_sprites ||
        !stars_clip_from_sky || (draw_stars != 0 && draw_stars != 1) ||
        !std::isfinite(stars_brightness) || stars_brightness < 0.0f || stars_brightness > 1.0f ||
        !sky_inverse_view || !sky_fog_color || !sky_color || !sky_sunrise || !sky_sunrise_fan ||
        (draw_dark_disc != 0 && draw_dark_disc != 1) ||
        (draw_clouds != 0 && draw_clouds != 1) ||
        (draw_clouds && (!cloud_offset || !cloud_colors || !cloud_white_uv)) ||
        (draw_outline != 0 && draw_outline != 1) ||
        (outline_high_contrast != 0 && outline_high_contrast != 1) ||
        outline_primary_count > 16384u || outline_secondary_count > 16384u ||
        (draw_outline && outline_primary_count &&
            (!outline_primary || !outline_fog_color || !outline_fog_range ||
                !std::isfinite(framebuffer_width) || !std::isfinite(framebuffer_height) ||
                framebuffer_width <= 0.0f || framebuffer_height <= 0.0f)) ||
        (draw_outline && outline_high_contrast && outline_secondary_count && !outline_secondary) ||
        (draw_border != 0 && draw_border != 1) ||
        (draw_border && (!border_color || !border_model_offset ||
            (border_side_count != 0u && !border_sides) || border_side_count > 4u)) ||
        !crumbling_sprite_size || !callback) {
        if (handle) handle->frame_entity_context_cache.invalidate();
        set_error(handle, "Frame v1 prefix requires an initialized renderer, validated field table, uniforms and synchronous barrier callback");
        if (failed_stage) *failed_stage = static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::CacheIdentity);
        return 0;
    }
    if (!hand_mvp_is_valid_v1(hand_mvp)) {
        handle->frame_entity_context_cache.invalidate();
        set_error(handle, "Frame v1 hand projection matrix contains a non-finite value");
        if (failed_stage) *failed_stage = static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::Hand);
        return 0;
    }

    const bool completed = execute_frame_submit_prefix_v1(
        [&]() {
            return handle->frame_entity_context_cache.get(
                descriptor, frame_id, window_generation, fields, field_count) != nullptr;
        },
        [&](std::uint32_t pass_id) {
            if (pass_id == PAVO_FRAME_ENTITY_PASS_CELESTIAL && draw_celestial == 0) return true;
            if (pass_id == 12u) {
                return pavo_gles2_draw_frame_lightning_v1(
                    handle, fields, field_count, descriptor, frame_id, window_generation,
                    frame_camera, mvp, camera_position, fog_color, fog_range,
                    glint_alpha, glint_ticks, nether_lighting) == 1;
            }
            if (pass_id == 13u) {
                const auto& hand_field = fields[53u];
                if (hand_field.field_id != 54u || hand_field.element_stride != 44u ||
                    hand_field.element_count % 4u != 0u ||
                    hand_field.payload_bytes != static_cast<std::uint64_t>(hand_field.element_count) * 44u ||
                    (hand_field.payload_bytes != 0u && !hand_field.data)) {
                    set_error(handle, "Frame v1 native Hand pass received malformed field 54 metadata");
                    return false;
                }
                // Match WGPU's render3dHud pass: an empty hand has no pass and
                // therefore does not clear depth. A populated hand clears the
                // full surface before its GEQUAL/depth-write entity draw. The
                // cached context carries field-44 dynamic lights, and this draw
                // receives the same frame fog uniforms as the world entities.
                return execute_hand_pass_v1(
                    hand_field.element_count,
                    [&]() {
                        if (handle->renderer.clear_depth_for_hand()) return true;
                        set_error(handle, handle->renderer.last_error());
                        return false;
                    },
                    [&](std::uint32_t hand_quad_count) {
                        if (hand_quad_count != hand_field.element_count / 4u) return false;
                        return pavo_gles2_draw_frame_entity_pass_v1(
                            handle, fields, field_count, descriptor, frame_id, window_generation,
                            PAVO_FRAME_ENTITY_PASS_HAND, hand_mvp, camera_position, fog_color, fog_range,
                            glint_alpha, glint_ticks, nether_lighting, end_portal_sprites,
                            shader_game_time, crumbling_sprite_size) == 1;
                    });
            }
            return pavo_gles2_draw_frame_entity_pass_v1(
                handle, fields, field_count, descriptor, frame_id, window_generation,
                pass_id, mvp, camera_position, fog_color, fog_range,
                glint_alpha, glint_ticks, nether_lighting, end_portal_sprites,
                shader_game_time, crumbling_sprite_size) == 1;
        },
        [&](std::uint32_t event_id) {
            if (event_id == PAVO_FRAME_BARRIER_NIGHT_STARS) {
                if (!draw_stars) return true;
                if (!handle->stars_renderer.draw(stars_clip_from_sky, stars_brightness)) {
                    set_error(handle, handle->stars_renderer.last_error());
                    return false;
                }
                return true;
            }
            if (event_id == PAVO_FRAME_BARRIER_DARK_DISC) {
                if (!draw_dark_disc) return true;
                const auto* fan = reinterpret_cast<const float (*)[4]>(sky_sunrise_fan);
                if (!handle->sky_background.draw(sky_inverse_view, sky_aspect, sky_tan_half_fov,
                        sky_fog_color, sky_color, sky_sunrise, fan,
                        sky_fog_end, cloud_fog_end, true)) {
                    set_error(handle, handle->sky_background.last_error());
                    return false;
                }
                return true;
            }
            if (event_id == PAVO_FRAME_BARRIER_DEFERRED_OUTLINE) {
                if (!draw_outline || outline_primary_count == 0u) return true;
                if (outline_high_contrast && outline_secondary_count != 0u) {
                    if (pavo_gles2_draw_lines(
                            handle, outline_secondary, outline_secondary_count, mvp,
                            outline_fog_color, outline_fog_range,
                            framebuffer_width, framebuffer_height, 1.0f - 1.0f / 4096.0f,
                            1, 1, 0, 1) != 1) {
                        return false;
                    }
                }
                if (pavo_gles2_draw_lines(
                        handle, outline_primary, outline_primary_count, mvp,
                        outline_fog_color, outline_fog_range,
                        framebuffer_width, framebuffer_height, 1.0f - 1.0f / 4096.0f,
                        1, 1, 1, 1) != 1) {
                    return false;
                }
                return true;
            }
            if (event_id == PAVO_FRAME_BARRIER_CLOUDS) {
                if (!draw_clouds) return true;
                if (pavo_gles2_draw_clouds(
                        handle, mvp, cloud_offset, cloud_colors, cloud_white_uv, cloud_fog_end) != 1) {
                    return false;
                }
                return true;
            }
            if (event_id == PAVO_FRAME_BARRIER_WEATHER) {
                if (!handle->weather_renderer.draw(
                        handle->hud_renderer.shared_entity_atlas_texture(),
                        handle->hud_renderer.shared_entity_atlas_width(),
                        handle->hud_renderer.shared_entity_atlas_height(),
                        handle->renderer.lightmap_texture(), mvp, fog_color, fog_range)) {
                    set_error(handle, handle->weather_renderer.last_error());
                    return false;
                }
                return true;
            }
            if (event_id == PAVO_FRAME_BARRIER_WORLD_BORDER) {
                if (!draw_border) return true;
                pavo::Gles2BorderTransforms transforms{};
                std::memcpy(transforms.color, border_color, sizeof(transforms.color));
                std::memcpy(transforms.model_offset, border_model_offset, sizeof(transforms.model_offset));
                transforms.texture_offset = border_texture_offset;
                if (pavo_gles2_draw_border(handle, mvp, &transforms, border_sides, border_side_count) != 1) {
                    return false;
                }
                return true;
            }
            if (event_id == PAVO_FRAME_BARRIER_POST_HAND_OUTLINE) {
                // Field 40 was decoded and uploaded into the outline renderer's
                // bounded native VBO before begin_frame(). The pass is ordered
                // after the native Hand draw and before screen effects; it must
                // not round-trip through Rust or allocate in this stage.
                if (!handle->entity_outline_renderer.draw(mvp)) {
                    set_error(handle, handle->entity_outline_renderer.last_error());
                    return false;
                }
                return true;
            }
            if (event_id == PAVO_FRAME_BARRIER_SCREEN_EFFECTS) {
                // Field 56 is consumed directly from the validated borrowed Frame
                // view. The FrameArena bytes are copied into native-owned scratch;
                // Rust never materializes a second screen-quad Vec.
                const auto& source = fields[55u];
                const FrameFieldBytesV1 screen_field{
                    source.field_id, source.value_type, source.element_count,
                    source.element_stride, source.element_type,
                    source.payload_bytes, source.data,
                };
                std::uint32_t screen_quad_count = 0u;
                const auto decoded = decode_frame_v1_screen_quads(
                    screen_field, handle->frame_screen_scratch.data(),
                    static_cast<std::uint32_t>(handle->frame_screen_scratch.size()),
                    &screen_quad_count);
                if (!decoded) {
                    set_error(handle, "Frame v1 native screen field 56 failed bounded decode");
                    return false;
                }
                if (!handle->hud_renderer.draw_screen_quads(
                        handle->frame_screen_scratch.data(), screen_quad_count,
                        static_cast<int>(descriptor->drawable_width),
                        static_cast<int>(descriptor->drawable_height))) {
                    set_error(handle, handle->hud_renderer.last_error());
                    return false;
                }
                return true;
            }
            if (event_id == PAVO_FRAME_BARRIER_CROSSHAIR) {
                const auto& source = fields[33u];
                if (source.field_id != 34u || source.element_stride != 32u ||
                    source.payload_bytes != static_cast<std::uint64_t>(source.element_count) * 32u ||
                    (source.element_count != 0u && !source.data) ||
                    source.element_count > 16'384u) {
                    set_error(handle, "Frame v1 native crosshair field 34 metadata is invalid");
                    return false;
                }
                if (source.element_count == 0u) return true;
                const float no_fog_color[4] = {};
                const float no_fog_range[4] = {};
                if (!handle->line_renderer.draw(
                        reinterpret_cast<const float*>(source.data), source.element_count,
                        crosshair_mvp, no_fog_color, no_fog_range,
                        static_cast<float>(descriptor->drawable_width),
                        static_cast<float>(descriptor->drawable_height),
                        1.0f, false, false, false, false)) {
                    set_error(handle, handle->line_renderer.last_error());
                    return false;
                }
                return true;
            }
            // All remaining callbacks are borrowed only for this call. No
            // callback pointer, user data or Frame pointer is stored on the handle.
            return callback(user_data, event_id) == 0;
        },
        failed_stage);

    if (!completed) {
        const auto stage = failed_stage ? *failed_stage : 0u;
        // A prefix failure leaves the back buffer partially written. Invalidate
        // the frame token as well as the decoded context so no later pass can
        // accidentally continue this frame using the same cached identity.
        handle->frame_entity_context_cache.invalidate();
        if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::CacheIdentity)) {
            set_error(handle, "Frame v1 prefix cache identity mismatch; no entity pass was submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::NightStarsBarrier)) {
            set_error(handle, "Frame v1 native NIGHT_STARS/DARK_DISC pass failed; later stages were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::DarkDiscBarrier)) {
            set_error(handle, "Frame v1 native DARK_DISC pass failed; later stages were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::OpaqueTerrainBarrier)) {
            set_error(handle, "Frame v1 prefix OPAQUE_TERRAIN Rust barrier failed; later entity passes were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::Lightning)) {
            set_error(handle, "Frame v1 prefix native Lightning field 48 failed; later stages were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::EnergySwirl)) {
            set_error(handle, "Frame v1 prefix native EnergySwirl pass failed; later stages were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::Additive)) {
            set_error(handle, "Frame v1 prefix native Additive pass failed; later stages were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::PostAdditiveTerrainBarrier)) {
            set_error(handle, "Frame v1 prefix post-Additive Rust outline/debug/translucent-terrain barrier failed; TranslucentParticle and later stages were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::TranslucentParticle)) {
            set_error(handle, "Frame v1 prefix native TranslucentParticle pass failed; later stages were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::DeferredOutlineBarrier)) {
            set_error(handle, "Frame v1 native deferred-outline pass failed; later stages were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::CrumblingTranslucent)) {
            set_error(handle, "Frame v1 prefix native CrumblingTranslucent pass failed; later stages were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::CloudsBarrier)) {
            set_error(handle, "Frame v1 native clouds pass failed; later stages were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::WeatherBarrier)) {
            set_error(handle, "Frame v1 native weather pass failed; later stages were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::BorderBarrier)) {
            set_error(handle, "Frame v1 native world-border pass failed; later stages were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::SeeThrough)) {
            set_error(handle, "Frame v1 prefix native SeeThrough pass failed; later stages were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::Hand)) {
            set_error(handle, "Frame v1 prefix native Hand depth clear or field-54 draw failed; later stages were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::PostHandOutlineBarrier)) {
            set_error(handle, "Frame v1 native post-Hand glowing-outline pass failed; screen effects and later stages were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::ScreenEffectsBarrier)) {
            set_error(handle, "Frame v1 native field-56 screen pass failed; crosshair, HUD and present were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::CrosshairBarrier)) {
            set_error(handle, "Frame v1 native debug-crosshair pass failed; HUD and present were not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::HudBarrier)) {
            set_error(handle, "Frame v1 HUD Rust barrier failed; present was not submitted");
        } else if (stage == static_cast<std::uint32_t>(FrameSubmitPrefixStageV1::PresentBarrier)) {
            set_error(handle, "Frame v1 EGL present Rust barrier failed; the back buffer was not committed");
        } else {
            set_error(handle, "Frame v1 prefix entity pass failed; later stages were not submitted");
        }
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_prepare_frame_crumbling_atlas_v1(
    PavoGles2Handle* handle,
    const PavoGles2FrameFieldViewV1* fields,
    std::uint32_t field_count,
    const pavo::gles2::abi_v1::PavoGles2FrameV1* descriptor,
    std::uint64_t frame_id,
    std::uint32_t window_generation) {
    using namespace pavo::gles2::abi_v1;
    if (!handle) {
        set_error(handle, "Frame v1 crumbling preparation requires an initialized renderer and the borrowed 71-field table");
        return 0;
    }
    if (!handle->initialized || !fields || field_count != kFieldCount || !descriptor) {
        handle->frame_entity_context_cache.invalidate();
        set_error(handle, "Frame v1 crumbling preparation requires an initialized renderer and the borrowed 71-field table");
        return 0;
    }
    if (!handle->frame_entity_context_cache.get(
            descriptor, frame_id, window_generation, fields, field_count)) {
        set_error(handle, "Frame v1 crumbling preparation does not match the successful descriptor/frame/generation preflight");
        return 0;
    }
    const auto& entity_field = fields[38u];
    const auto& sprite_field = fields[61u];
    if (entity_field.field_id != 39u || entity_field.element_stride != 44u ||
        entity_field.element_count % 4u != 0u ||
        entity_field.payload_bytes != static_cast<std::uint64_t>(entity_field.element_count) * 44u ||
        (entity_field.payload_bytes != 0u && !entity_field.data) ||
        sprite_field.field_id != 62u || sprite_field.element_count != 1u ||
        sprite_field.element_stride != 16u || sprite_field.payload_bytes != 16u || !sprite_field.data) {
        set_error(handle, "Frame v1 crumbling preparation received malformed entity or sprite fields");
        return 0;
    }
    if (entity_field.element_count == 0u) {
        handle->error.clear();
        return 1;
    }

    const float sprite_rect[4] = {
        frame_entity_read_f32_le(sprite_field.data, 0u),
        frame_entity_read_f32_le(sprite_field.data, 4u),
        frame_entity_read_f32_le(sprite_field.data, 8u),
        frame_entity_read_f32_le(sprite_field.data, 12u),
    };
    if (!frame_entity_normalized_rect(sprite_field.data, 0u) ||
        sprite_rect[2] <= 0.0f || sprite_rect[3] <= 0.0f) {
        set_error(handle, "Frame v1 crumbling sprite rectangle is empty or outside normalized atlas bounds");
        return 0;
    }
    const int atlas_width = handle->hud_renderer.shared_entity_atlas_width();
    const int atlas_height = handle->hud_renderer.shared_entity_atlas_height();
    const GLuint atlas_texture = handle->hud_renderer.shared_entity_atlas_texture();
    if (!atlas_texture || atlas_width <= 0 || atlas_height <= 0) {
        set_error(handle, "Frame v1 crumbling pass requires the live shared entity atlas");
        return 0;
    }
    const int sprite_width = static_cast<int>(std::floor(sprite_rect[2] * atlas_width + 0.5f));
    const int sprite_height = static_cast<int>(std::floor(sprite_rect[3] * atlas_height + 0.5f));
    if (sprite_width <= 0 || sprite_height <= 0 || sprite_width > 64 || sprite_height > 64) {
        set_error(handle, "Frame v1 destroy-stage sprite exceeds the GLES2 64x64 mediump limit");
        return 0;
    }

    static constexpr std::uint16_t kCrumblingOverlays[] = {11u, 12u};
    FrameEntityDecodeContextV1 no_dynamic_lights{};
    std::array<PavoGles2EntityVertex, 60> unique_stage_vertices{};
    std::array<std::array<float, 2>, 10> unique_origins{};
    std::size_t unique_stage_count = 0u;
    const std::size_t quad_count = entity_field.element_count / 4u;
    for (std::size_t quad = 0u; quad < quad_count; ++quad) {
        const std::uint32_t overlay = read_u32_le(entity_field.data + quad * 176u, 20u) & 0xffffu;
        if (overlay != 11u && overlay != 12u) continue;
        std::array<FrameEntityVertexV1Native, 6> decoded{};
        bool included = false;
        const auto result = decode_frame_entity_quad_v1(
            entity_field.data, entity_field.payload_bytes, quad, no_dynamic_lights,
            kCrumblingOverlays, std::size(kCrumblingOverlays), &decoded, &included);
        if (result != FrameEntityDecodeError::Ok) {
            set_error(handle, "Frame v1 crumbling decoder disagreed with the pre-clear entity preflight");
            return 0;
        }
        if (!included) continue;
        const std::array<float, 2> origin{{decoded[0].glint_uv[0], decoded[0].glint_uv[1]}};
        bool known = false;
        for (std::size_t index = 0u; index < unique_stage_count; ++index) {
            if (std::fabs(unique_origins[index][0] - origin[0]) <= 0.000001f &&
                std::fabs(unique_origins[index][1] - origin[1]) <= 0.000001f) {
                known = true;
                break;
            }
        }
        if (known) continue;
        if (unique_stage_count >= unique_origins.size()) {
            set_error(handle, "Frame v1 contains more than the ten vanilla destroy-stage sprites");
            return 0;
        }
        unique_origins[unique_stage_count] = origin;
        std::memcpy(unique_stage_vertices.data() + unique_stage_count * 6u,
                    decoded.data(), sizeof(decoded));
        ++unique_stage_count;
    }
    if (unique_stage_count == 0u) {
        handle->error.clear();
        return 1;
    }
    if (!handle->renderer.prepare_crumbling_atlas(
            atlas_texture, atlas_width, atlas_height, sprite_width, sprite_height,
            unique_stage_vertices.data(), unique_stage_count * 6u)) {
        set_error(handle, handle->renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" PavoGles2Handle* pavo_gles2_create() {
    try {
        return new PavoGles2Handle();
    } catch (...) {
        return nullptr;
    }
}

extern "C" void pavo_gles2_destroy(PavoGles2Handle* handle) {
    if (!handle) return;
    handle->frame_entity_context_cache.invalidate();
    // release() is safe before initialization and after partial initialization:
    // it frees every GL name allocated before a later setup step failed.
    handle->entity_outline_renderer.release();
    handle->renderer.release();
    handle->hud_renderer.release();
    handle->line_renderer.release();
    handle->weather_renderer.release();
    handle->border_renderer.release();
    handle->cloud_renderer.release();
    handle->stars_renderer.release();
    handle->sky_background.release();
    delete handle;
}

extern "C" void pavo_gles2_abandon(PavoGles2Handle* handle) {
    if (!handle) return;
    handle->frame_entity_context_cache.invalidate();
    handle->renderer.abandon_context();
    handle->entity_outline_renderer.abandon_context();
    handle->hud_renderer.abandon_context();
    handle->line_renderer.abandon_context();
    handle->weather_renderer.abandon_context();
    handle->border_renderer.abandon_context();
    handle->cloud_renderer.abandon_context();
    handle->stars_renderer.abandon_context();
    handle->sky_background.abandon_context();
    // The packed atlas is derived from Rust's retained source pixels. EGL
    // context loss invalidates its GL residency, so release this CPU copy too;
    // the transactional candidate backend will repack from CachedAssets.
    handle->atlas = pavo::Gles2TerrainAtlas{};
    handle->initialized = false;
    // Keep the opaque handle alive. Rust still owns it and will call
    // pavo_gles2_destroy() from Backend::drop(), which can now free the
    // allocation without issuing GL deletes against the lost context.
}

extern "C" int pavo_gles2_atlas_preflight(
    PavoGles2Handle* handle, std::size_t sprite_pixel_bytes,
    std::size_t sprite_layer_count, int sprite_size, std::size_t* packed_bytes) {
    if (!valid_handle(handle) || !packed_bytes) {
        set_error(handle, "Invalid GLES2 atlas preflight arguments");
        return 0;
    }
    if (handle->initialized || !handle->atlas.pixels.empty()) {
        set_error(handle, "GLES2 atlas replacement is unsupported; refusing overlapping atlas generations");
        return 0;
    }
    GLint max_texture_size = 0;
    glGetIntegerv(GL_MAX_TEXTURE_SIZE, &max_texture_size);
    if (max_texture_size <= 0) {
        set_error(handle, "Could not query GL_MAX_TEXTURE_SIZE for atlas preflight");
        return 0;
    }
    pavo::Gles2TerrainAtlasLayout layout{};
    if (!pavo::calculate_gles2_terrain_atlas_layout(
            sprite_pixel_bytes, sprite_layer_count, sprite_size,
            max_texture_size, &layout, &handle->error)) return 0;
    *packed_bytes = layout.packed_bytes;
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_initialize(
    PavoGles2Handle* handle,
    const std::uint8_t* sprite_layers_rgba,
    std::size_t sprite_pixel_bytes,
    std::size_t sprite_layer_count,
    int sprite_size,
    const std::uint8_t* lightmap_rgba,
    int lightmap_width,
    int lightmap_height,
    float uv_steps) {
    if (!valid_handle(handle) || !sprite_layers_rgba || !lightmap_rgba ||
        lightmap_width != 16 || lightmap_height != 16 ||
        !std::isfinite(uv_steps) || uv_steps <= 0.0f) {
        set_error(handle, "GLES2 initialization requires valid pixels and an exact 16x16 lightmap");
        return 0;
    }
    if (handle->initialized) {
        set_error(handle, "GLES2 bridge is already initialized; release and recreate after context loss");
        return 0;
    }
    std::size_t packed_bytes = 0;
    if (!pavo_gles2_atlas_preflight(
            handle, sprite_pixel_bytes, sprite_layer_count, sprite_size, &packed_bytes)) return 0;
    GLint max_texture_size = 0;
    glGetIntegerv(GL_MAX_TEXTURE_SIZE, &max_texture_size);
    if (max_texture_size <= 0) {
        set_error(handle, "Could not query GL_MAX_TEXTURE_SIZE from the current GLES2 context");
        return 0;
    }
    if (!pavo::build_gles2_terrain_atlas(
            sprite_layers_rgba, sprite_pixel_bytes, sprite_layer_count, sprite_size,
            max_texture_size, &handle->atlas, &handle->error)) {
        return 0;
    }
    if (handle->atlas.pixels.size() != packed_bytes) {
        set_error(handle, "GLES2 atlas layout changed after preflight; refusing texture upload");
        handle->atlas = {};
        return 0;
    }
    if (!handle->renderer.initialize(
            handle->atlas.pixels.data(), handle->atlas.width, handle->atlas.height,
            lightmap_rgba, lightmap_width, lightmap_height, sprite_size)) {
        set_error(handle, handle->renderer.last_error());
        handle->renderer.release();
        handle->atlas = {};
        return 0;
    }
    if (!handle->entity_outline_renderer.initialize()) {
        set_error(handle, handle->entity_outline_renderer.last_error());
        handle->entity_outline_renderer.release();
        handle->renderer.release();
        handle->atlas = {};
        return 0;
    }
    handle->uv_steps = uv_steps;
    handle->initialized = true;
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_initialize_border(
    PavoGles2Handle* handle, const std::uint8_t* forcefield_mips,
    std::size_t mip_bytes, std::uint32_t width, std::uint32_t height,
    std::uint32_t levels) {
    if (!handle || !handle->initialized || !forcefield_mips) {
        set_error(handle, "Border initialization requires an initialized world and forcefield mip chain");
        return 0;
    }
    if (!handle->border_renderer.initialize(forcefield_mips, mip_bytes, width, height, levels)) {
        set_error(handle, handle->border_renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_prepare_border(
    PavoGles2Handle* handle, const float* vertices, int rebuilt) {
    if (!handle || !handle->initialized || !vertices) {
        set_error(handle, "Border preparation requires an initialized world and 16 vertices");
        return 0;
    }
    if (!handle->border_renderer.prepare(vertices, rebuilt != 0)) {
        set_error(handle, handle->border_renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_draw_border(
    PavoGles2Handle* handle, const float* mvp,
    const pavo::Gles2BorderTransforms* transforms,
    const std::uint32_t* sides, std::size_t side_count) {
    if (!handle || !handle->initialized || !mvp || !transforms || (side_count && !sides)) {
        set_error(handle, "Border draw received invalid frame transforms or side data");
        return 0;
    }
    if (!handle->border_renderer.draw(mvp, *transforms, sides, side_count)) {
        set_error(handle, handle->border_renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_upload_section(
    PavoGles2Handle* handle,
    const std::int32_t key[3],
    const PavoHorizonTerrainVertex* solid,
    std::size_t solid_count,
    const PavoHorizonTerrainVertex* translucent,
    std::size_t translucent_count,
    const std::uint32_t* solid_first_count_pairs,
    std::size_t solid_range_count) {
    if (!valid_handle(handle) || !handle->initialized || !key ||
        (solid_count && !solid) || (translucent_count && !translucent) ||
        (solid_range_count && !solid_first_count_pairs)) {
        set_error(handle, "Invalid or uninitialized GLES2 section upload");
        return 0;
    }
    const bool ok = pavo::upload_horizon_section_with_ranges(
        &handle->renderer, key, solid, solid_count, translucent, translucent_count,
        solid_first_count_pairs, solid_range_count, handle->atlas, handle->uv_steps,
        &handle->error);
    return ok ? 1 : 0;
}


extern "C" int pavo_gles2_upload_lod(
    PavoGles2Handle* handle,
    const std::int32_t key[3],
    const PavoHorizonTerrainVertex* solid,
    std::size_t solid_count,
    const PavoHorizonTerrainVertex* translucent,
    std::size_t translucent_count) {
    if (!valid_handle(handle) || !handle->initialized || !key ||
        key[2] < 0 || key[2] > 22 ||
        (solid_count && !solid) || (translucent_count && !translucent)) {
        set_error(handle, "Invalid or uninitialized GLES2 LOD upload");
        return 0;
    }
    const bool ok = pavo::upload_horizon_lod(
        &handle->renderer, key, solid, solid_count, translucent, translucent_count,
        handle->atlas, &handle->error);
    return ok ? 1 : 0;
}

extern "C" void pavo_gles2_remove_lod(PavoGles2Handle* handle, const std::int32_t key[3]) {
    if (!handle || !handle->initialized || !key) return;
    handle->renderer.remove_lod(key);
}

extern "C" void pavo_gles2_clear_lods(PavoGles2Handle* handle) {
    if (!handle || !handle->initialized) return;
    handle->renderer.clear_lods();
}

extern "C" void pavo_gles2_remove_column(PavoGles2Handle* handle, std::int32_t x, std::int32_t z) {
    if (!handle || !handle->initialized) return;
    handle->renderer.remove_column(x, z);
}

extern "C" void pavo_gles2_clear_sections(PavoGles2Handle* handle) {
    if (!handle || !handle->initialized) return;
    handle->renderer.clear_sections();
}

extern "C" int pavo_gles2_initialize_lines(PavoGles2Handle* handle) {
    if (!handle || !handle->initialized) {
        set_error(handle, "GLES2 lines require an initialized backend");
        return 0;
    }
    if (!handle->line_renderer.initialize()) {
        set_error(handle, handle->line_renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_reserve_lines(PavoGles2Handle* handle, std::size_t line_count) {
    if (!handle || !handle->initialized || !handle->line_renderer.reserve(line_count)) {
        set_error(handle, handle ? handle->line_renderer.last_error() : "Invalid GLES2 line handle");
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_draw_lines(
    PavoGles2Handle* handle, const float* line_records, std::size_t line_count,
    const float mvp[16], const float fog_color[4], const float fog_range[4],
    float framebuffer_width, float framebuffer_height, float layer_scale,
    int outline, int depth_test, int depth_write, int fog_enabled) {
    if (!handle || !handle->initialized || (line_count && !line_records) ||
        !mvp || !fog_color || !fog_range) {
        set_error(handle, "Invalid or uninitialized GLES2 line batch");
        return 0;
    }
    if (!handle->line_renderer.draw(line_records, line_count, mvp, fog_color, fog_range,
            framebuffer_width, framebuffer_height, layer_scale, outline != 0,
            depth_test != 0, depth_write != 0, fog_enabled != 0)) {
        set_error(handle, handle->line_renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_draw_sections(
    PavoGles2Handle* handle,
    const float mvp[16],
    const double camera_position[3],
    const float fog_color[4],
    const float fog_range[4],
    float max_section_distance, std::uint64_t chunk_fade_ms,
    std::int32_t world_min_y,
    const std::int32_t (*visible_keys)[3], std::size_t visible_key_count,
    int apply_visibility,
    int draw_solid, int draw_translucent) {
    if (!handle || !handle->initialized || !mvp || !camera_position ||
        !fog_color || !fog_range || !std::isfinite(max_section_distance) ||
        (visible_key_count && !visible_keys) || (apply_visibility != 0 && apply_visibility != 1)) {
        set_error(handle, "Invalid or uninitialized GLES2 terrain draw");
        return 0;
    }
    handle->renderer.draw_sections(mvp, camera_position, fog_color, fog_range,
                                   max_section_distance, chunk_fade_ms,
                                   world_min_y,
                                   visible_keys, visible_key_count, apply_visibility != 0,
                                   draw_solid != 0, draw_translucent != 0);
    const char* error = handle->renderer.last_error();
    if (error && error[0]) {
        set_error(handle, error);
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_set_colored_lights(
    PavoGles2Handle* handle, const float* records, std::size_t count) {
    if (!handle || !handle->initialized || (count != 0 && !records)) {
        set_error(handle, "Invalid or uninitialized GLES2 colored-light frame");
        return 0;
    }
    if (!handle->renderer.set_colored_lights(records, count)) {
        set_error(handle, handle->renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_set_dynamic_lights(
    PavoGles2Handle* handle, const float* records, std::size_t count) {
    if (!handle || !handle->initialized || (count != 0 && !records)) {
        set_error(handle, "Invalid or uninitialized GLES2 dynamic-light frame");
        return 0;
    }
    if (!handle->renderer.set_dynamic_lights(records, count)) {
        set_error(handle, handle->renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_set_emissive_layers(
    PavoGles2Handle* handle, const std::uint32_t* records, std::size_t count) {
    if (!handle || !handle->initialized || (count != 0 && !records)) {
        set_error(handle, "Invalid or uninitialized GLES2 emissive-layer frame");
        return 0;
    }
    if (!handle->renderer.set_emissive_layers(records, count, handle->atlas.layer_count)) {
        set_error(handle, handle->renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_draw_entity_batch(
    PavoGles2Handle* handle,
    const PavoGles2EntityVertex* vertices, std::size_t vertex_count,
    const float mvp[16], const float camera_position[3],
    const float fog_color[4], const float fog_range[4], float glint_alpha, float glint_ticks, int additive,
    int see_through, int polygon_offset, int water_mask, int entity_shadow, int translucent_item, int nether_lighting,
    const float end_portal_sprites[8], float shader_game_time) {
    if (!handle || !handle->initialized || (vertex_count && !vertices) ||
        !mvp || !camera_position || !fog_color || !fog_range ||
        (vertex_count && (!handle->hud_renderer.shared_entity_atlas_texture() ||
                          handle->hud_renderer.shared_entity_atlas_width() <= 0 ||
                          handle->hud_renderer.shared_entity_atlas_height() <= 0))) {
        set_error(handle, "Invalid or uninitialized GLES2 entity batch");
        return 0;
    }
    if (!handle->renderer.draw_entity_batch(
            vertices, vertex_count, mvp, camera_position, fog_color, fog_range,
            handle->hud_renderer.shared_entity_atlas_texture(),
            handle->hud_renderer.shared_entity_atlas_width(), handle->hud_renderer.shared_entity_atlas_height(),
            handle->hud_renderer.glint_texture(), handle->hud_renderer.glint_armor_texture(),
            glint_alpha, glint_ticks,
            additive != 0, see_through != 0, polygon_offset != 0, water_mask != 0,
            entity_shadow != 0, translucent_item != 0, nether_lighting != 0,
            false, false, false, nullptr, end_portal_sprites, shader_game_time)) {
        set_error(handle, handle->renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_supports_energy_swirl(
    PavoGles2Handle* handle, int atlas_width, int atlas_height) {
    if (!handle || !handle->initialized) return 0;
    return handle->renderer.supports_energy_swirl(atlas_width, atlas_height) ? 1 : 0;
}

extern "C" int pavo_gles2_prepare_entity_outline(
    PavoGles2Handle* handle, const PavoGles2EntityVertex* vertices,
    std::size_t vertex_count, int drawable_width, int drawable_height,
    const float* entity_mvp) {
    if (!handle || !handle->initialized || (vertex_count && !vertices) ||
        drawable_width <= 0 || drawable_height <= 0 || !entity_mvp ||
        (vertex_count && (!handle->hud_renderer.shared_entity_atlas_texture() ||
                          handle->hud_renderer.shared_entity_atlas_width() <= 0 ||
                          handle->hud_renderer.shared_entity_atlas_height() <= 0))) {
        set_error(handle, "Invalid or uninitialized GLES2 entity-outline preparation");
        return 0;
    }
    if (!handle->entity_outline_renderer.prepare(
            vertices, vertex_count,
            handle->hud_renderer.shared_entity_atlas_texture(),
            handle->hud_renderer.shared_entity_atlas_width(),
            handle->hud_renderer.shared_entity_atlas_height(),
            drawable_width, drawable_height, entity_mvp)) {
        set_error(handle, handle->entity_outline_renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_draw_entity_outline(PavoGles2Handle* handle, const float mvp[16]) {
    if (!handle || !handle->initialized || !mvp) {
        set_error(handle, "Invalid or uninitialized GLES2 entity-outline draw");
        return 0;
    }
    if (!handle->entity_outline_renderer.draw(mvp)) {
        set_error(handle, handle->entity_outline_renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_draw_celestial_batch(
    PavoGles2Handle* handle, const PavoGles2EntityVertex* vertices, std::size_t vertex_count,
    const float mvp[16], const float camera_position[3], int nether_lighting) {
    if (!handle || !handle->initialized || (vertex_count && !vertices) || !mvp || !camera_position ||
        (vertex_count && (!handle->hud_renderer.shared_entity_atlas_texture() ||
                          handle->hud_renderer.shared_entity_atlas_width() <= 0 ||
                          handle->hud_renderer.shared_entity_atlas_height() <= 0))) {
        set_error(handle, "Invalid or uninitialized GLES2 celestial batch");
        return 0;
    }
    const float no_fog_color[4] = {0.0f, 0.0f, 0.0f, 0.0f};
    const float no_fog_range[4] = {0.0f, 0.0f, 0.0f, 0.0f};
    if (!handle->renderer.draw_entity_batch(
            vertices, vertex_count, mvp, camera_position, no_fog_color, no_fog_range,
            handle->hud_renderer.shared_entity_atlas_texture(),
            handle->hud_renderer.shared_entity_atlas_width(), handle->hud_renderer.shared_entity_atlas_height(),
            handle->hud_renderer.glint_texture(), handle->hud_renderer.glint_armor_texture(),
            0.0f, 0.0f, false, false, false, false, false, false,
            nether_lighting != 0, true)) {
        set_error(handle, handle->renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_draw_crumbling_batch(
    PavoGles2Handle* handle, const PavoGles2EntityVertex* vertices, std::size_t vertex_count,
    const float mvp[16], const float camera_position[3], const float fog_color[4],
    const float fog_range[4], const float sprite_size[2], int translucent) {
    if (!handle || !handle->initialized || (vertex_count && !vertices) || !mvp ||
        !camera_position || !fog_color || !fog_range || !sprite_size ||
        (vertex_count && (!handle->hud_renderer.shared_entity_atlas_texture() ||
                          handle->hud_renderer.shared_entity_atlas_width() <= 0 ||
                          handle->hud_renderer.shared_entity_atlas_height() <= 0))) {
        set_error(handle, "Invalid or uninitialized GLES2 crumbling batch");
        return 0;
    }
    if (!handle->renderer.draw_entity_batch(
            vertices, vertex_count, mvp, camera_position, fog_color, fog_range,
            handle->hud_renderer.shared_entity_atlas_texture(),
            handle->hud_renderer.shared_entity_atlas_width(), handle->hud_renderer.shared_entity_atlas_height(),
            handle->hud_renderer.glint_texture(), handle->hud_renderer.glint_armor_texture(),
            0.0f, 0.0f, false, false, false, false, false, false, false, false,
            true, translucent != 0, sprite_size)) {
        set_error(handle, handle->renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_prepare_crumbling_atlas(
    PavoGles2Handle* handle, const PavoGles2EntityVertex* vertices, std::size_t vertex_count,
    const float sprite_size[2]) {
    if (!handle || !handle->initialized || !vertices || vertex_count == 0 || !sprite_size ||
        !handle->hud_renderer.shared_entity_atlas_texture() ||
        handle->hud_renderer.shared_entity_atlas_width() <= 0 ||
        handle->hud_renderer.shared_entity_atlas_height() <= 0 ||
        !std::isfinite(sprite_size[0]) || !std::isfinite(sprite_size[1]) ||
        sprite_size[0] <= 0.0f || sprite_size[1] <= 0.0f ||
        sprite_size[0] > 1.0f || sprite_size[1] > 1.0f) {
        set_error(handle, "Invalid shared atlas or destroy-stage sprite size");
        return 0;
    }
    const int width = static_cast<int>(std::floor(
        sprite_size[0] * handle->hud_renderer.shared_entity_atlas_width() + 0.5f));
    const int height = static_cast<int>(std::floor(
        sprite_size[1] * handle->hud_renderer.shared_entity_atlas_height() + 0.5f));
    if (width <= 0 || height <= 0 || width > 64 || height > 64) {
        set_error(handle, "Destroy-stage textures larger than 64x64 are unsupported on GLES2 mediump devices");
        return 0;
    }
    if (!handle->renderer.prepare_crumbling_atlas(
            handle->hud_renderer.shared_entity_atlas_texture(),
            handle->hud_renderer.shared_entity_atlas_width(),
            handle->hud_renderer.shared_entity_atlas_height(), width, height, vertices, vertex_count)) {
        set_error(handle, handle->renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_update_lightmap(
    PavoGles2Handle* handle, const std::uint8_t* rgba, std::size_t byte_count) {
    if (!handle || !handle->initialized || !rgba) {
        set_error(handle, "Invalid or uninitialized GLES2 lightmap update");
        return 0;
    }
    if (!handle->renderer.update_lightmap(rgba, byte_count)) {
        set_error(handle, handle->renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_update_atlas_layer(
    PavoGles2Handle* handle,
    std::uint32_t layer,
    const std::uint8_t* rgba,
    std::size_t byte_count) {
    if (!handle || !handle->initialized || !rgba) {
        set_error(handle, "Invalid or uninitialized GLES2 atlas update");
        return 0;
    }
    if (!handle->renderer.update_atlas_layer(layer, rgba, byte_count)) {
        set_error(handle, handle->renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_prepare_weather(
    PavoGles2Handle* handle, const PavoGles2WeatherVertex* vertices, std::size_t vertex_count) {
    if (!handle || !handle->initialized || (vertex_count && !vertices) ||
        (vertex_count && (!handle->hud_renderer.shared_entity_atlas_texture() || !handle->renderer.lightmap_texture()))) {
        set_error(handle, "Weather preparation requires initialized GLES2 world, shared entity atlas and lightmap resources");
        return 0;
    }
    if (!handle->weather_renderer.prepare(vertices, vertex_count)) {
        set_error(handle, handle->weather_renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_draw_weather(
    PavoGles2Handle* handle, const float mvp[16],
    const float fog_color[4], const float fog_range[4]) {
    if (!handle || !handle->initialized || !handle->hud_renderer.shared_entity_atlas_texture() ||
        !handle->renderer.lightmap_texture()) {
        set_error(handle, "Weather draw requires the live shared entity atlas and terrain lightmap");
        return 0;
    }
    if (!handle->weather_renderer.draw(
            handle->hud_renderer.shared_entity_atlas_texture(), handle->hud_renderer.shared_entity_atlas_width(),
            handle->hud_renderer.shared_entity_atlas_height(), handle->renderer.lightmap_texture(),
            mvp, fog_color, fog_range)) {
        set_error(handle, handle->weather_renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_prepare_clouds(
    PavoGles2Handle* handle, const PavoGles2CloudVertex* vertices, std::size_t vertex_count) {
    if (!handle || !handle->initialized || (vertex_count && !vertices)) {
        set_error(handle, "Cloud preparation requires an initialized GLES2 world and valid vertices");
        return 0;
    }
    if (!handle->cloud_renderer.prepare(vertices, vertex_count)) {
        set_error(handle, handle->cloud_renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_draw_clouds(
    PavoGles2Handle* handle, const float mvp[16], const float offset[3],
    const float colors[16], const float white_uv[2], float cloud_fog_end) {
    if (!handle || !handle->initialized || !handle->hud_renderer.shared_entity_atlas_texture()) {
        set_error(handle, "Cloud draw requires the live shared HudAtlas");
        return 0;
    }
    if (!handle->cloud_renderer.draw(handle->hud_renderer.shared_entity_atlas_texture(),
                                     mvp, offset, colors, white_uv, cloud_fog_end)) {
        set_error(handle, handle->cloud_renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_hud_initialize(
    PavoGles2Handle* handle,
    const std::uint8_t* atlas_rgba, int atlas_width, int atlas_height,
    const std::uint8_t* glint_rgba, int glint_width, int glint_height,
    const std::uint8_t* glint_armor_rgba, int glint_armor_width, int glint_armor_height) {
    if (!handle || !atlas_rgba || !glint_rgba) {
        set_error(handle, "Invalid GLES2 HUD initialization arguments");
        return 0;
    }
    if (!handle->hud_renderer.initialize(atlas_rgba, atlas_width, atlas_height,
                                         glint_rgba, glint_width, glint_height,
                                         glint_armor_rgba, glint_armor_width, glint_armor_height)) {
        set_error(handle, handle->hud_renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_upload_hud_patches(
    PavoGles2Handle* handle, const PavoGles2HudPatch* patches, std::size_t patch_count) {
    if (!handle || (patch_count && !patches)) {
        set_error(handle, "Invalid GLES2 HUD atlas patch arguments");
        return 0;
    }
    if (!handle->hud_renderer.upload_patches(patches, patch_count)) {
        set_error(handle, handle->hud_renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_draw_hud(
    PavoGles2Handle* handle,
    float gui_width, float gui_height, float scale, float glint_alpha,
    const float end_portal[12],
    const PavoGles2HudVertex* vertices, std::size_t vertex_count,
    const PavoGles2HudRun* runs, std::size_t run_count,
    const PavoGles2HudPatch* patches, std::size_t patch_count,
    int framebuffer_width, int framebuffer_height) {
    if (!handle || !end_portal || (vertex_count && !vertices) ||
        (run_count && !runs) || (patch_count && !patches)) {
        set_error(handle, "Invalid GLES2 HUD frame arguments");
        return 0;
    }
    pavo::Gles2HudFrame frame{};
    frame.gui_width = gui_width;
    frame.gui_height = gui_height;
    frame.scale = scale;
    frame.glint_alpha = glint_alpha;
    std::copy(end_portal, end_portal + 12, frame.end_portal);
    frame.vertices = vertices;
    frame.vertex_count = vertex_count;
    frame.runs = runs;
    frame.run_count = run_count;
    frame.patches = patches;
    frame.patch_count = patch_count;
    if (!handle->hud_renderer.draw(frame, framebuffer_width, framebuffer_height)) {
        set_error(handle, handle->hud_renderer.last_error());
        return 0;
    }
    handle->error.clear();
    return 1;
}

extern "C" int pavo_gles2_supports_screen_quads(
    PavoGles2Handle* handle, int atlas_width, int atlas_height) {
    if (!handle) return 0;
    if (!handle->hud_renderer.supports_screen_quads(atlas_width, atlas_height)) {
        set_error(handle, "Screen effects require the initialized HudAtlas and fragment highp, or atlas dimensions no larger than 512px");
        return 0;
    }
    handle->error.clear();
    return 1;
}


extern "C" void pavo_gles2_hud_release(PavoGles2Handle* handle) {
    if (!handle) return;
    handle->frame_entity_context_cache.invalidate();
    handle->hud_renderer.release();
}

extern "C" const char* pavo_gles2_last_error(const PavoGles2Handle* handle) {
    if (!handle) return "GLES2 bridge handle is null";
    if (!handle->error.empty()) return handle->error.c_str();
    const char* outline_error = handle->entity_outline_renderer.last_error();
    if (outline_error && outline_error[0] != '\0') return outline_error;
    return handle->renderer.last_error();
}
