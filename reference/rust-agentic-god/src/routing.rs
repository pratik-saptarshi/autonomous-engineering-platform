//! Check-only port of the routing decisions in the Bash `cargo-safe` router.

use std::collections::BTreeMap;
use std::fmt;
use std::path::{Path, PathBuf};

use crate::sha256::hex_digest;
use crate::unicode_tables::{is_python_alpha, is_python_decimal};

pub const CATEGORIES: [&str; 3] = ["main", "agents", "verification"];
pub const SCCACHE_SIZE: &str = "10G";
const KEEP: &[u8] = b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RoutingError(pub String);

impl fmt::Display for RoutingError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for RoutingError {}

pub fn safe_name(workspace: &str, utf8: bool) -> String {
    let trimmed = workspace.trim_end_matches('/');
    let base = trimmed.rsplit('/').next().unwrap_or("");
    let base = if base.is_empty() { "/" } else { base };

    if utf8 {
        let mut out = String::new();
        for ch in base.chars().chain(std::iter::once('\n')) {
            if is_python_alpha(ch) || is_python_decimal(ch) || matches!(ch, '_' | '.' | '-') {
                out.push(ch);
            } else {
                out.push('_');
            }
        }
        out
    } else {
        let mut out = String::new();
        for byte in base.as_bytes().iter().copied().chain(std::iter::once(b'\n')) {
            out.push(if KEEP.contains(&byte) { byte as char } else { '_' });
        }
        out
    }
}

pub fn workspace_hash(workspace: &str) -> String {
    hex_digest(workspace.as_bytes())[..16].to_string()
}

pub fn target_key(workspace: &str, utf8: bool) -> String {
    format!("{}-{}", safe_name(workspace, utf8), workspace_hash(workspace))
}

pub fn default_category(workspace: &str, home: &str) -> String {
    if workspace.starts_with(&format!("{home}/Git-SCM/ns-wt/verify-"))
        || workspace.starts_with(&format!("{home}/Git-SCM/ns-wt/kani-"))
    {
        return "verification".to_string();
    }
    if workspace.starts_with(&format!("{home}/Git-SCM/ns-wt/"))
        || workspace.starts_with(&format!("{home}/Git-SCM/.remediation/"))
    {
        return "agents".to_string();
    }
    "main".to_string()
}

pub fn category(
    workspace: &str,
    home: &str,
    override_category: Option<&str>,
) -> Result<String, RoutingError> {
    let chosen = override_category
        .filter(|value| !value.is_empty())
        .map(str::to_string)
        .unwrap_or_else(|| default_category(workspace, home));
    if !CATEGORIES.contains(&chosen.as_str()) {
        return Err(RoutingError("Invalid workload category.".to_string()));
    }
    Ok(chosen)
}

pub fn target_path(
    build_root: &str,
    workspace: &str,
    home: &str,
    override_category: Option<&str>,
    utf8: bool,
) -> Result<String, RoutingError> {
    Ok(format!(
        "{}/targets/{}/{}",
        build_root.trim_end_matches('/'),
        category(workspace, home, override_category)?,
        target_key(workspace, utf8)
    ))
}

pub fn mode_env(
    mode: &str,
    cache: &str,
    sccache: Option<&str>,
    cache_dir: Option<&str>,
) -> Result<BTreeMap<String, String>, RoutingError> {
    let mut env = BTreeMap::new();
    match mode {
        "standard" => {}
        "optimized" => {
            env.insert(
                "CARGO_PROFILE_DEV_DEBUG".to_string(),
                "line-tables-only".to_string(),
            );
            env.insert(
                "CARGO_PROFILE_TEST_DEBUG".to_string(),
                "line-tables-only".to_string(),
            );
            env.insert("CARGO_INCREMENTAL".to_string(), "0".to_string());
        }
        other => {
            return Err(RoutingError(format!("Invalid CARGO_SAFE_MODE: {other}")));
        }
    }
    if cache == "1" {
        env.insert(
            "RUSTC_WRAPPER".to_string(),
            sccache
                .unwrap_or("/opt/homebrew/bin/sccache")
                .to_string(),
        );
        env.insert(
            "SCCACHE_DIR".to_string(),
            cache_dir
                .unwrap_or("/Volumes/Build/rust/cache/sccache")
                .to_string(),
        );
        env.insert("SCCACHE_CACHE_SIZE".to_string(), SCCACHE_SIZE.to_string());
        env.insert("CARGO_INCREMENTAL".to_string(), "0".to_string());
    }
    Ok(env)
}

pub fn managed_target_dir(
    build_root: impl AsRef<Path>,
    workspace: &str,
    home: &str,
    override_category: Option<&str>,
) -> Result<PathBuf, RoutingError> {
    target_path(
        &build_root.as_ref().display().to_string(),
        workspace,
        home,
        override_category,
        true,
    )
    .map(PathBuf::from)
}

#[cfg(test)]
mod tests {
    use super::*;

    const HOME: &str = "/Users/neo";
    const BUILD: &str = "/Volumes/Build/rust";

    #[test]
    fn real_receipt_vector() {
        let workspace = "/Users/neo/Git-SCM/ns-wt/merge-pr-455";
        assert_eq!(
            target_path(BUILD, workspace, HOME, Some("agents"), true).unwrap(),
            "/Volumes/Build/rust/targets/agents/merge-pr-455_-24880ea22ee28c1e"
        );
    }

    #[test]
    fn trailing_underscore_quirk() {
        assert_eq!(safe_name("/a/b", true), "b_");
        assert!(safe_name("/a/b", true).ends_with('_'));
    }

    #[test]
    fn known_vectors() {
        assert_eq!(
            target_key("/Users/neo/Git-SCM/rust-agentic-GOD", true),
            "rust-agentic-GOD_-b8d322e8f87ec135"
        );
        assert_eq!(target_key("/tmp/a b", true), "a_b_-f5b673de85cff1a8");
        assert_eq!(target_key("/", true), "__-8a5edab282632443");
    }

    #[test]
    fn locales_disagree_for_non_ascii_letters() {
        assert_eq!(target_key("/tmp/café", true), "café_-0873cca0bdcc4a24");
        assert_eq!(target_key("/tmp/café", false), "caf___-0873cca0bdcc4a24");
        assert_ne!(target_key("/tmp/café", true), target_key("/tmp/café", false));
        assert_eq!(
            target_key("/tmp/plain", true),
            target_key("/tmp/plain", false)
        );
    }

    #[test]
    fn non_decimal_numeric_characters_are_replaced() {
        assert_eq!(safe_name("/tmp/²", true), "__");
        assert_eq!(safe_name("/tmp/Ⅻ", true), "__");
        assert_eq!(safe_name("/tmp/①", true), "__");
        assert_eq!(safe_name("/tmp/٣", true), "٣_");
        assert_eq!(safe_name("/tmp/１２", true), "１２_");
    }

    #[test]
    fn category_fallback_matches_router() {
        let cases = [
            ("/Users/neo/Git-SCM/ns-wt/verify-x", "verification"),
            ("/Users/neo/Git-SCM/ns-wt/kani-1/crate", "verification"),
            ("/Users/neo/Git-SCM/ns-wt/merge-pr-455", "agents"),
            ("/Users/neo/Git-SCM/.remediation/a", "agents"),
            ("/Users/neo/Git-SCM/NeuroStrata", "main"),
            ("/Users/neo/Build/scratch", "main"),
        ];
        for (workspace, expected) in cases {
            assert_eq!(default_category(workspace, HOME), expected, "{workspace}");
        }
    }

    #[test]
    fn override_wins_and_is_validated() {
        assert_eq!(
            category("/Users/neo/Git-SCM/x", HOME, Some("agents")).unwrap(),
            "agents"
        );
        assert_eq!(
            category("/Users/neo/Git-SCM/x", HOME, Some("")).unwrap(),
            "main"
        );
        assert!(category("/Users/neo/Git-SCM/x", HOME, Some("bogus")).is_err());
    }

    #[test]
    fn mode_environment() {
        assert!(mode_env("standard", "0", None, None).unwrap().is_empty());
        let optimized = mode_env("optimized", "0", None, None).unwrap();
        assert_eq!(optimized["CARGO_PROFILE_DEV_DEBUG"], "line-tables-only");
        assert_eq!(optimized["CARGO_INCREMENTAL"], "0");
        let cached = mode_env("standard", "1", None, None).unwrap();
        assert_eq!(cached["RUSTC_WRAPPER"], "/opt/homebrew/bin/sccache");
        assert_eq!(cached["SCCACHE_CACHE_SIZE"], "10G");
        assert!(mode_env("fast", "0", None, None).is_err());
    }

    #[test]
    fn same_basename_different_parents_are_distinct() {
        assert_ne!(target_key("/a/app", true), target_key("/b/app", true));
        assert_eq!(target_key("/a/app", true), target_key("/a/app", true));
        for workspace in ["/a/app", "/a/../b", "/a/b c", "/"] {
            assert!(target_path(BUILD, workspace, HOME, Some("main"), true)
                .unwrap()
                .starts_with("/Volumes/Build/rust/targets/main/"));
        }
    }
}
