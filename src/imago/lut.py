"""Look-up tables: finished color looks, as .cube files or Hald pictures."""

from __future__ import annotations

import hashlib
import os
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from .errors import ImagoError

EXTENSIONS = {".cube", ".png", ".tif", ".tiff"}
MAX_FILE = 100_000_000


@dataclass(frozen=True)
class Table:
    """What each color turns into. `values` is (n, 3) for one curve per channel, or (n, n, n, 3) by r, g, b."""

    values: np.ndarray
    low: np.ndarray
    high: np.ndarray


def read(path: Path) -> Table:
    if path.suffix.lower() not in EXTENSIONS:
        raise ImagoError(f"'{path.name}' is not a LUT that Imago can read; use a .cube file or a Hald PNG")
    try:
        if path.stat().st_size > MAX_FILE:
            raise ImagoError(f"'{path.name}' is too large to be a LUT")
        table = _read_cube(path) if path.suffix.lower() == ".cube" else _read_hald(path)
    except FileNotFoundError:
        raise ImagoError(f"no LUT at '{path}'") from None
    except (OSError, ValueError) as e:
        raise ImagoError(f"cannot read the LUT '{path.name}': {e}") from None
    if not np.isfinite(table.values).all() or not (table.high > table.low).all():
        raise ImagoError(f"cannot read the LUT '{path.name}': it holds impossible values")
    return table


def _read_cube(path: Path) -> Table:
    low, high = [0.0] * 3, [1.0] * 3
    kind = size = None
    rows: list[str] = []
    for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        words = line.split("#")[0].split()
        if not words:
            continue
        key = words[0].upper()
        if key in ("LUT_1D_SIZE", "LUT_3D_SIZE"):
            if kind:
                raise ValueError("it combines two tables, which is not supported")
            kind, size = key[4], int(words[1])
        elif key == "DOMAIN_MIN":
            low = [float(v) for v in words[1:4]]
        elif key == "DOMAIN_MAX":
            high = [float(v) for v in words[1:4]]
        elif key in ("LUT_1D_INPUT_RANGE", "LUT_3D_INPUT_RANGE"):
            low, high = [float(words[1])] * 3, [float(words[2])] * 3
        elif key[0] in "0123456789-+.":
            rows.append(" ".join(words))
    if kind is None:
        raise ValueError("it does not say LUT_3D_SIZE or LUT_1D_SIZE")
    if not 2 <= size <= (256 if kind == "3" else 65536):
        raise ValueError(f"a size of {size} is not supported")
    values = np.array(" ".join(rows).split(), np.float32)
    expected = size**3 if kind == "3" else size
    if values.size != expected * 3 or len(low) != 3 or len(high) != 3:
        raise ValueError(f"it should have {expected} colors but has {values.size / 3:g}")
    # Red changes fastest in the file.
    values = values.reshape(size, size, size, 3).transpose(2, 1, 0, 3) if kind == "3" else values.reshape(size, 3)
    return Table(np.ascontiguousarray(values), np.float32(low), np.float32(high))


def _read_hald(path: Path) -> Table:
    with Image.open(path) as image:
        side = image.width
        level = round(side ** (1 / 3))
        if image.height != side or level**3 != side or level < 2:
            raise ValueError("a picture used as a LUT must be a Hald CLUT, such as 512x512")
        deep = image.mode.startswith("I")
    if deep:
        raise ValueError("save the Hald CLUT as an RGB picture")
    with Image.open(path) as image:
        values = np.asarray(image.convert("RGB"), np.float32) / 255
    n = level * level
    values = values.reshape(n, n, n, 3).transpose(2, 1, 0, 3)
    return Table(np.ascontiguousarray(values), np.zeros(3, np.float32), np.ones(3, np.float32))


def save(table: Table, folder: Path) -> str:
    """Keep a LUT inside a project, so that the project does not depend on the file it came from."""
    digest = hashlib.sha256(repr(table.values.shape).encode())
    for part in (table.values, table.low, table.high):
        digest.update(part.tobytes())
    file = folder / f"{digest.hexdigest()}.npz"
    if not file.exists():
        temp = file.with_name(f".{file.stem}.{os.getpid()}.tmp.npz")
        np.savez(temp, values=table.values, low=table.low, high=table.high)
        os.replace(temp, file)
    return file.name


def load(file: Path) -> Table:
    try:
        with np.load(file, allow_pickle=False) as f:
            return Table(f["values"], f["low"], f["high"])
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        raise ImagoError(f"the project is missing a LUT ({file.name[:12]}...)") from None


def apply(rgb: np.ndarray, table: Table, amount: float) -> np.ndarray:
    """Color float32 pixels (h, w, 3) with a table. An amount of 1 is the full look."""
    out = np.empty_like(rgb)
    flat, target = rgb.reshape(-1, 3), out.reshape(-1, 3)
    look = _curves if table.values.ndim == 2 else _cube
    for i in range(0, len(flat), 1 << 14):  # Small enough to stay in the processor's cache.
        part = flat[i : i + (1 << 14)]
        spot = np.clip((part - table.low) / (table.high - table.low), 0, 1)
        target[i : i + (1 << 14)] = part + (look(spot, table.values) - part) * amount
    return out


def _curves(x: np.ndarray, values: np.ndarray) -> np.ndarray:
    grid = np.linspace(0, 1, len(values))
    return np.stack([np.interp(x[:, c], grid, values[:, c]) for c in range(3)], -1).astype(np.float32)


def _cube(x: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Tetrahedral interpolation, which keeps grays clean."""
    n = len(values)
    scaled = np.ascontiguousarray(x.T) * np.float32(n - 1)
    cell = np.minimum(scaled.astype(np.int32), n - 2)
    r, g, b = scaled - cell.astype(np.float32)
    start = (cell[0] * n + cell[1]) * n + cell[2]
    # Walk from the cell's near corner to its far one, along the channel with the largest fraction first.
    red, green, blue = n * n, n, 1
    high, low = np.maximum(np.maximum(r, g), b), np.minimum(np.minimum(r, g), b)
    middle = r + g + b - high - low
    first = np.where(r == high, red, np.where(g == high, green, blue))
    last = np.where(b == low, blue, np.where(g == low, green, red))
    far = start + red + green + blue
    colors = values.reshape(-1, 3)
    out = np.take(colors, start, 0) * (1 - high)[:, None]
    out += np.take(colors, start + first, 0) * (high - middle)[:, None]
    out += np.take(colors, far - last, 0) * (middle - low)[:, None]
    out += np.take(colors, far, 0) * low[:, None]
    return out


def expects_log(table: Table) -> bool:
    """Whether a LUT seems made for flat video footage: it crushes darks and blows out lights in a normal photo."""
    grays = np.float32([[[0.12] * 3, [0.8] * 3]])
    dark, light = apply(grays, table, 1)[0].mean(-1)
    return bool(dark < 0.03 and light > 0.95)
