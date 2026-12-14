# Brew Buddy — Daily Brew Customer Support Assistant (Part B)

Brew Buddy is the AI customer support assistant for **Daily Brew** (a D2C coffee brand). This repository optimizes Part B of the take-home assignment—reducing token cost and latency compared to the naive [baseline.py](baseline.py) while preserving answer quality and safety.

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

7. **Launch the cafe-receipt comparison web UI (`127.0.0.1` only):**
   ```bash
   python app.py
   ```
   Open `http://127.0.0.1:8000`. Saved results load with zero API calls; clicking **Ask live** calls the API in memory without modifying `results_*.json` or `eval/scores.csv`.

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
| Baseline | 1264.4 | 350.1 | 208.88 | 23.17 | pending |
| Improved | pending | pending | pending | pending | pending |

### Table 2: Standard `gemini-3.8-flash` Pricing (From 1 Jan 2027)
*(Note: `gemini-3.8-flash` rises to `$1.50` input / `$7.50` output per 1M tokens starting 1 Jan 2027; `gemini-3.1-flash-lite` stays `$0.25` / `$1.50`.)*

| Version | Avg input tokens | Avg output tokens | Est. cost per 1,000 questions (₹) | Avg latency (s) | Good answers (out of 15) |
|---|---:|---:|---:|---:|---:|
| Baseline | 1264.4 | 350.1 | 417.75 | 23.17 | pending |
| Improved | pending | pending | pending | pending | pending |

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

- **Unmeasured improved run & human scores:** `results_improved.json` and human marks in `eval/scores.csv` are currently `pending` due to API quota limits.
- **Keyword-based Arabic & Hinglish search:** Plain-Python BM25 relies on curated phrase/synonym maps (`HINGLISH_PHRASES`, `ARABIC_WORDS`); it does not stem Arabic prefixes/suffixes or handle unseen dialects, safely falling back to `"no match"` when unmapped.
- **In-memory cache only:** Response caching resets on every process run and requires exact normalized text matches (no semantic fuzzy matching).
- **Single-turn assistant:** No live order-database lookup or multi-turn conversation memory yet.

---

## What I Would Do Next With Another Week

1. Run the full `improved.py` evaluation, complete ablation runs (`--no-retrieval`, `--no-skip`, `--no-routing`, `--no-cache`), fill human scores in `eval/scores.csv`, and cross-check with `judge.py`.
2. Add an independent human-written retrieval evaluation set (covering Hinglish and Arabic phrasings) rather than relying on AI-authored cases.
3. Add lightweight semantic/embedding retrieval fallback for queries where BM25 scores low despite relevant KB entries, plus proper Arabic morphological normalization.
4. Connect the order-status handover directly to a read-only order lookup tool (with customer phone/order-ID verification) so Brew Buddy can answer real tracking queries without manual handoff.
