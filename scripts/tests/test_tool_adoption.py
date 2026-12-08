"""Tests for the ops/tool-adoption scripts.

Each test class covers one shipped script under ``ops/tool-adoption/``.
The tests extract the relevant function / caller text from the shipped
script and execute it under stubs, so they regress if the shipped code
reverts. Later findings append their own test classes to this file.
"""

import ast
import hashlib
import os
import platform
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

PLANNOTATOR_INSTALL = REPO_ROOT / "ops" / "tool-adoption" / "plannotator" / "install.sh"
ISOLATION_INSTALL = REPO_ROOT / "ops" / "tool-adoption" / "isolation" / "install.sh"
SANDBOX_RUN = (
    REPO_ROOT / "ops" / "tool-adoption" / "isolation" / "bin" / "sandbox-run"
)
GATE_SOURCE = (
    REPO_ROOT
    / "ops"
    / "tool-adoption"
    / "isolation"
    / "gate"
    / "sandbox-gate.c"
)
PROBE_READS = (
    REPO_ROOT / "ops" / "tool-adoption" / "isolation" / "probes" / "probe_reads.py"
)


def _extract_function(text, name):
    lines = text.splitlines()
    start = None
    for idx, line in enumerate(lines):
        if line.startswith(f"{name}() {{"):
            start = idx
            break
    if start is None:
        raise AssertionError(f"function {name}() not found")
    for idx in range(start + 1, len(lines)):
        if lines[idx] == "}":
            return "\n".join(lines[start : idx + 1]) + "\n"
    raise AssertionError(f"function {name}() has no closing brace")


def _extract_caller_block(text):
    lines = text.splitlines()
    start = None
    for idx, line in enumerate(lines):
        if "if verify_attestation" in line:
            start = idx
            break
    if start is None:
        raise AssertionError("caller block 'if verify_attestation' not found")
    for idx in range(start + 1, len(lines)):
        if lines[idx] == "  fi":
            return "\n".join(lines[start : idx + 1]) + "\n"
    raise AssertionError("caller block has no closing '  fi'")


def _extract_py_function(text, name):
    """Source of a top-level def in a shipped Python file under test.

    Same intent as _extract_function(), for Python instead of shell: the
    tests exec the extracted text, so they regress if the shipped code
    reverts.
    """
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(text, node) + "\n"
    raise AssertionError(f"function {name}() not found")


class PlannotatorAttestationTests(unittest.TestCase):
    """Finding 1: attestation rejection must fail closed.

    verify_attestation() must distinguish gh absent (1) from gh present
    but verification failed (2) from verified (0), and the caller must
    only take the pinned-checksum proceed path when gh is absent.
    """

    @classmethod
    def setUpClass(cls):
        cls.install_text = PLANNOTATOR_INSTALL.read_text()
        cls.function_text = _extract_function(cls.install_text, "verify_attestation")
        cls.caller_text = _extract_caller_block(cls.install_text)

    def _run_sh(self, body, gh_mode):
        """Run body under /bin/sh with a stub gh controlled by gh_mode.

        gh_mode: "accept" (stub exits 0), "reject" (stub exits 1),
        or "absent" (no gh on PATH).
        """
        with tempfile.TemporaryDirectory() as tmp:
            stub_dir = Path(tmp) / "bin"
            stub_dir.mkdir()
            if gh_mode in ("accept", "reject"):
                gh = stub_dir / "gh"
                exit_code = "0" if gh_mode == "accept" else "1"
                gh.write_text(f"#!/bin/sh\nexit {exit_code}\n")
                gh.chmod(0o755)
                path = str(stub_dir)
            elif gh_mode == "absent":
                path = str(stub_dir)
            else:  # pragma: no cover - guard against typos in tests
                raise ValueError(gh_mode)
            env = dict(os.environ)
            env["PATH"] = path
            result = subprocess.run(
                ["/bin/sh", "-c", body],
                capture_output=True,
                text=True,
                env=env,
            )
            return result

    def _caller_body(self, expected):
        return (
            'say() { printf \'%s\\n\' "$*"; }\n'
            'die() { printf \'%s\\n\' "DIE: $*"; exit 99; }\n'
            'REPO="backnotprop/plannotator"\n'
            'TAG="v0.28.63"\n'
            'SIGNER_WORKFLOW="backnotprop/plannotator/.github/workflows/release.yml"\n'
            f'EXPECTED="{expected}"\n'
            'PLATFORM="linux-x64"\n'
            'ASSET="plannotator-linux-x64"\n'
            'staging="/tmp"\n'
            + self.function_text
            + self.caller_text
        )

    def _direct_body(self):
        return (
            'say() { printf \'%s\\n\' "$*"; }\n'
            'die() { printf \'%s\\n\' "DIE: $*"; exit 99; }\n'
            'REPO="backnotprop/plannotator"\n'
            'TAG="v0.28.63"\n'
            'SIGNER_WORKFLOW="backnotprop/plannotator/.github/workflows/release.yml"\n'
            + self.function_text
            + 'verify_attestation "/tmp/plannotator-linux-x64"\n'
            + 'printf \'RC:%s\\n\' "$?"\n'
        )

    # --- caller cases -------------------------------------------------

    def test_caller_accept_verified(self):
        result = self._run_sh(self._caller_body("abc123"), "accept")
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("attestation verified", output)
        self.assertNotIn("DIE:", output)

    def test_caller_reject_with_expected_dies(self):
        result = self._run_sh(self._caller_body("abc123"), "reject")
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 99, output)
        self.assertIn("DIE:", output)
        self.assertNotIn(
            "proceeding on the pinned checksum anchor", output
        )

    def test_caller_reject_without_expected_dies(self):
        result = self._run_sh(self._caller_body(""), "reject")
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 99, output)
        self.assertIn("DIE:", output)

    def test_caller_absent_with_expected_proceeds(self):
        result = self._run_sh(self._caller_body("abc123"), "absent")
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("proceeding on the pinned checksum anchor", output)
        self.assertNotIn("DIE:", output)

    def test_caller_absent_without_expected_dies(self):
        result = self._run_sh(self._caller_body(""), "absent")
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 99, output)
        self.assertIn("DIE:", output)

    # --- direct return-code assertions --------------------------------

    def test_return_code_absent_is_1(self):
        result = self._run_sh(self._direct_body(), "absent")
        output = result.stdout + result.stderr
        self.assertIn("RC:1", output)

    def test_return_code_reject_is_2(self):
        result = self._run_sh(self._direct_body(), "reject")
        output = result.stdout + result.stderr
        self.assertIn("RC:2", output)

    def test_return_code_accept_is_0(self):
        result = self._run_sh(self._direct_body(), "accept")
        output = result.stdout + result.stderr
        self.assertIn("RC:0", output)


class IsolationInstallDirTests(unittest.TestCase):
    """Finding 2: installed directories need explicit modes.

    place() and the installer's other directory-creation sites must not
    leave install-tree directories at the caller's umask (0700 under
    umask 077); the dropped-privilege payload uid (65534) must be able
    to traverse the whole install chain and read the placed probes.

    The behavioural harness replicates the composite install's
    directory-relevant sequence in order (coordinator addendum,
    option A): the main-flow ensure_dir calls for $WS and $BIN_DIR,
    a placement into $BIN_DIR, the $PILOT_DIR/inner.sh placement,
    then the $PILOT_DIR/probes/probe.py placement.
    """

    @classmethod
    def setUpClass(cls):
        cls.install_text = ISOLATION_INSTALL.read_text()
        cls.sha_of_text = _extract_function(cls.install_text, "sha_of")
        cls.place_text = _extract_function(cls.install_text, "place")
        try:
            cls.ensure_dir_text = _extract_function(
                cls.install_text, "ensure_dir"
            )
        except AssertionError:
            cls.ensure_dir_text = None

    def _harness_body(self, scratch):
        parts = [
            'say() { printf \'%s\\n\' "$*"; }\n',
            'die() { printf \'%s\\n\' "DIE: $*" >&2; exit 99; }\n',
            self.sha_of_text,
        ]
        if self.ensure_dir_text is not None:
            parts.append(self.ensure_dir_text)
        parts.append(self.place_text)
        parts.append(
            "WS=" + shlex.quote(str(scratch / "workspace")) + "\n"
            "BIN_DIR=\"$WS/bin\"\n"
            "PILOT_DIR=\"$WS/isolation-pilot\"\n"
            "SRC=" + shlex.quote(str(scratch / "src")) + "\n"
            "umask 077\n"
            # Guarded so that on the pre-fix tree (no ensure_dir) the
            # place-driven assertions still execute and fail on their
            # own modes, rather than the harness dying on a missing
            # function before any placement happens.
            "if type ensure_dir >/dev/null 2>&1; then\n"
            "  ensure_dir \"$WS\"\n"
            "  ensure_dir \"$BIN_DIR\"\n"
            "fi\n"
            "place \"$SRC/bin_fixture\" \"$BIN_DIR/bin_fixture\" 755\n"
            "place \"$SRC/inner_fixture\" \"$PILOT_DIR/inner.sh\" 755\n"
            "place \"$SRC/probe_fixture\" \"$PILOT_DIR/probes/probe.py\" 755\n"
        )
        return "".join(parts)

    def test_install_chain_directories_are_0755_and_traversable(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            scratch = Path(tmp)
            # The scratch root itself must be traversable by uid 65534,
            # or it confounds the dropped-privilege read below.
            scratch.chmod(0o755)
            src = scratch / "src"
            src.mkdir()
            (src / "bin_fixture").write_text("bin fixture\n")
            (src / "inner_fixture").write_text("inner fixture\n")
            (src / "probe_fixture").write_text("probe fixture\n")

            result = subprocess.run(
                ["/bin/sh", "-c", self._harness_body(scratch)],
                capture_output=True,
                text=True,
            )
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)

            ws = scratch / "workspace"
            bin_dir = ws / "bin"
            pilot_dir = ws / "isolation-pilot"
            probes_dir = pilot_dir / "probes"
            placed = [
                bin_dir / "bin_fixture",
                pilot_dir / "inner.sh",
                probes_dir / "probe.py",
            ]
            for path in placed:
                self.assertTrue(path.is_file(), f"placed file missing: {path}")

            for path in (ws, bin_dir, pilot_dir, probes_dir):
                mode = stat.S_IMODE(path.stat().st_mode)
                self.assertEqual(
                    mode,
                    0o755,
                    f"{path} has mode {oct(mode)}, expected 0o755",
                )

            probe_mode = stat.S_IMODE((probes_dir / "probe.py").stat().st_mode)
            self.assertTrue(
                probe_mode & stat.S_IROTH,
                f"probe file should be world-readable, got {oct(probe_mode)}",
            )

            setpriv = shutil.which("setpriv")
            if setpriv is not None and os.geteuid() == 0:
                read = subprocess.run(
                    [
                        setpriv,
                        "--reuid=65534",
                        "--regid=65534",
                        "--clear-groups",
                        "cat",
                        str(probes_dir / "probe.py"),
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(
                    read.returncode,
                    0,
                    "dropped-privilege read of the probes file failed: "
                    + read.stdout
                    + read.stderr,
                )
                self.assertIn("probe fixture", read.stdout)

    def test_mkdir_p_sites_are_only_audited_exceptions(self):
        # The ensure_dir helper's own internal `mkdir -p "$1"` is the
        # sanctioned creation mechanism, not a creation site: remove
        # the helper's text before auditing the remaining sites, or
        # the audit could never pass with the mandated fix in place.
        audited_text = self.install_text
        if self.ensure_dir_text is not None:
            audited_text = audited_text.replace(self.ensure_dir_text, "")
        allowed = (
            'mkdir -p "$staging/extract"',
            'mkdir -p "$BREW_PREFIX"',
            'brew_as_user mkdir -p "$BREW_PREFIX/bin"',
        )
        offenders = []
        for line in audited_text.splitlines():
            if line.lstrip().startswith("#"):
                # Comment prose (e.g. the ensure_dir header, which
                # mentions mkdir -p by name) is not a creation site.
                continue
            if "mkdir -p" not in line:
                continue
            if any(exception in line for exception in allowed):
                continue
            offenders.append(line.strip())
        self.assertEqual(
            offenders,
            [],
            "unaudited mkdir -p sites remain in isolation/install.sh: "
            + "; ".join(offenders),
        )


class SandboxRunHogtestTests(unittest.TestCase):
    """Finding 3: hogtest must create $PILOT/logs before redirecting into it.

    cmd_hogtest() truncates, appends to, and tees files under
    $PILOT/logs/, but on a fresh install tree nothing creates that
    directory, so every redirection fails with "No such file or
    directory" and the hog workload never runs. The harness runs the
    extracted cmd_hogtest in bash against a fresh PILOT with NO logs/
    subdirectory; a python3 PATH shim that exits 0 immediately stands
    in for the host sentinel, so the memwatch loop's kill -0 fails
    fast. The shim dir goes first on PATH with the rest of PATH kept
    intact for the real coreutils the function uses.
    """

    @classmethod
    def setUpClass(cls):
        cls.sandbox_text = SANDBOX_RUN.read_text()
        cls.hogtest_text = _extract_function(cls.sandbox_text, "cmd_hogtest")

    def test_hogtest_creates_pilot_logs_and_completes(self):
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp)
            pilot = scratch / "pilot"
            pilot.mkdir()
            # Deliberately NO pilot/logs/: a fresh install tree has none.
            run_dir = scratch / "runs" / "test1"
            (run_dir / "worktree").mkdir(parents=True)

            shim_dir = scratch / "shim"
            shim_dir.mkdir()
            python3_stub = shim_dir / "python3"
            python3_stub.write_text("#!/bin/sh\nexit 0\n")
            python3_stub.chmod(0o755)

            body = (
                "PILOT=" + shlex.quote(str(pilot)) + "\n"
                "check_tools() { :; }\n"
                "run_dir_for() { printf '%s\\n' "
                + shlex.quote(str(run_dir))
                + "; }\n"
                'cmd_exec() { printf \'[exec] %s\\n\' "$*"; return 0; }\n'
                'die() { printf \'%s\\n\' "DIE: $*" >&2; exit 99; }\n'
                + self.hogtest_text
                + "cmd_hogtest test1\n"
            )
            env = dict(os.environ)
            env["PATH"] = str(shim_dir) + os.pathsep + env.get("PATH", "")
            result = subprocess.run(
                ["/bin/bash", "-c", body],
                capture_output=True,
                text=True,
                env=env,
                timeout=60,
            )
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)
            self.assertNotIn("No such file or directory", result.stderr)
            self.assertTrue(
                (pilot / "logs" / "hog-test1.log").is_file(),
                "hog log missing: " + output,
            )
            self.assertTrue(
                (pilot / "logs" / "hog-summary-test1.txt").is_file(),
                "hog summary missing: " + output,
            )


class SandboxRunGoferRetryTests(unittest.TestCase):
    """Codex PR #156 P2: separate runtime diagnostics from payload output.

    cmd_exec_runsc() must only retry when runsc itself reports a pre-start
    gofer-creation failure via --log, never when payload stdout/stderr
    emits 'cannot create gofer process' and exits 128.
    """

    @classmethod
    def setUpClass(cls):
        cls.sandbox_text = SANDBOX_RUN.read_text()
        cls.exec_runsc_text = _extract_function(
            cls.sandbox_text, "cmd_exec_runsc"
        )

    def _run_case(self, runsc_script):
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp)
            run_dir = scratch / "runs" / "test1"
            (run_dir / "worktree").mkdir(parents=True)
            skills_dir = scratch / "skills"
            skills_dir.mkdir()
            count_file = scratch / "starts.txt"

            runsc_stub = scratch / "runsc"
            runsc_stub.write_text(runsc_script)
            runsc_stub.chmod(0o755)

            body = (
                "RUNSC_BIN=" + shlex.quote(str(runsc_stub)) + "\n"
                "RUNSC_PIN=test\n"
                "SKILLS_TREE=" + shlex.quote(str(skills_dir)) + "\n"
                "WALL_DEFAULT=10\n"
                "COUNT_FILE=" + shlex.quote(str(count_file)) + "\n"
                "export COUNT_FILE\n"
                "run_dir_for() { printf '%s\\n' "
                + shlex.quote(str(run_dir))
                + "; }\n"
                "check_runsc() { :; }\n"
                "assert_no_credentials() { :; }\n"
                'scrubbed_env() { "$@"; }\n'
                'die() { printf \'%s\\n\' "DIE: $*" >&2; exit 99; }\n'
                + self.exec_runsc_text
                + 'cmd_exec_runsc test1 "echo hi"\n'
            )
            result = subprocess.run(
                ["/bin/bash", "-c", body],
                capture_output=True,
                text=True,
                timeout=30,
            )
            starts = (
                len(count_file.read_text().splitlines())
                if count_file.exists()
                else 0
            )
            return result, starts

    def test_payload_output_cannot_trigger_retry(self):
        stub = """#!/bin/bash
for arg in "$@"; do
  case "$arg" in
    spec)
      printf '{"process": {}, "mounts": []}\\n' > config.json
      exit 0
      ;;
    run)
      echo "start" >> "$COUNT_FILE"
      echo "cannot create gofer process"
      exit 128
      ;;
    delete)
      exit 0
      ;;
  esac
done
exit 0
"""
        result, starts = self._run_case(stub)
        self.assertEqual(
            result.returncode, 128, result.stdout + result.stderr
        )
        self.assertEqual(starts, 1, "payload output spoofed a retry")

    def test_runtime_log_gofer_error_retries(self):
        stub = """#!/bin/bash
log_path=""
sub=""
for arg in "$@"; do
  case "$arg" in
    --log=*) log_path="${arg#--log=}" ;;
    spec|run|delete) sub="$arg" ;;
  esac
done
case "$sub" in
  spec)
    printf '{"process": {}, "mounts": []}\\n' > config.json
    exit 0
    ;;
  run)
    echo "start" >> "$COUNT_FILE"
    n=$(wc -l < "$COUNT_FILE")
    if [ "$n" -eq 1 ]; then
      printf '{"msg":"creating container: cannot create gofer process","level":"error"}\\n' > "$log_path"
      exit 128
    fi
    echo "payload ok"
    exit 0
    ;;
  delete)
    exit 0
    ;;
esac
exit 0
"""
        result, starts = self._run_case(stub)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(starts, 2, "runtime --log error did not retry")


class ProbeReadsDefaultRouteTests(unittest.TestCase):
    """Finding: the routing probe must SELECT default routes, not skip them.

    Criterion 1g asserts the sandbox has no default route. The predicate
    used to keep only rows whose destination was NOT 00000000 and then
    assert that remainder was empty, so a namespace holding only a
    default route passed while a connected-only table failed. Fixtures
    here pin the predicate in both directions.
    """

    HEADER = (
        "Iface\tDestination\tGateway\t\tFlags\tRefCnt\tUse\tMetric"
        "\tMask\t\tMTU\tWindow\tIRTT"
    )
    DEFAULT_ROW = "eth0\t00000000\t010011AC\t0003\t0\t0\t0\t00000000\t0\t0\t0"
    CONNECTED_ROW = "eth0\t000011AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0"

    @classmethod
    def setUpClass(cls):
        source = _extract_py_function(PROBE_READS.read_text(), "default_routes")
        namespace = {}
        exec(source, namespace)  # noqa: S102 - shipped code under test
        cls.default_routes = staticmethod(namespace["default_routes"])

    def _table(self, *rows):
        return "\n".join((self.HEADER,) + rows) + "\n"

    def test_default_only_table_is_selected(self):
        rows = self.default_routes(self._table(self.DEFAULT_ROW))
        self.assertEqual(len(rows), 1, "default-only table must be selected")

    def test_connected_only_table_selects_nothing(self):
        rows = self.default_routes(self._table(self.CONNECTED_ROW))
        self.assertEqual(rows, [], "connected-only table holds no default route")

    def test_combined_table_selects_only_the_default(self):
        rows = self.default_routes(self._table(self.CONNECTED_ROW, self.DEFAULT_ROW))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], "00000000")

    def test_header_only_and_short_rows_are_ignored(self):
        self.assertEqual(self.default_routes(self.HEADER + "\n"), [])
        self.assertEqual(self.default_routes(self._table("", "eth0")), [])


class SandboxRunCleanupTraversalTests(unittest.TestCase):
    """Codex PR #270 P2: cleanup must not delete outside the runs area.

    run_dir_for() interpolated the run-id into $RUNS/<id> with no
    validation, and cmd_cleanup() rm -rf'd the resolved path after
    only an existence check, so `sandbox-run cleanup ../victim`
    deleted a sibling of the runs area (reproduced red-first
    2026-12-08). The fix validates the run-id inside run_dir_for —
    the one function every subcommand resolves its run dir through —
    and every caller refuses loudly when resolution fails.

    The end-to-end cases run the shipped script itself under a fake
    HOME (the script derives $PILOT from $HOME): exactly the
    validation reproduction, plus the legitimate-cleanup happy path.
    """

    @classmethod
    def setUpClass(cls):
        cls.sandbox_text = SANDBOX_RUN.read_text()
        cls.run_dir_for_text = _extract_function(
            cls.sandbox_text, "run_dir_for"
        )
        try:
            cls.valid_run_id_text = _extract_function(
                cls.sandbox_text, "valid_run_id"
            )
        except AssertionError:
            # Pre-fix tree: no validator exists yet; the refusal cases
            # below must fail against the bare run_dir_for.
            cls.valid_run_id_text = ""

    def _resolve(self, run_id):
        """Run the shipped run_dir_for under stubs.

        Prints RD:<path> and exits 0 when the id resolves; exits 42
        (after printing REFUSED) when the caller-side `|| die` guard
        fires.
        """
        body = (
            "RUNS=/pilot/runs\n"
            'die() { printf \'%s\\n\' "DIE: $*" >&2; exit 99; }\n'
            + self.valid_run_id_text
            + self.run_dir_for_text
            + "rd=$(run_dir_for "
            + shlex.quote(run_id)
            + ') || { printf \'REFUSED\\n\'; exit 42; }\n'
            + "printf 'RD:%s\\n' \"$rd\"\n"
        )
        return subprocess.run(
            ["/bin/bash", "-c", body], capture_output=True, text=True
        )

    def test_valid_run_id_resolves_under_runs(self):
        result = self._resolve("run-2026-12-07.1")
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("RD:/pilot/runs/run-2026-12-07.1", output)

    def test_traversal_run_ids_are_refused(self):
        for bad in (
            "../victim",
            "..",
            ".",
            "a/b",
            "/abs/path",
            "",
            "a\\b",
            "white space",
        ):
            with self.subTest(run_id=bad):
                result = self._resolve(bad)
                output = result.stdout + result.stderr
                self.assertNotEqual(result.returncode, 0, output)
                self.assertNotIn("RD:", output)

    def _run_cleanup(self, home, run_id):
        env = dict(os.environ)
        env["HOME"] = str(home)
        return subprocess.run(
            ["/bin/bash", str(SANDBOX_RUN), "cleanup", run_id],
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )

    def test_cleanup_refuses_traversal_and_victim_survives(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            pilot = home / "workspace" / "isolation-pilot"
            (pilot / "runs").mkdir(parents=True)
            victim = pilot / "victim"
            victim.mkdir()
            keep = victim / "keep.txt"
            keep.write_text("do not delete\n")

            result = self._run_cleanup(home, "../victim")
            output = result.stdout + result.stderr
            self.assertNotEqual(result.returncode, 0, output)
            self.assertIn("REFUSED", output)
            self.assertTrue(
                keep.is_file(), "victim file was deleted: " + output
            )

    def test_cleanup_removes_legitimate_run_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            pilot = home / "workspace" / "isolation-pilot"
            run_dir = pilot / "runs" / "run1"
            run_dir.mkdir(parents=True)
            (run_dir / "marker.txt").write_text("run state\n")

            result = self._run_cleanup(home, "run1")
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)
            self.assertIn("OK  run dir removed", output)
            self.assertFalse(run_dir.exists())

class SandboxGateSeccompX32Tests(unittest.TestCase):
    """Codex PR #270 P2: the gate's seccomp denylist ignored the x32 ABI.

    x32-ABI calls report arch AUDIT_ARCH_X86_64 with the syscall number
    ORed with __X32_SYSCALL_BIT (0x40000000), so a denied syscall invoked
    as (native | bit) matched no denylist entry and fell through to
    RET_ALLOW (validated 2026-12-08: live under the gate plus a
    filter-logic evaluation of the constructed program). The fix
    rejects every tagged number with the denylist's own EPERM action,
    immediately after the arch check.

    The filter test below executes the shipped filter construction: it
    extracts install_seccomp() from the shipped source (mechanical
    transform to a builder over a caller buffer, exactly the
    _extract_function idiom), compiles it with a cBPF evaluator, and
    pins the decision for native, x32-tagged and wrong-arch inputs.
    The live test builds the shipped gate and runs the probe payload
    under it, skipping when the host cannot run the gate.
    """

    X32_BIT = 0x40000000
    AUDIT_ARCH_X86_64 = 0xC000003E
    AUDIT_ARCH_I386 = 0x40000003
    SECCOMP_RET_ALLOW = 0x7FFF0000
    SECCOMP_RET_ERRNO_EPERM = 0x00050001
    KEYCTL = 250
    PERSONALITY = 135
    GETPID = 39

    PROBE_SOURCE = r"""
#define _GNU_SOURCE
#include <stdio.h>
#include <errno.h>
#include <string.h>
#include <unistd.h>
#include <sys/syscall.h>

static long raw_syscall(long nr, long a1) {
    long ret;
    errno = 0;
    ret = syscall(nr, a1, 0, 0, 0, 0, 0);
    return ret;
}

static void attempt(const char *name, long nr, long a1) {
    errno = 0;
    long ret = raw_syscall(nr, a1);
    int e = errno;
    printf("%s nr=0x%08lx ret=%ld errno=%d\n", name,
           (unsigned long)nr, ret, e);
    fflush(stdout);
}

int main(void) {
    attempt("keyctl native", 250, 0);
    attempt("keyctl x32", 250 | 0x40000000L, 0);
    attempt("personality native", 135, 0xffffffffL);
    attempt("personality x32", 135 | 0x40000000L, 0xffffffffL);
    attempt("getpid native", 39, 0);
    attempt("getpid x32", 39 | 0x40000000L, 0);
    return 0;
}
"""

    EVALUATOR_SOURCE = r"""
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <linux/filter.h>
#include <linux/seccomp.h>

extern struct sock_filter *gate_filter(unsigned *len_out);

static uint32_t eval(const struct sock_filter *f, unsigned len,
                     uint32_t arch, uint32_t nr) {
    uint32_t data[16];
    memset(data, 0, sizeof(data));
    data[0] = nr;
    data[1] = arch;
    uint32_t A = 0;
    unsigned pc = 0;
    while (pc < len) {
        struct sock_filter ins = f[pc];
        switch (BPF_CLASS(ins.code)) {
        case BPF_LD:
            A = data[ins.k / 4];
            pc++;
            break;
        case BPF_ALU:
            if (BPF_OP(ins.code) == BPF_AND) A &= ins.k;
            else if (BPF_OP(ins.code) == BPF_ADD) A += ins.k;
            else return 0;
            pc++;
            break;
        case BPF_JMP:
            if (BPF_OP(ins.code) == BPF_JEQ)
                pc += (A == ins.k) ? 1 + ins.jt : 1 + ins.jf;
            else return 0;
            break;
        case BPF_RET:
            return ins.k;
        default:
            return 0;
        }
    }
    return 0;
}

int main(void) {
    unsigned len = 0;
    struct sock_filter *f = gate_filter(&len);
    struct { uint32_t arch, nr; } cases[] = {
        {0xc000003e, 250}, {0xc000003e, 250 | 0x40000000u},
        {0xc000003e, 135}, {0xc000003e, 135 | 0x40000000u},
        {0xc000003e, 39},  {0xc000003e, 39 | 0x40000000u},
        {0xc000003e, 165 | 0x40000000u},
        {0x40000003, 250},
    };
    for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); i++)
        printf("arch=0x%08x nr=0x%08x action=0x%08x\n",
               cases[i].arch, cases[i].nr,
               eval(f, len, cases[i].arch, cases[i].nr));
    return 0;
}
"""

    @classmethod
    def setUpClass(cls):
        cls.gate_text = GATE_SOURCE.read_text()
        if not shutil.which("gcc"):
            raise unittest.SkipTest("gcc is required to build the gate")

    def _build_filter_evaluator(self, tmp):
        """Compile the shipped install_seccomp() as a filter builder.

        Mechanical transform of the extracted function: the local
        filter array becomes a caller buffer, the prctl install becomes
        a length out-param. Everything else — arch check, x32 check,
        denylist loop, final ALLOW — is the shipped text verbatim.
        """
        text = self.gate_text
        start = text.index("static void install_seccomp(void) {")
        end = text.index("\n}\n", start) + 3
        fn = text[start:end]
        install_block = (
            "    struct sock_fprog prog = { .len = (unsigned short)n,"
            " .filter = f };\n"
            "    if (prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &prog)"
            " != 0)\n"
            '        die("prctl(PR_SET_SECCOMP)");'
        )
        self.assertIn(install_block, fn)
        fn = fn.replace(install_block, "    *out_n = n;")
        fn = re.sub(
            r"    struct sock_filter f\[[^\]]*\];\n",
            "    struct sock_filter *f = f_out;\n",
            fn,
        )
        fn = fn.replace(
            "static void install_seccomp(void) {",
            "static void build_filter(struct sock_filter *f_out,"
            " size_t *out_n) {",
        )
        head = text[:start]
        builder = (
            head
            + "\n"
            + fn
            + "\nstruct sock_filter *gate_filter(unsigned *len_out) {\n"
            + "    static struct sock_filter f[3 + 1 + 2 + 2 * 64 + 3"
            + " + 1];\n"
            + "    size_t n = 0;\n"
            + "    build_filter(f, &n);\n"
            + "    *len_out = (unsigned)n;\n"
            + "    return f;\n"
            + "}\n"
        )
        (tmp / "gate_filter.c").write_text(builder)
        (tmp / "evaluator.c").write_text(self.EVALUATOR_SOURCE)
        out = tmp / "evaluator"
        result = subprocess.run(
            [
                "gcc",
                "-O2",
                "-o",
                str(out),
                str(tmp / "evaluator.c"),
                str(tmp / "gate_filter.c"),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(
            result.returncode, 0, result.stdout + result.stderr
        )
        return out

    def _filter_actions(self, tmp):
        evaluator = self._build_filter_evaluator(tmp)
        result = subprocess.run(
            [str(evaluator)], capture_output=True, text=True, timeout=60
        )
        self.assertEqual(
            result.returncode, 0, result.stdout + result.stderr
        )
        actions = {}
        for line in result.stdout.splitlines():
            fields = dict(
                part.split("=", 1)
                for part in line.split()
                if "=" in part
            )
            actions[(fields["arch"], fields["nr"])] = fields["action"]
        return actions

    def test_filter_denies_x32_tagged_denylist_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            actions = self._filter_actions(Path(tmp))
        x64 = f"0x{self.AUDIT_ARCH_X86_64:08x}"
        errno_eperm = f"0x{self.SECCOMP_RET_ERRNO_EPERM:08x}"
        for native in (self.KEYCTL, self.PERSONALITY):
            self.assertEqual(
                actions[(x64, f"0x{native:08x}")],
                errno_eperm,
                f"native {native} must stay denied",
            )
            self.assertEqual(
                actions[(x64, f"0x{native | self.X32_BIT:08x}")],
                errno_eperm,
                f"x32-tagged {native} must be denied",
            )

    def test_filter_keeps_native_allow_and_rejects_other_encodings(self):
        with tempfile.TemporaryDirectory() as tmp:
            actions = self._filter_actions(Path(tmp))
        x64 = f"0x{self.AUDIT_ARCH_X86_64:08x}"
        i386 = f"0x{self.AUDIT_ARCH_I386:08x}"
        allow = f"0x{self.SECCOMP_RET_ALLOW:08x}"
        errno_eperm = f"0x{self.SECCOMP_RET_ERRNO_EPERM:08x}"
        self.assertEqual(
            actions[(x64, f"0x{self.GETPID:08x}")],
            allow,
            "an untagged allowed syscall must stay allowed",
        )
        self.assertEqual(
            actions[(x64, f"0x{self.GETPID | self.X32_BIT:08x}")],
            errno_eperm,
            "every x32-tagged number is rejected, allowed or not",
        )
        self.assertEqual(
            actions[(x64, f"0x{165 | self.X32_BIT:08x}")],
            errno_eperm,
            "x32-tagged mount (denied nr 165) must be denied",
        )
        self.assertEqual(
            actions[(i386, f"0x{self.KEYCTL:08x}")],
            errno_eperm,
            "a non-x86-64 arch must stay denied",
        )

    def test_gate_source_pin_matches_installer(self):
        digest = hashlib.sha256(GATE_SOURCE.read_bytes()).hexdigest()
        install_text = ISOLATION_INSTALL.read_text()
        self.assertIn(
            f'SHA_gate_source="{digest}"',
            install_text,
            "install.sh must pin the shipped gate source",
        )

    def test_installer_skip_build_requires_source_stamp(self):
        # Codex P1 on PR #276: the binary-origin pin survives a source
        # change, so keying the installer's skip-build branch on it
        # alone would leave an existing installation running a binary
        # built from the previous (here: x32-vulnerable) source. The
        # skip must also require a build stamp recording the CURRENT
        # source pin, and the build branch must write that stamp.
        install_text = ISOLATION_INSTALL.read_text()
        self.assertIn(
            '"$(cat "$GATE_STAMP")" = "$SHA_gate_source"',
            install_text,
            "skip-build must require the stamp to match the current "
            "source pin",
        )
        self.assertIn(
            "printf '%s\\n' \"$SHA_gate_source\" > \"$GATE_STAMP\"",
            install_text,
            "the build branch must write the source stamp",
        )

    @unittest.skipUnless(
        platform.machine() == "x86_64", "the gate is an x86-64 binary"
    )
    def test_live_gate_denies_x32_tagged_calls(self):
        # The gate drops the payload to an unprivileged uid, which
        # cannot traverse a mode-0700 TemporaryDirectory; use a
        # world-traversable scratch dir so the payload is reachable.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            os.chmod(tmp_path, 0o755)
            gate = tmp_path / "sandbox-gate"
            build = subprocess.run(
                [
                    "gcc",
                    "-O2",
                    "-static",
                    "-o",
                    str(gate),
                    str(GATE_SOURCE),
                ],
                capture_output=True,
                text=True,
                timeout=300,
            )
            self.assertEqual(
                build.returncode, 0, build.stdout + build.stderr
            )
            probe_src = tmp_path / "probe.c"
            probe_src.write_text(self.PROBE_SOURCE)
            probe = tmp_path / "probe"
            build = subprocess.run(
                ["gcc", "-O2", "-static", "-o", str(probe), str(probe_src)],
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertEqual(
                build.returncode, 0, build.stdout + build.stderr
            )
            probe.chmod(0o755)
            gate.chmod(0o755)
            # The gate drops to uid/gid 65534 before exec, so the temp
            # dir must be traversable by that uid (TemporaryDirectory is
            # 0700; the payload dir and files are made 755). A landlock
            # rule on the payload file itself is rejected (the ro class
            # carries READ_DIR, invalid on a regular file), so the rule
            # covers the directory only.
            Path(tmp).chmod(0o755)
            result = subprocess.run(
                [
                    str(gate),
                    "--uid=65534",
                    "--gid=65534",
                    f"--rule={tmp}:ro",
                    "--",
                    str(probe),
                ],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode != 0 or "keyctl native" not in (
                result.stdout
            ):
                self.skipTest(
                    "host cannot run the gate (landlock/root needed): "
                    + result.stdout
                    + result.stderr
                )
            lines = {
                line.rsplit(" nr=", 1)[0]: line
                for line in result.stdout.splitlines()
                if " nr=" in line
            }

            def errno_of(label):
                line = lines[label]
                return int(line.rsplit("errno=", 1)[1])

            self.assertEqual(errno_of("keyctl native"), 1)
            self.assertEqual(errno_of("keyctl x32"), 1)
            self.assertEqual(errno_of("personality native"), 1)
            self.assertEqual(errno_of("personality x32"), 1)
            self.assertIn("ret=-1", lines["keyctl x32"])
            native_pid = lines["getpid native"]
            self.assertNotIn("errno=1", native_pid)
            self.assertEqual(errno_of("getpid x32"), 1)


if __name__ == "__main__":
    unittest.main()
