"""Check-only port of the routing decisions in ~/.local/bin/cargo-safe (the Bash router).

Covers how a workspace becomes a managed target path, which category it gets when the
dispatcher has not set one, and which environment each build mode exports. It does not
locate workspaces, create directories or run Cargo.
"""
from __future__ import annotations

import hashlib
import posixpath
from pathlib import Path

CATEGORIES = ("main", "agents", "verification")
SCCACHE_SIZE = "10G"
_KEEP = frozenset(b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-")


class RoutingError(Exception):
    pass


def safe_name(workspace: str, utf8: bool = True) -> str:
    """``basename "$WORKSPACE" | tr -c '[:alnum:]_.-' '_'`` as the router runs it.

    ``basename`` ends its output with a newline and ``tr -c`` translates that newline too, so
    every managed directory name ends in ``_`` before the hyphen and hash.

    The result depends on the locale of the shell that runs the router (found while porting):
    * ``utf8=True`` (UTF-8 locales): letters and decimal digits of any script are kept, and every
      other character becomes one ``_``. Checked against macOS ``tr`` on the samples in the tests;
      Python's ``isalnum`` is too generous (it keeps ``²``, ``Ⅻ``, ``①``), hence alpha-or-decimal.
    * ``utf8=False`` (the C locale): every byte outside ASCII ``[A-Za-z0-9_.-]`` becomes one ``_``.
    So one workspace can map to two different target directories under two locales.
    """
    base = posixpath.basename(workspace.rstrip("/")) or "/"
    if utf8:
        return "".join(c if (c.isalpha() or c.isdecimal() or c in "_.-") else "_" for c in base + "\n")
    return bytes(b if b in _KEEP else ord("_") for b in base.encode("utf-8") + b"\n").decode("ascii")


def workspace_hash(workspace: str) -> str:
    """``printf '%s' "$WORKSPACE" | shasum -a 256 | cut -c1-16`` (no trailing newline hashed)."""
    return hashlib.sha256(workspace.encode("utf-8")).hexdigest()[:16]


def target_key(workspace: str, utf8: bool = True) -> str:
    return "%s-%s" % (safe_name(workspace, utf8), workspace_hash(workspace))


def default_category(workspace: str, home: str) -> str:
    """The router's own ``case`` fallback. The dispatcher normally overrides it (see ``category``)."""
    if workspace.startswith((home + "/Git-SCM/ns-wt/verify-", home + "/Git-SCM/ns-wt/kani-")):
        return "verification"
    if workspace.startswith((home + "/Git-SCM/ns-wt/", home + "/Git-SCM/.remediation/")):
        return "agents"
    return "main"


def category(workspace: str, home: str, override: str | None = None) -> str:
    """``CATEGORY="${CARGO_SAFE_CATEGORY:-$CATEGORY}"`` followed by the validity check."""
    chosen = override or default_category(workspace, home)
    if chosen not in CATEGORIES:
        raise RoutingError("Invalid workload category.")
    return chosen


def target_path(build_root: str, workspace: str, home: str, override: str | None = None,
                utf8: bool = True) -> str:
    return "%s/targets/%s/%s" % (build_root.rstrip("/"), category(workspace, home, override),
                                 target_key(workspace, utf8))


def mode_env(mode: str, cache: str, sccache: str = "/opt/homebrew/bin/sccache",
             cache_dir: str = "/Volumes/Build/rust/cache/sccache") -> dict:
    """Variables the router exports for a build mode and cache setting (empty for standard, no cache)."""
    env = {}
    if mode == "standard":
        pass
    elif mode == "optimized":
        env.update(CARGO_PROFILE_DEV_DEBUG="line-tables-only", CARGO_PROFILE_TEST_DEBUG="line-tables-only",
                   CARGO_INCREMENTAL="0")
    else:
        raise RoutingError("Invalid CARGO_SAFE_MODE: %s" % mode)
    if cache == "1":
        env.update(RUSTC_WRAPPER=sccache, SCCACHE_DIR=cache_dir, SCCACHE_CACHE_SIZE=SCCACHE_SIZE,
                   CARGO_INCREMENTAL="0")
    return env


def managed_target_dir(build_root, workspace, home, override=None) -> Path:
    return Path(target_path(str(build_root), workspace, home, override))
