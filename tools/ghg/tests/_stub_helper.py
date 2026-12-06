"""Cross-platform helpers for the ghg test suite.

The suite was written on Linux: stub `gh` binaries were extensionless
`#!` scripts and the shim was always `bin/ghg`. Windows cannot execute
a shebang script through CreateProcess, and `bin/ghg` is a POSIX shell
script, so both need a per-OS form. Keep that translation here rather
than repeating it in every test module.
"""

import gc
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

GHG_DIR = Path(__file__).resolve().parents[1]
SHIM_DIR = GHG_DIR / "bin"

IS_WINDOWS = os.name == "nt"


def shim_command():
    """The shim entry point to exec on this OS (`ghg` or `ghg.cmd`)."""
    return SHIM_DIR / ("ghg.cmd" if IS_WINDOWS else "ghg")


def write_stub(directory, source, name="stub-gh"):
    """Write an executable stub `gh` and return the path to exec.

    POSIX: the script itself, mode 0755, run through its shebang.
    Windows: `<name>.py` plus a `<name>.cmd` launcher, because a `.py`
    file is not a program image and CreateProcess will not run the
    shebang line.
    """
    directory = Path(directory)
    if not IS_WINDOWS:
        stub = directory / name
        stub.write_text(source)
        stub.chmod(0o755)
        return stub
    script = directory / (name + ".py")
    script.write_text(source)
    launcher = directory / (name + ".cmd")
    # write_bytes: text mode would translate the \n again on Windows
    launcher.write_bytes(
        ("@echo off\r\n"
         '"%s" "%%~dp0%s" %%*\r\n'
         % (sys.executable, script.name)).encode("utf-8"))
    return launcher


def make_broken_tree(root, source="def broken(:\n"):
    """Copy the shim into `<root>/bin` beside a deliberately broken
    `ghg.py`, returning the shim path that exercises the fallback."""
    root = Path(root)
    (root / "bin").mkdir(parents=True, exist_ok=True)
    if IS_WINDOWS:
        shim = root / "bin" / "ghg.cmd"
        shutil.copy(SHIM_DIR / "ghg.cmd", shim)
    else:
        shim = root / "bin" / "ghg"
        shutil.copy(SHIM_DIR / "ghg", shim)
        shim.chmod(0o755)
    (root / "ghg.py").write_text(source)
    return shim


def posix_only(reason="POSIX-only behaviour"):
    """Decorator marker kept explicit so skips are greppable."""
    import unittest

    return unittest.skipIf(IS_WINDOWS, reason)


class TempDir(tempfile.TemporaryDirectory):
    """Temp dir that can be removed while a SQLite handle is still open.

    POSIX unlinks an open database; Windows refuses with WinError 32.
    Drop references (gc), then retry briefly before giving up.
    """

    def cleanup(self):
        for _ in range(5):
            gc.collect()
            try:
                return super().cleanup()
            except OSError:
                time.sleep(0.1)
        # A handle still outlives the test: leave the tree rather than
        # fail a behavioural test on a cleanup race. The runner's temp
        # directory is ephemeral.
        shutil.rmtree(self.name, ignore_errors=True)
