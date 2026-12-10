"""Tests for OWL cache hashing and freshness."""
from __future__ import annotations

import json
import logging
from pathlib import Path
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


@pytest.fixture
def populated_owl_cache(owl_cache_paths):
    cache, previous, metadata = owl_cache_paths
    cache.write_bytes(b"<owl>current</owl>")
    previous.write_bytes(b"<owl>previous</owl>")
    metadata.write_text(json.dumps({
        "etag": '"old-tag"',
        "checked_at": "2000-01-01T00:00:00+00:00",
        "owl_bytes": cache.stat().st_size,
        "source_last_modified": "2026-11-29T00:00:00Z",
    }))
    return owl_cache_paths


@pytest.mark.parametrize(
    ("sidecar", "prior_checked_at"),
    [
        pytest.param(None, None, id="missing"),
        pytest.param(b'{"etag":', None, id="malformed-json"),
        pytest.param(b"\xff", None, id="invalid-utf8"),
        pytest.param(b"[]", None, id="array"),
        pytest.param(b"null", None, id="null"),
        pytest.param(
            b'{"etag": 123, "checked_at": "2000-01-01T00:00:00+00:00"}',
            "2000-01-01T00:00:00+00:00",
            id="numeric-etag",
        ),
    ],
)
def test_freshness_recovers_from_unusable_metadata(
    populated_owl_cache, mock_owl_http, sidecar, prior_checked_at,
):
    cache, previous, metadata = populated_owl_cache
    old_content = cache.read_bytes()
    if sidecar is None:
        metadata.unlink()
    else:
        metadata.write_bytes(sidecar)

    assert owl_cache.get_owl_status() == {
        "cached": True,
        "etag": None,
        "checked_at": prior_checked_at,
        "owl_bytes": None,
        "has_previous_version": True,
        "source_last_modified": None,
    }

    content = b"<owl>new</owl>"
    etag = 'W/"new-tag"'
    source_date = "2026-11-30T00:00:00Z"
    requests = mock_owl_http(
        httpx.Response(200, headers={"ETag": etag}),
        httpx.Response(404),
        httpx.Response(200, headers={"ETag": etag}),
        httpx.Response(200, content=content),
        httpx.Response(200, json=[{"commit": {"committer": {"date": source_date}}}]),
        httpx.Response(304),
    )

    assert owl_cache.check_owl_freshness() == (True, etag)
    assert owl_cache.ensure_owl_fresh() is True
    assert cache.read_bytes() == content
    assert previous.read_bytes() == old_content
    status = owl_cache.get_owl_status()
    assert status["etag"] == etag
    assert status["checked_at"]
    assert status["owl_bytes"] == len(content)
    assert status["source_last_modified"] == source_date

    assert owl_cache.check_owl_freshness() == (False, None)
    assert [request.method for request in requests] == ["HEAD", "GET", "HEAD", "GET", "GET", "HEAD"]
    assert "If-None-Match" not in requests[0].headers
    assert "If-None-Match" not in requests[2].headers
    assert requests[-1].headers["If-None-Match"] == etag


def test_staging_write_failure_keeps_both_generations(populated_owl_cache, mock_owl_http, monkeypatch):
    cache, _, _ = populated_owl_cache
    before = {path: path.read_bytes() for path in populated_owl_cache}
    requests = mock_owl_http(httpx.Response(200), httpx.Response(200, content=b"<owl>new</owl>"))
    open_path = Path.open

    def open_with_failed_write(path, mode="r", *args, **kwargs):
        stream = open_path(path, mode, *args, **kwargs)
        if path.parent == cache.parent and mode in {"wb", "xb"}:
            write = stream.write

            def write_part_then_fail(data):
                write(data[:4])
                raise OSError("injected staging write failure")

            monkeypatch.setattr(stream, "write", write_part_then_fail)
        return stream

    monkeypatch.setattr(Path, "open", open_with_failed_write)
    with pytest.raises(OSError, match="injected staging write failure"):
        owl_cache.ensure_owl_fresh()

    assert set(cache.parent.iterdir()) == set(before)
    assert {path: path.read_bytes() for path in before} == before
    assert [request.method for request in requests] == ["HEAD", "GET"]


def test_invalid_staged_xml_keeps_both_generations(populated_owl_cache, mock_owl_http, monkeypatch):
    cache, _, _ = populated_owl_cache
    before = {path: path.read_bytes() for path in populated_owl_cache}
    requests = mock_owl_http(httpx.Response(200), httpx.Response(200, content=b"<owl>new</owl>"))
    open_path = Path.open

    def open_with_corrupted_write(path, mode="r", *args, **kwargs):
        stream = open_path(path, mode, *args, **kwargs)
        if path.parent == cache.parent and mode in {"wb", "xb"}:
            write = stream.write
            monkeypatch.setattr(stream, "write", lambda data: write(b"<owl>"))
        return stream

    monkeypatch.setattr(Path, "open", open_with_corrupted_write)
    with pytest.raises(owl_cache.OWLDownloadError, match="failed XML validation"):
        owl_cache.ensure_owl_fresh()

    assert set(cache.parent.iterdir()) == set(before)
    assert {path: path.read_bytes() for path in before} == before
    assert [request.method for request in requests] == ["HEAD", "GET"]


@pytest.mark.parametrize("destination_index", [0, 1], ids=["active", "previous"])
def test_publish_failure_keeps_both_generations(
    populated_owl_cache, mock_owl_http, monkeypatch, destination_index,
):
    cache, _, _ = populated_owl_cache
    before = {path: path.read_bytes() for path in populated_owl_cache}
    destination = populated_owl_cache[destination_index]
    requests = mock_owl_http(httpx.Response(200), httpx.Response(200, content=b"<owl>new</owl>"))
    rename_path = Path.rename
    replace_path = Path.replace

    def fail_on_destination(move):
        def move_path(path, target):
            if target == destination:
                raise OSError("injected publish failure")
            return move(path, target)
        return move_path

    monkeypatch.setattr(Path, "rename", fail_on_destination(rename_path))
    monkeypatch.setattr(Path, "replace", fail_on_destination(replace_path))
    with pytest.raises(OSError, match="injected publish failure"):
        owl_cache.ensure_owl_fresh()

    assert set(cache.parent.iterdir()) == set(before)
    assert {path: path.read_bytes() for path in before} == before
    assert [request.method for request in requests] == ["HEAD", "GET"]


def test_changed_download_rotates_cache(populated_owl_cache, mock_owl_http, monkeypatch):
    cache, previous, metadata = populated_owl_cache
    before = {path: path.read_bytes() for path in populated_owl_cache}
    old_meta = json.loads(before[metadata])
    content = b"<owl>new</owl>"
    etag = '"new-tag"'
    requests = mock_owl_http(
        httpx.Response(200, headers={"ETag": etag}),
        httpx.Response(200, content=content),
        httpx.Response(404),
    )
    replace_path = Path.replace
    staged_paths = []

    def check_active_publication(path, target):
        if target == cache:
            assert path.parent == cache.parent
            assert path not in before
            assert path.read_bytes() == content
            assert {item: item.read_bytes() for item in before} == before
            staged_paths.append(path)
        return replace_path(path, target)

    with monkeypatch.context() as publish:
        publish.setattr(Path, "replace", check_active_publication)
        assert owl_cache.ensure_owl_fresh() is True

    assert len(staged_paths) == 1
    assert set(cache.parent.iterdir()) == set(before)
    assert cache.read_bytes() == content
    assert previous.read_bytes() == before[cache]
    updated_meta = json.loads(metadata.read_bytes())
    assert updated_meta["etag"] == etag
    assert updated_meta["checked_at"] > old_meta["checked_at"]
    assert updated_meta["owl_bytes"] == len(content)
    assert updated_meta["source_last_modified"] == old_meta["source_last_modified"]
    assert [request.method for request in requests] == ["HEAD", "GET", "GET"]

    owl_cache.rollback_owl()

    assert set(cache.parent.iterdir()) == {cache, metadata}
    assert cache.read_bytes() == before[cache]
    rolled_back_meta = json.loads(metadata.read_bytes())
    assert "etag" not in rolled_back_meta
    assert rolled_back_meta["rolled_back_at"] >= updated_meta["checked_at"]
