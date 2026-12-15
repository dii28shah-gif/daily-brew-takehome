# Brew Buddy — Daily Brew Customer Support Assistant (Part B)

Brew Buddy is the AI customer support assistant for **Daily Brew** (a D2C coffee brand). This repository optimizes Part B of the take-home assignment—reducing token cost and latency compared to the naive [baseline.py](baseline.py) while preserving answer quality and safety.

Live demo: https://daily-brew-takehome.onrender.com *(Note: on Render's free tier, the first load after idle may take about a minute while the server wakes up.)*

---

## Run in Under 5 Minutes

1. **Create `.env` from the template** and add your Gemini API key and model names (`BIG_MODEL`, `SMALL_MODEL`):
   ```bash
   cp .env.example .env
   ```
   *(Never commit `.env`.)*

2. **Install pinned dependencies:**
   ```bash
   python -m pip install -r requirements.txt
   ```

3. **Run unit tests (offline, zero API calls):**
   ```bash
   python -m unittest discover -s tests -v
   ```

4. **Preview retrieval, routing, and order-status skips without API calls:**
   ```bash
   python improved.py --dry-run
   ```

5. **Run evaluations (calls the Gemini API):**
   ```bash
   python baseline.py      # writes results_baseline.json
   python improved.py      # saves incrementally to results_improved.json
   ```

6. **Score answers and print the measurement report:**
   ```bash
   python scores.py        # refreshes eval/scores.csv (UTF-8 BOM for Excel) without erasing marks
   python report.py        # prints comparison table + INR cost formula
   ```
   Optional LLM judge (uses `SMALL_MODEL`, saved separately in `eval/judge_scores.csv`):
   ```bash
   python judge.py
   ```

7. **Launch the unified demo hub (Part A + Part B + Part C together):**
   ```bash
   python demo.py
   ```
   Open `http://127.0.0.1:8000` for links to `/brew-buddy/`, `/support/`, and `/product/`. Or run Part B standalone via `python app.py` (`http://127.0.0.1:8000`) — saved results load with zero API calls; clicking **Ask live** calls the API in memory without modifying `results_*.json` or `eval/scores.csv` (and is disabled when `PUBLIC_DEMO=1`).

---

## Live Demo

- **Live demo:** https://daily-brew-takehome.onrender.com *(first load after idle may take about a minute)*
- Routes served by [demo.py](demo.py):
  - `/` — Demo hub with links to all three modules
  - `/brew-buddy/` — Brew Buddy cafe-receipt comparison UI (Part B)
  - `/support/` — Support "Where is my order?" dashboard (Part C, SQLite rebuilt from CSVs at startup)
  - `/product/?product=classic` and `/product/?product=hazelnut` — Product page template & offer banner (Part A)
- **Run locally:**
  ```bash
  python demo.py
  ```
- **Render deployment:**
  - **Build Command:** `pip install -r requirements.txt`
  - **Start Command:** `uvicorn demo:app --host 0.0.0.0 --port $PORT`
  - **Environment Variable:** Set `PUBLIC_DEMO=1` on Render so **Ask live** is disabled on both the server and UI (no `GEMINI_API_KEY` or `.env` needed).

---

## Optimizations & Switchable Flags

Each cost-saving method in [improved.py](improved.py) can be switched off independently to measure its impact:

| Optimization | Why It Was Chosen | Flag to Disable |
|---|---|---|
| **BM25 Retrieval + Hinglish/Product Normalization** ([retrieval.py](retrieval.py)) | Sends only the top 3 relevant KB files instead of all 18 files every turn, cutting input tokens sharply while forcing `kb-003` for medical safety and marking zero-overlap queries `"no match"`. | `--no-retrieval` |
| **Rule-Based Order-Status Skip** ([improved.py](improved.py)) | Personal `"where is my order?"` queries only need an order number + handover to support, so returning a fixed reply (with apology/Hinglish/Arabic matching) costs `0` tokens and avoids an LLM call. Damaged/refund/cancel/general delivery questions still go to the LLM. | `--no-skip` |
| **Rule-Based Model Routing** ([improved.py](improved.py)) | Routes simple single-topic and `"no match"` fallback questions to `SMALL_MODEL`, reserving `BIG_MODEL` for medical safety, complaints, multi-part questions, and weak retrieval matches (`top_score < 2.0`). | `--no-routing` |
| **In-Memory Normalized Cache** ([improved.py](improved.py)) | Reuses answers within a run after lowercasing and stripping extra spaces/punctuation (`0` API tokens, no rate-limit pause). Never caches errors. | `--no-cache` |

Other useful flags:
- `--fresh`: Ignores prior `results_improved.json` instead of safely resuming.
- `--country in|ae`: Uses `config/in.json` (`kb/`, INR, default) or `config/ae.json` (`kb_ae/`, AED, English/Arabic).

---

## Results

### Cost Formula (from [config/prices.json](config/prices.json) & [report.py](report.py))
- Price source date: `2026-12-13` | `USD to INR`: `92.37` | `baseline_model`: `gemini-3.8-flash`
- Per answer:
  `answer_cost_inr = ((input_tokens / 1,000,000) * input_usd_per_1m + (output_tokens / 1,000,000) * output_usd_per_1m) * usd_to_inr`
- Skipped and cached answers cost `₹0`.
- Per 1,000 questions: `cost_per_1000_inr = (sum(answer_cost_inr) / 15) * 1000` (all 15 questions must be present; partial runs show `pending`).

### Table 1: Introductory `gemini-3.8-flash` Pricing (Valid Through 31 Dec 2026)
*(Rates: `gemini-3.8-flash` = `$0.75` input / `$3.75` output per 1M; `gemini-3.1-flash-lite` = `$0.25` input / `$1.50` output per 1M.)*

| Version | Avg input tokens | Avg output tokens | Est. cost per 1,000 questions (₹) | Avg latency (s) | Good answers (out of 15) |
|---|---:|---:|---:|---:|---:|
| Baseline | 1264.4 | 350.1 | 208.88 | 23.17 | pending (answers not scored yet) |
| Mine | 228.7 | 224.8 | 87.36 | 101.76 | pending (answers not scored yet) |

### Table 2: Standard `gemini-3.8-flash` Pricing (From 1 Jan 2027)
*(Note: `gemini-3.8-flash` rises to `$1.50` input / `$7.50` output per 1M tokens starting 1 Jan 2027; `gemini-3.1-flash-lite` stays `$0.25` / `$1.50`.)*

| Version | Avg input tokens | Avg output tokens | Est. cost per 1,000 questions (₹) | Avg latency (s) | Good answers (out of 15) |
|---|---:|---:|---:|---:|---:|
| Baseline | 1264.4 | 350.1 | 417.75 | 23.17 | pending (answers not scored yet) |
| Mine | 228.7 | 224.8 | 171.11 | 101.76 | pending (answers not scored yet) |

- **Cost saving:** Compared to `Baseline`, `Mine` cuts average input tokens from `1264.4` to `228.7` and reduces estimated cost per 1,000 questions by **58.2%** (`₹208.88` to `₹87.36`) at 2026 introductory rates and **59.0%** (`₹417.75` to `₹171.11`) at 2027 standard rates, though average latency in the saved run increased from `23.17s` to `101.76s`.
- **Answer quality:** `Good answers (out of 15)` is still `pending` for both `Baseline` and `Mine` because `eval/scores.csv` currently has blank `baseline_good` and `improved_good` marks, and 15 hand-marked questions is a small sample even once completed.

### Retrieval Case Check (Non-Independent Verification)
- On the 25 English/Hinglish cases in [tests/retrieval_cases.json](tests/retrieval_cases.json), top-3 hit rate went from **23/25 before** to **25/25 after** the general retrieval improvements in [retrieval.py](retrieval.py).
- **Important caveat:** These 25 cases were written by the AI and used directly to guide the retrieval fix, so `25/25` is a regression check—not an independent accuracy score.

---

## Multi-Country Support (Dubai / UAE)

Country settings live in JSON configs instead of duplicated code:
- India (default): [config/in.json](config/in.json) (`kb/`, INR, English/Hinglish, identical prompt to baseline).
- Dubai / UAE: [config/ae.json](config/ae.json) (`kb_ae/`, AED, English/Arabic). All entries in [kb_ae/](kb_ae/) are clearly labelled `[SAMPLE UAE KB]` with sample AED prices and Dubai delivery timelines, with no Indian rupee offers.

Run a dry-run for Dubai without API calls:
```bash
python improved.py --dry-run --country ae
```

---

## Limitations

- **Ungraded human scores:** All 15 `results_improved.json` answers are saved, while human marks (`baseline_good`, `improved_good`) in `eval/scores.csv` are still `pending`.
- **Keyword-based Arabic & Hinglish search:** Plain-Python BM25 relies on curated phrase/synonym maps (`HINGLISH_PHRASES`, `ARABIC_WORDS`); it does not stem Arabic prefixes/suffixes or handle unseen dialects, safely falling back to `"no match"` when unmapped.
- **In-memory cache only:** Response caching resets on every process run and requires exact normalized text matches (no semantic fuzzy matching).
- **Single-turn assistant:** No live order-database lookup or multi-turn conversation memory yet.

---

## What I Would Do Next With Another Week

1. Run the full `improved.py` evaluation, complete ablation runs (`--no-retrieval`, `--no-skip`, `--no-routing`, `--no-cache`), fill human scores in `eval/scores.csv`, and cross-check with `judge.py`.
2. Add an independent human-written retrieval evaluation set (covering Hinglish and Arabic phrasings) rather than relying on AI-authored cases.
3. Add lightweight semantic/embedding retrieval fallback for queries where BM25 scores low despite relevant KB entries, plus proper Arabic morphological normalization.
4. Connect the order-status handover directly to a read-only order lookup tool (with customer phone/order-ID verification) so Brew Buddy can answer real tracking queries without manual handoff.

---

## Part C — Support "Where is my order?" Tool (`support_tool/`)

An internal FastAPI + SQLite lookup dashboard built on `support_tool/orders.csv` (1,000 orders) and `support_tool/tickets.csv` (22 open tickets) with zero AI calls.

### How to Run Part C
```bash
python support_tool/app.py
```
Then open `http://127.0.0.1:8001` in your browser.

Run Part C tests:
```bash
python -m unittest discover -s support_tool -v
```

### `created_at` Assumption for Stuck Shipments
- `orders.csv` has a `created_at` column and no separate `shipped_at` timestamp.
- Therefore, an order is flagged as **stuck (> 7 days)** when `status == "shipped"` and `(now - created_at) > 7 days`.
- *Limitation:* Because dispatch happens 1–2 business days after order creation, `created_at` slightly overestimates transit age compared to a true `shipped_at` timestamp (an order that sat 2 days before dispatch is flagged after 5 days in transit).

### Would Search Stay Fast With 1 Lakh (100,000) Orders?
- **Yes.** Loading both CSVs into SQLite with `customer_phone` stored as `TEXT` and three B-tree indexes makes every lookup $O(\log N)$ instead of a full CSV/table scan:
  1. `order_id TEXT PRIMARY KEY` — unique index for instant `order_id = ?` lookups.
  2. `idx_orders_awb ON orders(awb)` — index for instant `awb = ?` lookups.
  3. `idx_orders_phone_created ON orders(customer_phone, created_at DESC)` — composite index that finds a customer's orders by phone and returns them already sorted newest-first without an extra sort pass.
- Verified with SQLite `EXPLAIN QUERY PLAN`: all three queries report `SEARCH orders USING ...` with zero table scans (`SCAN orders`).

---

## Part A — Product Page Template & Offer Banner (`product_page/`)

A plain HTML/CSS/JS product page template driven by JSON files (`products/classic.json`, `products/hazelnut.json`) and a date-gated offer banner (`banner.json`, inclusive India time `Asia/Kolkata`).

### How to Run Part A
Serve `product_page/` with Python's built-in static server (needed so `fetch()` can read the JSON files):
```bash
python -m http.server 8002 -d product_page
```
Then open:
- Classic: `http://127.0.0.1:8002/?product=classic`
- Hazelnut: `http://127.0.0.1:8002/?product=hazelnut`

### Safe Release Plan (Preview, Testing, Rollback)
- **Preview:** Deploy to a staging URL or hidden preview theme/branch first (not live traffic) and verify `?product=classic`, `?product=hazelnut`, and an invalid `?product=unknown` URL.
- **Testing:** Check layout at `375 px` width for zero horizontal scrolling, verify `banner.json` visibility for dates inside, on the boundary of, outside, and with invalid/missing dates, and confirm all text uses `textContent` with no console errors.
- **Rollback:** Keep the previous production HTML/JSON release tagged in Git or backed up as a published theme version—if anything breaks on live, re-publish the previous tag/theme immediately or set `banner.json` dates to a past range to hide a broken offer without touching code.


