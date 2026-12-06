"""Portability seams: real-`gh` discovery and the self-exec guard.

These pin the behaviour that replaced the hardcoded `/usr/bin/gh`, so
a future refactor cannot silently reintroduce either the Linux-only
path or an unbounded self-exec loop.
"""

import contextlib
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _stub_helper import IS_WINDOWS, shim_command

GHG_DIR = Path(__file__).resolve().parents[1]
GHG_PY = GHG_DIR / "ghg.py"
SHIM = shim_command()


def load_ghg_module():
    spec = importlib.util.spec_from_file_location("ghg_portability", GHG_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ghg = load_ghg_module()


def write_exec(path, body="#!/bin/sh\nexit 0\n"):
    path.write_text(body)
    path.chmod(0o755)
    return path


class SelfBinaryGuard(unittest.TestCase):
    def test_shim_path_is_self(self):
        self.assertTrue(ghg._is_self_binary(str(SHIM)))

    def test_ghg_py_is_self(self):
        self.assertTrue(ghg._is_self_binary(str(GHG_PY)))

    @unittest.skipIf(IS_WINDOWS, "POSIX symlink semantics")
    def test_symlink_to_shim_is_self(self):
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / "ghg"
            os.symlink(SHIM, link)
            self.assertTrue(ghg._is_self_binary(str(link)))

    def test_unrelated_gh_is_not_self(self):
        with tempfile.TemporaryDirectory() as tmp:
            gh = write_exec(Path(tmp) / "gh")
            self.assertFalse(ghg._is_self_binary(str(gh)))


class RealGhDiscovery(unittest.TestCase):
    def test_explicit_override_wins(self):
        with mock.patch.dict(os.environ, {"GHG_REAL_GH": "/custom/gh"}):
            self.assertEqual(ghg.real_gh(), "/custom/gh")

    def test_bare_override_name_is_resolved_on_path(self):
        # GHG_REAL_GH may name a wrapper, not just `gh`; the lookup must
        # use the supplied name rather than hardcoding "gh".
        with tempfile.TemporaryDirectory() as tmp:
            wrapper = write_exec(Path(tmp) / "gh-wrapper")
            env = {"GHG_REAL_GH": "gh-wrapper", "PATH": tmp}
            with mock.patch.dict(os.environ, env):
                resolved = ghg.real_gh()
            self.assertEqual(os.path.realpath(resolved),
                             os.path.realpath(str(wrapper)))

    @unittest.skipIf(IS_WINDOWS, "POSIX stub names; Windows uses gh.exe")
    def test_empty_override_falls_through_to_discovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            gh = write_exec(Path(tmp) / "gh")
            env = {"GHG_REAL_GH": "", "PATH": tmp}
            with mock.patch.dict(os.environ, env):
                self.assertEqual(ghg.real_gh(), str(gh))

    @unittest.skipIf(IS_WINDOWS, "POSIX stub names; Windows uses gh.exe")
    def test_discovers_gh_outside_usr_bin(self):
        with tempfile.TemporaryDirectory() as tmp:
            gh = write_exec(Path(tmp) / "gh")
            env = {"GHG_REAL_GH": "", "PATH": tmp}
            with mock.patch.dict(os.environ, env):
                self.assertEqual(ghg.real_gh(), str(gh))

    def test_relative_path_entry_resolves_to_absolute(self):
        # A relative PATH entry must not leave the exec to resolve
        # against whatever working directory the child inherits.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bindir = root / "bin"
            bindir.mkdir()
            name = "gh.exe" if IS_WINDOWS else "gh"
            gh = write_exec(bindir / name)
            cwd = os.getcwd()
            os.chdir(root)
            try:
                env = {"GHG_REAL_GH": "", "PATH": "bin"}
                with mock.patch.dict(os.environ, env):
                    resolved = ghg.real_gh()
            finally:
                os.chdir(cwd)
            self.assertTrue(os.path.isabs(resolved), resolved)
            self.assertEqual(os.path.realpath(resolved),
                             os.path.realpath(str(gh)))

    @unittest.skipIf(IS_WINDOWS, "POSIX symlink semantics")
    def test_skips_self_symlink_on_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "first"
            second = Path(tmp) / "second"
            first.mkdir()
            second.mkdir()
            os.symlink(SHIM, first / "gh")
            real = write_exec(second / "gh")
            env = {"GHG_REAL_GH": "",
                   "PATH": os.pathsep.join([str(first), str(second)])}
            with mock.patch.dict(os.environ, env):
                self.assertEqual(ghg.real_gh(), str(real))


class RecursionDepth(unittest.TestCase):
    def test_missing_and_garbage_default_to_zero(self):
        self.assertEqual(ghg._recursion_depth({}), 0)
        self.assertEqual(ghg._recursion_depth({"_GHG_EXEC_DEPTH": "nope"}), 0)

    def test_explicit_depth_is_read(self):
        self.assertEqual(ghg._recursion_depth({"_GHG_EXEC_DEPTH": "2"}), 2)

    def test_negative_depth_is_clamped(self):
        self.assertEqual(ghg._recursion_depth({"_GHG_EXEC_DEPTH": "-3"}), 0)

    def test_exec_refuses_at_cap_without_spawning(self):
        # sys.executable exists, so a 127 can only come from the guard;
        # without it this invocation would return a normal exit code.
        env = {"GHG_REAL_GH": sys.executable, "_GHG_EXEC_DEPTH": "4"}
        err = io.StringIO()
        with mock.patch.dict(os.environ, env), \
                contextlib.redirect_stderr(err):
            code, out = ghg._exec_real_gh(["api", "x"], capture=True,
                                          timeout=5)
        self.assertEqual(code, 127)
        self.assertEqual(out, "")
        self.assertIn("refusing self-exec loop", err.getvalue())

    def test_exec_refuses_bare_target_name(self):
        # Windows (and "." on POSIX) searches the working directory for
        # a bare name; a planted gh would run as the caller.
        env = {"GHG_REAL_GH": "definitely-not-on-path", "_GHG_EXEC_DEPTH": "0"}
        err = io.StringIO()
        with mock.patch.dict(os.environ, env), \
                contextlib.redirect_stderr(err):
            code, out = ghg._exec_real_gh(["api", "x"], capture=True,
                                          timeout=5)
        self.assertEqual(code, 127)
        self.assertEqual(out, "")
        self.assertIn("refusing bare executable name", err.getvalue())

    def test_exec_refuses_self_target(self):
        env = {"GHG_REAL_GH": str(SHIM), "_GHG_EXEC_DEPTH": "0"}
        err = io.StringIO()
        with mock.patch.dict(os.environ, env), \
                contextlib.redirect_stderr(err):
            code, out = ghg._exec_real_gh(["api", "x"], capture=True,
                                          timeout=5)
        self.assertEqual(code, 127)
        self.assertEqual(out, "")
        self.assertIn("refusing self-exec loop", err.getvalue())


class PythonProbe(unittest.TestCase):
    """A Python 2 candidate must be skipped, not mistaken for broken source."""

    @unittest.skipIf(IS_WINDOWS, "POSIX shim candidate probing")
    def test_python2_candidate_is_skipped_not_broken(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            py2 = write_exec(root / "py2", "#!/bin/sh\nexit 3\n")
            bindir = root / "bin"
            bindir.mkdir()
            os.symlink(sys.executable, bindir / "python3")
            state = root / "state"
            env = dict(os.environ)
            env.update({
                "GHG_PYTHON": str(py2),
                "GHG_STATE_DIR": str(state),
                # our python3 first; the rest of PATH keeps dirname/date
                "PATH": str(bindir) + os.pathsep + os.environ.get("PATH", ""),
                "GHG_REAL_GH": shutil.which("true") or sys.executable,
            })
            proc = subprocess.run([str(SHIM), "--help"], env=env,
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            # The gate ran: no fallback trace, and the ledger exists.
            self.assertFalse((state / "fallback.log").exists())


class PlatformFallbacks(unittest.TestCase):
    @unittest.skipIf(IS_WINDOWS, "os.name branches before sys.platform")
    def test_darwin_candidates_include_homebrew(self):
        with mock.patch.object(ghg.sys, "platform", "darwin"):
            candidates = ghg._gh_fallback_candidates()
        self.assertIn("/opt/homebrew/bin/gh", candidates)
        self.assertIn("/usr/local/bin/gh", candidates)

    def test_posix_candidates_include_linuxbrew(self):
        with mock.patch.object(ghg.sys, "platform", "linux"), \
                mock.patch.object(ghg.os, "name", "posix"):
            candidates = ghg._gh_fallback_candidates()
        self.assertIn("/home/linuxbrew/.linuxbrew/bin/gh", candidates)


if __name__ == "__main__":
    unittest.main()
