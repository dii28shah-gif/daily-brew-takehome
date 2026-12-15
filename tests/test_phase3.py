# tests/test_phase3.py: unit tests for Phase 3 routing, caching, and 503 retries.
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from google.genai import errors

import baseline
import improved
import retrieval


def make_fake_response(text="ok", tok_in=12, tok_out=8, thoughts=2):
    """Build a minimal fake Gemini response matching usage_metadata fields."""
    usage = SimpleNamespace(
        prompt_token_count=tok_in,
        candidates_token_count=tok_out,
        thoughts_token_count=thoughts,
    )
    return SimpleNamespace(text=text, usage_metadata=usage)


class TestCallLlmOptionalModelAnd503Retry(unittest.TestCase):
    def test_call_llm_defaults_to_big_model_and_accepts_override(self):
        fake_client = MagicMock()
        fake_client.models.generate_content.return_value = make_fake_response("hi")

        with patch.dict(
            os.environ,
            {
                "GEMINI_API_KEY": "fake-key",
                "BIG_MODEL": "big-test",
                "SMALL_MODEL": "small-test",
            },
        ):
            with patch.object(baseline.genai, "Client", return_value=fake_client):
                text1, tok_in1, tok_out1 = baseline.call_llm("sys", "user")
                text2, tok_in2, tok_out2 = baseline.call_llm(
                    "sys", "user", model="small-test"
                )

        self.assertEqual((text1, tok_in1, tok_out1), ("hi", 12, 10))
        self.assertEqual((text2, tok_in2, tok_out2), ("hi", 12, 10))
        calls = fake_client.models.generate_content.call_args_list
        self.assertEqual(calls[0].kwargs["model"], "big-test")
        self.assertEqual(calls[1].kwargs["model"], "small-test")

    def test_call_llm_retries_on_503_and_excludes_wait(self):
        err_503 = errors.APIError(
            503, {"error": {"message": "Service unavailable", "status": "UNAVAILABLE"}}
        )
        fake_client = MagicMock()
        fake_client.models.generate_content.side_effect = [
            err_503,
            make_fake_response("recovered"),
        ]

        with patch.dict(
            os.environ, {"GEMINI_API_KEY": "fake-key", "BIG_MODEL": "big-test"}
        ):
            with patch.object(baseline.genai, "Client", return_value=fake_client):
                with patch.object(baseline.time, "sleep") as mock_sleep:
                    with patch.object(
                        baseline.time, "time", side_effect=[10.0, 15.25, 15.30]
                    ):
                        text, _, _ = baseline.call_llm("sys", "user")

        self.assertEqual(text, "recovered")
        mock_sleep.assert_called_once_with(10.0)
        self.assertAlmostEqual(baseline.rate_limit_excluded_s, 5.25, places=2)

    def test_call_llm_raises_after_max_503_retries_and_does_not_retry_400(self):
        err_503 = errors.APIError(
            503, {"error": {"message": "Unavailable", "status": "UNAVAILABLE"}}
        )
        err_400 = errors.APIError(
            400, {"error": {"message": "Bad request", "status": "INVALID_ARGUMENT"}}
        )
        fake_client = MagicMock()
        fake_client.models.generate_content.side_effect = [err_503] * 7

        with patch.dict(
            os.environ, {"GEMINI_API_KEY": "fake-key", "BIG_MODEL": "big-test"}
        ):
            with patch.object(baseline.genai, "Client", return_value=fake_client):
                with patch.object(baseline.time, "sleep") as mock_sleep:
                    with self.assertRaises(errors.APIError):
                        baseline.call_llm("sys", "user")
                    self.assertEqual(
                        [c.args[0] for c in mock_sleep.call_args_list],
                        [10.0, 20.0, 40.0, 60.0, 60.0, 60.0],
                    )

            fake_client.models.generate_content.reset_mock()
            fake_client.models.generate_content.side_effect = err_400
            with patch.object(baseline.genai, "Client", return_value=fake_client):
                with patch.object(baseline.time, "sleep") as mock_sleep:
                    with self.assertRaises(errors.APIError):
                        baseline.call_llm("sys", "user")
                    mock_sleep.assert_not_called()


class TestRoutingRules(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(
            os.environ, {"BIG_MODEL": "big-test", "SMALL_MODEL": "small-test"}
        )
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_simple_single_topic_routes_to_small_model(self):
        kb_ids, _, status, top_score = improved.select_kb(
            "How do I make instant coffee?"
        )
        model, reason = improved.choose_model(
            "How do I make instant coffee?", status, top_score
        )
        self.assertEqual(model, "small-test")
        self.assertEqual(reason, "simple single-topic")
        self.assertIn("kb-006", kb_ids)

    def test_medical_routes_to_big_only_when_needs_medical_safety_is_true(self):
        # kb-003 says "Daily Brew products are food, not medicine", so "food" matches kb-003
        # even though this is not a medical question.
        q_food = "Are Daily Brew products food?"
        self.assertFalse(retrieval.needs_medical_safety(q_food))
        kb_ids, _, status, top_score = improved.select_kb(q_food)
        self.assertIn("kb-003", kb_ids)
        model, reason = improved.choose_model(q_food, status, top_score)
        self.assertEqual(model, "small-test")
        self.assertEqual(reason, "simple single-topic")

        q_med = "Is it safe to drink cold brew during pregnancy?"
        self.assertTrue(retrieval.needs_medical_safety(q_med))
        model_med, reason_med = improved.choose_model(q_med, "match", 5.0)
        self.assertEqual(model_med, "big-test")
        self.assertEqual(reason_med, "medical safety")

    def test_complaints_multipart_weak_match_no_match_and_no_routing(self):
        m_comp, r_comp = improved.choose_model(
            "My cold brew bottle arrived damaged.", "match", 6.0
        )
        self.assertEqual((m_comp, r_comp), ("big-test", "complaint"))

        m_multi, r_multi = improved.choose_model(
            "What is the price of coffee beans and do you offer free shipping?",
            "match",
            5.0,
        )
        self.assertEqual((m_multi, r_multi), ("big-test", "multi-part question"))

        m_nomatch, r_nomatch = improved.choose_model(
            "What is the weather forecast for Tokyo tomorrow?", "no match", 0.0
        )
        self.assertEqual((m_nomatch, r_nomatch), ("small-test", "no match (fallback to support)"))

        m_weak, r_weak = improved.choose_model("coffee", "match", 1.2)
        self.assertEqual(m_weak, "big-test")
        self.assertIn("weak retrieval match", r_weak)

        m_off, r_off = improved.choose_model(
            "How do I prepare instant coffee?", "match", 5.0, use_routing=False
        )
        self.assertEqual((m_off, r_off), ("big-test", "routing disabled"))


class TestInMemoryCache(unittest.TestCase):
    def test_cache_hit_normalizes_punctuation_spaces_case_and_uses_zero_tokens(self):
        calls = []

        def fake_call_llm(system, user, model=None):
            calls.append((user, model))
            baseline.rate_limit_excluded_s = 0.0
            return "Cold brew has 150 mg caffeine.", 40, 12

        cache = {}
        with patch.dict(
            os.environ, {"BIG_MODEL": "big-test", "SMALL_MODEL": "small-test"}
        ):
            with patch.object(baseline, "call_llm", side_effect=fake_call_llm):
                first = improved.answer(
                    "How much caffeine is in cold brew?", cache=cache
                )
                with patch.object(
                    improved.time, "time", side_effect=[50.0, 50.0012]
                ):
                    second = improved.answer(
                        "  HOW   much caffeine is in cold brew?! ", cache=cache
                    )

        self.assertEqual(len(calls), 1)
        self.assertFalse(first["cache_hit"])
        self.assertTrue(second["cache_hit"])
        self.assertEqual(second["answer"], "Cold brew has 150 mg caffeine.")
        self.assertEqual(second["input_tokens"], 0)
        self.assertEqual(second["output_tokens"], 0)
        self.assertEqual(second["latency_s"], 0.0012)
        self.assertEqual(second["model"], "small-test")
        self.assertEqual(second["route_reason"], "simple single-topic")

    def test_no_cache_switch_and_fresh_run_start_empty(self):
        calls = []

        def fake_call_llm(system, user, model=None):
            calls.append(user)
            baseline.rate_limit_excluded_s = 0.0
            return "answer", 10, 5

        cache = {}
        with patch.dict(
            os.environ, {"BIG_MODEL": "big-test", "SMALL_MODEL": "small-test"}
        ):
            with patch.object(baseline, "call_llm", side_effect=fake_call_llm):
                r1 = improved.answer("Do you sell decaf coffee?", cache=cache)
                r2 = improved.answer(
                    "Do you sell decaf coffee?", use_cache=False, cache=cache
                )
                # Simulate a new run starting with an empty cache.
                r3 = improved.answer("Do you sell decaf coffee?", cache={})

        self.assertEqual(len(calls), 3)
        self.assertFalse(r1["cache_hit"])
        self.assertFalse(r2["cache_hit"])
        self.assertFalse(r3["cache_hit"])

    def test_errors_are_never_cached(self):
        err_500 = errors.APIError(
            500, {"error": {"message": "Server error", "status": "INTERNAL"}}
        )
        cache = {}
        with patch.dict(
            os.environ, {"BIG_MODEL": "big-test", "SMALL_MODEL": "small-test"}
        ):
            with patch.object(baseline, "call_llm", side_effect=err_500):
                with self.assertRaises(errors.APIError):
                    improved.answer("Do you sell decaf coffee?", cache=cache)
            self.assertEqual(cache, {})

            with patch.object(
                baseline,
                "call_llm",
                side_effect=lambda s, u, model=None: ("No decaf.", 10, 4),
            ):
                res = improved.answer("Do you sell decaf coffee?", cache=cache)
        self.assertFalse(res["cache_hit"])
        self.assertEqual(res["answer"], "No decaf.")

    def test_main_skips_pause_on_cache_hit_and_saves_metadata(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            os.makedirs(os.path.join(tmpdir, "eval"))
            with open(os.path.join(tmpdir, "eval", "questions.txt"), "w", encoding="utf-8") as f:
                f.write(
                    "Do you sell decaf coffee?\n"
                    "  DO YOU SELL DECAF COFFEE?! \n"
                    "Where is my order?\n"
                )
            # Symlink or copy kb/ path by using retrieval from original workspace?
            # Even simpler: copy kb/ isn't needed if we keep cwd and patch open?
            # Actually let's copy kb/ into tmpdir so everything runs real end-to-end.
            kb_dst = os.path.join(tmpdir, "kb")
            os.makedirs(kb_dst)
            for name in os.listdir("kb"):
                with open(os.path.join("kb", name), encoding="utf-8") as src:
                    with open(os.path.join(kb_dst, name), "w", encoding="utf-8") as dst:
                        dst.write(src.read())

            old_cwd = os.getcwd()
            try:
                os.chdir(tmpdir)
                with patch.dict(
                    os.environ, {"BIG_MODEL": "big-test", "SMALL_MODEL": "small-test"}
                ):
                    with patch.object(
                        baseline,
                        "call_llm",
                        side_effect=lambda s, u, model=None: ("No decaf.", 20, 6),
                    ):
                        with patch.object(improved.time, "sleep") as mock_sleep:
                            with redirect_stdout(io.StringIO()):
                                improved.main([])

                # Only Q1 (real API call) triggers a pause; Q2 (cache hit) does NOT pause.
                mock_sleep.assert_called_once_with(baseline.QUESTION_PAUSE_S)

                with open("results_improved.json", encoding="utf-8") as f:
                    saved = json.load(f)
                self.assertEqual(len(saved), 3)
                self.assertEqual(saved[0]["model"], "small-test")
                self.assertFalse(saved[0]["cache_hit"])
                self.assertTrue(saved[1]["cache_hit"])
                self.assertEqual(saved[1]["input_tokens"], 0)
                self.assertEqual(saved[2]["model"], "none")
                self.assertTrue(saved[2]["skipped_llm"])
            finally:
                os.chdir(old_cwd)


class TestDryRunPhase3(unittest.TestCase):
    def test_dry_run_shows_model_reason_and_top_score_without_api_key(self):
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
                with redirect_stdout(buf):
                    improved.main(["--dry-run"])

        lines = [line for line in buf.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(lines), 15)
        for line in lines:
            self.assertIn("model=", line)
            self.assertIn("reason=", line)
            self.assertIn("top_score=", line)


if __name__ == "__main__":
    unittest.main()
