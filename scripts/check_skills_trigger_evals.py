#!/usr/bin/env python3
"""Skills trigger-eval check -- the CI routing-contract gate for skills.

Bounded claim: this gate proves that (a) every paperthin skill vendored
in the skills tree (the rows of ``skills/README.md`` whose source is
``pratik-saptarshi/paperthin``) has exactly one trigger-eval fixture in
the fixtures directory, and no fixture names a skill outside that set;
(b) each fixture is schema-valid: its ``skill`` field matches its
filename, its ``invocation`` field matches the invocation class its
SKILL.md frontmatter declares (``disable-model-invocation: true`` means
``user``, otherwise ``model``), ``should_trigger`` /
``should_not_trigger`` are non-empty arrays of entries with a non-empty
``request`` and ``reason`` (plus a non-empty ``better_fit`` on
``should_not_trigger`` entries, which must name a skill that exists in
the tree or start with ``out of scope``), and no request repeats inside
one fixture; and (c) requests do not collide across fixtures: a request
may be a ``should_trigger`` for at most one skill, a request may not be
both a ``should_trigger`` and a ``should_not_trigger`` for the same
skill (contradictory labels -- naming that same skill in ``better_fit``
does not make the contradiction a handoff), and a request listed as
``should_not_trigger`` for one skill may appear as another skill's
``should_trigger`` only when the first fixture's ``better_fit`` names
that skill (a deliberate handoff, not an ambiguity); and (d) the
model/user-invoked split holds in the requests themselves, not just the
``invocation`` field: every ``should_trigger`` of a user-invoked skill
names that skill (the human invokes it), and no ``better_fit`` hands a
request to a user-invoked skill unless the request names it -- an
unnamed request that belongs to a user-invoked skill must be marked
``out of scope: ...`` instead, because such a skill must never self-fire.

It is a tripwire against routing drift -- an edited description silently
stealing a sibling skill's requests, or the model/user-invoked split
losing its executable definition. It is not a semantic proof that the
fixtures' judgments are right, and it never runs a model: the fixtures
are the contract, this gate proves the contract is complete,
well-formed, and internally consistent. Review judges the judgments.

Why fixtures live outside ``skills/``: the paperthin SKILL.md files are
vendored verbatim (pin 7d5dc62; see ``docs/paperthin-skills.md``), so
the routing contract is carried at repo level in
``tests/trigger-evals/`` instead of inside the pinned skill dirs. The
fixture shape (``{skill, should_trigger[{request, reason}],
should_not_trigger[{request, better_fit, reason}]}``) follows the
trigger-eval pattern of alexiseverage/aesthetic-frontend-skills (MIT),
re-implemented here; the ``invocation`` field is this repo's addition,
pinning the paperthin model/user-invoked split.

Usage:

    check_skills_trigger_evals.py --root <skills-tree>
        [--fixtures <dir>]     (default: <root>/../tests/trigger-evals)

Exit 0 iff there are no findings; each finding is printed on its own
line naming the fixture or skill it concerns.
"""

import argparse
import json
import re
import sys
from pathlib import Path

PAPERTHIN_SOURCE = "pratik-saptarshi/paperthin"
OUT_OF_SCOPE_PREFIX = "out of scope"
MIN_SHOULD_TRIGGER = 2
MIN_SHOULD_NOT_TRIGGER = 1


def names_skill(request: str, skill: str) -> bool:
    """True iff the request names the skill as a standalone token.

    The paperthin contract is that user-invoked skills fire only when
    the human names them, so the tests of that contract have to read
    the request text: ``hate`` matches in "hate this plan" and
    "/hate", not in "chateau" or "hates".
    """
    return re.search(
        r"(?<![A-Za-z0-9_-])" + re.escape(skill) + r"(?![A-Za-z0-9_-])",
        request, re.IGNORECASE) is not None


def paperthin_skills(root: Path) -> list[str]:
    """Paperthin skill names, from the skills/README.md attribution rows."""
    readme = root / "README.md"
    names = []
    for line in readme.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[1] == PAPERTHIN_SOURCE:
            names.append(cells[0])
    return names


def invocation_class(root: Path, skill: str) -> str:
    """'user' iff the SKILL.md frontmatter disables model invocation."""
    text = (root / skill / "SKILL.md").read_text(encoding="utf-8")
    frontmatter = text.split("---", 2)[1] if text.startswith("---") else ""
    for line in frontmatter.splitlines():
        if line.strip().startswith("disable-model-invocation:"):
            if line.split(":", 1)[1].strip().lower() == "true":
                return "user"
    return "model"


def load_fixture(path: Path, findings: list[str]):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        findings.append(f"{path.name}: invalid JSON: {exc}")
        return None
    if not isinstance(data, dict):
        findings.append(f"{path.name}: fixture root must be an object")
        return None
    return data


def check_entries(path: Path, data: dict, field: str, minimum: int,
                  known_skills: set[str], findings: list[str]) -> list[str]:
    """Validate one example array; return its normalized request strings."""
    entries = data.get(field)
    if not isinstance(entries, list) or len(entries) < minimum:
        findings.append(
            f"{path.name}: {field} must be an array of at least {minimum} entries")
        return []
    requests = []
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            findings.append(f"{path.name}: {field} entries must be objects")
            continue
        request = entry.get("request")
        reason = entry.get("reason")
        if not isinstance(request, str) or not request.strip():
            findings.append(f"{path.name}: {field} entry missing non-empty request")
            continue
        if not isinstance(reason, str) or not reason.strip():
            findings.append(
                f"{path.name}: {field} entry for {request!r} missing non-empty reason")
        if field == "should_not_trigger":
            better_fit = entry.get("better_fit")
            if not isinstance(better_fit, str) or not better_fit.strip():
                findings.append(
                    f"{path.name}: should_not_trigger entry for {request!r} "
                    "missing non-empty better_fit")
            elif (not better_fit.startswith(OUT_OF_SCOPE_PREFIX)
                    and better_fit not in known_skills):
                findings.append(
                    f"{path.name}: better_fit {better_fit!r} for {request!r} "
                    "names no skill in the tree and is not 'out of scope'")
        normalized = request.strip().casefold()
        if normalized in seen:
            findings.append(f"{path.name}: duplicate {field} request: {request!r}")
        seen.add(normalized)
        requests.append(normalized)
    return requests


def validate(root: Path, fixture_dir: Path) -> list[str]:
    findings: list[str] = []
    expected = paperthin_skills(root)
    if not expected:
        return [f"{root}/README.md: no {PAPERTHIN_SOURCE} rows found; "
                "cannot derive the paperthin skill set"]
    expected_set = set(expected)
    known_skills = {p.parent.name for p in root.glob("*/SKILL.md")}
    classes = {skill: invocation_class(root, skill) for skill in known_skills}

    fixtures = {}
    if fixture_dir.is_dir():
        for path in sorted(fixture_dir.glob("*.json")):
            fixtures[path.stem] = path
    fixture_set = set(fixtures)
    for skill in sorted(expected_set - fixture_set):
        findings.append(f"{skill}: paperthin skill has no trigger-eval fixture")
    for name in sorted(fixture_set - expected_set):
        findings.append(
            f"{name}.json: fixture names a skill outside the paperthin set")

    positives: dict[str, str] = {}   # normalized request -> owning skill
    negatives: dict[str, list[tuple[str, str]]] = {}  # request -> [(skill, better_fit)]
    for name in sorted(fixture_set & expected_set):
        path = fixtures[name]
        data = load_fixture(path, findings)
        if data is None:
            continue
        if data.get("skill") != name:
            findings.append(
                f"{path.name}: skill field {data.get('skill')!r} must match "
                f"the fixture filename {name!r}")
        declared = invocation_class(root, name)
        if data.get("invocation") != declared:
            findings.append(
                f"{path.name}: invocation {data.get('invocation')!r} does not "
                f"match SKILL.md frontmatter class {declared!r}")
        for req in check_entries(path, data, "should_trigger",
                                 MIN_SHOULD_TRIGGER, known_skills, findings):
            if declared == "user" and not names_skill(req, name):
                findings.append(
                    f"{path.name}: should_trigger for user-invoked skill "
                    f"{name!r} does not name it; the human invokes a "
                    f"user-invoked skill by name: {req!r}")
            if req in positives:
                findings.append(
                    f"{path.name}: request is also a should_trigger for "
                    f"{positives[req]!r} (ambiguous positive): {req!r}")
            else:
                positives[req] = name
        check_entries(path, data, "should_not_trigger",
                      MIN_SHOULD_NOT_TRIGGER, known_skills, findings)
        raw = data.get("should_not_trigger")
        if isinstance(raw, list):
            for entry in raw:
                if isinstance(entry, dict) and isinstance(entry.get("request"), str):
                    negatives.setdefault(
                        entry["request"].strip().casefold(), []).append(
                        (name, str(entry.get("better_fit", ""))))

    for req, owners in negatives.items():
        owner = positives.get(req)
        for skill, better_fit in owners:
            if skill == owner:
                findings.append(
                    f"{skill}.json: request is both a should_trigger and a "
                    f"should_not_trigger for the same skill (contradictory "
                    f"labels; naming it in better_fit does not make this a "
                    f"handoff): {req!r}")
                continue
            if owner is not None and better_fit != owner:
                findings.append(
                    f"{skill}.json: should_not_trigger request is a "
                    f"should_trigger for {owner!r} but better_fit names "
                    f"{better_fit!r}, not {owner!r} (cross-skill "
                    f"collision): {req!r}")
                continue
            if (better_fit in known_skills
                    and classes[better_fit] == "user"
                    and not names_skill(req, better_fit)):
                findings.append(
                    f"{skill}.json: better_fit hands an unnamed request to "
                    f"user-invoked skill {better_fit!r}, which must not "
                    f"self-fire; name it in the request or mark the entry "
                    f"'{OUT_OF_SCOPE_PREFIX}: user-invoked only': {req!r}")
    return findings


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Validate paperthin trigger-eval fixtures against the "
                    "skills tree's routing contract.")
    parser.add_argument("--root", required=True,
                        help="path to the skills tree (contains README.md "
                             "and one directory per skill)")
    parser.add_argument("--fixtures",
                        help="trigger-eval fixtures directory "
                             "(default: <root>/../tests/trigger-evals)")
    args = parser.parse_args(argv)
    root = Path(args.root)
    fixture_dir = (Path(args.fixtures) if args.fixtures
                   else root.parent / "tests" / "trigger-evals")
    if not root.is_dir():
        print(f"FAIL  {root}: skills tree not found")
        return 1
    findings = validate(root, fixture_dir)
    for finding in findings:
        print(f"FAIL  {finding}")
    if findings:
        print(f"\n{len(findings)} trigger-eval finding(s)")
        return 1
    count = len(paperthin_skills(root))
    print(f"OK    {count} paperthin trigger-eval fixtures valid "
          f"({fixture_dir})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
