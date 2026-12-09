#!/usr/bin/env python3
"""ghg — GitHub gateway.

Task 1: `ghg watch`, the coalescing run watcher. One poller per run,
epoch-fenced through the `watches` table in a shared SQLite ledger;
every other concurrent caller waits and reports the same conclusion.

Task 2: the slim ledger and budget core — the `calls` table, rolling-
window `spend`/`in_flight`, atomic `reserve_all`/`finalize`, the
`rate_limit` `snapshot()` with first-use core seeding, and `classify`.

Task 3: `ghg run`, the budget-gated pass-through — and the real
gate behind `gated_gh`, replacing Task 1's direct pass-through
behind the same signature.

Task 4: `ghg check` (flow pre-flight), `ghg status` (reconciliation
and drift, with the drift history in $GHG_STATE_DIR/drift.jsonl),
and `ghg prune` (30-day ledger pruning). The drift-check cron that
consumes them is specified in DRIFT-CHECK.md — spec only; installing
it is a separate operator step.

The interfaces those tasks consume are fixed here: `open_db()`,
`gated_gh(argv, actor)`, and the `watches` schema.

Python 3 standard library only. Runtime state lives in $GHG_STATE_DIR
(default ~/workspace/ghg-state), never in the source tree (ruling R5).
"""

import argparse
import json
import os
import random
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path

try:
    import telemetry as _telemetry
except Exception:  # optional dependency of the module layout; absence is a no-op
    _telemetry = None

try:
    import fcntl
except ImportError:  # platform without flock: the reserve lock is a no-op
    fcntl = None

DEFAULT_INTERVAL_FLOOR = 45
DEFAULT_TIMEOUT = 1800

WATCHES_SCHEMA = """
CREATE TABLE IF NOT EXISTS watches(
    run_key TEXT PRIMARY KEY,
    epoch INTEGER NOT NULL,
    poller TEXT NOT NULL,
    heartbeat INTEGER NOT NULL,
    status TEXT,
    conclusion TEXT,
    updated INTEGER NOT NULL,
    interval INTEGER NOT NULL DEFAULT 45
)
"""


# ---------------------------------------------------------------- seams

def state_dir():
    env = os.environ.get("GHG_STATE_DIR")
    if env:
        return Path(env)
    return Path.home() / "workspace" / "ghg-state"


def db_path():
    return state_dir() / "ghg.db"


def _ensure_state_dir(path):
    """Create `path` owner-only (0700) when this process creates it.

    An existing directory is never chmodded: a configured state dir or a
    database parent can be shared (`/`, `/tmp`, a checkout), and removing
    group/other access there breaks unrelated services. Files ghg writes
    are created 0600 instead (see `_fallback_log` and `open_db`), so
    state stays private without touching a directory's mode. The working
    directory is exempt for the same reason.
    """
    path = Path(path)
    try:
        resolved = path.resolve()
        cwd = Path.cwd().resolve()
    except OSError:
        resolved = cwd = None
    if str(path) in ("", ".") or (resolved is not None
                                  and resolved == cwd):
        return
    if path.is_dir():
        return
    try:
        path.mkdir(parents=True, mode=0o700)
    except FileExistsError:
        return  # another process created it first; leave its mode alone
    except OSError as exc:
        print("ghg: WARNING cannot create state dir %s: %s" % (path, exc),
              file=sys.stderr)
        return
    try:
        os.chmod(path, 0o700)
    except OSError as exc:
        print("ghg: WARNING cannot restrict %s to 0700: %s" % (path, exc),
              file=sys.stderr)


def _self_binary_paths():
    """Normalized paths that identify this ghg install (self-exec guard)."""
    paths = set()
    here = Path(__file__).resolve()
    for cand in (here, here.parent / "bin" / "ghg", here.parent / "bin" / "ghg.cmd"):
        try:
            paths.add(os.path.normcase(os.path.realpath(str(cand))))
        except OSError:
            paths.add(os.path.normcase(os.path.normpath(str(cand))))
    argv0 = sys.argv[0] if sys.argv else ""
    if argv0:
        try:
            paths.add(os.path.normcase(os.path.realpath(argv0)))
        except OSError:
            pass
    return paths


def _is_self_binary(candidate):
    """True when candidate resolves to this ghg install."""
    if not candidate:
        return False
    try:
        resolved = os.path.normcase(os.path.realpath(str(candidate)))
    except OSError:
        return False
    return resolved in _self_binary_paths()


def _gh_fallback_candidates():
    """Platform fallback candidates for the real gh binary."""
    if os.name == "nt":
        candidates = []
        for env_name, suffix in (
            ("ProgramFiles", r"GitHub CLI\gh.exe"),
            ("ProgramFiles(x86)", r"GitHub CLI\gh.exe"),
            ("LOCALAPPDATA", r"Programs\GitHub CLI\gh.exe"),
        ):
            base = os.environ.get(env_name)
            if base:
                candidates.append(os.path.join(base, suffix))
        userprofile = os.environ.get("USERPROFILE")
        if userprofile:
            candidates.append(os.path.join(userprofile, "scoop", "shims", "gh.exe"))
        choco = os.environ.get("ChocolateyInstall")
        if choco:
            candidates.append(os.path.join(choco, "bin", "gh.exe"))
        return candidates
    if sys.platform == "darwin":
        return ["/opt/homebrew/bin/gh", "/usr/local/bin/gh", "/usr/bin/gh"]
    return ["/usr/bin/gh", "/usr/local/bin/gh", "/home/linuxbrew/.linuxbrew/bin/gh"]


def _recursion_depth(env=None):
    source = os.environ if env is None else env
    try:
        return max(0, int(source.get("_GHG_EXEC_DEPTH", "0") or "0"))
    except (TypeError, ValueError):
        return 0


def _path_candidates(name="gh"):
    """Yield absolute, executable, non-self candidates for `name` on PATH.

    The walk is explicit rather than `shutil.which(name, path=entry)`:
    on Windows that call can still prepend the working directory, which
    would let a checkout-local `gh.exe` win. `name` may itself be an
    operator-supplied override (e.g. `GHG_REAL_GH=gh-wrapper`), so the
    searched names derive from it, not from the literal string "gh".
    Every yielded path is absolute, so a relative PATH entry cannot
    leave the child resolving against a different working directory.
    """
    path_env = os.environ.get("PATH", "")
    if os.name == "nt":
        names = [name + ".exe"]
        for ext in os.environ.get("PATHEXT", "").split(os.pathsep):
            ext = ext.strip()
            if ext and ext.lower() != ".exe":
                names.append(name + ext)
        names.append(name)
    else:
        names = [name]
    for entry in path_env.split(os.pathsep):
        if not entry:
            # Skip empty PATH entries (cwd) to avoid accidental cwd execution.
            continue
        for name in names:
            cand = os.path.join(entry, name)
            if not (os.path.isfile(cand) and os.access(cand, os.X_OK)):
                continue
            if _is_self_binary(cand):
                continue
            yield os.path.abspath(cand)


def real_gh():
    """The one seam through which every real `gh` call resolves.

    Precedence: explicit $GHG_REAL_GH (even if unusual) > first non-self
    `gh` on PATH > platform fallbacks > platform default name.
    """
    override = os.environ.get("GHG_REAL_GH")
    if override:
        if os.path.dirname(override) == "":
            # A bare name resolves against the cwd, not PATH; resolve it
            # through the same strict walk, or leave it for the exec
            # guard to refuse.
            for cand in _path_candidates(override):
                return cand
        return override
    for cand in _path_candidates():
        return cand
    for cand in _gh_fallback_candidates():
        if os.path.isfile(cand) and os.access(cand, os.X_OK) and not _is_self_binary(cand):
            return cand
    return "gh.exe" if os.name == "nt" else "gh"


def interval_floor():
    env = os.environ.get("GHG_MIN_INTERVAL")
    if env:
        return float(env)
    return float(DEFAULT_INTERVAL_FLOOR)


def resolve_actor(explicit=None):
    """Actor precedence: --actor > $GHG_ACTOR > git top-level > unknown."""
    if explicit:
        return explicit
    env = os.environ.get("GHG_ACTOR")
    if env:
        return env
    try:
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
        if top.returncode == 0 and top.stdout.strip():
            return os.path.basename(top.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        pass
    return "unknown"


# ------------------------------------------------------- gated execution

def _exec_real_gh(argv, capture, timeout):
    """Exec the real `gh`; return (exit code, stdout-or-None).

    A subprocess timeout is exit 124 (an inconclusive call), a missing
    binary 127 — both finalize as `error`, never as success.
    """
    target = real_gh()
    depth = _recursion_depth()
    if _is_self_binary(target) or depth >= 4:
        print("ghg: refusing self-exec loop (%s)" % target, file=sys.stderr)
        return 127, "" if capture else None
    if os.path.dirname(str(target)) == "":
        # A bare name lets the loader search the working directory on
        # Windows (and "." on POSIX), so a planted gh would run as the
        # caller. Fail closed instead.
        print("ghg: refusing bare executable name %r; set GHG_REAL_GH"
              " to an absolute path" % target, file=sys.stderr)
        return 127, "" if capture else None
    env = os.environ.copy()
    env["_GHG_EXEC_DEPTH"] = str(depth + 1)
    try:
        if capture:
            proc = subprocess.run(
                [target] + list(argv),
                capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                timeout=timeout, env=env)
            return proc.returncode, proc.stdout
        proc = subprocess.run([target] + list(argv), timeout=timeout, env=env)
        return proc.returncode, None
    except subprocess.TimeoutExpired:
        return 124, "" if capture else None
    except OSError:
        return 127, "" if capture else None


def _fallback_log(line):
    try:
        directory = state_dir()
        _ensure_state_dir(directory)
        path = directory / "fallback.log"
        # 0600 at creation and on every append: the trace holds argv
        # history, and the directory may be shared (e.g. the working
        # directory), where its mode is not ours to tighten.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8", errors="backslashreplace") as fh:
            fh.write("%d %s\n" % (int(time.time()), line))
        os.chmod(path, 0o600)
    except OSError:
        pass  # the log is a trace, never a reason to block the call


def _record_terminal(ledger, charges, actor, argv, outcome):
    """Write one already-terminal ledger row per charge."""
    now = int(time.time())
    text = redact_argv(list(argv))
    for bucket, cost in charges:
        ledger.conn.execute(
            "INSERT INTO calls (ts, actor, bucket, cost, argv, outcome)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (now, actor, bucket, cost, text, outcome))


def _snapshot_core_reset(ledger):
    """GitHub's core reset epoch from the (cached) snapshot, or None."""
    try:
        payload = ledger.snapshot()
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    core = None
    resources = payload.get("resources")
    if isinstance(resources, dict):
        core = resources.get("core")
    if not isinstance(core, dict):
        core = payload.get("rate")
    if isinstance(core, dict):
        try:
            return int(core["reset"])
        except (KeyError, ValueError, TypeError):
            return None
    return None


def _denial_line(ledger):
    denial = ledger.last_denial or {}
    bucket = denial.get("bucket", "unknown")
    cap = denial.get("cap", "?")
    reset = denial.get("reset")
    if bucket == "core":
        snap_reset = _snapshot_core_reset(ledger)
        if snap_reset is not None:
            reset = snap_reset
    return "ghg: DENIED bucket=%s reset=%s cap=%s" % (bucket, reset, cap)


# ------------------------------------------- gate-decision recorder
# The CLI is single-threaded, so a module-level recorder carries the
# gate's actual decision from _gated / cmd_check / cmd_watch to
# _dispatch_traced, which passes it explicitly to telemetry's
# finish(). The verdict is never inferred from the process exit
# code. Precedence when several gated calls occur under one traced
# verb (watch makes several): denied > unavailable > bypass >
# allowed > none.
_GATE_VERDICT_PRECEDENCE = {
    "allowed": 1,
    "bypass": 2,
    "unavailable": 3,
    "denied": 4,
}
_gate_verdict = None


def _reset_gate_verdict():
    global _gate_verdict
    _gate_verdict = None


def _record_gate_verdict(verdict):
    global _gate_verdict
    if verdict not in _GATE_VERDICT_PRECEDENCE:
        return
    if _gate_verdict is None or (
            _GATE_VERDICT_PRECEDENCE[verdict]
            > _GATE_VERDICT_PRECEDENCE[_gate_verdict]):
        _gate_verdict = verdict


def _recorded_gate_verdict():
    return _gate_verdict


def _fail_open(argv, actor, capture, timeout, reason):
    """GateBroken path: read-only calls exec anyway and leave the
    designed traces; mutating calls are refused (fail closed)."""
    if mutating_call(argv):
        _record_gate_verdict("unavailable")
        refusal = ("ghg: GATE BROKEN (%s); refusing to execute a"
                   " mutating call ungated: %s"
                   % (reason, redact_argv(list(argv))))
        print(refusal, file=sys.stderr, flush=True)
        _fallback_log("ghg gate broken: %s; REFUSED mutating call"
                      " (not executed) argv=%s"
                      % (reason, redact_argv(list(argv))))
        # No exec, and no `calls` row: nothing was charged or
        # executed, so there is nothing to settle — the fallback
        # line above is the trace of the refusal.
        return GATE_BROKEN_EXIT, refusal if capture else None
    _record_gate_verdict("unavailable")
    print("ghg: WARNING gateway unavailable (%s); executing ungated"
          % reason, file=sys.stderr, flush=True)
    _fallback_log("ghg gate broken: %s; ungated pass-through argv=%s"
                  % (reason, redact_argv(list(argv))))
    code, out = _exec_real_gh(argv, capture, timeout)
    try:
        with Ledger() as ledger:
            _record_terminal(ledger, classify(argv), actor, argv,
                             "ungated_error")
    except Exception:
        pass  # best effort only — the fallback log already traced it
    return code, out


def _gated(argv, actor, timeout=None, capture=True, wait=0.0,
           budget_s=None):
    """The engine behind `gated_gh` (captured) and `cmd_run` (stdio).

    Returns (exit code, stdout). On a budget denial the exit code is
    75 and stdout is the denial line (callers surface it on stderr).
    Finalize is only ever called with ok / error here; bypass and
    ungated_error rows are written terminal directly.
    """
    argv = [str(a) for a in argv]
    if os.environ.get("GHG_BYPASS") == "1":
        print("ghg: WARNING GHG_BYPASS=1 — budget caps skipped for"
              " this call (still counted, as bypass)",
              file=sys.stderr, flush=True)
        try:
            ledger = Ledger()
        except Exception as exc:
            return _fail_open(argv, actor, capture, timeout,
                              "ledger open failed: %s" % exc)
        _record_gate_verdict("bypass")
        code, out = _exec_real_gh(argv, capture, timeout)
        try:
            _record_terminal(ledger, classify(argv), actor, argv,
                             "bypass")
        except Exception as exc:
            print("ghg: WARNING bypass record failed: %s" % exc,
                  file=sys.stderr, flush=True)
            _fallback_log("bypass record failed: %s argv=%s"
                          % (exc, redact_argv(argv)))
        finally:
            ledger.close()
        return code, out
    try:
        ledger = Ledger()
    except Exception as exc:
        return _fail_open(argv, actor, capture, timeout,
                          "ledger open failed: %s" % exc)
    try:
        # With a caller budget (the watcher's deadline), the snapshot
        # refresh and the gated read share one shrinking clock
        # starting here — not a fresh budget per step.
        started = time.monotonic() if budget_s is not None else None

        def refresh_snapshot():
            """The opportunistic snapshot refresh, budget-clamped.

            Failure-tolerant by design. With no caller budget the
            refresh is unbounded; with one it is bounded by
            min(15, the budget remaining on the shared `started`
            clock) and skipped once the remainder is at/below the
            1s floor idiom — gating still enforces from recorded
            ledger state.
            """
            try:
                if budget_s is None:
                    ledger.snapshot()  # opportunistic refresh + seed
                else:
                    remaining = budget_s - (time.monotonic() - started)
                    if remaining > 1:
                        ledger.snapshot(timeout=min(15, remaining))
            except Exception:
                pass  # snapshot is failure-tolerant by design

        # Snapshot refresh off the reserve critical path — with one
        # exception. The reserve decision comes first (and the
        # refresh runs only after a successful reservation, so a
        # denied call triggers no refresh at all) only when the
        # reserve is anchored without a refresh: the cache is fresh
        # (pre-change code never fetched inside the TTL window
        # either), or a live core seed anchors spend(). The refresh
        # stays BEFORE the reserve when there is no cache (the
        # first-use core seed must precede the first reserve
        # decision) and when the cache is stale with no live seed:
        # snapshot() is what installs the renewed seed after the
        # previous seed's reset passes, and reserving first would
        # spend with no active seed, missing out-of-band GitHub
        # usage the seed exists to count.
        try:
            cache_present = ledger.has_cached_snapshot()
            refresh_first = not cache_present or (
                not ledger.cached_snapshot_fresh()
                and not ledger.has_live_seed())
        except Exception:
            # Fact-read failure: the safe direction is the cold
            # path — refresh (and seed) before the reserve.
            refresh_first = True
        if refresh_first:
            refresh_snapshot()
        charges = classify(argv)
        deadline = time.monotonic() + wait if wait else None
        while True:
            try:
                row_ids = ledger.reserve_all(charges, actor, argv)
            except GateBroken as exc:
                return _fail_open(argv, actor, capture, timeout,
                                  "reserve failed: %s" % exc)
            if row_ids is not None:
                _record_gate_verdict("allowed")
                break
            if deadline is None or time.monotonic() >= deadline:
                _record_gate_verdict("denied")
                return 75, _denial_line(ledger)
            time.sleep(min(30.0, max(0.0, deadline - time.monotonic())))
        if not refresh_first:
            # Reserved: now the opportunistic refresh runs, still on
            # the shared shrinking budget clock.
            refresh_snapshot()
        exec_timeout = timeout
        if budget_s is not None:
            # Clamp to what remains of the budget after the snapshot
            # refresh, so refresh + read sum to <= budget + <1s (the
            # 1s floor idiom); with no caller timeout the remaining
            # budget itself becomes the read's timeout.
            remaining_s = budget_s - (time.monotonic() - started)
            exec_timeout = (max(remaining_s, 1) if timeout is None
                            else max(min(timeout, remaining_s), 1))
        code, out = _exec_real_gh(argv, capture, exec_timeout)
        try:
            ledger.finalize(row_ids, "ok" if code == 0 else "error")
        except Exception as exc:
            # Risk #15: never mask a success into a duplicate create —
            # the caller sees the child's exit code plus this warning.
            print("ghg: WARNING ledger finalize failed after the call"
                  " executed (child exit %d preserved): %s"
                  % (code, exc), file=sys.stderr, flush=True)
        return code, out
    finally:
        ledger.close()


def gated_gh(argv, actor, timeout=None, budget_s=None):
    """Run the real `gh` through the budget gate; (exit code, stdout).

    Task 3: the real gate (Task 1's pass-through stub replaced behind
    this same signature, `timeout` included — the watcher passes its
    per-poll timeout through it). Exit 75 means a budget denial, with
    the denial line as the returned output. `budget_s` (watch only)
    bounds the gate's opportunistic snapshot refresh by the caller's
    remaining deadline budget; None keeps the unbounded default.
    """
    return _gated(argv, actor, timeout=timeout, capture=True,
                  budget_s=budget_s)


# ------------------------------------------------------------------ db

def _tighten_db_files(path):
    """Owner-only (0600) for the database and SQLite's side files.

    The parent directory is left alone (it may be shared), so the files
    themselves carry the privacy guarantee.
    """
    for suffix in ("", "-wal", "-shm", "-journal"):
        target = Path(str(path) + suffix)
        try:
            if target.exists():
                os.chmod(target, 0o600)
        except OSError:
            pass


def open_db(path):
    if str(path) != ":memory:":
        _ensure_state_dir(Path(path).parent)
    conn = sqlite3.connect(str(path), isolation_level=None, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    # journal_mode flips the whole database file: two processes opening
    # a fresh DB in the same instant can still collide here, so the
    # WAL switch + schema creation get the same bounded BUSY retry as
    # the claim path.
    for attempt in range(5):
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(WATCHES_SCHEMA)
            _migrate_watches(conn)
            break
        except sqlite3.OperationalError as exc:
            if _is_busy(exc) and attempt < 4:
                time.sleep(0.1 + random.uniform(0, 0.1))
                continue
            raise
    if str(path) != ":memory:":
        _tighten_db_files(Path(path))
    return conn


def _migrate_watches(conn):
    """Additive migrations for watches tables from older schemas.

    FR3-4: the `interval` column (the current poller's cadence — the
    basis of the takeover lease) postdates the first shipped schema.
    Idempotent: ALTERs only when the column is absent, and
    pre-existing rows take the DEFAULT (the fleet floor, 45).
    """
    cols = [r[1] for r in conn.execute("PRAGMA table_info(watches)")]
    if "interval" not in cols:
        conn.execute(
            "ALTER TABLE watches ADD COLUMN"
            " interval INTEGER NOT NULL DEFAULT 45")


def _is_busy(exc):
    msg = str(exc).lower()
    return "locked" in msg or "busy" in msg


def get_row(conn, run_key):
    return conn.execute(
        "SELECT run_key, epoch, poller, heartbeat, status, conclusion,"
        " updated, interval FROM watches WHERE run_key = ?",
        (run_key,)).fetchone()


# ------------------------------------------------------- budget ledger

DEFAULT_LIMITS = {
    "core": [(3600, 3500)],
    "graphql": [(3600, 3500)],  # cost units: flat 2 per invocation
    "search": [(60, 20)],
    "code_search": [(60, 9)],
    "content": [(60, 40), (3600, 300)],
}
LIMITS = {bucket: list(pairs) for bucket, pairs in DEFAULT_LIMITS.items()}

OUTCOMES = {"reserved", "ok", "error", "denied", "bypass",
            "ungated_error", "abandoned"}
TERMINAL_OUTCOMES = OUTCOMES - {"reserved"}
RESERVATION_TTL_S = 600  # reservations older than 10 min are reaped
SNAPSHOT_TTL_S = 60
PRUNE_AGE_S = 30 * 86400  # `ghg prune` deletes calls rows older than this

CALLS_SCHEMA = """
CREATE TABLE IF NOT EXISTS calls(
    id INTEGER PRIMARY KEY,
    ts INTEGER NOT NULL,
    actor TEXT NOT NULL,
    bucket TEXT NOT NULL,
    cost INTEGER NOT NULL,
    argv TEXT NOT NULL,
    outcome TEXT
)
"""
CALLS_INDEX = ("CREATE INDEX IF NOT EXISTS calls_bucket_ts"
               " ON calls(bucket, ts)")
META_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(
    key TEXT PRIMARY KEY,
    value TEXT
)
"""


class GateBroken(Exception):
    """The gateway's own state is unusable (DB error, lock timeout).

    Never a budget denial: Task 3 turns this into a fail-open
    pass-through with an `ungated_error` trace.
    """


_MAX_LIMIT_INT = (1 << 62) - 1


def _positive_int(x):
    return (isinstance(x, int) and not isinstance(x, bool)
            and 0 < x <= _MAX_LIMIT_INT)


def _parse_limits_override(raw):
    """Validate GHG_LIMITS_JSON; return (bucket -> pairs) or raise.

    An override may only *tighten* the built-in caps. `GHG_LIMITS_JSON`
    is process environment an agent can set, so accepting a wider cap
    would let it raise its own budget silently. Every built-in window of
    a named bucket must be present, no new window may be added, and each
    cap must be at most the built-in cap.
    """
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("root must be an object, got %s"
                         % type(parsed).__name__)
    out = {}
    for bucket, pairs in parsed.items():
        if bucket not in DEFAULT_LIMITS:
            raise ValueError("unknown bucket %r" % (bucket,))
        if not isinstance(pairs, list) or not pairs:
            raise ValueError("bucket %r needs a non-empty list of"
                             " [window_s, cap] pairs" % bucket)
        defaults = dict(DEFAULT_LIMITS[bucket])
        checked, seen = [], set()
        for pair in pairs:
            if not (isinstance(pair, (list, tuple)) and len(pair) == 2
                    and _positive_int(pair[0]) and _positive_int(pair[1])):
                raise ValueError("bucket %r pair %r is not two positive"
                                 " bounded integers" % (bucket, pair))
            window_s, cap = pair
            if window_s not in defaults:
                raise ValueError("bucket %r window %ss is not a built-in"
                                 " window" % (bucket, window_s))
            if window_s in seen:
                raise ValueError("bucket %r window %ss is duplicated"
                                 % (bucket, window_s))
            seen.add(window_s)
            if cap > defaults[window_s]:
                raise ValueError("bucket %r window %ss cap %d widens the"
                                 " built-in cap %d"
                                 % (bucket, window_s, cap,
                                    defaults[window_s]))
            checked.append((window_s, cap))
        missing = sorted(set(defaults) - seen)
        if missing:
            raise ValueError("bucket %r override drops built-in window(s)"
                             " %s" % (bucket, ", ".join("%ss" % w
                                                        for w in missing)))
        out[str(bucket)] = checked
    return out


def load_limits():
    """Bucket -> [(window_s, cap)], overridable via GHG_LIMITS_JSON.

    The override is merged over a fresh copy of DEFAULT_LIMITS, so a
    partial override keeps the default caps of unmentioned buckets. An
    override may only lower caps: widening a cap, adding or dropping a
    window, an unknown bucket, an empty or malformed list, and non-
    positive, out-of-range, or boolean numbers are all rejected
    atomically with a stderr warning and the defaults apply.
    """
    override = {}
    raw = os.environ.get("GHG_LIMITS_JSON")
    if raw:
        try:
            override = _parse_limits_override(raw)
        except (ValueError, TypeError, RecursionError) as exc:
            print("ghg: WARNING ignoring GHG_LIMITS_JSON (%s);"
                  " using default limits" % exc, file=sys.stderr)
    limits = {bucket: list(pairs)
              for bucket, pairs in DEFAULT_LIMITS.items()}
    limits.update(override)
    return limits


# ------------------------------------------------------------ classify

_MUTATING_SUBCOMMANDS = {"create", "comment", "merge", "edit", "close",
                         "reopen", "review", "label", "upload", "delete"}
_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# Exit code for "gateway state unavailable — nothing executed": the
# convention the shim uses for check/status when ghg.py is broken,
# cmd_watch uses when the DB cannot open, and _open_ledger returns
# for check/status/prune. Refused mutations (below) share it: the
# gateway itself is broken, nothing ran — distinct from 75, which is
# a budget denial by a healthy gate.
GATE_BROKEN_EXIT = 70
# Fail-closed classification (gate-broken path only; see
# mutating_call). These sets are policy literals like the charging
# sets above: top-level literals only, never mutated at runtime.
# The extended exact set names mutating subcommands the charging
# signal misses; the suffix set catches compound subcommands whose
# last dash-segment is a mutating verb (project item-create,
# item-add, field-create, ...). Both bias to mutating: a read-only
# call wrongly refused costs a retry once the gateway is fixed,
# while a mutation wrongly passed is an unbudgeted write.
_GATE_MUTATING_SUBCOMMANDS = {"ready", "pin", "unpin", "lock",
                              "unlock", "transfer", "rerun", "cancel",
                              "enable", "disable", "add", "remove",
                              "set", "unset", "archive", "unarchive",
                              "fork", "convert", "mark", "move",
                              "link", "unlink", "duplicate", "restore"}
_GATE_MUTATING_SUFFIXES = {"create", "add", "edit", "delete",
                           "remove", "archive", "close", "set"}
_API_PARAM_FLAGS = {"-f", "--field", "-F", "--raw-field", "--input"}
# gh api's value-taking flags beyond the inherited _VALUE_FLAGS set.
# When the api endpoint is identified (classify), their separate
# values must be skipped too: in `api -X POST graphql` the value
# POST is not the endpoint. `=`/combined spellings are skipped
# whole by _first_positionals already.
_API_VALUE_FLAGS = ("-X", "--method", "-f", "--raw-field", "-F",
                    "--field", "-H", "--header", "-q", "--jq", "-t",
                    "--template", "--input", "--cache", "--hostname",
                    "-p", "--preview")


def _is_mutating(argv):
    positionals = _first_positionals(argv, 2)
    command = positionals[0] if positionals else None
    subcommand = positionals[1] if len(positionals) >= 2 else None
    if subcommand in _MUTATING_SUBCOMMANDS:
        return True
    if command == "workflow" and subcommand == "run":
        return True
    if command == "api":
        for i, tok in enumerate(argv):
            if tok in ("-X", "--method"):
                if (i + 1 < len(argv)
                        and argv[i + 1].upper() in _MUTATING_METHODS):
                    return True
            elif tok.startswith("--method="):
                if tok.split("=", 1)[1].upper() in _MUTATING_METHODS:
                    return True
            elif (tok.startswith("-X") and len(tok) > 2
                    and tok[2:].upper() in _MUTATING_METHODS):
                return True
            elif tok in _API_PARAM_FLAGS:
                return True
            elif (tok.startswith("--field=")
                    or tok.startswith("--raw-field=")
                    or tok.startswith("--input=")):
                return True
            elif (tok.startswith("-f") or tok.startswith("-F")) \
                    and len(tok) > 2 and not tok.startswith("--"):
                return True  # combined spelling, e.g. -fname=y
    return False


def mutating_call(argv):
    """Fail-closed classification, used only on the gate-broken path.

    True iff the charging signal `_is_mutating(argv)` fires, or the
    subcommand — the second positional, derived exactly as
    `_is_mutating` derives it — is in the extended exact set, or its
    last dash-segment is in the extended suffix set. No other
    signals. This predicate never feeds `classify()`: charging is
    unchanged, and a call can be mutating here (e.g. `project
    item-create`) without drawing a `content` charge.
    """
    if argv and argv[0] == "gh":
        argv = argv[1:]
    if _is_mutating(argv):
        return True
    positionals = _first_positionals(argv, 2)
    subcommand = positionals[1] if len(positionals) >= 2 else None
    if subcommand is None:
        return False
    if subcommand in _GATE_MUTATING_SUBCOMMANDS:
        return True
    return subcommand.rsplit("-", 1)[-1] in _GATE_MUTATING_SUFFIXES


def classify(argv):
    """Exact decision table: argv -> [(bucket, cost), ...].

    Exactly one primary bucket; a `(content, 1)` charge is appended
    when a mutating signal is present. The fan-out modifier (x5) is a
    deliberate conservative proxy: `--paginate` under-counts unbounded
    page counts, `--log` over-counts the common single-download case.
    """
    argv = [str(a) for a in argv]
    if argv and argv[0] == "gh":
        argv = argv[1:]
    if not argv:
        return []
    positionals = _first_positionals(argv, 2)
    command = positionals[0] if positionals else None
    if command == "api":
        # The endpoint is the second positional, but gh api's own
        # value-taking flags may precede it (`api -X POST graphql`);
        # re-derive skipping their values so the endpoint is not
        # mistaken for a flag value.
        positionals = _first_positionals(argv, 2, _API_VALUE_FLAGS)
    subcommand = positionals[1] if len(positionals) >= 2 else None
    if command == "search":
        bucket, cost = ("code_search", 1) if (
            subcommand == "code") else ("search", 1)
    elif command in ("pr", "issue") \
            and subcommand in ("view", "list"):
        bucket, cost = "graphql", 2
    elif command == "api" and subcommand is not None \
            and subcommand.strip("/") == "graphql":
        bucket, cost = "graphql", 2
    else:
        bucket, cost = "core", 1
    if any(tok == "--paginate" or tok.startswith("--paginate=")
           or tok in ("--log", "--log-failed")
           or tok.startswith("--log=") for tok in argv):
        cost *= 5
    charges = [(bucket, cost)]
    if _is_mutating(argv):
        charges.append(("content", 1))
    return charges


# ------------------------------------------------------------ redaction

_REDACT_FLAGS = {"--body", "--title", "-m", "--message", "--body-file",
                 "-H", "--header", "-f", "--field", "-F", "--raw-field",
                 "--input"}
# Single-letter flags whose value may be glued on (`-fkey=v`, `-mtext`).
_REDACT_SHORT_ATTACHED = tuple(f for f in _REDACT_FLAGS
                               if len(f) == 2 and f[0] == "-")


def redact_argv(argv):
    """Join argv for ledger storage, redacting sensitive flag values.

    The values of --body, --title, -m/--message, --body-file,
    -H/--header and the `gh api` payload flags -f/--field,
    -F/--raw-field and --input are replaced by `<redacted len=N>`
    in every spelling: separate (`--body text`), `=` (`--body=text`)
    and, for the single-letter flags, attached (`-fkey=v`, `-mtext`).
    A trailing flag with no value is kept as is. Response
    bodies/credentials are never stored.
    """
    argv = [str(a) for a in argv]
    out = []
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok in _REDACT_FLAGS:
            out.append(tok)
            if i + 1 < len(argv):
                out.append("<redacted len=%d>" % len(argv[i + 1]))
                i += 2
            else:
                i += 1
            continue
        if "=" in tok:
            flag, value = tok.split("=", 1)
            if flag in _REDACT_FLAGS:
                out.append("%s=<redacted len=%d>" % (flag, len(value)))
                i += 1
                continue
        if len(tok) > 2 and tok[:2] in _REDACT_SHORT_ATTACHED:
            out.append("%s<redacted len=%d>" % (tok[:2], len(tok[2:])))
            i += 1
            continue
        out.append(tok)
        i += 1
    return " ".join(out)


# --------------------------------------------------------------- ledger

# ------------------------------------------------------- reserve path

DEFAULT_RESERVE_PATIENCE_S = 12.0


def reserve_patience_s():
    """Seconds `reserve_all` tolerates lock contention before GateBroken.

    Overridable via GHG_RESERVE_PATIENCE_S (float, accepted range
    (0, 120]); an invalid or out-of-range value falls back to the
    default with a stderr warning, in the same idiom as the
    GHG_LIMITS_JSON warning in load_limits().
    """
    raw = os.environ.get("GHG_RESERVE_PATIENCE_S")
    if raw is not None:
        try:
            value = float(raw)
            if not 0 < value <= 120:
                raise ValueError("value %r is outside (0, 120]" % (raw,))
            return value
        except (ValueError, TypeError) as exc:
            print("ghg: WARNING ignoring GHG_RESERVE_PATIENCE_S (%s);"
                  " using default reserve patience" % exc,
                  file=sys.stderr)
    return DEFAULT_RESERVE_PATIENCE_S


def _backoff_sleep(attempt, deadline):
    """Sleep one backoff step toward `deadline` (monotonic clock).

    Exponential backoff with jitter: base 0.05 s doubling to a 1 s
    cap, scaled by 0.5-1.5, clamped to the time remaining. Returns
    False when the deadline has passed — the caller must stop
    retrying and surface the failure.
    """
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return False
    delay = min(0.05 * 2 ** min(attempt, 20), 1.0) \
        * (0.5 + random.random())
    time.sleep(min(delay, remaining))
    return True


class _ReserveLock:
    """Exclusive flock(2) on `<db>.lock` beside the ledger DB.

    Serializes reserve_all's critical section (reap + reserve
    transaction) across processes: contenders queue on the lock file
    instead of colliding on SQLite's single-writer lock. The DB path
    comes from PRAGMA database_list, so ledgers built on a
    caller-supplied connection lock the same file as ledgers built
    from a path. No-op when fcntl is unavailable or the DB is
    :memory:. The lock is an open-file-description lock — the OS
    releases it when the fd closes, including on kill — so it can
    never go stale. Acquisition waits inside the caller's patience
    deadline; expiry raises GateBroken. Held across reap + reserve
    only, never across finalize or exec.
    """

    def __init__(self, conn, deadline):
        self._conn = conn
        self._deadline = deadline
        self._fd = None

    def __enter__(self):
        if fcntl is None:
            return self
        db_file = None
        for row in self._conn.execute("PRAGMA database_list"):
            if row[1] == "main":
                db_file = row[2]
                break
        if not db_file:
            return self
        try:
            fd = os.open(db_file + ".lock",
                         os.O_CREAT | os.O_RDWR, 0o600)
        except OSError as exc:
            raise GateBroken(str(exc)) from exc
        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError as exc:
                    # Poll at the backoff base step (attempt=0: a
                    # jittered 25-75 ms sleep), NOT with growing
                    # exponential sleeps. This is a queue, not a
                    # collision: measured under the stress burst,
                    # critical sections are ~0.1 s while growers'
                    # waits hit the 12 s deadline — a waiter asleep
                    # for 0.5-1.5 s is barged past by every fresh
                    # arrival whose first attempt is immediate, and
                    # starves. A steady poll rate keeps every waiter
                    # in the running for each release.
                    if not _backoff_sleep(0, self._deadline):
                        raise GateBroken(
                            "reserve lock %s.lock stayed locked past"
                            " the reserve patience deadline"
                            % db_file) from exc
        except BaseException:
            os.close(fd)
            raise
        self._fd = fd
        return self

    def __exit__(self, *exc_info):
        if self._fd is not None:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            finally:
                os.close(self._fd)
                self._fd = None
        return False


class Ledger:
    """The slim call ledger over the shared ghg DB (Task 1 helper)."""

    def __init__(self, source=None):
        if isinstance(source, sqlite3.Connection):
            self.conn = source
            self._owns_conn = False
        elif source is None:
            self.conn = open_db(db_path())
            self._owns_conn = True
        else:
            self.conn = open_db(source)
            self._owns_conn = True
        self.limits = load_limits()
        self.last_denial = None
        self._ensure_schema()

    def close(self):
        if self._owns_conn:
            self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def _ensure_schema(self):
        for attempt in range(10):
            try:
                self.conn.execute(CALLS_SCHEMA)
                self.conn.execute(CALLS_INDEX)
                self.conn.execute(META_SCHEMA)
                return
            except sqlite3.OperationalError as exc:
                if _is_busy(exc) and attempt < 9:
                    time.sleep(0.1 + random.uniform(0, 0.1))
                    continue
                raise GateBroken(str(exc)) from exc

    # -- meta -----------------------------------------------------------

    def meta_get(self, key):
        row = self.conn.execute(
            "SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row is not None else None

    def meta_set(self, key, value):
        self.conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            (key, str(value)))

    def has_cached_snapshot(self):
        """True when a cached `rate_limit` snapshot exists.

        Fresh or stale — presence is all the caller (the `_gated`
        refresh reorder) needs. A plain meta read: no fetch is
        triggered and nothing is written.
        """
        return self.meta_get("rate_limit") is not None

    def cached_snapshot_fresh(self, now=None):
        """True when the cached snapshot is inside SNAPSHOT_TTL_S.

        A plain meta read, like has_cached_snapshot(): no fetch is
        triggered and nothing is written. A missing or unparseable
        fetched-at stamp counts as stale.
        """
        fetched_at = self.meta_get("rate_limit_fetched_at")
        if fetched_at is None:
            return False
        now = int(time.time()) if now is None else int(now)
        try:
            return now - int(fetched_at) < SNAPSHOT_TTL_S
        except (ValueError, TypeError):
            return False

    def has_live_seed(self, now=None):
        """True while a core seed is active (its reset has not passed)."""
        now = int(time.time()) if now is None else int(now)
        return self._active_seed(now) is not None

    # -- spend ----------------------------------------------------------

    def _active_seed(self, now):
        """(seed_core, seeded_at, seed_reset) while the seed applies."""
        try:
            seed_core = self.meta_get("seed_core")
            seeded_at = self.meta_get("seeded_at")
            seed_reset = self.meta_get("seed_reset")
            if seed_core is None or seeded_at is None \
                    or seed_reset is None:
                return None
            if int(seed_reset) <= now:
                return None
            return int(seed_core), int(seeded_at), int(seed_reset)
        except (ValueError, TypeError):
            return None

    def _sum(self, bucket, outcome_clause, since):
        row = self.conn.execute(
            "SELECT COALESCE(SUM(cost), 0) FROM calls"
            " WHERE bucket = ? AND outcome IN %s AND ts > ?"
            % outcome_clause, (bucket, since)).fetchone()
        return int(row[0])

    def spend(self, bucket, window_s, now=None):
        """Terminal spend inside the rolling window (never reserved).

        For `core` under an active seed, the effective spend is the
        max of the seed-anchored figure (seed_core + ledger spend
        accrued after seeded_at) and the pure rolling ledger sum
        over the window. In steady state the seed-anchored figure
        dominates; right after a re-seed the rolling sum dominates,
        so pre-reset spend still inside the window stays in the cap
        (rolling semantics). Max, never a sum of the two — no spend
        is double-counted.
        """
        now = int(time.time()) if now is None else int(now)
        since = now - int(window_s)
        if bucket == "core":
            seed = self._active_seed(now)
            if seed is not None:
                seed_core, seeded_at, _ = seed
                # _sum is strict (`ts > since`) and timestamps have
                # one-second resolution, so the seed bound must be
                # seeded_at - 1: spend recorded in the same second as
                # the seed IS post-seed spend (a fresh DB has no
                # pre-seed rows). Using seeded_at itself made the
                # seeding second's spend invisible to the cap.
                seed_anchored = seed_core + self._sum(
                    bucket, "('ok', 'error', 'bypass')",
                    max(since, seeded_at - 1))
                rolling = self._sum(
                    bucket, "('ok', 'error', 'bypass')", since)
                return max(seed_anchored, rolling)
        return self._sum(bucket, "('ok', 'error', 'bypass')", since)

    def in_flight(self, bucket, window_s, now=None):
        """Reserved (non-terminal) cost inside the rolling window."""
        now = int(time.time()) if now is None else int(now)
        return self._sum(bucket, "('reserved')", now - int(window_s))

    # -- reserve / finalize ----------------------------------------------

    def reap_abandoned(self, now=None):
        """Reservations older than 10 min become `abandoned`.

        DB/lock failures surface as GateBroken (the sole failure
        signal Task 3 keys its fail-open on), never as a raw sqlite3
        error — including on the reserve_all entry path, which calls
        this before its own BUSY-retry handling.
        """
        now = int(time.time()) if now is None else int(now)
        try:
            cur = self.conn.execute(
                "UPDATE calls SET outcome = 'abandoned'"
                " WHERE outcome = 'reserved' AND ts < ?",
                (now - RESERVATION_TTL_S,))
        except sqlite3.OperationalError as exc:
            raise GateBroken(str(exc)) from exc
        return cur.rowcount

    def reserve_all(self, charges, actor, argv, now=None):
        """Atomically reserve every charge, or none.

        Returns the reserved row ids, or None on denial (exactly one
        `denied` row, cost 0, is written for the denying bucket).
        Raises GateBroken on DB/lock failure — never a denial.

        The whole attempt sequence — the entry reap, BEGIN IMMEDIATE,
        and the in-transaction body — retries busy errors under one
        deadline (GHG_RESERVE_PATIENCE_S, default 12 s) with
        exponential backoff, and runs inside the _ReserveLock flock
        so cross-process contenders queue instead of colliding on
        SQLite's single-writer lock. A busy error at or past the
        deadline raises GateBroken, exactly as the old fixed retry
        did — only the patience changed.
        """
        now = int(time.time()) if now is None else int(now)
        argv_text = argv if isinstance(argv, str) \
            else redact_argv(list(argv))
        charges = [(str(b), int(c)) for b, c in charges]
        deadline = time.monotonic() + reserve_patience_s()
        _busy_row = self.conn.execute("PRAGMA busy_timeout").fetchone()
        original_busy_timeout = int(_busy_row[0]) \
            if _busy_row is not None else 5000
        with _ReserveLock(self.conn, deadline):
            try:
                attempt = 0
                while True:
                    _remaining_ms = max(0, int((deadline - time.monotonic()) * 1000))
                    self.conn.execute(
                        "PRAGMA busy_timeout = %d"
                        % min(original_busy_timeout, _remaining_ms))
                    try:
                        self.reap_abandoned(now=now)
                    except GateBroken as exc:
                        # Only a busy-ish reaper failure joins the retry
                        # loop; reap_abandoned standalone (watch
                        # housekeeping) keeps its single-shot contract —
                        # this catch lives only on the reserve path. A
                        # non-busy GateBroken propagates immediately.
                        if _is_busy(exc) \
                                and _backoff_sleep(attempt, deadline):
                            attempt += 1
                            continue
                        raise
                    try:
                        self.conn.execute("BEGIN IMMEDIATE")
                    except sqlite3.OperationalError as exc:
                        if _is_busy(exc) \
                                and _backoff_sleep(attempt, deadline):
                            attempt += 1
                            continue
                        raise GateBroken(str(exc)) from exc
                    try:
                        added = {}
                        denial = None
                        for bucket, cost in charges:
                            for window_s, cap in self.limits.get(bucket, []):
                                used = self.spend(bucket, window_s,
                                                  now=now) \
                                    + self.in_flight(bucket, window_s,
                                                      now=now) \
                                    + added.get(bucket, 0)
                                if used + cost > cap:
                                    denial = (bucket, window_s, cap)
                                    break
                            if denial is not None:
                                break
                            added[bucket] = added.get(bucket, 0) + cost
                        if denial is not None:
                            bucket, window_s, cap = denial
                            self.conn.execute(
                                "INSERT INTO calls"
                                " (ts, actor, bucket, cost, argv, outcome)"
                                " VALUES (?, ?, ?, 0, ?, 'denied')",
                                (now, actor, bucket, argv_text))
                            self.conn.execute("COMMIT")
                            self.last_denial = {
                                "bucket": bucket, "window_s": window_s,
                                "cap": cap, "reset": now + window_s}
                            return None
                        ids = []
                        for bucket, cost in charges:
                            cur = self.conn.execute(
                                "INSERT INTO calls"
                                " (ts, actor, bucket, cost, argv, outcome)"
                                " VALUES (?, ?, ?, ?, ?, 'reserved')",
                                (now, actor, bucket, cost, argv_text))
                            ids.append(cur.lastrowid)
                        self.conn.execute("COMMIT")
                        self.last_denial = None
                        return ids
                    except sqlite3.OperationalError as exc:
                        try:
                            self.conn.execute("ROLLBACK")
                        except sqlite3.OperationalError:
                            pass
                        if _is_busy(exc) \
                                and _backoff_sleep(attempt, deadline):
                            attempt += 1
                            continue
                        raise GateBroken(str(exc)) from exc
                    except Exception:
                        try:
                            self.conn.execute("ROLLBACK")
                        except sqlite3.OperationalError:
                            pass
                        raise

            finally:
                try:
                    self.conn.execute(
                        "PRAGMA busy_timeout = %d" % original_busy_timeout)
                except Exception:
                    pass

    def finalize(self, row_ids, outcome):
        """Move reserved rows to a terminal outcome."""
        if outcome not in TERMINAL_OUTCOMES:
            raise ValueError("not a terminal outcome: %r" % (outcome,))
        try:
            for row_id in row_ids:
                self.conn.execute(
                    "UPDATE calls SET outcome = ? WHERE id = ?",
                    (outcome, int(row_id)))
        except sqlite3.OperationalError as exc:
            raise GateBroken(str(exc)) from exc

    # -- check / status / prune -------------------------------------------

    def fits(self, charges, now=None):
        """Dry-run of reserve_all's cap arithmetic — writes nothing.

        Returns a denial dict ({bucket, window_s, cap, reset}) for
        the first charge that does not fit current headroom, or
        None when every charge fits. This is `ghg check`'s engine.
        """
        now = int(time.time()) if now is None else int(now)
        added = {}
        for bucket, cost in [(str(b), int(c)) for b, c in charges]:
            for window_s, cap in self.limits.get(bucket, []):
                used = self.spend(bucket, window_s, now=now) \
                    + self.in_flight(bucket, window_s, now=now) \
                    + added.get(bucket, 0)
                if used + cost > cap:
                    return {"bucket": bucket, "window_s": window_s,
                            "cap": cap, "reset": now + window_s}
            added[bucket] = added.get(bucket, 0) + cost
        return None

    def outcome_count(self, outcome, window_s, bucket=None, now=None):
        """Row count for one outcome inside the rolling window."""
        now = int(time.time()) if now is None else int(now)
        if bucket is None:
            row = self.conn.execute(
                "SELECT COUNT(*) FROM calls"
                " WHERE outcome = ? AND ts > ?",
                (outcome, now - int(window_s))).fetchone()
        else:
            row = self.conn.execute(
                "SELECT COUNT(*) FROM calls"
                " WHERE outcome = ? AND bucket = ? AND ts > ?",
                (outcome, bucket, now - int(window_s))).fetchone()
        return int(row[0])

    def top_actors(self, limit=5, window_s=3600, now=None):
        """Top actors by terminal spend in the window: [(actor, n)]."""
        now = int(time.time()) if now is None else int(now)
        rows = self.conn.execute(
            "SELECT actor, COALESCE(SUM(cost), 0) AS total FROM calls"
            " WHERE outcome IN ('ok', 'error', 'bypass') AND ts > ?"
            " GROUP BY actor ORDER BY total DESC, actor ASC LIMIT ?",
            (now - int(window_s), int(limit))).fetchall()
        return [(row[0], int(row[1])) for row in rows]

    def prune(self, now=None):
        """Delete `calls` rows older than 30 days; return the count.

        Raises GateBroken on DB/lock failure, like the reaper.
        """
        now = int(time.time()) if now is None else int(now)
        try:
            cur = self.conn.execute(
                "DELETE FROM calls WHERE ts < ?",
                (now - PRUNE_AGE_S,))
        except sqlite3.OperationalError as exc:
            raise GateBroken(str(exc)) from exc
        return cur.rowcount

    # -- snapshot ---------------------------------------------------------

    def _fetch_rate_limit(self, timeout=15):
        target = real_gh()
        depth = _recursion_depth()
        if _is_self_binary(target) or depth >= 4:
            return None
        if os.path.dirname(str(target)) == "":
            return None
        env = os.environ.copy()
        env["_GHG_EXEC_DEPTH"] = str(depth + 1)
        try:
            proc = subprocess.run(
                [target, "api", "rate_limit"],
                capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                timeout=timeout, env=env)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if proc.returncode != 0:
            return None
        try:
            payload = json.loads(proc.stdout)
        except ValueError:
            return None
        return payload if isinstance(payload, dict) else None

    def _maybe_seed(self, payload, now):
        """First-use seeding, core only (see the Task 2 brief).

        Seeds from a fresh snapshot whenever no live seed is on
        record — the fresh-DB case the plan names, and equally the
        first snapshot after an earlier seed's reset has passed.
        Effective core spend then counts seed + post-seed ledger
        spend only (see spend()), so nothing is double-counted.
        """
        if self._active_seed(now) is not None:
            return
        core = None
        resources = payload.get("resources")
        if isinstance(resources, dict):
            core = resources.get("core")
        if not isinstance(core, dict):
            core = payload.get("rate")
        if not isinstance(core, dict):
            return
        try:
            used = int(core["used"])
            reset = int(core["reset"])
        except (KeyError, ValueError, TypeError):
            return
        self.meta_set("seed_core", used)
        self.meta_set("seeded_at", now)
        self.meta_set("seed_reset", reset)

    def snapshot(self, force=False, timeout=None):
        """Cached `rate_limit` JSON (TTL 60 s), or None.

        Ungated, unledgered, failure-tolerant: a failed fetch keeps
        the stale cache and writes no `calls` row. `timeout` bounds
        the refresh fetch (default: the fetch's own 15s); a caller
        with a deadline of its own (the watcher) passes its
        remaining budget so the refresh cannot outlive it.
        """
        now = int(time.time())
        cached_raw = self.meta_get("rate_limit")
        fetched_at = self.meta_get("rate_limit_fetched_at")
        if cached_raw and fetched_at and not force:
            try:
                if now - int(fetched_at) < SNAPSHOT_TTL_S:
                    return json.loads(cached_raw)
            except (ValueError, TypeError):
                pass
        payload = self._fetch_rate_limit(
            15 if timeout is None else timeout)
        if payload is None:
            if cached_raw:
                try:
                    return json.loads(cached_raw)
                except ValueError:
                    return None
            return None
        self.meta_set("rate_limit", json.dumps(payload))
        self.meta_set("rate_limit_fetched_at", now)
        self._maybe_seed(payload, now)
        return payload


def snapshot(ledger=None):
    """Module-level convenience: snapshot() on a default Ledger."""
    if ledger is None:
        with Ledger() as owned:
            return owned.snapshot()
    return ledger.snapshot()


# ------------------------------------------------------------- claiming

def try_claim(conn, run_key, self_id, interval):
    """One claim/takeover attempt, exactly per the plan protocol.

    Returns (True, epoch) if this caller is (now) the poller,
    (False, None) otherwise. Completed rows are never taken over.
    """
    for attempt in range(3):
        try:
            conn.execute("BEGIN IMMEDIATE")
            break
        except sqlite3.OperationalError as exc:
            if _is_busy(exc) and attempt < 2:
                time.sleep(0.1 + random.uniform(0, 0.1))
                continue
            return False, None
    try:
        now = int(time.time())
        conn.execute(
            "INSERT OR IGNORE INTO watches"
            " (run_key, epoch, poller, heartbeat, status, conclusion,"
            "  updated, interval) VALUES (?, 1, ?, ?, NULL, NULL, ?, ?)",
            (run_key, self_id, now, now, interval))
        row = get_row(conn, run_key)
        if row is None or row["status"] == "completed":
            conn.execute("COMMIT")
            return False, None
        if row["poller"] == self_id:
            conn.execute("COMMIT")
            return True, row["epoch"]
        # The lease is the CURRENT poller's: heartbeat age is compared
        # against 2 x the interval stored on the row, never the
        # waiter's own (a slow owner mid-poll is not displaceable by a
        # fast waiter's shorter lease).
        if now - row["heartbeat"] > 2 * row["interval"]:
            cur = conn.execute(
                "UPDATE watches SET poller = ?, epoch = epoch + 1,"
                " heartbeat = ?, updated = ?, interval = ?"
                " WHERE run_key = ? AND epoch = ?"
                " AND (status IS NULL OR status <> 'completed')",
                (self_id, now, now, interval, run_key, row["epoch"]))
            if cur.rowcount == 1:
                conn.execute("COMMIT")
                return True, row["epoch"] + 1
        conn.execute("COMMIT")
        return False, None
    except sqlite3.OperationalError:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.OperationalError:
            pass
        return False, None


# -------------------------------------------------------------- polling

def refresh_heartbeat(conn, run_key, self_id, epoch):
    """Poller duty (ii). False means fencing loss."""
    cur = conn.execute(
        "UPDATE watches SET heartbeat = ?, updated = ?"
        " WHERE run_key = ? AND poller = ? AND epoch = ?",
        (int(time.time()), int(time.time()), run_key, self_id, epoch))
    return cur.rowcount == 1


def write_status(conn, run_key, self_id, epoch, status, conclusion):
    """Poller duty (iv), epoch-guarded like (ii). False = fenced."""
    cur = conn.execute(
        "UPDATE watches SET status = ?, conclusion = ?, updated = ?"
        " WHERE run_key = ? AND poller = ? AND epoch = ?",
        (status, conclusion, int(time.time()), run_key, self_id, epoch))
    return cur.rowcount == 1


def poll_once(conn, run_key, repo, run_id, self_id, epoch, interval,
              actor, budget_s=None):
    """One poller cycle: duties (i)-(iv) from the plan, in order.

    Returns 'completed', 'polled' (no terminal state yet, including an
    inconclusive poll), 'fenced', or 'denied'. `budget_s` is the
    watcher's remaining deadline budget: the gated read's timeout is
    the interval-derived value capped by it (the 1s floor idiom
    applies), and the gate's snapshot refresh shares the same
    shrinking clock, so one poll cycle stays within the budget plus
    the sub-second floor overrun.
    """
    row = get_row(conn, run_key)  # (i) fencing re-check
    if row is None or row["poller"] != self_id or row["epoch"] != epoch:
        return "fenced"
    if row["status"] == "completed":
        return "completed"
    if not refresh_heartbeat(conn, run_key, self_id, epoch):  # (ii)
        return "fenced"
    read_timeout = max(interval - 5, 1)
    if budget_s is not None:
        read_timeout = max(min(interval - 5, budget_s), 1)
    code, out = gated_gh(  # (iii)
        ["run", "view", str(run_id), "--repo", repo,
         "--json", "status,conclusion"],
        actor, timeout=read_timeout, budget_s=budget_s)
    if code == 75:  # ruling R1: a gate denial ends the watch
        line = out.strip() or "ghg: DENIED"
        print(line, file=sys.stderr, flush=True)
        return "denied"
    if code != 0:
        return "polled"  # inconclusive: no write, retry next cycle
    try:
        payload = json.loads(out)
        status = payload["status"]
        conclusion = payload.get("conclusion")
    except (ValueError, KeyError, AttributeError):
        return "polled"
    if not write_status(conn, run_key, self_id, epoch, status,
                        conclusion):  # (iv)
        return "fenced"
    if status == "completed":
        return "completed"
    return "polled"


# ---------------------------------------------------------------- watch

def _fmt_num(value):
    return "%g" % value


def canonical_repo(repo):
    """Canonical form of a --repo value for watch-key construction.

    gh accepts [HOST/]OWNER/REPO, so the same run can be watched
    under several spellings; the shared watch key must agree across
    all of them or coalescing is silently defeated. The host segment
    is dropped only when it is the default host, github.com (gh's
    default when no host is given): github.com/owner/repo and
    owner/repo are the same repository. Any other host names a
    different GitHub instance, so it stays in the key — dropping it
    would coalesce watchers of two distinct repositories. The
    result is lowercased (GitHub host and owner/repo identity are
    case-insensitive). Other shapes pass through lowercased — gh
    itself validates the value when it is used in argv; only the
    key needs agreement here.
    """
    parts = repo.strip().split("/")
    if len(parts) == 3 and parts[0].lower() == "github.com":
        parts = parts[1:]
    return "/".join(parts).lower()


def cmd_watch(args):
    floor = interval_floor()
    requested = args.interval if args.interval is not None else floor
    effective = requested
    if effective < floor:
        print("ghg watch: interval %ss is below the %ss floor;"
              " using %ss" % (_fmt_num(requested), _fmt_num(floor),
                              _fmt_num(floor)),
              file=sys.stderr, flush=True)
        effective = floor
    run_id = args.run
    run_key = "%s#%s" % (canonical_repo(args.repo), run_id)
    self_id = "%d-%s" % (os.getpid(), uuid.uuid4().hex[:12])
    actor = resolve_actor()
    deadline = time.monotonic() + args.timeout

    def remaining():
        return deadline - time.monotonic()

    def timeout_result():
        print("ghg watch: run %s timeout after %ss"
              % (run_id, _fmt_num(args.timeout)), flush=True)
        return 1

    try:
        conn = open_db(db_path())
    except (sqlite3.Error, GateBroken) as exc:
        # Degrade deliberately like the other verbs (exit 70, the
        # shim's code for broken gateway state) — never a traceback.
        _record_gate_verdict("unavailable")
        print("ghg: gateway state unavailable: %s" % exc,
              file=sys.stderr, flush=True)
        return 70
    try:  # housekeeping: reap stale reservations (Task 2 core)
        Ledger(conn).reap_abandoned()
    except Exception:
        pass  # housekeeping must never break the watch itself
    row = get_row(conn, run_key)
    if row is not None and row["status"] == "completed":
        # Adoption Task 2: a pre-existing completed row is never
        # trusted blindly — the run may have been rerun since the row
        # was written, and this invocation did not observe the write.
        # Exactly one gated read decides what happens next.
        code, out = gated_gh(
            ["run", "view", str(run_id), "--repo", args.repo,
             "--json", "status,conclusion,attempt"], actor,
            timeout=max(remaining(), 1), budget_s=remaining())
        if code == 124:  # the bounded read timed out
            return timeout_result()
        if code == 75:  # gate denial, surfaced like poll_once's
            line = out.strip() or "ghg: DENIED"
            print(line, file=sys.stderr, flush=True)
            return 75
        fresh_status = fresh_conclusion = None
        if code == 0:
            try:
                payload = json.loads(out)
                fresh_status = payload["status"]
                fresh_conclusion = payload.get("conclusion")
            except (ValueError, KeyError, AttributeError):
                fresh_status = None
        if fresh_status is not None and remaining() <= 0:
            return timeout_result()
        if fresh_status is None:
            # An inconclusive read never falls back to the cache.
            print("ghg: could not revalidate completed run %s;"
                  " refusing to trust the cached conclusion"
                  % run_id, file=sys.stderr, flush=True)
            return 1
        if fresh_status == "completed":
            print("ghg watch: run %s completed conclusion=%s"
                  % (run_id, fresh_conclusion), flush=True)
            return 0 if fresh_conclusion == "success" else 1
        # A rerun is in progress: reset the stale row and fall into
        # the normal claim/poll flow below. The reset is safe because
        # a completed row has no live writer — the poller that
        # completed it exited at completion, try_claim never hands a
        # completed row to a new poller, and write_status is
        # epoch-guarded to the dead poller — and the guard clause
        # keeps the write off any row that has left the completed
        # state since the check. In-progress fencing is untouched.
        # poller is NOT NULL in the schema, so the owner is cleared to
        # the empty sentinel: it can never equal a real self_id
        # ("<pid>-<uuid>"), and heartbeat=0 routes try_claim straight
        # to its takeover branch.
        conn.execute(
            "UPDATE watches SET status='watching', conclusion=NULL,"
            " poller='', heartbeat=0 WHERE run_key = ?"
            " AND status='completed'", (run_key,))
    is_poller = False
    epoch = None

    while True:
        if remaining() <= 0:
            return timeout_result()
        row = get_row(conn, run_key)
        if row is not None and row["status"] == "completed":
            print("ghg watch: run %s completed conclusion=%s"
                  % (run_id, row["conclusion"]), flush=True)
            return 0 if row["conclusion"] == "success" else 1
        if not is_poller:
            claimed, claimed_epoch = try_claim(conn, run_key, self_id,
                                               effective)
            if claimed:
                is_poller = True
                epoch = claimed_epoch
            else:
                time.sleep(min(0.2, max(0.0, remaining())))
                continue
        outcome = poll_once(conn, run_key, args.repo, run_id, self_id,
                            epoch, effective, actor,
                            budget_s=remaining())
        if outcome == "denied":
            return 75
        if outcome == "fenced":
            is_poller = False
            epoch = None
            continue
        if outcome == "completed":
            continue  # loop head prints the final line from the row
        time.sleep(min(effective, max(0.0, remaining())))


# ------------------------------------------------------------------- run

# Inherited flags gh accepts before/between the command words
# (`gh -R owner/repo run watch 42`, `gh run --repo owner/repo watch
# 123`). Only these two are known to take a separate value token;
# every other `-` token is skipped whole (`--repo=<v>` and `-R<v>`
# included). An unknown flag's value can look positional and cause a
# false refusal — the safe direction; gh's full grammar is not
# modeled here.
_VALUE_FLAGS = ("-R", "--repo")


def _first_positionals(gh_args, count=2, extra_value_flags=()):
    """The first `count` positional (non-flag) tokens of a gh argv.

    `extra_value_flags` names additional flags whose separate value
    token is also skipped (used for gh api's own flag set when the
    api endpoint is identified; other commands use the base set).
    """
    value_flags = _VALUE_FLAGS + tuple(extra_value_flags)
    positionals = []
    i = 0
    while i < len(gh_args) and len(positionals) < count:
        tok = gh_args[i]
        if tok in value_flags:
            i += 2
            continue
        if tok.startswith("-"):
            i += 1
            continue
        positionals.append(tok)
        i += 1
    return positionals


def cmd_run(args):
    gh_args = list(args.gh_args)
    if gh_args and gh_args[0] == "--":
        gh_args = gh_args[1:]
    if not gh_args:
        print("ghg run: no gh arguments given"
              " (expected `ghg run -- <gh args...>`)",
              file=sys.stderr, flush=True)
        return 2
    if _first_positionals(gh_args) == ["run", "watch"]:
        print("ghg: `gh run watch` is refused by `ghg run` — use"
              " `ghg watch --repo OWNER/REPO --run ID` instead",
              file=sys.stderr, flush=True)
        return 64
    if _first_positionals(gh_args) == ["pr", "checks"] and any(
            tok == "--watch" or tok.startswith("--watch=")
            for tok in gh_args):
        # `gh pr checks --watch` polls internally (10s default
        # refresh) until the checks finish — the same ungated loop
        # as `run watch`, behind a single reservation. Refuse it;
        # a one-shot `pr checks` stays a normal gated call.
        print("ghg: `gh pr checks --watch` is refused by `ghg run`"
              " — it polls outside the gate; run `gh pr checks`"
              " one-shot, or `ghg watch --repo OWNER/REPO --run ID`"
              " for a run's checks",
              file=sys.stderr, flush=True)
        return 64
    actor = resolve_actor(args.actor)
    code, out = _gated(gh_args, actor, capture=False,
                       wait=max(0.0, args.wait or 0.0))
    if code == 75 and out:
        print(out, file=sys.stderr, flush=True)
    return code


# ---------------------------------------------------- check / status

def _snapshot_resources(payload):
    if not isinstance(payload, dict):
        return {}
    resources = payload.get("resources")
    return resources if isinstance(resources, dict) else {}


def build_status(ledger, now=None):
    """Assemble the `ghg status` data (also the --json document).

    Core spend is read on its 3600 s window only: under an active
    seed, spend("core", ...) returns the hourly seed-adjusted figure
    regardless of the window asked for, so a non-hourly core window
    would mislabel it. Core drift = GitHub `used` − that same
    seed-adjusted spend. GraphQL drift is the snapshot's points
    figure minus the ledger's flat-charge spend — reported only as a
    coarse hour-scale number, and only when positive.
    """
    now = int(time.time()) if now is None else int(now)
    try:
        payload = ledger.snapshot()  # opportunistic refresh (housekeep.)
    except Exception:
        payload = None  # snapshot is failure-tolerant by design
    resources = _snapshot_resources(payload)
    buckets = {}
    for bucket, default_pairs in DEFAULT_LIMITS.items():
        pairs = ledger.limits.get(bucket, default_pairs)
        windows = [{
            "window_s": window_s,
            "cap": cap,
            "spend": ledger.spend(bucket, window_s, now=now),
            "in_flight": ledger.in_flight(bucket, window_s, now=now),
        } for window_s, cap in pairs]
        truth = resources.get(bucket)
        github = None
        if isinstance(truth, dict):
            try:
                github = {"used": int(truth["used"]),
                          "remaining": int(truth["remaining"]),
                          "reset": int(truth["reset"])}
            except (KeyError, ValueError, TypeError):
                github = None
        widest = max([w for w, _c in pairs], default=3600)
        buckets[bucket] = {
            "windows": windows,
            "github": github,
            "bypass": ledger.outcome_count("bypass", widest,
                                           bucket=bucket, now=now),
        }
    drift_core = None
    core_github = buckets["core"]["github"]
    if core_github is not None:
        drift_core = core_github["used"] \
            - ledger.spend("core", 3600, now=now)
    drift_graphql = None
    graphql_github = buckets["graphql"]["github"]
    if graphql_github is not None:
        coarse = graphql_github["used"] \
            - ledger.spend("graphql", 3600, now=now)
        if coarse > 0:
            drift_graphql = coarse
    return {
        "buckets": buckets,
        "drift": {
            "core": drift_core if drift_core is not None
                    and drift_core > 0 else None,
            "core_signed": drift_core,
            "graphql_coarse": drift_graphql,
        },
        "top_actors": [{"actor": actor, "spend": total}
                       for actor, total in
                       ledger.top_actors(now=now)],
        "ungated_errors": ledger.outcome_count(
            "ungated_error", 3600, now=now),
    }


def _append_drift_history(data, now):
    """Append this run's drift figures to $GHG_STATE_DIR/drift.jsonl.

    One core entry on every status run that has a snapshot (signed —
    history survives window rolls), plus a graphql entry, flagged
    coarse, whenever a coarse figure is reported. Best effort: a
    history write must never break `ghg status` itself.
    """
    entries = []
    if data["drift"]["core_signed"] is not None:
        entries.append({"ts": now, "bucket": "core",
                        "drift": data["drift"]["core_signed"]})
    if data["drift"]["graphql_coarse"] is not None:
        entries.append({"ts": now, "bucket": "graphql",
                        "drift": data["drift"]["graphql_coarse"],
                        "coarse": True})
    if not entries:
        return
    try:
        directory = state_dir()
        _ensure_state_dir(directory)
        with open(directory / "drift.jsonl", "a", encoding="utf-8") as fh:
            for entry in entries:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _format_status(data):
    lines = []
    for bucket, info in data["buckets"].items():
        parts = []
        for window in info["windows"]:
            parts.append("spend=%d/%d per %ds in_flight=%d" % (
                window["spend"], window["cap"], window["window_s"],
                window["in_flight"]))
        line = "%s: %s bypass=%d" % (bucket, "; ".join(parts),
                                     info["bypass"])
        if info["github"] is not None:
            line += " github_used=%d github_remaining=%d reset=%d" % (
                info["github"]["used"], info["github"]["remaining"],
                info["github"]["reset"])
        lines.append(line)
    if data["drift"]["core"] is not None:
        lines.append(
            "drift: +%d core calls not through ghg"
            " (includes interactive and connector-path use)"
            % data["drift"]["core"])
    if data["drift"]["graphql_coarse"] is not None:
        lines.append(
            "drift: +%d graphql (coarse, hour-scale only — GitHub"
            " charges points, ghg charges flat per invocation)"
            % data["drift"]["graphql_coarse"])
    if data["top_actors"]:
        lines.append("top actors: " + ", ".join(
            "%s=%d" % (entry["actor"], entry["spend"])
            for entry in data["top_actors"]))
    lines.append("ungated_errors (1h): %d" % data["ungated_errors"])
    return "\n".join(lines)


def _open_ledger():
    """Ledger for the read-mostly verbs; None (after a message) if
    the gateway state itself is broken — exit 70, the shim's code
    for check/status when there is nothing to execute."""
    try:
        return Ledger()
    except Exception as exc:
        print("ghg: gateway state unavailable: %s" % exc,
              file=sys.stderr, flush=True)
        return None


def _reap_housekeeping(ledger):
    """Every verb reaps stale reservations on invocation."""
    try:
        ledger.reap_abandoned()
    except GateBroken as exc:
        print("ghg: gateway state unavailable: %s" % exc,
              file=sys.stderr, flush=True)
        return False
    return True


def cmd_check(args):
    gh_args = list(args.gh_args)
    if gh_args and gh_args[0] == "--":
        gh_args = gh_args[1:]
    if not gh_args:
        print("ghg check: no gh arguments given"
              " (expected `ghg check -- <gh args...>`)",
              file=sys.stderr, flush=True)
        return 2
    ledger = _open_ledger()
    if ledger is None:
        _record_gate_verdict("unavailable")
        return 70
    try:
        if not _reap_housekeeping(ledger):
            _record_gate_verdict("unavailable")
            return 70
        try:
            ledger.snapshot()  # opportunistic refresh + first-use seed
        except Exception:
            pass  # snapshot is failure-tolerant by design
        denial = ledger.fits(classify(gh_args))
        if denial is not None:
            _record_gate_verdict("denied")
            ledger.last_denial = denial
            print(_denial_line(ledger), file=sys.stderr, flush=True)
            return 75
        _record_gate_verdict("allowed")
        print("ghg check: OK — charges fit current headroom")
        return 0
    finally:
        ledger.close()


def cmd_status(args):
    ledger = _open_ledger()
    if ledger is None:
        return 70
    try:
        if not _reap_housekeeping(ledger):
            return 70
        now = int(time.time())
        data = build_status(ledger, now=now)
        _append_drift_history(data, now)
        if args.json:
            print(json.dumps(data, indent=2))
        else:
            print(_format_status(data))
        return 0
    finally:
        ledger.close()


def cmd_prune(args):
    ledger = _open_ledger()
    if ledger is None:
        return 70
    try:
        if not _reap_housekeeping(ledger):
            return 70
        try:
            deleted = ledger.prune()
        except GateBroken as exc:
            print("ghg: gateway state unavailable: %s" % exc,
                  file=sys.stderr, flush=True)
            return 70
        print("ghg prune: deleted %d calls rows older than 30 days"
              % deleted)
        return 0
    finally:
        ledger.close()


# ------------------------------------------------------------------ cli

def _dispatch_traced(verb, args, handler):
    _reset_gate_verdict()
    if _telemetry is None:
        return handler(args)
    explicit = getattr(args, "actor", None)
    with _telemetry.operation(verb, lambda: resolve_actor(explicit)) as op:
        code = handler(args)
        op.finish(code, _recorded_gate_verdict())
        return code


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="ghg", description="ghg — GitHub gateway")
    sub = parser.add_subparsers(dest="verb", required=True)
    watch = sub.add_parser("watch", help="coalesced `gh run` watcher")
    watch.add_argument("--repo", required=True)
    watch.add_argument("--run", required=True)
    watch.add_argument("--interval", type=float, default=None)
    watch.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    run = sub.add_parser("run", help="budget-gated pass-through to gh")
    run.add_argument("--actor", default=None)
    run.add_argument("--wait", type=float, default=0)
    run.add_argument("gh_args", nargs=argparse.REMAINDER)
    check = sub.add_parser(
        "check", help="pre-flight: would these charges fit headroom?")
    check.add_argument("gh_args", nargs=argparse.REMAINDER)
    status = sub.add_parser(
        "status", help="ledger spend vs GitHub truth, drift, actors")
    status.add_argument("--json", action="store_true")
    sub.add_parser("prune", help="delete calls rows older than 30 days")
    args = parser.parse_args(argv)
    if args.verb == "watch":
        return _dispatch_traced("watch", args, cmd_watch)
    if args.verb == "run":
        return _dispatch_traced("run", args, cmd_run)
    if args.verb == "check":
        return _dispatch_traced("check", args, cmd_check)
    if args.verb == "status":
        return cmd_status(args)
    if args.verb == "prune":
        return cmd_prune(args)
    parser.error("unknown verb: %s" % args.verb)
    return 2


if __name__ == "__main__":
    sys.exit(main())
