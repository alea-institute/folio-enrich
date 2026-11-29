"""Tests for OWL cache hashing and freshness."""
from __future__ import annotations

import json
import logging
from unittest.mock import patch

import httpx
import pytest

from app.services.folio import owl_cache
from app.services.folio.owl_cache import get_owl_content_hash


class TestGetOwlContentHash:
    def test_empty_when_no_file(self, tmp_path):
        """Returns empty string when the OWL cache file doesn't exist."""
        fake_file = tmp_path / "nonexistent.owl"
        with patch("app.services.folio.owl_cache._CACHE_FILE", fake_file):
            assert get_owl_content_hash() == ""

    def test_consistent_hash(self, tmp_path):
        """Same content always produces the same hash."""
        fake_file = tmp_path / "test.owl"
        fake_file.write_bytes(b"<owl>content</owl>")
        with patch("app.services.folio.owl_cache._CACHE_FILE", fake_file):
            h1 = get_owl_content_hash()
            h2 = get_owl_content_hash()
        assert h1 == h2
        assert len(h1) == 16

    def test_different_content_different_hash(self, tmp_path):
        """Different OWL content produces different hashes."""
        fake_file = tmp_path / "test.owl"
        with patch("app.services.folio.owl_cache._CACHE_FILE", fake_file):
            fake_file.write_bytes(b"<owl>version1</owl>")
            h1 = get_owl_content_hash()
            fake_file.write_bytes(b"<owl>version2</owl>")
            h2 = get_owl_content_hash()
        assert h1 != h2


@pytest.fixture
def owl_cache_paths(tmp_path, monkeypatch):
    cache = tmp_path / "test.owl"
    previous = cache.with_suffix(".owl.previous")
    metadata = tmp_path / "test.metadata.json"
    monkeypatch.setattr(owl_cache, "_CACHE_FILE", cache)
    monkeypatch.setattr(owl_cache, "_PREVIOUS_FILE", previous)
    monkeypatch.setattr(owl_cache, "_METADATA_FILE", metadata)
    return cache, previous, metadata


@pytest.fixture
def mock_owl_http(monkeypatch):
    client = httpx.Client

    def install(*responses):
        pending = iter(responses)
        requests = []

        def handle(request):
            requests.append(request)
            return next(pending)

        transport = httpx.MockTransport(handle)
        monkeypatch.setattr(httpx, "Client", lambda **kwargs: client(transport=transport, **kwargs))
        return requests

    return install


def test_weak_etag_round_trips_through_cache(owl_cache_paths, mock_owl_http):
    etag = 'W/"abc123"'
    requests = mock_owl_http(
        httpx.Response(200, headers={"ETag": etag}),
        httpx.Response(200, headers={"ETag": etag}, content=b"<owl/>"),
        httpx.Response(200, json=[{"commit": {"committer": {"date": "2026-11-29T00:00:00Z"}}}]),
        httpx.Response(304),
    )

    changed = owl_cache.ensure_owl_fresh()
    assert owl_cache.get_owl_status()["etag"] == etag
    assert changed is True
    assert owl_cache.check_owl_freshness() == (False, None)
    assert [request.method for request in requests] == ["HEAD", "GET", "GET", "HEAD"]
    assert requests[-1].headers["If-None-Match"] == etag


def test_freshness_probe_returns_verbatim_etag(owl_cache_paths, mock_owl_http):
    etag = 'W/"abc123"'
    mock_owl_http(httpx.Response(200, headers={"ETag": etag}), httpx.Response(404))

    assert owl_cache.check_owl_freshness() == (True, etag)


@pytest.mark.parametrize(("stored", "expected"), [('W/"abc123', 'W/"abc123"'), ("abc123", '"abc123"')])
@pytest.mark.parametrize(
    ("refresh", "unchanged_result"),
    [(owl_cache.check_owl_freshness, (False, None)), (owl_cache.ensure_owl_fresh, False)],
)
def test_legacy_etag_is_repaired_on_conditional_head(
    owl_cache_paths, mock_owl_http, stored, expected, refresh, unchanged_result,
):
    cache, _, metadata = owl_cache_paths
    cache.write_bytes(b"<owl/>")
    metadata.write_text(json.dumps({"etag": stored, "source_last_modified": "2026-11-29T00:00:00Z"}))
    requests = mock_owl_http(httpx.Response(304))

    result = refresh()
    assert [request.method for request in requests] == ["HEAD"]
    assert requests[0].headers["If-None-Match"] == expected
    assert result == unchanged_result


def test_identical_download_keeps_cache_and_backup(owl_cache_paths, mock_owl_http, caplog):
    cache, previous, metadata = owl_cache_paths
    cache.write_bytes(b"<owl>current</owl>")
    previous.write_bytes(b"<owl>previous</owl>")
    before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in (cache, previous)]
    source_last_modified = "2026-11-29T00:00:00Z"
    checked_at = "2000-01-01T00:00:00+00:00"
    metadata.write_text(json.dumps({
        "etag": '"old-tag"',
        "checked_at": checked_at,
        "source_last_modified": source_last_modified,
    }))
    etag = 'W/"new-tag"'
    mock_owl_http(
        httpx.Response(200, headers={"ETag": etag}),
        httpx.Response(200, content=cache.read_bytes()),
        httpx.Response(200, json=[{"commit": {"committer": {"date": "2026-11-30T00:00:00Z"}}}]),
    )

    with caplog.at_level(logging.INFO, logger=owl_cache.__name__):
        changed = owl_cache.ensure_owl_fresh()

    assert [(path.read_bytes(), path.stat().st_mtime_ns) for path in (cache, previous)] == before
    assert changed is False
    status = owl_cache.get_owl_status()
    assert status["etag"] == etag
    assert status["checked_at"] > checked_at
    assert status["source_last_modified"] == source_last_modified
    assert "content is unchanged" in caplog.text


def test_changed_download_rotates_cache(owl_cache_paths, mock_owl_http):
    cache, previous, _ = owl_cache_paths
    cache.write_bytes(b"<owl>current</owl>")
    previous.write_bytes(b"<owl>previous</owl>")
    content = b"<owl>new</owl>"
    etag = '"new-tag"'
    mock_owl_http(
        httpx.Response(200, headers={"ETag": etag}),
        httpx.Response(200, content=content),
        httpx.Response(404),
    )

    changed = owl_cache.ensure_owl_fresh()

    assert cache.read_bytes() == content
    assert previous.read_bytes() == b"<owl>current</owl>"
    assert changed is True
    assert owl_cache.get_owl_status()["etag"] == etag
