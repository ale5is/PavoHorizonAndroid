#!/usr/bin/env python3
"""Add a verified SAF importer for a separately transferred Minecraft 26.3 cache."""
from pathlib import Path
import sys


def replace_once(path: Path, old: str, new: str, label: str) -> None:
    source = path.read_text(encoding="utf-8")
    old_count, new_count = source.count(old), source.count(new)
    if new_count == 1:
        return
    if old_count != 1 or new_count != 0:
        raise SystemExit(f"{label}: expected one pristine anchor or one installed block; old={old_count}, new={new_count}")
    path.write_text(source.replace(old, new, 1), encoding="utf-8")


def insert_before(path: Path, anchor: str, insertion: str, label: str) -> None:
    source = path.read_text(encoding="utf-8")
    if insertion + anchor in source:
        return
    if source.count(anchor) != 1:
        raise SystemExit(f"{label}: expected exactly one insertion anchor, found {source.count(anchor)}")
    path.write_text(source.replace(anchor, insertion + anchor, 1), encoding="utf-8")


def replace_count(path: Path, old: str, new: str, count: int, label: str) -> None:
    source = path.read_text(encoding="utf-8")
    old_count, new_count = source.count(old), source.count(new)
    if old_count == 0 and new_count == count:
        return
    if old_count != count or new_count != 0:
        raise SystemExit(f"{label}: expected {count} pristine anchors or {count} installed blocks; old={old_count}, new={new_count}")
    path.write_text(source.replace(old, new), encoding="utf-8")


def apply(root: Path) -> None:
    official = root / "crates/horizon-client/src/official_install.rs"
    documents = root / "crates/horizon-client/src/android/documents.rs"
    main = root / "crates/horizon-client/src/android_main.rs"
    pages = root / "crates/horizon-client/src/android/launcher_pages.rs"
    for path in (official, documents, main, pages):
        if not path.is_file():
            raise SystemExit(f"Missing Minecraft cache import source: {path}")

    install_anchor = "pub fn install_with_progress(home: &Path, progress: impl Fn(InstallProgress) + Sync) -> Result<()> {"
    official_source = official.read_text(encoding="utf-8")
    if official_source.count(install_anchor) != 1:
        raise SystemExit(
            "Minecraft cache importer: expected exactly one install_with_progress insertion anchor; "
            f"found {official_source.count(install_anchor)}"
        )

    replace_once(
        official,
        "    collections::HashSet,\n    fs,\n    io::{Read, Write},\n",
        "    collections::{HashMap, HashSet},\n    fs,\n    io::{Read, Seek, Write},\n",
        "Add bounded archive/index import collections and seek support",
    )
    replace_once(
        official,
        "            // Hold the verified source open throughout the copy, even if its\n            // disposable cache directory is reclaimed in the meantime.\n            std::io::copy(&mut input.open()?, &mut fs::File::create(&path)?)\n                .map_err(|error| format!(\"Could not prepare Minecraft asset {name}: {error}\"))?;\n",
        """            // Cache and prepared installation live on the same app-private filesystem.
            // Hard links avoid temporarily storing a second copy of the 400+ MiB asset cache;
            // fall back to a verified copy on providers/filesystems that reject hard links.
            if fs::hard_link(&input.path, &path).is_err() {
                std::io::copy(&mut input.open()?, &mut fs::File::create(&path)?)
                    .map_err(|error| format!("Could not prepare Minecraft asset {name}: {error}"))?;
            }
""",
        "Avoid a second full asset-cache copy during resource installation when same-filesystem hard links are available",
    )

    importer = r'''/// Import a PC-prepared Minecraft cache ZIP into the app-private installer cache.
/// The accepted archive contains pinned version.json, asset-index.json, client.jar and objects/<sha1>.
/// Every object is checked against the pinned 26.3 asset index before the cache is activated.
pub fn import_cache_archive<R: Read + Seek>(
    input: R,
    home: &Path,
    mut progress: impl FnMut(u64, u64) -> bool,
) -> Result<usize> {
    const MAX_INDEX_BYTES: u64 = 16 * 1024 * 1024;
    const MAX_FILE_BYTES: u64 = 512 * 1024 * 1024;
    const MAX_TOTAL_BYTES: u64 = 640 * 1024 * 1024;
    const MAX_OBJECTS: usize = 20_000;

    let pins: Value = serde_json::from_str(LOCK)?;
    let pins = &pins["minecraft"];
    let client_sha1 = pins["client_sha1"]
        .as_str()
        .ok_or("Pinned Minecraft client hash is missing")?;
    let manifest_sha1 = pins["manifest_sha1"]
        .as_str()
        .ok_or("Pinned Minecraft version metadata hash is missing")?;
    let mut archive = zip::ZipArchive::new(input)?;
    if archive.len() < 4 || archive.len() > MAX_OBJECTS + 3 {
        return Err("Minecraft cache archive has an invalid entry count".into());
    }

    let mut manifest_bytes = Vec::new();
    {
        let mut entry = archive.by_name("version.json")
            .map_err(|_| "Minecraft cache is missing pinned version.json metadata")?;
        if entry.is_symlink() || entry.is_dir() || entry.size() > MAX_INDEX_BYTES {
            return Err("Minecraft version metadata is not a bounded regular file".into());
        }
        entry.take(MAX_INDEX_BYTES + 1).read_to_end(&mut manifest_bytes)?;
    }
    if manifest_bytes.len() as u64 > MAX_INDEX_BYTES {
        return Err("Minecraft version metadata expanded beyond its size limit".into());
    }
    let manifest = validate_manifest(
        &manifest_bytes,
        manifest_sha1,
        horizon_core::VANILLA_VERSION,
        pins,
    )?;

    let mut index_bytes = Vec::new();
    {
        let mut entry = archive.by_name("asset-index.json")
            .map_err(|_| "Minecraft cache is missing asset-index.json")?;
        if entry.is_symlink() || entry.is_dir() || entry.size() > MAX_INDEX_BYTES {
            return Err("Minecraft asset index is not a bounded regular file".into());
        }
        entry.take(MAX_INDEX_BYTES + 1).read_to_end(&mut index_bytes)?;
    }
    if index_bytes.len() as u64 > MAX_INDEX_BYTES {
        return Err("Minecraft asset index expanded beyond its size limit".into());
    }
    let index_sha1 = hash(&index_bytes[..])?;
    let expected_index_size = manifest["assetIndex"]["size"]
        .as_u64()
        .ok_or("Pinned Minecraft metadata has no asset-index size")?;
    if index_bytes.len() as u64 != expected_index_size
        || manifest["assetIndex"]["sha1"].as_str() != Some(&index_sha1)
    {
        return Err("Minecraft asset index does not match the pinned 26.3 version metadata".into());
    }
    let index: Value = serde_json::from_slice(&index_bytes)?;
    let objects = index["objects"].as_object().ok_or("Minecraft asset index has no objects map")?;
    if objects.is_empty() || objects.len() > MAX_OBJECTS {
        return Err("Minecraft asset index object count is outside the supported limit".into());
    }
    let mut expected = HashMap::<String, u64>::new();
    let mut object_bytes = 0u64;
    for object in objects.values() {
        let digest = object["hash"].as_str().ok_or("Minecraft asset object has no SHA-1")?;
        let size = object["size"].as_u64().ok_or("Minecraft asset object has no size")?;
        if digest.len() != 40 || !digest.bytes().all(|byte| byte.is_ascii_hexdigit()) || size > MAX_FILE_BYTES {
            return Err("Minecraft asset index contains an invalid object".into());
        }
        if let Some(previous) = expected.insert(digest.to_owned(), size) {
            if previous != size {
                return Err("Minecraft asset index reuses a hash with conflicting sizes".into());
            }
        }
    }
    for size in expected.values() {
        object_bytes = object_bytes.checked_add(*size).ok_or("Minecraft cache size overflow")?;
    }
    if object_bytes > MAX_TOTAL_BYTES {
        return Err("Minecraft resource cache exceeds the import size limit".into());
    }

    let expected_client_size = manifest["downloads"]["client"]["size"]
        .as_u64()
        .ok_or("Pinned Minecraft metadata has no client size")?;
    let mut seen = HashSet::new();
    let mut client_entry = None;
    let mut total = (index_bytes.len() + manifest_bytes.len()) as u64;
    for i in 0..archive.len() {
        let entry = archive.by_index(i)?;
        let name = entry.name()?.to_owned();
        if entry.is_dir() || entry.is_symlink() {
            return Err("Minecraft cache archive must contain regular files only".into());
        }
        if name == "version.json" {
            if entry.size() != manifest_bytes.len() as u64 {
                return Err("Minecraft version metadata size changed inside the archive".into());
            }
        } else if name == "asset-index.json" {
            if entry.size() != index_bytes.len() as u64 {
                return Err("Minecraft asset index size changed inside the archive".into());
            }
        } else if name == "client.jar" {
            if client_entry.replace(i).is_some()
                || entry.size() > MAX_FILE_BYTES
                || entry.size() != expected_client_size
            {
                return Err("Minecraft cache has a duplicate or wrong-sized client.jar".into());
            }
            total = total.checked_add(entry.size()).ok_or("Minecraft cache size overflow")?;
        } else if let Some(digest) = name.strip_prefix("objects/") {
            let Some(size) = expected.get(digest) else {
                return Err("Minecraft cache contains an unindexed asset object".into());
            };
            if !seen.insert(digest.to_owned()) || entry.size() != *size {
                return Err("Minecraft cache has a duplicate or wrong-sized asset object".into());
            }
            total = total.checked_add(entry.size()).ok_or("Minecraft cache size overflow")?;
        } else {
            return Err(format!("Unexpected Minecraft cache entry: {name}").into());
        }
    }
    if client_entry.is_none() || seen.len() != expected.len() || archive.len() != expected.len() + 3 {
        return Err("Minecraft cache is incomplete; include client.jar and every indexed object".into());
    }
    if total > MAX_TOTAL_BYTES {
        return Err("Minecraft cache exceeds the total import size limit".into());
    }

    let destination = download_cache(home);
    let parent = destination.parent().ok_or("Missing Minecraft cache parent")?;
    fs::create_dir_all(parent)?;
    let parent_meta = fs::symlink_metadata(parent)?;
    if !parent_meta.is_dir() || parent_meta.file_type().is_symlink() {
        return Err("Refusing a redirected Minecraft cache directory".into());
    }
    if let Ok(meta) = fs::symlink_metadata(&destination) {
        if !meta.is_dir() || meta.file_type().is_symlink() {
            return Err("Refusing to replace a redirected Minecraft cache".into());
        }
    }
    let stamp = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)?.as_nanos();
    let stage = parent.join(format!(".{}-import-{stamp}.partial", horizon_core::VANILLA_VERSION));
    let backup = parent.join(format!(".{}-previous-{stamp}", horizon_core::VANILLA_VERSION));
    fs::create_dir(&stage)?;
    let mut done = 0u64;
    let result = (|| -> Result<()> {
        let manifest_path = stage.join("version.json");
        let mut manifest_file = fs::File::create(&manifest_path)?;
        manifest_file.write_all(&manifest_bytes)?;
        manifest_file.sync_all()?;
        let index_path = stage.join("asset-index.json");
        let mut index_file = fs::File::create(&index_path)?;
        index_file.write_all(&index_bytes)?;
        index_file.sync_all()?;
        done = (index_bytes.len() + manifest_bytes.len()) as u64;
        if !progress(done, total) {
            return Err("Minecraft resource import cancelled".into());
        }
        for i in 0..archive.len() {
            let mut entry = archive.by_index(i)?;
            let raw_name = entry.name_raw().to_vec();
            let name = String::from_utf8(raw_name).map_err(|_| "Minecraft cache entry name is not UTF-8")?;
            if name == "asset-index.json" || name == "version.json" { continue; }
            let (relative, expected_hash) = if name == "client.jar" {
                (PathBuf::from("client.jar"), client_sha1)
            } else {
                let digest = name.strip_prefix("objects/").ok_or("Unsafe Minecraft cache path")?;
                (PathBuf::from("objects").join(digest), digest)
            };
            let expected_size = entry.size();
            let output_path = stage.join(relative);
            fs::create_dir_all(output_path.parent().ok_or("Missing cache object parent")?)?;
            let mut output = fs::OpenOptions::new().write(true).create_new(true).open(&output_path)?;
            let mut digest = Sha1::new();
            let mut copied = 0u64;
            let mut buffer = [0u8; 64 * 1024];
            loop {
                let count = entry.read(&mut buffer)?;
                if count == 0 { break; }
                output.write_all(&buffer[..count])?;
                digest.update(&buffer[..count]);
                copied = copied.checked_add(count as u64).ok_or("Minecraft cache file size overflow")?;
                if copied > expected_size || copied > MAX_FILE_BYTES {
                    return Err("Minecraft cache entry expanded beyond its declared size".into());
                }
                done = done.checked_add(count as u64).ok_or("Minecraft cache progress overflow")?;
                if !progress(done, total) {
                    return Err("Minecraft resource import cancelled".into());
                }
            }
            output.sync_all()?;
            if copied != expected_size || format!("{:x}", digest.finalize()) != expected_hash {
                return Err(format!("Minecraft cache SHA-1 or size mismatch: {name}").into());
            }
        }
        Ok(())
    })();
    if let Err(error) = result {
        let _ = fs::remove_dir_all(&stage);
        return Err(error);
    }
    if backup.exists() {
        let _ = fs::remove_dir_all(&stage);
        return Err("A previous Minecraft cache transaction is still present".into());
    }
    if destination.exists() {
        if let Err(error) = fs::rename(&destination, &backup) {
            let _ = fs::remove_dir_all(&stage);
            return Err(format!("Could not preserve the previous Minecraft cache: {error}").into());
        }
    }
    if let Err(error) = fs::rename(&stage, &destination) {
        if backup.exists() { let _ = fs::rename(&backup, &destination); }
        let _ = fs::remove_dir_all(&stage);
        return Err(format!("Could not activate imported Minecraft cache: {error}").into());
    }
    if backup.exists() {
        if let Err(error) = fs::remove_dir_all(&backup) {
            log::warn!("Imported Minecraft cache is active, but the old cache backup remains at {}: {error}", backup.display());
        }
    }
    log::info!("Imported Minecraft {} cache: {} unique asset objects", horizon_core::VANILLA_VERSION, expected.len());
    Ok(expected.len())
}

'''
    insert_before(
        official,
        "pub fn install_with_progress(home: &Path, progress: impl Fn(InstallProgress) + Sync) -> Result<()> {",
        importer,
        "Install the bounded, SHA-1-verified Minecraft cache importer",
    )

    insert_before(
        official,
        "/// Import a PC-prepared Minecraft cache ZIP into the app-private installer cache.\n",
        "/// Whether a PC-imported Minecraft cache is staged for offline preparation.\npub fn imported_cache_available(home: &Path) -> bool {\n    download_cache(home).join(\"version.json\").is_file()\n}\n\n",
        "Expose imported cache presence to the launcher before installation",
    )

    replace_once(
        official,
        "    let catalog = json(CATALOG)?;",
        """    let imported_cache = cache.join("version.json").is_file();
    let manifest = if imported_cache {
        let bytes = fs::read(cache.join("version.json"))?;
        let checksum = pins["manifest_sha1"]
            .as_str()
            .ok_or("Missing pinned Minecraft version metadata hash")?;
        if hash(&bytes[..])? != checksum {
            return Err("Imported Minecraft version metadata checksum mismatch".into());
        }
        let manifest = validate_manifest(&bytes, checksum, version, pins)?;
        let index_sha1 = manifest["assetIndex"]["sha1"]
            .as_str()
            .ok_or("Imported Minecraft metadata has no asset-index SHA-1")?;
        if index_sha1.len() != 40 || !index_sha1.bytes().all(|byte| byte.is_ascii_hexdigit()) {
            return Err("Imported Minecraft metadata contains an invalid asset-index SHA-1".into());
        }
        log::info!("Using the imported Minecraft {version} metadata and resource cache; no Mojang metadata download is needed");
        manifest
    } else {
        let catalog = json(CATALOG)?;""",
        "Use pinned local metadata when the imported cache is complete, avoiding Mojang metadata requests",
    )
    replace_once(
        official,
        "    let bytes = metadata_bytes(manifest_url)?;\n    let manifest = validate_manifest(&bytes, checksum, version, pins)?;",
        "    let bytes = metadata_bytes(manifest_url)?;\n    validate_manifest(&bytes, checksum, version, pins)?\n    };",
        "Close the local/offline metadata selection branch",
    )
    replace_once(
        official,
        """    log::info!(
        "Minecraft {version}: downloading {} files directly from Mojang ({} MiB)",
        files.len(),
        total / 1048576
    );""",
        """    if imported_cache {
        log::info!("Minecraft {version}: verifying {} imported resource files ({} MiB)", files.len(), total / 1048576);
    } else {
        log::info!(
            "Minecraft {version}: downloading {} files directly from Mojang ({} MiB)",
            files.len(),
            total / 1048576
        );
    }""",
        "Report imported cache verification separately from online downloads",
    )

    replace_once(
        official,
        "/// Android supplies Context.getCacheDir(), keeping temporary downloads out of files/.\n",
        "/// Android supplies Context.getFilesDir(); imported resources survive cache eviction and are cleaned only after installation succeeds.\n",
        "Document persistent app-private installer cache semantics",
    )

    replace_once(
        main,
        "    horizon_client::official_install::configure_download_cache_dir(cache);\n",
        "    // Imported/downloaded Minecraft resources must survive Android cache eviction until installation finishes.\n    horizon_client::official_install::configure_download_cache_dir(home.clone());\n",
        "Keep Minecraft installer inputs in app-private files rather than evictable cache storage",
    )

    replace_once(
        documents,
        "    cache: PathBuf,\n}\n",
        "    cache: PathBuf,\n    minecraft_cache: bool,\n}\n",
        "Add a distinct request type for the official Minecraft resource cache",
    )
    replace_count(
        documents,
        "        home,\n        cache,\n    });\n",
        "        home,\n        cache,\n        minecraft_cache: false,\n    });\n",
        2,
        "Keep ordinary content imports separate from Minecraft resource imports",
    )
    replace_once(
        documents,
        "        home: PathBuf::new(),\n        cache,\n    });\n",
        "        home: PathBuf::new(),\n        cache,\n        minecraft_cache: false,\n    });\n",
        "Keep file-manager imports separate from Minecraft resource imports",
    )

    begin_import = r'''/// Open Android Files to select a PC-prepared Minecraft 26.3 cache ZIP.
pub fn begin_minecraft_cache(home: PathBuf) -> std::result::Result<(), String> {
    if busy() { return Err("Finish or cancel the current import first".into()); }
    CANCEL.store(false, Ordering::Relaxed);
    crate::platform::hide();
    let cache = crate::platform::cache_dir()
        .ok_or("Could not access Android's import cache")?
        .join("minecraft-cache-imports");
    STATE.lock().unwrap_or_else(|e| e.into_inner()).request = Some(Request {
        kind: Kind::Packs,
        appearance: None,
        target_dir: None,
        home,
        cache,
        minecraft_cache: true,
    });
    if !crate::native_ime::pick_document() {
        picker_failed("Android document picker is unavailable");
        return Err("Android document picker is unavailable".into());
    }
    notice("Choose minecraft-26.3-cache.zip from USB storage or Downloads", false);
    Ok(())
}

'''
    insert_before(
        documents,
        "pub fn picker_failed(error: &str) {",
        begin_import,
        "Expose the Minecraft cache importer through Android's existing SAF picker",
    )

    replace_once(
        documents,
        "fn stage(request: Request, mut input: std::fs::File, name: String) -> Result<()> {\n    if let Some(target_dir) = request.target_dir {",
        """fn stage(request: Request, mut input: std::fs::File, name: String) -> Result<()> {
    if request.minecraft_cache {
        let mut last_notice = std::time::Instant::now();
        let objects = horizon_client::official_install::import_cache_archive(
            input,
            &request.home,
            |done, total| {
                if last_notice.elapsed() >= std::time::Duration::from_millis(300) || done == total {
                    notice(
                        format!("Importing Minecraft 26.3 resources: {:.1} / {:.1} MiB", done as f64 / 1_048_576.0, total as f64 / 1_048_576.0),
                        false,
                    );
                    last_notice = std::time::Instant::now();
                }
                !CANCEL.load(Ordering::Relaxed)
            },
        )?;
        notice(format!("Minecraft 26.3 resources imported and verified: {objects} objects. Select Prepare offline to finish installation without Mojang downloads."), true);
        return Ok(());
    }
    if let Some(target_dir) = request.target_dir {""",
        "Route Minecraft cache requests to the pinned, transactional archive importer",
    )

    replace_once(
        pages,
        "    Play,\n    PauseInstall,\n",
        "    Play,\n    ImportMinecraftResources,\n    PauseInstall,\n",
        "Add the launcher action for importing Minecraft resources",
    )
    replace_once(
        pages,
        "                if content_w > 390.0 && !is_launching {\n                    button(\n                        &mut ui,\n                        &mut self.targets,\n                        [content_x + play_w + 12.0, btn_y, 134.0, 46.0],\n                        &format!(\"Profile {} v\", self.catalog.config.profile + 1),\n                        Action::Profile,\n                        false,\n                    );\n                }\n",
        """                if content_w > 390.0 && !is_launching {
                    button(
                        &mut ui,
                        &mut self.targets,
                        [content_x + play_w + 12.0, btn_y, 134.0, 46.0],
                        &format!("Profile {} v", self.catalog.config.profile + 1),
                        Action::Profile,
                        false,
                    );
                }
                if content_w > 550.0 && !is_launching && !installed {
                    button(
                        &mut ui,
                        &mut self.targets,
                        [content_x + play_w + 154.0, btn_y, 142.0, 46.0],
                        "Import resources",
                        Action::ImportMinecraftResources,
                        false,
                    );
                }
""",
        "Add a dedicated import button without replacing the existing Profile or Play controls",
    )
    replace_once(
        pages,
        "                        } else {\n                            \"Download Minecraft 26.3\"\n                        },\n",
        "                        } else if horizon_client::official_install::imported_cache_available(&self.home) {\n                            \"Prepare offline\"\n                        } else {\n                            \"Download Minecraft 26.3\"\n                        },\n",
        "Show an offline preparation action after a verified cache import",
    )
    replace_once(
        pages,
        "            Some(Action::Play) => self.action(events)?,\n",
        """            Some(Action::ImportMinecraftResources) => {
                self.catalog.status = "Choose minecraft-26.3-cache.zip from USB storage or Downloads.".into();
                if let Err(error) = crate::documents::begin_minecraft_cache(self.home.clone()) {
                    self.catalog.status = format!("Could not import Minecraft resources: {error}");
                }
            }
            Some(Action::Play) => self.action(events)?,
""",
        "Connect the launcher button to the SAF Minecraft cache importer",
    )


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: android5-minecraft-cache-import.py <horizon-source-root>")
    apply(Path(sys.argv[1]).resolve())
    print("Android 5 Minecraft cache import: SAF ZIP selection, pinned SHA-1 validation, app-private persistent cache and launcher action.")


if __name__ == "__main__":
    main()
