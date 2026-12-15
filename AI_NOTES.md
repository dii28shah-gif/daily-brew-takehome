# AI Notes: Brew Buddy (Part B)

How I directed the AI coding tool (Antigravity) and checked its work.

---

## 3 places where the AI got something wrong or sub-optimal

### 1. "How do I make cold brew?" returned the instant coffee recipe
- **How I caught it:** I typed that question into Ask live. The answer explained instant coffee. The receipt showed the KB entries sent: `kb-006`, `kb-014`, `kb-012`. The cold brew recipe, `kb-002`, was missing.
- **Why it happened:** My search (BM25) scores keyword matches. "make" appears in the instant coffee entry, while `kb-002` says "mix". "Brew" also appears in the brand name "Daily Brew", so it didn't separate cold brew from other entries.
- **Fix (general, not one question):** I first had the AI write 25 differently worded English and Hinglish test cases (`tests/retrieval_cases.json`) and measured **23/25** before changing code. Then I had it add general rules in `retrieval.py`: ignore filler words and the brand name, handle simple plurals and "-ing", map synonyms (make/prepare/mix to brew), and treat "cold brew", "instant coffee" and "coffee beans" as product phrases. It now scores **25/25**, and `kb-002` ranks first for the original question.
- **Limitation:** the AI wrote those 25 cases and we used them to improve the code, so 25/25 is a regression check, not independent accuracy. Real customers may use other wording. Embeddings are my next step.
- **Check it without any API calls:** `python -m unittest discover -s tests -p "test_retrieval_cases.py" -v`

### 2. Questions with no match still got the first three KB entries
- **How I caught it:** In the `--dry-run` output, the off-topic question ("Who won the IPL final last year?") and the unanswerable one ("offline cafe in Mumbai") both showed `kb-001`, `kb-002`, `kb-003`. Every score was 0, so ties returned the first three entries.
- **Why it was wrong:** it wasted input tokens and gave the model irrelevant facts.
- **Fix:** I asked the AI to return no entries when every score is 0 (keeping `kb-003` for medical questions), and to tell the model that nothing was found so it offers the support team.

### 3. Results were saved only at the end, so a quota error lost answers
- **How I caught it:** my first real run of `improved.py` stopped on a daily quota error (the free tier allows 20 requests per day per model). Nothing had been saved, so the answer already completed was lost.
- **Why it was wrong:** on a free tier, re-running wastes the scarce quota.
- **Fix:** I asked for saving after every question, resuming only when question, model, prompt, switches and country all match, a `--fresh` flag, and an immediate stop on a daily quota error. The next run stopped cleanly with "Saved 3 completed answers" and later resumed from there.

### Smaller things I also caught
- **503 crash:** my first baseline run crashed when the model was busy (503). My instructions had only mentioned the 429 error. I had the retry handle both.
- **Retry waits:** I asked for doubling waits, but the AI wrote linear ones. I kept linear, since it is enough for this small script.

---

## 1 decision I made against the AI's suggestion

- **The AI's suggestion:** While my main `improved.py` run was unfinished and my daily API limit was almost used up, the AI advised me not to use "Ask live" with questions that call a model. Its idea was to keep the quota for the official run and only test a question that skips the model.
- **My decision:** I asked a real cold brew question in Ask live anyway.
- **Why:** The 15 test questions were written alongside the KB, so I wanted to check whether the bot worked on wording I had not planned for. I also wanted to see the cost on a real answer. The small model's call was cheap, and I accepted that it used a little of my free quota.
- **Result:** The answer explained instant coffee instead of cold brew, which exposed the retrieval bug in Mistake 1. I would not have found it from the 15 questions alone. I then fixed it generally and measured the result.
- **Trade-off:** I used some quota, which made it harder to finish the improved run in one day.