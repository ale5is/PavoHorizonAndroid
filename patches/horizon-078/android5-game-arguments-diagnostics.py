#!/usr/bin/env python3
"""Capture the exact filesystem operation inside Android Options::read_arguments."""
from __future__ import annotations
import argparse
from pathlib import Path

def once(source: str, old: str, new: str, label: str) -> str:
    if new in source:
        return source
    count=source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one pinned anchor, found {count}")
    return source.replace(old,new,1)

def apply(root: Path) -> bool:
    path=root.resolve()/"crates/horizon-client/src/game.rs"
    if not path.is_file():
        raise SystemExit("Pinned game.rs is missing")
    source=path.read_text(encoding="utf-8")
    if "ANDROID5_ARGS_EVENT event=read_arguments_begin" in source:
        required=("event=parse_arguments_failed","event=absolute_resources_failed",
                  "event=create_game_directory_failed","event=set_game_directory_failed",
                  "event=appearance_configure_failed","event=quick_play_current_dir_failed")
        missing=[x for x in required if x not in source]
        if missing: raise SystemExit(f"partial Android argument diagnostics: {missing}")
        appearance_path=root/"crates/horizon-client-render/src/skins/appearance.rs"
        if not appearance_path.is_file():
            raise SystemExit("Pinned skins/appearance.rs is missing")
        appearance=appearance_path.read_text(encoding="utf-8")
        appearance_required=("event=appearance_handoff_read_failed","event=appearance_png_read_failed")
        appearance_missing=[x for x in appearance_required if x not in appearance]
        if appearance_missing:
            raise SystemExit(f"partial appearance I/O diagnostics: {appearance_missing}")
        return False

    source=once(source,
"""    fn read_arguments(args: impl IntoIterator<Item = String>) -> Result<Option<Self>> {
        let Some(mut o) =
            Self::parse(args.into_iter()).map_err(|e| launch_api::UsageError(e.to_string()))?
        else {
            return Ok(None);
        };""",
"""    fn read_arguments(args: impl IntoIterator<Item = String>) -> Result<Option<Self>> {
        let started = std::time::Instant::now();
        log::info!("ANDROID5_ARGS_EVENT event=read_arguments_begin");
        let parsed = Self::parse(args.into_iter()).map_err(|error| {
            crate::diagnostics::record_operation_error(
                "play_read_game_arguments", "parse_launch_arguments", None, error.as_ref()
            );
            log::error!("ANDROID5_ARGS_EVENT event=parse_arguments_failed error={}", error);
            launch_api::UsageError(error.to_string())
        })?;
        let Some(mut o) = parsed else {
            log::info!("ANDROID5_ARGS_EVENT event=read_arguments_help elapsed_ms={}", started.elapsed().as_millis());
            return Ok(None);
        };""","instrument argument parser");

    source=once(source,
"""            let mut text = String::new();
            std::io::Read::read_to_string(&mut std::io::stdin(), &mut text)
                .map_err(|e| e.to_string())
                .and_then(|_| horizon_client::auth::AuthSession::parse(&text))
                .map(Some)""",
"""            let mut text = String::new();
            std::io::Read::read_to_string(&mut std::io::stdin(), &mut text)
                .map_err(|error| {
                    crate::diagnostics::record_operation_error(
                        "play_read_game_arguments", "read_session_stdin", None, &error
                    );
                    log::error!("ANDROID5_ARGS_EVENT event=read_session_stdin_failed error={}", error);
                    error.to_string()
                })
                .and_then(|_| horizon_client::auth::AuthSession::parse(&text))
                .map(Some)""","capture session stdin error");

    source=once(source,
"""            o.resources = std::path::absolute(&o.resources)?;
            o.report = o.report.map(std::path::absolute).transpose()?;
            o.control = o.control.map(std::path::absolute).transpose()?;
            std::fs::create_dir_all(&dir)
                .and_then(|()| std::env::set_current_dir(&dir))
                .map_err(|e| format!("game folder {}: {e}", dir.display()))?;""",
"""            o.resources = std::path::absolute(&o.resources).map_err(|error| {
                crate::diagnostics::record_operation_error(
                    "play_read_game_arguments", "absolute_resources_path", Some(&o.resources), &error
                );
                log::error!("ANDROID5_ARGS_EVENT event=absolute_resources_failed path={} error={}",
                    crate::diagnostics::redact(&o.resources.to_string_lossy()), error);
                error
            })?;
            o.report = o.report.take().map(|path| {
                std::path::absolute(&path).map_err(|error| {
                    crate::diagnostics::record_operation_error(
                        "play_read_game_arguments", "absolute_report_path", Some(&path), &error
                    );
                    log::error!("ANDROID5_ARGS_EVENT event=absolute_report_failed path={} error={}",
                        crate::diagnostics::redact(&path.to_string_lossy()), error);
                    error
                })
            }).transpose()?;
            o.control = o.control.take().map(|path| {
                std::path::absolute(&path).map_err(|error| {
                    crate::diagnostics::record_operation_error(
                        "play_read_game_arguments", "absolute_control_path", Some(&path), &error
                    );
                    log::error!("ANDROID5_ARGS_EVENT event=absolute_control_failed path={} error={}",
                        crate::diagnostics::redact(&path.to_string_lossy()), error);
                    error
                })
            }).transpose()?;
            std::fs::create_dir_all(&dir).map_err(|error| {
                crate::diagnostics::record_operation_error(
                    "play_read_game_arguments", "create_game_directory", Some(&dir), &error
                );
                log::error!("ANDROID5_ARGS_EVENT event=create_game_directory_failed path={} error={}",
                    crate::diagnostics::redact(&dir.to_string_lossy()), error);
                format!("game folder {}: {error}", crate::diagnostics::redact(&dir.to_string_lossy()))
            })?;
            std::env::set_current_dir(&dir).map_err(|error| {
                crate::diagnostics::record_operation_error(
                    "play_read_game_arguments", "set_game_directory", Some(&dir), &error
                );
                log::error!("ANDROID5_ARGS_EVENT event=set_game_directory_failed path={} error={}",
                    crate::diagnostics::redact(&dir.to_string_lossy()), error);
                format!("game folder {}: {error}", crate::diagnostics::redact(&dir.to_string_lossy()))
            })?;""","split absolute/create/chdir operations");

    source=once(source,
"""        horizon_client::skins::appearance::configure(std::path::Path::new("."))?;""",
"""        horizon_client::skins::appearance::configure(std::path::Path::new(".")).map_err(|error| {
            log::error!(
                "ANDROID5_ARGS_EVENT event=appearance_configure_failed path={} error={}",
                crate::diagnostics::redact("."),
                error
            );
            error
        })?;""","capture skin appearance configuration");

    source=once(source,
"""            if std::env::current_dir()?
                .join("saves")""",
"""            if std::env::current_dir().map_err(|error| {
                crate::diagnostics::record_operation_error(
                    "play_read_game_arguments", "quick_play_current_dir", Some(std::path::Path::new(".")), &error
                );
                log::error!("ANDROID5_ARGS_EVENT event=quick_play_current_dir_failed error={}", error);
                error
            })?
                .join("saves")""","capture quick play cwd");

    source=once(source,
"""        Ok(Some(o))
    }
    /// The command line alone:""",
"""        log::info!("ANDROID5_ARGS_EVENT event=read_arguments_complete elapsed_ms={}", started.elapsed().as_millis());
        Ok(Some(o))
    }
    /// The command line alone:""","record argument completion");

    source=once(source,
"""        let sibling = std::env::current_exe()?
            .parent()""",
"""        let executable = std::env::current_exe().map_err(|error| {
            crate::diagnostics::record_operation_error(
                "play_read_game_arguments", "resolve_current_executable", None, &error
            );
            log::error!("ANDROID5_ARGS_EVENT event=current_exe_failed error={}", error);
            error
        })?;
        let sibling = executable
            .parent()""","capture executable path resolution");

    # appearance::configure currently converts std::io::Error into String;
    # log the original ErrorKind/errno before that conversion loses it.
    appearance_path=root.resolve()/"crates/horizon-client-render/src/skins/appearance.rs"
    if not appearance_path.is_file():
        raise SystemExit("Pinned skins/appearance.rs is missing")
    appearance=appearance_path.read_text(encoding="utf-8")
    appearance=once(appearance,
"""        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(()),
        Err(_) => return Err("Could not read the appearance handoff".into()),""",
"""        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(()),
        Err(error) => {
            log::error!(
                "ANDROID5_ARGS_EVENT event=appearance_handoff_read_failed file=horizon-appearance.json error_kind={:?} raw_os_error={:?} error={}",
                error.kind(), error.raw_os_error(), error
            );
            return Err("Could not read the appearance handoff".into());
        }""","preserve appearance handoff OS error")
    appearance=once(appearance,
"""            .map_err(|_| "Could not read appearance PNG")?;""",
"""            .map_err(|error| {
                log::error!(
                    "ANDROID5_ARGS_EVENT event=appearance_png_read_failed error_kind={:?} raw_os_error={:?} error={}",
                    error.kind(), error.raw_os_error(), error
                );
                "Could not read appearance PNG"
            })?;""","preserve appearance PNG OS error")
    # Both source files and every patch anchor are validated before either write.
    path.write_text(source,encoding="utf-8")
    appearance_path.write_text(appearance,encoding="utf-8")
    return True

def main() -> None:
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    args=parser.parse_args()
    print("Installed Android 5 argument/filesystem diagnostics." if apply(args.source) else "Android 5 argument diagnostics already installed.")

if __name__=="__main__": main()
