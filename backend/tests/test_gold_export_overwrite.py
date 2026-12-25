"""Exporting one gold session never erases what another session exported."""

import json

import pytest

from app.services.gold.store import GoldDataError, PreSelector
from tests.test_gold_store import make_store, proposition


async def _two_sessions(tmp_path):
    store, _, job, first = await make_store(tmp_path, [proposition("p1")])
    second = await store.create_session(
        job.id, document_id="opinion-2", pre_selector=PreSelector(source="lexicon-only"))
    await store.record_candidate_outcome(first.session_id, "p1", outcome="accepted")
    await store.record_candidate_outcome(second.session_id, "p1", outcome="deleted")
    return store, first, second


def _files(store):
    return {path.name: path.read_bytes() for path in store.export_dir.iterdir()}


async def test_a_slug_in_use_is_refused(tmp_path):
    store, first, second = await _two_sessions(tmp_path)
    await store.export(first.session_id, slug="opinion")
    before = _files(store)
    with pytest.raises(ValueError, match="another session already uses the slug opinion"):
        await store.export(second.session_id, slug="Opinion")
    assert _files(store) == before
    assert (await store.get(second.session_id)).exported_at is None


async def test_a_session_may_export_again_under_its_slug(tmp_path):
    store, first, second = await _two_sessions(tmp_path)
    await store.export(first.session_id, slug="opinion")
    await store.export(second.session_id, slug="other")
    result = await store.export(first.session_id, slug="opinion")
    opinions = json.loads(result.manifest.read_text())["opinions"]
    assert sorted(item["slug"] for item in opinions) == ["opinion", "other"]


async def test_an_unreadable_manifest_stops_the_export(tmp_path):
    store, first, second = await _two_sessions(tmp_path)
    result = await store.export(first.session_id)
    result.manifest.write_text(result.manifest.read_text()[:-20])
    before = _files(store)
    with pytest.raises(GoldDataError, match="cannot read gold manifest"):
        await store.export(second.session_id)
    assert _files(store) == before
