"""Platform evals for the ghg gateway.

Runs the ghg unittest suite as a set of named eval cases, writes a
JSON report, and fails when the number of *executed* cases drops below
a floor. The floor exists because unittest discovery treats a deleted
or unloadable test file as fewer tests rather than a failure, and a
skip counts as a pass -- so a platform job can go green while silently
verifying less.

Usage (any OS, any shell):

    python tools/ghg/tests/platform_evals.py --floor 132 \
        --label linux --report ghg-evals-linux.json

Exit status is 0 only when every case passed or skipped and
`executed = ran - skipped` met the floor.
"""

import argparse
import json
import platform
import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


class EvalResult(unittest.TextTestResult):
    """Records one line per case in eval form: id -> status."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cases = []
        self._start = {}

    def startTest(self, test):
        self._start[test.id()] = time.monotonic()
        super().startTest(test)

    def addSuccess(self, test):
        super().addSuccess(test)
        self._record(test, "pass")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._record(test, "fail")

    def addError(self, test, err):
        super().addError(test, err)
        self._record(test, "error")

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._record(test, "skip", reason)

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._record(test, "xfail")

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._record(test, "xpass")

    def _record(self, test, status, reason=None):
        started = self._start.pop(test.id(), None)
        case = {"id": test.id(), "status": status}
        if started is not None:
            case["ms"] = round((time.monotonic() - started) * 1000.0, 1)
        if reason:
            case["reason"] = reason
        self.cases.append(case)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--floor", type=int, required=True,
                        help="minimum executed (ran - skipped) cases")
    parser.add_argument("--label", default=sys.platform,
                        help="platform label for the report")
    parser.add_argument("--report", default="",
                        help="write the JSON report to this path")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(HERE))
    suite = unittest.defaultTestLoader.discover(
        start_dir=str(HERE), top_level_dir=str(HERE), pattern="test_*.py")
    result = unittest.TextTestRunner(
        stream=sys.stderr, verbosity=2, resultclass=EvalResult).run(suite)

    statuses = [c["status"] for c in result.cases]
    skipped = statuses.count("skip")
    passed = statuses.count("pass") + statuses.count("xfail")
    failed = len(result.failures) + len(result.errors)
    executed = result.testsRun - skipped
    ok = result.wasSuccessful() and executed >= args.floor

    report = {
        "label": args.label,
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "executable": sys.executable,
        },
        "totals": {
            "cases": result.testsRun,
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
            "executed": executed,
            "floor": args.floor,
        },
        "ok": ok,
        "failures": [t.id() for t, _ in result.failures + result.errors],
        "cases": sorted(result.cases, key=lambda c: c["id"]),
    }

    if args.report:
        Path(args.report).write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")

    print(json.dumps({"label": args.label, "ok": ok,
                      "totals": report["totals"]}, sort_keys=True))
    if result.failures or result.errors:
        for test, trace in result.failures + result.errors:
            print("FAILED %s\n%s" % (test.id(), trace), file=sys.stderr)
    if executed < args.floor:
        print("ERROR: executed %d cases, floor is %d "
              "(ran %d, skipped %d) -- a case was removed, failed to "
              "load, or was skipped on this platform"
              % (executed, args.floor, result.testsRun, skipped),
              file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
