# scores.py: build or update eval/scores.csv for human scoring without losing marks.
import csv
import json
import os
from typing import Any

QUESTIONS_PATH = "eval/questions.txt"
EXPECTED_PATH = "eval/expected.md"
BASELINE_RESULTS_PATH = "results_baseline.json"
IMPROVED_RESULTS_PATH = "results_improved.json"
SCORES_PATH = "eval/scores.csv"

FIELDNAMES = [
    "id",
    "question",
    "expected",
    "baseline_answer",
    "improved_answer",
    "baseline_good",
    "improved_good",
]


def load_lines(path: str) -> list[str]:
    """Read non-empty stripped lines from a UTF-8 text file."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"Missing required file: '{path}'.")
    with open(path, encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def load_answers_by_question(path: str) -> dict[str, str]:
    """Load saved answers keyed by question; return empty dict if file is missing."""
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"Expected a JSON list in '{path}'.")
    return {
        item["question"]: str(item.get("answer", ""))
        for item in data
        if isinstance(item, dict) and "question" in item
    }


def load_existing_scores(path: str) -> dict[str, dict[str, str]]:
    """Load existing rows from eval/scores.csv keyed by question."""
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return {row["question"]: row for row in rows if row.get("question")}


def sync_scores_csv(
    questions_path: str = QUESTIONS_PATH,
    expected_path: str = EXPECTED_PATH,
    baseline_path: str = BASELINE_RESULTS_PATH,
    improved_path: str = IMPROVED_RESULTS_PATH,
    scores_path: str = SCORES_PATH,
) -> list[str]:
    """Create or refresh eval/scores.csv, preserving marks unless an answer changed."""
    questions = load_lines(questions_path)
    expected_lines = load_lines(expected_path)
    if len(questions) != len(expected_lines):
        raise ValueError(
            f"Line count mismatch: {len(questions)} questions vs {len(expected_lines)} expected lines."
        )

    base_answers = load_answers_by_question(baseline_path)
    imp_answers = load_answers_by_question(improved_path)
    existing = load_existing_scores(scores_path)

    warnings: list[str] = []
    rows: list[dict[str, Any]] = []

    for idx, (question, expected) in enumerate(zip(questions, expected_lines), start=1):
        new_base = base_answers.get(question, "pending")
        new_imp = imp_answers.get(question, "pending")
        prev = existing.get(question, {})

        base_good = (prev.get("baseline_good") or "").strip()
        imp_good = (prev.get("improved_good") or "").strip()

        if prev:
            if base_good and prev.get("baseline_answer", "") != new_base:
                base_good = ""
                warnings.append(
                    f"Cleared baseline_good for Q{idx}: baseline_answer changed."
                )
            if imp_good and prev.get("improved_answer", "") != new_imp:
                imp_good = ""
                warnings.append(
                    f"Cleared improved_good for Q{idx}: improved_answer changed."
                )

        rows.append(
            {
                "id": idx,
                "question": question,
                "expected": expected,
                "baseline_answer": new_base,
                "improved_answer": new_imp,
                "baseline_good": base_good,
                "improved_good": imp_good,
            }
        )

    os.makedirs(os.path.dirname(scores_path) or ".", exist_ok=True)
    # Write UTF-8 with BOM (utf-8-sig) so Excel renders Hindi and ₹ cleanly.
    with open(scores_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)

    return warnings


def main() -> None:
    warnings = sync_scores_csv()
    for msg in warnings:
        print("NOTICE:", msg)
    print(f"Saved {SCORES_PATH} (UTF-8 with BOM for Excel).")


if __name__ == "__main__":
    main()
