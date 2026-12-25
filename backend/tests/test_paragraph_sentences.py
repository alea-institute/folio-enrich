"""A blank line ends a sentence for the parser and the name recognizer."""

from uuid import uuid4

from app.models.document import CanonicalText, DocumentInput
from app.models.job import Job
from app.services.dependency.parser import DependencyParser
from app.services.individual.entity_extractors import SpaCyOrgExtractor
from app.services.nlp.spacy_singleton import get_spacy_nlp
from app.services.proposition.extractor import PropositionExtractor

PATENT = (
    "IN THE UNITED STATES PATENT AND TRADEMARK OFFICE\n\n"
    "Applicant: NovaStar Biomedical, Inc.\n\n"
    "TITLE OF THE INVENTION\n\n"
    "Method for Neural Pathway Mapping\n\n"
    "CROSS-REFERENCE TO RELATED APPLICATIONS\n\n"
    "This application claims the benefit of U.S. Provisional Application No. 63/584,192.\n\n"
    "DETAILED DESCRIPTION OF THE PREFERRED EMBODIMENTS\n\n"
    "Referring now to the drawings, FIG. 1 illustrates a system.\n"
)


def test_names_stay_inside_their_paragraph() -> None:
    found = SpaCyOrgExtractor().extract_sync(PATENT)
    assert found
    for individual in found:
        assert "\n\n" not in individual.mention_text
        assert individual.mention_text == individual.mention_text.strip()
        assert PATENT[individual.span.start : individual.span.end] == individual.mention_text


def test_triples_and_entities_leave_the_heading_out() -> None:
    triples, _, entities = DependencyParser().extract_triples_and_pos(PATENT)
    assert "This application" in {triple.subject for triple in triples}
    for triple in triples:
        assert "\n\n" not in f"{triple.subject}|{triple.object}"
    for entity in entities:
        assert "\n\n" not in entity["text"]
        assert PATENT[entity["start"] : entity["end"]] == entity["text"]


def test_proposition_leaves_the_heading_out() -> None:
    text = "ARGUMENT\n\nThe Court’s Duty\n\nThe court must dismiss the claim.\n"
    job = Job(id=uuid4(), input=DocumentInput(content=text))
    job.result.canonical_text = CanonicalText(full_text=text)
    assert [p.text for p in PropositionExtractor().extract(job)] == [
        "The court must dismiss the claim"
    ]


def test_wrapped_lines_stay_one_sentence() -> None:
    text = "The court must dismiss\nthe claim because the notice\r\nwas late."
    assert len(list(get_spacy_nlp()(text).sents)) == 1


def test_windows_blank_line_ends_a_sentence() -> None:
    text = "DETAILED DESCRIPTION\r\n\r\nThe court dismissed the claim."
    assert [s.text.strip() for s in get_spacy_nlp()(text).sents][-1] == (
        "The court dismissed the claim."
    )
