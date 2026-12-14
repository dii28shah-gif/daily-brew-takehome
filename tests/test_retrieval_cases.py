# tests/test_retrieval_cases.py: verify retrieval quality across 25 diverse cases.
import json
import unittest

import retrieval


class TestRetrievalCases(unittest.TestCase):
    def test_how_do_i_make_cold_brew_returns_kb_002_first(self):
        res = retrieval.retrieve("How do I make cold brew?", top_k=3)
        ids = [entry["id"] for entry in res["entries"]]
        self.assertEqual(ids[0], "kb-002")

    def test_all_25_retrieval_cases_include_expected_id_in_top_3(self):
        with open("tests/retrieval_cases.json", encoding="utf-8") as f:
            cases = json.load(f)
        self.assertEqual(len(cases), 25)
        for case in cases:
            with self.subTest(question=case["question"]):
                res = retrieval.retrieve(case["question"], top_k=3)
                ids = [entry["id"] for entry in res["entries"]]
                self.assertIn(case["expected_id"], ids)

    def test_last_year_does_not_trigger_fresh_synonym(self):
        res = retrieval.retrieve("Who won the IPL final last year?", top_k=3)
        self.assertEqual(res["entries"], [])
        self.assertEqual(res["status"], "no match")


if __name__ == "__main__":
    unittest.main()
