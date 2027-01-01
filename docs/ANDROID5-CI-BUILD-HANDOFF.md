# Android 5 API-22 build and diagnostics handoff

## CI patch ordering

The generated Horizon checkout is intentionally modified by earlier CI patchers before the Play-error diagnostics patch runs. The diagnostics patcher stages that disposable generated checkout and applies its pinned-source patch with Git's three-way merge, so independent prior changes are retained and real conflicts still fail the job.

## Requested ARMv7 APK validation

The GitHub Actions workflow uses the commit marker `[android5-apk-validation]` to enable the public ARMv7/API-22 APK path. APK packaging remains gated by the live GLES2 source-readiness check. A successful APK artifact includes:
- ARMv7 APK and SHA-256
- APK metadata validation output
- build information and exact source/repository revisions

The build does not imply a successful launch on the Philips TV or entry into a Minecraft world.

## Compact log handoff

When reporting the result, provide only:
- workflow run URL and final conclusion
- failed step name, if any, with the first actionable error
- APK artifact name, size, SHA-256, minSdk, and ABI if produced
- source commit and pinned Horizon revision
- whether emulator/device/world-entry tests actually ran

Keep the full raw job logs in GitHub Actions; do not paste them into chat.