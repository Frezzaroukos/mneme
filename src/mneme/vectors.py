"""LanceDB vector index for semantic search."""
from __future__ import annotations

import os
import re

import lancedb
import pyarrow as pa


def _safe_id(fid: str) -> str:
    if not re.match(r"^[a-zA-Z0-9_:.-]{1,256}$", fid):
        raise ValueError(f"invalid fact id: {fid}")
    return fid


class VectorIndex:
    def __init__(self, vec_path: str, dim: int = 1024) -> None:
        os.makedirs(vec_path, exist_ok=True)
        self._db = lancedb.connect(vec_path)
        self._dim = dim
        self._table = self._open_or_create()

    def _open_or_create(self):
        try:
            return self._db.open_table("memory_vectors")
        except Exception:
            schema = pa.schema([
                pa.field("id", pa.string()),
                pa.field("text", pa.string()),
                pa.field("vector", pa.list_(pa.float32(), self._dim)),
                pa.field("ts", pa.string()),
                pa.field("last_access", pa.string()),
                pa.field("hits", pa.int64()),
                pa.field("source", pa.string()),
            ])
            return self._db.create_table("memory_vectors", schema=schema)

    def add(self, fid: str, text: str, vector: list[float], ts: str, source: str) -> None:
        self._table.add([{
            "id": fid,
            "text": text,
            "vector": vector,
            "hits": 0,
            "ts": ts,
            "last_access": ts,
            "source": source,
        }])

    def search(
        self, vector: list[float], limit: int = 15, ids: list[str] | None = None
    ) -> list[dict]:
        """Nearest facts by cosine distance, restricted to *ids* when given."""
        query = self._table.search(vector).metric("cosine")
        if ids is not None:
            if not ids:
                return []
            quoted = ", ".join(f"'{_safe_id(i)}'" for i in ids)
            query = query.where(f"id IN ({quoted})", prefilter=True)
        return query.limit(limit).to_list()

    def bump_hits(self, fid: str, now: str) -> None:
        safe = _safe_id(fid)
        rows = self._table.search().where(f"id = '{safe}'").limit(1).to_list()
        if rows:
            self._table.update(
                where=f"id = '{safe}'",
                values={"hits": int(rows[0].get("hits", 0)) + 1, "last_access": now},
            )

    def count(self) -> int:
        return self._table.count_rows()
