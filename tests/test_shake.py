"""Measuring and reversing camera shake."""

import cv2
import numpy as np
import pytest

from imago import shake
from imago.pixels import to_linear, to_srgb


@pytest.fixture(scope="module")
def scene():
    """Overlapping rectangles in many sizes, as sharp as a photo in focus."""
    rng = np.random.default_rng(3)
    out = np.full((1100, 1100, 3), 0.4, np.float32)
    for _ in range(6000):
        x, y, w, h = (int(v) for v in (*rng.integers(-20, 1100, 2), *rng.integers(4, 60, 2)))
        cv2.rectangle(out, (x, y), (x + w, y + h), rng.uniform(0.1, 0.85, 3).tolist(), -1)
    return cv2.GaussianBlur(out, (0, 0), 0.6)


def stroke(dx, dy):
    path = np.zeros((41, 41), np.uint8)
    cv2.line(path, (20 - dx, 20 - dy), (20 + dx, 20 + dy), 255)
    return path.astype(np.float32) / path.sum()


def shaken(scene, path):
    light = cv2.filter2D(to_linear(scene).astype(np.float32), -1, path[::-1, ::-1])
    noise = np.random.default_rng(4).normal(0, 0.002, scene.shape)
    return np.clip(to_srgb(light + noise), 0, 1).astype(np.float32)


def test_shake_is_measured_and_reversed(scene):
    true = stroke(5, 3)
    blurred = shaken(scene, true)
    path = shake.find_path(blurred, scene)
    assert path is not None and float((path * true).sum() / np.linalg.norm(path) / np.linalg.norm(true)) > 0.8
    fixed = shake.undo(blurred, blurred, path)  # Given the blurred picture as the guess, which keeps 30% of it.
    middle = np.s_[60:-60, 60:-60]
    assert np.abs(fixed - scene)[middle].mean() < 0.7 * np.abs(blurred - scene)[middle].mean()


def test_no_single_path_means_no_reversal(scene):
    parts = shaken(scene, stroke(6, 0))
    parts[:, 550:] = shaken(scene, stroke(0, 6))[:, 550:]
    assert shake.find_path(parts, scene) is None
    assert shake.find_path(scene, scene) is None
    assert shake.find_path(scene[:300, :300], scene[:300, :300]) is None
