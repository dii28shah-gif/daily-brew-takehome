# baseline.py: the naive version. Sends the WHOLE knowledge base every time.
import glob, time, json, os
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

# Load environment variables from .env (GEMINI_API_KEY and BIG_MODEL).
load_dotenv()

# Retry and pacing settings for Gemini API rate limits (HTTP 429).
MAX_RETRIES = 3
RETRY_DELAY_S = 5.0
QUESTION_PAUSE_S = 2.0

# Tracks seconds spent in failed 429 attempts and rate-limit sleeps for the
# current question, so answer() can subtract them from latency_s.
rate_limit_excluded_s = 0.0


def load_kb():
    text = ""
    for path in sorted(glob.glob("kb/*")):
        text += open(path, encoding="utf-8").read() + "\n"
    return text


SYSTEM_PROMPT = """You are Brew Buddy, the friendly assistant for Daily Brew coffee.
Answer ONLY using the knowledge base below. If the answer is not in it, say you are not sure and offer to connect the customer to the support team.
Never give medical advice.

KNOWLEDGE BASE:
{kb}
"""


def call_llm(system, user):
    """Plug in your provider here (Claude, OpenAI, Gemini, Groq...).
    Must return: (answer_text, input_tokens, output_tokens).
    Most provider responses include token usage; use those numbers."""
    global rate_limit_excluded_s
    # Reset the excluded wait counter for every question.
    rate_limit_excluded_s = 0.0

    api_key = os.getenv("GEMINI_API_KEY")
    model_name = os.getenv("BIG_MODEL")
    if not api_key or not model_name:
        raise ValueError("Set GEMINI_API_KEY and BIG_MODEL in .env before running.")

    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        system_instruction=system,
        temperature=0,
    )

    for attempt in range(MAX_RETRIES + 1):
        attempt_start = time.time()
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=user,
                config=config,
            )
            answer_text = response.text or ""
            usage = response.usage_metadata
            tok_in = (usage.prompt_token_count or 0) if usage else 0
            # Include thinking tokens in output_tokens alongside candidate tokens.
            tok_out = (
                (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
                if usage
                else 0
            )
            return answer_text, tok_in, tok_out
        except errors.APIError as e:
            if e.code == 429 and attempt < MAX_RETRIES:
                # Wait with linear backoff, then exclude both the failed attempt and sleep.
                time.sleep(RETRY_DELAY_S * (attempt + 1))
                rate_limit_excluded_s += time.time() - attempt_start
                continue
            # Never save an error message as an answer; raise on non-429 or max retries.
            raise


def answer(question):
    kb = load_kb()
    start = time.time()
    text, tok_in, tok_out = call_llm(SYSTEM_PROMPT.format(kb=kb), question)
    return {"question": question, "answer": text,
            "input_tokens": tok_in, "output_tokens": tok_out,
            "latency_s": round(max(0.0, time.time() - start - rate_limit_excluded_s), 2)}


if __name__ == "__main__":
    questions = [q.strip() for q in open("eval/questions.txt", encoding="utf-8") if q.strip()]
    results = []
    for i, q in enumerate(questions):
        results.append(answer(q))
        # Pause between questions to avoid hitting free-tier per-minute rate limits.
        if i < len(questions) - 1:
            time.sleep(QUESTION_PAUSE_S)
    json.dump(results, open("results_baseline.json", "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print("done:", len(results), "questions")
