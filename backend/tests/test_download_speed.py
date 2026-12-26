"""A second download of a job reads it once, and no download changes what the next one gets."""

import asyncio
import gc
import io
import json
import weakref
import zipfile

import pytest

from app.api.routes import enrich, export
from app.models.annotation import Annotation, ConceptMatch, Individual, PropertyAnnotation, Span, SPOTriple
from app.models.document import CanonicalText, DocumentInput, TextChunk
from app.models.job import Job, JobStatus
from app.services.export import excel_exporter
from app.services.export.rag_exporter import RAGExporter
from app.services.export.registry import get_exporter, list_formats
from app.storage import job_store
from app.storage.job_store import JobStore

TEXT = "The tenant pays rent. The motion was filed. The landlord gives notice."


def span(start, end):
    return Span(start=start, end=end, text=TEXT[start:end])


def make_job() -> Job:
    job = Job(status=JobStatus.COMPLETED, input=DocumentInput(content=TEXT))
    job.result.canonical_text = CanonicalText(full_text=TEXT, chunks=[
        TextChunk(text=TEXT[a:b], start_offset=a, end_offset=b, chunk_index=n)
        for n, (a, b) in enumerate([(0, 21), (16, 43), (43, 70), (70, 70)])
    ])
    places = [(44, 56), (4, 10), (16, 20), (22, 32), (0, 21), (16, 43), (43, 70), (18, 24), (64, 70)]
    job.result.annotations = [
        Annotation(id=f"a{n}", span=span(a, b), state="rejected" if n == 1 else "confirmed", concepts=[
            ConceptMatch(concept_text=TEXT[a:b], folio_iri=f"https://x/{n}", folio_label="L", branches=["B"],
                         branch_color="#1a5276", confidence=n / 8)])
        for n, (a, b) in enumerate(places)
    ]
    job.result.individuals = [Individual(name="i", mention_text="i", span=span(a, b)) for a, b in places]
    job.result.properties = [PropertyAnnotation(property_text="p", span=span(a, b)) for a, b in places]
    job.result.triples = [
        SPOTriple(subject="tenant", predicate="pays", object="rent", subject_span=span(4, 10), sentence=TEXT[:21]),
        SPOTriple(subject="", predicate="filed", object="motion", sentence="The motion was filed."),
        SPOTriple(subject="", predicate="filed", object="motion", sentence=""),
        SPOTriple(subject="landlord", predicate="gives", object="notice", predicate_span=span(57, 62), sentence="x"),
    ]
    return job


@pytest.fixture
async def stored(tmp_path, monkeypatch):
    """A saved job, and a count of the times it is parsed."""
    store = JobStore(tmp_path / "jobs")
    monkeypatch.setattr(enrich, "_job_store", store)
    monkeypatch.setattr(export, "_job_store", store)
    job = make_job()
    await store.save(job)
    reads = []
    parse = job_store.parse_job
    monkeypatch.setattr(job_store, "parse_job", lambda text: reads.append(1) or parse(text))
    yield job, reads
    JobStore.let_snapshot_go()


async def get(client, job, fmt, **query):
    reply = await client.get(f"/enrich/{job.id}/export", params={"format": fmt, **query})
    assert reply.status_code == 200, reply.text
    return reply


async def test_downloads_share_one_read(client, stored):
    job, reads = stored
    for fmt in ("json", "csv", "rag"):
        await get(client, job, fmt)
    assert len(reads) == 1


async def test_a_download_after_an_edit_is_current(client, stored):
    job, _ = stored
    assert "a2" in (await get(client, job, "json")).text
    await client.post(f"/enrich/{job.id}/annotations/a2/reject")
    assert '"a2"' not in (await get(client, job, "json")).text


async def test_leaving_out_removed_tags_does_not_lose_them(client, stored):
    job, _ = stored
    assert '"a1"' not in (await get(client, job, "json")).text
    assert '"a1"' in (await get(client, job, "json", include_dismissed="true")).text


async def test_the_job_is_let_go(client, stored, monkeypatch):
    job, reads = stored
    monkeypatch.setattr(job_store, "_KEEP_SECONDS", 0)
    await get(client, job, "json")
    await asyncio.sleep(0.05)
    assert job_store._kept_snapshot is None
    await get(client, job, "json")
    assert len(reads) == 2


async def test_one_job_is_kept_at_a_time(client, stored):
    job, _ = stored
    other = make_job()
    await export._job_store.save(other)
    await get(client, job, "json")
    first = weakref.ref(job_store._kept_snapshot)
    await get(client, other, "json")
    gc.collect()
    assert first() is None
    assert job_store._kept_snapshot.job.id == other.id


@pytest.mark.parametrize("fmt", list_formats())
def test_an_export_leaves_the_job_alone(fmt):
    job = make_job()
    before = job.model_dump_json()
    get_exporter(fmt).export(job)
    assert job.model_dump_json() == before


def test_rag_places_every_item_as_before():
    job = make_job()
    chunks = json.loads(RAGExporter().export(job))

    def inside(chunk, item):
        return item.span.start >= chunk["start_offset"] and item.span.end <= chunk["end_offset"]

    for chunk in chunks:
        for name in ("annotations", "individuals", "properties"):
            want = [(i.span.start, i.span.end) for i in getattr(job.result, name) if inside(chunk, i)]
            assert [(i["span_start"], i["span_end"]) for i in chunk[name]] == want
    assert [[t["predicate"] for t in chunk["triples"]] for chunk in chunks] == [["pays"], ["filed"], ["gives"], []]


def test_rag_does_not_compare_every_tag_with_every_chunk():
    looks = []

    class Counted(Span):
        def __getattribute__(self, name):
            if name == "start":
                looks.append(1)
            return super().__getattribute__(name)

    job = make_job()
    size = 200
    job.result.canonical_text.chunks = [
        TextChunk(text="x", start_offset=n, end_offset=n + 1, chunk_index=n) for n in range(size)
    ]
    job.result.annotations = [
        Annotation(span=Counted(start=n, end=n + 1, text="x"), state="confirmed") for n in range(size)
    ]
    RAGExporter().export(job)
    assert len(looks) < 10 * size


def test_excel_builds_each_color_once(monkeypatch):
    built = []
    real = excel_exporter.PatternFill
    monkeypatch.setattr(excel_exporter, "PatternFill", lambda **style: built.append(style) or real(**style))
    getattr(excel_exporter, "_solid_fill", None) and excel_exporter._solid_fill.cache_clear()
    job = make_job()
    job.result.annotations *= 50
    book = get_exporter("excel").export(job)
    assert len(built) <= 4
    sheet = zipfile.ZipFile(io.BytesIO(book)).read("xl/styles.xml").decode()
    assert all(color in sheet for color in ("FF1A5276", "FF228B22", "FFFFD700", "FFFF8C00"))
