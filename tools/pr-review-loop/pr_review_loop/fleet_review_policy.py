"""Pure policy decisions for fleet review cadence and merge/CI attribution.

Data in, dict out; no filesystem, network, process or clock access. Callers
supply parsed GitHub-shaped evidence and frozen timestamps.

Learned from the 2026-12-19 PR #819 incident:

- elapsed time on an unchanged head is never a review trigger;
- one review per (PR, head), deduplicated across lanes;
- a merge is honored only with formal approval on the exact merged head and
  every required check completed success before the merge timestamp;
- a red main test is attributed to the PR only when the PR's own patch
  introduced the failing shape and the file's latest main commit is the PR
  merge; failures already present on base are attributed to their origin.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

FAILED_CONCLUSIONS = frozenset(
    {"failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale"}
)


def _parse_ts(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"invalid timestamp: {value!r}")
    raw = value.strip()
    parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _head(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"invalid head sha: {value!r}")
    return value.strip().lower()


def _optional_head(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip().lower()


def _reviewer_key(review: Mapping[str, Any], index: int) -> str:
    """Stable reviewer identity; anonymous reviews never supersede each other."""
    user = review.get("user")
    login = user.get("login") if isinstance(user, Mapping) else user
    if not isinstance(login, str) or not login.strip():
        for field in ("login", "author", "reviewer"):
            candidate = review.get(field)
            if isinstance(candidate, str) and candidate.strip():
                login = candidate
                break
    if isinstance(login, str) and login.strip():
        return login.strip().lower()
    return f"anonymous:{index}"


def evaluate_review_trigger(
    *,
    current_head: str,
    last_reviewed_head: str | None,
    last_reviewed_at: str | None = None,
    now: str | None = None,
    author_requested: bool = False,
) -> dict[str, Any]:
    """Return ``{"due": bool, "reason": str}`` for a fleet review lane.

    Elapsed time is validated when supplied but never decides due-ness: an
    unchanged head is only due on an explicit author/owner re-review request.
    """
    current = _head(current_head)
    if now is not None:
        _parse_ts(now)
    if last_reviewed_at is not None:
        _parse_ts(last_reviewed_at)
    if last_reviewed_head is None:
        return {"due": True, "reason": "never_reviewed"}
    last = _head(last_reviewed_head)
    if current != last:
        return {"due": True, "reason": "revised_head"}
    if author_requested:
        return {"due": True, "reason": "author_requested"}
    return {"due": False, "reason": "unchanged_head"}


def decide_review_post(
    *,
    current_head: str,
    prior_reviews: Iterable[Mapping[str, Any]],
    owner_requested_re_review: bool = False,
) -> dict[str, Any]:
    """Return ``{"allowed": bool, "reason": str, "lanes": [...]}`` for a post.

    One review per (PR, head), across lanes: any prior review on the current
    head suppresses another post unless the owner explicitly requested one.
    """
    current = _head(current_head)
    lanes = sorted(
        {
            str(review.get("lane") or "unknown")
            for review in prior_reviews
            if str(review.get("head_sha") or "").strip().lower() == current
        }
    )
    if not lanes:
        return {"allowed": True, "reason": "new_head", "lanes": []}
    if owner_requested_re_review:
        return {"allowed": True, "reason": "owner_requested", "lanes": lanes}
    return {"allowed": False, "reason": "same_head_already_reviewed", "lanes": lanes}


def audit_merge_conditions(
    *,
    pinned_head: str,
    merged_head: str,
    merged_at: str,
    formal_reviews: Iterable[Mapping[str, Any]],
    check_runs: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """Audit a merge instant; return ``{"status", "breaches"}``.

    Breach codes:
    - ``head_mismatch``
    - ``missing_formal_approval_at_head`` (comment-level approval is not here)
    - ``formal_changes_requested_at_head``
    - ``required_check_head_mismatch:<name>`` (successful evidence on another head)
    - ``required_check_failed_before_merge:<name>``
    - ``required_check_pending_at_merge:<name>``
    - ``required_check_not_success_before_merge:<name>``
    """
    pinned = _head(pinned_head)
    merged = _head(merged_head)
    merge_time = _parse_ts(merged_at)
    breaches: list[str] = []
    if pinned != merged:
        breaches.append("head_mismatch")

    # Reviews at the merged head, in submission order; anything after the merge
    # instant is not evidence. Then keep each reviewer's latest state-changing
    # review: APPROVED/CHANGES_REQUESTED/DISMISSED replace that reviewer's
    # earlier state, while COMMENTED (and unknown states) change nothing.
    reviews_at_head: list[tuple[int, datetime, Mapping[str, Any]]] = []
    for index, review in enumerate(formal_reviews):
        submitted = review.get("submitted_at")
        if submitted is None or str(review.get("commit_id") or "").strip().lower() != merged:
            continue
        try:
            submitted_at = _parse_ts(str(submitted))
        except ValueError:
            continue
        if submitted_at > merge_time:
            continue
        reviews_at_head.append((index, submitted_at, review))
    reviews_at_head.sort(key=lambda item: (item[1], item[0]))

    effective_state: dict[str, str] = {}
    for index, _submitted_at, review in reviews_at_head:
        state = str(review.get("state") or "").strip().upper()
        if state not in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}:
            continue
        effective_state[_reviewer_key(review, index)] = state

    approved_at_head = any(state == "APPROVED" for state in effective_state.values())
    changes_requested_at_head = any(
        state == "CHANGES_REQUESTED" for state in effective_state.values()
    )
    if not approved_at_head:
        breaches.append("missing_formal_approval_at_head")
    if changes_requested_at_head:
        breaches.append("formal_changes_requested_at_head")

    failed_before: list[str] = []
    pending: list[str] = []
    not_success: list[str] = []
    head_mismatch: list[str] = []
    for run in check_runs:
        if not run.get("required", True):
            continue
        name = str(run.get("name") or "unnamed")
        run_head = _optional_head(run.get("head_sha"))
        if run_head is not None and run_head != merged:
            head_mismatch.append(f"required_check_head_mismatch:{name}")
            continue
        status = str(run.get("status") or "").strip().lower()
        conclusion = str(run.get("conclusion") or "").strip().lower()
        completed_raw = run.get("completed_at")
        completed_at = _parse_ts(str(completed_raw)) if completed_raw else None
        if (
            status == "completed"
            and conclusion == "success"
            and run_head == merged
            and completed_at is not None
            and completed_at <= merge_time
        ):
            continue
        if (
            status == "completed"
            and conclusion in FAILED_CONCLUSIONS
            and completed_at is not None
            and completed_at <= merge_time
        ):
            failed_before.append(f"required_check_failed_before_merge:{name}")
        elif (
            status == "completed"
            and completed_at is not None
            and completed_at <= merge_time
        ):
            not_success.append(f"required_check_not_success_before_merge:{name}")
        else:
            pending.append(f"required_check_pending_at_merge:{name}")
    breaches.extend(sorted(head_mismatch))
    breaches.extend(sorted(failed_before))
    breaches.extend(sorted(not_success))
    breaches.extend(sorted(pending))
    return {"status": "HONORED" if not breaches else "NOT_HONORED", "breaches": breaches}


def classify_failure_origin(
    *,
    pr_changed_files: Iterable[str],
    failing_file: str,
    pr_patch_introduced_shape: bool,
    main_file_last_commit_is_pr_merge: bool,
    base_has_failing_shape: bool,
) -> dict[str, Any]:
    """Classify a red main-CI test as introduced, inherited, or unknown."""
    changed = {str(path).strip().lstrip("./") for path in pr_changed_files}
    failing = str(failing_file).strip().lstrip("./")
    file_in_pr = failing in changed
    introduced = (
        bool(pr_patch_introduced_shape)
        and file_in_pr
        and not bool(base_has_failing_shape)
        and bool(main_file_last_commit_is_pr_merge)
    )
    if introduced:
        return {
            "origin": "introduced_by_pr",
            "evidence": [
                "failing file is in the PR diff",
                "PR patch introduced the failing shape",
                "base lacks the failing shape",
                "latest commit touching the file on main is the PR merge",
            ],
        }
    if bool(base_has_failing_shape) and not introduced:
        return {
            "origin": "pre_existing_on_base",
            "evidence": [
                "base already carries the failing shape",
                "attribute to the origin commit on base, not this PR",
            ],
        }
    return {
        "origin": "unknown",
        "evidence": [
            "insufficient evidence: neither introduced-by-PR nor pre-existing-on-base proven",
        ],
    }
