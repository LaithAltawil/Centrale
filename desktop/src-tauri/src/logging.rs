//! Small size-rotating log files. Callers must never pass prompts; the launch token is redacted.
use std::fs::{self, OpenOptions};
use std::io::Write;
#[cfg(test)]
use std::path::Path;
use std::path::PathBuf;
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};

const MAX_BYTES: u64 = 1024 * 1024;
const KEEP: u32 = 3;
const MAX_LINE: usize = 2000;

pub struct RotatingLog {
    path: PathBuf,
    max_bytes: u64,
    lock: Mutex<()>,
}

impl RotatingLog {
    pub fn new(path: PathBuf) -> Self {
        Self::with_limit(path, MAX_BYTES)
    }

    fn with_limit(path: PathBuf, max_bytes: u64) -> Self {
        if let Some(dir) = path.parent() {
            let _ = fs::create_dir_all(dir);
        }
        Self { path, max_bytes, lock: Mutex::new(()) }
    }

    #[cfg(test)]
    pub fn path(&self) -> &Path {
        &self.path
    }

    fn numbered(&self, index: u32) -> PathBuf {
        let mut name = self.path.clone().into_os_string();
        name.push(format!(".{index}"));
        name.into()
    }

    /// Logging is best effort: a full or read-only disk must not stop the app.
    pub fn line(&self, message: &str) {
        let _guard = self.lock.lock().unwrap_or_else(|e| e.into_inner());
        if fs::metadata(&self.path).is_ok_and(|m| m.len() >= self.max_bytes) {
            for index in (1..KEEP).rev() {
                let _ = fs::rename(self.numbered(index), self.numbered(index + 1));
            }
            let _ = fs::rename(&self.path, self.numbered(1));
        }
        if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(&self.path) {
            let short: String = message.chars().take(MAX_LINE).collect();
            let _ = writeln!(file, "{} {short}", timestamp());
        }
    }
}

pub fn redact(line: &str, secret: &str) -> String {
    if secret.is_empty() {
        line.to_string()
    } else {
        line.replace(secret, "[redacted]")
    }
}

/// UTC `YYYY-MM-DDTHH:MM:SSZ` without a date-time dependency.
fn timestamp() -> String {
    let secs = SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_secs());
    format_utc(secs)
}

fn format_utc(secs: u64) -> String {
    let (days, rest) = ((secs / 86_400) as i64, secs % 86_400);
    let z = days + 719_468;
    let era = z / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + i64::from(month <= 2);
    format!(
        "{year:04}-{month:02}-{day:02}T{:02}:{:02}:{:02}Z",
        rest / 3600,
        rest / 60 % 60,
        rest % 60
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn redacts_every_occurrence_of_the_token() {
        assert_eq!(redact("a=abc b=abc", "abc"), "a=[redacted] b=[redacted]");
        assert_eq!(redact("plain", ""), "plain");
    }

    #[test]
    fn formats_utc_timestamps() {
        assert_eq!(format_utc(0), "1970-01-01T00:00:00Z");
        assert_eq!(format_utc(951_827_696), "2000-02-29T12:34:56Z");
    }

    #[test]
    fn rotates_and_keeps_a_bounded_number_of_files() {
        let dir = std::env::temp_dir().join(format!("centrale-log-test-{}", std::process::id()));
        let log = RotatingLog::with_limit(dir.join("shell.log"), 64);
        for i in 0..40 {
            log.line(&format!("entry {i} with some padding to exceed the limit"));
        }
        let count = fs::read_dir(&dir).expect("log dir").count();
        assert_eq!(count, KEEP as usize + 1);
        let _ = fs::remove_dir_all(&dir);
    }
}
