"""Lexical overlap proposes candidates; it does not decide equivalence."""
from secureagent.capabilities.memory.bm25 import tokenize


def similar_candidates(content, memories, threshold=0.2):
    a = set(tokenize(content))
    if not a:
        return []
    ranked = []
    for item in memories:
        b = set(tokenize(item['content']))
        score = len(a & b) / len(a | b) if b else 0
        if score >= threshold:
            ranked.append((score, item))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in ranked[:5]]
