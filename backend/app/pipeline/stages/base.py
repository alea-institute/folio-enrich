from __future__ import annotations

import abc
from datetime import datetime, timezone

from app.models.annotation import Annotation, StageEvent
from app.models.job import Job, JobStatus


class PipelineStage(abc.ABC):
    # Several stages can work on one job at once. Then the orchestrator says which
    # one the reader sees, because each stage would replace the others' status.
    runs_beside_others = False

    def show_status(self, job: Job, status: JobStatus) -> None:
        if not self.runs_beside_others:
            job.status = status

    @property
    @abc.abstractmethod
    def name(self) -> str: ...

    @abc.abstractmethod
    async def execute(self, job: Job) -> Job:
        """Execute this pipeline stage, mutating the job in place and returning it."""


def record_lineage(
    annotation: Annotation,
    stage: str,
    action: str,
    detail: str = "",
    confidence: float | None = None,
) -> None:
    """Append a StageEvent to an annotation's lineage trail."""
    annotation.lineage.append(
        StageEvent(
            stage=stage,
            action=action,
            detail=detail,
            confidence=confidence,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
    )
