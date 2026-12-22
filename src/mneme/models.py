"""Data models — frozen dataclasses, no I/O."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass(frozen=True)
class Fact:
    id: str
    subject: str
    predicate: str
    object: str
    valid_from: str
    valid_to: str | None
    recorded_at: str
    confirmed_at: str
    source_agent: str
    confidence: float
    supersedes: str | None = None

    @property
    def is_active(self) -> bool:
        """True if the fact holds right now, so a fact scheduled for later is not active yet."""
        now = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        return self.valid_from <= now and (self.valid_to is None or self.valid_to > now)


@dataclass(frozen=True)
class Hit:
    fact: Fact | None
    text: str
    score: float
    similarity: float
    hits: int


@dataclass(frozen=True)
class Conflict:
    a_id: str
    b_id: str
    subject: str
    a_predicate: str
    b_predicate: str
    a_object: str
    b_object: str
    a_source: str
    b_source: str


@dataclass(frozen=True)
class Health:
    total: int
    active: int
    stale: int
    conflicts: int
    vectors: int
    last_ingest: str | None
