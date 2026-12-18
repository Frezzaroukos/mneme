"""Data models — frozen dataclasses, no I/O."""
from __future__ import annotations

from dataclasses import dataclass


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
        return self.valid_to is None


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
