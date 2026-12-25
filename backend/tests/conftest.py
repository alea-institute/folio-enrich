from __future__ import annotations

import os
import tempfile
from pathlib import Path

# The app creates its stores when it is imported, and tests that start it seed,
# fail, and delete jobs. Point it at throwaway folders first, or a test run does
# all that to the developer's own ~/.folio-enrich while a server may be using it.
_DATA_DIR = tempfile.TemporaryDirectory(prefix="folio-enrich-tests-")
os.environ["FOLIO_ENRICH_JOBS_DIR"] = str(Path(_DATA_DIR.name) / "jobs")
os.environ["FOLIO_ENRICH_FEEDBACK_DIR"] = str(Path(_DATA_DIR.name) / "feedback")

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.storage.job_store import JobStore

# Re-export shared helpers so they're available via conftest too
from tests.helpers import (  # noqa: F401
    SAMPLE_LEGAL_TEXT,
    SAMPLE_INDIVIDUAL_TEXT,
    SAMPLE_PROPERTY_TEXT,
    make_job,
    FakeLLMProvider,
    FailingLLMProvider,
)


# ── Rate limiter reset ────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """Clear the in-memory rate limiter between tests to prevent 429s."""
    from app.middleware.rate_limit import RateLimitMiddleware

    obj = getattr(app, "middleware_stack", None)
    while obj is not None:
        if isinstance(obj, RateLimitMiddleware):
            obj._requests.clear()
            break
        obj = getattr(obj, "app", None)
    yield


# ── Common fixtures ───────────────────────────────────────────────────


@pytest.fixture
def tmp_jobs_dir(tmp_path: Path) -> Path:
    return tmp_path / "jobs"


@pytest.fixture
def job_store(tmp_jobs_dir: Path) -> JobStore:
    return JobStore(base_dir=tmp_jobs_dir)


@pytest.fixture
def review_seed_dir(monkeypatch: pytest.MonkeyPatch) -> Path:
    from app.config import settings

    seed_dir = Path(__file__).resolve().parent / "fixtures" / "review_sets"
    monkeypatch.setattr(settings, "review_sets_dir", seed_dir)
    return seed_dir


@pytest.fixture
async def client() -> AsyncClient:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
