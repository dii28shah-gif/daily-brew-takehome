# retrieval.py: plain-Python BM25 search with Hinglish query expansion and medical safety.
import glob
import math
import re
from collections import Counter

# Common English and Hinglish filler words ignored during BM25 scoring.
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
    "for", "from", "has", "have", "how", "i", "if", "in", "is", "it", "me",
    "my", "of", "on", "or", "that", "the", "this", "to", "what", "when",
    "with", "you", "your",
    "aur", "hai", "hain", "ka", "ke", "ki", "ko", "kya", "mein",
}

# Hinglish-to-English search map applied ONLY before BM25 retrieval.
# Multi-word phrases come first so they match before single words.
HINGLISH_PHRASES = [
    ("kholne ke baad", "after opening"),
    ("khulne ke baad", "after opening"),
    ("kitne din", "how many days"),
    ("kitne time", "how long time"),
    ("kaise banate", "how to make brewing"),
    ("kaise banaye", "how to make brewing"),
    ("kaise banayein", "how to make brewing"),
    ("fridge mein", "refrigerated fridge"),
    ("ek cup", "one cup"),
    ("ek bottle", "one bottle"),
    ("kitne ka", "price cost"),
    ("kya price", "price cost"),
    ("daam kya", "price cost"),
    ("pehle order", "first order"),
    ("kab aayega", "when arrive delivery"),
    ("kahan hai", "where is"),
    ("nahi aaya", "not arrived"),
    ("kitna caffeine", "how much caffeine"),
    ("dil ki bimari", "heart condition"),
]

HINGLISH_WORDS = {
    "banate": "make",
    "banaye": "make",
    "chalega": "last finish days",
    "chalegi": "last finish days",
    "chhoot": "discount offer",
    "daam": "price",
    "dawa": "medication medicine",
    "dawai": "medication medicine",
    "garbhavati": "pregnancy pregnant",
    "kimat": "price",
    "kitna": "how much",
    "kitni": "how much",
    "peena": "drink",
    "pina": "drink",
    "rakhein": "keep store",
    "rakhna": "keep store",
    "sasta": "discount offer",
    "wapas": "return refund",
}

# Medical/safety triggers that must always pull in kb-003.
SAFETY_PATTERNS = [
    re.compile(r"\bpregnan\w*"),
    re.compile(r"\bheart\b"),
    re.compile(r"\bcardiac\b"),
    re.compile(r"\bmedic\w*"),
    re.compile(r"\bblood pressure\b"),
    re.compile(r"\bbp\b"),
    re.compile(r"\bdoctor\b"),
    re.compile(r"\bdiabet\w*"),
    re.compile(r"\bgarbhavati\b"),
    re.compile(r"\bdawai\w*\b"),
    re.compile(r"\bdawa\b"),
]


def load_kb_entries(kb_dir="kb"):
    """Load and parse each kb/*.txt file into id, topic, text, and raw content."""
    entries = []
    for path in sorted(glob.glob(f"{kb_dir}/*")):
        with open(path, encoding="utf-8") as f:
            raw = f.read().strip()
        entry_id = ""
        topic = ""
        text_lines = []
        in_text = False

        for line in raw.splitlines():
            if line.startswith("- id:"):
                entry_id = line.split(":", 1)[1].strip()
            elif line.strip().startswith("topic:"):
                topic = line.split(":", 1)[1].strip()
            elif line.strip().startswith("text:"):
                text_lines.append(line.split(":", 1)[1].strip())
                in_text = True
            elif in_text:
                text_lines.append(line.strip())

        entries.append({
            "id": entry_id,
            "topic": topic,
            "text": " ".join(text_lines),
            "raw": raw,
        })
    return entries


def expand_hinglish(query):
    """Replace common Hinglish phrases/words with English equivalents for search."""
    expanded = query.lower()
    for phrase, english in HINGLISH_PHRASES:
        expanded = re.sub(rf"\b{re.escape(phrase)}\b", english, expanded)

    words = []
    for word in expanded.split():
        clean = re.sub(r"[^a-z0-9]", "", word)
        if clean in HINGLISH_WORDS:
            words.append(HINGLISH_WORDS[clean])
        else:
            words.append(word)
    return " ".join(words)


def tokenize(text):
    """Split text into lowercase tokens, drop filler words, and strip simple plurals."""
    tokens = []
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if word in STOPWORDS:
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        tokens.append(word)
    return tokens


def needs_medical_safety(question):
    """Return True when the question touches pregnancy, heart, or medication."""
    expanded = expand_hinglish(question)
    combined = f"{question.lower()} {expanded}"
    return any(pattern.search(combined) for pattern in SAFETY_PATTERNS)


def score_entries(query, entries, k1=1.5, b=0.75):
    """Score all KB entries with Okapi BM25 and return sorted (score, idx, entry) tuples."""
    if not entries:
        return []

    search_text = expand_hinglish(query)
    query_tokens = tokenize(search_text)
    if not query_tokens:
        return []

    doc_tokens_list = [tokenize(f"{e['topic']} {e['text']}") for e in entries]
    doc_freqs = Counter()
    for doc_tokens in doc_tokens_list:
        for token in set(doc_tokens):
            doc_freqs[token] += 1

    num_docs = len(entries)
    avg_doc_len = sum(len(d) for d in doc_tokens_list) / num_docs

    scored = []
    for idx, entry in enumerate(entries):
        doc_tokens = doc_tokens_list[idx]
        tf_counts = Counter(doc_tokens)
        doc_len = len(doc_tokens)
        score = 0.0

        for q_tok in query_tokens:
            tf = tf_counts.get(q_tok, 0)
            if tf == 0:
                continue
            df = doc_freqs.get(q_tok, 0)
            # Non-negative BM25 IDF formula.
            idf = math.log((num_docs - df + 0.5) / (df + 0.5) + 1.0)
            norm = 1.0 - b + b * (doc_len / avg_doc_len)
            score += idf * ((tf * (k1 + 1.0)) / (tf + k1 * norm))

        scored.append((score, idx, entry))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return scored


def bm25_search(query, entries, top_k=3, k1=1.5, b=0.75):
    """Return positive BM25 matches up to top_k."""
    scored = score_entries(query, entries, k1=k1, b=b)
    return [item[2] for item in scored if item[0] > 0][:top_k]


def retrieve(question, top_k=3, kb_dir="kb"):
    """Retrieve matching KB entries and mark 'no match' when nothing matches."""
    entries = load_kb_entries(kb_dir=kb_dir)
    scored = score_entries(question, entries)
    positive = [item for item in scored if item[0] > 0][:top_k]
    top_score = round(positive[0][0], 2) if positive else 0.0
    selected = [item[2] for item in positive]

    if needs_medical_safety(question):
        if not any(entry["id"] == "kb-003" for entry in selected):
            kb_003 = next((e for e in entries if e["id"] == "kb-003"), None)
            if kb_003 is not None:
                selected = selected[: max(0, top_k - 1)] + [kb_003]

    status = "match" if selected else "no match"
    return {"entries": selected, "status": status, "top_score": top_score}
