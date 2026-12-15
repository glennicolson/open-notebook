# ADR-032: A knowledge graph per notebook, in SurrealDB graph tables

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-031](ADR-031-chat-turn-pipeline.md), [ADR-020](ADR-020-privacy-ledger-and-local-only.md)

## Context

Questions that connect things ("how is X related to Y across these papers?") are poorly served by passages ranked one by one: the passages that link X and Y may match neither well. LightRAG-style graph retrieval answers them by extracting entities and relations once and following them at question time. It needed a place to store the graph, a way to build it without blocking anything, and a retrieval mode that fits the chat pipeline of ADR-031.

## Decision

- **Storage is SurrealDB itself** (migration 47): `kg_entity` (name, normalized name unique per notebook, type, description, mention count, optional embedding), `kg_relation` as a `RELATION kg_entity -> kg_entity` (description, keywords, weight; one per pair), `kg_mention` as `RELATION kg_entity -> source` with the chunk order, and `kg_build` for progress. Events delete a notebook's graph with the notebook and a source's mentions with the source.
- **Building is a background command** (`build_knowledge_graph`), started from the notebook's **Knowledge graph** dialog. Each chunk (`source_embedding` row) goes to the transformation model with a Prompter template asking for entities and relations as JSON. Entities merge by normalized name, relations by endpoint pair. Runs are incremental (a chunk whose hash is recorded is skipped) and read at most 400 chunks, so a large notebook is built over several runs and each run's cost is bounded.
- **Retrieval needs no model call.** Question terms match entity names and descriptions (local) and relation keywords and descriptions (global), optionally with entity embeddings; the chunks those entities are mentioned in become a ranking that is fused with vector and full-text rankings (ADR-031). The strongest relations are also given to the model as short facts.
- **"Knowledge graph" is a retrieval mode** of the notebook's chat settings. Without a graph it falls back to hybrid retrieval and says so in the retrieval steps.

## Consequences

- No graph database to run, back up or restore: the graph is in the normal backup and goes with the notebook.
- Building costs one model call per chunk. Local-only mode applies to it like any other model call, and the privacy ledger records it.
- Extraction quality depends on the transformation model; small local models produce sparser graphs.
- The graph view is a simple force layout of the top entities, meant for inspection, not editing.

## Alternatives considered

- **A separate graph store (Neo4j, NetworkX files)**: another service or another file outside backups, for a feature SurrealDB's relations already cover.
- **Extracting at question time**: a model call per chunk per question; too slow and too costly.
- **Building on every new source automatically**: the cost would be invisible; building is an explicit action that shows its progress.
