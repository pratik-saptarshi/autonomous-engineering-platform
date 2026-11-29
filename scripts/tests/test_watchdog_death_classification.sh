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

# Portable "set file mtime to an old, known epoch" (well before `date +%s`).
set_old_mtime() { # set_old_mtime FILE
  if touch -t 202001010000.00 "$1" 2>/dev/null; then return 0; fi
  touch "$1"
}
# A far-past accounted epoch so any real mtime is strictly greater.
OLD_EPOCH=1577836800 # 2020-01-01T00:00:00Z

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
echo "$OLD_EPOCH captured" >"$ACCOUNTED_FILE"
: >"$DAEMON_LOG"
set_old_mtime "$DAEMON_LOG"
run_classify && fail "empty newer log wrongly re-captured the death" || ok "empty newer log ignored"

note "non-empty daemon.log appended after accounted IS a death"
setup appended
echo "$OLD_EPOCH captured" >"$ACCOUNTED_FILE"
echo "SENTINEL-AFTER-ACCOUNT" >"$DAEMON_LOG"
set_old_mtime "$DAEMON_LOG"
run_classify && ok "appended non-empty log classifies as unexpected" || fail "appended log missed"

if [ "$FAILURES" -eq 0 ]; then
  echo "test_watchdog_death_classification: ALL PASS"
  exit 0
fi
echo "test_watchdog_death_classification: $FAILURES failure(s)"
exit 1
