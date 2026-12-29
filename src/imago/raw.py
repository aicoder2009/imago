"""Read camera RAW files into linear light."""

from __future__ import annotations

import base64
import contextlib
import io
import re
import struct
from pathlib import Path

import numpy as np
import rawpy
from PIL import ExifTags, Image, ImageOps

from . import develop
from . import model as m
from .errors import ImagoError

EXTENSIONS = {
    ".3fr", ".arw", ".cr2", ".cr3", ".crw", ".dcr", ".dng", ".erf", ".fff", ".iiq", ".kdc", ".mef", ".mos", ".mrw",
    ".nef", ".nrw", ".orf", ".pef", ".raf", ".raw", ".rw2", ".rwl", ".sr2", ".srf", ".srw", ".x3f",
}  # fmt: skip
SRGB_TO_XYZ = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
Tag = ExifTags.Base
IFD = ExifTags.IFD
KEPT_DETAIL = (
    Tag.DateTimeOriginal, Tag.DateTimeDigitized, Tag.OffsetTimeOriginal, Tag.SubsecTimeOriginal,
    Tag.ExposureTime, Tag.FNumber, Tag.ExposureProgram, Tag.ISOSpeedRatings, Tag.ExposureBiasValue,
    Tag.MeteringMode, Tag.FocalLength, Tag.FocalLengthIn35mmFilm, Tag.LensMake, Tag.LensModel,
)  # fmt: skip


def is_raw(path: Path) -> bool:
    return path.suffix.lower() in EXTENSIONS


@contextlib.contextmanager
def _opened(path: Path):
    try:
        with rawpy.imread(str(path)) as raw:
            yield raw
    except FileNotFoundError:
        raise ImagoError(f"no file at '{path}'") from None
    except (rawpy.LibRawError, OSError) as e:
        if not path.exists():
            raise ImagoError(f"no file at '{path}'") from None
        reason = e.args[0].decode() if e.args and isinstance(e.args[0], bytes) else e
        raise ImagoError(f"cannot read '{path.name}' as a RAW photo: {reason}") from None


def decode(path: Path) -> np.ndarray:
    """Demosaic to linear Rec. 2020, float32, balanced as shot. 1.0 is where the sensor clips;
    red and blue can go above it, which is the headroom that highlight recovery uses."""
    with _opened(path) as raw:
        size = raw.sizes
        if size.width * size.height > m.MAX_PIXELS:
            raise ImagoError(f"this RAW photo is over the {m.MAX_PIXELS // 10**6} MP limit")
        wb = _as_shot(raw)
        pixels = raw.postprocess(
            gamma=(1, 1),
            no_auto_bright=True,
            output_bps=16,
            user_wb=wb,
            output_color=rawpy.ColorSpace.Rec2020,
            highlight_mode=rawpy.HighlightMode.Blend,
            user_sat=_clip_level(raw) - round(np.mean(raw.black_level_per_channel)),
            adjust_maximum_thr=0,
        )
    used = [v for v in wb if v > 0]
    # With highlights kept, LibRaw scales the strongest channel to fit, so undo that.
    out = pixels.astype(np.float32)
    out *= max(used) / min(used) / 65535
    return out


def _clip_level(raw) -> int:
    """The sensor value where white clips. Canon bodies move it with the ISO, well below what the format can hold,
    and assuming too high a level turns blown skies pink."""
    limit = int(raw.white_level)
    visible = raw.raw_image_visible
    if visible is None or visible.ndim != 2:
        return limit
    peak = int(visible.max())
    known = [int(v) for v in raw.camera_white_level_per_channel or [] if v > 0]
    if known and max(known) < limit:
        # The file's own figure is where the sensor stops being linear, a little before it clips.
        return min(max(peak, *known), limit)
    piled = np.count_nonzero(visible >= peak - 8)
    return peak if limit * 0.5 < peak < limit and piled > visible.size * 0.0005 else limit


def _as_shot(raw) -> list[float]:
    wb = [float(v) for v in raw.camera_whitebalance]
    if min(wb[:3]) <= 0:
        wb = [float(v) for v in raw.daylight_whitebalance]
    if min(wb[:3]) <= 0:
        return [1.0, 1.0, 1.0, 1.0]
    return [*wb[:3], wb[3] if wb[3] > 0 else wb[1]]


def _kelvin(raw) -> int | None:
    """Color temperature of the light, from the camera's white balance and color matrix (McCamy)."""
    matrix = np.array(raw.rgb_xyz_matrix, float)[:3]
    light = 1 / np.array(_as_shot(raw)[:3])
    if matrix.any():
        xyz = np.linalg.pinv(matrix) @ light
    elif np.array(raw.color_matrix).any():
        # DNG files bring their own matrix, from daylight-balanced sensor color to linear sRGB.
        balanced = light * np.array(raw.daylight_whitebalance[:3], float)
        xyz = SRGB_TO_XYZ @ np.array(raw.color_matrix, float)[:3, :3] @ balanced
    else:
        return None
    x, y = xyz[0] / xyz.sum(), xyz[1] / xyz.sum()
    n = (x - 0.3320) / (0.1858 - y)
    k = 449 * n**3 + 3525 * n**2 + 6823.3 * n + 5520.33
    return round(k / 50) * 50 if 1500 < k < 25000 else None


def full_preview(path: Path) -> Image.Image | None:
    """The camera's own JPEG inside a RAW file, at the size it was stored."""
    with _opened(path) as raw:
        return _thumbnail(raw, None)


def _thumbnail(raw, side: int | None = 600) -> Image.Image | None:
    """The JPEG the camera stored next to the sensor data, upright."""
    try:
        thumb = raw.extract_thumb()
    except rawpy.LibRawError:
        return None
    if thumb.format == rawpy.ThumbFormat.JPEG:
        try:
            image = Image.open(io.BytesIO(thumb.data))
            if side:
                image.draft("RGB", (side, side))  # Often full size, and nobody needs that much here.
            image.load()
        except OSError:
            return None
        return ImageOps.exif_transpose(image)
    if thumb.format == rawpy.ThumbFormat.BITMAP:
        return Image.fromarray(thumb.data)
    return None


def _text(value) -> str:
    return str(value or "").replace("\0", "").strip()


def exif_facts(exif: Image.Exif) -> dict:
    """The camera facts worth showing, from any picture's EXIF."""
    detail = exif.get_ifd(IFD.Exif)
    maker, model = _text(exif.get(Tag.Make)), _text(exif.get(Tag.Model))
    camera = model if model.lower().startswith(maker.lower().split(" ")[0]) else f"{maker} {model}".strip()
    taken = _text(detail.get(Tag.DateTimeOriginal)) or _text(exif.get(Tag.DateTime))
    return {
        "camera": camera,
        "lens": _text(detail.get(Tag.LensModel)),
        "iso": _number(detail.get(Tag.ISOSpeedRatings), int),
        "shutter": _shutter(_number(detail.get(Tag.ExposureTime)) or 0),
        "aperture": _number(detail.get(Tag.FNumber)),
        "focal_length": _number(detail.get(Tag.FocalLength)),
        "taken": re.sub(r"^(\d{4}):(\d\d):", r"\1-\2-", taken) or None,
    }


def _number(value, kind=float):
    try:
        return round(kind(value[0] if isinstance(value, tuple) else value), 2)
    except (TypeError, ValueError, ZeroDivisionError, IndexError):
        return None


def kept_facts(exif: str | None) -> dict:
    """The camera facts stored with a photo that is not a RAW file."""
    if not exif:
        return {}
    kept = Image.Exif()
    kept.load(base64.b64decode(exif))
    return exif_facts(kept)


def exif_to_keep(path: Path, shot: m.Shot | None) -> str | None:
    """When and with what a photo was taken, for its exports. Leaves out where: location is private."""
    kept = Image.Exif()
    try:
        with Image.open(path) as image:
            source = image.getexif()
            detail = source.get_ifd(IFD.Exif)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        source, detail = {}, {}
    if shot and not source.get(Tag.DateTime):
        taken = re.sub(r"^(\d{4})-(\d\d)-", r"\1:\2:", shot.taken or "")
        source = {Tag.Model: shot.camera, Tag.DateTime: taken}
        detail = {Tag.DateTimeOriginal: taken, Tag.LensModel: shot.lens, Tag.ISOSpeedRatings: shot.iso}
    for tag in (Tag.Make, Tag.Model, Tag.DateTime, Tag.Artist, Tag.Copyright):
        if value := source.get(tag):
            kept[tag] = value
    into = kept.get_ifd(IFD.Exif)
    for tag in KEPT_DETAIL:
        if value := detail.get(tag):
            into[tag] = value
    if not kept and not into:
        return None
    try:
        return base64.b64encode(kept.tobytes()).decode()
    except (TypeError, ValueError, struct.error):
        return None  # Odd tags in one file are no reason to refuse the photo.


def _shutter(seconds: float) -> str | None:
    if not seconds or seconds <= 0:
        return None
    return f"1/{round(1 / seconds)}" if seconds < 0.4 else f"{seconds:.3g}s"


def _facts(raw, thumb: Image.Image | None, path: Path) -> dict:
    facts = {"camera": "", "lens": _text(raw.lens.model), "taken": None}
    # Most RAW files are TIFFs at heart, with the camera facts near the start.
    with contextlib.suppress(OSError, ValueError, SyntaxError, struct.error), path.open("rb") as f:
        header = f.read(1 << 20)
        if header[:2] in (b"II", b"MM"):
            exif = Image.Exif()
            exif.load(b"Exif\0\0" + header)
            facts |= {k: v for k, v in exif_facts(exif).items() if v}
    if thumb and not facts["camera"]:
        facts |= {k: v for k, v in exif_facts(thumb.getexif()).items() if v}
    shot = raw.other
    if shot.timestamp:
        facts["taken"] = shot.timestamp.isoformat(sep=" ")
    return facts | {
        "iso": round(shot.iso_speed) or None,
        "shutter": _shutter(shot.shutter_speed),
        "aperture": round(shot.aperture, 1) or None,
        "focal_length": round(shot.focal_length, 1) or None,
    }


def peek(path: Path) -> tuple[dict, Image.Image | None]:
    """Facts and the camera's own preview, without decoding the sensor data."""
    with _opened(path) as raw:
        thumb = _thumbnail(raw)
        size = raw.sizes
        w, h = (size.height, size.width) if size.flip in (5, 6) else (size.width, size.height)
        return {**_facts(raw, thumb, path), "size": [w, h]}, thumb


def describe(path: Path, linear: np.ndarray) -> m.Shot:
    with _opened(path) as raw:
        thumb = _thumbnail(raw)
        shot = m.Shot(**_facts(raw, thumb, path), kelvin=_kelvin(raw), baseline=develop.match_brightness(linear, thumb))
    return shot.model_copy(update={"color": develop.match_color(linear, thumb, shot)})
