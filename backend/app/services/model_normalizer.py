"""Model Normalizer module."""
from __future__ import annotations

import re


def normalize_model(name: str) -> str:
    """normalize model helper."""
    s = name.strip().lower()
    s = re.sub(r"[\s_]+", "-", s)   # Internal implementation note.
    s = re.sub(r"-{2,}", "-", s)    # Internal implementation note.
    return s


def models_match(request_model: str, provider_model: str) -> bool:
    """models match helper."""
    rn = normalize_model(request_model)
    pn = normalize_model(provider_model)
    if rn == pn:
        return True
    # Internal implementation note.
    if len(rn) >= 4:
        return rn in pn or pn in rn
    return False
