#!/usr/bin/env python3
"""Mirror the Android 5 diagnostic stream into the public Downloads folder."""
from pathlib import Path
import sys


def once(source: str, old: str, new: str, label: str) -> str:
    if new in source:
        return source
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected one source anchor, found {count}")
    return source.replace(old, new, 1)


def apply(root: Path) -> None:
    paths = {
        "diagnostics": root / "crates/horizon-client/src/android/diagnostics.rs",
        "gallery": root / "crates/horizon-client/src/android/gallery.rs",
        "android_main": root / "crates/horizon-client/src/android_main.rs",
        "manifest": root / "packaging/android/AndroidManifest.xml",
    }
    missing = [str(path.relative_to(root)) for path in paths.values() if not path.is_file()]
    if missing:
        raise SystemExit("Android Downloads logging requires: " + ", ".join(missing))
    source = {name: path.read_text(encoding="utf-8") for name, path in paths.items()}
    if '<uses-permission android:name="android.permission.WRITE_EXTERNAL_STORAGE" android:maxSdkVersion="28" />' not in source["manifest"]:
        raise SystemExit("Android 5 Downloads logging requires the existing API-22 WRITE_EXTERNAL_STORAGE manifest permission")

    source["gallery"] = once(
        source["gallery"],
        "static PERMISSION_PENDING: AtomicBool = AtomicBool::new(false);\n",
        """static PERMISSION_PENDING: AtomicBool = AtomicBool::new(false);

/// Resolve the public Downloads folder on the Android 5.1/API-22 target.
/// API 22 grants WRITE_EXTERNAL_STORAGE at install time; newer storage models
/// retain the private diagnostic log instead of attempting a legacy path.
pub fn downloads_log_directory() -> std::result::Result<PathBuf, String> {
    let result = crate::platform::with_context(|env, _activity| {
        let sdk = env
            .get_static_field("android/os/Build$VERSION", "SDK_INT", "I")?
            .i()?;
        if sdk != 22 {
            return Ok(None);
        }
        let name = JObject::from(env.new_string("Download")?);
        let directory = env
            .call_static_method(
                "android/os/Environment",
                "getExternalStoragePublicDirectory",
                "(Ljava/lang/String;)Ljava/io/File;",
                &[JValue::Object(&name)],
            )?
            .l()?;
        let path = env
            .call_method(&directory, "getAbsolutePath", "()Ljava/lang/String;", &[])?
            .l()?;
        let path: String = env.get_string((&path).into())?.into();
        Ok(Some(PathBuf::from(path).join("HorizonAndroid")))
    });
    result
        .flatten()
        .ok_or_else(|| "Android 5 Downloads folder is unavailable; private diagnostics remain enabled".into())
}
""",
        "resolve the API-22 public Downloads directory through Android Environment",
    )

    source["diagnostics"] = once(
        source["diagnostics"],
        "enum Event {\n    Log(String),\n    Session(Value),\n    Flush(mpsc::SyncSender<()>),\n}\n",
        "enum Event {\n    Log(String),\n    Session(Value),\n    Downloads(PathBuf),\n    Flush(mpsc::SyncSender<()>),\n}\n",
        "add a nonblocking Downloads mirror event",
    )
    source["diagnostics"] = once(
        source["diagnostics"],
        """            let mut log = File::create(dir.join("diagnostic.log")).ok();
            let mut size = 0u64;
            for event in receiver {
""",
        """            let mut log = File::create(dir.join("diagnostic.log")).ok();
            let mut size = 0u64;
            let mut downloads_dir: Option<PathBuf> = None;
            let mut downloads_log: Option<File> = None;
            let mut downloads_size = 0u64;
            for event in receiver {
""",
        "initialize the asynchronous Downloads log mirror",
    )
    source["diagnostics"] = once(
        source["diagnostics"],
        """                        if let Some(file) = log.as_mut() {
                            let _ = writeln!(file, "{line}");
                        }
                        size += line.len() as u64 + 1;
""",
        """                        if let Some(file) = log.as_mut() {
                            let _ = writeln!(file, "{line}");
                        }
                        let critical = line.contains("[ERROR]");
                        if critical {
                            if let Some(file) = log.as_mut() { let _ = file.sync_data(); }
                        }
                        if downloads_size + line.len() as u64 + 1 > 4 * 1024 * 1024 {
                            drop(downloads_log.take());
                            if let Some(folder) = downloads_dir.as_ref() {
                                let current = folder.join("diagnostic.log");
                                let previous = folder.join("diagnostic-previous.log");
                                let _ = fs::remove_file(&previous);
                                let _ = fs::rename(&current, &previous);
                                downloads_log = File::create(current).ok();
                                downloads_size = 0;
                            }
                        }
                        if let Some(file) = downloads_log.as_mut()
                            && writeln!(file, "{line}").is_ok()
                        {
                            downloads_size += line.len() as u64 + 1;
                            if critical { let _ = file.sync_data(); }
                        }
                        size += line.len() as u64 + 1;
""",
        "mirror every retained log line and bound the public log to 4 MiB plus one rotated file",
    )
    source["diagnostics"] = once(
        source["diagnostics"],
        """                    Event::Session(mut value) => {
                        value["memory"] = memory();
                        let _ = atomic_json(&dir.join("current-session.json"), &value);
                    }
                    Event::Flush(done) => {
                        if let Some(file) = log.as_mut() {
                            let _ = file.flush();
                        }
                        let _ = done.send(());
                    }
""",
        """                    Event::Session(mut value) => {
                        value["memory"] = memory();
                        let _ = atomic_json(&dir.join("current-session.json"), &value);
                        if let Some(folder) = downloads_dir.as_ref() {
                            let _ = atomic_json(&folder.join("current-session.json"), &value);
                            let error = dir.parent().unwrap_or(&dir).join("android-error.txt");
                            if error.is_file() {
                                let _ = fs::copy(error, folder.join("android-error.txt"));
                            }
                        }
                    }
                    Event::Downloads(folder) => {
                        let result = (|| -> io::Result<(File, u64)> {
                            fs::create_dir_all(&folder)?;
                            let path = folder.join("diagnostic.log");
                            let private_log = dir.join("diagnostic.log");
                            let existing_size = fs::metadata(&path).map(|metadata| metadata.len()).unwrap_or(0);
                            let incoming_size = fs::metadata(&private_log)?.len();
                            if existing_size + incoming_size + 128 > 4 * 1024 * 1024 && path.is_file() {
                                let previous = folder.join("diagnostic-previous.log");
                                let _ = fs::remove_file(&previous);
                                fs::rename(&path, previous)?;
                            }
                            let mut output = std::fs::OpenOptions::new().create(true).append(true).open(&path)?;
                            let mut input = File::open(&private_log)?;
                            io::copy(&mut input, &mut output)?;
                            writeln!(output, "{} [INFO] diagnostics: automatic Downloads mirror active", timestamp())?;
                            let size = output.metadata()?.len();
                            for (name, destination) in [
                                ("previous-diagnostic.log", "previous-diagnostic.log"),
                                ("previous-session.json", "previous-session.json"),
                            ] {
                                let previous = dir.join(name);
                                if previous.is_file() {
                                    let _ = fs::copy(previous, folder.join(destination));
                                }
                            }
                            Ok((output, size))
                        })();
                        match result {
                            Ok((file, size)) => {
                                downloads_dir = Some(folder.clone());
                                downloads_log = Some(file);
                                downloads_size = size;
                                if let Ok(session) = fs::read(dir.join("current-session.json")) {
                                    let _ = fs::write(folder.join("current-session.json"), session);
                                }
                                let error = dir.parent().unwrap_or(&dir).join("android-error.txt");
                                if error.is_file() {
                                    let _ = fs::copy(error, folder.join("android-error.txt"));
                                }
                            }
                            Err(error) => {
                                if let Some(file) = log.as_mut() {
                                    let _ = writeln!(file, "{} [WARN] diagnostics: Downloads mirror failed: {error}", timestamp());
                                }
                            }
                        }
                    }
                    Event::Flush(done) => {
                        if let Some(file) = log.as_mut() {
                            let _ = file.flush();
                        }
                        if let Some(file) = downloads_log.as_mut() {
                            let _ = file.flush();
                        }
                        let _ = done.send(());
                    }
""",
        "mirror session metadata and errors and flush both diagnostic destinations",
    )
    source["diagnostics"] = once(
        source["diagnostics"],
        "/// Called by the logger; never waits for disk, the state lock or a full queue.\n",
        """/// Enable the public Downloads mirror without blocking the Android/UI thread.
pub fn set_downloads_dir(dir: PathBuf) {
    let result = std::thread::Builder::new()
        .name("Downloads diagnostics setup".into())
        .spawn(move || {
            let sender = {
                let guard = STATE.lock().unwrap_or_else(|error| error.into_inner());
                guard.as_ref().map(|state| state.sender.clone())
            };
            let Some(sender) = sender else {
                DROPPED_SESSION_UPDATES.fetch_add(1, Ordering::Relaxed);
                return;
            };
            if sender.send(Event::Downloads(dir)).is_err() {
                DROPPED_SESSION_UPDATES.fetch_add(1, Ordering::Relaxed);
            }
        });
    if result.is_err() {
        DROPPED_SESSION_UPDATES.fetch_add(1, Ordering::Relaxed);
    }
}

/// Called by the logger; never waits for disk, the state lock or a full queue.
""",
        "expose nonblocking Downloads mirror activation",
    )
    source["diagnostics"] = once(
        source["diagnostics"],
        """        state.session["last_handled_error"] =
            redact(&error.chars().take(4096).collect::<String>()).into();
        state.session["error_ms"] = timestamp().into();
        queue_session(&state.sender, &mut state.session);
""",
        """        state.session["last_handled_error"] =
            redact(&error.chars().take(4096).collect::<String>()).into();
        state.session["error_ms"] = timestamp().into();
        let _ = state.sender.try_send(Event::Log(format!("{} [ERROR] handled: {}", timestamp(), redact(error))));
        queue_session(&state.sender, &mut state.session);
""",
        "include handled errors in the automatic log stream",
    )
    source["diagnostics"] = once(
        source["diagnostics"],
        """        state.session["last_error_chain"] = json!(chain);
        state.session["error_ms"] = timestamp().into();
        queue_session(&state.sender, &mut state.session);
""",
        """        let message = chain.first().cloned().unwrap_or_else(|| "operation failed".into());
        state.session["last_error_chain"] = json!(chain);
        state.session["error_ms"] = timestamp().into();
        let _ = state.sender.try_send(Event::Log(format!("{} [ERROR] {phase}/{operation}: {message}", timestamp())));
        queue_session(&state.sender, &mut state.session);
""",
        "include structured filesystem operation errors in the automatic log stream",
    )
    source["android_main"] = once(
        source["android_main"],
        "    APP.with(|slot| *slot.borrow_mut() = Some(app));\n",
        """    APP.with(|slot| *slot.borrow_mut() = Some(app));
    match gallery::downloads_log_directory() {
        Ok(directory) => diagnostics::set_downloads_dir(directory),
        Err(error) => log::warn!("Automatic Downloads diagnostics unavailable: {error}"),
    }
""",
        "activate the Downloads mirror after the Android activity context is available",
    )

    markers = {
        "diagnostics": (
            "Event::Downloads(folder)",
            "pub fn set_downloads_dir(dir: PathBuf)",
            "diagnostic-previous.log",
            "previous-diagnostic.log",
            "previous-session.json",
            "automatic Downloads mirror active",
            "{phase}/{operation}: {message}",
            "Downloads diagnostics setup",
            "sender.send(Event::Downloads(dir))",
        ),
        "gallery": ("pub fn downloads_log_directory()", "android/os/Environment", 'join("HorizonAndroid")'),
        "android_main": ("diagnostics::set_downloads_dir(directory)",),
    }
    for name, required in markers.items():
        if not all(marker in source[name] for marker in required):
            raise SystemExit(f"Android Downloads logging patch did not install all {name} markers")

    for name, path in paths.items():
        if name == "manifest":
            continue
        path.write_text(source[name], encoding="utf-8")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: android5-download-logs.py <patched-horizon-078-root>")
    apply(Path(sys.argv[1]).resolve())
    print("Android 5 diagnostics now mirror logs and session errors to Download/HorizonAndroid.")


if __name__ == "__main__":
    main()
