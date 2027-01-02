"""MS-4.3: rehearse manage_stage1_launchd.sh against an isolated deployment.

The shipped script is never executed with its live ``ROOT``. Every test runs a
temporary copy of ``manage_stage1_launchd.sh`` whose ``ROOT=`` line is rewritten
to a throwaway deployment root holding copies of ``run_census.py``,
``run_validate.py`` and ``run_reconcile.py`` from this repository, through
``/bin/bash``, with:

* ``HOME`` pointed at a throwaway directory, so every plist it writes lands in
  ``<temp>/home/Library/LaunchAgents`` instead of the real one;
* a stateful ``launchctl`` stub first on ``PATH``: ``bootstrap`` of an
  already-loaded label fails with exit 5 and a ``Bootstrap failed`` message,
  ``bootout`` unloads it (exit 0 even when absent, the failure the script
  discards with ``|| true``), and ``list`` prints the loaded labels. Every call
  is appended to a log with its exit code while a lock is held, so the log is a
  total order of state transitions.

Before any script is spawned, the live deployment's ``state`` and
``state/logs`` are required to exist with mode 0700 and are snapshotted
(directory mode/ino/mtime/ctime plus a recursive listing); after each test the
snapshot must be unchanged. The real ``~/Library/LaunchAgents`` is recursively
hashed before and after every test (read-only), so isolation is proven per
test, not just once.

The script embeds no file hashes in the plists, so the inventory assertions are
label/minute/ProgramArguments/working-directory/log-path plus the target
script's sha256 against ``BASELINE.sha256`` and the repository copy. The
rehearsal is summarized in MILESTONES.md (4.3) and in the local, git-ignored
report ``.superpowers/sdd/SPEC/ms43-report.md``.
"""

from __future__ import annotations

import hashlib
import os
import plistlib
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "manage_stage1_launchd.sh"
BASELINE = ROOT / "BASELINE.sha256"
REAL_LA_DIR = Path.home() / "Library" / "LaunchAgents"
TARGET_SCRIPTS = ("run_census.py", "run_validate.py", "run_reconcile.py")

# label -> (script the job runs, StartCalendarInterval minute), in the order the
# script installs them (MILESTONES.md C-0.3: minutes 07/12/22).
LABELS = {
    "com.pr-review-loop.census": ("run_census.py", 7),
    "com.pr-review-loop.validate": ("run_validate.py", 12),
    "com.pr-review-loop.reconcile": ("run_reconcile.py", 22),
}

STUB_LAUNCHCTL = r"""#!/bin/bash
# Stateful launchctl stub for the MS-4.3 rehearsal (test only).
#
# State lives next to this stub: state/loaded holds one loaded label per line.
# Every call appends "<ppid> <exit> <args...>" to $LAUNCHCTL_LOG while holding a
# mkdir lock, so the log is a total order of the state transitions it records.
#
# Semantics mirrored from real launchd:
#   bootstrap <domain> <plist>  exit 5 ("Bootstrap failed") if already loaded
#   bootout   <domain> <plist>  unloads; exit 0 even when absent, which is the
#                               failure the shipped script discards with || true
#   list                        header plus one row per loaded label
#
# LAUNCHCTL_RENDEZVOUS=1 makes the first bootout of LAUNCHCTL_RENDEZVOUS_LABEL
# wait until a second writer has booted the same label out. That turns the
# duplicate-bootstrap refusal in the parallel test into a guaranteed outcome
# instead of a scheduling accident; it is a test-only scheduling device and
# changes nothing about the state transitions themselves.

DIR="$(cd "$(dirname "$0")" && pwd)"
STATE_DIR="$DIR/state"
LOADED="$STATE_DIR/loaded"
LOCK="$STATE_DIR/lock"
LOG="${LAUNCHCTL_LOG:?LAUNCHCTL_LOG must be set}"
mkdir -p "$STATE_DIR"

lock() {
  local spins=0
  while ! mkdir "$LOCK" 2>/dev/null; do
    sleep 0.01
    spins=$((spins + 1))
    if [ "$spins" -gt 3000 ]; then
      rmdir "$LOCK" 2>/dev/null || true
      spins=0
    fi
  done
}
unlock() { rmdir "$LOCK" 2>/dev/null || true; }

rendezvous() {
  local label="$1" count spins
  [ "${LAUNCHCTL_RENDEZVOUS:-}" = "1" ] || return 0
  [ "$label" = "${LAUNCHCTL_RENDEZVOUS_LABEL:-}" ] || return 0
  lock
  count=$(cat "$STATE_DIR/rendezvous" 2>/dev/null || echo 0)
  count=$((count + 1))
  printf '%s\n' "$count" > "$STATE_DIR/rendezvous"
  unlock
  if [ "$count" -eq 1 ]; then
    spins=0
    while [ "$(cat "$STATE_DIR/rendezvous" 2>/dev/null || echo 0)" -lt 2 ]; do
      sleep 0.02
      spins=$((spins + 1))
      [ "$spins" -gt 1500 ] && break
    done
  fi
}

verb="${1:-}"
argv="$*"
plist="${3:-}"
label=""
if [ -n "$plist" ]; then label="$(basename "$plist" .plist)"; fi
code=0

lock
case "$verb" in
  bootstrap)
    if [ -f "$LOADED" ] && grep -qxF -- "$label" "$LOADED"; then
      code=5
    else
      printf '%s\n' "$label" >> "$LOADED"
    fi
    ;;
  bootout)
    if [ -f "$LOADED" ]; then
      grep -vxF -- "$label" "$LOADED" > "$LOADED.tmp" 2>/dev/null || true
      mv "$LOADED.tmp" "$LOADED"
    fi
    ;;
esac
printf '%s %s %s\n' "$PPID" "$code" "$argv" >> "$LOG"
unlock

if [ "$verb" = "bootout" ]; then rendezvous "$label"; fi

if [ "$verb" = "bootstrap" ] && [ "$code" -eq 5 ]; then
  echo "Bootstrap failed: 5: Input/output error" >&2
  exit 5
fi

if [ "$verb" = "list" ]; then
  printf 'PID\tStatus\tLabel\n'
  if [ -f "$LOADED" ]; then
    while IFS= read -r label; do
      [ -n "$label" ] && printf '%s\t%s\t%s\n' '-' 0 "$label"
    done < "$LOADED"
  fi
fi
exit "$code"
"""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _baseline_hashes() -> dict[str, str]:
    hashes: dict[str, str] = {}
    for line in BASELINE.read_text().splitlines():
        if line.strip():
            digest, name = line.split(None, 1)
            hashes[name.strip()] = digest
    return hashes


def _tree_snapshot(directory: Path) -> dict[str, tuple]:
    """Read-only recursive snapshot of names, kinds, modes and content hashes."""
    entries: dict[str, tuple] = {}
    if not directory.exists():
        return entries
    for path in sorted(directory.rglob("*")):
        rel = str(path.relative_to(directory))
        stat = path.lstat()
        if path.is_symlink():
            entries[rel] = ("link", os.readlink(path))
        elif path.is_dir():
            entries[rel] = ("dir", stat.st_mode, stat.st_mtime_ns)
        else:
            entries[rel] = ("file", stat.st_mode, stat.st_size, _sha256(path))
    return entries


def _live_snapshot(directories: list[Path]) -> dict[str, tuple]:
    """Identity of each live directory plus a recursive listing.

    The directory tuple is (mode, ino, mtime, ctime), which catches a chmod, a
    replacement or any entry appearing/disappearing. Per entry the listing
    records the relative name, kind, mode and - for directories - the inode.
    File mtime/ctime/size and file inodes are deliberately excluded: the live
    launchd jobs append to their logs and rewrite state files atomically on a
    schedule, which would make a stricter snapshot flaky without adding
    protection for what the rehearsal could change (it never opens these files
    for writing; a rename-replace keeps the same name and mode).
    """
    snapshot: dict[str, tuple] = {}
    for directory in directories:
        stat = directory.stat()
        entries = []
        for path in sorted(directory.rglob("*")):
            rel = str(path.relative_to(directory))
            entry = path.lstat()
            if path.is_symlink():
                entries.append((rel, "link", entry.st_mode))
            elif path.is_dir():
                entries.append((rel, "dir", entry.st_mode, entry.st_ino))
            else:
                entries.append((rel, "file", entry.st_mode))
        snapshot[str(directory)] = (
            stat.st_mode,
            stat.st_ino,
            stat.st_mtime_ns,
            stat.st_ctime_ns,
            tuple(entries),
        )
    return snapshot


def _script_root() -> Path | None:
    """The ROOT the shipped script hardcodes, or None if it is not a literal path."""
    for line in SCRIPT.read_text().splitlines():
        match = re.match(r'\s*ROOT="([^"]+)"', line)
        if match:
            value = match.group(1)
            if "$" in value or value.startswith("~"):
                return None
            return Path(value)
    return None


class LaunchdRehearsalBase(unittest.TestCase):
    """Isolated deployment + stateful launchctl, with per-test live-state proof."""

    def _require_live_deployment(self) -> Path:
        root = _script_root()
        if root is None:
            # Portable checkout: the script derives ROOT at run time, so there
            # is no hardcoded live deployment to protect. The rehearsal still
            # proves the real ~/Library/LaunchAgents tree is untouched.
            return SCRIPT.resolve().parent
        self.assertTrue(root.is_dir(), f"live deployment root missing: {root}")
        for directory in (root / "state", root / "state" / "logs"):
            self.assertTrue(directory.is_dir(), f"live directory missing: {directory}")
            self.assertEqual(
                directory.stat().st_mode & 0o777,
                0o700,
                f"live directory {directory} is not 0700",
            )
        return root

    def setUp(self) -> None:
        # Fail before anything is spawned if the live deployment this rehearsal
        # must never touch is not in the state the snapshot assumes.
        self.live_root = self._require_live_deployment()
        self.live_dirs = [
            directory
            for directory in (self.live_root / "state", self.live_root / "state" / "logs")
            if directory.is_dir()
        ]
        self.live_before = _live_snapshot(self.live_dirs)
        self.real_la_before = _tree_snapshot(REAL_LA_DIR)

        self.tmp = Path(tempfile.mkdtemp(prefix="launchd-rehearsal-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        (self.home / "Library").mkdir(parents=True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.stub = self.bin / "launchctl"
        self.stub.write_text(STUB_LAUNCHCTL)
        self.stub.chmod(0o755)
        self.log = self.tmp / "launchctl.log"
        self.la_dir = self.home / "Library" / "LaunchAgents"

        # The executed script is a temp copy with ROOT rewritten: the shipped
        # script is never run against the live deployment.
        self.deployment = self.tmp / "deployment"
        (self.deployment / "state" / "logs").mkdir(parents=True)
        for name in TARGET_SCRIPTS:
            shutil.copy2(ROOT / name, self.deployment / name)
        self.script = self.tmp / "manage_stage1_launchd.sh"
        rewritten, replacements = re.subn(
            r'(?m)^ROOT=.*$', f'ROOT="{self.deployment}"', SCRIPT.read_text()
        )
        self.assertEqual(replacements, 1, "shipped script has no single literal ROOT= line")
        self.assertNotIn(str(self.live_root), rewritten)
        self.script.write_text(rewritten)
        self.script.chmod(0o755)

    def tearDown(self) -> None:
        self.assertEqual(
            self.real_la_before,
            _tree_snapshot(REAL_LA_DIR),
            "rehearsal changed the real ~/Library/LaunchAgents",
        )
        self.assertEqual(
            self.live_before,
            _live_snapshot(self.live_dirs),
            "rehearsal changed the live deployment state/logs",
        )

    # -- harness ---------------------------------------------------------

    def env(self, **overrides: str) -> dict[str, str]:
        env = dict(os.environ)
        env.update(
            HOME=str(self.home),
            LAUNCHCTL_LOG=str(self.log),
            PATH=f"{self.bin}:{os.environ['PATH']}",
        )
        env.update(overrides)
        return env

    def _assert_stub_first(self, env: dict[str, str]) -> None:
        # Precondition: the stub, not the real launchctl, is what PATH resolves.
        self.assertEqual(
            Path(shutil.which("launchctl", path=env["PATH"])).resolve(),
            self.stub.resolve(),
        )

    def run_script(
        self, action: str | None, check: bool = True, **overrides: str
    ) -> subprocess.CompletedProcess:
        env = self.env(**overrides)
        self._assert_stub_first(env)
        command = ["/bin/bash", str(self.script)]
        if action is not None:
            command.append(action)
        proc = subprocess.run(
            command,
            env=env,
            cwd=str(self.tmp),
            capture_output=True,
            text=True,
            timeout=120,
        )
        if check:
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(self.log.exists(), "script never reached its launchctl calls")
        return proc

    def start_script(self, action: str, **overrides: str) -> subprocess.Popen:
        env = self.env(**overrides)
        self._assert_stub_first(env)
        return subprocess.Popen(
            ["/bin/bash", str(self.script), action],
            env=env,
            cwd=str(self.tmp),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    # -- stub state and log ----------------------------------------------

    @property
    def stub_state(self) -> Path:
        return self.bin / "state"

    def loaded_labels(self) -> list[str]:
        state = self.stub_state / "loaded"
        if not state.exists():
            return []
        return [line for line in state.read_text().splitlines() if line]

    def call_records(self) -> list[tuple[int, int, str]]:
        """(writer pid, exit code, args) per launchctl call, in log order."""
        if not self.log.exists():
            return []
        records = []
        for line in self.log.read_text().splitlines():
            if line:
                writer, code, args = line.split(" ", 2)
                records.append((int(writer), int(code), args))
        return records

    def calls(self) -> list[tuple[int, str]]:
        return [(writer, args) for writer, _, args in self.call_records()]

    def by_writer(self) -> dict[int, list[str]]:
        sequences: dict[int, list[str]] = {}
        for writer, args in self.calls():
            sequences.setdefault(writer, []).append(args)
        return sequences

    def expected_sequence(self) -> list[str]:
        sequence = []
        for label in LABELS:
            plist = str(self.la_dir / f"{label}.plist")
            sequence.append(f"bootout gui/{os.getuid()} {plist}")
            sequence.append(f"bootstrap gui/{os.getuid()} {plist}")
        sequence.append("list")
        return sequence

    def plists(self) -> dict[str, dict]:
        return {
            path.stem: plistlib.loads(path.read_bytes())
            for path in sorted(self.la_dir.glob("*.plist"))
        }

    def plist_bytes(self) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in sorted(self.la_dir.iterdir())}

    def assert_managed_only(self) -> None:
        self.assertEqual(
            sorted(p.name for p in self.la_dir.iterdir()),
            sorted(f"{label}.plist" for label in LABELS),
        )

    def assert_bootout_precedes_bootstrap(self, sequence: list[str]) -> None:
        """Per writer: a label is never bootstrapped while still loaded."""
        outstanding: dict[str, int] = {}
        for call in sequence:
            verb, _, rest = call.partition(" ")
            label = Path(rest.split(" ")[-1]).stem if rest else ""
            if verb == "bootout":
                outstanding[label] = outstanding.get(label, 0) + 1
            elif verb == "bootstrap":
                self.assertGreater(
                    outstanding.get(label, 0),
                    0,
                    f"bootstrap without a preceding bootout: {call}",
                )
                outstanding[label] -= 1

    def assert_log_replays_to_loaded_set(self) -> int:
        """Global ordering: replay the whole log as a load state machine.

        A successful bootstrap may only load an unloaded label; a refused
        bootstrap (exit 5) may only target an already-loaded label; bootout
        unloads. After replay the loaded set must be exactly the three labels.
        Returns the number of duplicate-bootstrap refusals observed.
        """
        loaded: set[str] = set()
        refusals = 0
        for _, code, args in self.call_records():
            verb, _, rest = args.partition(" ")
            label = Path(rest.split(" ")[-1]).stem if rest else ""
            if verb == "bootout":
                loaded.discard(label)
            elif verb == "bootstrap":
                if code == 0:
                    self.assertNotIn(
                        label, loaded, f"successful duplicate bootstrap: {args}"
                    )
                    loaded.add(label)
                else:
                    self.assertEqual(code, 5, f"unexpected bootstrap failure: {args}")
                    self.assertIn(
                        label, loaded, f"bootstrap refused while not loaded: {args}"
                    )
                    refusals += 1
        self.assertEqual(loaded, set(LABELS))
        return refusals


class LaunchdIsolationTests(LaunchdRehearsalBase):
    def test_executes_rewritten_copy_not_the_shipped_script(self) -> None:
        self.assertNotEqual(self.script.resolve(), SCRIPT.resolve())
        self.assertTrue(self.script.is_relative_to(self.tmp))
        text = self.script.read_text()
        self.assertIn(f'ROOT="{self.deployment}"', text)
        self.assertNotIn(str(self.live_root), text)

        self.run_script("install")
        for data in self.plists().values():
            self.assertEqual(data["WorkingDirectory"], str(self.deployment))
            self.assertTrue(Path(data["ProgramArguments"][2]).is_relative_to(self.deployment))


class LaunchdInstallRehearsalTests(LaunchdRehearsalBase):
    def test_install_writes_exactly_three_expected_plists(self) -> None:
        self.run_script("install")

        self.assert_managed_only()
        plists = self.plists()
        self.assertEqual(set(plists), set(LABELS))
        baseline = _baseline_hashes()
        python3 = shutil.which("python3", path=self.env()["PATH"])
        self.assertIsNotNone(python3)
        assert python3 is not None

        for label, (script, minute) in LABELS.items():
            plist_path = self.la_dir / f"{label}.plist"
            self.assertEqual(
                plist_path.stat().st_mode & 0o777, 0o644, f"{plist_path} is not 0644"
            )
            data = plists[label]
            self.assertEqual(data["Label"], label)
            self.assertEqual(data["StartCalendarInterval"], {"Minute": minute})
            self.assertEqual(sorted(data["StartCalendarInterval"]), ["Minute"])

            args = data["ProgramArguments"]
            self.assertEqual(len(args), 3)
            self.assertEqual(args[1], "-u")
            # Interpreter identity: basename python3, same file the harness PATH
            # resolves (the script uses `command -v python3`).
            self.assertEqual(Path(args[0]).name, "python3")
            self.assertEqual(Path(args[0]).resolve(), Path(python3).resolve())
            self.assertTrue(Path(args[0]).is_file(), args[0])

            workdir = Path(data["WorkingDirectory"])
            self.assertTrue(workdir.is_absolute())
            self.assertTrue(workdir.is_dir(), str(workdir))
            self.assertEqual(args[2], str(workdir / script))

            # The target only needs read access: deployment copies are 0755
            # while the repository files are 0644, and `python3 -u` never
            # executes the script itself.
            target = Path(args[2])
            self.assertTrue(target.is_file(), args[2])
            self.assertTrue(os.access(target, os.R_OK), args[2])

            # Hash leg: the plist target is the repository script, matching
            # both BASELINE.sha256 and the repository copy.
            self.assertEqual(
                _sha256(target),
                baseline[script],
                f"{script} does not match BASELINE.sha256",
            )
            self.assertEqual(_sha256(target), _sha256(ROOT / script), script)

            self.assertEqual(
                data["StandardOutPath"], str(workdir / "state" / "logs" / f"{label}.out.log")
            )
            self.assertEqual(
                data["StandardErrorPath"], str(workdir / "state" / "logs" / f"{label}.err.log")
            )
            self.assertEqual(data["EnvironmentVariables"]["HOME"], str(self.home))
            self.assertEqual(data["EnvironmentVariables"]["TZ"], "America/Chicago")
            self.assertIn(str(self.home / "go" / "bin"), data["EnvironmentVariables"]["PATH"])
            self.assertEqual(data["ProcessType"], "Background")

    def test_install_bootout_then_bootstrap_per_label(self) -> None:
        self.run_script("install")

        sequences = self.by_writer()
        self.assertEqual(len(sequences), 1)
        (sequence,) = sequences.values()
        self.assertEqual(sequence, self.expected_sequence())
        self.assert_bootout_precedes_bootstrap(sequence)
        self.assertEqual(sorted(self.loaded_labels()), sorted(LABELS))

    def test_real_launch_agents_directory_is_untouched(self) -> None:
        before = _tree_snapshot(REAL_LA_DIR)
        self.run_script("install")
        self.run_script("uninstall")
        self.assertEqual(before, _tree_snapshot(REAL_LA_DIR))
        # Everything the script wrote went under the temp HOME.
        self.assertTrue(self.la_dir.is_relative_to(self.home))


class LaunchdOverlapRehearsalTests(LaunchdRehearsalBase):
    def test_second_install_is_idempotent(self) -> None:
        self.run_script("install")
        first = self.plist_bytes()
        self.run_script("install")

        self.assert_managed_only()
        self.assertEqual(self.plist_bytes(), first)
        self.assertEqual(sorted(self.loaded_labels()), sorted(LABELS))
        sequences = self.by_writer()
        self.assertEqual(len(sequences), 2)
        for sequence in sequences.values():
            self.assertEqual(sequence, self.expected_sequence())

    def test_parallel_installs_converge_to_one_set(self) -> None:
        """Two concurrent installs converge; a duplicate bootstrap is refused.

        Accepted outcome: exactly one installer exits 0. The other may exit
        nonzero (5) because a bootstrap races a sibling's bootstrap of the same
        label and the stateful stub refuses a duplicate load, exactly as real
        launchd does; the script's ``set -e`` then stops that writer. The final
        loaded set and the plists must still be exactly the single-install set.

        The rendezvous makes the refusal deterministic: the first bootout of
        the census label waits for the sibling's bootout, so both writers are
        between bootout and bootstrap when the duplicate attempt happens.
        """
        self.run_script("install")
        baseline = self.plist_bytes()

        rendezvous = {
            "LAUNCHCTL_RENDEZVOUS": "1",
            "LAUNCHCTL_RENDEZVOUS_LABEL": "com.pr-review-loop.census",
        }
        first = self.start_script("install", **rendezvous)
        second = self.start_script("install", **rendezvous)
        _, first_err = first.communicate(timeout=120)
        _, second_err = second.communicate(timeout=120)

        # Convergence is the invariant: one clean set, byte-identical to a
        # single install, regardless of how the two writers interleaved.
        self.assert_managed_only()
        self.assertEqual(self.plist_bytes(), baseline)
        for raw in self.plist_bytes().values():
            plistlib.loads(raw)  # every plist parses; none is truncated

        self.assertEqual(sorted(self.loaded_labels()), sorted(LABELS))
        refusals = self.assert_log_replays_to_loaded_set()
        self.assertGreaterEqual(
            refusals, 1, "stateful stub never refused a duplicate bootstrap"
        )

        sequences = self.by_writer()
        self.assertTrue(sequences, "no launchctl call was recorded")
        for sequence in sequences.values():
            self.assert_bootout_precedes_bootstrap(sequence)
        self.assertIn(0, (first.returncode, second.returncode), (first_err, second_err))


class LaunchdInterruptedSwitchTests(LaunchdRehearsalBase):
    def test_interrupted_switch_heals_on_reinstall(self) -> None:
        self.run_script("install")
        baseline = self.plist_bytes()

        # Partial state: one truncated plist, one missing. The script keeps no
        # temp/backup files, so none is planted.
        census = self.la_dir / "com.pr-review-loop.census.plist"
        census.write_bytes(census.read_bytes()[:40])
        (self.la_dir / "com.pr-review-loop.validate.plist").unlink()

        self.run_script("install")

        self.assert_managed_only()
        self.assertEqual(self.plist_bytes(), baseline)
        self.plists()  # all three parse
        sequences = self.by_writer()
        self.assertEqual(len(sequences), 2)
        healing = list(sequences.values())[-1]
        self.assertEqual(healing, self.expected_sequence())

    def test_uninstall_with_partial_state_keeps_foreign_plists(self) -> None:
        self.run_script("install")
        (self.la_dir / "com.pr-review-loop.validate.plist").unlink()
        census = self.la_dir / "com.pr-review-loop.census.plist"
        census.write_bytes(census.read_bytes()[:40])
        foreign = self.la_dir / "com.other.tool.plist"
        foreign.write_text("<?xml version=\"1.0\"?><plist version=\"1.0\"><dict/></plist>\n")

        proc = self.run_script("uninstall")

        self.assertEqual(proc.stdout.strip(), "Uninstalled Stage 1 LaunchAgents.")
        self.assertEqual(sorted(p.name for p in self.la_dir.iterdir()), [foreign.name])
        self.assertEqual(self.loaded_labels(), [])
        sequence = list(self.by_writer().values())[-1]
        self.assertEqual(
            sequence,
            [f"bootout gui/{os.getuid()} {self.la_dir / f'{label}.plist'}" for label in LABELS],
        )

        # Uninstalling an already-empty directory is still a clean no-op.
        self.run_script("uninstall")
        self.assertEqual(sorted(p.name for p in self.la_dir.iterdir()), [foreign.name])

    def test_uninstall_install_cycle_restores_canonical_state(self) -> None:
        self.run_script("install")
        baseline = self.plist_bytes()
        self.run_script("uninstall")
        self.assertEqual(list(self.la_dir.iterdir()), [])
        self.assertEqual(self.loaded_labels(), [])
        self.run_script("install")
        self.assert_managed_only()
        self.assertEqual(self.plist_bytes(), baseline)


class LaunchdStatusRehearsalTests(LaunchdRehearsalBase):
    def test_status_reports_loaded_labels(self) -> None:
        self.run_script("install")
        proc = self.run_script("status")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("PID", proc.stdout)
        for label in LABELS:
            self.assertIn(label, proc.stdout)

    def test_no_argument_defaults_to_status(self) -> None:
        self.run_script("install")
        proc = self.run_script(None)
        self.assertEqual(proc.returncode, 0)
        for label in LABELS:
            self.assertIn(label, proc.stdout)

    def test_unknown_action_prints_usage_and_exits_2(self) -> None:
        proc = self.run_script("bogus", check=False)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("Usage:", proc.stderr)
        self.assertEqual(self.call_records(), [])


if __name__ == "__main__":
    unittest.main()
