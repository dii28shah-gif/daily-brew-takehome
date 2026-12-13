# report.py: measure Baseline vs. Improved on tokens, INR cost, latency, and quality.
import csv
import json
import os
from typing import Any, Optional

PRICES_PATH = "config/prices.json"
QUESTIONS_PATH = "eval/questions.txt"
SCORES_PATH = "eval/scores.csv"
BASELINE_RESULTS_PATH = "results_baseline.json"
IMPROVED_RESULTS_PATH = "results_improved.json"

GOOD_VALUES = {"good", "1", "yes", "true"}
BAD_VALUES = {"bad", "0", "no", "false"}


def load_prices(path: str = PRICES_PATH) -> dict[str, Any]:
    """Load token prices and FX rate from config/prices.json."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"Missing price config file: '{path}'.")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    for key in ("usd_to_inr", "baseline_model", "models", "source_date"):
        if key not in data:
            raise ValueError(f"Missing required key '{key}' in '{path}'.")
    return data


def load_question_count(path: str = QUESTIONS_PATH) -> int:
    """Count non-empty lines in eval/questions.txt."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"Missing questions file: '{path}'.")
    with open(path, encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())


def load_results_if_complete(path: str, expected_count: int) -> Optional[list[dict[str, Any]]]:
    """Return parsed results only if the file exists and has all expected questions."""
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list) or len(data) < expected_count:
        return None
    return data[:expected_count]


def _parse_score_column(
    rows: list[dict[str, str]], column: str, expected_count: int
) -> Optional[int]:
    """Count 'good' entries if every row has a valid non-blank score, else None."""
    if len(rows) < expected_count:
        return None
    good_count = 0
    for idx, row in enumerate(rows[:expected_count], start=1):
        raw = (row.get(column) or "").strip().lower()
        if not raw:
            return None
        if raw in GOOD_VALUES:
            good_count += 1
        elif raw not in BAD_VALUES:
            raise ValueError(
                f"Invalid value '{raw}' in '{column}' at row {idx}. Use 'good' or 'bad'."
            )
    return good_count


def load_human_scores(
    path: str = SCORES_PATH, expected_count: int = 15
) -> tuple[Optional[int], Optional[int]]:
    """Read baseline and improved good-answer counts from eval/scores.csv."""
    if not os.path.exists(path):
        return None, None
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return (
        _parse_score_column(rows, "baseline_good", expected_count),
        _parse_score_column(rows, "improved_good", expected_count),
    )


def calculate_entry_cost_inr(
    entry: dict[str, Any],
    prices_cfg: dict[str, Any],
    default_model: Optional[str] = None,
) -> float:
    """Compute one answer's cost in INR using its own model (0 for skips/cache)."""
    if entry.get("skipped_llm") or entry.get("cache_hit") or entry.get("model") == "none":
        return 0.0

    model_name = default_model if default_model is not None else entry.get("model")
    if not model_name:
        raise ValueError(
            f"Missing model name for question: {entry.get('question', '<unknown>')}"
        )

    models = prices_cfg["models"]
    if model_name not in models:
        raise KeyError(
            f"Model '{model_name}' is not listed in config/prices.json."
        )

    model_prices = models[model_name]
    tok_in = float(entry.get("input_tokens", 0))
    tok_out = float(entry.get("output_tokens", 0))
    usd_cost = (
        (tok_in / 1_000_000.0) * float(model_prices["input_usd_per_1m"])
        + (tok_out / 1_000_000.0) * float(model_prices["output_usd_per_1m"])
    )
    return usd_cost * float(prices_cfg["usd_to_inr"])


def summarize_version(
    label: str,
    results: Optional[list[dict[str, Any]]],
    expected_count: int,
    prices_cfg: dict[str, Any],
    good_count: Optional[int],
    default_model: Optional[str] = None,
) -> dict[str, Any]:
    """Compute summary metrics for one version, or 'pending' if incomplete."""
    good_display = (
        f"{good_count}/{expected_count}" if good_count is not None else "pending"
    )
    if results is None:
        return {
            "version": label,
            "avg_input_tokens": "pending",
            "avg_output_tokens": "pending",
            "cost_per_1000_inr": "pending",
            "avg_latency_s": "pending",
            "good_answers": good_display,
        }

    n = len(results)
    avg_in = round(sum(float(r.get("input_tokens", 0)) for r in results) / n, 1)
    avg_out = round(sum(float(r.get("output_tokens", 0)) for r in results) / n, 1)
    avg_lat = round(sum(float(r.get("latency_s", 0.0)) for r in results) / n, 2)
    total_inr = sum(
        calculate_entry_cost_inr(r, prices_cfg, default_model=default_model)
        for r in results
    )
    cost_1000 = round((total_inr / n) * 1000.0, 2)

    return {
        "version": label,
        "avg_input_tokens": avg_in,
        "avg_output_tokens": avg_out,
        "cost_per_1000_inr": cost_1000,
        "avg_latency_s": avg_lat,
        "good_answers": good_display,
    }


def build_report(
    prices_path: str = PRICES_PATH,
    questions_path: str = QUESTIONS_PATH,
    baseline_path: str = BASELINE_RESULTS_PATH,
    improved_path: str = IMPROVED_RESULTS_PATH,
    scores_path: str = SCORES_PATH,
    model_price_overrides: Optional[dict[str, dict[str, float]]] = None,
) -> dict[str, Any]:
    """Build full comparison metrics and metadata for Baseline vs. Improved."""
    prices_cfg = load_prices(prices_path)
    if model_price_overrides:
        merged_models = dict(prices_cfg["models"])
        for model_name, override in model_price_overrides.items():
            merged_models[model_name] = dict(override)
        prices_cfg = dict(prices_cfg)
        prices_cfg["models"] = merged_models

    expected_count = load_question_count(questions_path)
    baseline_results = load_results_if_complete(baseline_path, expected_count)
    improved_results = load_results_if_complete(improved_path, expected_count)
    base_good, imp_good = load_human_scores(scores_path, expected_count)

    rows = [
        summarize_version(
            "Baseline",
            baseline_results,
            expected_count,
            prices_cfg,
            base_good,
            default_model=prices_cfg["baseline_model"],
        ),
        summarize_version(
            "Improved",
            improved_results,
            expected_count,
            prices_cfg,
            imp_good,
            default_model=None,
        ),
    ]
    return {
        "rows": rows,
        "expected_count": expected_count,
        "prices": prices_cfg,
        "formula": (
            "answer_cost_inr = ((input_tokens / 1,000,000) * input_usd_per_1m "
            "+ (output_tokens / 1,000,000) * output_usd_per_1m) * usd_to_inr; "
            "cost_per_1000_inr = (sum(answer_cost_inr) / 15) * 1000 "
            "(skipped/cached answers = ₹0)"
        ),
    }


def format_report(report_data: dict[str, Any]) -> str:
    """Format the comparison table and pricing formula as readable text."""
    lines = [
        "| Version | Avg input tokens | Avg output tokens | Est. cost per 1,000 questions (₹) | Avg latency (s) | Good answers (out of 15) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for row in report_data["rows"]:
        lines.append(
            f"| {row['version']} | {row['avg_input_tokens']} | "
            f"{row['avg_output_tokens']} | {row['cost_per_1000_inr']} | "
            f"{row['avg_latency_s']} | {row['good_answers']} |"
        )

    prices = report_data["prices"]
    lines.append("")
    lines.append(
        f"Price source date: {prices['source_date']} | "
        f"USD to INR: {prices['usd_to_inr']} | "
        f"Baseline model: {prices['baseline_model']}"
    )
    lines.append(f"Formula: {report_data['formula']}")
    return "\n".join(lines)


def main() -> None:
    report_data = build_report()
    print(format_report(report_data))


if __name__ == "__main__":
    main()
