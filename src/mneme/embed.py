"""Embedder protocol and Ollama implementation."""
from __future__ import annotations

import json
import urllib.request
from typing import Protocol


class Embedder(Protocol):
    dim: int

    def embed(self, text: str) -> list[float]: ...


class OllamaEmbedder:
    """Call an Ollama-compatible ``/api/embed`` endpoint."""

    def __init__(
        self,
        url: str = "http://127.0.0.1:11434/api/embed",
        fallback_url: str = "",
        model: str = "bge-m3",
        dim: int = 1024,
        timeout: int = 120,
    ) -> None:
        self.url = url
        self.fallback_url = fallback_url
        self.model = model
        self.dim = dim
        self.timeout = timeout

    def _call(self, text: str, url: str) -> list[float]:
        body = json.dumps({"model": self.model, "input": text[:4000]}).encode()
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read())["embeddings"][0]

    def embed(self, text: str) -> list[float]:
        try:
            return self._call(text, self.url)
        except Exception:
            if self.fallback_url:
                return self._call(text, self.fallback_url)
            raise
