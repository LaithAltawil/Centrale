mod backend;
mod logging;
mod quit;

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::thread;
use std::time::{Duration, Instant};

use rand::rngs::OsRng;
use rand::RngCore;
use serde::Serialize;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, RunEvent, State, WindowEvent};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
use tauri_plugin_notification::NotificationExt;
use tauri_plugin_opener::OpenerExt;

use backend::Backend;
use logging::RotatingLog;

const DEFAULT_DEV_PORT: u16 = 8000;
const MONITOR_INTERVAL: Duration = Duration::from_millis(500);

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct BackendConfig {
    pub base_url: String,
    pub ws_url: String,
    pub token: String,
}

#[derive(Default)]
struct Shared {
    /// `None` while the backend is starting or restarting.
    config: Mutex<Option<BackendConfig>>,
    ready: Condvar,
    backend: Mutex<Option<Backend>>,
    stopping: AtomicBool,
    stop_lock: Mutex<()>,
    tray: AtomicBool,
    /// A quit is being decided or done; further requests are ignored.
    quitting: AtomicBool,
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(|e| e.into_inner())
}

impl Shared {
    fn publish(&self, config: Option<BackendConfig>) {
        *lock(&self.config) = config;
        self.ready.notify_all();
    }

    /// Stop the backend. Later callers block until the first one has finished.
    fn stop(&self) {
        let _guard = lock(&self.stop_lock);
        self.stopping.store(true, Ordering::SeqCst);
        let backend = lock(&self.backend).take();
        if let Some(backend) = backend {
            backend.shutdown(backend::SHUTDOWN_TIMEOUT);
        }
    }
}

/// Waits for the backend, so the frontend may call this as soon as it loads.
#[tauri::command]
async fn get_backend_config(state: State<'_, Arc<Shared>>) -> Result<BackendConfig, String> {
    let shared = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let (config, _) = shared
            .ready
            .wait_timeout_while(lock(&shared.config), backend::STARTUP_TIMEOUT, |c| c.is_none())
            .unwrap_or_else(|e| e.into_inner());
        config.clone().ok_or_else(|| "The backend is not available".to_string())
    })
    .await
    .map_err(|err| err.to_string())?
}

pub fn generate_token() -> String {
    let mut bytes = [0u8; 32];
    OsRng.fill_bytes(&mut bytes);
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

pub fn build_backend_config(port: u16, token: String) -> BackendConfig {
    BackendConfig {
        base_url: format!("http://127.0.0.1:{port}"),
        ws_url: format!("ws://127.0.0.1:{port}/ws"),
        token,
    }
}

fn dev_config() -> Option<BackendConfig> {
    // Installed apps always start their own backend.
    if !cfg!(debug_assertions) || std::env::var("CENTRALE_DEV_BACKEND").as_deref() != Ok("1") {
        return None;
    }
    let port = std::env::var("CENTRALE_PORT")
        .ok()
        .and_then(|raw| raw.trim().parse::<u16>().ok())
        .filter(|port| *port > 0)
        .unwrap_or(DEFAULT_DEV_PORT);
    let token = std::env::var("CENTRALE_TOKEN").unwrap_or_default();
    Some(build_backend_config(port, token))
}

/// The onedir sidecar folder is shipped as a bundle resource.
fn sidecar_path(app: &AppHandle) -> Result<PathBuf, String> {
    let name = if cfg!(windows) { "centrale-backend.exe" } else { "centrale-backend" };
    let resources = app.path().resource_dir().map_err(|err| err.to_string())?;
    let path = resources.join("centrale-backend").join(name);
    if path.is_file() {
        Ok(path)
    } else {
        Err(format!("Bundled backend not found at {}", path.display()))
    }
}

struct Logs {
    dir: PathBuf,
    shell: Arc<RotatingLog>,
    backend: Arc<RotatingLog>,
}

fn start_backend(app: &AppHandle, shared: &Shared, logs: &Logs) -> Result<BackendConfig, String> {
    let exe = sidecar_path(app)?;
    let data_dir = app.path().app_local_data_dir().map_err(|err| err.to_string())?;
    std::fs::create_dir_all(&data_dir)
        .map_err(|err| format!("Could not create {}: {err}", data_dir.display()))?;
    let token = generate_token();
    let (child, ready) = Backend::spawn(&exe, &data_dir, &token, logs.backend.clone())
        .map_err(|err| format!("Could not start the backend: {err}"))?;
    logs.shell.line(&format!("Backend started (pid {})", child.id()));
    {
        let mut slot = lock(&shared.backend);
        if shared.stopping.load(Ordering::SeqCst) {
            drop(slot);
            child.shutdown(backend::SHUTDOWN_TIMEOUT);
            return Err("Centrale is closing".to_string());
        }
        *slot = Some(child);
    }

    let deadline = Instant::now() + backend::STARTUP_TIMEOUT;
    let mut port = None;
    while Instant::now() < deadline {
        match lock(&shared.backend).as_mut().map(Backend::exit_status) {
            Some(None) => {}
            Some(Some(status)) => return Err(format!("The backend exited while starting ({status})")),
            None => return Err("Centrale is closing".to_string()),
        }
        port = port.or_else(|| ready.try_recv().ok());
        if let Some(port) = port {
            if backend::probe_health(port) {
                logs.shell.line(&format!("Backend healthy on port {port}"));
                return Ok(build_backend_config(port, token));
            }
        }
        thread::sleep(backend::POLL_INTERVAL);
    }
    Err(format!(
        "The backend did not become ready within {} seconds",
        backend::STARTUP_TIMEOUT.as_secs()
    ))
}

/// Block until the backend exits by itself. Never returns once the app is stopping, because
/// on Linux the backend's parent-death signal is tied to this thread.
fn wait_for_exit(shared: &Shared) -> String {
    loop {
        thread::sleep(MONITOR_INTERVAL);
        if !shared.stopping.load(Ordering::SeqCst) {
            let status = lock(&shared.backend).as_mut().and_then(Backend::exit_status);
            if let Some(status) = status {
                return status.to_string();
            }
        }
    }
}

/// One thread owns every backend instance. Each restart needs a click, so it cannot loop.
fn supervise(app: AppHandle, shared: Arc<Shared>, logs: Arc<Logs>) {
    let mut restarted = false;
    loop {
        match start_backend(&app, &shared, &logs) {
            Ok(config) => shared.publish(Some(config)),
            Err(err) => {
                if shared.stopping.load(Ordering::SeqCst) {
                    break;
                }
                logs.shell.line(&format!("Startup failed: {err}"));
                if let Some(backend) = lock(&shared.backend).take() {
                    backend.shutdown(backend::SHUTDOWN_TIMEOUT);
                }
                app.dialog()
                    .message(format!(
                        "Centrale could not start.\n\n{err}\n\nLogs: {}",
                        logs.dir.display()
                    ))
                    .title("Centrale")
                    .kind(MessageDialogKind::Error)
                    .blocking_show();
                app.exit(1);
                break;
            }
        }
        if let Some(window) = app.get_webview_window("main") {
            if restarted {
                // The frontend caches the old port and token, so load it afresh.
                let _ = window.eval("window.location.reload()");
            }
            focus_main_window(&app);
        }

        let status = wait_for_exit(&shared);
        logs.shell.line(&format!("Backend stopped unexpectedly ({status})"));
        shared.publish(None);
        if let Some(backend) = lock(&shared.backend).take() {
            // Already dead; this clears out anything it left behind.
            backend.shutdown(Duration::ZERO);
        }
        let restart = app
            .dialog()
            .message(format!(
                "The Centrale backend stopped unexpectedly ({status}). Running tasks were \
                 interrupted.\n\nLogs: {}",
                logs.dir.display()
            ))
            .title("Centrale")
            .kind(MessageDialogKind::Error)
            .buttons(MessageDialogButtons::OkCancelCustom("Restart".into(), "Quit".into()))
            .blocking_show();
        if !restart {
            app.exit(0);
            break;
        }
        restarted = true;
    }
    loop {
        thread::park();
    }
}

fn focus_main_window(app: &AppHandle) {
    let ready = app
        .try_state::<Arc<Shared>>()
        .is_some_and(|shared| lock(&shared.config).is_some());
    if !ready {
        return;
    }
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

fn hide_main_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.hide();
    }
}

/// Quit, first asking if runs would be stopped. Returns at once: the work is off the UI thread.
/// Only user actions come here, so an OS shutdown or logoff is never held up by the question.
fn request_quit(app: &AppHandle) {
    let shared = app.state::<Arc<Shared>>().inner().clone();
    if shared.quitting.swap(true, Ordering::SeqCst) {
        return;
    }
    let app = app.clone();
    thread::spawn(move || {
        let config = lock(&shared.config).clone();
        let runs = config
            .and_then(|config| {
                let port = config.base_url.rsplit(':').next()?.parse().ok()?;
                Some(quit::active_runs(port, &config.token, quit::QUERY_TIMEOUT))
            })
            .unwrap_or_default();
        if runs.is_empty() {
            quit(&app);
            return;
        }
        let mut dialog = app
            .dialog()
            .message(quit::warning_text(&runs))
            .title("Quit Centrale?")
            .kind(MessageDialogKind::Warning)
            .buttons(MessageDialogButtons::OkCancelCustom(
                "Stop and quit".into(),
                "Keep running".into(),
            ));
        if let Some(window) = app.get_webview_window("main") {
            if window.is_visible().unwrap_or(false) {
                dialog = dialog.parent(&window);
            }
        }
        // Closing the dialog counts as "Keep running".
        dialog.show(move |stop| {
            if stop {
                quit(&app);
                return;
            }
            shared.quitting.store(false, Ordering::SeqCst);
            // Without a tray, hiding would strand the app, so the window just stays.
            if shared.tray.load(Ordering::SeqCst) {
                hide_main_window(&app);
            }
        });
    });
}

fn quit(app: &AppHandle) {
    hide_main_window(app);
    let app = app.clone();
    thread::spawn(move || {
        app.state::<Arc<Shared>>().stop();
        app.exit(0);
    });
}

/// Linux desktops such as stock GNOME have no tray host, where hiding would strand the app.
#[cfg(target_os = "linux")]
fn tray_host_available() -> bool {
    std::process::Command::new("dbus-send")
        .args([
            "--session",
            "--print-reply",
            "--dest=org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus.NameHasOwner",
            "string:org.kde.StatusNotifierWatcher",
        ])
        .output()
        .is_ok_and(|out| String::from_utf8_lossy(&out.stdout).contains("boolean true"))
}

#[cfg(not(target_os = "linux"))]
fn tray_host_available() -> bool {
    true
}

fn setup_tray(app: &tauri::App, logs: Arc<Logs>) -> tauri::Result<()> {
    let show = MenuItem::with_id(app, "show", "Show", true, None::<&str>)?;
    let hide = MenuItem::with_id(app, "hide", "Hide", true, None::<&str>)?;
    let open_logs = MenuItem::with_id(app, "logs", "Open logs folder", true, None::<&str>)?;
    let quit_item = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&show, &hide, &open_logs, &quit_item])?;

    let mut builder = TrayIconBuilder::new()
        .menu(&menu)
        .tooltip("Centrale")
        .on_menu_event(move |app, event| match event.id().as_ref() {
            "show" => focus_main_window(app),
            "hide" => hide_main_window(app),
            "logs" => {
                let path = logs.dir.to_string_lossy().into_owned();
                if let Err(err) = app.opener().open_path(path, None::<&str>) {
                    logs.shell.line(&format!("Could not open the logs folder: {err}"));
                }
            }
            "quit" => request_quit(app),
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                focus_main_window(tray.app_handle());
            }
        });

    if let Some(icon) = app.default_window_icon() {
        builder = builder.icon(icon.clone());
    }

    builder.build(app)?;
    Ok(())
}

fn notify_hidden_once(app: &AppHandle) {
    let Ok(dir) = app.path().app_local_data_dir() else {
        return;
    };
    let marker = dir.join("tray-notice-shown");
    if marker.exists() {
        return;
    }
    let shown = app
        .notification()
        .builder()
        .title("Centrale is still running")
        .body("Runs continue in the background. Use the tray icon to reopen or quit.")
        .show();
    if shown.is_ok() {
        let _ = std::fs::write(marker, b"");
    }
}

pub fn run() {
    let shared = Arc::new(Shared::default());
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            focus_main_window(app);
        }))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_opener::init())
        .manage(shared.clone())
        .invoke_handler(tauri::generate_handler![get_backend_config])
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                let app = window.app_handle();
                api.prevent_close();
                if app.state::<Arc<Shared>>().tray.load(Ordering::SeqCst) {
                    let _ = window.hide();
                    notify_hidden_once(app);
                } else {
                    // Without a tray, closing the window quits.
                    request_quit(app);
                }
            }
        })
        .setup(move |app| {
            let dir = app.path().app_local_data_dir()?.join("logs");
            let logs = Arc::new(Logs {
                shell: Arc::new(RotatingLog::new(dir.join("shell.log"))),
                backend: Arc::new(RotatingLog::new(dir.join("backend.log"))),
                dir,
            });
            logs.shell.line(&format!("Centrale {} starting", app.package_info().version));
            let panic_log = logs.shell.clone();
            std::panic::set_hook(Box::new(move |info| panic_log.line(&format!("panic: {info}"))));

            // A missing appindicator library panics inside the tray crate on Linux.
            let tray_logs = logs.clone();
            let tray = tray_host_available()
                && matches!(
                    std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                        setup_tray(app, tray_logs)
                    })),
                    Ok(Ok(()))
                );
            shared.tray.store(tray, Ordering::SeqCst);
            if !tray {
                logs.shell.line("No system tray; closing the window will quit");
            }

            let handle = app.handle().clone();
            let shared = shared.clone();
            if let Some(config) = dev_config() {
                shared.publish(Some(config));
                focus_main_window(&handle);
            } else {
                thread::spawn(move || supervise(handle, shared, logs));
            }
            Ok(())
        })
        .build(tauri::generate_context!());

    let app = match app {
        Ok(app) => app,
        Err(err) => {
            eprintln!("Centrale could not start: {err}");
            std::process::exit(1);
        }
    };

    app.run(|app, event| {
        if matches!(event, RunEvent::Exit) {
            app.state::<Arc<Shared>>().stop();
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashSet;

    #[test]
    fn token_is_64_lowercase_hex_and_unique() {
        let mut seen = HashSet::new();
        for _ in 0..16 {
            let token = generate_token();
            assert_eq!(token.len(), 64);
            assert!(token.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f')));
            assert!(seen.insert(token), "generated tokens must be unique");
        }
    }

    #[test]
    fn backend_config_builds_loopback_urls_and_camel_case_json() {
        let cfg = build_backend_config(49152, "abcd".to_string());
        let json = serde_json::to_value(&cfg).expect("serialize BackendConfig");
        assert_eq!(json["baseUrl"], "http://127.0.0.1:49152");
        assert_eq!(json["wsUrl"], "ws://127.0.0.1:49152/ws");
        assert_eq!(json["token"], "abcd");
        assert!(json.get("base_url").is_none());
    }
}
