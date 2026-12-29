"""Projects on disk.

A project is a folder: `states/` holds one immutable JSON file per step, `assets/` holds pixels
named by their hash, and `project.json` says which steps exist and which one is current. Undo only
moves that pointer.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import zipfile
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from pi_heif import register_heif_opener
from PIL import Image, ImageCms, ImageOps
from pydantic import ValidationError

from . import clear, develop, lens, lut, raw
from . import model as m
from .errors import ImagoError
from .render import Renderer

FORMAT = 1
Image.MAX_IMAGE_PIXELS = m.MAX_PIXELS
register_heif_opener()  # iPhone photos


class Workspace:
    """Limits file access to a set of folders."""

    def __init__(self, roots: list[Path]):
        self.roots = [r.expanduser().resolve() for r in roots]

    def resolve(self, path: str) -> Path:
        p = Path(path).expanduser()
        full = (p if p.is_absolute() else self.roots[0] / p).resolve()
        if not any(full.is_relative_to(root) for root in self.roots):
            allowed = ", ".join(map(str, self.roots))
            raise ImagoError(f"'{path}' is outside the folders Imago may use ({allowed})")
        return full


def read_image(path: Path) -> Image.Image:
    """Load a picture upright, in sRGB, as RGBA."""
    try:
        with Image.open(path) as src:
            if src.width * src.height > m.MAX_PIXELS or max(src.size) > m.MAX_SIDE:
                raise ImagoError(
                    f"'{path.name}' is {src.width}x{src.height}, over the {m.MAX_PIXELS // 10**6} MP limit"
                )
            src.load()
            image = ImageOps.exif_transpose(src)
            profile = src.info.get("icc_profile")
    except FileNotFoundError:
        raise ImagoError(f"no file at '{path}'") from None
    except (OSError, Image.DecompressionBombError) as e:
        raise ImagoError(f"cannot read '{path.name}' as an image: {e}") from None
    if image.mode.startswith("I"):  # 16-bit gray
        image = image.convert("I").point(lambda v: v / 257).convert("L")
    alpha = image.convert("RGBA").getchannel("A") if image.has_transparency_data else None
    if profile and image.mode in ("RGB", "RGBA", "RGBX", "CMYK", "L"):
        try:
            source = ImageCms.ImageCmsProfile(io.BytesIO(profile))
            base = image.convert("RGB") if image.mode == "RGBA" else image
            image = ImageCms.profileToProfile(base, source, ImageCms.createProfile("sRGB"), outputMode="RGB")
        except (ImageCms.PyCMSError, OSError):
            pass  # A broken profile should not stop the picture from opening.
    image = image.convert("RGBA")
    if alpha:
        image.putalpha(alpha)
    return image


@dataclass
class Photo:
    """A picture read from a file, on its way into a project."""

    path: Path
    width: int
    height: int
    pixels: Image.Image | None = None
    linear: np.ndarray | None = None
    shot: m.Shot | None = None


def read_photo(path: Path) -> Photo:
    if raw.is_raw(path):
        linear = raw.decode(path)
        return Photo(path, linear.shape[1], linear.shape[0], linear=linear, shot=raw.describe(path, linear))
    pixels = read_image(path)
    return Photo(path, pixels.width, pixels.height, pixels=pixels)


def store_photo(project: Path, photo: Photo) -> m.Raster:
    """Copy a photo into a project. RAW files are kept byte for byte."""
    size = {"width": photo.width, "height": photo.height, "exif": raw.exif_to_keep(photo.path, photo.shot)}
    if photo.pixels:
        return m.Raster(asset=write_asset(project, photo.pixels), **size)
    with photo.path.open("rb") as f:
        name = f"{hashlib.file_digest(f, 'sha256').hexdigest()}.raw"
    file = project / "assets" / name
    if not file.exists():
        temp = file.with_name(f".{name}.{os.getpid()}.tmp")
        shutil.copyfile(photo.path, temp)
        os.replace(temp, file)
    return m.Raster(asset=name, raw=photo.shot, develop=develop.raw_defaults(photo.shot.iso), **size)


def add_layers(project: Path, state: m.State, layers: list[dict]) -> None:
    """Turn the layers of a Photoshop file into layers of a state."""
    for spec in layers:
        image = spec["image"]
        content = m.Raster(asset=write_asset(project, image), width=image.width, height=image.height)
        state.layers.append(
            m.Layer(
                id=f"L{state.next_id}",
                name=spec["name"] or f"layer {state.next_id}",
                content=content,
                matrix=[1.0, 0.0, spec["left"], 0.0, 1.0, spec["top"], 0.0, 0.0, 1.0],
                mask=write_asset(project, spec["mask"]) if spec["mask"] else None,
                **{k: spec[k] for k in ("opacity", "blend", "visible", "clip")},
            )
        )
        state.next_id += 1


def _write(path: Path, data: str) -> None:
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.write_text(data, encoding="utf-8")
    os.replace(temp, path)


def write_asset(project: Path, image: Image.Image) -> str:
    digest = hashlib.sha256(f"{image.mode}{image.size}".encode() + image.tobytes()).hexdigest()
    file = project / "assets" / f"{digest}.png"
    if not file.exists():
        temp = file.with_name(f".{digest}.{os.getpid()}.tmp")
        image.save(temp, "PNG", compress_level=1)
        os.replace(temp, file)
    return file.name


def _brightness(content: m.Raster) -> float:
    return 2.0 ** (content.raw.baseline if content.raw else 0)


class Project:
    def __init__(self, path: Path):
        self.path = path
        self._assets: OrderedDict[str, Image.Image] = OrderedDict()
        self._linear: OrderedDict[str, np.ndarray] = OrderedDict()
        self.renderer = Renderer(self.asset, self.light, self.lut)
        self.reload()

    @classmethod
    def create(
        cls, path: Path, state: m.State, label: str, photo: Photo | None = None, layers: list[dict] | None = None
    ) -> Project:
        """Start a project, optionally with a picture as its first layer."""
        for sub in ("states", "assets"):
            (path / sub).mkdir(parents=True, exist_ok=True)
        if photo:
            state.layers.append(m.Layer(id="L1", name="photo", content=store_photo(path, photo)))
            state.next_id = 2
        if layers:
            add_layers(path, state, layers)
        _write(path / "states/1.json", state.model_dump_json())
        index = {"format": FORMAT, "cursor": 0, "next_step": 2, "steps": [{"step": 1, "label": label}]}
        _write(path / "project.json", json.dumps(index, indent=1))
        project = cls(path)
        if photo and photo.linear is not None:
            project._keep_linear(state.layers[0].content.asset, photo.linear)
        return project

    def add_photo(self, photo: Photo) -> m.Raster:
        content = store_photo(self.path, photo)
        if photo.linear is not None:
            self._keep_linear(content.asset, photo.linear)
        return content

    def reload(self) -> None:
        """Pick up steps written by another process."""
        try:
            index = json.loads((self.path / "project.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ImagoError(f"no Imago project at '{self.path}'. Start one with create.") from None
        except ValueError:
            raise ImagoError(f"'{self.path}/project.json' is damaged") from None
        if index.get("format") != FORMAT:
            raise ImagoError(f"project format {index.get('format')} is not supported by this version of Imago")
        self.index = index

    # Assets

    def put(self, image: Image.Image) -> str:
        name = write_asset(self.path, image)
        self._remember(name, image)
        return name

    def asset(self, name: str) -> Image.Image:
        if name not in self._assets:
            try:
                with Image.open(self.path / "assets" / name) as f:
                    f.load()
                    self._remember(name, f.copy())
            except OSError:
                raise ImagoError(f"the project is missing pixel data ({name[:12]}...)") from None
        self._assets.move_to_end(name)
        return self._assets[name]

    def linear(self, name: str) -> np.ndarray:
        """A stored photo as linear light: decoded from RAW, or converted from finished pixels."""
        if name not in self._linear:
            if name.endswith(".raw"):
                self._keep_linear(name, raw.decode(self.path / "assets" / name))
            else:
                self._keep_linear(name, develop.from_srgb(self.asset(name)))
        self._linear.move_to_end(name)
        return self._linear[name]

    def light(self, content: m.Raster) -> np.ndarray:
        """A photo as linear light, with clearing and lens corrections if someone asked for those."""
        if content.lens is None:
            return self._cleared(content)
        clearing = content.clear.model_dump_json() if content.clear else ""
        key = f"{content.asset} {clearing} {content.lens.model_dump_json()}"
        if key not in self._linear:
            self._keep_linear(key, lens.correct(self._cleared(content), content.lens))
        self._linear.move_to_end(key)
        return self._linear[key]

    def _cleared(self, content: m.Raster) -> np.ndarray:
        c = content.clear
        if c is None:
            return self.linear(content.asset)
        key = f"{content.asset} {c.change} {c.amount}"
        if key not in self._linear:
            try:
                with np.load(self.path / "assets" / c.change, allow_pickle=False) as f:
                    change, gain = f["change"], float(f["gain"]) if "gain" in f else _brightness(content)
            except (OSError, ValueError, KeyError, zipfile.BadZipFile):
                raise ImagoError("the project is missing what the clear op found; run it again") from None
            self._keep_linear(key, clear.apply(self.linear(content.asset), change, gain, c.amount / 100))
        self._linear.move_to_end(key)
        return self._linear[key]

    def find_blur(self, content: m.Raster, size: int) -> str:
        """Work out how to clear up a photo and store that. Takes several minutes."""
        linear = self.linear(content.asset)
        # Bright enough to see well, but not so bright that detail in the highlights of a RAW file clips.
        brightest = max(float(np.percentile(linear[::4, ::4], 99.9)), 1e-3)
        gain = min(_brightness(content), 1 / brightest)
        change = clear.difference(linear, gain, size)
        name = f"{hashlib.sha256(repr(change.shape).encode() + change.tobytes()).hexdigest()}.npz"
        file = self.path / "assets" / name
        temp = file.with_name(f".{file.stem}.{os.getpid()}.tmp.npz")
        np.savez_compressed(temp, change=change, gain=gain)
        os.replace(temp, file)
        return name

    def lut(self, name: str) -> lut.Table:
        return lut.load(self.path / "assets" / name)

    def put_lut(self, table: lut.Table) -> str:
        return lut.save(table, self.path / "assets")

    def _keep_linear(self, name: str, pixels: np.ndarray) -> None:
        # These are the largest things in memory, about 12 bytes per pixel.
        self._linear[name] = pixels
        while len(self._linear) > 1 and sum(p.size for p in self._linear.values()) > 100_000_000:
            self._linear.popitem(last=False)

    def _remember(self, name: str, image: Image.Image) -> None:
        self._assets[name] = image
        while len(self._assets) > 12:
            self._assets.popitem(last=False)

    # History

    @property
    def steps(self) -> list[dict]:
        return self.index["steps"]

    @property
    def current(self) -> dict:
        return self.steps[self.index["cursor"]]

    @property
    def state(self) -> m.State:
        return self.state_at(self.current["step"])

    def state_at(self, step: int) -> m.State:
        try:
            return m.State.model_validate_json((self.path / f"states/{int(step)}.json").read_text(encoding="utf-8"))
        except (OSError, ValidationError):
            raise ImagoError(f"step {step} cannot be read") from None

    def find_step(self, ref: int | str) -> int:
        """Look up a step by number or checkpoint name. Returns its index in the list."""
        for i, s in reversed(list(enumerate(self.steps))):
            if s.get("checkpoint") == ref or str(s["step"]) == str(ref):
                return i
        names = [s["checkpoint"] for s in self.steps if s.get("checkpoint")]
        numbers = f"{self.steps[0]['step']} to {self.steps[-1]['step']}"
        raise ImagoError(f"no step or checkpoint '{ref}'. Steps: {numbers}. Checkpoints: {names or 'none'}.")

    def commit(self, state: m.State, label: str) -> int:
        loaded = self.index
        self.reload()
        if self.index != loaded:
            raise ImagoError("someone else changed this project in the meantime; inspect it, then retry")
        step, cursor = self.index["next_step"], self.index["cursor"]
        _write(self.path / f"states/{step}.json", state.model_dump_json())
        dropped = self.steps[cursor + 1 :]
        steps = [*self.steps[: cursor + 1], {"step": step, "label": label}]
        self._save({**self.index, "cursor": len(steps) - 1, "next_step": step + 1, "steps": steps})
        for s in dropped:
            (self.path / f"states/{s['step']}.json").unlink(missing_ok=True)
        return step

    def move_to(self, index: int) -> None:
        if not 0 <= index < len(self.steps):
            raise ImagoError("nothing to undo" if index < 0 else "nothing to redo")
        self._save({**self.index, "cursor": index})

    def checkpoint(self, name: str) -> None:
        if not re.search(r"\D", name):
            raise ImagoError("a checkpoint name needs at least one character that is not a digit")
        steps = [{k: v for k, v in s.items() if (k, v) != ("checkpoint", name)} for s in self.steps]
        steps[self.index["cursor"]]["checkpoint"] = name
        self._save({**self.index, "steps": steps})

    def _save(self, index: dict) -> None:
        _write(self.path / "project.json", json.dumps(index, indent=1))
        self.index = index

    def render(self, state: m.State | None = None) -> Image.Image:
        return self.renderer.composite(state or self.state)
