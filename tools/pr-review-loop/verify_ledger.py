#!/usr/bin/env python3
"""Deterministic hash-chain and external-witness verifier for ledger.jsonl (Plan v2.2 §8)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pr_review_loop.canonical import sha256_canonical
from pr_review_loop.storage import GENESIS_PREV_HASH
from pr_review_loop.tracker import read_xlsx_witness


def verify_chain(
    ledger_path: Path,
    *,
    witness: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify hash continuity from GENESIS and optional external head witness."""
    errors: list[str] = []
    if not ledger_path.exists():
        return {"ok": False, "count": 0, "head": None, "errors": [f"missing ledger: {ledger_path}"]}

    raw_lines = ledger_path.read_text(encoding="utf-8").splitlines()
    if not raw_lines:
        return {"ok": False, "count": 0, "head": None, "errors": ["ledger is empty (no GENESIS record)"]}

    entries: list[dict[str, Any]] = []
    expected_prev = GENESIS_PREV_HASH

    for idx, raw in enumerate(raw_lines):
        if not raw.strip():
            errors.append(f"line {idx + 1}: blank line inside ledger")
            break
        try:
            rec = json.loads(raw)
        except json.JSONDecodeError as exc:
            errors.append(f"line {idx + 1}: invalid JSON: {exc}")
            break
        if not isinstance(rec, dict):
            errors.append(f"line {idx + 1}: record must be JSON object")
            break

        seq = rec.get("seq")
        if seq != idx:
            errors.append(f"line {idx + 1}: seq={seq!r}, expected {idx}")

        if idx == 0 and rec.get("event_type") != "GENESIS":
            errors.append(f"line 1: event_type={rec.get('event_type')!r}, expected 'GENESIS'")

        prev_hash = rec.get("prev_hash")
        if prev_hash != expected_prev:
            errors.append(
                f"seq {idx}: prev_hash mismatch (got {prev_hash!r}, expected {expected_prev!r})"
            )

        body = {k: v for k, v in rec.items() if k != "entry_hash"}
        recomputed = sha256_canonical(body)
        recorded_hash = rec.get("entry_hash")
        if recorded_hash != recomputed:
            errors.append(
                f"seq {idx}: entry_hash mismatch (recorded {recorded_hash!r}, recomputed {recomputed!r})"
            )

        entries.append(rec)
        expected_prev = recorded_hash if isinstance(recorded_hash, str) else recomputed

    head = None
    if entries:
        last = entries[-1]
        head = {
            "seq": last.get("seq"),
            "entry_hash": last.get("entry_hash"),
            "ts_utc": last.get("ts_utc"),
            "event_type": last.get("event_type"),
        }

    if witness is not None and not errors:
        w_seq = witness.get("seq")
        w_hash = witness.get("entry_hash")
        if not isinstance(w_seq, int) or not isinstance(w_hash, str) or not w_hash:
            errors.append(f"invalid witness format: {witness!r}")
        elif w_seq >= len(entries):
            errors.append(
                f"tail truncation detected: witness seq={w_seq} exceeds ledger length {len(entries)}"
            )
        else:
            at_seq = entries[w_seq]
            if at_seq.get("entry_hash") != w_hash:
                errors.append(
                    f"witness mismatch at seq={w_seq}: ledger has {at_seq.get('entry_hash')!r}, witness has {w_hash!r}"
                )

    return {
        "ok": len(errors) == 0,
        "count": len(entries),
        "head": head,
        "errors": errors,
    }


def _load_json_witness(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify Standing PR Review Loop ledger hash chain.")
    parser.add_argument(
        "--ledger",
        type=Path,
        default=Path(__file__).resolve().parent / "state" / "ledger.jsonl",
        help="Path to ledger.jsonl",
    )
    parser.add_argument("--witness", type=Path, help="Optional JSON witness file path")
    parser.add_argument("--xlsx", type=Path, help="Optional tracker .xlsx path carrying Ledger Head cells")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")
    args = parser.parse_args(argv)

    witness: dict[str, Any] | None = None
    if args.witness:
        witness = _load_json_witness(args.witness)
    if args.xlsx:
        xlsx_witness = read_xlsx_witness(args.xlsx)
        if witness is not None and (
            witness.get("seq") != xlsx_witness.get("seq")
            or witness.get("entry_hash") != xlsx_witness.get("entry_hash")
        ):
            res = {
                "ok": False,
                "count": 0,
                "head": None,
                "errors": [
                    f"witness disagreement between --witness ({witness}) and --xlsx ({xlsx_witness})"
                ],
            }
            if args.as_json:
                print(json.dumps(res, indent=2))
            else:
                print(f"FAIL: {res['errors'][0]}", file=sys.stderr)
            return 1
        witness = xlsx_witness

    result = verify_chain(args.ledger, witness=witness)
    if args.as_json:
        print(json.dumps(result, indent=2))
    else:
        if result["ok"]:
            h = result["head"]
            print(
                f"OK: verified {result['count']} ledger records; head seq={h['seq']} hash={h['entry_hash']}"
            )
        else:
            for err in result["errors"]:
                print(f"FAIL: {err}", file=sys.stderr)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
