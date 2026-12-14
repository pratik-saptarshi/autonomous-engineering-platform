"""Unit tests for the C2 live per-cycle spend meter."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ralph_stage_c.spend_meter import (
    AGENT_MESSAGE_TOKEN_USAGE_SQL,
    ALLOW,
    HALT_THRESHOLD_REACHED,
    UNMETERED_FAIL_CLOSED,
    CycleMeter,
    SqliteUsageSource,
    UsageRow,
    UsageSourceError,
    build_cycle_record,
    load_usage_rows,
    render_spend_summary,
)

SCRIPT = Path(__file__).resolve().parent.parent / "ralph_stage_c" / "spend_meter.py"


def row(agent_id: str, input_tokens: int, output_tokens: int, cycle_id: str | None = None):
    return {
        "agent_id": agent_id,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cycle_id": cycle_id,
    }


class TmpJson:
    def __init__(self, payload):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "usage.json"
        if isinstance(payload, str):
            self.path.write_text(payload, encoding="utf-8")
        else:
            self.path.write_text(json.dumps(payload), encoding="utf-8")

    def __enter__(self) -> Path:
        return self.path

    def __exit__(self, *exc) -> None:
        self._tmp.cleanup()


class TmpSqlite:
    def __init__(self, rows, table_sql: str | None = None):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "muse.db"
        connection = sqlite3.connect(self.path)
        try:
            connection.execute(
                table_sql
                or (
                    "CREATE TABLE agent_message_token_usage ("
                    "agent_id TEXT, input_tokens INTEGER, output_tokens INTEGER, cycle_id TEXT)"
                )
            )
            if rows:
                connection.executemany(
                    "INSERT INTO agent_message_token_usage VALUES (?, ?, ?, ?)",
                    [
                        (r["agent_id"], r["input_tokens"], r["output_tokens"], r.get("cycle_id"))
                        for r in rows
                    ],
                )
            connection.commit()
        finally:
            connection.close()

    def __enter__(self) -> Path:
        return self.path

    def __exit__(self, *exc) -> None:
        self._tmp.cleanup()


class ThresholdValidationTests(unittest.TestCase):
    def test_missing_threshold_is_rejected(self):
        with self.assertRaises(TypeError):
            CycleMeter(usage_source=[])

    def test_non_positive_and_non_integer_thresholds_are_rejected(self):
        for value in (0, -1, True, 1.5, "100"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    CycleMeter(value, [])

    def test_negative_watermark_is_rejected(self):
        with self.assertRaises(UsageSourceError):
            CycleMeter(100, [], watermark_tokens=-1)


class UnderCapTests(unittest.TestCase):
    def test_under_cap_allows(self):
        meter = CycleMeter(1000, [row("agent-a", 100, 200)])
        decision = meter.meter()
        self.assertEqual(decision.decision, ALLOW)
        self.assertEqual(decision.total_tokens, 300)
        self.assertEqual(meter.total_tokens, 300)

    def test_zero_usage_allows_when_source_is_readable(self):
        meter = CycleMeter(1000, [])
        self.assertEqual(meter.meter().decision, ALLOW)
        self.assertEqual(meter.total_tokens, 0)

    def test_empty_json_rows_allows(self):
        with TmpJson({"rows": []}) as path:
            self.assertEqual(build_cycle_record("c1", 1000, path).decision, ALLOW)


class BoundaryTests(unittest.TestCase):
    def test_exact_boundary_halts(self):
        meter = CycleMeter(300, [row("agent-a", 100, 200)])
        decision = meter.meter()
        self.assertEqual(decision.decision, HALT_THRESHOLD_REACHED)
        self.assertIn(">=", decision.reason)

    def test_one_below_boundary_allows(self):
        meter = CycleMeter(301, [row("agent-a", 100, 200)])
        self.assertEqual(meter.meter().decision, ALLOW)

    def test_overshoot_halts(self):
        meter = CycleMeter(100, [row("agent-a", 90, 60)])
        decision = meter.meter()
        self.assertEqual(decision.decision, HALT_THRESHOLD_REACHED)
        self.assertEqual(decision.total_tokens, 150)

    def test_input_and_output_both_count(self):
        meter = CycleMeter(200, [row("agent-a", 199, 0), row("agent-b", 0, 1)])
        self.assertEqual(meter.meter().decision, HALT_THRESHOLD_REACHED)

    def test_halt_is_sticky_across_meter_calls(self):
        meter = CycleMeter(300, [row("agent-a", 100, 200)])
        self.assertEqual(meter.meter().decision, HALT_THRESHOLD_REACHED)
        self.assertEqual(meter.meter().decision, HALT_THRESHOLD_REACHED)
        self.assertTrue(meter.halted)


class MultiAgentTests(unittest.TestCase):
    def test_multiple_agents_per_cycle_are_attributed_separately(self):
        rows = [
            row("agent-a", 100, 50),
            row("agent-a", 10, 5),
            row("agent-b", 200, 100),
            row("agent-c", 1, 1),
        ]
        record = build_cycle_record("cycle-7", 1000, rows)
        self.assertEqual(record.decision, ALLOW)
        self.assertEqual(record.total_tokens, 467)
        self.assertEqual(record.input_tokens, 311)
        self.assertEqual(record.output_tokens, 156)
        agents = {agent["agent_id"]: agent for agent in record.agents}
        self.assertEqual(list(agents), ["agent-a", "agent-b", "agent-c"])
        self.assertEqual(agents["agent-a"]["total_tokens"], 165)
        self.assertEqual(agents["agent-a"]["messages"], 2)
        self.assertEqual(agents["agent-b"]["total_tokens"], 300)
        self.assertEqual(agents["agent-c"]["total_tokens"], 2)

    def test_multi_agent_aggregate_halts_even_when_each_is_under_cap(self):
        rows = [row("agent-a", 100, 0), row("agent-b", 100, 0), row("agent-c", 100, 0)]
        record = build_cycle_record("cycle-8", 250, rows)
        self.assertEqual(record.decision, HALT_THRESHOLD_REACHED)
        self.assertEqual(record.total_tokens, 300)

    def test_cycle_id_scoping_counts_only_the_metered_cycle(self):
        rows = [
            row("agent-a", 100, 0, cycle_id="cycle-1"),
            row("agent-b", 500, 0, cycle_id="cycle-2"),
        ]
        record = build_cycle_record("cycle-1", 1000, rows)
        self.assertEqual(record.decision, ALLOW)
        self.assertEqual(record.total_tokens, 100)
        self.assertEqual([a["agent_id"] for a in record.agents], ["agent-a"])

    def test_cycle_id_scoping_fails_closed_when_cycle_is_absent(self):
        rows = [row("agent-a", 100, 0, cycle_id="cycle-2")]
        record = build_cycle_record("cycle-1", 1000, rows)
        self.assertEqual(record.decision, UNMETERED_FAIL_CLOSED)
        self.assertIsNone(record.total_tokens)
        self.assertIn("no usage rows for cycle", record.reason)

    def test_untagged_rows_are_counted_under_a_tagged_source(self):
        rows = [row("agent-a", 100, 0, cycle_id="cycle-1"), row("agent-b", 50, 0)]
        record = build_cycle_record("cycle-1", 1000, rows)
        self.assertEqual(record.total_tokens, 100)


class RemeteringTests(unittest.TestCase):
    def test_remetering_the_same_snapshot_does_not_double_count(self):
        meter = CycleMeter(250, [row("agent-a", 100, 0)])

        for _ in range(3):
            decision = meter.meter()
            self.assertEqual(decision.decision, ALLOW)
            self.assertEqual(decision.total_tokens, 100)
            self.assertEqual(meter.total_tokens, 100)
            self.assertEqual(meter.agents["agent-a"].messages, 1)

        self.assertEqual(meter.record().total_tokens, 100)

    def test_remetering_reflects_appended_rows_without_recounting(self):
        rows = [row("agent-a", 100, 0)]
        meter = CycleMeter(250, rows)

        first = meter.meter()
        self.assertEqual(first.total_tokens, 100)

        rows.append(row("agent-b", 50, 0))
        second = meter.meter()
        self.assertEqual(second.total_tokens, 150)
        self.assertEqual(meter.agents["agent-a"].messages, 1)
        self.assertEqual(meter.agents["agent-b"].messages, 1)
        self.assertEqual(meter.agents["agent-a"].total_tokens, 100)
        self.assertEqual(meter.agents["agent-b"].total_tokens, 50)

        third = meter.meter()
        self.assertEqual(third.total_tokens, 150)
        self.assertEqual(meter.agents["agent-a"].messages, 1)
        self.assertEqual(meter.agents["agent-b"].messages, 1)

    def test_remetering_sqlite_and_json_snapshots_does_not_double_count(self):
        rows = [row("agent-a", 30, 30)]

        with TmpSqlite(rows) as sqlite_path, TmpJson(rows) as json_path:
            for source in (sqlite_path, json_path):
                with self.subTest(source=source.suffix):
                    meter = CycleMeter(100, source)

                    first = meter.meter()
                    second = meter.meter()

                    self.assertEqual(first.decision, ALLOW)
                    self.assertEqual(second.decision, ALLOW)
                    self.assertEqual(first.total_tokens, 60)
                    self.assertEqual(second.total_tokens, 60)
                    self.assertEqual(meter.total_tokens, 60)
                    self.assertEqual(meter.agents["agent-a"].messages, 1)

    def test_halt_stays_sticky_without_inflating_or_clearing_on_shrink(self):
        rows = [row("agent-a", 100, 200)]
        meter = CycleMeter(300, rows)

        first = meter.meter()
        self.assertEqual(first.decision, HALT_THRESHOLD_REACHED)
        self.assertEqual(first.total_tokens, 300)

        second = meter.meter()
        self.assertEqual(second.decision, HALT_THRESHOLD_REACHED)
        self.assertEqual(second.total_tokens, 300)
        self.assertEqual(second.total_tokens, 300, "must not inflate to 600")
        self.assertEqual(meter.agents["agent-a"].messages, 1)

        rows.clear()
        third = meter.meter()
        self.assertEqual(third.decision, HALT_THRESHOLD_REACHED)
        self.assertTrue(meter.halted)


class FailClosedTests(unittest.TestCase):
    def assert_unmetered(self, record):
        self.assertEqual(record.decision, UNMETERED_FAIL_CLOSED)
        self.assertIsNone(record.total_tokens)
        self.assertIsNone(record.input_tokens)
        self.assertIsNone(record.output_tokens)
        self.assertEqual(record.agents, [])
        self.assertTrue(record.reason)

    def test_missing_source_fails_closed(self):
        self.assert_unmetered(build_cycle_record("c1", 1000, None))

    def test_missing_file_fails_closed(self):
        self.assert_unmetered(build_cycle_record("c1", 1000, "/nonexistent/usage.json"))

    def test_unreadable_file_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "usage.json"
            path.write_bytes(b"\xff\xfe\x00")
            self.assert_unmetered(build_cycle_record("c1", 1000, path))

    def test_corrupt_json_fails_closed(self):
        with TmpJson("{not json") as path:
            self.assert_unmetered(build_cycle_record("c1", 1000, path))

    def test_unrecognisable_json_fails_closed(self):
        for payload in ({}, {"other": 1}, [1, 2], "plain string"):
            with self.subTest(payload=payload):
                with TmpJson(payload) as path:
                    self.assert_unmetered(build_cycle_record("c1", 1000, path))

    def test_error_payload_fails_closed(self):
        with TmpJson({"error": "database is locked"}) as path:
            record = build_cycle_record("c1", 1000, path)
            self.assert_unmetered(record)
            self.assertIn("database is locked", record.reason)

    def test_error_accompanying_row_container_fails_closed(self):
        # An explicitly failed source must never authorize spending, even if
        # it also carries an (empty or partial) rows container.
        partial = {"agent_id": "agent-a", "input_tokens": 5, "output_tokens": 0}
        for payload in (
            {"rows": [], "error": "connection reset; usage unavailable"},
            {"rows": [partial], "error": "connection reset"},
            {"usage": [], "error": "connection reset"},
        ):
            with self.subTest(payload=payload):
                with TmpJson(payload) as path:
                    self.assert_unmetered(build_cycle_record("c1", 1000, path))

    def test_error_accompanying_single_row_object_fails_closed(self):
        payload = {
            "agent_id": "agent-a",
            "input_tokens": 5,
            "output_tokens": 0,
            "error": "connection reset",
        }
        with TmpJson(payload) as path:
            self.assert_unmetered(build_cycle_record("c1", 1000, path))

    def test_malformed_rows_fail_closed(self):
        bad_rows = [
            [{"agent_id": "", "input_tokens": 1, "output_tokens": 1}],
            [{"agent_id": "a", "input_tokens": -1, "output_tokens": 1}],
            [{"agent_id": "a", "input_tokens": 1, "output_tokens": "2"}],
            [{"agent_id": "a", "input_tokens": True, "output_tokens": 1}],
            [{"input_tokens": 1, "output_tokens": 1}],
            [("a", 1)],
            [7],
        ]
        for rows in bad_rows:
            with self.subTest(rows=rows):
                self.assert_unmetered(build_cycle_record("c1", 1000, rows))

    def test_source_object_that_raises_fails_closed(self):
        class ExplodingSource:
            def rows(self):
                raise UsageSourceError("connection reset")

        self.assert_unmetered(build_cycle_record("c1", 1000, ExplodingSource()))

    def test_source_object_raising_oserror_fails_closed(self):
        # An adapter's ordinary I/O error is an unmeterable source, not a crash.
        class FlakyIO:
            def rows(self):
                raise OSError("connection reset")

        self.assert_unmetered(build_cycle_record("c1", 1000, FlakyIO()))

    def test_source_object_failing_mid_iteration_fails_closed(self):
        class HalfBroken:
            def rows(self):
                yield UsageRow("agent-a", 1, 1)
                raise OSError("stream closed")

        self.assert_unmetered(build_cycle_record("c1", 1000, HalfBroken()))

    def test_unmetered_decision_survives_source_recovery(self):
        # A failed read poisons the cycle: a later successful read must not
        # downgrade the fail-closed decision to a measured threshold halt.
        class FlakySource:
            def __init__(self):
                self.calls = 0

            def rows(self):
                self.calls += 1
                if self.calls == 1:
                    raise UsageSourceError("connection reset")
                return [UsageRow("agent-a", 10, 5)]

        meter = CycleMeter(1000, FlakySource(), cycle_id="c1")
        first = meter.meter()
        self.assertEqual(first.decision, UNMETERED_FAIL_CLOSED)
        self.assertIsNone(first.total_tokens)
        second = meter.meter()
        self.assertEqual(second.decision, UNMETERED_FAIL_CLOSED)
        self.assertIsNone(second.total_tokens)
        self.assertTrue(second.reason.startswith("unmetered"))
        record = meter.record()
        self.assertEqual(record.decision, UNMETERED_FAIL_CLOSED)
        self.assertIsNone(record.total_tokens)

    def test_source_object_returning_non_iterable_fails_closed(self):
        class BadSource:
            def rows(self):
                return 42

        self.assert_unmetered(build_cycle_record("c1", 1000, BadSource()))

    def test_missing_sqlite_table_fails_closed(self):
        with TmpSqlite([], table_sql="CREATE TABLE unrelated (x INTEGER)") as path:
            record = build_cycle_record("c1", 1000, path)
            self.assert_unmetered(record)

    def test_missing_sqlite_database_fails_closed(self):
        with self.assertRaises(UsageSourceError):
            SqliteUsageSource("/nonexistent/muse.db").rows()

    def test_fail_closed_never_reports_zero(self):
        for source in (None, "/nonexistent/usage.json"):
            record = build_cycle_record("c1", 1000, source)
            self.assertNotEqual(record.total_tokens, 0)
            self.assertIsNone(record.total_tokens)

    def test_fail_closed_is_sticky(self):
        meter = CycleMeter(1000, None)
        self.assertEqual(meter.meter().decision, UNMETERED_FAIL_CLOSED)
        meter.usage_source = [row("agent-a", 1, 1)]
        # A recovered source must not downgrade the fail-closed decision to a
        # measured halt: meter() and record() must agree on the same verdict.
        recovered = meter.meter()
        self.assertEqual(recovered.decision, UNMETERED_FAIL_CLOSED)
        self.assertIsNone(recovered.total_tokens)
        self.assertEqual(meter.record().decision, UNMETERED_FAIL_CLOSED)


class SqliteSourceTests(unittest.TestCase):
    def test_reads_rows_from_sqlite(self):
        rows = [row("agent-a", 10, 5, "c1"), row("agent-b", 20, 7, "c1")]
        with TmpSqlite(rows) as path:
            loaded = load_usage_rows(path)
        self.assertEqual(
            sorted((r.agent_id, r.input_tokens, r.output_tokens) for r in loaded),
            [("agent-a", 10, 5), ("agent-b", 20, 7)],
        )

    def test_default_sqlite_query_preserves_cycle_id(self):
        rows = [row("agent-a", 10, 0, "c1"), row("agent-b", 200, 0, "c2")]
        with TmpSqlite(rows) as path:
            loaded = load_usage_rows(path)

        self.assertEqual(sorted(r.cycle_id for r in loaded), ["c1", "c2"])

    def test_sqlite_default_source_scopes_to_metered_cycle(self):
        rows = [row("agent-a", 10, 0, "c1"), row("agent-b", 200, 0, "c2")]
        with TmpSqlite(rows) as path:
            record = build_cycle_record("c1", 100, path)

            self.assertEqual(record.decision, ALLOW)
            self.assertEqual(record.total_tokens, 10)

            result = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(SCRIPT),
                    str(path),
                    "--halt-threshold-tokens",
                    "100",
                    "--cycle-id",
                    "c1",
                ],
                capture_output=True,
                text=True,
                timeout=120,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["decision"], ALLOW)
        self.assertEqual(payload["total_tokens"], 10)

    def test_sqlite_default_source_fails_closed_when_cycle_missing_from_tagged_db(self):
        with TmpSqlite([row("agent-a", 10, 0, "c2")]) as path:
            record = build_cycle_record("c1", 1000, path)

        self.assertEqual(record.decision, UNMETERED_FAIL_CLOSED)
        self.assertIsNone(record.total_tokens)
        self.assertEqual(record.agents, [])

    def test_sqlite_default_source_falls_back_when_table_lacks_cycle_id_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy.db"
            connection = sqlite3.connect(path)
            try:
                connection.execute(
                    "CREATE TABLE agent_message_token_usage ("
                    "agent_id TEXT, input_tokens INTEGER, output_tokens INTEGER)"
                )
                connection.execute(
                    "INSERT INTO agent_message_token_usage VALUES (?, ?, ?)",
                    ("agent-a", 1, 2),
                )
                connection.commit()
            finally:
                connection.close()

            loaded = load_usage_rows(path)
            self.assertEqual(len(loaded), 1)
            self.assertIsNone(loaded[0].cycle_id)

            record = build_cycle_record("c1", 1000, path)
            self.assertEqual(record.decision, ALLOW)
            self.assertEqual(record.total_tokens, 3)
            self.assertEqual(record.agents[0]["agent_id"], "agent-a")

    def test_sql_contract_names_the_ledger_table(self):
        self.assertIn("agent_message_token_usage", AGENT_MESSAGE_TOKEN_USAGE_SQL)
        for column in ("agent_id", "input_tokens", "output_tokens", "cycle_id"):
            self.assertIn(column, AGENT_MESSAGE_TOKEN_USAGE_SQL)

    def test_sqlite_source_is_read_only(self):
        with TmpSqlite([row("agent-a", 10, 5)]) as path:
            connection = sqlite3.connect(path)
            connection.close()
            source = SqliteUsageSource(path)
            source.rows()
            # The database is still intact and queryable, no writes occurred.
            connection = sqlite3.connect(path)
            try:
                count = connection.execute(
                    "SELECT COUNT(*) FROM agent_message_token_usage"
                ).fetchone()[0]
            finally:
                connection.close()
            self.assertEqual(count, 1)

    def test_custom_sql_is_honoured(self):
        with TmpSqlite([row("agent-a", 10, 5, "c1"), row("agent-b", 20, 7, "c2")]) as path:
            source = SqliteUsageSource(
                path,
                sql=(
                    "SELECT agent_id, input_tokens, output_tokens "
                    "FROM agent_message_token_usage WHERE cycle_id = 'c2'"
                ),
            )
            loaded = source.rows()
        self.assertEqual([r.agent_id for r in loaded], ["agent-b"])


class PreconstructedUsageRowValidationTests(unittest.TestCase):
    def assert_unmetered(self, record):
        self.assertEqual(record.decision, UNMETERED_FAIL_CLOSED)
        self.assertIsNone(record.total_tokens)
        self.assertIsNone(record.input_tokens)
        self.assertIsNone(record.output_tokens)
        self.assertEqual(record.agents, [])

    def test_preconstructed_usage_rows_with_negative_tokens_fail_closed(self):
        rows = [UsageRow("agent-a", 200, 0), UsageRow("agent-a", -150, 0)]

        direct = build_cycle_record("c1", 100, rows)
        self.assertEqual(direct.decision, UNMETERED_FAIL_CLOSED)
        self.assertIsNone(direct.total_tokens)

        class Adapter:
            def rows(self):
                return rows

        adapted = build_cycle_record("c1", 100, Adapter())
        self.assertEqual(adapted.decision, UNMETERED_FAIL_CLOSED)
        self.assertIsNone(adapted.total_tokens)

    def test_malformed_preconstructed_usage_rows_fail_closed(self):
        malformed_rows = [
            ("negative_input_tokens", UsageRow("agent-a", -1, 0)),
            ("negative_output_tokens", UsageRow("agent-a", 0, -1)),
            ("bool_input_tokens", UsageRow("agent-a", True, 0)),
            ("bool_output_tokens", UsageRow("agent-a", 0, True)),
            ("bool_tokens", UsageRow("agent-a", True, 0)),
            ("string_tokens", UsageRow("agent-a", "2", 0)),
            ("string_output_tokens", UsageRow("agent-a", 0, "2")),
            ("float_tokens", UsageRow("agent-a", 1.5, 0)),
            ("float_output_tokens", UsageRow("agent-a", 0, 1.5)),
            ("empty_agent_id", UsageRow("", 1, 1)),
            ("whitespace_agent_id", UsageRow("  ", 1, 1)),
            ("non_string_agent_id_none", UsageRow(None, 1, 1)),
            ("non_string_agent_id_int", UsageRow(123, 1, 1)),
            ("empty_cycle_id", UsageRow("agent-a", 1, 1, "")),
            ("whitespace_cycle_id", UsageRow("agent-a", 1, 1, "  ")),
            ("non_string_cycle_id", UsageRow("agent-a", 1, 1, 123)),
        ]

        for name, malformed in malformed_rows:
            with self.subTest(name=name):
                with self.assertRaises(UsageSourceError):
                    load_usage_rows([malformed])

                record = build_cycle_record("c1", 100, [malformed])
                self.assert_unmetered(record)

                class Adapter:
                    def rows(self):
                        return [malformed]

                self.assert_unmetered(build_cycle_record("c1", 100, Adapter()))


class SourceContractTests(unittest.TestCase):
    def test_injectable_source_object(self):
        class FixedSource:
            def rows(self):
                return [UsageRow("agent-a", 5, 5), ("agent-b", 1, 2)]

        record = build_cycle_record("c1", 1000, FixedSource())
        self.assertEqual(record.decision, ALLOW)
        self.assertEqual(record.total_tokens, 13)

    def test_single_row_mapping_is_accepted(self):
        with TmpJson({"agent_id": "a", "input_tokens": 1, "output_tokens": 2}) as path:
            record = build_cycle_record("c1", 1000, path)
        self.assertEqual(record.total_tokens, 3)

    def test_usage_key_is_accepted(self):
        with TmpJson({"usage": [{"agent_id": "a", "input_tokens": 1, "output_tokens": 2}]}) as path:
            record = build_cycle_record("c1", 1000, path)
        self.assertEqual(record.total_tokens, 3)


class DeterministicRecordTests(unittest.TestCase):
    ROWS = [row("agent-b", 2, 3), row("agent-a", 10, 20), row("agent-b", 1, 1)]

    def test_identical_inputs_produce_identical_json(self):
        first = build_cycle_record("cycle-9", 500, self.ROWS, watermark_tokens=42).to_json()
        second = build_cycle_record("cycle-9", 500, self.ROWS, watermark_tokens=42).to_json()
        self.assertEqual(first, second)

    def test_record_shape_and_ordering(self):
        record = build_cycle_record(
            "cycle-9", 500, self.ROWS, watermark_tokens=42, extra={"role": "improver"}
        )
        payload = record.to_record()
        self.assertEqual(
            set(payload),
            {
                "cycle_id",
                "halt_threshold_tokens",
                "decision",
                "total_tokens",
                "input_tokens",
                "output_tokens",
                "agents",
                "reason",
                "usage_source",
                "watermark_tokens",
                "extra",
            },
        )
        self.assertEqual([a["agent_id"] for a in payload["agents"]], ["agent-a", "agent-b"])
        self.assertEqual(payload["watermark_tokens"], 42)
        self.assertEqual(payload["extra"], {"role": "improver"})
        self.assertTrue(record.to_json().endswith("}\n"))

    def test_record_for_unmetered_cycle_has_null_totals(self):
        payload = build_cycle_record("cycle-9", 500, None).to_record()
        self.assertEqual(payload["decision"], UNMETERED_FAIL_CLOSED)
        self.assertIsNone(payload["total_tokens"])
        self.assertEqual(payload["agents"], [])


class MarkdownSummaryTests(unittest.TestCase):
    def test_summary_reports_title_decision_totals_and_table(self):
        record = build_cycle_record(
            "cycle-3",
            1000,
            [row("agent-a", 100, 50), row("agent-b", 20, 5)],
            watermark_tokens=7,
        )
        summary = render_spend_summary(record)
        self.assertIn("### Spend summary -- cycle-3", summary)
        self.assertIn("`ALLOW`", summary)
        self.assertIn("175", summary)
        self.assertIn("1,000", summary)
        self.assertIn("Production watermark: 7", summary)
        self.assertIn("| `agent-a` | 100 | 50 | 150 | 1 |", summary)
        self.assertIn("| `agent-b` | 20 | 5 | 25 | 1 |", summary)

    def test_unmetered_summary_says_unmetered_and_names_reason(self):
        summary = render_spend_summary(build_cycle_record("cycle-3", 1000, None))
        self.assertIn("unmetered", summary)
        self.assertIn("No per-agent attribution available.", summary)
        self.assertIn("`UNMETERED_FAIL_CLOSED`", summary)

    def test_summary_is_deterministic(self):
        record = build_cycle_record("cycle-3", 1000, [row("a", 1, 2)])
        self.assertEqual(render_spend_summary(record), render_spend_summary(record))


class CliTests(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *args],
            capture_output=True,
            text=True,
            timeout=120,
        )

    def test_cli_allow_emits_record(self):
        with TmpJson([row("agent-a", 10, 20)]) as path:
            result = self._run(str(path), "--halt-threshold-tokens", "100")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["decision"], ALLOW)
        self.assertEqual(payload["total_tokens"], 30)

    def test_cli_halt_exits_one(self):
        with TmpJson([row("agent-a", 60, 60)]) as path:
            result = self._run(str(path), "--halt-threshold-tokens", "100")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["decision"], HALT_THRESHOLD_REACHED)

    def test_cli_unmetered_exits_three(self):
        result = self._run("/nonexistent/usage.json", "--halt-threshold-tokens", "100")
        self.assertEqual(result.returncode, 3)
        self.assertEqual(json.loads(result.stdout)["decision"], UNMETERED_FAIL_CLOSED)

    def test_cli_rejects_bad_threshold(self):
        with TmpJson([]) as path:
            result = self._run(str(path), "--halt-threshold-tokens", "0")
        self.assertEqual(result.returncode, 2)
        self.assertIn("error", result.stderr)

    def test_cli_writes_json_and_markdown_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "usage.json"
            source.write_text(json.dumps([row("agent-a", 1, 2)]), encoding="utf-8")
            json_out = Path(tmp) / "cycle.json"
            md_out = Path(tmp) / "cycle.md"
            result = self._run(
                str(source),
                "--halt-threshold-tokens",
                "100",
                "--cycle-id",
                "cycle-5",
                "--json-out",
                str(json_out),
                "--markdown-out",
                str(md_out),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertEqual(json.loads(json_out.read_text())["cycle_id"], "cycle-5")
            self.assertIn("### Spend summary -- cycle-5", md_out.read_text())

    def test_cli_meters_sqlite_database(self):
        with TmpSqlite([row("agent-a", 50, 50, "c1")]) as path:
            result = self._run(
                str(path),
                "--halt-threshold-tokens",
                "100",
                "--cycle-id",
                "c1",
            )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["total_tokens"], 100)


if __name__ == "__main__":
    unittest.main()
