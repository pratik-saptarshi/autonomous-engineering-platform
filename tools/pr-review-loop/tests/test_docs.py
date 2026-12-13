"""MS-3.5 / F-11, F-12, F-06: rendered-text checks on the standing plan.

The plan is an HTML document, so every assertion runs against the text a reader
actually sees (tags stripped by :class:`html.parser.HTMLParser`), not against raw
markup. Standard library only; no network, credentials or live state.
"""

from __future__ import annotations

import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC_PATH = ROOT / "docs" / "process" / "Standing-PR-Review-Loop-v2.html"

DEEP_REPOS = ("Cognilogical/NeuroStrata", "pratik-saptarshi/NeuroStrata")
EXPECTED_JOBS = {
    "census",
    "validate",
    "reconcile",
    "deep",
    "panel",
    "weekly-pass",
    "publish",
    "digest-daily",
    "digest-weekly",
}
_VOID = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
     "meta", "param", "source", "track", "wbr"}
)


def _squash(text: str) -> str:
    return " ".join(text.split())


class _Doc(HTMLParser):
    """Collect rendered text per section, headings and table rows."""

    def __init__(self, markup: str):
        super().__init__(convert_charrefs=True)
        self._stack: list[str] = []
        self._raw_depth = 0
        self._heading: str | None = None
        self._heading_parts: list[str] = []
        self._section = ""
        self._section_parts: dict[str, list[str]] = {}
        self._all_parts: list[str] = []
        self._table: list[list[str]] | None = None
        self._tables: list[tuple[str, list[list[str]]]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self.headings: list[tuple[str, str]] = []
        self.unbalanced: list[str] = []
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag in _VOID:
            return
        self._stack.append(tag)
        if tag in ("style", "script"):
            self._raw_depth += 1
        elif tag in ("h1", "h2", "h3"):
            self._heading = tag
            self._heading_parts = []
        elif tag == "table":
            self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in _VOID:
            return
        if not self._stack or self._stack[-1] != tag:
            self.unbalanced.append(f"</{tag}> with stack {self._stack[-3:]}")
        else:
            self._stack.pop()
        if tag in ("style", "script"):
            self._raw_depth = max(0, self._raw_depth - 1)
        elif tag in ("h1", "h2", "h3"):
            text = _squash("".join(self._heading_parts))
            self.headings.append((tag, text))
            if tag == "h2":
                self._section = text
            self._heading = None
        elif tag in ("td", "th") and self._cell is not None:
            if self._row is not None:
                self._row.append(_squash("".join(self._cell)))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._table is not None:
                self._table.append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            self._tables.append((self._section, self._table))
            self._table = None

    def handle_data(self, data):
        if self._raw_depth:
            return
        self._all_parts.append(data)
        self._section_parts.setdefault(self._section, []).append(data)
        if self._heading is not None:
            self._heading_parts.append(data)
        if self._cell is not None:
            self._cell.append(data)

    @property
    def text(self) -> str:
        return _squash("".join(self._all_parts))

    @property
    def preamble(self) -> str:
        return _squash("".join(self._section_parts.get("", [])))

    def section_text(self, prefix: str) -> str:
        for title, parts in self._section_parts.items():
            if title.startswith(prefix):
                return _squash("".join(parts))
        raise AssertionError(f"no section heading starts with {prefix!r}")

    def tables_in(self, prefix: str) -> list[list[list[str]]]:
        return [rows for title, rows in self._tables if title.startswith(prefix)]


class StandingPlanDocTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = _Doc(DOC_PATH.read_text(encoding="utf-8"))

    def test_html_is_well_formed_and_has_expected_structure(self):
        self.assertEqual([], self.doc.unbalanced)
        h1s = [text for tag, text in self.doc.headings if tag == "h1"]
        self.assertEqual(["Standing PR Review Loop"], h1s)
        h2s = [text for tag, text in self.doc.headings if tag == "h2"]
        for prefix in ("1.", "2.", "3.", "4.", "9.", "10."):
            self.assertTrue(any(h.startswith(prefix) for h in h2s), prefix)
        self.assertGreaterEqual(len(self.doc.tables_in("")), 1)

    def test_tracker_scope_is_the_fixed_twenty(self):
        scope = self.doc.section_text("1.")
        self.assertIn("fixed 20-repository tracker scope", scope)
        self.assertIn("top 20", scope)
        self.assertNotIn("215 repositories", self.doc.text)
        self.assertNotIn("Fleet-wide GitHub census", self.doc.text)
        for repo in DEEP_REPOS:
            self.assertIn(repo, scope)
        self.assertIn("Deep-loop scope", scope)

    def test_tracker_authority_is_local_with_optional_sheet(self):
        decisions = self.doc.section_text("10.")
        self.assertIn("Locally generated XLSX", decisions)
        self.assertIn("JSON/CSV mirrors", decisions)
        self.assertIn("optional", decisions)
        self.assertIn("never read for gate decisions", decisions)
        self.assertNotIn("Native Google Sheet via the connector", self.doc.text)
        self.assertNotIn("R-01 rules a native Sheet", self.doc.text)
        self.assertNotIn("cloud sync", self.doc.text.lower())

    def test_schedule_table_renders_nine_jobs(self):
        tables = self.doc.tables_in("3.")
        self.assertEqual(1, len(tables))
        rows = [row for row in tables[0] if row and row[0] != "Job"]
        jobs = [row[0] for row in rows]
        self.assertEqual(9, len(jobs))
        self.assertEqual(EXPECTED_JOBS, set(jobs))
        self.assertIn("Nine scheduled jobs", self.doc.section_text("3."))
        self.assertIn("nine scheduled jobs", self.doc.section_text("10.").lower())

    def test_external_sweep_ownership_is_separated(self):
        caps = self.doc.section_text("2.")
        self.assertIn("No external sweep is present", caps)
        self.assertIn("Tier 1", caps)
        self.assertIn("consumed and never duplicated", caps)

    def test_no_stale_absolute_status_claims(self):
        text = self.doc.text
        self.assertNotIn("G-1 SOAK IN PROGRESS", text)
        self.assertNotIn("STAGE 1 ARMED", text)
        self.assertNotIn("running since 2026-11-25", text)
        self.assertNotIn("ready for owner sign-off", text)
        self.assertIn("MILESTONES.md", self.doc.preamble)
        self.assertIn("MILESTONES.md", self.doc.section_text("9."))

    def test_g4_reservation_wiring_requires_explicit_now_utc(self):
        gates = self.doc.section_text("9.")
        self.assertIn("apply_reservation", gates)
        self.assertIn("now_utc", gates)


if __name__ == "__main__":
    unittest.main()
