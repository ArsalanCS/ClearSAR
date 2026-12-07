"""
UC-08 Evaluate Model: run the active model over a dataset's SAR images and score the
outputs against the paired real optical images (PSNR, SSIM). One run at a time so
evaluation never competes with itself for the GPU.
"""
from __future__ import annotations

import random
import statistics
import threading
import time
from datetime import datetime, timezone

from PIL import Image

from .config import get_settings
from .datasets import pairs
from .db import session_scope
from .inference import translate
from .metrics import psnr, ssim
from .models import EvalStatus, EvaluationRun

_run_lock = threading.Lock()


def start(run_id: int, dataset_id: int, n: int, season: str, terrain: str) -> None:
    threading.Thread(target=_run, args=(run_id, dataset_id, n, season, terrain), daemon=True).start()


def _set(run_id: int, **kw):
    with session_scope() as s:
        r = s.get(EvaluationRun, run_id)
        for k, v in kw.items():
            setattr(r, k, v)


def _run(run_id: int, dataset_id: int, n: int, season: str, terrain: str) -> None:
    size = get_settings().img_size
    with _run_lock:
        t0 = time.time()
        try:
            items = pairs(dataset_id)
            if not items:
                raise RuntimeError("Dataset has no SAR/optical pairs")
            if n < len(items):  # fixed seed: the same subset every run, so runs are comparable
                items = sorted(random.Random(dataset_id).sample(items, n))
            _set(run_id, status=EvalStatus.running, num_samples=len(items))

            samples = []
            for i, (name, sar_p, opt_p) in enumerate(items, 1):
                ts = time.time()
                pred = translate(Image.open(sar_p), season, terrain)
                secs = time.time() - ts
                gt = Image.open(opt_p)
                samples.append({"name": name, "psnr": round(psnr(pred, gt, size), 4),
                                "ssim": round(ssim(pred, gt, size), 4), "seconds": round(secs, 3)})
                if i % 5 == 0 or i == len(items):
                    _set(run_id, done_samples=i)

            ps = [s["psnr"] for s in samples if s["psnr"] != float("inf")]
            ss = [s["ssim"] for s in samples]
            _set(run_id, status=EvalStatus.completed,
                 psnr=round(statistics.fmean(ps), 4) if ps else None,
                 ssim=round(statistics.fmean(ss), 4),
                 psnr_std=round(statistics.pstdev(ps), 4) if len(ps) > 1 else 0.0,
                 ssim_std=round(statistics.pstdev(ss), 4) if len(ss) > 1 else 0.0,
                 avg_inference_s=round(statistics.fmean(s["seconds"] for s in samples), 3),
                 samples=samples, completed_at=datetime.now(timezone.utc),
                 elapsed_s=round(time.time() - t0, 2))
        except Exception as e:  # noqa: BLE001
            _set(run_id, status=EvalStatus.failed, error=str(e),
                 completed_at=datetime.now(timezone.utc), elapsed_s=round(time.time() - t0, 2))
