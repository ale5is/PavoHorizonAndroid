#!/usr/bin/env python3
"""Adapt Android packaging and remove API-26-only SAF provider linkage for Android 5/GLES2."""
from pathlib import Path
import os
import sys
import tempfile


def replace_exact(source: str, old: str, new: str, label: str) -> str:
    old_count, new_count = source.count(old), source.count(new)
    if old_count == 0 and new_count == 1:
        return source
    if old_count != 1 or new_count != 0:
        raise SystemExit(f"Expected one known old or new {label}; found old={old_count}, new={new_count}")
    return source.replace(old, new)


def remove_exact(source: str, old: str, absent_markers: tuple[str, ...], label: str) -> str:
    old_count = source.count(old)
    if old_count == 1:
        return source.replace(old, "")
    if old_count == 0 and all(marker not in source for marker in absent_markers):
        return source
    raise SystemExit(f"Expected one known old or already-removed {label}; found old={old_count}")


def insert_before_exact(source: str, anchor: str, insertion: str, label: str) -> str:
    installed = insertion + anchor
    if source.count(installed) == 1:
        return source
    if source.count(anchor) != 1 or source.count(installed) != 0:
        raise SystemExit(f"Expected one known insertion point or installed {label}")
    return source.replace(anchor, installed)


def write_atomic(path: Path, content: str) -> None:
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="",
                                     dir=path.parent, prefix=path.name + ".",
                                     suffix=".tmp", delete=False) as stream:
        stream.write(content)
        temporary = Path(stream.name)
    os.replace(temporary, path)


def apply(root: Path) -> None:
    gradle = root / "packaging/android/build.gradle"
    manifest = root / "packaging/android/AndroidManifest.xml"
    builder = root / "tools/android_build.py"
    provider = root / "packaging/android/java/dev/horizon/android/HorizonDocumentsProvider.java"
    for path in (gradle, manifest, builder, provider):
        if not path.is_file():
            raise SystemExit(f"Missing upstream Android packaging file: {path}")

    g = gradle.read_text(encoding="utf-8")
    m = manifest.read_text(encoding="utf-8")
    b = builder.read_text(encoding="utf-8")
    p = provider.read_text(encoding="utf-8")

    # DocumentsContract.Path/findDocumentPath was added in API 26 and is
    # optional for this provider's Android 5 SAF browsing contract.
    api26_path_method = """    @Override public DocumentsContract.Path findDocumentPath(String parent, String child)
            throws FileNotFoundException {
        try {
            JSONArray ids = new JSONArray(call("path", child, parent == null ? "" : parent));
            java.util.ArrayList<String> path = new java.util.ArrayList<>();
            for (int i = 0; i < ids.length(); i++) path.add(ids.getString(i));
            return new DocumentsContract.Path(parent == null ? "horizon" : null, path);
        } catch (JSONException error) { throw new FileNotFoundException("Invalid document path"); }
    }
"""
    p2 = remove_exact(
        p,
        api26_path_method,
        ("DocumentsContract.Path", "findDocumentPath("),
        "API-26-only DocumentsContract.Path override",
    )
    if "DocumentsContract.Path" in p2 or "findDocumentPath(" in p2:
        raise SystemExit("Android 5 SAF provider still references API-26-only DocumentsContract.Path")

    public_flag = "parser.add_argument('--public', action='store_true', help='Distribution APK: generated tables only; original resources download from Mojang')"
    public_generated_filter = """    if public:
        files = [p for p in files if generated_engine_file(p.relative_to(resources).as_posix())]"""
    public_controls_exclusion = """    if args.public:
        (assets / 'bedrock-controls.zip').unlink(missing_ok=True)"""
    if public_flag not in b or public_generated_filter not in b or public_controls_exclusion not in b:
        raise SystemExit(
            "Public APK resource policy changed: require generated engine tables only, official Mojang resource download, "
            "and exclusion of non-public Bedrock controls"
        )

    g2 = replace_exact(g, "getOrElse('28').toInteger()", "getOrElse('22').toInteger()", "Gradle minSdk default")
    m2 = replace_exact(m, 'android:glEsVersion="0x00030000"', 'android:glEsVersion="0x00020000"', "required GLES version")
    m2 = replace_exact(m2, 'android:label="Horizon Android"', 'android:label="PavoHorizon"', "application label")
    min_sdk_pristine = "    min_sdk = 27 if legacy else 28"
    min_sdk_android5_patch = "    min_sdk = 22 if args.abi == 'armeabi-v7a' else (27 if legacy else 28)"
    min_sdk_api22 = "    min_sdk = 22 if legacy else 28"
    if min_sdk_pristine in b:
        b2 = replace_exact(b, min_sdk_pristine, min_sdk_api22, "pristine legacy NDK compiler API floor")
    elif min_sdk_android5_patch in b:
        b2 = replace_exact(b, min_sdk_android5_patch, min_sdk_api22, "intermediate ARMv7-only NDK compiler API floor")
    elif min_sdk_api22 in b:
        b2 = b
    else:
        raise SystemExit("Expected one known pristine, Android5 ARMv7-only, or API-22 legacy NDK compiler API floor")
    feature_old = "    features = ['--no-default-features', '--features', 'audio'] if legacy else []"
    feature_new = "    features = ['--no-default-features', '--features', 'audio,android5-low-memory'] if legacy else []"
    sprite_policy_old = "    features = ['--no-default-features', '--features', 'audio,android5-low-memory'] if args.abi == 'armeabi-v7a' else (['--no-default-features', '--features', 'audio'] if legacy else [])"
    sprite_policy_new = "    features = ['--no-default-features', '--features', 'audio,android5-low-memory'] if legacy else []"
    if feature_old in b2:
        b2 = replace_exact(b2, feature_old, feature_new, "legacy ARMv7/x86 low-memory feature selection")
    elif sprite_policy_old in b2:
        b2 = replace_exact(b2, sprite_policy_old, sprite_policy_new, "ARMv7-only low-memory feature selection")
    elif feature_new in b2:
        pass
    else:
        raise SystemExit("Expected one known pristine or Android 5 sprite-policy feature selector in android_build.py")

    armv7_runtime_copy = """    if args.abi == 'armeabi-v7a':
        cxx_runtime = ndk / 'sysroot/usr/lib/arm-linux-androideabi/libc++_shared.so'
        if not cxx_runtime.is_file():
            raise FileNotFoundError(f'Android NDK ARMv7 C++ runtime not found: {cxx_runtime}')
        shutil.copyfile(cxx_runtime, staging / 'libc++_shared.so')
"""
    runtime_copy = """    cxx_runtime_dir = {
        'armeabi-v7a': 'arm-linux-androideabi',
        'x86': 'i686-linux-android',
        'arm64-v8a': 'aarch64-linux-android',
        'x86_64': 'x86_64-linux-android',
    }[args.abi]
    cxx_runtime = ndk / 'sysroot/usr/lib' / cxx_runtime_dir / 'libc++_shared.so'
    if not cxx_runtime.is_file():
        raise FileNotFoundError(cxx_runtime)
    shutil.copyfile(cxx_runtime, staging / 'libc++_shared.so')
"""
    old_runtime_count = b2.count(armv7_runtime_copy)
    new_runtime_count = b2.count(runtime_copy)
    if old_runtime_count > 1 or new_runtime_count > 1:
        raise SystemExit("ABI-matched libc++_shared staging appears more than once")
    if old_runtime_count == 1 and new_runtime_count == 1:
        # android5_patch.py installs the ARMv7-only copy first. Replace that
        # duplicate after the all-ABI mapping has already been installed.
        b2 = b2.replace(armv7_runtime_copy, "")
    elif old_runtime_count == 1:
        b2 = replace_exact(b2, armv7_runtime_copy, runtime_copy, "ARMv7-only C++ runtime staging")
    elif new_runtime_count == 0:
        b2 = insert_before_exact(
            b2,
            "    assets = ROOT / '.local/android/gradle-assets'\n",
            runtime_copy,
            "ABI-matched libc++_shared packaging",
        )

    if "0x00030000" in m2 or min_sdk_pristine in b2 or min_sdk_android5_patch in b2:
        raise SystemExit("Android 5 packaging patch did not close all API/GLES3 declarations")
    for path, before, after in (
        (gradle, g, g2),
        (manifest, m, m2),
        (builder, b, b2),
        (provider, p, p2),
    ):
        if before != after:
            write_atomic(path, after)


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: android5-packaging.py <horizon-source-root>")
    apply(Path(sys.argv[1]).resolve())
    print("Android 5 packaging: minSdk 22, GLES 2.0, PavoHorizon label, API-22-safe SAF provider, ABI-matched libc++ runtime.")


if __name__ == "__main__":
    main()
