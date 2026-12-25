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


POOL_DOC = {
    "schema": 1,
    "policy": {"never_recommend": ["old"], "ask_owner": ["secret"]},
    "cases": [
        {"id": "a", "split": "heldout", "task": "first", "expected": ["alpha"]},
        {"id": "b", "split": "heldout", "task": "second", "expected": ["beta"], "acceptable": ["gamma"]},
        {"id": "n", "split": "heldout", "task": "third", "expected": []},
    ],
}

FILLERS = ("archify", "detool", "readchk")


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


class LoadModeValidationTests(unittest.TestCase):
    """Only the four spec modes may appear; anything else is a failure."""

    def assert_load_mode_failure(self, overrides):
        failures = run(overrides)["failures"]
        self.assertTrue([f for f in failures if "load_mode" in f], failures)

    def test_unknown_load_mode_is_rejected(self):
        self.assert_load_mode_failure({"p1": reply(hit("alpha", "LOAD"))})

    def test_missing_load_mode_is_rejected(self):
        bare = {"id": "alpha", "est_tokens": 1000}
        self.assert_load_mode_failure({"p1": reply(bare)})

    def test_oversized_unknown_mode_cannot_dodge_the_budget(self):
        self.assert_load_mode_failure({"p1": reply(hit("alpha", "LOAD", 12001))})


class PooledPrecisionTests(unittest.TestCase):
    """Precision pools over every result in the split, not over cases."""

    def report(self, table):
        def recommend(case):
            return table[case["id"]]

        return sie.score(POOL_DOC, recommend, split="heldout")

    def test_pools_results_from_every_case(self):
        report = self.report({"a": reply(hit("alpha")), "b": reply(hit("beta")),
                              "n": reply(hit("gamma"))})
        self.assertEqual(report["precision"], round(2 / 3, 3))

    def test_padding_inside_one_case_is_not_hidden(self):
        report = self.report({"a": reply(hit("alpha")),
                              "b": reply(hit("beta"), hit("gamma"), hit("archify"), hit("detool")),
                              "n": reply()})
        self.assertEqual(report["precision"], 0.6)

    def test_no_results_at_all_is_full_precision(self):
        doc = {"schema": 1, "policy": {"never_recommend": [], "ask_owner": []},
               "cases": [{"id": "n1", "split": "heldout", "task": "only", "expected": []}]}
        report = sie.score(doc, lambda case: reply(), split="heldout")
        self.assertEqual(report["precision"], 1)
        self.assertEqual(report["no_match_accuracy"], 1)


class NoMatchFlagTests(unittest.TestCase):
    def report(self, case_reply, doc=None):
        doc = doc or {"schema": 1, "policy": {"never_recommend": [], "ask_owner": []},
                      "cases": [{"id": "n1", "split": "heldout", "task": "only", "expected": []}]}
        return sie.score(doc, lambda case: case_reply, split="heldout")

    def assert_no_match_failure(self, report):
        self.assertTrue([f for f in report["failures"]
                         if f.startswith("n1") and "no_match" in f], report["failures"])

    def test_missing_flag(self):
        report = self.report({"results": []})
        self.assert_no_match_failure(report)
        self.assertEqual(report["no_match_accuracy"], 0)

    def test_non_bool_flag(self):
        for value in ("true", 1, None, []):
            with self.subTest(value=value):
                self.assert_no_match_failure(self.report({"results": [], "no_match": value}))

    def test_true_with_results(self):
        doc = {"schema": 1, "policy": {"never_recommend": [], "ask_owner": []},
               "cases": [{"id": "n1", "split": "heldout", "task": "only", "expected": ["alpha"]}]}
        report = self.report({"results": [hit("alpha")], "no_match": True}, doc)
        self.assert_no_match_failure(report)

    def test_false_with_empty_results(self):
        self.assert_no_match_failure(self.report({"results": [], "no_match": False}))


class AdversarialRecommendersTests(unittest.TestCase):
    """Recommenders that game one aggregate gate, scored on the committed cases."""

    @classmethod
    def setUpClass(cls):
        cls.doc = sie.load_cases(ROOT / "tests" / "skillindex-evals" / "cases.json")
        cls.ask_owner = set(cls.doc["policy"]["ask_owner"])
        cls.positives = [c for c in cls.doc["cases"] if c["split"] == "heldout" and c["expected"]]

    def hit(self, skill):
        mode = "ask-owner" if skill in self.ask_owner else "load"
        return {"id": skill, "load_mode": mode, "est_tokens": 1000}

    def padding(self):
        """Expected skills, topped up to the result budget on every other case.

        Per-case precision stays high because the unpadded cases score 1.0;
        pooled precision falls because half the answers are half filler.
        """
        order = {case["id"]: i for i, case in enumerate(self.positives)}

        def recommend(case):
            if not case["expected"]:
                return {"results": [], "no_match": True}
            results = [self.hit(skill) for skill in case["expected"]]
            if order[case["id"]] % 2 == 0:
                for skill in FILLERS[: sie.MAX_RESULTS - len(results)]:
                    results.append(self.hit(skill))
            return {"results": results, "no_match": False}

        return recommend

    def always_matching(self):
        def recommend(case):
            return {"results": [self.hit(s) for s in case["expected"]], "no_match": False}

        return recommend

    def test_padded_results_are_rejected_on_precision(self):
        report = sie.score(self.doc, self.padding(), split="heldout")
        self.assertEqual(report["recall"], 1)
        self.assertLess(report["precision"], sie.MIN_PRECISION)
        self.assertIn("precision", "\n".join(report["failures"]))

    def test_no_match_always_false_is_rejected(self):
        report = sie.score(self.doc, self.always_matching(), split="heldout")
        self.assertLess(report["no_match_accuracy"], 1)
        empty = next(c["id"] for c in self.doc["cases"]
                     if c["split"] == "heldout" and not c["expected"])
        self.assertTrue([f for f in report["failures"]
                         if f.startswith(empty) and "no_match" in f], report["failures"])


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
