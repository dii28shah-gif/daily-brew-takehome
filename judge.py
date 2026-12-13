# judge.py: optional LLM-as-a-judge scorer using SMALL_MODEL, saved separately.
import argparse
import csv
import os
import re
import time
from typing import Optional

import baseline
import scores

JUDGE_RESULTS_PATH = "eval/judge_scores.csv"

JUDGE_FIELDNAMES = [
    "id",
    "question",
    "expected",
    "baseline_answer",
    "improved_answer",
    "judge_model",
    "baseline_judge",
    "baseline_reason",
    "improved_judge",
    "improved_reason",
]

JUDGE_SYSTEM_PROMPT = (
    "You are a strict QA grader for Daily Brew customer support.\n"
    "Compare the assistant's answer against the expected guideline.\n"
    "Reply with exactly two lines:\n"
    "VERDICT: good OR bad\n"
    "REASON: one short sentence"
)


def parse_judge_response(text: str) -> tuple[str, str]:
    """Extract ('good' or 'bad', reason) from the judge model reply."""
    verdict_match = re.search(r"VERDICT\s*:\s*(good|bad)\b", text, re.IGNORECASE)
    if not verdict_match:
        fallback = re.search(r"\b(good|bad)\b", text, re.IGNORECASE)
        if not fallback:
            raise ValueError(f"Could not parse judge verdict from reply: {text!r}")
        verdict = fallback.group(1).lower()
    else:
        verdict = verdict_match.group(1).lower()

    reason_match = re.search(r"REASON\s*:\s*(.+)", text, re.IGNORECASE)
    reason = reason_match.group(1).strip() if reason_match else text.strip()
    return verdict, reason


def judge_one(
    question: str, expected: str, answer: str, model_name: str
) -> tuple[str, str]:
    """Call SMALL_MODEL to score one answer as 'good' or 'bad'."""
    user_prompt = (
        f"Question: {question}\n"
        f"Expected guideline: {expected}\n"
        f"Assistant answer: {answer}"
    )
    reply, _, _ = baseline.call_llm(JUDGE_SYSTEM_PROMPT, user_prompt, model=model_name)
    return parse_judge_response(reply)


def load_existing_judge_rows(path: str = JUDGE_RESULTS_PATH) -> dict[str, dict[str, str]]:
    """Load saved judge rows keyed by question so crashed runs can resume."""
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return {row["question"]: row for row in rows if row.get("question")}


def save_judge_rows(rows: list[dict[str, object]], path: str = JUDGE_RESULTS_PATH) -> None:
    """Save judge results to a separate CSV (never modifying eval/scores.csv)."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=JUDGE_FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)


def _can_reuse_judgment(
    prev: dict[str, str],
    answer_col: str,
    verdict_col: str,
    current_answer: str,
    model_name: str,
) -> bool:
    """Return True if a previously saved judgment matches the exact answer and model."""
    verdict = (prev.get(verdict_col) or "").strip().lower()
    return (
        prev.get("judge_model") == model_name
        and prev.get(answer_col) == current_answer
        and verdict in {"good", "bad"}
    )


def run_judge(
    questions_path: str = scores.QUESTIONS_PATH,
    expected_path: str = scores.EXPECTED_PATH,
    baseline_path: str = scores.BASELINE_RESULTS_PATH,
    improved_path: str = scores.IMPROVED_RESULTS_PATH,
    output_path: str = JUDGE_RESULTS_PATH,
    fresh: bool = False,
) -> list[dict[str, object]]:
    """Judge available baseline and improved answers using SMALL_MODEL."""
    model_name = os.getenv("SMALL_MODEL")
    if not model_name:
        raise ValueError("Set SMALL_MODEL in .env before running judge.py.")

    questions = scores.load_lines(questions_path)
    expected_lines = scores.load_lines(expected_path)
    if len(questions) != len(expected_lines):
        raise ValueError(
            f"Line count mismatch: {len(questions)} questions vs {len(expected_lines)} expected lines."
        )

    base_answers = scores.load_answers_by_question(baseline_path)
    imp_answers = scores.load_answers_by_question(improved_path)
    existing = {} if fresh else load_existing_judge_rows(output_path)

    rows: list[dict[str, object]] = []
    for idx, (question, expected) in enumerate(zip(questions, expected_lines), start=1):
        base_ans = base_answers.get(question, "pending")
        imp_ans = imp_answers.get(question, "pending")
        prev = existing.get(question, {})

        called_api = False
        try:
            if base_ans == "pending" or not base_ans.strip():
                base_verdict, base_reason = "pending", ""
            elif _can_reuse_judgment(
                prev, "baseline_answer", "baseline_judge", base_ans, model_name
            ):
                base_verdict = prev["baseline_judge"]
                base_reason = prev.get("baseline_reason", "")
            else:
                base_verdict, base_reason = judge_one(
                    question, expected, base_ans, model_name
                )
                called_api = True

            if imp_ans == "pending" or not imp_ans.strip():
                imp_verdict, imp_reason = "pending", ""
            elif _can_reuse_judgment(
                prev, "improved_answer", "improved_judge", imp_ans, model_name
            ):
                imp_verdict = prev["improved_judge"]
                imp_reason = prev.get("improved_reason", "")
            else:
                if called_api:
                    time.sleep(baseline.QUESTION_PAUSE_S)
                imp_verdict, imp_reason = judge_one(
                    question, expected, imp_ans, model_name
                )
                called_api = True
        except baseline.DailyQuotaError as exc:
            print(
                f"Stopped early: {exc} Saved {len(rows)} judged rows to {output_path}."
            )
            raise SystemExit(1) from exc

        rows.append(
            {
                "id": idx,
                "question": question,
                "expected": expected,
                "baseline_answer": base_ans,
                "improved_answer": imp_ans,
                "judge_model": model_name,
                "baseline_judge": base_verdict,
                "baseline_reason": base_reason,
                "improved_judge": imp_verdict,
                "improved_reason": imp_reason,
            }
        )
        # Save incrementally after every question so partial progress survives crashes.
        save_judge_rows(rows, output_path)
        print(
            f"{idx:2d}. baseline={base_verdict} | improved={imp_verdict}"
        )

        if called_api and idx < len(questions):
            time.sleep(baseline.QUESTION_PAUSE_S)

    return rows


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        description="Run LLM-as-a-judge using SMALL_MODEL (saved separately from scores.csv)."
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Ignore prior eval/judge_scores.csv and re-judge from scratch.",
    )
    args = parser.parse_args(argv)
    run_judge(fresh=args.fresh)
    print(f"Saved {JUDGE_RESULTS_PATH}.")


if __name__ == "__main__":
    main()
