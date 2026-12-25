# FOLIO Enrich

**Tag every legal document with precise, machine-readable legal concepts, individuals, and relationships — automatically.**

Legal documents contain thousands of concepts buried in dense prose: causes of action, contract terms, regulatory frameworks, named entities, and inter-concept relationships. FOLIO Enrich reads your documents, identifies those concepts, maps each one to the [FOLIO ontology](https://github.com/FOLIO-Ontology/FOLIO) (18,000+ standardized legal concepts), extracts named individuals (citations, parties, dates, amounts) and OWL object properties (legal verbs and relationships), scores confidence, and exports structured results in 15 formats — all through a single API call.

Upload complaints, contracts, or regulatory filings.

Seconds later, receive a structured annotation layer that machines can search, filter, sort, and analyze.

---

## Table of Contents

- [Features](#features)
- [Architecture](#architecture)
- [Pipeline Stages](#pipeline-stages)
- [Quick Start](#quick-start)
- [Configuration](#configuration)
- [API Reference](#api-reference)
- [Export Formats](#export-formats)
- [Frontend](#frontend)
- [LLM Integration](#llm-integration)
- [Embedding & Semantic Search](#embedding--semantic-search)
- [Confidence Scoring](#confidence-scoring)
- [Individual Extraction](#individual-extraction)
- [Property Extraction](#property-extraction)
- [Metadata Extraction](#metadata-extraction)
- [Document Type Detection](#document-type-detection)
- [Synthetic Document Generation](#synthetic-document-generation)
- [Testing](#testing)
- [Project Structure](#project-structure)
- [Dependencies](#dependencies)
- [License](#license)

---

## Features

- **Multi-format ingestion** — PDF, DOCX, HTML, Markdown, RTF, email (EML/MSG), and plain text
- **Dual-path enrichment** — spaCy EntityRuler and LLM concept extraction run in parallel, then reconcile
- **FOLIO ontology mapping** — resolves every annotation to a FOLIO IRI with multi-candidate backup lists
- **Multi-branch classification** — assigns multiple FOLIO branch categories per concept with nested same-type span support
- **Individual extraction** — three-path hybrid (eyecite/citeurl citations, 14 regex/spaCy extractors, LLM class linking) for OWL individuals
- **Property extraction** — Aho-Corasick + LLM identification of OWL ObjectProperties (legal verbs and relationships) with domain/range/inverse linking
- **28-field metadata extraction** — pipeline-aware context engineering extracts parties, dates, courts, claims, attorneys, and more
- **Document type detection** — early parallel LLM classification with post-pipeline quality cross-check
- **Calibrated confidence scoring** — graduated initial scores, contextual LLM reranking, branch judge blending, and embedding triage across 5 stages
- **Containment-aware dedup** — nested spans (A inside B) survive across all stages; partial overlaps resolve to longer match
- **15 export formats** — JSON, JSON-LD, XML, CSV, JSONL, Parquet, Elasticsearch bulk, Neo4j CSV, RAG chunks, RDF/Turtle, brat standoff, HTML, Excel, and shared-schema propositions (JSON and NDJSON)
- **Real-time streaming** — Server-Sent Events (SSE) for live pipeline progress including individuals, properties, and document type
- **Annotation lifecycle** — promote, reject, restore, cascade-promote, and bulk-reject operations with full lineage tracking
- **Per-task LLM routing** — assign different LLM providers to 9 pipeline tasks (classifier, extractor, concept, branch judge, area of law, synthetic, individual, property, document type)
- **14 LLM providers** — OpenAI, Anthropic, Google Gemini, Mistral, Cohere, Meta Llama, Groq, xAI, GitHub Models, Ollama, LM Studio, Llamafile, and custom OpenAI-compatible endpoints
- **Semantic search** — FAISS-backed embedding index for fast concept lookup and conflict resolution
- **Synthetic document generation** — LLM-powered generation of realistic legal test documents across 40+ document types
- **Legal citation parsing** — eyecite + citeurl integration for citation extraction and URL resolution
- **Feedback system** — per-annotation user feedback with aggregated insights dashboard
- **Dark-themed UI** — single-file browser frontend with concept graph visualization (Cytoscape), individual/property tabs, multi-branch overlays, and polyhierarchy tree views

---

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│                    Frontend (index.html)                     │
│        Vanilla JS · Dark theme · Cytoscape graph viz         │
│  Tabs: Annotated Text · Concepts · Individuals · Properties  │
│            Triples · Metadata · Export · Insights            │
└───────────────────────────┬──────────────────────────────────┘
                            │ REST + SSE
┌───────────────────────────▼──────────────────────────────────┐
│                       FastAPI Backend                        │
├──────────────────────────────────────────────────────────────┤
│  Middleware: Rate Limit → Security → CORS → Error Handler    │
├──────────────────────────────────────────────────────────────┤
│  Routes: /enrich · /export · /concepts · /synthetic          │
│          /feedback · /settings · /health                     │
├──────────────────────────────────────────────────────────────┤
│      Pipeline Orchestrator  (16 stages · 8 UI stations)      │
│                                                              │
│  Phase 1 — Sequential                                        │
│    1. Ingestion         → UI: Ingest                         │
│    2. Normalization     → UI: Normalize                      │
│                                                              │
│  Phase 2 — Parallel (run concurrently)                       │
│    3. EntityRuler       → UI: String                         │
│    4. LLM Concept       → UI: LLM Extract                    │
│    5. EarlyIndividual   → UI: String                         │
│    6. EarlyProperty     → UI: String                         │
│    7. DocumentType      → UI: LLM Extract                    │
│                                                              │
│  Phase 3 — Sequential (post-parallel)                        │
│    8. Reconciliation    → UI: Resolve                        │
│    9. Resolution        → UI: Resolve                        │
│   10. Contextual Rerank → UI: Resolve                        │
│   11. Branch Judge      → UI: Judge                          │
│   12. String Match      → UI: Match                          │
│   13. LLM Individual    → UI: Finalize                       │
│   14. LLM Property      → UI: Finalize                       │
│   15. Dependency        → UI: Finalize                       │
│   16. Metadata          → UI: Finalize                       │
│                                                              │
│  Post-pipeline          → UI: Finalize                       │
│    Area of Law · Document Type Quality Check                 │
├──────────────────────────────────────────────────────────────┤
│  Services: FOLIO · Embedding · LLM Registry · Individual ·   │
│            Property · Quality · Job Store                    │
├──────────────────────────────────────────────────────────────┤
│  Storage: ~/.folio-enrich/jobs/ (JSON, atomic writes)        │
└──────────────────────────────────────────────────────────────┘
```

---

## Pipeline Stages

The pipeline runs in three phases with 5 parallel stages and 9 sequential post-parallel stages. LLM-dependent stages are automatically skipped when no LLM is configured.

In the UI's live progress journey these 16 backend stages roll up into **8 user-facing stations** — **Ingest → Normalize → String → LLM Extract → Resolve → Judge → Match → Finalize**. The **UI Station** column shows which station each backend stage appears under (several parallel/post stages share a station).

| # | Backend Stage | UI Station | Phase | Description |
|---|---------------|------------|-------|-------------|
| 1 | **Ingestion** | Ingest | Pre-parallel | Converts PDF, DOCX, HTML, Markdown, RTF, email, or plain text to raw text |
| 2 | **Normalization** | Normalize | Pre-parallel | Chunks text into semantic chunks, builds sentence index |
| 3 | **EntityRuler** | String | Parallel | spaCy pattern matching against FOLIO preferred and alternative labels |
| 4 | **LLM Concept** | LLM Extract | Parallel | LLM-based concept extraction per chunk (runs concurrently with EntityRuler) |
| 5 | **EarlyIndividual** | String | Parallel | Citation parsing (eyecite/citeurl) + 14 regex/spaCy entity extractors |
| 6 | **EarlyProperty** | String | Parallel | Aho-Corasick automaton matching FOLIO ObjectProperty labels |
| 7 | **DocumentType** | LLM Extract | Parallel | LLM identifies what the document "calls itself" from title/header |
| 8 | **Reconciliation** | Resolve | Post-parallel | Merges EntityRuler + LLM results using embedding-powered triage |
| 9 | **Resolution** | Resolve | Post-parallel | Resolves concept text to FOLIO IRIs with multi-candidate backup lists |
| 10 | **Contextual Rerank** | Resolve | Post-parallel | LLM reranking using full document context (50/50 blend with pipeline score) |
| 11 | **Branch Judge** | Judge | Post-parallel | LLM assigns FOLIO branch categories for ambiguous concepts (70/30 blend) |
| 12 | **String Match** | Match | Post-parallel | Aho-Corasick matching with containment-aware dedup and multi-branch keying |
| 13 | **LLM Individual** | Finalize | Post-parallel | LLM links individuals to resolved OWL class annotations |
| 14 | **LLM Property** | Finalize | Post-parallel | LLM identifies properties with domain/range cross-linking |
| 15 | **Dependency** | Finalize | Post-parallel | spaCy dependency parsing to extract subject-predicate-object triples |
| 16 | **Metadata** | Finalize | Post-parallel | LLM extracts 28 metadata fields using full pipeline context |

**Post-pipeline** (UI station: Finalize): Area of Law assessment classifies legal domains. Document Type quality cross-check validates findings against pipeline output.

### Shared matching library (`folio-resolve`)

The deterministic FOLIO matching core is consumed from the pinned **[`folio-resolve`](https://github.com/damienriehl/folio-resolve)** library rather than a local fork (see `folio-resolve/docs/migration/SCHEDULE.md`). folio-enrich's former `search.py` scorer (word-order-invariant relevance, stopwords, legal expansions — "ported from folio-mapper") and its reconciler now delegate to the library's single source of truth. **Concept resolution** (`ResolutionStage`) uses the library's `LabelResolver` (decompose-first for compound headings, calibrated whole-string bar, branch-carrying results) as the primary policy, with the 7-strategy `multi_strategy_search` retained as a recall fallback, and the library's `PlaceNameGate` + alias blocklist applied at the boundary so generic terms no longer mis-map to place/governmental-body labels. A committed golden-baseline harness and classified-delta comparator guard the swap — see `backend/migration/README.md`.

---

## Quick Start

### Prerequisites

- Python 3.11+
- A spaCy English model (`en_core_web_sm`)

### Installation

```bash
# Clone the repository
git clone https://github.com/alea-institute/folio-enrich.git
cd folio-enrich/backend

# Create virtual environment and install dependencies
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# Download spaCy model
python -m spacy download en_core_web_sm
```

### Running the Server

```bash
cd backend
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8731 --reload
```

The API is now available at `http://localhost:8731`. Open `frontend/index.html` in a browser for the UI.

### Basic Usage

```bash
# Submit a document for enrichment
curl -X POST http://localhost:8731/enrich \
  -H "Content-Type: application/json" \
  -d '{"text": "The plaintiff filed a motion for summary judgment in the District Court."}'

# Check job status (replace JOB_ID)
curl http://localhost:8731/enrich/JOB_ID

# Export results as JSON-LD
curl http://localhost:8731/enrich/JOB_ID/export?format=jsonld

# Stream pipeline progress via SSE
curl http://localhost:8731/enrich/JOB_ID/stream
```

---

## Configuration

All settings use environment variables with the `FOLIO_ENRICH_` prefix. Managed via [pydantic-settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/).

### Core Settings

| Variable | Default | Description |
|----------|---------|-------------|
| `FOLIO_ENRICH_JOBS_DIR` | `~/.folio-enrich/jobs` | Job storage directory |
| `FOLIO_ENRICH_MAX_UPLOAD_SIZE` | `52428800` (50 MB) | Maximum upload size in bytes |
| `FOLIO_ENRICH_MAX_CONCURRENT_JOBS` | `10` | Maximum concurrent pipeline jobs |
| `FOLIO_ENRICH_JOB_RETENTION_DAYS` | `30` | Days before jobs are auto-cleaned |
| `FOLIO_ENRICH_REVIEW_SETS_ENABLED` | `false` | Set to `true` before starting the server to enable review-set imports, the review queue, and verdict exports. |

### LLM Settings

| Variable | Default | Description |
|----------|---------|-------------|
| `FOLIO_ENRICH_LLM_PROVIDER` | `google` | Global default LLM provider |
| `FOLIO_ENRICH_LLM_MODEL` | `gemini-3-flash` | Global default model |
| `FOLIO_ENRICH_OPENAI_API_KEY` | — | OpenAI API key |
| `FOLIO_ENRICH_ANTHROPIC_API_KEY` | — | Anthropic API key |
| `FOLIO_ENRICH_GOOGLE_API_KEY` | — | Google Gemini API key |
| `FOLIO_ENRICH_REQUIRE_USER_API_KEY` | `false` | Bring-your-own-key mode. When `true`, a server-stored API key is **never** used to serve enrichment requests, and `PUT /settings` will **not persist** an API key — every visitor supplies their own key, which the browser keeps in `localStorage` and sends per-request only. Set this on public deployments so anonymous users can't spend the operator's key. |

#### Per-Task LLM Overrides

Each pipeline task can use a different provider/model:

| Variable Pattern | Example |
|-----------------|---------|
| `FOLIO_ENRICH_LLM_{TASK}_PROVIDER` | `FOLIO_ENRICH_LLM_CLASSIFIER_PROVIDER=anthropic` |
| `FOLIO_ENRICH_LLM_{TASK}_MODEL` | `FOLIO_ENRICH_LLM_CLASSIFIER_MODEL=claude-sonnet-4-6` |

Tasks: `CLASSIFIER`, `EXTRACTOR`, `CONCEPT`, `BRANCH_JUDGE`, `AREA_OF_LAW`, `SYNTHETIC`, `INDIVIDUAL`, `PROPERTY`, `DOCUMENT_TYPE`

### Individual & Property Extraction Settings

| Variable | Default | Description |
|----------|---------|-------------|
| `FOLIO_ENRICH_INDIVIDUAL_EXTRACTION_ENABLED` | `true` | Enable individual (named entity) extraction |
| `FOLIO_ENRICH_INDIVIDUAL_REGEX_ONLY` | `false` | Skip LLM class linking, use only regex/spaCy |
| `FOLIO_ENRICH_PROPERTY_EXTRACTION_ENABLED` | `true` | Enable property (verb/relation) extraction |
| `FOLIO_ENRICH_PROPERTY_REGEX_ONLY` | `false` | Skip LLM property identification, use only Aho-Corasick |

### Embedding Settings

| Variable | Default | Description |
|----------|---------|-------------|
| `FOLIO_ENRICH_EMBEDDING_PROVIDER` | `local` | Embedding provider (`local`, `ollama`, `openai`) |
| `FOLIO_ENRICH_EMBEDDING_MODEL` | `all-MiniLM-L6-v2` | Embedding model name |
| `FOLIO_ENRICH_EMBEDDING_DISABLED` | `false` | Disable embedding features entirely |
| `FOLIO_ENRICH_SEMANTIC_SIMILARITY_THRESHOLD` | `0.80` | Minimum similarity for conflict resolution |

### Chunking Settings

| Variable | Default | Description |
|----------|---------|-------------|
| `FOLIO_ENRICH_MAX_CHUNK_CHARS` | `3000` | Maximum characters per text chunk |
| `FOLIO_ENRICH_CHUNK_OVERLAP_CHARS` | `200` | Overlap between adjacent chunks |

### Rate Limiting

| Variable | Default | Description |
|----------|---------|-------------|
| `FOLIO_ENRICH_RATE_LIMIT_REQUESTS` | `60` | Max requests per window |
| `FOLIO_ENRICH_RATE_LIMIT_WINDOW` | `60` | Window size in seconds |

### Connecting folio-insights

The Propositions tab can show each proposition's status in a [folio-insights](https://github.com/alea-institute/folio-insights) corpus (present or not, epistemic status, contested/superseded, related and contesting shards). Every proposition carries a `content_iri` (`urn:folio:shard/<32 hex>`) equal to the insights shard IRI for the same source and span, so lookups need no mapping table. Status lookups are read-only; when the bridge is not configured or unreachable, the tab shows a muted banner and the review workflow is unaffected.

| Variable | Default | Description |
|----------|---------|-------------|
| `FOLIO_ENRICH_INSIGHTS_API_URL` | `""` | Base URL of the folio-insights server (http/https). Empty = not connected |
| `FOLIO_ENRICH_INSIGHTS_CORPUS` | `""` | Corpus name to query. Empty = the insights default corpus |
| `FOLIO_ENRICH_INSIGHTS_API_TOKEN` | `""` | Sent as `Authorization: Bearer <token>` when set; never logged or returned to the browser |
| `FOLIO_ENRICH_INSIGHTS_TIMEOUT_SECONDS` | `3.0` | Per-request timeout for insights calls |

Endpoints: `GET /enrich/{job_id}/insights-status` (corpus status for the job's propositions; lookups are chunked at 500 IRIs) and `GET /insights/health` (proxied insights health, or the not-configured state). Both return a typed `state` of `connected`, `not_configured`, `unreachable` or `error`.

### After a job: review, then push to folio-insights

Each job carries two independent choices that apply once the pipeline finishes:

- **Review before continuing** (or skip review). With review on, the job waits in `awaiting_review` until someone completes or skips the review.
- **Push to folio-insights** (or don't). A push sends the job's `?format=propositions` record (the same shared-schema JSON the pull export serves, all propositions) to `POST {INSIGHTS_API_URL}/api/bridge/v1/ingest?corpus=<corpus>&framework_id=<id>`. With review on, the push waits until the review is completed.

Re-pushing is safe: shard IRIs are content-addressed, so insights reports already-ingested propositions as `existing` instead of duplicating them. The pull path (`GET /enrich/{job_id}/export?format=propositions`) is unchanged.

**Where the choices come from.**

- **In the browser**, the left panel's "Next job" card shows both toggles, prefilled from this browser's preferences (localStorage `postJobReview` / `postJobPush`, edited in Settings → After each job). Changing a toggle there affects only the next job. When the job finishes, the same card ("This job") shows the review and push status and lets you change either choice for that job. "Complete review" appears in the card and in the Propositions tab while a review is pending, and "Retry push" appears after a failed push.
- **API callers** send `review_before_continuing` and `push_to_insights` (booleans) with `POST /enrich`. A field left out falls back to the server defaults below.

**Who may push.** A push writes into the shared insights corpus with the operator's insights token, so every push trigger needs the same annotation access as gold writes. In local mode (no `FOLIO_ENRICH_ANNOTATION_TOKEN`, `FOLIO_ENRICH_ADMIN_TOKEN` or Cloudflare Access) everything is open. Otherwise the caller needs a Cloudflare Access login, an `X-Annotation-Token` / `X-Admin-Token` header, or the browser's annotation-access cookie (set by `POST /gold/access`, now scoped to `/gold` and `/enrich`, same-origin only):

- `POST /enrich` with `push_to_insights: true` is refused with `403` without access, and the server push default never applies to such callers (their jobs are "not requested").
- `PATCH .../post-job` turning push on, and `POST .../insights-push`, return `403` without access. Review changes and turning push off need no push access; completing or skipping a review starts a push that was already authorized when it was requested.
- Changing `post_job_review_default` / `post_job_push_default` through `PUT /settings` needs `X-Admin-Token` when `FOLIO_ENRICH_ADMIN_TOKEN` is set (the rest of `PUT /settings` is unchanged).
- `GET /enrich/push-access` tells the browser whether it may push (`push_allowed`, `insights_configured`; no secrets). Without access the push toggle is disabled with a short explanation.

| Variable | Default | Description |
|----------|---------|-------------|
| `FOLIO_ENRICH_POST_JOB_REVIEW_DEFAULT` | `false` | Server default for `review_before_continuing` (also `GET`/`PUT /settings` `post_job_review_default`) |
| `FOLIO_ENRICH_POST_JOB_PUSH_DEFAULT` | `false` | Server default for `push_to_insights` (also `post_job_push_default`) |
| `FOLIO_ENRICH_INSIGHTS_FRAMEWORK_ID` | `""` | Optional `framework_id` sent with each push; empty = omitted |
| `FOLIO_ENRICH_INSIGHTS_PUSH_TIMEOUT_SECONDS` | `30.0` | Timeout for one push request |

The push reuses `FOLIO_ENRICH_INSIGHTS_API_URL`, `_CORPUS` and `_API_TOKEN` from the table above.

The job's `post_job` object records the state: `review_status` (`pending_job`, `awaiting_review`, `completed`, `not_required`) and `push_status` (`not_requested`, `waiting_for_job`, `waiting_for_review`, `pending`, `pushed`, `failed`, `not_configured`), plus `push_attempts`, `last_push_at`, `last_push_error` (a sanitized message that never contains the URL or token) and `last_push_report` (the insights `created` / `existing` / `skipped` / `refused` counts). A failed push is not retried automatically; use the retry route. A push that was `pending` when the process died (or whose result could not be saved) is reported as `failed` with "Push was interrupted; retry." when the state is read, and a startup sweep does the same and also runs the post-job step for completed jobs that never got it. A pipeline job that **fails** gets no review and no push. Turning push off while a push is in flight records `push: not_requested` but keeps the truthful final `push_status` (shown in the chip). User changes made at any time, even while the pipeline is still saving the job, are never rolled back: the state carries a `revision`, and the job store keeps the newest one. Jobs saved before this feature have no `post_job` and behave as "no review, no push".

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/enrich/{job_id}/post-job` | Current review/push state |
| `GET` | `/enrich/push-access` | Whether this caller may push (`push_allowed`, `insights_configured`) |
| `PATCH` | `/enrich/{job_id}/post-job` | Change `review_before_continuing` / `push_to_insights` for this job (allowed before completion too). Turning push on (needs push access) starts it unless a review is pending; turning review off while it is pending skips it |
| `POST` | `/enrich/{job_id}/review/complete` | Mark the review completed; a waiting push starts |
| `POST` | `/enrich/{job_id}/insights-push` | Retry only (needs push access): allowed when `push_status` is `failed`, `not_configured` or an interrupted `pending`; otherwise `409` (request a push with `PATCH`) |

---

## API Reference

### Enrichment

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/enrich` | Submit a document for enrichment (returns `202` with `job_id`) |
| `GET` | `/enrich/{job_id}` | Get job status and results (includes annotations, individuals, properties) |
| `GET` | `/enrich/{job_id}/stream` | SSE stream of pipeline progress |
| `GET` | `/enrich/{job_id}/propositions/{ref}` | Look up propositions by legacy id or URL-encoded content IRI (always a list) |
| `GET` | `/enrich/branches` | List all FOLIO branches with display colors |

### Annotation Management

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/enrich/{job_id}/annotations/{id}/promote` | Promote a backup concept to primary |
| `POST` | `/enrich/{job_id}/annotations/{id}/reject` | Dismiss an annotation as a false positive |
| `POST` | `/enrich/{job_id}/annotations/{id}/restore` | Restore a dismissed annotation |
| `POST` | `/enrich/{job_id}/cascade-promote` | Bulk promote a concept across all matching annotations |
| `POST` | `/enrich/{job_id}/annotations/bulk-reject` | Bulk reject all annotations with a given IRI |
| `GET` | `/enrich/{job_id}/annotations/{id}/lineage` | Full event history for an annotation |

### Export

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/enrich/{job_id}/export?format=json` | Export results in any of the 15 supported formats |

Query parameters: `format` (required), `include_dismissed` (default `false`)

All export formats except `propositions` and `propositions-ndjson` include annotations, individuals, and properties sections.

### Concepts

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/concepts/{iri_hash}` | Look up a FOLIO concept by IRI hash |
| `GET` | `/concepts/{iri_hash}/graph` | BFS entity graph around a concept |

### Synthetic Documents

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/synthetic` | Generate a synthetic legal document |
| `GET` | `/synthetic/types` | List available document types (10 categories, 40+ types) |

### Feedback

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/feedback` | Submit feedback on an annotation |
| `GET` | `/feedback/insights` | Aggregated feedback insights |
| `GET` | `/feedback/insights/csv` | Export feedback data as CSV |

### Settings

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/settings/llm/providers` | List available LLM providers |
| `GET` | `/settings/llm/models` | List models for a provider |
| `POST` | `/settings/llm/test` | Test an LLM connection |
| `GET` | `/settings/embedding/providers` | List embedding providers |

### Health

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/health` | Simple health check |
| `GET` | `/health/detail` | Detailed subsystem health (FOLIO, embedding, LLM, spaCy) |
| `GET` | `/insights/health` | folio-insights bridge health (see [Connecting folio-insights](#connecting-folio-insights)) |
| `GET` | `/enrich/{job_id}/insights-status` | Corpus status for a job's propositions |

---

## Export Formats

### Tier 1 — Text-Based

| Format | Content-Type | Description |
|--------|-------------|-------------|
| `json` | `application/json` | Flat JSON with annotations, individuals, and properties arrays |
| `jsonld` | `application/ld+json` | JSON-LD with `@context` for Linked Data |
| `xml` | `application/xml` | Hierarchical XML with annotation elements |
| `csv` | `text/csv` | One row per annotation |
| `jsonl` | `application/x-ndjson` | Line-delimited JSON |

### Tier 2 — Specialized

| Format | Content-Type | Description |
|--------|-------------|-------------|
| `parquet` | `application/octet-stream` | Apache Parquet columnar format |
| `elasticsearch` | `application/x-ndjson` | Elasticsearch bulk indexing format |
| `neo4j` | `text/csv` | CSV formatted for Neo4j graph import |
| `rag` | `application/json` | RAG-optimized chunks with embedded annotations |
| `rdf` | `text/turtle` | RDF/Turtle for Semantic Web integration |
| `brat` | `text/plain` | brat standoff annotation format |
| `html` | `text/html` | Interactive HTML with styled tooltips and confidence bars |
| `excel` | `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` | Spreadsheet with color-coded confidence |
| `propositions` | `application/json` | Shared-schema `PropositionDocumentRecord` (folio-propositions schema v4) for folio-insights |
| `propositions-ndjson` | `application/x-ndjson` | The same record streamed: a `header` line, then one `proposition` line each |

BRAT exports are UTF-8 standoff annotation data (`.ann`) for use with annotation tools.

### Proposition identity and folio-insights export

Each proposition carries two identities:

- **`id`** is the job-scoped legacy uuid5 over `(job id, start, end, type)`. Gold annotation sessions key on it, so the same text in two jobs gets two ids.
- **`content_iri`** (`urn:folio:shard/<32 hex>`) is the cross-document identity shared with folio-insights. It hashes the normalized `(source URI, span text)` with the frozen `folio_propositions.content_iri` recipe, so it equals the folio-insights shard IRI for the same span.

The source URI is the `source_uri` field of `POST /enrich` when the caller supplies one (absolute URI, at most 2048 characters). Otherwise it is `urn:sha256:<digest>` of the canonical text. The stage records it in `metadata.proposition_source_uri`. Jobs saved before content IRIs existed are stamped when read, for export and lookup; the stored job file is not rewritten.

`format=propositions` emits one validated record with `document_id` (the gold `document_id` when the job belongs to a gold record, else the job id), `source_uri`, `generator`, and `document_metadata`. To build the folio-insights end-to-end fixture without an LLM, run `backend/scripts/export_insights_fixture.py`; its docstring has the command.

---

## Frontend

The frontend is a single-file SPA at `frontend/index.html` — no build step required.

**Capabilities:**
- Drag-and-drop document upload (or paste text directly)
- Real-time pipeline progress via SSE with progressive rendering
- Annotation viewer with ranked concept candidates and confidence bars
- Color-coded FOLIO branch badges (Actor, Area of Law, Document, Engagement, Event, Location, etc.)
- Multi-branch overlays with stacked gradient borders and colored dot indicators
- Polyhierarchy tree views for multi-parent concept hierarchies
- Individuals tab with citation details, entity cards, and OWL class links
- Properties tab with verb/relation cards showing definition, domain/range, and inverse
- Document type banner with confidence indicator
- "N sources agree" badges for multi-source annotation confirmation
- Annotation state management (preliminary / confirmed / rejected)
- Concept graph visualization using Cytoscape with Dagre layout
- Right detail panel with concept info, entity graph, and ancestry tree
- Cascade-promote and bulk-reject operations
- Export menu for all 13 formats
- LLM provider settings panel
- Dark theme

---

## LLM Integration

### Supported Providers

| Provider | Env Key Suffix | Default Model |
|----------|---------------|---------------|
| OpenAI | `OPENAI_API_KEY` | `gpt-4o` |
| Anthropic | `ANTHROPIC_API_KEY` | `claude-sonnet-4-6` |
| Google Gemini | `GOOGLE_API_KEY` | `gemini-3-flash-preview` |
| Mistral | `MISTRAL_API_KEY` | `mistral-medium-latest` |
| Cohere | `COHERE_API_KEY` | `command-a-03-2025` |
| Meta Llama | `META_API_KEY` | — |
| Groq | `GROQ_API_KEY` | — |
| xAI (Grok) | `XAI_API_KEY` | — |
| GitHub Models | `GITHUB_TOKEN` | — |
| Ollama | — (local) | — |
| LM Studio | — (local) | — |
| Llamafile | — (local) | — |
| Custom endpoint | `CUSTOM_API_KEY` | — |

### LLM Pipeline Tasks

Each task can be independently routed to a different provider:

| Task | Pipeline Role |
|------|--------------|
| **Classifier** | Document type classification |
| **Extractor** | Structured metadata field extraction (28 fields) |
| **Concept** | Legal concept identification from text chunks |
| **Branch Judge** | FOLIO branch category assignment for ambiguous concepts |
| **Area of Law** | Post-pipeline legal domain classification |
| **Individual** | OWL individual class linking |
| **Property** | OWL ObjectProperty identification with domain/range |
| **Document Type** | Early parallel document self-identification |
| **Synthetic** | Test document generation |

The pipeline degrades gracefully — LLM-dependent stages are skipped when no provider is available, and the EntityRuler + String Match + EarlyIndividual + EarlyProperty stages still produce useful results.

---

## Embedding & Semantic Search

At startup, FOLIO Enrich pre-computes embeddings for all FOLIO concept labels and builds a FAISS index for fast similarity search.

### Providers

| Provider | Model | Notes |
|----------|-------|-------|
| **Local** (default) | `all-MiniLM-L6-v2` | Runs on CPU, no external calls |
| **OpenAI** | `text-embedding-3-small` | Requires API key |
| **Ollama** | Configurable | Local inference server |

### Uses in the Pipeline

1. **Reconciliation** — resolves conflicts when EntityRuler and LLM disagree on a concept
2. **Semantic Ruler** — supplements pattern matching with embedding similarity
3. **Resolution** — helps find the best FOLIO IRI when exact label match fails
4. **Concept Lookup** — powers the `/concepts` API for semantic search

---

## Confidence Scoring

Annotations pass through a multi-stage confidence calibration system. Each stage blends its signal with the running score using explicit weights.

### Stage 1: EntityRuler Initial Scores

| Match Type | Base Score |
|-----------|-----------|
| Multi-word preferred label | 0.90 |
| Single-word preferred label | 0.72 |
| Multi-word alternative label | 0.65 |
| Single-word alternative label | 0.35 |

### Stage 2: Reconciliation

- If EntityRuler and LLM agree: takes the higher confidence
- If they disagree: embedding similarity breaks the tie
- LLM-only concepts enter at LLM-reported confidence

### Stage 3: Contextual Rerank (50/50 Blend)

An LLM evaluates each annotation against the full document context using a calibrated rubric:

```
new_confidence = pipeline_score * 0.5 + context_score * 0.5
```

Rubric anchors: `0.95` = unambiguous match, `0.70` = plausible, `0.40` = weak, `0.20` = likely false positive

### Stage 4: Branch Judge (70/30 Blend)

An LLM assigns the correct FOLIO branch category:

```
new_confidence = existing_confidence * 0.7 + judge_score * 0.3
```

### Stage 5: Metadata Promotion

High-confidence annotations are promoted to document-level metadata fields.

---

## Individual Extraction

FOLIO Enrich extracts OWL individuals (named instances) using a three-path hybrid approach across two pipeline stages.

### EarlyIndividualStage (Parallel, No LLM)

- **Legal citations** — eyecite parses U.S. legal citations; citeurl normalizes forms and resolves URLs
- **14 regex/spaCy extractors** — dates, monetary amounts, addresses, durations, percentages, phone numbers, emails, URLs, statutory references, court names, case numbers, organization entities, person entities, and geopolitical entities

### LLMIndividualStage (Post-Parallel)

- **Class linking** — LLM links extracted individuals to resolved OWL class annotations with confidence scores and relationship types
- **Deduplication** — merges duplicates across extraction paths

### Individual Types

| Source | Extracted Types |
|--------|----------------|
| **eyecite + citeurl** | Case citations, statutory citations, regulatory citations with normalized forms and URLs |
| **Regex/spaCy** | DATE, MONEY, DURATION, PERCENT, ADDRESS, PHONE, EMAIL, URL, STATUTE, COURT, CASE_NUMBER, ORG, PERSON, GPE |
| **LLM** | Class-linked individuals with relationship to OWL class annotations |

---

## Property Extraction

FOLIO Enrich identifies OWL ObjectProperties (legal verbs and relationships) using a two-stage approach.

### EarlyPropertyStage (Parallel, No LLM)

- **Aho-Corasick automaton** — fast multi-pattern matching against all FOLIO ObjectProperty labels
- **Containment-aware overlap resolution** — contained spans survive, partial overlaps resolve to longer match

### LLMPropertyStage (Post-Parallel)

- **Contextual identification** — LLM identifies property verbs in context with domain/range cross-linking
- **Merge and dedup** — combines with early results, deduplicates

### Property Data

Each extracted property includes:
- **FOLIO IRI** — resolved ObjectProperty identifier
- **Label and definition** — from FOLIO ontology
- **Domain and range** — OWL class constraints
- **Inverse relation** — linked inverse property (if any)
- **Alternative labels and examples** — from SKOS metadata
- **Confidence score** — extraction confidence

---

## Metadata Extraction

The Metadata stage runs last in the pipeline and uses all prior pipeline output as structured context for LLM extraction.

### 28 Extracted Fields

| Category | Fields |
|----------|--------|
| **Case identification** | `case_name`, `case_number`, `docket_entry_number`, `court`, `jurisdiction` |
| **Parties and people** | `parties` (with roles), `judge`, `attorneys` (with affiliations), `signatories`, `witnesses`, `author`, `recipient` |
| **Legal substance** | `cause_of_action`, `claim_types`, `relief_sought`, `disposition`, `standard_of_review`, `governing_law`, `procedural_posture` |
| **Dates** | `date_filed`, `date_signed`, `date_effective`, `date_due`, `dates_mentioned` |
| **Document info** | `document_title`, `related_documents`, `confidentiality`, `contract_type` |

Additional context-aware fields: `counterparties`, `term_duration`, `termination_conditions`, `consideration`, `addresses`, `has_exhibits`, `exhibit_list`, `language`

### Pipeline Context Used

The LLM receives structured context from all upstream stages:
- Individuals grouped by type (citations, persons, organizations, dates, amounts)
- Low-confidence entities with surrounding sentence context
- Extracted properties with FOLIO labels
- Resolved concepts with branch classifications
- Subject-predicate-object triples from dependency parsing
- Areas of law assessment

---

## Document Type Detection

### DocumentTypeStage (Parallel)

Asks the LLM what the document "calls itself" from the title, caption, or header. Stores `self_identified_type` in metadata for use by all downstream stages.

### Post-Pipeline Quality Check

After pipeline completion, a DocumentTypeChecker cross-validates:
- Compares document type against discovered branches, concepts, and annotation counts
- Detects missing expected branches or unexpected dominant branches
- Stores `quality_signals` array with severity levels in metadata

---

## Synthetic Document Generation

Generate realistic legal documents for testing and demonstration.

### Document Categories

| Category | Example Types |
|----------|--------------|
| **Litigation** | Complaint, Motion for Summary Judgment, Appellate Brief, Discovery Request, Settlement Agreement, Court Order |
| **Contracts** | Employment Agreement, NDA, SaaS Agreement, License Agreement, Lease Agreement |
| **Corporate** | Articles of Incorporation, Board Resolution, Merger Agreement, Operating Agreement |
| **Regulatory** | SEC Filing, Agency Comment Letter, Compliance Policy |
| **Law Firm Operations** | Engagement Letter, Legal Opinion |
| **Real Estate** | Purchase Agreement, Deed of Trust, Easement Agreement |
| **Intellectual Property** | Patent Application, Trademark Registration |
| **Estate Planning** | Last Will and Testament, Trust Agreement |
| **Immigration** | Visa Petition, Naturalization Application |

### Usage

```bash
# List available document types
curl http://localhost:8731/synthetic/types

# Generate a document
curl -X POST http://localhost:8731/synthetic \
  -H "Content-Type: application/json" \
  -d '{"doc_type": "complaint", "length": "medium", "jurisdiction": "California"}'
```

---

## Testing

### Default backend suite (pull-request CI)

[Backend tests](.github/workflows/tests.yml) runs on pull requests without path or
target-branch filters, and on pushes to `main`. The `backend-tests` job uses
Python 3.13 and uv 0.9.22, installs frozen dev dependencies and the pinned spaCy
model, then runs the default suite with two workers. Installation or test failures
fail the job; a superseded run may be cancelled.

To reproduce it locally, use **uv 0.9.22** and run from the repository root:

```bash
cd backend
uv python install 3.13
uv sync --python 3.13 --frozen --extra dev
curl -fsSL --retry 6 --retry-all-errors --retry-delay 10 --retry-max-time 300 \
  -o "${TMPDIR:-/tmp}/en_core_web_sm-3.8.0-py3-none-any.whl" \
  https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl
uv pip install --no-cache "${TMPDIR:-/tmp}/en_core_web_sm-3.8.0-py3-none-any.whl"
uv run --no-sync python -m pytest tests/ -q -n 2 -ra -p no:cacheprovider
```

The explicit Python selection matches CI's setup step. The model download uses
CI's curl retries because GitHub release downloads intermittently return 504;
`${TMPDIR:-/tmp}` replaces CI's `$RUNNER_TEMP`. Keep `--no-sync` on the test
command so uv preserves the separately installed model.

- **Default selection:** `backend/pyproject.toml` excludes `slow`, `demo_regen`,
  and `eval`, enforces registered markers, and sets a 30-second per-test timeout
  unless a test overrides it. A passing default run does not certify those
  excluded tiers; opt into a tier with `-m slow`, `-m demo_regen`, or `-m eval`
  when its ontology, model, or fixture prerequisites are available.
- **Optional browsers:** browser tests use Node, Playwright, and a launchable
  Chromium when available; otherwise they report explicit skips. The shared
  helper accepts `FOLIO_ENRICH_PLAYWRIGHT_MODULE` or discovers a local/npx package.
  CI does not install browser tooling, so a green backend check is not browser
  acceptance evidence.
- **Optional embeddings:** CI installs only `[dev]`, leaving `[embeddings]`
  (sentence-transformers, torch, and model weights) out of this lane. Default
  tests still cover applicable embedding behavior, but do not certify the
  optional local model stack. No paid-provider credentials are needed.

Use each run's summary and skip reasons for current counts. The dated
[fe-2 verification receipt](docs/plans/evidence/2026-10-26-fe-2-backend-ci-verification.md)
records the tested revision and separates local results from hosted acceptance.
Coverage includes:

| Area | Tests Cover |
|------|------------|
| **Pipeline** | End-to-end pipeline, progressive pipeline, parallel execution, task LLM routing |
| **Stages** | EntityRuler, reconciliation, resolution, rerank, branch judge, annotation states |
| **Individuals** | Citation extraction, entity extraction, class linking, deduplication |
| **Properties** | Aho-Corasick matching, property dedup, domain/range resolution |
| **Document type** | Self-identification, quality cross-check signals |
| **Metadata** | 28-field extraction, pipeline context building |
| **Ingestion** | PDF, HTML, RTF, email, DOCX, Markdown, plain text |
| **LLM** | Provider registry, per-task routing, connection testing, pricing |
| **Embedding** | Semantic ruler, embedding index, FAISS index |
| **Export** | All Tier 1 formats, all Tier 2 formats |
| **Concepts** | Concept identification, concept detail, resolver |
| **Matching** | Aho-Corasick automaton, containment-aware dedup, multi-branch keying |
| **Feedback** | Submission, insights aggregation, dismiss/restore |
| **Infrastructure** | Security middleware, SSE streaming, job retention, rate limiting |

### NER cross-validation eval harness (`backend/eval/`)

A precision/recall/F1 gold-set harness that answers the flip precondition for the
`ner_cross_validation_enabled` flag — *does turning it on improve F1 without
regressing recall?* NER cross-validation is a **deterministic** post-LLM confidence
pass, so the flag OFF-vs-ON comparison runs on the rule-based pipeline (`llm=None`)
with **no paid API calls** and is fully reproducible.

```bash
cd backend
.venv/bin/python -m eval.runner            # flag OFF vs ON, precision/recall/F1 + flip recommendation
.venv/bin/python -m eval.runner --check    # exit 2 if any gold entry does worse than the committed baseline
.venv/bin/python -m eval.runner --update-baseline   # accept the current outcomes as the baseline
.venv/bin/python -m eval.curate            # seed/refresh the gold set from demos (FOLIO-label oracle)
.venv/bin/python -m eval.estimate_spend --queue   # queue the full-mode (LLM) cost estimate to QA
.venv/bin/python -m pytest tests/test_ner_eval_harness.py -m eval -v   # CI-invokable eval tier
```

- **Gold set:** `backend/eval/gold/folio_ner_gold.jsonl` (+ `gold/README.md` for the
  format and how to extend it). Human-verifiable span→concept labels; `deterministic`
  and `human` entries are scored, `needs_review` borderline cases await verification.
- **CI:** the separate [NER eval workflow](.github/workflows/eval.yml) runs on
  pushes and pull requests touching `backend/eval/**`,
  `backend/tests/test_ner_eval_harness.py`, or the workflow itself; on pull
  requests touching `backend/app/pipeline/**`, `backend/app/services/**`, or
  `backend/uv.lock`; on manual dispatch; and on Mondays at 06:00 UTC. Every
  triggered run executes both the fast unit tier and deterministic eval tier,
  fails if any gold entry does worse than `eval/baselines/ner_deterministic.json`,
  and uploads the comparison report. The fast unit tier also belongs to the default backend
  suite above; the `eval` tier does not.
- **Design:** `docs/plans/2026-07-07-001-ner-eval-harness-plan.md`; latest run + borderline
  cases in the evidence pack `docs/evidence/ner-eval/pack.html` (indexed in `EVIDENCE.md`).

---

## Project Structure

```
folio-enrich/
├── backend/
│   ├── app/
│   │   ├── main.py                          # FastAPI app, startup, middleware
│   │   ├── config.py                        # Pydantic settings (env vars)
│   │   ├── api/routes/
│   │   │   ├── enrich.py                    # Document enrichment endpoints
│   │   │   ├── export.py                    # Export endpoints (15 formats)
│   │   │   ├── concepts.py                  # FOLIO concept lookup + graph
│   │   │   ├── synthetic.py                 # Synthetic document generation
│   │   │   ├── feedback.py                  # User feedback + insights
│   │   │   ├── settings.py                  # LLM/embedding configuration
│   │   │   └── health.py                    # Health checks
│   │   ├── models/
│   │   │   ├── annotation.py                # Annotation, Individual, PropertyAnnotation
│   │   │   ├── job.py                       # Job, JobStatus, JobResult
│   │   │   ├── document.py                  # Document formats and chunks
│   │   │   ├── llm_models.py                # LLM provider types (14)
│   │   │   └── embedding_models.py          # Embedding model config
│   │   ├── pipeline/
│   │   │   ├── orchestrator.py              # Three-phase parallel orchestrator
│   │   │   └── stages/
│   │   │       ├── base.py                  # PipelineStage ABC
│   │   │       ├── ingestion_stage.py       # Multi-format document ingestion
│   │   │       ├── normalization_stage.py   # Chunking + sentence indexing
│   │   │       ├── entity_ruler_stage.py    # spaCy pattern matching
│   │   │       ├── llm_concept_stage.py     # LLM concept extraction
│   │   │       ├── individual_stage.py      # EarlyIndividual + LLMIndividual
│   │   │       ├── property_stage.py        # EarlyProperty + LLMProperty
│   │   │       ├── document_type_stage.py   # Early document type classification
│   │   │       ├── reconciliation_stage.py  # Dual-path merge
│   │   │       ├── resolution_stage.py      # FOLIO IRI resolution
│   │   │       ├── rerank_stage.py          # Contextual LLM reranking
│   │   │       ├── branch_judge_stage.py    # Branch category assignment
│   │   │       ├── string_match_stage.py    # Aho-Corasick matching
│   │   │       ├── metadata_stage.py        # 28-field extraction + classification
│   │   │       └── dependency_stage.py      # SPO triple extraction
│   │   ├── services/
│   │   │   ├── folio/                       # FOLIO ontology (resolver, search, graph)
│   │   │   ├── llm/                         # LLM registry + provider implementations
│   │   │   ├── embedding/                   # Embedding service + FAISS index
│   │   │   ├── entity_ruler/                # Pattern builder + semantic ruler
│   │   │   ├── matching/                    # Aho-Corasick string matching
│   │   │   ├── concept/                     # LLM concept ID, branch judge, area of law
│   │   │   ├── individual/                  # Citation + entity extractors, deduplicator
│   │   │   ├── property/                    # Property matcher, deduplicator, LLM identifier
│   │   │   ├── quality/                     # Document type cross-check
│   │   │   ├── metadata/                    # Classifier, extractor, promoter
│   │   │   ├── normalization/               # Text chunking + sentence splitting
│   │   │   ├── reconciliation/              # EntityRuler + LLM merge logic
│   │   │   ├── dependency/                  # spaCy dependency parser
│   │   │   ├── streaming/                   # SSE implementation
│   │   │   └── testing/                     # Synthetic document generator
│   │   ├── middleware/
│   │   │   ├── error_handler.py             # Global exception handling
│   │   │   ├── rate_limit.py                # Request rate limiting
│   │   │   └── security.py                  # Header validation + CORS
│   │   └── storage/
│   │       ├── job_store.py                 # Atomic JSON job persistence
│   │       └── feedback_store.py            # Feedback persistence
│   ├── tests/                               # Backend regression tests and optional tiers
│   └── pyproject.toml                       # Dependencies + build config
├── frontend/
│   └── index.html                           # Single-file SPA (vanilla JS, dark theme)
└── README.md
```

---

## Dependencies

### Core

| Library | Purpose |
|---------|---------|
| [FastAPI](https://fastapi.tiangolo.com/) | Web framework |
| [folio-python](https://pypi.org/project/folio-python/) | FOLIO ontology access (classes, properties, search) |
| [spaCy](https://spacy.io/) | NLP, entity ruler, NER, dependency parsing |
| [pydantic-settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/) | Configuration via environment variables |

### NLP & Matching

| Library | Purpose |
|---------|---------|
| [folio-resolve](https://pypi.org/project/folio-resolve/) | Shared FOLIO source-text→concept engine (scorer, `LabelResolver`, gates, alias blocklist) |
| [pyahocorasick](https://pypi.org/project/pyahocorasick/) | Multi-pattern string matching (concepts + properties) |
| [faiss-cpu](https://github.com/facebookresearch/faiss) | Vector similarity search |
| [nupunkt](https://pypi.org/project/nupunkt/) | Sentence segmentation |
| [eyecite](https://pypi.org/project/eyecite/) | Legal citation parsing |
| [citeurl](https://pypi.org/project/citeurl/) | Citation normalization + URL resolution |

### Document Ingestion

| Library | Purpose |
|---------|---------|
| [pypdf](https://pypdf.readthedocs.io/) | PDF text extraction (BSD; replaced AGPL PyMuPDF) |
| [python-docx](https://python-docx.readthedocs.io/) | DOCX handling |
| [beautifulsoup4](https://www.crummy.com/software/BeautifulSoup/) | HTML parsing |
| [markdown-it-py](https://pypi.org/project/markdown-it-py/) | Markdown parsing |
| [striprtf](https://pypi.org/project/striprtf/) | RTF format handling |
| [olefile](https://pypi.org/project/olefile/) | Outlook `.msg` MAPI stream reading (BSD; replaced GPL extract-msg) |

### Export

| Library | Purpose |
|---------|---------|
| [pyarrow](https://arrow.apache.org/docs/python/) | Parquet export |
| [rdflib](https://rdflib.readthedocs.io/) | RDF/Turtle export |
| [openpyxl](https://openpyxl.readthedocs.io/) | Excel export |

### Infrastructure

| Library | Purpose |
|---------|---------|
| [uvicorn](https://www.uvicorn.org/) | ASGI server |
| [httpx](https://www.python-httpx.org/) | HTTP client for LLM APIs |
| [sse-starlette](https://pypi.org/project/sse-starlette/) | Server-Sent Events |
| [psutil](https://pypi.org/project/psutil/) | Process/memory telemetry |

### Optional

| Library | Purpose |
|---------|---------|
| [sentence-transformers](https://www.sbert.net/) | Local embeddings (`pip install -e ".[embeddings]"`; pulls torch). Without it, semantic FOLIO matching degrades gracefully |

Every component's license — plus the two copyleft dependencies deliberately
removed (PyMuPDF/AGPL → pypdf; extract-msg/GPL → olefile) — is logged in
[THIRD-PARTY.md](THIRD-PARTY.md).

---

## License

MIT — see [LICENSE](LICENSE). Third-party components, their licenses, and the
required attributions (including FOLIO's CC-BY 4.0 and the vendored flag-icons
artwork) are inventoried in [THIRD-PARTY.md](THIRD-PARTY.md).
