cmake_minimum_required(VERSION 3.22.1)
project(pavo_gles2_native LANGUAGES C CXX)

add_library(
    pavo_gles2_native SHARED
    native_hud.cpp
    gles2_hud_renderer.cpp
    gles2_weather_renderer.cpp
    gles2_border_renderer.cpp
    gles2_entity_outline_renderer.cpp
    gles2-stars-renderer.cpp
    gles2-line-renderer.cpp
    gles2_terrain_renderer.cpp
    horizon_terrain_adapter.cpp
    horizon_gles2_bridge.cpp
    horizon_egl_owner.cpp
)

find_library(android-lib android)
find_library(log-lib log)
find_library(egl-lib EGL)
find_library(glesv2-lib GLESv2)

target_link_libraries(
    pavo_gles2_native
    ${android-lib}
    ${log-lib}
    ${egl-lib}
    ${glesv2-lib}
)

target_compile_features(pavo_gles2_native PRIVATE cxx_std_17)

# The sky renderer is maintained with the Horizon patcher source and copied
# into the generated Android cdylib tree by gles2-sky-background.py. Keep the
# standalone native validation target compiling that exact same source.
set(PAVO_HORIZON_PATCH_DIR "${CMAKE_CURRENT_LIST_DIR}/../../../../../../patches/horizon-078")
target_sources(pavo_gles2_native PRIVATE "${PAVO_HORIZON_PATCH_DIR}/gles2-sky-background.cpp")
target_include_directories(pavo_gles2_native PRIVATE "${PAVO_HORIZON_PATCH_DIR}")
