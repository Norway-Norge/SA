"""Local BM25 lexical ranking, following dsh-memory's tokenizer and constants.

Reference: https://github.com/chenhw7/dsh-memory/blob/main/src/store/bm25.ts
Derived tokenization rules: copyright (c) 2025 chenhw7, MIT; see DSH_MEMORY_LICENSE.txt.
"""
import math
import re
from collections import Counter


_RUN = re.compile(r"[a-z0-9]+|[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]+")
K1 = 1.2
B = 0.75


def _stem_latin(token):
    """Apply the same conservative English suffix rules to queries and entries."""
    if token.isdigit() or len(token) < 6:
        return token
    if token.endswith("ies"):
        return token[:-3] + "y"
    if token.endswith(("sses", "ches", "shes", "xes", "zes")):
        return token[:-2]
    if token.endswith("ses") and token[-4] in "aeiou":
        return token[:-2]
    if token.endswith("ed") and not re.search(r"[aeiou]{2}$", token):
        return token[:-2]
    if len(token) >= 7 and token.endswith("ing") and not re.search(r"[aeiou]{2}$", token):
        return token[:-3]
    if token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def tokenize(text):
    tokens = []
    for match in _RUN.finditer(text.lower()):
        run = match.group()
        if run.isascii():
            tokens.append(_stem_latin(run))
        else:
            tokens.extend(run)
            tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


def rank_texts(query, texts):
    """Return BM25 scores in input order; the corpus is the visible filtered set."""
    terms = set(tokenize(query))
    if not terms or not texts:
        return [0.0] * len(texts)
    documents = [tokenize(text) for text in texts]
    avg_length = sum(map(len, documents)) / len(documents)
    frequency = Counter(term for doc in documents for term in set(doc) if term in terms)
    weights = {term: math.log(1 + (len(documents) - count + 0.5) / (count + 0.5))
               for term, count in frequency.items()}
    scores = []
    for doc in documents:
        counts = Counter(doc)
        norm = K1 * (1 - B + B * (len(doc) / avg_length if avg_length else 0))
        scores.append(sum(weights[term] * counts[term] * (K1 + 1) / (counts[term] + norm)
                          for term in terms if counts[term]))
    return scores
