#!/usr/bin/env python3
"""C2: live per-cycle spend metering and halt threshold.

Stage B's build ran unmetered: nobody measured spend while it happened, so
the stop-and-return rule never had a chance to fire. This module meters one
Ralph cycle at a time with the ledger's own attribution method -- input +
output tokens per ``agent_id`` -- against a configurable cap, and emits a
structured cycle record plus a markdown summary.

Usage source contract
---------------------
The live source is the Muse DB table ``agent.agent_message_token_usage``. The
meter never reads it directly: it takes an injectable ``usage_source`` that
resolves one of:

* a SQLite database path (queried read-only through ``sqlite3``), or
* a JSON file -- a list of rows, ``{"rows": [...]}``, ``{"usage": [...]}`` or a
  single row object.

Each row carries ``agent_id``, ``input_tokens`` and ``output_tokens``. Rows
may also carry ``cycle_id``; when any row does, only rows matching the metered
cycle are counted (rows without a cycle_id are dropped).

Decisions
---------
``ALLOW``
    Metered total is strictly below the halt threshold.
``HALT_THRESHOLD_REACHED``
    Metered total is at or above the threshold: the boundary itself halts.
``UNMETERED_FAIL_CLOSED``
    The source is missing, unreadable, corrupt or unusable. No token count is
    produced -- never a 0 that would read like "free".

Halt is sticky: once a cycle halts, later ``meter()`` calls keep reporting
``HALT_THRESHOLD_REACHED`` even if the running total would fall below the cap.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Protocol

__all__ = [
    "AGENT_MESSAGE_TOKEN_USAGE_SQL",
    "ALLOW",
    "CycleMeter",
    "CycleRecord",
    "Decision",
    "HALT_THRESHOLD_REACHED",
    "SqliteUsageSource",
    "UNMETERED_FAIL_CLOSED",
    "UsageRow",
    "UsageSourceError",
    "build_cycle_record",
    "load_usage_rows",
    "render_spend_summary",
]

ALLOW = "ALLOW"
HALT_THRESHOLD_REACHED = "HALT_THRESHOLD_REACHED"
UNMETERED_FAIL_CLOSED = "UNMETERED_FAIL_CLOSED"

# The ledger's attribution query, scoped to one cycle when the table carries
# a cycle column. Execute through a read-only connection.
_AGENT_MESSAGE_TOKEN_USAGE_SQL_NO_CYCLE = (
    "SELECT agent_id, input_tokens, output_tokens FROM agent_message_token_usage"
)
AGENT_MESSAGE_TOKEN_USAGE_SQL = (
    "SELECT agent_id, input_tokens, output_tokens, cycle_id "
    "FROM agent_message_token_usage"
)


class UsageSourceError(Exception):
    """The usage source is missing, unreadable, corrupt or unusable."""


class UsageSource(Protocol):
    def rows(self) -> Iterable[Any]:
        ...


@dataclass(frozen=True)
class UsageRow:
    agent_id: str
    input_tokens: int
    output_tokens: int
    cycle_id: str | None = None

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


def _require_non_negative_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise UsageSourceError(f"{name} must be an integer, got {type(value).__name__}")
    if value < 0:
        raise UsageSourceError(f"{name} must be >= 0, got {value}")
    return value


def _coerce_row(raw: Any) -> UsageRow:
    if isinstance(raw, UsageRow):
        agent_id = raw.agent_id
        input_tokens = raw.input_tokens
        output_tokens = raw.output_tokens
        cycle_id = raw.cycle_id
    elif isinstance(raw, Mapping):
        agent_id = raw.get("agent_id")
        input_tokens = raw.get("input_tokens")
        output_tokens = raw.get("output_tokens")
        cycle_id = raw.get("cycle_id")
    elif isinstance(raw, (tuple, list)):
        if len(raw) not in (3, 4):
            raise UsageSourceError(f"row tuple must have 3 or 4 columns, got {len(raw)}")
        agent_id, input_tokens, output_tokens = raw[:3]
        cycle_id = raw[3] if len(raw) == 4 else None
    else:
        raise UsageSourceError(f"unsupported row type {type(raw).__name__}")
    if not isinstance(agent_id, str) or not agent_id.strip():
        raise UsageSourceError("agent_id must be a non-empty string")
    if cycle_id is not None and (not isinstance(cycle_id, str) or not cycle_id.strip()):
        raise UsageSourceError("cycle_id must be a non-empty string when present")
    return UsageRow(
        agent_id=agent_id,
        input_tokens=_require_non_negative_int(input_tokens, "input_tokens"),
        output_tokens=_require_non_negative_int(output_tokens, "output_tokens"),
        cycle_id=cycle_id,
    )


class SqliteUsageSource:
    """Read-only source over the Muse DB's agent_message_token_usage table."""

    def __init__(self, database: str | Path, sql: str | None = None):
        self.database = str(database)
        self._uses_default_sql = sql is None
        self.sql = AGENT_MESSAGE_TOKEN_USAGE_SQL if sql is None else sql

    def rows(self) -> list[UsageRow]:
        path = Path(self.database)
        if not path.is_file():
            raise UsageSourceError(f"usage database not found: {self.database}")
        uri = f"file:{path.resolve().as_posix()}?mode=ro"
        try:
            connection = sqlite3.connect(uri, uri=True)
        except sqlite3.Error as exc:
            raise UsageSourceError(f"cannot open usage database: {exc}") from exc
        try:
            try:
                query = self.sql
                if self._uses_default_sql:
                    columns = connection.execute(
                        "PRAGMA table_info(agent_message_token_usage)"
                    ).fetchall()
                    has_cycle_id = any(
                        col[1].lower() == "cycle_id" for col in columns
                    )
                    if columns and not has_cycle_id:
                        query = _AGENT_MESSAGE_TOKEN_USAGE_SQL_NO_CYCLE
                cursor = connection.execute(query)
                raw_rows = cursor.fetchall()
            except sqlite3.Error as exc:
                raise UsageSourceError(f"usage query failed: {exc}") from exc
        finally:
            connection.close()
        return [_coerce_row(row) for row in raw_rows]


def _json_payload_rows(payload: Any) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, Mapping):
        # A reported error wins over any rows the payload also carries: an
        # explicitly failed source must never authorize continued spending,
        # and partial rows would be reported as complete measured usage.
        if "error" in payload:
            raise UsageSourceError(f"usage source reported error: {payload['error']!r}")
        for key in ("rows", "usage"):
            if key in payload:
                rows = payload[key]
                if not isinstance(rows, list):
                    raise UsageSourceError(f"{key!r} must be a list")
                return rows
        if {"agent_id", "input_tokens", "output_tokens"} <= set(payload):
            return [payload]
    raise UsageSourceError("JSON usage source has no recognizable rows")


def load_usage_rows(usage_source: Any) -> list[UsageRow]:
    """Resolve a usage source (path, source object or rows) into usage rows.

    Every failure mode raises ``UsageSourceError``: the caller decides the
    fail-closed decision, the meter never invents a zero.
    """
    if usage_source is None:
        raise UsageSourceError("no usage source configured")
    if isinstance(usage_source, (str, Path)):
        path = Path(usage_source)
        if not path.is_file():
            raise UsageSourceError(f"usage source not found: {usage_source}")
        try:
            if path.suffix.lower() in (".sqlite", ".sqlite3", ".db"):
                return SqliteUsageSource(path).rows()
            text = path.read_text(encoding="utf-8")
            payload = json.loads(text)
        except (OSError, UnicodeDecodeError) as exc:
            raise UsageSourceError(f"cannot read usage source: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise UsageSourceError(f"usage source is not valid JSON: {exc}") from exc
        return [_coerce_row(row) for row in _json_payload_rows(payload)]
    if isinstance(usage_source, (list, tuple)):
        raw_rows = usage_source
    elif callable(getattr(usage_source, "rows", None)):
        try:
            raw_rows = usage_source.rows()
        except UsageSourceError:
            raise
        except Exception as exc:  # an adapter failure is unmeterable, not a crash
            raise UsageSourceError(f"usage source failed: {exc}") from exc
    else:
        raise UsageSourceError(f"unsupported usage source {type(usage_source).__name__}")
    try:
        return [_coerce_row(row) for row in raw_rows]
    except UsageSourceError:
        raise
    except TypeError as exc:
        raise UsageSourceError(f"usage rows are not iterable: {exc}") from exc
    except Exception as exc:  # a failure mid-iteration is unmeterable too
        raise UsageSourceError(f"usage source failed while reading rows: {exc}") from exc


@dataclass
class AgentSpend:
    agent_id: str
    input_tokens: int = 0
    output_tokens: int = 0
    messages: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def to_record(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "messages": self.messages,
        }


@dataclass
class Decision:
    decision: str
    total_tokens: int | None
    halt_threshold_tokens: int
    reason: str | None = None

    @property
    def halted(self) -> bool:
        return self.decision != ALLOW


@dataclass
class CycleRecord:
    cycle_id: str
    halt_threshold_tokens: int
    decision: str
    total_tokens: int | None
    input_tokens: int | None
    output_tokens: int | None
    agents: list[dict[str, Any]]
    reason: str | None = None
    usage_source: str | None = None
    watermark_tokens: int | None = None
    extra: Mapping[str, Any] = field(default_factory=dict)

    def to_record(self) -> dict[str, Any]:
        record = {
            "cycle_id": self.cycle_id,
            "halt_threshold_tokens": self.halt_threshold_tokens,
            "decision": self.decision,
            "total_tokens": self.total_tokens,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "agents": list(self.agents),
            "reason": self.reason,
            "usage_source": self.usage_source,
            "watermark_tokens": self.watermark_tokens,
        }
        if self.extra:
            record["extra"] = dict(self.extra)
        return record

    def to_json(self) -> str:
        return json.dumps(self.to_record(), indent=2, sort_keys=True) + "\n"


class CycleMeter:
    """Meters one cycle against a halt threshold. The threshold is mandatory."""

    def __init__(
        self,
        halt_threshold_tokens: int,
        usage_source: Any = None,
        *,
        cycle_id: str = "cycle",
        watermark_tokens: int = 0,
        extra: Mapping[str, Any] | None = None,
    ) -> None:
        self.halt_threshold_tokens = self._threshold(halt_threshold_tokens)
        self.watermark_tokens = _require_non_negative_int(watermark_tokens, "watermark_tokens")
        self.usage_source = usage_source
        self.cycle_id = cycle_id
        self.extra = dict(extra or {})
        self._agents: dict[str, AgentSpend] = {}
        self._total = 0
        self._halted = False
        self._unmetered = False
        self._reason: str | None = None

    @staticmethod
    def _threshold(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError("halt_threshold_tokens must be a positive integer")
        return value

    @property
    def total_tokens(self) -> int:
        return self._total

    @property
    def agents(self) -> dict[str, AgentSpend]:
        return dict(self._agents)

    @property
    def halted(self) -> bool:
        return self._halted or self._unmetered

    def _source_label(self) -> str | None:
        source = self.usage_source
        if source is None:
            return None
        if isinstance(source, (str, Path)):
            return str(source)
        if isinstance(source, SqliteUsageSource):
            return source.database
        return type(source).__name__

    def meter(self) -> Decision:
        """Meter the current source snapshot and return the decision.

        Re-metering re-reads the current usage snapshot and replaces cycle
        totals and per-agent attribution while keeping halt sticky.
        """
        try:
            rows = load_usage_rows(self.usage_source)
        except UsageSourceError as exc:
            self._unmetered = True
            self._halted = True
            self._reason = f"unmetered: {exc}"
            return Decision(
                decision=UNMETERED_FAIL_CLOSED,
                total_tokens=None,
                halt_threshold_tokens=self.halt_threshold_tokens,
                reason=self._reason,
            )

        if self._unmetered:
            # A failed read poisons the cycle: keep the fail-closed decision
            # even if the source later recovers, instead of reporting a
            # measured threshold halt from an incomplete history.
            return Decision(
                decision=UNMETERED_FAIL_CLOSED,
                total_tokens=None,
                halt_threshold_tokens=self.halt_threshold_tokens,
                reason=self._reason or "unmetered: source previously failed",
            )

        cycle_rows = [row for row in rows if row.cycle_id == self.cycle_id]
        if not cycle_rows and any(row.cycle_id is not None for row in rows):
            self._unmetered = True
            self._halted = True
            self._reason = (
                f"unmetered: no usage rows for cycle {self.cycle_id!r} "
                f"(source has {sum(1 for row in rows if row.cycle_id is not None)} tagged rows)"
            )
            return Decision(
                decision=UNMETERED_FAIL_CLOSED,
                total_tokens=None,
                halt_threshold_tokens=self.halt_threshold_tokens,
                reason=self._reason,
            )
        counted = cycle_rows if cycle_rows else rows

        agents: dict[str, AgentSpend] = {}
        total = 0
        for row in counted:
            spend = agents.setdefault(row.agent_id, AgentSpend(row.agent_id))
            spend.input_tokens += row.input_tokens
            spend.output_tokens += row.output_tokens
            spend.messages += 1
            total += row.total_tokens
        self._agents = agents
        self._total = total

        if self._halted:
            return Decision(
                decision=HALT_THRESHOLD_REACHED,
                total_tokens=self._total,
                halt_threshold_tokens=self.halt_threshold_tokens,
                reason=self._reason or "halt is sticky for this cycle",
            )
        if self._total >= self.halt_threshold_tokens:
            self._halted = True
            self._reason = (
                f"halt threshold reached: {self._total} >= {self.halt_threshold_tokens}"
            )
            return Decision(
                decision=HALT_THRESHOLD_REACHED,
                total_tokens=self._total,
                halt_threshold_tokens=self.halt_threshold_tokens,
                reason=self._reason,
            )
        return Decision(
            decision=ALLOW,
            total_tokens=self._total,
            halt_threshold_tokens=self.halt_threshold_tokens,
        )

    def record(self, extra: Mapping[str, Any] | None = None) -> CycleRecord:
        """Emit the cycle record for the current state (JSON via to_json())."""
        if self._unmetered:
            decision = UNMETERED_FAIL_CLOSED
        elif self._halted:
            decision = HALT_THRESHOLD_REACHED
        else:
            decision = ALLOW
        metered = decision != UNMETERED_FAIL_CLOSED
        input_tokens = sum(a.input_tokens for a in self._agents.values()) if metered else None
        output_tokens = sum(a.output_tokens for a in self._agents.values()) if metered else None
        merged_extra = dict(self.extra)
        merged_extra.update(extra or {})
        return CycleRecord(
            cycle_id=self.cycle_id,
            halt_threshold_tokens=self.halt_threshold_tokens,
            decision=decision,
            total_tokens=self._total if metered else None,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            agents=[
                self._agents[key].to_record() for key in sorted(self._agents)
            ] if metered else [],
            reason=self._reason,
            usage_source=self._source_label(),
            watermark_tokens=self.watermark_tokens,
            extra=merged_extra,
        )


def build_cycle_record(
    cycle_id: str,
    halt_threshold_tokens: int,
    usage_source: Any,
    *,
    watermark_tokens: int = 0,
    extra: Mapping[str, Any] | None = None,
) -> CycleRecord:
    """Meter one cycle and return its record."""
    meter = CycleMeter(
        halt_threshold_tokens,
        usage_source,
        cycle_id=cycle_id,
        watermark_tokens=watermark_tokens,
        extra=extra,
    )
    meter.meter()
    return meter.record()


def render_spend_summary(record: CycleRecord) -> str:
    """Markdown spend summary for one cycle record."""
    total = "unmetered" if record.total_tokens is None else f"{record.total_tokens:,}"
    lines = [
        f"### Spend summary -- {record.cycle_id}",
        "",
        f"- Decision: `{record.decision}`",
        f"- Total tokens (input + output): {total}",
        f"- Halt threshold: {record.halt_threshold_tokens:,}",
    ]
    if record.watermark_tokens is not None:
        lines.append(f"- Production watermark: {record.watermark_tokens:,}")
    if record.reason:
        lines.append(f"- Reason: {record.reason}")
    if record.agents:
        lines.extend(["", "| agent_id | input | output | total | messages |", "|---|---:|---:|---:|---:|"])
        for agent in record.agents:
            lines.append(
                f"| `{agent['agent_id']}` | {agent['input_tokens']:,} | "
                f"{agent['output_tokens']:,} | {agent['total_tokens']:,} | {agent['messages']} |"
            )
    else:
        lines.extend(["", "No per-agent attribution available."])
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="C2 live per-cycle spend metering")
    parser.add_argument("usage_source", help="SQLite DB path or JSON usage file")
    parser.add_argument("--halt-threshold-tokens", type=int, required=True)
    parser.add_argument("--cycle-id", default="cycle")
    parser.add_argument("--watermark-tokens", type=int, default=0)
    parser.add_argument("--json-out", help="write the cycle record here (default: stdout)")
    parser.add_argument("--markdown-out", help="write the markdown summary here")
    args = parser.parse_args(argv)

    try:
        meter = CycleMeter(
            args.halt_threshold_tokens,
            args.usage_source,
            cycle_id=args.cycle_id,
            watermark_tokens=args.watermark_tokens,
        )
    except ValueError as exc:
        print(f"spend_meter: error: {exc}", file=sys.stderr)
        return 2
    meter.meter()
    record = meter.record()

    payload = record.to_json()
    if args.json_out:
        Path(args.json_out).write_text(payload, encoding="utf-8")
    else:
        sys.stdout.write(payload)
    if args.markdown_out:
        Path(args.markdown_out).write_text(render_spend_summary(record), encoding="utf-8")

    if record.decision == UNMETERED_FAIL_CLOSED:
        return 3
    if record.decision == HALT_THRESHOLD_REACHED:
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
