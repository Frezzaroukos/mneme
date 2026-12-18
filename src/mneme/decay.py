"""Decay-ranked scoring: relevance * recency * usage."""
from __future__ import annotations

import math
from datetime import UTC, datetime

_UTC = UTC


def decay_score(
    similarity: float,
    reference_time: str | None,
    hits: int,
    decay_t: float = 90.0,
) -> float:
    """Compute ``similarity * exp(-age / T) * (1 + log(hits + 1))``.

    *reference_time* is an ISO-8601 timestamp (the fact's ``confirmed_at`` or
    ``recorded_at``).  Age is measured in days from now.
    """
    age_days = 0.0
    if reference_time:
        try:
            dt = datetime.fromisoformat(reference_time.rstrip("Z"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=_UTC)
            age_days = max((datetime.now(tz=_UTC) - dt).total_seconds() / 86400.0, 0.0)
        except (ValueError, TypeError):
            pass
    return similarity * math.exp(-age_days / decay_t) * (1.0 + math.log(hits + 1))
