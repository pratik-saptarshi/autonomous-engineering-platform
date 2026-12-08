# github-activity-viz

Export GitHub **account-level** and **repository-level** activity to JSON/CSV and
render self-contained, interactive HTML dashboards. Python 3.10+, standard
library only, no runtime dependencies.

- Account exports use GraphQL `contributionsCollection`, paginated issue
  comments, and REST commit listings (not the 300-event `/events` cap).
- Repository exports use GraphQL commits, PRs (+ reviews), issues, releases and
  REST issue/PR comments.
- Bots from GraphQL (`sourcery-ai`) and REST (`sourcery-ai[bot]`) are
  canonicalised into one contributor.
- Dashboards render either as an `embed` theme (host CSS variables only, no
  external assets) or as a standalone light/dark page.
- Repository dashboards embed **both** an `all` and a `humans_only` metric
  bundle so the bot filter is instantaneous and offline.

## Installation

Requires an authenticated GitHub CLI (`gh auth status`). Install `gh` from
<https://cli.github.com/> and run `gh auth login`, or set `GH_TOKEN`.

```sh
cd github-activity-viz

# Option A: install the console script
pip install -e .
gh-activity --help

# Option B: run straight from the source tree
PYTHONPATH=src python3 -m gh_activity --help
```

> Note: `python3 -I` (isolated mode) ignores `PYTHONPATH` by design. Use the
> editable install, or run without `-I`, when invoking the module.

## Quickstart

Try the dashboards offline, with no GitHub account or network access, using the
synthetic fixtures in `examples/`:

```sh
gh-activity render examples/sample_account.json examples/sample_repo.json --out exports/demo.html
```

Live exports (omit `--user` to default to the authenticated viewer):

```sh
# Account export
gh-activity account --user octocat --days 30 --theme standalone
# writes exports/github_activity_octocat_last_30d.{json,csv,html}

# Repository export
gh-activity repo octo/repo --days 30 --theme embed
# writes exports/github_repo_octo_repo_last_30d.{json,csv,html}

# Combined report (account + top repository)
gh-activity report --user octocat --repo auto --days 30 --also-embed
```

Add `--no-comments` to skip issue/PR comments and `--no-visual` on `account` /
`repo` to write only JSON + CSV.

### Privacy controls

```sh
# Drop private-repository activity and recompute the summary
gh-activity account --exclude-private

# Pseudonymize users (user-1), bots (bot-1[bot]) and repos (org-1/repo-1)
gh-activity report --repo auto --anonymize

# Render an existing export with anonymized data
gh-activity render account.json repo.json --anonymize --out safe.html
```

`--anonymize` redacts titles, URLs, commit SHAs, prose comments and repository
metadata while preserving structured analytics tokens (`merged_at`,
`closed_at`, `labels`, `language`, `fork`, `tag`), so charts, merge velocity,
labels, languages and cadence stay accurate.

`--exclude-private` is supported on `account` and `report`. For `report`, the
top repository is selected **after** private activity is filtered, so the
combined report never promotes a private repository. If you pass an explicitly
private `--repo` together with `--exclude-private`, its activity is removed and
a warning is printed.

### GitHub Enterprise Server

Pass `--hostname ghe.example.com` to `account`, `repo`, or `report` (and use the
matching export functions' `hostname=` parameter) to target a GHES instance
instead of `github.com`.

### Repository filters

```sh
gh-activity repo octo/repo --author alice --exclude-bots --no-comments
```

The repository dashboard includes a compact strip with language, default
branch, stars/forks, and an `All (incl. bots)` / `Humans only` toggle that
re-renders every KPI, chart, type bar, contributor row, outcome and cadence
panel from the embedded bundles.

### Combined report (account + repository)

```sh
gh-activity report --user octocat --repo auto --days 30 --also-embed
```

`--repo auto` selects the account's most active repository from the account
export. Writes standalone account, repository and combined dashboards; with
`--also-embed`, also writes:

- `*_embed.html` for the combined dual-scope dashboard
- `*_repo_embed.html` for the repository-only dashboard

The combined dashboard has an interactive segmented tab bar:
`Account · <user>` | `Repository · <owner/repo>`.

### Render existing JSON

```sh
gh-activity render exports/github_activity_octocat_last_30d.json --out activity.html
gh-activity render account.json repo.json --theme embed --out combined.html
```

One JSON file renders a single scope; two files render the dual-scope
dashboard. Legacy v1 account exports (no `metadata.scope`) are supported.

## Flags

| Flag | Applies to | Meaning |
| --- | --- | --- |
| `--days N` | all exports | Rolling UTC window, default `30` |
| `--user LOGIN` | `account`, `report` | Target login (default: authenticated viewer) |
| `--repo OWNER/NAME` | `repo`, `report` | Repository; `report` accepts `auto` |
| `--author LOGIN` | `repo` | Case-insensitive author filter |
| `--exclude-bots` | `repo` | Drop bot-authored activities |
| `--no-comments` | `account`, `repo`, `report` | Skip issue/PR comments |
| `--no-visual` | `account`, `repo` | Skip HTML rendering |
| `--exclude-private` | `account`, `report` | Drop private-repository activity |
| `--anonymize` | `account`, `repo`, `report`, `render` | Pseudonymize and redact free text |
| `--hostname HOST` | `account`, `repo`, `report` | GitHub Enterprise Server hostname |
| `--theme standalone\|embed` | all | Dashboard theme (default `standalone`; `t3` is a legacy alias for `embed`) |
| `--also-embed` | `report` | Also write embed-themed combined and repository HTML |
| `--out-dir DIR` | exports | Output directory (default `exports`) |
| `--prefix NAME` | exports | Output filename prefix |
| `--out PATH` | `render` | Output HTML path |

## JSON schema (v2)

Top level:

```jsonc
{
  "metadata": {
    "schema_version": "2.0",
    "scope": "account" | "repository",
    "username": "...",              // account
    "repository": "owner/name",     // repository
    "generated_at": "2026-11-29T...Z",
    "window_days": 30,
    "from_utc": "...Z",
    "to_utc": "...Z",
    "include_comments": true,
    "sources": ["graphql:...", "rest:..."]
  },
  "summary": { ... },
  "activities": [ ... ]
}
```

Every activity carries:

```jsonc
{
  "timestamp": "2026-11-29T14:53:37Z",
  "date": "2026-11-29",
  "type": "commit|pull_request|pull_request_review|issue|repository_created|pr_comment|issue_comment|release",
  "action": "committed",
  "repository": "owner/name",
  "author": "login (canonical, bots end in [bot])",
  "is_bot": false,
  "is_private": false,
  "number": 123,
  "sha": "abcdef1",
  "state": "MERGED",
  "title": "single-line title",
  "additions": 10,
  "deletions": 2,
  "changed_files": 3,
  "url": "https://github.com/...",
  "details": "merged_at=...; labels=bug,ui; language=Python"
}
```

Account `summary` keys:

- `total_activities_exported`, `counts_by_type`
- `github_contribution_totals` (commits, PRs, issues, reviews, repos, restricted)
- `commits_by_repository_graphql`
- `by_repository` (per-type counts)
- `daily_calendar` (per-day exported counts plus `github_contributions`)

Repository `summary` keys:

- `total_activities_exported`, `counts_by_type`
- `by_contributor` (`author`, `is_bot`, `total`, per-type counts)
- `human_vs_bot` (`human_activities`, `bot_activities`, counts of contributors)
- `pr_velocity` (`median_merge_hours`, `merged_count`, commit/PR additions,
  deletions, changed files)
- `top_labels` (`[{"label": "...", "count": N}]`)
- `releases_count`
- `daily_calendar` (per-day exported counts + `active_contributors`)

## CSV schema

RFC 4180 CSV with exactly 17 columns:

```text
timestamp, date, type, action, repository, author, is_bot, is_private,
number, sha, state, title, additions, deletions, changed_files, url, details
```

## Themes

- `embed` — portable host-embedded markup: no hardcoded colours, no viewport
  units, no external assets; only CSS custom properties and `color-mix()`.
  `t3` remains accepted as a backwards-compatible alias.
- `standalone` — self-contained light/dark palette (`prefers-color-scheme` plus
  `data-theme` overrides) and a compact theme switch in the header.

## Examples

`examples/sample_account.json` and `examples/sample_repo.json` are 100%
synthetic 14-day exports using `example.test` placeholder URLs. They contain no
real users, repositories or contributor emails and render fully offline.

## Testing

```sh
PYTHONPATH="$PWD/src" python3 -m unittest discover -s tests -v
```

Unit tests use mocked `gh` responses only; no network calls. When `node` is
available the renderer tests also run `node --check` over the inline dashboard
JavaScript and render the example fixtures offline.

## License

MIT — see [LICENSE](LICENSE).
