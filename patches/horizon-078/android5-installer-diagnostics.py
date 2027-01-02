#!/usr/bin/env python3
"""Add file-level, errno-preserving diagnostics to the pinned Android installer."""
from __future__ import annotations
import argparse
from pathlib import Path

GET_START = "    fn get(&self) -> Result<()> {\n"
GET_END = "\n    fn open(&self) -> Result<fs::File> {"
WORKER_OLD = """                    if let Err(e) = file.get() {
                        *error.lock().unwrap() = Some(e.to_string());
                        break;
                    }"""
WORKER_NEW = """                    if let Err(e) = file.get() {
                        crate::diagnostics::record_operation_error(
                            "install_download", "download_worker_file", Some(&file.path), e.as_ref()
                        );
                        log::error!(
                            "ANDROID5_INSTALL_EVENT event=file_failed worker={} index={} file={} error={}",
                            worker, i, crate::diagnostics::redact(&file.path.to_string_lossy()), e
                        );
                        let mut first = error_ref.lock().unwrap();
                        if first.is_none() {
                            *first = Some(format!("download worker {worker}, file {i}: {e}"));
                        }
                        break;
                    }"""
GET_BODY = r'''    fn get(&self) -> Result<()> {
        use std::time::Instant;
        let started = Instant::now();
        let safe_path = crate::diagnostics::redact(&self.path.to_string_lossy());
        log::info!("ANDROID5_INSTALL_EVENT event=file_check_begin path={} expected_bytes={} expected_sha1={}", safe_path, self.size, self.sha1);
        match fs::File::open(&self.path) {
            Ok(file) => {
                let metadata = file.metadata().map_err(|error| {
                    crate::diagnostics::record_operation_error("install_cache_check", "stat_cached_file", Some(&self.path), &error);
                    error
                })?;
                if metadata.len() == self.size {
                    let actual = hash(&file).map_err(|error| {
                        crate::diagnostics::record_operation_error("install_cache_check", "hash_cached_file", Some(&self.path), error.as_ref());
                        error
                    })?;
                    if actual == self.sha1 {
                        log::info!("ANDROID5_INSTALL_EVENT event=cache_hit path={} bytes={} elapsed_ms={}", safe_path, self.size, started.elapsed().as_millis());
                        return Ok(());
                    }
                    log::warn!("ANDROID5_INSTALL_EVENT event=cache_hash_mismatch path={} expected_sha1={} actual_sha1={}", safe_path, self.sha1, actual);
                } else {
                    log::warn!("ANDROID5_INSTALL_EVENT event=cache_size_mismatch path={} expected_bytes={} actual_bytes={}", safe_path, self.size, metadata.len());
                }
            }
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                log::info!("ANDROID5_INSTALL_EVENT event=cache_miss path={}", safe_path);
            }
            Err(error) => {
                crate::diagnostics::record_operation_error("install_cache_check", "open_cached_file", Some(&self.path), &error);
                return Err(error.into());
            }
        }
        let partial = self.path.with_extension("partial");
        for attempt in 0..3 {
            let attempt_started = Instant::now();
            log::info!("ANDROID5_INSTALL_EVENT event=download_attempt_begin path={} attempt={} max_attempts={} expected_bytes={}", safe_path, attempt + 1, 3, self.size);
            let result = (|| -> Result<()> {
                let parent = self.path.parent().ok_or("Missing download directory")?;
                fs::create_dir_all(parent).map_err(|error| {
                    crate::diagnostics::record_operation_error("install_download", "create_cache_directory", Some(parent), &error);
                    error
                })?;
                let response = agent().get(&self.url).call().map_err(|error| {
                    crate::diagnostics::record_operation_error("install_download", "http_get_official_file", Some(&self.path), &error);
                    error
                })?;
                let status = response.status();
                let host = url::Url::parse(&self.url).ok().and_then(|u| u.host_str().map(str::to_owned)).unwrap_or_default();
                log::info!("ANDROID5_INSTALL_EVENT event=http_response path={} attempt={} status={} host={}", safe_path, attempt + 1, status, host);
                let mut input = response.into_reader().take(self.size + 1);
                let mut output = fs::File::create(&partial).map_err(|error| {
                    crate::diagnostics::record_operation_error("install_download", "create_partial_file", Some(&partial), &error);
                    error
                })?;
                let count = std::io::copy(&mut input, &mut output).map_err(|error| {
                    crate::diagnostics::record_operation_error("install_download", "write_download_bytes", Some(&partial), &error);
                    error
                })?;
                output.flush().map_err(|error| {
                    crate::diagnostics::record_operation_error("install_download", "flush_partial_file", Some(&partial), &error);
                    error
                })?;
                output.sync_all().map_err(|error| {
                    crate::diagnostics::record_operation_error("install_download", "sync_partial_file", Some(&partial), &error);
                    error
                })?;
                drop(output);
                let file = fs::File::open(&partial).map_err(|error| {
                    crate::diagnostics::record_operation_error("install_verify", "open_partial_for_hash", Some(&partial), &error);
                    error
                })?;
                let actual_sha1 = hash(file).map_err(|error| {
                    crate::diagnostics::record_operation_error("install_verify", "hash_downloaded_file", Some(&partial), error.as_ref());
                    error
                })?;
                if count != self.size || actual_sha1 != self.sha1 {
                    log::error!("ANDROID5_INSTALL_EVENT event=verification_failed path={} attempt={} expected_bytes={} actual_bytes={} expected_sha1={} actual_sha1={}", safe_path, attempt + 1, self.size, count, self.sha1, actual_sha1);
                    return Err(format!("Mojang file verification mismatch: expected {} bytes/SHA-1 {}, received {} bytes/SHA-1 {}", self.size, self.sha1, count, actual_sha1).into());
                }
                fs::rename(&partial, &self.path).map_err(|error| {
                    crate::diagnostics::record_operation_error("install_publish", "rename_verified_partial", Some(&self.path), &error);
                    error
                })?;
                log::info!("ANDROID5_INSTALL_EVENT event=file_downloaded path={} bytes={} attempt={} elapsed_ms={}", safe_path, count, attempt + 1, attempt_started.elapsed().as_millis());
                Ok(())
            })();
            if result.is_ok() {
                log::info!("ANDROID5_INSTALL_EVENT event=file_complete path={} total_elapsed_ms={}", safe_path, started.elapsed().as_millis());
                return result;
            }
            if let Err(cleanup_error) = fs::remove_file(&partial) {
                if cleanup_error.kind() != std::io::ErrorKind::NotFound {
                    crate::diagnostics::record_operation_error("install_download_cleanup", "remove_failed_partial", Some(&partial), &cleanup_error);
                }
            }
            if attempt == 2 {
                let message = result.unwrap_err().to_string();
                log::error!("ANDROID5_INSTALL_EVENT event=file_exhausted path={} attempts=3 elapsed_ms={} error={}", safe_path, started.elapsed().as_millis(), message);
                return Err(format!("Could not download Minecraft file {}: {message}", safe_path).into());
            }
            std::thread::sleep(std::time::Duration::from_millis(500 * (attempt + 1)));
        }
        unreachable!()
    }
'''
def once(source: str, old: str, new: str, label: str) -> str:
    if new in source: return source
    count = source.count(old)
    if count != 1: raise SystemExit(f"{label}: expected one anchor, found {count}")
    return source.replace(old, new, 1)

def apply(root: Path) -> bool:
    root = root.resolve()
    install = root / "crates/horizon-client/src/official_install.rs"
    cache = root / "crates/horizon-client/src/official_install_cache.rs"
    if not install.is_file() or not cache.is_file(): raise SystemExit("Pinned official installer source files are missing")
    source, cache_source = install.read_text(encoding="utf-8"), cache.read_text(encoding="utf-8")
    if "ANDROID5_INSTALL_EVENT event=file_check_begin" in source:
        required = ("event=cache_input_open_failed", "event=client_jar_open_failed",
                    "event=client_entry_read_failed", "event=client_entry_write_failed",
                    "event=asset_extracted", "event=engine_data_extract_failed",
                    "fn diagnostic_fs", "activate_prepared_install", "write_prepared_asset_index",
                    "create_download_cache_root", "migrate_legacy_download_cache")
        missing = [marker for marker in required if marker not in cache_source + source]
        if missing: raise SystemExit(f"partial installer diagnostics: {missing}")
        lib_path = root / "crates/horizon-client/src/lib.rs"
        diagnostics_path = root / "crates/horizon-client/src/diagnostics.rs"
        if not lib_path.is_file() or "pub mod diagnostics;" not in lib_path.read_text(encoding="utf-8"):
            raise SystemExit("library diagnostics module is not declared")
        if not diagnostics_path.is_file():
            raise SystemExit("cross-platform library diagnostics module is missing")
        diagnostics_source = diagnostics_path.read_text(encoding="utf-8")
        if "pub fn record_operation_error(" not in diagnostics_source or "raw_os_error" not in diagnostics_source:
            raise SystemExit("cross-platform library diagnostics API is incomplete")
        return False
    start = source.find(GET_START); end = source.find(GET_END, start + len(GET_START))
    if start < 0 or end < 0: raise SystemExit("Download::get boundaries differ from pinned source; refusing fuzzy patch")
    source = source[:start] + GET_BODY + source[end:]
    source = once(source, "        for _ in 0..8 {\n            scope.spawn(|| {",
        "        for worker in 0..8 {\n            let files_ref = &files;\n            let next_ref = &next;\n            let error_ref = &error;\n            let done_ref = &done;\n            let report_ref = &report;\n            scope.spawn(move || {", "capture stable worker context")
    source = once(source, "                    if error.lock().unwrap().is_some() {", "                    if error_ref.lock().unwrap().is_some() {", "use worker error reference")
    source = once(source, "                    let i = next.fetch_add(1, Ordering::Relaxed);", "                    let i = next_ref.fetch_add(1, Ordering::Relaxed);", "use worker index reference")
    source = once(source, "                    let Some(file) = files.get(i) else { break };", "                    let Some(file) = files_ref.get(i) else { break };", "use file list reference")
    source = once(source, WORKER_OLD, WORKER_NEW, "preserve worker error and index")
    source = once(source, "                    report(\n                        InstallStage::Download,\n                        done.fetch_add(file.size, Ordering::Relaxed) + file.size,\n                        total,\n                    );",
        "                    report_ref(\n                        InstallStage::Download,\n                        done_ref.fetch_add(file.size, Ordering::Relaxed) + file.size,\n                        total,\n                    );", "use progress references")
    source = once(source, '    log::info!(\n        "Minecraft {version}: downloading {} files directly from Mojang ({} MiB)",',
        '    log::info!(\n        "ANDROID5_INSTALL_EVENT event=install_plan version={} unique_files={} total_bytes={} total_mib={} cache_root={}",\n        version, files.len(), total, total / 1048576,\n        crate::diagnostics::redact(&cache.to_string_lossy())\n    );\n    log::info!(\n        "Minecraft {version}: downloading {} files directly from Mojang ({} MiB)",',
        "emit structured install plan")
    # The Android NativeActivity owns a separate diagnostics module. The
    # installer lives in the horizon-client library, so provide a cross-platform
    # logger API here; it preserves errno and writes through the global logger.
    lib_path = root / "crates/horizon-client/src/lib.rs"
    diagnostics_path = root / "crates/horizon-client/src/diagnostics.rs"
    if not lib_path.is_file():
        raise SystemExit("Pinned horizon-client lib.rs is missing")
    lib_source = lib_path.read_text(encoding="utf-8")
    if "pub mod diagnostics;" not in lib_source:
        lib_source = once(lib_source, "pub mod advancements;\n", "pub mod advancements;\npub mod diagnostics;\n", "expose library diagnostics API")
    diagnostics_source = "//! Cross-platform installer diagnostics shared by the library's Android and host builds.\n//! The Android binary mirrors the global log to diagnostic.log/Downloads; keeping\n//! this small API in the library lets installer code retain errno without depending\n//! on the Android-only NativeActivity module.\nuse std::{error::Error, path::Path};\n\n/// Keep only the final two path components; never expose Android's private app root.\npub fn redact(path: &str) -> String {\n    let mut tail = Path::new(path)\n        .components()\n        .rev()\n        .take(2)\n        .map(|component| component.as_os_str().to_string_lossy().into_owned())\n        .collect::<Vec<_>>();\n    tail.reverse();\n    if tail.is_empty() {\n        \"<path>\".to_owned()\n    } else {\n        tail.join(\"/\")\n    }\n}\n\n/// Emit the original operation and the first nested I/O error to the persistent log.\n/// This module deliberately logs instead of mutating Android's session JSON: the\n/// Android-only launcher diagnostics module owns that session, while this library\n/// API must also compile and behave in desktop host tests.\npub fn record_operation_error(\n    phase: &str,\n    operation: &str,\n    path: Option<&Path>,\n    error: &(dyn Error + 'static),\n) {\n    let safe_path = path\n        .map(|path| redact(&path.to_string_lossy()))\n        .unwrap_or_else(|| \"<unknown>\".to_owned());\n    let mut error_kind = \"non-io\".to_owned();\n    let mut raw_os_error = None;\n    let mut causes = Vec::new();\n    let mut current = Some(error);\n    while let Some(cause) = current {\n        if causes.len() == 6 {\n            break;\n        }\n        causes.push(cause.to_string().chars().take(512).collect::<String>());\n        if let Some(io_error) = cause.downcast_ref::<std::io::Error>() {\n            error_kind = format!(\"{:?}\", io_error.kind());\n            raw_os_error = io_error.raw_os_error();\n        }\n        current = cause.source();\n    }\n    log::error!(\n        \"ANDROID5_INSTALL_EVENT event=filesystem_error phase={} operation={} path={} error_kind={} raw_os_error={:?} causes={}\",\n        phase,\n        operation,\n        safe_path,\n        error_kind,\n        raw_os_error,\n        causes.join(\" <- \")\n    );\n}\n\n#[cfg(test)]\nmod tests {\n    use super::*;\n\n    #[test]\n    fn path_redaction_keeps_useful_tail_without_private_app_root() {\n        assert_eq!(\n            redact(\"/data/user/0/org.example/cache/minecraft-downloads/26.3/client.jar\"),\n            \"26.3/client.jar\"\n        );\n        assert_eq!(redact(\"objects/ab/hash\"), \"ab/hash\");\n    }\n\n    #[test]\n    fn operation_error_accepts_os_errors_without_panicking() {\n        let error = std::io::Error::from_raw_os_error(13);\n        record_operation_error(\n            \"install_download\",\n            \"open_cached_file\",\n            Some(Path::new(\"/private/app/cache/26.3/client.jar\")),\n            &error,\n        );\n    }\n}\n"
    if diagnostics_path.exists():
        existing_diagnostics = diagnostics_path.read_text(encoding="utf-8")
        if "pub fn record_operation_error(" not in existing_diagnostics or "pub fn redact(" not in existing_diagnostics:
            raise SystemExit("Existing library diagnostics module conflicts with installer diagnostics")
    else:
        diagnostics_path.parent.mkdir(parents=True, exist_ok=True)
    cache_source = once(cache_source,
        """            Err(error) => {
                return Err(format!(
                    "Could not open Minecraft installation input {}: {error}",
                    path.display()
                )
                .into());
            }""",
        """            Err(error) => {
                crate::diagnostics::record_operation_error("install_cache_input", "open_installation_input", Some(path), &error);
                log::error!(
                    "ANDROID5_INSTALL_EVENT event=cache_input_open_failed path={} error={}",
                    crate::diagnostics::redact(&path.to_string_lossy()), error
                );
                return Err(format!(
                    "Could not open Minecraft installation input {}: {error}",
                    crate::diagnostics::redact(&path.to_string_lossy())
                ).into());
            }""", "record cache input open failure")
    source = once(source,
        """fn metadata_bytes(url: &str) -> Result<Vec<u8>> {""",
        """fn diagnostic_fs<T>(operation: &'static str, path: &Path, result: std::io::Result<T>) -> std::io::Result<T> {
    result.map_err(|error| {
        crate::diagnostics::record_operation_error("install_finalize", operation, Some(path), &error);
        log::error!(
            "ANDROID5_INSTALL_EVENT event=filesystem_operation_failed operation={} path={} error={}",
            operation, crate::diagnostics::redact(&path.to_string_lossy()), error
        );
        error
    })
}

fn metadata_bytes(url: &str) -> Result<Vec<u8>> {""",
        "add common filesystem error recorder")
    source = once(source,
        """        let root = fs::canonicalize(home)?;
        if fs::canonicalize(&legacy)? != root.join(".local/downloads").join(version) {""",
        """        let root = diagnostic_fs("canonicalize_game_home_for_legacy_cache", home, fs::canonicalize(home))?;
        if diagnostic_fs("canonicalize_legacy_cache", &legacy, fs::canonicalize(&legacy))? != root.join(".local/downloads").join(version) {""",
        "instrument legacy cache path resolution")
    source = once(source,
        """        fs::create_dir_all(cache.parent().ok_or("Missing cache parent")?)?;
        fs::rename(&legacy, &cache)?;""",
        """        let cache_parent = cache.parent().ok_or("Missing cache parent")?;
        diagnostic_fs("create_download_cache_parent", cache_parent, fs::create_dir_all(cache_parent))?;
        diagnostic_fs("migrate_legacy_download_cache", &cache, fs::rename(&legacy, &cache))?;""",
        "instrument legacy cache migration")
    source = once(source,
        """    fs::create_dir_all(&cache)?;
    let pins: Value = serde_json::from_str(LOCK)?;""",
        """    diagnostic_fs("create_download_cache_root", &cache, fs::create_dir_all(&cache))?;
    let pins: Value = serde_json::from_str(LOCK)?;""",
        "instrument download cache root creation")
    source = once(source,
        """    fs::create_dir_all(&versions)?;
    let stage = versions.join("official.partial");
    if stage.exists() {
        fs::remove_dir_all(&stage)?;
    }
    fs::create_dir(&stage)?;""",
        """    diagnostic_fs("create_versions_directory", &versions, fs::create_dir_all(&versions))?;
    let stage = versions.join("official.partial");
    if stage.exists() {
        diagnostic_fs("remove_stale_stage", &stage, fs::remove_dir_all(&stage))?;
    }
    diagnostic_fs("create_install_stage", &stage, fs::create_dir(&stage))?;""",
        "instrument installation staging directory")
    source = once(source,
        """        fs::write(stage.join("android-downloads-v2.json"), b"{\"schema\":2}")?;
        // Android can evict cache files under storage pressure. The verified
        // index was already decoded above; finalization must not reopen it.
        fs::write(stage.join("asset-index.json"), serde_json::to_vec(&index)?)
            .map_err(|error| format!("Could not save prepared asset index: {error}"))?;""",
        """        let completion_marker = stage.join("android-downloads-v2.json");
        diagnostic_fs("write_install_completion_marker", &completion_marker,
            fs::write(&completion_marker, b"{\"schema\":2}"))?;
        // Android can evict cache files under storage pressure. The verified
        // index was already decoded above; finalization must not reopen it.
        let asset_index_path = stage.join("asset-index.json");
        diagnostic_fs("write_prepared_asset_index", &asset_index_path,
            fs::write(&asset_index_path, serde_json::to_vec(&index)?))
            .map_err(|error| format!("Could not save prepared asset index: {error}"))?;""",
        "instrument install metadata writes")
    source = once(source,
        """            fs::write(stage.join("audio-complete.json"), b"{}")?;""",
        """            let audio_marker = stage.join("audio-complete.json");
            diagnostic_fs("write_audio_completion_marker", &audio_marker, fs::write(&audio_marker, b"{}"))?;""",
        "instrument audio completion marker")
    source = once(source,
        """            fs::rename(&backup, &destination)?;
        }
        if backup.exists() {
            fs::remove_dir_all(&backup)?;
        }
        if destination.exists() {
            fs::rename(&destination, &backup)?;
        }
        if let Err(error) = fs::rename(&stage, &destination) {""",
        """            diagnostic_fs("restore_previous_install", &destination, fs::rename(&backup, &destination))?;
        }
        if backup.exists() {
            diagnostic_fs("remove_old_backup", &backup, fs::remove_dir_all(&backup))?;
        }
        if destination.exists() {
            diagnostic_fs("move_current_install_to_backup", &destination, fs::rename(&destination, &backup))?;
        }
        if let Err(error) = diagnostic_fs("activate_prepared_install", &destination, fs::rename(&stage, &destination)) {""",
        "instrument transactional activation")
    source = once(source,
        """            let _ = fs::remove_dir_all(&backup);""",
        """            if let Err(error) = fs::remove_dir_all(&backup) {
                crate::diagnostics::record_operation_error("install_finalize", "remove_previous_install_backup", Some(&backup), &error);
                log::warn!("ANDROID5_INSTALL_EVENT event=backup_cleanup_failed path={} error={}",
                    crate::diagnostics::redact(&backup.to_string_lossy()), error);
            }""",
        "record post-activation backup cleanup failure")
    source = once(source,
        """        let mut zip = zip::ZipArchive::new(files[0].open()?).map_err(|error| {
            format!("Could not unpack verified Minecraft client archive: {error}")
        })?;""",
        """        let client_file = files[0].open().map_err(|error| {
            crate::diagnostics::record_operation_error("install_extract", "open_verified_client_jar", Some(&files[0].path), error.as_ref());
            log::error!("ANDROID5_INSTALL_EVENT event=client_jar_open_failed path={} error={}", crate::diagnostics::redact(&files[0].path.to_string_lossy()), error);
            error
        })?;
        let mut zip = zip::ZipArchive::new(client_file).map_err(|error| {
            log::error!("ANDROID5_INSTALL_EVENT event=client_jar_zip_invalid error={}", error);
            format!("Could not unpack verified Minecraft client archive: {error}")
        })?;""", "record client.jar open and ZIP validation")
    source = once(source,
        """            let path = stage.join(name);
            fs::create_dir_all(path.parent().ok_or("Missing resource parent")?)?;
            std::io::copy(&mut entry, &mut fs::File::create(path)?)?;""",
        """            let path = stage.join(name);
            let parent = path.parent().ok_or("Missing resource parent")?;
            fs::create_dir_all(parent).map_err(|error| {
                crate::diagnostics::record_operation_error("install_extract", "create_client_entry_parent", Some(parent), &error);
                log::error!("ANDROID5_INSTALL_EVENT event=client_entry_mkdir_failed entry={} path={} error={}", name, crate::diagnostics::redact(&parent.to_string_lossy()), error);
                error
            })?;
            let mut output = fs::File::create(&path).map_err(|error| {
                crate::diagnostics::record_operation_error("install_extract", "create_client_entry_file", Some(&path), &error);
                log::error!("ANDROID5_INSTALL_EVENT event=client_entry_create_failed entry={} path={} error={}", name, crate::diagnostics::redact(&path.to_string_lossy()), error);
                error
            })?;
            let mut copied = 0u64;
            let mut buffer = [0u8; 65536];
            loop {
                let count = entry.read(&mut buffer).map_err(|error| {
                    crate::diagnostics::record_operation_error("install_extract", "read_client_jar_entry", Some(&path), &error);
                    log::error!("ANDROID5_INSTALL_EVENT event=client_entry_read_failed entry={} path={} error={}", name, crate::diagnostics::redact(&path.to_string_lossy()), error);
                    error
                })?;
                if count == 0 { break; }
                output.write_all(&buffer[..count]).map_err(|error| {
                    crate::diagnostics::record_operation_error("install_extract", "write_client_jar_entry", Some(&path), &error);
                    log::error!("ANDROID5_INSTALL_EVENT event=client_entry_write_failed entry={} path={} error={}", name, crate::diagnostics::redact(&path.to_string_lossy()), error);
                    error
                })?;
                copied += count as u64;
            }
            log::info!("ANDROID5_INSTALL_EVENT event=client_entry_extracted entry={} bytes={}", name, copied);""",
        "capture client.jar extraction filesystem operations")
    source = once(source,
        """            let path = stage.join("assets").join(relative(name)?);
            fs::create_dir_all(path.parent().ok_or("Missing asset parent")?)?;
            let input = downloads
                .get(from.as_path())
                .ok_or("Missing asset download metadata")?;
            // Hold the verified source open throughout the copy, even if its
            // disposable cache directory is reclaimed in the meantime.
            std::io::copy(&mut input.open()?, &mut fs::File::create(&path)?)
                .map_err(|error| format!("Could not prepare Minecraft asset {name}: {error}"))?;""",
        """            let path = stage.join("assets").join(relative(name)?);
            let parent = path.parent().ok_or("Missing asset parent")?;
            fs::create_dir_all(parent).map_err(|error| {
                crate::diagnostics::record_operation_error("install_extract", "create_asset_parent", Some(parent), &error);
                error
            })?;
            let input = downloads.get(from.as_path()).ok_or("Missing asset download metadata")?;
            let mut input_file = input.open().map_err(|error| {
                crate::diagnostics::record_operation_error("install_extract", "open_verified_asset_input", Some(from), error.as_ref());
                error
            })?;
            let mut output = fs::File::create(&path).map_err(|error| {
                crate::diagnostics::record_operation_error("install_extract", "create_asset_output", Some(&path), &error);
                error
            })?;
            std::io::copy(&mut input_file, &mut output).map_err(|error| {
                crate::diagnostics::record_operation_error("install_extract", "copy_verified_asset", Some(&path), &error);
                format!("Could not prepare Minecraft asset {name}: {error}")
            })?;
            log::info!("ANDROID5_INSTALL_EVENT event=asset_extracted name={} bytes={}", name, fs::metadata(&path).map(|m| m.len()).unwrap_or(0));""",
        "capture asset extraction filesystem operations")
    source = once(source,
        """        crate::resource_install::extract(&home.join("engine-data.zip"), &stage)
            .map_err(|error| format!("Could not unpack APK engine tables: {error}"))?;""",
        """        crate::resource_install::extract(&home.join("engine-data.zip"), &stage)
            .map_err(|error| {
                crate::diagnostics::record_operation_error("install_extract", "extract_engine_data", Some(&home.join("engine-data.zip")), error.as_ref());
                log::error!("ANDROID5_INSTALL_EVENT event=engine_data_extract_failed error={}", error);
                format!("Could not unpack APK engine tables: {error}")
            })?;""",
        "capture bundled engine data extraction")
    install.write_text(source, encoding="utf-8")
    cache.write_text(cache_source, encoding="utf-8")
    lib_path.write_text(lib_source, encoding="utf-8")
    if not diagnostics_path.exists():
        diagnostics_path.write_text(diagnostics_source, encoding="utf-8")
    return True

def main() -> None:
    parser=argparse.ArgumentParser(); parser.add_argument("source",type=Path); args=parser.parse_args()
    print("Installed Android 5 per-file installer diagnostics." if apply(args.source) else "Android 5 installer diagnostics already installed.")
if __name__=="__main__": main()
