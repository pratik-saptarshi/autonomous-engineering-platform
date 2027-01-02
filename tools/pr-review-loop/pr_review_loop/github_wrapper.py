"""Fail-closed GitHub publication guardrails & external oracle enforcement (§4.0b, §7.1, §7.3, §7.4)."""

from __future__ import annotations

import re
from typing import Any, Iterator

from .storage import Ledger

BOT_IDENTITY = "pr-review-bot"

FORBIDDEN_ACTIONS = frozenset(
    {
        "approve",
        "request_changes",
        "request-changes",
        "merge",
        "close",
        "reopen",
        "enable_auto_merge",
        "disable_auto_merge",
        "auto_merge",
        "auto-merge",
    }
)

FORBIDDEN_GRAPHQL_MUTATIONS = frozenset(
    {
        "mergePullRequest",
        "enablePullRequestAutoMerge",
        "disablePullRequestAutoMerge",
        "closePullRequest",
        "reopenPullRequest",
    }
)

ALLOWED_ORACLE_TYPES = frozenset(
    {
        "different_family_model",
        "reproducible_test",
        "owner_spot_check",
    }
)


class ForbiddenActionError(PermissionError):
    """Raised when a forbidden merge/approve/request-changes/auto-merge/thread-resolve call is attempted."""


class MergeGateViolationError(PermissionError):
    """Raised when creating an inline review thread on a merge-gated repo without opt-in."""


class GateInventoryMissingError(RuntimeError):
    """Raised when gate_inventory lacks an entry for the target repository."""


def validate_external_oracle(oracle: dict[str, Any] | None) -> bool:
    """Validate structured §7.4 external_oracle object."""
    if not isinstance(oracle, dict):
        return False
    if oracle.get("type") not in ALLOWED_ORACLE_TYPES:
        return False
    if not isinstance(oracle.get("verifier_id"), str) or not oracle["verifier_id"].strip():
        return False
    if not isinstance(oracle.get("artifact_hash"), str) or not oracle["artifact_hash"].strip():
        return False
    if oracle.get("verdict") != "PASS":
        return False
    return True


def enforce_external_oracle(
    verdict: str,
    external_oracle: dict[str, Any] | None,
) -> tuple[str, str | None]:
    """Enforce C-06 / §7.4: downgrade consequential verdicts lacking passing external_oracle to AWAITING_OWNER."""
    if verdict in ("MERGE-READY", "DO NOT MERGE"):
        if not validate_external_oracle(external_oracle):
            return "AWAITING_OWNER", "MISSING_EXTERNAL_ORACLE"
    return verdict, None


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def _graphql_forbidden(query: str, payload: dict[str, Any] | None) -> str | None:
    """Name the forbidden review verdict or PR state change a GraphQL write carries."""
    # A value may sit inline in the query or arrive under any variable name.
    values = {item.strip().upper() for item in _strings(payload)}
    for mutation, banned in (
        (r"\b(add|submit)PullRequestReview\b", ("APPROVE", "REQUEST_CHANGES")),
        (r"\bupdatePullRequest\b", ("CLOSED", "OPEN")),
    ):
        if re.search(mutation, query):
            for word in banned:
                if word in values or re.search(rf"\b{word}\b", query):
                    return word
    return None


def _review_carries_inline_comments(
    endpoint: str, payload: dict[str, Any] | None, graphql_query: str
) -> bool:
    """A review submission with inline comments opens review threads."""
    is_graphql_review = bool(re.search(r"\baddPullRequestReview\b", graphql_query))
    if is_graphql_review and re.search(r"\b(comments|threads)\b", graphql_query):
        return True
    if not (is_graphql_review or re.search(r"/pulls/\d+/reviews$", endpoint)):
        return False

    def carries(value: Any) -> bool:
        if isinstance(value, dict):
            return any(
                bool(item) if key in ("comments", "threads") else carries(item)
                for key, item in value.items()
            )
        if isinstance(value, (list, tuple)):
            return any(carries(item) for item in value)
        return False

    return carries(payload)


class PublicationWrapper:
    """Fail-closed write gate placed in front of every GitHub publication API call."""

    def __init__(
        self,
        *,
        gate_inventory: dict[str, Any],
        ledger: Ledger,
        bot_actor: str = BOT_IDENTITY,
    ):
        self.gate_inventory = gate_inventory
        self.ledger = ledger
        self.bot_actor = bot_actor

    def _repo_policy(self, repo: str) -> dict[str, Any]:
        repos = self.gate_inventory.get("repos") or {}
        if repo not in repos:
            raise GateInventoryMissingError(
                f"C-10 gate inventory missing for repository {repo!r}"
            )
        return repos[repo].get("publication_policy") or {}

    def validate_write(
        self,
        *,
        action: str,
        repo: str,
        pr_number: int | None = None,
        endpoint: str = "",
        payload: dict[str, Any] | None = None,
        graphql_query: str = "",
        thread_opt_in: bool = False,
        thread_author: str | None = None,
        retraction_finding_id: str | None = None,
    ) -> None:
        """Validate a proposed GitHub API write call; raise immediately on any rail breach."""
        if self.bot_actor != BOT_IDENTITY:
            raise ForbiddenActionError(
                f"publication writes require bot identity {BOT_IDENTITY!r}, got {self.bot_actor!r}"
            )

        # The query may arrive in the request body instead of the argument.
        if payload and isinstance(payload.get("query"), str):
            graphql_query = f"{graphql_query}\n{payload['query']}"

        norm_action = action.strip().lower().replace(" ", "_")
        if norm_action in FORBIDDEN_ACTIONS:
            raise ForbiddenActionError(f"action {action!r} is forbidden by §4.0b / §7.1")

        for mut in FORBIDDEN_GRAPHQL_MUTATIONS:
            if mut in graphql_query:
                raise ForbiddenActionError(
                    f"GraphQL mutation {mut!r} is forbidden by §4.0b / §7.1"
                )

        verdict = _graphql_forbidden(graphql_query, payload)
        if verdict:
            raise ForbiddenActionError(f"GraphQL write carrying {verdict!r} is forbidden by §4.0b / §7.1")

        if re.search(r"/pulls/\d+/merge$", endpoint):
            raise ForbiddenActionError("PR merge endpoint is forbidden")

        if payload:
            review_event = str(payload.get("event", "")).strip().upper()
            if review_event in ("APPROVE", "REQUEST_CHANGES", "REQUEST-CHANGES"):
                raise ForbiddenActionError(
                    f"PR review event {review_event!r} is forbidden by §4.0b / §7.1"
                )
            if "state" in payload and payload.get("state") in ("closed", "open") and "/pulls/" in endpoint:
                raise ForbiddenActionError("closing/reopening a PR is forbidden")

        policy = self._repo_policy(repo)

        is_thread_create = (
            norm_action in ("inline_review_thread", "create_review_thread")
            or bool(re.search(r"/pulls/\d+/comments$", endpoint))
            or "addPullRequestReviewThread" in graphql_query
            or "addPullRequestReviewComment" in graphql_query
            or _review_carries_inline_comments(endpoint, payload, graphql_query)
        )
        if is_thread_create:
            if policy.get("inline_threads_are_merge_gates") and not thread_opt_in:
                raise MergeGateViolationError(
                    f"inline review thread on {repo}#{pr_number} is a merge gate under "
                    "required_review_thread_resolution; refused without owner opt-in (no silent downgrade)"
                )

        is_resolve_thread = (
            norm_action in ("resolve_review_thread", "resolvereviewthread")
            or "resolveReviewThread" in graphql_query
        )
        if is_resolve_thread:
            if thread_author != BOT_IDENTITY:
                raise ForbiddenActionError(
                    f"resolveReviewThread only permitted on {BOT_IDENTITY}-authored threads, got {thread_author!r}"
                )
            if not retraction_finding_id or not self.ledger.has_retraction_for(
                retraction_finding_id, repo=repo, pr_number=pr_number
            ):
                raise ForbiddenActionError(
                    f"resolveReviewThread requires a logged RETRACTION ledger event for {retraction_finding_id!r}"
                )
