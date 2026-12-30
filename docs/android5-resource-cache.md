# Minecraft 26.3 resource transfer for Android 5

PavoHorizon Android 5 accepts a local resource-cache ZIP so the Philips QM152E does not need to download the Minecraft client or its asset objects. The archive is generated on the PC from Mojang's pinned official endpoints and is never part of the public GitHub build.

## Prepare the ZIP on Windows

From the repository root, run:

```powershell
python tools/android_download_minecraft_cache.py
```

The tool verifies the pinned Minecraft 26.3 version metadata, client JAR, asset index, and every SHA-1-addressed object. It writes:

- `builds/pavohorizon-android5/minecraft-26.3-cache.zip`
- `builds/pavohorizon-android5/minecraft-26.3-cache.zip.sha256`

The ZIP contains only `version.json`, `asset-index.json`, `client.jar`, and `objects/<sha1>` entries. It is a local file; do not commit or upload it to GitHub.

## Transfer and import on the TV

1. Prefer copying `minecraft-26.3-cache.zip` to a USB drive. The TV has to hold the expanded cache in private storage while the ZIP is still present on the selected storage. If you put the ZIP in the TV's internal Downloads folder instead, leave about 1 GB free for the archive and its extracted contents.
2. Open PavoHorizon and choose **Import resources** on the launcher screen.
3. In Android Files, select `minecraft-26.3-cache.zip`. Keep the app open until it reports that all objects were verified.
4. After the success notice, choose **Prepare offline** (the launcher button changes after import). The imported manifest, client, index, and objects are reused; the installer does not need Mojang metadata or resource downloads when the imported cache is intact.

The importer writes into the app-private persistent installer cache. It rejects incomplete archives, unexpected paths, symlinks, wrong sizes, and SHA-1 mismatches. It activates the new cache only after validation succeeds; a failed or cancelled import leaves the previous cache intact. It does not delete worlds, saves, settings, or other app data.

The installer uses same-filesystem hard links for cached assets where Android permits them, avoiding a second full copy of the asset object store. If a cache file is later missing or corrupted, installation fails or uses the normal official download fallback rather than trusting invalid data.

The archive is about 443 MB and expands to roughly 530 MB. USB is recommended so the compressed ZIP does not consume internal space during extraction. Keep at least 1 GB free on `/data` for the import and allow additional space for the final prepared resources and existing worlds. The last read-only check of the test Philips QM152E showed only 304 MB free, so free internal space before attempting the import.
