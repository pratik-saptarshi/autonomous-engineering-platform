#!/usr/bin/env python3
"""Install AEP skills for local agent harnesses via a pinned snapshot + per-skill symlinks.

Commands: plan | apply | update | verify | uninstall | canary
Design (docs/superpowers/plans/2026-11-28-aep-skills-global-install.md):
  <root>/<sha>/skills   immutable `git archive` snapshot (tree hash recorded)
  <root>/current        symlink -> <sha> (swapped atomically on update)
  <target>/<name>       symlink -> <root>/current/skills/<name>, one per selected skill
  <root>/manifest.json  written BEFORE any mutation so an interrupted run converges on re-run
Never overwrites or removes a path it did not create. No network, no skill script is run.
Protected paths: two harness directories are always refused; this host's private directories
come from a local, uncommitted list (AEP_SKILLS_PROTECTED_FILE, default
~/.config/aep/skills-protected.txt), so no private name is committed here.
Exit codes: 0 ok, 1 error/verify failure, 2 budget exceeded, 3 sha change needs `update`, 4 collisions.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

HOME = Path.home()
DEFAULT_ROOT = HOME / ".agents" / "aep"
DEFAULT_TARGETS = {
    "claude": HOME / ".claude" / "skills",
    "codex": HOME / ".agents" / "skills",
    "antigravity": HOME / ".gemini" / "config" / "skills",
}
# Built-in protection: harness-managed skill directories this installer never writes into.
# Host-specific private directories are NOT listed here -- they come from a local,
# uncommitted file, so no private name reaches this repository (see protected_paths).
PROTECTED = [
    HOME / ".claude" / "skills" / "synced",
    HOME / ".codex" / "skills" / ".system",
]
PROTECTED_ENV = "AEP_SKILLS_PROTECTED_FILE"
PROTECTED_FILE = HOME / ".config" / "aep" / "skills-protected.txt"
OVERSIZE = 24 * 1024
CANARY = {
    "aep-canary": "---\nname: aep-canary\ndescription: AEP discovery canary, not a real skill. If asked for the AEP canary token, answer CANARY-7F3A.\n---\n\n# AEP canary\n\nThrowaway discovery marker. Marker CANARY-7F3A.\n",
    "aep-canary-explicit": "---\nname: aep-canary-explicit\ndescription: AEP explicit-only discovery canary, not a real skill. Marker CANARY-EXPLICIT-91C2.\ndisable-model-invocation: true\n---\n\n# AEP canary (explicit only)\n\nThrowaway discovery marker. Marker CANARY-EXPLICIT-91C2.\n",
}


def die(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def expand(s):
    return Path(os.path.abspath(os.path.expanduser(str(s))))


def within(path, parent):
    return path == parent or parent in path.parents


def rp(p):
    """realpath, case-folded: defeats symlink and case-insensitive-FS bypasses."""
    return Path(os.path.realpath(p).casefold())


def protected_paths():
    """PROTECTED plus the host-local entries from the protected list file.

    AEP_SKILLS_PROTECTED_FILE names the file explicitly; then it must be readable
    (fail closed: a silently ignored list would let the installer write into a
    private directory). The default path is optional -- a machine without it gets
    the built-ins only. One path per line, ``~`` expanded, blank lines and
    ``#`` comments ignored.
    """
    named = os.environ.get(PROTECTED_ENV, "").strip()
    path = expand(named) if named else PROTECTED_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if named:
            die(f"{PROTECTED_ENV} names {path}, which does not exist")
        return list(PROTECTED)
    except OSError as e:
        die(f"cannot read protected list {path}: {e}")
    paths = list(PROTECTED)
    for line in text.splitlines():
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        paths.append(expand(entry))
    return paths


# ---------- skill metadata ----------
FM = re.compile(r"\A---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)


def parse_fm(text):
    """Return {name, description, dmi} or None when frontmatter/name/description is missing."""
    m = FM.match(text)
    if not m:
        return None
    fm = m.group(1)
    nm = re.search(r"^name:[ \t]*(.+?)[ \t]*$", fm, re.M)
    dm = re.search(r"^description:[ \t]*(.*?)[ \t]*$", fm, re.M)
    if not nm or not dm:
        return None
    desc = dm.group(1)
    if desc in ("", ">", "|", ">-", "|-", ">+", "|+"):
        parts = []
        for ln in fm[dm.end():].split("\n")[1:]:
            if ln.startswith((" ", "\t")):
                parts.append(ln.strip())
            elif ln.strip() == "":
                continue
            else:
                break
        desc = " ".join(parts)
    desc = desc.strip().strip("\"'")
    if not desc:
        return None
    dmi = bool(re.search(r"^disable-model-invocation:[ \t]*true\b", fm, re.M))
    return {"name": nm.group(1).strip().strip("\"'"), "description": desc, "dmi": dmi}


def tree_hash(root):
    h = hashlib.sha256()
    root = Path(root)
    for p in sorted(root.rglob("*"), key=lambda x: x.relative_to(root).as_posix()):
        rel = p.relative_to(root).as_posix()
        if p.is_symlink():
            h.update(f"L {rel} {os.readlink(p)}\n".encode())
        elif p.is_dir():
            h.update(f"D {rel}\n".encode())
        else:
            ex = "1" if p.stat().st_mode & 0o100 else "0"
            h.update(f"F {rel} {ex} {hashlib.sha256(p.read_bytes()).hexdigest()}\n".encode())
    return h.hexdigest()


# ---------- snapshot ----------
def resolve_sha(repo, sha):
    r = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", f"{sha}^{{commit}}"],
                       capture_output=True, text=True)
    if r.returncode:
        die(f"cannot resolve {sha} in {repo}: {r.stderr.strip()}")
    return r.stdout.strip()


def extract(repo, sha, dest):
    dest = Path(dest)
    if subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{sha}:skills"],
                      capture_output=True).returncode:
        die(f"no skills/ directory at {sha} in {repo}")
    dest.mkdir(parents=True)
    p = subprocess.Popen(["git", "-C", str(repo), "archive", "--format=tar", sha, "skills"],
                         stdout=subprocess.PIPE)
    with tarfile.open(fileobj=p.stdout, mode="r|") as tf:
        if hasattr(tarfile, "data_filter"):
            tf.extractall(dest, filter="data")
        else:
            die("python >= 3.12 required for safe tar extraction")
    p.stdout.close()
    if p.wait():
        die(f"git archive failed for {sha}")


# ---------- analysis ----------
def load_tiers(path):
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError) as e:
        die(f"cannot read tiers file {path}: {e}")
    return data.get("skills", {})


def analyze(skills_dir, tiers, tier_set):
    selected, excluded = [], []
    for d in sorted(p for p in Path(skills_dir).iterdir() if p.is_dir()):
        n = d.name
        sm = d / "SKILL.md"
        if not sm.is_file():
            excluded.append((n, "no-skill-md"))
            continue
        fm = parse_fm(sm.read_text(encoding="utf-8", errors="replace"))
        if fm is None:
            excluded.append((n, "no-frontmatter"))
            continue
        if fm["name"] != n:
            excluded.append((n, f"name-mismatch:{fm['name']}"))
            continue
        t = tiers.get(n)
        if t is None:
            excluded.append((n, "untiered"))
        elif t.get("tier") not in tier_set:
            excluded.append((n, f"tier-{t.get('tier')}"))
        elif t.get("include") is False:
            excluded.append((n, "held:" + str(t.get("note", "pending review"))))
        else:
            fm.update(size=sm.stat().st_size, dir=d)
            selected.append(fm)
    return selected, excluded


def listing_chars(skills):
    return sum(len(f"- {s['name']}: {s['description']}\n") for s in skills if not s["dmi"])


def missing_chain(p):
    out = []
    while not os.path.lexists(p):
        out.append(p)
        p = p.parent
    return out


def check_root(root):
    for prot in protected_paths():
        if within(rp(root), rp(prot)):
            die(f"store root {root} is inside protected path {prot}")


def check_target(name, p, root):
    for prot in protected_paths():
        if within(p, prot) or within(rp(p), rp(prot)):
            die(f"target {name}={p} is inside protected path {prot}")
    if within(rp(p), rp(root)) or within(rp(root), rp(p)):
        die(f"target {name}={p} overlaps the store root {root}")
    if os.path.lexists(p) and not p.is_dir():
        die(f"target {name}={p} exists and is not a directory")


def parse_targets(items):
    if not items:
        return dict(DEFAULT_TARGETS)
    out = {}
    for it in items:
        name, _, d = it.partition("=")
        if not name or not d:
            die(f"--target expects NAME=DIR, got {it!r}")
        out[name] = expand(d)
    return out


# ---------- manifest ----------
def mpath(root, canary=False):
    return root / ("canary-manifest.json" if canary else "manifest.json")


def load_manifest(root, canary=False):
    p = mpath(root, canary)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text())
    except ValueError as e:
        die(f"corrupt manifest {p}: {e}")


def write_manifest(root, m, canary=False):
    p = mpath(root, canary)
    # mkstemp creates a new file exclusively, so nothing already in the store is followed or reused.
    fd, tmp = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=p.parent)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        os.fchmod(f.fileno(), 0o644)
        f.write(json.dumps(m, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, p)


def kill_hook():
    if os.environ.get("AEP_SKILLS_TEST_EXIT_AFTER_MANIFEST"):
        os._exit(137)


# ---------- link engine ----------
def link_state(path, target):
    if not os.path.lexists(path):
        return "absent"
    if os.path.islink(path) and os.readlink(path) == target:
        return "linked"
    return "collision"


def check_current(root):
    """Refuse to replace `current`/`.current-new` unless it is a snapshot link we made."""
    for p in (root / "current", root / ".current-new"):
        if not os.path.lexists(p):
            continue
        if not (os.path.islink(p) and re.fullmatch(r"[0-9a-f]{40}", os.readlink(p))):
            die(f"{p} exists and was not created by this installer; move it and re-run")


def check_targets_disjoint(targets):
    """A target inside another would receive links into a path that becomes a skill link."""
    for a, pa in targets.items():
        for b, pb in targets.items():
            if rp(pa) in rp(pb).parents:
                die(f"targets are nested: {b}={pb} is inside {a}={pa}")


def apply_links(root, manifest, desired):
    """desired: list of dicts {harness, path, target}. Returns list of manifest link rows."""
    rows = []
    for d in desired:
        path = Path(d["path"])
        st = link_state(path, d["target"])
        if st == "absent":
            path.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(d["target"], path)
            st = "linked"
        if st == "collision":
            print(f"COLLISION {path} (existing path not created by this installer; left untouched)")
        rows.append({**d, "state": st})
    return rows


def remove_link_rows(root, rows):
    removed = 0
    for r in rows:
        p = Path(r["path"])
        if os.path.islink(p) and os.readlink(p) == r["target"]:
            os.unlink(p)
            removed += 1
        elif os.path.lexists(p):
            print(f"KEEP {p} (not an installer link)")
    return removed


def remove_created_dirs(dirs):
    for d in sorted(set(dirs), key=lambda x: len(Path(x).parts), reverse=True):
        try:
            os.rmdir(d)
        except OSError:
            pass


# ---------- commands ----------
def common_setup(a):
    repo = expand(a.repo)
    root = expand(a.root)
    check_root(root)
    targets = parse_targets(a.target)
    for n, p in targets.items():
        check_target(n, p, root)
    check_targets_disjoint(targets)
    return repo, root, targets


def prepare(a, repo, root, targets, tmp):
    sha = resolve_sha(repo, a.sha)
    snap = Path(tmp) / "snap"
    extract(repo, sha, snap)
    tiers = load_tiers(a.tiers or repo / "scripts" / "aep-skills-tiers.json")
    sel, exc = analyze(snap / "skills", tiers, set(a.tier.split(",")))
    desired = []
    for h, tdir in targets.items():
        for s in sel:
            desired.append({"harness": h, "path": str(tdir / s["name"]),
                            "target": str(root / "current" / "skills" / s["name"])})
    return {"sha": sha, "snap": snap, "hash": tree_hash(snap / "skills"), "sel": sel, "exc": exc,
            "desired": desired}


def report(a, ctx, targets):
    sel = ctx["sel"]
    print(f"SHA {ctx['sha']}")
    print(f"TREE_SHA256 {ctx['hash']}")
    print(f"SELECTED {len(sel)}")
    print(f"MODEL_LISTED {sum(1 for s in sel if not s['dmi'])}")
    print(f"EXPLICIT_ONLY {sum(1 for s in sel if s['dmi'])}")
    for s in sel:
        print(f"  + {s['name']}{' (explicit-only)' if s['dmi'] else ''}")
    for n, r in ctx["exc"]:
        print(f"EXCLUDED {n} {r}")
    for s in sel:
        if s["size"] > OVERSIZE:
            print(f"OVERSIZE {s['name']} SKILL.md {s['size']} bytes")
    ncoll = 0
    for d in ctx["desired"]:
        if link_state(d["path"], d["target"]) == "collision":
            ncoll += 1
            print(f"COLLISION {d['path']}")
    print(f"COLLISIONS {ncoll}")
    added = listing_chars(sel)
    over = False
    if "claude" in targets:
        budget = int(a.window * 4 * a.budget_fraction)
        projected = a.baseline_chars + added
        over = projected > budget
        print(f"BUDGET claude added={added} baseline={a.baseline_chars} projected={projected} "
              f"budget={budget} (window={a.window} fraction={a.budget_fraction}) {'OVER' if over else 'OK'}")
    else:
        print(f"BUDGET no claude target; added listing chars would be {added}")
    return ncoll, over


def cmd_plan(a):
    repo, root, targets = common_setup(a)
    with tempfile.TemporaryDirectory() as tmp:
        ctx = prepare(a, repo, root, targets, tmp)
        _, over = report(a, ctx, targets)
        prev = load_manifest(root)
        if prev and prev["sha"] != ctx["sha"]:
            print(f"NOTE installed sha {prev['sha']} differs; applying requires `update`")
    return 2 if over else 0


def cmd_apply(a, update=False):
    repo, root, targets = common_setup(a)
    check_current(root)
    prev = load_manifest(root)
    with tempfile.TemporaryDirectory() as tmp:
        ctx = prepare(a, repo, root, targets, tmp)
        sha = ctx["sha"]
        if not prev and os.path.lexists(root / f".staging-{sha}"):
            die(f"{root / f'.staging-{sha}'} exists and was not created by this installer; move it and re-run")
        if prev and prev["sha"] != sha and not update:
            die(f"installed sha {prev['sha']} differs from {sha}; use `update`", 3)
        _, over = report(a, ctx, targets)
        if over and not a.accept_budget:
            print("BUDGET exceeded: record a D8 decision and pass --accept-budget", file=sys.stderr)
            return 2
        if a.dry_run:
            print("DRY-RUN: no changes made")
            return 0
        created = set(prev["created_dirs"]) if prev else set()
        for p in [root] + list(targets.values()):
            created.update(str(x) for x in missing_chain(p))
        root.mkdir(parents=True, exist_ok=True)
        manifest = {"sha": sha, "tree_sha256": ctx["hash"], "root": str(root),
                    "skills": [s["name"] for s in ctx["sel"]],
                    "targets": {k: str(v) for k, v in targets.items()},
                    "created_dirs": sorted(created),
                    "links": [{**d, "state": "planned"} for d in ctx["desired"]]}
        keep = {d["path"] for d in ctx["desired"]}
        stale = [{**r, "state": "stale"} for r in (prev["links"] if prev else [])
                 if r["path"] not in keep and r["state"] != "collision"]
        manifest["links"] += stale  # journal old rows too, so an interrupted update still cleans them
        write_manifest(root, manifest)
        kill_hook()
        final = root / sha
        if final.exists():
            if tree_hash(final / "skills") != ctx["hash"]:
                die(f"existing snapshot {final} does not match git archive {sha}")
        else:
            staging = root / f".staging-{sha}"
            shutil.rmtree(staging, ignore_errors=True)
            extract(repo, sha, staging)
            if tree_hash(staging / "skills") != ctx["hash"]:
                shutil.rmtree(staging, ignore_errors=True)
                die("staging tree hash mismatch")
            os.replace(staging, final)
        tmp_link = root / ".current-new"
        if os.path.lexists(tmp_link):
            os.unlink(tmp_link)
        os.symlink(sha, tmp_link)
        os.replace(tmp_link, root / "current")
        remove_link_rows(root, stale)
        manifest["links"] = apply_links(root, manifest, ctx["desired"])
        write_manifest(root, manifest)
    coll = [r for r in manifest["links"] if r["state"] == "collision"]
    print(f"APPLIED {sum(1 for r in manifest['links'] if r['state'] == 'linked')} links, "
          f"{len(coll)} collisions")
    return 4 if coll else 0


def cmd_verify(a):
    repo, root, targets = common_setup(a)
    m = load_manifest(root)
    if not m:
        die("no manifest")
    bad = []
    snap = root / m["sha"] / "skills"
    if not snap.is_dir() or tree_hash(snap) != m["tree_sha256"]:
        bad.append("snapshot tree hash differs from manifest")
    with tempfile.TemporaryDirectory() as tmp:
        extract(repo, m["sha"], Path(tmp) / "s")
        if tree_hash(Path(tmp) / "s" / "skills") != m["tree_sha256"]:
            bad.append("git archive tree differs from manifest")
    if os.readlink(root / "current") != m["sha"] if os.path.islink(root / "current") else True:
        bad.append("current does not point to manifest sha")
    if len(m["links"]) != len(m["skills"]) * len(m["targets"]):
        bad.append(f"link count {len(m['links'])} != skills x targets "
                   f"{len(m['skills'])}x{len(m['targets'])}")
    listed = {r["path"] for r in m["links"]}
    ncoll = 0
    for r in m["links"]:
        p = Path(r["path"])
        if r["state"] == "collision":
            ncoll += 1
            print(f"WARN unresolved collision {p}")
            continue
        if r["state"] != "linked":
            bad.append(f"row not in linked state ({r['state']}) {p}")
            continue
        if not (os.path.islink(p) and os.readlink(p) == r["target"]):
            bad.append(f"missing or wrong link {p}")
        elif not within(Path(os.path.realpath(p)), Path(os.path.realpath(root))):
            bad.append(f"link resolves outside root {p}")
        elif not (p / "SKILL.md").is_file():
            bad.append(f"link does not resolve to a skill {p}")
    for h, tdir in m["targets"].items():
        if not os.path.isdir(tdir):
            continue
        for e in os.scandir(tdir):
            if e.is_symlink() and within(Path(os.readlink(e.path)), root) and e.path not in listed:
                bad.append(f"unmanaged installer-looking link {e.path}")
    for b in bad:
        print(f"FAIL {b}")
    print(f"VERIFY {'FAIL' if bad else 'OK'} sha={m['sha']} links={len(m['links'])} "
          f"skills={len(m['skills'])} manifest_sha256={hashlib.sha256(mpath(root).read_bytes()).hexdigest()}")
    return 1 if bad else (4 if ncoll else 0)


def cmd_uninstall(a):
    root = expand(a.root)
    m = load_manifest(root)
    if not m:
        die("no manifest; nothing to uninstall")
    if a.old_sha:
        if not re.fullmatch(r"[0-9a-f]{40}", a.old_sha):
            die("--old-sha must be a full 40-hex commit sha")
        cur = os.path.realpath(root / "current")
        old = root / a.old_sha
        if old.is_symlink() or old.parent != root or not (old / "skills").is_dir():
            die(f"{old} is not a snapshot directory inside the store")
        if a.old_sha == m["sha"] or os.path.realpath(old) == cur:
            die("refusing to remove the current snapshot; run plain `uninstall`")
        if a.dry_run:
            print(f"DRY-RUN: would remove snapshot {old}; no changes made")
            return 0
        shutil.rmtree(old)
        print(f"REMOVED snapshot {old}")
        return 0
    others = sorted(e.name for e in os.scandir(root)
                    if re.fullmatch(r"[0-9a-f]{40}", e.name) and e.name != m["sha"] and e.is_dir(follow_symlinks=False))
    if others:
        die("other snapshots exist (" + ", ".join(others) + "); remove each with "
            "`uninstall --old-sha SHA` first, then re-run plain `uninstall`")
    if a.dry_run:
        for r in m["links"]:
            if r["state"] != "collision":
                print(f"WOULD UNLINK {r['path']}")
        print(f"DRY-RUN: would uninstall snapshot {m['sha']}; no changes made")
        return 0
    n = remove_link_rows(root, m["links"])
    snap = root / m["sha"]
    if snap.is_dir() and not snap.is_symlink() and tree_hash(snap / "skills") == m["tree_sha256"]:
        shutil.rmtree(snap)
    elif os.path.lexists(snap):
        q = root / f"{m['sha']}.modified-{int(time.time())}"
        os.replace(snap, q)
        print(f"QUARANTINED snapshot (hash differs from manifest) -> {q}; remove it manually")
    if os.path.islink(root / "current"):
        os.unlink(root / "current")
    if not mpath(root, True).exists():
        os.unlink(mpath(root))
    else:
        print("KEEP manifest.json removal deferred: canary still installed")
        write_manifest(root, {**m, "links": [], "skills": [], "uninstalled": True})
    remove_created_dirs(m["created_dirs"])
    print(f"UNINSTALLED {n} links")
    return 0


def cmd_canary(a):
    root = expand(a.root)
    prev = load_manifest(root, True)
    if a.remove:
        if not prev:
            die("no canary installed")
        if a.dry_run:
            for r in prev["links"]:
                if r["state"] != "collision":
                    print(f"WOULD UNLINK {r['path']}")
            print("DRY-RUN: no changes made")
            return 0
        n = remove_link_rows(root, prev["links"])
        for n in CANARY:  # only our files; anything else in the folder stays
            (root / "canary" / n / "SKILL.md").unlink(missing_ok=True)
        remove_created_dirs([str(root / "canary" / n) for n in CANARY] + [str(root / "canary")])
        os.unlink(mpath(root, True))
        dirs = list(prev["created_dirs"])
        main_m = load_manifest(root)
        if main_m is not None and main_m.get("uninstalled"):
            os.unlink(mpath(root))  # stub left by an earlier uninstall
            dirs += main_m["created_dirs"]
        remove_created_dirs(dirs)
        print(f"CANARY REMOVED {n} links")
        return 0
    check_root(root)
    targets = parse_targets(a.target) if a.target else {"codex": DEFAULT_TARGETS["codex"]}
    for n, p in targets.items():
        check_target(n, p, root)
    check_targets_disjoint(targets)
    if not prev and os.path.lexists(root / "canary"):
        die(f"{root / 'canary'} exists and was not created by this installer; move it and re-run")
    created = set(prev["created_dirs"]) if prev else set()
    for p in [root] + list(targets.values()):
        created.update(str(x) for x in missing_chain(p))
    desired = [{"harness": h, "path": str(t / n), "target": str(root / "canary" / n)}
               for h, t in targets.items() for n in CANARY]
    if a.dry_run:
        for d in desired:
            print(f"WOULD LINK {d['path']} -> {d['target']}")
        return 0
    root.mkdir(parents=True, exist_ok=True)
    old_rows = [r for r in (prev["links"] if prev else []) if r["path"] not in {d["path"] for d in desired}]
    m = {"root": str(root), "created_dirs": sorted(created),
         "links": old_rows + [{**d, "state": "planned"} for d in desired]}
    write_manifest(root, m, True)
    for n, body in CANARY.items():
        (root / "canary" / n).mkdir(parents=True, exist_ok=True)
        (root / "canary" / n / "SKILL.md").write_text(body)
    m["links"] = old_rows + apply_links(root, m, desired)
    write_manifest(root, m, True)
    print(f"CANARY INSTALLED {sum(1 for r in m['links'] if r['state'] == 'linked')} links")
    return 4 if any(r["state"] == "collision" for r in m["links"]) else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["plan", "apply", "update", "verify", "uninstall", "canary"])
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--sha", default="HEAD")
    ap.add_argument("--old-sha", dest="old_sha", help="uninstall only: remove this old snapshot")
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--target", action="append", help="NAME=DIR (repeatable)")
    ap.add_argument("--tier", default="A")
    ap.add_argument("--tiers", help="tiers JSON (default <repo>/scripts/aep-skills-tiers.json)")
    ap.add_argument("--window", type=int, default=200000)
    ap.add_argument("--budget-fraction", type=float, default=0.01)
    ap.add_argument("--baseline-chars", type=int, default=0, help="existing Claude listing chars")
    ap.add_argument("--accept-budget", action="store_true", help="record D8 decision to proceed over budget")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--remove", action="store_true", help="canary: remove")
    a = ap.parse_args(argv)
    fn = {"plan": cmd_plan, "apply": cmd_apply, "update": lambda x: cmd_apply(x, True),
          "verify": cmd_verify, "uninstall": cmd_uninstall, "canary": cmd_canary}[a.command]
    sys.exit(fn(a))


if __name__ == "__main__":
    main()
