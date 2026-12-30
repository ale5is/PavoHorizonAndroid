"""Regression tests for required Frame gate readiness."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from android5_frame_gate_contract import required_frame_gate_blockers


class RequiredFrameGateTests(unittest.TestCase):
    def test_title_panorama_rejection_is_a_readiness_blocker(self):
        source = 'let unsupported = if frame.title { Some("title panorama frames") } else { None };'
        blockers = required_frame_gate_blockers(source, "")
        self.assertEqual(len(blockers), 1)
        self.assertIn("Frame.title", blockers[0])

    def test_removing_title_gate_without_a_native_pass_is_not_enough(self):
        source = "let unsupported = None;"
        self.assertTrue(required_frame_gate_blockers(source, ""))

    def test_wired_native_title_pass_without_rejection_is_accepted(self):
        runtime = """let unsupported = None;
let title_view_proj = if frame.title {
    self.ensure_title_panorama_current()?;
    Some(title_panorama_view_proj(drawable_size[0], drawable_size[1], frame.yaw, frame.pitch)?)
} else { None };
self.begin_frame(generation, clear)?;
title_panorama_view_proj: title_view_proj.as_ref(),
"""
        callback = """            4 => {
                if let Some(view_proj) = context.title_panorama_view_proj {
                    context.renderer.draw_title_panorama(view_proj)?;
                }
                Runtime::draw_sections_parts();
            }
            5 => {
"""
        self.assertEqual(required_frame_gate_blockers(runtime, callback), [])

    def test_fail_closed_next_event_arm_can_use_expression_body(self):
        runtime = """let title_view_proj = if frame.title {
    self.ensure_title_panorama_current()?;
    Some(title_panorama_view_proj(drawable_size[0], drawable_size[1], frame.yaw, frame.pitch)?)
} else { None };
self.begin_frame(generation, clear)?;
title_panorama_view_proj: title_view_proj.as_ref(),
"""
        callback = """            4 => {
                if let Some(view_proj) = context.title_panorama_view_proj {
                    context.renderer.draw_title_panorama(view_proj)?;
                }
                Runtime::draw_sections_parts();
            }
            5 => Err(\"deferred outline must be native\".to_owned()),
"""
        self.assertEqual(required_frame_gate_blockers(runtime, callback), [])

    def test_title_pass_does_not_override_a_remaining_fail_closed_gate(self):
        runtime = 'let unsupported = if frame.title { Some("title panorama frames") } else { None };'
        self.assertTrue(required_frame_gate_blockers(runtime, ""))

    def test_title_matrix_without_native_callback_draw_is_blocked(self):
        runtime = """let title_view_proj = if frame.title {
    self.ensure_title_panorama_current()?;
    Some(title_panorama_view_proj(drawable_size[0], drawable_size[1], frame.yaw, frame.pitch)?)
} else { None };
self.begin_frame(generation, clear)?;
title_panorama_view_proj: title_view_proj.as_ref(),
"""
        callback = "            4 => { Runtime::draw_sections_parts(); }\n            5 => {"
        self.assertTrue(required_frame_gate_blockers(runtime, callback))

    def test_title_blocker_reports_the_missing_generated_source_stages(self):
        blockers = required_frame_gate_blockers("", "")
        self.assertEqual(len(blockers), 1)
        self.assertIn("preflight=-1", blockers[0])
        self.assertIn("draw=-1", blockers[0])

    def test_title_callback_must_precede_terrain(self):
        runtime = """let title_view_proj = if frame.title {
    self.ensure_title_panorama_current()?;
    Some(title_panorama_view_proj(drawable_size[0], drawable_size[1], frame.yaw, frame.pitch)?)
} else { None };
self.begin_frame(generation, clear)?;
title_panorama_view_proj: title_view_proj.as_ref(),
"""
        callback = """            4 => {
                Runtime::draw_sections_parts();
                if let Some(view_proj) = context.title_panorama_view_proj {
                    context.renderer.draw_title_panorama(view_proj)?;
                }
            }
            5 => {
"""
        self.assertTrue(required_frame_gate_blockers(runtime, callback))


if __name__ == "__main__":
    unittest.main()
