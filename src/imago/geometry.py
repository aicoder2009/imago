"""3x3 matrices that map a layer's own coordinates onto the canvas."""

from __future__ import annotations

import cv2
import numpy as np

from .errors import ImagoError

Box = tuple[float, float, float, float]


def mat(values: list[float]) -> np.ndarray:
    return np.array(values, float).reshape(3, 3)


def flat(matrix: np.ndarray) -> list[float]:
    return [float(v) for v in (matrix / matrix[2, 2]).ravel()]


def translate(dx: float, dy: float) -> np.ndarray:
    return np.array([[1, 0, dx], [0, 1, dy], [0, 0, 1]], float)


def scale(sx: float, sy: float) -> np.ndarray:
    return np.diag([sx, sy, 1.0]).astype(float)


def rotate(degrees: float) -> np.ndarray:
    """Clockwise, as it looks on screen."""
    r = np.radians(degrees)
    return np.array([[np.cos(r), -np.sin(r), 0], [np.sin(r), np.cos(r), 0], [0, 0, 1]])


def about(matrix: np.ndarray, x: float, y: float) -> np.ndarray:
    return translate(x, y) @ matrix @ translate(-x, -y)


def corners(box: Box) -> np.ndarray:
    x0, y0, x1, y1 = box
    return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float)


def project(matrix: np.ndarray, points: np.ndarray) -> np.ndarray:
    p = np.c_[points, np.ones(len(points))] @ matrix.T
    return p[:, :2] / p[:, 2:]


def bounds(matrix: np.ndarray, box: Box) -> Box:
    p = project(matrix, corners(box))
    return (*p.min(0).tolist(), *p.max(0).tolist())


def quad(box: Box, target: list[list[float]]) -> np.ndarray:
    """The perspective matrix that puts a box's corners on four points (clockwise from top left)."""
    pts = np.array(target, np.float32)
    turns = []
    for i in range(4):
        a, b, c = pts[i], pts[(i + 1) % 4], pts[(i + 2) % 4]
        turns.append((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]))
    if not (all(t > 1 for t in turns) or all(t < -1 for t in turns)):
        raise ImagoError("corners must form a convex four-sided shape, listed clockwise from the top left")
    return cv2.getPerspectiveTransform(corners(box).astype(np.float32), pts)


def mean_scale(matrix: np.ndarray, box: Box) -> float:
    """Roughly how many canvas pixels one local pixel covers, along one side."""
    p = project(matrix, corners(box))
    x, y = p[:, 0], p[:, 1]
    area = abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2
    local = max((box[2] - box[0]) * (box[3] - box[1]), 1e-9)
    return float(np.sqrt(area / local))
