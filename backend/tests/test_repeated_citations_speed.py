"""A long document that repeats its citations takes time in proportion to its length."""

import random
import time
from types import SimpleNamespace

import pytest

from app.models.annotation import Annotation, ConceptMatch, PropertyAnnotation, Span, SPOTriple
from app.models.document import DocumentInput
from app.models.job import Job
from app.pipeline.stages import dependency_stage
from app.pipeline.stages.dependency_stage import TripleEnrichmentStage
from app.pipeline.stages.entity_ruler_stage import EntityRulerStage
from app.pipeline.stages.string_match_stage import StringMatchStage
from app.services.individual import citation_extractor
from app.services.nlp.pos_lookup import SentenceIndex, get_fine_tags_for_span, get_majority_pos, get_pos_for_span
from app.services.property.property_deduplicator import deduplicate_properties


class _Citator:
    """Counts what it reads, and finds each "§ 5" in a text."""

    def __init__(self) -> None:
        self.read: list[str] = []

    def cite(self, text):
        self.read.append(text)

    def list_cites(self, text):
        at, found = text.find("§ 5"), []
        while at >= 0:
            found.append(SimpleNamespace(text="§ 5", span=(at, at + 3), parent=None, name="Act § 5", tokens={}, URL=None))
            at = text.find("§ 5", at + 1)
        return found


def test_each_wording_is_read_once(monkeypatch):
    citator = _Citator()
    monkeypatch.setattr(citation_extractor, "_get_citator", lambda: citator)
    text = "See 410 U.S. 113. " * 300
    found = citation_extractor._extract_with_eyecite(text)
    assert len(found) == 300
    assert len(citation_extractor._normalize_with_citeurl(text, found)) == 300
    assert citator.read == ["410 U.S. 113"]


def test_very_many_hits_are_placed_quickly(monkeypatch):
    monkeypatch.setattr(citation_extractor, "_get_citator", _Citator)
    text = "The tenant relies on § 5 here.\n\n" * 20_000
    began = time.process_time()  # Not the wall clock, which a busy machine stretches.
    assert len(citation_extractor._normalize_with_citeurl(text, [])) == 20_000
    assert time.process_time() - began < 6


def test_the_index_answers_as_a_walk_does():
    chance = random.Random(4)
    for ordered in (True, False):
        for _ in range(200):
            sentences, at = [], 0
            for _ in range(chance.randint(0, 6)):
                words = chance.choices(["rent", "is", "due", "a"], k=chance.randint(0, 4))
                text = " ".join(words)
                tags = [chance.choice(["NOUN", "VERB"]) for _ in words]
                sentences.append({"start": at, "end": at + len(text), "text": text, "tokens": words, "pos_tags": tags, "fine_tags": tags})
                at += len(text) + chance.randint(-2, 2)
            if not ordered:
                chance.shuffle(sentences)
            index = SentenceIndex(sentences)
            for start in range(at + 2):
                for end in (start, start + 1, start + 7):
                    for look in (get_pos_for_span, get_majority_pos, get_fine_tags_for_span):
                        assert look(start, end, index) == look(start, end, sentences)


async def test_a_repeated_predicate_is_compared_once_with_each_wording(monkeypatch):
    compared = []
    real = dependency_stage.contains_phrase
    monkeypatch.setattr(dependency_stage, "contains_phrase", lambda *pair: compared.append(pair) or real(*pair))
    job = Job(input=DocumentInput(content="x"))
    job.result.properties = [
        PropertyAnnotation(id=f"p{i}", property_text=["grant", "Deny"][i % 2], folio_iri=["iri:g", "iri:d"][i % 2],
                           span=Span(start=10 * i, end=10 * i + 5, text="grant")) for i in range(400)]
    job.result.triples = [
        SPOTriple(id=f"t{i}", subject="court", predicate=["grant", "deny and grant"][i % 2], object="motion", sentence="s",
                  sentence_index=i, predicate_span=Span(start=9000 + i, end=9001 + i, text="g")) for i in range(400)]
    await TripleEnrichmentStage().execute(job)
    assert len(compared) == 4
    assert [[link.entity_id for link in triple.predicate_links] for triple in job.result.triples[:2]] == [["p0"], ["p0", "p1"]]


@pytest.mark.parametrize("merge", [
    deduplicate_properties, EntityRulerStage._dedupe_annotations, StringMatchStage._dedup_overlapping_same_iri])
def test_very_many_spans_are_merged_quickly(merge):
    def make(number: int, start: int, end: int):
        span = Span(start=start, end=end, text="x")
        if merge is deduplicate_properties:
            return PropertyAnnotation(id=str(number), property_text="x", span=span, confidence=0.9)
        return Annotation(id=str(number), span=span, concepts=[ConceptMatch(concept_text="x", folio_iri="iri", confidence=0.9)])

    spans = [make(i, 10 * i, 10 * i + 5) for i in range(15_000)]
    overlapped = make(15_000, 2, 6)  # Shorter than the first, and across its end.
    began = time.process_time()
    kept = merge([*spans, overlapped])
    assert time.process_time() - began < 4
    assert [item.id for item in kept] == [str(i) for i in range(15_000)]
