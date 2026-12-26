//! Lifetime of the bundled backend process.
//!
//! The backend binds an ephemeral port itself and reports it on a stdout pipe that only this
//! process reads, so the launch token is only ever pointed at a server our child owns.
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::Path;
use std::process::{Child, ChildStdin, Command, ExitStatus, Stdio};
use std::sync::{mpsc, Arc};
use std::thread;
use std::time::{Duration, Instant};

use crate::logging::{redact, RotatingLog};

pub const STARTUP_TIMEOUT: Duration = Duration::from_secs(60);
pub const SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(8);
pub const POLL_INTERVAL: Duration = Duration::from_millis(100);
const HEALTH_IO_TIMEOUT: Duration = Duration::from_millis(500);

pub struct Backend {
    child: Child,
    stdin: Option<ChildStdin>,
    #[cfg(windows)]
    job: Option<job::Job>,
}

impl Backend {
    /// Spawn the backend. The receiver yields the port once the backend is listening.
    ///
    /// On Linux the parent-death signal follows the spawning *thread*, so call this from a
    /// thread that lives as long as the application.
    pub fn spawn(
        exe: &Path,
        data_dir: &Path,
        token: &str,
        log: Arc<RotatingLog>,
    ) -> io::Result<(Self, mpsc::Receiver<u16>)> {
        let mut cmd = Command::new(exe);
        cmd.env("CENTRALE_PORT", "0")
            .env("CENTRALE_DATA_DIR", data_dir)
            .env("CENTRALE_TOKEN", token)
            .env("CENTRALE_STDIN_SHUTDOWN", "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        configure(&mut cmd);
        let mut child = cmd.spawn()?;

        #[cfg(windows)]
        let job = match job::Job::containing(&child) {
            Ok(job) => Some(job),
            Err(err) => {
                log.line(&format!("Could not place the backend in a job object: {err}"));
                None
            }
        };

        let (ready_tx, ready_rx) = mpsc::channel();
        if let Some(out) = child.stdout.take() {
            pump(out, log.clone(), token.to_string(), Some(ready_tx));
        }
        if let Some(err) = child.stderr.take() {
            pump(err, log, token.to_string(), None);
        }
        let stdin = child.stdin.take();
        Ok((
            Self {
                child,
                stdin,
                #[cfg(windows)]
                job,
            },
            ready_rx,
        ))
    }

    pub fn id(&self) -> u32 {
        self.child.id()
    }

    pub fn exit_status(&mut self) -> Option<ExitStatus> {
        self.child.try_wait().ok().flatten()
    }

    /// Ask the backend to stop by closing its stdin, then kill whatever is left of the tree.
    /// Returns true when the backend exited by itself within the timeout.
    pub fn shutdown(mut self, timeout: Duration) -> bool {
        #[cfg(target_os = "linux")]
        let tree = linux::descendants(self.child.id());
        drop(self.stdin.take());
        let deadline = Instant::now() + timeout;
        let mut graceful = false;
        while Instant::now() < deadline {
            if self.exit_status().is_some() {
                graceful = true;
                break;
            }
            thread::sleep(POLL_INTERVAL);
        }
        #[cfg(windows)]
        if let Some(job) = &self.job {
            job.terminate();
        }
        #[cfg(target_os = "linux")]
        linux::kill_tree(self.child.id(), tree);
        let _ = self.child.kill();
        let _ = self.child.wait();
        graceful
    }
}

fn configure(cmd: &mut Command) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    #[cfg(target_os = "linux")]
    {
        use std::os::unix::process::CommandExt;
        // AppImage injects library paths that must not reach the backend or the provider CLIs.
        if std::env::var_os("APPIMAGE").is_some() {
            for name in ["LD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH"] {
                cmd.env_remove(name);
            }
        }
        cmd.process_group(0);
        // SAFETY: prctl is async-signal-safe and touches no memory of the parent.
        unsafe {
            cmd.pre_exec(|| {
                if libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGTERM) != 0 {
                    return Err(io::Error::last_os_error());
                }
                Ok(())
            });
        }
    }
}

fn parse_ready(line: &str) -> Option<u16> {
    let value: serde_json::Value = serde_json::from_str(line).ok()?;
    if value.get("event")?.as_str()? != "ready" {
        return None;
    }
    u16::try_from(value.get("port")?.as_u64()?).ok().filter(|port| *port > 0)
}

/// Drain a child pipe into the backend log so the child can never block on a full pipe.
fn pump<R: Read + Send + 'static>(
    stream: R,
    log: Arc<RotatingLog>,
    token: String,
    ready: Option<mpsc::Sender<u16>>,
) {
    thread::spawn(move || {
        let mut reader = BufReader::new(stream);
        let mut buffer = Vec::new();
        loop {
            buffer.clear();
            // Cap each read so output without newlines cannot grow memory without bound.
            match reader.by_ref().take(8192).read_until(b'\n', &mut buffer) {
                Ok(0) | Err(_) => break,
                Ok(_) => {}
            }
            let line = String::from_utf8_lossy(&buffer);
            let line = line.trim_end();
            if let (Some(tx), Some(port)) = (&ready, parse_ready(line)) {
                let _ = tx.send(port);
            }
            if !line.is_empty() {
                log.line(&redact(line, &token));
            }
        }
    });
}

pub fn is_http_200(response: &[u8]) -> bool {
    let first_line = response.split(|byte| *byte == b'\n').next().unwrap_or_default();
    let Ok(line) = std::str::from_utf8(first_line) else {
        return false;
    };
    let mut parts = line.split_whitespace();
    matches!(parts.next(), Some("HTTP/1.1" | "HTTP/1.0")) && parts.next() == Some("200")
}

/// Unauthenticated health probe: the token is never sent from here.
pub fn probe_health(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, HEALTH_IO_TIMEOUT) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(HEALTH_IO_TIMEOUT));
    let _ = stream.set_write_timeout(Some(HEALTH_IO_TIMEOUT));
    let request =
        format!("GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n");
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut buffer = [0u8; 256];
    matches!(stream.read(&mut buffer), Ok(n) if n > 0 && is_http_200(&buffer[..n]))
}

#[cfg(windows)]
mod job {
    use std::io;
    use std::os::windows::io::AsRawHandle;
    use std::process::Child;

    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, TerminateJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };

    /// Closing the last handle (including when this process dies) kills every member.
    pub struct Job(usize);

    impl Job {
        pub fn containing(child: &Child) -> io::Result<Self> {
            // SAFETY: plain Win32 calls with a zero-initialised, correctly sized structure and
            // handles that are valid for the duration of each call.
            unsafe {
                let handle = CreateJobObjectW(std::ptr::null(), std::ptr::null());
                if handle.is_null() {
                    return Err(io::Error::last_os_error());
                }
                let job = Self(handle as usize);
                let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
                info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                if SetInformationJobObject(
                    handle,
                    JobObjectExtendedLimitInformation,
                    std::ptr::addr_of!(info).cast(),
                    std::mem::size_of_val(&info) as u32,
                ) == 0
                    || AssignProcessToJobObject(handle, child.as_raw_handle() as HANDLE) == 0
                {
                    return Err(io::Error::last_os_error());
                }
                Ok(job)
            }
        }

        pub fn terminate(&self) {
            // SAFETY: the handle is owned by self and still open.
            unsafe { TerminateJobObject(self.0 as HANDLE, 1) };
        }
    }

    impl Drop for Job {
        fn drop(&mut self) {
            // SAFETY: the handle is owned by self and closed exactly once.
            unsafe { CloseHandle(self.0 as HANDLE) };
        }
    }
}

#[cfg(target_os = "linux")]
mod linux {
    use std::fs;

    /// (parent pid, start time) from /proc/<pid>/stat.
    fn stat(pid: u32) -> Option<(u32, u64)> {
        let text = fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
        let fields: Vec<&str> = text.rsplit_once(')')?.1.split_whitespace().collect();
        Some((fields.get(1)?.parse().ok()?, fields.get(19)?.parse().ok()?))
    }

    /// Provider CLIs start their own sessions, so the process group alone does not cover them.
    pub fn descendants(root: u32) -> Vec<(u32, u64)> {
        let Ok(entries) = fs::read_dir("/proc") else {
            return Vec::new();
        };
        let all: Vec<(u32, u32, u64)> = entries
            .filter_map(|e| e.ok()?.file_name().to_str()?.parse::<u32>().ok())
            .filter_map(|pid| stat(pid).map(|(parent, start)| (pid, parent, start)))
            .collect();
        let mut found: Vec<(u32, u64)> = Vec::new();
        let mut frontier = vec![root];
        while let Some(parent) = frontier.pop() {
            for &(pid, ppid, start) in &all {
                if ppid == parent && !found.iter().any(|f| f.0 == pid) {
                    found.push((pid, start));
                    frontier.push(pid);
                }
            }
        }
        found
    }

    pub fn kill_tree(root: u32, mut known: Vec<(u32, u64)>) {
        known.extend(descendants(root));
        // SAFETY: signalling only; start times guard against reused pids.
        unsafe { libc::kill(-(root as i32), libc::SIGKILL) };
        for (pid, start) in known {
            if stat(pid).is_some_and(|(_, now)| now == start) {
                unsafe { libc::kill(pid as i32, libc::SIGKILL) };
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;

    #[test]
    fn ready_line_parser_accepts_only_the_ready_event() {
        assert_eq!(parse_ready(r#"{"event":"ready","host":"127.0.0.1","port":5123}"#), Some(5123));
        assert_eq!(parse_ready(r#"{"event":"ready","port":0}"#), None);
        assert_eq!(parse_ready(r#"{"event":"ready","port":70000}"#), None);
        assert_eq!(parse_ready(r#"{"event":"other","port":1}"#), None);
        assert_eq!(parse_ready("WARNING something"), None);
    }

    #[test]
    fn http_200_parser_handles_valid_and_invalid_responses() {
        assert!(is_http_200(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}"));
        assert!(is_http_200(b"HTTP/1.0 200 OK\r\n\r\n"));
        assert!(!is_http_200(b"HTTP/1.1 404 Not Found\r\n\r\n"));
        assert!(!is_http_200(b"HTTP/1.1 2000 Weird\r\n\r\n"));
        assert!(!is_http_200(b""));
        assert!(!is_http_200(&[0xff, 0xfe]));
    }

    #[test]
    fn health_probe_succeeds_against_a_loopback_listener() {
        let listener = TcpListener::bind(("127.0.0.1", 0)).expect("bind mock server");
        let port = listener.local_addr().expect("local addr").port();
        let server = thread::spawn(move || {
            if let Ok((mut stream, _)) = listener.accept() {
                let mut req = [0u8; 512];
                let _ = stream.read(&mut req);
                let _ = stream.write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n");
            }
        });
        assert!(probe_health(port));
        server.join().expect("join mock server");
    }

    /// Runs against a real built sidecar when CENTRALE_TEST_SIDECAR points at it.
    #[test]
    fn real_sidecar_starts_stops_gracefully_and_dies_with_its_handle() {
        let Some(exe) = std::env::var_os("CENTRALE_TEST_SIDECAR") else {
            eprintln!("skipped: CENTRALE_TEST_SIDECAR is not set");
            return;
        };
        let dir = std::env::temp_dir().join(format!("centrale-sidecar-test-{}", std::process::id()));
        std::fs::create_dir_all(&dir).expect("data dir");
        let log = Arc::new(RotatingLog::new(dir.join("backend.log")));

        let start = || {
            let (backend, ready) =
                Backend::spawn(Path::new(&exe), &dir, "test-token", log.clone()).expect("spawn");
            let port = ready.recv_timeout(STARTUP_TIMEOUT).expect("ready line");
            assert!(probe_health(port), "health");
            (backend, port)
        };

        let (backend, port) = start();
        assert!(backend.shutdown(SHUTDOWN_TIMEOUT), "graceful stop");
        assert!(!probe_health(port));
        let text = std::fs::read_to_string(log.path()).expect("backend log");
        assert!(text.contains("stopped cleanly"), "lifespan shutdown: {text}");
        assert!(!text.contains("test-token"));

        // Dropping without shutdown is what a crashing shell looks like to the OS.
        let (backend, port) = start();
        drop(backend);
        let deadline = Instant::now() + SHUTDOWN_TIMEOUT;
        while probe_health(port) && Instant::now() < deadline {
            thread::sleep(POLL_INTERVAL);
        }
        assert!(!probe_health(port), "backend outlived its owner");
        thread::sleep(Duration::from_millis(500));
        let _ = std::fs::remove_dir_all(&dir);
    }
}
