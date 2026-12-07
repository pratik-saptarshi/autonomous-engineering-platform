//! Check-only port of the policy decisions in cargo-dispatcher-v2 (2.0.0-candidate).

use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use std::path::{Path, PathBuf};

use crate::config::HostConfig;

pub const ALIASES: [(&str, &str); 3] = [("b", "build"), ("c", "check"), ("t", "test")];
pub const MANAGED: [&str; 5] = ["build", "check", "test", "metadata", "fetch"];
pub const ROUTING_FLAGS: [&str; 9] = [
    "--target-dir",
    "--manifest-path",
    "--config",
    "--build-dir",
    "--root",
    "--out-dir",
    "--artifact-dir",
    "--build-plan",
    "--unit-graph",
];
pub const LOCATE_OPTIONS: [&str; 4] = ["--workspace", "--message-format", "plain", "json"];
pub const BLOCKED_ENV: [&str; 19] = [
    "CARGO_TARGET_DIR",
    "CARGO_BUILD_TARGET_DIR",
    "CARGO_BUILD_BUILD_DIR",
    "CARGO_HOME",
    "RUSTUP_HOME",
    "RUSTC",
    "RUSTDOC",
    "CARGO_BUILD_RUSTC",
    "CARGO_BUILD_RUSTDOC",
    "CARGO_BUILD_RUSTC_WRAPPER",
    "CARGO_BUILD_RUSTC_WORKSPACE_WRAPPER",
    "RUSTC_WRAPPER",
    "RUSTC_WORKSPACE_WRAPPER",
    "CARGO_SAFE_CATEGORY",
    "CARGO_ENCODED_RUSTFLAGS",
    "RUSTFLAGS",
    "RUSTDOCFLAGS",
    "CARGO_ENCODED_RUSTDOCFLAGS",
    "CARGO",
];
pub const MARKER: &str = "CARGO_POLICY_DISPATCH_ACTIVE";
pub const SUPERVISOR_MARKER: &str = "CARGO_POLICY_SUPERVISOR_ACTIVE";
pub const MAX_JOBS: u32 = 4;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PolicyRejected(pub String);

impl fmt::Display for PolicyRejected {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for PolicyRejected {}

fn require(ok: bool, message: impl Into<String>) -> Result<(), PolicyRejected> {
    if ok {
        Ok(())
    } else {
        Err(PolicyRejected(message.into()))
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DecisionKind {
    Version,
    Passthrough,
    Inspect,
    Managed,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Decision {
    pub kind: DecisionKind,
    pub args: Vec<String>,
}

fn is_managed(value: &str) -> bool {
    MANAGED.contains(&value)
}

fn is_routing_flag(value: &str) -> bool {
    ROUTING_FLAGS.contains(&value)
}

fn is_locate_option(value: &str) -> bool {
    LOCATE_OPTIONS.contains(&value)
}

pub fn validate_arguments(args: &[String]) -> Result<(), PolicyRejected> {
    require(
        !args.iter().any(|arg| arg.as_str() == "--") || args.first().map(String::as_str) == Some("test"),
        "Argument separator unsupported",
    )?;

    let cargo_args: &[String] = match args.iter().position(|arg| arg == "--") {
        Some(index) => &args[..index],
        None => args,
    };

    let mut jobs: Vec<&str> = Vec::new();
    let mut index = 0usize;
    while index < cargo_args.len() {
        let arg = cargo_args[index].as_str();
        let key = arg.split_once('=').map(|(key, _)| key).unwrap_or(arg);
        require(
            !is_routing_flag(key) && key != "--target",
            format!("Unsupported routing override: {arg}"),
        )?;
        require(
            !arg.starts_with('+'),
            "Alternate toolchain selector unsupported",
        )?;
        require(!arg.starts_with("-Z"), "Unstable Cargo option unsupported")?;

        if arg.starts_with('-') && !arg.starts_with("--") && arg.len() > 2 {
            let suffix = &arg[2..];
            require(
                arg.starts_with("-j") && !suffix.is_empty() && suffix.bytes().all(|b| b.is_ascii_digit()),
                format!("Unsupported combined short option: {arg}"),
            )?;
        }

        if arg == "-j" || arg == "--jobs" {
            index += 1;
            require(index < cargo_args.len(), "Missing job count")?;
            jobs.push(cargo_args[index].as_str());
        } else if let Some(value) = arg.strip_prefix("--jobs=") {
            jobs.push(value);
        } else if arg.starts_with("-j") && arg.len() > 2 && arg[2..].bytes().all(|b| b.is_ascii_digit()) {
            jobs.push(&arg[2..]);
        }
        index += 1;
    }

    require(jobs.len() <= 1, "Multiple job-count arguments unsupported")?;
    for value in jobs {
        let parsed = value.parse::<u32>().ok();
        require(
            parsed.is_some_and(|jobs| (1..=MAX_JOBS).contains(&jobs)),
            format!("Compiler jobs must be 1–{MAX_JOBS}"),
        )?;
    }
    Ok(())
}

pub fn decide(args: &[String], env: &BTreeMap<String, String>) -> Result<Decision, PolicyRejected> {
    let args = args.to_vec();
    if args.len() == 1 && args[0] == "--dispatcher-version" {
        return Ok(Decision {
            kind: DecisionKind::Version,
            args: Vec::new(),
        });
    }
    let passthrough = args.is_empty()
        || matches!(
            args.as_slice(),
            [one] if ["--version", "-V", "--list", "--help", "-h", "help"].contains(&one.as_str())
        );
    if passthrough {
        return Ok(Decision {
            kind: DecisionKind::Passthrough,
            args,
        });
    }
    if args.len() == 2 && args[0] == "help" && is_managed(&args[1]) {
        return Ok(Decision {
            kind: DecisionKind::Passthrough,
            args,
        });
    }
    if args[0] == "locate-project" {
        require(
            args[1..].iter().all(|arg| is_locate_option(arg)),
            "Unsupported locate-project argument",
        )?;
        return Ok(Decision {
            kind: DecisionKind::Passthrough,
            args,
        });
    }
    require(
        !env.contains_key(MARKER) && !env.contains_key(SUPERVISOR_MARKER),
        "Nested managed Cargo invocation rejected",
    )?;
    if args.len() == 1 && args[0] == "--policy-inspect" {
        return Ok(Decision {
            kind: DecisionKind::Inspect,
            args: vec!["--inspect".to_string()],
        });
    }

    let mut args = args;
    let expanded = ALIASES
        .iter()
        .find(|(alias, _)| *alias == args[0])
        .map(|(_, full)| full.to_string())
        .unwrap_or_else(|| args[0].clone());
    require(
        is_managed(&expanded),
        format!("Unsupported managed command: {expanded}"),
    )?;
    args[0] = expanded;
    validate_arguments(&args)?;
    Ok(Decision {
        kind: DecisionKind::Managed,
        args,
    })
}

pub fn check_environment(env: &BTreeMap<String, String>) -> Result<(), PolicyRejected> {
    for key in BLOCKED_ENV {
        require(
            env.get(key).map(|value| value.is_empty()).unwrap_or(true),
            format!("Conflicting environment override: {key}"),
        )?;
    }
    for (key, value) in env {
        if BLOCKED_ENV.contains(&key.as_str())
            || key.starts_with("CARGO_ALIAS_")
            || key.starts_with("CARGO_TARGET_")
            || (key.starts_with("CARGO_BUILD_") && key != "CARGO_BUILD_JOBS")
        {
            require(
                value.is_empty(),
                format!("Conflicting environment override: {key}"),
            )?;
        }
    }
    for key in ["CARGO_HOME", "RUSTUP_HOME"] {
        require(
            !env.contains_key(key),
            format!("Alternate home override: {key}"),
        )?;
    }
    Ok(())
}

fn absolute(path: &Path) -> PathBuf {
    if path.is_absolute() {
        path.to_path_buf()
    } else {
        std::env::current_dir()
            .map(|cwd| cwd.join(path))
            .unwrap_or_else(|_| path.to_path_buf())
    }
}

pub fn check_boundary(path: &Path, cfg: &HostConfig) -> Result<(), PolicyRejected> {
    let path = absolute(path);
    require(
        !cfg.protected
            .iter()
            .any(|protected| path.starts_with(absolute(protected))),
        "Protected workspace requires separate workflow",
    )
}

pub fn classify(root: &Path, cfg: &HostConfig) -> Result<String, PolicyRejected> {
    let root = absolute(root);
    check_boundary(&root, cfg)?;
    let home = &cfg.home;
    require(
        !root.starts_with(home.join("Build/kani-rerun"))
            && !root.starts_with(home.join("Build/ns-panel")),
        "Protected verification workspace: use dedicated workflow",
    )?;
    let ns_wt = home.join("Git-SCM/ns-wt");
    if let Ok(relative) = root.strip_prefix(&ns_wt) {
        if let Some(first) = relative.components().next() {
            let first = first.as_os_str().to_string_lossy();
            if first.starts_with("kani-") || first.starts_with("verify-") {
                return Err(PolicyRejected(
                    "Dedicated verification workflow required".to_string(),
                ));
            }
        }
        return Ok("agents".to_string());
    }
    if root.starts_with(home.join("Git-SCM/.remediation")) || root.starts_with(home.join("Build")) {
        return Ok("agents".to_string());
    }
    Ok("main".to_string())
}

pub fn managed_settings(
    env: &BTreeMap<String, String>,
    category: &str,
) -> Result<BTreeMap<String, String>, PolicyRejected> {
    let jobs = env
        .get("CARGO_BUILD_JOBS")
        .cloned()
        .unwrap_or_else(|| MAX_JOBS.to_string());
    let parsed = jobs.parse::<u32>().ok();
    require(
        parsed.is_some_and(|jobs| (1..=MAX_JOBS).contains(&jobs)),
        "Environment compiler job limit exceeded",
    )?;
    let mode = env
        .get("CARGO_SAFE_MODE")
        .cloned()
        .unwrap_or_else(|| "standard".to_string());
    let cache = env
        .get("CARGO_SAFE_CACHE")
        .cloned()
        .unwrap_or_else(|| "0".to_string());
    require(
        mode == "standard" || mode == "optimized",
        "Invalid managed build mode",
    )?;
    require(cache == "0" || cache == "1", "Invalid cache setting")?;

    let mut out = BTreeMap::new();
    out.insert("CARGO_BUILD_JOBS".to_string(), jobs);
    out.insert("CARGO_SAFE_CATEGORY".to_string(), category.to_string());
    out.insert("CARGO_SAFE_MODE".to_string(), mode);
    out.insert("CARGO_SAFE_CACHE".to_string(), cache);
    out.insert(MARKER.to_string(), "1".to_string());
    Ok(out)
}

#[allow(dead_code)]
fn _blocked_set() -> BTreeSet<&'static str> {
    BLOCKED_ENV.into_iter().collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::{HostConfig, PIN_NAMES};

    fn cfg() -> HostConfig {
        HostConfig::for_home(
            "/Users/test",
            &PIN_NAMES
                .iter()
                .map(|name| (name.to_string(), "a".repeat(64)))
                .collect(),
            None,
            None,
        )
        .unwrap()
    }

    fn reject(args: &[&str], pattern: &str) {
        let args = args.iter().map(|arg| arg.to_string()).collect::<Vec<_>>();
        let error = validate_arguments(&args).unwrap_err();
        assert!(error.0.contains(pattern), "{}", error.0);
    }

    #[test]
    fn clean_commands_pass() {
        for args in [
            vec!["build"],
            vec!["check", "--locked", "--offline"],
            vec!["test", "-p", "x", "--", "--nocapture"],
            vec!["build", "--jobs", "4"],
            vec!["build", "--jobs=2"],
            vec!["build", "-j3"],
            vec!["check", "-j", "1"],
        ] {
            validate_arguments(&args.iter().map(|arg| arg.to_string()).collect::<Vec<_>>()).unwrap();
        }
    }

    #[test]
    fn routing_flags_are_rejected() {
        for flag in ROUTING_FLAGS {
            reject(&["build", flag, "x"], "Unsupported routing override");
            reject(&["build", &format!("{flag}=x")], "Unsupported routing override");
        }
        reject(&["build", "--target", "x"], "Unsupported routing override");
        reject(&["build", "--target=x"], "Unsupported routing override");
    }

    #[test]
    fn toolchain_and_unstable_flags_are_rejected() {
        reject(&["+nightly", "build"], "Alternate toolchain selector");
        reject(&["build", "-Zbuild-std"], "Unstable Cargo option");
    }

    #[test]
    fn combined_short_options_only_allow_jn() {
        reject(&["build", "-vv"], "Unsupported combined short option");
        reject(&["build", "-jx"], "Unsupported combined short option");
        reject(&["build", "-qj4"], "Unsupported combined short option");
    }

    #[test]
    fn job_range_and_uniqueness() {
        for bad in ["0", "5", "8", "-1", "x", "4.5", ""] {
            reject(&["build", "--jobs", bad], "Compiler jobs must be 1–4");
        }
        reject(&["build", "-j2", "--jobs", "3"], "Multiple job-count arguments");
        reject(&["build", "--jobs"], "Missing job count");
    }

    #[test]
    fn separator_only_for_test() {
        reject(&["build", "--", "x"], "Argument separator unsupported");
        validate_arguments(
            &["test", "--", "--jobs", "99", "-Zfoo"]
                .iter()
                .map(|arg| arg.to_string())
                .collect::<Vec<_>>(),
        )
        .unwrap();
    }

    fn kind(args: &[&str], env: &BTreeMap<String, String>) -> DecisionKind {
        decide(
            &args.iter().map(|arg| arg.to_string()).collect::<Vec<_>>(),
            env,
        )
        .unwrap()
        .kind
    }

    #[test]
    fn inspection_commands_pass_through() {
        for args in [
            vec![],
            vec!["--version"],
            vec!["-V"],
            vec!["--list"],
            vec!["--help"],
            vec!["-h"],
            vec!["help"],
            vec!["help", "build"],
        ] {
            assert_eq!(kind(&args, &BTreeMap::new()), DecisionKind::Passthrough);
        }
    }

    #[test]
    fn help_for_unmanaged_command_is_rejected() {
        let error = decide(
            &["help".to_string(), "clippy".to_string()],
            &BTreeMap::new(),
        )
        .unwrap_err();
        assert!(error.0.contains("Unsupported managed command: help"));
    }

    #[test]
    fn dispatcher_version_and_policy_inspect() {
        assert_eq!(
            kind(&["--dispatcher-version"], &BTreeMap::new()),
            DecisionKind::Version
        );
        assert_eq!(
            decide(&["--policy-inspect".to_string()], &BTreeMap::new())
                .unwrap()
                .args,
            vec!["--inspect".to_string()]
        );
    }

    #[test]
    fn locate_project_options_are_restricted() {
        assert_eq!(
            kind(
                &["locate-project", "--workspace", "--message-format", "plain"],
                &BTreeMap::new()
            ),
            DecisionKind::Passthrough
        );
        assert!(decide(
            &["locate-project".to_string(), "--manifest-path".to_string()],
            &BTreeMap::new()
        )
        .is_err());
    }

    #[test]
    fn aliases_expand() {
        assert_eq!(
            decide(&["b".to_string(), "--locked".to_string()], &BTreeMap::new())
                .unwrap()
                .args,
            vec!["build".to_string(), "--locked".to_string()]
        );
        assert_eq!(
            decide(&["c".to_string()], &BTreeMap::new()).unwrap().args,
            vec!["check".to_string()]
        );
    }

    #[test]
    fn only_managed_commands_run() {
        for ok in MANAGED {
            assert_eq!(kind(&[ok], &BTreeMap::new()), DecisionKind::Managed);
        }
        for bad in [
            "clippy", "fmt", "clean", "install", "run", "doc", "bench", "publish", "update",
        ] {
            let error = decide(&[bad.to_string()], &BTreeMap::new()).unwrap_err();
            assert!(error.0.contains(&format!("Unsupported managed command: {bad}")));
        }
    }

    #[test]
    fn nested_invocation_is_rejected() {
        for marker in [MARKER, SUPERVISOR_MARKER] {
            let env = BTreeMap::from([(marker.to_string(), "1".to_string())]);
            assert!(decide(&["build".to_string()], &env).is_err());
        }
        let env = BTreeMap::from([(MARKER.to_string(), "1".to_string())]);
        assert_eq!(kind(&["--version"], &env), DecisionKind::Passthrough);
    }

    #[test]
    fn environment_rules() {
        let clean = BTreeMap::from([
            ("PATH".to_string(), "/usr/bin".to_string()),
            ("CARGO_BUILD_JOBS".to_string(), "4".to_string()),
        ]);
        check_environment(&clean).unwrap();
        for name in BLOCKED_ENV {
            let env = BTreeMap::from([(name.to_string(), "x".to_string())]);
            assert!(check_environment(&env).is_err(), "{name}");
        }
        for name in ["CARGO_ALIAS_B", "CARGO_TARGET_X86_64_LINKER", "CARGO_BUILD_TARGET"] {
            let env = BTreeMap::from([(name.to_string(), "x".to_string())]);
            assert!(check_environment(&env).is_err(), "{name}");
        }
        let empty = BTreeMap::from([
            ("RUSTFLAGS".to_string(), String::new()),
            ("CARGO_ALIAS_B".to_string(), String::new()),
        ]);
        check_environment(&empty).unwrap();
        for name in ["CARGO_HOME", "RUSTUP_HOME"] {
            let env = BTreeMap::from([(name.to_string(), String::new())]);
            assert!(check_environment(&env).is_err(), "{name}");
        }
    }

    #[test]
    fn managed_settings_defaults_and_limits() {
        let settings = managed_settings(&BTreeMap::new(), "main").unwrap();
        assert_eq!(settings["CARGO_BUILD_JOBS"], "4");
        assert_eq!(settings["CARGO_SAFE_MODE"], "standard");
        assert_eq!(settings["CARGO_SAFE_CACHE"], "0");
        assert_eq!(settings["CARGO_SAFE_CATEGORY"], "main");
        assert_eq!(settings[MARKER], "1");
        for bad in ["5", "0", "x"] {
            let env = BTreeMap::from([("CARGO_BUILD_JOBS".to_string(), bad.to_string())]);
            assert!(managed_settings(&env, "main").is_err());
        }
        let env = BTreeMap::from([("CARGO_SAFE_MODE".to_string(), "fast".to_string())]);
        assert!(managed_settings(&env, "main").is_err());
        let env = BTreeMap::from([("CARGO_SAFE_CACHE".to_string(), "yes".to_string())]);
        assert!(managed_settings(&env, "main").is_err());
    }

    #[test]
    fn classification_matches_dispatcher() {
        let cfg = cfg();
        let home = &cfg.home;
        let classify_path = |path: PathBuf| classify(&path, &cfg);
        for relative in [
            "Git-SCM/NeuroStrata",
            "Git-SCM/rust-agentic-GOD",
            "Git-SCM/ns",
            "Documents/x",
        ] {
            assert_eq!(classify_path(home.join(relative)).unwrap(), "main", "{relative}");
        }
        for relative in [
            "Git-SCM/ns-wt",
            "Git-SCM/ns-wt/merge-pr-455",
            "Git-SCM/.remediation/a",
            "Build/scratch",
        ] {
            assert_eq!(classify_path(home.join(relative)).unwrap(), "agents", "{relative}");
        }
        for relative in ["Git-SCM/ns-wt/kani-1", "Git-SCM/ns-wt/verify-x/crate"] {
            assert!(classify_path(home.join(relative)).is_err(), "{relative}");
        }
        for relative in [
            "Git-SCM/ladybug-rust-pr47",
            "Git-SCM/ladybug-rust-pr47/crates/x",
            "Build/kani-rerun",
            "Build/ns-panel/sub",
            ".cargo",
            ".rustup",
        ] {
            let error = classify_path(home.join(relative)).unwrap_err();
            assert!(error.0.contains("Protected workspace requires separate workflow"));
        }
    }
}
