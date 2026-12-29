"""Make one picture from several: exposure brackets, panoramas and focus stacks."""

from __future__ import annotations

import cv2
import numpy as np

from .errors import ImagoError

KINDS = ("hdr", "panorama", "focus")


def merge(kind: str, pictures: list[np.ndarray]) -> np.ndarray:
    """`pictures` and the result are 8-bit RGB."""
    if len(pictures) < 2:
        raise ImagoError("give at least two photos")
    if kind == "panorama":
        return _panorama(pictures)
    if len({p.shape for p in pictures}) > 1:
        raise ImagoError(f"{kind} needs photos of the same size, taken from the same spot")
    return _hdr(pictures) if kind == "hdr" else _focus(pictures)


def _hdr(pictures: list[np.ndarray]) -> np.ndarray:
    """Exposure fusion: each part comes mostly from the frame that exposed it best."""
    aligned = [p.copy() for p in pictures]
    cv2.createAlignMTB().process(aligned, aligned)
    out = cv2.createMergeMertens().process(aligned)
    return np.rint(np.clip(out, 0, 1) * 255).astype(np.uint8)


def _panorama(pictures: list[np.ndarray]) -> np.ndarray:
    stitcher = cv2.Stitcher_create(cv2.Stitcher_PANORAMA)
    status, out = stitcher.stitch([p[..., ::-1].copy() for p in pictures])
    if status != cv2.Stitcher_OK:
        raise ImagoError("these photos do not overlap enough to stitch; neighbors should share about a third")
    return out[..., ::-1]


def _align(picture: np.ndarray, to: np.ndarray) -> np.ndarray:
    """Move a picture onto another. Focusing changes the framing a little."""
    h, w = to.shape[:2]
    k = min(1.0, 1200 / max(h, w))
    small = [cv2.resize(cv2.cvtColor(p, cv2.COLOR_RGB2GRAY), None, fx=k, fy=k) for p in (to, picture)]
    warp = np.eye(2, 3, dtype=np.float32)
    criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 100, 1e-6)
    try:
        _, warp = cv2.findTransformECC(*small, warp, cv2.MOTION_AFFINE, criteria, None, 5)
    except cv2.error:
        raise ImagoError("the photos are too different to line up") from None
    warp[:, 2] /= k
    flags = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
    return cv2.warpAffine(picture, warp, (w, h), flags=flags, borderMode=cv2.BORDER_REFLECT)


def _focus(pictures: list[np.ndarray]) -> np.ndarray:
    """Take each spot from the frame where it has the most fine detail."""
    first = pictures[0]
    frames = [first, *(_align(p, first) for p in pictures[1:])]
    side = max(first.shape[:2])
    best = np.full(first.shape[:2], -1.0, np.float32)
    pick = np.zeros(first.shape[:2], np.uint8)
    for i, frame in enumerate(frames):
        detail = np.abs(cv2.Laplacian(cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY), cv2.CV_32F, ksize=3))
        detail = cv2.GaussianBlur(detail, (0, 0), max(2.0, side / 600))
        pick[detail > best] = i
        best = np.maximum(best, detail)
    soften = max(1.0, side / 1500)
    total = np.zeros(first.shape, np.float32)
    weight = np.zeros((*first.shape[:2], 1), np.float32)
    for i, frame in enumerate(frames):
        share = cv2.GaussianBlur((pick == i).astype(np.float32), (0, 0), soften)[..., None]
        total += frame * share
        weight += share
    return np.rint(total / np.maximum(weight, 1e-6)).astype(np.uint8)
