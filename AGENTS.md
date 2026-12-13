# AGENTS.md — Brew Buddy (Part B)

Instructions and context for AI coding tools working on this repository.

## Project Goal
Build and optimize **Brew Buddy**, the customer support AI assistant for **Daily Brew** (a D2C coffee brand), for **Part B** of the take-home assignment. Every optimization must be measured against the naive `baseline.py` on cost, latency, token usage, and answer quality.

## Full Roadmap (Build Up to Phase 3 Now)
- **Phase 1:** Project setup, knowledge base (`kb/`), test questions (`eval/`), and naive `baseline.py`.
- **Phase 2:** Retrieval (BM25 + Hinglish handling) and fixed rule-based reply for order-status queries (skipping the LLM).
- **Phase 3 (Current):** Model routing (rule-based `SMALL_MODEL` vs `BIG_MODEL`) and in-memory response caching.
- **Phase 4:** Custom web frontend (FastAPI backend + plain HTML/CSS/JS).
- **Phase 5:** Measurement comparison table, LLM-as-a-judge scoring, Dubai multi-country config, and final `README.md`.

Each cost-saving method added in later phases must be **switchable on/off** (via flags/config) so its impact can be measured separately.

## Repository Structure (Phase 1)
- `AGENTS.md` — Project instructions, roadmap, conventions, and rules.
- `.env` — Local secrets (`GEMINI_API_KEY`, `BIG_MODEL`, `SMALL_MODEL`). Never read, print, or commit.
- `.env.example` — Template showing required environment variables.
- `.gitignore` — Excludes `.env`, `docs/*.pdf`, caches, and virtualenvs.
- `requirements.txt` — Python dependencies.
- `kb/` — Knowledge base text files (`kb-001.txt` to `kb-018.txt`), flat folder with no subfolders.
- `eval/questions.txt` — 15 evaluation questions (one per line).
- `eval/expected.md` — 15 expected-answer guidelines (one line each, matching `questions.txt` order).
- `ai-logs/` — Saved AI coding session logs/transcripts.
- `list_models.py` — Helper script to list Gemini models available to your API key.
- `baseline.py` — Naive baseline script from the assignment starter code.
- `retrieval.py` — Plain-Python BM25 search with Hinglish query expansion and medical safety override (Phase 2).
- `improved.py` — Assistant with order-status skip rules, BM25 retrieval, model routing, in-memory cache, switchable flags (`--no-retrieval`, `--no-skip`, `--no-routing`, `--no-cache`), and `--dry-run`.
- `tests/` — Automated unit tests (no live API calls).

## Coding Conventions
- Write **simple, small, well-commented Python** so a student can explain every single line in a live interview.
- Avoid unnecessary abstractions, heavy frameworks, or clever one-liners.
- Keep functions short and single-purpose with plain English comments explaining *why*.
- Do not modify or contradict the 5 original KB entries (`kb-001` to `kb-005`).

## How to Run (Phase 1)
1. Copy `.env.example` to `.env` and fill in `GEMINI_API_KEY`, `BIG_MODEL`, and `SMALL_MODEL`.
2. Install dependencies:
   ```bash
   python -m pip install -r requirements.txt
   ```
3. Run the baseline evaluation:
   ```bash
   python baseline.py
   ```
   This writes `results_baseline.json`.

## What NOT to Do (Strict Rules)
- **Never** read, print, log, or commit `.env` or any API key.
- **Never** invent benchmark numbers, token counts, latencies, evaluation scores, or fake AI mistakes.
- **Never** modify `baseline.py` beyond what is needed to wire up the Gemini API and exclude rate-limit waiting from latency (ask before changing anything outside `call_llm`).
- **Never** build Phase 4–5 features ahead of schedule.
- **Never** give medical advice in prompts or KB entries; pregnancy, heart conditions, and medication questions must always direct the customer to consult a doctor.
- **Always** ask the user when requirements or changes outside scope are unclear.
