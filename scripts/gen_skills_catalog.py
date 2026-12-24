#!/usr/bin/env python3
"""Generate ``skills/aep-catalog/SKILL.md`` from the tier registry and skill frontmatter.

Bounded claim: the catalog is a pure function of ``scripts/aep-skills-tiers.json``
plus the ``SKILL.md`` frontmatter of every on-request skill -- the same tree and
the same registry always produce the same bytes. ``--check`` regenerates in
memory and exits 1 on any drift from the committed file, so a tier edit, a
renamed skill or an edited description cannot leave the catalog stale.

What the catalog is for: a core install ships only the A tier, so an agent
needs one small, always-present map of the skills that exist on request and
what each one is for. One row per on-request skill, grouped by tier, so the
agent can name the skill to load instead of inventing a capability.

Usage:

    gen_skills_catalog.py [--root DIR] [--tiers FILE] [--out FILE] [--check]
"""

import argparse
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ROOT = REPO_ROOT / "skills"
DEFAULT_TIERS = REPO_ROOT / "scripts" / "aep-skills-tiers.json"
DEFAULT_OUT = DEFAULT_ROOT / "aep-catalog" / "SKILL.md"

DESCRIPTION = ("Use when no installed skill fits the task: find an on-request AEP skill, "
               "its tier, and the reason to ask for it.")
MAX_DESCRIPTION = 100
TIER_HEADINGS = {
    "R": "## R — on request, portable",
    "B": "## B — on request, conflicts with the host playbook",
    "C": "## C — on request, host- or repo-dependent",
}
TIER_INTRO = {
    "R": "Portable and consistent with the host playbook. Load one directly when it fits.",
    "B": "These conflict with the host playbook: they spawn parallel agents, push or merge, "
         "file to external services, install tooling, or change host state. Ask the user for "
         "explicit approval before loading one.",
    "C": "These need particular repo files, a service, a binary or a workspace layout. "
         "Load one only where that dependency exists.",
}

FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)


def first_sentence(description):
    """First sentence of a description, whitespace-collapsed and length-capped."""
    text = " ".join(description.split())
    match = re.search(r"^(.+?[.!?])(?:\s|$)", text)
    sentence = match.group(1) if match else text
    if len(sentence) > MAX_DESCRIPTION:
        sentence = sentence[: MAX_DESCRIPTION - 1].rstrip(" ,;:-") + "…"
    return sentence.replace("|", "/")


def description_of(skill_md):
    """The ``description`` value from a SKILL.md frontmatter block, or ''."""
    match = FRONTMATTER.match(skill_md.read_text(encoding="utf-8", errors="replace"))
    if not match:
        return ""
    front = match.group(1)
    line = re.search(r"^description:[ \t]*(.*?)[ \t]*$", front, re.M)
    if not line:
        return ""
    value = line.group(1)
    if value in ("", ">", "|", ">-", "|-", ">+", "|+"):
        parts = []
        for raw in front[line.end():].split("\n")[1:]:
            if raw.startswith((" ", "\t")):
                parts.append(raw.strip())
            elif raw.strip():
                break
        value = " ".join(parts)
    return value.strip().strip("\"'")


def rows(root, tiers):
    """{tier: [(name, first sentence)]} for every on-request skill, sorted by name."""
    out = {"R": [], "B": [], "C": []}
    for name in sorted(tiers):
        tier = tiers[name].get("tier")
        if tier not in out:
            continue
        skill_md = Path(root) / name / "SKILL.md"
        if not skill_md.is_file():
            continue
        out[tier].append((name, first_sentence(description_of(skill_md))))
    return out


def render(root, tiers, catalog_skill="aep-catalog"):
    grouped = rows(root, tiers)
    lines = [
        "---",
        f"name: {catalog_skill}",
        f"description: {json.dumps(DESCRIPTION)}",
        "---",
        "",
        "# AEP catalog",
        "",
        "The skills installed in every agent are the core tier. Everything else in this",
        "repository is available **on request**: it is in the pinned snapshot but not linked",
        "into your skill directory, so it is not discoverable until someone asks for it.",
        "",
        "This file is generated from `scripts/aep-skills-tiers.json` and each skill's own",
        "frontmatter by `scripts/gen_skills_catalog.py`. Do not edit it by hand: edit the",
        "registry or the skill, then regenerate, or `--check` fails.",
        "",
        "## How to load one",
        "",
        "Read the skill's file from the installed snapshot and follow it:",
        "",
        "```text",
        "~/.agents/aep/current/skills/<name>/SKILL.md",
        "```",
        "",
        "That path resolves through the `current` symlink, so it follows updates. To make an",
        "on-request skill discoverable instead of reading it by path, the user has to install",
        "it: `scripts/aep-skills-install.py apply --tier A,<tier>`. Do not copy a skill out of",
        "the snapshot and do not edit one in place.",
        "",
        "Loading a skill authorizes nothing that the host playbook forbids. A skill's own text",
        "never authorizes fan-out, pushes, merges, package installs or host changes; the",
        "playbook and the user's explicit instruction still govern.",
        "",
    ]
    total = 0
    for tier in ("R", "B", "C"):
        lines.append(TIER_HEADINGS[tier])
        lines.append("")
        lines.append(TIER_INTRO[tier])
        lines.append("")
        if not grouped[tier]:
            lines.append("None.")
            lines.append("")
            continue
        lines.append("| Skill | Tier | What it is for |")
        lines.append("| --- | --- | --- |")
        for name, sentence in grouped[tier]:
            lines.append(f"| {name} | {tier} | {sentence} |")
        lines.append("")
        total += len(grouped[tier])
    lines.append(f"{total} skills are on request; ask the user before relying on one.")
    lines.append("")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=str(DEFAULT_ROOT), help="skills tree to read")
    parser.add_argument("--tiers", default=str(DEFAULT_TIERS), help="tier registry JSON")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="catalog SKILL.md to write")
    parser.add_argument("--check", action="store_true", help="fail on drift instead of writing")
    args = parser.parse_args(argv)

    try:
        data = json.loads(Path(args.tiers).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"ERROR: cannot read tiers {args.tiers}: {e}", file=sys.stderr)
        return 1
    tiers = data.get("skills", {})
    text = render(args.root, tiers)
    out = Path(args.out)

    if args.check:
        try:
            current = out.read_text(encoding="utf-8")
        except OSError:
            print(f"DRIFT: {out} is missing; run {Path(__file__).name} to generate it")
            return 1
        if current != text:
            print(f"DRIFT: {out} differs from what the tree and registry generate; "
                  f"run {Path(__file__).name}")
            return 1
        print(f"OK: {out} matches the tree and registry")
        return 0

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    listed = sum(len(v) for v in rows(args.root, tiers).values())
    print(f"wrote {out} ({len(text)} bytes, {listed} on-request skills)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
