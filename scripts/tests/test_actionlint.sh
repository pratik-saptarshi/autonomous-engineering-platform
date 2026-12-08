#!/usr/bin/env bash
# Fixture tests for scripts/actionlint.sh — pinned binary, fail-closed checks.
set -uo pipefail

HERE="$(cd "$(dirname "$0")/../.." && pwd)"
WRAPPER="$HERE/scripts/actionlint.sh"
SB="$(mktemp -d "${TMPDIR:-/tmp}/test-actionlint.XXXXXX")"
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
check_not() {
  local desc="$1"
  shift
  if "$@" >/dev/null 2>&1; then fail "$desc"; else ok "$desc"; fi
}

platform() {
  local os arch
  os="$(uname -s)"
  arch="$(uname -m)"
  case "$os:$arch" in
  Darwin:arm64) printf 'darwin-arm64' ;;
  Linux:x86_64 | Linux:amd64) printf 'linux-amd64' ;;
  *) return 1 ;;
  esac
}

p="$(platform)" || {
  echo "SKIP: unsupported platform for actionlint fixtures"
  exit 0
}
ROOT="$SB/root"
mkdir -p "$ROOT/.github/workflows" "$ROOT/tools/actionlint/bin"
cp "$HERE/.github/actionlint-binaries.sha256" "$ROOT/.github/actionlint-binaries.sha256"
bin="tools/actionlint/bin/actionlint-$p"
cp "$HERE/$bin" "$ROOT/$bin"
chmod +x "$ROOT/$bin"

cat >"$ROOT/.github/workflows/valid.yml" <<'EOF'
name: Valid
on: push
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - run: echo ok
EOF
cat >"$SB/invalid.yml" <<'EOF'
name: Invalid
on: push
jobs:
  check:
    runs-on: [
EOF

note "wrapper resolves and verifies the pinned binary"
check "print-bin returns the vendored path" \
  env ACTIONLINT_ROOT="$ROOT" bash "$WRAPPER" --print-bin
check "clean workflow set passes with no file arguments" \
  env ACTIONLINT_ROOT="$ROOT" bash "$WRAPPER"
check "explicit valid file passes" \
  env ACTIONLINT_ROOT="$ROOT" bash "$WRAPPER" "$ROOT/.github/workflows/valid.yml"
check_not "invalid workflow fails" \
  env ACTIONLINT_ROOT="$ROOT" bash "$WRAPPER" "$SB/invalid.yml"

note "fail-closed on a tampered or missing binary"
printf '\x00' | dd of="$ROOT/$bin" bs=1 seek=0 conv=notrunc status=none
check_not "checksum mismatch is refused" \
  env ACTIONLINT_ROOT="$ROOT" bash "$WRAPPER"
rm -f "$ROOT/$bin"
check_not "missing binary is refused" \
  env ACTIONLINT_ROOT="$ROOT" bash "$WRAPPER"

if [ "$FAILURES" -eq 0 ]; then
  echo "test_actionlint: ALL PASS (sandbox $SB)"
  exit 0
fi
echo "test_actionlint: $FAILURES failure(s) (sandbox kept at $SB)"
exit 1
