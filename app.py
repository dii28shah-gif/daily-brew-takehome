# app.py: FastAPI server for the Brew Buddy cafe-receipt comparison UI.
import os
from typing import Any, Optional

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from google.genai import errors
from pydantic import BaseModel

import baseline
import improved
import report
import scores

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")

app = FastAPI(title="Brew Buddy — Daily Brew Support Receipts")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Separate in-memory live caches per (country, retrieval, routing) mode.
LIVE_CACHES: dict[tuple[str, bool, bool], dict[str, dict[str, Any]]] = {}


class AskRequest(BaseModel):
    question: str
    country: str = "in"
    use_retrieval: bool = True
    use_skip: bool = True
    use_routing: bool = True
    use_cache: bool = True


def is_public_demo() -> bool:
    """Return True when PUBLIC_DEMO=1 disables live API calls."""
    return os.getenv("PUBLIC_DEMO", "").strip() == "1"


def _format_kb_label(entry: dict[str, Any], is_baseline: bool) -> str:
    """Format KB IDs for receipt display ('full KB' for baseline or --no-retrieval)."""
    if is_baseline:
        return "full KB"
    kb_ids = entry.get("kb_ids") or []
    if kb_ids == ["ALL"]:
        return "full KB"
    if entry.get("skipped_llm"):
        return "skipped (order status)"
    if entry.get("retrieval_status") == "no match" or not kb_ids:
        return "no match"
    return ", ".join(str(k) for k in kb_ids)


def _format_receipt(
    entry: Optional[dict[str, Any]],
    question: str,
    prices_cfg: dict[str, Any],
    is_baseline: bool,
) -> dict[str, Any]:
    """Convert one saved or live result into receipt fields (or 'pending')."""
    if entry is None:
        return {
            "question": question,
            "answer": "pending",
            "model": "pending",
            "route_reason": "pending",
            "kb_ids": "pending",
            "input_tokens": "pending",
            "output_tokens": "pending",
            "cost_inr": "pending",
            "latency_s": "pending",
            "cache_hit": False,
            "skipped_llm": False,
        }

    default_model = prices_cfg["baseline_model"] if is_baseline else None
    cost_inr = round(
        report.calculate_entry_cost_inr(entry, prices_cfg, default_model=default_model),
        4,
    )
    model = prices_cfg["baseline_model"] if is_baseline else entry.get("model", "pending")
    route_reason = "none (always big model)" if is_baseline else entry.get("route_reason", "pending")

    return {
        "question": entry.get("question", question),
        "answer": entry.get("answer", "pending"),
        "model": model,
        "route_reason": route_reason,
        "kb_ids": _format_kb_label(entry, is_baseline=is_baseline),
        "input_tokens": entry.get("input_tokens", 0),
        "output_tokens": entry.get("output_tokens", 0),
        "cost_inr": cost_inr,
        "latency_s": entry.get("latency_s", 0.0),
        "cache_hit": bool(entry.get("cache_hit", False)),
        "skipped_llm": bool(entry.get("skipped_llm", False)),
    }


def _load_saved_by_question(path: str) -> dict[str, dict[str, Any]]:
    """Read saved JSON results keyed by question without calling any API."""
    if not os.path.exists(path):
        return {}
    import json

    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        return {}
    return {
        item["question"]: item
        for item in data
        if isinstance(item, dict) and "question" in item
    }


@app.get("/")
def index() -> FileResponse:
    """Serve the single-page cafe-receipt UI."""
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/api/results")
def get_saved_results() -> dict[str, Any]:
    """Return saved Baseline vs. Improved receipts and summary table (no API calls)."""
    prices_cfg = report.load_prices()
    summary = report.build_report()
    questions = scores.load_lines(scores.QUESTIONS_PATH)
    base_by_q = _load_saved_by_question(report.BASELINE_RESULTS_PATH)
    imp_by_q = _load_saved_by_question(report.IMPROVED_RESULTS_PATH)

    items = []
    for idx, question in enumerate(questions, start=1):
        items.append(
            {
                "id": idx,
                "question": question,
                "baseline": _format_receipt(
                    base_by_q.get(question), question, prices_cfg, is_baseline=True
                ),
                "improved": _format_receipt(
                    imp_by_q.get(question), question, prices_cfg, is_baseline=False
                ),
            }
        )

    return {
        "summary": summary["rows"],
        "formula": summary["formula"],
        "source_date": prices_cfg["source_date"],
        "usd_to_inr": prices_cfg["usd_to_inr"],
        "public_demo": is_public_demo(),
        "items": items,
    }


@app.post("/api/ask")
def ask_live(req: AskRequest) -> dict[str, Any]:
    """Run improved.answer live in memory (never writes results or scores files)."""
    if is_public_demo():
        raise HTTPException(
            status_code=403,
            detail="Ask live is disabled in public demo mode.",
        )
    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Please enter a customer question.")
    if req.country not in {"in", "ae"}:
        raise HTTPException(status_code=400, detail="Country must be 'in' or 'ae'.")

    prices_cfg = report.load_prices()
    mode_key = (req.country, req.use_retrieval, req.use_routing)
    mode_cache = LIVE_CACHES.setdefault(mode_key, {})

    try:
        res = improved.answer(
            question,
            use_retrieval=req.use_retrieval,
            use_skip=req.use_skip,
            use_routing=req.use_routing,
            use_cache=req.use_cache,
            cache=mode_cache,
            saved_results=None,
            country=req.country,
        )
    except baseline.DailyQuotaError as exc:
        raise HTTPException(
            status_code=429,
            detail="Daily Gemini API quota exhausted. Saved results are unaffected; please try again tomorrow.",
        ) from exc
    except errors.APIError as exc:
        if exc.code in (429, 503):
            raise HTTPException(
                status_code=exc.code,
                detail="Gemini API is temporarily busy or rate-limited. Please wait a few seconds and try again.",
            ) from exc
        raise HTTPException(
            status_code=502,
            detail=f"Gemini API returned error code {exc.code}.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    receipt = _format_receipt(res, question, prices_cfg, is_baseline=False)
    receipt["country"] = req.country
    return {"receipt": receipt}


if __name__ == "__main__":
    # Bind strictly to localhost (127.0.0.1).
    uvicorn.run(app, host="127.0.0.1", port=8000)
