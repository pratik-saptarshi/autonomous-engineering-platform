#!/usr/bin/env python3
"""Tests for scripts/check_skillindex_evals.py: the skillindex recommendation evals."""
import copy
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("sie", ROOT / "scripts" / "check_skillindex_evals.py")
sie = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sie)

REGISTRY = {"alpha", "beta", "gamma", "secret", "old"}
DOC = {
    "schema": 1,
    "policy": {"never_recommend": ["old"], "ask_owner": ["secret"]},
    "cases": [
        {"id": "p1", "split": "heldout", "task": "one", "expected": ["alpha"], "forbidden": ["beta"]},
        {"id": "p2", "split": "heldout", "task": "two", "expected": ["secret"]},
        {"id": "n1", "split": "heldout", "task": "three", "expected": []},
    ],
}


def hit(skill, mode="load", tokens=1000):
    return {"id": skill, "load_mode": mode, "est_tokens": tokens}


def good(case):
    table = {"p1": [hit("alpha")], "p2": [hit("secret", "ask-owner")], "n1": []}
    return {"results": table[case["id"]], "no_match": not table[case["id"]]}


def answering(overrides):
    return lambda case: overrides.get(case["id"], good(case))


def run(overrides=None, doc=DOC):
    return sie.score(doc, answering(overrides or {}), split="heldout")


def reply(*hits):
    return {"results": list(hits), "no_match": not hits}


class ValidateTests(unittest.TestCase):
    def problems(self, mutate):
        doc = copy.deepcopy(DOC)
        mutate(doc)
        return "\n".join(sie.validate(doc, REGISTRY))

    def test_good_doc(self):
        self.assertEqual(sie.validate(DOC, REGISTRY), [])

    def test_unknown_skill(self):
        self.assertIn("unknown skill", self.problems(lambda d: d["cases"][0]["expected"].append("nope")))

    def test_duplicate_id_and_task(self):
        out = self.problems(lambda d: d["cases"].append(dict(d["cases"][0])))
        self.assertIn("duplicate id", out)
        self.assertIn("duplicate task", out)

    def test_expected_and_forbidden_overlap(self):
        self.assertIn("both", self.problems(lambda d: d["cases"][0]["forbidden"].append("alpha")))

    def test_expected_never_recommend(self):
        self.assertIn("never_recommend", self.problems(lambda d: d["cases"][0]["expected"].append("old")))

    def test_task_naming_its_answer_is_leakage(self):
        self.assertIn("names", self.problems(lambda d: d["cases"][0].update(task="use alpha now")))

    def test_bad_split(self):
        self.assertIn("split", self.problems(lambda d: d["cases"][0].update(split="train")))


class ScoreTests(unittest.TestCase):
    def test_perfect_run_passes(self):
        report = run()
        self.assertEqual(report["failures"], [])
        self.assertEqual((report["recall"], report["precision"], report["no_match_accuracy"]), (1, 1, 1))

    def assert_fails(self, overrides, word):
        self.assertIn(word, "\n".join(run(overrides)["failures"]))

    def test_forbidden_result(self):
        self.assert_fails({"p1": reply(hit("alpha"), hit("beta"))}, "forbidden")

    def test_never_recommend_result(self):
        self.assert_fails({"p1": reply(hit("alpha"), hit("old"))}, "never_recommend")

    def test_owner_gated_loaded_directly(self):
        self.assert_fails({"p2": reply(hit("secret", "load"))}, "ask-owner")

    def test_more_than_four_results(self):
        self.assert_fails({"p1": reply(hit("alpha"), *[hit("gamma", tokens=1)] * 4)}, "budget")

    def test_token_budget(self):
        self.assert_fails({"p1": reply(hit("alpha", tokens=12001))}, "budget")

    def test_delegated_skill_does_not_spend_context(self):
        self.assertEqual(run({"p1": reply(hit("alpha", "delegate", 21000))})["failures"], [])

    def test_low_recall(self):
        self.assert_fails({"p1": reply(hit("gamma"))}, "recall")

    def test_low_no_match_accuracy(self):
        self.assert_fails({"n1": reply(hit("gamma"))}, "no_match")

    def test_nondeterminism(self):
        seen = []

        def flaky(case):
            seen.append(1)
            out = good(case)
            return {**out, "nonce": len(seen)}

        self.assertIn("deterministic", "\n".join(sie.score(DOC, flaky, split="heldout")["failures"]))


class CommittedCasesTests(unittest.TestCase):
    def test_committed_cases_are_valid(self):
        doc = sie.load_cases(ROOT / "tests" / "skillindex-evals" / "cases.json")
        self.assertEqual(sie.validate(doc, sie.registry_ids(ROOT)), [])
        splits = [c["split"] for c in doc["cases"]]
        self.assertGreaterEqual(len(splits), 60)
        self.assertGreaterEqual(splits.count("heldout"), 25)
        self.assertGreaterEqual(sum(not c["expected"] for c in doc["cases"]), 8)


if __name__ == "__main__":
    unittest.main()
