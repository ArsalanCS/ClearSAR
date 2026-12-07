"""
UC-09 Manage Dataset: ingest a zip of paired SAR / optical images.

Accepted layout (any nesting depth inside the zip):
    <anything>/sar/<name>.png        and   <anything>/optical/<name>.png
Folder aliases: sar | s1 | vv  and  optical | opt | s2 | rgb.
SEN12MS-style names pair up too: ROIs1158_spring_s1_1_p30.png <-> ROIs1158_spring_s2_1_p30.png.

Each image is decoded (integrity check), converted (SAR -> 8-bit grayscale, optical -> RGB)
and written as PNG under STORAGE_DIR/datasets/<id>/{sar,optical}/<pair>.png. Unpaired or
unreadable files are skipped and listed in the dataset's validation report.
"""
from __future__ import annotations

import re
import shutil
import threading
import zipfile
from pathlib import Path, PurePosixPath

from PIL import Image

from .config import get_settings
from .db import session_scope
from .models import Dataset, DatasetStatus

IMG_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}
SAR_DIRS = {"sar", "s1", "vv"}
OPT_DIRS = {"optical", "opt", "s2", "rgb"}
_SENSOR = re.compile(r"(^|[_\-])s[12]([_\-]|$)", re.I)
_REPORT_LIMIT = 50  # skipped-file notes kept in the report


def dataset_dir(dataset_id: int) -> Path:
    return Path(get_settings().datasets_dir) / str(dataset_id)


def pairs(dataset_id: int) -> list[tuple[str, Path, Path]]:
    """(name, sar_path, optical_path) for every stored pair, sorted by name."""
    root = dataset_dir(dataset_id)
    out = []
    for sar in sorted((root / "sar").glob("*.png")):
        opt = root / "optical" / sar.name
        if opt.exists():
            out.append((sar.stem, sar, opt))
    return out


def _role(path: PurePosixPath) -> str | None:
    parts = {p.lower() for p in path.parts[:-1]}
    if parts & SAR_DIRS:
        return "sar"
    if parts & OPT_DIRS:
        return "optical"
    stem = path.stem.lower()
    if re.search(r"(^|[_\-])s1([_\-]|$)", stem):
        return "sar"
    if re.search(r"(^|[_\-])s2([_\-]|$)", stem):
        return "optical"
    return None


def _key(path: PurePosixPath) -> str:
    key = _SENSOR.sub(r"\1sx\2", path.stem)
    return re.sub(r"[^A-Za-z0-9_.\-]", "_", key)[:120]


def validate_zip_header(path: Path) -> None:
    """Fast checks before accepting the upload (format + zip-bomb guard)."""
    st = get_settings()
    if not zipfile.is_zipfile(path):
        raise ValueError("Dataset must be a .zip archive")
    with zipfile.ZipFile(path) as z:
        total = sum(i.file_size for i in z.infolist())
        if total > st.max_dataset_mb * 1024 * 1024 * 4:
            raise ValueError("Archive expands beyond the allowed size")
        imgs = [i for i in z.infolist() if PurePosixPath(i.filename).suffix.lower() in IMG_EXT]
        if not imgs:
            raise ValueError("No images found in the archive (.png, .jpg, .tif)")


def ingest_async(dataset_id: int, zip_path: Path) -> None:
    threading.Thread(target=_ingest, args=(dataset_id, zip_path), daemon=True).start()


def _ingest(dataset_id: int, zip_path: Path) -> None:
    st = get_settings()
    root = dataset_dir(dataset_id)
    (root / "sar").mkdir(parents=True, exist_ok=True)
    (root / "optical").mkdir(parents=True, exist_ok=True)
    skipped: list[str] = []
    n_skipped = 0
    try:
        with zipfile.ZipFile(zip_path) as z:
            groups: dict[str, dict[str, zipfile.ZipInfo]] = {}
            for info in z.infolist():
                p = PurePosixPath(info.filename)
                if info.is_dir() or p.suffix.lower() not in IMG_EXT or p.name.startswith("."):
                    continue
                if "__MACOSX" in p.parts:
                    continue
                role = _role(p)
                if role is None:
                    n_skipped += 1
                    skipped.append(f"{info.filename}: not in a sar/ or optical/ folder")
                    continue
                groups.setdefault(_key(p), {})[role] = info

            stored = 0
            for key, g in sorted(groups.items()):
                if stored >= st.max_dataset_pairs:
                    n_skipped += 1
                    continue
                if set(g) != {"sar", "optical"}:
                    n_skipped += 1
                    have = next(iter(g))
                    skipped.append(f"{g[have].filename}: no matching {'optical' if have == 'sar' else 'SAR'} image")
                    continue
                try:
                    with z.open(g["sar"]) as f:
                        sar = Image.open(f)
                        sar.load()
                    with z.open(g["optical"]) as f:
                        opt = Image.open(f)
                        opt.load()
                    sar.convert("L").save(root / "sar" / f"{key}.png")
                    opt.convert("RGB").save(root / "optical" / f"{key}.png")
                    stored += 1
                except Exception as e:  # noqa: BLE001  corrupt / unsupported (e.g. 13-band TIFF)
                    n_skipped += 1
                    skipped.append(f"{key}: unreadable image ({e.__class__.__name__}: {str(e)[:80]})")

        size = sum(f.stat().st_size for f in root.rglob("*.png"))
        with session_scope() as s:
            d = s.get(Dataset, dataset_id)
            d.num_pairs, d.skipped, d.size_bytes = stored, n_skipped, size
            d.storage_path = str(root)
            d.report = {"skipped": skipped[:_REPORT_LIMIT], "skipped_total": n_skipped}
            if stored == 0:
                d.status = DatasetStatus.invalid
                d.error = "No valid SAR/optical pairs found"
            else:
                d.status = DatasetStatus.ready
    except Exception as e:  # noqa: BLE001
        with session_scope() as s:
            d = s.get(Dataset, dataset_id)
            d.status, d.error = DatasetStatus.invalid, f"Could not read archive: {e}"
    finally:
        zip_path.unlink(missing_ok=True)


def delete_files(dataset_id: int) -> None:
    shutil.rmtree(dataset_dir(dataset_id), ignore_errors=True)
