#!/usr/bin/env python3
"""
opencode_client — the bridge kit's thin typed client for the OpenCode
background service (Stage 1 of the 2026-12-12 architecture evaluation:
option D, no MCP daemon).

One home for the service's recorded traps, so callers stop re-deriving
them by hand:

  * the route is the `opencode api` CLI, which attaches the service
    credentials itself — this module never reads the service password
    file. (`opencode run` hangs in this VM; never use it.)
  * responses arrive wrapped: {"data": ...}
  * the model is set in the CREATE body; a prompt-body model field is
    silently ignored by the service
  * assistant text lives in the message's `content` items
    {type:"text"} — reasoning parts are skipped, never read as reply
  * free-route quota failures surface as 429 / free-limit /
    FreeUsageLimitError strings
  * the model catalog is empty for ~30-45s after a wake (cold-load),
    so list_models waits through empty responses
  * an idle/completed outcome with NO assistant text is its own
    result state (completed_no_text), never a success

Library use:
    import opencode_client as oc
    oc.wake()
    sid = oc.create_session("beam-contributor", "opencode-go", title="…")
    oc.send_prompt(sid, "…")
    res = oc.wait_for_completion(sid)   # {status, outcome, error, error_kind, text, session_id}

CLI use (a one-shot seat):
    python3 opencode_client.py seat --model opencode-go/beam-contributor \\
        --prompt "Reply with exactly: OK" [--timeout 600]
    Exit codes: 0 ok · 3 quota (labelled on stderr) · 1 other failure.
"""

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

_OPENCODE = None


def find_opencode() -> str:
    global _OPENCODE
    if _OPENCODE:
        return _OPENCODE
    p = shutil.which("opencode")
    if p:
        _OPENCODE = p
        return p
    cand = Path.home() / ".opencode" / "bin" / "opencode"
    if cand.exists():
        _OPENCODE = str(cand)
        return _OPENCODE
    raise RuntimeError("opencode binary not found on PATH or at ~/.opencode/bin/opencode")


class ApiError(RuntimeError):
    """An `opencode api` call failed; .raw carries the raw output."""

    def __init__(self, message: str, raw: str = ""):
        super().__init__(message)
        self.raw = raw


def api(method: str, path: str, body: dict | None = None, timeout: int = 120) -> dict:
    """One `opencode api` call; parsed JSON out, ApiError on failure.

    Same semantics as the dispatcher's original api(): non-zero exit or
    non-JSON output raises (an ApiError, i.e. a RuntimeError) carrying
    the raw output; an empty body parses as {}.
    """
    cmd = [find_opencode(), "api", method, path]
    if body is not None:
        cmd += ["-d", json.dumps(body)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    out = (r.stdout or "").strip()
    if r.returncode != 0:
        raw = (r.stderr or out)[:500]
        raise ApiError(f"opencode api {method} {path} rc={r.returncode}: {raw}",
                       raw=raw)
    if not out:
        return {}
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        raise ApiError(f"opencode api {method} {path}: non-JSON output: {out[:300]}",
                       raw=out)


def wake(attempts: int = 3) -> list:
    """GET /api/session doubles as the wake route (documented, TOOLS.md).

    Returns the current session list ([] data unwrapped)."""
    last = None
    for i in range(attempts):
        try:
            res = api("GET", "/api/session", timeout=90)
            return res if isinstance(res, list) else res.get("data", [])
        except Exception as e:  # service may need a moment to come up
            last = e
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"health/wake failed after {attempts} attempts: {last}")


# The dispatcher's name for wake(); kept so existing callers read the same.
health_wake = wake


def create_session(model_id: str, provider_id: str, title: str | None = None,
                   directory: str | None = None, agent: str = "build") -> str:
    """Create a session WITH its model — the only place the model is set."""
    body: dict = {"model": {"id": model_id, "providerID": provider_id},
                  "agent": agent}
    if title is not None:
        body["title"] = title
    if directory is not None:
        body["location"] = {"directory": directory}
    created = api("POST", "/api/session", body)
    data = created if isinstance(created, dict) else {}
    sid = (data.get("data") or {}).get("id") if isinstance(data.get("data"), dict) \
        else data.get("id")
    if not sid:
        raise ApiError(f"no session id in create response: {str(created)[:300]}",
                       raw=str(created))
    return sid


def send_prompt(session_id: str, text: str) -> dict:
    return api("POST", f"/api/session/{session_id}/prompt", {"text": text},
               timeout=180)


def get_messages(session_id: str) -> list:
    res = api("GET", f"/api/session/{session_id}/message")
    return res if isinstance(res, list) else res.get("data", [])


def session_info(session_id: str) -> dict:
    res = api("GET", f"/api/session/{session_id}")
    if isinstance(res, dict):
        data = res.get("data")
        return data if isinstance(data, dict) else res
    return {}


def final_assistant_text(messages: list) -> str:
    """Messages arrive newest-first; find the newest assistant text.

    v2.4.x shape: the text lives in the message's `content` items
    {type:"text"} — there is no top-level `text` and no `parts`."""
    for m in messages:
        if m.get("type") == "assistant":
            parts = [c.get("text", "") for c in m.get("content", [])
                     if c.get("type") == "text"]
            text = "\n".join(p for p in parts if p).strip()
            if text:
                return text
    return ""


QUOTA_MARKERS = ("429", "free-limit", "FreeUsageLimitError")


def is_quota_error(err) -> bool:
    """True when an error value carries a free-route quota signature."""
    if not err:
        return False
    s = err if isinstance(err, str) else str(err)
    return any(marker in s for marker in QUOTA_MARKERS)


def _message_error(messages: list):
    """The first error recorded on any message, as (text, kind)."""
    err = next((m.get("error") for m in messages if m.get("error")), None)
    if err is None:
        return None, None
    if isinstance(err, dict):
        text = err.get("type") or err.get("message") or str(err)
    else:
        text = str(err)
    return text, ("quota" if is_quota_error(err) else "other")


def wait_for_completion(session_id: str, timeout_s: int = 600, poll_s: int = 5,
                        since_ms: int | None = None) -> dict:
    """Poll until the session goes idle/completed, then classify.

    Returns {status, outcome, error, error_kind, text, session_id}:
      completed          idle outcome, assistant text present
      completed_no_text  idle outcome, NO assistant text — a distinct
                         state, never to be read as success
      failed             an error message, or a non-succeeded outcome
                         (error_kind: "quota" | "other")
      timeout            no completion inside timeout_s
    """
    start = time.time()
    if since_ms is None:
        since_ms = int(start * 1000)
    messages: list = []
    outcome = None
    completed = False
    while time.time() - start < timeout_s:
        time.sleep(poll_s)
        try:
            info = session_info(session_id)
            messages = get_messages(session_id)
        except Exception:
            continue  # transient: the deadline above still applies
        idle_msg = next((m for m in messages
                         if m.get("type") == "idle"
                         and m.get("time", {}).get("created", 0) >= since_ms - 5000),
                        None)
        if idle_msg:
            outcome = idle_msg.get("outcome") or info.get("outcome")
            completed = True
            break
        if info.get("outcome") and info.get("time", {}).get("idle"):
            outcome = info["outcome"]
            completed = True
            break
    if completed:
        # Re-fetch the final outcome before classifying: the poll loop
        # can observe the idle marker before the session record exposes
        # its outcome, and a session whose final record says failed or
        # interrupted must not be classified as completed (the guard
        # dispatch.py already applies after its own polling).
        try:
            final_outcome = session_info(session_id).get("outcome")
        except Exception:
            final_outcome = None
        if final_outcome:
            outcome = final_outcome
    text = final_assistant_text(messages)
    result = {"status": "timeout", "outcome": outcome, "error": None,
              "error_kind": None, "text": text, "session_id": session_id}
    if not completed:
        return result
    err_text, err_kind = _message_error(messages)
    if err_text is not None:
        result.update(status="failed", error=err_text, error_kind=err_kind)
        return result
    if outcome not in (None, "succeeded"):
        result.update(status="failed", error=f"outcome={outcome}",
                      error_kind="other")
        return result
    if not text:
        result["status"] = "completed_no_text"
        return result
    result["status"] = "completed"
    return result


def list_models(wait_s: int = 45, poll_s: int = 3) -> list:
    """GET /api/model, re-fetching until non-empty or the wait expires.

    Custom providers cold-load ~30-45s after a wake; an empty first
    response is lag, not an empty catalog."""
    deadline = time.time() + wait_s
    models: list = []
    while True:
        try:
            res = api("GET", "/api/model", timeout=60)
            models = res if isinstance(res, list) else res.get("data", [])
        except Exception:
            models = []
        if models or time.time() >= deadline:
            return models
        time.sleep(poll_s)


def _seat(args) -> int:
    if "/" not in args.model:
        print("--model must be provider/model-id", file=sys.stderr)
        return 1
    provider_id, model_id = args.model.split("/", 1)
    try:
        wake()
        sid = create_session(model_id, provider_id,
                             title=args.title or "opencode_client seat",
                             directory=args.directory, agent=args.agent)
    except Exception as e:
        print(f"error: session setup failed: {e}", file=sys.stderr)
        return 1
    print(f"session created: {sid}", file=sys.stderr)
    since_ms = int(time.time() * 1000)
    try:
        send_prompt(sid, args.prompt)
    except Exception as e:
        kind = "quota: " if is_quota_error(e) else ""
        print(f"error: {kind}prompt failed: {e}", file=sys.stderr)
        return 3 if kind else 1
    res = wait_for_completion(sid, timeout_s=args.timeout, since_ms=since_ms)
    if res["status"] == "completed":
        print(res["text"])
        return 0
    if res["error_kind"] == "quota":
        print(f"quota: {res['error']} (session {sid})", file=sys.stderr)
        return 3
    if res["status"] == "completed_no_text":
        print(f"error: session completed with no assistant text (session {sid})",
              file=sys.stderr)
        return 1
    print(f"error: {res['status']}: {res['error'] or res['outcome']} "
          f"(session {sid})", file=sys.stderr)
    return 1


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Thin typed client for the OpenCode background service.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    seat = sub.add_parser("seat", help="Run one prompt as a session and print the reply.")
    seat.add_argument("--model", required=True, help="provider/model-id")
    seat.add_argument("--prompt", required=True)
    seat.add_argument("--timeout", type=int, default=600,
                      help="Completion wait budget, seconds.")
    seat.add_argument("--title", default=None)
    seat.add_argument("--directory", default=None,
                      help="Session location.directory (default: service default).")
    seat.add_argument("--agent", default="build")
    args = ap.parse_args()
    if args.cmd == "seat":
        return _seat(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
