"""Memory facade — wires store + vectors + embedder + decay."""
from __future__ import annotations

from datetime import UTC, datetime

from .config import Settings
from .decay import decay_score
from .embed import Embedder, OllamaEmbedder
from .models import Conflict, Fact, Health, Hit
from .store import FactStore
from .vectors import VectorIndex

_UTC = UTC


def _now() -> str:
    return datetime.now(tz=_UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Memory:
    """High-level API for alive memory."""

    def __init__(
        self,
        settings: Settings | None = None,
        embedder: Embedder | None = None,
    ) -> None:
        self.settings = settings or Settings()
        self.embedder = embedder or OllamaEmbedder(
            url=self.settings.embed_url,
            fallback_url=self.settings.embed_fallback_url,
            model=self.settings.embed_model,
            dim=self.settings.embed_dim,
        )
        self.store = FactStore(self.settings.db_path)
        self.vectors = VectorIndex(self.settings.vec_path, self.settings.embed_dim)

    def remember(
        self,
        subject: str,
        predicate: str,
        object_: str,
        source_agent: str = "manual",
        confidence: float = 1.0,
        valid_from: str | datetime | None = None,
    ) -> tuple[str, list[str]]:
        fid, superseded = self.store.remember(
            subject, predicate, object_, source_agent, confidence, valid_from
        )
        now = _now()
        text = f"{subject} {predicate} {object_}"
        vec = self.embedder.embed(text)
        self.vectors.add(fid, text, vec, now, source_agent)
        return fid, superseded

    def recall(
        self,
        query: str,
        top_k: int = 5,
        include_closed: bool = False,
        as_of: str | datetime | None = None,
        known_at: str | datetime | None = None,
    ) -> list[Hit]:
        """Semantic recall. With *as_of* or *known_at*, search only the facts in force then."""
        travel = as_of is not None or known_at is not None
        ids = [f.id for f in self.store.as_of(as_of, known_at)] if travel else None
        vec = self.embedder.embed(query)
        rows = self.vectors.search(vec, limit=top_k * 3, ids=ids)
        now_str = _now()
        scored: list[tuple[float, float, dict, Fact | None]] = []
        for r in rows:
            sim = 1.0 - float(r.get("_distance", 1.0))
            fact = self.store.get(r["id"])
            if fact and not fact.is_active and not include_closed and not travel:
                continue
            confirmed = fact.confirmed_at if fact else None
            ts = r.get("ts", "") or ""
            score = decay_score(sim, confirmed or ts, int(r.get("hits", 0)), self.settings.decay_t)
            scored.append((score, sim, r, fact))
        scored.sort(key=lambda x: x[0], reverse=True)
        results = []
        for score, sim, r, fact in scored[:top_k]:
            self.vectors.bump_hits(r["id"], now_str)
            results.append(Hit(
                fact=fact,
                text=r.get("text", ""),
                score=score,
                similarity=sim,
                hits=int(r.get("hits", 0)),
            ))
        return results

    def end(self, fact_id: str, valid_to: str | datetime | None = None) -> bool:
        return self.store.end(fact_id, valid_to)

    def as_of(
        self,
        at: str | datetime | None = None,
        known_at: str | datetime | None = None,
        subject: str | None = None,
        predicate: str | None = None,
    ) -> list[Fact]:
        return self.store.as_of(at, known_at, subject, predicate)

    def confirm(self, fact_id: str) -> bool:
        return self.store.confirm(fact_id)

    def stale(self, days: int = 30) -> list[Fact]:
        return self.store.stale(days)

    def conflicts(self) -> list[Conflict]:
        return self.store.conflicts()

    def search(self, subject: str) -> list[Fact]:
        return self.store.search(subject)

    def health(self) -> Health:
        h = self.store.health()
        return Health(
            total=h["total"],
            active=h["active"],
            stale=h["stale"],
            conflicts=h["conflicts"],
            vectors=self.vectors.count(),
            last_ingest=h["last_ingest"],
        )
