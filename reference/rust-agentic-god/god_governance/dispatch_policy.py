"""Check-only port of the policy decisions in cargo-dispatcher-v2 (2.0.0-candidate).

Only the pure decisions live here: which command shape is allowed, which arguments and
environment variables are refused, and which workload category a workspace gets. Host checks
(Cargo identity, volume UUID, supervisor hashes) and the final exec are deliberately absent.
Messages match the installed dispatcher.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .config import HostConfig

ALIASES = {"b": "build", "c": "check", "t": "test"}
MANAGED = frozenset({"build", "check", "test", "metadata", "fetch"})
ROUTING_FLAGS = frozenset({
    "--target-dir", "--manifest-path", "--config", "--build-dir", "--root", "--out-dir",
    "--artifact-dir", "--build-plan", "--unit-graph",
})
LOCATE_OPTIONS = frozenset({"--workspace", "--message-format", "plain", "json"})
BLOCKED_ENV = frozenset({
    "CARGO_TARGET_DIR", "CARGO_BUILD_TARGET_DIR", "CARGO_BUILD_BUILD_DIR", "CARGO_HOME",
    "RUSTUP_HOME", "RUSTC", "RUSTDOC", "CARGO_BUILD_RUSTC", "CARGO_BUILD_RUSTDOC",
    "CARGO_BUILD_RUSTC_WRAPPER", "CARGO_BUILD_RUSTC_WORKSPACE_WRAPPER", "RUSTC_WRAPPER",
    "RUSTC_WORKSPACE_WRAPPER", "CARGO_SAFE_CATEGORY", "CARGO_ENCODED_RUSTFLAGS", "RUSTFLAGS",
    "RUSTDOCFLAGS", "CARGO_ENCODED_RUSTDOCFLAGS", "CARGO",
})
PASSTHROUGH = ([], ["--version"], ["-V"], ["--list"], ["--help"], ["-h"], ["help"])
MARKER = "CARGO_POLICY_DISPATCH_ACTIVE"
SUPERVISOR_MARKER = "CARGO_POLICY_SUPERVISOR_ACTIVE"
MAX_JOBS = 4


class PolicyRejected(Exception):
    """The dispatcher would exit 1 with ``CARGO POLICY REJECTED: <message>``."""


def require(ok, message):
    if not ok:
        raise PolicyRejected(message)


@dataclass(frozen=True)
class Decision:
    kind: str  # version | passthrough | inspect | managed
    args: tuple


def validate_arguments(args):
    """``args`` includes the Cargo subcommand at position 0, as in the dispatcher."""
    jobs = []
    require("--" not in args or args[0] == "test", "Argument separator unsupported")
    cargo_args = args[:args.index("--")] if "--" in args else args
    index = 0
    while index < len(cargo_args):
        arg = cargo_args[index]
        key = arg.split("=", 1)[0]
        require(key not in ROUTING_FLAGS and key != "--target", "Unsupported routing override: %s" % arg)
        require(not arg.startswith("+"), "Alternate toolchain selector unsupported")
        require(not arg.startswith("-Z"), "Unstable Cargo option unsupported")
        if arg.startswith("-") and not arg.startswith("--") and len(arg) > 2:
            require(re.fullmatch(r"-j[0-9]+", arg) is not None,
                    "Unsupported combined short option: %s" % arg)
        if arg in ("-j", "--jobs"):
            index += 1
            require(index < len(cargo_args), "Missing job count")
            jobs.append(cargo_args[index])
        elif arg.startswith("--jobs="):
            jobs.append(arg.split("=", 1)[1])
        elif re.fullmatch(r"-j[0-9]+", arg):
            jobs.append(arg[2:])
        index += 1
    require(len(jobs) <= 1, "Multiple job-count arguments unsupported")
    for value in jobs:
        require(value.isdigit() and 1 <= int(value) <= MAX_JOBS, "Compiler jobs must be 1–%d" % MAX_JOBS)


def decide(args, env) -> Decision:
    """Classify an invocation the way ``main()`` does, before any host check."""
    args = list(args)
    if args == ["--dispatcher-version"]:
        return Decision("version", ())
    if args in PASSTHROUGH:
        return Decision("passthrough", tuple(args))
    if len(args) == 2 and args[0] == "help" and args[1] in MANAGED:
        return Decision("passthrough", tuple(args))
    if args[0] == "locate-project":
        require(all(a in LOCATE_OPTIONS for a in args[1:]), "Unsupported locate-project argument")
        return Decision("passthrough", tuple(args))
    require(not env.get(MARKER) and not env.get(SUPERVISOR_MARKER),
            "Nested managed Cargo invocation rejected")
    if args == ["--policy-inspect"]:
        return Decision("inspect", ("--inspect",))
    args[0] = ALIASES.get(args[0], args[0])
    require(args[0] in MANAGED, "Unsupported managed command: %s" % args[0])
    validate_arguments(args)
    return Decision("managed", tuple(args))


def check_environment(env):
    """Reject conflicting overrides. Non-empty values only, except the two home variables."""
    for key in BLOCKED_ENV:
        require(not env.get(key), "Conflicting environment override: " + key)
    for key in sorted(env):
        if (key in BLOCKED_ENV or key.startswith(("CARGO_ALIAS_", "CARGO_TARGET_"))
                or (key.startswith("CARGO_BUILD_") and key != "CARGO_BUILD_JOBS")):
            require(not env[key], "Conflicting environment override: " + key)
    for key in ("CARGO_HOME", "RUSTUP_HOME"):
        require(key not in env, "Alternate home override: " + key)


def check_boundary(path: Path, cfg: HostConfig):
    path = Path(path)
    require(not any(path.is_relative_to(p.resolve()) for p in cfg.protected),
            "Protected workspace requires separate workflow")


def classify(root: Path, cfg: HostConfig) -> str:
    """Return ``main`` or ``agents``; raise for anything that needs another workflow."""
    root = Path(root)
    check_boundary(root, cfg)
    home = cfg.home
    # Unreachable in practice: both roots are protected, so check_boundary already refused them.
    require(not any(root.is_relative_to(p) for p in (home / "Build/kani-rerun", home / "Build/ns-panel")),
            "Protected verification workspace: use dedicated workflow")
    ns_wt = home / "Git-SCM/ns-wt"
    if root.is_relative_to(ns_wt):
        parts = root.relative_to(ns_wt).parts
        if parts and parts[0].startswith(("kani-", "verify-")):
            raise PolicyRejected("Dedicated verification workflow required")
        return "agents"
    if root.is_relative_to(home / "Git-SCM/.remediation") or root.is_relative_to(home / "Build"):
        return "agents"
    return "main"


def managed_settings(env, category):
    """The values the dispatcher exports to the supervisor."""
    jobs = env.get("CARGO_BUILD_JOBS", str(MAX_JOBS))
    require(jobs.isdigit() and 1 <= int(jobs) <= MAX_JOBS, "Environment compiler job limit exceeded")
    mode = env.get("CARGO_SAFE_MODE", "standard")
    cache = env.get("CARGO_SAFE_CACHE", "0")
    require(mode in ("standard", "optimized"), "Invalid managed build mode")
    require(cache in ("0", "1"), "Invalid cache setting")
    return {"CARGO_BUILD_JOBS": jobs, "CARGO_SAFE_CATEGORY": category,
            "CARGO_SAFE_MODE": mode, "CARGO_SAFE_CACHE": cache, MARKER: "1"}
