#pragma once

#include "horizon_gles2_frame_v1.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>

namespace pavo::gles2::abi_v1 {

inline constexpr std::uint32_t kMaxFrameV1LightningBolts = 32u;
inline constexpr std::uint32_t kFrameV1LightningFieldId =
    static_cast<std::uint32_t>(FrameFieldId::Lightning);
inline constexpr std::uint32_t kFrameV1LightningValueType =
    kExpectedValueTypes[kFrameV1LightningFieldId];
inline constexpr std::uint32_t kFrameV1LightningElementStride =
    kExpectedStrides[kFrameV1LightningFieldId];
static_assert(kFrameV1LightningFieldId == 48u, "Frame v1 lightning field ID must match the wire schema");
static_assert(kFrameV1LightningValueType == 31u, "Frame v1 lightning value type must match the wire schema");
static_assert(kFrameV1LightningElementStride == sizeof(LightningInputV1), "Frame v1 lightning stride must match its wire record");
inline constexpr std::size_t kFrameV1LightningQuadsPerBolt = 4u * 14u * 4u;
inline constexpr std::size_t kFrameV1LightningVerticesPerBolt =
    kFrameV1LightningQuadsPerBolt * 6u;

enum class FrameV1LightningError : std::uint8_t {
    None, InvalidArena, InvalidNestedSpan, TooManyBolts, NonFinite,
    InvalidUv, CameraRange, InvalidOutput,
};

struct FrameV1LightningView {
    const std::uint8_t* bolts = nullptr;
    std::uint32_t bolt_count = 0u;
    float uv[2]{};
};

inline FrameV1LightningError read_frame_v1_lightning(
    const std::uint8_t* arena, std::uint32_t arena_bytes,
    FrameV1LightningView* output) noexcept {
    if (output) *output = FrameV1LightningView{};
    if (!output || !arena || arena_bytes < 16u) return FrameV1LightningError::InvalidArena;

    const std::uint32_t offset = read_u32_le(arena, 0u);
    const std::uint32_t count = read_u32_le(arena, 4u);
    float uv[2]{};
    std::memcpy(&uv[0], arena + 8u, sizeof(float));
    std::memcpy(&uv[1], arena + 12u, sizeof(float));
    if (!std::isfinite(uv[0]) || !std::isfinite(uv[1]) ||
        uv[0] < 0.0f || uv[0] > 1.0f || uv[1] < 0.0f || uv[1] > 1.0f)
        return FrameV1LightningError::InvalidUv;
    if (count > kMaxFrameV1LightningBolts) return FrameV1LightningError::TooManyBolts;

    const std::uint8_t* bolts = nullptr;
    std::uint32_t bolt_bytes = 0u;
    if (!nested_span(arena, arena_bytes, offset, count, 32u, &bolts, &bolt_bytes))
        return FrameV1LightningError::InvalidNestedSpan;
    for (std::uint32_t index = 0u; index < count; ++index) {
        const auto* record = bolts + static_cast<std::size_t>(index) * 32u;
        for (std::uint32_t axis = 0u; axis < 3u; ++axis) {
            double value = 0.0;
            std::memcpy(&value, record + axis * 8u, sizeof(value));
            if (!std::isfinite(value)) return FrameV1LightningError::NonFinite;
        }
    }
    output->bolts = bolts;
    output->bolt_count = count;
    output->uv[0] = uv[0];
    output->uv[1] = uv[1];
    return FrameV1LightningError::None;
}

inline std::uint64_t frame_v1_lightning_read_u64_le(
    const std::uint8_t* bytes) noexcept {
    return static_cast<std::uint64_t>(read_u32_le(bytes, 0u)) |
        (static_cast<std::uint64_t>(read_u32_le(bytes, 4u)) << 32u);
}

class FrameV1LightningLegacyRandom final {
public:
    explicit FrameV1LightningLegacyRandom(std::int64_t seed) noexcept
        : state_((static_cast<std::uint64_t>(seed) ^ kMultiplier) & kMask) {}

    std::uint32_t bits(std::uint32_t count) noexcept {
        state_ = (state_ * kMultiplier + 11u) & kMask;
        return static_cast<std::uint32_t>(state_ >> (48u - count));
    }

    std::int32_t next_int_bound(std::int32_t bound) noexcept {
        if (bound <= 0) return 0;
        if ((bound & (bound - 1)) == 0) {
            return static_cast<std::int32_t>(
                (static_cast<std::uint64_t>(bound) * bits(31u)) >> 31u);
        }
        for (;;) {
            const std::uint32_t random_bits = bits(31u);
            const std::uint32_t value = random_bits % static_cast<std::uint32_t>(bound);
            // Java's rejection test observes signed 32-bit wraparound.
            const std::uint32_t wrapped = random_bits - value +
                static_cast<std::uint32_t>(bound - 1);
            if ((wrapped & 0x80000000u) == 0u) return static_cast<std::int32_t>(value);
        }
    }

private:
    static constexpr std::uint64_t kMultiplier = 0x5deece66dULL;
    static constexpr std::uint64_t kMask = (1ULL << 48u) - 1u;
    std::uint64_t state_;
};

inline FrameV1LightningError validate_frame_v1_lightning_camera(
    const FrameV1LightningView& view, const double camera[3]) noexcept {
    if (!camera || (view.bolt_count != 0u && !view.bolts))
        return FrameV1LightningError::InvalidArena;
    for (std::size_t axis = 0u; axis < 3u; ++axis)
        if (!std::isfinite(camera[axis])) return FrameV1LightningError::NonFinite;
    for (std::uint32_t index = 0u; index < view.bolt_count; ++index) {
        const auto* record = view.bolts + static_cast<std::size_t>(index) * 32u;
        for (std::size_t axis = 0u; axis < 3u; ++axis) {
            double world = 0.0;
            std::memcpy(&world, record + axis * 8u, sizeof(world));
            const float relative = static_cast<float>(world - camera[axis]);
            if (!std::isfinite(relative)) return FrameV1LightningError::CameraRange;
        }
    }
    return FrameV1LightningError::None;
}

// Expand one bolt into the same triangle order and camera-relative f32 stream
// used by the GLES2 reference implementation. The caller reuses bounded storage
// and draws each bolt before advancing to the next borrowed record.
template <typename Vertex>
inline FrameV1LightningError build_frame_v1_lightning_bolt(
    const FrameV1LightningView& view, std::uint32_t bolt_index,
    const double camera[3], Vertex* output, std::size_t output_capacity,
    std::size_t* output_count) noexcept {
    if (output_count) *output_count = 0u;
    if (!output_count || !output || output_capacity < kFrameV1LightningVerticesPerBolt ||
        bolt_index >= view.bolt_count || !view.bolts || !camera)
        return FrameV1LightningError::InvalidOutput;
    const auto camera_check = validate_frame_v1_lightning_camera(view, camera);
    if (camera_check != FrameV1LightningError::None) return camera_check;

    const auto* record = view.bolts + static_cast<std::size_t>(bolt_index) * 32u;
    float offset[3]{};
    for (std::size_t axis = 0u; axis < 3u; ++axis) {
        double world = 0.0;
        std::memcpy(&world, record + axis * 8u, sizeof(world));
        offset[axis] = static_cast<float>(world - camera[axis]);
        if (!std::isfinite(offset[axis])) return FrameV1LightningError::CameraRange;
    }
    const std::uint64_t seed_bits = frame_v1_lightning_read_u64_le(record + 24u);
    std::int64_t seed = 0;
    std::memcpy(&seed, &seed_bits, sizeof(seed));

    float xs[8]{};
    float zs[8]{};
    float x_off = 0.0f;
    float z_off = 0.0f;
    FrameV1LightningLegacyRandom random(seed);
    for (int index = 7; index >= 0; --index) {
        xs[index] = x_off;
        zs[index] = z_off;
        x_off += static_cast<float>(random.next_int_bound(11) - 5);
        z_off += static_cast<float>(random.next_int_bound(11) - 5);
    }

    constexpr bool sides[4][4] = {
        {false, false, true, false},
        {true, false, true, true},
        {true, true, false, true},
        {false, true, false, false},
    };
    constexpr std::size_t triangle_order[6] = {0u, 1u, 2u, 2u, 3u, 0u};
    std::size_t written = 0u;
    for (int layer = 0; layer < 4; ++layer) {
        random = FrameV1LightningLegacyRandom(seed);
        for (int branch = 0; branch < 3; ++branch) {
            const bool trunk = branch == 0;
            const int start = 7 - branch;
            const int end = trunk ? 0 : start - 3 + 1;
            float sx = xs[start] - x_off;
            float sz = zs[start] - z_off;
            for (int segment = start; segment >= end; --segment) {
                const float ex = sx;
                const float ez = sz;
                const int spread = trunk ? 11 : 31;
                sx += static_cast<float>(random.next_int_bound(spread) - spread / 2);
                sz += static_cast<float>(random.next_int_bound(spread) - spread / 2);
                float top = 0.1f + static_cast<float>(layer) * 0.2f;
                float bottom = top;
                if (trunk) {
                    top *= static_cast<float>(segment) * 0.1f + 1.0f;
                    bottom *= (static_cast<float>(segment) - 1.0f) * 0.1f + 1.0f;
                }
                for (const auto& side : sides) {
                    const auto signed_radius = [](bool positive, float radius) noexcept {
                        return positive ? radius : -radius;
                    };
                    const float y0 = static_cast<float>(segment) * 16.0f;
                    const float corners[4][3] = {
                        {sx + signed_radius(side[0], bottom), y0,
                         sz + signed_radius(side[1], bottom)},
                        {ex + signed_radius(side[0], top), y0 + 16.0f,
                         ez + signed_radius(side[1], top)},
                        {ex + signed_radius(side[2], top), y0 + 16.0f,
                         ez + signed_radius(side[3], top)},
                        {sx + signed_radius(side[2], bottom), y0,
                         sz + signed_radius(side[3], bottom)},
                    };
                    for (const std::size_t corner : triangle_order) {
                        Vertex vertex{};
                        for (std::size_t axis = 0u; axis < 3u; ++axis) {
                            const float position = offset[axis] + corners[corner][axis];
                            if (!std::isfinite(position)) return FrameV1LightningError::CameraRange;
                            vertex.position[axis] = position;
                        }
                        vertex.uv[0] = view.uv[0];
                        vertex.uv[1] = view.uv[1];
                        vertex.color[0] = 0x72u;
                        vertex.color[1] = 0x72u;
                        vertex.color[2] = 0x7fu;
                        vertex.color[3] = 0x4cu;
                        vertex.emission = 0u;
                        vertex.material_flags = 2u;
                        vertex.light[0] = 240u;
                        vertex.light[1] = 240u;
                        vertex.opaque_layer = 2.0f;
                        vertex.entity_tier = 4.0f;
                        output[written++] = vertex;
                    }
                }
            }
        }
    }
    if (written != kFrameV1LightningVerticesPerBolt) return FrameV1LightningError::InvalidOutput;
    *output_count = written;
    return FrameV1LightningError::None;
}

} // namespace pavo::gles2::abi_v1
