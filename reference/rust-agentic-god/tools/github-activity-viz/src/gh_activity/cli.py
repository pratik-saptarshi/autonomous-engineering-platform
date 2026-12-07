"""Command line interface for github-activity-viz."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .exporters.account import export_account_activity
from .exporters.common import write_csv, write_json
from .exporters.repo import export_repository_activity
from .exporters.sanitize import Anonymizer, sanitize_payload
from .visual.renderer import render_dashboard, render_file

THEME_CHOICES = ("standalone", "embed", "t3")
THEME_HELP = (
    "Dashboard theme: 'standalone' is a self-contained light/dark page; "
    "'embed' is portable host-embedded markup (alias: 't3')."
)


def _slug(text: str) -> str:
    safe = "".join(ch if ch.isalnum() else "-" for ch in text.strip().lower())
    while "--" in safe:
        safe = safe.replace("--", "-")
    return safe.strip("-") or "repo"


def _emit(summary: dict) -> None:
    print(json.dumps(summary, indent=2, ensure_ascii=False))


def _write_export(
    payload: dict,
    out_dir: Path,
    prefix: str,
) -> tuple[Path, Path]:
    json_path = write_json(out_dir / f"{prefix}.json", payload)
    csv_path = write_csv(out_dir / f"{prefix}.csv", payload.get("activities") or [])
    return json_path, csv_path


def _render_to(
    datasets: list[dict],
    path: Path,
    theme: str,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_dashboard(datasets, theme=theme), encoding="utf-8")
    return path


def _cmd_account(args: argparse.Namespace) -> int:
    if args.days < 1:
        raise SystemExit("--days must be >= 1")

    payload = export_account_activity(
        user=args.user,
        days=args.days,
        include_comments=not args.no_comments,
        hostname=args.hostname,
    )
    if args.exclude_private or args.anonymize:
        payload = sanitize_payload(
            payload,
            exclude_private=args.exclude_private,
            anonymize=args.anonymize,
        )

    meta = payload["metadata"]
    login = meta["username"]
    prefix = args.prefix or f"github_activity_{login}_last_{args.days}d"
    out_dir = Path(args.out_dir).expanduser()

    json_path, csv_path = _write_export(payload, out_dir, prefix)
    written = {"json": str(json_path), "csv": str(csv_path)}

    if not args.no_visual:
        html_path = _render_to([payload], out_dir / f"{prefix}.html", args.theme)
        written["html"] = str(html_path)

    _emit(
        {
            "scope": "account",
            "username": login,
            "window": f"{meta['from_utc']} -> {meta['to_utc']}",
            **written,
            "total_activities_exported": payload["summary"]["total_activities_exported"],
            "counts_by_type": payload["summary"]["counts_by_type"],
            "github_contribution_totals": payload["summary"][
                "github_contribution_totals"
            ],
        }
    )
    return 0


def _cmd_repo(args: argparse.Namespace) -> int:
    if args.days < 1:
        raise SystemExit("--days must be >= 1")

    payload = export_repository_activity(
        args.repo,
        days=args.days,
        author=args.author,
        exclude_bots=args.exclude_bots,
        include_comments=not args.no_comments,
        hostname=args.hostname,
    )
    if args.anonymize:
        payload = sanitize_payload(payload, anonymize=True)

    meta = payload["metadata"]
    owner, name = str(meta["repository"]).split("/", 1)
    prefix = args.prefix or f"github_repo_{_slug(owner)}_{_slug(name)}_last_{args.days}d"
    out_dir = Path(args.out_dir).expanduser()

    json_path, csv_path = _write_export(payload, out_dir, prefix)
    written = {"json": str(json_path), "csv": str(csv_path)}

    if not args.no_visual:
        html_path = _render_to([payload], out_dir / f"{prefix}.html", args.theme)
        written["html"] = str(html_path)

    _emit(
        {
            "scope": "repository",
            "repository": meta["repository"],
            "window": f"{meta['from_utc']} -> {meta['to_utc']}",
            **written,
            "total_activities_exported": payload["summary"]["total_activities_exported"],
            "counts_by_type": payload["summary"]["counts_by_type"],
            "human_vs_bot": payload["summary"]["human_vs_bot"],
            "pr_velocity": payload["summary"]["pr_velocity"],
        }
    )
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    if args.days < 1:
        raise SystemExit("--days must be >= 1")

    account_payload = export_account_activity(
        user=args.user,
        days=args.days,
        include_comments=not args.no_comments,
        hostname=args.hostname,
    )
    # Filter private activity before auto-selecting the top repository so the
    # report never promotes a private repository into public output.
    if args.exclude_private:
        account_payload = sanitize_payload(
            account_payload, exclude_private=True
        )

    repo = args.repo
    if repo == "auto":
        by_repo = account_payload["summary"].get("by_repository") or []
        if not by_repo:
            raise SystemExit(
                "Could not auto-select a repository: account export has no "
                "repositories (try --repo owner/name or drop --exclude-private)"
            )
        repo = by_repo[0]["repository"]

    repo_payload = export_repository_activity(
        repo,
        days=args.days,
        include_comments=not args.no_comments,
        hostname=args.hostname,
    )
    if args.exclude_private:
        repo_payload = sanitize_payload(repo_payload, exclude_private=True)
        if repo_payload["metadata"].get("is_private"):
            print(
                "Warning: the selected repository is private; "
                "--exclude-private removed all of its activity.",
                file=sys.stderr,
            )

    if args.anonymize:
        mapper = Anonymizer()
        account_payload = sanitize_payload(
            account_payload, anonymize=True, anonymizer=mapper
        )
        repo_payload = sanitize_payload(
            repo_payload, anonymize=True, anonymizer=mapper
        )

    account_meta = account_payload["metadata"]
    login = account_meta["username"]
    repo_meta = repo_payload["metadata"]
    owner, name = str(repo_meta["repository"]).split("/", 1)

    out_dir = Path(args.out_dir).expanduser()
    base = args.prefix or f"github_activity_{_slug(login)}_{_slug(owner)}_{_slug(name)}_last_{args.days}d"
    account_prefix = f"{base}_account" if args.prefix else f"github_activity_{_slug(login)}_last_{args.days}d"
    repo_prefix = f"{base}_repo" if args.prefix else f"github_repo_{_slug(owner)}_{_slug(name)}_last_{args.days}d"

    account_json, account_csv = _write_export(
        account_payload, out_dir, account_prefix
    )
    repo_json, repo_csv = _write_export(repo_payload, out_dir, repo_prefix)

    account_html = _render_to(
        [account_payload], out_dir / f"{account_prefix}.html", args.theme
    )
    repo_html = _render_to(
        [repo_payload], out_dir / f"{repo_prefix}.html", args.theme
    )
    combined_html = _render_to(
        [account_payload, repo_payload], out_dir / f"{base}.html", args.theme
    )

    extra = {}
    if getattr(args, "also_embed", False):
        extra["combined_embed"] = str(
            _render_to(
                [account_payload, repo_payload],
                out_dir / f"{base}_embed.html",
                "embed",
            )
        )
        extra["repository_embed"] = str(
            _render_to([repo_payload], out_dir / f"{repo_prefix}_embed.html", "embed")
        )
    if getattr(args, "also_t3", False):
        extra["combined_t3"] = str(
            _render_to(
                [account_payload, repo_payload],
                out_dir / f"{base}_t3.html",
                "t3",
            )
        )
        extra["repository_t3"] = str(
            _render_to([repo_payload], out_dir / f"{repo_prefix}_t3.html", "t3")
        )

    _emit(
        {
            "scope": "report",
            "username": login,
            "repository": repo_meta["repository"],
            "window": f"{account_meta['from_utc']} -> {account_meta['to_utc']}",
            "json": [str(account_json), str(repo_json)],
            "csv": [str(account_csv), str(repo_csv)],
            "html": {
                "account": str(account_html),
                "repository": str(repo_html),
                "combined": str(combined_html),
                **extra,
            },
            "account_activities": account_payload["summary"][
                "total_activities_exported"
            ],
            "repository_activities": repo_payload["summary"][
                "total_activities_exported"
            ],
        }
    )
    return 0


def _cmd_render(args: argparse.Namespace) -> int:
    inputs = [Path(value).expanduser() for value in args.inputs]
    if len(inputs) not in (1, 2):
        raise SystemExit("render expects 1 or 2 JSON input files")

    if args.out:
        out_path = Path(args.out).expanduser()
    elif len(inputs) == 1:
        out_path = inputs[0].with_suffix(".html")
    else:
        out_path = inputs[0].with_name(inputs[0].stem + "_combined.html")

    written = render_file(
        inputs, out_path, theme=args.theme, anonymize=args.anonymize
    )
    _emit(
        {
            "html": str(written),
            "inputs": [str(p) for p in inputs],
            "theme": args.theme,
            "anonymize": bool(args.anonymize),
        }
    )
    return 0


def _add_theme(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--theme", choices=THEME_CHOICES, default="standalone", help=THEME_HELP
    )


def _add_hostname(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--hostname",
        default=None,
        help=(
            "GitHub Enterprise Server hostname, e.g. ghe.example.com "
            "(default: github.com)"
        ),
    )


def _add_privacy(parser: argparse.ArgumentParser, *, private: bool = True) -> None:
    if private:
        parser.add_argument(
            "--exclude-private",
            action="store_true",
            help="Drop activity from private repositories before writing output",
        )
    parser.add_argument(
        "--anonymize",
        action="store_true",
        help=(
            "Pseudonymize users, bots and repositories and redact titles, URLs, "
            "SHAs and free text while keeping analytical details"
        ),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gh-activity",
        description=(
            "Export GitHub account/repository activity to JSON and CSV and render "
            "self-contained HTML dashboards."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    account = sub.add_parser("account", help="Export account-level activity")
    account.add_argument("--user", default=None, help="GitHub login (default: authenticated viewer)")
    account.add_argument("--days", type=int, default=30, help="Lookback window in days (default: 30)")
    account.add_argument("--out-dir", default="exports", help="Output directory (default: exports)")
    account.add_argument("--prefix", default=None, help="Output filename prefix")
    account.add_argument("--no-comments", action="store_true", help="Exclude issue/PR comments")
    account.add_argument("--no-visual", action="store_true", help="Skip HTML rendering")
    _add_hostname(account)
    _add_privacy(account)
    _add_theme(account)
    account.set_defaults(func=_cmd_account)

    repo = sub.add_parser("repo", help="Export repository-level activity")
    repo.add_argument("repo", help="Repository as owner/name")
    repo.add_argument("--days", type=int, default=30, help="Lookback window in days (default: 30)")
    repo.add_argument("--author", default=None, help="Only include this author (case-insensitive)")
    repo.add_argument("--exclude-bots", action="store_true", help="Drop bot-authored activities")
    repo.add_argument("--no-comments", action="store_true", help="Exclude issue/PR comments")
    repo.add_argument("--out-dir", default="exports", help="Output directory (default: exports)")
    repo.add_argument("--prefix", default=None, help="Output filename prefix")
    repo.add_argument("--no-visual", action="store_true", help="Skip HTML rendering")
    _add_hostname(repo)
    _add_privacy(repo, private=False)
    _add_theme(repo)
    repo.set_defaults(func=_cmd_repo)

    report = sub.add_parser(
        "report", help="Export account + repository and render combined dashboards"
    )
    report.add_argument("--user", default=None, help="GitHub login (default: authenticated viewer)")
    report.add_argument(
        "--repo",
        default="auto",
        help="Repository as owner/name, or 'auto' for the account's top repository",
    )
    report.add_argument("--days", type=int, default=30, help="Lookback window in days (default: 30)")
    report.add_argument("--out-dir", default="exports", help="Output directory (default: exports)")
    report.add_argument("--prefix", default=None, help="Output filename prefix")
    report.add_argument("--no-comments", action="store_true", help="Exclude issue/PR comments")
    _add_hostname(report)
    _add_privacy(report)
    _add_theme(report)
    report.add_argument(
        "--also-embed",
        action="store_true",
        help="Also write portable embed-themed combined and repository HTML",
    )
    report.add_argument(
        "--also-t3",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    report.set_defaults(func=_cmd_report)

    render = sub.add_parser("render", help="Render JSON export(s) to HTML")
    render.add_argument("inputs", nargs="+", help="1 or 2 export JSON files")
    render.add_argument("--out", default=None, help="Output HTML path")
    _add_theme(render)
    render.add_argument(
        "--anonymize",
        action="store_true",
        help="Pseudonymize the input payload(s) before rendering",
    )
    render.set_defaults(func=_cmd_render)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args) or 0)
