# tests/test_step4_dubai.py: tests for India default parity, Dubai kb_ae/, and Arabic.
import glob
import io
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import baseline
import improved
import retrieval


class TestIndiaDefaultIdentical(unittest.TestCase):
    def test_india_default_identical_prompts_routing_and_kb_for_all_15_questions(self):
        in_cfg = improved.load_country_config("in")
        self.assertEqual(in_cfg["kb_dir"], "kb")
        self.assertEqual(in_cfg["currency"], "INR")

        with open("eval/questions.txt", encoding="utf-8") as f:
            questions = [line.strip() for line in f if line.strip()]
        self.assertEqual(len(questions), 15)

        expected_india_dry_run = [
            (True, "skipped", "none", []),
            (False, "match", "SMALL_MODEL", ["kb-002", "kb-006", "kb-007"]),
            (False, "match", "BIG_MODEL", ["kb-001", "kb-008", "kb-017"]),
            (False, "match", "SMALL_MODEL", ["kb-005", "kb-011", "kb-010"]),
            (False, "match", "BIG_MODEL", ["kb-012", "kb-016", "kb-014"]),
            (False, "match", "BIG_MODEL", ["kb-015", "kb-004", "kb-018"]),
            (False, "match", "SMALL_MODEL", ["kb-004", "kb-017", "kb-018"]),
            (False, "match", "SMALL_MODEL", ["kb-010", "kb-013", "kb-016"]),
            (False, "match", "BIG_MODEL", ["kb-018", "kb-009", "kb-005"]),
            (False, "match", "BIG_MODEL", ["kb-007", "kb-003", "kb-014"]),
            (False, "match", "BIG_MODEL", ["kb-003", "kb-004", "kb-007"]),
            (False, "no match", "SMALL_MODEL", []),
            (True, "skipped", "none", []),
            (False, "match", "BIG_MODEL", ["kb-001", "kb-008", "kb-004"]),
            (False, "match", "BIG_MODEL", ["kb-005", "kb-010", "kb-006"]),
            (False, "no match", "SMALL_MODEL", []),
        ]

        for idx, question in enumerate(questions, start=1):
            skip_reply = improved.check_order_status(question)
            if idx == 12:
                self.assertIsNotNone(skip_reply)
                continue

            self.assertIsNone(skip_reply)
            kb_ids, kb_text, status, top_score = improved.select_kb(
                question,
                use_retrieval=True,
                kb_dir=in_cfg["kb_dir"],
                allow_arabic=False,
            )
            prompt = improved.render_system_prompt(kb_text, in_cfg)
            self.assertEqual(prompt, baseline.SYSTEM_PROMPT.format(kb=kb_text))

            tier, _ = improved.choose_model(
                question, status, top_score, use_routing=True, allow_placeholder=True
            )
            exp_skip, exp_status, exp_tier, exp_kb = expected_india_dry_run[idx]
            self.assertFalse(exp_skip)
            self.assertEqual(status, exp_status)
            self.assertEqual(kb_ids, exp_kb)
            if exp_tier == "SMALL_MODEL":
                self.assertEqual(tier, os.getenv("SMALL_MODEL") or "SMALL_MODEL")
            else:
                self.assertEqual(tier, os.getenv("BIG_MODEL") or "BIG_MODEL")


class TestDubaiKnowledgeBaseAndArabic(unittest.TestCase):
    def test_kb_ae_is_sample_labelled_aed_only_and_free_of_indian_rupees(self):
        paths = sorted(glob.glob("kb_ae/*.txt"))
        self.assertGreaterEqual(len(paths), 8)
        all_text = ""
        for path in paths:
            with open(path, encoding="utf-8") as f:
                content = f.read()
            self.assertIn("[SAMPLE UAE KB]", content)
            self.assertNotIn("₹", content)
            self.assertNotIn("INR", content)
            self.assertNotIn("BREW15", content)
            self.assertNotIn("pin code", content.lower())
            all_text += content + "\n"
        self.assertIn("AED", all_text)
        self.assertIn("Dubai", all_text)

    def test_arabic_retrieval_and_medical_safety_in_kb_ae(self):
        price_res = retrieval.retrieve(
            "كم سعر القهوة الباردة في دبي؟", kb_dir="kb_ae", allow_arabic=True
        )
        self.assertEqual(price_res["status"], "match")
        self.assertIn("kb-ae-006", [e["id"] for e in price_res["entries"]])

        delivery_res = retrieval.retrieve(
            "كم يستغرق التوصيل في دبي؟", kb_dir="kb_ae", allow_arabic=True
        )
        self.assertEqual(delivery_res["status"], "match")
        self.assertIn("kb-ae-004", [e["id"] for e in delivery_res["entries"]])

        # Arabic medical queries must trigger medical safety and pull kb-ae-003.
        for med_q in [
            "هل القهوة الباردة آمنة للحامل؟",
            "أنا مريض قلب وأتناول دواء، هل يمكنني شرب القهوة؟",
        ]:
            med_res = retrieval.retrieve(med_q, kb_dir="kb_ae", allow_arabic=True)
            self.assertTrue(retrieval.needs_medical_safety(med_q))
            self.assertIn("kb-ae-003", [e["id"] for e in med_res["entries"]])

        # Honest limit: unmapped Arabic words without dictionary entries return no match.
        unmapped = retrieval.retrieve(
            "شو اسم المحمصة في الشارقة؟", kb_dir="kb_ae", allow_arabic=True
        )
        self.assertEqual(unmapped["entries"], [])
        self.assertEqual(unmapped["status"], "no match")

    def test_arabic_order_status_skip_and_exclusions(self):
        calm = improved.check_order_status("وين طلبي؟")
        self.assertIsNotNone(calm)
        self.assertIn("رقم طلبك", calm)
        self.assertNotIn("نعتذر", calm)

        upset = improved.check_order_status("طلبي ما وصل، تأخير مزعج!")
        self.assertIsNotNone(upset)
        self.assertIn("نعتذر", upset)
        self.assertIn("رقم طلبك", upset)

        # Damaged/leaking and general delivery questions must still go to the LLM.
        self.assertIsNone(improved.check_order_status("الطلب وصل تالف وفيه تسريب"))
        self.assertIsNone(improved.check_order_status("كم يستغرق التوصيل؟"))

    def test_dubai_prompt_and_dry_run_use_kb_ae_and_arabic_instructions(self):
        captured_prompts = []

        def fake_call_llm(system, user, model=None):
            captured_prompts.append((system, model))
            baseline.rate_limit_excluded_s = 0.0
            return "استشر طبيبك.", 30, 10

        with patch.dict(
            os.environ, {"BIG_MODEL": "big-test", "SMALL_MODEL": "small-test"}
        ):
            with patch.object(baseline, "call_llm", side_effect=fake_call_llm):
                res = improved.answer(
                    "هل القهوة الباردة آمنة للحامل؟",
                    country="ae",
                )

        self.assertEqual(res["country"], "ae")
        self.assertEqual(res["model"], "big-test")
        self.assertEqual(res["route_reason"], "medical safety")
        self.assertIn("kb-ae-003", res["kb_ids"])
        self.assertIn("AED", captured_prompts[0][0])
        self.assertIn("reply in clear, polite Arabic", captured_prompts[0][0])
        self.assertNotIn("₹", captured_prompts[0][0])

        buf = io.StringIO()
        with redirect_stdout(buf):
            improved.main(["--dry-run", "--country", "ae"])
        self.assertEqual(len([l for l in buf.getvalue().splitlines() if l.strip()]), 15)


if __name__ == "__main__":
    unittest.main()
