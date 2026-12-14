# AI Notes — Brew Buddy (Part B)

Notes on how AI coding tools were directed, checked, and corrected during this assignment.

---

## 3 Places Where the AI Got Something Wrong or Sub-Optimal (and How I Caught & Fixed It)

### 1. `"How do I make cold brew?"` missed `kb-002` and returned the instant coffee recipe
- **How I caught it:** When testing a live question (`"How do I make cold brew?"`), Brew Buddy missed the cold-brew recipe (`kb-002`) and returned the instant coffee recipe (`kb-006`).
- **Why it happened:** Plain word-level BM25 did not strip the brand name `"Daily Brew"` (making `"brew"` look like brand noise), did not map `"make"`/`"prepare"` to `"mix"`/`"brew"`, had only basic plural stripping without `-ing` handling, and did not treat `"cold brew"`, `"instant coffee"`, and `"coffee beans"` as distinct product phrases.
- **How we fixed it:**
  - Created 25 differently worded English/Hinglish cases in [tests/retrieval_cases.json](tests/retrieval_cases.json) across all 6 topics and measured **23/25** before changing code.
  - Updated [retrieval.py](retrieval.py) with general rules (filler + `"Daily Brew"` stripping, simple plural/`-ing` stemming, small synonym map, and `2.0x` preference for matching product phrases) — reaching **25/25** on those cases.
  - *Honest caveat:* Those 25 cases were written by the AI and used to improve the code, so `25/25` is not an independent accuracy score.

### 2. Zero-score `"no match"` queries filled the prompt with the first three KB entries
- **How I caught it:** Inspecting `--dry-run` output for off-topic (`"Who won the IPL final last year?"`) and unanswerable (`"Do you have an offline cafe in Mumbai..."`) questions showed every BM25 score was `0.0`, yet `bm25_search` fell back to returning the first three entries (`kb-001`, `kb-002`, `kb-003`).
- **Why it was sub-optimal:** Sending irrelevant KB entries wasted input tokens and risked confusing the model instead of cleanly telling it no KB match was found.
- **How we fixed it:** Updated [retrieval.py](retrieval.py) to return only positive-scoring entries (`[]` and `"status": "no match"` when all scores are `0`, while still keeping `kb-003` for medical questions), and updated [improved.py](improved.py) to inject `"No information was found in the knowledge base for this question."` so the bot offers the support team.

### 3. `improved.py` saved results only at the very end of the 15-question run
- **How I caught it:** Code review before running against free-tier Gemini API limits showed `results_improved.json` was written only once after all 15 questions completed.
- **Why it was sub-optimal:** Hit a daily-quota `429` or network error on question 10 and all 9 completed answers would be lost, forcing a full re-run that burns scarce API quota again.
- **How we fixed it:** Added incremental saving to `results_improved.json` after every question in [improved.py](improved.py), safe resume checking `(question, model, prompt_hash, switches, country)` with `--fresh` to override, and immediate `DailyQuotaError` stop-on-daily-429 detection in [baseline.py](baseline.py).

---

## 1 Decision I Made Against the AI's Suggestion (and Why)

- **Decision:** *(Write your own decision here — e.g., what you chose differently from the AI's suggestion, and why.)*
- **Why:** *(Explain your reasoning in your own words.)*
