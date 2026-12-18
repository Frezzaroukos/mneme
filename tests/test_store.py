"""Test the SQLite fact store."""
from mneme.store import FactStore


def test_remember_and_get(mneme_home):
    store = FactStore(f"{mneme_home}/memory.db")
    fid, superseded = store.remember("Python", "version", "3.14")
    assert len(fid) == 12
    assert superseded == []
    fact = store.get(fid)
    assert fact is not None
    assert fact.subject == "Python"
    assert fact.object == "3.14"
    assert fact.is_active


def test_supersede(mneme_home):
    store = FactStore(f"{mneme_home}/memory.db")
    fid1, _ = store.remember("Python", "version", "3.13")
    fid2, superseded = store.remember("Python", "version", "3.14")
    assert fid1 in superseded
    old = store.get(fid1)
    assert old is not None
    assert not old.is_active
    new = store.get(fid2)
    assert new is not None
    assert new.is_active


def test_confirm(mneme_home):
    store = FactStore(f"{mneme_home}/memory.db")
    fid, _ = store.remember("test", "is", "confirmed")
    before = store.get(fid)
    assert store.confirm(fid)
    after = store.get(fid)
    assert after.confirmed_at >= before.confirmed_at


def test_stale(mneme_home):
    store = FactStore(f"{mneme_home}/memory.db")
    store.remember("old", "fact", "value")
    stale = store.stale(days=0)
    assert len(stale) == 0
    stale = store.stale(days=-1)
    assert len(stale) == 1


def test_conflicts(mneme_home):
    store = FactStore(f"{mneme_home}/memory.db")
    store.remember("server", "port", "8080", source_agent="agent-a")
    store.remember("server", "port", "9090", source_agent="agent-b")
    conflicts = store.conflicts()
    assert len(conflicts) == 1
    assert conflicts[0].a_object != conflicts[0].b_object


def test_search(mneme_home):
    store = FactStore(f"{mneme_home}/memory.db")
    store.remember("AXONOS", "version", "2.0")
    results = store.search("AXONOS")
    assert len(results) == 1
    assert results[0].subject == "AXONOS"
