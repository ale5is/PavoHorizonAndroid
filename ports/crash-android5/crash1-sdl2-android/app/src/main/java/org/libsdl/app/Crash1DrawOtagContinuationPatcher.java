package org.libsdl.app;

import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;

/** Restores Crash 1's original DrawOTag continuation hidden by the analyzer's HLE stub. */
public final class Crash1DrawOtagContinuationPatcher {
    private static final String DRAW_OTAG_PATCH_MARKER =
            "// PAVO_CRASH1_DRAWOTAG_HLE_REPLACEMENT_800407C0_V1";
    private static final String CONTINUATION_MARKER =
            "// PAVO_CRASH1_DRAWOTAG_CONTINUATION_80040800_V2";
    private static final String LEGACY_CONTINUATION_MARKER =
            "// PAVO_CRASH1_DRAWOTAG_CONTINUATION_80040800_V1";
    private static final String LEGACY_S0_ASSIGNMENT =
            "    ctx->r5 = static_cast<int32_t>(savedS0);";
    private static final String FUNCTION_SIGNATURE =
            "void func_800407C0(uint8_t* rdram, recomp_context* ctx) {";
    private static final String FUNCTION_PROTOTYPE =
            "void func_800407C0(uint8_t* rdram, recomp_context* ctx);";
    private static final String WRAPPER_SIGNATURE =
            "void func_added_80040800(uint8_t* rdram, recomp_context* ctx) {";
    private static final String WRAPPER_DECLARATION =
            "void func_added_80040800(uint8_t* rdram, recomp_context* ctx);";
    private static final String BASE_TABLE_ENTRY =
            "    recomp_func_table[0x800407C0] = func_800407C0;";
    private static final String TABLE_ENTRY =
            "    recomp_func_table[0x80040800] = func_added_80040800;";
    private static final String HLE_STUB =
            "// HLE stub for 0x800407C0 -> psyq_dispatch(\"libgpu_DrawOTag\")\n"
            + FUNCTION_SIGNATURE + "\n"
            + "    psyq_dispatch(\"libgpu_DrawOTag\", ctx);\n"
            + "}";
    private static final String HLE_CALL =
            "psyq_dispatch(\"libgpu_DrawOTag\", ctx);";

    private static final String MANUAL_REPLACEMENT =
            DRAW_OTAG_PATCH_MARKER + "\n"
            + FUNCTION_SIGNATURE + "\n"
            + "    const uint32_t mode = static_cast<uint32_t>(MEM_READ8(ctx, static_cast<int32_t>(0x80054A6Eu)));\n"
            + "    const uint32_t stack = static_cast<uint32_t>(ctx->r29) - 0x18u;\n"
            + "    ctx->r29 = static_cast<int32_t>(stack);\n"
            + "    MEM_WRITE32(ctx, static_cast<int32_t>(stack + 0x10u), ctx->r16);\n"
            + "    ctx->r16 = ctx->r4;\n"
            + "    MEM_WRITE32(ctx, static_cast<int32_t>(stack + 0x14u), ctx->r31);\n"
            + "    ctx->r2 = mode < 2u ? 1 : 0;\n"
            + "    static uint32_t pavoDrawOtagEntryLogs = 0;\n"
            + "    if (pavoDrawOtagEntryLogs++ < 32u) {\n"
            + "        const uint32_t firstCallback = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(0x80054A68u)));\n"
            + "        const uint32_t continuation = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(0x80054A64u)));\n"
            + "        fmt::print(stderr, \"[CrashDrawOTagEntry] n={} mode={} sp=0x{:08X} saved_ra=0x{:08X} s0=0x{:08X} first_cb=0x{:08X} continuation=0x{:08X}\\n\",\n"
            + "                   pavoDrawOtagEntryLogs, mode, stack,\n"
            + "                   static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(stack + 0x14u))),\n"
            + "                   static_cast<uint32_t>(ctx->r16), firstCallback, continuation);\n"
            + "    }\n"
            + "    if (mode >= 2u) {\n"
            + "        ctx->r4 = static_cast<int32_t>(0x800112F0u);\n"
            + "        const uint32_t firstCallback = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(0x80054A68u)));\n"
            + "        ctx->r2 = static_cast<int32_t>(firstCallback);\n"
            + "        ctx->r5 = ctx->r16;\n"
            + "        ctx->r31 = static_cast<int32_t>(0x800407FCu);\n"
            + "        recomp_dispatch(rdram, ctx, firstCallback);\n"
            + "        ctx->r5 = ctx->r16;\n"
            + "    } else {\n"
            + "        ctx->r5 = ctx->r16;\n"
            + "    }\n"
            + "    func_added_80040800(rdram, ctx);\n"
            + "}\n\n"
            + CONTINUATION_MARKER + "\n"
            + WRAPPER_SIGNATURE + "\n"
            + "    const uint32_t stack = static_cast<uint32_t>(ctx->r29);\n"
            + "    const uint32_t savedRa = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(stack + 0x14u)));\n"
            + "    const uint32_t savedS0 = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(stack + 0x10u)));\n"
            + "    const uint32_t callbackStruct = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(0x80054A64u)));\n"
            + "    const uint32_t callbackArg = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(callbackStruct + 0x18u)));\n"
            + "    const uint32_t callback = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(callbackStruct + 0x08u)));\n"
            + "    static uint32_t pavoDrawOtagContinuationLogs = 0;\n"
            + "    if (pavoDrawOtagContinuationLogs++ < 64u) {\n"
            + "        fmt::print(stderr, \"[CrashDrawOTagContinuation] n={} sp=0x{:08X} saved_ra=0x{:08X} saved_s0=0x{:08X} a1_before=0x{:08X} callback_struct=0x{:08X} callback=0x{:08X} arg=0x{:08X}\\n\",\n"
            + "                   pavoDrawOtagContinuationLogs, stack, savedRa, savedS0,\n"
            + "                   static_cast<uint32_t>(ctx->r5), callbackStruct, callback, callbackArg);\n"
            + "    }\n"
            + "    // Preserve A1 from the guest's move a1,s0 at 0x800407FC.\n"
            + "    ctx->r6 = 0;\n"
            + "    ctx->r4 = static_cast<int32_t>(callbackArg);\n"
            + "    ctx->r2 = static_cast<int32_t>(callback);\n"
            + "    ctx->r7 = 0;\n"
            + "    ctx->r31 = static_cast<int32_t>(0x80040820u);\n"
            + "    recomp_dispatch(rdram, ctx, callback);\n"
            + "    ctx->r31 = static_cast<int32_t>(savedRa);\n"
            + "    ctx->r16 = static_cast<int32_t>(savedS0);\n"
            + "    ctx->r29 = static_cast<int32_t>(stack + 0x18u);\n"
            + "}";

    private Crash1DrawOtagContinuationPatcher() { }

    /** Returns null when the source is ready to patch or already patched completely. */
    public static String validate(File generatedCpp) {
        if (generatedCpp == null || !generatedCpp.isFile() || generatedCpp.length() == 0) {
            return "generated recompiled_out.cpp is missing or empty";
        }
        final String source;
        try {
            source = readText(generatedCpp);
        } catch (IOException error) {
            return "could not inspect DrawOTag source: " + error.getMessage();
        }

        int patchMarkerCount = count(source, DRAW_OTAG_PATCH_MARKER);
        int continuationMarkerCount = count(source, CONTINUATION_MARKER);
        int legacyContinuationMarkerCount = count(source, LEGACY_CONTINUATION_MARKER);
        int legacyS0AssignmentCount = count(source, LEGACY_S0_ASSIGNMENT);
        int functionCount = count(source, FUNCTION_SIGNATURE);
        int prototypeCount = count(source, FUNCTION_PROTOTYPE);
        int wrapperDeclarationCount = count(source, WRAPPER_DECLARATION);
        int wrapperDefinitionCount = count(source, WRAPPER_SIGNATURE);
        int baseTableCount = count(source, BASE_TABLE_ENTRY);
        int tableEntryCount = count(source, TABLE_ENTRY);
        int hleStubCount = count(source, HLE_STUB);
        int hleCallCount = count(source, HLE_CALL);

        if (patchMarkerCount == 1) {
            boolean completeStructure = functionCount == 1 && prototypeCount == 1
                    && wrapperDeclarationCount == 1 && wrapperDefinitionCount == 1
                    && baseTableCount == 1 && tableEntryCount == 1
                    && hleStubCount == 0 && hleCallCount == 0
                    && source.contains("ctx->r5 = ctx->r16;")
                    && source.contains("ctx->r16 = static_cast<int32_t>(savedS0);");
            if (completeStructure && continuationMarkerCount == 1
                    && legacyContinuationMarkerCount == 0 && legacyS0AssignmentCount == 0) return null;
            if (completeStructure && continuationMarkerCount == 0
                    && legacyContinuationMarkerCount == 1 && legacyS0AssignmentCount == 1) return null;
            return "the DrawOTag continuation marker exists but its function or dispatch entry is incomplete";
        }
        if (patchMarkerCount != 0 || continuationMarkerCount != 0
                || legacyContinuationMarkerCount != 0
                || wrapperDeclarationCount != 0 || wrapperDefinitionCount != 0 || tableEntryCount != 0) {
            return "generated C++ contains a partial or duplicate DrawOTag continuation patch";
        }
        if (functionCount != 1 || prototypeCount != 1 || baseTableCount != 1
                || hleStubCount != 1 || hleCallCount != 1) {
            return "expected exactly one original 0x800407C0 DrawOTag HLE stub and dispatch entry";
        }
        if (!source.contains("#include <cstdint>") || !source.contains("#include <fmt/format.h>")
                || !source.contains("#include <runtime/ps1_runtime_macros.h>")) {
            return "generated C++ is missing required cstdint, fmt, or PS1 runtime macro includes";
        }
        return null;
    }

    /** Returns null on success; never replaces a source that fails its preflight or post-write checks. */
    public static String apply(File generatedCpp) {
        String validation = validate(generatedCpp);
        if (validation != null) return validation;
        try {
            String source = readText(generatedCpp);
            if (count(source, DRAW_OTAG_PATCH_MARKER) == 1) {
                if (count(source, LEGACY_CONTINUATION_MARKER) == 1) {
                    String migrated = replaceOnce(source, LEGACY_CONTINUATION_MARKER, CONTINUATION_MARKER);
                    if (migrated == null) return "could not version the legacy DrawOTag continuation";
                    migrated = replaceOnce(migrated, LEGACY_S0_ASSIGNMENT,
                            "    // Preserve A1 from the guest's move a1,s0 at 0x800407FC.");
                    if (migrated == null) return "could not remove the legacy saved-S0 overwrite of A1";
                    return writePatchedSourceAtomically(generatedCpp, migrated);
                }
                return null;
            }

            String patched = replaceOnce(source, HLE_STUB, MANUAL_REPLACEMENT);
            if (patched == null) return "could not uniquely replace the 0x800407C0 HLE stub";
            patched = replaceOnce(patched, FUNCTION_PROTOTYPE,
                    FUNCTION_PROTOTYPE + "\n" + WRAPPER_DECLARATION);
            if (patched == null) return "could not add the 0x80040800 continuation declaration";
            patched = replaceOnce(patched, BASE_TABLE_ENTRY,
                    BASE_TABLE_ENTRY + "\n" + TABLE_ENTRY);
            if (patched == null) return "could not register the 0x80040800 continuation entry";

            return writePatchedSourceAtomically(generatedCpp, patched);
        } catch (IOException error) {
            return "could not patch DrawOTag continuation: " + error.getMessage();
        }
    }

    private static String writePatchedSourceAtomically(File generatedCpp, String patched) throws IOException {
        File parent = generatedCpp.getParentFile();
        if (parent == null) return "generated C++ has no parent directory";
        File temporary = new File(parent, generatedCpp.getName() + ".pavo-drawotag.tmp");
        File backup = new File(parent, generatedCpp.getName() + ".pavo-drawotag.previous");
        if (temporary.exists() || backup.exists()) {
            return "a previous DrawOTag source-patch staging file already exists";
        }
        writeText(temporary, patched);
        String postWriteValidation = validate(temporary);
        if (postWriteValidation != null) {
            temporary.delete();
            return "patched DrawOTag source failed verification: " + postWriteValidation;
        }
        if (!generatedCpp.renameTo(backup)) {
            temporary.delete();
            return "could not preserve the original generated C++ before DrawOTag patch commit";
        }
        if (!temporary.renameTo(generatedCpp)) {
            if (!backup.renameTo(generatedCpp)) {
                return "DrawOTag patch commit failed and original source remains in " + backup.getName();
            }
            temporary.delete();
            return "could not commit DrawOTag patch; original source was restored";
        }
        if (!backup.delete()) {
            generatedCpp.delete();
            if (!backup.renameTo(generatedCpp)) {
                return "DrawOTag patch backup could not be removed or restored: " + backup.getName();
            }
            return "could not remove DrawOTag source backup; original source was restored";
        }
        return null;
    }

    private static String readText(File file) throws IOException {
        StringBuilder result = new StringBuilder((int) Math.min(file.length(), 8L * 1024L * 1024L));
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                new FileInputStream(file), StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) result.append(line).append('\n');
        }
        return result.toString();
    }

    private static void writeText(File file, String text) throws IOException {
        try (BufferedWriter writer = new BufferedWriter(new OutputStreamWriter(
                new FileOutputStream(file), StandardCharsets.UTF_8))) {
            writer.write(text);
        }
    }

    private static int count(String source, String needle) {
        int result = 0;
        int offset = 0;
        while ((offset = source.indexOf(needle, offset)) >= 0) {
            result++;
            offset += needle.length();
        }
        return result;
    }

    private static String replaceOnce(String source, String target, String replacement) {
        int offset = source.indexOf(target);
        if (offset < 0 || source.indexOf(target, offset + target.length()) >= 0) return null;
        return source.substring(0, offset) + replacement
                + source.substring(offset + target.length());
    }
}
