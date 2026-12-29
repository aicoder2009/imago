"""Find how a photo leans, from the long straight lines in it."""

from __future__ import annotations

import math

import cv2
import numpy as np
from PIL import Image

from . import geometry as geo
from .errors import ImagoError

NEAR = 20  # Degrees from level or plumb within which a line counts.


def _lines(image: Image.Image) -> np.ndarray:
    """Straight segments as rows of x0, y0, x1, y1 in the image's own pixels."""
    gray = np.asarray(image.convert("L"))
    k = min(1.0, 1600 / max(gray.shape))
    small = cv2.resize(gray, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else gray
    found = cv2.createLineSegmentDetector().detect(small)[0]
    if found is None:
        return np.zeros((0, 4))
    lines = found.reshape(-1, 4).astype(float) / k
    length = np.hypot(lines[:, 2] - lines[:, 0], lines[:, 3] - lines[:, 1])
    return lines[length > 0.04 * max(image.size)]


def _leans(lines: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """For each line: degrees clockwise from the nearest of level and plumb, whether that is plumb, and length."""
    dx, dy = lines[:, 2] - lines[:, 0], lines[:, 3] - lines[:, 1]
    angle = np.degrees(np.arctan2(dy, dx)) % 180
    plumb = np.abs(angle - 90) < 45
    lean = np.where(plumb, angle - 90, (angle + 90) % 180 - 90)
    return lean, plumb, np.hypot(dx, dy)


def tilt(image: Image.Image) -> float:
    """Degrees to turn the picture clockwise so that it sits level."""
    lines = _lines(image)
    lean, _, length = _leans(lines)
    use = np.abs(lean) <= NEAR
    lean, weight = lean[use], length[use] ** 2
    if len(lean) >= 3:
        # The angle that most of the line length agrees on, to within half a degree.
        tries = np.arange(-NEAR, NEAR + 0.05, 0.1)
        votes = (weight[None, :] * np.exp(-(((tries[:, None] - lean) / 0.6) ** 2))).sum(1)
        best = tries[votes.argmax()]
        agree = np.abs(lean - best) < 1
        if agree.sum() >= 3 and weight[agree].sum() > 0.55 * weight.sum():
            return round(-float(np.average(lean[agree], weights=weight[agree])), 2)
    raise ImagoError("no clear level or plumb lines to go by; look at the horizon and give degrees")


def upright(image: Image.Image, amount: float) -> tuple[np.ndarray, int, int]:
    """The matrix that makes leaning uprights plumb and parallel, and the size of the frame that stays filled."""
    w, h = image.size
    lines = _lines(image)
    lean, plumb, length = _leans(lines)
    use = plumb & (np.abs(lean) <= NEAR)
    lines, weight = lines[use], length[use]
    if len(lines) < 4:
        raise ImagoError("fewer than four upright lines to go by")
    s = max(w, h) / 2
    ends = np.ones((len(lines), 2, 3))
    ends[:, :, :2] = (lines.reshape(-1, 2, 2) - [w / 2, h / 2]) / s
    through = np.cross(ends[:, 0], ends[:, 1])
    through /= np.linalg.norm(through[:, :2], axis=1, keepdims=True)
    # Where the uprights would meet, giving lines that miss it less say each round.
    trust = weight.copy()
    for _ in range(8):
        point = np.linalg.svd(through * trust[:, None])[2][-1]
        middles = ends.mean(1)
        toward = point[:2] - middles[:, :2] * point[2]
        along = ends[:, 1, :2] - ends[:, 0, :2]
        sine = np.abs(toward[:, 0] * along[:, 1] - toward[:, 1] * along[:, 0])
        sine /= np.maximum(np.linalg.norm(toward, axis=1) * np.linalg.norm(along, axis=1), 1e-9)
        trust = weight / (1 + (np.degrees(np.arcsin(np.minimum(sine, 1))) / 1.0) ** 2)
    vx, vy, vw = point
    if abs(vy) < 1e-9:
        raise ImagoError("the upright lines do not agree on one direction")
    lean_of_middle = math.degrees(math.atan(vx / vy))  # The line from the center to where they meet.
    turn = geo.rotate(lean_of_middle * amount / 100)
    rx, ry, rw = turn @ point
    tip = rw / ry if abs(ry) > 1e-9 else 0.0
    if abs(tip) > 0.6:
        raise ImagoError("the uprights lean too much to correct without wrecking the picture")
    keystone = np.array([[1, 0, 0], [0, 1, 0], [0, -tip * amount / 100, 1]], float)
    matrix = geo.scale(s, s) @ keystone @ turn @ geo.scale(1 / s, 1 / s) @ geo.translate(-w / 2, -h / 2)
    return _filled(matrix, w, h)


def _filled(matrix: np.ndarray, w: int, h: int) -> tuple[np.ndarray, int, int]:
    """The largest frame of the old proportions that the warped picture covers completely."""
    quad = geo.project(matrix, geo.corners((0, 0, w, h)))
    edges = np.roll(quad, -1, 0) - quad

    def inside(p: np.ndarray) -> bool:
        offset = p[None, :, :] - quad[:, None, :]
        cross = edges[:, None, 0] * offset[..., 1] - edges[:, None, 1] * offset[..., 0]
        return bool((cross >= -1e-6).all())

    best = (0.0, 0.0)
    middle = geo.project(matrix, np.array([[w / 2, h / 2]]))[0]
    for dy in np.linspace(-0.25, 0.25, 41):
        center = middle + [0, dy * h]
        low, high = 0.0, 1.5
        for _ in range(20):
            k = (low + high) / 2
            frame = geo.corners((-w * k / 2, -h * k / 2, w * k / 2, h * k / 2)) + center
            low, high = (k, high) if inside(frame) else (low, k)
        if low > best[0]:
            best = (low, center[1])
    k, cy = best
    nw, nh = math.floor(w * k), math.floor(h * k)
    if k < 0.4:
        raise ImagoError("too little of the picture would be left")
    return geo.translate(nw / 2 - middle[0], nh / 2 - cy) @ matrix, nw, nh
