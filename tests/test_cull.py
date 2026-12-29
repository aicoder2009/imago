"""Sorting a shoot."""

import cv2
import numpy as np
from PIL import Image

from imago import cull


def scene(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    out = np.full((768, 1024), 120, np.uint8)
    for _ in range(900):
        x, y, w, h = (int(v) for v in (*rng.integers(0, 1000, 2), *rng.integers(8, 90, 2)))
        cv2.rectangle(out, (x, y), (x + w, y + h), int(rng.integers(20, 235)), -1)
    return out


def test_soft_and_repeated_photos_are_flagged(app, tmp_path):
    shoot = {
        "a.png": cv2.GaussianBlur(scene(1), (0, 0), 4),
        "b.png": scene(1),
        "c.png": scene(2),
        "d.png": np.full((768, 1024), 8, np.uint8),
    }
    for name, pixels in shoot.items():
        Image.fromarray(pixels).save(tmp_path / name)
    info, thumbs = app.cull(["*.png"])
    found = {e["file"]: e for e in info["report"]}
    assert found["b.png"]["keep"] and found["c.png"]["keep"] and info["keep"] == 2
    assert "may be soft" in found["a.png"]["notes"] and "near repeat of b.png" in found["a.png"]["notes"]
    assert "very dark" in found["d.png"]["notes"] and len(thumbs) == 4
    assert cull.blur(Image.fromarray(scene(1))) < cull.SOFT < cull.blur(Image.fromarray(shoot["a.png"]))
