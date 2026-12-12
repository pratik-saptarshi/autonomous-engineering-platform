"""Thin, testable wrappers around the authenticated GitHub CLI (``gh``).

All network access in this project goes through these two functions so unit
tests can monkeypatch a single seam.
"""

from __future__ import annotations

import json
import subprocess
import time
from datetime import datetime, timedelta, timezone
from typing import Any

ISO_FMT = "%Y-%m-%dT%H:%M:%SZ"

# GitHub's API occasionally returns a gateway error (HTTP 500/502/503/504) or
# resets the connection mid-pagination. Those are safe to retry because every
# request this module makes is an idempotent GET/query.
_TRANSIENT_MARKERS = (
    "HTTP 500",
    "HTTP 502",
    "HTTP 503",
    "HTTP 504",
    "connection reset",
    "connection refused",
    "i/o timeout",
    "tls handshake timeout",
    "unexpected EOF",
)
_MAX_ATTEMPTS = 5

_GH_NOT_INSTALLED = (
    "GitHub CLI ('gh') is not installed or not on PATH. Install from "
    "https://cli.github.com/ and run 'gh auth login'."
)
_AUTH_HINT = " Run 'gh auth login' or set GH_TOKEN."
_AUTH_MARKERS = (
    "not logged into",
    "http 401",
    "bad credentials",
    "authentication",
)


def _auth_hint(detail: str) -> str:
    lowered = detail.lower()
    if any(marker in lowered for marker in _AUTH_MARKERS):
        return _AUTH_HINT
    return ""


def _api_command(hostname: str | None) -> list[str]:
    """Return the ``gh api`` command prefix, targeting a GHES host if given."""

    cmd = ["gh", "api"]
    if hostname and hostname != "github.com":
        cmd.extend(["--hostname", hostname])
    return cmd


def _run_gh(cmd: list[str], *, what: str) -> subprocess.CompletedProcess[str]:
    """Run ``gh`` and retry transient network/gateway failures with backoff."""

    detail = ""
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, check=False
            )
        except FileNotFoundError as exc:
            raise RuntimeError(_GH_NOT_INSTALLED) from exc
        if proc.returncode == 0:
            return proc
        detail = (proc.stderr or proc.stdout or "").strip()
        transient = any(
            marker.lower() in detail.lower() for marker in _TRANSIENT_MARKERS
        )
        if attempt == _MAX_ATTEMPTS or not transient:
            break
        time.sleep(min(2 ** attempt, 16))
    raise RuntimeError(
        f"{what} failed ({proc.returncode}): {detail}{_auth_hint(detail)}"
    )


def run_gh_graphql(
    query: str,
    variables: dict[str, Any] | None = None,
    hostname: str | None = None,
) -> dict[str, Any]:
    """Execute a GitHub GraphQL query via ``gh api graphql``.

    Strings are passed with ``-f`` while integers and booleans use ``-F`` so
    that ``gh`` performs the appropriate type coercion. Raises :class:`RuntimeError`
    with the process stderr (or GraphQL error payload) on failure. When
    ``hostname`` names a GitHub Enterprise Server, the request is routed there.
    """

    cmd = _api_command(hostname) + ["graphql", "-f", f"query={query}"]
    for key, val in (variables or {}).items():
        if val is None:
            continue
        if isinstance(val, bool):
            cmd.extend(["-F", f"{key}={'true' if val else 'false'}"])
        elif isinstance(val, int):
            cmd.extend(["-F", f"{key}={val}"])
        else:
            cmd.extend(["-f", f"{key}={val}"])

    proc = _run_gh(cmd, what="gh api graphql")

    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:  # pragma: no cover - defensive
        raise RuntimeError(f"gh api graphql returned invalid JSON: {exc}") from exc

    if payload.get("errors"):
        raise RuntimeError(f"GraphQL errors: {json.dumps(payload['errors'])}")
    if "data" not in payload:
        raise RuntimeError("GraphQL response contained no 'data' key")
    return payload["data"]


def run_gh_rest(endpoint: str, hostname: str | None = None) -> Any:
    """Execute a GitHub REST GET request via ``gh api <endpoint>``."""

    cmd = _api_command(hostname) + [endpoint]
    proc = _run_gh(cmd, what=f"gh api {endpoint}")

    try:
        return json.loads(proc.stdout or "null")
    except json.JSONDecodeError as exc:  # pragma: no cover - defensive
        raise RuntimeError(f"gh api {endpoint} returned invalid JSON: {exc}") from exc


def parse_iso(ts: str) -> datetime:
    """Parse an ISO-8601 timestamp into an aware UTC ``datetime``.

    Empty or malformed values fall back to the Unix epoch so downstream
    aggregation never crashes on partially-populated API payloads.
    """

    text = (ts or "").strip()
    if not text:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def iso_window(
    days: int,
    now: datetime | None = None,
) -> tuple[datetime, datetime, str, str]:
    """Return ``(from_dt, to_dt, from_iso, to_iso)`` for a rolling UTC window."""

    to_dt = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    from_dt = to_dt - timedelta(days=days)
    return from_dt, to_dt, from_dt.strftime(ISO_FMT), to_dt.strftime(ISO_FMT)
