"""The XML export must carry every triple link and machine-readable metadata."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET

from app.models.annotation import SPOTriple, TripleLink
from app.models.document import DocumentInput
from app.models.job import Job, JobResult
from app.services.export.xml_exporter import XMLExporter


def _link(kind: str) -> list[TripleLink]:
    return [TripleLink(entity_type=kind, folio_iri=f"https://example.test/{kind}")]


def test_triple_keeps_its_predicate_link():
    triple = SPOTriple(
        subject="The court", predicate="grant", object="the motion", sentence="",
        subject_links=_link("concept"), predicate_links=_link("property"),
    )
    job = Job(input=DocumentInput(content=""), result=JobResult(triples=[triple]))

    exported = ET.fromstring(XMLExporter().export(job)).find("triples/triple")

    assert exported.findtext("subject_iri") == "https://example.test/concept"
    assert exported.findtext("predicate_iri") == "https://example.test/property"


def test_structured_metadata_round_trips():
    metadata = {
        "extracted_fields": {"court": "Cour d'appel", "sealed": None, "final": True},
        "areas_of_law": [{"area": "Contracts — sales"}],
        "document_type": "Motion",
    }
    job = Job(input=DocumentInput(content=""), result=JobResult(metadata=metadata))

    fields = {
        field.get("name"): field.text
        for field in ET.fromstring(XMLExporter().export(job)).iterfind("metadata/field")
    }

    assert json.loads(fields["extracted_fields"]) == metadata["extracted_fields"]
    assert json.loads(fields["areas_of_law"]) == metadata["areas_of_law"]
    assert fields["document_type"] == "Motion"
