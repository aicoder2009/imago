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
    """Exposure fusion: each part comes mostly from the frame that exposed it best.

    Frames are lined up on the one of middle brightness and cut to what they all show. Where something moved
    between them, only that middle frame is used.
    """
    order = np.argsort([p[::8, ::8].mean() for p in pictures])
    reference = pictures[order[(len(order) - 1) // 2]]
    h, w = reference.shape[:2]
    shared = np.ones((h, w), np.uint8)
    frames = []
    for picture in pictures:
        move = None if picture is reference else _steady(picture, reference)
        if move is not None:
            picture = cv2.warpAffine(picture, move, (w, h), borderMode=cv2.BORDER_REFLECT)
            shared &= cv2.warpAffine(np.ones((h, w), np.uint8), move, (w, h), flags=cv2.INTER_NEAREST)
        frames.append(picture if picture is reference else _still(picture, reference))
    out = cv2.createMergeMertens().process(frames)
    return _cut(np.rint(np.clip(out, 0, 1) * 255).astype(np.uint8), shared)


def _steady(picture: np.ndarray, to: np.ndarray) -> np.ndarray | None:
    """How a hand moved between two frames, from corners found in both. None when it cannot be told."""
    k = min(1.0, 1600 / max(to.shape[:2]))
    even = cv2.createCLAHE(clipLimit=3, tileGridSize=(8, 8))
    small = [even.apply(cv2.resize(cv2.cvtColor(p, cv2.COLOR_RGB2GRAY), None, fx=k, fy=k)) for p in (picture, to)]
    orb = cv2.ORB_create(4000)
    (a, da), (b, db) = (orb.detectAndCompute(x, None) for x in small)
    if da is None or db is None:
        return None
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(da, db)
    if len(pairs) < 30:
        return None
    start = np.float32([a[x.queryIdx].pt for x in pairs]) / k
    end = np.float32([b[x.trainIdx].pt for x in pairs]) / k
    move, inliers = cv2.estimateAffinePartial2D(start, end, ransacReprojThreshold=2 / k)
    if move is None or inliers.sum() < 30:
        return None
    # A hand holding still moves a little. Anything more is a wrong match.
    h, w = to.shape[:2]
    corners = np.float32([[0, 0], [w, 0], [0, h], [w, h]])
    shift = np.abs(corners @ move[:, :2].T + move[:, 2] - corners).max()
    return move.astype(np.float32) if 0.5 < shift < 0.08 * max(h, w) else None


def _still(picture: np.ndarray, reference: np.ndarray) -> np.ndarray:
    """Replace what moved with the reference, brought to this frame's exposure."""
    # Which brightness in this frame answers to each one in the reference, from how often each occurs.
    bright = np.empty_like(reference)
    for c in range(3):
        have, want = (np.cumsum(np.bincount(x[..., c].ravel(), minlength=256)) for x in (reference, picture))
        table = np.searchsorted(want / want[-1], have / have[-1]).clip(0, 255).astype(np.uint8)
        bright[..., c] = table[reference[..., c]]
    side = max(picture.shape[:2])
    blur = max(1.0, side / 900)
    difference = cv2.GaussianBlur(cv2.absdiff(picture, bright), (0, 0), blur).max(-1)
    # Clipped spots differ because of the exposure, which is the point of a bracket.
    fair = ((picture > 8) & (picture < 247) & (reference > 8) & (reference < 247)).all(-1)
    moved = ((difference > 40) & fair).astype(np.uint8)
    size = max(3, side // 150) | 1
    moved = cv2.morphologyEx(moved, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    moved = cv2.dilate(moved, np.ones((size, size), np.uint8))
    share = cv2.GaussianBlur(moved.astype(np.float32), (0, 0), size / 3)[..., None]
    return np.rint(picture * (1 - share) + bright * share).astype(np.uint8)


def _cut(picture: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """The largest rectangle of a picture that is valid all over."""
    if valid.all():
        return picture
    h, w = valid.shape
    k = min(1.0, 600 / max(h, w))
    small = cv2.resize(valid.astype(np.float32), (round(w * k), round(h * k)), interpolation=cv2.INTER_AREA) > 0.999
    heights = np.zeros(small.shape[1], int)
    best = (0, 0, 0, 0, 0)  # area, left, top, right, bottom
    for y, row in enumerate(small):
        heights = np.where(row, heights + 1, 0)
        open_at: list[tuple[int, int]] = []  # where a column height began, and that height
        for x, tall in enumerate([*heights.tolist(), 0]):
            start = x
            while open_at and open_at[-1][1] >= tall:
                start, high = open_at.pop()
                best = max(best, (high * (x - start), start, y + 1 - high, x, y + 1))
            open_at.append((start, tall))
    _, x0, y0, x1, y1 = best
    if not best[0]:
        return picture
    return picture[int(np.ceil(y0 / k)) : int(y1 / k), int(np.ceil(x0 / k)) : int(x1 / k)]


def _panorama(pictures: list[np.ndarray]) -> np.ndarray:
    stitcher = cv2.Stitcher_create(cv2.Stitcher_PANORAMA)
    status, out = stitcher.stitch([p[..., ::-1].copy() for p in pictures])
    if status != cv2.Stitcher_OK:
        raise ImagoError("these photos do not overlap enough to stitch; neighbors should share about a third")
    # Bending the frames to fit leaves black around the edges. Black that touches no edge is part of the scene.
    black = (out.max(-1) == 0).astype(np.uint8)
    _, parts = cv2.connectedComponents(black)
    edge = np.unique(np.concatenate([parts[0], parts[-1], parts[:, 0], parts[:, -1]]))
    outside = np.isin(parts, edge[edge != 0]) & (black > 0)
    return _cut(out[..., ::-1], (~outside).astype(np.uint8))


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
