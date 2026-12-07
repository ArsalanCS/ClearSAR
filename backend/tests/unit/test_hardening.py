"""Unit tests added after the first mutation-testing run (mutmut) to kill surviving mutants:
exact status codes / messages, boundary values, and argument pass-through."""
import io
import math
import os
import statistics
import zipfile

import numpy as np
import pytest
from fastapi import HTTPException
from PIL import Image
from scipy.ndimage import gaussian_filter

from app import auth, datasets as ds, evaluation, jobs, security
from app.auth import UserOut, current_user, make_token, require_admin, require_user
from app.config import get_settings
from app.db import init_db, session_scope
from app.metrics import psnr, ssim
from app.models import Dataset, DatasetStatus, EvalStatus, EvaluationRun, JobRow, User, UserRole


# ------------------------------------------------------------------ auth / security
def _user(active=True, role=UserRole.admin) -> int:
    init_db()
    with session_scope() as s:
        u = User(email=f"u{os.urandom(4).hex()}@t.io", password_hash="x", role=role, is_active=active)
        s.add(u)
        s.flush()
        return u.id


def test_deactivated_user_token_rejected():
    """UT-43 | Token of a deactivated account is refused | current_user returns None"""
    uid = _user(active=False)
    tok, _ = make_token(uid, "admin")
    assert current_user(f"Bearer {tok}") is None


def test_active_user_token_accepted():
    """UT-44 | Valid token of an active account resolves the user | UserOut with matching id and role"""
    uid = _user()
    tok, _ = make_token(uid, "admin")
    u = current_user(f"Bearer {tok}")
    assert u.id == uid and u.role == "admin"


@pytest.mark.parametrize("header", [None, "", "Basic abc", "Token abc", "Bearer"])
def test_missing_or_wrong_scheme(header):
    """UT-45 | Missing header or non-Bearer scheme is anonymous | None"""
    assert current_user(header) is None


def test_bearer_scheme_case_insensitive():
    """UT-46 | 'bearer' scheme accepted in any case | User resolved"""
    uid = _user()
    tok, _ = make_token(uid, "admin")
    assert current_user(f"bearer {tok}").id == uid


def test_require_user_401_with_challenge():
    """UT-47 | Anonymous request to a protected route | HTTP 401 'Sign in required' + WWW-Authenticate: Bearer"""
    with pytest.raises(HTTPException) as e:
        require_user(None)
    assert e.value.status_code == 401 and e.value.detail == "Sign in required"
    assert e.value.headers == {"WWW-Authenticate": "Bearer"}


def test_require_admin_403_for_analyst():
    """UT-48 | Analyst calling an admin route | HTTP 403 'Admin access required'"""
    with pytest.raises(HTTPException) as e:
        require_admin(UserOut(id=1, email="a@b.c", role="analyst"))
    assert e.value.status_code == 403 and e.value.detail == "Admin access required"


def test_require_admin_allows_admin():
    """UT-49 | Admin calling an admin route | Same user returned"""
    u = UserOut(id=1, email="a@b.c", role="admin")
    assert require_admin(u) is u


def test_salt_length():
    """UT-50 | Password salt is 16 random bytes | 32 hex characters, PBKDF2 390000 iterations"""
    algo, iters, salt, digest = security.hash_password("pw").split("$")
    assert len(salt) == 32 and iters == "390000" and len(digest) == 64


def test_secret_key_generated_and_persisted(tmp_path, monkeypatch):
    """UT-51 | Without SECRET_KEY a random key is created once, kept owner-only and reused | 64-hex key file, mode 0600, same key after reload"""
    st = get_settings()
    monkeypatch.setattr(st, "secret_key", "")
    monkeypatch.setattr(st, "storage_dir", str(tmp_path / "nested" / "store"))
    monkeypatch.setattr(auth, "_key", None)
    k1 = auth._secret()
    f = tmp_path / "nested" / "store" / ".secret_key"
    assert f.exists() and len(f.read_text()) == 64 and oct(f.stat().st_mode & 0o777) == "0o600"
    assert auth._secret() is k1                              # cached
    monkeypatch.setattr(auth, "_key", None)
    assert auth._secret() == k1                              # reloaded from the file
    monkeypatch.setattr(auth, "_key", None)


def test_secret_key_from_settings(monkeypatch):
    """UT-52 | SECRET_KEY setting is used when given | Key bytes equal the setting"""
    monkeypatch.setattr(get_settings(), "secret_key", "abc123")
    monkeypatch.setattr(auth, "_key", None)
    assert auth._secret() == b"abc123"
    monkeypatch.setattr(auth, "_key", None)


def test_token_without_exp_rejected():
    """UT-53 | Correctly signed token with no expiry claim is refused | None"""
    import hashlib, hmac, json
    body = auth._b64(json.dumps({"sub": 1, "role": "admin"}).encode())
    sig = auth._b64(hmac.new(auth._secret(), body.encode(), hashlib.sha256).digest())
    assert auth.read_token(f"{body}.{sig}") is None


# ------------------------------------------------------------------ metrics
def _ref_ssim(a, b):
    """Independent SSIM reference (Wang et al. 2004) used to check app.metrics.ssim."""
    x, y = np.asarray(a, float), np.asarray(b, float)
    L, k1, k2, s = 255.0, 0.01, 0.03, 1.5
    vals = []
    for c in range(3):
        p, q = x[..., c], y[..., c]
        mp, mq = gaussian_filter(p, s), gaussian_filter(q, s)
        vp = gaussian_filter(p ** 2, s) - mp ** 2
        vq = gaussian_filter(q ** 2, s) - mq ** 2
        cv = gaussian_filter(p * q, s) - mp * mq
        C1, C2 = (k1 * L) ** 2, (k2 * L) ** 2
        vals.append((((2 * mp * mq + C1) * (2 * cv + C2)) / ((mp ** 2 + mq ** 2 + C1) * (vp + vq + C2))).mean())
    return float(np.mean(vals))


def test_ssim_matches_reference():
    """UT-54 | SSIM equals an independent reference implementation | |difference| < 1e-12"""
    rng = np.random.default_rng(3)
    base = rng.integers(0, 255, (32, 32, 3)).astype(np.uint8)
    noisy = np.clip(base + rng.normal(0, 25, base.shape), 0, 255).astype(np.uint8)
    a, b = Image.fromarray(base), Image.fromarray(noisy)
    assert abs(ssim(a, b, 32) - _ref_ssim(a, b)) < 1e-12


def test_psnr_one_level_error():
    """UT-55 | PSNR for a uniform error of 1 grey level | 48.1308 dB (not infinite)"""
    a = Image.new("RGB", (8, 8), (100, 100, 100))
    b = Image.new("RGB", (8, 8), (101, 101, 101))
    assert math.isclose(psnr(a, b, 8), 20 * math.log10(255), rel_tol=1e-12)


def test_metrics_use_bicubic_resize():
    """UT-56 | Inputs are resized with bicubic interpolation before scoring | Matches a bicubic-resized reference"""
    rng = np.random.default_rng(4)
    big = Image.fromarray(rng.integers(0, 255, (40, 40, 3)).astype(np.uint8))
    ref = big.resize((16, 16), Image.BICUBIC)
    near = big.resize((16, 16), Image.NEAREST)
    assert psnr(big, ref, 16) == float("inf") and psnr(big, near, 16) != float("inf")


# ------------------------------------------------------------------ dataset validation
def _zip_with(tmp_path, size):
    p = tmp_path / "z.zip"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("sar/a.png", b"\0" * size)
    return p


def test_zip_bomb_limit_boundary(tmp_path, monkeypatch):
    """UT-57 | Expanded-size guard at its exact boundary (limit = MAX_DATASET_MB x 4 MiB) | At limit accepted; limit+1 byte rejected"""
    monkeypatch.setattr(get_settings(), "max_dataset_mb", 1)
    limit = 1 * 1024 * 1024 * 4
    ds.validate_zip_header(_zip_with(tmp_path, limit))
    with pytest.raises(ValueError, match=r"^Archive expands beyond the allowed size$"):
        ds.validate_zip_header(_zip_with(tmp_path, limit + 1))


def test_zip_error_messages(tmp_path):
    """UT-58 | Validation error messages are exact (shown to the admin) | Messages as specified"""
    p = tmp_path / "a.zip"
    p.write_bytes(b"nope")
    with pytest.raises(ValueError, match=r"^Dataset must be a \.zip archive$"):
        ds.validate_zip_header(p)
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("a.txt", "x")
    with pytest.raises(ValueError, match=r"^No images found in the archive \(\.png, \.jpg, \.tif\)$"):
        ds.validate_zip_header(p)


# ------------------------------------------------------------------ evaluation
def _dataset(n, tmp_values=None):
    init_db()
    with session_scope() as s:
        d = Dataset(name="h", status=DatasetStatus.ready, num_pairs=n)
        s.add(d)
        s.flush()
        did = d.id
    root = ds.dataset_dir(did)
    (root / "sar").mkdir(parents=True)
    (root / "optical").mkdir()
    for i in range(n):
        Image.new("L", (8, 8), 10 * i).save(root / "sar" / f"p{i:02d}.png")
        Image.new("RGB", (8, 8), (100, 100, 100)).save(root / "optical" / f"p{i:02d}.png")
    return did


def _run(did, n, season="winter", terrain="arid", link=True):
    with session_scope() as s:
        r = EvaluationRun(dataset_id=did if link else None, model_name="m", inference_mode="mock")
        s.add(r)
        s.flush()
        rid = r.id
    evaluation._run(rid, did, n, season, terrain)
    with session_scope() as s:
        return s.get(EvaluationRun, rid)


def test_evaluation_exact_statistics(monkeypatch):
    """UT-59 | Evaluation means, std-devs and per-scene values are exact (UC-08) | Values equal a direct calculation"""
    seen = []
    levels = iter([90, 110, 130])

    def fake_translate(img, season, terrain):
        seen.append((season, terrain))
        return Image.new("RGB", (8, 8), (next(levels),) * 3)

    monkeypatch.setattr(evaluation, "translate", fake_translate)
    monkeypatch.setattr(get_settings(), "img_size", 8)
    r = _run(_dataset(3), 3)
    ps = [20 * math.log10(255) - 10 * math.log10(e ** 2) for e in (10, 10, 30)]
    assert seen == [("winter", "arid")] * 3                        # conditioning passed through
    assert r.status == EvalStatus.completed and r.num_samples == 3 and r.done_samples == 3
    assert [s["name"] for s in r.samples] == ["p00", "p01", "p02"]
    assert [s["psnr"] for s in r.samples] == [round(p, 4) for p in ps]
    assert r.psnr == round(statistics.fmean([round(p, 4) for p in ps]), 4)
    assert r.psnr_std == round(statistics.pstdev([round(p, 4) for p in ps]), 4) > 0
    assert r.ssim_std == round(statistics.pstdev([s["ssim"] for s in r.samples]), 4)
    assert r.completed_at is not None and r.elapsed_s is not None and 0 <= r.elapsed_s < 30
    assert all(len(str(s["seconds"]).split(".")[-1]) <= 3 for s in r.samples)


def test_evaluation_single_sample_std_zero(monkeypatch):
    """UT-60 | Std-dev of a one-scene evaluation | psnr_std = ssim_std = 0.0"""
    monkeypatch.setattr(evaluation, "translate", lambda *a: Image.new("RGB", (8, 8), (90, 90, 90)))
    r = _run(_dataset(1), 1)
    assert r.psnr_std == 0.0 and r.ssim_std == 0.0


def test_evaluation_subsamples_when_n_smaller(monkeypatch):
    """UT-61 | n smaller than the dataset evaluates exactly n scenes | 4 of 10 scenes, sorted names"""
    monkeypatch.setattr(evaluation, "translate", lambda *a: Image.new("RGB", (8, 8), (90, 90, 90)))
    r = _run(_dataset(10), 4)
    names = [s["name"] for s in r.samples]
    assert r.num_samples == 4 and names == sorted(names)


def test_evaluation_progress_reporting(monkeypatch):
    """UT-62 | Progress (done_samples) is saved every 5 scenes and at the end | Updates at 5, 10, 12"""
    updates = []
    real_set = evaluation._set

    def spy(run_id, **kw):
        if "done_samples" in kw:
            updates.append(kw["done_samples"])
        real_set(run_id, **kw)

    monkeypatch.setattr(evaluation, "_set", spy)
    monkeypatch.setattr(evaluation, "translate", lambda *a: Image.new("RGB", (8, 8), (90, 90, 90)))
    _run(_dataset(12), 12)
    assert updates == [5, 10, 12]


def test_evaluation_failure_message():
    """UT-63 | Evaluation of a dataset with no pairs | failed, error 'Dataset has no SAR/optical pairs', timing recorded"""
    init_db()
    r = _run(987_654, 5, link=False)
    assert r.status == EvalStatus.failed and r.error == "Dataset has no SAR/optical pairs"
    assert r.completed_at is not None and r.elapsed_s is not None and r.elapsed_s >= 0


# ------------------------------------------------------------------ retry (UC-03)
@pytest.fixture
def jid():
    init_db()
    j = "h" + os.urandom(5).hex()
    with session_scope() as s:
        s.add(JobRow(id=j, filename="x.png"))
    return j


def test_retry_messages_backoff_and_args(jid, monkeypatch):
    """UT-64 | Retry records 'Retrying (n/N) after: <error>', backs off 2s then 4s, passes season/terrain | Messages, sleeps [2, 4], args as given"""
    sleeps, args, errors = [], [], []
    monkeypatch.setattr(jobs.time, "sleep", sleeps.append)
    real_set = jobs.store._set

    def spy(job_id, **kw):
        if "error" in kw:
            errors.append(kw["error"])
        real_set(job_id, **kw)

    monkeypatch.setattr(jobs.store, "_set", spy)

    def flaky(img, season, terrain):
        args.append((season, terrain))
        if len(args) < 3:
            raise RuntimeError(f"boom{len(args)}")
        return Image.new("RGB", (4, 4))

    monkeypatch.setattr(jobs, "translate", flaky)
    jobs.store._translate_with_retry(jid, Image.new("L", (4, 4)), "fall", "coastal")
    assert args == [("fall", "coastal")] * 3
    assert sleeps == [2, 4]
    assert errors == [None, "Retrying (2/3) after: boom1", "Retrying (3/3) after: boom2"]


def test_retry_backoff_capped(jid, monkeypatch):
    """UT-65 | Back-off grows 2^n seconds but is capped at 10 s | Sleeps [2, 4, 8, 10, 10]"""
    sleeps = []
    monkeypatch.setattr(jobs.time, "sleep", sleeps.append)
    monkeypatch.setattr(get_settings(), "translate_max_attempts", 6)

    def broken(*a):
        raise RuntimeError("x")

    monkeypatch.setattr(jobs, "translate", broken)
    with pytest.raises(RuntimeError, match=r"^Translation failed after 6 attempts: x$"):
        jobs.store._translate_with_retry(jid, Image.new("L", (4, 4)), "summer", "temperate")
    assert sleeps == [2, 4, 8, 10, 10]


def test_single_attempt_setting(jid, monkeypatch):
    """UT-66 | TRANSLATE_MAX_ATTEMPTS=1 disables retries | Exactly 1 call, no sleep"""
    calls, sleeps = [], []
    monkeypatch.setattr(jobs.time, "sleep", sleeps.append)
    monkeypatch.setattr(get_settings(), "translate_max_attempts", 1)

    def broken(*a):
        calls.append(1)
        raise RuntimeError("x")

    monkeypatch.setattr(jobs, "translate", broken)
    with pytest.raises(RuntimeError):
        jobs.store._translate_with_retry(jid, Image.new("L", (4, 4)), "summer", "temperate")
    assert len(calls) == 1 and sleeps == []


def test_timeout_message(jid, monkeypatch):
    """UT-67 | A timed-out attempt is reported with the limit | 'translation exceeded 1s' in the final error"""
    import threading
    monkeypatch.setattr(jobs.time, "sleep", lambda s: None)
    monkeypatch.setattr(get_settings(), "translate_timeout_s", 1)
    monkeypatch.setattr(get_settings(), "translate_max_attempts", 1)
    monkeypatch.setattr(jobs, "translate", lambda *a: threading.Event().wait(1.5))
    with pytest.raises(RuntimeError, match="translation exceeded 1s"):
        jobs.store._translate_with_retry(jid, Image.new("L", (4, 4)), "summer", "temperate")


def test_model_metrics_from_card():
    """UT-68 | Reported metrics come from the active model card (UC-06) | PSNR 18.32, SSIM 0.306, LPIPS 0.823"""
    m = jobs.model_metrics()
    assert (m.psnr, m.ssim, m.lpips) == (18.32, 0.306, 0.823)
