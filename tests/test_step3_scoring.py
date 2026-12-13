# tests/test_step3_scoring.py: tests for eval/scores.csv sync and judge.py.
import csv
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import baseline
import judge
import report
import scores


class TestScoresCsvSync(unittest.TestCase):
    def test_writes_utf8_bom_for_excel_and_preserves_marks_across_updates(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            q_path = os.path.join(tmpdir, "questions.txt")
            exp_path = os.path.join(tmpdir, "expected.md")
            base_path = os.path.join(tmpdir, "results_baseline.json")
            imp_path = os.path.join(tmpdir, "results_improved.json")
            csv_path = os.path.join(tmpdir, "scores.csv")

            with open(q_path, "w", encoding="utf-8") as f:
                f.write("Q1\nQ2\n")
            with open(exp_path, "w", encoding="utf-8") as f:
                f.write("1. Exp1\n2. Exp2\n")
            with open(base_path, "w", encoding="utf-8") as f:
                json.dump(
                    [
                        {"question": "Q1", "answer": "₹540"},
                        {"question": "Q2", "answer": "फ्रिज में रखें"},
                    ],
                    f,
                    ensure_ascii=False,
                )

            # First sync without results_improved.json -> improved_answer is "pending".
            warnings = scores.sync_scores_csv(q_path, exp_path, base_path, imp_path, csv_path)
            self.assertEqual(warnings, [])

            # Verify UTF-8 BOM prefix so Excel detects UTF-8 for Hindi and ₹.
            with open(csv_path, "rb") as fb:
                raw_bytes = fb.read()
            self.assertTrue(raw_bytes.startswith(b"\xef\xbb\xbf"))

            # User fills baseline_good marks in scores.csv.
            with open(csv_path, encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            rows[0]["baseline_good"] = "good"
            rows[1]["baseline_good"] = "bad"
            with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=scores.FIELDNAMES)
                writer.writeheader()
                writer.writerows(rows)

            # Now results_improved.json arrives -> baseline_good marks must be preserved.
            with open(imp_path, "w", encoding="utf-8") as f:
                json.dump(
                    [
                        {"question": "Q1", "answer": "₹540 pack"},
                        {"question": "Q2", "answer": "2–6°C fridge"},
                    ],
                    f,
                    ensure_ascii=False,
                )
            warnings2 = scores.sync_scores_csv(q_path, exp_path, base_path, imp_path, csv_path)
            self.assertEqual(warnings2, [])

            with open(csv_path, encoding="utf-8-sig", newline="") as f:
                rows2 = list(csv.DictReader(f))
            self.assertEqual(rows2[0]["baseline_good"], "good")
            self.assertEqual(rows2[1]["baseline_good"], "bad")
            self.assertEqual(rows2[0]["improved_answer"], "₹540 pack")
            self.assertEqual(rows2[1]["improved_good"], "")

            # User fills improved_good for Q1 and Q2, then Q1 improved_answer changes.
            rows2[0]["improved_good"] = "good"
            rows2[1]["improved_good"] = "good"
            with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=scores.FIELDNAMES)
                writer.writeheader()
                writer.writerows(rows2)

            with open(imp_path, "w", encoding="utf-8") as f:
                json.dump(
                    [
                        {"question": "Q1", "answer": "Updated ₹540 answer"},
                        {"question": "Q2", "answer": "2–6°C fridge"},
                    ],
                    f,
                    ensure_ascii=False,
                )
            warnings3 = scores.sync_scores_csv(q_path, exp_path, base_path, imp_path, csv_path)
            self.assertEqual(len(warnings3), 1)
            self.assertIn("Q1", warnings3[0])

            with open(csv_path, encoding="utf-8-sig", newline="") as f:
                rows3 = list(csv.DictReader(f))
            # Only Q1 improved_good is cleared; Q1 baseline_good and Q2 marks stay intact.
            self.assertEqual(rows3[0]["baseline_good"], "good")
            self.assertEqual(rows3[0]["improved_good"], "")
            self.assertEqual(rows3[1]["baseline_good"], "bad")
            self.assertEqual(rows3[1]["improved_good"], "good")

            # Also verify report.load_human_scores reads UTF-8-SIG CSV cleanly.
            base_cnt, imp_cnt = report.load_human_scores(csv_path, expected_count=2)
            self.assertEqual(base_cnt, 1)
            self.assertIsNone(imp_cnt)


class TestJudge(unittest.TestCase):
    def test_judge_uses_small_model_saves_separately_and_resumes_after_quota(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            q_path = os.path.join(tmpdir, "questions.txt")
            exp_path = os.path.join(tmpdir, "expected.md")
            base_path = os.path.join(tmpdir, "results_baseline.json")
            imp_path = os.path.join(tmpdir, "results_improved.json")
            scores_path = os.path.join(tmpdir, "scores.csv")
            judge_path = os.path.join(tmpdir, "judge_scores.csv")

            with open(q_path, "w", encoding="utf-8") as f:
                f.write("Q1\nQ2\n")
            with open(exp_path, "w", encoding="utf-8") as f:
                f.write("1. Exp1\n2. Exp2\n")
            with open(base_path, "w", encoding="utf-8") as f:
                json.dump(
                    [
                        {"question": "Q1", "answer": "Base1"},
                        {"question": "Q2", "answer": "Base2"},
                    ],
                    f,
                )

            scores.sync_scores_csv(q_path, exp_path, base_path, imp_path, scores_path)
            with open(scores_path, encoding="utf-8-sig") as f:
                scores_before = f.read()

            # Run 1: Q1 succeeds with SMALL_MODEL; Q2 hits DailyQuotaError.
            calls = []

            def run1_llm(system, user, model=None):
                calls.append((user, model))
                if len(calls) == 2:
                    raise baseline.DailyQuotaError("Daily quota reached")
                return "VERDICT: good\nREASON: Matches expected.", 10, 5

            with patch.dict(
                os.environ, {"SMALL_MODEL": "small-judge", "BIG_MODEL": "big-model"}
            ):
                with patch.object(baseline, "call_llm", side_effect=run1_llm):
                    with patch.object(judge.time, "sleep"):
                        with redirect_stdout(io.StringIO()):
                            with self.assertRaises(SystemExit) as ctx:
                                judge.run_judge(
                                    q_path, exp_path, base_path, imp_path, judge_path
                                )
            self.assertEqual(ctx.exception.code, 1)
            self.assertEqual(calls[0][1], "small-judge")

            # Q1 was saved before Q2 failed; scores.csv was untouched.
            saved1 = judge.load_existing_judge_rows(judge_path)
            self.assertEqual(len(saved1), 1)
            self.assertEqual(saved1["Q1"]["baseline_judge"], "good")
            self.assertEqual(saved1["Q1"]["improved_judge"], "pending")
            with open(scores_path, encoding="utf-8-sig") as f:
                self.assertEqual(f.read(), scores_before)

            # Run 2 (resume): Q1 baseline is reused (no LLM call); Q2 baseline runs.
            calls2 = []

            def run2_llm(system, user, model=None):
                calls2.append((user, model))
                return "VERDICT: bad\nREASON: Missing detail.", 10, 5

            with patch.dict(
                os.environ, {"SMALL_MODEL": "small-judge", "BIG_MODEL": "big-model"}
            ):
                with patch.object(baseline, "call_llm", side_effect=run2_llm):
                    with patch.object(judge.time, "sleep"):
                        with redirect_stdout(io.StringIO()):
                            rows = judge.run_judge(
                                q_path, exp_path, base_path, imp_path, judge_path
                            )
            self.assertEqual(len(calls2), 1)
            self.assertIn("Base2", calls2[0][0])
            self.assertEqual(rows[0]["baseline_judge"], "good")
            self.assertEqual(rows[1]["baseline_judge"], "bad")


if __name__ == "__main__":
    unittest.main()
