from __future__ import annotations

import json

from app.models.annotation import Annotation, ConceptMatch, Span, SPOTriple
from app.models.document import CanonicalText, TextChunk
from app.models.job import Job, JobResult
from app.services.export.registry import get_exporter

FIRST = "The naïve buyer, who paid, sued."
SECOND = "Müller sued."
TEXT = f"{FIRST}\n{SECOND}"


def _export(**result) -> list[dict]:
    split = len(FIRST) + 1
    canonical = CanonicalText(full_text=TEXT, chunks=[
        TextChunk(text=FIRST, start_offset=0, end_offset=len(FIRST), chunk_index=0),
        TextChunk(text=SECOND, start_offset=split, end_offset=len(TEXT), chunk_index=1),
    ])
    return json.loads(get_exporter("rag").export(
        Job(result=JobResult(canonical_text=canonical, **result))
    ))


def _span(text: str) -> Span:
    start = TEXT.index(text)
    return Span(start=start, end=start + len(text), text=text)


def test_unlinked_concept_is_named_rather_than_null():
    first, _ = _export(annotations=[
        Annotation(span=_span("naïve"), concepts=[ConceptMatch(concept_text="naïve")])
    ])
    assert first["concepts"] == ["naïve"]
    assert first["annotations"][0]["concepts"][0]["concept_text"] == "naïve"


def test_triple_without_a_subject_span_stays_with_its_sentence():
    """A passive with no stated agent, such as "the motion was filed", has none."""
    def triple(subject, sentence, **spans):
        return SPOTriple(
            subject=subject, predicate="sued", object="", sentence=sentence, **spans,
        )

    first, second = _export(triples=[
        triple("buyer", FIRST),
        triple("Müller", SECOND, subject_span=_span("Müller")),
        triple("unknown", "A sentence that is not in the text."),
    ])
    assert [t["subject"] for t in first["triples"]] == ["buyer"]
    assert [t["subject"] for t in second["triples"]] == ["Müller"]


def test_records_carry_offsets_into_the_document():
    _, second = _export(annotations=[
        Annotation(span=_span("Müller"), concepts=[ConceptMatch(concept_text="Müller")])
    ])
    [annotation] = second["annotations"]
    assert TEXT[annotation["span_start"]:annotation["span_end"]] == annotation["span_text"]
