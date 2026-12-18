"""Test the decay scoring formula."""
import math
from datetime import UTC, datetime, timedelta

from mneme.decay import decay_score

_UTC = UTC


def test_fresh_fact_no_hits():
    now = datetime.now(tz=_UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    score = decay_score(0.95, now, hits=0)
    assert abs(score - 0.95) < 0.01


def test_old_fact_decays():
    old = (datetime.now(tz=_UTC) - timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
    score = decay_score(0.95, old, hits=0, decay_t=90.0)
    expected = 0.95 * math.exp(-1.0)
    assert abs(score - expected) < 0.01


def test_hits_boost():
    now = datetime.now(tz=_UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    score_0 = decay_score(0.95, now, hits=0)
    score_5 = decay_score(0.95, now, hits=5)
    assert score_5 > score_0


def test_none_reference_time():
    score = decay_score(0.8, None, hits=0)
    assert abs(score - 0.8) < 0.01


def test_bad_timestamp():
    score = decay_score(0.8, "not-a-date", hits=0)
    assert abs(score - 0.8) < 0.01
