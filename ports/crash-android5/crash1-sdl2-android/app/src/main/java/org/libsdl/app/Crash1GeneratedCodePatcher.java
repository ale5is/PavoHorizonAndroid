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

/** Applies the Crash 1 Android-only CD/DMA task dependency guard to generated game C++. */
public final class Crash1GeneratedCodePatcher {
    private static final String FUNCTION_SIGNATURE =
            "void func_80013D48(uint8_t* rdram, recomp_context* ctx) {";
    private static final String PATCH_MARKER =
            "// PAVO_CRASH1_TASK_INPUT_OVERLAP_GUARD_V1";
    private static final String GUARD_CONDITION =
            "currentType == 3u || currentType == 0x0Du";

    private static final String[] GUARD_LINES = {
        "    // PAVO_CRASH1_TASK_INPUT_OVERLAP_GUARD_V1",
        "#if defined(__ANDROID__)",
        "    {",
        "        const uint32_t currentItem = static_cast<uint32_t>(ctx->r4);",
        "        const uint32_t currentType = MEM_READ16(ctx, static_cast<int32_t>(currentItem + 4u));",
        "        if ((currentType == 3u || currentType == 0x0Du) &&",
        "            currentItem >= 0x8005C554u && currentItem <= 0x8005C898u &&",
        "            ((currentItem - 0x8005C554u) % 44u) == 0u) {",
        "            const uint64_t outputBegin = MEM_READ32(ctx, static_cast<int32_t>(currentItem));",
        "            constexpr uint64_t outputBytes = 0x10000u;",
        "            const uint64_t outputEnd = outputBegin + outputBytes;",
        "            for (uint32_t candidate = 0x8005C554u; candidate <= 0x8005C898u; candidate += 44u) {",
        "                if (candidate == currentItem)",
        "                    continue;",
        "                const uint32_t candidateType = MEM_READ16(ctx, static_cast<int32_t>(candidate + 4u));",
        "                if (candidateType != 1u && candidateType != 3u && candidateType != 0x0Du)",
        "                    continue;",
        "                const uint32_t candidateDst = MEM_READ32(ctx, static_cast<int32_t>(candidate));",
        "                const uint32_t candidateSector = MEM_READ16(ctx, static_cast<int32_t>(candidate + 12u));",
        "                const uint32_t candidateSrc = candidateDst + (candidateSector << 11);",
        "                if (candidateSrc < 0x80000000u || candidateSrc > 0x801FFFF0u)",
        "                    continue;",
        "                if (MEM_READ32(ctx, static_cast<int32_t>(candidateSrc)) != 0x00001235u)",
        "                    continue;",
        "                const uint32_t compressedBytes = MEM_READ32(ctx, static_cast<int32_t>(candidateSrc + 4u));",
        "                if (compressedBytes == 0u || compressedBytes > 0x200000u)",
        "                    continue;",
        "                const uint64_t inputBegin = candidateSrc;",
        "                const uint64_t inputEnd = inputBegin + compressedBytes;",
        "                if (inputBegin >= outputEnd || inputEnd <= outputBegin)",
        "                    continue;",
        "                static uint32_t pavoDeferredTaskLogs = 0;",
        "                if (pavoDeferredTaskLogs++ < 64u) {",
        "                    fmt::print(stderr,",
        "                               \"[CrashTaskInputOverlapDefer] output_item=0x{:08X} output_type=0x{:04X} output=0x{:08X}-0x{:08X} input_item=0x{:08X} input_type=0x{:04X} input=0x{:08X}-0x{:08X} sector=0x{:04X}\\n\",",
        "                               currentItem, currentType, static_cast<uint32_t>(outputBegin),",
        "                               static_cast<uint32_t>(outputEnd), candidate, candidateType,",
        "                               candidateSrc, static_cast<uint32_t>(inputEnd), candidateSector);",
        "                }",
        "                return;",
        "            }",
        "        }",
        "    }",
        "#endif"
    };

    private Crash1GeneratedCodePatcher() { }

    /** Returns null on success, otherwise a fail-closed explanation. */
    public static String apply(File generatedCpp) {
        if (generatedCpp == null || !generatedCpp.isFile() || generatedCpp.length() == 0) {
            return "generated recompiled_out.cpp is missing or empty";
        }

        final Scan original;
        try {
            original = scan(generatedCpp);
        } catch (IOException error) {
            return "could not inspect generated C++: " + error.getMessage();
        }

        if (original.markerCount == 1) {
            return original.functionCount == 1 && original.hasCompleteGuard()
                    ? null
                    : "the Crash 1 task-overlap marker exists but its function or guard is incomplete";
        }
        if (original.markerCount != 0) {
            return "generated C++ contains duplicate Crash 1 task-overlap markers";
        }
        if (original.hasLegacyGuard) {
            return "generated C++ contains an unversioned task-overlap guard; refusing to duplicate it";
        }
        if (original.functionCount != 1) {
            return "expected exactly one func_80013D48 definition, found " + original.functionCount;
        }
        if (!original.hasCstdint || !original.hasFmt || !original.hasRuntimeMacros) {
            return "generated C++ is missing required cstdint, fmt, or PS1 runtime macro includes";
        }

        File parent = generatedCpp.getParentFile();
        if (parent == null) return "generated C++ has no parent directory";
        File temporary = new File(parent, generatedCpp.getName() + ".pavo-overlap.tmp");
        File backup = new File(parent, generatedCpp.getName() + ".pavo-overlap.previous");
        if (temporary.exists() || backup.exists()) {
            return "a previous Crash 1 source-patch staging file already exists";
        }

        boolean inserted = false;
        boolean duplicateDefinition = false;
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                     new FileInputStream(generatedCpp), StandardCharsets.UTF_8));
             BufferedWriter writer = new BufferedWriter(new OutputStreamWriter(
                     new FileOutputStream(temporary), StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) {
                writer.write(line);
                writer.write('\n');
                if (line.trim().equals(FUNCTION_SIGNATURE)) {
                    if (inserted) {
                        duplicateDefinition = true;
                        break;
                    }
                    inserted = true;
                    for (String guardLine : GUARD_LINES) {
                        writer.write(guardLine);
                        writer.write('\n');
                    }
                }
            }
        } catch (IOException error) {
            temporary.delete();
            return "could not write patched generated C++: " + error.getMessage();
        }

        if (duplicateDefinition) {
            temporary.delete();
            return "func_80013D48 definition was encountered more than once while patching";
        }
        if (!inserted) {
            temporary.delete();
            return "func_80013D48 definition disappeared while patching generated C++";
        }

        try {
            Scan patched = scan(temporary);
            if (patched.functionCount != 1 || patched.markerCount != 1 || !patched.hasCompleteGuard()) {
                temporary.delete();
                return "patched generated C++ failed its post-write verification";
            }
        } catch (IOException error) {
            temporary.delete();
            return "could not verify patched generated C++: " + error.getMessage();
        }

        if (!generatedCpp.renameTo(backup)) {
            temporary.delete();
            return "could not preserve the original generated C++ before patch commit";
        }
        if (!temporary.renameTo(generatedCpp)) {
            if (!backup.renameTo(generatedCpp)) {
                return "patch commit failed and the original generated C++ remains in " + backup.getName();
            }
            temporary.delete();
            return "could not commit patched generated C++; original source was restored";
        }
        if (!backup.delete()) {
            generatedCpp.delete();
            if (!backup.renameTo(generatedCpp)) {
                return "patched source backup could not be removed or restored: " + backup.getName();
            }
            return "could not remove the temporary original-source backup; original source was restored";
        }
        return null;
    }

    private static Scan scan(File file) throws IOException {
        Scan result = new Scan();
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                new FileInputStream(file), StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) {
                String trimmed = line.trim();
                if (trimmed.equals(FUNCTION_SIGNATURE)) result.functionCount++;
                if (trimmed.equals(PATCH_MARKER)) result.markerCount++;
                if (line.contains(GUARD_CONDITION)) result.hasGuardCondition = true;
                if (line.contains("CrashTaskInputOverlapDefer") || line.contains("CrashTaskBufferDefer"))
                    result.hasLegacyGuard = true;
                if (trimmed.equals("#include <cstdint>")) result.hasCstdint = true;
                if (trimmed.equals("#include <fmt/format.h>")) result.hasFmt = true;
                if (trimmed.equals("#include <runtime/ps1_runtime_macros.h>")) result.hasRuntimeMacros = true;
                if (line.contains("candidateSrc = candidateDst + (candidateSector << 11)"))
                    result.hasCandidateSource = true;
                if (line.contains("compressedBytes == 0u || compressedBytes > 0x200000u"))
                    result.hasCompressedLengthCheck = true;
                if (line.contains("outputBytes = 0x10000u")) result.hasOutputRange = true;
                if (line.contains("inputBegin >= outputEnd || inputEnd <= outputBegin"))
                    result.hasOverlapCheck = true;
                if (line.contains("[CrashTaskInputOverlapDefer]")) result.hasOverlapLog = true;
            }
        }
        return result;
    }

    private static final class Scan {
        int functionCount;
        int markerCount;
        boolean hasGuardCondition;
        boolean hasLegacyGuard;
        boolean hasCstdint;
        boolean hasFmt;
        boolean hasRuntimeMacros;
        boolean hasCandidateSource;
        boolean hasCompressedLengthCheck;
        boolean hasOutputRange;
        boolean hasOverlapCheck;
        boolean hasOverlapLog;

        boolean hasCompleteGuard() {
            return hasGuardCondition && hasCandidateSource && hasCompressedLengthCheck
                    && hasOutputRange && hasOverlapCheck && hasOverlapLog;
        }
    }
}
