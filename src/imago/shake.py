"""Undo camera shake that is the same all over a photo.

A network can guess what a blurred photo looked like. Where the whole camera moved, there is a better way:
compare the photo with that guess to measure the path the camera took, then reverse exactly that path. This
brings back detail the camera did record, such as single pine needles, where the guess has to invent it.

Pictures are sRGB-encoded float32 (h, w, 3); the blur itself is undone in linear light, where it happened.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from .pixels import to_linear, to_srgb

REACH = 20  # The longest movement it looks for, in px to each side.
PIECE = 512
CLIPPED = 0.95
STEPS = 25
SMOOTHING = 0.003


def _path(blurred: np.ndarray, sharp: np.ndarray, clean: np.ndarray) -> np.ndarray | None:
    """The blur that best turns one gray picture into the other, by least squares on their edges."""
    top = bottom = 0
    window = np.outer(np.hanning(PIECE), np.hanning(PIECE)).astype(np.float32)
    for y in range(0, blurred.shape[0] - PIECE + 1, PIECE // 2):
        for x in range(0, blurred.shape[1] - PIECE + 1, PIECE // 2):
            area = np.s_[y : y + PIECE, x : x + PIECE]
            weight = window * clean[area]
            for direction in ((1, 0), (0, 1)):
                b, s = (
                    np.fft.rfft2(cv2.Sobel(p[area], cv2.CV_32F, *direction, ksize=1) * weight) for p in (blurred, sharp)
                )
                top = top + np.conj(s) * b
                bottom = bottom + np.abs(s) ** 2
    if np.isscalar(bottom) or not bottom.max() > 0:
        return None
    full = np.fft.fftshift(np.fft.irfft2(top / (bottom + bottom.mean() * 0.02), (PIECE, PIECE)))
    middle = PIECE // 2
    return full[middle - REACH : middle + REACH + 1, middle - REACH : middle + REACH + 1].astype(np.float32)


def _tidy(path: np.ndarray) -> np.ndarray:
    """Keep the one connected stroke and drop the noise around it."""
    path = np.maximum(path - path.max() * 0.12, 0)
    count, labels, _, _ = cv2.connectedComponentsWithStats((path > 0).astype(np.uint8))
    main = max(range(1, count), key=lambda i: path[labels == i].sum())
    path = path * (labels == main)
    return path / path.sum()


def find_path(blurred: np.ndarray, sharp: np.ndarray) -> np.ndarray | None:
    """How the camera moved, or None if there was no shake or it was not the same everywhere."""
    h, w = blurred.shape[:2]
    if min(h, w) < 2 * PIECE:
        return None
    # Clipped light does not follow the math, and neither does anything it spilled onto.
    near = cv2.dilate((blurred.max(-1) > CLIPPED).astype(np.uint8), np.ones((2 * REACH + 1,) * 2, np.uint8))
    clean = cv2.GaussianBlur((near == 0).astype(np.float32), (0, 0), 3)
    gray, goal = (p.mean(-1).astype(np.float32) for p in (blurred, sharp))
    halves = np.s_[: h // 2, : w // 2], np.s_[: h // 2, w // 2 :], np.s_[h // 2 :, : w // 2], np.s_[h // 2 :, w // 2 :]
    found = [_path(gray[a], goal[a], clean[a]) for a in halves]
    found = [_tidy(p) for p in found if p is not None and p.max() > 0]
    if len(found) < 3:
        return None
    # Things that moved on their own, or a turning camera, give each part of the photo its own path.
    soft = [cv2.GaussianBlur(p, (0, 0), 1).ravel() for p in found]
    mean = np.mean(soft, 0)
    alike = [float(p @ mean / (np.linalg.norm(p) * np.linalg.norm(mean))) for p in soft]
    if sorted(alike)[1] < 0.85:
        return None
    path = _tidy(np.mean(found, 0))
    yy, xx = np.mgrid[-REACH : REACH + 1, -REACH : REACH + 1]
    cy, cx = (path * yy).sum(), (path * xx).sum()
    spread = np.sqrt((path * ((yy - cy) ** 2 + (xx - cx) ** 2)).sum())
    return path.astype(np.float32) if spread > 1.2 else None


def _reverse(blurred: np.ndarray, path: np.ndarray) -> np.ndarray:
    """Richardson-Lucy deconvolution that ignores clipped pixels and holds back noise."""
    light = to_linear(blurred).astype(np.float32) + 1e-3
    known = (blurred.max(-1, keepdims=True) < 0.97).astype(np.float32)
    mirrored = path[::-1, ::-1].copy()

    def spread(picture: np.ndarray, kernel: np.ndarray) -> np.ndarray:
        # filter2D correlates, so hand it the kernel turned around.
        return cv2.filter2D(picture, -1, kernel[::-1, ::-1], borderType=cv2.BORDER_REFLECT)

    share = np.maximum(spread(known[..., 0], mirrored), 0.05)[..., None]
    out = light.copy()
    for _ in range(STEPS):
        miss = (light / np.maximum(spread(out, path), 1e-4) - 1) * known
        across = np.diff(out, axis=1, append=out[:, -1:])
        down = np.diff(out, axis=0, append=out[-1:])
        size = np.sqrt((across**2 + down**2).sum(-1, keepdims=True) + 1e-6)
        bend = np.diff(across / size, axis=1, prepend=0) + np.diff(down / size, axis=0, prepend=0)
        out *= spread(miss, mirrored) / share + 1
        out /= np.clip(1 - SMOOTHING * bend / np.maximum(out, 0.05), 0.8, 1.25)
    return np.clip(to_srgb(out - 1e-3), 0, 1).astype(np.float32)


def undo(blurred: np.ndarray, sharp: np.ndarray, path: np.ndarray) -> np.ndarray:
    """Reverse the path, leaning on the network's picture where light clipped and a little everywhere."""
    h = blurred.shape[0]
    pad = REACH * 3
    out = np.empty_like(blurred)

    def band(y: int) -> None:
        top, bottom = max(0, y - pad), min(h, y + 256 + pad)
        part = _reverse(blurred[top:bottom], path)
        out[y : y + 256] = part[y - top : y - top + 256]

    with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
        list(pool.map(band, range(0, h, 256)))
    near = cv2.dilate((blurred.max(-1) > CLIPPED).astype(np.uint8), np.ones((REACH + 1,) * 2, np.uint8))
    trust = 0.7 * (1 - cv2.GaussianBlur(near.astype(np.float32), (0, 0), 6))[..., None]
    return sharp + (out - sharp) * trust
