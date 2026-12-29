"""Undo what a lens does to a picture: bent lines, dark corners and colored edges.

The measurements come from Lensfun, a community database of lenses, through lensfunpy. Everything
happens in linear light, before any develop setting.
"""

from __future__ import annotations

from functools import cache

import cv2
import numpy as np

from . import model as m
from .errors import ImagoError


@cache
def _database():
    try:
        import lensfunpy
    except ImportError:
        raise ImagoError("lens profiles need lensfunpy, which has no version for this computer") from None
    return lensfunpy.Database()


def _camera(name: str):
    db = _database()
    maker = name.split(" ")[0]
    found = db.find_cameras(maker, name) or db.find_cameras(maker, name.partition(" ")[2])
    return found[0] if found else None


def find(camera: str, lens: str) -> tuple[str, float] | None:
    """The profile that fits, as its name and the camera's crop factor."""
    body = _camera(camera)
    if body is None or not lens:
        return None
    found = _database().find_lenses(body, None, lens)
    return (found[0].model, body.crop_factor) if found else None


def _modifier(fix: m.LensFix, w: int, h: int):
    import lensfunpy

    body = _camera(fix.camera)
    found = _database().find_lenses(body, None, fix.lens) if body else []
    if not found:
        raise ImagoError(f"this version of the lens database no longer has '{fix.lens}'")
    out = lensfunpy.Modifier(found[0], body.crop_factor, w, h)
    # Where the photo was focused is not recorded, and matters little beyond a few meters.
    out.initialize(fix.focal_length, fix.aperture, 1000.0, scale=0.0, pixel_format=np.float32)
    return out


def _bulge(w: int, h: int, amount: float) -> tuple[np.ndarray, np.ndarray]:
    """Where to read each pixel from, to straighten lines by hand. Positive cures barrel distortion."""
    k = amount / 100 * 0.15
    x = (np.arange(w, dtype=np.float32) + 0.5 - w / 2)[None, :]
    y = (np.arange(h, dtype=np.float32) + 0.5 - h / 2)[:, None]
    r2 = (x * x + y * y) / (w * w + h * h) * 4
    # Barrel squeezes the edges, so they are read from closer in. The scale keeps the frame filled.
    # Never reads outside the photo: barrel reads the edges from closer in, and pincushion is scaled to fit.
    f = (1 - k * r2) / (1 - min(k, 0) * 2)
    return x * f + w / 2 - 0.5, y * f + h / 2 - 0.5


def correct(linear: np.ndarray, fix: m.LensFix) -> np.ndarray:
    h, w = linear.shape[:2]
    out = linear
    if fix.profile:
        modifier = _modifier(fix, w, h)
        if fix.vignetting:
            out = out.copy()
            modifier.apply_color_modification(out)
        maps = modifier.apply_subpixel_geometry_distortion()
        if maps is not None:
            planes = [cv2.remap(p, maps[:, :, i], None, cv2.INTER_CUBIC) for i, p in enumerate(cv2.split(out))]
            # Resampling must not invent light below black or above what is around it.
            out = np.maximum(cv2.merge(planes), 0)
    if fix.distortion:
        out = np.maximum(cv2.remap(out, *_bulge(w, h, fix.distortion), cv2.INTER_CUBIC), 0)
    return out
