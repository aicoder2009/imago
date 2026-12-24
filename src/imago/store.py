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
from collections import OrderedDict
from pathlib import Path

from PIL import Image, ImageCms, ImageOps
from pydantic import ValidationError

from . import model as m
from .errors import ImagoError
from .render import Renderer

FORMAT = 1
Image.MAX_IMAGE_PIXELS = m.MAX_PIXELS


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


class Project:
    def __init__(self, path: Path):
        self.path = path
        self._assets: OrderedDict[str, Image.Image] = OrderedDict()
        self.renderer = Renderer(self.asset)
        self.reload()

    @classmethod
    def create(cls, path: Path, state: m.State, label: str, picture: Image.Image | None = None) -> Project:
        """Start a project, optionally with a picture as its first layer."""
        for sub in ("states", "assets"):
            (path / sub).mkdir(parents=True, exist_ok=True)
        if picture:
            content = m.Raster(asset=write_asset(path, picture), width=picture.width, height=picture.height)
            state.layers.append(m.Layer(id="L1", name="photo", content=content))
            state.next_id = 2
        _write(path / "states/1.json", state.model_dump_json())
        index = {"format": FORMAT, "cursor": 0, "next_step": 2, "steps": [{"step": 1, "label": label}]}
        _write(path / "project.json", json.dumps(index, indent=1))
        return cls(path)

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
