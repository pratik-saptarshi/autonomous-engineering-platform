"""Host layout and pins for the reference implementations.

The installed scripts hard-code every path, threshold and hash. Here they are data, so the
policy code can run against a fixture directory in tests. Real pins live in an untracked
``config/host.local.json``; ``config/host.example.json`` holds placeholders only.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

PIN_NAMES = ("dispatcher", "supervisor", "router", "watchdog", "service_runner")
_SHA = re.compile(r"[0-9a-f]{64}")
_ALLOWED_KEYS = {"schema", "pins"}


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class HostConfig:
    home: Path
    build_volume: Path
    build_root: Path
    state_dir: Path
    watch_dir: Path
    dispatcher: Path
    pins: tuple  # ((Path, sha256), ...) in the same order as the installed launcher
    protected: tuple
    approved_roots: tuple
    services: tuple
    min_data_gib: int = 40
    min_build_gib: int = 20
    heartbeat_max_age: int = 90
    observer_max_age: int = 120
    max_jobs: int = 4
    # The installed launcher refuses any home other than this one. None disables the check,
    # which fixtures need; production use should keep it set.
    expected_home: Path | None = None

    @property
    def heartbeat_path(self) -> Path:
        return self.watch_dir / "v1.1.1" / "heartbeat.json"

    @property
    def observer_path(self) -> Path:
        return self.watch_dir / "deployment-v1" / "observer.json"

    @property
    def active_intent(self) -> Path:
        return self.state_dir / "active-execution.json"

    @property
    def lifecycle_hold(self) -> Path:
        return self.state_dir / "lifecycle-hold.json"

    @classmethod
    def for_home(cls, home, pins, *, build_volume="/Volumes/Build", expected_home=None):
        """Build the standard layout under ``home``. ``pins`` maps PIN_NAMES to sha256 hex."""
        home = Path(home)
        missing = [n for n in PIN_NAMES if n not in pins]
        if missing:
            raise ConfigError("missing pins: " + ", ".join(missing))
        bad = [n for n in PIN_NAMES if not _SHA.fullmatch(pins[n])]
        if bad:
            raise ConfigError("pin is not a lowercase sha256 hex digest: " + ", ".join(bad))
        build_volume = Path(build_volume)
        build_root = build_volume / "rust"
        watch = home / ".local/state/cargo-watchdog"
        dispatcher = build_root / "tools/cargo-dispatcher-v2/cargo"
        paths = {
            "dispatcher": dispatcher,
            "supervisor": build_root / "tools/cargo-supervisor-v3.4.1-runtime-candidate",
            "router": home / ".local/bin/cargo-safe",
            "watchdog": watch / "v1.1.1/watchdog-v1.1.1.py",
            "service_runner": watch / "deployment-v1/service-runner.py",
        }
        return cls(
            home=home,
            build_volume=build_volume,
            build_root=build_root,
            state_dir=home / ".local/state/cargo-safe",
            watch_dir=watch,
            dispatcher=dispatcher,
            pins=tuple((paths[n], pins[n]) for n in PIN_NAMES),
            protected=tuple(home / p for p in (
                "Git-SCM/ladybug-rust-pr47", "Build/kani-rerun", "Build/ns-panel",
                ".cargo", ".kani", ".rustup", ".rustup-localkani")),
            approved_roots=(home / "Git-SCM", home / "Build"),
            services=("com.local.cargo-watchdog", "com.local.cargo-watchdog-heartbeat"),
            expected_home=Path(expected_home) if expected_home else None,
        )


def load_pins(path):
    """Read and validate a pins file; return the ``pins`` mapping."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError("cannot read pins file: %s" % exc) from exc
    if not isinstance(data, dict):
        raise ConfigError("pins file must be a JSON object")
    unknown = set(data) - _ALLOWED_KEYS
    if unknown:
        raise ConfigError("unknown keys: " + ", ".join(sorted(unknown)))
    if data.get("schema") != 1:
        raise ConfigError("unsupported schema version")
    pins = data.get("pins")
    if not isinstance(pins, dict):
        raise ConfigError("'pins' must be an object")
    extra = set(pins) - set(PIN_NAMES)
    if extra:
        raise ConfigError("unknown pin names: " + ", ".join(sorted(extra)))
    if all(v == "0" * 64 for v in pins.values()):
        raise ConfigError("pins are the example placeholders; create config/host.local.json")
    return pins
