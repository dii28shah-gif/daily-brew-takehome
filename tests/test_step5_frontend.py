# tests/test_step5_frontend.py: tests for FastAPI app.py and static frontend rules.
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from google.genai import errors

import app as web_app
import baseline
import report


class TestFrontendAndApi(unittest.TestCase):
    def setUp(self):
        web_app.LIVE_CACHES.clear()
        self.client = TestClient(web_app.app)

    def test_index_static_security_and_localhost_binding(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("Ask live", res.text)

        with open("static/app.js", encoding="utf-8") as f:
            js_code = f.read()
        self.assertNotIn("innerHTML", js_code)
        self.assertIn("textContent", js_code)
        self.assertIn('dir = "rtl"', js_code)

        with open("static/style.css", encoding="utf-8") as f:
            css_code = f.read()
        self.assertIn("@media (max-width: 720px)", css_code)

        with open("app.py", encoding="utf-8") as f:
            app_code = f.read()
        self.assertIn('host="127.0.0.1"', app_code)
        self.assertNotIn("0.0.0.0", app_code)

    def test_get_results_makes_zero_api_calls_and_shows_full_kb_and_pending(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "super-secret-do-not-leak"}):
            with patch.object(
                baseline, "call_llm", side_effect=AssertionError("No API call allowed")
            ):
                res = self.client.get("/api/results")

        self.assertEqual(res.status_code, 200)
        self.assertNotIn("super-secret-do-not-leak", res.text)
        data = res.json()
        self.assertEqual(len(data["items"]), 15)

        first = data["items"][0]
        self.assertEqual(first["baseline"]["kb_ids"], "full KB")
        self.assertEqual(first["baseline"]["model"], "gemini-3.8-flash")
        self.assertIn("none", first["baseline"]["route_reason"])
        if not os.path.exists(report.IMPROVED_RESULTS_PATH):
            self.assertEqual(first["improved"]["answer"], "pending")
            self.assertEqual(first["improved"]["cost_inr"], "pending")

    def test_ask_live_uses_report_cost_and_never_writes_eval_files(self):
        imp_exists_before = os.path.exists(report.IMPROVED_RESULTS_PATH)
        with open(report.BASELINE_RESULTS_PATH, encoding="utf-8") as f:
            base_before = f.read()
        with open(report.SCORES_PATH, encoding="utf-8-sig") as f:
            scores_before = f.read()

        def fake_call_llm(system, user, model=None):
            baseline.rate_limit_excluded_s = 0.0
            return "No decaf coffee.", 100, 20

        with patch.dict(
            os.environ,
            {
                "GEMINI_API_KEY": "super-secret-do-not-leak",
                "BIG_MODEL": "gemini-3.8-flash",
                "SMALL_MODEL": "gemini-3.1-flash-lite",
            },
        ):
            with patch.object(baseline, "call_llm", side_effect=fake_call_llm):
                res = self.client.post(
                    "/api/ask",
                    json={"question": "Do you sell decaf coffee?", "country": "in"},
                )

        self.assertEqual(res.status_code, 200)
        self.assertNotIn("super-secret-do-not-leak", res.text)
        receipt = res.json()["receipt"]
        self.assertEqual(receipt["model"], "gemini-3.1-flash-lite")

        cfg = report.load_prices()
        expected_cost = round(
            report.calculate_entry_cost_inr(
                {
                    "model": "gemini-3.1-flash-lite",
                    "input_tokens": 100,
                    "output_tokens": 20,
                    "skipped_llm": False,
                    "cache_hit": False,
                },
                cfg,
            ),
            4,
        )
        self.assertEqual(receipt["cost_inr"], expected_cost)

        # Files must remain completely untouched.
        self.assertEqual(os.path.exists(report.IMPROVED_RESULTS_PATH), imp_exists_before)
        with open(report.BASELINE_RESULTS_PATH, encoding="utf-8") as f:
            self.assertEqual(f.read(), base_before)
        with open(report.SCORES_PATH, encoding="utf-8-sig") as f:
            self.assertEqual(f.read(), scores_before)

    def test_ask_live_handles_quota_busy_and_dubai_arabic(self):
        with patch.dict(
            os.environ,
            {
                "GEMINI_API_KEY": "super-secret-do-not-leak",
                "BIG_MODEL": "gemini-3.8-flash",
                "SMALL_MODEL": "gemini-3.1-flash-lite",
            },
        ):
            with patch.object(
                baseline,
                "call_llm",
                side_effect=baseline.DailyQuotaError("Daily quota reached"),
            ):
                r_quota = self.client.post(
                    "/api/ask", json={"question": "Do you sell decaf coffee?"}
                )
            self.assertEqual(r_quota.status_code, 429)
            self.assertIn("Daily Gemini API quota", r_quota.json()["detail"])
            self.assertNotIn("super-secret-do-not-leak", r_quota.text)

            err_503 = errors.APIError(
                503, {"error": {"message": "Unavailable", "status": "UNAVAILABLE"}}
            )
            with patch.object(baseline, "call_llm", side_effect=err_503):
                r_busy = self.client.post(
                    "/api/ask", json={"question": "Do you sell decaf coffee?"}
                )
            self.assertEqual(r_busy.status_code, 503)
            self.assertIn("temporarily busy", r_busy.json()["detail"])

            with patch.object(
                baseline,
                "call_llm",
                return_value=("يرجى استشارة طبيبك.", 40, 15),
            ):
                r_ae = self.client.post(
                    "/api/ask",
                    json={"question": "هل القهوة الباردة آمنة للحامل؟", "country": "ae"},
                )
            self.assertEqual(r_ae.status_code, 200)
            self.assertEqual(r_ae.json()["receipt"]["model"], "gemini-3.8-flash")
            self.assertIn("kb-ae-003", r_ae.json()["receipt"]["kb_ids"])

            r_empty = self.client.post("/api/ask", json={"question": "   "})
            self.assertEqual(r_empty.status_code, 400)


if __name__ == "__main__":
    unittest.main()
