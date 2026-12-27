#include "gles2_frame_v1_lightning.h"

#include <array>
#include <cassert>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <vector>

using namespace pavo::gles2::abi_v1;

struct TestVertex {
    float position[3]{};
    float uv[2]{};
    float atlas_origin[2]{};
    float atlas_scale[2]{};
    std::uint8_t color[4]{};
    std::uint8_t emission = 0u;
    std::uint8_t material_flags = 0u;
    std::uint8_t light[2]{};
    float opaque_layer = 0.0f;
    float entity_tier = 0.0f;
    float glint_uv[2]{};
};

namespace {
void put_u32(std::uint8_t* bytes, std::size_t offset, std::uint32_t value) {
    std::memcpy(bytes + offset, &value, sizeof(value));
}

void put_f32(std::uint8_t* bytes, std::size_t offset, float value) {
    std::memcpy(bytes + offset, &value, sizeof(value));
}

void put_f64(std::uint8_t* bytes, std::size_t offset, double value) {
    std::memcpy(bytes + offset, &value, sizeof(value));
}

std::vector<std::uint8_t> make_arena(
    std::uint32_t count, std::int64_t seed = 123456789,
    std::array<double, 3> at = {1600000000.125, 72.5, -1600000000.875},
    std::array<float, 2> uv = {0.375f, 0.625f}) {
    std::vector<std::uint8_t> arena(16u + static_cast<std::size_t>(count) * 32u);
    if (count != 0u) {
        put_u32(arena.data(), 0u, 16u);
        put_u32(arena.data(), 4u, count);
        for (std::uint32_t index = 0u; index < count; ++index) {
            auto* record = arena.data() + 16u + static_cast<std::size_t>(index) * 32u;
            put_f64(record, 0u, at[0]);
            put_f64(record, 8u, at[1]);
            put_f64(record, 16u, at[2]);
            std::memcpy(record + 24u, &seed, sizeof(seed));
        }
    }
    put_f32(arena.data(), 8u, uv[0]);
    put_f32(arena.data(), 12u, uv[1]);
    return arena;
}

void test_seeded_bolt_matches_gles2_reference_golden() {
    const auto arena = make_arena(1u);
    FrameV1LightningView view{};
    assert(read_frame_v1_lightning(arena.data(), static_cast<std::uint32_t>(arena.size()), &view)
        == FrameV1LightningError::None);
    const double camera[3] = {1600000000.125, 72.5, -1600000000.875};
    std::array<TestVertex, kFrameV1LightningVerticesPerBolt> vertices{};
    std::size_t written = 0u;
    assert(build_frame_v1_lightning_bolt(view, 0u, camera, vertices.data(), vertices.size(), &written)
        == FrameV1LightningError::None);
    assert(written == kFrameV1LightningVerticesPerBolt);
    const float expected[6][3] = {
        {-4.16f, 112.0f, -7.16f}, {-4.17f, 128.0f, -8.17f},
        {-3.83f, 128.0f, -8.17f}, {-3.83f, 128.0f, -8.17f},
        {-3.84f, 112.0f, -7.16f}, {-4.16f, 112.0f, -7.16f},
    };
    for (std::size_t vertex = 0u; vertex < 6u; ++vertex) {
        for (std::size_t axis = 0u; axis < 3u; ++axis)
            assert(std::abs(vertices[vertex].position[axis] - expected[vertex][axis]) < 0.0001f);
        assert(vertices[vertex].uv[0] == 0.375f && vertices[vertex].uv[1] == 0.625f);
        assert(vertices[vertex].color[0] == 0x72u && vertices[vertex].color[1] == 0x72u &&
               vertices[vertex].color[2] == 0x7fu && vertices[vertex].color[3] == 0x4cu);
        assert(vertices[vertex].material_flags == 2u && vertices[vertex].emission == 0u);
        assert(vertices[vertex].light[0] == 240u && vertices[vertex].light[1] == 240u);
        assert(vertices[vertex].opaque_layer == 2.0f && vertices[vertex].entity_tier == 4.0f);
        assert(vertices[vertex].atlas_origin[0] == 0.0f && vertices[vertex].atlas_origin[1] == 0.0f);
        assert(vertices[vertex].atlas_scale[0] == 0.0f && vertices[vertex].atlas_scale[1] == 0.0f);
        assert(vertices[vertex].glint_uv[0] == 0.0f && vertices[vertex].glint_uv[1] == 0.0f);
    }
}

void test_camera_subtraction_happens_in_f64_and_seed_is_deterministic() {
    const auto first_arena = make_arena(1u, -918273645,
        {1600000000.25, 80.0, -1600000000.5});
    const auto second_arena = make_arena(1u, -918273645,
        {1600000010.25, 100.0, -1600000030.5});
    FrameV1LightningView first_view{}, second_view{};
    assert(read_frame_v1_lightning(first_arena.data(), static_cast<std::uint32_t>(first_arena.size()), &first_view)
        == FrameV1LightningError::None);
    assert(read_frame_v1_lightning(second_arena.data(), static_cast<std::uint32_t>(second_arena.size()), &second_view)
        == FrameV1LightningError::None);
    const double first_camera[3] = {1600000000.0, 64.0, -1600000000.0};
    const double second_camera[3] = {1600000010.0, 84.0, -1600000030.0};
    std::array<TestVertex, kFrameV1LightningVerticesPerBolt> first{}, second{};
    std::size_t first_count = 0u, second_count = 0u;
    assert(build_frame_v1_lightning_bolt(first_view, 0u, first_camera, first.data(), first.size(), &first_count)
        == FrameV1LightningError::None);
    assert(build_frame_v1_lightning_bolt(second_view, 0u, second_camera, second.data(), second.size(), &second_count)
        == FrameV1LightningError::None);
    assert(first_count == second_count);
    for (std::size_t index = 0u; index < first_count; ++index)
        for (std::size_t axis = 0u; axis < 3u; ++axis)
            assert(first[index].position[axis] == second[index].position[axis]);
}

void test_bounded_decode_rejects_invalid_field_48_payloads() {
    FrameV1LightningView view{};
    auto empty = make_arena(0u);
    assert(read_frame_v1_lightning(empty.data(), static_cast<std::uint32_t>(empty.size()), &view)
        == FrameV1LightningError::None);
    assert(view.bolt_count == 0u && view.bolts == nullptr);

    auto oversized = make_arena(kMaxFrameV1LightningBolts + 1u);
    assert(read_frame_v1_lightning(oversized.data(), static_cast<std::uint32_t>(oversized.size()), &view)
        == FrameV1LightningError::TooManyBolts);

    auto maximum = make_arena(kMaxFrameV1LightningBolts);
    assert(read_frame_v1_lightning(maximum.data(), static_cast<std::uint32_t>(maximum.size()), &view)
        == FrameV1LightningError::None);
    assert(view.bolt_count == kMaxFrameV1LightningBolts);

    auto invalid_uv = make_arena(1u, 7, {0.0, 0.0, 0.0}, {1.01f, 0.5f});
    assert(read_frame_v1_lightning(invalid_uv.data(), static_cast<std::uint32_t>(invalid_uv.size()), &view)
        == FrameV1LightningError::InvalidUv);

    auto misaligned = make_arena(1u);
    put_u32(misaligned.data(), 0u, 17u);
    assert(read_frame_v1_lightning(misaligned.data(), static_cast<std::uint32_t>(misaligned.size()), &view)
        == FrameV1LightningError::InvalidNestedSpan);

    auto nonfinite = make_arena(1u);
    put_f64(nonfinite.data(), 16u, std::numeric_limits<double>::infinity());
    assert(read_frame_v1_lightning(nonfinite.data(), static_cast<std::uint32_t>(nonfinite.size()), &view)
        == FrameV1LightningError::NonFinite);

    assert(read_frame_v1_lightning(empty.data(), 15u, &view) == FrameV1LightningError::InvalidArena);
}

void test_camera_range_and_output_capacity_are_checked() {
    const auto arena = make_arena(1u, 9, {std::numeric_limits<double>::max(), 0.0, 0.0});
    FrameV1LightningView view{};
    assert(read_frame_v1_lightning(arena.data(), static_cast<std::uint32_t>(arena.size()), &view)
        == FrameV1LightningError::None);
    const double camera[3] = {-std::numeric_limits<double>::max(), 0.0, 0.0};
    assert(validate_frame_v1_lightning_camera(view, camera) == FrameV1LightningError::CameraRange);

    std::array<TestVertex, kFrameV1LightningVerticesPerBolt - 1u> too_small{};
    std::size_t written = 0u;
    const double origin[3] = {0.0, 0.0, 0.0};
    assert(build_frame_v1_lightning_bolt(view, 0u, origin, too_small.data(), too_small.size(), &written)
        == FrameV1LightningError::InvalidOutput);
    assert(written == 0u);
}

void test_reusable_scratch_batches_twelve_complete_bolts_without_splitting() {
    constexpr std::size_t scratch_capacity = 16380u;
    constexpr std::size_t batch_bolts = scratch_capacity / kFrameV1LightningVerticesPerBolt;
    static_assert(batch_bolts == 12u);
    static_assert(batch_bolts * kFrameV1LightningVerticesPerBolt == 16128u);
    static_assert((batch_bolts + 1u) * kFrameV1LightningVerticesPerBolt > scratch_capacity);

    const auto arena = make_arena(13u, 9918273, {12.0, 80.0, -24.0});
    FrameV1LightningView view{};
    assert(read_frame_v1_lightning(arena.data(), static_cast<std::uint32_t>(arena.size()), &view)
        == FrameV1LightningError::None);
    const double camera[3] = {0.0, 64.0, 0.0};
    std::vector<TestVertex> scratch(scratch_capacity);
    std::size_t staged = 0u;
    for (std::uint32_t bolt = 0u; bolt < batch_bolts; ++bolt) {
        std::size_t written = 0u;
        assert(build_frame_v1_lightning_bolt(view, bolt, camera,
            scratch.data() + staged, scratch.size() - staged, &written)
            == FrameV1LightningError::None);
        assert(written == kFrameV1LightningVerticesPerBolt);
        staged += written;
    }
    assert(staged == 16128u && staged % 6u == 0u);
    std::size_t overflow_written = 0u;
    assert(build_frame_v1_lightning_bolt(view, 12u, camera,
        scratch.data() + staged, scratch.size() - staged, &overflow_written)
        == FrameV1LightningError::InvalidOutput);
    assert(overflow_written == 0u);
}

void test_field_48_type_and_stride_follow_wire_schema() {
    static_assert(kFrameV1LightningFieldId == 48u);
    static_assert(kFrameV1LightningValueType == 31u);
    static_assert(kFrameV1LightningElementStride == sizeof(LightningInputV1));
    assert(kExpectedValueTypes[kFrameV1LightningFieldId] == kFrameV1LightningValueType);
    assert(kExpectedStrides[kFrameV1LightningFieldId] == kFrameV1LightningElementStride);
}
} // namespace

int main() {
    test_seeded_bolt_matches_gles2_reference_golden();
    test_camera_subtraction_happens_in_f64_and_seed_is_deterministic();
    test_bounded_decode_rejects_invalid_field_48_payloads();
    test_camera_range_and_output_capacity_are_checked();
    test_reusable_scratch_batches_twelve_complete_bolts_without_splitting();
    test_field_48_type_and_stride_follow_wire_schema();
    return 0;
}
