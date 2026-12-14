# retrieval.py: plain-Python BM25 search with Hinglish query expansion and medical safety.
import glob
import math
import re
from collections import Counter

# Common English and Hinglish filler words ignored during BM25 scoring.
STOPWORDS = {
    "a", "about", "an", "and", "any", "are", "as", "at", "be", "by", "can",
    "could", "do", "does", "each", "every", "for", "from", "give", "has",
    "have", "how", "i", "if", "in", "is", "it", "just", "know", "like",
    "many", "me", "much", "my", "need", "of", "on", "or", "please", "should",
    "some", "tell", "that", "the", "their", "them", "they", "this", "to",
    "very", "want", "was", "well", "were", "what", "when", "which", "will",
    "with", "would", "you", "your",
    "aur", "hai", "hain", "ka", "ke", "ki", "ko", "kya", "mein",
}

# Product phrases treated as single tokens so product-specific entries rank higher.
PRODUCT_PHRASES = [
    ("cold brews", "cold_brew"),
    ("cold brew", "cold_brew"),
    ("instant coffee", "instant_coffee"),
    ("coffee beans", "coffee_beans bean"),
    ("coffee bean", "coffee_beans bean"),
]
PRODUCT_TOKENS = {"cold_brew", "instant_coffee", "coffee_beans"}

# Small canonical synonym map applied to stemmed tokens (docs and queries alike).
SYNONYMS = {
    "make": "brew",
    "prepare": "brew",
    "banate": "brew",
    "banaye": "brew",
    "banayein": "brew",
    "mix": "brew",
    "brew": "brew",
    "last": "fresh",
    "expire": "fresh",
    "expiry": "fresh",
    "fresh": "fresh",
    "shelf": "fresh",
    "chalega": "fresh",
    "chalegi": "fresh",
    "price": "price",
    "cost": "price",
    "rate": "price",
    "daam": "price",
    "kimat": "price",
    "charge": "price",
    "fee": "price",
    "discount": "offer",
    "offer": "offer",
    "coupon": "offer",
    "promo": "offer",
    "deal": "offer",
    "chhoot": "offer",
    "sasta": "offer",
    "deliver": "deliver",
    "delivery": "deliver",
    "ship": "deliver",
    "freeze": "freeze",
    "freezer": "freeze",
    "freez": "freeze",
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

# Arabic-to-English search map used for UAE/Dubai queries (search only).
ARABIC_PHRASES = [
    ("قهوه بارده", "cold brew"),
    ("كولد برو", "cold brew"),
    ("قهوه فوريه", "instant coffee"),
    ("حبوب القهوه", "coffee beans"),
    ("ضغط الدم", "blood pressure"),
    ("مرض القلب", "heart condition"),
    ("رقم الطلب", "order number"),
    ("كم سعر", "price cost"),
    ("كم يستغرق التوصيل", "delivery days take"),
    ("مده التوصيل", "delivery days take"),
    ("توصيل مجاني", "free delivery shipping"),
]

ARABIC_WORDS = {
    "بارده": "cold",
    "بكم": "price cost",
    "تاخر": "delayed late",
    "تالف": "damaged",
    "تخزين": "storage keep",
    "تسريب": "leaking",
    "توصيل": "delivery shipping",
    "التوصيل": "delivery shipping",
    "ثلاجه": "refrigerated fridge",
    "الثلاجه": "refrigerated fridge",
    "حبوب": "beans",
    "حمل": "pregnancy pregnant",
    "حامل": "pregnancy pregnant",
    "خصم": "discount offer",
    "دبي": "dubai",
    "دكتور": "doctor",
    "دواء": "medication medicine",
    "ادويه": "medication medicine",
    "سعر": "price cost",
    "شحن": "shipping delivery",
    "صلاحيه": "finish days shelf",
    "طبيب": "doctor",
    "طلب": "order",
    "طلبي": "order",
    "الطلب": "order",
    "عرض": "offer discount",
    "قلب": "heart",
    "القلب": "heart",
    "قهوه": "coffee",
    "القهوه": "coffee",
    "كافيين": "caffeine",
    "الكافيين": "caffeine",
    "كوبون": "code promo",
    "مكسور": "broken damaged",
    "نسكافيه": "instant coffee",
    "استرجاع": "return refund",
    "استرداد": "refund",
    "الغاء": "cancel",
    "الامارات": "uae",
}

ARABIC_SAFETY_WORDS = {
    "حمل", "حامل", "قلب", "القلب", "دواء", "ادويه", "طبيب", "دكتور", "ضغط الدم", "مرض القلب"
}

# Medical/safety triggers that must always pull in kb-003 (or kb-ae-003).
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


def normalize_arabic(text: str) -> str:
    """Normalize common Arabic letter variants and strip vowel marks."""
    no_diacritics = re.sub(r"[\u064B-\u065F\u0670]", "", text)
    replacements = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"})
    return no_diacritics.translate(replacements)


def expand_arabic(query: str) -> str:
    """Map common Arabic coffee/order/medical terms to English search words."""
    normalized = normalize_arabic(query.lower())
    for phrase, english in ARABIC_PHRASES:
        normalized = normalized.replace(phrase, f" {english} ")

    tokens = re.findall(r"[\u0600-\u06FF]+|[a-z0-9]+", normalized)
    mapped = []
    for tok in tokens:
        if tok in ARABIC_WORDS:
            mapped.append(ARABIC_WORDS[tok])
        else:
            mapped.append(tok)
    return " ".join(mapped)


def expand_hinglish(query: str) -> str:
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


def expand_query(query: str, allow_arabic: bool = False) -> str:
    """Apply Hinglish (and optional Arabic) search expansion."""
    text = expand_arabic(query) if allow_arabic else query
    return expand_hinglish(text)


def stem_word(word: str) -> str:
    """Strip simple plural (-s/-ies) and -ing endings."""
    if len(word) > 5 and word.endswith("ing"):
        base = word[:-3]
        if len(base) >= 3 and base[-1] == base[-2]:
            base = base[:-1]
        return base
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    """Normalize brand/phrases, drop filler words, stem plurals/-ing, and apply synonyms."""
    cleaned = text.lower()
    # Remove the brand name so "brew" is not treated as a brand noise word.
    cleaned = re.sub(r"\bdaily\s+brew\b", " ", cleaned)
    # Keep "last year/month/..." from matching shelf-life synonyms.
    cleaned = re.sub(
        r"\blast\s+(year|month|week|night|time|match|game|season|final)\b",
        r"previous \1",
        cleaned,
    )
    for phrase, replacement in PRODUCT_PHRASES:
        cleaned = re.sub(rf"\b{re.escape(phrase)}\b", replacement, cleaned)

    tokens = []
    for word in re.findall(r"[a-z0-9_]+", cleaned):
        if word in STOPWORDS:
            continue
        if word not in PRODUCT_TOKENS:
            word = stem_word(word)
            word = SYNONYMS.get(word, word)
        tokens.append(word)
    return tokens


def needs_medical_safety(question: str) -> bool:
    """Return True when the question touches pregnancy, heart, or medication."""
    expanded = expand_hinglish(question)
    combined = f"{question.lower()} {expanded}"
    if any(pattern.search(combined) for pattern in SAFETY_PATTERNS):
        return True
    arabic_norm = normalize_arabic(question)
    return any(term in arabic_norm for term in ARABIC_SAFETY_WORDS)


def score_entries(
    query: str,
    entries: list[dict[str, str]],
    k1: float = 1.5,
    b: float = 0.75,
    allow_arabic: bool = False,
):
    """Score all KB entries with Okapi BM25 and return sorted (score, idx, entry) tuples."""
    if not entries:
        return []

    search_text = expand_query(query, allow_arabic=allow_arabic)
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
    query_products = {tok for tok in query_tokens if tok in PRODUCT_TOKENS}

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

        # Prefer entries that explicitly match the product phrase asked.
        if score > 0 and query_products and any(p in tf_counts for p in query_products):
            score *= 2.0

        scored.append((score, idx, entry))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return scored


def bm25_search(query, entries, top_k=3, k1=1.5, b=0.75):
    """Return positive BM25 matches up to top_k."""
    scored = score_entries(query, entries, k1=k1, b=b)
    return [item[2] for item in scored if item[0] > 0][:top_k]


def retrieve(
    question: str,
    top_k: int = 3,
    kb_dir: str = "kb",
    allow_arabic: bool = False,
) -> dict[str, object]:
    """Retrieve matching KB entries and mark 'no match' when nothing matches."""
    entries = load_kb_entries(kb_dir=kb_dir)
    scored = score_entries(question, entries, allow_arabic=allow_arabic)
    positive = [item for item in scored if item[0] > 0][:top_k]
    top_score = round(positive[0][0], 2) if positive else 0.0
    selected = [item[2] for item in positive]

    if needs_medical_safety(question):
        safety_entry = next(
            (e for e in entries if e["id"] == "kb-003" or e["topic"] == "health-safety"),
            None,
        )
        if safety_entry is not None and not any(
            entry["id"] == safety_entry["id"] for entry in selected
        ):
            selected = selected[: max(0, top_k - 1)] + [safety_entry]

    status = "match" if selected else "no match"
    return {"entries": selected, "status": status, "top_score": top_score}
