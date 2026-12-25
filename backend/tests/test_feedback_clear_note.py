"""A reader can delete a note on an ordinary job."""

from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.annotation import Annotation, Span
from app.models.document import DocumentInput
from app.models.job import Job
from app.storage.feedback_store import FeedbackStore
from app.storage.job_store import JobStore


@pytest.fixture
def feedback(tmp_path):
    jobs, notes = JobStore(tmp_path / "jobs"), FeedbackStore(tmp_path / "notes")
    job = Job(id=uuid4(), input=DocumentInput(content="lease"))
    job.result.annotations = [Annotation(id="tag", span=Span(start=0, end=5, text="lease"))]
    jobs._job_path(job.id).write_text(job.model_dump_json(), encoding="utf-8")

    def rate(rating: str, **fields) -> tuple[str, str]:
        """Return the note that the job and the feedback store hold afterwards."""
        sent = {"job_id": str(job.id), "annotation_id": "tag", "rating": rating, **fields}
        assert client.post("/feedback", json=sent).status_code == 201
        saved = Job.model_validate_json(jobs._job_path(job.id).read_text(encoding="utf-8"))
        [item] = saved.result.annotations[0].feedback
        assert item.rating == rating
        return item.comment, notes.find_entry(str(job.id), "tag").comment

    # Without "with", the client skips the app's startup, which loads the ontology
    # and starts a build that closing the client would wait for.
    client = TestClient(app)
    with (
        patch("app.api.routes.feedback._job_store", jobs),
        patch("app.api.routes.feedback._feedback_store", notes),
    ):
        yield rate


def test_empty_note_deletes_the_saved_one(feedback) -> None:
    assert feedback("up", comment="Wrong sense") == ("Wrong sense", "Wrong sense")
    assert feedback("up", comment="") == ("", "")


def test_rating_without_a_note_keeps_the_saved_one(feedback) -> None:
    feedback("up", comment="Wrong sense")
    assert feedback("down") == ("Wrong sense", "Wrong sense")
