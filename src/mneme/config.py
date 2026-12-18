"""MNEME configuration — all tunables live here."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _default_home() -> str:
    return os.environ.get("MNEME_HOME", os.path.expanduser("~/.local/state/mneme"))


@dataclass(frozen=True)
class Settings:
    home: str = field(default_factory=_default_home)
    embed_url: str = field(
        default_factory=lambda: os.environ.get("MNEME_EMBED_URL", "http://127.0.0.1:11434/api/embed")
    )
    embed_fallback_url: str = field(
        default_factory=lambda: os.environ.get("MNEME_EMBED_FALLBACK_URL", "")
    )
    embed_model: str = field(
        default_factory=lambda: os.environ.get("MNEME_EMBED_MODEL", "bge-m3")
    )
    embed_dim: int = field(
        default_factory=lambda: int(os.environ.get("MNEME_EMBED_DIM", "1024"))
    )
    decay_t: float = field(
        default_factory=lambda: float(os.environ.get("MNEME_DECAY_T", "90.0"))
    )

    @property
    def db_path(self) -> str:
        return os.path.join(self.home, "memory.db")

    @property
    def vec_path(self) -> str:
        return os.path.join(self.home, "memory-vectors")
