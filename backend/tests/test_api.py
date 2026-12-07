"""
End-to-end API tests for every SRS use case, in mock inference mode (no GPU needed).

    cd backend && pip install -r requirements.txt pytest httpx && pytest -q
Set TEST_DATABASE_URL=postgresql+psycopg://... to run against PostgreSQL instead of SQLite.
"""
import io
import time
import zipfile

import pytest

from fastapi.testclient import TestClient
from PIL import Image

from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def admin(client):
    r = client.post("/api/auth/login", json={"email": "admin@clearsar.test", "password": "S3cure-pass!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _png(mode="L", color=128, size=64) -> bytes:
    b = io.BytesIO()
    Image.new(mode, (size, size), color).save(b, "PNG")
    return b.getvalue()


def _wait(fn, done, timeout=30):
    t = time.time()
    while time.time() - t < timeout:
        v = fn()
        if done(v):
            return v
        time.sleep(0.2)
    raise AssertionError(f"timed out; last value {v}")


# ---------------------------------------------------------------- UC-01 / UC-02
def test_uc02_rejects_bad_files(client):
    """IT-01 | UC-02 Validate File: unsupported, empty and corrupt uploads are rejected | HTTP 415 / 400 / 400"""
    assert client.post("/api/translate", files={"file": ("a.exe", b"xx")}).status_code == 415
    assert client.post("/api/translate", files={"file": ("a.png", b"")}).status_code == 400
    assert client.post("/api/translate", files={"file": ("a.png", b"not an image")}).status_code == 400


# ------------------------------------------------- UC-01, 03, 04, 05, 06 (+ database)
def test_upload_translate_describe_view(client):
    """IT-02 | UC-01/03/04/05/06 Upload, translate, describe and view results | Job completes; result, images, metrics and description returned"""
    r = client.post("/api/translate", files={"file": ("scene.png", _png())},
                    data={"season": "winter", "terrain": "arctic", "purpose": "flood"})
    assert r.status_code == 202
    jid = r.json()["job_id"]

    state = _wait(lambda: client.get(f"/api/jobs/{jid}").json(), lambda s: s["status"] in ("completed", "failed"))
    assert state["status"] == "completed" and state["attempt"] == 1

    res = client.get(f"/api/jobs/{jid}/result").json()                       # UC-05
    assert res["season"] == "winter" and res["terrain"] == "arctic"
    assert set(res["metrics"]) == {"psnr", "ssim", "lpips"}                   # UC-06
    assert client.get(res["sar_url"]).status_code == 200
    assert client.get(res["optical_url"]).headers["content-type"] == "image/png"

    desc = _wait(lambda: client.get(f"/api/jobs/{jid}/description").json(),  # UC-04
                 lambda d: d["status"] in ("completed", "failed"))
    assert desc["status"] == "completed" and desc["engine"] == "facts" and desc["text"]

    # regenerate for another purpose: new row, history kept
    assert client.post(f"/api/jobs/{jid}/description", data={"purpose": "defense"}).status_code == 202
    desc = _wait(lambda: client.get(f"/api/jobs/{jid}/description").json(), lambda d: d["status"] == "completed")
    assert desc["purpose"] == "defense"

    assert any(s["job_id"] == jid for s in client.get("/api/scenes").json())  # library (from DB)


# ---------------------------------------------------------------- UC-03 retry
def test_uc03_retries_then_succeeds(client, monkeypatch):
    """IT-03 | UC-03 Translation retried after a model failure | Job completes on attempt 2"""
    from app import jobs
    calls = {"n": 0}
    real = jobs.translate

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] < 2:
            raise RuntimeError("CUDA out of memory")
        return real(*a, **k)

    monkeypatch.setattr(jobs, "translate", flaky)
    monkeypatch.setattr(jobs.time, "sleep", lambda s: None)
    jid = client.post("/api/translate", files={"file": ("r.png", _png())}).json()["job_id"]
    state = _wait(lambda: client.get(f"/api/jobs/{jid}").json(), lambda s: s["status"] in ("completed", "failed"))
    assert state["status"] == "completed" and state["attempt"] == 2


# ---------------------------------------------------------------- FR 3.2.8 auth
def test_auth(client, admin):
    """IT-04 | FR 3.2.8 Admin login and route protection | Wrong password 401; forged token 401; admin token accepted"""
    assert client.post("/api/auth/login", json={"email": "admin@clearsar.test", "password": "nope"}).status_code == 401
    assert client.get("/api/auth/me", headers=admin).json()["role"] == "admin"
    assert client.get("/api/admin/stats").status_code == 401
    assert client.get("/api/admin/stats", headers={"Authorization": "Bearer forged.token"}).status_code == 401


# ---------------------------------------------------------------- UC-07
def test_uc07_monitor(client, admin):
    """IT-05 | UC-07 Monitor Performance dashboard data | Job counts, success rate, timings, 14-day history, DB status"""
    s = client.get("/api/admin/stats", headers=admin).json()
    assert s["jobs"]["completed"] >= 2 and s["jobs"]["success_rate"] is not None
    assert s["processing_s"]["avg"] is not None and len(s["daily"]) == 14
    assert s["system"]["database"] in ("sqlite", "postgresql")


# ---------------------------------------------------------------- UC-09 + UC-08
def _dataset_zip(n=4) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for i in range(n):
            z.writestr(f"sen12ms/sar/ROIs1_spring_s1_{i}_p{i}.png", _png("L", 40 * i + 20))
            z.writestr(f"sen12ms/optical/ROIs1_spring_s2_{i}_p{i}.png", _png("RGB", (90, 120, 80)))
        z.writestr("sen12ms/sar/orphan.png", _png())             # no optical pair -> skipped
        z.writestr("sen12ms/optical/broken_s2_9.png", b"garbage")  # unreadable -> skipped
        z.writestr("sen12ms/sar/broken_s1_9.png", _png())
    return b.getvalue()


def test_uc09_and_uc08(client, admin):
    """IT-06 | UC-09 Manage Dataset + UC-08 Evaluate Model | 4 pairs stored, 2 skipped; evaluation of 3 scenes completes with PSNR/SSIM"""
    assert client.post("/api/admin/datasets", headers=admin, data={"name": "x"},
                       files={"file": ("x.txt", b"hi")}).status_code == 415
    r = client.post("/api/admin/datasets", headers=admin, data={"name": "SEN12MS test", "source": "SEN12MS"},
                    files={"file": ("d.zip", _dataset_zip())})
    assert r.status_code == 202, r.text
    did = r.json()["id"]
    d = _wait(lambda: client.get(f"/api/admin/datasets/{did}", headers=admin).json(),
              lambda d: d["status"] != "processing")
    assert d["status"] == "ready" and d["num_pairs"] == 4 and d["skipped"] == 2

    assert client.patch(f"/api/admin/datasets/{did}", headers=admin,
                        json={"split": "val"}).json()["split"] == "val"

    # UC-08: baselines + evaluation run
    b = client.post("/api/admin/baselines", headers=admin,
                    json={"name": "Pix2Pix GAN", "kind": "GAN", "psnr": 15.1, "ssim": 0.21})
    assert b.status_code == 201
    assert len(client.get("/api/admin/baselines", headers=admin).json()) >= 2

    run = client.post("/api/admin/evaluations", headers=admin, json={"dataset_id": did, "max_samples": 3})
    assert run.status_code == 202, run.text
    rid = run.json()["id"]
    run = _wait(lambda: client.get(f"/api/admin/evaluations/{rid}", headers=admin).json(),
                lambda r: r["status"] in ("completed", "failed"))
    assert run["status"] == "completed", run
    assert run["num_samples"] == 3 and len(run["samples"]) == 3
    assert run["psnr"] > 0 and -1 <= run["ssim"] <= 1

    assert client.delete(f"/api/admin/datasets/{did}", headers=admin).status_code == 204
    assert client.get(f"/api/admin/datasets/{did}", headers=admin).status_code == 404


def test_metrics_sanity():
    """IT-07 | PSNR/SSIM sanity on identical and different images | PSNR inf, SSIM 1 for identical; SSIM < 0.5 for different"""
    from app.metrics import psnr, ssim
    a = Image.new("RGB", (32, 32), (100, 150, 200))
    assert psnr(a, a, 32) == float("inf") and abs(ssim(a, a, 32) - 1) < 1e-9
    assert ssim(a, Image.new("RGB", (32, 32), (0, 0, 0)), 32) < 0.5
