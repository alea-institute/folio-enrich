import json

import pytest

from app.models.annotation import (
    Annotation,
    ConceptMatch,
    Individual,
    IndividualClassLink,
    PropertyAnnotation,
    Span,
)
from app.models.job import Job
from app.services.export.brat_exporter import BratExporter
from app.services.export.elasticsearch_exporter import ElasticsearchExporter
from app.services.export.html_exporter import HTMLExporter
from app.services.export.neo4j_exporter import Neo4jExporter
from app.services.export.parquet_exporter import ParquetExporter
from app.services.export.rag_exporter import RAGExporter
from app.services.export.rdf_exporter import RDFExporter
from app.services.export.registry import list_formats

from tests.helpers import make_job


def _make_export_job() -> Job:
    return make_job(
        text="The court granted the motion.",
        annotations=[
            Annotation(
                span=Span(start=4, end=9, text="court"),
                concepts=[
                    ConceptMatch(
                        concept_text="court",
                        folio_iri="https://folio.openlegalstandard.org/R123",
                        folio_label="Court",
                        folio_definition="A tribunal.",
                        branches=["Legal Entity"],
                        confidence=0.95,
                        source="llm",
                    )
                ],
            ),
        ],
    )


class TestTier2Exports:
    def test_all_15_formats_registered(self):
        formats = list_formats()
        assert len(formats) == 15
        expected = {"json", "jsonld", "xml", "csv", "jsonl", "parquet", "elasticsearch", "neo4j", "rag", "rdf", "brat", "html", "excel", "propositions", "propositions-ndjson"}
        assert set(formats) == expected

    def test_parquet_export(self):
        job = _make_export_job()
        result = ParquetExporter().export(job)
        assert isinstance(result, bytes)
        assert len(result) > 0

    def test_elasticsearch_export(self):
        job = _make_export_job()
        result = ElasticsearchExporter().export(job)
        lines = result.strip().split("\n")
        assert len(lines) == 2  # action + doc
        action = json.loads(lines[0])
        assert "index" in action

    def test_neo4j_export(self):
        job = _make_export_job()
        result = Neo4jExporter().export(job)
        assert "# NODES" in result
        assert "# RELATIONSHIPS" in result
        assert "CONTAINS_CONCEPT" in result

    def test_rag_export(self):
        job = _make_export_job()
        result = json.loads(RAGExporter().export(job))
        assert isinstance(result, list)
        assert len(result) == 1  # 1 chunk
        assert "text" in result[0]
        assert "annotations" in result[0]

    def test_rdf_export(self):
        job = _make_export_job()
        result = RDFExporter().export(job)
        assert "folio:" in result or "oa:" in result
        assert "skos:Concept" in result

    def test_brat_export(self):
        job = _make_export_job()
        assert BratExporter().export(job).splitlines() == [
            "T1\tLegal_Entity 4 9\tcourt",
            "A1\tFOLIO_IRI T1 https://folio.openlegalstandard.org/R123",
            "A2\tFOLIO_Label T1 Court",
        ]

    @pytest.mark.parametrize("whitespace", ["\t", "\r", "\n"], ids=["tab", "cr", "lf"])
    def test_brat_type_labels_stay_on_one_line(self, whitespace):
        job = make_job(
            text="Judge Lane granted Reed's motion.",
            annotations=[Annotation(
                span=Span(start=26, end=32, text="motion"),
                concepts=[ConceptMatch(
                    concept_text="motion",
                    branches=[f"Legal{whitespace}Document"],
                    folio_label="Court\tMotion",
                )],
            )],
            individuals=[
                Individual(
                    name="Judge\tLane",
                    mention_text="Judge Lane",
                    individual_type=f"named{whitespace}entity",
                    span=Span(start=0, end=10, text="Judge Lane"),
                ),
                Individual(
                    name="Reed",
                    mention_text="Reed",
                    span=Span(start=19, end=23, text="Reed"),
                    class_links=[IndividualClassLink(folio_label=f"Legal{whitespace}Person")],
                ),
            ],
            properties=[PropertyAnnotation(
                property_text="granted",
                span=Span(start=11, end=18, text="granted"),
                folio_label=f"Grants{whitespace}Motion",
            )],
        )

        assert BratExporter().export(job).splitlines() == [
            "T1\tLegal_Document 26 32\tmotion",
            "A1\tFOLIO_Label T1 Court Motion",
            "T2\tNAMED_ENTITY 0 10\tJudge Lane",
            "A2\tCanonicalName T2 Judge Lane",
            "T3\tLegal_Person 19 23\tReed",
            "T4\tGrants_Motion 11 18\tgranted",
        ]

    def test_html_export(self):
        job = _make_export_job()
        result = HTMLExporter().export(job)
        assert "<html>" in result
        assert "folio-annotation" in result
        assert "court" in result

    def test_excel_export(self):
        from app.services.export.excel_exporter import ExcelExporter
        job = _make_export_job()
        result = ExcelExporter().export(job)
        assert isinstance(result, bytes)
        assert len(result) > 0
        # Verify it's a valid xlsx by checking magic bytes (PK zip)
        assert result[:2] == b"PK"

    def test_excel_export_has_data(self):
        from io import BytesIO
        from openpyxl import load_workbook
        from app.services.export.excel_exporter import ExcelExporter
        job = _make_export_job()
        result = ExcelExporter().export(job)
        wb = load_workbook(BytesIO(result))
        ws = wb.active
        assert ws.title == "FOLIO Annotations"
        # Header row + 1 data row
        rows = list(ws.rows)
        assert len(rows) == 2
        # Check header
        assert rows[0][0].value == "Span Start"
        # Check data
        assert rows[1][2].value == "court"  # span text
        assert rows[1][3].value == "court"  # concept text
