"""Render single-scope or unified dual-scope HTML dashboards."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from .assets import BASE_CSS, JS, STANDALONE_CSS
from .metrics import build_payload
from ..exporters.sanitize import Anonymizer, sanitize_payload

THEMES = ("standalone", "embed")
THEME_ALIASES = {"t3": "embed"}


def normalize_theme(theme: str) -> str:
    """Return the canonical theme name, accepting ``t3`` as a legacy alias."""

    normalized = THEME_ALIASES.get(theme, theme)
    if normalized not in THEMES:
        raise ValueError(f"theme must be one of {THEMES}, got {theme!r}")
    return normalized


def _title_for(datasets: list[dict[str, Any]]) -> str:
    if not datasets:
        return "GitHub Activity"
    names = []
    for data in datasets:
        meta = data.get("metadata") or {}
        if str(meta.get("scope")) == "repository":
            names.append(str(meta.get("repository") or "repository"))
        else:
            names.append(str(meta.get("username") or "account"))
    return "GitHub Activity \u2014 " + " + ".join(names)


def render_dashboard(
    datasets: dict[str, Any] | list[dict[str, Any]],
    theme: str = "embed",
) -> str:
    """Render a self-contained dashboard from one or two export payloads.

    ``theme="embed"`` (alias ``"t3"``) emits markup that uses only host CSS
    variables and no external assets, so it can be embedded anywhere.
    ``theme="standalone"`` adds a self-contained light/dark palette and a
    header theme switch.
    """

    theme = normalize_theme(theme)

    if isinstance(datasets, dict):
        datasets = [datasets]

    payload = build_payload(datasets)
    payload_json = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    payload_json = payload_json.replace("</", "<\\/")

    title = _title_for(datasets)
    theme_css = STANDALONE_CSS if theme == "standalone" else ""
    theme_button = (
        '<button class="themebtn" id="theme-btn" type="button" '
        'aria-label="Toggle light and dark theme">Theme</button>'
        if theme == "standalone"
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
{BASE_CSS}
{theme_css}
</style>
</head>
<body>
<div class="stack">
  <header class="topbar">
    <div class="brand">
      <span class="glyph" aria-hidden="true"></span>
      <div class="brandtext">
        <div class="title" id="title">{html.escape(title)}</div>
        <div class="subtitle" id="subtitle"></div>
      </div>
    </div>
    <div class="topright">
      <div class="switch" id="tabs" role="tablist" aria-label="Scope"></div>
      {theme_button}
    </div>
  </header>
  <div id="app"></div>
</div>
<div class="tip" id="tip" role="tooltip"></div>
<script id="payload" type="application/json">{payload_json}</script>
<script>
{JS}
</script>
</body>
</html>
"""


def render_file(
    inputs: list[str | Path],
    out: str | Path,
    theme: str = "standalone",
    anonymize: bool = False,
) -> Path:
    """Load one or two export JSON files, render, and write the HTML."""

    datasets: list[dict[str, Any]] = []
    mapper = Anonymizer() if anonymize else None
    for entry in inputs:
        path = Path(entry).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"Input file not found: {path}")
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if anonymize:
            data = sanitize_payload(data, anonymize=True, anonymizer=mapper)
        datasets.append(data)

    markup = render_dashboard(datasets, theme=theme)
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(markup, encoding="utf-8")
    return out_path
