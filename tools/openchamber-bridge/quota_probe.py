#!/usr/bin/env python3
"""Probe the `opencode` free pool's shared quota with one big-pickle smoke.

Exit codes: 0 = PASS (pool usable), 3 = provider.free-limit (still
exhausted), 1 = other error. Prints one verdict line. Used by the
free-pool quota watch cron (2026-12-05): silent while the limit holds,
one report when it clears. Mirrors dispatch.py's `opencode api` pattern
and v2.4.x completion detection.
"""
import json, subprocess, sys, time

OPENCODE = "/home/hatch/.opencode/bin/opencode"
WORKDIR = "/home/hatch/workspace/worktrees/bridge-smoke-eval"
PROMPT = ("Smoke test. Reply with exactly the words SMOKE OK and nothing else. "
          "Do not modify any files. Do not run any commands.")

def api(method, path, body=None, timeout=120):
    cmd = [OPENCODE, "api", method, path]
    if body is not None:
        cmd += ["-d", json.dumps(body)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    out = (r.stdout or "").strip()
    if r.returncode != 0:
        raise RuntimeError(f"opencode api {method} {path} rc={r.returncode}: "
                           f"{(r.stderr or out)[:300]}")
    return json.loads(out) if out else {}

def main():
    try:
        api("GET", "/api/session", timeout=90)
        created = api("POST", "/api/session", {
            "title": "bridge quota probe · opencode/big-pickle",
            "location": {"directory": WORKDIR},
            "model": {"id": "big-pickle", "providerID": "opencode"},
            "agent": "build",
        })
        sid = created.get("data", {}).get("id")
        if not sid:
            print(f"ERROR no session id: {str(created)[:200]}"); return 1
        prompt_ms = int(time.time() * 1000)
        api("POST", f"/api/session/{sid}/prompt", {"text": PROMPT}, timeout=180)
        deadline = time.time() + 240
        while time.time() < deadline:
            time.sleep(10)
            try:
                info = api("GET", f"/api/session/{sid}", timeout=30).get("data", {})
                msgs = api("GET", f"/api/session/{sid}/message", timeout=30).get("data", [])
            except Exception:
                continue
            idle = next((m for m in msgs if m.get("type") == "idle"
                         and m.get("time", {}).get("created", 0) >= prompt_ms - 5000), None)
            if not (idle is not None or (info.get("outcome") and info.get("time", {}).get("idle"))):
                continue
            err = next((m["error"] for m in msgs if m.get("error")), None)
            if err:
                etype = err.get("type", str(err))
                print(f"FREE-LIMIT (session {sid})" if "free-limit" in str(etype)
                      else f"ERROR {etype} (session {sid})")
                return 3 if "free-limit" in str(etype) else 1
            # v2.4.x shape: assistant text lives in the message's
            # `content` items, not top-level `text`/`parts` (the same
            # shape dispatch.py's final_assistant_text reads). Reading
            # the old fields always yields "", which scored a recovered
            # pool as an ERROR (Codex P2 on PR #251).
            text = "".join(
                c.get("text", "")
                for m in msgs if m.get("type") == "assistant"
                for c in (m.get("content") or []) if c.get("type") == "text")
            if "SMOKE OK" in text:
                print(f"PASS (session {sid})"); return 0
            print(f"ERROR unexpected reply (session {sid}): {text[:120]!r}"); return 1
        print("ERROR timeout"); return 1
    except Exception as e:
        print(f"ERROR exception: {e}"); return 1

if __name__ == "__main__":
    sys.exit(main())
