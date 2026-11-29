---
title: "fix: FOLIO service memory on the production host"
type: fix
status: active
date: 2026-11-29
---

# fix: FOLIO service memory on the production host

## Problem

The production host has 7.8 GB RAM and runs folio-enrich and folio-mapper side by
side. Each backend holds about 2.7 GB resident. Swap sits at 3.5 of 4 GB, so the
host has little real headroom.

## Measurements (read-only, 2026-11-29)

Commands: `free -m`, `/proc/<pid>/status`, an awk sum over `/proc/<pid>/smaps`,
and `systemctl show -p MemoryCurrent -p MemoryPeak -p MemorySwapCurrent`.

| Service | Up | RSS | Swap | cgroup peak | Largest region |
|---|---|---|---|---|---|
| folio-mapper (:8002) | 120 days | 2.8 GB | 2.7 GB | 4.3 GB | one 3.8 GB `[heap]` (brk) segment |
| folio-enrich (:8001) | 20 days | 2.8 GB | 0.4 GB | 2.9 GB | 2.3 GB across anonymous mmap arenas |

- **Single process each.** Each service runs one uvicorn worker, so workers don't duplicate memory.
- **folio-mapper grows.** About 5.5 GB of anonymous memory against a 4.3 GB peak. It has no `MemoryMax`. Traffic is light (264 candidate calls in 30 days), and it never reloads the ontology. That points at heap growth the allocator never returns: glibc fragmentation or retained data.
- **folio-enrich is bounded.** A `MemoryMax=4G` drop-in caps it. Its peak of 2.9 GB stays near its current size.
- **Both load CUDA torch on a CPU-only aarch64 host** (`torch 2.12.0+cu130`). They map libtorch_cuda, nvshmem, and cublasLt. Those mappings are file-backed, so the resident cost is tens of MB, not GBs.

## Finding: folio-enrich reloads the ontology every day for nothing

GitHub serves `FOLIO.owl` with a weak ETag (`W/"<sha>"`). `owl_cache.py` stores it
as `header.strip('"')`. That strips only the trailing quote and saves `W/"<sha>`.
The next `If-None-Match` then never matches, so every daily check gets a 200. The
service downloads 18 MB, rotates the cache, reloads `FolioService`, and rebuilds the
label and FAISS indexes. The logs show 20 reloads in 20 days, every one
"18326 → 18326 concepts" with the same content hash. That is a full ontology
rebuild in a long-lived process each day: churn and fragmentation risk for nothing.

## Units

### Unit 1: Stop the no-op daily reload (folio-enrich)

- **Store the ETag verbatim.** Keep the header exactly as received and send it back unchanged in `If-None-Match`, in both `check_owl_freshness` and `ensure_owl_fresh`.
- **Skip unchanged content.** If the downloaded bytes hash the same as the cached file, keep the cache and rotation untouched, refresh the stored ETag, and report "unchanged". Then `OWLUpdateManager.apply()` skips the reload and re-index.
- **Tests:** a weak ETag survives the round trip, and an unchanged download skips the reload.
- **Verification:** the full backend suite, plus a local run where the updater sees a weak ETag.

### Unit 2: folio-mapper heap growth (sibling repo)

- **Reproduce locally under `box-run`.** Measure the startup baseline, drive the candidates workload in batches, then call `malloc_trim(0)`. This separates fragmentation from retained data.
- **Ranked fixes, depending on the outcome:** `MALLOC_ARENA_MAX` or `MALLOC_TRIM_THRESHOLD_`, a unit memory cap (`MemoryHigh`/`MemoryMax`), and fixing the retained data if something real is held.

### Unit 3: Host configuration (coordinate before any restart)

- **folio-mapper drop-in.** It gets the memory cap that folio-enrich already has.
- **Rollback.** Remove the drop-in, `daemon-reload`, and restart.

## Non-goals

- **No backup deletion.** The environment backups on the host stay; they belong to Damien's review list.
- **No shared process.** Merging the two services to share one ontology and model would be an architecture change.

## Verification

- **Gates.** Local gates run on the head commit: `cd backend && .venv/bin/python -m pytest tests/`.
- **Host proof.** Resident memory before and after, with the commands above.
