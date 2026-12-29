"""Build selections: 8-bit masks the size of the canvas, 255 where selected."""

from __future__ import annotations

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageDraw

from . import model as m
from .errors import ImagoError


def draw(size: tuple[int, int], kind: str, data) -> Image.Image:
    """An antialiased rect or ellipse (x, y, w, h), or polygon (points)."""
    k = 4 if size[0] * size[1] <= 6_000_000 else 2
    if kind == "rect" and all(float(v).is_integer() for v in data):
        k = 1
    mask = Image.new("L", (size[0] * k, size[1] * k), 0)
    d = ImageDraw.Draw(mask)
    if kind == "polygon":
        d.polygon([(x * k, y * k) for x, y in data], fill=255)
    else:
        x, y, w, h = data
        box = [x * k, y * k, (x + w) * k - 1, (y + h) * k - 1]
        d.rectangle(box, fill=255) if kind == "rect" else d.ellipse(box, fill=255)
    return mask if k == 1 else mask.reduce(k)


def by_color(image: Image.Image, seed: tuple[int, int] | None, color, tolerance: int, contiguous: bool) -> Image.Image:
    arr = np.ascontiguousarray(np.asarray(image))
    target = np.array(color if color else arr[seed[1], seed[0], :3], np.int16)
    distance = np.abs(arr[..., :3].astype(np.int16) - target).max(-1)
    match = ((distance <= tolerance) & (arr[..., 3] > 0)).astype(np.uint8)
    if contiguous:
        if not match[seed[1], seed[0]]:
            raise ImagoError("the seed point does not match the color; raise tolerance or move the point")
        _, labels = cv2.connectedComponents(match, connectivity=4)
        match = (labels == labels[seed[1], seed[0]]).astype(np.uint8)
    # A one-pixel soft edge hides the staircase a hard threshold leaves.
    return Image.fromarray(cv2.GaussianBlur(match * 255, (3, 3), 0))


def by_tone(image: Image.Image, low: int, high: int, softness: float) -> Image.Image:
    tone = np.asarray(image.convert("L"), np.float32)
    outside = np.maximum(np.maximum(low - tone, tone - high), 0)
    share = 1 - outside / softness if softness else (outside == 0).astype(np.float32)
    mask = np.rint(np.clip(share, 0, 1) * 255).astype(np.uint8)
    return ImageChops.multiply(Image.fromarray(mask), image.getchannel("A"))


def fade(size: tuple[int, int], start: m.Point, end: m.Point) -> Image.Image:
    dx, dy = end[0] - start[0], end[1] - start[1]
    x = np.arange(size[0], dtype=np.float32)[None, :] + 0.5 - start[0]
    y = np.arange(size[1], dtype=np.float32)[:, None] + 0.5 - start[1]
    t = np.clip(1 - (x * dx + y * dy) / (dx * dx + dy * dy), 0, 1)
    return Image.fromarray(np.rint(t * t * (3 - 2 * t) * 255).astype(np.uint8))


def by_object(image: Image.Image, box, include: list, exclude: list, fill_holes: bool) -> Image.Image:
    """Cut the object inside a box from its surroundings with GrabCut."""
    w, h = image.size
    x0, y0, x1, y1 = (round(v) for v in (box[0], box[1], box[0] + box[2], box[1] + box[3]))
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if x1 - x0 < 8 or y1 - y0 < 8:
        raise ImagoError("the object box must cover at least 8x8 px of the canvas")
    margin = max(16, round(0.35 * max(x1 - x0, y1 - y0)))
    cx0, cy0, cx1, cy1 = max(0, x0 - margin), max(0, y0 - margin), min(w, x1 + margin), min(h, y1 + margin)
    if (x0, y0, x1, y1) == (0, 0, w, h):
        raise ImagoError("the object box covers the whole canvas; leave some background outside it")
    crop = np.asarray(image.crop((cx0, cy0, cx1, cy1)).convert("RGB"))[..., ::-1]
    k = min(1.0, 600 / max(crop.shape[:2]))
    small = cv2.resize(crop, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else crop.copy()
    sh, sw = small.shape[:2]

    def local(x, y):
        return min(sw - 1, max(0, round((x - cx0) * k))), min(sh - 1, max(0, round((y - cy0) * k)))

    mask = np.full((sh, sw), cv2.GC_BGD, np.uint8)
    (bx0, by0), (bx1, by1) = local(x0, y0), local(x1, y1)
    mask[by0 : by1 + 1, bx0 : bx1 + 1] = cv2.GC_PR_FGD
    dot = max(2, round(0.012 * max(sw, sh)))
    for points, value in ((include, cv2.GC_FGD), (exclude, cv2.GC_BGD)):
        for x, y in points:
            cv2.circle(mask, local(x, y), dot, int(value), -1)
    cv2.setRNGSeed(0)
    models = np.zeros((1, 65)), np.zeros((1, 65))
    try:
        cv2.grabCut(small, mask, None, *models, 4, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        raise ImagoError("could not separate an object there; check the box and points") from None
    found = ((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD)).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(found)
    if count < 2:
        raise ImagoError("no object stood out in that box; add include points on it, or select it another way")
    keep = stats[1:, cv2.CC_STAT_AREA] >= 0.02 * stats[1:, cv2.CC_STAT_AREA].max()
    found = np.isin(labels, np.flatnonzero(keep) + 1)
    _, gaps, stats, _ = cv2.connectedComponentsWithStats((~found).astype(np.uint8), connectivity=4)
    rim = np.unique(np.concatenate([gaps[0], gaps[-1], gaps[:, 0], gaps[:, -1]]))
    speck = 0.002 * found.sum()
    for i, area in enumerate(stats[:, cv2.CC_STAT_AREA]):
        if i and i not in rim and (fill_holes or area < speck):
            found |= gaps == i
    found = found.astype(np.float32)
    soft = cv2.GaussianBlur(found, (0, 0), 0.8)
    big = cv2.resize(soft, (cx1 - cx0, cy1 - cy0), interpolation=cv2.INTER_CUBIC)
    # Tighten the edge again after upscaling, so it stays about two canvas pixels wide.
    big = np.clip((big - 0.5) * max(1.0, 0.8 / k) + 0.5, 0, 1)
    out = Image.new("L", image.size, 0)
    out.paste(Image.fromarray(np.round(big * 255).astype(np.uint8)), (cx0, cy0))
    return out


def grow(mask: Image.Image, px: int) -> Image.Image:
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * abs(px) + 1,) * 2)
    arr = np.asarray(mask)
    return Image.fromarray(cv2.dilate(arr, kernel) if px > 0 else cv2.erode(arr, kernel, borderValue=255))


def brush(size: tuple[int, int], strokes: list[list[m.Point]], width: float, hardness: float) -> Image.Image:
    """Round brush strokes. Softness fades the rim inward from the brush's edge."""
    fade = width * (1 - hardness / 100) / 2
    core = max(1, round(width - fade))
    mask = np.zeros((size[1], size[0]), np.uint8)
    for stroke in strokes:
        pts = np.round(np.array(stroke) * 16).astype(np.int32)
        if len(pts) == 1:
            cv2.circle(mask, tuple(int(v) for v in pts[0]), core * 8, 255, -1, cv2.LINE_AA, 4)
        else:
            cv2.polylines(mask, [pts.reshape(-1, 1, 2)], False, 255, core, cv2.LINE_AA, 4)
    if fade >= 0.5:
        mask = cv2.GaussianBlur(mask, (0, 0), fade / 2)
    return Image.fromarray(mask)
