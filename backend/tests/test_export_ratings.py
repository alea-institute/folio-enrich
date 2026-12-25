"""Exports carry each tag's rating, note, and removal reason, after everything they had before."""

import csv
import io
import json
import re
import xml.etree.ElementTree as ET

import openpyxl
import pyarrow.parquet as pq
import pytest
from rdflib import Graph, Literal, Namespace

from app.models.annotation import Annotation, CandidateIdentity, ConceptMatch, FeedbackItem, Individual, Span
from app.models.document import CanonicalText, DocumentInput, TextChunk
from app.models.job import Job, JobStatus
from app.services.export.registry import get_exporter

NOTE = 'Wrong party; see § 2\n=SUM(A1) "quoted"\t<b>'
COLUMNS = ["rating", "note", "removal_reason"]
PLAIN = {"down": ("down", NOTE, ""), "up": ("up", "", ""), "gone": ("dismissed", "", "Removed as false positive"), "none": ("", "", "")}


def make_job(rated: bool = True, ontology: str = "folio") -> Job:
    job = Job(status=JobStatus.COMPLETED, input=DocumentInput(content="rent"))
    job.result.ontology_id = ontology
    job.result.canonical_text = CanonicalText(
        full_text="rent", chunks=[TextChunk(text="rent", start_offset=0, end_offset=99, chunk_index=0)])
    for n, (name, (rating, note, reason)) in enumerate(PLAIN.items()):
        tag = Annotation(id=name, state="confirmed", span=Span(start=n, end=n + 4, text="rent"), concepts=[
            ConceptMatch(concept_text=name, folio_iri=f"https://x/{name}", folio_label=name, confidence=0.5, branches=["B"])])
        if rated and rating:
            tag.feedback = [FeedbackItem(id="f", rating=rating, comment=note, removal_reason=reason or None)]
        job.result.annotations.append(tag)
    job.result.individuals = [Individual(id="i", name="i", mention_text="i", span=Span(start=0, end=1, text="i"))]
    return job


def export(job, fmt):
    return get_exporter(fmt).export(job)


@pytest.fixture(params=["folio", "both"])
def pair(request):
    """The same job, with ratings and without."""
    rated = make_job(ontology=request.param)
    plain = rated.model_copy(deep=True)
    for tag in plain.result.annotations:
        tag.feedback = []
    return rated, plain


def fields(values) -> dict:
    return {key: value for key, value in zip(COLUMNS, values, strict=True) if value}


def tags_of(fmt, text):
    if fmt == "json":
        return json.loads(text)["annotations"]
    if fmt == "jsonld":
        return json.loads(text)["annotations"]
    if fmt == "rag":
        return json.loads(text)[0]["annotations"]
    return [row for row in map(json.loads, text.splitlines()) if "concepts" in row or "concept_text" in row]


@pytest.mark.parametrize("fmt", ["json", "jsonl", "elasticsearch", "rag"])
def test_json_formats(pair, fmt):
    rated, plain = (tags_of(fmt, export(job, fmt)) for job in pair)
    for tag, before, want in zip(rated, plain, PLAIN.values(), strict=True):
        new = list(fields(want).items())
        assert list(tag.items()) == [*before.items(), *new]


def test_jsonld(pair):
    prefix = "enrich" if pair[0].result.ontology_id == "both" else "folio"
    rated, plain = (tags_of("jsonld", export(job, "jsonld")) for job in pair)
    for tag, before, want in zip(rated, plain, PLAIN.values(), strict=True):
        new = [(f"{prefix}:{key.replace('removal_reason', 'removalReason')}", v) for key, v in fields(want).items()]
        assert list(tag.items()) == [*before.items(), *new]


def tables(fmt, text) -> tuple[list, list]:
    """The rows of the table that lists tags, and every other row."""
    if fmt == "excel":
        rows = [list(row) for row in openpyxl.load_workbook(io.BytesIO(text))["FOLIO Annotations"].values]
        return [["" if cell is None else cell for cell in row] for row in rows], []
    rows = list(csv.reader(io.StringIO(text, newline="")))
    start = next((n for n, row in enumerate(rows) if row[:1] == [":START_ID"]), 0)
    end = next((n for n, row in enumerate(rows) if n > start and not row), len(rows))
    return rows[start:end], rows[:start] + rows[end:]


@pytest.mark.parametrize("fmt", ["csv", "excel", "neo4j"])
def test_tables(pair, fmt):
    (rated, rest), (plain, plain_rest) = (tables(fmt, export(job, fmt)) for job in pair)
    assert rest == plain_rest
    names = [name.replace("_", " ").title() for name in COLUMNS] if fmt == "excel" else COLUMNS
    assert rated[0][-3:] == plain[0][-3:] == names
    assert [row[:-3] for row in rated] == [row[:-3] for row in plain]
    assert len({len(row) for row in rated}) == 1
    for row, (rating, note, reason) in zip(rated[1:], PLAIN.values(), strict=False):
        assert (row[-3], row[-1]) == (rating, reason)
        assert note.replace("\n", "").replace("\t", "") in row[-2].replace("\n", "").replace("\t", "")
    assert all(row[-3:] == ["", "", ""] for row in plain[1:])


@pytest.mark.parametrize("fmt", ["csv", "excel", "neo4j"])
def test_a_note_cannot_be_a_formula(fmt):
    job = make_job()
    job.result.annotations[0].feedback[0].comment = "=1+1"
    text = export(job, fmt)
    if fmt == "excel":
        cell = openpyxl.load_workbook(io.BytesIO(text))["FOLIO Annotations"].cell(row=2, column=14)
        assert (cell.data_type, cell.value) == ("s", "=1+1")
    else:
        assert tables(fmt, text)[0][1][-2] == "'=1+1"


def test_parquet(pair):
    rated, plain = (pq.read_table(io.BytesIO(export(job, "parquet"))) for job in pair)
    assert rated.column_names[-3:] == COLUMNS
    assert rated.drop_columns(COLUMNS).equals(plain.drop_columns(COLUMNS), check_metadata=True)
    rows = rated.select(COLUMNS).to_pylist()
    assert [fields(row.values()) for row in rows[:4]] == [fields(want) for want in PLAIN.values()]
    assert set(rows[4].values()) == {None}


def test_xml(pair):
    rated, plain = (ET.fromstring(export(job, "xml")) for job in pair)
    for tag, want in zip(rated.iter("annotation"), PLAIN.values(), strict=True):
        new = fields(want)
        added = list(tag)[len(tag) - len(new):]
        assert [(e.tag, e.text) for e in added] == list(new.items())
        for element in added:
            tag.remove(element)

    def flat(root):
        return [(e.tag, e.attrib, (e.text or "").strip()) for e in root.iter()]

    assert flat(rated) == flat(plain)


def test_rdf():
    rated, plain = (make_job(rated) for rated in (True, False))
    plain.id = rated.id
    space = Namespace(rated.result.base_iri)
    graph = Graph().parse(data=export(rated, "rdf"))
    found = {
        (str(s).rsplit(":", 1)[1], name): str(value)
        for name in ("rating", "note", "removalReason") for s, value in graph.subject_objects(space[name])
    }
    assert found == {
        ("0", "rating"): "down", ("0", "note"): NOTE, ("1", "rating"): "up",
        ("2", "rating"): "dismissed", ("2", "removalReason"): "Removed as false positive",
    }
    assert (None, space.rating, Literal("down")) in graph
    assert len(graph) == len(Graph().parse(data=export(plain, "rdf"))) + len(found)


def test_brat(pair):
    rated, plain = (export(job, "brat").splitlines() for job in pair)
    assert rated[:len(plain)] == plain
    assert rated[len(plain):] == [
        '#2\tAnnotatorNotes T1\trating: down; note: Wrong party; see § 2 =SUM(A1) "quoted" <b>',
        "#3\tAnnotatorNotes T2\trating: up",
        "#4\tAnnotatorNotes T3\trating: dismissed; removal_reason: Removed as false positive",
    ]
    ids = [line.split("\t")[0] for line in rated]
    assert len(ids) == len(set(ids))
    assert all(re.fullmatch(r"[TAR#]\d+", tag) for tag in ids)


def test_a_review_set_gives_the_first_concepts_feedback():
    job = make_job(rated=False)
    tag = job.result.annotations[0]
    tag.concepts = [ConceptMatch(concept_text=name, candidate_id=name) for name in ("second", "first")]
    tag.feedback = [
        FeedbackItem(rating=rating, comment=name, review_primary=CandidateIdentity(
            candidate_id=name, folio_iri=None, folio_label=None, concept_text=name))
        for name, rating in (("first", "down"), ("second", "up"))
    ]
    first = tags_of("json", export(job, "json"))[0]
    assert (first["rating"], first["note"]) == ("up", "second")
