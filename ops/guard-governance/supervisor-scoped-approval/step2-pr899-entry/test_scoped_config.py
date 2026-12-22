#!/usr/bin/env python3
"""Regression cases for the {{TARGET_NAME}} guard-config approval (baseline = the 12 approvals live before this change).
Usage: test_scoped_config.py <supervisor-file>
Covers: guard-config approval (new), lld approvals (unchanged), and rejection paths."""
import hashlib, importlib.machinery, importlib.util, json, os, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
loader = importlib.machinery.SourceFileLoader("sup_under_test", sys.argv[1])
spec = importlib.util.spec_from_loader("sup_under_test", loader)
m = importlib.util.module_from_spec(spec)
loader.exec_module(m)

GUARD_CFG = '[build]\njobs = 2\nrustc-wrapper = "scripts/rustc-memory-guard.sh"\n\n[target.x86_64-unknown-linux-gnu]\nrustflags = ["-C", "link-arg=-fuse-ld=lld"]\n'
LLD_CFG = '[target.x86_64-unknown-linux-gnu]\nrustflags = ["-C", "link-arg=-fuse-ld=lld"]\n'
REAL_WS = "{{WT_TARGET}}"
REAL_PATH = REAL_WS + "/.cargo/config.toml"
PRIOR_PATH = "{{WT_FIX}}/.cargo/config.toml"
REAL_SHA = "ce035d0ff9fe337338877f7e38ca116549e7d77215d8aa22bc85d36279581e3e"
LLD_SHA = "c0038ec4d97210fa347d0d07e19fa0759d615b0536cb605d56f36ec17cb4864a"

fails = []
def check(name, ok, detail=""):
    print(("PASS" if ok else "FAIL"), name, "" if ok else detail)
    if not ok: fails.append(name)

def rejects(fn, needle):
    try: fn()
    except RuntimeError as e: return needle in str(e), str(e)
    except Exception as e: return False, f"non-RuntimeError {type(e).__name__}: {e}"
    return False, "accepted"

def make_ws(root, cfg, mode=0o644):
    ws = Path(root).resolve() / "ws"; (ws / ".cargo").mkdir(parents=True)
    p = ws / ".cargo" / "config.toml"; p.write_text(cfg); os.chmod(p, mode)
    return ws, p

def with_approval(path, ws, cfg, semantics=None, sha=None):
    e = {"sha256": sha or hashlib.sha256(cfg.encode()).hexdigest(), "workspaces": [str(ws)]}
    if semantics: e["semantics"] = semantics
    m.SCOPED_CONFIG_APPROVALS[str(path)] = e

def run_inspect(p, cwd):
    old = os.getcwd(); os.chdir(cwd)
    try: return m.inspect_config(p)
    finally: os.chdir(old)

saved = dict(m.SCOPED_CONFIG_APPROVALS)
def reset():
    m.SCOPED_CONFIG_APPROVALS.clear(); m.SCOPED_CONFIG_APPROVALS.update(saved)

with tempfile.TemporaryDirectory() as td:
    # --- guard semantics -------------------------------------------------
    ws, p = make_ws(td + "/g1", GUARD_CFG); reset(); with_approval(p, ws, GUARD_CFG, "guard")
    try: run_inspect(p, ws); ok = True
    except Exception as e: ok = False; detail = str(e)
    check("G1 approved guard config accepted", ok, "" if ok else detail)

    ws, p = make_ws(td + "/g2", GUARD_CFG + "# edited\n"); reset(); with_approval(p, ws, GUARD_CFG, "guard", sha=hashlib.sha256(GUARD_CFG.encode()).hexdigest())
    ok, d = rejects(lambda: run_inspect(p, ws), "Approved configuration fingerprint changed"); check("G2 changed bytes rejected", ok, d)

    ws, p = make_ws(td + "/g3", GUARD_CFG); reset()   # same content, no approval entry
    ok, d = rejects(lambda: run_inspect(p, ws), "requires review"); check("G3 unapproved path with guard config rejected", ok, d)

    ws, p = make_ws(td + "/g4", GUARD_CFG); other = Path(td).resolve() / "elsewhere"; other.mkdir(); reset(); with_approval(p, ws, GUARD_CFG, "guard")
    ok, d = rejects(lambda: run_inspect(p, other), "Configuration approval outside workspace scope"); check("G4 wrong workspace rejected", ok, d)

    # extra key with a matching fingerprint must still be rejected by semantics
    cfg5 = GUARD_CFG.replace('jobs = 2\n', 'jobs = 2\nrustc-workspace-wrapper = "x"\n')
    ws, p = make_ws(td + "/g5", cfg5); reset(); with_approval(p, ws, cfg5, "guard")
    ok, d = rejects(lambda: run_inspect(p, ws), "Approved configuration semantics changed"); check("G5 extra build key rejected despite matching hash", ok, d)

    cfg6 = GUARD_CFG.replace("jobs = 2", "jobs = 64")
    ws, p = make_ws(td + "/g6", cfg6); reset(); with_approval(p, ws, cfg6, "guard")
    ok, d = rejects(lambda: run_inspect(p, ws), "Approved configuration semantics changed"); check("G6 changed jobs value rejected", ok, d)

    cfg7 = GUARD_CFG.replace("scripts/rustc-memory-guard.sh", "/tmp/evil.sh")
    ws, p = make_ws(td + "/g7", cfg7); reset(); with_approval(p, ws, cfg7, "guard")
    ok, d = rejects(lambda: run_inspect(p, ws), "Approved configuration semantics changed"); check("G7 changed wrapper path rejected", ok, d)

    cfg8 = GUARD_CFG + '\n[env]\nFOO = "1"\n'
    ws, p = make_ws(td + "/g8", cfg8); reset(); with_approval(p, ws, cfg8, "guard")
    ok, d = rejects(lambda: run_inspect(p, ws), "Approved configuration semantics changed"); check("G8 extra section rejected despite matching hash", ok, d)

    ws, p = make_ws(td + "/g9", GUARD_CFG); reset(); with_approval(p, ws, GUARD_CFG, "no-such-semantics")
    ok, d = rejects(lambda: run_inspect(p, ws), "Unknown approved configuration semantics"); check("G9 unknown semantics name rejected as RuntimeError", ok, d)

    ws, p = make_ws(td + "/g10", GUARD_CFG); reset(); with_approval(p, ws, GUARD_CFG)   # no semantics key => lld default
    ok, d = rejects(lambda: run_inspect(p, ws), "Approved configuration semantics changed"); check("G10 guard config under default (lld) approval rejected", ok, d)

    ws, p = make_ws(td + "/g11", GUARD_CFG, mode=0o666); reset(); with_approval(p, ws, GUARD_CFG, "guard")
    ok, d = rejects(lambda: run_inspect(p, ws), "Unsafe configuration ownership or permissions"); check("G11 world-writable file rejected", ok, d)

    # --- lld approvals unchanged ----------------------------------------
    ws, p = make_ws(td + "/l1", LLD_CFG); reset(); with_approval(p, ws, LLD_CFG)
    try: run_inspect(p, ws); ok = True
    except Exception as e: ok = False; detail = str(e)
    check("L1 lld config with default approval still accepted", ok, "" if ok else detail)

    ws, p = make_ws(td + "/l2", LLD_CFG); reset(); with_approval(p, ws, LLD_CFG, "lld")
    try: run_inspect(p, ws); ok = True
    except Exception as e: ok = False; detail = str(e)
    check("L2 explicit lld semantics accepted", ok, "" if ok else detail)

    ws, p = make_ws(td + "/l3", GUARD_CFG); reset(); with_approval(p, ws, GUARD_CFG, "lld")
    ok, d = rejects(lambda: run_inspect(p, ws), "Approved configuration semantics changed"); check("L3 guard config under lld approval rejected", ok, d)

    ws, p = make_ws(td + "/l4", '[build]\njobs = 2\n'); reset()
    try: run_inspect(p, ws); ok = True
    except Exception as e: ok = False; detail = str(e)
    check("L4 plain build.jobs config accepted without approval", ok, "" if ok else detail)

    ws, p = make_ws(td + "/l5", '[build]\nrustc-wrapper = "x"\n'); reset()
    ok, d = rejects(lambda: run_inspect(p, ws), "Build configuration requires review"); check("L5 unapproved rustc-wrapper rejected", ok, d)

# --- real approval table ------------------------------------------------
reset()
base = json.load(open(HERE / "baseline_approvals.json"))
tbl = m.SCOPED_CONFIG_APPROVALS
check("T1 all baseline approvals unchanged", all(tbl.get(k) == v for k, v in base.items()), "baseline entry changed or missing")
extra = {k: v for k, v in tbl.items() if k not in base}
check("T2 exactly one new approval", list(extra) == [REAL_PATH], f"new keys: {list(extra)}")
e = extra.get(REAL_PATH, {})
check("T3 new approval pinned to hash, one workspace, guard semantics",
      e == {"sha256": REAL_SHA, "workspaces": [REAL_WS], "semantics": "guard"}, repr(e))
real = Path(REAL_PATH)
check("T4 real worktree config bytes match the pinned hash",
      real.is_file() and hashlib.sha256(real.read_bytes()).hexdigest() == REAL_SHA, "worktree config missing or changed")
check("T6 prior fix-worktree guard approval still present and unchanged", tbl.get(PRIOR_PATH, {}).get("semantics") == "guard" and tbl[PRIOR_PATH]["workspaces"] == ["{{WT_FIX}}"])
check("T5 lld semantics constant unchanged",
      getattr(m, "APPROVED_LLD_SEMANTICS", None) == {"target": {"x86_64-unknown-linux-gnu": {"rustflags": ["-C", "link-arg=-fuse-ld=lld"]}}})

# --- reviewer-driven additions -----------------------------------------
with tempfile.TemporaryDirectory() as td:
    cfg_f = GUARD_CFG.replace("jobs = 2\n", "jobs = 2.0\n")
    ws, p = make_ws(td + "/s1", cfg_f); reset(); with_approval(p, ws, cfg_f, "guard")
    ok, d = rejects(lambda: run_inspect(p, ws), "Approved configuration semantics changed"); check("S1 float jobs=2.0 rejected despite matching hash", ok, d)

    cfg_b = GUARD_CFG.replace("jobs = 2\n", "jobs = true\n")
    ws, p = make_ws(td + "/s2", cfg_b); reset(); with_approval(p, ws, cfg_b, "guard")
    ok, d = rejects(lambda: run_inspect(p, ws), "Approved configuration semantics changed"); check("S2 bool jobs=true rejected despite matching hash", ok, d)

    for label, bad in (("None", None), ("list", ["guard"]), ("int", 1)):
        ws, p = make_ws(td + "/s3" + label, GUARD_CFG); reset(); with_approval(p, ws, GUARD_CFG)
        m.SCOPED_CONFIG_APPROVALS[str(p)]["semantics"] = bad
        def go(): run_inspect(p, ws)
        try: go(); ok, d = False, "accepted"
        except RuntimeError: ok, d = True, ""
        except Exception as e: ok, d = False, f"non-RuntimeError {type(e).__name__}"
        check(f"S3 non-string semantics ({label}) fails closed as RuntimeError", ok, d)

    ws, p = make_ws(td + "/s4", GUARD_CFG); sub = ws / "crates"; sub.mkdir(); reset(); with_approval(p, ws, GUARD_CFG, "guard")
    ok, d = rejects(lambda: run_inspect(p, sub), "Configuration approval outside workspace scope"); check("S4 workspace subdirectory rejected", ok, d)

reset()
# real path + real workspace through scoped_config_allowed itself
real_data = __import__("tomllib").loads(Path(REAL_PATH).read_text())
old = os.getcwd(); os.chdir(REAL_WS)
try: allowed = m.scoped_config_allowed(real_data, Path(REAL_PATH), REAL_SHA, Path.cwd())
except Exception as e: allowed = f"raised {e}"
finally: os.chdir(old)
check("R1 scoped_config_allowed accepts the real file in the real workspace", allowed is True, str(allowed))

# scope: the approval must not reach sibling or parent directories
with tempfile.TemporaryDirectory() as td:
    ws, p = make_ws(td + "/x1", GUARD_CFG); reset()
    m.SCOPED_CONFIG_APPROVALS[str(p)] = {"sha256": REAL_SHA, "workspaces": [REAL_WS], "semantics": "guard"}
    ok, d = rejects(lambda: run_inspect(p, ws), "Configuration approval outside workspace scope"); check("X1 approval does not apply to another workspace", ok, d)
reset()
old = os.getcwd(); os.chdir("{{WT_TARGET_PARENT}}")
try: ok, d = rejects(lambda: m.inspect_config(Path(REAL_PATH)), "Configuration approval outside workspace scope")
finally: os.chdir(old)
check("X2 parent directory of the approved workspace rejected", ok, d)
reset()

# the property the safety argument depends on
saved_env = dict(os.environ)
try:
    for k in ("RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER", "CARGO_BUILD_RUSTC_WRAPPER", "CARGO_SAFE_CACHE", m.SUPERVISOR_MARKER):
        os.environ.pop(k, None)
    env = m.environment()
    check("E1 environment() forces RUSTC_WRAPPER empty", env.get("RUSTC_WRAPPER") == "", repr(env.get("RUSTC_WRAPPER")))
    check("E2 environment() forces RUSTC_WORKSPACE_WRAPPER empty", env.get("RUSTC_WORKSPACE_WRAPPER") == "", repr(env.get("RUSTC_WORKSPACE_WRAPPER")))
    for k in ("CARGO_BUILD_RUSTC_WRAPPER", "RUSTC_WRAPPER"):
        e2 = dict(os.environ); e2[k] = "/tmp/x"
        ok, d = rejects(lambda e2=e2: m.validate_config_environment(e2), "Conflicting configuration environment"); check(f"E3 non-empty {k} rejected", ok, d)
finally:
    os.environ.clear(); os.environ.update(saved_env)

print("FAILED:", len(fails)); sys.exit(1 if fails else 0)
