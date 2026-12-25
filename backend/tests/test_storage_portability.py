"""Job storage works where POSIX locks and a UTF-8 locale are missing (Windows)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
TEXT = "Le café’s lease → “signed”, 契約書"

NO_POSIX_LOCKS = """
import os, sys
sys.modules["fcntl"] = None
del os.O_DIRECTORY
posix_rename = os.rename
def rename(source, target, **kwargs):  # Windows refuses to overwrite; replace() does not.
    if os.path.exists(target):
        raise FileExistsError(17, "Cannot create a file when that file already exists", target)
    posix_rename(source, target, **kwargs)
os.rename = rename
"""
STORE_A_JOB = """
import asyncio, sys
from pathlib import Path
from app.models.document import DocumentInput
from app.models.job import Job, JobStatus
from app.storage.feedback_store import FeedbackEntry, FeedbackStore
from app.storage.job_store import JobStore

text = sys.argv[2].encode("ascii").decode("unicode_escape")
folder = Path(sys.argv[1])
store = JobStore(folder / "jobs")
job = Job(input=DocumentInput(content=text), status=JobStatus.ENRICHING)
asyncio.run(store.save(job))
assert asyncio.run(store.load(job.id)).input.content == text
assert asyncio.run(store.count_active()) == 1
assert asyncio.run(store.fail_orphaned_jobs()) == 1
assert asyncio.run(store.load(job.id)).input.content == text

notes = FeedbackStore(folder / "notes")
notes.save_entry(FeedbackEntry(id="n", job_id="j", annotation_id="a", rating="up", comment=text, created_at="2026"))
assert notes.find_entry("j", "a").comment == text

notes.save_entry(FeedbackEntry(id="n", job_id="j", annotation_id="a", rating="down", comment="", created_at="2026"))
assert (notes.find_entry("j", "a").rating, notes.find_entry("j", "a").comment) == ("down", "")
assert [path.name for path in (folder / "notes").iterdir()] == ["n.json"]
"""


@pytest.mark.parametrize("setup", ["", NO_POSIX_LOCKS], ids=["other-encoding", "no-posix-locks"])
def test_jobs_and_notes_round_trip(tmp_path, setup) -> None:
    # The C locale stands in for a Windows code page: neither can hold this text.
    env = {**os.environ, "PYTHONPATH": str(BACKEND), "PYTHONUTF8": "0"}
    if not setup:
        env |= {"LC_ALL": "C", "PYTHONCOERCECLOCALE": "0"}
    run = subprocess.run(
        [sys.executable, "-c", setup + STORE_A_JOB, str(tmp_path),
         TEXT.encode("unicode_escape").decode("ascii")],
        cwd=BACKEND, env=env, capture_output=True, text=True, timeout=60, check=False,
    )
    assert run.returncode == 0, run.stderr[-1500:]
