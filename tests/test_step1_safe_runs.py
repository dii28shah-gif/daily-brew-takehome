# tests/test_step1_safe_runs.py: tests for daily-quota 429 stop, incremental save, and resume.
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


def copy_kb_and_questions(tmpdir: str, questions: list[str]) -> None:
    """Create a temporary workspace with kb/ and custom eval/questions.txt."""
    os.makedirs(os.path.join(tmpdir, "eval"))
    with open(os.path.join(tmpdir, "eval", "questions.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(questions) + "\n")

    kb_dst = os.path.join(tmpdir, "kb")
    os.makedirs(kb_dst)
    for name in os.listdir("kb"):
        with open(os.path.join("kb", name), encoding="utf-8") as src:
            with open(os.path.join(kb_dst, name), "w", encoding="utf-8") as dst:
                dst.write(src.read())


class TestDailyQuotaDetection(unittest.TestCase):
    def test_daily_quota_429_stops_immediately_without_sleeping(self):
        daily_429 = errors.APIError(
            429,
            {
                "error": {
                    "message": "Quota exceeded for metric: GenerateRequestsPerDay",
                    "status": "RESOURCE_EXHAUSTED",
                }
            },
        )
        fake_client = MagicMock()
        fake_client.models.generate_content.side_effect = daily_429

        with patch.dict(
            os.environ, {"GEMINI_API_KEY": "fake-key", "BIG_MODEL": "big-test"}
        ):
            with patch.object(baseline.genai, "Client", return_value=fake_client):
                with patch.object(baseline.time, "sleep") as mock_sleep:
                    with self.assertRaises(baseline.DailyQuotaError):
                        baseline.call_llm("sys", "user")

        mock_sleep.assert_not_called()
        self.assertEqual(fake_client.models.generate_content.call_count, 1)

    def test_per_minute_429_still_retries(self):
        rpm_429 = errors.APIError(
            429,
            {
                "error": {
                    "message": "Rate limit exceeded per minute",
                    "status": "RESOURCE_EXHAUSTED",
                }
            },
        )
        ok_resp = SimpleNamespace(
            text="ok",
            usage_metadata=SimpleNamespace(
                prompt_token_count=5,
                candidates_token_count=3,
                thoughts_token_count=0,
            ),
        )
        fake_client = MagicMock()
        fake_client.models.generate_content.side_effect = [rpm_429, ok_resp]

        with patch.dict(
            os.environ, {"GEMINI_API_KEY": "fake-key", "BIG_MODEL": "big-test"}
        ):
            with patch.object(baseline.genai, "Client", return_value=fake_client):
                with patch.object(baseline.time, "sleep") as mock_sleep:
                    text, _, _ = baseline.call_llm("sys", "user")

        self.assertEqual(text, "ok")
        mock_sleep.assert_called_once_with(baseline.RETRY_DELAY_S)


class TestIncrementalSaveAndSafeResume(unittest.TestCase):
    def test_saves_after_each_question_and_stops_on_daily_quota(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            copy_kb_and_questions(
                tmpdir,
                [
                    "Do you sell decaf coffee?",
                    "How do I make instant coffee?",
                ],
            )
            old_cwd = os.getcwd()
            try:
                os.chdir(tmpdir)
                calls = []

                def fake_call_llm(system, user, model=None):
                    calls.append(user)
                    if len(calls) == 2:
                        raise baseline.DailyQuotaError("Daily quota reached")
                    baseline.rate_limit_excluded_s = 0.0
                    return "No decaf.", 15, 5

                with patch.dict(
                    os.environ, {"BIG_MODEL": "big-test", "SMALL_MODEL": "small-test"}
                ):
                    with patch.object(baseline, "call_llm", side_effect=fake_call_llm):
                        with patch.object(improved.time, "sleep"):
                            with redirect_stdout(io.StringIO()):
                                with self.assertRaises(SystemExit) as ctx:
                                    improved.main([])
                self.assertEqual(ctx.exception.code, 1)

                with open("results_improved.json", encoding="utf-8") as f:
                    saved = json.load(f)
                self.assertEqual(len(saved), 1)
                self.assertEqual(saved[0]["question"], "Do you sell decaf coffee?")
            finally:
                os.chdir(old_cwd)

    def test_resume_matches_all_conditions_and_fresh_reruns(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            copy_kb_and_questions(
                tmpdir,
                [
                    "Do you sell decaf coffee?",
                    "How do I make instant coffee?",
                ],
            )
            old_cwd = os.getcwd()
            try:
                os.chdir(tmpdir)

                # Initial run: save Q1 only (Q2 hits daily quota).
                calls_run1 = []

                def run1_llm(system, user, model=None):
                    calls_run1.append(user)
                    if len(calls_run1) == 2:
                        raise baseline.DailyQuotaError("Daily quota reached")
                    baseline.rate_limit_excluded_s = 0.0
                    return "No decaf.", 15, 5

                with patch.dict(
                    os.environ, {"BIG_MODEL": "big-test", "SMALL_MODEL": "small-test"}
                ):
                    with patch.object(baseline, "call_llm", side_effect=run1_llm):
                        with patch.object(improved.time, "sleep"):
                            with redirect_stdout(io.StringIO()):
                                with self.assertRaises(SystemExit):
                                    improved.main([])

                # Resume run: Q1 must be reused (no API call, no sleep), Q2 runs live.
                calls_run2 = []

                def run2_llm(system, user, model=None):
                    calls_run2.append(user)
                    baseline.rate_limit_excluded_s = 0.0
                    return "Stir 1 tsp in 180 ml water.", 18, 8

                with patch.dict(
                    os.environ, {"BIG_MODEL": "big-test", "SMALL_MODEL": "small-test"}
                ):
                    with patch.object(baseline, "call_llm", side_effect=run2_llm):
                        with patch.object(improved.time, "sleep") as mock_sleep:
                            with redirect_stdout(io.StringIO()):
                                improved.main([])
                            # Only Q2 ran live and Q2 is the last question -> 0 sleeps!
                            mock_sleep.assert_not_called()

                self.assertEqual(calls_run2, ["How do I make instant coffee?"])

                # Switch mismatch (--no-cache) must NOT reuse cached-switch entries.
                calls_switch = []

                def switch_llm(system, user, model=None):
                    calls_switch.append(user)
                    baseline.rate_limit_excluded_s = 0.0
                    return "fresh", 10, 4

                with patch.dict(
                    os.environ, {"BIG_MODEL": "big-test", "SMALL_MODEL": "small-test"}
                ):
                    with patch.object(baseline, "call_llm", side_effect=switch_llm):
                        with patch.object(improved.time, "sleep"):
                            with redirect_stdout(io.StringIO()):
                                improved.main(["--no-cache"])
                self.assertEqual(len(calls_switch), 2)

                # Model mismatch must NOT reuse entries.
                calls_model = []

                def model_llm(system, user, model=None):
                    calls_model.append(user)
                    baseline.rate_limit_excluded_s = 0.0
                    return "new model", 10, 4

                with patch.dict(
                    os.environ, {"BIG_MODEL": "big-test", "SMALL_MODEL": "small-v2"}
                ):
                    with patch.object(baseline, "call_llm", side_effect=model_llm):
                        with patch.object(improved.time, "sleep"):
                            with redirect_stdout(io.StringIO()):
                                improved.main(["--no-cache"])
                self.assertEqual(len(calls_model), 2)

                # Prompt hash mismatch (KB file edited) must NOT reuse entries.
                with open("kb/kb-010.txt", "a", encoding="utf-8") as f:
                    f.write("\nUpdated note.")
                calls_prompt = []

                def prompt_llm(system, user, model=None):
                    calls_prompt.append(user)
                    baseline.rate_limit_excluded_s = 0.0
                    return "updated kb", 10, 4

                with patch.dict(
                    os.environ, {"BIG_MODEL": "big-test", "SMALL_MODEL": "small-v2"}
                ):
                    with patch.object(baseline, "call_llm", side_effect=prompt_llm):
                        with patch.object(improved.time, "sleep"):
                            with redirect_stdout(io.StringIO()):
                                improved.main(["--no-cache"])
                self.assertEqual(calls_prompt, ["Do you sell decaf coffee?"])

                # Country mismatch must NOT reuse entries.
                with open("results_improved.json", encoding="utf-8") as f:
                    saved_items = json.load(f)
                self.assertFalse(
                    improved.matches_saved_entry(
                        saved_items[0],
                        saved_items[0]["question"],
                        saved_items[0]["model"],
                        saved_items[0]["prompt_hash"],
                        saved_items[0]["switches"],
                        "ae",
                    )
                )

                # --fresh must ignore matching saved entries and re-run all questions.
                calls_fresh = []

                def fresh_llm(system, user, model=None):
                    calls_fresh.append(user)
                    baseline.rate_limit_excluded_s = 0.0
                    return "fresh run", 10, 4

                with patch.dict(
                    os.environ, {"BIG_MODEL": "big-test", "SMALL_MODEL": "small-v2"}
                ):
                    with patch.object(baseline, "call_llm", side_effect=fresh_llm):
                        with patch.object(improved.time, "sleep"):
                            with redirect_stdout(io.StringIO()):
                                improved.main(["--no-cache", "--fresh"])
                self.assertEqual(len(calls_fresh), 2)
            finally:
                os.chdir(old_cwd)

    def test_persistent_503_skips_question_continues_and_prints_done_count(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            copy_kb_and_questions(
                tmpdir,
                [
                    "Do you sell decaf coffee?",
                    "Is it safe during pregnancy?",
                    "How do I make cold brew?",
                ],
            )
            old_cwd = os.getcwd()
            try:
                os.chdir(tmpdir)
                err_503 = errors.APIError(
                    503, {"error": {"message": "Overloaded", "status": "UNAVAILABLE"}}
                )

                def fake_call_llm(system, user, model=None):
                    if "pregnancy" in user:
                        raise err_503
                    baseline.rate_limit_excluded_s = 0.0
                    return f"Reply for: {user}", 10, 5

                buf = io.StringIO()
                with patch.dict(
                    os.environ, {"BIG_MODEL": "big-test", "SMALL_MODEL": "small-test"}
                ):
                    with patch.object(baseline, "call_llm", side_effect=fake_call_llm):
                        with patch.object(improved.time, "sleep"):
                            with redirect_stdout(buf):
                                improved.main([])

                out = buf.getvalue()
                self.assertIn("2 of 3 done", out)
                self.assertIn("Skipped due to persistent 503:", out)
                self.assertIn("Is it safe during pregnancy?", out)

                with open("results_improved.json", encoding="utf-8") as f:
                    saved = json.load(f)
                self.assertEqual(
                    [r["question"] for r in saved],
                    ["Do you sell decaf coffee?", "How do I make cold brew?"],
                )
            finally:
                os.chdir(old_cwd)


if __name__ == "__main__":
    unittest.main()
