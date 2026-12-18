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
"""

_CONFLICT_SQL = (
    "SELECT a.id AS a_id, b.id AS b_id, a.subject, "
    "a.predicate AS a_pred, b.predicate AS b_pred, "
    "a.object AS a_obj, b.object AS b_obj, "
    "a.source_agent AS a_src, b.source_agent AS b_src "
    "FROM facts a JOIN facts b "
    "ON a.subject = b.subject AND a.predicate = b.predicate "
    "AND a.id < b.id "
    "WHERE a.valid_to IS NULL AND b.valid_to IS NULL "
    "AND a.object <> b.object AND a.source_agent <> b.source_agent"
)


def _now() -> str:
    return datetime.now(tz=_UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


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
        con.executescript(SCHEMA)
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
    ) -> tuple[str, list[str]]:
        """Insert a fact, auto-closing prior facts with the same subject+predicate+agent.

        Returns ``(new_id, list_of_superseded_ids)``.
        """
        fid = uuid.uuid4().hex[:12]
        now = _now()
        con = self._connect()
        try:
            old = con.execute(
                "SELECT id FROM facts "
                "WHERE subject=? AND predicate=? "
                "AND source_agent=? AND valid_to IS NULL",
                (subject, predicate, source_agent),
            ).fetchall()
            supersedes = old[0]["id"] if old else None
            superseded_ids = [o["id"] for o in old]
            with con:
                for o in old:
                    con.execute("UPDATE facts SET valid_to=? WHERE id=?", (now, o["id"]))
                con.execute(
                    "INSERT INTO facts "
                    "(id, subject, predicate, object, valid_from, "
                    "recorded_at, confirmed_at, source_agent, "
                    "confidence, supersedes) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        fid, subject, predicate, object_, now,
                        now, now, source_agent, float(confidence),
                        supersedes,
                    ),
                )
        finally:
            con.close()
        return fid, superseded_ids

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
                "WHERE valid_to IS NULL AND confirmed_at < ? "
                "ORDER BY confirmed_at",
                (cutoff,),
            ).fetchall()
        finally:
            con.close()
        return [_row_to_fact(r) for r in rows]

    def conflicts(self) -> list[Conflict]:
        con = self._connect()
        try:
            rows = con.execute(_CONFLICT_SQL).fetchall()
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
        con = self._connect()
        try:
            total = con.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
            active = con.execute("SELECT COUNT(*) FROM facts WHERE valid_to IS NULL").fetchone()[0]
            old = con.execute(
                "SELECT COUNT(*) FROM facts WHERE valid_to IS NULL AND confirmed_at < ?", (cutoff,)
            ).fetchone()[0]
            nconf = len(con.execute(_CONFLICT_SQL).fetchall())
            last = con.execute("SELECT MAX(recorded_at) FROM facts").fetchone()[0]
        finally:
            con.close()
        return {
            "total": total, "active": active, "stale": old,
            "conflicts": nconf, "last_ingest": last,
        }
