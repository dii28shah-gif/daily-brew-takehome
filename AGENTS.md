# AGENTS.md — Brew Buddy (Part B)

Instructions and context for AI coding tools working on this repository.

## Project Goal
Build and optimize **Brew Buddy**, the customer support AI assistant for **Daily Brew** (a D2C coffee brand), for **Part B**, and the internal **"Where is my order?"** lookup tool for **Part C** (`support_tool/`). Part A is out of scope unless explicitly requested.

## Roadmap Status (Part B Complete)
- **Phase 1 (Done):** Project setup, knowledge base (`kb/`), test questions (`eval/`), and `baseline.py`.
- **Phase 2 (Done):** Retrieval (`retrieval.py` BM25 + Hinglish/product-phrase handling) and fixed rule-based reply for order-status queries (`improved.py`).
- **Phase 3 (Done):** Rule-based model routing (`SMALL_MODEL` vs `BIG_MODEL`) and in-memory response caching.
- **Phase 4 (Done):** Custom FastAPI + plain HTML/CSS/JS cafe-receipt frontend (`app.py`, `static/`).
- **Phase 5 (Done):** Safe incremental runs (`--fresh`, daily-quota stop), `config/prices.json`, `report.py`, `scores.py` (`eval/scores.csv`), `judge.py`, Dubai config (`config/ae.json`, `kb_ae/`), `README.md`, and `AI_NOTES.md`.

Each cost-saving method in `improved.py` is switchable on/off (`--no-retrieval`, `--no-skip`, `--no-routing`, `--no-cache`) so its impact can be measured separately.

## Repository Structure
- `AGENTS.md` — Project instructions, roadmap, conventions, and strict rules.
- `README.md` — Setup (<5 min), optimization switches, results tables, limitations, and next steps.
- `AI_NOTES.md` — Documented AI mistakes caught/fixed and personal design decision.
- `.env` — Local secrets (`GEMINI_API_KEY`, `BIG_MODEL`, `SMALL_MODEL`). Never read, print, or commit.
- `.env.example` — Template showing required environment variables.
- `.gitignore` — Excludes `.env`, `docs/*.pdf`, caches, and virtualenvs.
- `requirements.txt` — Pinned Python dependencies.
- `kb/` — India knowledge base (`kb-001.txt` to `kb-018.txt`), flat folder with no subfolders.
- `kb_ae/` — Dubai/UAE sample knowledge base (`kb-ae-001.txt` to `kb-ae-008.txt`), clearly labelled `[SAMPLE UAE KB]`.
- `config/` — `prices.json` (token prices & INR FX), `in.json` (default India config), `ae.json` (Dubai config).
- `eval/` — `questions.txt` (15 questions), `expected.md` (15 expected lines), `scores.csv` (human scoring sheet, UTF-8 BOM).
- `ai-logs/` — Saved AI coding session logs/transcripts.
- `list_models.py` — Helper script to list Gemini models available to your API key.
- `baseline.py` — Naive baseline script from starter code (with Gemini API, `model` override, 429/503 retries, `DailyQuotaError`, latency excluding waits).
- `retrieval.py` — Plain-Python BM25 search with filler/brand removal, stemming, synonyms, product phrases, Hinglish/Arabic expansion, `"no match"` handling, and medical safety override.
- `improved.py` — Optimized assistant with order-status skip rules, BM25 retrieval, model routing, in-memory cache, incremental save/resume (`--fresh`), `--country`, switchable flags, and `--dry-run`.
- `scores.py` — Syncs `eval/scores.csv` without overwriting existing human marks.
- `report.py` — Computes per-model INR cost, token averages, latency, and quality table (showing `"pending"` for incomplete data).
- `judge.py` — Optional LLM-as-a-judge (`SMALL_MODEL`), saving separately to `eval/judge_scores.csv`.
- `app.py` & `static/` — FastAPI + plain HTML/CSS/JS cafe-receipt comparison UI (`127.0.0.1` only, `textContent` only, live API called only on **"Ask live"** unless `PUBLIC_DEMO=1`).
- `demo.py` — Unified FastAPI demo hub mounting `/brew-buddy`, `/support`, and `/product`, rebuilding `support.db` on startup.
- `tests/` — Automated offline unit tests for Part B (all model calls mocked; zero API calls).
- `support_tool/` — Part C internal support lookup tool (`orders.csv`, `tickets.csv`, `db.py` SQLite loader/indexes, `app.py` FastAPI, `index.html`, `test_support_tool.py`).
- `product_page/` — Part A JSON-driven product page template and offer banner (`index.html`, `style.css`, `app.js`, `banner.json`, `products/`).

## Coding Conventions
- Write **simple, small, well-commented Python** with type hints and UTF-8 everywhere so a student can explain every line in a live interview.
- Avoid unnecessary abstractions, heavy frameworks, or duplicated logic.
- Keep `config/in.json` as the default so India prompts, routing, and KB selection stay unchanged.
- Do not modify or contradict the 5 original KB entries (`kb-001` to `kb-005`).

## How to Run
1. Copy `.env.example` to `.env` and fill in `GEMINI_API_KEY`, `BIG_MODEL`, and `SMALL_MODEL`.
2. Install pinned dependencies: `python -m pip install -r requirements.txt`
3. Run offline tests: `python -m unittest discover -s tests -v`
4. Preview routing/retrieval without API calls: `python improved.py --dry-run`
5. Run baseline & improved evaluations: `python baseline.py` and `python improved.py`
6. Sync scores & print report: `python scores.py` and `python report.py`
7. Start the local receipt UI (Part B): `python app.py` (open `http://127.0.0.1:8000`)
8. Run Part C tests & start the Part C support tool:
   `python -m unittest discover -s support_tool -v` and `python support_tool/app.py` (open `http://127.0.0.1:8001`)
9. Start the unified demo app: `python demo.py` (open `http://127.0.0.1:8000`)

## What NOT to Do (Strict Rules)
- **Never** read, print, log, or commit `.env` or any API key.
- **Never** invent benchmark numbers, token counts, latencies, evaluation scores, prices, or fake AI mistakes.
- **Never** modify `baseline.py` behavior or overwrite `results_baseline.json` / human marks in `eval/scores.csv`.
- **Never** start Part A features unless asked; keep Part B and Part C cleanly separated (`support_tool/` for Part C).
- **Never** give medical advice in prompts or KB entries; pregnancy, heart conditions, and medication questions must always direct the customer to consult a doctor.
- **Always** ask the user when requirements or changes outside scope are unclear.
