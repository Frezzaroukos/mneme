# MNEME

**Memory for AI agents that knows what is still true.**

MNEME is a small Python SDK and MCP server that gives AI agents a long-term memory which stays correct over time. Facts are stored as subject-predicate-object triples in a bitemporal SQLite table: every fact records when it became true, when it stopped being true, when it was written, when it was last confirmed, and which agent asserted it. A LanceDB index of bge-m3 embeddings (1024 dimensions, multilingual, developed against Greek and English data) provides semantic recall, ranked by a decay score that favours facts that are relevant, recently confirmed and actually used. A linter reports stale facts, cross-agent conflicts and near-duplicates so a human can resolve them. Everything runs locally: one SQLite file, one LanceDB directory and an Ollama-compatible embedding endpoint.

## Why

A vector store remembers everything and understands nothing about time. Agents that share one end up retrieving last month's decision next to this week's, with no way to tell which one holds.

| | Plain vector store | MNEME |
|---|---|---|
| A fact changes | Old and new text both match the query | The new fact supersedes the old one; history is kept |
| Old information | Ranks the same forever | Decays unless someone confirms it |
| Two agents disagree | Goes unnoticed | Both statements are kept with their source; divergent facts about a subject are flagged for a human |
| Provenance | Usually none | Source agent, confidence and four timestamps on every fact |

## Architecture

```mermaid
flowchart LR
    subgraph clients["Clients"]
        cli["Agent CLIs<br/>(any MCP client)"]
        app["Python code"]
        cron["cron / timer"]
    end

    subgraph mneme["MNEME"]
        mcp["MCP server<br/>JSON-RPC 2.0 over stdio"]
        api["Python API<br/>mneme.Memory"]
        core["Core<br/>remember / recall / confirm"]
        rank["Decay ranker<br/>similarity x recency x usage"]
        lint["memory-lint<br/>stale / conflicts / near-duplicates"]
    end

    subgraph storage["Local storage"]
        sql[("SQLite<br/>bitemporal facts")]
        vec[("LanceDB<br/>1024-d vectors, hit counters")]
    end

    emb["Embedding endpoint<br/>bge-m3 via Ollama API"]
    report["memory-health.md"]

    cli --> mcp --> core
    app --> api --> core
    cron --> lint
    core --> sql
    core --> vec
    core --> emb
    core --> rank
    lint --> sql
    lint --> vec
    lint --> report
```

SQLite is the source of truth for what is true and when. LanceDB holds one vector and one usage counter per fact; the vectors can be re-embedded from SQLite at any time. The MCP server speaks protocol revision `2024-11-05` directly (newline-delimited JSON-RPC 2.0 over stdio) and has no MCP SDK dependency.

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

old = mem.remember("api-gateway", "listens_on", "port 8080", source_agent="claude")
new = mem.remember("api-gateway", "listens_on", "port 9000", source_agent="codex")
# `old` is now closed (valid_to is set) and new.supersedes == old.id

for hit in mem.recall("which port does the gateway use?", top_k=3):
    print(f"{hit.score:.3f}  {hit.fact.subject} {hit.fact.predicate} {hit.fact.object}")

mem.confirm(new.id)              # still true: resets the decay clock
mem.stale(days=30)               # active facts nobody has confirmed for 30 days
mem.conflicts()                  # same subject, different object, different agents
mem.search_facts("api-gateway")  # full history, superseded facts included

# bge-m3 is multilingual; nothing changes for non-English facts
mem.remember("Ρέθυμνο", "βρίσκεται_σε", "Κρήτη")
mem.recall("πού είναι το Ρέθυμνο;")
```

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

One table, `facts`. Facts are never deleted and their content is never edited: a change is a new row that closes the old one.

| Column | Meaning |
|---|---|
| `id` | 12-character hex identifier |
| `subject`, `predicate`, `object` | The fact itself |
| `valid_from`, `valid_to` | Valid time: when the fact became true and when it stopped. `valid_to IS NULL` means it holds now |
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
    Active --> Superseded: remember with same subject and predicate
    Stale --> Superseded: remember with same subject and predicate
    Superseded --> [*]: kept as history
```

`Stale` is derived at query time from `confirmed_at`; it is not a stored state.

## MCP tools reference

### Memory tools

| Tool | Arguments | Behaviour |
|---|---|---|
| `remember` | `subject`, `predicate`, `object`, `source_agent="manual"`, `confidence=1.0` | Stores a fact and indexes its embedding. Any active fact with the same subject and predicate is closed and linked through `supersedes`, whichever agent wrote it. |
| `recall` | `query`, `top_k=5` | Semantic recall. Fetches the `3 x top_k` nearest facts by cosine distance, re-ranks them by decay score, returns the best `top_k` and increments their hit counters. Superseded facts are returned too, marked as closed. |
| `confirm` | `fact_id` | Marks a fact as still true by refreshing `confirmed_at`, which resets its decay clock. |
| `stale` | `days=30` | Lists active facts that have not been confirmed for `days` days, oldest first. |
| `conflicts` | none | Lists pairs of active facts about the same subject with different objects asserted by different agents. Read-only: resolution is left to a human. |
| `search_facts` | `subject` | Returns every fact, current and historical, whose subject matches exactly or as a substring, ordered by subject and then chronologically. |
| `memory_health` | none | Totals: facts, active, stale, conflicts, vector rows, time of last write. |

### Corpus tools (optional)

Four read-only search tools carried over from the AXONOS deployment. They query indexes that MNEME does not build and are registered only when those stores are configured. Expected schemas are described in [docs/corpus-tools.md](docs/corpus-tools.md).

| Tool | Arguments | Behaviour |
|---|---|---|
| `search_code` | `query`, `k=6` | BM25 search (SQLite FTS5) over an index of source code and notes. |
| `search_conversations` | `query`, `k=6` | BM25 search over indexed agent session transcripts. |
| `search_docs` | `query`, `k=6` | Vector search over a document corpus stored in DuckDB. Needs the `corpus` extra. |
| `data_health` | none | Counts, freshness and orphaned entries for each index. |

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

## memory-lint

```bash
mneme lint
```

Writes a Markdown report (`memory-health.md`) and prints a one-line JSON summary, which makes it easy to run from cron or a timer and alert on the numbers. Example output:

```json
{"active": 128, "stale": 9, "conflicts": 2, "near_duplicates": 3, "report": "/home/you/.local/state/mneme/memory-health.md"}
```

| Check | Rule |
|---|---|
| Stale | Active facts not confirmed for more than 30 days |
| Conflicts | Active facts with the same subject, different objects and different source agents |
| Near-duplicates | Pairs of active facts whose embeddings have cosine similarity above 0.92 |

The linter opens SQLite read-only and never modifies memory.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `MNEME_HOME` | `~/.local/state/mneme` | Directory holding `memory.db` and `memory-vectors/` |
| `MNEME_EMBED_URL` | `http://127.0.0.1:11434/api/embed` | Ollama-compatible embedding endpoint |
| `MNEME_EMBED_MODEL` | `bge-m3` | Embedding model name |
| `MNEME_EMBED_DIM` | `1024` | Vector dimension; must match the model |
| `MNEME_DECAY_DAYS` | `90` | Decay constant `T` |
| `MNEME_STALE_DAYS` | `30` | Staleness threshold used by `stale` and the linter |
| `MNEME_DUP_THRESHOLD` | `0.92` | Cosine similarity above which two facts are reported as near-duplicates |

## Status and limitations

MNEME is at version 0.1.0 and should be treated as alpha. It was extracted from the memory layer of AXONOS, a personal multi-agent setup in which one server exposes the same memory to five agent CLIs. The API may change before 1.0.

- Local-first and single-machine: one SQLite file, no network server, no authentication, no sync between machines.
- Conflict detection is structural, not semantic. It compares subjects and objects, so it can over-report when two agents record different attributes of the same subject.
- A later `remember` with the same subject and predicate always wins, whichever agent wrote the earlier fact. Conflicts are reported only between facts that are both still active.
- Near-duplicate detection compares every pair of active facts. That is fine for a personal store of a few thousand facts and unsuitable for millions.
- `confidence` is stored and reported but is not yet part of the ranking score.
- `confirmed_at` keeps only the most recent confirmation, not a log of all of them.
- Ranking rewards facts that were returned before, which is a deliberate feedback loop and can entrench early results.
- Embeddings need a running Ollama-compatible endpoint. No model is bundled.

## Roadmap

- Time-travel queries: `recall(..., as_of=...)` to ask what was believed on a given date
- Predicate-aware conflict detection
- Confirmation log and confidence-weighted ranking
- Pluggable embedders beyond the Ollama API

## Contributing

Issues and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) first; it covers the development setup, the test suite and the commit conventions.

```bash
pip install -e ".[dev]"
pytest
ruff check .
```

## License

MIT. See [LICENSE](LICENSE).

Mneme (Μνήμη) is the Greek word for memory and the name of the Muse of memory. Built by Aggelos Frantzeskakis in Rethymno, Crete: [portfolio.axonos.dev](https://portfolio.axonos.dev).
