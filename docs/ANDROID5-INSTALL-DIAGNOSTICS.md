# Android 5 installer diagnostics and build profile

This change separates two kinds of evidence so a failed first launch does not get confused with an APK build failure.

## Runtime installer log

The Android installer emits structured `ANDROID5_INSTALL_EVENT` records into the existing diagnostic stream. The Downloads mirror keeps the same `diagnostic.log` and `current-session.json` export mechanism already present in the APK.

Per-file events record:
- cache check result (verified hit, miss, size mismatch, SHA-1 mismatch);
- file path after the existing diagnostics redaction, expected size and SHA-1;
- worker index, file index, retry number, HTTP status and official host;
- directory creation, partial-file creation, write, flush, sync, verification and atomic publication failures;
- elapsed time and bytes for successful downloads;
- original OS error through `record_operation_error`, retaining `ErrorKind`, `raw_os_error`, operation and path.

No account token or authenticated URL is emitted. Download URLs are represented by their official host only. Interrupted cache files are retained according to the existing installer policy; this patch only removes the current failed `.partial` file after a failed attempt, as the original installer already did.

## CI build profile

The ARMv7 release APK job now adds:
- `android-build-time.txt`: GNU time resource measurements;
- `build-profile.json`: commit and upstream pins, ABI/API/GLES target, runner and toolchain versions, elapsed time, peak RSS, CPU and filesystem I/O counters, APK size and SHA-256, and runner free disk after the build.

Both files are included in the existing APK artifact. They make later builds comparable; they do not claim deterministic bit-for-bit builds.

## Validation boundaries

The new patcher runs after the existing Android error-diagnostics and Downloads-mirror patchers, against the exact pinned Horizon 0.7.8 checkout. Its isolated test copies the two pinned upstream installer files, applies the patch, checks required event anchors, and verifies idempotence. The workflow then runs rustfmt on both modified Rust files before the ARMv7 APK build gate.

This is diagnostic instrumentation, not a claim that Android error 13 is already fixed. The next APK is intended to identify the precise operation if the error recurs.

## Shared library logger

The installer is part of the `horizon-client` library, not the Android NativeActivity binary. Its filesystem instrumentation therefore uses a small cross-platform library diagnostics module instead of reaching into the binary's private Android module. The library logger records the redacted final path components, operation, nested error chain, `ErrorKind` and `raw_os_error` through the global logger. On Android, that global logger is mirrored into the persistent diagnostic log; host tests compile and exercise the same module.
