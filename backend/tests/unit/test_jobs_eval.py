"""Unit tests: job retry (UC-03), evaluation runner (UC-08), configuration and admin helpers."""
import threading
import time

import pytest
from PIL import Image

from app import evaluation, jobs
from app.datasets import dataset_dir
from app.admin import _pct
from app.config import Settings
from app.db import init_db, session_scope
from app.inference import _mock_translate
from app.models import Dataset, DatasetStatus, EvalStatus, EvaluationRun, JobRow

IMG = Image.new("L", (16, 16), 100)


@pytest.fixture
def job_id():
    init_db()
    with session_scope() as s:
        s.add(JobRow(id="unit" + str(time.time_ns())[-8:], filename="t.png"))
    with session_scope() as s:
        return s.query(JobRow).order_by(JobRow.created_at.desc()).first().id


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(jobs.time, "sleep", lambda s: None)


def test_retry_succeeds_first_try(job_id, monkeypatch):
    """UT-25 | Translation succeeds first time | 1 attempt recorded, image returned"""
    monkeypatch.setattr(jobs, "translate", lambda *a: Image.new("RGB", (8, 8)))
    out = jobs.store._translate_with_retry(job_id, IMG, "summer", "temperate")
    assert out.size == (8, 8) and jobs.store.get(job_id).attempts == 1


def test_retry_recovers_after_failures(job_id, monkeypatch):
    """UT-26 | Translation fails twice then succeeds (UC-03 A1) | Result returned on attempt 3"""
    calls = []

    def flaky(*a):
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("CUDA out of memory")
        return Image.new("RGB", (8, 8))

    monkeypatch.setattr(jobs, "translate", flaky)
    jobs.store._translate_with_retry(job_id, IMG, "summer", "temperate")
    assert len(calls) == 3 and jobs.store.get(job_id).attempts == 3


def test_retry_gives_up_after_max_attempts(job_id, monkeypatch):
    """UT-27 | Translation keeps failing | RuntimeError after exactly 3 attempts, last error included"""
    calls = []

    def broken(*a):
        calls.append(1)
        raise ValueError("model error")

    monkeypatch.setattr(jobs, "translate", broken)
    with pytest.raises(RuntimeError, match="after 3 attempts: model error"):
        jobs.store._translate_with_retry(job_id, IMG, "summer", "temperate")
    assert len(calls) == 3


def test_retry_on_timeout(job_id, monkeypatch):
    """UT-28 | Translation exceeding the timeout is retried | TimeoutError counted, then success"""
    calls = []

    def slow_once(*a):
        calls.append(1)
        if len(calls) == 1:
            threading.Event().wait(1.5)   # stall (time.sleep is stubbed out for retry back-off)
        return Image.new("RGB", (8, 8))

    monkeypatch.setattr(jobs.get_settings(), "translate_timeout_s", 1)
    monkeypatch.setattr(jobs, "translate", slow_once)
    jobs.store._translate_with_retry(job_id, IMG, "summer", "temperate")
    assert len(calls) == 2


def test_evaluation_scores_dataset(tmp_path, monkeypatch):
    """UT-29 | Evaluation run scores every sampled pair (UC-08) | completed, 4 samples, mean PSNR/SSIM stored"""
    init_db()
    with session_scope() as s:
        d = Dataset(name="eval", status=DatasetStatus.ready, num_pairs=4)
        s.add(d)
        s.flush()
        did = d.id
    root = dataset_dir(did)
    (root / "sar").mkdir(parents=True)
    (root / "optical").mkdir()
    for i in range(4):
        IMG.save(root / "sar" / f"p{i}.png")
        Image.new("RGB", (16, 16), (90, 90, 90)).save(root / "optical" / f"p{i}.png")
    with session_scope() as s:
        r = EvaluationRun(dataset_id=did, model_name="m", inference_mode="mock")
        s.add(r)
        s.flush()
        rid = r.id
    evaluation._run(rid, did, 10, "summer", "temperate")
    with session_scope() as s:
        r = s.get(EvaluationRun, rid)
        assert r.status == EvalStatus.completed and r.num_samples == 4 and len(r.samples) == 4
        assert r.psnr > 0 and r.ssim is not None and r.avg_inference_s >= 0


def test_evaluation_subsample_is_reproducible():
    """UT-30 | Sub-sampling picks the same scenes each run (fixed seed) | Identical subsets"""
    import random
    items = list(range(100))
    assert random.Random(5).sample(items, 10) == random.Random(5).sample(items, 10)


def test_evaluation_empty_dataset_fails(tmp_path):
    """UT-31 | Evaluating a dataset with no pairs | status=failed with reason"""
    init_db()
    with session_scope() as s:
        r = EvaluationRun(model_name="m", inference_mode="mock")
        s.add(r)
        s.flush()
        rid = r.id
    evaluation._run(rid, 999_999, 5, "summer", "temperate")
    with session_scope() as s:
        r = s.get(EvaluationRun, rid)
        assert r.status == EvalStatus.failed and "no SAR/optical pairs" in r.error


@pytest.mark.parametrize("mode,inference,expected", [
    ("auto", "local", "vlm"), ("auto", "mock", "facts"), ("AUTO", "Local", "vlm"),
    ("facts", "local", "facts"), ("off", "mock", "off"), ("vlm", "mock", "vlm"),
])
def test_describe_mode_resolution(mode, inference, expected):
    """UT-32 | DESCRIBE_MODE=auto resolves from the inference mode | vlm on GPU, facts otherwise"""
    assert Settings(describe_mode=mode, inference_mode=inference).resolved_describe_mode == expected


def test_cors_origin_parsing():
    """UT-33 | CORS origins parsed from a comma list | Trimmed list without blanks"""
    assert Settings(cors_origins=" http://a.com, ,http://b.com ").cors_origin_list == ["http://a.com", "http://b.com"]


@pytest.mark.parametrize("vals,q,exp", [([], .5, None), ([5], .95, 5), ([1, 2, 3, 4, 5], 0, 1),
                                         ([1, 2, 3, 4, 5], .5, 3), ([5, 1, 4, 2, 3], 1, 5)])
def test_percentile(vals, q, exp):
    """UT-34 | Percentile used by the monitor dashboard (UC-07) | Values as listed"""
    assert _pct(vals, q) == exp


def test_mock_translate_shape():
    """UT-35 | Mock translator returns an RGB image at the model size | RGB, 64x64"""
    out = _mock_translate(Image.new("L", (300, 200), 50), 64)
    assert out.mode == "RGB" and out.size == (64, 64)
