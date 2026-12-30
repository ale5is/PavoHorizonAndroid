#!/usr/bin/env python3
"""TDD and idempotence tests for Android 5 API-22/GLES2 packaging adaptation."""
import importlib.util
from pathlib import Path
import tempfile

SCRIPT = Path(__file__).resolve().parents[1] / "patches/horizon-078/android5-packaging.py"
SPEC = importlib.util.spec_from_file_location("android5_packaging", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def fixture(root: Path) -> None:
    (root / "packaging/android").mkdir(parents=True)
    (root / "tools").mkdir()
    (root / "packaging/android/build.gradle").write_text(
        "minSdk providers.gradleProperty('minSdk').getOrElse('28').toInteger()\n", encoding="utf-8")
    (root / "packaging/android/AndroidManifest.xml").write_text(
        '<manifest><uses-feature android:glEsVersion="0x00030000" android:required="true"/>'
        '<application android:label="Horizon Android"/></manifest>\n', encoding="utf-8")
    (root / "tools/android_build.py").write_text(
        """def generated_engine_file(name):
    return name.endswith('.json')

def engine_data(public=False):
    resources = ROOT / '.local/horizon-client' / '26.3'
    files = list(resources.iterdir())
    if public:
        files = [p for p in files if generated_engine_file(p.relative_to(resources).as_posix())]

parser.add_argument('--public', action='store_true', help='Distribution APK: generated tables only; original resources download from Mojang')
legacy = True
    min_sdk = 22 if args.abi == 'armeabi-v7a' else (27 if legacy else 28)
    features = ['--no-default-features', '--features', 'audio,android5-low-memory'] if args.abi == 'armeabi-v7a' else (['--no-default-features', '--features', 'audio'] if legacy else [])
    if args.abi == 'armeabi-v7a':
        cxx_runtime = ndk / 'sysroot/usr/lib/arm-linux-androideabi/libc++_shared.so'
        if not cxx_runtime.is_file():
            raise FileNotFoundError(f'Android NDK ARMv7 C++ runtime not found: {cxx_runtime}')
        shutil.copyfile(cxx_runtime, staging / 'libc++_shared.so')
    assets = ROOT / '.local/android/gradle-assets'
    if args.public:
        (assets / 'bedrock-controls.zip').unlink(missing_ok=True)
""", encoding="utf-8")


def run() -> None:
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        fixture(root)
        MODULE.apply(root)
        expected = {
            "packaging/android/build.gradle": "getOrElse('22').toInteger()",
            "packaging/android/AndroidManifest.xml": 'glEsVersion="0x00020000"',
            "tools/android_build.py": "min_sdk = 22 if legacy else 28",
        }
        for name, marker in expected.items():
            assert marker in (root / name).read_text(encoding="utf-8"), name
        builder = (root / "tools/android_build.py").read_text(encoding="utf-8")
        assert "libc++_shared.so" in builder, "ABI-matched C++ runtime is not packaged"
        assert "cxx_runtime_dir" in builder, "ABI-to-runtime directory mapping is missing"
        assert builder.count("shutil.copyfile(cxx_runtime, staging / 'libc++_shared.so')") == 1, "C++ runtime is copied more than once"
        assert "Android NDK ARMv7 C++ runtime not found" not in builder, "obsolete ARMv7-only runtime copy remains"
        assert "audio,android5-low-memory" in builder and "if legacy else []" in builder, "x86 and ARMv7 must both use the low-memory Android feature"
        assert "args.abi == 'armeabi-v7a'" not in builder, "ARMv7-only feature gate must be removed for the x86 API-22 emulator"
        assert "parser.add_argument('--public', action='store_true'" in builder, "public APK build mode must remain available"
        assert "generated_engine_file(p.relative_to(resources).as_posix())" in builder, "public APK must bundle generated engine tables only"
        assert "original resources download from Mojang" in builder, "public APK must retain the official-resource download policy"
        assert "(assets / 'bedrock-controls.zip').unlink(missing_ok=True)" in builder, "public APK must exclude non-public Bedrock controls"
        snapshot = {name: (root / name).read_bytes() for name in expected}
        MODULE.apply(root)
        assert snapshot == {name: (root / name).read_bytes() for name in expected}, "patch is not idempotent"

    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        fixture(root)
        path = root / "packaging/android/AndroidManifest.xml"
        path.write_text(path.read_text().replace('0x00030000', '0x00010000'), encoding="utf-8")
        try:
            MODULE.apply(root)
        except SystemExit:
            pass
        else:
            raise AssertionError("unknown GLES manifest must fail closed")

    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        fixture(root)
        builder = root / "tools/android_build.py"
        builder.write_text(
            builder.read_text(encoding="utf-8").replace(
                "min_sdk = 22 if args.abi == 'armeabi-v7a' else (27 if legacy else 28)",
                "min_sdk = 27 if legacy else 28",
            ),
            encoding="utf-8",
        )
        MODULE.apply(root)
        assert "min_sdk = 22 if legacy else 28" in builder.read_text(encoding="utf-8"), "pristine NDK API floor was not normalized"

    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        fixture(root)
        builder = root / "tools/android_build.py"
        builder.write_text(
            builder.read_text(encoding="utf-8").replace(
                "min_sdk = 22 if args.abi == 'armeabi-v7a' else (27 if legacy else 28)",
                "min_sdk = 23 if legacy else 28",
            ),
            encoding="utf-8",
        )
        try:
            MODULE.apply(root)
        except SystemExit:
            pass
        else:
            raise AssertionError("unknown NDK API floor must fail closed")

    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        fixture(root)
        builder = root / "tools/android_build.py"
        builder.write_text(
            builder.read_text(encoding="utf-8").replace(
                "parser.add_argument('--public', action='store_true', help='Distribution APK: generated tables only; original resources download from Mojang')\n",
                "",
            ),
            encoding="utf-8",
        )
        try:
            MODULE.apply(root)
        except SystemExit:
            pass
        else:
            raise AssertionError("public APK resource-policy guard must fail closed when --public is missing")


if __name__ == "__main__":
    run()
    print("Android 5 packaging patcher TDD, idempotence and conflict rejection: PASS")
