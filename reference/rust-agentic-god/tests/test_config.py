import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
from god_governance import config as C  # noqa: E402

GOOD = {n: ("%02x" % (i + 1)) * 32 for i, n in enumerate(C.PIN_NAMES)}


def write(tmp, obj):
    p = Path(tmp) / "pins.json"
    p.write_text(json.dumps(obj), encoding="utf-8")
    return p


class Layout(unittest.TestCase):
    def test_layout_matches_the_installed_scripts(self):
        cfg = C.HostConfig.for_home("/Users/x", GOOD)
        paths = [str(p) for p, _ in cfg.pins]
        self.assertEqual(paths, [
            "/Volumes/Build/rust/tools/cargo-dispatcher-v2/cargo",
            "/Volumes/Build/rust/tools/cargo-supervisor-v3.4.1-runtime-candidate",
            "/Users/x/.local/bin/cargo-safe",
            "/Users/x/.local/state/cargo-watchdog/v1.1.1/watchdog-v1.1.1.py",
            "/Users/x/.local/state/cargo-watchdog/deployment-v1/service-runner.py",
        ])
        self.assertEqual(cfg.heartbeat_path.name, "heartbeat.json")
        self.assertEqual(cfg.observer_path.name, "observer.json")
        self.assertEqual((cfg.min_data_gib, cfg.min_build_gib, cfg.max_jobs), (40, 20, 4))
        self.assertEqual((cfg.heartbeat_max_age, cfg.observer_max_age), (90, 120))

    def test_seven_protected_roots(self):
        self.assertEqual(len(C.HostConfig.for_home("/h", GOOD).protected), 7)

    def test_missing_or_malformed_pin_rejected(self):
        with self.assertRaises(C.ConfigError):
            C.HostConfig.for_home("/h", {k: v for k, v in GOOD.items() if k != "router"})
        with self.assertRaises(C.ConfigError):
            C.HostConfig.for_home("/h", dict(GOOD, router="XYZ"))
        with self.assertRaises(C.ConfigError):
            C.HostConfig.for_home("/h", dict(GOOD, router="AB" * 32))


class PinsFile(unittest.TestCase):
    def test_valid_file_loads(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(C.load_pins(write(t, {"schema": 1, "pins": GOOD})), GOOD)

    def test_example_placeholders_are_refused(self):
        with self.assertRaisesRegex(C.ConfigError, "placeholders"):
            C.load_pins(ROOT / "config" / "host.example.json")

    def test_unknown_keys_and_names_and_schema_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            for obj in ({"schema": 1, "pins": GOOD, "extra": 1},
                        {"schema": 2, "pins": GOOD},
                        {"schema": 1, "pins": dict(GOOD, bogus=GOOD["router"])},
                        {"schema": 1, "pins": "no"}, []):
                with self.assertRaises(C.ConfigError, msg=str(obj)[:40]):
                    C.load_pins(write(t, obj))

    def test_unreadable_file_rejected(self):
        with self.assertRaises(C.ConfigError):
            C.load_pins("/nonexistent/pins.json")


if __name__ == "__main__":
    unittest.main()
