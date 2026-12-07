"""
Admin API (every route requires an admin token):
  UC-07 Monitor Performance   GET  /api/admin/stats
  UC-09 Manage Dataset        GET/POST /api/admin/datasets, PATCH/DELETE /api/admin/datasets/{id}
  UC-08 Evaluate Model        GET/POST /api/admin/evaluations, GET /api/admin/evaluations/{id}
                              GET/POST /api/admin/baselines, DELETE /api/admin/baselines/{id}
"""
from __future__ import annotations

import os
import shutil
import statistics
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func

from . import datasets as ds
from . import evaluation
from .auth import UserOut, require_admin
from .config import get_settings
from .db import engine, session_scope
from .inference import model_info
from .models import (BaselineModel, Dataset, DatasetStatus, EvalStatus, EvaluationRun, JobRow,
                     SceneDescription)
from .schemas import DescriptionStatus, JobStatus

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])
STARTED = time.time()


def _iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()


def _pct(values: list[float], q: float) -> Optional[float]:
    if not values:
        return None
    v = sorted(values)
    return round(v[min(len(v) - 1, int(round(q * (len(v) - 1))))], 2)


# ------------------------------------------------------------------ UC-07 Monitor Performance
def _gpu() -> dict:
    if "torch" not in sys.modules:  # never import torch just to report status (mock mode)
        return {"available": False, "note": "model not loaded in this process"}
    import torch
    if not torch.cuda.is_available():
        return {"available": False, "note": "CUDA not available"}
    i = torch.cuda.current_device()
    free, total = torch.cuda.mem_get_info(i)
    return {"available": True, "name": torch.cuda.get_device_name(i),
            "memory_used_mb": round((total - free) / 2**20), "memory_total_mb": round(total / 2**20)}


def _memory_mb() -> Optional[float]:
    try:
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(rss / (2**20 if sys.platform == "darwin" else 1024), 1)
    except Exception:  # noqa: BLE001
        return None


@router.get("/stats")
def stats():
    st = get_settings()
    now = datetime.now(timezone.utc)
    since_day, since_14 = now - timedelta(days=1), now - timedelta(days=13)
    with session_scope() as s:
        by_status = dict(s.query(JobRow.status, func.count()).group_by(JobRow.status).all())
        total = sum(by_status.values())
        last_24h = s.query(func.count()).select_from(JobRow).filter(JobRow.created_at >= since_day).scalar()
        recent = (s.query(JobRow.elapsed_s, JobRow.attempts).filter(JobRow.status == JobStatus.completed)
                  .order_by(JobRow.created_at.desc()).limit(1000).all())
        times = [r[0] for r in recent if r[0] is not None]
        retried = sum(1 for r in recent if (r[1] or 0) > 1)
        dtimes = [r[0] for r in s.query(SceneDescription.elapsed_s)
                  .filter(SceneDescription.status == DescriptionStatus.completed)
                  .order_by(SceneDescription.id.desc()).limit(1000).all() if r[0] is not None]
        engines = dict(s.query(SceneDescription.engine, func.count())
                       .filter(SceneDescription.status == DescriptionStatus.completed)
                       .group_by(SceneDescription.engine).all())
        desc_failed = s.query(func.count()).select_from(SceneDescription).filter(
            SceneDescription.status == DescriptionStatus.failed).scalar()
        failures = (s.query(JobRow).filter(JobRow.status == JobStatus.failed)
                    .order_by(JobRow.created_at.desc()).limit(10).all())
        failures = [{"job_id": j.id, "filename": j.filename, "error": j.error,
                     "created_at": _iso(j.created_at), "attempts": j.attempts} for j in failures]
        day_rows = s.query(JobRow.created_at, JobRow.status).filter(JobRow.created_at >= since_14).all()
        n_datasets = s.query(func.count()).select_from(Dataset).scalar()
        n_evals = s.query(func.count()).select_from(EvaluationRun).scalar()

    days = {(since_14 + timedelta(days=i)).date().isoformat(): {"completed": 0, "failed": 0} for i in range(14)}
    for created, status in day_rows:
        d = (created if created.tzinfo else created.replace(tzinfo=timezone.utc)).date().isoformat()
        if d in days and status in (JobStatus.completed, JobStatus.failed):
            days[d][status.value] += 1

    done, failed = by_status.get(JobStatus.completed, 0), by_status.get(JobStatus.failed, 0)
    storage = Path(st.storage_dir)
    storage_bytes = sum(f.stat().st_size for f in storage.rglob("*") if f.is_file()) if storage.exists() else 0
    disk = shutil.disk_usage(storage if storage.exists() else ".")
    info = model_info()
    return {
        "jobs": {
            "total": total, "last_24h": last_24h,
            "queued": by_status.get(JobStatus.queued, 0), "running": by_status.get(JobStatus.running, 0),
            "completed": done, "failed": failed,
            "success_rate": round(100 * done / (done + failed), 1) if (done + failed) else None,
            "retried": retried,
        },
        "processing_s": {"avg": round(statistics.fmean(times), 2) if times else None,
                         "p50": _pct(times, .5), "p95": _pct(times, .95),
                         "min": _pct(times, 0), "max": _pct(times, 1)},
        "description_s": {"avg": round(statistics.fmean(dtimes), 2) if dtimes else None,
                          "p95": _pct(dtimes, .95), "engines": engines, "failed": desc_failed},
        "daily": [{"date": d, **v} for d, v in days.items()],
        "recent_failures": failures,
        "system": {
            "status": "operational",
            "uptime_s": round(time.time() - STARTED),
            "inference_mode": st.inference_mode, "describe_mode": st.resolved_describe_mode,
            "model": info.get("name"), "method": info.get("method"), "steps": info.get("steps"),
            "database": engine.dialect.name,
            "gpu": _gpu(), "process_memory_mb": _memory_mb(),
            "cpu_count": os.cpu_count(),
            "storage_mb": round(storage_bytes / 2**20, 1),
            "disk_free_gb": round(disk.free / 2**30, 1), "disk_total_gb": round(disk.total / 2**30, 1),
            "translate_timeout_s": st.translate_timeout_s, "max_attempts": st.translate_max_attempts,
        },
        "datasets": n_datasets, "evaluations": n_evals,
        "generated_at": now.isoformat(),
    }


# ------------------------------------------------------------------ UC-09 Manage Dataset
def _dataset_out(d: Dataset) -> dict:
    return {"id": d.id, "name": d.name, "description": d.description, "source": d.source, "split": d.split,
            "status": d.status.value, "num_pairs": d.num_pairs, "skipped": d.skipped,
            "size_mb": round((d.size_bytes or 0) / 2**20, 2), "report": d.report, "error": d.error,
            "created_at": _iso(d.created_at), "updated_at": _iso(d.updated_at)}


@router.get("/datasets")
def list_datasets():
    with session_scope() as s:
        return [_dataset_out(d) for d in s.query(Dataset).order_by(Dataset.created_at.desc()).all()]


@router.get("/datasets/{dataset_id}")
def get_dataset(dataset_id: int):
    with session_scope() as s:
        d = s.get(Dataset, dataset_id)
        if not d:
            raise HTTPException(404, "Dataset not found")
        out = _dataset_out(d)
    out["sample_pairs"] = [name for name, _, _ in ds.pairs(dataset_id)[:20]]
    return out


@router.post("/datasets", status_code=202)
async def upload_dataset(
    file: UploadFile = File(...),
    name: str = Form(...),
    description: str = Form(""),
    source: str = Form("upload"),
    split: str = Form("test"),
    admin: UserOut = Depends(require_admin),
):
    st = get_settings()
    if not (file.filename or "").lower().endswith(".zip"):
        raise HTTPException(415, "Upload a .zip with sar/ and optical/ folders")
    if split not in {"train", "val", "test"}:
        raise HTTPException(422, "split must be train, val or test")
    if not name.strip():
        raise HTTPException(422, "Name is required")

    tmp = Path(tempfile.mkstemp(suffix=".zip", dir=st.storage_dir)[1])
    size = 0
    with tmp.open("wb") as out:
        while chunk := await file.read(1 << 20):
            size += len(chunk)
            if size > st.max_dataset_mb * 2**20:
                out.close()
                tmp.unlink(missing_ok=True)
                raise HTTPException(413, f"Dataset exceeds {st.max_dataset_mb} MB")
            out.write(chunk)
    try:
        ds.validate_zip_header(tmp)
    except ValueError as e:
        tmp.unlink(missing_ok=True)
        raise HTTPException(400, str(e))

    with session_scope() as s:
        d = Dataset(name=name.strip()[:120], description=description.strip() or None,
                    source=source.strip()[:120] or "upload", split=split, uploaded_by=admin.id)
        s.add(d)
        s.flush()
        dataset_id = d.id
    ds.ingest_async(dataset_id, tmp)
    return get_dataset(dataset_id)


class DatasetPatch(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    description: Optional[str] = None
    source: Optional[str] = Field(None, max_length=120)
    split: Optional[str] = None


@router.patch("/datasets/{dataset_id}")
def update_dataset(dataset_id: int, body: DatasetPatch):
    if body.split and body.split not in {"train", "val", "test"}:
        raise HTTPException(422, "split must be train, val or test")
    with session_scope() as s:
        d = s.get(Dataset, dataset_id)
        if not d:
            raise HTTPException(404, "Dataset not found")
        for k, v in body.model_dump(exclude_none=True).items():
            setattr(d, k, v.strip() if isinstance(v, str) else v)
    return get_dataset(dataset_id)


@router.delete("/datasets/{dataset_id}", status_code=204)
def delete_dataset(dataset_id: int):
    with session_scope() as s:
        d = s.get(Dataset, dataset_id)
        if not d:
            raise HTTPException(404, "Dataset not found")
        busy = s.query(EvaluationRun).filter(EvaluationRun.dataset_id == dataset_id,
                                             EvaluationRun.status.in_([EvalStatus.queued, EvalStatus.running])).count()
        if busy or d.status == DatasetStatus.processing:
            raise HTTPException(409, "Dataset is in use; wait for it to finish")
        s.delete(d)
    ds.delete_files(dataset_id)


# ------------------------------------------------------------------ UC-08 Evaluate Model
def _run_out(r: EvaluationRun, with_samples: bool = False) -> dict:
    out = {"id": r.id, "dataset_id": r.dataset_id, "dataset_name": r.dataset.name if r.dataset else None,
           "model_name": r.model_name, "inference_mode": r.inference_mode, "status": r.status.value,
           "num_samples": r.num_samples, "done_samples": r.done_samples,
           "psnr": r.psnr, "ssim": r.ssim, "psnr_std": r.psnr_std, "ssim_std": r.ssim_std,
           "avg_inference_s": r.avg_inference_s, "error": r.error,
           "created_at": _iso(r.created_at), "completed_at": _iso(r.completed_at), "elapsed_s": r.elapsed_s}
    if with_samples:
        out["samples"] = r.samples or []
    return out


@router.get("/evaluations")
def list_evaluations():
    with session_scope() as s:
        return [_run_out(r) for r in s.query(EvaluationRun).order_by(EvaluationRun.created_at.desc()).limit(100)]


@router.get("/evaluations/{run_id}")
def get_evaluation(run_id: int):
    with session_scope() as s:
        r = s.get(EvaluationRun, run_id)
        if not r:
            raise HTTPException(404, "Evaluation not found")
        return _run_out(r, with_samples=True)


class EvalIn(BaseModel):
    dataset_id: int
    max_samples: Optional[int] = Field(None, ge=1, le=5000)
    season: str = "summer"
    terrain: str = "temperate"


@router.post("/evaluations", status_code=202)
def start_evaluation(body: EvalIn, admin: UserOut = Depends(require_admin)):
    st = get_settings()
    with session_scope() as s:
        d = s.get(Dataset, body.dataset_id)
        if not d:
            raise HTTPException(404, "Dataset not found")
        if d.status != DatasetStatus.ready:
            raise HTTPException(409, f"Dataset is {d.status.value}, not ready")
        active = s.query(EvaluationRun).filter(EvaluationRun.status.in_([EvalStatus.queued, EvalStatus.running])).count()
        if active:
            raise HTTPException(409, "An evaluation is already running")
        n = min(body.max_samples or st.eval_default_samples, d.num_pairs)
        r = EvaluationRun(dataset_id=d.id, model_name=st.model_dir, inference_mode=st.inference_mode,
                          num_samples=n, started_by=admin.id)
        s.add(r)
        s.flush()
        run_id = r.id
    evaluation.start(run_id, body.dataset_id, n, body.season, body.terrain)
    return get_evaluation(run_id)


def _baseline_out(b: BaselineModel) -> dict:
    return {"id": b.id, "name": b.name, "kind": b.kind, "psnr": b.psnr, "ssim": b.ssim, "lpips": b.lpips,
            "fid": b.fid, "notes": b.notes, "source_url": b.source_url, "created_at": _iso(b.created_at)}


@router.get("/baselines")
def list_baselines():
    with session_scope() as s:
        return [_baseline_out(b) for b in s.query(BaselineModel).order_by(BaselineModel.id).all()]


class BaselineIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    kind: str = Field("GAN", max_length=40)
    psnr: Optional[float] = None
    ssim: Optional[float] = None
    lpips: Optional[float] = None
    fid: Optional[float] = None
    notes: Optional[str] = None
    source_url: Optional[str] = Field(None, max_length=512)


@router.post("/baselines", status_code=201)
def add_baseline(body: BaselineIn):
    if body.psnr is None and body.ssim is None:
        raise HTTPException(422, "Give at least PSNR or SSIM")
    with session_scope() as s:
        b = BaselineModel(**body.model_dump())
        s.add(b)
        s.flush()
        return _baseline_out(b)


@router.delete("/baselines/{baseline_id}", status_code=204)
def delete_baseline(baseline_id: int):
    with session_scope() as s:
        b = s.get(BaselineModel, baseline_id)
        if not b:
            raise HTTPException(404, "Baseline not found")
        s.delete(b)
