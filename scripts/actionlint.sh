#!/usr/bin/env bash
# Run the repo-pinned actionlint binary. Fails closed: no PATH fallback.
set -euo pipefail

usage() {
  cat >&2 <<'EOF'
usage: scripts/actionlint.sh [--print-bin | --self-test | --help] [workflow-file ...]
  With no file arguments, lints every file under .github/workflows/.
  ACTIONLINT_ROOT overrides the repository root (used by fixture tests).
EOF
  exit 2
}

fail() {
  echo "actionlint: $*" >&2
  exit 1
}

mode=lint
case "${1:-}" in
--print-bin)
  mode=bin
  shift
  ;;
--self-test)
  mode='test'
  shift
  ;;
--help | -h) usage ;;
esac

root="${ACTIONLINT_ROOT:-$(git -C "$(dirname "$0")/.." rev-parse --show-toplevel 2>/dev/null || true)}"
[ -n "$root" ] || fail "cannot determine repository root (set ACTIONLINT_ROOT)"

os="$(uname -s)"
arch="$(uname -m)"
case "$os:$arch" in
Darwin:arm64) platform=darwin-arm64 ;;
Linux:x86_64 | Linux:amd64) platform=linux-amd64 ;;
*) fail "no pinned actionlint binary for $os/$arch; add one to tools/actionlint/ with a manifest entry" ;;
esac
bin_rel="tools/actionlint/bin/actionlint-$platform"
bin="$root/$bin_rel"
manifest="$root/.github/actionlint-binaries.sha256"

hash_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  else
    shasum -a 256 "$1" | awk '{print $1}'
  fi
}

verify_binary() {
  [ -f "$bin" ] || fail "missing pinned binary $bin_rel"
  [ -x "$bin" ] || fail "pinned binary $bin_rel is not executable"
  [ -f "$manifest" ] || fail "missing manifest $manifest"
  expected="$(grep -E "[[:space:]]+${bin_rel}\$" "$manifest" | awk '{print $1}' || true)"
  [ -n "$expected" ] || fail "no manifest entry for $bin_rel"
  actual="$(hash_of "$bin")"
  [ "$actual" = "$expected" ] || fail "checksum mismatch for $bin_rel (expected $expected, got $actual)"
}

if [ "$mode" = bin ]; then
  verify_binary
  printf '%s\n' "$bin"
  exit 0
fi

if [ "$mode" = test ]; then
  here="$(cd "$(dirname "$0")" && pwd)"
  exec bash "$here/tests/test_actionlint.sh"
fi

verify_binary
files=()
if [ "$#" -gt 0 ]; then
  for f in "$@"; do
    [ -f "$f" ] || fail "workflow file not found: $f"
    files+=("$f")
  done
else
  while IFS= read -r f; do files+=("$f"); done < <(
    find "$root/.github/workflows" -maxdepth 1 -type f \( -name '*.yml' -o -name '*.yaml' \) -print 2>/dev/null | LC_ALL=C sort
  )
fi
[ "${#files[@]}" -gt 0 ] || fail "no workflow files found under $root/.github/workflows"

echo "actionlint: $(basename "$bin") — ${#files[@]} workflow file(s)"
exec "$bin" -no-color "${files[@]}"
