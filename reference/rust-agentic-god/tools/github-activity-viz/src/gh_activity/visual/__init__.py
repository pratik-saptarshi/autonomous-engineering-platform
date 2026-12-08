"""HTML/SVG dashboards for GitHub activity exports."""

from __future__ import annotations

from .metrics import build_payload, build_tab
from .renderer import render_dashboard

__all__ = ["render_dashboard", "build_payload", "build_tab"]
