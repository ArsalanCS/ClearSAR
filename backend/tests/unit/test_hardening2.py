"""Second round of mutation-driven unit tests: failure paths of the job pipeline and scene
description, what a job stores on creation, and dataset-ingest limits/reporting."""
import io
import os
import zipfile

import pytest
from PIL import Image

from app import auth, datasets as ds, jobs
from app.config import get_settings
from app.db import init_db, session_scope
from app.models import Dataset, DatasetStatus, JobRow, SceneDescription, User, UserRole
from app.schemas import DescriptionStatus, JobStatus, Stage


def _png(mode="L", color=90, size=16):
    b = io.BytesIO()
    Image.new(mode, (size, size), color).save(b, "PNG")
    return b.getvalue()


@pytest.fixture(autouse=True)
def _sync_threads(monkeypatch):
    """Run background work inline so each test can assert on the final state."""
    real_thread = jobs.threading.Thread

    def thread_factory(*pos, target=None, args=(), daemon=None, **kw):
        """Run the app's own worker threads inline; any other thread (e.g. the retry pool) is real."""
        mod = getattr(target, "__module__", "") or ""
        if pos or kw or not mod.startswith("app."):
            return real_thread(*pos, target=target, args=args, daemon=daemon, **kw)

        class Inline:
            def start(self):
                assert daemon is True, "worker threads must be daemon threads"
                target(*args)
        return Inline()

    monkeypatch.setattr(jobs.threading, "Thread", thread_factory)
    monkeypatch.setattr(jobs.time, "sleep", lambda s: None)
    init_db()


def _descs(job_id):
    with session_scope() as s:
        return [(d.purpose, d.status, d.engine, d.vlm_model, d.text, d.payload, d.error, d.elapsed_s)
                for d in s.query(SceneDescription).filter_by(job_id=job_id).order_by(SceneDescription.id)]


def _row(job_id):
    with session_scope() as s:
        return s.get(JobRow, job_id)


# ------------------------------------------------------------------ job pipeline
def test_create_stores_inputs_and_completes(monkeypatch):
    """UT-69 | New job stores its inputs, owner and model, then completes (UC-01/03) | Row fields set; status completed at 100%, stage done, timings recorded"""
    with session_scope() as s:
        u = User(email=f"o{os.urandom(3).hex()}@t.io", password_hash="x", role=UserRole.analyst)
        s.add(u)
        s.flush()
        uid = u.id
    j = jobs.store.create("s.png", _png(), "winter", "arid", "flood", user_id=uid)
    r = _row(j.job_id)
    assert (r.filename, r.file_size, r.season, r.terrain, r.purpose, r.user_id, r.model_name) == \
           ("s.png", len(_png()), "winter", "arid", "flood", uid, get_settings().model_dir)
    assert r.status == JobStatus.completed and r.stage == Stage.done and r.progress == 100
    assert r.sar_key == f"{j.job_id}_sar.png" and r.optical_key == f"{j.job_id}_optical.png"
    assert r.started_at is not None and r.completed_at is not None and 0 <= r.elapsed_s < 30
    assert r.error is None and r.attempts == 1


def test_description_saved_with_all_fields(monkeypatch):
    """UT-70 | Scene description stored with engine, model, text, payload and timing (UC-04) | One completed row with every field"""
    seen = {}

    def fake_describe(sar_path, optical, purpose, terrain, season, seed_key):
        seen.update(purpose=purpose, terrain=terrain, season=season, seed_key=seed_key)
        return {"engine": "vlm", "vlm": "Qwen/Qwen2.5-VL-3B-Instruct", "text": "Fields.",
                "sections": [{"name": "Summary"}], "confidence": {"high": 1}, "ignored": 1}

    monkeypatch.setattr(jobs, "describe", fake_describe)
    j = jobs.store.create("d.png", _png(), "spring", "urban", "defense")
    [(purpose, status, engine, vlm, text, payload, err, el)] = _descs(j.job_id)
    assert seen == {"purpose": "defense", "terrain": "urban", "season": "spring", "seed_key": j.job_id}
    assert (purpose, status, engine, vlm, text, err) == \
           ("defense", DescriptionStatus.completed, "vlm", "Qwen/Qwen2.5-VL-3B-Instruct", "Fields.", None)
    assert payload == {"sections": [{"name": "Summary"}], "confidence": {"high": 1}}
    assert el is not None and 0 <= el < 30
    snap = jobs.store.get(j.job_id)
    assert snap.desc["vlm"] == "Qwen/Qwen2.5-VL-3B-Instruct" and snap.desc["engine"] == "vlm"


def test_description_failure_recorded(monkeypatch):
    """UT-71 | Description model error is recorded, job stays completed (UC-04 exception) | status failed with the error text"""
    def boom(*a, **k):
        raise RuntimeError("VLM out of memory")

    monkeypatch.setattr(jobs, "describe", boom)
    j = jobs.store.create("f.png", _png())
    [(_, status, *_rest, err, _el)] = _descs(j.job_id)
    assert status == DescriptionStatus.failed and err == "VLM out of memory"
    snap = jobs.store.get(j.job_id)
    assert snap.status == JobStatus.completed and snap.desc is None and snap.desc_error == "VLM out of memory"


def test_translation_failure_fails_job_and_drops_pending_description(monkeypatch):
    """UT-72 | All translation attempts fail (UC-03 exception) | Job failed with reason; pending description removed"""
    def broken(*a):
        raise RuntimeError("GPU unavailable")

    monkeypatch.setattr(jobs, "translate", broken)
    j = jobs.store.create("x.png", _png())
    r = _row(j.job_id)
    assert r.status == JobStatus.failed and r.error == "Translation failed after 3 attempts: GPU unavailable"
    assert _descs(j.job_id) == []
    snap = jobs.store.get(j.job_id)
    assert snap.desc_status == DescriptionStatus.off and snap.desc_error is None and snap.desc_elapsed_s is None


def test_unreadable_upload_rejected_message():
    """UT-73 | Non-image upload rejected at ingest (UC-02) | failed, 'Rejected: not a readable image', no description row"""
    j = jobs.store.create("bad.png", b"definitely not an image")
    assert j.status == JobStatus.failed and j.error == "Rejected: not a readable image"
    assert _descs(j.job_id) == [] and j.attempts == 0


def test_describe_off_creates_no_description(monkeypatch):
    """UT-74 | DESCRIBE_MODE=off skips the description | No description row; desc_status off"""
    monkeypatch.setattr(get_settings(), "describe_mode", "off")
    j = jobs.store.create("o.png", _png())
    assert _descs(j.job_id) == [] and jobs.store.get(j.job_id).desc_status == DescriptionStatus.off


def test_redescribe_keeps_history(monkeypatch):
    """UT-75 | Regenerating a description adds a new row and keeps the old one | 2 rows: general then flood; job purpose updated"""
    j = jobs.store.create("h.png", _png(), purpose="general")
    jobs.store.redescribe(j.job_id, "flood")
    rows = _descs(j.job_id)
    assert [(p, s) for p, s, *_ in rows] == [("general", DescriptionStatus.completed), ("flood", DescriptionStatus.completed)]
    assert _row(j.job_id).purpose == "flood" and jobs.store.get(j.job_id).purpose == "flood"


def test_list_newest_first_completed_only(monkeypatch):
    """UT-76 | Library lists only completed scenes, newest first (UC-05) | Failed job excluded; order newest -> oldest"""
    a = jobs.store.create("a.png", _png()).job_id
    jobs.store.create("bad.png", b"x")
    b = jobs.store.create("b.png", _png()).job_id
    ids = [j.job_id for j in jobs.store.list()]
    assert ids.index(b) < ids.index(a) and all(jobs.store.get(i).status == JobStatus.completed for i in ids)


def test_get_unknown_job():
    """UT-77 | Unknown job id | None"""
    assert jobs.store.get("does-not-exist") is None


# ------------------------------------------------------------------ dataset ingest
def _ingest(tmp_path, entries):
    p = tmp_path / f"{os.urandom(3).hex()}.zip"
    with zipfile.ZipFile(p, "w") as z:
        for k, v in entries.items():
            z.writestr(k, v)
    with session_scope() as s:
        d = Dataset(name="t")
        s.add(d)
        s.flush()
        did = d.id
    ds._ingest(did, p)
    with session_scope() as s:
        return did, s.get(Dataset, did), p


def test_ingest_report_and_storage(tmp_path):
    """UT-78 | Ingest report lists reasons, counts and stored size (UC-09) | Exact skip messages, skipped_total, storage path, size of stored PNGs"""
    did, d, zp = _ingest(tmp_path, {
        "x/sar/a.png": _png(), "x/optical/a.png": _png("RGB", (1, 2, 3)),
        "x/sar/lonely.png": _png(), "x/optical/alone.png": _png("RGB", (1, 2, 3)),
        "x/.hidden.png": _png(), "__MACOSX/x/sar/a.png": b"junk", "x/sar/notes.txt": b"t",
    })
    assert d.status == DatasetStatus.ready and d.num_pairs == 1 and d.skipped == 2
    assert d.report == {"skipped": ["x/optical/alone.png: no matching SAR image",
                                    "x/sar/lonely.png: no matching optical image"], "skipped_total": 2}
    root = ds.dataset_dir(did)
    assert d.storage_path == str(root)
    assert d.size_bytes == sum(f.stat().st_size for f in root.rglob("*.png")) > 0
    assert not zp.exists()


def test_ingest_pair_limit(tmp_path, monkeypatch):
    """UT-79 | MAX_DATASET_PAIRS caps stored pairs; the rest are counted as skipped | 2 stored, 1 skipped"""
    monkeypatch.setattr(get_settings(), "max_dataset_pairs", 2)
    entries = {}
    for i in range(3):
        entries[f"sar/{i}.png"] = _png()
        entries[f"optical/{i}.png"] = _png("RGB", (5, 5, 5))
    _, d, _ = _ingest(tmp_path, entries)
    assert d.num_pairs == 2 and d.skipped == 1


def test_ingest_unreadable_reason(tmp_path):
    """UT-80 | Corrupt image reported with the decoder error | '<pair>: unreadable image (UnidentifiedImageError: ...)'"""
    _, d, _ = _ingest(tmp_path, {"sar/c.png": _png(), "optical/c.png": b"garbage"})
    assert d.status == DatasetStatus.invalid and d.report["skipped"][0].startswith("c: unreadable image (UnidentifiedImageError: ")
    assert d.error == "No valid SAR/optical pairs found"


def test_ingest_bad_archive(tmp_path):
    """UT-81 | Archive that cannot be opened marks the dataset invalid | invalid, 'Could not read archive: ...'"""
    p = tmp_path / "broken.zip"
    p.write_bytes(b"PK\x03\x04 not really a zip")
    with session_scope() as s:
        d = Dataset(name="b")
        s.add(d)
        s.flush()
        did = d.id
    ds._ingest(did, p)
    with session_scope() as s:
        d = s.get(Dataset, did)
        assert d.status == DatasetStatus.invalid and d.error.startswith("Could not read archive: ")
    assert not p.exists()


def test_reingest_into_existing_folders_and_delete(tmp_path):
    """UT-82 | Ingest tolerates existing folders; delete removes files | Pairs stored; folder gone after delete (idempotent)"""
    with session_scope() as s:
        d = Dataset(name="r")
        s.add(d)
        s.flush()
        did = d.id
    (ds.dataset_dir(did) / "sar").mkdir(parents=True)
    p = tmp_path / "r.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("sar/a.png", _png())
        z.writestr("optical/a.png", _png("RGB", (5, 5, 5)))
    ds._ingest(did, p)
    assert [n for n, _, _ in ds.pairs(did)] == ["a"]
    ds.delete_files(did)
    ds.delete_files(did)
    assert not ds.dataset_dir(did).exists()


def test_ingest_async_runs_in_daemon_thread(tmp_path):
    """UT-83 | Dataset validation starts in a background daemon thread | Thread target/args correct, daemon=True"""
    with session_scope() as s:
        d = Dataset(name="a")
        s.add(d)
        s.flush()
        did = d.id
    p = tmp_path / "a.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("sar/a.png", _png())
        z.writestr("optical/a.png", _png("RGB", (5, 5, 5)))
    ds.ingest_async(did, p)
    with session_scope() as s:
        assert s.get(Dataset, did).status == DatasetStatus.ready


def test_key_length_limit():
    """UT-84 | Pair keys are truncated to 120 characters | len == 120"""
    from pathlib import PurePosixPath
    assert len(ds._key(PurePosixPath("sar/" + "a" * 300 + ".png"))) == 120


# ------------------------------------------------------------------ token edge cases
def test_token_expires_exactly_at_exp(monkeypatch):
    """UT-85 | Token is invalid at the exact expiry second | None at t == exp; valid at exp - 1"""
    tok, exp = auth.make_token(1, "admin")
    monkeypatch.setattr(auth.time, "time", lambda: exp)
    assert auth.read_token(tok) is None
    monkeypatch.setattr(auth.time, "time", lambda: exp - 1)
    assert auth.read_token(tok) is not None


def test_b64_has_no_padding():
    """UT-86 | Token segments are unpadded base64url | No '=' characters; round-trips for all padding lengths"""
    for n in range(1, 7):
        raw = bytes(range(n))
        enc = auth._b64(raw)
        assert "=" not in enc and auth._unb64(enc) == raw
