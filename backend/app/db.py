"""
Database connection (the "Database Server" box in the architecture diagram).

DATABASE_URL picks the engine:
  postgresql+psycopg://user:pass@host:5432/clearsar   production (AWS RDS / docker-compose)
  sqlite:///./storage/clearsar.db                      default, zero-setup local development
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


def _make_engine():
    url = get_settings().database_url
    if url.startswith("sqlite"):
        db_file = url.split("///", 1)[-1]
        if db_file and db_file != ":memory:":
            Path(db_file).parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(conn, _):  # enforce FKs + allow concurrent readers
            cur = conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()

        return engine
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=10)


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transactional scope: commit on success, roll back on error."""
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def init_db() -> None:
    """Create tables if missing and seed the admin account (idempotent)."""
    from . import models  # noqa: F401  (register tables on Base.metadata)

    Base.metadata.create_all(engine)
    _seed_admin()
    _seed_baselines()
    _recover_interrupted_jobs()


def _seed_admin() -> None:
    from .models import User, UserRole
    from .security import hash_password

    st = get_settings()
    if not (st.admin_email and st.admin_password):
        return
    with session_scope() as s:
        if s.query(User).filter_by(email=st.admin_email.lower()).first():
            return
        s.add(User(email=st.admin_email.lower(), password_hash=hash_password(st.admin_password),
                   role=UserRole.admin, full_name="Administrator"))


def _seed_baselines() -> None:
    """Reference scores on the SEN12MS test split (final_eval_results on the HF model repo)."""
    from .models import BaselineModel

    with session_scope() as s:
        if s.query(BaselineModel).count():
            return
        s.add(BaselineModel(
            name="Schrödinger bridge (15 steps)", kind="diffusion",
            psnr=16.6877, ssim=0.257428, lpips=0.767509, fid=128.1497,
            notes="I2SB bridge on the same SEN12MS test split; the regressor was distilled from it.",
            source_url="https://huggingface.co/AliMusaRizvi/sar-to-optical-diffusion/blob/main/final_eval_results/full_eval_results.json",
        ))


def _recover_interrupted_jobs() -> None:
    """Jobs that were queued/running when the server stopped will never finish: mark them failed."""
    from .models import JobRow
    from .schemas import JobStatus

    with session_scope() as s:
        s.query(JobRow).filter(JobRow.status.in_([JobStatus.queued, JobStatus.running])).update(
            {JobRow.status: JobStatus.failed, JobRow.error: "Interrupted by server restart"},
            synchronize_session=False,
        )
        from .models import EvaluationRun, EvalStatus, Dataset, DatasetStatus
        s.query(EvaluationRun).filter(EvaluationRun.status.in_([EvalStatus.queued, EvalStatus.running])).update(
            {EvaluationRun.status: EvalStatus.failed, EvaluationRun.error: "Interrupted by server restart"},
            synchronize_session=False)
        s.query(Dataset).filter(Dataset.status == DatasetStatus.processing).update(
            {Dataset.status: DatasetStatus.invalid, Dataset.error: "Interrupted by server restart"},
            synchronize_session=False)
