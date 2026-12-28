# Crash 1 Android 5: shared epilogue entry at 0x80012810

The local Android 5 run reached CD-ROM reads and GPU/VSync initialization, then the native runtime reported unmapped call to 0x80012810.

The analyzer already registered the indirect CD IRQ callback at 0x8001280C. Inspection of the generated func_800126C0 showed multiple control-flow paths branching to 0x80012810, which is the shared epilogue entry after the first instruction at 0x8001280C. Registering only the callback entry left those paths without a dispatch-table entry.

The Android bootstrap now asks ps1Analyzer to add both 0x8001280C and 0x80012810, and fails closed unless both appear as recompiled functions. The generated dispatch table must contain:
- recomp_func_table[0x8001280C] = func_added_8001280C
- recomp_func_table[0x80012810] = func_added_80012810

The local validation also applies Crash1GeneratedCodePatcher to the generated C++ so the Android CD/DMA task-input overlap guard remains present.

The runtime performance patch emits [PavoPerf] from successful SDL presentation calls. Crash1Diagnostics records FPS, process CPU, PSS and available system RAM to the app-private performance log and periodically exports the diagnostic report to Downloads, including the compressed Base64 form.

Private BIN/CUE files, extracted executable, generated C++, runtime module, APK and device logs remain local test artifacts. They must not be committed or uploaded to public CI.