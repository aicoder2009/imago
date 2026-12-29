"""Pixel math: blend modes, adjustments and filters.

Colors are float32 arrays in 0..1, sRGB-encoded, shaped (h, w, 3).
"""

from __future__ import annotations

import cv2
import numpy as np
from PIL import Image, ImageFilter

from . import model as m

LUMA = np.array([0.299, 0.587, 0.114], np.float32)


def luma(rgb: np.ndarray) -> np.ndarray:
    return (rgb @ LUMA)[..., None]


def to_linear(c: np.ndarray) -> np.ndarray:
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def to_srgb(c: np.ndarray) -> np.ndarray:
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def _set_luma(rgb: np.ndarray, target: np.ndarray) -> np.ndarray:
    """Give rgb the target luma, pulling out-of-range colors back toward gray."""
    c = rgb + (target - luma(rgb))
    lum = luma(c)
    low, high = c.min(-1, keepdims=True), c.max(-1, keepdims=True)
    c = np.where(low < 0, lum + (c - lum) * lum / np.maximum(lum - low, 1e-6), c)
    return np.where(high > 1, lum + (c - lum) * (1 - lum) / np.maximum(high - lum, 1e-6), c)


def blend(mode: str, b: np.ndarray, s: np.ndarray) -> np.ndarray:
    """Blend source s over backdrop b, ignoring alpha."""
    match mode:
        case "normal":
            return s
        case "multiply":
            return b * s
        case "screen":
            return b + s - b * s
        case "overlay":
            return blend("hard_light", s, b)
        case "hard_light":
            return np.where(s <= 0.5, 2 * b * s, 1 - 2 * (1 - b) * (1 - s))
        case "soft_light":
            d = np.where(b <= 0.25, ((16 * b - 12) * b + 4) * b, np.sqrt(b))
            return np.where(s <= 0.5, b - (1 - 2 * s) * b * (1 - b), b + (2 * s - 1) * (d - b))
        case "darken":
            return np.minimum(b, s)
        case "lighten":
            return np.maximum(b, s)
        case "color_dodge":
            return np.where(b <= 0, 0, np.minimum(1, b / np.maximum(1 - s, 1e-6)))
        case "color_burn":
            return np.where(b >= 1, 1, 1 - np.minimum(1, (1 - b) / np.maximum(s, 1e-6)))
        case "difference":
            return np.abs(b - s)
        case "add":
            return np.minimum(1, b + s)
        case "linear_burn":
            return np.clip(b + s - 1, 0, 1)
        case "linear_light":
            return np.clip(b + 2 * s - 1, 0, 1)
        case "vivid_light":
            return np.where(s <= 0.5, blend("color_burn", b, 2 * s), blend("color_dodge", b, 2 * s - 1))
        case "pin_light":
            return np.where(s <= 0.5, np.minimum(b, 2 * s), np.maximum(b, 2 * s - 1))
        case "hard_mix":
            return (b + s >= 1).astype(np.float32)
        case "exclusion":
            return b + s - 2 * b * s
        case "subtract":
            return np.maximum(b - s, 0)
        case "divide":
            return np.clip(b / np.maximum(s, 1e-6), 0, 1)
        case "hue" | "saturation":
            below, above = (cv2.cvtColor(v.astype(np.float32), cv2.COLOR_RGB2HSV) for v in (b, s))
            mixed = below.copy()
            channel = 0 if mode == "hue" else 1
            mixed[..., channel] = above[..., channel]
            return _set_luma(cv2.cvtColor(mixed, cv2.COLOR_HSV2RGB), luma(b))
        case "color":
            return _set_luma(s, luma(b))
        case "luminosity":
            return _set_luma(b, luma(s))
    raise ValueError(mode)


def monotone_curve(points: list[list[int]]) -> np.ndarray:
    """A 256-entry table through the points, smooth and without overshoot (Fritsch-Carlson)."""
    pts = sorted(points)
    x, y = (np.array([p[i] for p in pts], float) for i in (0, 1))
    h, d = np.diff(x), np.diff(y) / np.diff(x)
    slope = np.empty(len(x))
    slope[0], slope[-1] = d[0], d[-1]
    for i in range(1, len(x) - 1):
        same_direction = d[i - 1] * d[i] > 0
        slope[i] = 2 * d[i - 1] * d[i] / (d[i - 1] + d[i]) if same_direction else 0
    q = np.clip(np.arange(256.0), x[0], x[-1])
    i = np.clip(np.searchsorted(x, q, "right") - 1, 0, len(h) - 1)
    t = (q - x[i]) / h[i]
    out = (
        (2 * t**3 - 3 * t**2 + 1) * y[i]
        + (t**3 - 2 * t**2 + t) * h[i] * slope[i]
        + (3 * t**2 - 2 * t**3) * y[i + 1]
        + (t**3 - t**2) * h[i] * slope[i + 1]
    )
    return (np.clip(out, 0, 255) / 255).astype(np.float32)


def adjust(rgb: np.ndarray, a: m.Adjustment) -> np.ndarray:
    match a:
        case m.BrightnessContrast():
            # Brightness bends midtones and keeps pure black and white in place.
            out = np.clip(rgb, 0, 1) ** (2 ** (-a.brightness / 50))
            factor = np.tan((a.contrast / 100 + 1) * np.pi / 4) if a.contrast < 100 else 1e4
            out = (out - 0.5) * factor + 0.5
        case m.Levels():
            lo, hi = a.black / 255, a.white / 255
            out = np.clip((rgb - lo) / (hi - lo), 0, 1) ** (1 / a.gamma)
        case m.Curves():
            table = monotone_curve(a.points)
            out = rgb.copy()
            channels = range(3) if a.channel == "rgb" else [("red", "green", "blue").index(a.channel)]
            for c in channels:
                out[..., c] = np.interp(rgb[..., c] * 255, np.arange(256), table)
        case m.Exposure():
            out = to_srgb(to_linear(rgb) * 2**a.stops)
        case m.HueSaturation():
            hls = cv2.cvtColor(rgb.astype(np.float32), cv2.COLOR_RGB2HLS)
            hls[..., 0] = (hls[..., 0] + a.hue) % 360
            hls[..., 2] = np.clip(hls[..., 2] * (1 + a.saturation / 100), 0, 1)
            out = cv2.cvtColor(hls, cv2.COLOR_HLS2RGB)
            k = a.lightness / 100
            out = out + (1 - out) * k if k > 0 else out * (1 + k)
        case m.Vibrance():
            # Muted colors move more than colors that are already strong.
            spread = rgb.max(-1, keepdims=True) - rgb.min(-1, keepdims=True)
            gray = luma(rgb)
            out = gray + (rgb - gray) * (1 + a.amount / 100 * (1 - spread))
        case m.WhiteBalance():
            t, g = a.temperature / 100 * 0.35, a.tint / 100 * 0.25
            gain = np.array([1 + t, 1 - g, 1 - t], np.float32)
            linear = to_linear(rgb)
            weights = np.array([0.2126, 0.7152, 0.0722], np.float32)
            out = to_srgb(linear * gain / float(gain @ weights))
        case m.BlackWhite():
            out = np.repeat(luma(rgb), 3, -1)
            if a.tint:
                tone = np.broadcast_to(np.array(m.rgba(a.tint)[:3], np.float32) / 255, rgb.shape)
                out = _set_luma(tone, out)
        case m.Invert():
            out = 1 - rgb
        case m.Threshold():
            out = np.repeat((luma(rgb) * 255 >= a.level - 0.01).astype(np.float32), 3, -1)
        case m.Posterize():
            out = np.minimum(np.floor(rgb * a.levels), a.levels - 1) / (a.levels - 1)
        case m.ColorBalance():
            y = luma(rgb)
            weights = (np.clip(1 - 2 * y, 0, 1), 1 - np.abs(2 * y - 1), np.clip(2 * y - 1, 0, 1))
            out = rgb.copy()
            for weight, shift in zip(weights, (a.shadows, a.midtones, a.highlights), strict=True):
                out = out + weight * (np.array(shift, np.float32) / 100 * 0.3)
            out = _set_luma(out, y)
        case m.ChannelMixer():
            rows = np.array([a.red, a.green, a.blue], np.float32) / 100
            if a.monochrome:
                rows = np.repeat(rows[:1], 3, 0)
            out = rgb @ rows.T
        case m.GradientMap():
            stops = np.array([m.rgba(c)[:3] for c in a.colors], np.float32) / 255
            at = np.linspace(0, 1, len(stops))
            y = luma(rgb)[..., 0]
            out = np.stack([np.interp(y, at, stops[:, c]) for c in range(3)], -1)
        case m.PhotoFilter():
            tone = np.array(m.rgba(a.color)[:3], np.float32) / 255
            out = _set_luma(rgb * (1 - a.density / 100 * (1 - tone)), luma(rgb))
        case _:
            raise ValueError(a)
    return np.clip(out, 0, 1).astype(np.float32)


def apply_filter(img: Image.Image, f: m.Filter) -> Image.Image:
    """Filter an RGBA image. Works on premultiplied color so edges do not pick up dark fringes."""
    match f:
        case m.GaussianBlur():
            return img.convert("RGBa").filter(ImageFilter.GaussianBlur(f.radius)).convert("RGBA")
        case m.Sharpen():
            # Blurring premultiplied color keeps empty pixels from leaking into the edges.
            soft = img.convert("RGBa").filter(ImageFilter.GaussianBlur(f.radius)).convert("RGBA")
            arr = np.array(img)
            color = arr[..., :3].astype(np.float32)
            color += (color - np.asarray(soft)[..., :3]) * (f.amount / 100)
            arr[..., :3] = np.clip(np.round(color), 0, 255).astype(np.uint8)
            return Image.fromarray(arr)
        case m.Pixelate():
            step = max(1, round(f.size))
            w, h = img.size
            cols, rows = -(-w // step), -(-h // step)
            padded = cv2.copyMakeBorder(
                np.asarray(img.convert("RGBa")), 0, rows * step - h, 0, cols * step - w, cv2.BORDER_REPLICATE
            )
            small = cv2.resize(padded, (cols, rows), interpolation=cv2.INTER_AREA)
            big = np.ascontiguousarray(small.repeat(step, 0).repeat(step, 1)[:h, :w])
            return Image.frombytes("RGBa", (w, h), big.tobytes()).convert("RGBA")
        case m.Noise():
            w, h = img.size
            rng = np.random.default_rng(f.seed)
            grain = rng.normal(0, f.amount * 1.28, (h, w, 1 if f.monochrome else 3)).astype(np.float32)
            arr = np.array(img)
            arr[..., :3] = np.clip(arr[..., :3] + grain, 0, 255).astype(np.uint8)
            return Image.fromarray(arr)
        case m.MotionBlur():
            n = round(f.length) | 1
            kernel = np.zeros((n, n), np.float32)
            angle = np.radians(f.angle)
            dx, dy = np.cos(angle) * (n // 2), np.sin(angle) * (n // 2)
            c = n // 2
            cv2.line(kernel, (round(c - dx), round(c - dy)), (round(c + dx), round(c + dy)), 1.0)
            smeared = cv2.filter2D(np.asarray(img.convert("RGBa")), -1, kernel / kernel.sum())
            return Image.frombytes("RGBa", img.size, smeared.tobytes()).convert("RGBA")
        case m.Median():
            # OpenCV takes windows over 5 px only one 8-bit channel at a time.
            arr = np.array(img)
            for c in range(3):
                arr[..., c] = cv2.medianBlur(np.ascontiguousarray(arr[..., c]), 2 * f.radius + 1)
            return Image.fromarray(arr)
        case m.HighPass():
            arr = np.array(img)
            color = arr[..., :3].astype(np.float32)
            detail = color - cv2.GaussianBlur(color, (0, 0), f.radius) + 128
            arr[..., :3] = np.clip(np.rint(detail), 0, 255).astype(np.uint8)
            return Image.fromarray(arr)
    raise ValueError(f)
