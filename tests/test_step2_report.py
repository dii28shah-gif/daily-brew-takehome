# tests/test_step2_report.py: tests for config/prices.json and report.py.
import csv
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import report


class TestPricesConfigAndCost(unittest.TestCase):
    def test_prices_json_values_and_baseline_model(self):
        cfg = report.load_prices("config/prices.json")
        self.assertEqual(cfg["source_date"], "2026-12-13")
        self.assertEqual(cfg["usd_to_inr"], 92.37)
        self.assertEqual(cfg["baseline_model"], "gemini-3.8-flash")
        self.assertEqual(cfg["models"]["gemini-3.8-flash"]["input_usd_per_1m"], 0.75)
        self.assertEqual(cfg["models"]["gemini-3.8-flash"]["output_usd_per_1m"], 3.75)
        self.assertEqual(
            cfg["models"]["gemini-3.1-flash-lite"]["input_usd_per_1m"], 0.25
        )
        self.assertEqual(
            cfg["models"]["gemini-3.1-flash-lite"]["output_usd_per_1m"], 1.5
        )

    def test_per_model_pricing_and_zero_for_skipped_or_cached(self):
        cfg = report.load_prices("config/prices.json")
        small_entry = {
            "question": "q1",
            "model": "gemini-3.1-flash-lite",
            "input_tokens": 1_000_000,
            "output_tokens": 1_000_000,
            "skipped_llm": False,
            "cache_hit": False,
        }
        # ($0.25 + $1.50) * 92.37 = 1.75 * 92.37 = 161.6475
        self.assertAlmostEqual(
            report.calculate_entry_cost_inr(small_entry, cfg), 161.6475, places=4
        )

        # Even if env BIG_MODEL changes, baseline uses prices.json baseline_model.
        with patch.dict(os.environ, {"BIG_MODEL": "some-other-model"}):
            base_entry = {
                "question": "q1",
                "input_tokens": 1_000_000,
                "output_tokens": 1_000_000,
            }
            # ($0.75 + $3.75) * 92.37 = 4.50 * 92.37 = 415.665
            self.assertAlmostEqual(
                report.calculate_entry_cost_inr(
                    base_entry, cfg, default_model=cfg["baseline_model"]
                ),
                415.665,
                places=4,
            )

        skipped = {"skipped_llm": True, "model": "none", "input_tokens": 500, "output_tokens": 500}
        cached = {"cache_hit": True, "model": "gemini-3.8-flash", "input_tokens": 500, "output_tokens": 500}
        self.assertEqual(report.calculate_entry_cost_inr(skipped, cfg), 0.0)
        self.assertEqual(report.calculate_entry_cost_inr(cached, cfg), 0.0)


class TestReportSummaryAndPendingRules(unittest.TestCase):
    def test_incomplete_or_missing_improved_shows_pending_never_partial(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            q_path = os.path.join(tmpdir, "questions.txt")
            with open(q_path, "w", encoding="utf-8") as f:
                f.write("\n".join(f"Q{i}" for i in range(15)) + "\n")

            base_path = os.path.join(tmpdir, "results_baseline.json")
            with open(base_path, "w", encoding="utf-8") as f:
                json.dump(
                    [
                        {
                            "question": f"Q{i}",
                            "answer": "ok",
                            "input_tokens": 1000,
                            "output_tokens": 200,
                            "latency_s": 10.0,
                        }
                        for i in range(15)
                    ],
                    f,
                )

            # Only 5 improved answers -> must be treated as "pending", not partial avg.
            imp_path = os.path.join(tmpdir, "results_improved.json")
            with open(imp_path, "w", encoding="utf-8") as f:
                json.dump(
                    [
                        {
                            "question": f"Q{i}",
                            "answer": "ok",
                            "input_tokens": 200,
                            "output_tokens": 50,
                            "latency_s": 1.0,
                            "model": "gemini-3.1-flash-lite",
                            "skipped_llm": False,
                            "cache_hit": False,
                        }
                        for i in range(5)
                    ],
                    f,
                )

            data = report.build_report(
                prices_path="config/prices.json",
                questions_path=q_path,
                baseline_path=base_path,
                improved_path=imp_path,
                scores_path=os.path.join(tmpdir, "missing_scores.csv"),
            )
            base_row, imp_row = data["rows"]
            self.assertEqual(base_row["avg_input_tokens"], 1000.0)
            self.assertEqual(base_row["good_answers"], "pending")
            self.assertEqual(imp_row["avg_input_tokens"], "pending")
            self.assertEqual(imp_row["avg_output_tokens"], "pending")
            self.assertEqual(imp_row["cost_per_1000_inr"], "pending")
            self.assertEqual(imp_row["avg_latency_s"], "pending")
            self.assertEqual(imp_row["good_answers"], "pending")

    def test_scores_csv_blank_stays_pending_and_filled_counts_good(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            scores_path = os.path.join(tmpdir, "scores.csv")
            with open(scores_path, "w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(
                    f, fieldnames=["id", "question", "baseline_good", "improved_good"]
                )
                writer.writeheader()
                for i in range(15):
                    writer.writerow(
                        {
                            "id": i + 1,
                            "question": f"Q{i+1}",
                            "baseline_good": "good" if i < 12 else "bad",
                            "improved_good": "",
                        }
                    )

            base_good, imp_good = report.load_human_scores(scores_path, expected_count=15)
            self.assertEqual(base_good, 12)
            self.assertIsNone(imp_good)

    def test_real_workspace_report_runs_without_errors(self):
        data = report.build_report()
        text = report.format_report(data)
        self.assertIn("Baseline", text)
        self.assertIn("Improved", text)
        self.assertIn("pending", text)


if __name__ == "__main__":
    unittest.main()
