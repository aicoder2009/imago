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


def test_hdr_drops_what_moved_and_cuts_the_edges():
    base = rgb(cv2.resize(scene(5), (900, 600)))
    moved = np.clip(base * 1.5, 0, 255).astype(np.uint8)
    cv2.rectangle(moved, (300, 250), (420, 350), (150, 20, 20), -1)  # there in one frame only
    moved = np.roll(moved, 12, axis=1)  # and the hand slipped
    out = merge.merge("hdr", [base, moved])
    assert out.shape[1] < 900 and out.shape[0] >= 590
    patch = out[270:330, 330:390].astype(float)
    assert patch[..., 0].mean() - patch[..., 1].mean() < 15  # no red ghost


def test_cut_finds_the_largest_clean_rectangle():
    picture = np.zeros((100, 200, 3), np.uint8)
    valid = np.ones((100, 200), np.uint8)
    valid[:10] = 0
    valid[:, :30] = 0
    assert merge._cut(picture, valid).shape == (90, 170, 3)
