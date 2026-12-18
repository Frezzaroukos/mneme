"""Shared fixtures: temporary MNEME_HOME and FakeEmbedder."""
from __future__ import annotations

import hashlib
import os
import struct

import pytest

from mneme.config import Settings


class FakeEmbedder:
    """Deterministic embedder for testing — no network calls."""

    dim = 1024

    def embed(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode()).digest()
        vec = []
        for i in range(0, self.dim * 4, 4):
            idx = i % len(digest)
            chunk = digest[idx : idx + 4].ljust(4, b"\x00")
            vec.append(struct.unpack("f", chunk)[0])
        norm = sum(v * v for v in vec) ** 0.5
        if norm > 0:
            vec = [v / norm for v in vec]
        return vec


@pytest.fixture
def mneme_home(tmp_path):
    home = str(tmp_path / "mneme")
    os.makedirs(home, exist_ok=True)
    return home


@pytest.fixture
def settings(mneme_home):
    return Settings(home=mneme_home)


@pytest.fixture
def fake_embedder():
    return FakeEmbedder()
