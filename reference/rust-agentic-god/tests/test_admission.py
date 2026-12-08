import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
from god_governance import admission as A  # noqa: E402
from god_governance.config import PIN_NAMES, HostConfig  # noqa: E402

NOW = datetime.datetime(2026, 12, 6, 5, 0, 0, tzinfo=datetime.timezone.utc)
GIB = 1024 ** 3


class Fixture:
    """A fake host under a temp dir: pinned files, monitor records, a workspace."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name).resolve()
        self.home, self.build = root / "home", root / "build"
        pins = {}
        probe = HostConfig.for_home(self.home, dict.fromkeys(PIN_NAMES, "0" * 64),
                                    build_volume=self.build)
        for (path, _), name in zip(probe.pins, PIN_NAMES):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("pinned content for " + name)
            path.chmod(0o755)
            pins[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.cfg = HostConfig.for_home(self.home, pins, build_volume=self.build,
                                       expected_home=self.home)
        self.cfg.state_dir.mkdir(parents=True)
        self.workspace = self.home / "Git-SCM" / "repo"
        self.workspace.mkdir(parents=True)
        self.state = {"cwd": self.workspace, "free": 100 * GIB, "build_free": 100 * GIB,
                      "mount": True, "services": True, "boot": "1:2", "euid": 1000,
                      "uid": os.getuid()}
        for p in (self.cfg.heartbeat_path, self.cfg.observer_path):
            p.parent.mkdir(parents=True, exist_ok=True)
            self.record(p)

    def record(self, path, age=10, **over):
        rec = {"timestamp_utc": (NOW - datetime.timedelta(seconds=age)).isoformat(),
               "boot": "1:2", "status": "NORMAL", "observation_only": True}
        rec.update(over)
        for k in [k for k, v in rec.items() if v is KeyError]:
            del rec[k]
        path.unlink(missing_ok=True)
        path.write_text(json.dumps(rec))
        path.chmod(0o600)

    def probes(self):
        s = self.state
        return A.Probes(
            euid=lambda: s["euid"], uid=lambda: s["uid"], boot_identity=lambda: s["boot"],
            service_registered=lambda label: s["services"], now=lambda: NOW,
            cwd=lambda: s["cwd"], is_mount=lambda p: s["mount"],
            free_bytes=lambda p: s["build_free"] if Path(p) == self.build else s["free"])

    def run(self):
        return A.preflight(self.cfg, self.probes())

    def close(self):
        self.tmp.cleanup()


class Base(unittest.TestCase):
    def setUp(self):
        self.fx = Fixture()
        self.addCleanup(self.fx.close)

    def assertHold(self, pattern):
        with self.assertRaisesRegex(A.AdmissionHold, pattern):
            self.fx.run()


class Healthy(Base):
    def test_healthy_fixture_passes(self):
        self.assertEqual(self.fx.run(), self.fx.workspace)

    def test_event_matches_the_installed_launcher(self):
        ev = A.admission_event(self.fx.cfg, self.fx.workspace)
        self.assertEqual(ev, {"event": "AGENT_ADMISSION", "workspace": str(self.fx.workspace),
                              "cargo": str(self.fx.cfg.dispatcher), "jobs": 4,
                              "cache": False, "offline": True})


class Integrity(Base):
    def test_tampered_pin_is_rejected(self):
        path = self.fx.cfg.pins[1][0]
        path.write_text(path.read_text() + " ")
        self.assertHold("Fingerprint mismatch: " + re.escape(str(path)))

    def test_every_pin_is_checked(self):
        for path, _ in self.fx.cfg.pins:
            original = path.read_bytes()
            path.write_bytes(original + b"x")
            self.assertHold("Fingerprint mismatch")
            path.write_bytes(original)
        self.fx.run()

    def test_symlinked_pin_is_rejected_even_with_matching_content(self):
        path = self.fx.cfg.pins[2][0]
        real = path.with_name("real-copy")
        real.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(real)
        self.assertHold("Fingerprint mismatch")

    def test_missing_pin_is_rejected(self):
        self.fx.cfg.pins[0][0].unlink()
        self.assertHold("Fingerprint mismatch")

    def test_root_and_unexpected_home_are_rejected(self):
        self.fx.state["euid"] = 0
        self.assertHold("Do not run as root")
        self.fx.state["euid"] = 1000
        import dataclasses
        self.fx.cfg = dataclasses.replace(self.fx.cfg, expected_home=Path("/somewhere/else"))
        self.assertHold("Unexpected home")


class Interlocks(Base):
    def test_active_intent_blocks(self):
        self.fx.cfg.active_intent.write_text("{}")
        self.assertHold("Execution interlock present: active-execution.json")

    def test_lifecycle_hold_blocks(self):
        self.fx.cfg.lifecycle_hold.write_text("{}")
        self.assertHold("Execution interlock present: lifecycle-hold.json")

    def test_dangling_symlink_marker_still_blocks(self):
        self.fx.cfg.active_intent.symlink_to(self.fx.home / "nowhere")
        self.assertHold("Execution interlock present")


class Monitoring(Base):
    def test_warning_status_blocks(self):
        self.fx.record(self.fx.cfg.heartbeat_path, status="WARNING")
        self.assertHold("Monitoring unhealthy: " + re.escape(str(self.fx.cfg.heartbeat_path)))

    def test_observer_is_checked_too(self):
        self.fx.record(self.fx.cfg.observer_path, status="CRITICAL")
        self.assertHold("Monitoring unhealthy: " + re.escape(str(self.fx.cfg.observer_path)))

    def test_heartbeat_age_boundary_is_90_seconds(self):
        self.fx.record(self.fx.cfg.heartbeat_path, age=90)
        self.fx.run()
        self.fx.record(self.fx.cfg.heartbeat_path, age=91)
        self.assertHold("Monitoring unhealthy")

    def test_observer_age_boundary_is_120_seconds(self):
        self.fx.record(self.fx.cfg.observer_path, age=120)
        self.fx.run()
        self.fx.record(self.fx.cfg.observer_path, age=121)
        self.assertHold("Monitoring unhealthy")

    def test_small_clock_skew_is_tolerated_but_not_large(self):
        self.fx.record(self.fx.cfg.heartbeat_path, age=-5)
        self.fx.run()
        self.fx.record(self.fx.cfg.heartbeat_path, age=-6)
        self.assertHold("Monitoring unhealthy")

    def test_other_boot_blocks(self):
        self.fx.record(self.fx.cfg.heartbeat_path, boot="9:9")
        self.assertHold("Monitoring unhealthy")

    def test_observation_only_must_be_exactly_true(self):
        for value in (False, "true", 1):
            self.fx.record(self.fx.cfg.heartbeat_path, observation_only=value)
            self.assertHold("Monitoring unhealthy")

    def test_missing_fields_block_with_a_clear_message(self):
        for key in ("boot", "status", "observation_only", "timestamp_utc"):
            self.fx.record(self.fx.cfg.heartbeat_path, **{key: KeyError})
            self.assertHold("Monitoring unhealthy")

    def test_garbage_timestamp_blocks(self):
        self.fx.record(self.fx.cfg.heartbeat_path, timestamp_utc="not a time")
        self.assertHold("Monitoring unhealthy")

    def test_group_readable_record_is_unsafe(self):
        self.fx.cfg.heartbeat_path.chmod(0o640)
        self.assertHold("Unsafe monitoring record")

    def test_foreign_owner_is_unsafe(self):
        self.fx.state["uid"] = os.getuid() + 1
        self.assertHold("Unsafe monitoring record")

    def test_hard_linked_record_is_unsafe(self):
        os.link(self.fx.cfg.heartbeat_path, self.fx.home / "alias")
        self.assertHold("Unsafe monitoring record")

    def test_oversized_record_is_unsafe(self):
        self.fx.cfg.heartbeat_path.write_text(" " * 70000)
        self.assertHold("Unsafe monitoring record")

    def test_symlinked_record_is_refused(self):
        real = self.fx.home / "real.json"
        real.write_text(self.fx.cfg.heartbeat_path.read_text())
        real.chmod(0o600)
        self.fx.cfg.heartbeat_path.unlink()
        self.fx.cfg.heartbeat_path.symlink_to(real)
        self.assertHold("Monitoring record unreadable")

    def test_missing_record_and_invalid_json_block(self):
        self.fx.cfg.heartbeat_path.write_text("{not json")
        self.assertHold("not valid JSON")
        self.fx.cfg.heartbeat_path.unlink()
        self.assertHold("Monitoring record unreadable")

    def test_unregistered_service_blocks(self):
        self.fx.state["services"] = False
        self.assertHold("Monitoring service unavailable: com.local.cargo-watchdog")


class Workspace(Base):
    def test_outside_approved_roots(self):
        self.fx.state["cwd"] = self.fx.home / "Documents"
        self.assertHold("Workspace outside approved development roots")

    def test_ancestor_of_a_protected_root_is_refused(self):
        self.fx.state["cwd"] = self.fx.home / "Git-SCM"
        self.assertHold("Protected workspace boundary")

    def test_inside_a_protected_root_is_refused(self):
        inside = self.fx.home / "Git-SCM" / "ladybug-rust-pr47" / "crate"
        inside.mkdir(parents=True)
        self.fx.state["cwd"] = inside
        self.assertHold("Protected workspace boundary")

    def test_build_root_is_an_approved_root(self):
        ws = self.fx.home / "Build" / "scratch"
        ws.mkdir(parents=True)
        self.fx.state["cwd"] = ws
        self.assertEqual(self.fx.run(), ws)

    def test_build_ancestor_of_protected_is_refused(self):
        self.fx.state["cwd"] = self.fx.home / "Build"
        (self.fx.home / "Build").mkdir()
        self.assertHold("Protected workspace boundary")


class Storage(Base):
    def test_data_volume_boundary_is_40_gib(self):
        self.fx.state["free"] = 40 * GIB
        self.fx.run()
        self.fx.state["free"] = 40 * GIB - 1
        self.assertHold("Storage admission failure")

    def test_build_volume_boundary_is_20_gib(self):
        self.fx.state["build_free"] = 20 * GIB
        self.fx.run()
        self.fx.state["build_free"] = 20 * GIB - 1
        self.assertHold("Storage admission failure")

    def test_unmounted_build_volume_blocks(self):
        self.fx.state["mount"] = False
        self.assertHold("Storage admission failure")


class Environment(Base):
    def env(self, **extra):
        return A.normalize_env(self.fx.cfg, dict({"PATH": "/usr/bin:/bin"}, **extra))

    def test_overlay_values(self):
        env = self.env()
        self.assertEqual((env["CARGO_BUILD_JOBS"], env["CARGO_SAFE_MODE"], env["CARGO_SAFE_CACHE"],
                          env["CARGO_NET_OFFLINE"]), ("4", "standard", "0", "true"))
        self.assertTrue(env["PATH"].startswith(str(self.fx.cfg.dispatcher.parent) + os.pathsep))

    def test_blocked_names_are_rejected(self):
        for name in ("RUSTFLAGS", "CARGO_HOME", "RUSTC_WRAPPER", "CARGO_SAFE_MODE",
                     "CARGO_SAFE_ANYTHING", "CARGO_ALIAS_B", "CARGO_TARGET_DIR_X",
                     "CARGO_BUILD_TARGET", "CARGO_BUILD_RUSTC", "CARGO_POLICY_ACTIVE",
                     "CARGO_POLICY_SUPERVISOR_ACTIVE", "CARGO_ENCODED_RUSTFLAGS"):
            with self.assertRaisesRegex(A.AdmissionHold, "Conflicting inherited environment: " + name):
                self.env(**{name: "x"})

    def test_empty_values_are_still_rejected(self):
        with self.assertRaises(A.AdmissionHold):
            self.env(RUSTFLAGS="")

    def test_build_jobs_is_the_one_allowed_cargo_build_variable(self):
        self.assertEqual(self.env(CARGO_BUILD_JOBS="2")["CARGO_BUILD_JOBS"], "4")

    def test_cargo_must_resolve_to_the_dispatcher(self):
        self.fx.cfg.dispatcher.chmod(0o644)
        with self.assertRaisesRegex(A.AdmissionHold, "Managed Cargo resolution failure"):
            self.env()

    def test_dispatcher_variable_names_are_not_blocked_by_the_launcher(self):
        # Documented difference between launcher and dispatcher (plan GAP-03): the launcher blocks
        # CARGO_POLICY_ACTIVE, while the dispatcher's marker is CARGO_POLICY_DISPATCH_ACTIVE.
        self.env(CARGO_POLICY_DISPATCH_ACTIVE="1")
        self.env(CARGO="/x")


@unittest.skipUnless(os.environ.get("GOD_LIVE") == "1", "set GOD_LIVE=1 to compare with the real launcher")
class LiveDifferential(unittest.TestCase):
    """The adapted check and the installed launcher must agree on this host, right now."""

    def test_same_decision_as_installed_agent_safe(self):
        launcher = Path.home() / ".local/bin/agent-safe"
        src = launcher.read_text()
        block = src[src.index("HASHES = {"):src.index("PROTECTED = (")]
        hashes = re.findall(r"[0-9a-f]{64}", block)
        self.assertEqual(len(hashes), 5, "expected five pins in the launcher")
        cfg = HostConfig.for_home(Path.home(), dict(zip(PIN_NAMES, hashes)),
                                  expected_home=Path.home())
        try:
            A.check(cfg)
            mine = "PASS"
        except A.AdmissionHold as exc:
            mine = "HOLD " + str(exc).split(":")[0]
        real = subprocess.run([str(launcher), "--status"], capture_output=True, text=True,
                              cwd=os.getcwd())
        theirs = "PASS" if real.returncode == 0 else "HOLD " + real.stderr.split("HOLD:")[-1].strip().split(":")[0]
        self.assertEqual(mine, theirs, real.stderr)


if __name__ == "__main__":
    unittest.main()
