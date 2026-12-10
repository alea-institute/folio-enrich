"""Smart OWL cache with freshness check and version rollback.

Manages the FOLIO OWL file cached by folio-python, adding:
- ETag-based freshness checks (HEAD request per startup)
- XML validation before overwriting the cache
- One-version rollback via {hash}.owl.previous

FOLIO-SPECIFIC BY DESIGN — do not generalize to per-ontology. Everything here is
hardcoded to the FOLIO GitHub source: the file lives under ``~/.folio/cache/github/
{blake2b("alea-institute/FOLIO/main")}.owl``. Other ontologies (e.g. the Catholic
Canon, an http source) never touch this module — they load through
``FolioService._load_http_via_hardened_ingestion`` into a SEPARATE directory,
``~/.folio/cache/http/{blake2b(owl_url)}.owl``, with a different hash INPUT
(the OWL URL, not the repo coordinate). Because the two live in different
subdirectories (``github/`` vs ``http/``) AND key off different inputs, their
cache filenames cannot collide, so a FOLIO update/rollback can never touch a
Canon file (no phantom rollback), and vice versa. See
``test_ontology_cache_paths.py``.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx
from lxml import etree

logger = logging.getLogger(__name__)

# Mirror the folio-python library defaults
_REPO_OWNER = "alea-institute"
_REPO_NAME = "FOLIO"
_REPO_BRANCH = "main"
_CACHE_DIR = Path.home() / ".folio" / "cache"
_OWL_URL = (
    f"https://raw.githubusercontent.com/{_REPO_OWNER}/{_REPO_NAME}"
    f"/{_REPO_BRANCH}/FOLIO.owl"
)

# Compute the same blake2b hash that folio-python uses for the cache filename
_CACHE_KEY = f"{_REPO_OWNER}/{_REPO_NAME}/{_REPO_BRANCH}"
_CACHE_HASH = hashlib.blake2b(_CACHE_KEY.encode()).hexdigest()
_CACHE_FILE = _CACHE_DIR / "github" / f"{_CACHE_HASH}.owl"
_PREVIOUS_FILE = _CACHE_FILE.with_suffix(".owl.previous")
_METADATA_FILE = _CACHE_DIR / "github" / f"{_CACHE_HASH}.metadata.json"

_REQUEST_TIMEOUT = 30.0


def _load_metadata() -> dict:
    """Load a metadata object and discard any non-string ETag."""
    try:
        metadata = json.loads(_METADATA_FILE.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}

    if not isinstance(metadata, dict):
        return {}
    if not isinstance(metadata.get("etag"), str):
        metadata.pop("etag", None)
    return metadata


def _save_metadata(data: dict) -> None:
    """Write metadata JSON atomically."""
    _METADATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _METADATA_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.rename(_METADATA_FILE)


def _fetch_source_commit_date() -> str | None:
    """Query GitHub API for the last commit date on FOLIO.owl.

    Returns an ISO 8601 timestamp string, or None on failure.
    Result is cached in metadata so subsequent calls are free.
    """
    api_url = (
        f"https://api.github.com/repos/{_REPO_OWNER}/{_REPO_NAME}"
        f"/commits?path=FOLIO.owl&sha={_REPO_BRANCH}&per_page=1"
    )
    try:
        with httpx.Client(timeout=10.0, follow_redirects=True) as client:
            resp = client.get(api_url, headers={"Accept": "application/json"})
        if resp.status_code == 200:
            commits = resp.json()
            if commits and isinstance(commits, list):
                date_str = commits[0].get("commit", {}).get("committer", {}).get("date")
                if date_str:
                    meta = _load_metadata()
                    meta["source_last_modified"] = date_str
                    _save_metadata(meta)
                    return date_str
    except Exception:
        logger.debug("Failed to fetch source commit date from GitHub API", exc_info=True)
    return None


def get_owl_content_hash() -> str:
    """Return a SHA-256 hex digest (16 chars) of the cached OWL file.

    Returns empty string if the cache file doesn't exist.
    """
    if not _CACHE_FILE.exists():
        return ""
    return hashlib.sha256(_CACHE_FILE.read_bytes()).hexdigest()[:16]


def _repair_legacy_etag(stored_etag: str) -> str:
    if stored_etag.startswith('W/"') and not stored_etag[3:].endswith('"'):
        return stored_etag + '"'
    if '"' not in stored_etag:
        return f'"{stored_etag}"'
    return stored_etag


def _conditional_headers(stored_etag: str | None) -> dict[str, str]:
    if not stored_etag or not _CACHE_FILE.exists():
        return {}

    return {"If-None-Match": _repair_legacy_etag(stored_etag)}


def check_owl_freshness() -> tuple[bool, str | None]:
    """HEAD-only probe. Returns (is_stale, new_etag).

    Returns (False, None) on 304 or error (i.e. no update available).
    """
    meta = _load_metadata()
    headers = _conditional_headers(meta.get("etag"))

    try:
        with httpx.Client(timeout=_REQUEST_TIMEOUT, follow_redirects=True) as client:
            head_resp = client.head(_OWL_URL, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning("OWL freshness probe failed (network error): %s", exc)
        return (False, None)

    if head_resp.status_code == 304:
        logger.info("FOLIO OWL is up to date (304 Not Modified)")
        meta["checked_at"] = datetime.now(timezone.utc).isoformat()
        _save_metadata(meta)
        # Refresh source commit date if not yet known
        if not meta.get("source_last_modified"):
            _fetch_source_commit_date()
        return (False, None)

    if head_resp.status_code != 200:
        logger.warning(
            "OWL freshness HEAD returned unexpected status %d", head_resp.status_code
        )
        return (False, None)

    new_etag = head_resp.headers.get("etag", "")
    # Fetch source commit date from GitHub API
    _fetch_source_commit_date()
    return (True, new_etag)


class OWLDownloadError(RuntimeError):
    """Raised when the OWL file download or validation fails."""


def _validate_owl(content: bytes) -> None:
    try:
        etree.fromstring(content)
    except etree.XMLSyntaxError as exc:
        raise OWLDownloadError(
            f"Downloaded OWL failed XML validation — keeping previous version: {exc}"
        ) from exc


def _stage_and_publish_owl(content: bytes) -> None:
    """Stage and validate an update before replacing either cache generation."""
    _CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    staged = _CACHE_FILE.with_name(f".{_CACHE_FILE.name}.{uuid4().hex}.tmp")
    backup = staged.with_suffix(".backup")
    stream = staged.open("xb")
    try:
        with stream:
            stream.write(content)
        _validate_owl(staged.read_bytes())

        # Keep the old active inode readable while preparing its rollback path.
        had_active = _CACHE_FILE.exists()
        if had_active:
            backup.hardlink_to(_CACHE_FILE)
        try:
            staged.replace(_CACHE_FILE)
        except OSError:
            backup.unlink(missing_ok=True)
            raise

        if had_active:
            try:
                backup.replace(_PREVIOUS_FILE)
            except OSError:
                # Restore the original active OWL if rollback publication fails.
                backup.replace(_CACHE_FILE)
                raise
    finally:
        staged.unlink(missing_ok=True)


def ensure_owl_fresh() -> bool:
    """Check if the cached FOLIO OWL is up to date; download if stale.

    Uses HTTP conditional requests (ETag / If-None-Match) to avoid
    re-downloading the full ~18 MB file when nothing has changed.
    Returns True when new content is written to the cache, False otherwise.

    Raises OWLDownloadError on network, HTTP, or XML validation failures
    so callers (e.g. OWLUpdateManager) can surface errors to the UI.
    """
    meta = _load_metadata()

    # Step 1: HEAD request with conditional header
    headers = _conditional_headers(meta.get("etag"))

    try:
        with httpx.Client(timeout=_REQUEST_TIMEOUT, follow_redirects=True) as client:
            head_resp = client.head(_OWL_URL, headers=headers)
    except httpx.HTTPError as exc:
        raise OWLDownloadError(f"OWL freshness check failed (network error): {exc}") from exc

    if head_resp.status_code == 304:
        logger.info("FOLIO OWL is up to date (304 Not Modified)")
        meta["checked_at"] = datetime.now(timezone.utc).isoformat()
        _save_metadata(meta)
        return False

    if head_resp.status_code != 200:
        raise OWLDownloadError(
            f"OWL freshness HEAD returned unexpected status {head_resp.status_code}"
        )

    new_etag = head_resp.headers.get("etag", "")

    # Step 2: Download the full OWL
    try:
        with httpx.Client(timeout=_REQUEST_TIMEOUT, follow_redirects=True) as client:
            get_resp = client.get(_OWL_URL)
            get_resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise OWLDownloadError(f"OWL download failed: {exc}") from exc

    content = get_resp.content
    new_meta: dict = {
        "etag": new_etag,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "owl_bytes": len(content),
    }

    # Step 3: Validate and publish changed content.
    if (
        _CACHE_FILE.exists()
        and _CACHE_FILE.stat().st_size == len(content)
        and _CACHE_FILE.read_bytes() == content
    ):
        _validate_owl(content)
        _save_metadata({**meta, **new_meta})
        logger.info("FOLIO OWL content is unchanged (etag: %s)", new_etag)
        return False
    _stage_and_publish_owl(content)

    # Step 4: Update metadata (preserve source_last_modified if present)
    old_source = meta.get("source_last_modified")
    if old_source:
        new_meta["source_last_modified"] = old_source
    _save_metadata(new_meta)

    logger.info(
        "FOLIO OWL updated (etag: %s, %d bytes)", new_etag, len(content)
    )

    # Fetch source commit date from GitHub API (best effort)
    _fetch_source_commit_date()
    return True


def rollback_owl() -> None:
    """Roll back to the previous OWL version.

    Raises FileNotFoundError if no previous version is available.
    """
    if not _PREVIOUS_FILE.exists():
        raise FileNotFoundError("No previous OWL version available for rollback")

    failed = _CACHE_FILE.with_suffix(".owl.failed")

    if _CACHE_FILE.exists():
        _CACHE_FILE.rename(failed)

    _PREVIOUS_FILE.rename(_CACHE_FILE)

    if failed.exists():
        failed.unlink()

    # Clear etag so next startup re-checks freshness
    meta = _load_metadata()
    meta.pop("etag", None)
    meta["rolled_back_at"] = datetime.now(timezone.utc).isoformat()
    _save_metadata(meta)

    logger.info("Rolled back to previous FOLIO OWL version")


def get_owl_status() -> dict:
    """Return cache status for the health endpoint."""
    meta = _load_metadata()
    return {
        "cached": _CACHE_FILE.exists(),
        "etag": meta.get("etag"),
        "checked_at": meta.get("checked_at"),
        "owl_bytes": meta.get("owl_bytes"),
        "has_previous_version": _PREVIOUS_FILE.exists(),
        "source_last_modified": meta.get("source_last_modified"),
    }
