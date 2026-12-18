"""Test the Memory facade (remember -> recall -> confirm round trip)."""
from mneme.config import Settings
from mneme.memory import Memory


def test_round_trip(mneme_home, fake_embedder):
    settings = Settings(home=mneme_home)
    mem = Memory(settings, embedder=fake_embedder)
    fid, _ = mem.remember("Crete", "capital", "Heraklion")
    hits = mem.recall("What is the capital of Crete?", top_k=3)
    assert len(hits) >= 1
    assert hits[0].fact is not None
    assert hits[0].fact.id == fid


def test_supersede_hides_old(mneme_home, fake_embedder):
    settings = Settings(home=mneme_home)
    mem = Memory(settings, embedder=fake_embedder)
    fid1, _ = mem.remember("weather", "is", "sunny")
    fid2, superseded = mem.remember("weather", "is", "rainy")
    assert fid1 in superseded
    hits = mem.recall("weather", top_k=5, include_closed=False)
    ids = [h.fact.id for h in hits if h.fact]
    assert fid2 in ids
    assert fid1 not in ids


def test_confirm_refreshes(mneme_home, fake_embedder):
    settings = Settings(home=mneme_home)
    mem = Memory(settings, embedder=fake_embedder)
    fid, _ = mem.remember("test", "value", "42")
    assert mem.confirm(fid)


def test_health(mneme_home, fake_embedder):
    settings = Settings(home=mneme_home)
    mem = Memory(settings, embedder=fake_embedder)
    mem.remember("a", "b", "c")
    h = mem.health()
    assert h.total == 1
    assert h.active == 1
    assert h.vectors >= 1
