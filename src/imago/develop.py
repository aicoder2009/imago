"""Develop a photo: from linear light to finished color.

Input is linear Rec. 2020 (float32) where 1.0 is white; RAW files hold values above that. The same
steps run on JPEG and PNG, which have simply been turned back into linear light first.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
from PIL import Image

from . import lut as luts
from . import model as m
from .pixels import monotone_curve, to_linear, to_srgb

SRGB_TO_WIDE = np.array(
    [[0.627404, 0.329283, 0.043313], [0.069097, 0.919540, 0.011362], [0.016391, 0.088013, 0.895595]], np.float32
)
WIDE_TO_SRGB = np.linalg.inv(SRGB_TO_WIDE).astype(np.float32)
XYZ_TO_WIDE = np.array(
    [[1.716651, -0.355671, -0.253366], [-0.666684, 1.616481, 0.015769], [0.017640, -0.042771, 0.942103]]
)
WIDE_LUMA = np.array([[0.2627, 0.6780, 0.0593]], np.float32)
SRGB_LUMA = np.array([[0.2126, 0.7152, 0.0722]], np.float32)
VIDEO_LUMA = np.array([[0.299, 0.587, 0.114]], np.float32)
STOPS_AT_FULL_TEMPERATURE = 1.5
STOPS_AT_FULL_TINT = 1.0
RAW_CONTRAST = 0.35
HUES = {"red": 0, "orange": 30, "yellow": 60, "green": 120, "aqua": 180, "blue": 225, "purple": 275, "magenta": 320}
SRGB_TABLE = to_linear(np.arange(256, dtype=np.float32) / 255).astype(np.float32)


def from_srgb(image: Image.Image) -> np.ndarray:
    rgb = np.asarray(image.convert("RGB"))
    return cv2.transform(np.take(SRGB_TABLE, rgb), SRGB_TO_WIDE)


# --- White balance ---------------------------------------------------------------------------


def balance(temperature: float, tint: float) -> np.ndarray:
    """Channel gains that keep a gray's brightness."""
    t = temperature / 100 * STOPS_AT_FULL_TEMPERATURE
    g = tint / 100 * STOPS_AT_FULL_TINT
    gains = np.array([2.0**t, 2.0**-g, 2.0**-t])
    return (gains / (WIDE_LUMA[0] @ gains)).astype(np.float32)


def settings_for_gains(gains: np.ndarray) -> tuple[float, float]:
    """The temperature and tint that produce these gains."""
    r, g, b = np.log2(gains)
    temperature = (r - b) / 2 / STOPS_AT_FULL_TEMPERATURE * 100
    tint = -(g - (r + b) / 2) / STOPS_AT_FULL_TINT * 100
    return tuple(round(float(np.clip(v, -100, 100)), 1) for v in (temperature, tint))


def _white(kelvin: float) -> np.ndarray:
    """Linear Rec. 2020 color of daylight, or below 4000 K of a glowing body, at a temperature."""
    k = 1e3 / kelvin
    if kelvin >= 4000:
        x = (
            -4.6070 * k**3 + 2.9678 * k**2 + 0.09911 * k + 0.244063
            if kelvin <= 7000
            else -2.0064 * k**3 + 1.9018 * k**2 + 0.24748 * k + 0.237040
        )
        y = -3 * x * x + 2.870 * x - 0.275
    else:
        x = -0.2661239 * k**3 - 0.2343589 * k**2 + 0.8776956 * k + 0.179910
        a = (-1.1063814, -1.34811020, 2.18555832, -0.20219683)
        b = (-0.9549476, -1.37418593, 2.09137015, -0.16748867)
        c3, c2, c1, c0 = a if kelvin <= 2222 else b
        y = c3 * x**3 + c2 * x**2 + c1 * x + c0
    return np.maximum(XYZ_TO_WIDE @ np.array([x / y, 1, (1 - x - y) / y]), 1e-3)


def kelvin_settings(as_shot: float, wanted: float) -> tuple[float, float]:
    """Setting a photo to K makes things lit by K neutral, so a higher K looks warmer."""
    return settings_for_gains(_white(as_shot) / _white(wanted))


# --- Tone ------------------------------------------------------------------------------------


def _smoothstep(x: np.ndarray, low: float, high: float) -> np.ndarray:
    t = np.clip((x - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


def _s_curve(v: np.ndarray, amount: float) -> np.ndarray:
    return v + 1.8 * amount * v * (1 - v) * (v - 0.5)


def _shoulder(x: np.ndarray, white: float) -> np.ndarray:
    """Straight up to 0.6, then bend so that `white` lands on 1 instead of clipping early."""
    if white <= 1.001:
        return np.minimum(x, 1)
    knee = 0.6
    u = np.clip((x - knee) / (white - knee), 0, 1)
    p = (1 - knee) / (white - 1)
    return np.where(x <= knee, x, knee + (1 - knee) * u * (1 + p) / (u + p))


def tone_table(s: m.Develop, white: float, raw: bool) -> tuple[np.ndarray, float]:
    """Linear light to finished tone, as a 16-bit table indexed by square root. Returns it with its top value."""
    top = max(white, 1.0)
    x = np.linspace(0, 1, 65536) ** 2 * top
    v = np.clip(to_srgb(_shoulder(x, white) if raw else np.minimum(x, 1)), 0, 1)
    if raw:
        v = _s_curve(v, RAW_CONTRAST)
    v = _s_curve(v, s.contrast / 100)
    w, b = s.whites / 100, s.blacks / 100
    v = v / (1 - 0.25 * w) if w > 0 else v + 0.2 * w * v**3
    v = (v + 0.12 * b) / (1 + 0.12 * b) if b < 0 else v + 0.12 * b * np.clip(1 - v, 0, 1) ** 3
    v = np.clip(v, 0, 1)
    if s.curve:
        v = np.interp(v * 255, np.arange(256), monotone_curve(s.curve))
    return v.astype(np.float32), top


def _apply_table(x: np.ndarray, table: np.ndarray, top: float) -> np.ndarray:
    index = np.sqrt(np.clip(x, 0, top) / top)
    return np.take(table, np.rint(index * 65535).astype(np.uint16))


def raw_defaults(iso: int | None) -> m.Develop:
    """Light sharpening and noise removal, stronger at high ISO, as RAW converters do."""
    grain = max(0.0, float(np.log2((iso or 100) / 400)))
    return m.Develop(
        sharpening=40, color_noise=round(min(25 + 12 * grain, 80)), noise_reduction=round(min(10 * grain, 50))
    )


def chosen_settings(content: m.Raster) -> dict:
    """The settings someone picked, without the defaults that only suit this file's ISO."""
    start = raw_defaults(content.raw.iso) if content.raw else m.Develop()
    default = start.model_dump()
    return {k: v for k, v in content.develop.model_dump().items() if v != default[k]}


def match_brightness(linear: np.ndarray, reference: Image.Image | None) -> float:
    """Stops that make the default rendering about as bright as the camera's own JPEG."""
    if reference is None:
        return 0.7
    small = cv2.resize(linear, (300, 200), interpolation=cv2.INTER_AREA)
    y = cv2.transform(cv2.transform(small, WIDE_TO_SRGB), SRGB_LUMA)
    marks = (25, 50, 75, 90)
    goal = np.percentile(np.asarray(reference.convert("L").resize((300, 200), Image.Resampling.BOX)) / 255, marks)
    ours = np.maximum(np.percentile(y, marks), 0)
    best, found = np.inf, 0.0
    for stops in np.arange(-1, 4.01, 0.05):
        gain = 2.0**stops
        table, top = tone_table(m.Develop(), gain, True)
        miss = float(np.square(_apply_table(ours * gain, table, top) - goal).sum())
        if miss < best:
            best, found = miss, float(stops)
    return round(found, 2)


def match_color(linear: np.ndarray, reference: Image.Image | None, shot: m.Shot) -> float:
    """How much stronger the camera made colors in its own JPEG. Cameras boost some scenes, such as blue skies."""
    if reference is None:
        return 1.0
    small = cv2.resize(linear, (300, 200), interpolation=cv2.INTER_AREA)
    ours = _render(small, m.Develop(), shot, (300, 200, 0, 0))
    theirs = np.asarray(reference.convert("RGB").resize((300, 200), Image.Resampling.BOX), np.float32) / 255
    chroma, goal = _high(ours) - _low(ours), _high(theirs) - _low(theirs)
    # Only where both show a clear color: near gray the ratio is noise, and clipped spots have lost theirs.
    usable = (goal > 0.08) & (chroma > 0.04) & (_high(theirs) < 0.97) & (_luma(theirs) > 0.15)
    if usable.mean() < 0.02:
        return 1.0
    return round(float(np.clip(np.median(goal[usable] / chroma[usable]), 1, 1.35)), 2)


# --- Neighborhoods ---------------------------------------------------------------------------


def _step(side: int) -> int:
    """How much the smoothing of large areas shrinks a photo first."""
    return max(1, round(side / 900))


def _smooth(channel: np.ndarray, radius: float, eps: float, step: int = 1) -> np.ndarray:
    """Blur that respects strong edges (fast guided filter, solved on a copy shrunk `step` times)."""
    h, w = channel.shape[:2]
    small = channel
    if step > 1:
        small = cv2.resize(channel, (-(-w // step), -(-h // step)), interpolation=cv2.INTER_AREA)
    size = (2 * max(1, round(radius / step)) + 1,) * 2
    mean = cv2.blur(small, size)
    variance = np.maximum(cv2.blur(small * small, size) - mean * mean, 0)
    a = variance / (variance + eps)
    b = cv2.blur(mean * (1 - a), size)
    a = cv2.blur(a, size)
    if step > 1:
        a, b = (cv2.resize(v, (w, h), interpolation=cv2.INTER_LINEAR) for v in (a, b))
    return a * channel + b


def _low(rgb: np.ndarray) -> np.ndarray:
    return np.minimum(np.minimum(rgb[..., 0], rgb[..., 1]), rgb[..., 2])  # Far faster than min(-1).


def _high(rgb: np.ndarray) -> np.ndarray:
    return np.maximum(np.maximum(rgb[..., 0], rgb[..., 1]), rgb[..., 2])


def _luma(rgb: np.ndarray) -> np.ndarray:
    return cv2.transform(rgb, VIDEO_LUMA)


# --- Color -----------------------------------------------------------------------------------


def _hue_weight(hue: np.ndarray, name: str) -> np.ndarray:
    """1 at a color's own hue, fading to 0 at its neighbors."""
    names = list(HUES)
    i = names.index(name)
    center = HUES[name]
    before = (center - HUES[names[i - 1]]) % 360
    after = (HUES[names[(i + 1) % len(names)]] - center) % 360
    offset = (hue - center + 180) % 360 - 180
    return np.clip(np.where(offset < 0, 1 + offset / before, 1 - offset / after), 0, 1)


def _mix_colors(v: np.ndarray, mix: dict[str, m.ColorShift]) -> np.ndarray:
    hls = cv2.cvtColor(np.clip(v, 0, 1), cv2.COLOR_RGB2HLS)
    hue, light, sat = cv2.split(hls)
    chroma = _high(v) - _low(v)
    # Near-gray pixels have an arbitrary hue, so leave them out of it.
    colored = _smoothstep(chroma, 0.02, 0.12)
    turn, strength, lift = np.zeros_like(hue), np.zeros_like(hue), np.zeros_like(hue)
    for name, shift in mix.items():
        weight = _hue_weight(hue, name) * colored
        turn += weight * shift.hue * 0.3
        strength += weight * shift.saturation / 100
        lift += weight * shift.luminance / 100
    sat = np.clip(sat * (1 + strength), 0, 1)
    light = np.where(lift > 0, light + (1 - light) * light * lift, light * (1 + 0.6 * lift))
    out = cv2.merge([((hue + turn) % 360).astype(np.float32), light.astype(np.float32), sat.astype(np.float32)])
    return cv2.cvtColor(out, cv2.COLOR_HLS2RGB)


def _grade(v: np.ndarray, g: m.Grading) -> np.ndarray:
    y = _luma(v)
    weights = {
        "shadows": 1 - _smoothstep(y, 0.0, 0.55),
        "midtones": np.clip(1 - np.abs(y - 0.5) * 2, 0, 1),
        "highlights": _smoothstep(y, 0.45, 1.0),
    }
    for name, weight in weights.items():
        tone = getattr(g, name)
        if tone and tone.saturation:
            pure = cv2.cvtColor(np.float32([[[tone.hue % 360, 0.5, 1.0]]]), cv2.COLOR_HLS2RGB)[0, 0]
            push = (pure - float(VIDEO_LUMA[0] @ pure)) * 0.35 * tone.saturation / 100
            v = v + weight[..., None] * push.astype(np.float32)
    return v


# --- The whole way ---------------------------------------------------------------------------


def _render(
    x: np.ndarray,
    s: m.Develop,
    shot: m.Shot | None,
    frame: tuple[int, int, int, int],
    look: luts.Table | None = None,
) -> np.ndarray:
    """Develop one piece of a photo. `frame` is (full width, full height, left, top) of that piece."""
    full_w, full_h, left, top_ = frame
    side = max(full_w, full_h)
    step = _step(side)
    h, w = x.shape[:2]
    raw = shot is not None
    gain = 2.0 ** (s.exposure + (shot.baseline if shot else 0))
    blown = _smoothstep(_low(x), 0.75, 0.97)[..., None] if raw and (s.temperature or s.tint) else None
    x = cv2.transform(x, np.diag(balance(s.temperature, s.tint) * gain).astype(np.float32))
    if blown is not None:
        # Where the whole sensor clipped there is no color to rebalance, so white stays white.
        x += (cv2.transform(x, WIDE_LUMA)[..., None] - x) * blown.astype(np.float32)

    if s.dehaze:
        # Haze lifts even the darkest channel, so the smoothed minimum estimates how much there is.
        veil = np.clip(_smooth(np.minimum(_low(x), 1), side * 0.02, 0.002, step), 0, 0.95)[..., None]
        k = s.dehaze / 100 * 0.8
        x = (x - k * veil) / (1 - k * veil) if k > 0 else x + (1 - x) * -k * (0.25 + 0.5 * veil)
    if s.shadows or s.highlights:
        stops = np.log2(np.maximum(cv2.transform(x, WIDE_LUMA), 1e-4))
        base = _smooth(stops, side * 0.02, 0.4, step)
        lift = s.shadows / 100 * 1.8 * (1 - _smoothstep(base, -5.5, -1.2)) * _smoothstep(base, -12, -7)
        lift += s.highlights / 100 * 1.8 * _smoothstep(base, -2.8, 0.3)
        x = x * np.exp2(lift).astype(np.float32)[..., None]
    if s.vignette:
        yy = ((np.arange(h, dtype=np.float32) + top_ + 0.5) / full_h * 2 - 1)[:, None]
        xx = ((np.arange(w, dtype=np.float32) + left + 0.5) / full_w * 2 - 1)[None, :]
        distance = np.sqrt((xx * xx + yy * yy) / 2)
        x = x * np.exp2(s.vignette / 100 * 2.5 * _smoothstep(distance, 0.3, 1.05)).astype(np.float32)[..., None]

    # Into the output space. Colors it cannot hold are pulled toward gray, not clipped channel by channel.
    x = cv2.transform(x.astype(np.float32), WIDE_TO_SRGB)
    low = _low(x)
    if low.min() < 0:
        y = np.maximum(cv2.transform(x, SRGB_LUMA), 0)
        keep = np.where(low < 0, y / np.maximum(y - low, 1e-9), 1).astype(np.float32)[..., None]
        x = y[..., None] + (x - y[..., None]) * keep
    table, top = tone_table(s, gain, raw)
    v = _apply_table(x, table, top)
    del x
    if raw:
        # Near black, sensor noise carries more color than the scene does.
        gray = _luma(v)[..., None]
        v = gray + (v - gray) * (shot.color * (0.25 + 0.75 * _smoothstep(gray, 0.0, 0.14)))

    if s.color_noise or s.noise_reduction > 0:
        ycc = cv2.cvtColor(v, cv2.COLOR_RGB2YCrCb)
        y, cr, cb = cv2.split(ycc)
        if s.color_noise:
            k = s.color_noise / 100
            cr, cb = (_smooth(c, 2 + 14 * k, (0.2 * k) ** 2, max(1, step // 2)) for c in (cr, cb))
        if s.noise_reduction > 0:
            k = s.noise_reduction / 100
            y = _smooth(y, 1 + 3 * k, (0.1 * k) ** 2)
        v = cv2.cvtColor(cv2.merge([y, cr, cb]).astype(np.float32), cv2.COLOR_YCrCb2RGB)

    if s.clarity or s.texture or s.sharpening:
        y = _luma(v)
        gain_map = np.zeros_like(y)
        if s.clarity:
            mid = np.clip(1 - np.abs(2 * y - 1) ** 2, 0, 1)
            gain_map += s.clarity / 100 * 0.9 * (y - _smooth(y, side * 0.015, 0.02, step)) * mid
        if s.texture:
            radius = max(1.5, side * 0.0012)
            gain_map += s.texture / 100 * 1.2 * np.clip(y - cv2.GaussianBlur(y, (0, 0), radius), -0.12, 0.12)
        if s.sharpening:
            gain_map += s.sharpening / 100 * 1.3 * np.clip(y - cv2.GaussianBlur(y, (0, 0), 1.0), -0.1, 0.1)
        v = v + gain_map[..., None]

    if s.color_mix:
        v = _mix_colors(v, s.color_mix)
    if s.black_white:
        v = np.repeat(_luma(v)[..., None], 3, -1)
    elif s.saturation or s.vibrance:
        gray = _luma(v)[..., None]
        muted = 1 - np.clip((_high(v) - _low(v))[..., None], 0, 1)
        v = gray + (v - gray) * np.maximum(1 + s.saturation / 100 + s.vibrance / 100 * muted, 0)
    if s.grading:
        v = _grade(v, s.grading)
    v = np.clip(v, 0, 1).astype(np.float32)
    if s.lut and look:
        v = np.clip(luts.apply(v, look, s.lut.amount / 100), 0, 1)
    return v


def combine(base: m.Develop, offset: m.LocalSettings) -> m.Develop:
    """Add a local adjustment to the photo's own settings."""
    values = {}
    for name, field in m.LocalSettings.model_fields.items():
        low, high = (next(getattr(c, k) for c in field.metadata if hasattr(c, k)) for k in ("ge", "le"))
        values[name] = min(max(getattr(base, name) + getattr(offset, name), low), high)
    return base.model_copy(update=values)


def _render_area(
    linear: np.ndarray,
    s: m.Develop,
    shot: m.Shot | None,
    box: tuple[int, int, int, int],
    look: luts.Table | None = None,
) -> np.ndarray:
    """Develop the part of a photo inside a box, in bands that run in parallel and overlap enough to match."""
    h, w = linear.shape[:2]
    step = _step(max(w, h))
    pad = round(max(w, h) * 0.05)
    x0, y0, x1, y1 = box
    # Edges sit on multiples of the step, so every band shrinks onto the same grid.
    left, right = max(0, x0 - pad) // step * step, min(w, -(-(x1 + pad) // step) * step)
    out = np.empty((y1 - y0, x1 - x0, 3), np.float32)

    def band(start: int, stop: int) -> None:
        top, bottom = max(0, start - pad) // step * step, min(h, -(-(stop + pad) // step) * step)
        part = _render(linear[top:bottom, left:right], s, shot, (w, h, left, top), look)
        out[start - y0 : stop - y0] = part[start - top : stop - top, x0 - left : x1 - left]

    workers = min(8, os.cpu_count() or 1)
    rows = max(pad * 3, -(-(y1 - y0) // workers), 256)
    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(lambda y: band(y, min(y1, y + rows)), range(y0, y1, rows)))
    return out


def develop(linear: np.ndarray, content: m.Raster, mask, lut) -> np.ndarray:
    """The finished photo, sRGB-encoded float32 in 0..1. `mask` and `lut` load what the settings refer to."""
    h, w = linear.shape[:2]
    settings = content.develop
    look = lut(settings.lut.file) if settings.lut else None
    out = _render_area(linear, settings, content.raw, (0, 0, w, h), look)
    plain = out.copy() if len(content.local) > 1 else out
    for local in content.local:
        area = mask(local.mask)
        box = area.getbbox()
        if box is None:
            continue
        x0, y0, x1, y1 = box
        part = _render_area(linear, combine(settings, local.settings), content.raw, box, look)
        amount = np.asarray(area.crop(box), np.float32)[..., None] / 255
        # Where local adjustments overlap, each adds its own change.
        out[y0:y1, x0:x1] += (part - plain[y0:y1, x0:x1]) * amount
    return np.clip(out, 0, 1, out=out)


def try_looks(linear: np.ndarray, content: m.Raster, looks: list[luts.Table | None], size: int) -> list[Image.Image]:
    """Small versions of a photo, one for each look."""
    h, w = linear.shape[:2]
    k = min(1.0, size / max(h, w))
    small = cv2.resize(linear, (max(1, round(w * k)), max(1, round(h * k))), interpolation=cv2.INTER_AREA)
    plain = content.develop.model_copy(update={"lut": None})
    base = _render(small, plain, content.raw, (*small.shape[1::-1], 0, 0))
    pictures = [np.clip(luts.apply(base, x, 1), 0, 1) if x else base for x in looks]
    return [Image.fromarray(np.rint(p * 255).astype(np.uint8)) for p in pictures]


# --- Reading a photo ---------------------------------------------------------------------------


def auto_settings(linear: np.ndarray, content: m.Raster) -> dict[str, float]:
    """A sensible starting point for tone, from the photo's brightness distribution."""
    k = min(1.0, 500 / max(linear.shape[:2]))
    small = cv2.resize(linear, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    s = content.develop
    gain = 2.0 ** (content.raw.baseline if content.raw else 0)
    y = np.maximum(cv2.transform(small, WIDE_LUMA), 1e-5) * gain
    middle = float(np.exp(np.log(y).mean()))
    p99 = float(np.percentile(y, 99))
    # Spots where every channel clipped hold no detail, so there is no point in darkening the photo for them.
    kept = _low(small) < 0.95
    # Go most of the way to middle gray: a night scene should still look like night.
    exposure = float(np.clip(0.4 * np.log2(0.18 / middle), -2, 1.5))
    room = np.log2(1.6 / p99)
    if exposure > 0:
        exposure = min(exposure, max(room, -0.3))
    else:
        # Snow and pale skies are meant to be bright, so darken only as far as the photo is blown out.
        exposure = max(exposure, -0.5 * max(0.0, float(np.log2(np.percentile(np.where(kept, y, 1e-5), 95)))))
    lit = np.log2(y) + exposure
    bright, dark = float(((lit > -0.15) & kept).mean()), float((lit < -5).mean())
    draft = s.model_copy(
        update={"exposure": round(exposure, 2), "highlights": 0, "shadows": 0, "whites": 0, "blacks": 0}
    )
    draft.highlights = -round(min(70, bright * 400))
    # Opening the shadows of a high ISO photo mostly shows its noise.
    clean = min(1.0, 400 / content.raw.iso) if content.raw and content.raw.iso else 1.0
    draft.shadows = round(min(60, dark * 150) * (0.2 + 0.8 * clean))
    v = _luma(_render(small, draft, content.raw, (*small.shape[1::-1], 0, 0)))
    low, high = np.percentile(v, [0.5, 99.5])
    return {
        "exposure": draft.exposure,
        "highlights": draft.highlights,
        "shadows": draft.shadows,
        "whites": round(float(np.clip((0.97 - high) * 250, -30, 40))),
        "blacks": round(float(np.clip((0.015 - low) * 500, -40, 15))),
    }


def neutral_at(linear: np.ndarray, x: int, y: int) -> tuple[float, float] | None:
    """The temperature and tint that turn a spot gray, or None where the spot is black or clipped."""
    r = max(2, round(max(linear.shape[:2]) * 0.002))
    spot = linear[max(0, y - r) : y + r + 1, max(0, x - r) : x + r + 1].reshape(-1, 3).mean(0)
    if spot.min() < 1e-3 or spot.max() > 0.97:
        return None
    return settings_for_gains(1 / spot)
