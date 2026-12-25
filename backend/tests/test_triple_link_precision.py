"""Triples must link to the entities they name, once, and to no others."""

from __future__ import annotations

import time

import pytest

from app.models.annotation import (
    Annotation,
    ConceptMatch,
    Individual,
    PropertyAnnotation,
    Span,
    SPOTriple,
)
from app.models.document import CanonicalText, DocumentFormat, DocumentInput, TextChunk
from app.models.job import Job, JobResult
from app.pipeline.stages.dependency_stage import TripleEnrichmentStage
from app.services.dependency.parser import DependencyParser
from app.services.proposition.extractor import PropositionExtractor


def _span(text: str, phrase: str, start: int = 0) -> Span:
    at = text.index(phrase, start)
    return Span(start=at, end=at + len(phrase), text=phrase)


def _job(text: str, **result) -> Job:
    chunk = TextChunk(text=text, start_offset=0, end_offset=len(text), chunk_index=0)
    return Job(
        input=DocumentInput(content=text),
        result=JobResult(
            canonical_text=CanonicalText(
                full_text=text, chunks=[chunk], source_format=DocumentFormat.PLAIN_TEXT
            ),
            **result,
        ),
    )


def _individual(name: str, start: int = 0) -> Individual:
    return Individual(
        name=name, mention_text=name, span=Span(start=start, end=start + len(name), text=name)
    )


def _property(text: str, phrase: str, label: str, start: int = 0) -> PropertyAnnotation:
    return PropertyAnnotation(
        property_text=phrase, folio_iri=f"iri:{label}", folio_label=label,
        span=_span(text, phrase, start),
    )


@pytest.mark.parametrize(
    ("subject", "mention", "linked"),
    [
        ("The Plaintiff", "if", False),
        ("The $5,000 payment", "$5", False),
        ("The Plaintiff", "Plaintiff", True),
        ("John Smith's motion", "Smith", True),
        ("Acme, Inc.", "Acme, Inc.", True),
    ],
)
async def test_individuals_link_on_whole_words(subject, mention, linked):
    triple = SPOTriple(subject=subject, predicate="file", object=subject, sentence="")
    job = await TripleEnrichmentStage().execute(
        _job(subject, triples=[triple], individuals=[_individual(mention)])
    )

    [result] = job.result.triples
    expected = [mention] if linked else []
    assert [link.folio_label for link in result.subject_links] == expected
    assert [link.folio_label for link in result.object_links] == expected


async def test_inflected_verb_links_its_own_property_once():
    text = "The court granted the motion. The judge granted relief."
    triples, _, _ = DependencyParser().extract_triples_and_pos(text)
    first = _property(text, "granted", "Grants")
    second = _property(text, "granted", "Grants", first.span.end)
    job = await TripleEnrichmentStage().execute(
        _job(text, triples=triples, properties=[first, second])
    )

    assert [[link.entity_id for link in t.predicate_links] for t in job.result.triples] == [
        [first.id], [second.id],
    ]


async def test_wording_fallback_links_each_property_once_and_whole():
    text = "They hold land. They hold funds. They withhold rent."
    properties = [
        _property(text, "hold", "Holds"),
        _property(text, "hold", "Holds", 10),
    ]
    triples = [
        SPOTriple(subject="They", predicate=verb, object="rent", sentence="")
        for verb in ("hold", "withhold")
    ]
    job = await TripleEnrichmentStage().execute(_job(text, triples=triples, properties=properties))

    linked = [[link.entity_id for link in t.predicate_links] for t in job.result.triples]
    assert linked == [[properties[0].id], []]


async def test_wording_fallback_keeps_document_order():
    """Exports emit the first linked IRI, so the order decides what they say."""
    text = "They file. They comply with it. They file with the clerk."
    properties = [
        _property(text, "file", "Files"),
        _property(text, "with", "With"),
        _property(text, "file with", "Files With"),
        _property(text, "file", "Files", 20),
    ]
    triple = SPOTriple(subject="They", predicate="file with", object="the clerk", sentence="")
    job = await TripleEnrichmentStage().execute(_job(text, triples=[triple], properties=properties))

    linked = [link.entity_id for link in job.result.triples[0].predicate_links]
    assert linked == [prop.id for prop in properties[:3]]


async def test_adjacent_concept_is_not_an_overlap():
    text = "Lender/Borrower pays rent."
    concepts = [
        Annotation(span=_span(text, name), concepts=[ConceptMatch(concept_text=name, folio_label=name)])
        for name in ("Lender", "/Borrower")
    ]
    triple = SPOTriple(
        subject="Lender", predicate="pay", object="rent", sentence=text,
        subject_span=_span(text, "Lender"), object_span=_span(text, "rent"),
    )
    job = await TripleEnrichmentStage().execute(_job(text, triples=[triple], annotations=concepts))

    assert [link.folio_label for link in job.result.triples[0].subject_links] == ["Lender"]


async def test_large_document_links_quickly():
    text = "Alpha pays rent. " * 3000
    step = len("Alpha pays rent. ")
    triples, annotations, individuals = [], [], []
    for i in range(3000):
        at = i * step
        subject, obj = Span(start=at, end=at + 5, text="Alpha"), Span(start=at + 11, end=at + 15, text="rent")
        triples.append(SPOTriple(
            subject=f"Party{i}", predicate="pay", object="rent", sentence="",
            subject_span=subject, object_span=obj,
        ))
        annotations.append(Annotation(span=obj, concepts=[ConceptMatch(concept_text="rent")]))
        individuals.append(_individual(f"Party{i}", at))
    job = _job(text, triples=triples, annotations=annotations, individuals=individuals)

    began = time.process_time()  # CPU time, which other programs do not stretch
    await TripleEnrichmentStage().execute(job)
    elapsed = time.process_time() - began

    assert all(len(t.subject_links) == 1 and len(t.object_links) == 1 for t in triples)
    assert elapsed < 2.0


def test_proposition_cites_only_whole_mentions():
    text = "The court held that the plaintiff failed to state a claim under Smith."
    job = _job(text, individuals=[_individual("if"), _individual("Smith", text.index("Smith"))])

    propositions = PropositionExtractor().extract(job)

    cited = {edge.authority_text for p in propositions for edge in p.citation_edges}
    assert propositions
    assert cited == {"Smith"}
