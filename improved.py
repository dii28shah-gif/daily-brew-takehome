# improved.py: Phase 2 Brew Buddy with order-status skip rules and BM25 retrieval.
import argparse
import json
import re
import time

import baseline
import retrieval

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


def is_order_status_query(question):
    """Return True only for personal order-status or missing-delivery questions."""
    text = question.lower().strip()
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
    # Treat 4+ letter ALL-CAPS words (not common acronyms) as shouting.
    for word in re.findall(r"\b[A-Z]{4,}\b", question):
        if word not in {"BREW", "HTTP", "JSON"}:
            return True
    return False


def is_hinglish(question):
    """Return True when the message contains Hinglish vocabulary."""
    return bool(HINGLISH_CUES.search(question.lower()))


def build_order_status_reply(question):
    """Build a fixed handover reply (with apology and Hinglish matching when needed)."""
    upset = is_upset(question)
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


def select_kb(question, use_retrieval=True):
    """Return (kb_ids, kb_text, status) using top-3 BM25 or the full KB."""
    if use_retrieval:
        result = retrieval.retrieve(question, top_k=3)
        entries = result["entries"]
        status = result["status"]
        if status == "no match":
            return (
                [],
                "No information was found in the knowledge base for this question.\n",
                "no match",
            )
        kb_ids = [entry["id"] for entry in entries]
        kb_text = "\n".join(entry["raw"] for entry in entries) + "\n"
        return kb_ids, kb_text, status
    return ["ALL"], baseline.load_kb(), "all"


def answer(question, use_retrieval=True, use_skip=True):
    """Answer one question using optional order-status skip and BM25 retrieval."""
    # Start timer before routing and retrieval so latency_s includes both.
    start = time.time()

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
            }

    kb_ids, kb_text, status = select_kb(question, use_retrieval=use_retrieval)
    text, tok_in, tok_out = baseline.call_llm(
        baseline.SYSTEM_PROMPT.format(kb=kb_text),
        question,
    )
    # Read baseline.rate_limit_excluded_s at the time of use so we pick up the
    # updated wait counter from the most recent baseline.call_llm() call.
    latency_s = round(
        max(0.0, time.time() - start - baseline.rate_limit_excluded_s), 2
    )
    return {
        "question": question,
        "answer": text,
        "input_tokens": tok_in,
        "output_tokens": tok_out,
        "latency_s": latency_s,
        "skipped_llm": False,
        "kb_ids": kb_ids,
        "retrieval_status": status,
    }


def dry_run(questions, use_retrieval=True, use_skip=True):
    """Print skip decisions and selected KB IDs for each question without API calls."""
    for idx, question in enumerate(questions, start=1):
        skip_reply = check_order_status(question) if use_skip else None
        if skip_reply is not None:
            print(f"{idx:2d}. skip_llm=True  | status=skipped | kb_ids=[] | {question}")
        else:
            kb_ids, _, status = select_kb(question, use_retrieval=use_retrieval)
            print(
                f"{idx:2d}. skip_llm=False | status={status} | kb_ids={kb_ids} | {question}"
            )


def parse_args(argv=None):
    """Parse CLI switches so each Phase 2 optimization can be measured separately."""
    parser = argparse.ArgumentParser(description="Run improved Brew Buddy (Phase 2).")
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
        "--dry-run",
        action="store_true",
        help="Show skip decisions and selected KB IDs without calling the API.",
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    use_retrieval = not args.no_retrieval
    use_skip = not args.no_skip

    with open("eval/questions.txt", encoding="utf-8") as f:
        questions = [q.strip() for q in f if q.strip()]

    if args.dry_run:
        dry_run(questions, use_retrieval=use_retrieval, use_skip=use_skip)
        return

    results = []
    for i, question in enumerate(questions):
        result = answer(question, use_retrieval=use_retrieval, use_skip=use_skip)
        results.append(result)
        # Pause between LLM calls to respect free-tier rate limits (never after skips).
        if not result["skipped_llm"] and i < len(questions) - 1:
            time.sleep(baseline.QUESTION_PAUSE_S)

    with open("results_improved.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    print("done:", len(results), "questions")


if __name__ == "__main__":
    main()
