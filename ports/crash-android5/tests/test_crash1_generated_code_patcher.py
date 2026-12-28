from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "crash1-sdl2-android" / "app"
JAVA_HELPER = (
    APP / "src" / "main" / "java" / "org" / "libsdl" / "app"
    / "Crash1GeneratedCodePatcher.java"
)
JAVA_DRAW_HELPER = (
    APP / "src" / "main" / "java" / "org" / "libsdl" / "app"
    / "Crash1DrawOtagContinuationPatcher.java"
)
JAVA_TASK_QUEUE_HELPER = (
    APP / "src" / "main" / "java" / "org" / "libsdl" / "app"
    / "Crash1TaskQueueProbePatcher.java"
)

JAVA_TEST = (
    APP / "src" / "test" / "java" / "org" / "libsdl" / "app"
    / "Crash1GeneratedCodePatcherTest.java"
)
BOOTSTRAP = (
    APP / "src" / "main" / "java" / "org" / "libsdl" / "app"
    / "BootstrapActivity.java"
)


class Crash1GeneratedCodePatcherTests(unittest.TestCase):
    def test_java_patcher_contract(self):
        javac = shutil.which("javac")
        java = shutil.which("java")
        if not javac or not java:
            self.skipTest("JDK javac/java are not available on PATH")

        with tempfile.TemporaryDirectory(prefix="crash1-patcher-test-") as build_dir:
            compiled = subprocess.run(
                [javac, "-encoding", "UTF-8", "-d", build_dir,
                 str(JAVA_HELPER), str(JAVA_DRAW_HELPER),
                 str(JAVA_TASK_QUEUE_HELPER), str(JAVA_TEST)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                compiled.returncode, 0,
                "javac failed:\n" + compiled.stdout + compiled.stderr,
            )
            executed = subprocess.run(
                [java, "-cp", build_dir, "org.libsdl.app.Crash1GeneratedCodePatcherTest"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                executed.returncode, 0,
                "Java patcher tests failed:\n" + executed.stdout + executed.stderr,
            )
            self.assertIn("Crash1GeneratedCodePatcherTest: PASS", executed.stdout)

    def test_bootstrap_registers_shared_epilogue_entry(self):
        source = BOOTSTRAP.read_text(encoding="utf-8")
        self.assertIn('"--add-func", "8001280C", "--add-func", "80012810"', source)
        self.assertIn('hasRecompiledFunction(analyzerToml, "8001280C")', source)
        self.assertIn('hasRecompiledFunction(analyzerToml, "80012810")', source)
        self.assertIn("epilogue-80012810", source)
        self.assertIn("pavoperf-v1", source)

    def test_bootstrap_versions_drawotag_continuation_patch(self):
        source = BOOTSTRAP.read_text(encoding="utf-8")
        self.assertIn("drawotag-80040800", source)
        self.assertIn("drawotag-continuation-80040800-v2", source)

    def test_bootstrap_versions_output_only_task_overlap_guard(self):
        source = BOOTSTRAP.read_text(encoding="utf-8")
        self.assertIn("task-input-overlap-v2", source)

    def test_bootstrap_versions_task_queue_probes(self):
        source = BOOTSTRAP.read_text(encoding="utf-8")
        self.assertIn("task-queue-probe-v1", source)
        self.assertIn("task-queue-dispatch-probe-v1", source)

    def test_bootstrap_patches_before_hashing_and_versions_the_generated_source(self):
        source = BOOTSTRAP.read_text(encoding="utf-8")
        recompile = source.index("int recompExit = runTool(recomp,")
        patch = source.index("Crash1GeneratedCodePatcher.apply(generatedCpp)")
        hash_after_patch = source.index("sha256File(generatedCpp)", patch)
        self.assertLess(recompile, patch)
        self.assertLess(patch, hash_after_patch)
        self.assertIn("GENERATED_SOURCE_PATCH_VERSION", source)
        self.assertIn("writer.write(GENERATED_SOURCE_PATCH_VERSION);", source)
        self.assertIn('+ GENERATED_SOURCE_PATCH_VERSION + "\\n"', source)


if __name__ == "__main__":
    unittest.main()
