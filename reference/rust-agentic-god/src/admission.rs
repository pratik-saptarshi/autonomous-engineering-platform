//! Check-only port of the admission logic in `agent-safe`.
//!
//! The library never execs the requested program and never writes to the host. It reads
//! pinned files, monitor records, services, storage and the current directory exactly as
//! the launcher does, and returns an admission event plus the governed environment.

use std::collections::BTreeMap;
use std::fmt;
use std::fs::{self, File, OpenOptions};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use crate::config::{ConfigError, HostConfig, load_pins};
use crate::json::{self, Json};
use crate::sha256::hex_digest;

pub const GIB: u64 = 1024 * 1024 * 1024;
pub const BLOCKED_ENV: [&str; 14] = [
    "CARGO_HOME",
    "RUSTUP_HOME",
    "RUSTC",
    "RUSTDOC",
    "RUSTFLAGS",
    "RUSTDOCFLAGS",
    "RUSTC_WRAPPER",
    "RUSTC_WORKSPACE_WRAPPER",
    "CARGO_ENCODED_RUSTFLAGS",
    "CARGO_ENCODED_RUSTDOCFLAGS",
    "CARGO_POLICY_ACTIVE",
    "CARGO_POLICY_SUPERVISOR_ACTIVE",
    "CARGO_SAFE_CATEGORY",
    "CARGO_SAFE_MODE",
];
pub const BLOCKED_PREFIXES: [&str; 3] = ["CARGO_SAFE_", "CARGO_ALIAS_", "CARGO_TARGET_"];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AdmissionHold(pub String);

impl fmt::Display for AdmissionHold {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for AdmissionHold {}

fn require(ok: bool, message: impl Into<String>) -> Result<(), AdmissionHold> {
    if ok {
        Ok(())
    } else {
        Err(AdmissionHold(message.into()))
    }
}

pub trait Probes {
    fn euid(&self) -> u32;
    fn uid(&self) -> u32;
    fn boot_identity(&self) -> Result<String, String>;
    fn service_registered(&self, label: &str) -> bool;
    fn now_epoch(&self) -> i64;
    fn cwd(&self) -> Result<PathBuf, String>;
    fn is_mount(&self, path: &Path) -> bool;
    fn free_bytes(&self, path: &Path) -> u64;
}

#[derive(Debug, Clone, Default)]
pub struct LiveProbes;

#[cfg(unix)]
extern "C" {
    fn geteuid() -> u32;
    fn getuid() -> u32;
}

impl Probes for LiveProbes {
    fn euid(&self) -> u32 {
        #[cfg(unix)]
        unsafe {
            geteuid()
        }
        #[cfg(not(unix))]
        1
    }

    fn uid(&self) -> u32 {
        #[cfg(unix)]
        unsafe {
            getuid()
        }
        #[cfg(not(unix))]
        1
    }

    fn boot_identity(&self) -> Result<String, String> {
        let output = std::process::Command::new("/usr/sbin/sysctl")
            .args(["-n", "kern.boottime"])
            .output()
            .map_err(|exc| format!("Boot identity unavailable: {exc}"))?;
        if !output.status.success() {
            return Err("Boot identity unavailable".to_string());
        }
        let text = String::from_utf8_lossy(&output.stdout);
        let sec = field_after(&text, "sec").ok_or_else(|| "Boot identity unavailable".to_string())?;
        let usec =
            field_after(&text, "usec").ok_or_else(|| "Boot identity unavailable".to_string())?;
        Ok(format!("{sec}:{usec}"))
    }

    fn service_registered(&self, label: &str) -> bool {
        let target = format!("gui/{}/{}", self.uid(), label);
        std::process::Command::new("/bin/launchctl")
            .args(["print", &target])
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null())
            .status()
            .map(|status| status.success())
            .unwrap_or(false)
    }

    fn now_epoch(&self) -> i64 {
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|duration| duration.as_secs() as i64)
            .unwrap_or(0)
    }

    fn cwd(&self) -> Result<PathBuf, String> {
        std::env::current_dir()
            .and_then(|path| path.canonicalize())
            .map_err(|exc| exc.to_string())
    }

    fn is_mount(&self, path: &Path) -> bool {
        let path = match path.canonicalize() {
            Ok(path) => path,
            Err(_) => return false,
        };
        let parent = match path.parent() {
            Some(parent) => parent,
            None => return true,
        };
        use std::os::unix::fs::MetadataExt;
        match (fs::metadata(&path), fs::metadata(parent)) {
            (Ok(child), Ok(parent)) => child.dev() != parent.dev(),
            _ => false,
        }
    }

    fn free_bytes(&self, path: &Path) -> u64 {
        let output = match std::process::Command::new("/bin/df")
            .args(["-Pk", &path.display().to_string()])
            .output()
        {
            Ok(output) if output.status.success() => output,
            _ => return 0,
        };
        let text = String::from_utf8_lossy(&output.stdout);
        let line = text.lines().nth(1).unwrap_or("");
        let available_kb = line.split_whitespace().nth(3).and_then(|v| v.parse::<u64>().ok());
        available_kb.map(|kb| kb.saturating_mul(1024)).unwrap_or(0)
    }
}

fn field_after(text: &str, name: &str) -> Option<String> {
    let index = text.find(&format!("{name} = "))? + name.len() + 3;
    let rest = &text[index..];
    let digits: String = rest.chars().take_while(|ch| ch.is_ascii_digit()).collect();
    if digits.is_empty() {
        None
    } else {
        Some(digits)
    }
}

pub fn safe_json(path: &Path, uid: u32) -> Result<Json, AdmissionHold> {
    let file = open_no_follow(path).map_err(|exc| {
        AdmissionHold(format!(
            "Monitoring record unreadable: {} ({})",
            path.display(),
            exc
        ))
    })?;
    let metadata = file
        .metadata()
        .map_err(|_| AdmissionHold("Unsafe monitoring record".to_string()))?;
    use std::os::unix::fs::MetadataExt;
    let mode = metadata.mode();
    require(
        metadata.file_type().is_file()
            && metadata.uid() == uid
            && metadata.nlink() == 1
            && mode & 0o077 == 0
            && metadata.len() <= 65536,
        "Unsafe monitoring record",
    )?;
    let mut bytes = Vec::new();
    file.take(65537)
        .read_to_end(&mut bytes)
        .map_err(|_| AdmissionHold("Monitoring record unreadable".to_string()))?;
    let text = String::from_utf8(bytes)
        .map_err(|_| AdmissionHold(format!("Monitoring record is not valid JSON: {}", path.display())))?;
    json::parse(&text).map_err(|_| {
        AdmissionHold(format!(
            "Monitoring record is not valid JSON: {}",
            path.display()
        ))
    })
}

#[cfg(target_os = "macos")]
const O_NOFOLLOW: i32 = 0x0100;
#[cfg(target_os = "macos")]
const O_NONBLOCK: i32 = 0x0004;
#[cfg(target_os = "linux")]
const O_NOFOLLOW: i32 = 0o400000;
#[cfg(target_os = "linux")]
const O_NONBLOCK: i32 = 0o4000;

fn open_no_follow(path: &Path) -> std::io::Result<File> {
    use std::os::unix::fs::OpenOptionsExt;
    OpenOptions::new()
        .read(true)
        .custom_flags(O_NOFOLLOW | O_NONBLOCK)
        .open(path)
}

pub fn preflight(cfg: &HostConfig, probes: &dyn Probes) -> Result<PathBuf, AdmissionHold> {
    require(probes.euid() != 0, "Do not run as root")?;
    if let Some(expected_home) = &cfg.expected_home {
        require(
            &cfg.home == expected_home,
            "Unexpected home",
        )?;
    }

    for (path, expected) in &cfg.pins {
        let metadata = fs::symlink_metadata(path);
        let ok = metadata
            .map(|metadata| {
                metadata.file_type().is_file()
                    && !metadata.file_type().is_symlink()
                    && fs::read(path)
                        .map(|bytes| hex_digest(&bytes) == *expected)
                        .unwrap_or(false)
            })
            .unwrap_or(false);
        require(ok, format!("Fingerprint mismatch: {}", path.display()))?;
    }

    for marker in [cfg.active_intent(), cfg.lifecycle_hold()] {
        require(
            fs::symlink_metadata(&marker).is_err(),
            format!("Execution interlock present: {}", marker.file_name().map(|name| name.to_string_lossy().into_owned()).unwrap_or_default()),
        )?;
    }

    let boot = probes
        .boot_identity()
        .map_err(|message| AdmissionHold(message))?;
    let now = probes.now_epoch();
    for (path, limit) in [
        (cfg.heartbeat_path(), cfg.heartbeat_max_age),
        (cfg.observer_path(), cfg.observer_max_age),
    ] {
        let record = safe_json(&path, probes.uid())?;
        let healthy = record
            .get("timestamp_utc")
            .and_then(Json::as_str)
            .and_then(parse_rfc3339)
            .map(|timestamp| now - timestamp)
            .is_some_and(|age| (-5..=limit).contains(&age))
            && record.get("boot").and_then(Json::as_str) == Some(boot.as_str())
            && record.get("status").and_then(Json::as_str) == Some("NORMAL")
            && record.get("observation_only").and_then(Json::as_bool) == Some(true);
        require(
            healthy,
            format!("Monitoring unhealthy: {}", path.display()),
        )?;
    }

    for label in &cfg.services {
        require(
            probes.service_registered(label),
            format!("Monitoring service unavailable: {label}"),
        )?;
    }

    let cwd = probes
        .cwd()
        .map_err(|message| AdmissionHold(format!("Workspace unavailable: {message}")))?;
    require(
        cfg.approved_roots.iter().any(|root| cwd.starts_with(root)),
        "Workspace outside approved development roots",
    )?;
    for protected in &cfg.protected {
        require(
            !cwd.starts_with(protected) && !protected.starts_with(&cwd),
            "Protected workspace boundary",
        )?;
    }

    require(
        probes.is_mount(&cfg.build_volume)
            && probes.free_bytes(&cfg.home) >= cfg.min_data_gib * GIB
            && probes.free_bytes(&cfg.build_volume) >= cfg.min_build_gib * GIB,
        "Storage admission failure",
    )?;
    Ok(cwd)
}

pub fn normalize_env(
    cfg: &HostConfig,
    environ: &BTreeMap<String, String>,
) -> Result<BTreeMap<String, String>, AdmissionHold> {
    for name in environ.keys() {
        require(
            !BLOCKED_ENV.contains(&name.as_str())
                && !BLOCKED_PREFIXES.iter().any(|prefix| name.starts_with(prefix))
                && (!name.starts_with("CARGO_BUILD_") || name == "CARGO_BUILD_JOBS"),
            format!("Conflicting inherited environment: {name}"),
        )?;
    }

    let mut env = environ.clone();
    let existing_path = env
        .get("PATH")
        .cloned()
        .unwrap_or_else(|| "/usr/bin:/bin".to_string());
    let dispatcher_parent = cfg
        .dispatcher
        .parent()
        .map(|path| path.display().to_string())
        .unwrap_or_default();
    env.insert(
        "PATH".to_string(),
        format!("{dispatcher_parent}:{existing_path}"),
    );
    env.insert("CARGO_BUILD_JOBS".to_string(), cfg.max_jobs.to_string());
    env.insert("CARGO_SAFE_MODE".to_string(), "standard".to_string());
    env.insert("CARGO_SAFE_CACHE".to_string(), "0".to_string());
    env.insert("CARGO_NET_OFFLINE".to_string(), "true".to_string());

    let resolved = find_in_path("cargo", &env["PATH"]);
    let dispatcher = cfg.dispatcher.canonicalize().unwrap_or_else(|_| cfg.dispatcher.clone());
    require(
        resolved
            .and_then(|path| path.canonicalize().ok())
            .is_some_and(|path| path == dispatcher),
        "Managed Cargo resolution failure",
    )?;
    Ok(env)
}

fn find_in_path(name: &str, path: &str) -> Option<PathBuf> {
    for directory in path.split(':') {
        let candidate = Path::new(directory).join(name);
        if let Ok(metadata) = candidate.metadata() {
            use std::os::unix::fs::PermissionsExt;
            if metadata.is_file() && metadata.permissions().mode() & 0o111 != 0 {
                return Some(candidate);
            }
        }
    }
    None
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AdmissionEvent {
    pub workspace: PathBuf,
    pub cargo: PathBuf,
    pub jobs: u32,
    pub cache: bool,
    pub offline: bool,
}

impl AdmissionEvent {
    pub fn to_json(&self) -> String {
        format!(
            "{{\"event\":\"AGENT_ADMISSION\",\"workspace\":\"{}\",\"cargo\":\"{}\",\"jobs\":{},\"cache\":{},\"offline\":{}}}",
            escape(&self.workspace.display().to_string()),
            escape(&self.cargo.display().to_string()),
            self.jobs,
            self.cache,
            self.offline
        )
    }
}

fn escape(value: &str) -> String {
    value
        .replace('\\', "\\\\")
        .replace('"', "\\\"")
        .replace('\n', "\\n")
        .replace('\r', "\\r")
        .replace('\t', "\\t")
}

pub fn admission_event(cfg: &HostConfig, cwd: PathBuf) -> AdmissionEvent {
    AdmissionEvent {
        workspace: cwd,
        cargo: cfg.dispatcher.clone(),
        jobs: cfg.max_jobs,
        cache: false,
        offline: true,
    }
}

pub fn check(
    cfg: &HostConfig,
    probes: &dyn Probes,
    environ: &BTreeMap<String, String>,
) -> Result<(AdmissionEvent, BTreeMap<String, String>), AdmissionHold> {
    let cwd = preflight(cfg, probes)?;
    let env = normalize_env(cfg, environ)?;
    Ok((admission_event(cfg, cwd), env))
}

pub fn parse_rfc3339(text: &str) -> Option<i64> {
    let bytes = text.as_bytes();
    if bytes.len() < 20 {
        return None;
    }
    let year = parse_digits(text, 0, 4)? as i64;
    let month = parse_digits(text, 5, 2)?;
    let day = parse_digits(text, 8, 2)?;
    let hour = parse_digits(text, 11, 2)?;
    let minute = parse_digits(text, 14, 2)?;
    let second = parse_digits(text, 17, 2)?;
    if !(1..=12).contains(&month)
        || !(1..=31).contains(&day)
        || hour > 23
        || minute > 59
        || second > 60
    {
        return None;
    }
    if bytes.get(4) != Some(&b'-')
        || bytes.get(7) != Some(&b'-')
        || bytes.get(10) != Some(&b'T')
        || bytes.get(13) != Some(&b':')
        || bytes.get(16) != Some(&b':')
    {
        return None;
    }
    let mut index = 19;
    if bytes.get(index) == Some(&b'.') {
        index += 1;
        let start = index;
        while bytes.get(index).is_some_and(u8::is_ascii_digit) {
            index += 1;
        }
        if index == start {
            return None;
        }
    }
    let offset = match bytes.get(index) {
        Some(b'Z') => 0,
        Some(b'+' | b'-') => {
            let sign = if bytes[index] == b'-' { -1 } else { 1 };
            let hours = parse_digits(text, index + 1, 2)? as i64;
            let minutes = parse_digits(text, index + 4, 2)? as i64;
            if bytes.get(index + 3) != Some(&b':') || hours > 23 || minutes > 59 {
                return None;
            }
            sign * (hours * 3600 + minutes * 60)
        }
        _ => return None,
    };
    let days = days_from_civil(year, month, day);
    Some(days * 86400 + hour as i64 * 3600 + minute as i64 * 60 + second as i64 - offset)
}

fn parse_digits(text: &str, start: usize, len: usize) -> Option<u32> {
    let slice = text.get(start..start + len)?;
    if !slice.bytes().all(|byte| byte.is_ascii_digit()) {
        return None;
    }
    slice.parse().ok()
}

fn days_from_civil(year: i64, month: u32, day: u32) -> i64 {
    let year = if month <= 2 { year - 1 } else { year };
    let era = if year >= 0 { year } else { year - 399 } / 400;
    let year_of_era = year - era * 400;
    let month_prime = if month > 2 { month - 3 } else { month + 9 } as i64;
    let day_of_year = (153 * month_prime + 2) / 5 + day as i64 - 1;
    let day_of_era =
        year_of_era * 365 + year_of_era / 4 - year_of_era / 100 + day_of_year;
    era * 146097 + day_of_era - 719468
}

pub fn main_status(
    pins_path: Option<&Path>,
    home: &Path,
    probes: &dyn Probes,
    environ: &BTreeMap<String, String>,
) -> Result<String, String> {
    let pins_path = pins_path
        .map(Path::to_path_buf)
        .unwrap_or_else(|| {
            std::env::current_dir()
                .map(|cwd| cwd.join("config/host.local.json"))
                .unwrap_or_else(|_| home.join("config/host.local.json"))
        });
    let pins = load_pins(&pins_path).map_err(|exc| format!("CONFIG: {exc}"))?;
    let cfg = HostConfig::for_home(home, &pins, None, Some(home))
        .map_err(|exc: ConfigError| format!("CONFIG: {exc}"))?;
    let (event, _) = check(&cfg, probes, environ).map_err(|exc| format!("AGENT ADMISSION HOLD: {exc}"))?;
    Ok(format!("{}\nPASS: Governed agent admission", event.to_json()))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::PIN_NAMES;
    use std::sync::atomic::{AtomicUsize, Ordering};

    static NEXT: AtomicUsize = AtomicUsize::new(0);
    const NOW: i64 = 1_800_000_000;
    const BASE_TS: &str = "2026-12-06T05:00:00Z";

    struct Fixture {
        root: PathBuf,
        cfg: HostConfig,
        workspace: PathBuf,
        probes: FakeProbes,
    }

    #[derive(Clone)]
    struct FakeProbes {
        euid: u32,
        uid: u32,
        boot: String,
        services: bool,
        now: i64,
        cwd: PathBuf,
        mount: bool,
        free: u64,
        build_free: u64,
        build: PathBuf,
    }

    impl Probes for FakeProbes {
        fn euid(&self) -> u32 {
            self.euid
        }
        fn uid(&self) -> u32 {
            self.uid
        }
        fn boot_identity(&self) -> Result<String, String> {
            Ok(self.boot.clone())
        }
        fn service_registered(&self, _label: &str) -> bool {
            self.services
        }
        fn now_epoch(&self) -> i64 {
            self.now
        }
        fn cwd(&self) -> Result<PathBuf, String> {
            Ok(self.cwd.clone())
        }
        fn is_mount(&self, path: &Path) -> bool {
            path == self.build && self.mount
        }
        fn free_bytes(&self, path: &Path) -> u64 {
            if path == self.build {
                self.build_free
            } else {
                self.free
            }
        }
    }

    impl Fixture {
        fn new() -> Self {
            let root = std::env::temp_dir().join(format!(
                "god-admission-{}-{}",
                std::process::id(),
                NEXT.fetch_add(1, Ordering::SeqCst)
            ));
            let _ = fs::remove_dir_all(&root);
            fs::create_dir_all(&root).unwrap();
            let home = root.join("home");
            let build = root.join("build");
            let empty_pins = PIN_NAMES
                .iter()
                .map(|name| (name.to_string(), "0".repeat(64)))
                .collect::<BTreeMap<_, _>>();
            let probe_cfg = HostConfig::for_home(&home, &empty_pins, Some(&build), None).unwrap();
            for (path, _) in &probe_cfg.pins {
                fs::create_dir_all(path.parent().unwrap()).unwrap();
                fs::write(path, format!("pinned {}", path.display())).unwrap();
                use std::os::unix::fs::PermissionsExt;
                fs::set_permissions(path, fs::Permissions::from_mode(0o755)).unwrap();
            }
            let mut pins_by_name = BTreeMap::new();
            for (name, (path, _)) in PIN_NAMES.iter().zip(&probe_cfg.pins) {
                pins_by_name.insert(
                    name.to_string(),
                    hex_digest(&fs::read(path).unwrap()),
                );
            }
            let cfg = HostConfig::for_home(&home, &pins_by_name, Some(&build), Some(&home)).unwrap();
            fs::create_dir_all(&cfg.state_dir).unwrap();
            let workspace = home.join("Git-SCM/repo");
            fs::create_dir_all(&workspace).unwrap();
            let fixture = Self {
                root,
                cfg,
                workspace: workspace.clone(),
                probes: FakeProbes {
                    euid: 1000,
                    uid: LiveProbes.uid(),
                    boot: "1:2".to_string(),
                    services: true,
                    now: NOW,
                    cwd: workspace,
                    mount: true,
                    free: 100 * GIB,
                    build_free: 100 * GIB,
                    build,
                },
            };
            fixture.record(&fixture.cfg.heartbeat_path(), 10, None);
            fixture.record(&fixture.cfg.observer_path(), 10, None);
            fixture
        }

        fn record(&self, path: &Path, age: i64, overrides: Option<&[(&str, Json)]>) {
            let _ = fs::remove_file(path);
            fs::create_dir_all(path.parent().unwrap()).unwrap();
            let timestamp = BASE_TS.to_string();
            let _ = timestamp;
            let mut record = BTreeMap::new();
            record.insert(
                "timestamp_utc".to_string(),
                Json::String(format_timestamp(NOW - age)),
            );
            record.insert("boot".to_string(), Json::String("1:2".to_string()));
            record.insert("status".to_string(), Json::String("NORMAL".to_string()));
            record.insert("observation_only".to_string(), Json::Bool(true));
            if let Some(overrides) = overrides {
                for (key, value) in overrides {
                    if matches!(value, Json::Null) {
                        record.remove(*key);
                    } else {
                        record.insert((*key).to_string(), value.clone());
                    }
                }
            }
            fs::write(path, encode(&Json::Object(record))).unwrap();
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(path, fs::Permissions::from_mode(0o600)).unwrap();
        }

        fn run(&self) -> Result<PathBuf, AdmissionHold> {
            preflight(&self.cfg, &self.probes)
        }

        fn env(&self, extra: &[(&str, &str)]) -> Result<BTreeMap<String, String>, AdmissionHold> {
            let mut map = BTreeMap::from([("PATH".to_string(), "/usr/bin:/bin".to_string())]);
            for (key, value) in extra {
                map.insert((*key).to_string(), (*value).to_string());
            }
            normalize_env(&self.cfg, &map)
        }
    }

    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.root);
        }
    }

    fn format_timestamp(epoch: i64) -> String {
        // Inverse of days_from_civil for the fixed 2026 test window.
        let days = epoch.div_euclid(86400);
        let seconds = epoch.rem_euclid(86400);
        let (year, month, day) = civil_from_days(days);
        let hour = seconds / 3600;
        let minute = (seconds % 3600) / 60;
        let second = seconds % 60;
        format!("{year:04}-{month:02}-{day:02}T{hour:02}:{minute:02}:{second:02}Z")
    }

    fn civil_from_days(days: i64) -> (i64, u32, u32) {
        let z = days + 719468;
        let era = if z >= 0 { z } else { z - 146096 } / 146097;
        let doe = z - era * 146097;
        let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
        let y = yoe + era * 400;
        let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
        let mp = (5 * doy + 2) / 153;
        let d = doy - (153 * mp + 2) / 5 + 1;
        let m = if mp < 10 { mp + 3 } else { mp - 9 };
        (if m <= 2 { y + 1 } else { y }, m as u32, d as u32)
    }

    fn encode(value: &Json) -> String {
        match value {
            Json::Null => "null".to_string(),
            Json::Bool(value) => value.to_string(),
            Json::Number(value) => value.to_string(),
            Json::String(value) => format!(
                "\"{}\"",
                value.replace('\\', "\\\\").replace('"', "\\\"")
            ),
            Json::Array(items) => format!(
                "[{}]",
                items.iter().map(encode).collect::<Vec<_>>().join(",")
            ),
            Json::Object(map) => format!(
                "{{{}}}",
                map.iter()
                    .map(|(key, value)| format!("\"{key}\":{}", encode(value)))
                    .collect::<Vec<_>>()
                    .join(",")
            ),
        }
    }

    fn assert_hold(result: Result<PathBuf, AdmissionHold>, needle: &str) {
        let error = result.unwrap_err();
        assert!(error.0.contains(needle), "{}", error.0);
    }

    #[test]
    fn healthy_fixture_passes() {
        let fixture = Fixture::new();
        assert_eq!(fixture.run().unwrap(), fixture.workspace);
    }

    #[test]
    fn event_matches_launcher_shape() {
        let fixture = Fixture::new();
        let event = admission_event(&fixture.cfg, fixture.workspace.clone());
        let json = event.to_json();
        assert!(json.contains("\"event\":\"AGENT_ADMISSION\""));
        assert!(json.contains("\"jobs\":4"));
        assert!(json.contains("\"cache\":false"));
        assert!(json.contains("\"offline\":true"));
    }

    #[test]
    fn tampered_missing_and_symlinked_pins_are_rejected() {
        let fixture = Fixture::new();
        let path = fixture.cfg.pins[1].0.clone();
        let original = fs::read(&path).unwrap();
        fs::write(&path, b"tampered").unwrap();
        assert_hold(fixture.run(), "Fingerprint mismatch");
        fs::write(&path, original).unwrap();

        let path = fixture.cfg.pins[2].0.clone();
        let real = path.with_file_name("real-copy");
        fs::write(&real, fs::read(&path).unwrap()).unwrap();
        fs::remove_file(&path).unwrap();
        std::os::unix::fs::symlink(&real, &path).unwrap();
        assert_hold(fixture.run(), "Fingerprint mismatch");
        fs::remove_file(&path).unwrap();
        fs::write(&path, b"restored").unwrap();
        // The restored content is not the pin; the next test fixture is independent.
    }

    #[test]
    fn root_and_unexpected_home_are_rejected() {
        let mut fixture = Fixture::new();
        fixture.probes.euid = 0;
        assert_hold(fixture.run(), "Do not run as root");
        fixture.probes.euid = 1000;
        fixture.cfg.expected_home = Some(PathBuf::from("/somewhere/else"));
        assert_hold(fixture.run(), "Unexpected home");
    }

    #[test]
    fn interlocks_block_including_dangling_symlinks() {
        let fixture = Fixture::new();
        fs::write(fixture.cfg.active_intent(), "{}").unwrap();
        assert_hold(fixture.run(), "Execution interlock present: active-execution.json");
        fs::remove_file(fixture.cfg.active_intent()).unwrap();
        std::os::unix::fs::symlink(fixture.cfg.home.join("nowhere"), fixture.cfg.lifecycle_hold()).unwrap();
        assert_hold(fixture.run(), "Execution interlock present: lifecycle-hold.json");
    }

    #[test]
    fn monitor_health_and_freshness_are_enforced() {
        let mut fixture = Fixture::new();
        fixture.probes.now = NOW - 10;
        assert!(fixture.run().is_ok());
        fixture.probes.now = NOW + 91;
        assert_hold(fixture.run(), "Monitoring unhealthy");
        fixture.probes.now = NOW;
        fixture.record(
            &fixture.cfg.heartbeat_path(),
            10,
            Some(&[("status", Json::String("WARNING".to_string()))]),
        );
        assert_hold(fixture.run(), "Monitoring unhealthy");
    }

    #[test]
    fn monitor_metadata_is_enforced() {
        let fixture = Fixture::new();
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(fixture.cfg.heartbeat_path(), fs::Permissions::from_mode(0o640)).unwrap();
        assert_hold(fixture.run(), "Unsafe monitoring record");

        let fixture = Fixture::new();
        let alias = fixture.cfg.home.join("alias");
        fs::hard_link(fixture.cfg.heartbeat_path(), &alias).unwrap();
        assert_hold(fixture.run(), "Unsafe monitoring record");

        let fixture = Fixture::new();
        fs::write(fixture.cfg.heartbeat_path(), " ".repeat(70_000)).unwrap();
        assert_hold(fixture.run(), "Unsafe monitoring record");
    }

    #[test]
    fn malformed_and_missing_monitor_records_are_rejected() {
        let fixture = Fixture::new();
        fs::write(fixture.cfg.heartbeat_path(), "{not json").unwrap();
        assert_hold(fixture.run(), "not valid JSON");
        fs::remove_file(fixture.cfg.heartbeat_path()).unwrap();
        assert_hold(fixture.run(), "Monitoring record unreadable");
    }

    #[test]
    fn services_and_workspace_boundaries_are_enforced() {
        let mut fixture = Fixture::new();
        fixture.probes.services = false;
        assert_hold(fixture.run(), "Monitoring service unavailable");
        fixture.probes.services = true;

        fixture.probes.cwd = fixture.cfg.home.join("Documents");
        assert_hold(fixture.run(), "Workspace outside approved development roots");
        fixture.probes.cwd = fixture.cfg.home.join("Git-SCM");
        assert_hold(fixture.run(), "Protected workspace boundary");
        fixture.probes.cwd = fixture.cfg.home.join("Git-SCM/ladybug-rust-pr47/crate");
        assert_hold(fixture.run(), "Protected workspace boundary");
    }

    #[test]
    fn storage_boundaries_are_enforced() {
        let mut fixture = Fixture::new();
        fixture.probes.free = 40 * GIB;
        assert!(fixture.run().is_ok());
        fixture.probes.free = 40 * GIB - 1;
        assert_hold(fixture.run(), "Storage admission failure");
        fixture.probes.free = 100 * GIB;
        fixture.probes.build_free = 20 * GIB;
        assert!(fixture.run().is_ok());
        fixture.probes.build_free = 20 * GIB - 1;
        assert_hold(fixture.run(), "Storage admission failure");
        fixture.probes.build_free = 100 * GIB;
        fixture.probes.mount = false;
        assert_hold(fixture.run(), "Storage admission failure");
    }

    #[test]
    fn environment_is_normalized_and_conflicts_are_rejected() {
        let fixture = Fixture::new();
        let env = fixture.env(&[]).unwrap();
        assert_eq!(env["CARGO_BUILD_JOBS"], "4");
        assert_eq!(env["CARGO_SAFE_MODE"], "standard");
        assert_eq!(env["CARGO_SAFE_CACHE"], "0");
        assert_eq!(env["CARGO_NET_OFFLINE"], "true");
        assert!(env["PATH"].starts_with(&fixture.cfg.dispatcher.parent().unwrap().display().to_string()));

        for name in [
            "RUSTFLAGS",
            "CARGO_HOME",
            "RUSTC_WRAPPER",
            "CARGO_SAFE_MODE",
            "CARGO_SAFE_ANYTHING",
            "CARGO_ALIAS_B",
            "CARGO_TARGET_DIR_X",
            "CARGO_BUILD_TARGET",
            "CARGO_BUILD_RUSTC",
            "CARGO_POLICY_ACTIVE",
            "CARGO_POLICY_SUPERVISOR_ACTIVE",
            "CARGO_ENCODED_RUSTFLAGS",
        ] {
            let result = fixture.env(&[(name, "x")]);
            assert!(result.is_err(), "{name}");
            assert!(result.unwrap_err().0.contains(name), "{name}");
        }
        assert!(fixture.env(&[("RUSTFLAGS", "")]).is_err());
        assert_eq!(fixture.env(&[("CARGO_BUILD_JOBS", "2")]).unwrap()["CARGO_BUILD_JOBS"], "4");
    }

    #[test]
    fn rfc3339_parser_handles_offsets_and_fractions() {
        assert_eq!(parse_rfc3339("1970-01-01T00:00:00Z"), Some(0));
        assert_eq!(parse_rfc3339("2026-12-06T05:00:00.123456+00:00"), parse_rfc3339(BASE_TS));
        assert_eq!(
            parse_rfc3339("2026-12-06T06:00:00+01:00"),
            parse_rfc3339("2026-12-06T05:00:00Z")
        );
        assert_eq!(parse_rfc3339("not a time"), None);
        assert_eq!(parse_rfc3339("2026-13-06T05:00:00Z"), None);
        assert_eq!(parse_rfc3339("2026-12-06T24:00:00Z"), None);
        assert_eq!(parse_rfc3339("2026-12-06T05:00:00+24:00"), None);
    }
}
