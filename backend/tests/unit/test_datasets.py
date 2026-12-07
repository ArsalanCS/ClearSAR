"""Unit tests: dataset pairing and validation (app/datasets.py), UC-09 Manage Dataset."""
import io
import zipfile
from pathlib import Path, PurePosixPath

import pytest
from PIL import Image

from app import datasets as ds
from app.db import init_db, session_scope
from app.models import Dataset, DatasetStatus


def _png(mode="L", color=90):
    b = io.BytesIO()
    Image.new(mode, (16, 16), color).save(b, "PNG")
    return b.getvalue()


def _zip(tmp_path: Path, entries: dict) -> Path:
    p = tmp_path / "d.zip"
    with zipfile.ZipFile(p, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return p


@pytest.mark.parametrize("path,role", [
    ("x/sar/a.png", "sar"), ("x/S1/a.png", "sar"), ("vv/a.png", "sar"),
    ("x/optical/a.png", "optical"), ("opt/a.png", "optical"), ("s2/a.png", "optical"), ("rgb/a.png", "optical"),
    ("ROIs1158_spring_s1_1_p30.png", "sar"), ("ROIs1158_spring_s2_1_p30.png", "optical"),
    ("misc/a.png", None), ("s12/a_s3_1.png", None),
])
def test_role_detection(path, role):
    """UT-17 | Image role from folder or SEN12MS file name | sar / optical / None as listed"""
    assert ds._role(PurePosixPath(path)) == role


def test_sen12ms_names_pair_to_same_key():
    """UT-18 | SEN12MS s1/s2 names map to the same pair key | Keys equal"""
    a = ds._key(PurePosixPath("ROIs1158_spring_s1_1_p30.png"))
    b = ds._key(PurePosixPath("ROIs1158_spring_s2_1_p30.png"))
    assert a == b == "ROIs1158_spring_sx_1_p30"


def test_key_sanitises_unsafe_characters():
    """UT-19 | Pair keys cannot contain path separators or odd characters | Only [A-Za-z0-9_.-] remain"""
    k = ds._key(PurePosixPath("sar/we ird$name(1).png"))
    assert k == "we_ird_name_1_" and "/" not in k


def test_validate_rejects_non_zip(tmp_path):
    """UT-20 | Non-zip upload is rejected | ValueError 'must be a .zip'"""
    p = tmp_path / "a.zip"
    p.write_bytes(b"not a zip")
    with pytest.raises(ValueError, match="zip"):
        ds.validate_zip_header(p)


def test_validate_rejects_zip_without_images(tmp_path):
    """UT-21 | Zip with no images is rejected | ValueError 'No images'"""
    with pytest.raises(ValueError, match="No images"):
        ds.validate_zip_header(_zip(tmp_path, {"readme.txt": "hi"}))


def test_validate_accepts_image_zip(tmp_path):
    """UT-22 | Zip containing images passes the header check | No exception"""
    ds.validate_zip_header(_zip(tmp_path, {"sar/a.png": _png()}))


def test_ingest_pairs_skips_and_reports(tmp_path):
    """UT-23 | Ingest stores valid pairs and reports orphan/corrupt files | 2 pairs ready, 3 skipped with reasons"""
    init_db()
    z = _zip(tmp_path, {
        "d/sar/a.png": _png(), "d/optical/a.png": _png("RGB", (1, 2, 3)),
        "d/sar/b.png": _png(), "d/optical/b.png": _png("RGB", (4, 5, 6)),
        "d/sar/orphan.png": _png(),                                       # no optical
        "d/sar/bad.png": _png(), "d/optical/bad.png": b"corrupt",         # unreadable
        "d/notes/c.png": _png(),                                          # no role
        "__MACOSX/d/sar/._a.png": b"x",                                   # ignored
    })
    with session_scope() as s:
        d = Dataset(name="unit")
        s.add(d)
        s.flush()
        did = d.id
    ds._ingest(did, z)
    with session_scope() as s:
        d = s.get(Dataset, did)
        assert d.status == DatasetStatus.ready and d.num_pairs == 2 and d.skipped == 3
        assert len(d.report["skipped"]) == 3
    names = [n for n, _, _ in ds.pairs(did)]
    assert names == ["a", "b"]
    assert Image.open(ds.dataset_dir(did) / "sar" / "a.png").mode == "L"
    assert Image.open(ds.dataset_dir(did) / "optical" / "a.png").mode == "RGB"
    assert not z.exists()                       # temp upload removed
    ds.delete_files(did)
    assert not ds.dataset_dir(did).exists()


def test_ingest_without_pairs_is_invalid(tmp_path):
    """UT-24 | Dataset with no valid pairs is marked invalid | status=invalid, error set"""
    init_db()
    z = _zip(tmp_path, {"sar/only.png": _png()})
    with session_scope() as s:
        d = Dataset(name="empty")
        s.add(d)
        s.flush()
        did = d.id
    ds._ingest(did, z)
    with session_scope() as s:
        d = s.get(Dataset, did)
        assert d.status == DatasetStatus.invalid and "No valid" in d.error
