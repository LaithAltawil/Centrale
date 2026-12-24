use std::io::{self, Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

use rand::rngs::OsRng;
use rand::RngCore;
use serde::Serialize;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, RunEvent, State};

const DEFAULT_DEV_PORT: u16 = 8000;
const HEALTH_TIMEOUT: Duration = Duration::from_secs(20);
const HEALTH_POLL_INTERVAL: Duration = Duration::from_millis(100);
const HEALTH_IO_TIMEOUT: Duration = Duration::from_millis(500);

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct BackendConfig {
    pub base_url: String,
    pub ws_url: String,
    pub token: String,
}

struct BackendState {
    config: BackendConfig,
    child: Mutex<Option<Child>>,
}

#[tauri::command]
fn get_backend_config(state: State<'_, BackendState>) -> BackendConfig {
    state.config.clone()
}

pub fn generate_token() -> String {
    let mut bytes = [0u8; 32];
    OsRng.fill_bytes(&mut bytes);
    let mut hex = String::with_capacity(64);
    for byte in bytes {
        use std::fmt::Write as _;
        let _ = write!(hex, "{byte:02x}");
    }
    hex
}

pub fn build_backend_config(port: u16, token: String) -> BackendConfig {
    BackendConfig {
        base_url: format!("http://127.0.0.1:{port}"),
        ws_url: format!("ws://127.0.0.1:{port}/ws"),
        token,
    }
}

pub fn allocate_loopback_port() -> io::Result<u16> {
    let listener = TcpListener::bind(("127.0.0.1", 0))?;
    let port = listener.local_addr()?.port();
    drop(listener);
    Ok(port)
}

fn parse_dev_port() -> u16 {
    std::env::var("CENTRALE_PORT")
        .ok()
        .and_then(|raw| raw.trim().parse::<u16>().ok())
        .filter(|port| *port > 0)
        .unwrap_or(DEFAULT_DEV_PORT)
}

fn is_dev_backend_mode() -> bool {
    std::env::var("CENTRALE_DEV_BACKEND").as_deref() == Ok("1")
}

fn sidecar_candidates(exe_dir: &Path) -> Vec<PathBuf> {
    let names: &[&str] = if cfg!(windows) {
        &[
            "centrale-backend.exe",
            "centrale-backend-x86_64-pc-windows-msvc.exe",
        ]
    } else if cfg!(target_os = "macos") {
        &[
            "centrale-backend",
            "centrale-backend-aarch64-apple-darwin",
            "centrale-backend-x86_64-apple-darwin",
        ]
    } else {
        &[
            "centrale-backend",
            "centrale-backend-x86_64-unknown-linux-gnu",
        ]
    };

    let mut paths = Vec::with_capacity(names.len() * 2);
    for name in names {
        paths.push(exe_dir.join(name));
    }
    for name in names {
        paths.push(exe_dir.join("binaries").join(name));
    }
    paths
}

fn resolve_sidecar_path() -> Result<PathBuf, String> {
    let exe_path = std::env::current_exe()
        .map_err(|err| format!("Could not resolve current executable path: {err}"))?;
    let exe_dir = exe_path
        .parent()
        .ok_or_else(|| "Current executable has no parent directory".to_string())?;
    sidecar_candidates(exe_dir)
        .into_iter()
        .find(|candidate| candidate.is_file())
        .ok_or_else(|| {
            format!(
                "Bundled backend sidecar not found beside {}",
                exe_dir.display()
            )
        })
}

fn spawn_sidecar(port: u16, data_dir: &Path, token: &str) -> io::Result<Child> {
    let sidecar_path = resolve_sidecar_path()
        .map_err(|message| io::Error::new(io::ErrorKind::NotFound, message))?;
    let mut cmd = Command::new(sidecar_path);
    cmd.env("CENTRALE_PORT", port.to_string())
        .env("CENTRALE_DATA_DIR", data_dir)
        .env("CENTRALE_TOKEN", token)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    cmd.spawn()
}

fn is_http_200(response: &[u8]) -> bool {
    let first_line = response
        .split(|byte| *byte == b'\n')
        .next()
        .unwrap_or_default();
    let status_line = match std::str::from_utf8(first_line) {
        Ok(line) => line.trim_end_matches('\r'),
        Err(_) => return false,
    };
    let mut parts = status_line.split_whitespace();
    let Some(version) = parts.next() else {
        return false;
    };
    let Some(code) = parts.next() else {
        return false;
    };
    (version == "HTTP/1.1" || version == "HTTP/1.0") && code == "200"
}

fn probe_health(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, HEALTH_IO_TIMEOUT) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(HEALTH_IO_TIMEOUT));
    let _ = stream.set_write_timeout(Some(HEALTH_IO_TIMEOUT));

    let request = format!(
        "GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
    );
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }

    let mut buffer = [0u8; 256];
    match stream.read(&mut buffer) {
        Ok(n) if n > 0 => is_http_200(&buffer[..n]),
        _ => false,
    }
}

fn wait_for_health(port: u16, timeout: Duration, mut child: Option<&mut Child>) -> Result<(), String> {
    let deadline = Instant::now() + timeout;
    loop {
        if let Some(proc_handle) = child.as_deref_mut() {
            match proc_handle.try_wait() {
                Ok(Some(status)) => {
                    return Err(format!(
                        "Backend sidecar exited before becoming healthy (status: {status})"
                    ));
                }
                Ok(None) => {}
                Err(err) => {
                    return Err(format!("Failed to check backend sidecar status: {err}"));
                }
            }
        }

        if probe_health(port) {
            return Ok(());
        }

        if Instant::now() >= deadline {
            return Err(format!(
                "Timed out waiting for backend health check on http://127.0.0.1:{port}/api/health"
            ));
        }
        thread::sleep(HEALTH_POLL_INTERVAL);
    }
}

fn shutdown_child(child_slot: &Mutex<Option<Child>>) {
    if let Ok(mut guard) = child_slot.lock() {
        if let Some(mut child) = guard.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

fn focus_main_window(app: &AppHandle) {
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

fn setup_tray(app: &tauri::App) -> tauri::Result<()> {
    let show_item = MenuItem::with_id(app, "show", "Show", true, None::<&str>)?;
    let hide_item = MenuItem::with_id(app, "hide", "Hide", true, None::<&str>)?;
    let quit_item = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&show_item, &hide_item, &quit_item])?;

    let mut builder = TrayIconBuilder::new()
        .menu(&menu)
        .tooltip("Centrale")
        .on_menu_event(|app, event| match event.id().as_ref() {
            "show" => focus_main_window(app),
            "hide" => hide_main_window(app),
            "quit" => {
                if let Some(state) = app.try_state::<BackendState>() {
                    shutdown_child(&state.child);
                }
                app.exit(0);
            }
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

pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            focus_main_window(app);
        }))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_notification::init())
        .invoke_handler(tauri::generate_handler![get_backend_config])
        .setup(|app| {
            let state = if is_dev_backend_mode() {
                let port = parse_dev_port();
                let token = std::env::var("CENTRALE_TOKEN").unwrap_or_default();
                BackendState {
                    config: build_backend_config(port, token),
                    child: Mutex::new(None),
                }
            } else {
                let data_dir = app
                    .path()
                    .app_local_data_dir()
                    .map_err(|err| io::Error::new(io::ErrorKind::Other, err.to_string()))?;
                std::fs::create_dir_all(&data_dir)?;

                let port = allocate_loopback_port()?;
                let token = generate_token();
                let mut child = spawn_sidecar(port, &data_dir, &token)?;
                if let Err(err) = wait_for_health(port, HEALTH_TIMEOUT, Some(&mut child)) {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(io::Error::new(io::ErrorKind::TimedOut, err).into());
                }

                BackendState {
                    config: build_backend_config(port, token),
                    child: Mutex::new(Some(child)),
                }
            };

            app.manage(state);
            setup_tray(app)?;
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Centrale desktop application");

    app.run(|app_handle, event| {
        if matches!(event, RunEvent::ExitRequested { .. } | RunEvent::Exit) {
            if let Some(state) = app_handle.try_state::<BackendState>() {
                shutdown_child(&state.child);
            }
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
            assert!(
                token
                    .bytes()
                    .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)),
                "token must contain only lowercase hex digits"
            );
            assert!(seen.insert(token), "generated tokens must be unique");
        }
    }

    #[test]
    fn backend_config_builds_loopback_urls_and_camel_case_json() {
        let cfg = build_backend_config(49152, "abcd".to_string());
        assert_eq!(cfg.base_url, "http://127.0.0.1:49152");
        assert_eq!(cfg.ws_url, "ws://127.0.0.1:49152/ws");
        assert_eq!(cfg.token, "abcd");

        let json = serde_json::to_value(&cfg).expect("serialize BackendConfig");
        assert_eq!(json["baseUrl"], "http://127.0.0.1:49152");
        assert_eq!(json["wsUrl"], "ws://127.0.0.1:49152/ws");
        assert_eq!(json["token"], "abcd");
        assert!(json.get("base_url").is_none());
        assert!(json.get("ws_url").is_none());
    }

    #[test]
    fn allocate_loopback_port_returns_nonzero_port() {
        let port = allocate_loopback_port().expect("allocate ephemeral port");
        assert!(port > 0);
        let rebound = TcpListener::bind(("127.0.0.1", port));
        assert!(rebound.is_ok(), "allocated port should be free to rebind");
    }

    #[test]
    fn http_200_parser_handles_valid_and_invalid_responses() {
        assert!(is_http_200(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}"));
        assert!(is_http_200(b"HTTP/1.0 200 OK\r\n\r\n"));
        assert!(!is_http_200(b"HTTP/1.1 404 Not Found\r\n\r\n"));
        assert!(!is_http_200(b"HTTP/1.1 500 Internal Server Error\r\n\r\n"));
        assert!(!is_http_200(b"HTTP/1.1 2000 Weird\r\n\r\n"));
        assert!(!is_http_200(b""));
        assert!(!is_http_200(&[0xff, 0xfe]));
    }

    #[test]
    fn wait_for_health_succeeds_against_loopback_listener() {
        let listener = TcpListener::bind(("127.0.0.1", 0)).expect("bind mock health server");
        let port = listener.local_addr().expect("local addr").port();

        let server = thread::spawn(move || {
            if let Ok((mut stream, _)) = listener.accept() {
                let mut req = [0u8; 512];
                let _ = stream.read(&mut req);
                let body = r#"{"ok":true,"version":"1.0.0"}"#;
                let resp = format!(
                    "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                    body.len(),
                    body
                );
                let _ = stream.write_all(resp.as_bytes());
                let _ = stream.flush();
            }
        });

        let result = wait_for_health(port, Duration::from_secs(3), None);
        assert!(result.is_ok(), "health probe should succeed: {result:?}");
        server.join().expect("join mock health server");
    }
}
