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
        if "event=cache_input_open_failed" in cache_source: return False
        raise SystemExit("Installer diagnostics are only partially installed")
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
    install.write_text(source, encoding="utf-8"); cache.write_text(cache_source, encoding="utf-8")
    return True

def main() -> None:
    parser=argparse.ArgumentParser(); parser.add_argument("source",type=Path); args=parser.parse_args()
    print("Installed Android 5 per-file installer diagnostics." if apply(args.source) else "Android 5 installer diagnostics already installed.")
if __name__=="__main__": main()
