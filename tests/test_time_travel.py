"""Valid time and transaction time: what held on a day, and what was known by a day."""
import sqlite3

import pytest

import mneme.store as store_module
from mneme import Memory
from mneme.mcp.tools import handle_tool
from mneme.store import FactStore, to_utc


def day(n):
    return f"2026-01-{n:02d}T12:00:00Z"


@pytest.fixture
def clock(monkeypatch):
    return lambda n: monkeypatch.setattr(store_module, "_now", lambda: day(n))


@pytest.fixture
def store(mneme_home):
    return FactStore(f"{mneme_home}/memory.db")


@pytest.fixture
def releases(store, clock):
    """v2 is announced early for day 10; v1b is a late correction that applies from day 3."""
    ids = {}
    for project, valid, recorded, value in [
        ("A", 1, 1, "v1"), ("A", 10, 5, "v2"), ("A", 3, 7, "v1b"), ("B", 1, 8, "b"),
    ]:
        clock(recorded)
        ids[value], _ = store.remember(project, "uses", value, valid_from=day(valid))
    clock(28)
    return ids


def answer(store, project, at, known=None):
    facts = store.as_of(day(at), day(known) if known else None, subject=project)
    return facts[0].object if facts else None


@pytest.mark.parametrize(("project", "on", "expected"), [
    ("A", 2, "v1"), ("A", 6, "v1"), ("A", 8, "v1b"), ("A", 11, "v2"), ("B", 6, None), ("B", 9, "b"),
])
def test_answer_given_on_the_day(store, releases, project, on, expected):
    assert answer(store, project, on, known=on) == expected


def test_then_and_now_can_differ(store, releases):
    assert answer(store, "A", 4, known=4) == "v1"
    assert answer(store, "A", 4, known=8) == "v1b"
    assert answer(store, "A", 4) == "v1b"


def test_timeline_has_no_gaps_or_overlaps(store, releases):
    spans = [(f.object, f.valid_from, f.valid_to) for f in store.search("A")]
    assert spans == [("v1", day(1), day(3)), ("v1b", day(3), day(10)), ("v2", day(10), None)]


def test_future_fact_waits_for_its_date(store):
    now_id, _ = store.remember("plan", "is", "basic")
    later_id, _ = store.remember("plan", "is", "pro", valid_from="2999-01-01")
    assert store.get(now_id).is_active
    assert not store.get(later_id).is_active
    assert store.health()["active"] == 1


def test_end_is_unknown_afterwards_but_only_once_recorded(store, clock):
    clock(1)
    fid, _ = store.remember("office", "in", "Chania")
    clock(8)
    assert store.end(fid, day(5))
    assert not store.end(fid), "already closed"
    clock(28)
    assert answer(store, "office", 4) == "Chania"
    assert answer(store, "office", 6) is None
    assert answer(store, "office", 6, known=6) == "Chania"


def test_statement_after_an_end_keeps_the_old_answer(store, clock):
    clock(1)
    fid, _ = store.remember("office", "in", "Chania")
    clock(8)
    store.end(fid)
    clock(9)
    store.remember("office", "in", "Heraklion", valid_from=day(5))
    clock(28)
    assert answer(store, "office", 9, known=8) is None
    assert answer(store, "office", 9) == "Heraklion"


def test_same_start_the_later_statement_wins(store, clock):
    clock(1)
    store.remember("x", "is", "typo")
    store.remember("x", "is", "fixed")
    assert answer(store, "x", 1, known=1) == "fixed"


def test_agents_keep_separate_timelines(store, clock):
    clock(1)
    store.remember("port", "is", "80", source_agent="a")
    store.remember("port", "is", "90", source_agent="b")
    assert {f.object for f in store.as_of(day(1), subject="port")} == {"80", "90"}


def test_invalid_input_writes_nothing(store, clock):
    with pytest.raises(ValueError):
        store.remember("x", "is", "1", valid_from="next week")
    clock(5)
    fid, _ = store.remember("y", "is", "1")
    with pytest.raises(ValueError):
        store.end(fid, day(2))
    assert store.health()["total"] == 1
    assert store.get(fid).valid_to is None


def test_to_utc():
    assert to_utc("2026-01-05") == "2026-01-05T00:00:00Z"
    assert to_utc("2026-01-05T10:00:00+02:00") == "2026-01-05T08:00:00Z"
    assert to_utc(None) is None


def test_opens_a_database_from_0_1(mneme_home):
    path = f"{mneme_home}/memory.db"
    con = sqlite3.connect(path)
    con.executescript(store_module.SCHEMA.split("CREATE TABLE IF NOT EXISTS ends")[0])
    row = "INSERT INTO facts VALUES (?,?,?,?,?,?,?,?,'manual',1.0,?)"
    con.execute(row, ("a", "s", "p", "old", day(1), day(5), day(1), day(1), None))
    con.execute(row, ("b", "s", "p", "new", day(5), None, day(5), day(5), "a"))
    con.execute(row, ("c", "gone", "p", "x", day(1), day(4), day(1), day(1), None))
    con.commit()
    con.close()
    for _ in range(2):  # opening twice must not repeat the backfill
        store = FactStore(path)
    con = sqlite3.connect(path)
    assert con.execute("SELECT fact_id, valid_to FROM ends").fetchall() == [("c", day(4))]
    con.close()
    assert [answer(store, "s", d) for d in (2, 6)] == ["old", "new"]
    assert [answer(store, "gone", d) for d in (2, 6)] == ["x", None]


def test_recall_and_mcp_in_the_past(settings, fake_embedder, clock):
    mem = Memory(settings, embedder=fake_embedder)
    clock(1)
    handle_tool(mem, "remember", {"subject": "A", "predicate": "uses", "object": "v1"})
    clock(5)
    fid, _ = mem.remember("A", "uses", "v2")
    clock(28)
    assert [h.fact.object for h in mem.recall("A", as_of=day(2))] == ["v1"]
    assert [h.fact.object for h in mem.recall("A")] == ["v2"]
    assert mem.recall("A", as_of="2025-01-01") == []
    assert "| v1 [" in handle_tool(mem, "as_of", {"at": day(2)})
    assert handle_tool(mem, "as_of", {"at": "2025-01-01"}) == "Nothing known for that date."
    assert "Ended" in handle_tool(mem, "end", {"fact_id": fid})
    assert "not found" in handle_tool(mem, "end", {"fact_id": "nope"})
