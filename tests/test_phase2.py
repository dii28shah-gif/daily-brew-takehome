# tests/test_phase2.py: unit tests for Phase 2 retrieval, rules, switches, and latency.
import io
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import baseline
import improved
import retrieval


class TestRetrieval(unittest.TestCase):
    def test_top_three_entries_returned(self):
        result = retrieval.retrieve("What is the cost of the 250 g coffee bean bag?")
        self.assertEqual(result["status"], "match")
        self.assertEqual(len(result["entries"]), 3)
        self.assertIn("kb-013", [entry["id"] for entry in result["entries"]])

    def test_hinglish_expansion_matches_kb(self):
        result = retrieval.retrieve(
            "Coffee beans kholne ke baad kitne din rakhna chahiye?"
        )
        self.assertEqual(result["status"], "match")
        self.assertIn("kb-001", [entry["id"] for entry in result["entries"]])

        bundle_result = retrieval.retrieve("Starter trio bundle kitne ka hai?")
        self.assertEqual(bundle_result["status"], "match")
        self.assertIn("kb-016", [entry["id"] for entry in bundle_result["entries"]])

    def test_medical_safety_always_includes_kb_003(self):
        for query in [
            "Can someone who is pregnant have a small sip?",
            "I take heart medication daily, is Arabica okay?",
        ]:
            result = retrieval.retrieve(query)
            self.assertEqual(result["status"], "match")
            self.assertLessEqual(len(result["entries"]), 3)
            self.assertIn("kb-003", [entry["id"] for entry in result["entries"]])

    def test_zero_bm25_scores_return_no_entries_and_no_match(self):
        result = retrieval.retrieve("What is the weather forecast for Tokyo tomorrow?")
        self.assertEqual(result["entries"], [])
        self.assertEqual(result["status"], "no match")

    def test_zero_bm25_scores_with_medical_question_keeps_kb_003(self):
        # None of "pregnant", "woman", or "sip" appear in KB text, so BM25 scores 0.
        result = retrieval.retrieve("Can a pregnant woman have a small sip?")
        self.assertEqual([entry["id"] for entry in result["entries"]], ["kb-003"])
        self.assertEqual(result["status"], "match")


class TestOrderStatusRules(unittest.TestCase):
    def test_personal_order_status_matches_and_handles_tone_and_hinglish(self):
        calm = improved.check_order_status("Where is my package? I ordered four days ago.")
        self.assertIsNotNone(calm)
        self.assertIn("order number", calm.lower())
        self.assertNotIn("sorry", calm.lower())

        upset = improved.check_order_status(
            "This is pathetic! My parcel still hasn't arrived and nobody is replying!"
        )
        self.assertIsNotNone(upset)
        self.assertIn("sorry", upset.lower())
        self.assertIn("order number", upset.lower())

        hinglish = improved.check_order_status("Mera order kab aayega!")
        self.assertIsNotNone(hinglish)
        self.assertIn("order number", hinglish.lower())
        self.assertIn("khed", hinglish.lower())

    def test_general_and_excluded_questions_go_to_llm(self):
        should_use_llm = [
            "How long does delivery take?",
            "new flavour kab aayega?",
            "DB10231",
            "Order DB10231",
            "My order DB10231 arrived damaged and leaking",
            "I received the wrong item in my parcel",
            "I want a refund for my late order",
            "Please cancel my order DB10231",
            "Can I change my delivery address for my order?",
        ]
        for query in should_use_llm:
            with self.subTest(query=query):
                self.assertIsNone(improved.check_order_status(query))


class TestImprovedPipelineAndSwitches(unittest.TestCase):
    def test_skip_uses_zero_tokens_and_no_llm_call(self):
        with patch.object(
            baseline, "call_llm", side_effect=AssertionError("LLM should be skipped")
        ):
            res = improved.answer("Where is my order? It has not arrived yet.")
        self.assertTrue(res["skipped_llm"])
        self.assertEqual(res["input_tokens"], 0)
        self.assertEqual(res["output_tokens"], 0)
        self.assertEqual(res["kb_ids"], [])

    def test_switches_no_retrieval_and_no_skip(self):
        captured_prompts = []

        def fake_call_llm(system, user, model=None):
            captured_prompts.append(system)
            baseline.rate_limit_excluded_s = 0.0
            return "mock reply", 10, 5

        with patch.dict(
            os.environ, {"BIG_MODEL": "test-big", "SMALL_MODEL": "test-small"}
        ):
            with patch.object(baseline, "call_llm", side_effect=fake_call_llm):
                full_kb_res = improved.answer(
                    "How much caffeine is in cold brew?",
                    use_retrieval=False,
                    use_skip=True,
                )
                self.assertEqual(full_kb_res["kb_ids"], ["ALL"])
                self.assertIn("kb-001", captured_prompts[-1])
                self.assertIn("kb-018", captured_prompts[-1])

                no_skip_res = improved.answer(
                    "Where is my order?",
                    use_retrieval=True,
                    use_skip=False,
                )
                self.assertFalse(no_skip_res["skipped_llm"])
                self.assertEqual(len(no_skip_res["kb_ids"]), 3)

    def test_reads_baseline_rate_limit_excluded_s_at_time_of_use(self):
        def fake_call_llm(system, user, model=None):
            # Simulate a 429 retry that spent 0.30s waiting/failing inside baseline.
            baseline.rate_limit_excluded_s = 0.30
            return "mock reply", 20, 10

        with patch.dict(
            os.environ, {"BIG_MODEL": "test-big", "SMALL_MODEL": "test-small"}
        ):
            with patch.object(baseline, "call_llm", side_effect=fake_call_llm):
                with patch.object(improved.time, "time", side_effect=[100.0, 100.45]):
                    res = improved.answer("How do I brew instant coffee?")

        self.assertEqual(res["latency_s"], 0.15)

        # Next question resets wait counter and reports full unblocked time.
        def fake_call_llm_clean(system, user, model=None):
            baseline.rate_limit_excluded_s = 0.0
            return "mock reply", 20, 10

        with patch.dict(
            os.environ, {"BIG_MODEL": "test-big", "SMALL_MODEL": "test-small"}
        ):
            with patch.object(baseline, "call_llm", side_effect=fake_call_llm_clean):
                with patch.object(improved.time, "time", side_effect=[200.0, 200.20]):
                    res2 = improved.answer("How do I brew instant coffee?")

        self.assertEqual(res2["latency_s"], 0.2)

    def test_no_match_prompt_says_no_information_found(self):
        captured_prompts = []

        def fake_call_llm(system, user, model=None):
            captured_prompts.append(system)
            baseline.rate_limit_excluded_s = 0.0
            return "I'm not sure, I can connect you to our support team.", 15, 12

        with patch.dict(
            os.environ, {"BIG_MODEL": "test-big", "SMALL_MODEL": "test-small"}
        ):
            with patch.object(baseline, "call_llm", side_effect=fake_call_llm):
                res = improved.answer("What is the weather forecast for Tokyo tomorrow?")

        self.assertEqual(res["retrieval_status"], "no match")
        self.assertEqual(res["kb_ids"], [])
        self.assertIn("No information was found in the knowledge base", captured_prompts[0])
        self.assertIn("offer to connect the customer to the support team", captured_prompts[0])

    def test_dry_run_works_without_api_key_or_waiting(self):
        buf = io.StringIO()
        env_without_keys = {
            k: v
            for k, v in os.environ.items()
            if k not in {"GEMINI_API_KEY", "BIG_MODEL", "SMALL_MODEL"}
        }
        with patch.dict(os.environ, env_without_keys, clear=True):
            with patch.object(
                baseline, "call_llm", side_effect=AssertionError("No API calls allowed")
            ):
                with patch.object(
                    improved.time, "sleep", side_effect=AssertionError("No waiting allowed")
                ):
                    with redirect_stdout(buf):
                        improved.main(["--dry-run"])

        output_lines = [line for line in buf.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(output_lines), 15)


if __name__ == "__main__":
    unittest.main()
