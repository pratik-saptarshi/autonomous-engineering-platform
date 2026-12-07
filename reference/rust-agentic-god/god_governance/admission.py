"""Check-only port of the admission logic in ~/.local/bin/agent-safe.

Same checks, same order, same hold messages as the installed launcher. Differences are
listed in docs/ANALYSIS_INSTALLED_SCRIPTS.md. This module never execs a command and never
writes anything: the installed launcher stays the only way to start a governed session.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import ConfigError, HostConfig, load_pins

GIB = 1024 ** 3

BLOCKED_ENV = frozenset({
    "CARGO_HOME", "RUSTUP_HOME", "RUSTC", "RUSTDOC", "RUSTFLAGS", "RUSTDOCFLAGS",
    "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER", "CARGO_ENCODED_RUSTFLAGS",
    "CARGO_ENCODED_RUSTDOCFLAGS", "CARGO_POLICY_ACTIVE", "CARGO_POLICY_SUPERVISOR_ACTIVE",
    "CARGO_SAFE_CATEGORY",
})
BLOCKED_PREFIXES = ("CARGO_SAFE_", "CARGO_ALIAS_", "CARGO_TARGET_")


class AdmissionHold(Exception):
    """A control failed. The message matches the installed launcher where one exists."""


def require(ok, message):
    if not ok:
        raise AdmissionHold(message)


def _real_boot_identity():
    raw = subprocess.check_output(["/usr/sbin/sysctl", "-n", "kern.boottime"], text=True, timeout=10)
    m = re.search(r"sec\s*=\s*(\d+),\s*usec\s*=\s*(\d+)", raw)
    require(m is not None, "Boot identity unavailable")
    return m.group(1) + ":" + m.group(2)


def _real_service_registered(label):
    p = subprocess.run(["/bin/launchctl", "print", "gui/%d/%s" % (os.getuid(), label)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    return p.returncode == 0


@dataclass
class Probes:
    """Everything the preflight reads from the live host, replaceable in tests."""
    euid: Callable[[], int] = os.geteuid
    uid: Callable[[], int] = os.getuid
    boot_identity: Callable[[], str] = _real_boot_identity
    service_registered: Callable[[str], bool] = _real_service_registered
    now: Callable[[], datetime.datetime] = lambda: datetime.datetime.now(datetime.timezone.utc)
    cwd: Callable[[], Path] = lambda: Path.cwd().resolve(strict=True)
    is_mount: Callable[[Path], bool] = os.path.ismount
    free_bytes: Callable[[Path], int] = lambda p: shutil.disk_usage(p).free


def safe_json(path, uid):
    """Read a monitoring record the way the launcher does: no symlinks, owner-only, small."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        raise AdmissionHold("Monitoring record unreadable: %s (%s)" % (path, exc.strerror)) from exc
    with os.fdopen(fd, "rb") as f:
        s = os.fstat(f.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_uid == uid and s.st_nlink == 1
                and not s.st_mode & 0o077 and s.st_size <= 65536, "Unsafe monitoring record")
        try:
            return json.loads(f.read(65537))
        except ValueError as exc:
            raise AdmissionHold("Monitoring record is not valid JSON: %s" % path) from exc


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def preflight(cfg: HostConfig, probes: Probes | None = None) -> Path:
    probes = probes or Probes()
    require(probes.euid() != 0, "Do not run as root")
    if cfg.expected_home is not None:
        require(cfg.home == cfg.expected_home, "Unexpected home")

    for path, expected in cfg.pins:
        require(path.is_file() and not path.is_symlink() and _sha256(path) == expected,
                "Fingerprint mismatch: " + str(path))

    for marker in (cfg.active_intent, cfg.lifecycle_hold):
        require(not os.path.lexists(marker), "Execution interlock present: " + marker.name)

    boot = probes.boot_identity()
    now = probes.now()
    for path, limit in ((cfg.heartbeat_path, cfg.heartbeat_max_age),
                        (cfg.observer_path, cfg.observer_max_age)):
        record = safe_json(path, probes.uid())
        try:
            age = (now - datetime.datetime.fromisoformat(record["timestamp_utc"])).total_seconds()
            healthy = (record["boot"] == boot and -5 <= age <= limit
                       and record["status"] == "NORMAL" and record["observation_only"] is True)
        except (KeyError, TypeError, ValueError):
            healthy = False
        require(healthy, "Monitoring unhealthy: " + str(path))

    for label in cfg.services:
        require(probes.service_registered(label), "Monitoring service unavailable: " + label)

    cwd = probes.cwd()
    require(any(cwd.is_relative_to(root) for root in cfg.approved_roots),
            "Workspace outside approved development roots")
    for protected in cfg.protected:
        resolved = protected.resolve()
        require(not cwd.is_relative_to(resolved) and not resolved.is_relative_to(cwd),
                "Protected workspace boundary")

    require(probes.is_mount(cfg.build_volume)
            and probes.free_bytes(cfg.home) >= cfg.min_data_gib * GIB
            and probes.free_bytes(cfg.build_volume) >= cfg.min_build_gib * GIB,
            "Storage admission failure")
    return cwd


def normalize_env(cfg: HostConfig, environ) -> dict:
    """Reject conflicting inherited variables and return the governed environment."""
    for name in environ:
        require(name not in BLOCKED_ENV
                and not name.startswith(BLOCKED_PREFIXES)
                and (not name.startswith("CARGO_BUILD_") or name == "CARGO_BUILD_JOBS"),
                "Conflicting inherited environment: " + name)
    env = dict(environ)
    env.update({
        "PATH": str(cfg.dispatcher.parent) + os.pathsep + env.get("PATH", "/usr/bin:/bin"),
        "CARGO_BUILD_JOBS": str(cfg.max_jobs),
        "CARGO_SAFE_MODE": "standard",
        "CARGO_SAFE_CACHE": "0",
        "CARGO_NET_OFFLINE": "true",
    })
    require(shutil.which("cargo", path=env["PATH"]) == str(cfg.dispatcher),
            "Managed Cargo resolution failure")
    return env


def admission_event(cfg: HostConfig, cwd: Path) -> dict:
    return {"event": "AGENT_ADMISSION", "workspace": str(cwd), "cargo": str(cfg.dispatcher),
            "jobs": cfg.max_jobs, "cache": False, "offline": True}


def check(cfg: HostConfig, probes: Probes | None = None, environ=None):
    """Run the full admission decision. Returns (event, governed_env) or raises AdmissionHold."""
    cwd = preflight(cfg, probes)
    env = normalize_env(cfg, os.environ if environ is None else environ)
    return admission_event(cfg, cwd), env


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    pins_file = Path(__file__).resolve().parent.parent / "config" / "host.local.json"
    if argv[:1] == ["--pins"] and len(argv) >= 2:
        pins_file, argv = Path(argv[1]), argv[2:]
    if argv != ["--status"]:
        print("usage: python3 -m god_governance.admission [--pins FILE] --status\n"
              "check-only reference; it never launches anything", file=sys.stderr)
        return 2
    try:
        cfg = HostConfig.for_home(Path.home(), load_pins(pins_file), expected_home=Path.home())
        event, _ = check(cfg)
    except ConfigError as exc:
        print("CONFIG:", exc, file=sys.stderr)
        return 2
    except AdmissionHold as exc:
        print("AGENT ADMISSION HOLD:", exc, file=sys.stderr)
        return 1
    print(json.dumps(event), file=sys.stderr)
    print("PASS: Governed agent admission")
    return 0


if __name__ == "__main__":
    sys.exit(main())
