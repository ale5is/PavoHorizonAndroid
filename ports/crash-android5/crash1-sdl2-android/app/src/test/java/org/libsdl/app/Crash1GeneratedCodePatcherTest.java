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
    private static final String SIGNATURE =
            "void func_80013D48(uint8_t* rdram, recomp_context* ctx) {";
    private static final String MARKER = "// PAVO_CRASH1_TASK_INPUT_OVERLAP_GUARD_V1";

    public static void main(String[] args) throws Exception {
        File root = new File(System.getProperty("java.io.tmpdir"),
                "crash1-generated-patcher-" + System.nanoTime());
        if (!root.mkdir()) throw new AssertionError("could not create test directory");
        try {
            testPatchAndIdempotence(root);
            testMissingDefinitionFailsClosed(root);
            testDuplicateDefinitionFailsClosed(root);
            testLegacyGuardFailsClosed(root);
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
        assertEquals(1, count(patched, MARKER), "patch marker count");
        assertTrue(patched.contains("currentType == 3u || currentType == 0x0Du"),
                "guard does not cover task types 3 and 0x0D");
        assertTrue(patched.contains("candidateSrc = candidateDst + (candidateSector << 11);"),
                "guard does not inspect the pending compressed-input range");
        assertTrue(patched.contains("inputBegin >= outputEnd || inputEnd <= outputBegin"),
                "guard does not test interval overlap");
        assertTrue(patched.indexOf(SIGNATURE) < patched.indexOf(MARKER),
                "guard was not inserted inside func_80013D48");
        assertTrue(patched.indexOf(MARKER) < patched.indexOf("// original function body"),
                "guard was not inserted before the original function body");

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

    private static void testDuplicateDefinitionFailsClosed(File root) throws Exception {
        File source = new File(root, "duplicate.cpp");
        String original = fixture("    return;\n") + "\n" + fixture("    return;\n");
        write(source, original);
        assertNotNull(Crash1GeneratedCodePatcher.apply(source),
                "source with duplicate func_80013D48 definitions was accepted");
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
        assertEquals(1, count(patched, MARKER), "actual source patch marker count");
        assertTrue(patched.contains("currentType == 3u || currentType == 0x0Du"),
                "actual generated source lacks the 0x0D dependency guard");
    }

    private static String fixture(String body) {
        return "#include <cstdint>\n"
                + "#include <fmt/format.h>\n"
                + "#include <runtime/ps1_runtime_macros.h>\n"
                + "void func_80013D48(uint8_t* rdram, recomp_context* ctx);\n"
                + SIGNATURE + "\n"
                + body + "\n}\n";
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
