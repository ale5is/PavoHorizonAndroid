package org.libsdl.app;

import android.app.ActivityManager;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentValues;
import android.content.DialogInterface;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.os.Debug;
import android.os.Process;
import android.os.SystemClock;
import android.os.StatFs;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.view.Display;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.util.DisplayMetrics;
import android.widget.FrameLayout;
import android.widget.RelativeLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.FileInputStream;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.zip.GZIPOutputStream;

/**
 * Android-only diagnostics overlay. It is a Java view above SDL's SurfaceView,
 * so it remains interactive when the game's GLES2 surface is black or broken.
 */
final class Crash1Diagnostics {
    private static final int MAX_RUNTIME_LOG = 16 * 1024 * 1024;
    private static final int MAX_OTHER_LOG = 256 * 1024;
    private static final int MAX_PERFORMANCE_LOG = 2 * 1024 * 1024;
    private static final String REPORT_NAME = "Crash1-diagnostics-latest.txt";
    private static final String COMPRESSED_REPORT_NAME = "Crash1-diagnostics-latest.gz.b64";
    private static final String PERFORMANCE_LOG_NAME = "Crash1-performance.log";
    private static final long COMPRESSED_SAVE_INTERVAL_MS = 30000L;

    private final Crash1Activity activity;
    private final File gameRoot;
    private final File runtimeLog;
    private final File runtimeMarker;
    private final File performanceLog;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final TextView liveText;
    private final TextView perfText;
    private long previousCpuTimeMs = -1L;
    private long previousWallTimeMs = -1L;
    private long lastPerfFrameCount = -1L;
    private long lastPerfUpdateElapsedMs;
    private long lastCompressedSaveElapsedMs;
    private long lastAutoExportElapsedMs;
    private long performanceSampleCount;
    private String lastPerfFps = "--";
    private AlertDialog dialog;
    private boolean destroyed;

    private final Runnable perfRefresh = new Runnable() {
        @Override public void run() {
            if (destroyed) return;
            updatePerfOverlay();
            long now = SystemClock.elapsedRealtime();
            if (now - lastAutoExportElapsedMs >= COMPRESSED_SAVE_INTERVAL_MS) {
                String report = buildReport();
                writePrivate(report);
                writeCompressedPrivate(report);
                exportDownloads(report);
                exportCompressedDownloads(report);
                lastAutoExportElapsedMs = now;
                lastCompressedSaveElapsedMs = now;
            }
            handler.postDelayed(this, 1000L);
        }
    };

    private final Runnable refresh = new Runnable() {
        @Override public void run() {
            if (destroyed || dialog == null || !dialog.isShowing()) return;
            String report = buildReport();
            liveText.setText(report);
            writePrivate(report);
            long now = SystemClock.elapsedRealtime();
            if (now - lastCompressedSaveElapsedMs >= COMPRESSED_SAVE_INTERVAL_MS) {
                writeCompressedPrivate(report);
                lastCompressedSaveElapsedMs = now;
            }
            handler.postDelayed(this, 3000L);
        }
    };

    static Crash1Diagnostics attach(Crash1Activity activity, ViewGroup root) {
        Crash1Diagnostics diagnostics = new Crash1Diagnostics(activity);
        TextView button = new TextView(activity);
        button.setText("LOG");
        button.setTextColor(0xFFFFFFFF);
        button.setTextSize(12.0f);
        button.setGravity(Gravity.CENTER);
        button.setPadding(dp(activity, 16), dp(activity, 9), dp(activity, 16), dp(activity, 9));
        button.setBackgroundColor(0xDD17212B);
        button.setContentDescription("Open Crash 1 live diagnostic log");
        button.setFocusable(true);
        button.setClickable(true);
        button.setElevation(dp(activity, 8));
        ViewGroup.LayoutParams params;
        if (root instanceof RelativeLayout) {
            RelativeLayout.LayoutParams relative = new RelativeLayout.LayoutParams(
                    RelativeLayout.LayoutParams.WRAP_CONTENT,
                    RelativeLayout.LayoutParams.WRAP_CONTENT);
            relative.addRule(RelativeLayout.ALIGN_PARENT_TOP);
            relative.addRule(RelativeLayout.ALIGN_PARENT_RIGHT);
            relative.setMargins(0, dp(activity, 8), dp(activity, 8), 0);
            params = relative;
        } else if (root instanceof FrameLayout) {
            FrameLayout.LayoutParams frame = new FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.WRAP_CONTENT,
                    FrameLayout.LayoutParams.WRAP_CONTENT,
                    Gravity.TOP | Gravity.RIGHT);
            frame.setMargins(0, dp(activity, 8), dp(activity, 8), 0);
            params = frame;
        } else {
            params = new ViewGroup.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT);
        }
        root.addView(button, params);
        button.bringToFront();
        button.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View view) { diagnostics.openPanel(); }
        });

        TextView hud = diagnostics.perfText;
        ViewGroup.LayoutParams hudParams;
        if (root instanceof RelativeLayout) {
            RelativeLayout.LayoutParams relative = new RelativeLayout.LayoutParams(
                    RelativeLayout.LayoutParams.WRAP_CONTENT,
                    RelativeLayout.LayoutParams.WRAP_CONTENT);
            relative.addRule(RelativeLayout.ALIGN_PARENT_TOP);
            relative.addRule(RelativeLayout.ALIGN_PARENT_LEFT);
            relative.setMargins(dp(activity, 8), dp(activity, 8), 0, 0);
            hudParams = relative;
        } else if (root instanceof FrameLayout) {
            FrameLayout.LayoutParams frame = new FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.WRAP_CONTENT,
                    FrameLayout.LayoutParams.WRAP_CONTENT,
                    Gravity.TOP | Gravity.LEFT);
            frame.setMargins(dp(activity, 8), dp(activity, 8), 0, 0);
            hudParams = frame;
        } else {
            hudParams = new ViewGroup.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT);
        }
        root.addView(hud, hudParams);
        hud.bringToFront();
        button.bringToFront();
        diagnostics.lastPerfUpdateElapsedMs = SystemClock.elapsedRealtime();
        diagnostics.handler.post(diagnostics.perfRefresh);

        String initial = diagnostics.buildReport();
        diagnostics.writePrivate(initial);
        diagnostics.writeCompressedPrivate(initial);
        diagnostics.lastCompressedSaveElapsedMs = SystemClock.elapsedRealtime();
        diagnostics.lastAutoExportElapsedMs = diagnostics.lastCompressedSaveElapsedMs;
        diagnostics.exportDownloads(initial);
        diagnostics.exportCompressedDownloads(initial);
        return diagnostics;
    }

    private Crash1Diagnostics(Crash1Activity activity) {
        this.activity = activity;
        this.gameRoot = new File(new File(activity.getFilesDir(), "Pavo"), "Crash1");
        this.runtimeLog = new File(gameRoot, "Crash1-runtime.log");
        this.runtimeMarker = new File(gameRoot, "RUNTIME-IN-PROGRESS.txt");
        this.performanceLog = new File(gameRoot, PERFORMANCE_LOG_NAME);
        this.liveText = new TextView(activity);
        this.liveText.setTextSize(11.0f);
        this.liveText.setTextColor(0xFFE8EDF2);
        this.liveText.setBackgroundColor(0xFF101820);
        this.liveText.setTextIsSelectable(true);
        this.liveText.setPadding(dp(activity, 12), dp(activity, 10), dp(activity, 12), dp(activity, 10));

        this.perfText = new TextView(activity);
        this.perfText.setText("FPS --   RAM -- MB   CPU --%");
        this.perfText.setTextSize(10.0f);
        this.perfText.setTextColor(0xFFFFFFFF);
        this.perfText.setBackgroundColor(0xCC101820);
        this.perfText.setPadding(dp(activity, 7), dp(activity, 5), dp(activity, 7), dp(activity, 5));
        this.perfText.setSingleLine(true);
        this.perfText.setClickable(false);
        this.perfText.setFocusable(false);
    }

    private void updatePerfOverlay() {
        final long wallNow = SystemClock.elapsedRealtime();
        final long cpuNow = Process.getElapsedCpuTime();
        String cpuLabel = "--";
        if (previousWallTimeMs >= 0L && previousCpuTimeMs >= 0L) {
            long wallDelta = wallNow - previousWallTimeMs;
            long cpuDelta = cpuNow - previousCpuTimeMs;
            if (wallDelta > 0L && cpuDelta >= 0L) {
                int cores = Math.max(1, Runtime.getRuntime().availableProcessors());
                double percent = (cpuDelta * 100.0) / (wallDelta * cores);
                cpuLabel = String.valueOf(Math.max(0, Math.min(100,
                        (int)Math.round(percent))));
            }
        }
        previousWallTimeMs = wallNow;
        previousCpuTimeMs = cpuNow;

        String ramLabel = "--";
        long pssMb = -1L;
        try {
            Debug.MemoryInfo memory = new Debug.MemoryInfo();
            Debug.getMemoryInfo(memory);
            pssMb = Math.max(0L, memory.getTotalPss() / 1024L);
            ramLabel = String.valueOf(pssMb);
        } catch (Exception ignored) { }

        String fpsLabel = readPresentedFps(wallNow);
        perfText.setText("FPS " + fpsLabel + "   RAM " + ramLabel + " MB   CPU " + cpuLabel + "%");
        appendPerformanceSample(wallNow, fpsLabel, cpuLabel, pssMb);
    }

    private void appendPerformanceSample(long elapsedMs, String fps, String cpu, long pssMb) {
        ActivityManager.MemoryInfo systemMemory = new ActivityManager.MemoryInfo();
        long availableMb = -1L;
        long totalMb = -1L;
        try {
            ActivityManager manager = (ActivityManager)activity.getSystemService(Crash1Activity.ACTIVITY_SERVICE);
            if (manager != null) {
                manager.getMemoryInfo(systemMemory);
                availableMb = systemMemory.availMem / (1024L * 1024L);
                totalMb = systemMemory.totalMem / (1024L * 1024L);
            }
        } catch (Exception ignored) { }

        String sample = new java.util.Date().toString()
                + " elapsed_ms=" + elapsedMs
                + " fps=" + fps
                + " cpu_percent=" + cpu
                + " process_pss_mb=" + pssMb
                + " system_ram_available_mb=" + availableMb
                + " system_ram_total_mb=" + totalMb
                + " java_heap_used_mb=" + ((Runtime.getRuntime().totalMemory() - Runtime.getRuntime().freeMemory()) / (1024L * 1024L))
                + " pid=" + Process.myPid() + "\n";
        byte[] bytes = sample.getBytes(StandardCharsets.UTF_8);
        try {
            if (!gameRoot.isDirectory() && !gameRoot.mkdirs()) return;
            if (performanceLog.length() + bytes.length > MAX_PERFORMANCE_LOG) {
                File previous = new File(gameRoot, PERFORMANCE_LOG_NAME + ".previous");
                if (previous.exists() && !previous.delete()) return;
                if (performanceLog.exists() && !performanceLog.renameTo(previous)) return;
            }
            try (FileOutputStream output = new FileOutputStream(performanceLog, true)) {
                output.write(bytes);
                output.flush();
                if ((++performanceSampleCount % 5L) == 0L) output.getFD().sync();
            }
        } catch (Exception ignored) { }
    }

    private String readPresentedFps(long now) {
        File sourceLog = runtimeLog.isFile()
                ? runtimeLog : new File(activity.getFilesDir(), "Crash1-runtime.log");
        if (sourceLog.isFile()) {
            try (RandomAccessFile input = new RandomAccessFile(sourceLog, "r")) {
                long length = input.length();
                int count = (int)Math.min(262144L, length);
                byte[] bytes = new byte[count];
                input.seek(length - count);
                input.readFully(bytes);
                String tail = new String(bytes, StandardCharsets.UTF_8);
                int marker = tail.lastIndexOf("[PavoPerf] ");
                if (marker >= 0) {
                    int end = tail.indexOf('\n', marker);
                    String line = end >= 0 ? tail.substring(marker, end) : tail.substring(marker);
                    long frames = parseLongField(line, "frames_total=", -1L);
                    String fps = parseStringField(line, "fps=");
                    if (frames >= 0L && fps != null && frames != lastPerfFrameCount) {
                        lastPerfFrameCount = frames;
                        lastPerfFps = fps;
                        lastPerfUpdateElapsedMs = now;
                    }
                }
            } catch (Exception ignored) { }
        }
        if (now - lastPerfUpdateElapsedMs > 2500L) return "0.0";
        return lastPerfFps;
    }

    private static long parseLongField(String line, String key, long fallback) {
        String value = parseStringField(line, key);
        if (value == null) return fallback;
        try { return Long.parseLong(value); }
        catch (NumberFormatException ignored) { return fallback; }
    }

    private static String parseStringField(String line, String key) {
        int start = line.indexOf(key);
        if (start < 0) return null;
        start += key.length();
        int end = start;
        while (end < line.length() && !Character.isWhitespace(line.charAt(end))) end++;
        return end == start ? null : line.substring(start, end);
    }

    private static int dp(Crash1Activity activity, int value) {
        return (int)(value * activity.getResources().getDisplayMetrics().density + 0.5f);
    }

    private void openPanel() {
        if (destroyed) return;
        ViewGroup previousParent = (ViewGroup) liveText.getParent();
        if (previousParent != null) previousParent.removeView(liveText);
        ScrollView scroll = new ScrollView(activity);
        scroll.setFillViewport(true);
        scroll.addView(liveText);
        dialog = new AlertDialog.Builder(activity)
            .setTitle("Crash 1 — diagnóstico en vivo")
            .setView(scroll)
            .setPositiveButton("COPIAR COMPRIMIDO", new DialogInterface.OnClickListener() {
                @Override public void onClick(DialogInterface d, int which) { copyCompressed(); }
            })
            .setNeutralButton("GUARDAR", new DialogInterface.OnClickListener() {
                @Override public void onClick(DialogInterface d, int which) {
                    String path = exportDownloads(buildReport());
                    Toast.makeText(activity, path == null
                        ? "No se pudo guardar en Descargas; el registro sigue en almacenamiento privado."
                        : "Registro guardado en Descargas", Toast.LENGTH_LONG).show();
                }
            })
            .setNegativeButton("CERRAR", null)
            .create();
        dialog.setOnDismissListener(new DialogInterface.OnDismissListener() {
            @Override public void onDismiss(DialogInterface ignored) {
                handler.removeCallbacks(refresh);
                dialog = null;
            }
        });
        dialog.show();
        refresh.run();
    }

    private String buildReport() {
        StringBuilder out = new StringBuilder(32768);
        out.append("PAVO CRASH 1 — COMPLETE DIAGNOSTICS v2\n")
            .append("Time: ").append(new java.util.Date()).append('\n')
            .append("Android: ").append(Build.VERSION.RELEASE).append(" / API ").append(Build.VERSION.SDK_INT).append('\n')
            .append("Device: ").append(Build.MANUFACTURER).append(' ').append(Build.MODEL).append('\n')
            .append("Hardware: ").append(Build.HARDWARE).append(" / board=").append(Build.BOARD).append('\n')
            .append("ABI: ").append(Build.CPU_ABI).append('\n');
        if (Build.VERSION.SDK_INT >= 21) {
            out.append("Supported ABIs: ");
            for (String abi : Build.SUPPORTED_ABIS) out.append(abi).append(' ');
            out.append('\n');
        }
        out.append("Package: ").append(activity.getPackageName()).append('\n')
            .append("PID: ").append(Process.myPid()).append(" / CPU cores: ")
            .append(Runtime.getRuntime().availableProcessors()).append('\n')
            .append("Native session: ").append(runtimeMarker.isFile() ? "ACTIVE (marker present)" : "marker absent / session may have ended").append('\n')
            .append("Game storage: ").append(gameRoot.getAbsolutePath()).append('\n')
            .append("Java heap: used=").append((Runtime.getRuntime().totalMemory() - Runtime.getRuntime().freeMemory()) / (1024 * 1024))
            .append(" MiB max=").append(Runtime.getRuntime().maxMemory() / (1024 * 1024)).append(" MiB\n");
        appendSystemSnapshot(out);
        appendFile(out, "NATIVE RUNTIME MARKER", runtimeMarker, MAX_OTHER_LOG);
        File fallbackRuntimeLog = new File(activity.getFilesDir(), "Crash1-runtime.log");
        File activeRuntimeLog = runtimeLog.isFile() ? runtimeLog : fallbackRuntimeLog;
        appendFile(out, "NATIVE RUNTIME LOG (complete; no head/tail omission)", activeRuntimeLog, MAX_RUNTIME_LOG);
        if (runtimeLog.isFile() && fallbackRuntimeLog.isFile()
                && !runtimeLog.getAbsolutePath().equals(fallbackRuntimeLog.getAbsolutePath())) {
            appendFile(out, "NATIVE RUNTIME LOG (alternate location)", fallbackRuntimeLog, MAX_RUNTIME_LOG);
        }
        appendFile(out, "PERFORMANCE SAMPLES (FPS / process CPU / process PSS / system RAM)",
                performanceLog, MAX_PERFORMANCE_LOG);
        appendFile(out, "PERFORMANCE SAMPLES (previous segment)",
                new File(gameRoot, PERFORMANCE_LOG_NAME + ".previous"), MAX_PERFORMANCE_LOG);
        appendFile(out, "BUILD STAGE", new File(gameRoot, "BUILD-IN-PROGRESS.txt"), MAX_OTHER_LOG);
        appendFile(out, "ANALYZER LOG", new File(new File(gameRoot, "generated"), "analyzer.log"), MAX_OTHER_LOG);
        appendFile(out, "ANALYZER LOG (current attempt)", new File(new File(gameRoot, "generated.importing"), "analyzer.log"), MAX_OTHER_LOG);
        appendFile(out, "RECOMPILER LOG", new File(new File(gameRoot, "generated"), "recompiler.log"), MAX_OTHER_LOG);
        appendFile(out, "RECOMPILER LOG (current attempt)", new File(new File(gameRoot, "generated.importing"), "recompiler.log"), MAX_OTHER_LOG);
        appendFile(out, "MODULE COMPILER LOG", new File(gameRoot, "compiler.log"), MAX_OTHER_LOG);
        appendFile(out, "COMPILER SMOKE LOG", new File(new File(new File(activity.getFilesDir(), "crash1-compiler"), "smoke"), "compile.log"), MAX_OTHER_LOG);
        appendFileMetadata(out, "GENERATED GAME CONFIG (metadata only)", new File(gameRoot, "game.toml"));
        out.append("\nPrivacy: BIN/CUE, disc sectors, extracted executable, generated game C++, BIOS and saves are excluded.\n");
        out.append("Native log retention: complete up to ").append(MAX_RUNTIME_LOG).append(" bytes; any cap is stated explicitly.\n");
        return out.toString();
    }

    private void appendSystemSnapshot(StringBuilder out) {
        try {
            ActivityManager manager = (ActivityManager)activity.getSystemService(Crash1Activity.ACTIVITY_SERVICE);
            ActivityManager.MemoryInfo info = new ActivityManager.MemoryInfo();
            if (manager != null) manager.getMemoryInfo(info);
            out.append("System RAM: total=").append(info.totalMem / (1024 * 1024))
                .append(" MiB available=").append(info.availMem / (1024 * 1024))
                .append(" MiB low=").append(info.lowMemory).append('\n');
        } catch (Exception error) {
            out.append("System RAM: unavailable (").append(error.toString()).append(")\n");
        }
        try {
            StatFs storage = new StatFs(gameRoot.getAbsolutePath());
            out.append("Game storage: available=").append(storage.getAvailableBytes() / (1024 * 1024))
                .append(" MiB total=").append(storage.getTotalBytes() / (1024 * 1024)).append(" MiB\n");
        } catch (Exception error) {
            out.append("Game storage stats: unavailable (").append(error.toString()).append(")\n");
        }
        try {
            WindowManager manager = (WindowManager)activity.getSystemService(Crash1Activity.WINDOW_SERVICE);
            Display display = manager == null ? null : manager.getDefaultDisplay();
            DisplayMetrics metrics = new DisplayMetrics();
            if (display != null) {
                display.getRealMetrics(metrics);
                out.append("Display: ").append(metrics.widthPixels).append('x').append(metrics.heightPixels)
                    .append(" density=").append(metrics.density).append(" dpi=").append(metrics.densityDpi)
                    .append(" refresh=").append(display.getRefreshRate()).append(" Hz\n");
            }
        } catch (Exception error) {
            out.append("Display stats: unavailable (").append(error.toString()).append(")\n");
        }
    }

    private void appendFileMetadata(StringBuilder out, String title, File file) {
        if (file == null || !file.isFile()) {
            out.append("\n=== ").append(title).append(" ===\nnot present\n");
            return;
        }
        out.append("\n=== ").append(title).append(" ===\n")
            .append("path=").append(file.getAbsolutePath())
            .append(" bytes=").append(file.length())
            .append(" modified=").append(file.lastModified()).append('\n');
    }

    private String sha256(File file) {
        try (FileInputStream input = new FileInputStream(file)) {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] buffer = new byte[32768];
            int count;
            while ((count = input.read(buffer)) != -1) digest.update(buffer, 0, count);
            StringBuilder hex = new StringBuilder(64);
            for (byte value : digest.digest()) {
                hex.append(String.format(java.util.Locale.ROOT, "%02x", value & 0xff));
            }
            return hex.toString();
        } catch (Exception error) {
            return "unavailable:" + error.getClass().getSimpleName();
        }
    }

    private void appendFile(StringBuilder out, String title, File file, int limit) {
        if (file == null || !file.isFile()) {
            out.append("\n=== ").append(title).append(" ===\nnot present\n");
            return;
        }
        out.append("\n=== ").append(title).append(" ===\n")
            .append("path=").append(file.getAbsolutePath())
            .append(" bytes=").append(file.length())
            .append(" modified=").append(file.lastModified())
            .append(" sha256=").append(sha256(file)).append('\n');
        try (RandomAccessFile input = new RandomAccessFile(file, "r")) {
            long length = input.length();
            if (length <= limit) {
                byte[] bytes = new byte[(int)length];
                input.readFully(bytes);
                out.append(new String(bytes, StandardCharsets.UTF_8)).append('\n');
            } else {
                int headSize = Math.min(64 * 1024, limit / 4);
                int tailSize = limit - headSize;
                byte[] head = new byte[headSize];
                input.seek(0L);
                input.readFully(head);
                out.append(new String(head, StandardCharsets.UTF_8))
                    .append("\n[TRUNCATED: omitted ")
                    .append(length - limit).append(" bytes from the middle; head and tail retained]\n");
                byte[] tail = new byte[tailSize];
                input.seek(length - tailSize);
                input.readFully(tail);
                out.append(new String(tail, StandardCharsets.UTF_8)).append('\n');
            }
        } catch (Exception error) {
            out.append("[read failed: ").append(error.toString()).append("]\n");
        }
    }

    private void writePrivate(String report) {
        File target = new File(activity.getFilesDir(), REPORT_NAME);
        writePrivateAtomically(target, report.getBytes(StandardCharsets.UTF_8));
    }

    private void writeCompressedPrivate(String report) {
        File target = new File(activity.getFilesDir(), COMPRESSED_REPORT_NAME);
        try {
            ByteArrayOutputStream bytes = new ByteArrayOutputStream();
            try (GZIPOutputStream gzip = new GZIPOutputStream(bytes)) {
                gzip.write(report.getBytes(StandardCharsets.UTF_8));
            }
            String payload = "CRASH1LOG_GZIP_BASE64_V2\n"
                    + android.util.Base64.encodeToString(bytes.toByteArray(), android.util.Base64.NO_WRAP);
            writePrivateAtomically(target, payload.getBytes(StandardCharsets.UTF_8));
        } catch (Exception ignored) { }
    }

    private void exportCompressedDownloads(String report) {
        try {
            ByteArrayOutputStream bytes = new ByteArrayOutputStream();
            try (GZIPOutputStream gzip = new GZIPOutputStream(bytes)) {
                gzip.write(report.getBytes(StandardCharsets.UTF_8));
            }
            String payload = "CRASH1LOG_GZIP_BASE64_V2\n"
                    + android.util.Base64.encodeToString(bytes.toByteArray(), android.util.Base64.NO_WRAP);
            byte[] contents = payload.getBytes(StandardCharsets.UTF_8);
            if (Build.VERSION.SDK_INT >= 29) {
                ContentValues values = new ContentValues();
                values.put(MediaStore.Downloads.DISPLAY_NAME, COMPRESSED_REPORT_NAME);
                values.put(MediaStore.Downloads.MIME_TYPE, "text/plain");
                values.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS);
                Uri uri = activity.getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
                if (uri == null) return;
                try (java.io.OutputStream output = activity.getContentResolver().openOutputStream(uri, "w")) {
                    if (output != null) { output.write(contents); output.flush(); }
                }
                return;
            }
            File downloads = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
            if (!downloads.isDirectory() && !downloads.mkdirs()) return;
            File target = new File(downloads, COMPRESSED_REPORT_NAME);
            try (FileOutputStream output = new FileOutputStream(target)) {
                output.write(contents);
                output.getFD().sync();
            }
        } catch (Exception ignored) { }
    }

    private void writePrivateAtomically(File target, byte[] contents) {
        File temporary = new File(target.getParentFile(), target.getName() + ".writing");
        File backup = new File(target.getParentFile(), target.getName() + ".previous");
        try {
            if (backup.exists() && !target.exists() && !backup.renameTo(target)) return;
            if (backup.exists() && target.exists()) backup.delete();
            try (FileOutputStream output = new FileOutputStream(temporary)) {
                output.write(contents);
                output.getFD().sync();
            }
            if (target.exists() && !target.renameTo(backup)) {
                temporary.delete();
                return;
            }
            if (!temporary.renameTo(target)) {
                if (backup.exists()) backup.renameTo(target);
                temporary.delete();
                return;
            }
            if (backup.exists()) backup.delete();
        } catch (Exception ignored) {
            if (backup.exists() && !target.exists()) backup.renameTo(target);
            temporary.delete();
        }
    }

    private String exportDownloads(String report) {
        try {
            if (Build.VERSION.SDK_INT >= 29) {
                ContentValues values = new ContentValues();
                values.put(MediaStore.Downloads.DISPLAY_NAME, REPORT_NAME);
                values.put(MediaStore.Downloads.MIME_TYPE, "text/plain");
                values.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS);
                Uri uri = activity.getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
                if (uri == null) return null;
                try (java.io.OutputStream output = activity.getContentResolver().openOutputStream(uri, "w")) {
                    if (output == null) return null;
                    output.write(report.getBytes(StandardCharsets.UTF_8));
                    output.flush();
                }
                return "Downloads/" + REPORT_NAME;
            }
            File downloads = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
            if (!downloads.isDirectory() && !downloads.mkdirs()) return null;
            File target = new File(downloads, REPORT_NAME);
            try (FileOutputStream output = new FileOutputStream(target)) {
                output.write(report.getBytes(StandardCharsets.UTF_8));
                output.getFD().sync();
            }
            return target.getAbsolutePath();
        } catch (Exception error) {
            return null;
        }
    }

    private void copyCompressed() {
        String report = buildReport();
        try {
            ByteArrayOutputStream bytes = new ByteArrayOutputStream();
            try (GZIPOutputStream gzip = new GZIPOutputStream(bytes)) {
                gzip.write(report.getBytes(StandardCharsets.UTF_8));
            }
            writePrivate(report);
            writeCompressedPrivate(report);
            String payload = "CRASH1LOG_GZIP_BASE64_V2\n"
                    + android.util.Base64.encodeToString(bytes.toByteArray(), android.util.Base64.NO_WRAP);
            ClipboardManager clipboard = (ClipboardManager)activity.getSystemService(Crash1Activity.CLIPBOARD_SERVICE);
            if (clipboard == null) throw new IllegalStateException("Android clipboard service unavailable");
            clipboard.setPrimaryClip(ClipData.newPlainText("Crash 1 compressed diagnostics", payload));
            Toast.makeText(activity, "Registro comprimido copiado. Pegalo aquí sin modificarlo.", Toast.LENGTH_LONG).show();
        } catch (Exception error) {
            Toast.makeText(activity, "No se pudo copiar: " + error.getMessage(), Toast.LENGTH_LONG).show();
        }
    }

    void destroy() {
        if (!destroyed) {
            String report = buildReport();
            writePrivate(report);
            writeCompressedPrivate(report);
            exportDownloads(report);
            exportCompressedDownloads(report);
        }
        destroyed = true;
        handler.removeCallbacks(refresh);
        handler.removeCallbacks(perfRefresh);
        if (dialog != null && dialog.isShowing()) dialog.dismiss();
        dialog = null;
    }
}
