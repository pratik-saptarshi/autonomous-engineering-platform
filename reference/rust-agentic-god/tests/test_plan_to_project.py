import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import plan_to_project as P  # noqa: E402

TEXT = (ROOT / "docs" / "GOVERNANCE_PLAN.md").read_text(encoding="utf-8")
NODES = P.parse(TEXT)


def by(level):
    return [n for n in NODES if n["level"] == level]


class ParseAgainstThePlan(unittest.TestCase):
    """Counts are checked against the plan's own traceability table, not against the parser."""

    def table_total(self):
        m = re.search(r"\| Total \| (\d+) \| (\d+) \| (\d+) \| (\d+) \| (\d+) \|", TEXT)
        self.assertIsNotNone(m, "traceability Total row not found")
        return tuple(int(x) for x in m.groups())

    def test_features_and_criteria_match_the_table(self):
        feats, crit, ok, fail, untested = self.table_total()
        self.assertEqual(len(by("Feature")), feats)
        self.assertEqual(len(by("Criterion")), crit)
        states = [n["state"] for n in by("Criterion")]
        self.assertEqual((states.count("PASS"), states.count("FAIL"), states.count("UNTESTED")),
                         (ok, fail, untested))

    def test_eight_capabilities_and_gap_register(self):
        self.assertEqual([n["id"] for n in by("Capability")], P.CAPS)
        self.assertEqual(len(by("Gap")), len(re.findall(r"^\| GAP-\d\d \|", TEXT, re.M)))

    def test_ids_unique_and_parents_resolve(self):
        ids = [n["id"] for n in NODES]
        self.assertEqual(len(ids), len(set(ids)))
        known = set(ids)
        for n in NODES:
            if n["parent"]:
                self.assertIn(n["parent"], known, n["id"])

    def test_every_task_has_a_known_state_and_title(self):
        for n in by("Task"):
            self.assertIn(n["state"], {"DONE", "VERIFY", "PLAN"})
            self.assertTrue(n["title"].strip(), n["id"])

    def test_values_use_only_declared_options(self):
        for n in NODES:
            v = P.desired_values(n)
            self.assertIn(v["Level"], P.LEVELS)
            self.assertIn(v["State"], P.STATES)
            if "Capability" in v:
                self.assertIn(v["Capability"], P.CAPS)

    def test_capability_follows_the_id(self):
        for n in NODES:
            if n["level"] == "Gap":
                self.assertEqual(n["capability"], "")
            else:
                self.assertEqual(n["capability"], "CAP-" + re.search(r"(\d\d)", n["id"]).group(1))


class Bodies(unittest.TestCase):
    def test_marker_round_trips_for_every_node(self):
        for n in NODES:
            self.assertEqual(P.MARKER_RE.search(P.item_body(n))[1], n["id"])

    def test_no_secret_or_email_like_text_in_bodies(self):
        pat = re.compile(r"gho_|ghp_|github_pat_|[\w.+-]+@[\w-]+\.[\w.]+")
        for n in NODES:
            self.assertIsNone(pat.search(P.item_title(n) + P.item_body(n)), n["id"])


class BatchBuilders(unittest.TestCase):
    fields = {
        "Level": {"id": "F1", "dataType": "SINGLE_SELECT", "options": {"Task": "O1"}},
        "Node ID": {"id": "F2", "dataType": "TEXT", "options": {}},
    }

    def test_create_batch_uses_variables_not_string_interpolation(self):
        q, vs = P.build_create("PROJ", [NODES[0], NODES[1]])
        self.assertIn("c0:addProjectV2DraftIssue", q)
        self.assertIn("c1:addProjectV2DraftIssue", q)
        self.assertNotIn(NODES[0]["title"], q)
        self.assertEqual(vs["t0"], P.item_title(NODES[0]))

    def test_update_batch_maps_select_and_text(self):
        ops = [("A", "Level", "Task"), ("A", "Node ID", "T-1")]
        q, vs = P.build_update("PROJ", ops, self.fields, {"A": "ITEM"})
        self.assertIn("singleSelectOptionId:$v0", q)
        self.assertIn("text:$v1", q)
        self.assertEqual((vs["v0"], vs["v1"], vs["i0"]), ("O1", "T-1", "ITEM"))

    def test_batches_never_exceed_the_limit(self):
        self.assertTrue(all(len(c) <= P.BATCH for c in P.chunks(list(range(100)), P.BATCH)))
        self.assertLessEqual(P.BATCH, 10)


class Diff(unittest.TestCase):
    def test_diff_is_empty_when_board_matches(self):
        board = {"managed": {n["id"]: {"item": "i", "values": P.desired_values(n), "title": ""}
                             for n in NODES}, "dupes": []}
        create, ops, extra = P.diff(NODES, board)
        self.assertEqual((create, ops, extra), ([], [], []))

    def test_diff_finds_missing_changed_and_extra(self):
        vals = {n["id"]: {"item": "i", "values": P.desired_values(n), "title": ""} for n in NODES}
        gone = NODES[0]["id"]
        del vals[gone]
        vals[NODES[1]["id"]]["values"]["State"] = "WRONG"
        vals["X-99"] = {"item": "x", "values": {}, "title": ""}
        create, ops, extra = P.diff(NODES, {"managed": vals, "dupes": []})
        self.assertEqual([n["id"] for n in create], [gone])
        self.assertIn((NODES[1]["id"], "State", NODES[1]["state"]), ops)
        self.assertEqual(extra, ["X-99"])


if __name__ == "__main__":
    unittest.main()
