# MNEME

**Memory for AI agents that knows what is still true.**

MNEME is a small Python SDK and MCP server that gives AI agents a long-term memory which stays correct over time. Facts are stored as subject-predicate-object triples in a bitemporal SQLite table: every fact records when it became true, when it stopped being true, when it was written, when it was last confirmed, and which agent asserted it. A LanceDB index of bge-m3 embeddings (1024 dimensions, multilingual, developed against Greek and English data) provides semantic recall, ranked by a decay score that favours facts that are relevant, recently confirmed and actually used. You can ask what held on any past date, and what had been recorded by then. Stale facts and cross-agent conflicts are reported so a human can resolve them. Everything runs locally: one SQLite file, one LanceDB directory and an Ollama-compatible embedding endpoint.

## Why

A vector store remembers everything and understands nothing about time. Agents that share one end up retrieving last month's decision next to this week's, with no way to tell which one holds.

| | Plain vector store | MNEME |
|---|---|---|
| A fact changes | Old and new text both match the query | The same agent's new fact supersedes its old one; history is kept |
| "What did we think last Tuesday?" | Cannot be answered | `as_of(day, known_at=day)` |
| Old information | Ranks the same forever | Decays unless someone confirms it |
| Two agents disagree | Goes unnoticed | Both statements are kept with their source; divergent facts about a subject are flagged for a human |
| Provenance | Usually none | Source agent, confidence and four timestamps on every fact |

## Architecture

```mermaid
flowchart LR
    subgraph clients["Clients"]
        cli["Agent CLIs<br/>(any MCP client)"]
        app["Python code"]
    end

    subgraph mneme["MNEME"]
        mcp["MCP server<br/>JSON-RPC 2.0 over stdio"]
        api["Python API<br/>mneme.Memory"]
        core["Core<br/>remember / recall / as_of / confirm"]
        rank["Decay ranker<br/>similarity x recency x usage"]
    end

    subgraph storage["Local storage"]
        sql[("SQLite<br/>bitemporal facts")]
        vec[("LanceDB<br/>1024-d vectors, hit counters")]
    end

    emb["Embedding endpoint<br/>bge-m3 via Ollama API"]

    cli --> mcp --> core
    app --> api --> core
    core --> sql
    core --> vec
    core --> emb
    core --> rank
```

SQLite is the source of truth for what is true and when. LanceDB holds one vector and one usage counter per fact; the vectors hold nothing that could not be re-embedded from SQLite, though there is no command for that yet. The MCP server speaks protocol revision `2024-11-05` directly (newline-delimited JSON-RPC 2.0 over stdio) and has no MCP SDK dependency.

## Quick start

Requirements: Python 3.11+ and an embedding endpoint that speaks the Ollama `/api/embed` API.

```bash
ollama pull bge-m3

git clone https://github.com/Frezzaroukos/mneme
cd mneme
pip install -e .
```

The package name on PyPI will be `axonos-mneme`.

### Python

```python
from mneme import Memory

mem = Memory()  # data lives in ~/.local/state/mneme; override with MNEME_HOME

old_id, _ = mem.remember("api-gateway", "listens_on", "port 8080", source_agent="claude")
new_id, superseded = mem.remember("api-gateway", "listens_on", "port 9000", source_agent="claude")
# the old fact is now closed (valid_to is set) and superseded == [old_id]

for hit in mem.recall("which port does the gateway use?", top_k=3):
    print(f"{hit.score:.3f}  {hit.fact.subject} {hit.fact.predicate} {hit.fact.object}")

mem.confirm(new_id)              # still true: resets the decay clock
mem.stale(days=30)               # active facts nobody has confirmed for 30 days
mem.conflicts()                  # same subject, different object, different agents
mem.search("api-gateway")        # full history, superseded facts included

# bge-m3 is multilingual; nothing changes for non-English facts
mem.remember("Ρέθυμνο", "βρίσκεται_σε", "Κρήτη")
mem.recall("πού είναι το Ρέθυμνο;")
```

### Time travel

Valid time (when something was true) and transaction time (when it was written down) are separate, so late corrections and changes announced in advance both work:

```python
mem.remember("release", "is", "v1", valid_from="2026-01-01")
mem.remember("release", "is", "v2", valid_from="2026-01-10")
mem.remember("release", "is", "v1.1", valid_from="2026-01-03")  # a late correction

mem.as_of("2026-01-04", subject="release")    # v1.1: what we know today about January 4
mem.as_of("2026-01-04", known_at="2026-01-04")  # what we would have answered on January 4
mem.recall("which release?", as_of="2026-01-02")  # semantic recall over that day's facts

mem.end(new_id)  # stopped being true, nothing replaced it
```

Dates are ISO 8601. A plain date means midnight, and a time without an offset is read as UTC.

### MCP server

Register the server with any MCP client. For Claude Code:

```bash
claude mcp add mneme -- mneme-mcp
```

For clients configured through JSON:

```json
{
  "mcpServers": {
    "mneme": { "command": "mneme-mcp" }
  }
}
```

Every agent connected to the same `MNEME_HOME` reads and writes the same memory.

## Data model

One table, `facts`. Facts are never deleted and their content is never edited: a change is a new row, and only `valid_to` of the row before it is updated. A second table, `ends`, logs facts that ended without a replacement and when that was recorded, which is what lets `as_of` reconstruct earlier knowledge.

| Column | Meaning |
|---|---|
| `id` | 12-character hex identifier |
| `subject`, `predicate`, `object` | The fact itself |
| `valid_from`, `valid_to` | Valid time: when the fact became true and when it stopped. A fact holds from `valid_from` up to, not including, `valid_to`; `NULL` means no known end |
| `recorded_at` | Transaction time: when the fact was written to the store |
| `confirmed_at` | The last time an agent or a human confirmed the fact still holds |
| `source_agent` | Who asserted it |
| `confidence` | 0 to 1, as stated by the writer |
| `supersedes` | The `id` of the fact this one replaced |

```mermaid
stateDiagram-v2
    [*] --> Active: remember
    Active --> Active: confirm
    Active --> Stale: not confirmed for N days
    Stale --> Active: confirm
    Active --> Closed: superseded by the same agent, or ended
    Stale --> Closed: superseded by the same agent, or ended
    Closed --> [*]: kept as history
```

`Stale` is derived at query time from `confirmed_at`; it is not a stored state.

## MCP tools reference

| Tool | Arguments | Behaviour |
|---|---|---|
| `remember` | `subject`, `predicate`, `object`, `source_agent="manual"`, `confidence=1.0`, `valid_from=now` | Stores a fact and indexes its embedding. The fact it replaces (same subject, predicate and agent) is closed at `valid_from` and linked through `supersedes`. Facts from other agents are left alone and show up in `conflicts`. |
| `recall` | `query`, `top_k=5`, `include_closed=false`, `as_of`, `known_at` | Semantic recall. Fetches the `3 x top_k` nearest facts by cosine distance, re-ranks them by decay score, returns the best `top_k` and increments their hit counters. Closed facts are left out unless `include_closed` is set. With `as_of` or `known_at` it searches only the facts in force then. |
| `as_of` | `at=now`, `known_at=now`, `subject`, `predicate` | Facts in force at `at`, using only what had been recorded by `known_at`. |
| `end` | `fact_id`, `valid_to=now` | Records that a fact stopped being true and nothing replaced it. |
| `confirm` | `fact_id` | Marks a fact as still true by refreshing `confirmed_at`, which resets its decay clock. |
| `stale` | `days=30` | Lists active facts that have not been confirmed for `days` days, oldest first. |
| `conflicts` | none | Lists pairs of active facts about the same subject with different objects asserted by different agents. Read-only: resolution is left to a human. |
| `search_facts` | `subject` | Returns every fact, current and historical, whose subject matches exactly or as a substring, ordered by subject and then chronologically. |
| `memory_health` | none | Totals: facts, active, stale, conflicts, vector rows, time of last write. |

Tool failures are returned as MCP results with `isError: true`, never as a crashed server.

## Decay ranking

Similarity alone answers "what is this about?". Recall also has to answer "is it still true?" and "has it been useful?".

```
score = similarity x exp(-age / T) x (1 + ln(1 + hits))
```

| Term | Definition |
|---|---|
| `similarity` | Cosine similarity between the query embedding and the fact embedding |
| `age` | Days since the fact was last confirmed (`confirmed_at`). A new fact starts at 0 |
| `T` | Decay constant, 90 days by default. The recency factor halves roughly every 62 days (`T x ln 2`) |
| `hits` | How many times `recall` has returned the fact |

How the two modifiers behave with the default `T = 90`:

| Days since confirmation | 0 | 7 | 30 | 62 | 90 | 180 | 365 |
|---|---|---|---|---|---|---|---|
| Recency factor | 1.00 | 0.93 | 0.72 | 0.50 | 0.37 | 0.14 | 0.02 |

| Hits | 0 | 1 | 5 | 10 | 100 |
|---|---|---|---|---|---|
| Usage factor | 1.00 | 1.69 | 2.79 | 3.40 | 5.62 |

A worked example with three candidates for the same query:

| Fact | Similarity | Last confirmed | Hits | Score |
|---|---|---|---|---|
| A | 0.80 | today | 0 | 0.80 x 1.000 x 1.000 = **0.800** |
| B | 0.85 | 120 days ago | 0 | 0.85 x 0.264 x 1.000 = **0.224** |
| C | 0.70 | 30 days ago | 5 | 0.70 x 0.717 x 2.792 = **1.400** |

B is the closest match by embedding and still ranks last, because nobody has confirmed it in four months. C wins: it is reasonably fresh and has already been useful five times.

Design notes:

- The score is a ranking value, not a probability. The usage factor is at least 1 and unbounded, so scores can exceed 1.
- Usage grows logarithmically. A hundred hits is worth 5.6 times, not 100 times, so popular facts get a lead without burying everything else.
- `confirm` is the only thing that resets `age`. Whatever nobody confirms sinks in the ranking and eventually surfaces in `stale`.
- Decay only reorders results. It never deletes or closes a fact.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `MNEME_HOME` | `~/.local/state/mneme` | Directory holding `memory.db` and `memory-vectors/` |
| `MNEME_EMBED_URL` | `http://127.0.0.1:11434/api/embed` | Ollama-compatible embedding endpoint |
| `MNEME_EMBED_FALLBACK_URL` | none | Second endpoint, tried when the first one fails |
| `MNEME_EMBED_MODEL` | `bge-m3` | Embedding model name |
| `MNEME_EMBED_DIM` | `1024` | Vector dimension; must match the model |
| `MNEME_DECAY_T` | `90` | Decay constant `T`, in days |

## Status and limitations

MNEME is at version 0.1.0 and should be treated as alpha. It was extracted from the memory layer of AXONOS, a personal multi-agent setup in which one server exposes the same memory to five agent CLIs. The API may change before 1.0.

- Local-first and single-machine: one SQLite file, no network server, no authentication, no sync between machines.
- Conflict detection is structural, not semantic. It compares subjects and objects, so it can over-report when two agents record different attributes of the same subject.
- Each agent has its own timeline per subject and predicate, and a new `remember` closes only that agent's earlier fact. Conflicts are reported only between facts that are both active now.
- Timestamps have a resolution of one second. Between statements with the same start, the later one wins.
- Databases written by earlier versions did not log explicit ends. On first open, a closed fact without a successor is treated as ended at its `valid_to`.
- `confidence` is stored and reported but is not yet part of the ranking score.
- `confirmed_at` keeps only the most recent confirmation, not a log of all of them.
- Ranking rewards facts that were returned before, which is a deliberate feedback loop and can entrench early results.
- Embeddings need a running Ollama-compatible endpoint. No model is bundled.

## Roadmap

- `mneme lint`: a report of stale facts, conflicts and near-duplicates
- A command that rebuilds the vectors from SQLite
- Predicate-aware conflict detection
- Confirmation log and confidence-weighted ranking
- Pluggable embedders beyond the Ollama API

## Contributing

Issues and pull requests are welcome. Please make sure both checks pass:

```bash
pip install -e ".[dev]"
pytest
ruff check .
```

## License

MIT. See [LICENSE](LICENSE).

Mneme (Μνήμη) is the Greek word for memory and the name of the Muse of memory. Built by Aggelos Frantzeskakis in Rethymno, Crete: [portfolio.axonos.dev](https://portfolio.axonos.dev).
