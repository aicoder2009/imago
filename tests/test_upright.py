"""Straightening, keystone correction and crops by proportion."""

import cv2
import numpy as np
import pytest
from PIL import Image

from imago import upright
from imago.errors import ImagoError


def street(turn: float = 0, keystone: float = 0) -> Image.Image:
    """Rows and columns of windows, then turned clockwise or leaned back."""
    out = np.full((900, 1200), 40, np.uint8)
    for x in range(120, 1100, 160):
        for y in range(100, 800, 140):
            cv2.rectangle(out, (x, y), (x + 80, y + 90), 220, -1)
    if keystone:
        src = np.float32([[0, 0], [1200, 0], [1200, 900], [0, 900]])
        dst = np.float32([[keystone, 0], [1200 - keystone, 0], [1200, 900], [0, 900]])
        out = cv2.warpPerspective(out, cv2.getPerspectiveTransform(src, dst), (1200, 900), borderValue=40)
    if turn:
        out = cv2.warpAffine(out, cv2.getRotationMatrix2D((600, 450), -turn, 1), (1200, 900), borderValue=40)
    return Image.fromarray(out).convert("RGB")


def test_tilt_is_found():
    assert upright.tilt(street(turn=3)) == pytest.approx(-3, abs=0.2)
    assert upright.tilt(street(turn=-7)) == pytest.approx(7, abs=0.2)
    with pytest.raises(ImagoError):
        upright.tilt(Image.new("RGB", (400, 300), "gray"))


def test_leaning_uprights_become_plumb():
    leaned = street(keystone=90)
    matrix, w, h = upright.upright(leaned, 100)
    out = cv2.warpPerspective(np.asarray(leaned), matrix, (w, h))
    lean, plumb, length = upright._leans(upright._lines(Image.fromarray(out)))
    assert np.average(np.abs(lean[plumb]), weights=length[plumb]) < 0.5
    assert 0.6 < w / 1200 <= 1 and w / h == pytest.approx(4 / 3, abs=0.01)


def test_crop_to_proportions_keeps_the_focus(app, doc):
    report, _ = doc({"op": "crop", "aspect": "1:1", "focus": [190, 60]})
    assert app.inspect("p.imago")["canvas"] == [120, 120]
    with pytest.raises(ImagoError):
        doc({"op": "crop", "aspect": "1:1", "x": 0})
