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

/** Adds bounded, read-only probes to Crash 1's CD/task queue handlers. */
public final class Crash1TaskQueueProbePatcher {
    private static final String TASK_HANDLER_SIGNATURE =
            "void func_80013B30(uint8_t* rdram, recomp_context* ctx) {";
    private static final String TASK_SCHEDULER_SIGNATURE =
            "void func_80013D48(uint8_t* rdram, recomp_context* ctx) {";
    private static final String TASK_HANDLER_MARKER =
            "// PAVO_CRASH1_TASK_QUEUE_ENTRY_PROBE_V1";
    private static final String TASK_SCHEDULER_MARKER =
            "// PAVO_CRASH1_TASK_QUEUE_SCHEDULE_PROBE_V1";
    private static final String TASK_DISPATCH_MARKER =
            "// PAVO_CRASH1_TASK_QUEUE_DISPATCH_PROBE_V1";
    private static final String TASK_DISPATCH_LABEL = "L_80013D48:";

    private static final String TASK_HANDLER_PROBE =
            TASK_HANDLER_MARKER + "\n"
            + "#if defined(__ANDROID__)\n"
            + "    {\n"
            + "        static uint32_t pavoTaskEntryProbeLogs = 0;\n"
            + "        const uint32_t item = static_cast<uint32_t>(ctx->r4);\n"
            + "        if (item >= 0x8005C554u && item <= 0x8005C898u &&\n"
            + "            ((item - 0x8005C554u) % 44u) == 0u) {\n"
            + "            const uint32_t type = static_cast<uint32_t>(MEM_READ16(ctx, static_cast<int32_t>(item + 4u)));\n"
            + "            if ((type == 3u || type == 0x0Du) && pavoTaskEntryProbeLogs < 256u) {\n"
            + "                const uint32_t destination = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(item)));\n"
            + "                const uint32_t sector = static_cast<uint32_t>(MEM_READ16(ctx, static_cast<int32_t>(item + 12u)));\n"
            + "                const uint32_t status = static_cast<uint32_t>(MEM_READ16(ctx, static_cast<int32_t>(item + 14u)));\n"
            + "                const uint32_t size20 = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(item + 20u)));\n"
            + "                const uint32_t count28 = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(item + 28u)));\n"
            + "                const uint32_t data16 = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(item + 16u)));\n"
            + "                const uint32_t next36 = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(item + 36u)));\n"
            + "                fmt::print(stderr, \"[CrashTaskEntry] n={} item=0x{:08X} type=0x{:04X} dst=0x{:08X} src=0x{:08X} sector=0x{:04X} status=0x{:04X} size20=0x{:08X} count28=0x{:08X} data16=0x{:08X} next36=0x{:08X} a5=0x{:08X} ra=0x{:08X} sp=0x{:08X}\\n\",\n"
            + "                           ++pavoTaskEntryProbeLogs, item, type, destination,\n"
            + "                           destination + (sector << 11), sector, status, size20,\n"
            + "                           count28, data16, next36, static_cast<uint32_t>(ctx->r5),\n"
            + "                           static_cast<uint32_t>(ctx->r31), static_cast<uint32_t>(ctx->r29));\n"
            + "            }\n"
            + "        }\n"
            + "    }\n"
            + "#endif";

    private static final String TASK_DISPATCH_PROBE =
            TASK_DISPATCH_MARKER + "\n"
            + "#if defined(__ANDROID__)\n"
            + "    {\n"
            + "        static uint32_t pavoTaskDispatchProbeLogs = 0;\n"
            + "        const uint32_t item = static_cast<uint32_t>(ctx->r4);\n"
            + "        if (item >= 0x80000000u && item <= 0x801FFFB0u && pavoTaskDispatchProbeLogs < 192u) {\n"
            + "            const uint32_t type = static_cast<uint32_t>(MEM_READ16(ctx, static_cast<int32_t>(item + 4u)));\n"
            + "            const bool validType = type >= 2u && type < 32u;\n"
            + "            const uint32_t tableAddress = validType ? 0x80010170u + ((type - 2u) << 2) : 0u;\n"
            + "            const uint32_t tableTarget = validType ? static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(tableAddress))) : 0u;\n"
            + "            fmt::print(stderr, \"[CrashTaskDispatch] n={} item=0x{:08X} type=0x{:04X} table=0x{:08X} target=0x{:08X} r5=0x{:08X} r18=0x{:08X} dst=0x{:08X} sector=0x{:04X} status=0x{:04X} size20=0x{:08X} count28=0x{:08X} data16=0x{:08X} next36=0x{:08X} ra=0x{:08X} sp=0x{:08X}\\n\",\n"
            + "                       ++pavoTaskDispatchProbeLogs, item, type, tableAddress, tableTarget,\n"
            + "                       static_cast<uint32_t>(ctx->r5), static_cast<uint32_t>(ctx->r18),\n"
            + "                       static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(item))),\n"
            + "                       static_cast<uint32_t>(MEM_READ16(ctx, static_cast<int32_t>(item + 12u))),\n"
            + "                       static_cast<uint32_t>(MEM_READ16(ctx, static_cast<int32_t>(item + 14u))),\n"
            + "                       static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(item + 20u))),\n"
            + "                       static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(item + 28u))),\n"
            + "                       static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(item + 16u))),\n"
            + "                       static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(item + 36u))),\n"
            + "                       static_cast<uint32_t>(ctx->r31), static_cast<uint32_t>(ctx->r29));\n"
            + "        }\n"
            + "    }\n"
            + "#endif";

    private static final String TASK_SCHEDULER_PROBE =
            TASK_SCHEDULER_MARKER + "\n"
            + "#if defined(__ANDROID__)\n"
            + "    {\n"
            + "        static uint32_t pavoTaskScheduleProbeLogs = 0;\n"
            + "        const uint32_t item = static_cast<uint32_t>(ctx->r4);\n"
            + "        if (item >= 0x8005C554u && item <= 0x8005C898u &&\n"
            + "            ((item - 0x8005C554u) % 44u) == 0u) {\n"
            + "            const uint32_t type = static_cast<uint32_t>(MEM_READ16(ctx, static_cast<int32_t>(item + 4u)));\n"
            + "            if ((type == 3u || type == 0x0Du) && pavoTaskScheduleProbeLogs < 256u) {\n"
            + "                const uint32_t destination = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(item)));\n"
            + "                const uint32_t sector = static_cast<uint32_t>(MEM_READ16(ctx, static_cast<int32_t>(item + 12u)));\n"
            + "                const uint32_t status = static_cast<uint32_t>(MEM_READ16(ctx, static_cast<int32_t>(item + 14u)));\n"
            + "                const uint32_t count28 = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(item + 28u)));\n"
            + "                const uint32_t next36 = static_cast<uint32_t>(MEM_READ32(ctx, static_cast<int32_t>(item + 36u)));\n"
            + "                fmt::print(stderr, \"[CrashTaskSchedule] n={} item=0x{:08X} type=0x{:04X} dst=0x{:08X} src=0x{:08X} sector=0x{:04X} status=0x{:04X} count28=0x{:08X} next36=0x{:08X} mode=0x{:08X} ra=0x{:08X} sp=0x{:08X}\\n\",\n"
            + "                           ++pavoTaskScheduleProbeLogs, item, type, destination,\n"
            + "                           destination + (sector << 11), sector, status, count28, next36,\n"
            + "                           static_cast<uint32_t>(ctx->r5), static_cast<uint32_t>(ctx->r31),\n"
            + "                           static_cast<uint32_t>(ctx->r29));\n"
            + "            }\n"
            + "        }\n"
            + "    }\n"
            + "#endif";

    private Crash1TaskQueueProbePatcher() { }

    /** Returns null when both probes are absent and safe to add, or already complete. */
    public static String validate(File generatedCpp) {
        if (generatedCpp == null || !generatedCpp.isFile() || generatedCpp.length() == 0) {
            return "generated recompiled_out.cpp is missing or empty";
        }
        final String source;
        try {
            source = readText(generatedCpp);
        } catch (IOException error) {
            return "could not inspect task-queue probe source: " + error.getMessage();
        }

        int handlerCount = count(source, TASK_HANDLER_SIGNATURE);
        int schedulerCount = count(source, TASK_SCHEDULER_SIGNATURE);
        int handlerMarkerCount = count(source, TASK_HANDLER_MARKER);
        int schedulerMarkerCount = count(source, TASK_SCHEDULER_MARKER);
        int dispatchMarkerCount = count(source, TASK_DISPATCH_MARKER);
        if (handlerMarkerCount == 1 && schedulerMarkerCount == 1
                && (dispatchMarkerCount == 0 || dispatchMarkerCount == 1)) {
            if (handlerCount == 1 && schedulerCount == 1
                    && source.contains("[CrashTaskEntry]")
                    && source.contains("[CrashTaskSchedule]")
                    && (dispatchMarkerCount == 0 || source.contains("[CrashTaskDispatch]"))) return null;
            return "task-queue probe markers exist but their functions or log statements are incomplete";
        }
        if (handlerMarkerCount != 0 || schedulerMarkerCount != 0 || dispatchMarkerCount != 0) {
            return "generated C++ contains a partial or duplicate task-queue probe";
        }
        if (handlerCount != 1 || schedulerCount != 1) {
            return "expected exactly one func_80013B30 and func_80013D48 definition for task-queue probes";
        }
        if (!source.contains("#include <fmt/format.h>")
                || !source.contains("#include <runtime/ps1_runtime_macros.h>")) {
            return "generated C++ is missing fmt or PS1 runtime macro includes";
        }
        return null;
    }

    /** Returns null on success; uses an atomic replacement and verifies the result. */
    public static String apply(File generatedCpp) {
        String validation = validate(generatedCpp);
        if (validation != null) return validation;
        try {
            String source = readText(generatedCpp);
            String patched = source;
            if (count(source, TASK_HANDLER_MARKER) == 0) {
                patched = replaceOnce(patched, TASK_HANDLER_SIGNATURE,
                        TASK_HANDLER_SIGNATURE + "\n" + TASK_HANDLER_PROBE);
                if (patched == null) return "could not insert the func_80013B30 task-entry probe";
            }
            if (count(patched, TASK_SCHEDULER_MARKER) == 0) {
                patched = replaceOnce(patched, TASK_SCHEDULER_SIGNATURE,
                        TASK_SCHEDULER_SIGNATURE + "\n" + TASK_SCHEDULER_PROBE);
                if (patched == null) return "could not insert the func_80013D48 task-scheduler probe";
            }
            if (count(patched, TASK_DISPATCH_MARKER) == 0) {
                patched = replaceOnce(patched, TASK_DISPATCH_LABEL,
                        TASK_DISPATCH_PROBE + "\n" + TASK_DISPATCH_LABEL);
                if (patched == null) return "could not insert the func_80013D48 indirect-dispatch probe";
            }

            File parent = generatedCpp.getParentFile();
            if (parent == null) return "generated C++ has no parent directory";
            File temporary = new File(parent, generatedCpp.getName() + ".pavo-task-probe.tmp");
            File backup = new File(parent, generatedCpp.getName() + ".pavo-task-probe.previous");
            if (temporary.exists() || backup.exists()) {
                return "a previous task-queue probe staging file already exists";
            }
            writeText(temporary, patched);
            String postWriteValidation = validate(temporary);
            if (postWriteValidation != null) {
                temporary.delete();
                return "task-queue probe source failed post-write verification: " + postWriteValidation;
            }
            if (!generatedCpp.renameTo(backup)) {
                temporary.delete();
                return "could not preserve original generated C++ before task-queue probe commit";
            }
            if (!temporary.renameTo(generatedCpp)) {
                if (!backup.renameTo(generatedCpp)) {
                    return "task-queue probe commit failed and original source remains in " + backup.getName();
                }
                temporary.delete();
                return "could not commit task-queue probes; original source was restored";
            }
            if (!backup.delete()) {
                generatedCpp.delete();
                if (!backup.renameTo(generatedCpp)) {
                    return "task-queue probe backup could not be removed or restored: " + backup.getName();
                }
                return "could not remove task-queue probe backup; original source was restored";
            }
            return null;
        } catch (IOException error) {
            return "could not patch task-queue probes: " + error.getMessage();
        }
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
