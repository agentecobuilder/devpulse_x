"""Token-overlap relevance scoring for search result ranking."""

import re
from typing import FrozenSet, Optional, Set

STOPWORDS = frozenset({
    "the", "a", "an", "to", "for", "how", "is", "in", "of", "on",
    "and", "with", "from", "by", "at", "this", "that", "it", "my",
    "your", "i", "me", "we", "you", "what", "are", "do", "can",
    "its", "be", "or", "not", "no", "so", "if", "but", "about",
    "all", "just", "get", "has", "have", "was", "will",
})

SYNONYMS = {
    "js": {"javascript"}, "javascript": {"js"},
    "ts": {"typescript"}, "typescript": {"ts"},
    "ai": {"artificial", "intelligence"},
    "ml": {"machine", "learning"},
    "llm": {"language", "model"},
    "eval": {"evaluation", "evaluate"},
    "evaluation": {"eval"},
    "benchmark": {"bench"},
    "bench": {"benchmark"},
}

LOW_SIGNAL = frozenset({
    "best", "latest", "news", "review", "reviews", "tips",
    "guide", "tutorial", "opinion", "thoughts", "update",
    "vs", "versus", "compare", "comparison", "worth",
})

NOISE_WORDS = frozenset({
    "best", "top", "good", "great", "latest", "new", "news",
    "update", "updates", "trending", "popular",
    "practices", "features", "guide", "tutorial",
    "recommendations", "advice", "review", "reviews",
    "prompt", "prompts", "prompting", "techniques", "tips",
    "how", "what", "which", "who", "why", "when",
    "a", "an", "the", "is", "are", "for", "with", "of", "in", "on", "to",
    "using", "use", "tool", "tools",
})

PREFIXES = [
    "what are the best", "what is the best", "what are the latest",
    "what are people saying about", "what do people think about",
    "how do i use", "how to use", "how to",
    "what are", "what is", "tips for", "best practices for",
]


def tokenize(text: str) -> Set[str]:
    """Lowercase, strip punctuation, remove stopwords, expand synonyms."""
    words = re.sub(r"[^\w\s]", " ", text.lower()).split()
    tokens = {w for w in words if w not in STOPWORDS and len(w) > 1}
    expanded = set(tokens)
    for t in tokens:
        if t in SYNONYMS:
            expanded.update(SYNONYMS[t])
    return expanded


def extract_core_subject(topic: str) -> str:
    """Strip noise words and prefixes from a search query."""
    text = topic.lower().strip()
    if not text:
        return text
    for p in PREFIXES:
        if text.startswith(p + " "):
            text = text[len(p):].strip()
            break
    words = text.split()
    filtered = [w for w in words if w not in NOISE_WORDS]
    return " ".join(filtered).rstrip("?!.") if filtered else text.rstrip("?!.")


def token_overlap_relevance(query: str, text: str) -> float:
    """Compute relevance score between 0.0 and 1.0."""
    q_tokens = tokenize(query)
    t_tokens = tokenize(text)

    if not q_tokens:
        return 0.5

    overlap = q_tokens & t_tokens
    if not overlap:
        return 0.0

    informative = {t for t in q_tokens if t not in LOW_SIGNAL} or q_tokens
    coverage = len(overlap) / len(q_tokens)
    info_coverage = len(informative & t_tokens) / len(informative)
    precision = len(overlap) / min(len(t_tokens), len(q_tokens) + 4) if t_tokens else 0

    # Phrase bonus
    phrase_bonus = 0.0
    nq = " ".join(re.sub(r"[^\w\s]", " ", query.lower()).split())
    nt = " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())
    if nq and nq in nt:
        phrase_bonus = 0.12 if len(nq.split()) > 1 else 0.16

    base = 0.55 * (coverage ** 1.35) + 0.25 * info_coverage + 0.20 * precision

    if informative and not (informative & t_tokens):
        return round(min(0.24, base), 2)

    return round(min(1.0, base + phrase_bonus), 2)
