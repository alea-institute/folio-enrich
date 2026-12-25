from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import tempfile
import time
from _thread import LockType
from collections.abc import AsyncIterator, Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from typing import TypeVar
from uuid import UUID
from weakref import WeakValueDictionary

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

from app.config import settings
from app.models.annotation import Annotation, StageEvent
from app.models.job import Job, ReviewOperation
from app.storage.job_json import PickTags, TagTexts, dump_job, parse_job

logger = logging.getLogger(__name__)

T = TypeVar("T")

# Newest post-job state written in this process, per job id. The pipeline and
# the annotation routes save whole jobs from in-memory copies that may predate a
# user's review/push override; save() substitutes the newest revision so those
# writers never roll it back.
_POST_JOB_LATEST: dict[str, object] = {}

# Newest user-edited copy of each tag written in this process, per job id. The
# pipeline saves its own in-memory job after every stage, so a tag that a user
# removes, swaps, or rates mid-run would otherwise come back.
_TAG_EDITS: dict[str, dict[str, Annotation]] = {}

# Mutations can run on the event loop or on a scan thread, across store
# instances. Keep one lock per job path while a caller holds or awaits it.
_JOB_LOCKS: WeakValueDictionary[Path, LockType] = WeakValueDictionary()
_JOB_LOCKS_GUARD = Lock()

# Writers of one job wait here, on the event loop, so that they write in the order
# they asked and only one of them at a time holds a worker thread.
_TURNS: WeakValueDictionary[tuple[asyncio.AbstractEventLoop, Path], asyncio.Lock] = WeakValueDictionary()

# IDs of the jobs whose pipeline runs in this process. A slow stage can go a long
# time without a save, so age alone does not make them stale.
RUNNING_JOBS: set[str] = set()
_TERMINAL_STATUSES = ("completed", "failed")
_INACTIVE_STATUSES = (*_TERMINAL_STATUSES, "pending")

# Job IDs that must never be auto-deleted by cleanup_expired (e.g. seeded demo jobs
# that back demo-mode exports). Populated at startup by app.services.demo_seed.
PROTECTED_JOB_IDS: set[str] = set()

# count_active() needs only each job's status and timestamps, which Job's
# serialization writes first (id, status, created_at, updated_at). Read a small
# file head instead of parsing whole multi-MB jobs, and cache the result per path
# keyed by (inode, mtime_ns, size) so unchanged files cost a stat only. Any writer
# (save's atomic rename, stale/orphan reconciliation, external tools) changes
# that stamp, so the cache cannot go stale.
_HEADER_BYTES = 1024
_HEADER_CACHE: dict[str, tuple[tuple[int, int, int], str, str | None]] = {}
_STATUS_RE = re.compile(r'"status"\s*:\s*"([^"]*)"')
_CREATED_RE = re.compile(r'"created_at"\s*:\s*"([^"]*)"')
_UPDATED_RE = re.compile(r'"updated_at"\s*:\s*"([^"]*)"')
_INPUT_RE = re.compile(r'"(input|result)"\s*:')


def _user_events(tag: Annotation) -> list[StageEvent]:
    return [event for event in tag.lineage if event.stage == "user"]


def _edit_revision(tag: Annotation) -> tuple[int, str]:
    """Order copies of one tag: user actions first, then the newest rating or note."""
    return len(_user_events(tag)), max((item.created_at for item in tag.feedback), default="")


def _thread_lock(path: Path, locks: WeakValueDictionary[Path, LockType] = _JOB_LOCKS) -> LockType:
    key = path.parent.resolve() / path.name
    with _JOB_LOCKS_GUARD:
        lock = locks.get(key)
        if lock is None:
            lock = Lock()
            locks[key] = lock
        return lock


# Pipeline stages can fill asyncio's own pool for seconds, and a click must not wait
# for one of them to end.
_JOB_THREADS = ThreadPoolExecutor(max_workers=4, thread_name_prefix="job-file")


def _in_job_thread(work: Callable[..., T], *args) -> asyncio.Future[T]:
    return asyncio.get_running_loop().run_in_executor(_JOB_THREADS, work, *args)


async def _finish_in_thread(work: Callable[..., T], *args) -> T:
    """Run *work* in a worker thread, and wait for its end even when cancelled.

    Otherwise the next writer could start while this one still writes.
    """
    running = _in_job_thread(work, *args)
    try:
        return await asyncio.shield(running)
    except asyncio.CancelledError:
        await asyncio.wait({running})
        raise


@contextmanager
def _job_lock(path: Path) -> Iterator[None]:
    # Lock the stable store directory because atomic saves replace job inodes.
    # This serializes file mutations across processes without leaving lock files.
    # Windows has no such lock; the desktop app there runs one process.
    with _thread_lock(path):
        if fcntl is None:
            yield
            return
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def _replace(source: Path, target: Path) -> None:
    """Replace *target*, and on Windows wait for a short read of it to end.

    Saves run in a thread, so the event loop can be reading the file's first bytes.
    """
    for _ in range(20 if fcntl is None else 0):
        try:
            source.replace(target)
            return
        except PermissionError:
            time.sleep(0.05)
    source.replace(target)


def _write_job_atomically(path: Path, data: str | bytes, *, overwrite: bool = True) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with open(fd, "wb") if isinstance(data, bytes) else open(fd, "w", encoding="utf-8") as f:
            f.write(data)
        if overwrite:
            _replace(tmp_path, path)
        else:
            path.hardlink_to(tmp_path)
    finally:
        tmp_path.unlink(missing_ok=True)


def _fail_job(path: Path, data: dict, error: str) -> None:
    data["status"] = "failed"
    data["error"] = error
    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write_job_atomically(path, json.dumps(data, indent=2))


def _read_tag_texts(path: Path) -> tuple[tuple[int, int, int] | None, bytes | None, TagTexts | None]:
    """The file's stamp and contents, and its tags as text when the layout allows it."""
    stamp = _file_stamp(path)  # First, so that a save in between shows as a change.
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return None, None, None
    try:
        return stamp, data, TagTexts(data)
    except ValueError:
        return stamp, data, None


def _job_header(path: Path) -> tuple[str, str | None]:
    """Return (status, updated_at or created_at) for a job file, cheaply."""
    st = path.stat()
    key = str(path)
    stamp = (st.st_ino, st.st_mtime_ns, st.st_size)
    cached = _HEADER_CACHE.get(key)
    if cached is not None and cached[0] == stamp:
        return cached[1], cached[2]
    with open(path, "rb") as f:
        head = f.read(_HEADER_BYTES).decode("utf-8", errors="ignore")
    # Only trust the head when the top-level fields precede the nested payload
    # (whose own "status"-like keys could otherwise be mistaken for the job's).
    nested = _INPUT_RE.search(head)
    scope = head[: nested.start()] if nested else head
    status_m = _STATUS_RE.search(scope)
    if status_m is not None and (nested is not None or st.st_size <= _HEADER_BYTES):
        updated_m = _UPDATED_RE.search(scope) or _CREATED_RE.search(scope)
        status, updated = status_m.group(1), (updated_m.group(1) if updated_m else None)
    else:  # Unexpected layout: fall back to a full parse.
        data = json.loads(path.read_text(encoding="utf-8"))
        status = data.get("status", "")
        updated = data.get("updated_at") or data.get("created_at")
    _HEADER_CACHE[key] = (stamp, status, updated)
    return status, updated


@dataclass(eq=False)
class JobSnapshot:
    """A parsed job file, shared between readers. Do not change its job."""

    stamp: tuple[int, int, int]
    job: Job


# Held weakly, so a snapshot lives only while a stream is watching the job.
_SNAPSHOTS: WeakValueDictionary[Path, JobSnapshot] = WeakValueDictionary()

# One snapshot outlives its last reader for a while, because a reader who downloads
# one format often downloads the next. A long job takes 200 MB, so keep no more.
_KEEP_SECONDS = 60
_kept_snapshot: JobSnapshot | None = None
_keep_timer: asyncio.TimerHandle | None = None

# One parse at a time per job file, so that viewers who see a change together
# share its snapshot. Apart from _JOB_LOCKS, so that a save never waits for a parse.
_SNAPSHOT_LOCKS: WeakValueDictionary[Path, LockType] = WeakValueDictionary()


def _file_stamp(path: Path) -> tuple[int, int, int] | None:
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return st.st_ino, st.st_mtime_ns, st.st_size


class ReviewOperationMismatch(Exception):
    """An operation receipt cannot be replayed for this request."""


class JobStore:
    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = base_dir or settings.jobs_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _job_path(self, job_id: UUID) -> Path:
        return self.base_dir / f"{job_id}.json"

    @asynccontextmanager
    async def _turn(self, path: Path) -> AsyncIterator[None]:
        key = (asyncio.get_running_loop(), path.parent.resolve() / path.name)
        turn = _TURNS.get(key)
        if turn is None:
            turn = _TURNS[key] = asyncio.Lock()
        async with turn:
            yield

    async def _write_in_turn(self, path: Path, work: Callable[..., T], *args) -> T:
        async with self._turn(path):
            return await _finish_in_thread(work, path, *args)

    async def save(self, job: Job) -> None:
        """Write *job*, which other tasks may go on changing in the meantime."""
        path = self._job_path(job.id)
        async with self._turn(path):
            # Copy the lists here, where nothing else runs. The tags are shared, so
            # the edits that the thread puts back into them reach *job* as well.
            result = job.result
            copy = job.model_copy(update={"result": result.model_copy(update={
                "annotations": list(result.annotations),
                "individuals": list(result.individuals),
                "properties": list(result.properties),
                "triples": list(result.triples),
                "propositions": list(result.propositions),
                "metadata": {
                    key: list(value) if isinstance(value, list) else value
                    for key, value in result.metadata.items()
                },
            })})
            await _finish_in_thread(self._save_now, path, copy)
            newest = copy.post_job
            if newest is not None and (job.post_job is None or job.post_job.revision < newest.revision):
                job.post_job = newest

    def _save_now(self, path: Path, job: Job) -> None:
        with _job_lock(path):
            self._merge_post_job(job)
            self._merge_tag_edits(job)
            _write_job_atomically(path, dump_job(job, indent=2))

    async def save_if_absent(self, job: Job) -> bool:
        """Publish a complete seed file without replacing an existing job."""
        return await self._write_in_turn(self._job_path(job.id), self._save_if_absent_now, job)

    @staticmethod
    def _save_if_absent_now(path: Path, job: Job) -> bool:
        with _job_lock(path):
            if path.exists():
                return False
            try:
                _write_job_atomically(path, dump_job(job, indent=2), overwrite=False)
            except FileExistsError:
                return False
        return True

    @staticmethod
    def _merge_post_job(job: Job) -> None:
        if job.review_set:
            return  # Review-set post-job writes update the current file under the job lock.
        key = str(job.id)
        latest = _POST_JOB_LATEST.get(key)
        current = job.post_job
        if latest is not None and (current is None or current.revision < latest.revision):
            job.post_job = latest.model_copy(deep=True)
        elif current is not None:
            _POST_JOB_LATEST[key] = current.model_copy(deep=True)

    @staticmethod
    def _merge_tag_edits(job: Job) -> None:
        """Remember newer user edits in *job*, and put back any that it predates."""
        if job.review_set:
            return  # Review-set edits update the current file under the job lock.
        key = str(job.id)
        edits = _TAG_EDITS.get(key, {})
        for tag in job.result.annotations:
            revision = _edit_revision(tag)
            edit = edits.get(tag.id)
            if edit is None or revision > _edit_revision(edit):
                if revision != (0, ""):
                    edits[tag.id] = tag.model_copy(deep=True)
                    _TAG_EDITS[key] = edits
                continue
            # A later stage can also rewrite a tag that already carries the edit,
            # so apply it on every save.
            edit = edit.model_copy(deep=True)
            tag.feedback = edit.feedback
            events = _user_events(edit)
            if not events:
                continue  # A rating or note alone leaves the tag to the pipeline.
            tag.lineage.extend(events[revision[0]:])
            tag.state = edit.state
            tag.dismissed_at = edit.dismissed_at
            if any(event.action == "user_promotion" for event in events):
                tag.concepts = edit.concepts

    def _read_job(self, path: Path) -> Job | None:
        try:
            data = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        return parse_job(data)

    def _read_job_in_thread(self, path: Path) -> Job | None:
        # Windows refuses to replace or delete a file that another thread is
        # reading, which would fail a save. So a save there waits for the read.
        with _thread_lock(path) if fcntl is None else nullcontext():
            return self._read_job(path)

    async def load(self, job_id: UUID) -> Job | None:
        """Return a copy of the job, parsed on the event loop.

        A large job takes a second. Requests use :meth:`load_to_read` to read one
        and :meth:`update` to change one.
        """
        return self._read_job(self._job_path(job_id))

    async def load_to_read(self, job_id: UUID) -> Job | None:
        """Return a private copy of the job, parsed off the event loop.

        Do not save it: another request can change the job in the meantime.
        """
        return await _in_job_thread(self._read_job_in_thread, self._job_path(job_id))

    def exists(self, job_id: UUID) -> bool:
        return self._job_path(job_id).exists()

    async def load_snapshot(self, job_id: UUID) -> JobSnapshot | None:
        """Return the current job for reading only.

        Callers get the same object until the file changes. Every save replaces
        the file, so its stamp shows a change without a parse.
        """
        path = self._job_path(job_id)
        stamp = _file_stamp(path)
        if stamp is None:
            return None
        snapshot = _SNAPSHOTS.get(path)
        if snapshot is None or snapshot.stamp != stamp:
            snapshot = await _in_job_thread(self._parse_snapshot, path)
        return snapshot

    @staticmethod
    def keep_snapshot(snapshot: JobSnapshot) -> None:
        """Hold *snapshot* for the next reader, in place of the one held before."""
        global _kept_snapshot, _keep_timer
        if _keep_timer is not None:
            _keep_timer.cancel()  # It would hold on to the one before.
        _kept_snapshot = snapshot
        _keep_timer = asyncio.get_running_loop().call_later(_KEEP_SECONDS, JobStore.let_snapshot_go)

    @staticmethod
    def let_snapshot_go() -> None:
        global _kept_snapshot
        _kept_snapshot = None

    def _parse_snapshot(self, path: Path) -> JobSnapshot | None:
        with _thread_lock(path, _SNAPSHOT_LOCKS):
            stamp = _file_stamp(path)
            snapshot = _SNAPSHOTS.get(path)
            if snapshot is not None and snapshot.stamp == stamp:
                return snapshot
            job = self._read_job_in_thread(path)
            if stamp is None or job is None:
                return None
            snapshot = JobSnapshot(stamp, job)
            _SNAPSHOTS[path] = snapshot
            return snapshot

    async def update(self, job_id: UUID, mutate: Callable[[Job], bool]) -> Job | None:
        """Load, change, and save the current job as one step, in a worker thread.

        Nothing is saved when *mutate* returns False or raises.
        """
        return await self._write_in_turn(self._job_path(job_id), self._update_now, mutate)

    def _update_now(self, path: Path, mutate: Callable[[Job], bool]) -> Job | None:
        with _job_lock(path):
            return self._change_whole_job(path, self._read_job(path), mutate)

    def _change_whole_job(self, path: Path, job: Job | None, mutate: Callable[[Job], bool]) -> Job | None:
        if job is not None and mutate(job):
            if job.review_set:
                job.review_export_revision += 1
            self._merge_post_job(job)
            self._merge_tag_edits(job)
            _write_job_atomically(path, dump_job(job, indent=2))
        return job

    async def update_tags(self, job_id: UUID, pick: PickTags, mutate: Callable[[Job], bool]) -> Job | None:
        """Like :meth:`update`, for an edit that reads and changes only the tags in *pick*.

        *mutate* may see a job with no other tags and no other results. The rest of
        the file stays as it is, so a click on a long document need not parse it.
        A job in a review set comes back unchanged: its edits need the whole job.
        """
        return await self._write_in_turn(self._job_path(job_id), self._update_tags_now, pick, mutate)

    def _update_tags_now(self, path: Path, pick: PickTags, mutate: Callable[[Job], bool]) -> Job | None:
        # Read before taking the lock: a review set then waits for no one here, and
        # an edit holds the lock only while it writes.
        stamp, data, texts = _read_tag_texts(path)
        if texts is not None and texts.job.review_set:
            return texts.job
        with _job_lock(path):
            if _file_stamp(path) != stamp:
                stamp, data, texts = _read_tag_texts(path)
            if data is None:
                return None
            if texts is None:  # Another layout, no tags, or a job that is not valid.
                job = parse_job(data.decode())
                return job if job.review_set else self._change_whole_job(path, job, mutate)
            job = texts.job
            if job.review_set:
                return job
            latest = _POST_JOB_LATEST.get(str(job.id))
            if latest is not None and (job.post_job is None or job.post_job.revision < latest.revision):
                # A write failed before. Only a whole save puts its post-job state back.
                return self._change_whole_job(path, parse_job(data.decode()), mutate)
            picked = sorted(set(pick(texts.items)))
            job.result.annotations = tags = texts.parse(picked)
            if mutate(job):
                self._merge_tag_edits(job)
                _write_job_atomically(path, texts.data_with(picked, tags))
            return job

    async def settle_review_operation(
        self, job_id: UUID, operation_id: UUID, authorize: Callable[[Job], None],
        mutate: Callable[[Job], dict] | None = None,
        *, request_digest: str | None = None, after_commit: Callable[[], None] | None = None,
    ) -> ReviewOperation | None:
        """Atomically cancel a request or persist its response alongside the mutation."""
        if mutate is not None and request_digest is None:
            raise ValueError("A review write requires a request digest")
        return await self._write_in_turn(
            self._job_path(job_id), self._settle_now, operation_id, authorize, mutate, request_digest, after_commit,
        )

    def _settle_now(
        self, path: Path, operation_id: UUID, authorize: Callable[[Job], None],
        mutate: Callable[[Job], dict] | None, request_digest: str | None,
        after_commit: Callable[[], None] | None,
    ) -> ReviewOperation | None:
        with _job_lock(path):
            job = self._read_job(path)
            if job is None:
                return None
            authorize(job)
            key = str(operation_id)
            existing = job.review_operations.get(key) or job.retired_review_operations.get(key)
            if existing is not None:
                if mutate is not None and existing.outcome == "committed" and existing.request_digest != request_digest:
                    raise ReviewOperationMismatch
                return existing

            if mutate is None:
                operation = ReviewOperation(outcome="cancelled")
            else:
                result = mutate(job)
                job.review_export_revision += 1
                result["review_export_revision"] = job.review_export_revision
                annotation = result.get("annotation")
                if annotation is not None:
                    result["tag_review_revision"] = annotation.review_revision
                    result["annotation"] = annotation.model_dump(mode="json")
                operation = ReviewOperation(outcome="committed", result=result, request_digest=request_digest)

            job.review_operations[key] = operation
            if len(job.review_operations) > 200:
                oldest = next(iter(job.review_operations))
                retired = job.review_operations.pop(oldest)
                if retired.result is not None:
                    retired.result = {
                        key: retired.result[key]
                        for key in ("review_export_revision", "tag_review_revision", "tag_review_revisions")
                        if key in retired.result
                    }
                job.retired_review_operations[oldest] = retired
            _write_job_atomically(path, dump_job(job, indent=2))
            if after_commit is not None:
                after_commit()
            return operation

    async def list_jobs(self) -> list[Job]:
        jobs = []
        for path in sorted(self.base_dir.glob("*.json")):
            try:
                jobs.append(Job.model_validate_json(path.read_text(encoding="utf-8")))
            except Exception:
                continue
        return jobs

    async def delete(self, job_id: UUID) -> bool:
        return await self._write_in_turn(self._job_path(job_id), self._delete_now)

    @staticmethod
    def _delete_now(path: Path) -> bool:
        with _job_lock(path):
            _POST_JOB_LATEST.pop(path.stem, None)
            _TAG_EDITS.pop(path.stem, None)
            try:
                path.unlink()
            except FileNotFoundError:
                return False
            return True

    async def count_active(self) -> int:
        """Count jobs currently in progress, auto-failing stale ones.

        Runs on a worker thread and reads only each job file's header (cached
        by mtime/size), so a POST /enrich no longer parses every retained job.
        """
        return await asyncio.to_thread(self._count_active_sync)

    def _count_active_sync(self) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(
            minutes=settings.stale_job_timeout_minutes
        )
        count = 0
        seen: set[str] = set()
        for path in self.base_dir.glob("*.json"):
            key = str(path)
            seen.add(key)
            try:
                status, updated = _job_header(path)
                if status in _INACTIVE_STATUSES:
                    continue
                running = path.stem in RUNNING_JOBS
                if updated and not running and datetime.fromisoformat(updated) < cutoff:
                    # The header can predate a save or deletion. Recheck the
                    # current record while holding the lock through publication.
                    with _job_lock(path):
                        data = json.loads(path.read_text(encoding="utf-8"))
                        if data.get("status", "") in _INACTIVE_STATUSES:
                            continue
                        latest = data.get("updated_at") or data.get("created_at")
                        if latest and datetime.fromisoformat(latest) < cutoff:
                            _fail_job(path, data, "Job timed out (stale)")
                            logger.info("Marked stale job %s as failed", path.stem)
                            continue
                count += 1
            except Exception:
                continue
        # Forget headers of deleted job files in this directory.
        base = str(self.base_dir)
        for key in _HEADER_CACHE.copy():
            if key not in seen and str(Path(key).parent) == base:
                _HEADER_CACHE.pop(key, None)
        return count

    async def fail_orphaned_jobs(self) -> int:
        """Mark every non-terminal job as failed. Called once at startup.

        A job's pipeline runs in an in-process asyncio task that does not
        survive a restart/redeploy. Any job still in a non-terminal state when
        the process boots is therefore orphaned — it will never progress, yet
        it keeps counting toward ``max_concurrent_jobs``. On platforms that
        redeploy often (Railway), these pile up until new jobs are blocked with
        "Too many concurrent jobs". Reconcile them to ``failed`` so the active
        count reflects reality. Returns the number reconciled.
        """
        return await _finish_in_thread(self._fail_orphaned_now)

    def _fail_orphaned_now(self) -> int:
        reconciled = 0
        for path in self.base_dir.glob("*.json"):
            try:
                if _job_header(path)[0] in _TERMINAL_STATUSES:
                    continue
                with _job_lock(path):
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if data.get("status", "") in _TERMINAL_STATUSES:
                        continue
                    _fail_job(path, data, "Job interrupted by server restart")
                    reconciled += 1
            except Exception:
                continue
        if reconciled:
            logger.info("Reconciled %d orphaned job(s) to failed at startup", reconciled)
        return reconciled

    async def cleanup_expired(self, retention_days: int | None = None) -> int:
        """Delete jobs older than retention period. Returns count of deleted jobs."""
        if retention_days is None:
            retention_days = settings.job_retention_days
        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
        return await _finish_in_thread(self._cleanup_now, cutoff)

    def _cleanup_now(self, cutoff: datetime) -> int:
        deleted = 0
        unexported_job_ids: set[str] = set()

        for session_path in (self.base_dir / "gold_sessions").glob("*.json"):
            try:
                data = json.loads(session_path.read_text(encoding="utf-8"))
                job_id = data.get("job_id")
                if isinstance(job_id, str) and not data.get("exported_at"):
                    unexported_job_ids.add(job_id)
            except Exception:
                continue

        for path in list(self.base_dir.glob("*.json")):
            if path.stem in PROTECTED_JOB_IDS or path.stem in unexported_job_ids:
                continue
            try:
                # The start of the file gives its age, so only an old job is parsed.
                updated = _job_header(path)[1]
                if not updated or datetime.fromisoformat(updated) >= cutoff:
                    continue
                with _job_lock(path):
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if data.get("review_set"):
                        continue
                    updated = data.get("updated_at") or data.get("created_at")
                    if updated:
                        ts = datetime.fromisoformat(updated)
                        if ts < cutoff:
                            path.unlink()
                            _POST_JOB_LATEST.pop(path.stem, None)
                            _TAG_EDITS.pop(path.stem, None)
                            deleted += 1
            except Exception:
                continue

        return deleted
