"""
Job store backed by the database (app/models.py), with background processing.
Drives the frontend's upload -> processing -> results flow.

Jobs, progress and scene descriptions live in the database, so the library and
results survive restarts. Images are written to STORAGE_DIR; their keys are
stored on the job row. Processing runs in a background thread per job (the
model is loaded once per process).
"""
from __future__ import annotations

import io
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from PIL import Image, UnidentifiedImageError

from .config import get_settings
from .db import session_scope
from .inference import translate, describe
from .models import JobRow, SceneDescription
from .schemas import JobStatus, Stage, Metrics, DescriptionStatus

# fields of a description record (model/sar_describe.py) kept in the JSON payload column
_PAYLOAD_KEYS = ("sections", "reliability", "confidence", "warning", "sar_facts",
                 "retried", "truncated", "fallback_reason")


def model_metrics() -> Metrics:
    """Dataset-level scores of the configured model (model/pipeline.py MODEL_CARDS). They
    describe the model, not a per-image score: a live SAR upload has no ground-truth optical pair."""
    from model.pipeline import model_card
    c = model_card(get_settings().model_dir)
    return Metrics(psnr=c.get("psnr"), ssim=c.get("ssim"), lpips=c.get("lpips"))


@dataclass
class Job:
    """Read-only snapshot of a job row plus its current description, as the API uses it."""
    job_id: str
    filename: str
    season: str
    terrain: str
    status: JobStatus
    stage: Stage
    progress: float
    error: Optional[str]
    created_at: str
    elapsed_s: Optional[float]
    purpose: str
    desc_status: DescriptionStatus
    desc: Optional[dict]
    desc_error: Optional[str]
    desc_elapsed_s: Optional[float]
    attempts: int = 0


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:  # SQLite drops the timezone
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _snapshot(row: JobRow) -> Job:
    d = row.descriptions[-1] if row.descriptions else None
    desc = None
    if d is not None and d.status == DescriptionStatus.completed:
        desc = {"engine": d.engine, "vlm": d.vlm_model, "text": d.text, **(d.payload or {})}
    return Job(
        job_id=row.id, filename=row.filename, season=row.season, terrain=row.terrain,
        status=row.status, stage=row.stage, progress=row.progress, error=row.error,
        created_at=_iso(row.created_at), elapsed_s=row.elapsed_s, purpose=row.purpose,
        desc_status=d.status if d is not None else DescriptionStatus.off,
        desc=desc, desc_error=d.error if d is not None else None,
        desc_elapsed_s=d.elapsed_s if d is not None else None,
        attempts=row.attempts or 0,
    )


class JobStore:
    def __init__(self):
        self.storage = Path(get_settings().storage_dir)
        self.storage.mkdir(parents=True, exist_ok=True)
        self._desc_lock = threading.Lock()

    # ----------------------------------------------------------- paths
    def sar_path(self, job_id: str) -> Path:
        return self.storage / f"{job_id}_sar.png"

    def optical_path(self, job_id: str) -> Path:
        return self.storage / f"{job_id}_optical.png"

    # ------------------------------------------------------------ crud
    def get(self, job_id: str) -> Optional[Job]:
        with session_scope() as s:
            row = s.get(JobRow, job_id)
            return _snapshot(row) if row else None

    def list(self) -> list[Job]:
        with session_scope() as s:
            rows = (s.query(JobRow).filter(JobRow.status == JobStatus.completed)
                    .order_by(JobRow.created_at.desc()).all())
            return [_snapshot(r) for r in rows]

    def _set(self, job_id: str, **kw):
        with session_scope() as s:
            row = s.get(JobRow, job_id)
            for k, v in kw.items():
                setattr(row, k, v)

    def _set_desc(self, desc_id: int, **kw):
        with session_scope() as s:
            row = s.get(SceneDescription, desc_id)
            for k, v in kw.items():
                setattr(row, k, v)

    # --------------------------------------------------------- create
    def create(self, filename: str, raw: bytes, season: str = "summer",
               terrain: str = "temperate", purpose: str = "general",
               user_id: Optional[int] = None) -> Job:
        job_id = uuid.uuid4().hex[:12]
        st = get_settings()
        with session_scope() as s:
            row = JobRow(id=job_id, filename=filename, file_size=len(raw), season=season,
                         terrain=terrain, purpose=purpose, user_id=user_id, model_name=st.model_dir)
            s.add(row)
            if st.resolved_describe_mode != "off":
                s.add(SceneDescription(job_id=job_id, purpose=purpose, status=DescriptionStatus.pending))

        # Persist a normalized grayscale copy of the SAR input for the viewer.
        try:
            Image.open(io.BytesIO(raw)).convert("L").save(self.sar_path(job_id))
            self._set(job_id, sar_key=self.sar_path(job_id).name)
        except Exception as e:  # noqa: BLE001
            msg = "not a readable image" if isinstance(e, UnidentifiedImageError) else str(e)
            self._set(job_id, status=JobStatus.failed, error=f"Rejected: {msg}")
            self._fail_pending_desc(job_id)
            return self.get(job_id)

        threading.Thread(target=self._run, args=(job_id, raw), daemon=True).start()
        return self.get(job_id)

    # ----------------------------------------------------------- work
    def _run(self, job_id: str, raw: bytes):
        t0 = time.time()
        try:
            self._set(job_id, status=JobStatus.running, stage=Stage.ingest, progress=8,
                      started_at=datetime.now(timezone.utc))
            image = Image.open(io.BytesIO(raw))

            self._set(job_id, stage=Stage.encode, progress=20)
            # `translate` is the slow call. Mark denoise around it.
            self._set(job_id, stage=Stage.denoise, progress=40)
            job = self.get(job_id)
            optical = self._translate_with_retry(job_id, image, job.season, job.terrain)

            self._set(job_id, stage=Stage.decode, progress=92)
            optical.save(self.optical_path(job_id))

            self._set(
                job_id,
                status=JobStatus.completed,
                stage=Stage.done,
                progress=100,
                error=None,
                optical_key=self.optical_path(job_id).name,
                completed_at=datetime.now(timezone.utc),
                elapsed_s=round(time.time() - t0, 2),
            )
        except Exception as e:  # noqa: BLE001
            self._set(job_id, status=JobStatus.failed, error=str(e))
            self._fail_pending_desc(job_id)
            return
        self._describe(job_id)

    def _translate_with_retry(self, job_id: str, image: Image.Image, season: str, terrain: str) -> Image.Image:
        """UC-03 alternative flow A1: retry translation after a failure or timeout."""
        st = get_settings()
        attempts = max(1, st.translate_max_attempts)
        last: Exception | None = None
        for attempt in range(1, attempts + 1):
            self._set(job_id, attempts=attempt,
                      error=None if attempt == 1 else f"Retrying ({attempt}/{attempts}) after: {last}")
            pool = ThreadPoolExecutor(max_workers=1)
            try:
                return pool.submit(translate, image, season, terrain).result(timeout=st.translate_timeout_s)
            except FuturesTimeout:
                last = TimeoutError(f"translation exceeded {st.translate_timeout_s}s")
            except Exception as e:  # noqa: BLE001  GPU OOM, transient model error, ...
                last = e
            finally:
                pool.shutdown(wait=False)
            if attempt < attempts:
                time.sleep(min(2 ** attempt, 10))
        raise RuntimeError(f"Translation failed after {attempts} attempts: {last}")

    def _fail_pending_desc(self, job_id: str):
        with session_scope() as s:
            s.query(SceneDescription).filter(
                SceneDescription.job_id == job_id,
                SceneDescription.status == DescriptionStatus.pending,
            ).delete(synchronize_session=False)

    def _latest_desc_id(self, job_id: str) -> Optional[int]:
        with session_scope() as s:
            d = (s.query(SceneDescription).filter_by(job_id=job_id)
                 .order_by(SceneDescription.id.desc()).first())
            return d.id if d else None

    def _describe(self, job_id: str):
        desc_id = self._latest_desc_id(job_id)
        if desc_id is None:
            return
        job = self.get(job_id)
        self._set_desc(desc_id, status=DescriptionStatus.running, error=None)
        t0 = time.time()
        try:
            rec = describe(self.sar_path(job_id), Image.open(self.optical_path(job_id)),
                           job.purpose, job.terrain, job.season, seed_key=job_id)
            self._set_desc(
                desc_id, status=DescriptionStatus.completed,
                engine=rec.get("engine"), vlm_model=rec.get("vlm"), text=rec.get("text"),
                payload={k: rec[k] for k in _PAYLOAD_KEYS if k in rec},
                elapsed_s=round(time.time() - t0, 2),
            )
        except Exception as e:  # noqa: BLE001
            self._set_desc(desc_id, status=DescriptionStatus.failed, error=str(e))

    def redescribe(self, job_id: str, purpose: str) -> Job:
        """Regenerate the description (e.g. with another purpose) for a completed job.
        Earlier descriptions stay in the table as history."""
        with self._desc_lock:
            job = self.get(job_id)
            if job.desc_status in (DescriptionStatus.pending, DescriptionStatus.running):
                return job
            with session_scope() as s:
                s.get(JobRow, job_id).purpose = purpose
                s.add(SceneDescription(job_id=job_id, purpose=purpose, status=DescriptionStatus.pending))
        threading.Thread(target=self._describe, args=(job_id,), daemon=True).start()
        return self.get(job_id)


store = JobStore()
