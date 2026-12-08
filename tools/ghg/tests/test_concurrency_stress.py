"""Multi-process concurrency stress test for ghg's reserve path.

Stdlib `unittest` only. This test guards the 2026-12-08 production
failure shape: synchronized multi-process bursts (the two 15-minute
panel triggers firing `pr list` polls in the same second) exhaust
`reserve_all`'s busy patience, `reserve_all` raises `GateBroken`,
and `_gated` fails open — the call executes ungated. Twelve worker
*processes* (not threads) start on a shared go-file barrier and
hammer `reserve_all`/`finalize` on one shared on-disk ledger; the
test asserts that no attempt is denied, breaks the gate, or errors.

On the pre-fix tree this test FAILS with a nonzero GateBroken count
(12 workers x 25 iterations, a fresh Ledger per iteration, on the
workspace filesystem gave 40 GateBroken / 300 attempts when tuned).

The RED reproduction is TMPDIR/filesystem-dependent. With TMPDIR on
tmpfs this test can PASS on the unmodified pre-fix tree — a false
green — while with TMPDIR on a real filesystem it FAILS as above.
Gross patience regressions still go red on any filesystem, but the
specific 2026-12-08 shape binds only on a real filesystem. CI must
run this test with TMPDIR on a real filesystem for the guard to bind
on that shape.
"""

import importlib.util
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path

_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))

from _stub_helper import TempDir  # noqa: E402

GHG_DIR = Path(__file__).resolve().parents[1]
GHG_PY = GHG_DIR / "ghg.py"

WORKERS = 12
ITERATIONS = 25


def load_ghg_module():
    spec = importlib.util.spec_from_file_location("ghg", GHG_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ghg = load_ghg_module()

WORKER_CODE = r"""
import json
import sys
import time
from pathlib import Path

ghg_dir, db_path, go_file, result_file, idx_text, iters_text = sys.argv[1:7]
sys.path.insert(0, ghg_dir)
import ghg

idx = int(idx_text)
iterations = int(iters_text)
counts = {"gatebroken": 0, "denied": 0, "ok": 0, "other": 0}

# Go-file barrier: poll for existence so every worker's burst lands
# in the same instant, like the synchronized panel-trigger polls.
deadline = time.time() + 120
while not Path(go_file).exists():
    if time.time() > deadline:
        counts["other"] += iterations
        Path(result_file).write_text(json.dumps(counts))
        sys.exit(0)
    time.sleep(0.002)

if idx < 2:
    # The `pr list` shape from the 2026-12-08 failure.
    charges = [("graphql", 2)]
    argv_text = "pr list"
else:
    charges = [("core", 1)]
    argv_text = "api repos/octo/demo"

for _ in range(iterations):
    ledger = None
    try:
        ledger = ghg.Ledger(db_path)
        ids = ledger.reserve_all(
            charges, "stress-%d" % idx, argv_text)
        if ids is None:
            counts["denied"] += 1
        else:
            ledger.finalize(ids, "ok")
            counts["ok"] += 1
    except ghg.GateBroken:
        counts["gatebroken"] += 1
    except Exception:
        counts["other"] += 1
    finally:
        if ledger is not None:
            try:
                ledger.close()
            except Exception:
                pass

Path(result_file).write_text(json.dumps(counts))
"""


class TestReserveConcurrencyStress(unittest.TestCase):
    def test_synchronized_multi_process_reserve_burst(self):
        with TempDir(prefix="ghg-stress-") as tmp_name:
            root = Path(tmp_name)
            db_file = root / "ghg.db"
            go_file = root / "go"
            # Pre-create the ledger schema once, so the workers race
            # on the reserve path itself, not on schema creation.
            ledger = ghg.Ledger(db_file)
            ledger.close()

            procs = []
            result_files = []
            err_files = []
            err_handles = []
            for idx in range(WORKERS):
                result_file = root / ("result-%d.json" % idx)
                result_files.append(result_file)
                err_files.append(root / ("worker-%d.err" % idx))
                err_file = open(err_files[-1], "wb")
                err_handles.append(err_file)
                self.addCleanup(err_file.close)
                proc = subprocess.Popen(
                    [sys.executable, "-c", WORKER_CODE,
                     str(GHG_DIR), str(db_file), str(go_file),
                     str(result_file), str(idx), str(ITERATIONS)],
                    stdout=subprocess.DEVNULL, stderr=err_file)
                procs.append(proc)

            # Release every worker at once.
            go_file.write_text("go\n")

            deadline = time.time() + 300
            for proc in procs:
                try:
                    proc.wait(timeout=max(1, deadline - time.time()))
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=10)
            returncodes = [proc.returncode for proc in procs]
            for err_handle in err_handles:
                err_handle.close()

            totals = {"gatebroken": 0, "denied": 0, "ok": 0, "other": 0}
            missing = []
            for idx, result_file in enumerate(result_files):
                try:
                    counts = json.loads(result_file.read_text())
                except (OSError, ValueError):
                    missing.append(idx)
                    totals["other"] += ITERATIONS
                    continue
                for key in totals:
                    totals[key] += int(counts.get(key, 0))

            failed = [idx for idx in range(WORKERS)
                      if idx in missing or returncodes[idx] != 0]
            counts_would_fail = (
                totals["other"] != 0 or totals["denied"] != 0
                or totals["gatebroken"] != 0
                or totals["ok"] != WORKERS * ITERATIONS)
            stderr_excerpts = []
            if failed or counts_would_fail:
                for idx, err_file in enumerate(err_files):
                    try:
                        err_text = err_file.read_text(
                            errors="replace")
                    except OSError:
                        continue
                    if err_text.strip():
                        stderr_excerpts.append(
                            "worker-%d stderr (last 500 chars): %s"
                            % (idx, err_text[-500:]))

            summary = (
                "counts: gatebroken=%d denied=%d ok=%d other=%d "
                "(workers=%d iterations=%d attempts=%d missing=%r "
                "failed=%r returncodes=%r)"
                % (totals["gatebroken"], totals["denied"],
                   totals["ok"], totals["other"], WORKERS, ITERATIONS,
                   WORKERS * ITERATIONS, missing, failed, returncodes))
            if stderr_excerpts:
                summary += "\n" + "\n".join(stderr_excerpts)
            self.assertEqual(totals["other"], 0, summary)
            self.assertEqual(totals["denied"], 0, summary)
            self.assertEqual(totals["gatebroken"], 0, summary)
            self.assertEqual(totals["ok"], WORKERS * ITERATIONS, summary)
            self.assertEqual(returncodes, [0] * WORKERS, summary)


if __name__ == "__main__":
    unittest.main()
