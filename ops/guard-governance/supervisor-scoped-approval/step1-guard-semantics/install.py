#!/usr/bin/env python3
"""Install the scoped guard-config approval into the live supervisor chain.

Default: build + test the whole chain in ./stage (no live file touched).
--install: back up, then replace supervisor, dispatcher, agent-safe, playbook (+sidecar).
Order of pins: supervisor hash -> dispatcher HASHES[V3] and agent-safe; dispatcher hash -> agent-safe;
agent-safe hash -> playbook.
"""
import hashlib, json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

HOME = Path.home()
HERE = Path(__file__).resolve().parent
STAGE = HERE / "stage"
TOOLS = Path("{{TOOLS_DIR}}")
F_SUP = TOOLS / "cargo-supervisor-v3.4.1-runtime-candidate"
F_DISP = TOOLS / "cargo-dispatcher-v2/cargo"
F_AS = HOME / ".local/bin/agent-safe"
ENG = HOME / ".config/engineering"
F_PB, F_PB_SHA = ENG / "GLOBAL_ENGINEERING_PLAYBOOK.md", ENG / "GLOBAL_ENGINEERING_PLAYBOOK.sha256"
BKDIR = TOOLS / "guard-scoped-approval-20261222"

OLD = {
    "sup": "{{PIN_05}}",
    "disp": "{{PIN_06}}",
    "as": "{{PIN_07}}",
}
CAND_SUP_SHA = "{{PIN_08}}"


def sha(b): return hashlib.sha256(b).hexdigest()
def rd(p): return Path(p).read_bytes()


def sub1(t, old, new, label):
    assert t.count(old) == 1, f"{label}: expected one match, got {t.count(old)}"
    return t.replace(old, new)


def build():
    assert sha(rd(F_SUP)) == OLD["sup"], "live supervisor changed"
    assert sha(rd(F_DISP)) == OLD["disp"], "live dispatcher changed"
    assert sha(rd(F_AS)) == OLD["as"], "live agent-safe changed"
    pb_txt = rd(F_PB).decode()
    assert F_PB_SHA.read_text().split()[0] == sha(pb_txt.encode()), "playbook sidecar already inconsistent"
    cand = rd(HERE / "supervisor-candidate.py")
    assert sha(cand) == CAND_SUP_SHA, "candidate supervisor is not the reviewed file"
    STAGE.mkdir(exist_ok=True)

    new = {"sup": sha(cand)}
    (STAGE / "supervisor").write_bytes(cand)

    d = rd(F_DISP).decode()
    d = sub1(d, OLD["sup"], new["sup"], "dispatcher V3 pin")
    new["disp"] = sha(d.encode()); (STAGE / "dispatcher").write_text(d)

    a = rd(F_AS).decode()
    a = sub1(a, OLD["sup"], new["sup"], "agent-safe supervisor pin")
    a = sub1(a, OLD["disp"], new["disp"], "agent-safe dispatcher pin")
    new["as"] = sha(a.encode()); (STAGE / "agent-safe").write_text(a)

    pb = pb_txt
    for k in ("as", "disp", "sup"):
        pb = sub1(pb, OLD[k], new[k], f"playbook row {k}")
    pb = sub1(pb, "**Version:** 1.4 | **Baseline:** 2026-12-22 | **Status:** Accepted cooperative macOS pilot; Data preferred reserve lowered to 65 GiB",
              "**Version:** 1.5 | **Baseline:** 2026-12-22 | **Status:** Accepted cooperative macOS pilot; scoped guard-config approval added to the supervisor", "header")
    note = ("**Change 1.5 (2026-12-22):** owner-approved scoped configuration approval in Supervisor v3.4.1. Each `SCOPED_CONFIG_APPROVALS` entry may now name an approved-semantics rule "
            "(`lld`, the default and the only rule before this change, or the new `guard`, i.e. `build.jobs = 2`, `build.rustc-wrapper = \"scripts/rustc-memory-guard.sh\"` and the same lld target rustflags). "
            "One new approval was added, for `{{WT_FIX}}/.cargo/config.toml` (sha256 `ce035d0f…581e3e`, that single workspace); the 11 existing approvals are unchanged. "
            "The supervisor still sets `RUSTC_WRAPPER=''`, which a recorded probe showed overrides a config `rustc-wrapper` on this host, so the guard script does not run under governance. "
            "Regression cases (32, written first; 17 pass/4 fail before, 32/32 after, including the reviewer-driven strict-type and environment cases) and the independent reviews are in `{{WORK_DIR}}/supervisor-scoped-guard/`; backups and the record are in `{{TOOLS_DIR}}/guard-scoped-approval-20261222/`; "
            "previous playbook text: `~/.config/engineering/backups/GLOBAL_ENGINEERING_PLAYBOOK.v1.4.20261222.bak.md`. The Dispatcher and Agent launcher fingerprints were advanced in dependency order. "
            "Router, Watchdog and LaunchAgent rows were not revised by this change.\n")
    anchor = "**Change 1.4 (2026-12-22):**"
    i = pb.index(anchor); j = pb.index("\n", i) + 1
    pb = pb[:j] + "\n" + note + pb[j:]
    new["pb"] = sha(pb.encode()); (STAGE / "playbook.md").write_text(pb)
    json.dump({"old": OLD, "new": new}, open(STAGE / "hashes.json", "w"), indent=1)
    return new


def test():
    r = subprocess.run([sys.executable, "-I", str(HERE / "test_scoped_config.py"), str(STAGE / "supervisor")], capture_output=True, text=True)
    last = r.stdout.strip().splitlines()[-1]; print("regression:", last)
    assert r.returncode == 0, r.stdout
    for f in ("supervisor", "dispatcher", "agent-safe"):
        subprocess.run([sys.executable, "-m", "py_compile", str(STAGE / f)], check=True)
    shutil.rmtree(STAGE / "__pycache__", ignore_errors=True)


def atomic(data, dst):
    dst = Path(dst); st = dst.stat()
    fd, tmp = tempfile.mkstemp(dir=dst.parent, prefix=".tmp-")
    with os.fdopen(fd, "wb") as f:
        f.write(data); f.flush(); os.fsync(f.fileno())
    os.chmod(tmp, st.st_mode & 0o7777)
    try: os.chown(tmp, st.st_uid, st.st_gid)
    except PermissionError: pass
    os.replace(tmp, dst)


def install(new):
    BKDIR.mkdir()
    for p, n in ((F_SUP, "cargo-supervisor-v3.4.1-runtime-candidate.bak"), (F_DISP, "cargo-dispatcher-v2.bak"),
                 (F_AS, "agent-safe.bak"), (F_PB, "GLOBAL_ENGINEERING_PLAYBOOK.md.bak"), (F_PB_SHA, "GLOBAL_ENGINEERING_PLAYBOOK.sha256.bak")):
        shutil.copy2(p, BKDIR / n)
    shutil.copy2(F_PB, ENG / "backups/GLOBAL_ENGINEERING_PLAYBOOK.v1.4.20261222.bak.md")
    (BKDIR / "manifest-before.txt").write_text("\n".join(f"{v}  {k}" for k, v in OLD.items()) + "\n")
    for dst, name in ((F_SUP, "supervisor"), (F_DISP, "dispatcher"), (F_AS, "agent-safe")):
        atomic(rd(STAGE / name), dst)
    atomic(rd(STAGE / "playbook.md"), F_PB)
    atomic(f"{new['pb']}  {F_PB}\n".encode(), F_PB_SHA)
    (BKDIR / "manifest-after.txt").write_text("\n".join(f"{v}  {k}" for k, v in new.items()) + "\n")
    (BKDIR / "NOTES.txt").write_text(
        "Scope: add guard-semantics approval for {{WT_FIX}}/.cargo/config.toml (sha256 ce035d0f...e3e), owner-authorized 2026-12-22.\n"
        "Cascade: supervisor hash re-pinned in dispatcher HASHES[V3] and agent-safe; dispatcher hash re-pinned in agent-safe; agent-safe hash recorded in playbook.\n"
        "No integrity check removed. Backups (*.bak) in this directory. Rollback: copy each .bak back over its live file (supervisor, dispatcher, agent-safe, playbook + sidecar).\n")


if __name__ == "__main__":
    new = build(); test()
    print(json.dumps(new, indent=1))
    if "--install" in sys.argv:
        install(new); print("INSTALLED")
