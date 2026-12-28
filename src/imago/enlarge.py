"""Make a finished picture larger with a small neural network, so that edges stay crisp.

The network is realesr-general-x4v3 from Real-ESRGAN (BSD license, see models/). It always enlarges four
times; each piece is then brought down to the size asked for and mixed with a plain enlargement, which
keeps fine texture from looking drawn.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import cache
from pathlib import Path

import numpy as np
from PIL import Image

from .clear import _log
from .errors import ImagoError

MODEL = Path(__file__).parent / "models" / "realesr-general-x4v3.onnx"
FACTOR = 4
TILE = 512  # In pixels of the result.
MARGIN = 24
STRENGTH = 0.7


@cache
def _network() -> Callable[[np.ndarray], np.ndarray]:
    try:
        import onnxruntime
    except ImportError:
        raise ImagoError("enlarging needs onnxruntime, which has no version for this computer") from None
    session = onnxruntime.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])

    def run(tile: np.ndarray) -> np.ndarray:
        out = session.run(None, {"x": tile.transpose(2, 0, 1)[None].astype(np.float32) / 255})[0][0]
        return np.rint(np.clip(out.transpose(1, 2, 0), 0, 1) * 255).astype(np.uint8)

    return run


def enlarge(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Bring an RGB picture to a larger size."""
    network = _network()
    pixels = np.asarray(image.convert("RGB"))
    h, w = pixels.shape[:2]
    kx, ky = w / size[0], h / size[1]
    out = image.convert("RGB").resize(size, Image.Resampling.LANCZOS)
    spots = [(x, y) for y in range(0, size[1], TILE) for x in range(0, size[0], TILE)]
    for i, (x, y) in enumerate(spots, 1):
        # Work on a piece with a margin around it, and keep only the middle.
        x0, y0 = max(0, x - MARGIN), max(0, y - MARGIN)
        x1, y1 = min(size[0], x + TILE + MARGIN), min(size[1], y + TILE + MARGIN)
        left, top = max(0, int(x0 * kx) - MARGIN), max(0, int(y0 * ky) - MARGIN)
        right, bottom = min(w, int(x1 * kx) + MARGIN), min(h, int(y1 * ky) + MARGIN)
        grown = Image.fromarray(network(pixels[top:bottom, left:right]))
        box = ((x0 * kx - left) * FACTOR, (y0 * ky - top) * FACTOR, (x1 * kx - left) * FACTOR, (y1 * ky - top) * FACTOR)
        box = (*box[:2], min(box[2], grown.width), min(box[3], grown.height))
        piece = grown.resize((x1 - x0, y1 - y0), Image.Resampling.LANCZOS, box=box)
        piece = piece.crop((x - x0, y - y0, min(size[0], x + TILE) - x0, min(size[1], y + TILE) - y0))
        plain = out.crop((x, y, x + piece.width, y + piece.height))
        out.paste(Image.blend(plain, piece, STRENGTH), (x, y))
        _log(f"enlarging {i}/{len(spots)}")
    return out
