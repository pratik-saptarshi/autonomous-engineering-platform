//! Host layout and pins for the check-only Rust port.

use std::collections::BTreeMap;
use std::fmt;
use std::path::{Path, PathBuf};

use crate::json::{self, Json};

pub const PIN_NAMES: [&str; 5] = [
    "dispatcher",
    "supervisor",
    "router",
    "watchdog",
    "service_runner",
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ConfigError(pub String);

impl fmt::Display for ConfigError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for ConfigError {}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HostConfig {
    pub home: PathBuf,
    pub build_volume: PathBuf,
    pub build_root: PathBuf,
    pub state_dir: PathBuf,
    pub watch_dir: PathBuf,
    pub dispatcher: PathBuf,
    pub pins: Vec<(PathBuf, String)>,
    pub protected: Vec<PathBuf>,
    pub approved_roots: Vec<PathBuf>,
    pub services: Vec<String>,
    pub min_data_gib: u64,
    pub min_build_gib: u64,
    pub heartbeat_max_age: i64,
    pub observer_max_age: i64,
    pub max_jobs: u32,
    pub expected_home: Option<PathBuf>,
}

impl HostConfig {
    pub fn for_home(
        home: impl AsRef<Path>,
        pins: &BTreeMap<String, String>,
        build_volume: Option<&Path>,
        expected_home: Option<&Path>,
    ) -> Result<Self, ConfigError> {
        let home = home.as_ref().to_path_buf();
        let missing: Vec<&str> = PIN_NAMES
            .iter()
            .copied()
            .filter(|name| !pins.contains_key(*name))
            .collect();
        if !missing.is_empty() {
            return Err(ConfigError(format!("missing pins: {}", missing.join(", "))));
        }
        let bad: Vec<&str> = PIN_NAMES
            .iter()
            .copied()
            .filter(|name| !is_sha256(pins.get(*name).map(String::as_str).unwrap_or("")))
            .collect();
        if !bad.is_empty() {
            return Err(ConfigError(format!(
                "pin is not a lowercase sha256 hex digest: {}",
                bad.join(", ")
            )));
        }

        let build_volume = build_volume
            .map(Path::to_path_buf)
            .unwrap_or_else(|| PathBuf::from("/Volumes/Build"));
        let build_root = build_volume.join("rust");
        let watch = home.join(".local/state/cargo-watchdog");
        let dispatcher = build_root.join("tools/cargo-dispatcher-v2/cargo");
        let paths = [
            ("dispatcher", dispatcher.clone()),
            (
                "supervisor",
                build_root.join("tools/cargo-supervisor-v3.4.1-runtime-candidate"),
            ),
            ("router", home.join(".local/bin/cargo-safe")),
            ("watchdog", watch.join("v1.1.1/watchdog-v1.1.1.py")),
            ("service_runner", watch.join("deployment-v1/service-runner.py")),
        ];
        let pin_list = PIN_NAMES
            .iter()
            .map(|name| {
                let (_, path) = paths
                    .iter()
                    .find(|(candidate, _)| candidate == name)
                    .expect("pin path");
                (
                    path.clone(),
                    pins.get(*name).expect("validated pin").clone(),
                )
            })
            .collect();

        Ok(Self {
            home: home.clone(),
            build_volume,
            build_root,
            state_dir: home.join(".local/state/cargo-safe"),
            watch_dir: watch,
            dispatcher,
            pins: pin_list,
            protected: [
                "Git-SCM/ladybug-rust-pr47",
                "Build/kani-rerun",
                "Build/ns-panel",
                ".cargo",
                ".kani",
                ".rustup",
                ".rustup-localkani",
            ]
            .iter()
            .map(|relative| home.join(relative))
            .collect(),
            approved_roots: vec![home.join("Git-SCM"), home.join("Build")],
            services: vec![
                "com.local.cargo-watchdog".to_string(),
                "com.local.cargo-watchdog-heartbeat".to_string(),
            ],
            min_data_gib: 40,
            min_build_gib: 20,
            heartbeat_max_age: 90,
            observer_max_age: 120,
            max_jobs: 4,
            expected_home: expected_home.map(Path::to_path_buf),
        })
    }

    pub fn heartbeat_path(&self) -> PathBuf {
        self.watch_dir.join("v1.1.1/heartbeat.json")
    }

    pub fn observer_path(&self) -> PathBuf {
        self.watch_dir.join("deployment-v1/observer.json")
    }

    pub fn active_intent(&self) -> PathBuf {
        self.state_dir.join("active-execution.json")
    }

    pub fn lifecycle_hold(&self) -> PathBuf {
        self.state_dir.join("lifecycle-hold.json")
    }
}

pub fn is_sha256(value: &str) -> bool {
    value.len() == 64 && value.bytes().all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
}

pub fn load_pins(path: impl AsRef<Path>) -> Result<BTreeMap<String, String>, ConfigError> {
    let path = path.as_ref();
    let text = std::fs::read_to_string(path)
        .map_err(|exc| ConfigError(format!("cannot read pins file: {exc}")))?;
    let value = json::parse(&text).map_err(|exc| ConfigError(format!("cannot read pins file: {exc}")))?;
    let object = value
        .as_object()
        .ok_or_else(|| ConfigError("pins file must be a JSON object".to_string()))?;

    for key in object.keys() {
        if key != "schema" && key != "pins" {
            return Err(ConfigError(format!("unknown keys: {key}")));
        }
    }
    let schema = object
        .get("schema")
        .and_then(|value| match value {
            Json::Number(number) if *number == 1.0 => Some(()),
            _ => None,
        })
        .ok_or_else(|| ConfigError("unsupported schema version".to_string()))?;
    let _ = schema;

    let pins_value = object
        .get("pins")
        .ok_or_else(|| ConfigError("'pins' must be an object".to_string()))?;
    let pins_object = pins_value
        .as_object()
        .ok_or_else(|| ConfigError("'pins' must be an object".to_string()))?;

    let mut pins = BTreeMap::new();
    for (name, value) in pins_object {
        if !PIN_NAMES.contains(&name.as_str()) {
            return Err(ConfigError(format!("unknown pin names: {name}")));
        }
        let text = value
            .as_str()
            .ok_or_else(|| ConfigError(format!("pin is not a string: {name}")))?;
        pins.insert(name.clone(), text.to_string());
    }

    if !pins.is_empty() && pins.values().all(|value| value == &"0".repeat(64)) {
        return Err(ConfigError(
            "pins are the example placeholders; create config/host.local.json".to_string(),
        ));
    }
    Ok(pins)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn good() -> BTreeMap<String, String> {
        PIN_NAMES
            .iter()
            .enumerate()
            .map(|(index, name)| {
                (
                    name.to_string(),
                    format!("{:02x}", index + 1).repeat(32),
                )
            })
            .collect()
    }

    #[test]
    fn layout_matches_the_installed_scripts() {
        let cfg = HostConfig::for_home("/Users/x", &good(), None, None).unwrap();
        let paths: Vec<String> = cfg
            .pins
            .iter()
            .map(|(path, _)| path.display().to_string())
            .collect();
        assert_eq!(
            paths,
            vec![
                "/Volumes/Build/rust/tools/cargo-dispatcher-v2/cargo",
                "/Volumes/Build/rust/tools/cargo-supervisor-v3.4.1-runtime-candidate",
                "/Users/x/.local/bin/cargo-safe",
                "/Users/x/.local/state/cargo-watchdog/v1.1.1/watchdog-v1.1.1.py",
                "/Users/x/.local/state/cargo-watchdog/deployment-v1/service-runner.py",
            ]
        );
        assert_eq!(cfg.heartbeat_path().file_name().unwrap().to_string_lossy(), "heartbeat.json");
        assert_eq!(cfg.observer_path().file_name().unwrap().to_string_lossy(), "observer.json");
        assert_eq!(
            (cfg.min_data_gib, cfg.min_build_gib, cfg.max_jobs),
            (40, 20, 4)
        );
        assert_eq!((cfg.heartbeat_max_age, cfg.observer_max_age), (90, 120));
        assert_eq!(cfg.protected.len(), 7);
    }

    #[test]
    fn missing_or_malformed_pins_are_rejected() {
        let mut pins = good();
        pins.remove("router");
        assert!(HostConfig::for_home("/h", &pins, None, None).is_err());

        let mut pins = good();
        pins.insert("router".to_string(), "XYZ".to_string());
        assert!(HostConfig::for_home("/h", &pins, None, None).is_err());

        let mut pins = good();
        pins.insert("router".to_string(), "AB".repeat(32));
        assert!(HostConfig::for_home("/h", &pins, None, None).is_err());
    }

    #[test]
    fn pins_file_is_validated() {
        let dir = std::env::temp_dir().join(format!("god-pins-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("pins.json");
        let pins = good();
        let body = format!(
            "{{\"schema\":1,\"pins\":{{{}}}}}",
            pins.iter()
                .map(|(name, value)| format!("\"{name}\":\"{value}\""))
                .collect::<Vec<_>>()
                .join(",")
        );
        std::fs::write(&path, body).unwrap();
        assert_eq!(load_pins(&path).unwrap(), pins);
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn example_placeholders_are_refused() {
        let pins = PIN_NAMES
            .iter()
            .map(|name| (name.to_string(), "0".repeat(64)))
            .collect::<BTreeMap<_, _>>();
        let dir = std::env::temp_dir().join(format!("god-placeholder-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("pins.json");
        let body = format!(
            "{{\"schema\":1,\"pins\":{{{}}}}}",
            pins.iter()
                .map(|(name, value)| format!("\"{name}\":\"{value}\""))
                .collect::<Vec<_>>()
                .join(",")
        );
        std::fs::write(&path, body).unwrap();
        assert!(load_pins(&path).is_err());
        std::fs::remove_dir_all(dir).unwrap();
    }
}
