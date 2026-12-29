"""What needs a neural network to see: finding the subject, and filling in what was removed."""

from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

from . import nets

MEAN = np.array([0.485, 0.456, 0.406], np.float32)
SPREAD = np.array([0.229, 0.224, 0.225], np.float32)


def subject(image: Image.Image) -> Image.Image:
    """A mask of the main subject, the size of the picture."""
    small = np.asarray(image.convert("RGB").resize((1024, 1024), Image.Resampling.BILINEAR), np.float32) / 255
    found = nets.net("subject")(((small - MEAN) / SPREAD).transpose(2, 0, 1)[None].astype(np.float32))[0, 0]
    if found.min() < 0 or found.max() > 1:
        found = 1 / (1 + np.exp(-found))
    mask = Image.fromarray(np.rint(found * 255).astype(np.uint8))
    return mask.resize(image.size, Image.Resampling.BICUBIC)


def inpaint(rgb: np.ndarray, hole: np.ndarray) -> np.ndarray:
    """Make up what is behind the hole. `rgb` is 8-bit and square; the network sees it at 512 px."""
    side = rgb.shape[0]
    small = cv2.resize(rgb, (512, 512), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    gap = (cv2.resize(hole, (512, 512), interpolation=cv2.INTER_AREA) > 0).astype(np.float32)
    out = nets.net("inpaint")(small.transpose(2, 0, 1)[None].astype(np.float32), gap[None, None])[0]
    out = out.transpose(1, 2, 0)
    if out.max() <= 1.5:
        out = out * 255
    out = np.clip(out, 0, 255).astype(np.float32)
    return np.rint(cv2.resize(out, (side, side), interpolation=cv2.INTER_CUBIC).clip(0, 255)).astype(np.uint8)


def fill(picture: np.ndarray, mask: np.ndarray) -> tuple[np.ndarray, np.ndarray, tuple[int, int, int, int]]:
    """Fill the masked part of an 8-bit picture. Returns a patch, how strongly to lay it on, and its box."""
    h, w = mask.shape
    grow = max(3, round(max(h, w) / 700))
    hole = cv2.dilate((mask > 16).astype(np.uint8) * 255, np.ones((2 * grow + 1,) * 2, np.uint8))
    x, y, bw, bh = cv2.boundingRect(hole)
    # Enough surroundings for the network to know what should be there.
    side = max(512, 2 * max(bw, bh))
    x0 = min(max(x + bw // 2 - side // 2, 0), max(w - side, 0))
    y0 = min(max(y + bh // 2 - side // 2, 0), max(h - side, 0))
    x1, y1 = min(x0 + side, w), min(y0 + side, h)
    crop, gap = picture[y0:y1, x0:x1], hole[y0:y1, x0:x1]
    pad = ((0, side - crop.shape[0]), (0, side - crop.shape[1]))
    square = np.pad(crop, (*pad, (0, 0)), "reflect")
    made = inpaint(np.ascontiguousarray(square), np.pad(gap, pad))[: y1 - y0, : x1 - x0]
    if side > 640:
        # Enlarged fill is smoother than the photo, so give it back grain like that around the hole.
        noise = picture[y0:y1, x0:x1].astype(np.float32)
        noise -= cv2.GaussianBlur(noise, (0, 0), 1.0)
        strength = float(np.median(np.abs(noise[gap == 0]))) * 1.4 if (gap == 0).any() else 0
        grain = np.random.default_rng(0).normal(0, strength, made.shape[:2]).astype(np.float32)
        made = np.clip(made + grain[..., None], 0, 255).astype(np.uint8)
    soft = cv2.GaussianBlur(gap.astype(np.float32) / 255, (0, 0), grow / 2)
    soft = np.where(mask[y0:y1, x0:x1] > 16, 1, soft)
    return made, soft.astype(np.float32), (x0, y0, x1, y1)
