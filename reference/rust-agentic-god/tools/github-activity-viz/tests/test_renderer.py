from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gh_activity.exporters.repo import build_repository_summary  # noqa: E402
from gh_activity.visual.renderer import render_dashboard, render_file  # noqa: E402

HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}")
RGB_RE = re.compile(r"\brgba?\(|\bhsla?\(")
VH_RE = re.compile(r"\bvh\b|\b100vh\b")
HEIGHT_FULL_RE = re.compile(r"height\s*:\s*100%")
EXTERNAL_RE = re.compile(r"https?://")
INLINE_SCRIPT_RE = re.compile(
    r"<script(?![^>]*type=\"application/json\")[^>]*>(.*?)</script[^>]*>",
    re.IGNORECASE | re.DOTALL,
)

# Minimal DOM shim: runs the dashboard's inline JS in node so tests can assert
# on the HTML that is actually rendered at runtime (KPI subtexts, outcome
# notes, legend labels), not just on the template source.
APP_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');

const html = fs.readFileSync(process.argv[2], 'utf8');
const payloadMatch = /<script id="payload"[^>]*>([\s\S]*?)<\/script>/.exec(html);
const codeMatch = /<script>([\s\S]*?)<\/script>/.exec(html);
if (!payloadMatch || !codeMatch) {
    console.error('could not extract payload or script');
    process.exit(2);
}

function makeEl() {
    return {
        innerHTML: '',
        textContent: '',
        style: {},
        classList: { toggle() {}, add() {}, remove() {} },
        addEventListener() {},
        removeEventListener() {},
        setAttribute() {},
        getAttribute() { return null; },
        querySelectorAll() { return []; },
        getBoundingClientRect() { return { width: 0, height: 0 }; },
        closest() { return null; }
    };
}

const elements = {};
['tabs', 'title', 'subtitle', 'app', 'tip', 'theme-btn', 'daily-svg']
    .forEach(function (id) { elements[id] = makeEl(); });
elements.payload = makeEl();
elements.payload.textContent = payloadMatch[1];

const document = {
    getElementById(id) { return elements[id] || null; },
    querySelectorAll() { return []; },
    addEventListener() {},
    documentElement: { getAttribute() { return null; }, setAttribute() {} }
};
const window = { addEventListener() {}, innerWidth: 1024, innerHeight: 768 };

const context = { document: document, window: window, console: console };
vm.createContext(context);
vm.runInContext(codeMatch[1], context);

process.stdout.write(JSON.stringify({
    title: elements.title.textContent,
    subtitle: elements.subtitle.textContent,
    app: elements.app.innerHTML
}));
"""


def _activity(**overrides):
    base = {
        "timestamp": "2026-11-20T09:00:00Z",
        "date": "2026-11-20",
        "type": "commit",
        "action": "committed",
        "repository": "octo/repo",
        "author": "alice",
        "is_bot": False,
        "is_private": False,
        "number": "",
        "sha": "abc1234",
        "state": "",
        "title": "subject",
        "additions": 10,
        "deletions": 2,
        "changed_files": 1,
        "url": "https://example.test/c1",
        "details": "",
    }
    base.update(overrides)
    return base


def _account_payload():
    return {
        "metadata": {
            "scope": "account",
            "username": "alice",
            "name": "Alice",
            "from_utc": "2026-11-18T00:00:00Z",
            "to_utc": "2026-11-22T00:00:00Z",
        },
        "summary": {
            "total_activities_exported": 3,
            "counts_by_type": {
                "commit": 1,
                "pull_request": 1,
                "issue": 1,
            },
            "github_contribution_totals": {
                "total_contributions": 12,
                "commits": 1,
            },
            "by_repository": [
                {
                    "repository": "octo/repo",
                    "is_private": False,
                    "total": 3,
                    "commit": 1,
                    "pull_request": 1,
                    "issue": 1,
                    "pull_request_review": 0,
                    "repository_created": 0,
                    "pr_comment": 0,
                    "issue_comment": 0,
                }
            ],
            "daily_calendar": [
                {"date": "2026-11-20", "github_contributions": 9}
            ],
        },
        "activities": [
            _activity(type="commit", author="alice"),
            _activity(
                type="pull_request",
                author="alice",
                number=1,
                state="MERGED",
                additions=4,
                deletions=1,
                changed_files=2,
                url="https://example.test/pr1",
                details="merged_at=2026-11-20T12:00:00Z",
            ),
            _activity(
                type="issue",
                author="alice",
                number=2,
                state="OPEN",
                url="https://example.test/i2",
                details="labels=bug",
            ),
        ],
    }


def _repository_payload():
    activities = [
        _activity(type="commit", author="alice", is_bot=False),
        _activity(
            type="pull_request",
            author="dependabot[bot]",
            is_bot=True,
            number=3,
            state="MERGED",
            additions=30,
            deletions=4,
            changed_files=2,
            timestamp="2026-11-21T09:00:00Z",
            date="2026-11-21",
            url="https://example.test/pr3",
            details="merged_at=2026-11-21T11:00:00Z",
        ),
        _activity(
            type="issue",
            author="bob",
            is_bot=False,
            number=4,
            state="CLOSED",
            timestamp="2026-11-22T09:00:00Z",
            date="2026-11-22",
            url="https://example.test/i4",
            details="labels=bug,urgent; closed_at=2026-11-22T10:00:00Z",
        ),
        _activity(
            type="release",
            author="alice",
            is_bot=False,
            state="PUBLISHED",
            timestamp="2026-11-22T12:00:00Z",
            date="2026-11-22",
            url="https://example.test/rel",
        ),
    ]
    from_dt = datetime(2026, 11, 18, tzinfo=timezone.utc)
    to_dt = datetime(2026, 11, 22, tzinfo=timezone.utc)
    return {
        "metadata": {
            "schema_version": "2.0",
            "scope": "repository",
            "repository": "octo/repo",
            "description": "A repository",
            "is_private": False,
            "url": "https://example.test/octo/repo",
            "default_branch": "main",
            "primary_language": "Python",
            "stars": 42,
            "forks": 7,
            "from_utc": "2026-11-18T00:00:00Z",
            "to_utc": "2026-11-22T00:00:00Z",
        },
        "summary": build_repository_summary(activities, from_dt, to_dt),
        "activities": activities,
    }


class EmbedComplianceTests(unittest.TestCase):
    def _render_all(self, theme="embed"):
        account = _account_payload()
        repository = _repository_payload()
        return {
            "account": render_dashboard([account], theme=theme),
            "repository": render_dashboard([repository], theme=theme),
            "combined": render_dashboard([account, repository], theme=theme),
        }

    def test_no_hardcoded_colours(self):
        for name, html in self._render_all().items():
            with self.subTest(variant=name):
                self.assertIsNone(HEX_RE.search(html), "found hex colour")
                self.assertIsNone(RGB_RE.search(html), "found rgb/hsl colour")

    def test_no_viewport_units_or_full_height(self):
        for name, html in self._render_all().items():
            with self.subTest(variant=name):
                self.assertIsNone(VH_RE.search(html))
                self.assertIsNone(HEIGHT_FULL_RE.search(html))

    def test_no_external_assets(self):
        for name, html in self._render_all().items():
            with self.subTest(variant=name):
                self.assertIsNone(EXTERNAL_RE.search(html))
                self.assertNotIn("<link", html.lower())
                self.assertNotIn("@import", html)

    def test_embed_and_t3_alias_render_identically(self):
        account = _account_payload()
        repository = _repository_payload()
        self.assertEqual(
            render_dashboard([account, repository], theme="embed"),
            render_dashboard([account, repository], theme="t3"),
        )

    def test_no_html_body_or_stack_chrome(self):
        html = self._render_all()["combined"]
        style = re.search(r"<style>(.*?)</style>", html, re.DOTALL).group(1)
        self.assertNotRegex(style, r"html\s*,\s*body\s*\{[^}]*background")
        self.assertNotRegex(style, r"html\s*,\s*body\s*\{[^}]*padding")
        self.assertNotRegex(style, r"\.stack\s*\{[^}]*background")
        self.assertNotRegex(style, r"\.stack\s*\{[^}]*border")
        self.assertNotRegex(style, r"\.stack\s*\{[^}]*padding")

    def test_single_y_axis_only(self):
        html = self._render_all()["account"]
        self.assertNotIn("ghMax", html)
        self.assertIn("niceMax", html)

    def test_hit_rects_appended_after_line(self):
        html = self._render_all()["account"]
        self.assertIn('class="hit"', html)
        self.assertGreater(
            html.index("Hover targets are appended last"),
            html.index("polyline"),
        )

    def test_repository_filters_present(self):
        html = self._render_all()["repository"]
        self.assertIn("All (incl. bots)", html)
        self.assertIn("Humans only", html)
        self.assertIn("stars", html)
        self.assertIn("forks", html)

    def test_combined_has_tab_labels(self):
        html = self._render_all()["combined"]
        self.assertIn("Account \u00b7 alice", html)
        self.assertIn("Repository \u00b7 octo/repo", html)

    def test_scope_specific_copy_in_source(self):
        html = self._render_all()["combined"]
        self.assertIn("'Reviews & Releases'", html)
        self.assertIn("'Repos & Reviews'", html)
        self.assertIn("States, velocity & label mix", html)
        self.assertIn("States, diff size & repo mix", html)
        self.assertIn("bundle.pr_additions", html)
        self.assertIn("bundle.pr_deletions", html)

    def test_inline_js_parses_with_node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        html = self._render_all()["combined"]
        scripts = INLINE_SCRIPT_RE.findall(html)
        self.assertTrue(scripts)
        for script in scripts:
            with tempfile.NamedTemporaryFile(
                "w", suffix=".js", delete=False, encoding="utf-8"
            ) as handle:
                handle.write(script)
                path = handle.name
            try:
                proc = subprocess.run(
                    [node, "--check", path], capture_output=True, text=True
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
            finally:
                Path(path).unlink(missing_ok=True)

    def test_payload_escapes_closing_tags(self):
        payload = _repository_payload()
        payload["metadata"]["repository"] = "octo/repo</script><script>x"
        html = render_dashboard([payload], theme="t3")
        self.assertIn("<\\/script>", html)
        self.assertEqual(html.count("</script>"), 2)


class RenderedCopyTests(unittest.TestCase):
    def _render_app(self, html):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        with tempfile.TemporaryDirectory() as tmp:
            html_path = Path(tmp) / "dashboard.html"
            html_path.write_text(html, encoding="utf-8")
            js_path = Path(tmp) / "harness.js"
            js_path.write_text(APP_HARNESS, encoding="utf-8")
            proc = subprocess.run(
                [node, str(js_path), str(html_path)],
                capture_output=True,
                text=True,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_repository_scope_copy(self):
        rendered = self._render_app(
            render_dashboard([_repository_payload()], theme="t3")
        )
        app = rendered["app"]
        # KPI #1 subtext counts commits, not repos, in repository scope.
        self.assertIn("1 commit \u00b7 3/5 active", app)
        self.assertNotIn(" repos \u00b7 ", app)
        # PR diff summary is PR-only (commit churn is 10/2 and must not add in).
        self.assertIn("+30 / -4 \u00b7 2 files", app)
        self.assertIn("median merge 2.0h", app)
        # Scope-accurate labels (legend/tooltip labels are HTML-escaped).
        self.assertIn("Reviews &amp; Releases", app)
        self.assertNotIn("Repos &amp; Reviews", app)
        self.assertIn("States, velocity & label mix", app)
        self.assertNotIn("States, diff size", app)

    def test_account_scope_copy(self):
        rendered = self._render_app(
            render_dashboard([_account_payload()], theme="t3")
        )
        app = rendered["app"]
        self.assertIn("1 repo \u00b7 1/5 active", app)
        self.assertNotIn(" commits \u00b7 ", app)
        # Account scope diff summary is PR-only too (commit is 10/2).
        self.assertIn("+4 / -1 \u00b7 2 files", app)
        self.assertIn("Repos &amp; Reviews", app)
        self.assertNotIn("Reviews &amp; Releases", app)
        self.assertIn("States, diff size & repo mix", app)
        self.assertNotIn("States, velocity", app)


class ExampleFixturesTests(unittest.TestCase):
    def _example(self, name):
        return ROOT / "examples" / name

    def test_examples_render_offline_and_parse_in_node(self):
        account_path = self._example("sample_account.json")
        repo_path = self._example("sample_repo.json")
        self.assertTrue(account_path.is_file())
        self.assertTrue(repo_path.is_file())

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "demo.html"
            render_file([account_path, repo_path], out_path, theme="embed")
            html = out_path.read_text(encoding="utf-8")

        self.assertIn("Account \u00b7 octocat", html)
        self.assertIn("Repository \u00b7 octo/widget", html)
        self.assertIsNone(HEX_RE.search(html))
        self.assertIsNone(RGB_RE.search(html))
        self.assertIsNone(VH_RE.search(html))
        self.assertIsNone(HEIGHT_FULL_RE.search(html))
        self.assertIsNone(EXTERNAL_RE.search(html))

        node = shutil.which("node")
        if not node:
            return
        for script in INLINE_SCRIPT_RE.findall(html):
            with tempfile.NamedTemporaryFile(
                "w", suffix=".js", delete=False, encoding="utf-8"
            ) as handle:
                handle.write(script)
                path = handle.name
            try:
                proc = subprocess.run(
                    [node, "--check", path], capture_output=True, text=True
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
            finally:
                Path(path).unlink(missing_ok=True)


class StandaloneThemeTests(unittest.TestCase):
    def test_tokens_and_toggle(self):
        html = render_dashboard([_account_payload()], theme="standalone")
        self.assertIn(":root {", html)
        self.assertIn("prefers-color-scheme: dark", html)
        self.assertIn('[data-theme="dark"]', html)
        self.assertIn('[data-theme="light"]', html)
        self.assertIn('id="theme-btn"', html)
        self.assertIn("padding: 24px 16px 32px", html)
        self.assertIsNone(EXTERNAL_RE.search(html))

    def test_invalid_theme_rejected(self):
        with self.assertRaises(ValueError):
            render_dashboard([_account_payload()], theme="neon")


if __name__ == "__main__":
    unittest.main()
