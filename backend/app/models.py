"""
ORM tables.

  users               Auth module (admin login). Passwords are PBKDF2-hashed, never stored plain.
  jobs                One SAR -> optical translation: inputs, conditioning, progress, timing,
                      model used and where the SAR/optical images are stored.
  datasets            UC-09 paired SAR/optical datasets uploaded by an admin.
  evaluation_runs     UC-08 model evaluations on a dataset (PSNR / SSIM per run).
  baseline_models     UC-08 reference scores to compare against (GAN baseline, bridge...).
  scene_descriptions  Scene descriptions written for a job (Qwen / facts). A job can be
                      re-described for another purpose, so this keeps every version; the
                      newest row is the current one.
"""
from __future__ import annotations

import enum
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import JSON, DateTime, Enum, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base
from .schemas import DescriptionStatus, JobStatus, Stage


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _enum(e: type[enum.Enum], name: str):
    # store the readable value ("completed"), not the Python member name
    return Enum(e, name=name, values_callable=lambda x: [m.value for m in x], native_enum=False, length=20)


class UserRole(str, enum.Enum):
    admin = "admin"
    analyst = "analyst"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[Optional[str]] = mapped_column(String(120))
    role: Mapped[UserRole] = mapped_column(_enum(UserRole, "user_role"), default=UserRole.analyst)
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    jobs: Mapped[list["JobRow"]] = relationship(back_populates="user")


class JobRow(Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_status_created", "status", "created_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)

    # input
    filename: Mapped[str] = mapped_column(String(255))
    file_size: Mapped[Optional[int]] = mapped_column(Integer)
    season: Mapped[str] = mapped_column(String(20), default="summer")
    terrain: Mapped[str] = mapped_column(String(20), default="temperate")
    purpose: Mapped[str] = mapped_column(String(20), default="general")

    # progress
    status: Mapped[JobStatus] = mapped_column(_enum(JobStatus, "job_status"), default=JobStatus.queued, index=True)
    stage: Mapped[Stage] = mapped_column(_enum(Stage, "job_stage"), default=Stage.ingest)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    error: Mapped[Optional[str]] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)   # UC-03 retry count

    # output (storage keys: file names under STORAGE_DIR, or S3 object keys)
    sar_key: Mapped[Optional[str]] = mapped_column(String(512))
    optical_key: Mapped[Optional[str]] = mapped_column(String(512))
    model_name: Mapped[Optional[str]] = mapped_column(String(120))

    # timing
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    elapsed_s: Mapped[Optional[float]] = mapped_column(Float)

    user: Mapped[Optional[User]] = relationship(back_populates="jobs")
    descriptions: Mapped[list["SceneDescription"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="SceneDescription.id")


class SceneDescription(Base):
    __tablename__ = "scene_descriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(20), default="general")
    status: Mapped[DescriptionStatus] = mapped_column(
        _enum(DescriptionStatus, "description_status"), default=DescriptionStatus.pending)
    engine: Mapped[Optional[str]] = mapped_column(String(20))     # vlm | facts
    vlm_model: Mapped[Optional[str]] = mapped_column(String(120))
    text: Mapped[Optional[str]] = mapped_column(Text)
    payload: Mapped[Optional[dict]] = mapped_column(JSON)          # sections, confidence, sar_facts...
    error: Mapped[Optional[str]] = mapped_column(Text)
    elapsed_s: Mapped[Optional[float]] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    job: Mapped[JobRow] = relationship(back_populates="descriptions")


class DatasetStatus(str, enum.Enum):
    processing = "processing"
    ready = "ready"
    invalid = "invalid"


class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[Optional[str]] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(120), default="upload")   # e.g. SEN12MS, upload
    split: Mapped[str] = mapped_column(String(20), default="test")       # train | val | test
    status: Mapped[DatasetStatus] = mapped_column(_enum(DatasetStatus, "dataset_status"),
                                                  default=DatasetStatus.processing)
    num_pairs: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    storage_path: Mapped[Optional[str]] = mapped_column(String(512))
    report: Mapped[Optional[dict]] = mapped_column(JSON)    # validation notes
    error: Mapped[Optional[str]] = mapped_column(Text)
    uploaded_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    evaluations: Mapped[list["EvaluationRun"]] = relationship(back_populates="dataset")


class EvalStatus(str, enum.Enum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dataset_id: Mapped[Optional[int]] = mapped_column(ForeignKey("datasets.id", ondelete="SET NULL"), index=True)
    model_name: Mapped[str] = mapped_column(String(120))
    inference_mode: Mapped[str] = mapped_column(String(20))
    status: Mapped[EvalStatus] = mapped_column(_enum(EvalStatus, "eval_status"), default=EvalStatus.queued)
    num_samples: Mapped[int] = mapped_column(Integer, default=0)
    done_samples: Mapped[int] = mapped_column(Integer, default=0)
    psnr: Mapped[Optional[float]] = mapped_column(Float)
    ssim: Mapped[Optional[float]] = mapped_column(Float)
    psnr_std: Mapped[Optional[float]] = mapped_column(Float)
    ssim_std: Mapped[Optional[float]] = mapped_column(Float)
    avg_inference_s: Mapped[Optional[float]] = mapped_column(Float)
    samples: Mapped[Optional[list]] = mapped_column(JSON)   # [{name, psnr, ssim, seconds}]
    error: Mapped[Optional[str]] = mapped_column(Text)
    started_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    elapsed_s: Mapped[Optional[float]] = mapped_column(Float)

    dataset: Mapped[Optional[Dataset]] = relationship(back_populates="evaluations")


class BaselineModel(Base):
    __tablename__ = "baseline_models"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(40), default="GAN")   # GAN | diffusion | other
    psnr: Mapped[Optional[float]] = mapped_column(Float)
    ssim: Mapped[Optional[float]] = mapped_column(Float)
    lpips: Mapped[Optional[float]] = mapped_column(Float)
    fid: Mapped[Optional[float]] = mapped_column(Float)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    source_url: Mapped[Optional[str]] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
