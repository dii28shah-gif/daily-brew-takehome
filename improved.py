# improved.py: Brew Buddy with retrieval, skip rules, routing, caching, and safe runs.
import argparse
import hashlib
import json
import os
import re
import time
from typing import Any, Optional

from google.genai import errors

import baseline
import retrieval

WEAK_SCORE_THRESHOLD = 2.0
RESULTS_PATH = "results_improved.json"
CONFIG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config")

# Queries about damaged items, wrong items, refunds, cancellations, address changes,
# or general shipping policies must still go to the LLM instead of the skip rule.
ORDER_EXCLUDE_PATTERNS = [
    re.compile(r"\b(damaged|damage|leak|leaking|broken|spilled|spoiled)\b"),
    re.compile(r"\b(wrong item|wrong product|missing item|refund|return|replace|replacement|exchange)\b"),
    re.compile(r"\b(cancel|cancellation)\b"),
    re.compile(r"\b(change|update|edit|wrong)\s+(the\s+|my\s+)?(delivery\s+)?address\b"),
    re.compile(r"\baddress\s+change\b"),
    re.compile(r"\bhow\s+(long|many\s+days)\s+(does|do|will)?\s*(delivery|shipping|orders?)\s+take\b"),
    re.compile(r"\b(shipping\s+(fee|cost|charge)|delivery\s+(fee|cost|charge)|free\s+shipping)\b"),
]

# Personal order-status / tracking / delayed-arrival patterns (English + Hinglish).
ORDER_STATUS_PATTERNS = [
    re.compile(r"\bwhere('?s|\s+is)\s+(my|the)\s+(order|package|parcel|delivery|shipment)\b"),
    re.compile(r"\border\s+status\b"),
    re.compile(r"\bstatus\s+of\s+(my\s+)?order\b"),
    re.compile(r"\btrack\s+(my\s+)?(order|package|parcel|shipment)\b"),
    re.compile(r"\b(my\s+)?(order|package|parcel|delivery|shipment)\b.*\b(hasn'?t|has\s+not|haven'?t|have\s+not|not|never)\s+(arrived|delivered|received|reached|come)\b"),
    re.compile(r"\b(my\s+)?(order|package|parcel|delivery|shipment)\b.*\b(still\s+not|delayed|stuck|late)\b"),
    re.compile(r"\bwhen\s+will\s+my\s+(order|package|parcel|delivery|shipment)\s+(arrive|be\s+delivered|reach)\b"),
    re.compile(r"\b(mera|meri)?\s*(order|parcel|package)\s+(kahan|kidhar)\b"),
    re.compile(r"\b(order|parcel|package)\s+(abhi\s+tak\s+)?(nahi|nhi)\s+(aaya|aayi|mila|mili|pohcha)\b"),
    re.compile(r"\bdelivery\s+(abhi\s+tak\s+)?(nahi|nhi)\s+(hui|hua|aayi)\b"),
    re.compile(r"\border\s+(ka\s+status|track)\b"),
]

# "kab aayega" (and similar) triggers ONLY when an order word is also present.
ORDER_CONTEXT_WORDS = re.compile(r"\b(order|package|parcel|delivery|shipment)\b")
HINGLISH_WHEN_ARRIVE = re.compile(r"\b(kab\s+tak\s+aayeg[ai]|kab\s+aayeg[ai]|kab\s+mileg[ai])\b")

# Simple cues for upset/angry customers and Hinglish messages.
UPSET_WORDS = re.compile(
    r"\b(ridiculous|worst|terrible|useless|pathetic|angry|frustrated|"
    r"nobody\s+is\s+replying|no\s+reply|scam|bakwas|bekar|pareshan|disappointed)\b"
)
HINGLISH_CUES = re.compile(
    r"\b(mera|meri|mere|kahan|kab|nahi|nhi|aaya|aayi|aayega|aayegi|hai|hain|"
    r"kya|batao|bhai|yaar|abhi|tak|kitne|kitna|kaise|karo|kholne|chalega|"
    r"rakhna|mein|aur|hui|mila|milega|bhejo)\b"
)
COMPLAINT_WORDS = re.compile(
    r"\b(damaged|damage|leak|leaking|broken|spilled|spoiled|wrong item|"
    r"wrong product|missing item|refund|complaint|problem|issue)\b"
)
MULTI_PART_CUES = re.compile(
    r"(,\s*and\b|\band\s+(does|do|what|how|at|can|is|are|when|where)\b|\baur\b|\balso\b|;)"
)

ARABIC_SCRIPT_RE = re.compile(r"[\u0600-\u06FF]")
ARABIC_ORDER_EXCLUDE = ("تالف", "تسريب", "مكسور", "منتج خاطئ", "استرداد", "استرجاع", "الغاء", "تغيير العنوان", "كم يستغرق التوصيل", "مده التوصيل")
ARABIC_ORDER_STATUS = ("وين طلبي", "اين طلبي", "حاله الطلب", "حاله طلبي", "تتبع الطلب", "تتبع طلبي", "طلبي ما وصل", "الطلب لم يصل", "تاخر طلبي", "متي يصل طلبي")
ARABIC_UPSET_WORDS = ("سيء", "تاخير", "مزعج", "ما في رد", "مستاء")


def is_arabic(question: str) -> bool:
    """Return True when the message contains Arabic script."""
    return bool(ARABIC_SCRIPT_RE.search(question))


def is_order_status_query(question):
    """Return True only for personal order-status or missing-delivery questions."""
    text = question.lower().strip()
    if is_arabic(question):
        norm = retrieval.normalize_arabic(text)
        if any(term in norm for term in ARABIC_ORDER_EXCLUDE):
            return False
        if any(term in norm for term in ARABIC_ORDER_STATUS):
            return True

    if any(pattern.search(text) for pattern in ORDER_EXCLUDE_PATTERNS):
        return False

    if any(pattern.search(text) for pattern in ORDER_STATUS_PATTERNS):
        return True

    if HINGLISH_WHEN_ARRIVE.search(text) and ORDER_CONTEXT_WORDS.search(text):
        return True

    return False


def is_upset(question):
    """Return True if the customer sounds frustrated or angry."""
    if "!" in question:
        return True
    if UPSET_WORDS.search(question.lower()):
        return True
    if is_arabic(question):
        norm = retrieval.normalize_arabic(question)
        if any(term in norm for term in ARABIC_UPSET_WORDS):
            return True
    # Treat 4+ letter ALL-CAPS words (not common acronyms) as shouting.
    for word in re.findall(r"\b[A-Z]{4,}\b", question):
        if word not in {"BREW", "HTTP", "JSON"}:
            return True
    return False


def is_hinglish(question):
    """Return True when the message contains Hinglish vocabulary."""
    return bool(HINGLISH_CUES.search(question.lower()))


def build_order_status_reply(question):
    """Build a fixed handover reply (with apology and language matching)."""
    upset = is_upset(question)
    if is_arabic(question):
        apology = "نعتذر بشدة عن هذا التأخير والإزعاج. " if upset else ""
        return (
            f"{apology}يرجى مشاركة رقم طلبك، وسأقوم بتحويل رسالتك فوراً "
            "إلى فريق الدعم للتحقق من حالة طلبك."
        )

    hinglish = is_hinglish(question)

    if hinglish:
        apology = "Aapko hui pareshani ke liye humein behad khed hai. " if upset else ""
        return (
            f"{apology}Kripya apna order number share karein — main aapki query "
            "abhi hamari support team ko handover kar raha hoon taaki woh aapka "
            "order status check kar sakein."
        )

    apology = "I'm really sorry for the frustration and the delay. " if upset else ""
    return (
        f"{apology}Please share your order number, and I will hand this over to "
        "our support team right away so they can check your order status."
    )


def check_order_status(question):
    """Return a fixed reply if this is an order-status query, otherwise None."""
    if is_order_status_query(question):
        return build_order_status_reply(question)
    return None


def is_multi_part(question):
    """Return True when a question asks multiple things at once."""
    if question.count("?") >= 2:
        return True
    return bool(MULTI_PART_CUES.search(question.lower()))


def normalize_question(question):
    """Normalize casing, punctuation, and whitespace for cache matching."""
    cleaned = re.sub(r"[^\w\s]", " ", question.lower())
    return " ".join(cleaned.split())


def get_model_name(tier, allow_placeholder=False):
    """Read BIG_MODEL or SMALL_MODEL from env, or show the tier name in dry-run."""
    value = os.getenv(tier)
    if value:
        return value
    if allow_placeholder:
        return tier
    raise ValueError(f"Set {tier} in .env before running.")


def choose_model(question, status, top_score, use_routing=True, allow_placeholder=False):
    """Pick SMALL_MODEL or BIG_MODEL using simple rules and explain why."""
    if not use_routing:
        return get_model_name("BIG_MODEL", allow_placeholder), "routing disabled"

    if retrieval.needs_medical_safety(question):
        return get_model_name("BIG_MODEL", allow_placeholder), "medical safety"

    if is_upset(question) or COMPLAINT_WORDS.search(question.lower()):
        return get_model_name("BIG_MODEL", allow_placeholder), "complaint"

    if is_multi_part(question):
        return get_model_name("BIG_MODEL", allow_placeholder), "multi-part question"

    if status == "no match":
        return (
            get_model_name("SMALL_MODEL", allow_placeholder),
            "no match (fallback to support)",
        )

    if status == "match" and top_score is not None and top_score < WEAK_SCORE_THRESHOLD:
        return (
            get_model_name("BIG_MODEL", allow_placeholder),
            f"weak retrieval match (top_score={top_score} < {WEAK_SCORE_THRESHOLD})",
        )

    return get_model_name("SMALL_MODEL", allow_placeholder), "simple single-topic"


def load_country_config(country: str = "in") -> dict[str, Any]:
    """Load country settings from config/<country>.json."""
    path = os.path.join(CONFIG_DIR, f"{country}.json")
    if not os.path.exists(path):
        raise ValueError(f"Unsupported country '{country}': missing config '{path}'.")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def render_system_prompt(kb_text: str, country_cfg: dict[str, Any]) -> str:
    """Render the system prompt; identical to baseline.SYSTEM_PROMPT for India."""
    base_prompt = baseline.SYSTEM_PROMPT.format(kb=kb_text)
    prompt_note = (country_cfg.get("prompt_note") or "").strip()
    if not prompt_note:
        return base_prompt
    return f"{base_prompt}\n{prompt_note}\n"


def select_kb(
    question: str,
    use_retrieval: bool = True,
    kb_dir: str = "kb",
    allow_arabic: bool = False,
):
    """Return (kb_ids, kb_text, status, top_score) using BM25 or the full KB."""
    if use_retrieval:
        result = retrieval.retrieve(
            question, top_k=3, kb_dir=kb_dir, allow_arabic=allow_arabic
        )
        entries = result["entries"]
        status = result["status"]
        top_score = result["top_score"]
        if status == "no match":
            return (
                [],
                "No information was found in the knowledge base for this question.\n",
                "no match",
                top_score,
            )
        kb_ids = [entry["id"] for entry in entries]
        kb_text = "\n".join(entry["raw"] for entry in entries) + "\n"
        return kb_ids, kb_text, status, top_score

    if kb_dir == "kb":
        return ["ALL"], baseline.load_kb(), "all", None
    full_text = "\n".join(e["raw"] for e in retrieval.load_kb_entries(kb_dir)) + "\n"
    return ["ALL"], full_text, "all", None


def compute_prompt_hash(system_prompt: str) -> str:
    """Return a SHA-256 hex digest of the exact rendered system prompt."""
    return hashlib.sha256(system_prompt.encode("utf-8")).hexdigest()


def build_switches(
    use_retrieval: bool,
    use_skip: bool,
    use_routing: bool,
    use_cache: bool,
) -> dict[str, bool]:
    """Capture the active optimization flags for safe resume matching."""
    return {
        "retrieval": use_retrieval,
        "skip": use_skip,
        "routing": use_routing,
        "cache": use_cache,
    }


def load_saved_results(path: str = RESULTS_PATH) -> dict[str, dict[str, Any]]:
    """Load saved results keyed by question so matching runs can safely resume."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Could not read saved results in '{path}': invalid JSON. Use --fresh to overwrite."
        ) from exc

    if not isinstance(data, list):
        raise ValueError(
            f"Expected a JSON list in '{path}'. Use --fresh to overwrite."
        )
    return {
        item["question"]: item
        for item in data
        if isinstance(item, dict) and "question" in item
    }


def save_results(results: list[dict[str, Any]], path: str = RESULTS_PATH) -> None:
    """Write current results to disk using UTF-8."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)


def matches_saved_entry(
    saved: dict[str, Any],
    question: str,
    model: str,
    prompt_hash: str,
    switches: dict[str, bool],
    country: str,
) -> bool:
    """Return True only when every run condition matches the saved entry."""
    return (
        saved.get("question") == question
        and saved.get("model") == model
        and saved.get("prompt_hash") == prompt_hash
        and saved.get("switches") == switches
        and saved.get("country") == country
    )


def answer(
    question: str,
    use_retrieval: bool = True,
    use_skip: bool = True,
    use_routing: bool = True,
    use_cache: bool = True,
    cache: Optional[dict[str, dict[str, Any]]] = None,
    saved_results: Optional[dict[str, dict[str, Any]]] = None,
    country: str = "in",
) -> dict[str, Any]:
    """Answer one question with skip rules, cache, retrieval, routing, and safe resume."""
    # Start timer before routing, cache lookup, and retrieval.
    start = time.time()
    switches = build_switches(use_retrieval, use_skip, use_routing, use_cache)

    if use_skip:
        skip_reply = check_order_status(question)
        if skip_reply is not None:
            return {
                "question": question,
                "answer": skip_reply,
                "input_tokens": 0,
                "output_tokens": 0,
                "latency_s": round(time.time() - start, 2),
                "skipped_llm": True,
                "kb_ids": [],
                "retrieval_status": "skipped",
                "model": "none",
                "route_reason": "skipped LLM (order status)",
                "cache_hit": False,
                "prompt_hash": "",
                "switches": switches,
                "country": country,
                "reused": False,
            }

    cache_key = normalize_question(question)
    if use_cache and cache is not None and cache_key in cache:
        cached = cache[cache_key]
        return {
            "question": question,
            "answer": cached["answer"],
            "input_tokens": 0,
            "output_tokens": 0,
            "latency_s": round(time.time() - start, 4),
            "skipped_llm": False,
            "kb_ids": cached["kb_ids"],
            "retrieval_status": cached["retrieval_status"],
            "model": cached["model"],
            "route_reason": cached["route_reason"],
            "cache_hit": True,
            "prompt_hash": cached["prompt_hash"],
            "switches": switches,
            "country": country,
            "reused": False,
        }

    country_cfg = load_country_config(country)
    kb_ids, kb_text, status, top_score = select_kb(
        question,
        use_retrieval=use_retrieval,
        kb_dir=country_cfg["kb_dir"],
        allow_arabic=(country == "ae"),
    )
    system_prompt = render_system_prompt(kb_text, country_cfg)
    prompt_hash = compute_prompt_hash(system_prompt)
    model_name, route_reason = choose_model(
        question, status, top_score, use_routing=use_routing
    )

    if saved_results and question in saved_results:
        saved = saved_results[question]
        if matches_saved_entry(saved, question, model_name, prompt_hash, switches, country):
            reused = dict(saved)
            reused["reused"] = True
            if use_cache and cache is not None:
                cache[cache_key] = {
                    "answer": reused["answer"],
                    "kb_ids": reused["kb_ids"],
                    "retrieval_status": reused["retrieval_status"],
                    "model": reused["model"],
                    "route_reason": reused["route_reason"],
                    "prompt_hash": reused["prompt_hash"],
                }
            return reused

    text, tok_in, tok_out = baseline.call_llm(
        system_prompt,
        question,
        model=model_name,
    )
    # Read baseline.rate_limit_excluded_s at the time of use so we pick up the
    # updated wait counter from the most recent baseline.call_llm() call.
    latency_s = round(
        max(0.0, time.time() - start - baseline.rate_limit_excluded_s), 2
    )
    if use_cache and cache is not None:
        cache[cache_key] = {
            "answer": text,
            "kb_ids": kb_ids,
            "retrieval_status": status,
            "model": model_name,
            "route_reason": route_reason,
            "prompt_hash": prompt_hash,
        }

    return {
        "question": question,
        "answer": text,
        "input_tokens": tok_in,
        "output_tokens": tok_out,
        "latency_s": latency_s,
        "skipped_llm": False,
        "kb_ids": kb_ids,
        "retrieval_status": status,
        "model": model_name,
        "route_reason": route_reason,
        "cache_hit": False,
        "prompt_hash": prompt_hash,
        "switches": switches,
        "country": country,
        "reused": False,
    }


def dry_run(
    questions: list[str],
    use_retrieval: bool = True,
    use_skip: bool = True,
    use_routing: bool = True,
    country: str = "in",
) -> None:
    """Print routing, score, skip, and KB selections without API calls or keys."""
    country_cfg = load_country_config(country)
    for idx, question in enumerate(questions, start=1):
        skip_reply = check_order_status(question) if use_skip else None
        if skip_reply is not None:
            print(
                f"{idx:2d}. skip_llm=True  | status=skipped | top_score=n/a | "
                f"model=none | reason=skipped LLM (order status) | kb_ids=[] | {question}"
            )
        else:
            kb_ids, _, status, top_score = select_kb(
                question,
                use_retrieval=use_retrieval,
                kb_dir=country_cfg["kb_dir"],
                allow_arabic=(country == "ae"),
            )
            model_name, route_reason = choose_model(
                question,
                status,
                top_score,
                use_routing=use_routing,
                allow_placeholder=True,
            )
            score_text = "n/a" if top_score is None else f"{top_score:.2f}"
            print(
                f"{idx:2d}. skip_llm=False | status={status} | top_score={score_text} | "
                f"model={model_name} | reason={route_reason} | kb_ids={kb_ids} | {question}"
            )


def parse_args(argv=None):
    """Parse CLI switches so each optimization can be measured separately."""
    parser = argparse.ArgumentParser(description="Run improved Brew Buddy (Phase 3).")
    parser.add_argument(
        "--no-retrieval",
        action="store_true",
        help="Send the entire KB instead of top-3 BM25 retrieval.",
    )
    parser.add_argument(
        "--no-skip",
        action="store_true",
        help="Disable fixed order-status replies and send all queries to the LLM.",
    )
    parser.add_argument(
        "--no-routing",
        action="store_true",
        help="Disable model routing and always use BIG_MODEL.",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Disable in-memory response caching.",
    )
    parser.add_argument(
        "--country",
        choices=["in", "ae"],
        default="in",
        help="Country config to use ('in' default for India, 'ae' for Dubai/UAE).",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Ignore previously saved results and run every question from scratch.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show skip decisions, routing, and KB IDs without calling the API.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    args = parse_args(argv)
    use_retrieval = not args.no_retrieval
    use_skip = not args.no_skip
    use_routing = not args.no_routing
    use_cache = not args.no_cache
    country = args.country
    country_cfg = load_country_config(country)
    results_path = country_cfg.get("results_path", RESULTS_PATH)

    with open("eval/questions.txt", encoding="utf-8") as f:
        questions = [q.strip() for q in f if q.strip()]

    if args.dry_run:
        dry_run(
            questions,
            use_retrieval=use_retrieval,
            use_skip=use_skip,
            use_routing=use_routing,
            country=country,
        )
        return

    # Fresh in-memory cache so every run starts empty; optionally resume disk results.
    cache: dict[str, dict[str, Any]] = {}
    saved_results = {} if args.fresh else load_saved_results(results_path)
    results: list[dict[str, Any]] = []
    skipped_503: list[tuple[int, str]] = []

    for i, question in enumerate(questions):
        try:
            result = answer(
                question,
                use_retrieval=use_retrieval,
                use_skip=use_skip,
                use_routing=use_routing,
                use_cache=use_cache,
                cache=cache,
                saved_results=saved_results,
                country=country,
            )
        except baseline.DailyQuotaError as exc:
            print(
                f"Stopped early: {exc} Saved {len(results)} completed answers to {results_path}."
            )
            raise SystemExit(1) from exc
        except errors.APIError as exc:
            if exc.code == 503:
                print(f"{i + 1:2d}. skipped (503 unavailable): {question}")
                skipped_503.append((i + 1, question))
                continue
            raise

        results.append(result)
        # Save incrementally after every question so partial progress is never lost.
        save_results(results, results_path)
        print(
            f"{i + 1:2d}. model={result['model']} | reason={result['route_reason']} | "
            f"cache_hit={result['cache_hit']} | reused={result.get('reused', False)} | "
            f"skip_llm={result['skipped_llm']}"
        )
        # Pause only after real API calls (never after skips, cache hits, or reused entries).
        if (
            not result["skipped_llm"]
            and not result["cache_hit"]
            and not result.get("reused")
            and i < len(questions) - 1
        ):
            time.sleep(baseline.QUESTION_PAUSE_S)

    print(f"{len(results)} of {len(questions)} done")
    if skipped_503:
        print("Skipped due to persistent 503:")
        for q_num, q_text in skipped_503:
            print(f"  {q_num:2d}. {q_text}")


if __name__ == "__main__":
    main()
