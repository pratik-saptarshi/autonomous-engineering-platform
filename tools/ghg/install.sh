#!/bin/sh
# ghg installer: make this checkout's shim the standard `ghg` on PATH.
#
# The gateway is one file (`ghg.py`) behind one shim (`bin/ghg`). The
# standard install is a symlink from a PATH directory to that shim --
# never a wrapper script, which drifts: a wrapper that pins
# GHG_REAL_GH, for example, hides whether the shim's own discovery
# works and breaks silently when the interpreter or paths change.
#
# Usage:
#   tools/ghg/install.sh [--bin-dir DIR] [--force] [--allow-worktree]
#   tools/ghg/install.sh --check [--bin-dir DIR]
#   tools/ghg/install.sh --self-test
set -eu

say() { printf '%s\n' "$*"; }
die() {
  printf 'ghg-install: %s\n' "$*" >&2
  exit 1
}

# Print a path with every symlink resolved; the shim does the same for
# $0, so both sides compare the same spelling.
resolve() {
  _p=$1
  _n=0
  while [ -L "$_p" ]; do
    _n=$((_n + 1))
    [ "$_n" -le 40 ] || return 1
    _l=$(readlink "$_p") || return 1
    case $_l in
    /*) _p=$_l ;;
    *) _p=$(dirname -- "$_p")/$_l ;;
    esac
  done
  _d=$(dirname -- "$_p")
  _b=$(basename -- "$_p")
  # shellcheck disable=SC1007
  _d=$(CDPATH= cd -- "$_d" 2>/dev/null && pwd -P) || return 1
  printf '%s/%s\n' "$_d" "$_b"
}

on_path() {
  case ":${PATH:-}:" in
  *":$1:"*) return 0 ;;
  esac
  return 1
}

# A link created from a linked worktree rots when that worktree is
# removed, which is the failure this installer exists to prevent.
in_linked_worktree() {
  command -v git >/dev/null 2>&1 || return 1
  _gd=$(git -C "$ROOT" rev-parse --absolute-git-dir 2>/dev/null) || return 1
  _common=$(git -C "$ROOT" rev-parse --git-common-dir 2>/dev/null) || return 1
  case $_common in
  /*) ;;
  *) _common=$ROOT/$_common ;;
  esac
  # shellcheck disable=SC1007
  _common=$(CDPATH= cd -- "$(dirname -- "$_common")" 2>/dev/null && pwd -P)/$(basename -- "$_common") || return 1
  [ "$_gd" = "$_common" ] && return 1
  return 0
}

default_bin_dir() {
  if [ -n "${GHG_BIN_DIR:-}" ]; then
    printf '%s\n' "$GHG_BIN_DIR"
    return 0
  fi
  _home=${HOME:-}
  [ -n "$_home" ] || die "HOME is not set; pass --bin-dir DIR"

  # Walk PATH in order: installing into an earlier directory than the
  # one being searched would let a stale ghg shadow the new link.
  _rest=${PATH:-}
  while [ -n "$_rest" ]; do
    case $_rest in
    *:*)
      _entry=${_rest%%:*}
      _rest=${_rest#*:}
      ;;
    *)
      _entry=$_rest
      _rest=
      ;;
    esac
    case $_entry in
    "$_home/.local/bin" | "$_home/go/bin")
      printf '%s\n' "$_entry"
      return 0
      ;;
    esac
  done
  printf '%s\n' "$_home/.local/bin"
}

usage() {
  # Every leading comment line, excluding the shebang; stop at code.
  awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"
}

self_test() {
  _tmp=$(mktemp -d "${TMPDIR:-/tmp}/ghg-install.XXXXXX")
  _bin=$_tmp/bin
  _wt=
  trap 'if [ -n "$_wt" ]; then git -C "$ROOT" worktree remove --force "$_wt" >/dev/null 2>&1 || true; fi; rm -rf "$_tmp"' EXIT INT TERM

  sh "$SELF" --allow-worktree --bin-dir "$_bin" >/dev/null || die "self-test: install failed"
  [ -L "$_bin/ghg" ] || die "self-test: no symlink created"
  sh "$SELF" --check --bin-dir "$_bin" >/dev/null || die "self-test: check failed"
  sh "$SELF" --allow-worktree --bin-dir "$_bin" >/dev/null || die "self-test: not idempotent"

  rm "$_bin/ghg"
  printf 'stale wrapper\n' >"$_bin/ghg"
  if sh "$SELF" --allow-worktree --bin-dir "$_bin" >/dev/null 2>&1; then
    die "self-test: replaced a regular file without --force"
  fi
  sh "$SELF" --allow-worktree --bin-dir "$_bin" --force >/dev/null || die "self-test: --force failed"
  ls "$_bin"/ghg.bak.* >/dev/null 2>&1 || die "self-test: no backup kept"
  [ -L "$_bin/ghg" ] || die "self-test: --force did not install the symlink"

  # The default directory is the first candidate on PATH, not a fixed
  # preference: an earlier PATH entry would otherwise shadow the link.
  _home=$_tmp/home
  mkdir -p "$_home/go/bin" "$_home/.local/bin"
  HOME=$_home PATH="$_home/go/bin:$_home/.local/bin:$PATH" \
    sh "$SELF" --allow-worktree >/dev/null || die "self-test: default-dir install failed"
  [ -L "$_home/go/bin/ghg" ] || die "self-test: go/bin was first on PATH but not chosen"
  [ ! -e "$_home/.local/bin/ghg" ] || die "self-test: installed into a shadowed directory"

  rm -f "$_home/go/bin/ghg"
  HOME=$_home PATH="$_home/.local/bin:$_home/go/bin:$PATH" \
    sh "$SELF" --allow-worktree >/dev/null || die "self-test: second default-dir install failed"
  [ -L "$_home/.local/bin/ghg" ] || die "self-test: .local/bin was first on PATH but not chosen"

  # The promise is a bare `ghg` on PATH, not an absolute link that
  # works: resolve through PATH the way a caller will.
  _out=$(HOME=$_home PATH="$_home/.local/bin:$PATH" ghg --help 2>&1) ||
    die "self-test: bare ghg failed on PATH"
  case $_out in
  *"usage: ghg"*) ;;
  *) die "self-test: bare ghg did not run the gate" ;;
  esac

  # Negative control: --check must reject a regular file, not just
  # accept whatever resolves.
  mkdir -p "$_tmp/other"
  printf '#!/bin/sh\nexit 0\n' >"$_tmp/other/ghg"
  chmod +x "$_tmp/other/ghg"
  if sh "$SELF" --check --bin-dir "$_tmp/other" >/dev/null 2>&1; then
    die "self-test: --check accepted a regular file"
  fi

  if command -v git >/dev/null 2>&1 && git -C "$ROOT" rev-parse --verify HEAD >/dev/null 2>&1; then
    _wt=$_tmp/wt
    git -C "$ROOT" worktree add --detach --quiet "$_wt" HEAD ||
      die "self-test: cannot create a linked worktree"
    if sh "$_wt/tools/ghg/install.sh" --bin-dir "$_tmp/wtbin" >/dev/null 2>&1; then
      die "self-test: installed a link from a linked worktree"
    fi
    sh "$_wt/tools/ghg/install.sh" --bin-dir "$_tmp/wtbin" --allow-worktree >/dev/null ||
      die "self-test: --allow-worktree failed"
    git -C "$ROOT" worktree remove --force "$_wt" >/dev/null 2>&1 || true
    _wt=
  fi

  say "ghg-install self-test: OK"
  return 0
}

MODE=install
FORCE=0
ALLOW_WORKTREE=0
BIN_DIR=
while [ $# -gt 0 ]; do
  case $1 in
  --check) MODE=check ;;
  --self-test) MODE=self-test ;;
  --force) FORCE=1 ;;
  --allow-worktree) ALLOW_WORKTREE=1 ;;
  --bin-dir)
    [ $# -ge 2 ] || die "--bin-dir needs a directory"
    BIN_DIR=$2
    shift
    ;;
  -h | --help)
    usage
    exit 0
    ;;
  *)
    die "unknown argument: $1 (see --help)"
    ;;
  esac
  shift
done

SELF=$(resolve "$0") || die "cannot resolve $0"
# shellcheck disable=SC1007 # empty-assignment idiom: cd must not search $CDPATH
ROOT=$(CDPATH= cd -- "$(dirname -- "$SELF")/../.." && pwd -P) || die "cannot locate the repository"
SHIM=$ROOT/tools/ghg/bin/ghg
GHG_PY=$ROOT/tools/ghg/ghg.py
[ -f "$SHIM" ] || die "not inside an AEP checkout: $SHIM is missing"
[ -f "$GHG_PY" ] || die "not inside an AEP checkout: $GHG_PY is missing"
SHIM_REAL=$(resolve "$SHIM") || die "cannot resolve $SHIM"

if [ "$MODE" = self-test ]; then
  self_test
  exit 0
fi

if [ "$MODE" != check ] && [ "$ALLOW_WORKTREE" -eq 0 ] && in_linked_worktree; then
  die "$ROOT is a linked worktree: a link here rots when the worktree is removed. Run the main checkout's install.sh, or pass --allow-worktree"
fi

[ -n "$BIN_DIR" ] || BIN_DIR=$(default_bin_dir)
LINK=$BIN_DIR/ghg

if [ "$MODE" = check ]; then
  [ -L "$LINK" ] || die "$LINK is not a symlink (a wrapper script drifts; install the shim)"
  LINK_REAL=$(resolve "$LINK") || die "cannot resolve $LINK"
  [ "$LINK_REAL" = "$SHIM_REAL" ] || die "$LINK points at $LINK_REAL, not $SHIM_REAL"
  "$LINK" --help >/dev/null 2>&1 || die "$LINK --help failed"
  say "OK: $LINK -> $SHIM"
  exit 0
fi

mkdir -p "$BIN_DIR" || die "cannot create $BIN_DIR"

if [ -L "$LINK" ]; then
  CURRENT=$(resolve "$LINK" 2>/dev/null || true)
  if [ "$CURRENT" = "$SHIM_REAL" ]; then
    say "already installed: $LINK -> $SHIM"
  else
    ln -s "$SHIM" "$LINK.tmp.$$"
    mv -f "$LINK.tmp.$$" "$LINK"
    say "relinked: $LINK -> $SHIM (was $CURRENT)"
  fi
elif [ -e "$LINK" ]; then
  [ "$FORCE" -eq 1 ] || die "$LINK exists and is not a symlink; move it aside or re-run with --force"
  BACKUP=$LINK.bak.$(date +%Y%m%d%H%M%S).$$
  mv "$LINK" "$BACKUP"
  say "backed up: $BACKUP"
  ln -s "$SHIM" "$LINK"
  say "installed: $LINK -> $SHIM"
else
  ln -s "$SHIM" "$LINK.tmp.$$"
  mv -f "$LINK.tmp.$$" "$LINK"
  say "installed: $LINK -> $SHIM"
fi

"$LINK" --help >/dev/null 2>&1 || die "$LINK does not run; inspect $SHIM"
if ! on_path "$BIN_DIR"; then
  say "note: $BIN_DIR is not on PATH; add it before relying on a bare 'ghg'"
fi
