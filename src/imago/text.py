"""Fonts and text layout."""

from __future__ import annotations

import difflib
import os
import re
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import model as m
from .errors import ImagoError

Box = tuple[float, float, float, float]


def _font_dirs() -> list[Path]:
    home = Path.home()
    if sys.platform == "darwin":
        return [Path("/System/Library/Fonts"), Path("/Library/Fonts"), home / "Library/Fonts"]
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA", home)) / "Microsoft/Windows/Fonts"
        return [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts", local]
    return [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), home / ".fonts", home / ".local/share/fonts"]


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


@lru_cache(1)
def installed_fonts() -> dict[str, tuple[str, str, int]]:
    """Normalized 'family style' -> (display name, file, index inside the file)."""
    found: dict[str, tuple[str, str, int]] = {}
    for root in _font_dirs():
        for path in sorted(root.rglob("*")) if root.is_dir() else []:
            if path.suffix.lower() not in {".ttf", ".otf", ".ttc"}:
                continue
            for index in range(64 if path.suffix.lower() == ".ttc" else 1):
                try:
                    family, style = ImageFont.truetype(str(path), 10, index=index).getname()
                except (OSError, ValueError):
                    break
                display = f"{family} {style or 'Regular'}"
                found.setdefault(_key(display), (display, str(path), index))
    return found


def is_font_file(name: str) -> bool:
    return name.lower().endswith((".ttf", ".otf", ".ttc"))


def load_font(name: str | None, size: float):
    if name is None:
        return ImageFont.load_default(size)
    if is_font_file(name):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            raise ImagoError(f"cannot read font file '{name}'") from None
    fonts, key = installed_fonts(), _key(name)
    for candidate in (key, key + "regular", key + "book", key + "roman", key + "medium"):
        if candidate in fonts:
            _, path, index = fonts[candidate]
            return ImageFont.truetype(path, size, index=index)
    near = difflib.get_close_matches(key, fonts, 6, 0.5) or list(fonts)[:6]
    names = ", ".join(fonts[k][0] for k in near) or "none are installed"
    raise ImagoError(f"no installed font '{name}'. Closest: {names}. Leave font out for the built-in sans serif.")


def missing_glyphs(t: m.Text) -> str:
    """Characters the font draws as an empty box."""
    font = load_font(t.font, 32)

    def drawn(ch: str) -> tuple:
        mask = font.getmask(ch)
        return mask.size, bytes(mask)

    unknown = drawn("\U0010fffe")
    return "".join(sorted({c for c in t.text if not c.isspace() and c.isprintable() and drawn(c) == unknown}))


def _wrap(text: str, font, width: float | None) -> list[str]:
    lines: list[str] = []
    for paragraph in text.split("\n"):
        if width is None:
            lines.append(paragraph)
            continue
        line = ""
        for word in paragraph.split(" "):
            trial = f"{line} {word}" if line else word
            if line and font.getlength(trial) > width:
                lines.append(line)
                line = word
            else:
                line = trial
            while font.getlength(line) > width and len(line) > 1:
                cut = len(line) - 1
                while cut > 1 and font.getlength(line[:cut]) > width:
                    cut -= 1
                lines.append(line[:cut])
                line = line[cut:]
        lines.append(line)
    return lines


def draw_text(t: m.Text, scale: float) -> tuple[Image.Image, float, float]:
    """Render text at a scale. Returns the image and where its top-left sits, in scaled px from the anchor."""
    font = load_font(t.font, max(1.0, t.size * scale))
    lines = _wrap(t.text, font, t.max_width * scale if t.max_width else None)
    widths = [font.getlength(line) for line in lines]
    block_w = t.max_width * scale if t.max_width else max(widths)
    step = t.size * scale * t.line_height
    cap = -font.getbbox("H", anchor="ls")[1]
    block_h = cap + step * (len(lines) - 1)

    left = 0.0 if "left" in t.anchor else block_w if "right" in t.anchor else block_w / 2
    top = 0.0 if "top" in t.anchor else block_h if "bottom" in t.anchor else block_h / 2
    slack = {"left": 0.0, "center": 0.5, "right": 1.0}[t.align]
    placed = [
        ((block_w - w) * slack - left, cap + i * step - top, line)
        for i, (w, line) in enumerate(zip(widths, lines, strict=True))
    ]
    boxes = [
        (x + b[0], y + b[1], x + b[2], y + b[3])
        for x, y, line in placed
        if line.strip()
        for b in [font.getbbox(line, anchor="ls")]
    ]
    if not boxes:
        raise ImagoError("text has nothing visible to draw")
    b = np.array(boxes)
    x0, y0 = np.floor(b[:, :2].min(0)) - 2
    x1, y1 = np.ceil(b[:, 2:].max(0)) + 2
    if (x1 - x0) * (y1 - y0) > 2 * m.MAX_PIXELS:
        raise ImagoError("this text would render far larger than any canvas; lower its size or scale")
    mask = Image.new("L", (int(x1 - x0), int(y1 - y0)), 0)
    draw = ImageDraw.Draw(mask)
    for x, y, line in placed:
        draw.text((x - x0, y - y0), line, fill=255, font=font, anchor="ls")
    r, g, bl, alpha = m.rgba(t.color)
    image = Image.new("RGBA", mask.size, (r, g, bl, 0))
    image.putalpha(mask.point(lambda v: round(v * alpha / 255)))
    return image, float(x0), float(y0)
