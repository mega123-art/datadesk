# ADR-0002: Search stack and retrieval models

- Status: Accepted
- Date: 2026-12-13

## Context
Hybrid retrieval (blueprint L1512–1869) needs keyword search, meaning search and reranking.
Standard Postgres has no BM25. The development machine has no graphics card.

## Options considered
- Keyword: built-in `ts_rank`; `pg_textsearch`; VectorChord-BM25 (AGPL); a separate search engine.
- Models: local (nomic-embed-text, MiniLM reranker); Voyage API; OpenAI API.

## Decision
- Postgres 17 with pgvector and `pg_textsearch` 1.6.1 for BM25.
- Voyage API: `voyage-4` embeddings; reranker (`rerank-2.5` or `rerank-3`) chosen after checking
  current pricing.
- Models sit behind an adapter. Each stored vector records its model. Tests use a fake model.
- Starting values, to tune: exact vector search; memories kept whole; documents in about
  400-token chunks with 50 overlap; 50 results per search, 30 reranked, about 8 to the model.

## Consequences
- Text sent for embedding or reranking leaves the machine.
- Retrieval needs a network connection and an API key; the provider can retire a model.
- The database image is built locally (`docker/db/Dockerfile`, amd64 only).

## Revisit if
- Data must not leave the machine.
- The benchmark (task 1.15) shows another model does better, or cost or rate limits bite.
