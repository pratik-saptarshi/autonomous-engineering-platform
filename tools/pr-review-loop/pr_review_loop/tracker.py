"""Tracker workbook generator (stdlib OOXML .xlsx, JSON, CSV) & witness cell reader."""

from __future__ import annotations

import csv
import re
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from .canonical import atomic_write_bytes, atomic_write_json, is_utc_hour_slot, utc_now_iso
from .gate_policy import reconcile_evidence_complete
from .storage import pr_key

# XML 1.0 forbids C0 control characters except \t, \n, \r.
INVALID_XML_CHAR_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _sanitize_xml_text(value: str) -> str:
    return INVALID_XML_CHAR_RE.sub("", value)


def _reconcile_status(receipt: dict[str, Any] | None) -> str:
    """Display status for the latest reconcile receipt; deferred work is not PASS."""
    receipt = receipt or {}
    if receipt.get("ok") is not True:
        return "FAIL" if receipt.get("ok") is False else "not_run"
    return "PASS" if reconcile_evidence_complete(receipt) else "INCOMPLETE"


def _col_letter(idx_zero_based: int) -> str:
    n = idx_zero_based + 1
    chars: list[str] = []
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(65 + rem))
    return "".join(reversed(chars))


def _render_cell(ref: str, value: Any, style_idx: int = 0) -> str:
    s_attr = f' s="{style_idx}"' if style_idx else ""
    if value is None or value == "":
        return f'<c r="{ref}"{s_attr}/>'
    if isinstance(value, bool):
        text = "TRUE" if value else "FALSE"
        return f'<c r="{ref}" t="inlineStr"{s_attr}><is><t>{text}</t></is></c>'
    if isinstance(value, (int, float)):
        return f'<c r="{ref}"{s_attr}><v>{value}</v></c>'
    cleaned = _sanitize_xml_text(str(value))
    escaped = escape(cleaned)
    return (
        f'<c r="{ref}" t="inlineStr"{s_attr}>'
        f'<is><t xml:space="preserve">{escaped}</t></is></c>'
    )


def _render_worksheet_xml(rows: list[list[Any]]) -> bytes:
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        f'<worksheet xmlns="{MAIN_NS}">',
        "<sheetData>",
    ]
    for r_idx, row in enumerate(rows, start=1):
        style = 1 if r_idx == 1 else 0
        cells = [
            _render_cell(f"{_col_letter(c_idx)}{r_idx}", val, style_idx=style)
            for c_idx, val in enumerate(row)
        ]
        parts.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
    parts.append("</sheetData></worksheet>")
    return "\n".join(parts).encode("utf-8")


def write_xlsx(path: Path, sheets: list[tuple[str, list[list[Any]]]]) -> None:
    """Write a clean multi-tab OOXML .xlsx workbook using Python stdlib only."""
    if not sheets:
        raise ValueError("sheets must be non-empty")

    content_types_overrides = [
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
    ]
    workbook_sheets = []
    workbook_rels = [
        '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    ]

    for idx, (sheet_name, _rows) in enumerate(sheets, start=1):
        safe_name = _sanitize_xml_text(sheet_name)[:31]
        rid = f"rId{idx}"
        content_types_overrides.append(
            f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        workbook_sheets.append(
            f'<sheet name="{escape(safe_name)}" sheetId="{idx}" r:id="{rid}"/>'
        )
        workbook_rels.append(
            f'<Relationship Id="{rid}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{idx}.xml"/>'
        )

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        + "".join(content_types_overrides)
        + "</Types>"
    ).encode("utf-8")

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PKG_REL_NS}">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    ).encode("utf-8")

    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{MAIN_NS}" xmlns:r="{REL_NS}">'
        f'<sheets>{"".join(workbook_sheets)}</sheets>'
        "</workbook>"
    ).encode("utf-8")

    workbook_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PKG_REL_NS}">'
        + "".join(workbook_rels)
        + "</Relationships>"
    ).encode("utf-8")

    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<styleSheet xmlns="{MAIN_NS}">'
        '<fonts count="2">'
        '<font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><name val="Calibri"/></font>'
        "</fonts>"
        '<fills count="2">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        "</fills>"
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
        "</cellXfs>"
        "</styleSheet>"
    ).encode("utf-8")

    import io

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", root_rels_xml)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml)
        zf.writestr("xl/styles.xml", styles_xml)
        for idx, (_name, rows) in enumerate(sheets, start=1):
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", _render_worksheet_xml(rows))

    atomic_write_bytes(path, buf.getvalue(), mode=0o600)


def _col_ref_to_index(cell_ref: str) -> int:
    letters = "".join(ch for ch in cell_ref if ch.isalpha()).upper()
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - 64)
    return max(0, idx - 1)


def read_xlsx_sheets(path: Path) -> dict[str, list[list[Any]]]:
    """Read an OOXML .xlsx workbook back into {sheet_name: rows} via stdlib."""
    with zipfile.ZipFile(path, mode="r") as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.findall(f"{{{MAIN_NS}}}si"):
                texts = [t.text or "" for t in si.iter(f"{{{MAIN_NS}}}t")]
                shared_strings.append("".join(texts))

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rid_to_target = {
            rel.attrib["Id"]: rel.attrib["Target"]
            for rel in rels_root.findall(f"{{{PKG_REL_NS}}}Relationship")
        }

        result: dict[str, list[list[Any]]] = {}
        sheets_el = wb_root.find(f"{{{MAIN_NS}}}sheets")
        if sheets_el is None:
            return result
        for sheet_el in sheets_el.findall(f"{{{MAIN_NS}}}sheet"):
            name = sheet_el.attrib["name"]
            rid = sheet_el.attrib.get(f"{{{REL_NS}}}id")
            if not rid or rid not in rid_to_target:
                continue
            target = rid_to_target[rid].lstrip("/")
            if not target.startswith("xl/"):
                target = f"xl/{target}"
            ws_root = ET.fromstring(zf.read(target))
            rows_out: list[list[Any]] = []
            sd = ws_root.find(f"{{{MAIN_NS}}}sheetData")
            if sd is not None:
                for row_el in sd.findall(f"{{{MAIN_NS}}}row"):
                    cells_by_col: dict[int, Any] = {}
                    max_col = -1
                    for c_el in row_el.findall(f"{{{MAIN_NS}}}c"):
                        c_idx = _col_ref_to_index(c_el.attrib.get("r", "A1"))
                        max_col = max(max_col, c_idx)
                        ctype = c_el.attrib.get("t", "")
                        if ctype == "inlineStr":
                            t_el = c_el.find(f"{{{MAIN_NS}}}is/{{{MAIN_NS}}}t")
                            val: Any = t_el.text if t_el is not None and t_el.text is not None else ""
                        elif ctype == "s":
                            v_el = c_el.find(f"{{{MAIN_NS}}}v")
                            val = (
                                shared_strings[int(v_el.text)]
                                if v_el is not None and v_el.text is not None
                                else ""
                            )
                        elif ctype == "b":
                            v_el = c_el.find(f"{{{MAIN_NS}}}v")
                            val = v_el is not None and v_el.text == "1"
                        else:
                            v_el = c_el.find(f"{{{MAIN_NS}}}v")
                            if v_el is None or v_el.text is None:
                                val = ""
                            else:
                                raw_v = v_el.text
                                try:
                                    val = int(raw_v)
                                except ValueError:
                                    try:
                                        val = float(raw_v)
                                    except ValueError:
                                        val = raw_v
                        cells_by_col[c_idx] = val
                    row_vals = [cells_by_col.get(i, "") for i in range(max_col + 1)]
                    rows_out.append(row_vals)
            result[name] = rows_out
    return result


def read_xlsx_witness(path: Path) -> dict[str, Any]:
    """Read Ledger Head (seq, entry_hash, ts_utc) from the tracker .xlsx workbook."""
    sheets = read_xlsx_sheets(path)
    meta_rows = sheets.get("Ledger & Coverage")
    if not meta_rows:
        raise KeyError("missing 'Ledger & Coverage' tab in tracker workbook")
    kv: dict[str, Any] = {}
    for row in meta_rows[1:]:
        if len(row) >= 2 and row[0]:
            kv[str(row[0]).strip()] = row[1]
    seq_val = kv.get("Ledger Head Seq")
    hash_val = kv.get("Ledger Head Hash")
    ts_val = kv.get("Ledger Head UTC", "")
    if not isinstance(seq_val, int):
        try:
            seq_val = int(str(seq_val))
        except Exception as exc:
            raise ValueError(f"invalid Ledger Head Seq cell: {seq_val!r}") from exc
    if not isinstance(hash_val, str) or not hash_val:
        raise ValueError(f"invalid Ledger Head Hash cell: {hash_val!r}")
    return {
        "seq": seq_val,
        "entry_hash": hash_val,
        "ts_utc": str(ts_val),
    }


def _unknown_evidence(row: dict[str, Any], receipt_unknown: dict[str, list[str]]) -> list[str]:
    """Evidence a reader must not take as zero or ok.

    A row without the field was never validated for completeness.
    """
    recorded = row.get("evidence_unknown")
    if recorded is None:
        recorded = ["review_threads", "auto_merge", "ci", "mergeability"]
    latest = receipt_unknown.get(pr_key(row["repo"], int(row["pr_number"])), [])
    return sorted(set(recorded).union(latest))


def _unknown_cell(known: Any) -> str:
    return f"UNKNOWN (known: {known})" if known else "UNKNOWN"


def _write_csv(path: Path, rows: list[list[Any]]) -> None:
    import io

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerows(rows)
    atomic_write_bytes(path, buf.getvalue().encode("utf-8"), mode=0o600)


def generate_tracker_artifacts(
    *,
    state_dir: Path,
    repos: list[dict[str, Any]],
    prs_map: dict[str, dict[str, Any]],
    gate_inventory: dict[str, Any],
    census_receipt: dict[str, Any],
    reconciliation: dict[str, Any],
    witness: dict[str, Any],
    validate_receipt: dict[str, Any] | None = None,
    reconcile_receipt: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate tracker .xlsx, canonical tracker_snapshot.json, and CSV mirrors."""
    open_prs = sorted(
        (
            r
            for r in prs_map.values()
            if r.get("state", "open") == "open" and r.get("vanished_at") is None
        ),
        key=lambda r: (r["repo"].lower(), int(r["pr_number"])),
    )
    archived_prs = sorted(
        (
            r
            for r in prs_map.values()
            if r.get("state", "open") != "open" or r.get("vanished_at") is not None
        ),
        key=lambda r: (r["repo"].lower(), int(r["pr_number"])),
    )

    open_tab_rows: list[list[Any]] = [
        [
            "Repo",
            "PR #",
            "Title",
            "Author",
            "State",
            "Coverage",
            "Loop State",
            "Verdict",
            "Disputed",
            "CI Status",
            "Conflict",
            "Unresolved Threads",
            "Tripwire",
            "Age (d)",
            "Head SHA",
            "Base",
            "Draft",
            "Auto-Merge",
            "Updated UTC",
            "URL",
        ]
    ]
    receipt_unknown = (validate_receipt or {}).get("unknown_evidence") or {}
    unknown_by_key: dict[str, list[str]] = {}
    for r in open_prs:
        missing = _unknown_evidence(r, receipt_unknown)
        if missing:
            unknown_by_key[pr_key(r["repo"], int(r["pr_number"]))] = missing
        unresolved = int(r.get("unresolved_threads") or 0)
        ci_cell = r.get("ci_rollup_state") or ("FAILURE" if r.get("failing_checks") else "")
        conflict_cell = "CONFLICT" if r.get("has_conflict") else (r.get("mergeable") or "")
        armed_cell = (
            f"armed ({r.get('auto_merge_method') or 'unknown'})"
            if r.get("auto_merge_armed")
            else "off"
        )
        if r.get("tripwire_flagged"):
            tripwire_cell = f"FLAGGED: {r.get('tripwire_reason')}"
            if missing:
                tripwire_cell += f" | UNKNOWN: {', '.join(missing)}"
        elif missing:
            tripwire_cell = f"UNKNOWN: {', '.join(missing)}"
        else:
            tripwire_cell = "armed (ok)" if r.get("auto_merge_armed") else ""
        threads_cell: Any = unresolved
        if "review_threads" in missing:
            threads_cell = f"UNKNOWN (at least {unresolved})" if unresolved else "UNKNOWN"
        if "ci" in missing:
            ci_cell = _unknown_cell(ci_cell)
        if "mergeability" in missing:
            conflict_cell = _unknown_cell("CONFLICT" if r.get("has_conflict") else "")
        if "auto_merge" in missing:
            armed_cell = _unknown_cell(armed_cell if r.get("auto_merge_armed") else "")
        age_val = r.get("pr_age_days")
        open_tab_rows.append(
            [
                r["repo"],
                int(r["pr_number"]),
                r.get("title", ""),
                r.get("author", ""),
                r.get("state", "open"),
                r.get("coverage_tier", "mechanical only, unreviewed"),
                r.get("loop_state", "QUEUED"),
                r.get("verdict") or "",
                "true" if r.get("disputed_flag") else "false",
                ci_cell,
                conflict_cell,
                threads_cell,
                tripwire_cell,
                round(float(age_val), 1) if age_val is not None else "",
                r.get("head_sha", ""),
                r.get("base_ref", ""),
                "yes" if r.get("draft") else "no",
                armed_cell,
                r.get("updated_at", ""),
                r.get("url", ""),
            ]
        )

    gate_repos = (gate_inventory or {}).get("repos") or {}
    open_counts_from_map: dict[str, int] = {}
    for r in open_prs:
        open_counts_from_map[r["repo"]] = open_counts_from_map.get(r["repo"], 0) + 1

    repos_tab_rows: list[list[Any]] = [
        [
            "Repository",
            "Owner",
            "Scope Tier",
            "Coverage Status",
            "Default Branch",
            "Private",
            "Archived",
            "Auto-Merge Enabled",
            "Open PR Count",
            "Gate Inventory",
        ]
    ]
    for repo in sorted(repos, key=lambda x: x["full_name"].lower()):
        fname = repo["full_name"]
        repos_tab_rows.append(
            [
                fname,
                repo.get("owner", ""),
                repo.get("scope_tier", "tracker_only"),
                repo.get("coverage_status", "mechanical only, unreviewed"),
                repo.get("default_branch", "main"),
                "yes" if repo.get("private") else "no",
                "yes" if repo.get("archived") else "no",
                "yes" if repo.get("allow_auto_merge") else "no",
                int(open_counts_from_map.get(fname, repo.get("open_pr_count", 0))),
                "captured" if fname in gate_repos else "n/a (tracker only)",
            ]
        )

    archive_tab_rows: list[list[Any]] = [
        [
            "Repo",
            "PR #",
            "Title",
            "Final State",
            "Coverage",
            "Final Verdict",
            "Vanished UTC",
            "URL",
        ]
    ]
    for r in archived_prs:
        archive_tab_rows.append(
            [
                r["repo"],
                int(r["pr_number"]),
                r.get("title", ""),
                r.get("state", ""),
                r.get("coverage_tier", "mechanical only, unreviewed"),
                r.get("verdict") or "",
                r.get("vanished_at") or "",
                r.get("url", ""),
            ]
        )

    deep_repos_count = sum(1 for r in repos if r.get("scope_tier") == "deep_loop")
    tracker_only_repos_count = len(repos) - deep_repos_count
    deep_open_count = sum(1 for r in open_prs if r.get("coverage_tier") == "deep_loop")
    deep_judged_count = sum(
        1
        for r in open_prs
        if r.get("coverage_tier") == "deep_loop" and r.get("verdict") is not None
    )
    mech_only_open_count = len(open_prs) - deep_open_count

    evidence_sources = [census_receipt or {}, validate_receipt or {}, reconcile_receipt or {}]

    def evidence_value(field: str, default: Any = "") -> Any:
        for source in evidence_sources:
            value = source.get(field)
            if value not in (None, ""):
                return value
        return default

    generation_id = evidence_value("generation_id") or evidence_value("census_generation")
    hour_slot_utc = evidence_value("hour_slot_utc")
    legacy_hour = evidence_value("hour_slot")
    if not hour_slot_utc and is_utc_hour_slot(legacy_hour):
        hour_slot_utc = legacy_hour
    hour_slot_chicago = evidence_value("hour_slot_chicago")
    if not hour_slot_chicago and legacy_hour and not is_utc_hour_slot(legacy_hour):
        hour_slot_chicago = legacy_hour

    meta_tab_rows: list[list[Any]] = [
        ["Metric", "Value"],
        ["Ledger Head Seq", int(witness["seq"])],
        ["Ledger Head Hash", witness["entry_hash"]],
        ["Ledger Head UTC", witness.get("ts_utc", "")],
        ["Evidence Schema Version", evidence_value("schema_version")],
        ["Release ID", evidence_value("release_id")],
        ["Generation ID", generation_id],
        ["Census Hour Slot (UTC)", hour_slot_utc],
        ["Census Hour Slot (Chicago)", hour_slot_chicago],
        ["Scope SHA-256", evidence_value("scope_sha256")],
        ["Population SHA-256", evidence_value("population_sha256")],
        ["Repos In Scope", len(repos)],
        ["Deep-Loop Repos", deep_repos_count],
        ["Tracker-Only Repos (mechanical only, unreviewed)", tracker_only_repos_count],
        ["Open PRs Total", len(open_prs)],
        ["Deep-Loop PRs Open", deep_open_count],
        ["Deep-Loop PRs Judged", deep_judged_count],
        ["Mechanical-Only Unreviewed PRs", mech_only_open_count],
        ["REST Per-Repo Sum", int(reconciliation.get("rest_per_repo_sum", len(open_prs)))],
        [
            "GraphQL Independent Total",
            int(reconciliation.get("graphql_independent_total", -1)),
        ],
        [
            "Search API Independent Total",
            (
                int(reconciliation["search_independent_total"])
                if reconciliation.get("search_independent_total") is not None
                else "n/a"
            ),
        ],
        ["Reconciliation Match", "MATCH" if reconciliation.get("exact_match") else "MISMATCH"],
        ["Census Receipt Status", census_receipt.get("status", "")],
        ["Census Receipt Slot ID", census_receipt.get("slot_id", "")],
        [
            "Validate Status",
            (validate_receipt or {}).get("status", "not_run"),
        ],
        [
            "Tripwire Flagged Count",
            int((validate_receipt or {}).get("tripwire_flagged_count", 0)),
        ],
        ["Open PRs With UNKNOWN Evidence", len(unknown_by_key)],
        ["Reconcile Status", _reconcile_status(reconcile_receipt)],
        ["Generated UTC", utc_now_iso()],
    ]

    sheets = [
        ("Open PRs", open_tab_rows),
        ("Repos", repos_tab_rows),
        ("Archive", archive_tab_rows),
        ("Ledger & Coverage", meta_tab_rows),
    ]

    xlsx_path = state_dir / "standing-pr-review-tracker.xlsx"
    write_xlsx(xlsx_path, sheets)

    csv_dir = state_dir / "tracker_csv"
    csv_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(csv_dir / "open_prs.csv", open_tab_rows)
    _write_csv(csv_dir / "repos.csv", repos_tab_rows)
    _write_csv(csv_dir / "archive.csv", archive_tab_rows)
    _write_csv(csv_dir / "ledger_and_coverage.csv", meta_tab_rows)

    snapshot = {
        "version": 1,
        "generated_at": utc_now_iso(),
        "xlsx_path": str(xlsx_path),
        "witness_head": witness,
        "coverage_summary": {
            "repos_in_scope": len(repos),
            "deep_loop_repos": deep_repos_count,
            "tracker_only_repos": tracker_only_repos_count,
            "open_prs_total": len(open_prs),
            "deep_loop_open_prs": deep_open_count,
            "deep_loop_judged_prs": deep_judged_count,
            "mechanical_only_unreviewed_prs": mech_only_open_count,
        },
        "reconciliation": reconciliation,
        "schema_version": evidence_value("schema_version"),
        "release_id": evidence_value("release_id"),
        "generation_id": generation_id,
        "census_generation": generation_id,
        "hour_slot_utc": hour_slot_utc,
        "hour_slot_chicago": hour_slot_chicago,
        "scope_sha256": evidence_value("scope_sha256"),
        "population_sha256": evidence_value("population_sha256"),
        "evidence": {
            "validate_status": (validate_receipt or {}).get("status", "not_run"),
            "unknown": unknown_by_key,
            "tripwire_alerts": {
                pr_key(r["repo"], int(r["pr_number"])): r.get("tripwire_reason")
                for r in open_prs
                if r.get("tripwire_flagged")
            },
        },
    }
    atomic_write_json(state_dir / "tracker_snapshot.json", snapshot)
    return snapshot
