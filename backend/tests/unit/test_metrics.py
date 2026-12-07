"""Unit tests: image-quality metrics (app/metrics.py) used by UC-08 Evaluate Model."""
import math

import numpy as np
from PIL import Image

from app.metrics import psnr, ssim

GREY = Image.new("RGB", (32, 32), (100, 100, 100))


def test_psnr_identical_is_infinite():
    """UT-10 | PSNR of identical images | +infinity"""
    assert psnr(GREY, GREY, 32) == float("inf")


def test_psnr_known_value():
    """UT-11 | PSNR matches the formula for a uniform error of 10 grey levels | 10*log10(255^2/100) = 28.13 dB"""
    other = Image.new("RGB", (32, 32), (110, 110, 110))
    assert math.isclose(psnr(GREY, other, 32), 10 * math.log10(255 ** 2 / 100), rel_tol=1e-9)


def test_psnr_decreases_with_error():
    """UT-12 | Larger error gives lower PSNR | PSNR(err 50) < PSNR(err 10)"""
    near = Image.new("RGB", (32, 32), (110, 110, 110))
    far = Image.new("RGB", (32, 32), (150, 150, 150))
    assert psnr(GREY, far, 32) < psnr(GREY, near, 32)


def test_ssim_identical_is_one():
    """UT-13 | SSIM of identical images | 1.0"""
    img = Image.fromarray(np.random.default_rng(0).integers(0, 255, (32, 32, 3), dtype=np.uint8))
    assert math.isclose(ssim(img, img, 32), 1.0, abs_tol=1e-9)


def test_ssim_symmetric_and_bounded():
    """UT-14 | SSIM is symmetric and within [-1, 1] | ssim(a,b) == ssim(b,a); -1 <= value < 1"""
    rng = np.random.default_rng(1)
    a = Image.fromarray(rng.integers(0, 255, (32, 32, 3), dtype=np.uint8))
    b = Image.fromarray(rng.integers(0, 255, (32, 32, 3), dtype=np.uint8))
    v = ssim(a, b, 32)
    assert math.isclose(v, ssim(b, a, 32), abs_tol=1e-12) and -1 <= v < 1


def test_ssim_penalises_structure_loss():
    """UT-15 | SSIM drops when structure is destroyed (noise vs blank) | SSIM(noisy, flat) < 0.1"""
    noisy = Image.fromarray(np.random.default_rng(2).integers(0, 255, (32, 32, 3), dtype=np.uint8))
    assert ssim(noisy, GREY, 32) < 0.1


def test_metrics_resize_inputs():
    """UT-16 | Images of different sizes are resized before scoring | Same score as pre-resized pair"""
    big = Image.new("RGB", (128, 128), (110, 110, 110))
    small = Image.new("RGB", (32, 32), (110, 110, 110))
    assert math.isclose(psnr(GREY, big, 32), psnr(GREY, small, 32))
