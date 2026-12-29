"""Sort a shoot before editing it: which photos are soft, badly exposed or near repeats of another."""

from __future__ import annotations

import datetime as dt

import cv2
import numpy as np
from PIL import Image

TILE = 256
SOFT = 0.45  # Blur scores above this look soft at full size.
ALIKE = 0.82
MINUTES = 2


def blur(image: Image.Image) -> float:
    """How blurred the sharpest textured parts of a picture are, 0 to 1, after Crete and others.

    Blurring a sharp picture changes it a lot and blurring a soft one changes it little. Only the best
    parts count, because a soft background behind a sharp subject is not a fault.
    """
    gray = np.asarray(image.convert("L"), np.float32)
    lost = []
    for axis in (0, 1):
        size = (1, 9) if axis == 0 else (9, 1)
        change = np.abs(np.diff(gray, axis=axis))
        after = np.abs(np.diff(cv2.blur(gray, size), axis=axis))
        lost.append((change, np.maximum(change - after, 0)))
    h, w = gray.shape
    scores = []
    for y in range(0, max(h - TILE, 0) + 1, TILE):
        for x in range(0, max(w - TILE, 0) + 1, TILE):
            area = np.s_[y : y + TILE, x : x + TILE]
            if gray[area].std() < 18:
                continue
            # The worse direction counts: shake along one axis leaves the other sharp.
            scores.append(max(1 - kept[area].sum() / max(change[area].sum(), 1) for change, kept in lost))
    return round(float(np.percentile(scores, 10)), 3) if scores else 1.0


def exposure(image: Image.Image) -> list[str]:
    gray = np.asarray(image.convert("L").resize((400, 300)), np.float32)
    faults = []
    if (gray >= 253).mean() > 0.12:
        faults.append("large blown highlights")
    if np.percentile(gray, 95) < 60:
        faults.append("very dark")
    elif (gray <= 3).mean() > 0.3:
        faults.append("large crushed shadows")
    return faults


def signature(image: Image.Image) -> np.ndarray:
    """A small picture of the layout, for comparing two photos."""
    small = np.asarray(image.convert("L").resize((24, 24), Image.Resampling.BOX), np.float32)
    small -= small.mean()
    return small / max(float(np.linalg.norm(small)), 1e-6)


def _when(taken: str | None) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(taken.replace("/", "-"))
    except (AttributeError, ValueError):
        return None


def group(photos: list[dict]) -> list[list[int]]:
    """Indexes of photos that show nearly the same thing, taken close together. Photos come in shooting order."""
    groups: list[list[int]] = []
    for i, photo in enumerate(photos):
        for members in reversed(groups[-3:]):
            last = photos[members[-1]]
            a, b = _when(last.get("taken")), _when(photo.get("taken"))
            near = not (a and b) or abs((b - a).total_seconds()) <= MINUTES * 60
            if near and float((photo["signature"] * last["signature"]).sum()) >= ALIKE:
                members.append(i)
                break
        else:
            groups.append([i])
    return groups
