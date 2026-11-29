#!/usr/bin/env bash
# Focused unit tests for ops/bin/watchdog-backup.sh death classification.
# Extracts the two pure functions into a sourced library (no daemon, no
# signal) and drives them against fixture state — no PID-namespace needed.
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SCRIPT="$ROOT/ops/bin/watchdog-backup.sh"
SB="$(mktemp -d "${TMPDIR:-/tmp}/test-wd-classify.XXXXXX")"
trap 'rm -rf "$SB"' EXIT
FAILURES=0

note() { echo "# $*"; }
ok() { echo "ok - $*"; }
fail() {
  echo "FAIL - $*"
  FAILURES=$((FAILURES + 1))
}
check() {
  local desc="$1"
  shift
  if "$@" >/dev/null 2>&1; then ok "$desc"; else fail "$desc"; fi
}

# Set a file's mtime to a known epoch portably across GNU (Linux CI) and BSD
# (macOS) touch. `touch -d @N` is GNU; BSD needs `-t` with a UTC calendar time.
set_mtime_epoch() { # set_mtime_epoch FILE EPOCH
  local file="$1" epoch="$2" utc
  if touch -d "@$epoch" "$file" 2>/dev/null; then return 0; fi
  utc="$(date -u -r "$epoch" '+%Y%m%d%H%M.%S' 2>/dev/null)" || return 1
  touch -t "$utc" "$file"
}
# Read a file's mtime as an epoch, portably.
mtime_epoch() { # mtime_epoch FILE
  stat -c %Y "$1" 2>/dev/null || stat -f %m "$1"
}
# Fixed timestamps: accounted is far in the past; the log is 100s newer. The
# "newer log" cases stay strictly greater on every platform/timezone.
ACCOUNTED_EPOCH=1577836800 # 2020-01-01T00:00:00Z
NEWER_EPOCH=$((ACCOUNTED_EPOCH + 100))

{
  sed -n '/^mark_down_accounted()/,/^}/p' "$SCRIPT"
  sed -n '/^daemon_died_unexpectedly()/,/^}/p' "$SCRIPT"
} >"$SB/lib.sh"

NS=""
setup() {
  NS="$SB/$1"
  mkdir -p "$NS"
  SEEN_UP_FILE="$NS/.daemon-seen-up"
  ACCOUNTED_FILE="$NS/.daemon-down-accounted"
  LAST_USE_FILE="$NS/.last-daemon-use"
  DAEMON_LOG="$NS/daemon.log"
  export SEEN_UP_FILE ACCOUNTED_FILE LAST_USE_FILE DAEMON_LOG
  # shellcheck disable=SC2329 # invoked indirectly by the sourced lib
  log() { :; }
  export -f log 2>/dev/null || true
}

run_classify() ( # run the sourced function in a subshell with fixture vars
  # shellcheck disable=SC1090,SC1091 # generated fixture library
  source "$SB/lib.sh"
  daemon_died_unexpectedly
)

note "no history: first run never guesses"
setup baseline
run_classify && fail "bootstrap counts as unexpected" || ok "bootstrap is not unexpected"
check "bootstrap wrote an accounted marker" test -f "$ACCOUNTED_FILE"

note "SEEN_UP: a daemon seen up then down is unexpected"
setup seenup
echo x >"$SEEN_UP_FILE"
run_classify && ok "SEEN_UP classifies as unexpected" || fail "SEEN_UP missed"

note "client use after accounted stop is unexpected"
setup clientuse
echo "$(($(date +%s) + 5))" >"$LAST_USE_FILE"
echo "$(($(date +%s) - 5)) intentional" >"$ACCOUNTED_FILE"
run_classify && ok "newer last_use classifies as unexpected" || fail "newer last_use missed"

note "empty daemon.log with newer mtime is NOT a death (whole-second race regression)"
setup emptynewer
echo "$ACCOUNTED_EPOCH captured" >"$ACCOUNTED_FILE"
: >"$DAEMON_LOG"
set_mtime_epoch "$DAEMON_LOG" "$NEWER_EPOCH"
check "empty-log fixture mtime is strictly newer than accounted" \
  test "$(mtime_epoch "$DAEMON_LOG")" -gt "$ACCOUNTED_EPOCH"
run_classify && fail "empty newer log wrongly re-captured the death" || ok "empty newer log ignored"

note "non-empty daemon.log appended after accounted IS a death"
setup appended
echo "$ACCOUNTED_EPOCH captured" >"$ACCOUNTED_FILE"
echo "SENTINEL-AFTER-ACCOUNT" >"$DAEMON_LOG"
set_mtime_epoch "$DAEMON_LOG" "$NEWER_EPOCH"
check "appended-log fixture mtime is strictly newer than accounted" \
  test "$(mtime_epoch "$DAEMON_LOG")" -gt "$ACCOUNTED_EPOCH"
run_classify && ok "appended non-empty log classifies as unexpected" || fail "appended log missed"

if [ "$FAILURES" -eq 0 ]; then
  echo "test_watchdog_death_classification: ALL PASS"
  exit 0
fi
echo "test_watchdog_death_classification: $FAILURES failure(s)"
exit 1
