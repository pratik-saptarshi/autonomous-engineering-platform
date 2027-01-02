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


class EstTokensValidationTests(unittest.TestCase):
    """est_tokens must be a non-negative integer; bool is not an integer here."""

    def assert_est_tokens_failure(self, overrides):
        failures = run(overrides)["failures"]
        self.assertTrue([f for f in failures if f.startswith("p1") and "est_tokens" in f], failures)

    def test_negative_est_tokens_is_rejected(self):
        self.assert_est_tokens_failure({"p1": reply(hit("alpha", tokens=-1))})

    def test_negative_est_tokens_cannot_cancel_the_budget(self):
        failures = run({"p1": reply(hit("alpha", tokens=12001), hit("gamma", tokens=-26000))})["failures"]
        self.assertTrue([f for f in failures if "est_tokens" in f], failures)
        self.assertTrue([f for f in failures if "budget" in f], failures)

    def test_zero_est_tokens_is_valid(self):
        self.assertEqual(run({"p1": reply(hit("alpha", tokens=0))})["failures"], [])

    def test_missing_est_tokens_is_rejected(self):
        self.assert_est_tokens_failure({"p1": reply({"id": "alpha", "load_mode": "load"})})

    def test_missing_est_tokens_on_delegate_is_rejected(self):
        self.assert_est_tokens_failure({"p1": reply({"id": "alpha", "load_mode": "delegate"})})

    def test_string_est_tokens_is_rejected(self):
        self.assert_est_tokens_failure({"p1": reply(hit("alpha", tokens="1000"))})

    def test_float_est_tokens_is_rejected(self):
        self.assert_est_tokens_failure({"p1": reply(hit("alpha", tokens=1000.0))})

    def test_nan_est_tokens_is_rejected(self):
        self.assert_est_tokens_failure({"p1": reply(hit("alpha", tokens=float("nan")))})

    def test_null_est_tokens_is_rejected(self):
        self.assert_est_tokens_failure({"p1": reply(hit("alpha", tokens=None))})

    def test_bool_est_tokens_is_rejected(self):
        for value in (True, False):
            with self.subTest(value=value):
                self.assert_est_tokens_failure({"p1": reply(hit("alpha", tokens=value))})

    def test_invalid_est_tokens_never_crash_the_budget_sum(self):
        for value in ("abc", None, 1000.0, float("nan")):
            with self.subTest(value=value):
                report = run({"p1": reply(hit("alpha", tokens=12001), hit("gamma", tokens=value))})
                self.assertTrue([f for f in report["failures"] if "est_tokens" in f], report["failures"])
                self.assertTrue([f for f in report["failures"] if "budget" in f], report["failures"])


class MalformedReplyTests(unittest.TestCase):
    """A malformed reply is a per-case failure, never a traceback."""

    def assert_case_failure(self, overrides, word, cid="p1"):
        failures = run(overrides)["failures"]
        self.assertTrue([f for f in failures if f.startswith(cid) and word in f], failures)

    def test_reply_not_an_object(self):
        for value in ([hit("alpha")], "nope", None, 42):
            with self.subTest(value=value):
                self.assert_case_failure({"p1": value}, "reply")

    def test_results_missing(self):
        self.assert_case_failure({"p1": {"no_match": True}}, "results")

    def test_results_not_a_list(self):
        for value in ({"id": "alpha"}, None, "alpha", 42):
            with self.subTest(value=value):
                self.assert_case_failure({"p1": {"results": value, "no_match": False}}, "results")

    def test_result_not_an_object(self):
        for value in ("alpha", 42, ["alpha"], None):
            with self.subTest(value=value):
                self.assert_case_failure({"p1": reply(value)}, "result")

    def test_result_missing_id(self):
        self.assert_case_failure({"p1": reply({"load_mode": "load", "est_tokens": 100})}, "id")

    def test_result_non_string_id(self):
        for value in (123, None, True, ["alpha"]):
            with self.subTest(value=value):
                self.assert_case_failure(
                    {"p1": reply({"id": value, "load_mode": "load", "est_tokens": 100})}, "id")

    def test_duplicate_result_id(self):
        self.assert_case_failure({"p1": reply(hit("alpha"), hit("alpha"))}, "duplicate")

    def test_malformed_reply_does_not_stop_the_other_cases(self):
        report = run({"p1": None})
        self.assertEqual(report["cases"], 3)
        self.assertTrue([f for f in report["failures"] if f.startswith("p1")], report["failures"])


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

    def hit(self, skill, tokens=1000):
        mode = "ask-owner" if skill in self.ask_owner else "load"
        return {"id": skill, "load_mode": mode, "est_tokens": tokens}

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

    def negative_tokens(self):
        """P2 reproduction: expected skills at 13000 tokens each (ask-owner
        kept for owner-gated skills) plus one 'load' result for detool at
        -26000. On the unfixed harness this scores recall 1.0, precision
        about 0.5, no_match 1.0 and no failures: the negative est_tokens
        cancels the 12000-token budget."""
        def recommend(case):
            if not case["expected"]:
                return {"results": [], "no_match": True}
            results = [self.hit(skill, 13000) for skill in case["expected"]]
            results.append({"id": "detool", "load_mode": "load", "est_tokens": -26000})
            return {"results": results, "no_match": False}

        return recommend

    def duplicate_padding(self):
        """Expected skills plus a duplicate of the first, topped up with safe
        fillers. Duplicates double-count in matched, inflating pooled
        precision across the floor (0.51 here vs 0.26 without the duplicate;
        distinct results would score 0.35)."""
        registry = sie.registry_ids(ROOT)
        never = set(self.doc["policy"]["never_recommend"])

        def recommend(case):
            if not case["expected"]:
                return {"results": [], "no_match": True}
            wanted = set(case["expected"]) | set(case.get("acceptable", []))
            banned = wanted | set(case.get("forbidden", [])) | never | self.ask_owner
            pool = sorted(registry - banned)
            results = [self.hit(skill) for skill in case["expected"]]
            if len(results) < sie.MAX_RESULTS:
                results.append(self.hit(case["expected"][0]))
            for skill in pool:
                if len(results) >= sie.MAX_RESULTS:
                    break
                results.append(self.hit(skill))
            return {"results": results, "no_match": False}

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

    def test_negative_est_tokens_cannot_cancel_the_budget_on_committed_cases(self):
        report = sie.score(self.doc, self.negative_tokens(), split="heldout")
        self.assertTrue([f for f in report["failures"] if "est_tokens" in f], report["failures"])

    def test_duplicate_ids_inflate_precision_and_are_rejected(self):
        report = sie.score(self.doc, self.duplicate_padding(), split="heldout")
        self.assertGreaterEqual(report["precision"], sie.MIN_PRECISION)
        self.assertTrue([f for f in report["failures"] if "duplicate" in f], report["failures"])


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
