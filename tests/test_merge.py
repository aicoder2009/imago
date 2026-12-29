"""Merging several photos into one."""

import cv2
import numpy as np
import pytest
from PIL import Image
from test_cull import scene

from imago import merge
from imago.errors import ImagoError


def rgb(gray: np.ndarray) -> np.ndarray:
    return np.repeat(gray[..., None], 3, -1).astype(np.uint8)


def test_focus_stack_takes_the_sharp_half_of_each():
    sharp = rgb(scene(1))
    soft = cv2.GaussianBlur(sharp, (0, 0), 4)
    a, b = soft.copy(), soft.copy()
    a[:, :512], b[:, 512:] = sharp[:, :512], sharp[:, 512:]
    out = merge.merge("focus", [a, b])
    assert np.abs(out.astype(int) - sharp).mean() < 0.3 * np.abs(a.astype(int) - sharp).mean()


def test_panorama_is_wider_than_its_parts():
    wide = rgb(cv2.resize(scene(3), (1600, 900)))
    out = merge.merge("panorama", [wide[:, :1000], wide[:, 600:]])
    assert out.shape[1] > 1400


def test_hdr_keeps_both_ends(app, tmp_path):
    base = np.tile(np.linspace(0, 1, 600), (200, 1))
    for name, gain in (("dark.png", 0.35), ("light.png", 2.5)):
        Image.fromarray(rgb(np.clip(base * gain, 0, 1) * 255)).save(tmp_path / name)
    info, _ = app.merge("hdr", ["dark.png", "light.png"], "out.tif")
    out = np.asarray(Image.open(tmp_path / "out.tif"))
    assert info["size"] == [600, 200] and out[:, 590].mean() < 253 and out[:, 60].mean() > 15
    with pytest.raises(ImagoError):
        app.merge("hdr", ["dark.png", "light.png"], "out.tif")
