#!/usr/bin/env python3
"""Regression test for the GLES2 Frame v1 outline/debug-line consumer."""
import subprocess
import sys
from pathlib import Path
import unittest


class Gles2OutlineDebugTests(unittest.TestCase):
    def test_outline_debug_contract_and_runtime_routes(self):
        checker = Path(__file__).with_name("gles2-outline-debug-check.py")
        result = subprocess.run(
            [sys.executable, str(checker)],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("outline/debug, first-person hand, End sky/flash source", result.stdout)

    def test_shared_entity_blend_policy_preserves_component_factors(self):
        root = Path(__file__).resolve().parents[2]
        policy = (root / "tools/gles2-hud-prototype/app/src/main/cpp/gles2_frame_entity_pass_policy.h").read_text(encoding="utf-8")
        renderer = (root / "tools/gles2-hud-prototype/app/src/main/cpp/gles2_terrain_renderer.cpp").read_text(encoding="utf-8")

        defaults_start = policy.find("struct EntityGlState")
        defaults_end = policy.find("};", defaults_start)
        self.assertGreaterEqual(defaults_start, 0, "shared entity GL state must exist")
        defaults = policy[defaults_start:defaults_end]
        for marker in (
            "src_rgb = EntityBlendFactor::SrcAlpha",
            "dst_rgb = EntityBlendFactor::OneMinusSrcAlpha",
            "src_alpha = EntityBlendFactor::One",
            "dst_alpha = EntityBlendFactor::OneMinusSrcAlpha",
        ):
            self.assertIn(marker, defaults, "ordinary WGPU alpha-blend component factor changed")

        celestial_start = policy.find("} else if (policy.celestial) {")
        celestial_end = policy.find("} else if (policy.crumbling) {", celestial_start)
        self.assertGreaterEqual(celestial_start, 0, "celestial material policy must exist")
        celestial = policy[celestial_start:celestial_end]
        for marker in (
            "state.src_rgb = EntityBlendFactor::One;",
            "state.dst_rgb = EntityBlendFactor::One;",
            "state.src_alpha = EntityBlendFactor::Zero;",
            "state.dst_alpha = EntityBlendFactor::OneMinusSrcAlpha;",
        ):
            self.assertIn(marker, celestial, "celestial RGB/alpha blend factors changed")

        additive_start = policy.find("} else if (policy.additive) {")
        self.assertGreaterEqual(additive_start, 0, "classic additive material policy must exist")
        additive = policy[additive_start:]
        for marker in (
            "state.src_rgb = EntityBlendFactor::SrcAlpha;",
            "state.dst_rgb = EntityBlendFactor::One;",
            "state.src_alpha = EntityBlendFactor::SrcAlpha;",
            "state.dst_alpha = EntityBlendFactor::One;",
        ):
            self.assertIn(marker, additive, "classic additive RGB/alpha factors changed")

        self.assertIn("glBlendFuncSeparate(static_cast<GLenum>(entity_gl_state.src_rgb),", renderer)
        self.assertIn("static_cast<GLenum>(entity_gl_state.src_alpha)", renderer)
        self.assertIn("glBlendEquationSeparate(static_cast<GLenum>(entity_gl_state.blend_equation),", renderer)


if __name__ == "__main__":
    unittest.main()
