"""Image-quality metrics for model evaluation (FR 3.2.7): PSNR and SSIM on 8-bit RGB."""
from __future__ import annotations

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter


def _arr(img: Image.Image, size: int) -> np.ndarray:
    return np.asarray(img.convert("RGB").resize((size, size), Image.BICUBIC), dtype=np.float64)


def psnr(pred: Image.Image, target: Image.Image, size: int = 256) -> float:
    mse = np.mean((_arr(pred, size) - _arr(target, size)) ** 2)
    return float("inf") if mse == 0 else float(10 * np.log10(255.0 ** 2 / mse))


def ssim(pred: Image.Image, target: Image.Image, size: int = 256) -> float:
    """Mean SSIM over RGB channels (Wang et al. 2004; Gaussian window sigma=1.5, L=255)."""
    x, y = _arr(pred, size), _arr(target, size)
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    scores = []
    for ch in range(3):
        a, b = x[..., ch], y[..., ch]
        mu_a, mu_b = gaussian_filter(a, 1.5), gaussian_filter(b, 1.5)
        var_a = gaussian_filter(a * a, 1.5) - mu_a ** 2
        var_b = gaussian_filter(b * b, 1.5) - mu_b ** 2
        cov = gaussian_filter(a * b, 1.5) - mu_a * mu_b
        m = ((2 * mu_a * mu_b + c1) * (2 * cov + c2)) / ((mu_a ** 2 + mu_b ** 2 + c1) * (var_a + var_b + c2))
        scores.append(m.mean())
    return float(np.mean(scores))
