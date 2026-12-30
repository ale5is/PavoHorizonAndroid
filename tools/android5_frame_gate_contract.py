"""Readiness checks for Frame inputs that must work before Loading can hand off to Game."""


def required_frame_gate_blockers(
    native_frame_runtime: str,
    native_frame_callback: str,
) -> list[str]:
    """Return blockers for the required title panorama pass.

    Shader-pack-only features may remain explicitly disabled on Android 5, but
    Frame.title is emitted during normal startup/menu navigation and therefore
    cannot remain in the fail-closed list when the GLES2 runtime is handed to Game.
    """
    title_rejected = 'Some("title panorama frames")' in native_frame_runtime
    preflight = native_frame_runtime.find("let title_view_proj = if frame.title {")
    recover = native_frame_runtime.find("self.ensure_title_panorama_current()?", preflight)
    projection = native_frame_runtime.find(
        "title_panorama_view_proj(drawable_size[0], drawable_size[1], frame.yaw, frame.pitch)",
        preflight,
    )
    clear = native_frame_runtime.find("self.begin_frame(", preflight)
    context_binding = native_frame_runtime.find(
        "title_panorama_view_proj: title_view_proj.as_ref()",
        preflight,
    )

    event_start = native_frame_callback.find("            4 => {")
    # The following match arm is deliberately fail-closed and may be written
    # as `5 => Err(...)`, not only as a braced block. Delimit at the arm token.
    event_end = native_frame_callback.find("            5 =>", event_start)
    event = native_frame_callback[event_start:event_end] if event_start >= 0 and event_end > event_start else ""
    draw = event.find("context.renderer.draw_title_panorama(view_proj)?;")
    terrain = event.find("Runtime::draw_sections_parts(")

    title_pass_wired = (
        preflight >= 0
        and recover > preflight
        and projection > recover
        and clear > projection
        and context_binding > clear
        and draw >= 0
        and terrain > draw
    )
    if title_rejected or not title_pass_wired:
        positions = (
            f"preflight={preflight}, recover={recover}, projection={projection}, "
            f"clear={clear}, context_binding={context_binding}, "
            f"event4={event_start}, event5={event_end}, draw={draw}, terrain={terrain}"
        )
        return [
            "GLES2 must render Frame.title through a native title-panorama pass before Loading can transfer the EGL Runtime to Game "
            f"(title_rejected={title_rejected}; {positions})"
        ]
    return []
