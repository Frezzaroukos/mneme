"""MCP tool definitions and handlers."""
from __future__ import annotations

from ..memory import Memory
from ..models import Fact

TOOL_SCHEMAS = [
    {
        "name": "remember",
        "description": (
            "Store a fact (subject, predicate, object). Auto-closes the prior fact "
            "from the same agent with the same subject+predicate."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "subject": {"type": "string"},
                "predicate": {"type": "string"},
                "object": {"type": "string"},
                "source_agent": {"type": "string", "default": "manual"},
                "confidence": {"type": "number", "default": 1.0},
            },
            "required": ["subject", "predicate", "object"],
        },
    },
    {
        "name": "recall",
        "description": (
            "Semantic recall of facts from memory with decay-ranked scoring. "
            "Filters closed facts unless include_closed=true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "top_k": {"type": "integer", "default": 5},
                "include_closed": {"type": "boolean", "default": False},
            },
            "required": ["query"],
        },
    },
    {
        "name": "confirm",
        "description": "Confirm that a fact is still true (refreshes confirmed_at).",
        "inputSchema": {
            "type": "object",
            "properties": {"fact_id": {"type": "string"}},
            "required": ["fact_id"],
        },
    },
    {
        "name": "stale",
        "description": "Active facts not confirmed in N days.",
        "inputSchema": {
            "type": "object",
            "properties": {"days": {"type": "integer", "default": 30}},
            "required": [],
        },
    },
    {
        "name": "conflicts",
        "description": (
            "Active facts with the same subject+predicate but different object "
            "from different agents."
        ),
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "search_facts",
        "description": "All facts (current and historical) for a subject (exact or LIKE match).",
        "inputSchema": {
            "type": "object",
            "properties": {"subject": {"type": "string"}},
            "required": ["subject"],
        },
    },
    {
        "name": "memory_health",
        "description": "Memory status: facts, active, stale, conflicts, vectors, last ingest.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
]


def _fmt_fact(f: Fact) -> str:
    state = "active" if f.is_active else f"closed {f.valid_to}"
    return (
        f"`{f.id}` {f.subject} | {f.predicate} | {f.object} "
        f"[{state} · {f.source_agent} · conf {f.confidence:.2f} · confirmed {f.confirmed_at}]"
    )


def handle_tool(mem: Memory, name: str, args: dict) -> str:
    if name == "remember":
        fid, superseded = mem.remember(
            args["subject"], args["predicate"], args["object"],
            args.get("source_agent", "manual"), args.get("confidence", 1.0),
        )
        text = f"{args['subject']} {args['predicate']} {args['object']}"
        msg = f"Stored fact `{fid}`: {text}"
        if superseded:
            msg += f" (superseded {', '.join(superseded)})"
        return msg

    if name == "recall":
        hits = mem.recall(args["query"], args.get("top_k", 5), args.get("include_closed", False))
        if not hits:
            return "No results in memory."
        lines = [f"**{len(hits)} results from memory** (decay-ranked)"]
        for h in hits:
            lines.append(
                f"\n--- score {h.score:.3f} (sim {h.similarity:.3f}) · hits {h.hits}\n"
                + (_fmt_fact(h.fact) if h.fact else f"(missing from SQLite) {h.text}")
            )
        return "\n".join(lines)

    if name == "confirm":
        ok = mem.confirm(args["fact_id"])
        fid = args["fact_id"]
        return f"Confirmed fact `{fid}`." if ok else f"Fact `{fid}` not found."

    if name == "stale":
        facts = mem.stale(args.get("days", 30))
        if not facts:
            return f"No stale facts (>{args.get('days', 30)} days)."
        return "\n".join([f"**{len(facts)} stale facts**"] + [_fmt_fact(f) for f in facts])

    if name == "conflicts":
        conflicts = mem.conflicts()
        if not conflicts:
            return "No conflicts."
        lines = [f"**{len(conflicts)} conflicts**"]
        for c in conflicts:
            lines.append(
                f"\n--- {c.subject}\n"
                f"  `{c.a_id}` [{c.a_source}] {c.a_predicate} = {c.a_object}\n"
                f"  `{c.b_id}` [{c.b_source}] {c.b_predicate} = {c.b_object}"
            )
        return "\n".join(lines)

    if name == "search_facts":
        facts = mem.search(args["subject"])
        if not facts:
            return f"No facts for \"{args['subject']}\"."
        subj = args["subject"]
        header = f"**{len(facts)} facts for \"{subj}\"**"
        return "\n".join([header] + [_fmt_fact(f) for f in facts])

    if name == "memory_health":
        h = mem.health()
        return (
            f"**memory**: {h.total:,} facts · {h.active:,} active · "
            f"{h.stale:,} stale (>30d) · {h.conflicts:,} conflicts\n"
            f"**vectors (LanceDB)**: {h.vectors}\n"
            f"**last ingest**: {h.last_ingest}"
        )

    raise ValueError(f"unknown tool: {name}")
