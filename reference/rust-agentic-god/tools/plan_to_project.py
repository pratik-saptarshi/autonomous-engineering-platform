#!/usr/bin/env python3
"""Project docs/GOVERNANCE_PLAN.md onto a GitHub Projects V2 board as draft items.

Standard library only; talks to GitHub through the `gh` CLI (needs the `project` scope).

  plan    parse the plan; with a live board, also show what apply would change (read-only)
  apply   create missing draft items and set field values (needs --apply)
  verify  compare the board with the plan (read-only)

Design rules, shared with the AEP sync tool:
  * dry-run first: nothing is written without --apply
  * identity is a body marker `<!-- god-plan:<ID> -->`; titles are never identity
  * the tool never renames or deletes a project, field or item
  * reports go outside the repo (default ~/.local/state/god-plan-sync) because they hold live IDs

The board, its custom fields and the repo link are created once by hand (see docs/BOARD.md).
"""
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

DOC = Path(__file__).resolve().parent.parent / "docs" / "GOVERNANCE_PLAN.md"
STATE_DIR = Path.home() / ".local/state/god-plan-sync"
MARK = "god-plan"
MARKER_RE = re.compile(r"<!-- god-plan:([A-Za-z0-9.\-]+) -->")
BATCH = 8  # aliases per request; the AEP tool's 40 drew HTTP 502 from GitHub
LEVELS = ["Capability", "Feature", "Function", "Task", "Outcome", "Criterion", "Gap"]
STATES = ["DOCUMENTED", "DONE", "VERIFY", "PLAN", "PASS", "FAIL", "UNTESTED", "OPEN"]
CAPS = ["CAP-%02d" % i for i in range(1, 9)]
FIELD_TYPES = {
    "Level": "SINGLE_SELECT", "Capability": "SINGLE_SELECT", "State": "SINGLE_SELECT",
    "Basis": "TEXT", "Node ID": "TEXT", "Parent": "TEXT",
}
EXIT_PARTIAL, EXIT_AUTH, EXIT_RATE = 2, 3, 6


class ToolError(Exception):
    pass


# ---------------------------------------------------------------- parsing

def _short(s, n=88):
    s = re.sub(r"[`*]", "", s).strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def parse(text):
    """Return a list of node dicts in document order."""
    nodes, fbasis, ftitle = [], {}, {}

    def add(nid, level, title, body, state, basis, parent):
        nodes.append({
            "id": nid, "level": level, "title": _short(title), "text": body.strip(),
            "state": state, "basis": basis, "parent": parent,
            "capability": nid[:6] if nid.startswith("CAP-") else (
                "CAP-" + re.search(r"(\d\d)", nid).group(1) if nid[0] in "FTOA" and not nid.startswith("GAP") else ""),
        })

    for line in text.splitlines():
        m = re.match(r"### (CAP-\d\d) (.+)$", line)
        if m:
            add(m[1], "Capability", m[2], m[2], "DOCUMENTED", "", "")
            continue
        m = re.match(r"#### (F-\d\d\.\d) (.+)$", line)
        if m:
            tags = re.findall(r"`\[([^\]]+)\]`", m[2])
            basis = ", ".join(tags)
            fbasis[m[1]] = basis
            title = m[2].split("`")[0].strip()
            ftitle[m[1]] = title
            add(m[1], "Feature", title, m[2], "DOCUMENTED", basis, "CAP-" + m[1][2:4])
            continue
        m = re.match(r"\s*- (FN-\d\d\.\d\.[a-z]) (.+)$", line)
        if m:
            f = "F-" + m[1][3:7]
            add(m[1], "Function", m[2], m[2], "DOCUMENTED", fbasis.get(f, ""), f)
            continue
        hits = list(re.finditer(r"\b(T-\d\d\.\d\.\d+) `(DONE|VERIFY|PLAN)`", line))
        for i, h in enumerate(hits):
            end = hits[i + 1].start() if i + 1 < len(hits) else len(line)
            seg = line[h.end():end].strip(" ;.\t")
            f = "F-" + h[1][2:6]
            title = seg or "%s (%s)" % (ftitle.get(f, "task"), h[2])
            add(h[1], "Task", title, seg or "(no further description in the plan)", h[2], fbasis.get(f, ""), f)
        m = re.match(r"- Outcome (O-\d\d\.\d): (.+)$", line)
        if m:
            f = "F-" + m[1][2:]
            add(m[1], "Outcome", m[2], m[2], "DOCUMENTED", fbasis.get(f, ""), f)
            continue
        m = re.match(r"- (AC-\d\d\.\d\.\d+) (.+)$", line)
        if m:
            st = re.search(r"\*\*(PASS|FAIL|UNTESTED)\*\*", m[2])
            f = "F-" + m[1][3:7]
            add(m[1], "Criterion", m[2].split("**")[0], m[2], st[1] if st else "UNTESTED",
                fbasis.get(f, ""), f)
            continue
        m = re.match(r"\| (GAP-\d\d) \| (.+?) \| (.+?) \| (.+?) \| (.+?) \|$", line)
        if m:
            body = "%s\n\nSeverity: %s\nEvidence: %s\nNext step: %s" % (m[2], m[3], m[4], m[5])
            add(m[1], "Gap", m[2], body, "OPEN", "", "")
    return nodes


def desired_values(n):
    v = {"Level": n["level"], "State": n["state"], "Node ID": n["id"]}
    if n["capability"]:
        v["Capability"] = n["capability"]
    if n["basis"]:
        v["Basis"] = n["basis"]
    if n["parent"]:
        v["Parent"] = n["parent"]
    return v


def item_title(n):
    return "%s · %s" % (n["id"], n["title"])


def item_body(n):
    head = "<!-- %s:%s -->\n" % (MARK, n["id"])
    meta = "**%s** · state **%s**" % (n["level"], n["state"])
    if n["parent"]:
        meta += " · parent `%s`" % n["parent"]
    if n["basis"]:
        meta += " · basis %s" % n["basis"]
    return "%s%s\n\n%s\n\nSource: docs/GOVERNANCE_PLAN.md" % (head, meta, n["text"])


# ---------------------------------------------------------------- GitHub access

def gql(query, variables=None, retries=0):
    payload = json.dumps({"query": query, "variables": variables or {}})
    for attempt in range(retries + 1):
        p = subprocess.run(["gh", "api", "graphql", "--input", "-"], input=payload,
                           capture_output=True, text=True, timeout=180)
        out = (p.stderr or "") + (p.stdout or "")
        if p.returncode == 0:
            d = json.loads(p.stdout)
            if d.get("errors"):
                raise ToolError("GRAPHQL_ERROR " + json.dumps(d["errors"])[:400])
            return d["data"]
        if re.search(r"rate limit|RATE_LIMITED", out, re.I):
            raise ToolError("RATE_LIMIT " + out[:200])
        if re.search(r"scope|INSUFFICIENT_SCOPES|401|403", out):
            raise ToolError("AUTH " + out[:200])
        if attempt < retries and re.search(r"50[234]|timed? ?out|temporarily", out, re.I):
            time.sleep(2 ** (attempt + 1))
            continue
        raise ToolError("GH_API_ERROR " + out[:300].strip())


READ_Q = """query($o:String!,$n:Int!,$after:String){user(login:$o){projectV2(number:$n){
 id title public
 fields(first:50){nodes{__typename
  ... on ProjectV2Field{id name dataType}
  ... on ProjectV2SingleSelectField{id name dataType options{id name}}}}
 items(first:100,after:$after){pageInfo{hasNextPage endCursor}
  nodes{id isArchived content{__typename ... on DraftIssue{title body}}
   fieldValues(first:30){nodes{__typename
    ... on ProjectV2ItemFieldTextValue{text field{... on ProjectV2FieldCommon{name}}}
    ... on ProjectV2ItemFieldSingleSelectValue{name field{... on ProjectV2FieldCommon{name}}}}}}}}}}"""


def read_board(owner, number):
    proj, items, after = None, [], None
    while True:
        d = gql(READ_Q, {"o": owner, "n": number, "after": after}, retries=2)["user"]["projectV2"]
        if d is None:
            raise ToolError("PROJECT_NOT_FOUND %s #%s" % (owner, number))
        proj = proj or d
        items += d["items"]["nodes"]
        if not d["items"]["pageInfo"]["hasNextPage"]:
            break
        after = d["items"]["pageInfo"]["endCursor"]
        if len(items) > 5000:
            raise ToolError("PAGINATION_CEILING")
    fields = {}
    for f in proj["fields"]["nodes"]:
        if f.get("name") in FIELD_TYPES:
            fields[f["name"]] = {"id": f["id"], "dataType": f["dataType"],
                                 "options": {o["name"]: o["id"] for o in f.get("options", [])}}
    managed, dupes, foreign = {}, [], 0
    for it in items:
        if it["isArchived"]:
            continue
        body = (it["content"] or {}).get("body") or ""
        m = MARKER_RE.search(body)
        if not m:
            foreign += 1
            continue
        vals = {}
        for fv in it["fieldValues"]["nodes"]:
            nm = (fv.get("field") or {}).get("name")
            if nm in FIELD_TYPES:
                vals[nm] = fv.get("text") if "text" in fv else fv.get("name")
        if m[1] in managed:
            dupes.append(m[1])
        managed[m[1]] = {"item": it["id"], "values": vals,
                         "title": (it["content"] or {}).get("title")}
    return {"id": proj["id"], "title": proj["title"], "public": proj["public"],
            "fields": fields, "managed": managed, "dupes": dupes, "foreign": foreign}


def check_schema(board):
    errs = []
    for name, typ in FIELD_TYPES.items():
        f = board["fields"].get(name)
        if not f:
            errs.append("FIELD_MISSING %s" % name)
        elif f["dataType"] != typ:
            errs.append("FIELD_TYPE_MISMATCH %s is %s, want %s" % (name, f["dataType"], typ))
    want = {"Level": LEVELS, "Capability": CAPS, "State": STATES}
    for name, opts in want.items():
        f = board["fields"].get(name)
        if f:
            for o in opts:
                if o not in f["options"]:
                    errs.append("FIELD_OPTION_MISSING %s=%s" % (name, o))
    return errs


def diff(nodes, board):
    create = [n for n in nodes if n["id"] not in board["managed"]]
    ops = []
    for n in nodes:
        cur = board["managed"].get(n["id"])
        for fname, val in desired_values(n).items():
            if cur is None or cur["values"].get(fname) != val:
                ops.append((n["id"], fname, val))
    extra = sorted(set(board["managed"]) - {n["id"] for n in nodes})
    return create, ops, extra


def build_create(project_id, batch):
    decl, body, vs = ["$p:ID!"], [], {"p": project_id}
    for k, n in enumerate(batch):
        decl += ["$t%d:String!" % k, "$b%d:String!" % k]
        vs["t%d" % k], vs["b%d" % k] = item_title(n), item_body(n)
        body.append("c%d:addProjectV2DraftIssue(input:{projectId:$p,title:$t%d,body:$b%d})"
                    "{projectItem{id}}" % (k, k, k))
    return "mutation(%s){%s}" % (",".join(decl), " ".join(body)), vs


def build_update(project_id, batch, fields, item_ids):
    decl, body, vs = ["$p:ID!"], [], {"p": project_id}
    for k, (nid, fname, val) in enumerate(batch):
        f = fields[fname]
        decl += ["$i%d:ID!" % k, "$f%d:ID!" % k, "$v%d:String!" % k]
        vs["i%d" % k], vs["f%d" % k] = item_ids[nid], f["id"]
        if f["dataType"] == "SINGLE_SELECT":
            vs["v%d" % k] = f["options"][val]
            value = "{singleSelectOptionId:$v%d}" % k
        else:
            vs["v%d" % k] = val
            value = "{text:$v%d}" % k
        body.append("u%d:updateProjectV2ItemFieldValue(input:{projectId:$p,itemId:$i%d,"
                    "fieldId:$f%d,value:%s}){clientMutationId}" % (k, k, k, value))
    return "mutation(%s){%s}" % (",".join(decl), " ".join(body)), vs


def chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def rate_ok(floor=500):
    d = gql("query{rateLimit{remaining}}")
    return d["rateLimit"]["remaining"] >= floor


# ---------------------------------------------------------------- commands

def summarize(nodes):
    by = {lv: sum(1 for n in nodes if n["level"] == lv) for lv in LEVELS}
    return by


def save_report(path, payload):
    if not path:
        return
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, indent=1, sort_keys=True), encoding="utf-8")


def cmd_plan(a, nodes):
    print("nodes=%d %s" % (len(nodes), json.dumps(summarize(nodes))))
    if a.offline:
        return 0
    board = read_board(a.owner, a.project)
    errs = check_schema(board)
    create, ops, extra = diff(nodes, board)
    print("board=%r public=%s managed=%d foreign=%d" % (board["title"], board["public"],
                                                          len(board["managed"]), board["foreign"]))
    print("create_item=%d set_field=%d unexpected_managed=%d" % (len(create), len(ops), len(extra)))
    for e in errs + (["DUPLICATE_IDENTITY %s" % d for d in board["dupes"]]):
        print("ERROR", e)
    save_report(a.report, {"command": "plan", "create": [n["id"] for n in create],
                           "set_field": len(ops), "errors": errs})
    return EXIT_PARTIAL if errs or board["dupes"] else 0


def cmd_apply(a, nodes):
    board = read_board(a.owner, a.project)
    errs = check_schema(board) + ["DUPLICATE_IDENTITY %s" % d for d in board["dupes"]]
    if errs:
        print("apply BLOCKED:", "; ".join(errs))
        return EXIT_PARTIAL
    create, ops, extra = diff(nodes, board)
    print("%s: create_item=%d set_field=%d" % ("APPLY" if a.apply else "DRY RUN", len(create), len(ops)))
    if not a.apply:
        print("DRY RUN: no mutation was sent. Pass --apply to execute.")
        return 0
    if not rate_ok():
        print("apply BLOCKED: GraphQL budget below floor")
        return EXIT_RATE
    item_ids = {k: v["item"] for k, v in board["managed"].items()}
    done_create = done_set = 0
    failures = []
    try:
        for batch in chunks(create, BATCH):  # creates are never blindly retried
            q, vs = build_create(board["id"], batch)
            d = gql(q, vs)
            for k, n in enumerate(batch):
                item_ids[n["id"]] = d["c%d" % k]["projectItem"]["id"]
            done_create += len(batch)
        # every item now exists: recompute so new items get all their values
        todo = [o for o in ops if o[0] in item_ids]
        for batch in chunks(todo, BATCH):
            q, vs = build_update(board["id"], batch, board["fields"], item_ids)
            gql(q, vs, retries=3)  # idempotent, so transient 50x is retried with backoff
            done_set += len(batch)
    except ToolError as e:
        failures.append(str(e))
        print("apply FAILED:", e)
    print("created=%d field_values_set=%d errors=%d" % (done_create, done_set, len(failures)))
    save_report(a.report, {"command": "apply", "created": done_create, "set": done_set,
                           "errors": failures})
    if failures:
        return EXIT_AUTH if failures[0].startswith("AUTH") else (
            EXIT_RATE if failures[0].startswith("RATE") else EXIT_PARTIAL)
    return 0


def cmd_verify(a, nodes):
    board = read_board(a.owner, a.project)
    create, ops, extra = diff(nodes, board)
    bad_hygiene = [k for k, v in board["managed"].items()
                   if re.search(r"gho_|ghp_|github_pat_|@[a-z0-9-]+\.[a-z]{2,}", v["title"] or "")]
    checks = [
        ("FIELD_SCHEMA", not check_schema(board), "; ".join(check_schema(board)) or "required fields present"),
        ("COVERAGE", not create, "%d/%d plan items present" % (len(nodes) - len(create), len(nodes))),
        ("UNIQUENESS", not board["dupes"], "%d duplicate identities" % len(board["dupes"])),
        ("NO_EXTRAS", not extra, "%d managed items not in the plan" % len(extra)),
        ("FIELD_VALUES", not ops, "%d field values differ" % len(ops)),
        ("HYGIENE", not bad_hygiene, "%d titles with token/email-like text" % len(bad_hygiene)),
    ]
    ok = all(c[1] for c in checks)
    print("verify", "PASS" if ok else "FAIL")
    for name, good, detail in checks:
        print("  [%s] %s: %s" % ("PASS" if good else "FAIL", name, detail))
    save_report(a.report, {"command": "verify", "ok": ok,
                           "checks": [{"name": n, "ok": g, "detail": d} for n, g, d in checks]})
    return 0 if ok else EXIT_PARTIAL


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=["plan", "apply", "verify"])
    ap.add_argument("--owner", default="pratik-saptarshi")
    ap.add_argument("--project", type=int)
    ap.add_argument("--doc", default=str(DOC))
    ap.add_argument("--offline", action="store_true", help="plan only: parse the doc, no GitHub calls")
    ap.add_argument("--apply", action="store_true", help="apply only: actually mutate")
    ap.add_argument("--report", help="write a JSON report here (keep it outside the repo)")
    a = ap.parse_args(argv)
    nodes = parse(Path(a.doc).read_text(encoding="utf-8"))
    ids = [n["id"] for n in nodes]
    if len(ids) != len(set(ids)):
        print("ERROR duplicate node IDs in the plan:", sorted({i for i in ids if ids.count(i) > 1}))
        return 1
    if a.command == "plan" and a.offline:
        return cmd_plan(a, nodes)
    if a.project is None:
        print("ERROR --project is required unless `plan --offline`")
        return 1
    try:
        return {"plan": cmd_plan, "apply": cmd_apply, "verify": cmd_verify}[a.command](a, nodes)
    except ToolError as e:
        print("ERROR", e)
        return EXIT_AUTH if str(e).startswith("AUTH") else (EXIT_RATE if str(e).startswith("RATE") else 1)


if __name__ == "__main__":
    sys.exit(main())
