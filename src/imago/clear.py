"""Take blur and grain out of a photo with a small neural network that runs on this computer.

The network is NAFNet, trained on photos of motion blur, in the ONNX file that OpenCV publishes (MIT
license). It only ever sharpens what it can recognize: a smear much longer than its view stays a smear.
Its result is kept as the difference to the photo, in linear light's own frame, so that every develop
setting still works on the RAW data afterwards.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import cache

import cv2
import numpy as np

from . import nets, shake
from .nets import log
from .pixels import to_linear, to_srgb

TILE = 512  # The network needs more than 384.
OVERLAP = 64


@cache
def _network() -> Callable[[np.ndarray], np.ndarray]:
    network = nets.net("deblur")

    def run(tile: np.ndarray) -> np.ndarray:
        return network(tile.transpose(2, 0, 1)[None])[0].transpose(1, 2, 0)

    return run


def _starts(side: int) -> list[int]:
    """Where tiles begin so that they cover a side and overlap."""
    if side <= TILE:
        return [0]
    count = -(-(side - OVERLAP) // (TILE - OVERLAP))
    return [round(i * (side - TILE) / (count - 1)) for i in range(count)]


def _restore(rgb: np.ndarray) -> np.ndarray:
    """Run the network over a picture, blending the tiles where they overlap."""
    network = _network()
    h, w = rgb.shape[:2]
    padded = cv2.copyMakeBorder(rgb, 0, max(0, TILE - h), 0, max(0, TILE - w), cv2.BORDER_REFLECT)
    ramp = np.minimum(np.arange(TILE) + 1, np.arange(TILE)[::-1] + 1).clip(max=OVERLAP).astype(np.float32)
    weight = (ramp[:, None] * ramp[None, :])[..., None]
    total, share = np.zeros_like(padded), np.zeros((*padded.shape[:2], 1), np.float32)
    spots = [(y, x) for y in _starts(padded.shape[0]) for x in _starts(padded.shape[1])]
    for i, (y, x) in enumerate(spots, 1):
        area = np.s_[y : y + TILE, x : x + TILE]
        total[area] += network(padded[area]) * weight
        share[area] += weight
        log(f"clearing {i}/{len(spots)}")
    return (total / share)[:h, :w]


def difference(linear: np.ndarray, gain: float, size: int) -> np.ndarray:
    """What would clear up a photo, as a change to its sRGB-encoded values, at most `size` px on the long side."""
    h, w = linear.shape[:2]
    k = min(1.0, size / max(h, w))
    small = linear
    if k < 1:
        small = cv2.resize(linear, (max(1, round(w * k)), max(1, round(h * k))), interpolation=cv2.INTER_AREA)
    seen = to_srgb(small * gain).astype(np.float32)
    better = _restore(seen)
    path = shake.find_path(seen, better)
    if path is not None:
        log("the camera shook the same way everywhere; reversing its path")
        better = shake.undo(seen, better, path)
    change = better - seen
    # Clearing moves detail around but has no business changing the color or brightness of whole areas.
    change -= cv2.GaussianBlur(change, (0, 0), max(small.shape[:2]) * 0.02)
    return change.astype(np.float16)


def apply(linear: np.ndarray, change: np.ndarray, gain: float, amount: float) -> np.ndarray:
    """Add a stored difference to a photo in linear light. Values above white keep their detail."""
    h, w = linear.shape[:2]
    out = np.empty_like(linear)
    grown = cv2.resize(change.astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
    for y in range(0, h, 256):
        part = linear[y : y + 256]
        seen = to_srgb(part * gain)
        shift = to_linear(np.clip(seen + grown[y : y + 256] * amount, 0, 1)) - to_linear(seen)
        out[y : y + 256] = np.maximum(part + shift / gain, 0)
    return out
