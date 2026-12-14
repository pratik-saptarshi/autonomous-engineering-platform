#!/usr/bin/env python3
"""Probe the `opencode` free pool's shared quota with one big-pickle smoke.

Exit codes: 0 = PASS (pool usable), 3 = provider.free-limit (still
exhausted), 1 = other error. Prints one verdict line. Used by the
free-pool quota watch cron (2026-12-05): silent while the limit holds,
one report when it clears. Service access goes through opencode_client
(Stage 1 of the 2026-12-12 architecture evaluation) — the same core
dispatch.py uses; the verdict loop below is probe-specific and stays.
"""
import sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from opencode_client import (api, create_session, final_assistant_text,
                             send_prompt, wake)

WORKDIR = "/home/hatch/workspace/worktrees/bridge-smoke-eval"
PROMPT = ("Smoke test. Reply with exactly the words SMOKE OK and nothing else. "
          "Do not modify any files. Do not run any commands.")

def main():
    try:
        wake()
        sid = create_session("big-pickle", "opencode",
                             title="bridge quota probe · opencode/big-pickle",
                             directory=WORKDIR, agent="build")
        prompt_ms = int(time.time() * 1000)
        send_prompt(sid, PROMPT)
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
            # `content` items, not top-level `text`/`parts` — the
            # client's final_assistant_text reads exactly that shape
            # (unit-tested in test_opencode_client.py). Reading the old
            # fields always yields "", which scored a recovered pool
            # as an ERROR (Codex P2 on PR #251).
            text = final_assistant_text(msgs)
            if "SMOKE OK" in text:
                print(f"PASS (session {sid})"); return 0
            print(f"ERROR unexpected reply (session {sid}): {text[:120]!r}"); return 1
        print("ERROR timeout"); return 1
    except Exception as e:
        print(f"ERROR exception: {e}"); return 1

if __name__ == "__main__":
    sys.exit(main())
