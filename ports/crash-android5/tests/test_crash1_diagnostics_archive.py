from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
JAVA_DIR = ROOT / "crash1-sdl2-android" / "app" / "src" / "main" / "java" / "org" / "libsdl" / "app"
BOOTSTRAP = JAVA_DIR / "BootstrapActivity.java"
OVERLAY = JAVA_DIR / "Crash1Diagnostics.java"


def method_body(source: str, signature: str) -> str:
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[opening:index + 1]
    raise AssertionError(f"unterminated method: {signature}")


class Crash1DiagnosticsArchiveTests(unittest.TestCase):
    def test_bootstrap_checkpoints_text_and_gzip_base64_before_each_build_stage(self):
        source = BOOTSTRAP.read_text(encoding="utf-8")
        state = method_body(source, "private void setOperationState(")
        snapshot = method_body(source, "private void saveDiagnosticSnapshot(")
        encoder = method_body(source, "private String compressedDiagnosticPayload(")
        self.assertIn("saveDiagnosticSnapshot(buildFailureReport(", state)
        self.assertIn('"Crash1-diagnostics-latest.txt"', snapshot)
        self.assertIn('"Crash1-diagnostics-latest.gz.b64"', snapshot)
        self.assertIn('"CRASH1LOG_GZIP_BASE64_V2\\n"', encoder)
        self.assertIn("GZIPOutputStream", encoder)
        self.assertIn("android.util.Base64.encodeToString", encoder)

    def test_interrupted_build_and_uncaught_exception_export_compressed_reports(self):
        source = BOOTSTRAP.read_text(encoding="utf-8")
        failure = method_body(source, "private void showFailure(")
        request = method_body(source, "private void requestLogExport(")
        crash_handler = method_body(source, "private void installCrashHandler(")
        self.assertIn("compressedDiagnosticPayload(report)", failure)
        self.assertIn("exportFailureReport(compressedName, compressedReport)", failure)
        self.assertIn("pendingCompressedLogText", request)
        self.assertIn("exportFailureReport(compressedName, compressedReport)", crash_handler)

    def test_runtime_log_export_cap_keeps_complete_android_session(self):
        source = OVERLAY.read_text(encoding="utf-8")
        self.assertIn("MAX_RUNTIME_LOG = 16 * 1024 * 1024", source)
    def test_fps_reader_scans_chatty_runtime_log_for_native_present_markers(self):
        source = OVERLAY.read_text(encoding="utf-8")
        reader = method_body(source, "private String readPresentedFps(")
        self.assertIn("Math.min(262144L, length)", reader)
        self.assertIn('tail.lastIndexOf("[PavoPerf] ")', reader)
        self.assertIn('new File(activity.getFilesDir(), "Crash1-runtime.log")', reader)
    def test_game_overlay_keeps_atomic_periodic_v2_archive(self):
        source = OVERLAY.read_text(encoding="utf-8")
        attach = method_body(source, "static Crash1Diagnostics attach(")
        refresh = method_body(source, "private final Runnable refresh")
        writer = method_body(source, "private void writeCompressedPrivate(")
        atomic = method_body(source, "private void writePrivateAtomically(")
        self.assertIn("writeCompressedPrivate(initial)", attach)
        self.assertIn("COMPRESSED_SAVE_INTERVAL_MS", refresh)
        self.assertIn('"CRASH1LOG_GZIP_BASE64_V2\\n"', writer)
        self.assertIn("writePrivateAtomically(target", writer)
        self.assertIn(".previous", atomic)
        self.assertIn("target.renameTo(backup)", atomic)


if __name__ == "__main__":
    unittest.main()
