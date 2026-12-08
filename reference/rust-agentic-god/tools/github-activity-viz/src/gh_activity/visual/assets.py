"""CSS and JavaScript assets for the dashboards.

The base stylesheet is theme-agnostic: it references only CSS custom properties
so the same markup works inside an embedding host theme and under the standalone
palette. The embed output must stay free of hardcoded colours, viewport-height
units and external assets, which is why the standalone palette lives in its own
separate block.
"""

from __future__ import annotations

BASE_CSS = """
* { box-sizing: border-box; }
html, body { margin: 0; }
body {
    font-family: var(--font-sans);
    color: var(--foreground);
    font-size: 13px;
    line-height: 1.4;
    -webkit-font-smoothing: antialiased;
}
.stack {
    display: flex;
    flex-direction: column;
    gap: 12px;
    width: 100%;
    max-width: 728px;
    margin: 0 auto;
}
.topbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
}
.brand { display: flex; align-items: center; gap: 9px; min-width: 0; }
.glyph {
    width: 26px; height: 26px; flex: 0 0 auto;
    border-radius: calc(var(--radius) * 0.7);
    border: 1px solid var(--border);
    background: linear-gradient(135deg, color-mix(in srgb, var(--chart-1) 85%, var(--card)), color-mix(in srgb, var(--chart-2) 85%, var(--card)));
}
.brandtext { min-width: 0; }
.title {
    font-size: 14px; font-weight: 650; letter-spacing: -.01em;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.subtitle {
    font-size: 10.5px; color: var(--muted-foreground);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.topright { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.switch {
    display: inline-flex; align-items: center; gap: 2px;
    background: var(--secondary); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 2px;
}
.tab {
    font-family: var(--font-sans); font-size: 10.5px; font-weight: 600;
    border: 0; background: transparent; color: var(--muted-foreground);
    padding: 5px 10px; border-radius: calc(var(--radius) * 0.7);
    cursor: pointer; white-space: nowrap;
}
.tab.on {
    background: var(--card); color: var(--foreground);
    box-shadow: 0 1px 2px var(--border);
}
.tab.single { cursor: default; }
.themebtn {
    font-family: var(--font-mono); font-size: 10px;
    border: 1px solid var(--border); border-radius: var(--radius);
    background: var(--secondary); color: var(--muted-foreground);
    padding: 5px 9px; cursor: pointer;
}
.card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 16px;
}
.repostrip {
    display: flex; align-items: center; justify-content: space-between;
    gap: 10px; flex-wrap: wrap;
    background: var(--card); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 9px 12px;
}
.repoinfo { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
.reponame {
    font-family: var(--font-mono); font-size: 11px; font-weight: 600;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 320px;
}
.chip {
    font-family: var(--font-mono); font-size: 9.5px; color: var(--muted-foreground);
    background: var(--secondary); border: 1px solid var(--border);
    border-radius: calc(var(--radius) * 0.7); padding: 2px 6px; white-space: nowrap;
}
.filters { display: inline-flex; gap: 2px; background: var(--secondary); border: 1px solid var(--border); border-radius: var(--radius); padding: 2px; }
.fbtn {
    font-family: var(--font-sans); font-size: 10px; font-weight: 600;
    border: 0; background: transparent; color: var(--muted-foreground);
    padding: 4px 9px; border-radius: calc(var(--radius) * 0.7); cursor: pointer; white-space: nowrap;
}
.fbtn.on { background: var(--card); color: var(--foreground); box-shadow: 0 1px 2px var(--border); }
.kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }
.kpi .lbl {
    font-size: 9.5px; font-weight: 650; letter-spacing: .08em; text-transform: uppercase;
    color: var(--muted-foreground); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.kpi .val {
    font-family: var(--font-mono); font-variant-numeric: tabular-nums;
    font-size: 25px; font-weight: 600; letter-spacing: -.02em; line-height: 1.15;
    margin-top: 6px; white-space: nowrap;
}
.kpi .sub {
    margin-top: 3px; font-size: 9.5px; color: var(--muted-foreground);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.grid2 { display: grid; gap: 12px; }
.mid { grid-template-columns: 1fr 1.25fr; }
.bottom { grid-template-columns: 1fr 1fr; }
.chead { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.ctitle { font-size: 12px; font-weight: 650; letter-spacing: .045em; text-transform: uppercase; margin: 0; }
.hsub { font-size: 10.5px; color: var(--muted-foreground); margin-top: 2px; }
.badge {
    font-family: var(--font-mono); font-size: 10px; color: var(--muted-foreground);
    border: 1px solid var(--border); border-radius: var(--radius); padding: 2px 8px; white-space: nowrap;
}
.legend { display: flex; flex-wrap: wrap; gap: 6px; margin: 10px 0 2px; }
.lg {
    display: inline-flex; align-items: center; gap: 5px;
    font-family: var(--font-sans); font-size: 10.5px; line-height: 1;
    color: var(--muted-foreground); background: var(--secondary);
    border: 1px solid var(--border); border-radius: var(--radius);
    padding: 4px 7px; cursor: pointer;
}
.lg .sw { width: 8px; height: 8px; border-radius: calc(var(--radius) * 0.5); display: inline-block; }
.lg .sw.line { width: 12px; height: 0; border-top: 2px dashed var(--foreground); border-radius: 0; opacity: .7; }
.lg.off { opacity: .38; border-style: dashed; }
.lg.reset { margin-left: auto; }
.chart-scroll { position: relative; margin-top: 6px; }
.chart-scroll svg { display: block; width: 100%; height: 220px; }
.rowlist { display: flex; flex-direction: column; gap: 8px; margin-top: 9px; }
.type-row, .repo-row { display: flex; flex-direction: column; gap: 4px; }
.row-top { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
.tname {
    font-size: 11px; min-width: 0; overflow: hidden;
    text-overflow: ellipsis; white-space: nowrap;
}
.ttrack { display: block; height: 7px; background: var(--secondary); border-radius: calc(var(--radius) * 0.5); overflow: hidden; }
.tfill { display: block; height: 7px; border-radius: calc(var(--radius) * 0.5); }
.tval {
    font-family: var(--font-mono); font-size: 10px; font-variant-numeric: tabular-nums;
    color: var(--muted-foreground); white-space: nowrap; flex-shrink: 0;
}
.rname {
    font-size: 10.5px; min-width: 0; overflow: hidden;
    overflow-wrap: normal; text-overflow: ellipsis; white-space: nowrap;
    display: inline-flex; align-items: center; gap: 5px;
}
.botpill {
    font-family: var(--font-mono); font-size: 8px; letter-spacing: .06em;
    color: var(--muted-foreground); background: var(--secondary);
    border: 1px solid var(--border); border-radius: calc(var(--radius) * 0.5);
    padding: 1px 4px; flex: 0 0 auto;
}
.rtrack { display: block; height: 8px; background: var(--secondary); border-radius: calc(var(--radius) * 0.5); overflow: hidden; }
.rbar { display: flex; height: 8px; border-radius: calc(var(--radius) * 0.5); overflow: hidden; }
.rseg { display: block; height: 8px; }
.rval {
    font-family: var(--font-mono); font-size: 10px; font-variant-numeric: tabular-nums;
    color: var(--muted-foreground); white-space: nowrap; flex-shrink: 0;
}
.oblock + .oblock { margin-top: 11px; padding-top: 11px; border-top: 1px solid var(--border); }
.oline { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.oname { font-size: 11px; font-weight: 600; }
.ometa { font-family: var(--font-mono); font-size: 10px; color: var(--muted-foreground); white-space: nowrap; }
.sbar { display: flex; height: 7px; background: var(--secondary); border-radius: calc(var(--radius) * 0.5); overflow: hidden; margin-top: 6px; }
.seg { display: block; height: 7px; }
.olegend { display: flex; flex-wrap: wrap; gap: 3px 10px; margin-top: 5px; font-size: 10px; color: var(--muted-foreground); }
.dot { width: 7px; height: 7px; border-radius: calc(var(--radius) * 0.5); display: inline-block; margin-right: 4px; }
.note { font-family: var(--font-mono); font-size: 10px; color: var(--muted-foreground); margin-top: 5px; }
.dow { display: grid; grid-template-columns: repeat(7, 1fr); gap: 8px; height: 96px; align-items: end; margin-top: 8px; }
.dowcol { display: flex; flex-direction: column; justify-content: flex-end; align-items: center; gap: 4px; height: 96px; }
.dowbar { width: 100%; max-width: 30px; border-radius: calc(var(--radius) * 0.5); display: block; }
.dowcount {
    font-family: var(--font-mono); font-size: 9px; font-variant-numeric: tabular-nums;
    color: var(--muted-foreground); line-height: 1;
}
.dowlab { font-family: var(--font-mono); font-size: 9px; color: var(--muted-foreground); line-height: 1; }
.dowcol.peak .dowcount, .dowcol.peak .dowlab { color: var(--foreground); font-weight: 600; }
.hhead { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin-top: 10px; }
.hlbl {
    font-size: 9.5px; font-weight: 650; letter-spacing: .07em; text-transform: uppercase;
    color: var(--muted-foreground);
}
.hlegend { display: inline-flex; align-items: center; gap: 4px; font-family: var(--font-mono); font-size: 9px; color: var(--muted-foreground); }
.hsw { display: inline-block; width: 9px; height: 9px; border-radius: calc(var(--radius) * 0.35); border: 1px solid var(--border); }
.heat { display: grid; grid-template-columns: repeat(24, minmax(0, 1fr)); gap: 2px; margin-top: 8px; }
.hcell { display: block; height: 22px; border-radius: calc(var(--radius) * 0.4); border: 1px solid var(--border); }
.hlabels { display: flex; justify-content: space-between; font-family: var(--font-mono); font-size: 9px; color: var(--muted-foreground); margin-top: 4px; }
.cad-sum { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-top: 10px; }
.cad-cell { background: var(--secondary); border: 1px solid var(--border); border-radius: var(--radius); padding: 6px 8px; }
.cad-k {
    font-size: 9px; font-weight: 650; letter-spacing: .07em; text-transform: uppercase;
    color: var(--muted-foreground);
}
.cad-v {
    font-family: var(--font-mono); font-size: 11px; font-variant-numeric: tabular-nums;
    margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.footnote {
    font-family: var(--font-mono); font-size: 9.5px; color: var(--muted-foreground);
    text-align: center;
}
.tip {
    position: fixed; z-index: 20; pointer-events: none; display: none;
    background: var(--popover); color: var(--popover-foreground);
    border: 1px solid var(--border); border-radius: var(--radius);
    padding: 6px 8px; font-size: 10.5px; line-height: 1.45;
    max-width: 260px;
    box-shadow: 0 4px 14px var(--border);
}
@media (max-width: 620px) {
    .kpis { grid-template-columns: 1fr 1fr; }
    .mid, .bottom { grid-template-columns: 1fr; }
    .kpi .val { font-size: 22px; }
    .lg { padding: 4px 6px; }
    .chart-scroll { overflow-x: auto; }
    .chart-scroll svg { min-width: 600px; }
}
""".strip()

STANDALONE_CSS = """
:root {
    --background: #f7f8fa;
    --foreground: #17191c;
    --muted: #eef0f3;
    --muted-foreground: #626a75;
    --card: #ffffff;
    --popover: #ffffff;
    --popover-foreground: #17191c;
    --secondary: #f1f3f6;
    --border: #dde1e6;
    --primary: #2457d6;
    --accent: #eaf0ff;
    --success: #157347;
    --warning: #a15c07;
    --info: #0e7490;
    --destructive: #b42318;
    --chart-1: #2457d6;
    --chart-2: #7b3fd4;
    --chart-3: #0e8a9c;
    --chart-4: #178246;
    --chart-5: #c26a0a;
    --chart-6: #c22a6e;
    --radius: 8px;
    --font-sans: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    --font-mono: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
}
@media (prefers-color-scheme: dark) {
    :root:not([data-theme="light"]) {
        --background: #111316;
        --foreground: #e8eaed;
        --muted: #1a1d21;
        --muted-foreground: #9aa3ad;
        --card: #171a1e;
        --popover: #1c2025;
        --popover-foreground: #e8eaed;
        --secondary: #1f2329;
        --border: #2c323a;
        --primary: #6f9bff;
        --accent: #1b2740;
        --success: #4ade80;
        --warning: #fbbf24;
        --info: #38bdf8;
        --destructive: #f87171;
        --chart-1: #6f9bff;
        --chart-2: #b18cff;
        --chart-3: #4fd1e0;
        --chart-4: #56d68a;
        --chart-5: #f0a94b;
        --chart-6: #f472b6;
    }
}
:root[data-theme="dark"] {
    --background: #111316;
    --foreground: #e8eaed;
    --muted: #1a1d21;
    --muted-foreground: #9aa3ad;
    --card: #171a1e;
    --popover: #1c2025;
    --popover-foreground: #e8eaed;
    --secondary: #1f2329;
    --border: #2c323a;
    --primary: #6f9bff;
    --accent: #1b2740;
    --success: #4ade80;
    --warning: #fbbf24;
    --info: #38bdf8;
    --destructive: #f87171;
    --chart-1: #6f9bff;
    --chart-2: #b18cff;
    --chart-3: #4fd1e0;
    --chart-4: #56d68a;
    --chart-5: #f0a94b;
    --chart-6: #f472b6;
}
:root[data-theme="light"] {
    --background: #f7f8fa;
    --foreground: #17191c;
    --muted: #eef0f3;
    --muted-foreground: #626a75;
    --card: #ffffff;
    --popover: #ffffff;
    --popover-foreground: #17191c;
    --secondary: #f1f3f6;
    --border: #dde1e6;
    --primary: #2457d6;
    --accent: #eaf0ff;
    --success: #157347;
    --warning: #a15c07;
    --info: #0e7490;
    --destructive: #b42318;
    --chart-1: #2457d6;
    --chart-2: #7b3fd4;
    --chart-3: #0e8a9c;
    --chart-4: #178246;
    --chart-5: #c26a0a;
    --chart-6: #c22a6e;
}
body {
    background: var(--background);
    padding: 24px 16px 32px;
}
.stack { gap: 14px; }
""".strip()

JS = r"""
(function () {
    'use strict';
    var payloadEl = document.getElementById('payload');
    if (!payloadEl) { return; }
    var payload = JSON.parse(payloadEl.textContent);
    var tabs = payload.tabs || [];
    if (!tabs.length) { return; }

    var DOW = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
    var SERIES = [
        { key: 'comments', label: 'Comments', fill: 'var(--chart-1)' },
        { key: 'pull_request', label: 'PRs', fill: 'var(--chart-2)' },
        { key: 'issue', label: 'Issues', fill: 'var(--chart-3)' },
        { key: 'commit', label: 'Commits', fill: 'var(--chart-4)' },
        { key: 'other', label: 'Repos & Reviews', fill: 'var(--chart-5)' }
    ];
    // The aggregated bucket means different things per scope: an account
    // creates/follows repos and reviews PRs, a repository ships releases.
    function seriesFor(tab) {
        return SERIES.map(function (s) {
            if (s.key !== 'other') { return s; }
            return {
                key: s.key,
                label: tab.kind === 'repository' ? 'Reviews & Releases' : 'Repos & Reviews',
                fill: s.fill
            };
        });
    }
    var PR_STATES = [
        { key: 'MERGED', label: 'Merged', color: 'var(--success)' },
        { key: 'CLOSED', label: 'Closed', color: 'var(--muted-foreground)' },
        { key: 'OPEN', label: 'Open', color: 'var(--info)' }
    ];
    var ISSUE_STATES = [
        { key: 'CLOSED', label: 'Closed', color: 'var(--success)' },
        { key: 'OPEN', label: 'Open', color: 'var(--warning)' }
    ];
    var REVIEW_STATES = [
        { key: 'CHANGES_REQUESTED', label: 'Changes req', color: 'var(--warning)' },
        { key: 'COMMENTED', label: 'Commented', color: 'var(--chart-1)' },
        { key: 'APPROVED', label: 'Approved', color: 'var(--success)' },
        { key: 'DISMISSED', label: 'Dismissed', color: 'var(--muted-foreground)' }
    ];
    var REPO_STATES = [
        { key: 'FORK', label: 'Fork', color: 'var(--chart-5)' },
        { key: 'SOURCE', label: 'Source', color: 'color-mix(in srgb, var(--chart-5) 55%, var(--secondary))' }
    ];
    var LABEL_COLORS = [
        'var(--chart-1)', 'var(--chart-2)', 'var(--chart-3)',
        'var(--chart-4)', 'var(--chart-5)', 'var(--chart-6)'
    ];
    var ROW_SEGMENTS = [
        { key: 'comments', color: 'var(--chart-1)' },
        { key: 'pull_request', color: 'var(--chart-2)' },
        { key: 'issue', color: 'var(--chart-3)' },
        { key: 'commit', color: 'var(--chart-4)' },
        { key: 'other', color: 'var(--chart-5)' }
    ];

    var state = { tab: 0, filter: {} };
    var visible = {};
    tabs.forEach(function (tab, index) {
        if (index === 0) { state.tab = 0; }
        state.filter[tab.id] = 'all';
        visible[tab.id] = {
            comments: true, pull_request: true, issue: true,
            commit: true, other: true, gh: true
        };
    });

    function esc(value) {
        return String(value === null || value === undefined ? '' : value)
            .split('&').join('&amp;')
            .split('<').join('&lt;')
            .split('>').join('&gt;')
            .split('"').join('&quot;');
    }

    function fmtInt(value) {
        var num = Number(value) || 0;
        return num.toLocaleString('en-US');
    }

    function plural(value, one, many) {
        return fmtInt(value) + ' ' + (Number(value) === 1 ? one : many);
    }

    function fmtCompact(value) {
        var num = Number(value) || 0;
        if (Math.abs(num) >= 1000000000) { return (num / 1000000000).toFixed(2) + 'B'; }
        if (Math.abs(num) >= 1000000) { return (num / 1000000).toFixed(2) + 'M'; }
        if (Math.abs(num) >= 1000) { return (num / 1000).toFixed(1) + 'k'; }
        return String(Math.round(num));
    }

    function pct(part, whole) {
        return whole ? (part / whole) * 100 : 0;
    }

    function fmtHours(hours) {
        if (hours === null || hours === undefined) { return 'n/a'; }
        if (hours >= 24) { return (hours / 24).toFixed(1) + 'd'; }
        return Number(hours).toFixed(1) + 'h';
    }

    function niceMax(value) {
        if (!(value > 0)) { return 4; }
        var exp = Math.pow(10, Math.floor(Math.log10(value)));
        var frac = value / exp;
        if (frac <= 1) { return exp; }
        if (frac <= 2) { return 2 * exp; }
        if (frac <= 2.5) { return 2.5 * exp; }
        if (frac <= 5) { return 5 * exp; }
        return 10 * exp;
    }

    function currentTab() { return tabs[state.tab] || tabs[0]; }

    function currentBundle() {
        var tab = currentTab();
        var key = state.filter[tab.id] || 'all';
        return tab.bundles[key] || tab.bundles.all;
    }

    function kpi(label, value, sub, tip) {
        return '<div class="card kpi" data-tip="' + esc(tip || (label + ': ' + value)) + '">' +
            '<div class="lbl">' + esc(label) + '</div>' +
            '<div class="val">' + esc(value) + '</div>' +
            '<div class="sub">' + esc(sub) + '</div>' +
            '</div>';
    }

    function renderTabs() {
        var box = document.getElementById('tabs');
        if (!box) { return; }
        box.innerHTML = tabs.map(function (tab, index) {
            var on = index === state.tab ? ' on' : '';
            var single = tabs.length < 2 ? ' single' : '';
            return '<button type="button" role="tab" class="tab' + on + single +
                '" data-tab="' + index + '" aria-selected="' + (index === state.tab ? 'true' : 'false') + '">' +
                esc(tab.label) + '</button>';
        }).join('');
        var buttons = box.querySelectorAll('[data-tab]');
        for (var i = 0; i < buttons.length; i++) {
            buttons[i].addEventListener('click', function () {
                var next = Number(this.getAttribute('data-tab'));
                if (!isNaN(next) && next !== state.tab) {
                    state.tab = next;
                    render();
                }
            });
        }
    }

    function repoStrip(tab) {
        if (tab.kind !== 'repository') { return ''; }
        var repo = tab.repo || {};
        var chips = [];
        if (repo.language) { chips.push('<span class="chip">' + esc(repo.language) + '</span>'); }
        if (repo.branch) { chips.push('<span class="chip">' + esc(repo.branch) + '</span>'); }
        chips.push('<span class="chip">stars ' + fmtCompact(repo.stars) + '</span>');
        chips.push('<span class="chip">forks ' + fmtCompact(repo.forks) + '</span>');
        if (repo.is_private) { chips.push('<span class="chip">private</span>'); }
        var filters = '';
        if (tab.bundles.humans_only) {
            var active = state.filter[tab.id] || 'all';
            filters = '<div class="filters" role="group" aria-label="Contributor filter">' +
                '<button type="button" class="fbtn' + (active === 'all' ? ' on' : '') + '" data-filter="all">All (incl. bots)</button>' +
                '<button type="button" class="fbtn' + (active === 'humans_only' ? ' on' : '') + '" data-filter="humans_only">Humans only</button>' +
                '</div>';
        }
        return '<div class="repostrip">' +
            '<div class="repoinfo"><span class="reponame">' + esc(repo.name || '') + '</span>' + chips.join('') + '</div>' +
            filters + '</div>';
    }

    function renderKpis(bundle, tab) {
        var cards = [];
        var activeSub = bundle.active_days + '/' + bundle.calendar_days + ' active';
        var exportedSub = tab.kind === 'repository'
            ? plural(bundle.commit_count, 'commit', 'commits') + ' · ' + activeSub
            : plural(bundle.repo_count, 'repo', 'repos') + ' · ' + activeSub;
        cards.push(kpi(
            'Exported', fmtInt(bundle.total_rows),
            exportedSub,
            'Exported rows: ' + fmtInt(bundle.total_rows) + ' · ' + activeSub
        ));
        if (tab.kind === 'account') {
            cards.push(kpi(
                'GH Contribs', fmtInt(bundle.gh_total),
                bundle.window_label + ' UTC',
                'GitHub contributions: ' + fmtInt(bundle.gh_total) + ' · ' + plural(bundle.gh_commits, 'commit', 'commits')
            ));
        } else {
            var hb = bundle.human_vs_bot || {};
            cards.push(kpi(
                'Contributors', fmtInt(bundle.contributor_count),
                (hb.human_contributors || 0) + ' human · ' + (hb.bot_contributors || 0) + ' bot',
                'Contributors: ' + fmtInt(bundle.contributor_count)
            ));
        }
        var prSub = Math.round(bundle.merge_rate) + '% merged';
        if (bundle.median_merge_hours !== null && bundle.median_merge_hours !== undefined) {
            prSub += ' · ' + fmtHours(bundle.median_merge_hours) + ' median';
        }
        cards.push(kpi(
            'Pull requests', fmtInt(bundle.pr_total), prSub,
            'Pull requests: ' + fmtInt(bundle.pr_total) + ' · ' + fmtInt(bundle.pr_merged) + ' merged'
        ));
        cards.push(kpi(
            'Issues & reviews', fmtInt(bundle.issue_total + bundle.review_total),
            bundle.issue_total + ' issues · ' + bundle.review_total + ' reviews',
            'Issues & reviews: ' + (bundle.issue_total + bundle.review_total)
        ));
        return '<div class="kpis">' + cards.join('') + '</div>';
    }

    function chartCard(bundle, tab) {
        var peak = bundle.peak ? ('Peak: ' + bundle.peak.label + ' · ' + fmtInt(bundle.peak_value) + ' items') : 'No activity in window';
        var legend = seriesFor(tab).map(function (s) {
            return '<button class="lg" type="button" data-series="' + s.key + '" aria-pressed="true">' +
                '<span class="sw" style="background:' + s.fill + '"></span>' + esc(s.label) + '</button>';
        }).join('');
        if (bundle.has_gh) {
            legend += '<button class="lg" type="button" data-series="gh" aria-pressed="true">' +
                '<span class="sw line"></span>GH Contribs</button>';
        }
        legend += '<button class="lg reset" type="button" data-series="reset">Reset</button>';
        return '<div class="card">' +
            '<div class="chead"><div><h2 class="ctitle">Daily Activity Trend</h2>' +
            '<div class="hsub">' + bundle.calendar_days + ' calendar days · exported rows stacked' +
            (bundle.has_gh ? ' · GH contribs dashed' : '') + '</div></div>' +
            '<span class="badge">' + esc(peak) + '</span></div>' +
            '<div class="legend" role="group" aria-label="Chart series filters">' + legend + '</div>' +
            '<div class="chart-scroll"><svg id="daily-svg" viewBox="0 0 680 220" role="img" aria-label="Stacked daily activity"></svg></div>' +
            '</div>';
    }

    function typeCard(bundle) {
        var maxType = 1;
        bundle.type_rows.forEach(function (row) {
            if (row.count > maxType) { maxType = row.count; }
        });
        var rows = bundle.type_rows.map(function (row) {
            var width = Math.max(pct(row.count, maxType), 1.2);
            var pctText = Number(row.pct).toFixed(1) + '%';
            return '<div class="type-row" data-tip="' + esc(row.label + ': ' + fmtInt(row.count) + ' (' + pctText + ')') + '">' +
                '<div class="row-top"><span class="tname">' + esc(row.label) + '</span>' +
                '<span class="tval">' + fmtInt(row.count) + ' · ' + pctText + '</span></div>' +
                '<span class="ttrack"><span class="tfill" style="width:' + width.toFixed(2) + '%;background:' + row.color + '"></span></span>' +
                '</div>';
        }).join('');
        return '<div class="card"><h2 class="ctitle">Activity by Type</h2>' +
            '<div class="hsub">' + fmtInt(bundle.count_total) + ' items across ' + bundle.type_rows.length + ' types</div>' +
            '<div class="rowlist">' + rows + '</div></div>';
    }

    function stackedRows(rows, maxTotal, prefixKey) {
        return rows.map(function (row) {
            var segments = ROW_SEGMENTS.map(function (seg) {
                var count = Number(row[seg.key]) || 0;
                if (count <= 0) { return ''; }
                return '<span class="rseg" style="flex:' + count + ' 0 0;background:' + seg.color + '" ' +
                    'data-tip="' + esc(row.name + ' · ' + seg.key + ': ' + fmtInt(count)) + '"></span>';
            }).join('');
            var bot = row.is_bot ? '<span class="botpill">BOT</span>' : '';
            var width = Math.max(pct(row.total, maxTotal), 1.2);
            var tip = row.name + ' · ' + fmtInt(row.total) + ' items · comments ' +
                fmtInt(row.comments) + ' · PRs ' + fmtInt(row.pull_request) +
                ' · issues ' + fmtInt(row.issue) + ' · commits ' + fmtInt(row.commit) +
                ' · other ' + fmtInt(row.other);
            return '<div class="repo-row" data-tip="' + esc(tip) + '">' +
                '<div class="row-top"><span class="rname">' + esc(row.name) + bot + '</span>' +
                '<span class="rval">' + fmtInt(row.total) + '</span></div>' +
                '<span class="rtrack"><span class="rbar" style="width:' + width.toFixed(2) + '%">' + segments + '</span></span>' +
                '</div>';
        }).join('');
    }

    function rowsCard(bundle, tab) {
        var isAccount = tab.kind === 'account';
        var rows = isAccount ? bundle.repo_rows : bundle.contributor_rows;
        var title = isAccount ? 'Top 8 Repositories' : 'Top 8 Contributors';
        var sub = isAccount ? 'Stacked mix · hover a row for exact breakdown' : 'All activity · BOT marks automation accounts';
        return '<div class="card"><h2 class="ctitle">' + title + '</h2>' +
            '<div class="hsub">' + sub + '</div>' +
            '<div class="rowlist">' + stackedRows(rows, bundle.max_row_total, title) + '</div></div>';
    }

    function outcomeBlock(name, meta, segments, note) {
        var total = 0;
        segments.forEach(function (seg) { total += Number(seg.count) || 0; });
        if (!total) { total = 1; }
        var bar = segments.map(function (seg) {
            var count = Number(seg.count) || 0;
            if (count <= 0) { return ''; }
            return '<span class="seg" style="width:' + pct(count, total).toFixed(3) + '%;background:' + seg.color + '" ' +
                'data-tip="' + esc(name + ' · ' + seg.label + ': ' + fmtInt(count)) + '"></span>';
        }).join('');
        var legend = segments.map(function (seg) {
            return '<span><i class="dot" style="background:' + seg.color + '"></i>' +
                esc(seg.label) + ' ' + fmtInt(seg.count) + '</span>';
        }).join('');
        return '<div class="oblock">' +
            '<div class="oline"><span class="oname">' + esc(name) + '</span>' +
            '<span class="ometa">' + esc(meta) + '</span></div>' +
            '<div class="sbar">' + bar + '</div>' +
            '<div class="olegend">' + legend + '</div>' +
            (note ? '<div class="note">' + esc(note) + '</div>' : '') +
            '</div>';
    }

    function stateSegments(order, counts) {
        return order.map(function (state) {
            return {
                key: state.key,
                label: state.label,
                color: state.color,
                count: (counts || {})[state.key] || 0
            };
        });
    }

    function outcomesCard(bundle, tab) {
        var prSegs = stateSegments(PR_STATES, bundle.pr_states);
        var issueSegs = stateSegments(ISSUE_STATES, bundle.issue_states);
        var reviewSegs = stateSegments(REVIEW_STATES, bundle.review_states);
        var diffNote = '+' + fmtCompact(bundle.pr_additions) + ' / -' + fmtCompact(bundle.pr_deletions) +
            ' · ' + fmtInt(bundle.pr_changed_files) + ' files';
        if (bundle.median_merge_hours !== null && bundle.median_merge_hours !== undefined) {
            diffNote += ' · median merge ' + fmtHours(bundle.median_merge_hours);
        }
        var blocks = [
            outcomeBlock('Pull requests', Math.round(bundle.merge_rate) + '% merged', prSegs, diffNote),
            outcomeBlock('Issues', Math.round(bundle.close_rate) + '% closed', issueSegs,
                bundle.issues_closed + ' closed of ' + bundle.issue_total + ' issues'),
            outcomeBlock('PR reviews', fmtInt(bundle.review_total) + ' reviews', reviewSegs, '')
        ];
        if (tab.kind === 'account') {
            var repoNote = 'Top languages: ' + (bundle.languages.length ?
                bundle.languages.map(function (pair) { return pair[0] + ' ' + pair[1]; }).join(' · ') : 'n/a');
            blocks.push(outcomeBlock('Repos created',
                (bundle.repo_states.FORK || 0) + ' forks · ' + (bundle.repo_states.SOURCE || 0) + ' source',
                stateSegments(REPO_STATES, bundle.repo_states), repoNote));
        } else {
            var labelSegs = (bundle.labels || []).map(function (pair, index) {
                return { label: pair[0], count: pair[1], color: LABEL_COLORS[index % LABEL_COLORS.length] };
            });
            if (!labelSegs.length) {
                labelSegs = [{ label: 'No labels', count: 1, color: 'var(--secondary)' }];
            }
            blocks.push(outcomeBlock('Releases & labels',
                fmtInt(bundle.releases_count) + ' releases',
                labelSegs,
                (bundle.labels || []).length ? 'Issue labels in window' : 'No labelled issues in window'));
        }
        return '<div class="card"><h2 class="ctitle">Outcomes &amp; Code Volume</h2>' +
            '<div class="hsub">' +
            (tab.kind === 'account' ? 'States, diff size & repo mix' : 'States, velocity & label mix') +
            '</div>' +
            blocks.join('') + '</div>';
    }

    function cadenceCard(bundle) {
        var cadence = bundle.cadence || {};
        var dow = cadence.dow || [0, 0, 0, 0, 0, 0, 0];
        var hour = cadence.hour || [];
        var maxDow = 1;
        dow.forEach(function (count) { if (count > maxDow) { maxDow = count; } });
        var peakDow = cadence.peak_dow_idx || 0;
        var dowHtml = dow.map(function (count, index) {
            var height = Math.max(3, Math.round((count / maxDow) * 56));
            var peak = index === peakDow && count > 0;
            var color = peak ? 'var(--primary)' : 'color-mix(in srgb, var(--chart-2) 55%, var(--secondary))';
            return '<div class="dowcol' + (peak ? ' peak' : '') + '" data-tip="' + esc(DOW[index] + ': ' + fmtInt(count) + ' items') + '">' +
                '<span class="dowcount">' + fmtInt(count) + '</span>' +
                '<span class="dowbar" style="height:' + height + 'px;background:' + color + '"></span>' +
                '<span class="dowlab">' + DOW[index] + '</span></div>';
        }).join('');
        var maxHour = 1;
        hour.forEach(function (count) { if (count > maxHour) { maxHour = count; } });
        var heatHtml = hour.map(function (count, index) {
            var shade = 8 + (count / maxHour) * 92;
            return '<span class="hcell" style="background:color-mix(in srgb, var(--primary) ' + shade.toFixed(1) + '%, var(--secondary))" ' +
                'data-tip="' + esc((index < 10 ? '0' : '') + index + ':00 UTC · ' + fmtInt(count) + ' items') + '"></span>';
        }).join('');
        var start = cadence.peak_window_start || 0;
        var end = cadence.peak_window_end || 0;
        var pad = function (value) { return (value < 10 ? '0' : '') + value; };
        var cells = [
            ['Busiest day', DOW[peakDow] + ' (' + fmtInt(cadence.peak_dow_count) + ')'],
            ['Quietest day', DOW[cadence.quiet_dow_idx || 0] + ' (' + fmtInt(cadence.quiet_dow_count) + ')'],
            ['Peak 3h window', pad(start) + '-' + pad(end) + ' UTC (' + fmtInt(cadence.peak_window_total) + ')'],
            ['Busiest hour', pad(cadence.peak_hour || 0) + ':00 UTC (' + fmtInt(cadence.peak_hour_count) + ')']
        ].map(function (pair) {
            return '<div class="cad-cell"><div class="cad-k">' + esc(pair[0]) + '</div>' +
                '<div class="cad-v">' + esc(pair[1]) + '</div></div>';
        }).join('');
        return '<div class="card"><h2 class="ctitle">Cadence (UTC)</h2>' +
            '<div class="hsub">Day-of-week totals and 24-hour distribution</div>' +
            '<div class="dow">' + dowHtml + '</div>' +
            '<div class="hhead"><span class="hlbl">Hourly UTC (00–23)</span>' +
            '<span class="hlegend">Low<i class="hsw" style="background:var(--secondary)"></i>' +
            '<i class="hsw" style="background:color-mix(in srgb, var(--primary) 45%, var(--secondary))"></i>' +
            '<i class="hsw" style="background:color-mix(in srgb, var(--primary) 72%, var(--secondary))"></i>' +
            '<i class="hsw" style="background:var(--primary)"></i>High</span></div>' +
            '<div class="heat">' + heatHtml + '</div>' +
            '<div class="hlabels"><span>00</span><span>06</span><span>12</span><span>18</span><span>23</span></div>' +
            '<div class="cad-sum">' + cells + '</div></div>';
    }

    function chartSvg(bundle, tab) {
        var svg = document.getElementById('daily-svg');
        if (!svg) { return; }
        var view = visible[tab.id] || {};
        var days = bundle.daily || [];
        var W = 680, H = 220, padL = 32, padR = 12, padT = 16, padB = 30;
        var plotW = W - padL - padR, plotH = H - padT - padB;
        var n = days.length || 1;
        var slot = plotW / n;
        var bw = Math.max(3, Math.min(14, slot * 0.62));

        var totals = days.map(function (day) {
            var sum = 0;
            SERIES.forEach(function (series) {
                if (view[series.key]) { sum += Number(day[series.key]) || 0; }
            });
            return sum;
        });
        var maxV = Math.max.apply(null, totals.concat([1]));
        if (bundle.has_gh && view.gh) {
            var ghPeak = Math.max.apply(null, days.map(function (day) {
                return Number(day.github_contributions) || 0;
            }).concat([0]));
            if (ghPeak > maxV) { maxV = ghPeak; }
        }
        var yMax = niceMax(maxV);
        var parts = [];
        var g, i;

        for (g = 0; g <= 4; g++) {
            var val = (yMax * g) / 4;
            var y = padT + plotH - (val / yMax) * plotH;
            parts.push('<line x1="' + padL + '" y1="' + y.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + y.toFixed(1) +
                '" stroke="var(--border)" stroke-width="1" stroke-dasharray="' + (g === 0 ? '0' : '2 4') + '"/>');
            parts.push('<text x="' + (padL - 6) + '" y="' + (y + 3).toFixed(1) +
                '" text-anchor="end" font-size="8.5" fill="var(--muted-foreground)" font-family="var(--font-mono)">' +
                Math.round(val) + '</text>');
        }

        days.forEach(function (day, index) {
            var x = padL + slot * index + (slot - bw) / 2;
            var acc = 0;
            SERIES.forEach(function (series) {
                if (!view[series.key]) { return; }
                var value = Number(day[series.key]) || 0;
                if (value <= 0) { return; }
                var h = (value / yMax) * plotH;
                var yy = padT + plotH - acc - h;
                parts.push('<rect x="' + x.toFixed(1) + '" y="' + yy.toFixed(1) + '" width="' + bw.toFixed(1) +
                    '" height="' + Math.max(h, 0.6).toFixed(1) + '" fill="' + series.fill + '" rx="1"/>');
                acc += h;
            });
        });

        days.forEach(function (day, index) {
            if (index % 5 === 0 || index === n - 1) {
                parts.push('<text x="' + (padL + slot * index + slot / 2).toFixed(1) + '" y="' + (H - 10) +
                    '" text-anchor="middle" font-size="8.5" fill="var(--muted-foreground)" font-family="var(--font-mono)">' +
                    esc(day.short) + '</text>');
            }
        });

        if (bundle.has_gh && view.gh) {
            var points = days.map(function (day, index) {
                var yy = padT + plotH - ((Number(day.github_contributions) || 0) / yMax) * plotH;
                return (padL + slot * index + slot / 2).toFixed(1) + ',' + yy.toFixed(1);
            }).join(' ');
            parts.push('<polyline points="' + points + '" fill="none" stroke="var(--foreground)" stroke-opacity="0.7" ' +
                'stroke-width="1.5" stroke-dasharray="5 3" stroke-linejoin="round"/>');
            days.forEach(function (day, index) {
                var yy = padT + plotH - ((Number(day.github_contributions) || 0) / yMax) * plotH;
                parts.push('<circle cx="' + (padL + slot * index + slot / 2).toFixed(1) + '" cy="' + yy.toFixed(1) +
                    '" r="2" fill="var(--foreground)" fill-opacity="0.7"/>');
            });
        }

        // Hover targets are appended last so they sit above bars and line dots.
        var otherLabel = tab.kind === 'repository' ? 'Reviews & Releases' : 'Repos & Reviews';
        days.forEach(function (day, index) {
            var tip = day.full + ' · ' + fmtInt(day.exported_total) + ' exported · ' +
                fmtInt(day.github_contributions) + ' GH contribs · comments ' + fmtInt(day.comments) +
                ' · PRs ' + fmtInt(day.pull_request) + ' · issues ' + fmtInt(day.issue) +
                ' · commits ' + fmtInt(day.commit) + ' · ' + otherLabel + ' ' + fmtInt(day.other);
            parts.push('<rect class="hit" x="' + (padL + slot * index).toFixed(1) + '" y="' + padT +
                '" width="' + slot.toFixed(1) + '" height="' + plotH +
                '" fill="transparent" data-tip="' + esc(tip) + '"/>');
        });

        svg.innerHTML = parts.join('');
    }

    function syncLegend(tab) {
        var buttons = document.querySelectorAll('.lg[data-series]');
        var view = visible[tab.id] || {};
        for (var i = 0; i < buttons.length; i++) {
            var key = buttons[i].getAttribute('data-series');
            if (key === 'reset') { continue; }
            var on = !!view[key];
            buttons[i].classList.toggle('off', !on);
            buttons[i].setAttribute('aria-pressed', on ? 'true' : 'false');
        }
    }

    function bindChart(tab, bundle) {
        var buttons = document.querySelectorAll('.lg[data-series]');
        for (var i = 0; i < buttons.length; i++) {
            buttons[i].addEventListener('click', function () {
                var key = this.getAttribute('data-series');
                var view = visible[tab.id];
                if (key === 'reset') {
                    Object.keys(view).forEach(function (name) { view[name] = true; });
                } else if (view[key] !== undefined) {
                    view[key] = !view[key];
                }
                syncLegend(tab);
                chartSvg(bundle, tab);
                hideTip();
            });
        }
        syncLegend(tab);
        chartSvg(bundle, tab);
    }

    function bindFilters(tab) {
        var buttons = document.querySelectorAll('[data-filter]');
        for (var i = 0; i < buttons.length; i++) {
            buttons[i].addEventListener('click', function () {
                var key = this.getAttribute('data-filter');
                if (state.filter[tab.id] !== key) {
                    state.filter[tab.id] = key;
                    render();
                }
            });
        }
    }

    function render() {
        var tab = currentTab();
        var bundle = currentBundle();
        renderTabs();

        var titleEl = document.getElementById('title');
        var subEl = document.getElementById('subtitle');
        if (titleEl) {
            titleEl.textContent = tab.kind === 'account'
                ? 'GitHub Activity'
                : 'Repository Activity';
        }
        if (subEl) {
            subEl.textContent = bundle.window_label + ' UTC · ' + tab.short +
                (state.filter[tab.id] === 'humans_only' ? ' · humans only' : '');
        }

        var app = document.getElementById('app');
        if (!app) { return; }
        app.innerHTML = repoStrip(tab) +
            renderKpis(bundle, tab) +
            chartCard(bundle, tab) +
            '<div class="grid2 mid">' + typeCard(bundle) + rowsCard(bundle, tab) + '</div>' +
            '<div class="grid2 bottom">' + outcomesCard(bundle, tab) + cadenceCard(bundle) + '</div>' +
            '<div class="footnote">Generated from gh CLI exports · ' + esc(bundle.window_label) + ' UTC</div>';

        bindFilters(tab);
        bindChart(tab, bundle);
    }

    var tip = document.getElementById('tip');
    function showTip(el, event) {
        if (!tip) { return; }
        var text = el.getAttribute('data-tip');
        if (!text) { return; }
        tip.textContent = text;
        tip.style.display = 'block';
        var pad = 12;
        var left = event.clientX + 14;
        var top = event.clientY + 14;
        var box = tip.getBoundingClientRect();
        if (left + box.width + pad > window.innerWidth) { left = event.clientX - box.width - 14; }
        if (top + box.height + pad > window.innerHeight) { top = event.clientY - box.height - 14; }
        tip.style.left = Math.max(pad, left) + 'px';
        tip.style.top = Math.max(pad, top) + 'px';
    }
    function hideTip() {
        if (tip) { tip.style.display = 'none'; }
    }
    document.addEventListener('mousemove', function (event) {
        var target = event.target;
        if (!target || !target.closest) { return; }
        var el = target.closest('[data-tip]');
        if (el) { showTip(el, event); } else { hideTip(); }
    });
    document.addEventListener('scroll', hideTip, true);
    window.addEventListener('resize', hideTip);

    var themeBtn = document.getElementById('theme-btn');
    if (themeBtn) {
        themeBtn.textContent = 'Theme';
        themeBtn.addEventListener('click', function () {
            var root = document.documentElement;
            var current = root.getAttribute('data-theme');
            if (!current) {
                var prefersDark = false;
                if (window.matchMedia) {
                    prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
                }
                current = prefersDark ? 'dark' : 'light';
            }
            var next = current === 'dark' ? 'light' : 'dark';
            root.setAttribute('data-theme', next);
            themeBtn.textContent = next === 'dark' ? 'Light' : 'Dark';
        });
    }

    render();
})();
""".strip()
