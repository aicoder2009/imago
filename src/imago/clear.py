"""Take blur and grain out of a photo with a small neural network that runs on this computer.

The network is NAFNet, trained on photos of motion blur, in the ONNX file that OpenCV publishes (MIT
license). It only ever sharpens what it can recognize: a smear much longer than its view stays a smear.
Its result is kept as the difference to the photo, in linear light's own frame, so that every develop
setting still works on the RAW data afterwards.
"""

from __future__ import annotations

import hashlib
import os
import sys
import urllib.request
from collections.abc import Callable
from functools import cache
from pathlib import Path

import cv2
import numpy as np

from . import shake
from .errors import ImagoError
from .pixels import to_linear, to_srgb

MODEL_URL = (
    "https://media.githubusercontent.com/media/opencv/opencv_zoo/48b10fa505aeb51fbd127fc60a5c660040e823b7"
    "/models/deblurring_nafnet/deblurring_nafnet_2025may.onnx"
)
MODEL_SHA256 = "07263f416febecce10193dd648e950b22e397cf521eedab1a114ef77b2bc9587"
TILE = 512  # The network needs more than 384.
OVERLAP = 64


def _log(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def _model_file() -> Path:
    """The network's weights, downloaded once and checked."""
    base = os.environ.get("IMAGO_CACHE") or os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    file = Path(base) / "imago" / "nafnet-deblur.onnx"
    if file.exists():
        return file
    _log("downloading the 92 MB model that clears photos; this happens once")
    temp = file.with_name(f".{file.name}.{os.getpid()}.tmp")
    digest = hashlib.sha256()
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(MODEL_URL, timeout=60) as source, temp.open("wb") as out:
            while block := source.read(1 << 20):
                digest.update(block)
                out.write(block)
        if digest.hexdigest() != MODEL_SHA256:
            raise ImagoError("the downloaded model is damaged or not the expected file; try again")
        os.replace(temp, file)
    except OSError as e:
        raise ImagoError(f"cannot download the model for clear ({e}). Save {MODEL_URL} as '{file}'") from None
    finally:
        temp.unlink(missing_ok=True)
    return file


@cache
def _network() -> Callable[[np.ndarray], np.ndarray]:
    try:
        import onnxruntime
    except ImportError:
        raise ImagoError("clear needs onnxruntime, which has no version for this computer") from None
    options = onnxruntime.SessionOptions()
    options.log_severity_level = 3
    session = onnxruntime.InferenceSession(str(_model_file()), options, providers=["CPUExecutionProvider"])
    name = session.get_inputs()[0].name

    def run(tile: np.ndarray) -> np.ndarray:
        return session.run(None, {name: tile.transpose(2, 0, 1)[None]})[0][0].transpose(1, 2, 0)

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
        _log(f"clearing {i}/{len(spots)}")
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
        _log("the camera shook the same way everywhere; reversing its path")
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
