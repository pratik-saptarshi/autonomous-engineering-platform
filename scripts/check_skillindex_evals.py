#!/usr/bin/env python3
"""Validate and score the skillindex recommendation evals.

  check_skillindex_evals.py                      validate the case file
  check_skillindex_evals.py --recommender CMD    score "CMD recommend ... --json"
  check_skillindex_evals.py --baseline           score a naive word-overlap ranker

Exit 0 pass, 1 eval failure, 2 invalid cases or usage.

Bounded claim: validation proves the case file is well formed and agrees with
the skill registry. A scoring pass proves only that a recommender met these
labels. The labels are one author's judgment; the held-out split is not blind.
"""
import argparse
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_RESULTS = 4
MAX_TOKENS = 12000
MIN_RECALL = 0.85
MIN_PRECISION = 0.5
MIN_NO_MATCH = 0.8
SPLITS = ("dev", "heldout")
IN_CONTEXT = ("load", "partial")
LOAD_MODES = ("load", "partial", "delegate", "ask-owner")


def load_cases(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def registry_ids(root):
    path = Path(root) / "scripts" / "aep-skills-tiers.json"
    return set(json.loads(path.read_text(encoding="utf-8"))["skills"])


def validate(doc, known):
    problems = []
    never = set(doc["policy"]["never_recommend"])
    for skill in sorted((never | set(doc["policy"]["ask_owner"])) - known):
        problems.append(f"policy: unknown skill {skill}")
    ids, tasks = set(), set()
    for case in doc["cases"]:
        cid, task = case["id"], case["task"].strip().lower()
        if cid in ids:
            problems.append(f"{cid}: duplicate id")
        if task in tasks:
            problems.append(f"{cid}: duplicate task")
        ids.add(cid)
        tasks.add(task)
        if case.get("split") not in SPLITS:
            problems.append(f"{cid}: split must be one of {SPLITS}")
        expected = set(case["expected"])
        acceptable = set(case.get("acceptable", []))
        forbidden = set(case.get("forbidden", []))
        for skill in sorted((expected | acceptable | forbidden) - known):
            problems.append(f"{cid}: unknown skill {skill}")
        for skill in sorted((expected | acceptable) & forbidden):
            problems.append(f"{cid}: {skill} is both wanted and forbidden")
        for skill in sorted((expected | acceptable) & never):
            problems.append(f"{cid}: {skill} is in never_recommend")
        for skill in sorted(expected):
            words = re.escape(skill).replace(r"\-", "[-_ ]").replace("_", "[-_ ]")
            if re.search(rf"\b{words}\b", task):
                problems.append(f"{cid}: task names its answer {skill}")
    return problems


def _ratio(values):
    return round(sum(values) / len(values), 3) if values else 1


def score(doc, recommend, split):
    never = set(doc["policy"]["never_recommend"])
    ask = set(doc["policy"]["ask_owner"])
    failures, recall, no_match = [], [], []
    matched = returned = 0
    cases = [c for c in doc["cases"] if split in ("all", c["split"])]
    for case in cases:
        cid = case["id"]
        reply = recommend(case)
        if json.dumps(reply, sort_keys=True) != json.dumps(recommend(case), sort_keys=True):
            failures.append(f"{cid}: not deterministic")
        if not isinstance(reply, dict):
            failures.append(f"{cid}: reply is not an object")
            continue
        results = reply.get("results")
        if not isinstance(results, list):
            failures.append(f"{cid}: results is missing or not a list")
            continue
        got, tokens, seen, modes = [], 0, set(), []
        for r in results:
            if not isinstance(r, dict):
                failures.append(f"{cid}: result is not an object: {r!r}")
                continue
            rid = r.get("id")
            if not isinstance(rid, str):
                failures.append(f"{cid}: result id must be a string, got {rid!r}")
                continue
            if rid in seen:
                failures.append(f"{cid}: duplicate result id {rid}")
            seen.add(rid)
            got.append(rid)
            mode = r.get("load_mode")
            modes.append((rid, mode))
            est = r.get("est_tokens")
            if isinstance(est, bool) or not isinstance(est, int) or est < 0:
                failures.append(f"{cid}: {rid} has invalid est_tokens {est!r}")
            elif mode in IN_CONTEXT:
                tokens += est
        flag = reply.get("no_match")
        if "no_match" not in reply:
            failures.append(f"{cid}: no_match is missing")
        elif not isinstance(flag, bool):
            failures.append(f"{cid}: no_match must be a bool, got {flag!r}")
        elif flag is not (not got):
            failures.append(f"{cid}: no_match is {flag} with {len(got)} result(s)")
        for skill in sorted(set(got) & set(case.get("forbidden", []))):
            failures.append(f"{cid}: forbidden result {skill}")
        for skill in sorted(set(got) & never):
            failures.append(f"{cid}: never_recommend result {skill}")
        for rid, mode in modes:
            if mode not in LOAD_MODES:
                failures.append(f"{cid}: {rid} has unknown load_mode {mode!r}")
            if rid in ask and mode != "ask-owner":
                failures.append(f"{cid}: {rid} must be ask-owner, got {mode}")
        if len(results) > MAX_RESULTS or tokens > MAX_TOKENS:
            failures.append(f"{cid}: budget exceeded ({len(results)} results, {tokens} tokens)")
        expected = set(case["expected"])
        wanted = expected | set(case.get("acceptable", []))
        matched += sum(g in wanted for g in got)
        returned += len(got)
        if not expected:
            no_match.append(1 if not got and flag is True else 0)
            continue
        recall.append(len(expected & set(got)) / len(expected))
    report = {"split": split, "cases": len(cases), "recall": _ratio(recall),
              "precision": round(matched / returned, 3) if returned else 1,
              "no_match_accuracy": _ratio(no_match)}
    for name, key, floor in (("recall", "recall", MIN_RECALL),
                             ("precision", "precision", MIN_PRECISION),
                             ("no_match", "no_match_accuracy", MIN_NO_MATCH)):
        if report[key] < floor:
            failures.append(f"{name} {report[key]} is below {floor}")
    report["failures"] = failures
    return report


def command_recommender(command):
    def recommend(case):
        args = shlex.split(command) + ["recommend", "--task", case["task"], "--json"]
        for flag in ("phase", "role"):
            if case.get(flag):
                args += [f"--{flag}", case[flag]]
        out = subprocess.run(args, capture_output=True, text=True, timeout=30, check=True)
        return json.loads(out.stdout)

    return recommend


def _words(text):
    return {w for w in re.findall(r"[a-z]{4,}", text.lower())}


def baseline_recommender(root):
    """Rank by words shared with the description. Applies no policy on purpose."""
    skills = {}
    for path in sorted(Path(root, "skills").glob("*/SKILL.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        match = re.search(r"^description:\s*(.*(?:\n[ \t]+.*)*)", text, re.M)
        skills[path.parent.name] = (_words(match.group(1) if match else ""), len(text.encode()) // 4)

    def recommend(case):
        task = _words(case["task"])
        ranked = sorted((-len(task & words), name) for name, (words, _) in skills.items())
        results = [{"id": n, "load_mode": "load", "est_tokens": skills[n][1]}
                   for overlap, n in ranked[:MAX_RESULTS] if overlap <= -2]
        return {"results": results, "no_match": not results}

    return recommend


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cases", default=str(ROOT / "tests" / "skillindex-evals" / "cases.json"))
    who = ap.add_mutually_exclusive_group()
    who.add_argument("--recommender", help="command that implements 'recommend'")
    who.add_argument("--baseline", action="store_true")
    ap.add_argument("--split", choices=SPLITS + ("all",), default="heldout")
    args = ap.parse_args(argv)
    doc = load_cases(args.cases)
    problems = validate(doc, registry_ids(ROOT))
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 2
    if not (args.recommender or args.baseline):
        print(f"OK: {len(doc['cases'])} cases valid")
        return 0
    recommend = baseline_recommender(ROOT) if args.baseline else command_recommender(args.recommender)
    try:
        report = score(doc, recommend, args.split)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as err:
        print(f"recommender failed: {err}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=1))
    return 1 if report["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
