package org.libsdl.app;

import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;

/** Standalone host-side contract tests; intentionally requires no JUnit dependency. */
public final class Crash1GeneratedCodePatcherTest {
    private static final String TASK_HANDLER_SIGNATURE =
            "void func_80013B30(uint8_t* rdram, recomp_context* ctx) {";
    private static final String SIGNATURE =
            "void func_80013D48(uint8_t* rdram, recomp_context* ctx) {";
    private static final String TASK_ENTRY_PROBE_MARKER =
            "// PAVO_CRASH1_TASK_QUEUE_ENTRY_PROBE_V1";
    private static final String TASK_SCHEDULE_PROBE_MARKER =
            "// PAVO_CRASH1_TASK_QUEUE_SCHEDULE_PROBE_V1";
    private static final String TASK_DISPATCH_PROBE_MARKER =
            "// PAVO_CRASH1_TASK_QUEUE_DISPATCH_PROBE_V1";
    private static final String MARKER = "// PAVO_CRASH1_TASK_INPUT_OVERLAP_GUARD_V2";
    private static final String LEGACY_MARKER = "// PAVO_CRASH1_TASK_INPUT_OVERLAP_GUARD_V1";
    private static final String LEGACY_GUARD_CONDITION =
            "currentType == 3u || currentType == 0x0Du";
    private static final String DRAW_OTAG_MARKER =
            "// PAVO_CRASH1_DRAWOTAG_HLE_REPLACEMENT_800407C0_V1";
    private static final String CONTINUATION_MARKER =
            "// PAVO_CRASH1_DRAWOTAG_CONTINUATION_80040800_V2";
    private static final String LEGACY_CONTINUATION_MARKER =
            "// PAVO_CRASH1_DRAWOTAG_CONTINUATION_80040800_V1";
    private static final String LEGACY_S0_ASSIGNMENT =
            "ctx->r5 = static_cast<int32_t>(savedS0);";
    private static final String DRAW_OTAG_TABLE_ENTRY =
            "recomp_func_table[0x80040800] = func_added_80040800;";
    private static final String DRAW_OTAG_HLE_CALL =
            "psyq_dispatch(\"libgpu_DrawOTag\", ctx);";

    public static void main(String[] args) throws Exception {
        File root = new File(System.getProperty("java.io.tmpdir"),
                "crash1-generated-patcher-" + System.nanoTime());
        if (!root.mkdir()) throw new AssertionError("could not create test directory");
        try {
            testPatchAndIdempotence(root);
            testMissingDefinitionFailsClosed(root);
            testMissingTaskHandlerFailsClosed(root);
            testDuplicateDefinitionFailsClosed(root);
            testLegacyGuardFailsClosed(root);
            testLegacyTaskOverlapGuardMigrates(root);
            testMissingDrawOtagStubFailsClosed(root);
            testPartialDrawOtagPatchFailsClosed(root);
            testLegacyDrawOtagPatchMigratesA1(root);
            if (args.length > 0) testActualGeneratedSource(new File(args[0]), root);
        } finally {
            deleteTree(root);
        }
        System.out.println("Crash1GeneratedCodePatcherTest: PASS");
    }

    private static void testPatchAndIdempotence(File root) throws Exception {
        File source = new File(root, "valid.cpp");
        write(source, fixture("    // original function body\n    return;"));

        String error = Crash1GeneratedCodePatcher.apply(source);
        assertNull(error, "valid generated source was rejected");
        String patched = read(source);
        assertEquals(1, count(patched, MARKER), "task-overlap patch marker count");
        assertTrue(patched.contains("currentType == 3u &&"),
                "guard does not defer the overlapping output task");
        assertTrue(!patched.contains(LEGACY_GUARD_CONDITION),
                "guard still defers the input task type 0x0D");
        assertEquals(1, count(patched, TASK_ENTRY_PROBE_MARKER),
                "task-entry probe marker count");
        assertEquals(1, count(patched, TASK_SCHEDULE_PROBE_MARKER),
                "task-scheduler probe marker count");
        assertEquals(1, count(patched, TASK_DISPATCH_PROBE_MARKER),
                "task-dispatch probe marker count");
        assertTrue(patched.contains("[CrashTaskEntry]"),
                "task-entry probe does not emit task state");
        assertTrue(patched.contains("[CrashTaskSchedule]"),
                "task-scheduler probe does not emit scheduling state");
        assertTrue(patched.contains("[CrashTaskDispatch]"),
                "task-dispatch probe does not emit the computed switch target");
        assertTrue(patched.contains("0x80010170u + ((type - 2u) << 2)"),
                "task-dispatch probe does not inspect the guest switch table");
        assertTrue(patched.contains("candidateSrc = candidateDst + (candidateSector << 11);"),
                "guard does not inspect the pending compressed-input range");
        assertTrue(patched.contains("inputBegin >= outputEnd || inputEnd <= outputBegin"),
                "guard does not test interval overlap");
        assertTrue(patched.indexOf(SIGNATURE) < patched.indexOf(MARKER),
                "guard was not inserted inside func_80013D48");
        assertTrue(patched.indexOf(MARKER) < patched.indexOf("// original function body"),
                "guard was not inserted before the original function body");

        assertEquals(1, count(patched, DRAW_OTAG_MARKER), "DrawOTag replacement marker count");
        assertEquals(1, count(patched, CONTINUATION_MARKER), "DrawOTag continuation marker count");
        assertEquals(1, count(patched, "void func_added_80040800(uint8_t* rdram, recomp_context* ctx) {"),
                "continuation wrapper definition count");
        assertEquals(1, count(patched, DRAW_OTAG_TABLE_ENTRY), "continuation dispatch-table entry count");
        assertTrue(!patched.contains(DRAW_OTAG_HLE_CALL),
                "the incorrect DrawOTag HLE stub remains in generated code");
        assertTrue(patched.contains("ctx->r31 = static_cast<int32_t>(0x80040820u);"),
                "continuation does not set the original jalr return address");
        assertTrue(patched.contains("ctx->r5 = ctx->r16;"),
                "the 0x800407FC move a1,s0 was not preserved");
        assertTrue(!patched.contains(LEGACY_S0_ASSIGNMENT),
                "continuation overwrites A1 with the saved pre-call S0");
        assertTrue(patched.contains("ctx->r29 = static_cast<int32_t>(stack + 0x18u);"),
                "continuation does not restore the original stack frame");
        assertTrue(patched.contains("recomp_dispatch(rdram, ctx, callback);"),
                "continuation does not dispatch the guest callback");

        error = Crash1GeneratedCodePatcher.apply(source);
        assertNull(error, "second patch application was not idempotent");
        assertEquals(patched, read(source), "idempotent patch changed the source again");
    }

    private static void testMissingDefinitionFailsClosed(File root) throws Exception {
        File source = new File(root, "missing.cpp");
        String original = "#include <cstdint>\n#include <fmt/format.h>\n"
                + "#include <runtime/ps1_runtime_macros.h>\nvoid another_function() {}\n";
        write(source, original);
        assertNotNull(Crash1GeneratedCodePatcher.apply(source),
                "source without func_80013D48 was accepted");
        assertEquals(original, read(source), "missing-definition failure modified source");
    }

    private static void testMissingTaskHandlerFailsClosed(File root) throws Exception {
        File source = new File(root, "missing-task-handler.cpp");
        String original = "#include <cstdint>\n#include <fmt/format.h>\n"
                + "#include <runtime/ps1_runtime_macros.h>\n"
                + SIGNATURE + "\n    return;\n}\n"
                + "// HLE stub for 0x800407C0 -> psyq_dispatch(\"libgpu_DrawOTag\")\n"
                + "void func_800407C0(uint8_t* rdram, recomp_context* ctx) {\n"
                + "    psyq_dispatch(\"libgpu_DrawOTag\", ctx);\n}\n"
                + "void recomp_init_dispatch_table() {\n"
                + "    recomp_func_table[0x800407C0] = func_800407C0;\n}\n";
        write(source, original);
        assertNotNull(Crash1GeneratedCodePatcher.apply(source),
                "source without func_80013B30 was accepted for task probes");
        assertEquals(original, read(source), "missing-task-handler failure modified source");
    }

    private static void testDuplicateDefinitionFailsClosed(File root) throws Exception {
        File source = new File(root, "duplicate.cpp");
        String original = fixture("    return;\n") + "\n" + fixture("    return;\n");
        write(source, original);
        assertNotNull(Crash1GeneratedCodePatcher.apply(source),
                "source with duplicate generated functions was accepted");
        assertEquals(original, read(source), "duplicate-definition failure modified source");
    }

    private static void testLegacyGuardFailsClosed(File root) throws Exception {
        File source = new File(root, "legacy.cpp");
        String original = fixture("    // CrashTaskInputOverlapDefer legacy patch\n    return;\n");
        write(source, original);
        assertNotNull(Crash1GeneratedCodePatcher.apply(source),
                "unversioned legacy guard was duplicated");
        assertEquals(original, read(source), "legacy-guard failure modified source");
    }

    private static void testLegacyTaskOverlapGuardMigrates(File root) throws Exception {
        File source = new File(root, "legacy-task-overlap.cpp");
        write(source, fixture("    return;\n"));
        assertNull(Crash1GeneratedCodePatcher.apply(source),
                "could not create a valid task-overlap fixture for migration");

        String legacy = read(source)
                .replace(MARKER, LEGACY_MARKER)
                .replace("if (currentType == 3u &&",
                        "if ((currentType == 3u || currentType == 0x0Du) &&");
        assertEquals(1, count(legacy, LEGACY_MARKER), "legacy task-overlap marker count");
        assertTrue(legacy.contains(LEGACY_GUARD_CONDITION),
                "legacy fixture did not restore the broad task condition");
        write(source, legacy);

        assertNull(Crash1GeneratedCodePatcher.apply(source),
                "legacy task-overlap guard was not migrated");
        String migrated = read(source);
        assertEquals(1, count(migrated, MARKER), "migrated task-overlap marker count");
        assertEquals(0, count(migrated, LEGACY_MARKER),
                "legacy task-overlap marker remains after migration");
        assertTrue(migrated.contains("if (currentType == 3u &&"),
                "migration did not retain the output-only defer condition");
        assertTrue(!migrated.contains(LEGACY_GUARD_CONDITION),
                "migration still defers the input task type 0x0D");
    }

    private static void testMissingDrawOtagStubFailsClosed(File root) throws Exception {
        File source = new File(root, "missing-drawotag.cpp");
        String original = "#include <cstdint>\n#include <fmt/format.h>\n"
                + "#include <runtime/ps1_runtime_macros.h>\n"
                + "void func_80013D48(uint8_t* rdram, recomp_context* ctx);\n"
                + SIGNATURE + "\n    return;\n}\n";
        write(source, original);
        assertNotNull(Crash1GeneratedCodePatcher.apply(source),
                "source without the expected DrawOTag HLE stub was accepted");
        assertEquals(original, read(source), "DrawOTag preflight failure partially modified source");
    }

    private static void testPartialDrawOtagPatchFailsClosed(File root) throws Exception {
        File source = new File(root, "partial-drawotag.cpp");
        String original = fixture("    return;\n") + DRAW_OTAG_MARKER + "\n";
        write(source, original);
        assertNotNull(Crash1GeneratedCodePatcher.apply(source),
                "partial DrawOTag patch was accepted");
        assertEquals(original, read(source), "partial DrawOTag patch failure modified source");
    }

    private static void testLegacyDrawOtagPatchMigratesA1(File root) throws Exception {
        File source = new File(root, "legacy-drawotag.cpp");
        write(source, fixture("    return;\n"));
        assertNull(Crash1GeneratedCodePatcher.apply(source),
                "could not create a valid DrawOTag fixture for migration");

        String legacy = read(source)
                .replace(CONTINUATION_MARKER, LEGACY_CONTINUATION_MARKER)
                .replace("    // Preserve A1 from the guest's move a1,s0 at 0x800407FC.\n",
                        "    ctx->r5 = static_cast<int32_t>(savedS0);\n");
        assertEquals(1, count(legacy, LEGACY_CONTINUATION_MARKER),
                "legacy fixture continuation marker count");
        assertEquals(1, count(legacy, LEGACY_S0_ASSIGNMENT),
                "legacy fixture saved-S0 assignment count");
        write(source, legacy);

        assertNull(Crash1GeneratedCodePatcher.apply(source),
                "legacy DrawOTag patch was not migrated");
        String migrated = read(source);
        assertEquals(1, count(migrated, CONTINUATION_MARKER),
                "migrated continuation marker count");
        assertEquals(0, count(migrated, LEGACY_CONTINUATION_MARKER),
                "legacy continuation marker remains after migration");
        assertEquals(0, count(migrated, LEGACY_S0_ASSIGNMENT),
                "legacy saved-S0 overwrite remains after migration");
        assertTrue(migrated.contains("ctx->r5 = ctx->r16;"),
                "migration lost the guest's current S0 argument");
    }

    private static void testActualGeneratedSource(File original, File root) throws Exception {
        if (!original.isFile()) throw new AssertionError("actual generated-source fixture is missing");
        File copy = new File(root, "actual-generated.cpp");
        try (FileInputStream input = new FileInputStream(original);
             FileOutputStream output = new FileOutputStream(copy)) {
            byte[] buffer = new byte[65536];
            int count;
            while ((count = input.read(buffer)) != -1) output.write(buffer, 0, count);
        }
        String error = Crash1GeneratedCodePatcher.apply(copy);
        assertNull(error, "actual generated source was rejected");
        String patched = read(copy);
        assertEquals(1, count(patched, MARKER), "actual source task-overlap marker count");
        assertEquals(1, count(patched, TASK_ENTRY_PROBE_MARKER),
                "actual source task-entry probe marker count");
        assertEquals(1, count(patched, TASK_SCHEDULE_PROBE_MARKER),
                "actual source task-scheduler probe marker count");
        assertEquals(1, count(patched, TASK_DISPATCH_PROBE_MARKER),
                "actual source task-dispatch probe marker count");
        assertEquals(0, count(patched, LEGACY_MARKER),
                "actual source retained the legacy task-overlap marker");
        assertTrue(patched.contains("if (currentType == 3u &&"),
                "actual source does not defer only the output task");
        assertTrue(!patched.contains(LEGACY_GUARD_CONDITION),
                "actual source still defers the input task type 0x0D");
        assertEquals(1, count(patched, DRAW_OTAG_MARKER), "actual source DrawOTag marker count");
        assertEquals(1, count(patched, CONTINUATION_MARKER), "actual source continuation marker count");
        assertEquals(0, count(patched, LEGACY_CONTINUATION_MARKER),
                "actual source retained the legacy continuation marker");
        assertEquals(0, count(patched, LEGACY_S0_ASSIGNMENT),
                "actual source retained the saved-S0 overwrite");
        assertTrue(patched.contains(DRAW_OTAG_TABLE_ENTRY),
                "actual generated source lacks the 0x80040800 dispatch entry");
        assertTrue(!patched.contains(DRAW_OTAG_HLE_CALL),
                "actual generated source still contains the DrawOTag HLE stub");
    }

    private static String fixture(String body) {
        return "#include <cstdint>\n"
                + "#include <fmt/format.h>\n"
                + "#include <runtime/ps1_runtime_macros.h>\n"
                + "void func_80013B30(uint8_t* rdram, recomp_context* ctx);\n"
                + "void func_80013D48(uint8_t* rdram, recomp_context* ctx);\n"
                + "void func_800407C0(uint8_t* rdram, recomp_context* ctx);\n"
                + TASK_HANDLER_SIGNATURE + "\n"
                + "    // original task handler body\n"
                + "}\n"
                + SIGNATURE + "\n"
                + "L_80013D48:\n"
                + body + "\n}\n"
                + "// HLE stub for 0x800407C0 -> psyq_dispatch(\"libgpu_DrawOTag\")\n"
                + "void func_800407C0(uint8_t* rdram, recomp_context* ctx) {\n"
                + "    psyq_dispatch(\"libgpu_DrawOTag\", ctx);\n"
                + "}\n"
                + "void recomp_init_dispatch_table() {\n"
                + "    recomp_func_table[0x800407C0] = func_800407C0;\n"
                + "}\n";
    }

    private static void write(File file, String value) throws Exception {
        try (BufferedWriter writer = new BufferedWriter(new OutputStreamWriter(
                new FileOutputStream(file), StandardCharsets.UTF_8))) {
            writer.write(value);
        }
    }

    private static String read(File file) throws Exception {
        StringBuilder result = new StringBuilder();
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                new FileInputStream(file), StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) result.append(line).append('\n');
        }
        return result.toString();
    }

    private static int count(String text, String needle) {
        int count = 0;
        int offset = 0;
        while ((offset = text.indexOf(needle, offset)) >= 0) {
            count++;
            offset += needle.length();
        }
        return count;
    }

    private static void deleteTree(File file) {
        if (file == null || !file.exists()) return;
        File[] children = file.listFiles();
        if (children != null) for (File child : children) deleteTree(child);
        file.delete();
    }

    private static void assertTrue(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    private static void assertNull(Object value, String message) {
        if (value != null) throw new AssertionError(message + ": " + value);
    }

    private static void assertNotNull(Object value, String message) {
        if (value == null) throw new AssertionError(message);
    }

    private static void assertEquals(Object expected, Object actual, String message) {
        if (expected == null ? actual != null : !expected.equals(actual)) {
            throw new AssertionError(message + ": expected " + expected + ", got " + actual);
        }
    }
}
