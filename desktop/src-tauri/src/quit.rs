//! Asks before quitting stops active runs. Objectives and the token are never logged.
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::time::{Duration, Instant};

use serde::Deserialize;

/// Total budget for the question to the backend; after it the app quits as if nothing ran.
pub const QUERY_TIMEOUT: Duration = Duration::from_secs(2);
const MAX_RESPONSE: usize = 4 * 1024 * 1024;
const MAX_NAMED: usize = 3;
const MAX_OBJECTIVE: usize = 60;

#[derive(Debug, Deserialize)]
pub struct ActiveRun {
    pub objective: String,
}

/// Active runs on our own backend. Any failure counts as none, so quitting never gets stuck.
pub fn active_runs(port: u16, token: &str, timeout: Duration) -> Vec<ActiveRun> {
    query(port, token, timeout).unwrap_or_default()
}

fn query(port: u16, token: &str, timeout: Duration) -> Option<Vec<ActiveRun>> {
    if token.contains(['\r', '\n']) {
        return None;
    }
    let deadline = Instant::now() + timeout;
    let left = || {
        deadline
            .checked_duration_since(Instant::now())
            .filter(|d| !d.is_zero())
    };
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let mut stream = TcpStream::connect_timeout(&addr, left()?).ok()?;
    stream.set_write_timeout(Some(left()?)).ok()?;
    let request = format!(
        "GET /api/active-runs HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\
         X-Centrale-Token: {token}\r\nConnection: close\r\n\r\n"
    );
    stream.write_all(request.as_bytes()).ok()?;
    let mut response = Vec::new();
    let mut chunk = [0u8; 4096];
    loop {
        stream.set_read_timeout(Some(left()?)).ok()?;
        let n = stream.read(&mut chunk).ok()?;
        response.extend_from_slice(&chunk[..n]);
        // A complete JSON body parses; anything shorter does not.
        if let Some(runs) = parse_response(&response) {
            return Some(runs);
        }
        if n == 0 || response.len() > MAX_RESPONSE {
            return None;
        }
    }
}

fn parse_response(response: &[u8]) -> Option<Vec<ActiveRun>> {
    if !crate::backend::is_http_200(response) {
        return None;
    }
    let body = response.windows(4).position(|w| w == b"\r\n\r\n")? + 4;
    serde_json::from_slice(&response[body..]).ok()
}

/// One line, at most `MAX_OBJECTIVE` characters.
fn shorten(objective: &str) -> String {
    let words: Vec<&str> = objective
        .split(|c: char| c.is_whitespace() || c.is_control())
        .filter(|word| !word.is_empty())
        .collect();
    let line = words.join(" ");
    if line.chars().count() <= MAX_OBJECTIVE {
        return line;
    }
    let cut: String = line.chars().take(MAX_OBJECTIVE - 1).collect();
    format!("{}…", cut.trim_end())
}

pub fn warning_text(runs: &[ActiveRun]) -> String {
    let mut text = match runs.len() {
        1 => "1 run is still active:\n".to_string(),
        n => format!("{n} runs are still active:\n"),
    };
    for run in runs.iter().take(MAX_NAMED) {
        text.push_str(&format!("\n• {}", shorten(&run.objective)));
    }
    if runs.len() > MAX_NAMED {
        text.push_str(&format!("\nand {} more", runs.len() - MAX_NAMED));
    }
    text.push_str("\n\nQuitting stops all active runs.");
    text
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;
    use std::thread;

    fn run(objective: &str) -> ActiveRun {
        ActiveRun {
            objective: objective.to_string(),
        }
    }

    fn serve(reply: &'static str) -> (u16, thread::JoinHandle<String>) {
        let listener = TcpListener::bind(("127.0.0.1", 0)).expect("bind mock server");
        let port = listener.local_addr().expect("local addr").port();
        let server = thread::spawn(move || {
            let (mut stream, _) = listener.accept().expect("accept");
            let mut request = Vec::new();
            let mut chunk = [0u8; 512];
            while !request.ends_with(b"\r\n\r\n") {
                let n = stream.read(&mut chunk).expect("read request");
                if n == 0 {
                    break;
                }
                request.extend_from_slice(&chunk[..n]);
            }
            stream.write_all(reply.as_bytes()).expect("reply");
            // Hold the connection open until the client hangs up.
            let _ = stream.read(&mut chunk);
            String::from_utf8_lossy(&request).into_owned()
        });
        (port, server)
    }

    #[test]
    fn response_parser_accepts_only_a_complete_200_json_list() {
        let ok =
            b"HTTP/1.1 200 OK\r\n\r\n[{\"id\":\"a\",\"objective\":\"x\",\"status\":\"running\"}]";
        assert_eq!(parse_response(ok).expect("runs")[0].objective, "x");
        assert!(parse_response(b"HTTP/1.1 200 OK\r\n\r\n[]")
            .expect("empty")
            .is_empty());
        assert!(parse_response(b"HTTP/1.1 200 OK\r\n\r\n[{\"objective\":").is_none());
        assert!(parse_response(b"HTTP/1.1 200 OK\r\n\r\n{\"detail\":1}").is_none());
        assert!(parse_response(b"HTTP/1.1 404 Not Found\r\n\r\n[]").is_none());
        assert!(parse_response(b"HTTP/1.1 401 Unauthorized\r\n\r\n[]").is_none());
        assert!(parse_response(b"").is_none());
    }

    #[test]
    fn query_sends_the_token_and_reads_the_runs() {
        let (port, server) =
            serve("HTTP/1.1 200 OK\r\nContent-Length: 19\r\n\r\n[{\"objective\":\"x\"}]");
        assert_eq!(active_runs(port, "abc", QUERY_TIMEOUT).len(), 1);
        let request = server.join().expect("join");
        assert!(
            request.starts_with("GET /api/active-runs HTTP/1.1\r\n"),
            "{request}"
        );
        assert!(request.contains("\r\nX-Centrale-Token: abc\r\n"));
    }

    #[test]
    fn a_silent_or_missing_backend_counts_as_no_runs_within_the_timeout() {
        let (port, server) = serve("");
        let started = Instant::now();
        assert!(active_runs(port, "abc", Duration::from_millis(200)).is_empty());
        assert!(started.elapsed() < Duration::from_secs(2));
        server.join().expect("join");
        // The listener is gone now.
        assert!(active_runs(port, "abc", Duration::from_millis(200)).is_empty());
        assert!(active_runs(port, "a\r\nb", QUERY_TIMEOUT).is_empty());
    }

    #[test]
    fn objectives_are_single_short_lines() {
        assert_eq!(shorten("  fix\r\n\tthe\u{0}bug "), "fix the bug");
        let long = shorten(&"é".repeat(200));
        assert_eq!(long.chars().count(), MAX_OBJECTIVE);
        assert!(long.ends_with('…'));
    }

    #[test]
    fn warning_names_at_most_three_runs() {
        let one = warning_text(&[run("a")]);
        assert!(
            one.starts_with("1 run is still active:\n\n• a\n\n"),
            "{one}"
        );
        assert!(!one.contains("more"));
        let five = warning_text(&["a", "b", "c", "d", "e"].map(run));
        assert!(five.starts_with("5 runs are still active:"));
        assert!(five.contains("• c\nand 2 more"), "{five}");
        assert!(!five.contains("• d"));
    }
}
