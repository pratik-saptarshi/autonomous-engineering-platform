"""One-process GitHub API client via ghg with ETag conditional caching."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from .canonical import atomic_write_json, utc_now_iso

HTTP_STATUS_RE = re.compile(r"^HTTP/(?:1\.[01]|2(?:\.0)?)\s+(\d{3})\b")
NEXT_LINK_RE = re.compile(r'<[^>]+>\s*;\s*rel=["\']?next["\']?', re.IGNORECASE)


class BudgetDenied(Exception):
    """Raised when ghg returns exit code 75 (budget/headroom gate denied)."""


class GitHubAPIError(Exception):
    """Raised when a non-paginated GitHub API call fails.

    `partial_data` holds the data of a GraphQL response that also reported errors,
    for consumers that can use positive evidence. It never proves absence.
    """

    partial_data: dict[str, Any] | None = None


@dataclass
class HttpResponse:
    status_code: int
    headers: dict[str, str] = field(default_factory=dict)
    body: Any = None
    raw_body: str = ""
    etag: str | None = None
    has_next: bool = False
    rate_remaining: int | None = None
    error: str | None = None
    returncode: int = 0


@dataclass
class PaginatedResult:
    complete: bool
    items: list[dict[str, Any]]
    pages_verified: int
    cache_hits_304: int
    cache_misses_200: int
    budget_denied: bool = False
    error: str | None = None


def resolve_ghg_bin(explicit: str | None = None) -> str:
    """Locate the ghg wrapper without hardcoding a single OS prefix."""
    candidates = [
        explicit,
        os.environ.get("GHG_BIN"),
        shutil.which("ghg"),
        os.path.expanduser("~/.local/bin/ghg"),
        os.path.expanduser("~/go/bin/ghg"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    raise FileNotFoundError("unable to locate executable ghg binary")


def _with_page_params(endpoint: str, page: int, per_page: int) -> str:
    parsed = urlparse(endpoint)
    params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    params.setdefault("per_page", str(per_page))
    params["page"] = str(page)
    new_query = urlencode(params)
    return urlunparse(
        (parsed.scheme, parsed.netloc, parsed.path, parsed.params, new_query, parsed.fragment)
    )


def _split_headers_and_body(raw_stdout: str) -> tuple[str, str]:
    if "\r\n\r\n" in raw_stdout:
        return raw_stdout.split("\r\n\r\n", 1)
    if "\n\n" in raw_stdout:
        return raw_stdout.split("\n\n", 1)
    return raw_stdout, ""


def _parse_http_response(raw_stdout: str, stderr: str, returncode: int) -> HttpResponse:
    text = raw_stdout.lstrip("\r\n")
    if not text:
        return HttpResponse(
            status_code=0,
            error=(stderr.strip() or f"empty response (rc={returncode})"),
            returncode=returncode,
        )

    header_block, raw_body = _split_headers_and_body(text)
    lines = [line.rstrip("\r") for line in header_block.splitlines()]
    first = lines[0] if lines else ""
    m_status = HTTP_STATUS_RE.match(first)
    if not m_status:
        # Fallback if gh returned raw JSON without headers
        try:
            parsed = json.loads(raw_stdout)
            if returncode == 0:
                return HttpResponse(
                    status_code=200,
                    body=parsed,
                    raw_body=raw_stdout,
                    returncode=returncode,
                )
        except ValueError:
            pass
        return HttpResponse(
            status_code=0,
            raw_body=raw_stdout,
            error=(stderr.strip() or f"missing HTTP status line: {first[:120]}"),
            returncode=returncode,
        )

    status_code = int(m_status.group(1))
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()

    etag = headers.get("etag")
    link_header = headers.get("link", "")
    has_next = bool(NEXT_LINK_RE.search(link_header))
    rem_raw = headers.get("x-ratelimit-remaining")
    rate_remaining = int(rem_raw) if rem_raw and rem_raw.isdigit() else None

    if status_code == 304:
        # CRITICAL: gh api -i returns exit code 1 on HTTP 304 Not Modified!
        return HttpResponse(
            status_code=304,
            headers=headers,
            body=None,
            raw_body="",
            etag=etag,
            has_next=False,
            rate_remaining=rate_remaining,
            error=None,
            returncode=returncode,
        )

    if status_code >= 400:
        return HttpResponse(
            status_code=status_code,
            headers=headers,
            raw_body=raw_body,
            etag=etag,
            has_next=has_next,
            rate_remaining=rate_remaining,
            error=(stderr.strip() or f"HTTP {status_code}"),
            returncode=returncode,
        )

    if returncode != 0:
        return HttpResponse(
            status_code=status_code,
            headers=headers,
            raw_body=raw_body,
            etag=etag,
            has_next=has_next,
            rate_remaining=rate_remaining,
            error=(stderr.strip() or f"exit {returncode}"),
            returncode=returncode,
        )

    parsed_body: Any = None
    if raw_body.strip():
        try:
            parsed_body = json.loads(raw_body)
        except json.JSONDecodeError as exc:
            return HttpResponse(
                status_code=status_code,
                headers=headers,
                raw_body=raw_body,
                etag=etag,
                has_next=has_next,
                rate_remaining=rate_remaining,
                error=f"malformed JSON body: {exc}",
                returncode=returncode,
            )

    return HttpResponse(
        status_code=status_code,
        headers=headers,
        body=parsed_body,
        raw_body=raw_body,
        etag=etag,
        has_next=has_next,
        rate_remaining=rate_remaining,
        error=None,
        returncode=returncode,
    )


class ETagCache:
    """Validated per-(scope, page) ETag cache backed by state/etag_cache.json."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else None
        self.pages: dict[str, dict[str, Any]] = {}
        if self.path and self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("pages"), dict):
                self.pages = dict(raw["pages"])

    @staticmethod
    def _key(scope: str, page: int) -> str:
        return f"{scope}::p{page}"

    def get_page(self, scope: str, page: int) -> dict[str, Any] | None:
        entry = self.pages.get(self._key(scope, page))
        if not isinstance(entry, dict):
            return None
        etag = entry.get("etag")
        items = entry.get("items")
        has_next = entry.get("has_next")
        if (
            not isinstance(etag, str)
            or not etag
            or not isinstance(items, list)
            or not all(isinstance(x, dict) for x in items)
            or not isinstance(has_next, bool)
        ):
            return None
        return entry

    def set_page(
        self,
        scope: str,
        page: int,
        *,
        etag: str,
        items: list[dict[str, Any]],
        has_next: bool,
    ) -> None:
        self.pages[self._key(scope, page)] = {
            "etag": etag,
            "items": items,
            "has_next": has_next,
            "cached_at": utc_now_iso(),
        }

    def save(self) -> None:
        if self.path is None:
            return
        atomic_write_json(
            self.path,
            {"version": 1, "updated_at": utc_now_iso(), "pages": self.pages},
        )


def default_subprocess_runner(
    cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout_seconds,
    )


class GitHubClient:
    """One-process GitHub API client routing every call through ghg."""

    def __init__(
        self,
        *,
        actor: str = "pr-review-loop-stage0",
        ghg_bin: str | None = None,
        runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
        timeout_seconds: int = 30,
    ):
        self.actor = actor
        self.ghg_bin = resolve_ghg_bin(ghg_bin) if runner is None else (ghg_bin or "ghg")
        self._runner = runner or default_subprocess_runner
        self.timeout_seconds = timeout_seconds

    def _run_ghg_api(self, api_args: list[str]) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "GHG_ACTOR": self.actor}
        cmd = [self.ghg_bin, "run", "--", "api", *api_args]
        return self._runner(cmd, env=env, timeout_seconds=self.timeout_seconds)

    def rest_get_with_headers(
        self,
        endpoint: str,
        *,
        etag: str | None = None,
    ) -> HttpResponse:
        args = ["-i"]
        if etag:
            args.extend(["-H", f"If-None-Match: {etag}"])
        args.append(endpoint)
        try:
            proc = self._run_ghg_api(args)
        except subprocess.TimeoutExpired:
            return HttpResponse(status_code=0, error=f"timeout on {endpoint}", returncode=124)
        except OSError as exc:
            return HttpResponse(status_code=0, error=f"exec error: {exc}", returncode=127)

        if proc.returncode == 75:
            raise BudgetDenied(f"ghg budget denied on {endpoint}")
        return _parse_http_response(proc.stdout, proc.stderr, proc.returncode)

    def rest_get_json(self, endpoint: str) -> Any:
        resp = self.rest_get_with_headers(endpoint)
        if resp.error or resp.status_code != 200:
            raise GitHubAPIError(
                f"GET {endpoint} failed (status={resp.status_code}): {resp.error}"
            )
        return resp.body

    def rest_get_optional_json(self, endpoint: str) -> Any | None:
        resp = self.rest_get_with_headers(endpoint)
        if resp.status_code == 404:
            return None
        if resp.error or resp.status_code != 200:
            raise GitHubAPIError(
                f"GET {endpoint} failed (status={resp.status_code}): {resp.error}"
            )
        return resp.body

    def graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        args = ["graphql", "-f", f"query={query}"]
        if variables:
            for k, v in variables.items():
                if isinstance(v, (bool, int)):
                    args.extend(["-F", f"{k}={json.dumps(v)}"])
                else:
                    args.extend(["-f", f"{k}={v}"])
        try:
            proc = self._run_ghg_api(args)
        except subprocess.TimeoutExpired as exc:
            raise GitHubAPIError(f"GraphQL timeout: {exc}") from exc
        except OSError as exc:
            raise GitHubAPIError(f"GraphQL exec error: {exc}") from exc

        if proc.returncode == 75:
            raise BudgetDenied("ghg budget denied on GraphQL query")
        if proc.returncode != 0:
            error = GitHubAPIError(
                f"GraphQL failed (rc={proc.returncode}): {proc.stderr.strip()}"
            )
            try:
                envelope = json.loads(proc.stdout)
            except json.JSONDecodeError:
                envelope = None
            if isinstance(envelope, dict) and envelope.get("errors"):
                error.partial_data = envelope.get("data")
            raise error
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise GitHubAPIError(f"GraphQL unparseable JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise GitHubAPIError("GraphQL response is not an object")
        if data.get("errors"):
            error = GitHubAPIError(f"GraphQL errors: {data['errors']}")
            error.partial_data = data.get("data")
            raise error
        return data

    def rest_paginated_etag(
        self,
        cache: ETagCache,
        *,
        cache_scope: str,
        endpoint_base: str,
        per_page: int = 100,
        max_pages: int = 200,
    ) -> PaginatedResult:
        """Fetch full paginated list requiring HTTP 200 or cache-backed 304 and terminal page."""
        items: list[dict[str, Any]] = []
        pages_verified = 0
        hits_304 = 0
        misses_200 = 0
        page = 1

        while page <= max_pages:
            cached = cache.get_page(cache_scope, page)
            sent_etag = cached["etag"] if cached else None
            url = _with_page_params(endpoint_base, page, per_page)
            try:
                resp = self.rest_get_with_headers(url, etag=sent_etag)
            except BudgetDenied as exc:
                return PaginatedResult(
                    complete=False,
                    items=items,
                    pages_verified=pages_verified,
                    cache_hits_304=hits_304,
                    cache_misses_200=misses_200,
                    budget_denied=True,
                    error=str(exc),
                )

            if resp.status_code == 304:
                if not cached or not sent_etag or cached.get("etag") != sent_etag:
                    return PaginatedResult(
                        complete=False,
                        items=items,
                        pages_verified=pages_verified,
                        cache_hits_304=hits_304,
                        cache_misses_200=misses_200,
                        error=f"unbacked_304:page={page}",
                    )
                page_items = cached["items"]
                has_next = cached["has_next"]
                hits_304 += 1
            elif resp.status_code == 200 and resp.error is None:
                if not isinstance(resp.body, list) or not all(
                    isinstance(x, dict) for x in resp.body
                ):
                    return PaginatedResult(
                        complete=False,
                        items=items,
                        pages_verified=pages_verified,
                        cache_hits_304=hits_304,
                        cache_misses_200=misses_200,
                        error=f"non_list_body:page={page}",
                    )
                page_items = resp.body
                has_next = resp.has_next
                if resp.etag:
                    cache.set_page(
                        cache_scope,
                        page,
                        etag=resp.etag,
                        items=page_items,
                        has_next=has_next,
                    )
                misses_200 += 1
            else:
                return PaginatedResult(
                    complete=False,
                    items=items,
                    pages_verified=pages_verified,
                    cache_hits_304=hits_304,
                    cache_misses_200=misses_200,
                    error=f"http_{resp.status_code}:page={page}:{resp.error}",
                )

            items.extend(page_items)
            pages_verified += 1
            if not has_next:
                return PaginatedResult(
                    complete=True,
                    items=items,
                    pages_verified=pages_verified,
                    cache_hits_304=hits_304,
                    cache_misses_200=misses_200,
                )
            page += 1

        return PaginatedResult(
            complete=False,
            items=items,
            pages_verified=pages_verified,
            cache_hits_304=hits_304,
            cache_misses_200=misses_200,
            error=f"max_pages_exceeded:{max_pages}",
        )
