"""SQLite fact store — bitemporal writes, queries, conflict detection."""
from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import UTC, datetime, timedelta

from .models import Conflict, Fact

_UTC = UTC

SCHEMA = """\
CREATE TABLE IF NOT EXISTS facts (
    id           TEXT PRIMARY KEY,
    subject      TEXT NOT NULL,
    predicate    TEXT NOT NULL,
    object       TEXT NOT NULL,
    valid_from   TEXT NOT NULL,
    valid_to     TEXT,
    recorded_at  TEXT NOT NULL,
    confirmed_at TEXT NOT NULL,
    source_agent TEXT NOT NULL DEFAULT 'manual',
    confidence   REAL NOT NULL DEFAULT 1.0,
    supersedes   TEXT
);
CREATE INDEX IF NOT EXISTS idx_facts_subject ON facts(subject);
CREATE INDEX IF NOT EXISTS idx_facts_active  ON facts(valid_to) WHERE valid_to IS NULL;
CREATE TABLE IF NOT EXISTS ends (
    fact_id     TEXT NOT NULL REFERENCES facts(id),
    valid_to    TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ends_fact ON ends(fact_id);
"""

# A database written before `ends` existed closed facts without recording who closed them.
# Facts that no later fact replaced must have been ended explicitly, at the time in valid_to.
_BACKFILL_ENDS = """\
INSERT INTO ends (fact_id, valid_to, recorded_at)
SELECT id, valid_to, valid_to FROM facts f
WHERE valid_to IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM facts n
    WHERE n.subject = f.subject AND n.predicate = f.predicate
      AND n.source_agent = f.source_agent AND n.rowid <> f.rowid
      AND n.valid_from >= f.valid_from AND n.valid_from <= f.valid_to
)
"""

_ACTIVE = "valid_from <= :now AND (valid_to IS NULL OR valid_to > :now)"

# For each (subject, predicate, agent): among the rows recorded by :known, the one that started
# last at or before :at. Later rows win ties. valid_to is not used here, because it holds what we
# believe today; an explicit end counts only if it was already recorded by :known.
_AS_OF_SQL = """\
SELECT * FROM (
    SELECT f.*, f.rowid AS rid, ROW_NUMBER() OVER (
        PARTITION BY subject, predicate, source_agent
        ORDER BY valid_from DESC, recorded_at DESC, f.rowid DESC
    ) AS rank
    FROM facts f WHERE valid_from <= :at AND recorded_at <= :known
) c
WHERE rank = 1 AND NOT EXISTS (
    SELECT 1 FROM ends e
    WHERE e.fact_id = c.id AND e.recorded_at <= :known AND e.valid_to <= :at
)
"""

_CONFLICT_SQL = (
    "SELECT a.id AS a_id, b.id AS b_id, a.subject, "
    "a.predicate AS a_pred, b.predicate AS b_pred, "
    "a.object AS a_obj, b.object AS b_obj, "
    "a.source_agent AS a_src, b.source_agent AS b_src "
    "FROM facts a JOIN facts b "
    "ON a.subject = b.subject AND a.predicate = b.predicate "
    "AND a.id < b.id "
    "WHERE a.valid_from <= :now AND (a.valid_to IS NULL OR a.valid_to > :now) "
    "AND b.valid_from <= :now AND (b.valid_to IS NULL OR b.valid_to > :now) "
    "AND a.object <> b.object AND a.source_agent <> b.source_agent"
)


def _now() -> str:
    return datetime.now(tz=_UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_utc(when: str | datetime | None) -> str | None:
    """Normalise a date or ISO-8601 timestamp to ``YYYY-MM-DDTHH:MM:SSZ``.

    A plain date means midnight and a timestamp without an offset is read as UTC.
    Raises ``ValueError`` for anything else.
    """
    if when is None:
        return None
    dt = when if isinstance(when, datetime) else datetime.fromisoformat(when.strip())
    dt = dt.replace(tzinfo=_UTC) if dt.tzinfo is None else dt.astimezone(_UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_to_fact(row: sqlite3.Row) -> Fact:
    return Fact(**{k: row[k] for k in (
        "id", "subject", "predicate", "object", "valid_from", "valid_to",
        "recorded_at", "confirmed_at", "source_agent", "confidence", "supersedes",
    )})


class FactStore:
    def __init__(self, db_path: str) -> None:
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._path = db_path
        con = self._connect()
        try:
            old_db = con.execute(
                "SELECT 1 FROM sqlite_master WHERE name='facts' AND NOT EXISTS "
                "(SELECT 1 FROM sqlite_master WHERE name='ends')"
            ).fetchone()
            script = SCHEMA + (_BACKFILL_ENDS + ";" if old_db else "")
            con.executescript(f"BEGIN IMMEDIATE;{script}COMMIT;")
        finally:
            con.close()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self._path, timeout=10)
        con.row_factory = sqlite3.Row
        return con

    def remember(
        self,
        subject: str,
        predicate: str,
        object_: str,
        source_agent: str = "manual",
        confidence: float = 1.0,
        valid_from: str | datetime | None = None,
    ) -> tuple[str, list[str]]:
        """Insert a fact and fit it into the timeline of its subject+predicate+agent.

        *valid_from* is when the fact became (or will become) true; the default is now.
        The fact in force at that moment is closed there, and the new fact is closed where
        the next known one starts. Returns ``(new_id, list_of_shortened_ids)``.
        """
        fid = uuid.uuid4().hex[:12]
        now = _now()
        start = to_utc(valid_from) or now
        key = (subject, predicate, source_agent)
        same = "subject=? AND predicate=? AND source_agent=?"
        con = self._connect()
        try:
            with con:
                con.execute("BEGIN IMMEDIATE")
                old = con.execute(
                    f"SELECT id FROM facts WHERE {same} AND valid_from <= ? "
                    "AND (valid_to IS NULL OR valid_to > ?) "
                    "ORDER BY valid_from DESC, rowid DESC",
                    (*key, start, start),
                ).fetchall()
                superseded_ids = [o["id"] for o in old]
                end = con.execute(
                    f"SELECT MIN(valid_from) FROM facts WHERE {same} AND valid_from > ?",
                    (*key, start),
                ).fetchone()[0]
                con.executemany(
                    "UPDATE facts SET valid_to=? WHERE id=?", [(start, i) for i in superseded_ids]
                )
                con.execute(
                    "INSERT INTO facts "
                    "(id, subject, predicate, object, valid_from, valid_to, "
                    "recorded_at, confirmed_at, source_agent, "
                    "confidence, supersedes) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        fid, subject, predicate, object_, start, end,
                        now, now, source_agent, float(confidence),
                        superseded_ids[0] if superseded_ids else None,
                    ),
                )
        finally:
            con.close()
        return fid, superseded_ids

    def end(self, fact_id: str, valid_to: str | datetime | None = None) -> bool:
        """Record that a fact stopped being true, with nothing taking its place."""
        now = _now()
        stop = to_utc(valid_to) or now
        con = self._connect()
        try:
            with con:
                con.execute("BEGIN IMMEDIATE")
                row = con.execute(
                    "SELECT valid_from, valid_to FROM facts WHERE id=?", (fact_id,)
                ).fetchone()
                if row is None or (row["valid_to"] and row["valid_to"] <= stop):
                    return False
                if stop < row["valid_from"]:
                    raise ValueError(f"fact {fact_id} starts at {row['valid_from']}, after {stop}")
                con.execute("UPDATE facts SET valid_to=? WHERE id=?", (stop, fact_id))
                con.execute("INSERT INTO ends VALUES (?,?,?)", (fact_id, stop, now))
        finally:
            con.close()
        return True

    def as_of(
        self,
        at: str | datetime | None = None,
        known_at: str | datetime | None = None,
        subject: str | None = None,
        predicate: str | None = None,
    ) -> list[Fact]:
        """Facts in force at *at*, using only what had been recorded by *known_at*.

        Both default to now. ``as_of(day)`` answers "what do we know today about that day?";
        ``as_of(day, known_at=day)`` answers "what would we have said on that day?".
        """
        now = _now()
        params = {"at": to_utc(at) or now, "known": to_utc(known_at) or now}
        sql = _AS_OF_SQL
        for column, value in (("subject", subject), ("predicate", predicate)):
            if value is not None:
                sql += f"AND {column} = :{column} "
                params[column] = value
        con = self._connect()
        try:
            rows = con.execute(sql + "ORDER BY subject, predicate, source_agent", params).fetchall()
        finally:
            con.close()
        return [_row_to_fact(r) for r in rows]

    def confirm(self, fact_id: str) -> bool:
        con = self._connect()
        try:
            with con:
                cur = con.execute("UPDATE facts SET confirmed_at=? WHERE id=?", (_now(), fact_id))
        finally:
            con.close()
        return cur.rowcount > 0

    def get(self, fact_id: str) -> Fact | None:
        con = self._connect()
        try:
            row = con.execute("SELECT * FROM facts WHERE id=?", (fact_id,)).fetchone()
        finally:
            con.close()
        return _row_to_fact(row) if row else None

    def stale(self, days: int = 30) -> list[Fact]:
        cutoff = (datetime.now(tz=_UTC) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        con = self._connect()
        try:
            rows = con.execute(
                "SELECT * FROM facts "
                f"WHERE {_ACTIVE} AND confirmed_at < :cutoff "
                "ORDER BY confirmed_at",
                {"now": _now(), "cutoff": cutoff},
            ).fetchall()
        finally:
            con.close()
        return [_row_to_fact(r) for r in rows]

    def conflicts(self) -> list[Conflict]:
        con = self._connect()
        try:
            rows = con.execute(_CONFLICT_SQL, {"now": _now()}).fetchall()
        finally:
            con.close()
        return [Conflict(
            a_id=r["a_id"], b_id=r["b_id"], subject=r["subject"],
            a_predicate=r["a_pred"], b_predicate=r["b_pred"],
            a_object=r["a_obj"], b_object=r["b_obj"],
            a_source=r["a_src"], b_source=r["b_src"],
        ) for r in rows]

    def search(self, subject: str) -> list[Fact]:
        con = self._connect()
        try:
            rows = con.execute(
                "SELECT * FROM facts "
                "WHERE subject = ? OR subject LIKE ? "
                "ORDER BY subject, valid_from",
                (subject, f"%{subject}%"),
            ).fetchall()
        finally:
            con.close()
        return [_row_to_fact(r) for r in rows]

    def health(self) -> dict[str, int | str | None]:
        cutoff = (datetime.now(tz=_UTC) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        params = {"now": _now(), "cutoff": cutoff}
        con = self._connect()
        try:
            total = con.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
            active = con.execute(
                f"SELECT COUNT(*) FROM facts WHERE {_ACTIVE}", params
            ).fetchone()[0]
            old = con.execute(
                f"SELECT COUNT(*) FROM facts WHERE {_ACTIVE} AND confirmed_at < :cutoff", params
            ).fetchone()[0]
            nconf = len(con.execute(_CONFLICT_SQL, params).fetchall())
            last = con.execute("SELECT MAX(recorded_at) FROM facts").fetchone()[0]
        finally:
            con.close()
        return {
            "total": total, "active": active, "stale": old,
            "conflicts": nconf, "last_ingest": last,
        }
