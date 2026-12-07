"""Third round of mutation-driven unit tests (closes the real gaps left after run 3)."""
import io
import math
import os
import zipfile

from PIL import Image

from app import datasets as ds, evaluation, jobs
from app.config import get_settings
from app.db import init_db, session_scope
from app.models import Dataset, EvaluationRun, JobRow, SceneDescription
from app.schemas import DescriptionStatus, JobStatus


def _png(mode="L", color=90):
    b = io.BytesIO()
    Image.new(mode, (8, 8), color).save(b, "PNG")
    return b.getvalue()


def _job_with_desc(status):
    init_db()
    jid = "z" + os.urandom(5).hex()
    with session_scope() as s:
        s.add(JobRow(id=jid, filename="f.png"))
        s.flush()
        s.add(SceneDescription(job_id=jid, status=status))
    return jid


def _desc_statuses(jid):
    with session_scope() as s:
        return [d.status for d in s.query(SceneDescription).filter_by(job_id=jid)]


def test_fail_pending_desc_only_touches_own_pending_rows():
    """UT-87 | Failing a job removes only its own pending description | Other job's pending row and own completed row kept"""
    mine_pending, other_pending = _job_with_desc(DescriptionStatus.pending), _job_with_desc(DescriptionStatus.pending)
    with session_scope() as s:
        s.add(SceneDescription(job_id=mine_pending, status=DescriptionStatus.completed))
    jobs.store._fail_pending_desc(mine_pending)
    assert _desc_statuses(mine_pending) == [DescriptionStatus.completed]
    assert _desc_statuses(other_pending) == [DescriptionStatus.pending]


def test_job_marked_running_before_translation(monkeypatch):
    """UT-88 | Job status becomes 'running' when processing starts | First progress update sets status=running, stage=ingest"""
    init_db()
    jid = "r" + os.urandom(5).hex()
    with session_scope() as s:
        s.add(JobRow(id=jid, filename="r.png"))
    updates = []
    real = jobs.store._set
    monkeypatch.setattr(jobs.store, "_set", lambda j, **kw: (updates.append(kw), real(j, **kw)))
    monkeypatch.setattr(jobs.store, "_describe", lambda j: None)
    jobs.store._run(jid, _png())
    assert updates[0]["status"] == JobStatus.running and updates[0]["progress"] == 8


def _zip_ingest(tmp_path, entries):
    init_db()
    p = tmp_path / "z.zip"
    with zipfile.ZipFile(p, "w") as z:
        for k, v in entries:
            z.writestr(k, v)
    with session_scope() as s:
        d = Dataset(name="z")
        s.add(d)
        s.flush()
        did = d.id
    ds._ingest(did, p)
    with session_scope() as s:
        return did, s.get(Dataset, did)


def test_roleless_file_first_does_not_stop_ingest(tmp_path):
    """UT-89 | A file outside sar/ or optical/ is skipped with a reason and the rest still ingest | 1 pair stored; reason listed"""
    did, d = _zip_ingest(tmp_path, [("misc/readme.png", _png()), ("sar/a.png", _png()), ("optical/a.png", _png("RGB", 3))])
    assert d.num_pairs == 1 and d.report["skipped"] == ["misc/readme.png: not in a sar/ or optical/ folder"]


def test_grayscale_optical_stored_as_rgb(tmp_path):
    """UT-90 | Optical images are always stored as RGB (even if uploaded greyscale) | Stored optical mode RGB"""
    did, d = _zip_ingest(tmp_path, [("sar/a.png", _png()), ("optical/a.png", _png("L", 120))])
    assert Image.open(ds.dataset_dir(did) / "optical" / "a.png").mode == "RGB"


def _eval(tmp_path, n, translate, monkeypatch):
    init_db()
    with session_scope() as s:
        d = Dataset(name="e", num_pairs=n)
        s.add(d)
        s.flush()
        did = d.id
    root = ds.dataset_dir(did)
    (root / "sar").mkdir(parents=True)
    (root / "optical").mkdir()
    for i in range(n):
        Image.new("L", (8, 8), 50).save(root / "sar" / f"p{i}.png")
        Image.new("RGB", (8, 8), (100, 100, 100)).save(root / "optical" / f"p{i}.png")
    monkeypatch.setattr(evaluation, "translate", translate)
    monkeypatch.setattr(get_settings(), "img_size", 8)
    with session_scope() as s:
        r = EvaluationRun(dataset_id=did, model_name="m", inference_mode="mock")
        s.add(r)
        s.flush()
        rid = r.id
    evaluation._run(rid, did, n, "summer", "temperate")
    with session_scope() as s:
        return s.get(EvaluationRun, rid)


def test_perfect_reconstruction_has_no_mean_psnr(tmp_path, monkeypatch):
    """UT-91 | All scenes reconstructed perfectly (PSNR infinite) | Run completes; mean PSNR None, SSIM 1.0"""
    r = _eval(tmp_path, 2, lambda *a: Image.new("RGB", (8, 8), (100, 100, 100)), monkeypatch)
    assert r.status.value == "completed" and r.psnr is None and r.ssim == 1.0


def test_two_scene_ssim_std_and_rounding(tmp_path, monkeypatch):
    """UT-92 | Two-scene run reports SSIM std-dev and 4-decimal means; timings rounded | ssim_std > 0, values rounded to 4/3/2 decimals"""
    vals = iter([40, 200])
    rng_img = lambda v: Image.frombytes("RGB", (8, 8), bytes((v + 7 * i) % 256 for i in range(192)))
    r = _eval(tmp_path, 2, lambda *a: rng_img(next(vals)), monkeypatch)
    ss = [s["ssim"] for s in r.samples]
    assert r.ssim_std > 0 and r.ssim == round(sum(ss) / 2, 4)
    assert r.ssim == round(r.ssim, 4) and r.avg_inference_s == round(r.avg_inference_s, 3)
    assert r.elapsed_s == round(r.elapsed_s, 2) and not math.isnan(r.ssim)


def test_evaluation_start_uses_daemon_thread(monkeypatch):
    """UT-93 | Evaluation runs in a background daemon thread | Thread(target=_run, daemon=True) started"""
    made = {}

    class T:
        def __init__(self, target, args, daemon=None):
            made.update(target=target, args=args, daemon=daemon)

        def start(self):
            made["started"] = True

    monkeypatch.setattr(evaluation.threading, "Thread", T)
    evaluation.start(1, 2, 3, "fall", "urban")
    assert made == {"target": evaluation._run, "args": (1, 2, 3, "fall", "urban"), "daemon": True, "started": True}
