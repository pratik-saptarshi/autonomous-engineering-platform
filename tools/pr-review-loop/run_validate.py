#!/usr/bin/env python3
"""Scheduled Stage 1 validate entrypoint (12 * * * * America/Chicago, owns Tier 1 C-03 tripwire)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pr_review_loop.github_client import GitHubClient
from pr_review_loop.stage1 import run_validate_job

DEFAULT_STATE_DIR = Path(__file__).resolve().parent / "state"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Stage 1 scheduled validate + Tier 1 tripwire.")
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    parser.add_argument("--slot-id", default=None)
    parser.add_argument("--hour-slot", default=None)
    parser.add_argument("--allow-stale-hour", action="store_true")
    args = parser.parse_args(argv)

    client = GitHubClient(actor="pr-review-loop-validate")
    res = run_validate_job(
        client,
        args.state_dir,
        slot_id=args.slot_id,
        hour_slot=args.hour_slot,
        require_current_hour=not args.allow_stale_hour,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
