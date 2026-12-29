"""The neural networks Imago can use. They run on this computer; large ones are downloaded once and checked."""

from __future__ import annotations

import hashlib
import os
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np

from .errors import ImagoError


@dataclass(frozen=True)
class Net:
    file: str
    purpose: str
    megabytes: int
    sha256: str
    url: str


NETS = {
    # NAFNet, trained on photos of motion blur (MIT license), in the file that OpenCV publishes.
    "deblur": Net(
        "nafnet-deblur.onnx",
        "clears photos",
        92,
        "07263f416febecce10193dd648e950b22e397cf521eedab1a114ef77b2bc9587",
        "https://media.githubusercontent.com/media/opencv/opencv_zoo/48b10fa505aeb51fbd127fc60a5c660040e823b7"
        "/models/deblurring_nafnet/deblurring_nafnet_2025may.onnx",
    ),
    # LaMa, which fills holes in pictures (Apache 2.0 license), in the file that OpenCV publishes.
    "inpaint": Net(
        "lama.onnx",
        "removes objects",
        93,
        "7df918ac3921d3daf0aae1d219776cf0dc4e4935f035af81841b40adcf74fdf2",
        "https://media.githubusercontent.com/media/opencv/opencv_zoo/main"
        "/models/inpainting_lama/inpainting_lama_2025jan.onnx",
    ),
    # BiRefNet, which separates the subject from the background (MIT license), in the file that rembg publishes.
    "subject": Net(
        "birefnet-tiny.onnx",
        "finds the subject",
        224,
        "5600024376f572a557870a5eb0afb1e5961636bef4e1e22132025467d0f03333",
        "https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx",
    ),
}


def log(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def _fetch(net: Net) -> Path:
    base = os.environ.get("IMAGO_CACHE") or os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    file = Path(base) / "imago" / net.file
    if file.exists():
        return file
    log(f"downloading the {net.megabytes} MB model that {net.purpose}; this happens once")
    temp = file.with_name(f".{file.name}.{os.getpid()}.tmp")
    digest = hashlib.sha256()
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(net.url, timeout=60) as source, temp.open("wb") as out:
            while block := source.read(1 << 20):
                digest.update(block)
                out.write(block)
        if digest.hexdigest() != net.sha256:
            raise ImagoError("the downloaded model is damaged or not the expected file; try again")
        os.replace(temp, file)
    except OSError as e:
        raise ImagoError(f"cannot download the model that {net.purpose} ({e}). Save {net.url} as '{file}'") from None
    finally:
        temp.unlink(missing_ok=True)
    return file


def load(file: Path) -> Callable[..., np.ndarray]:
    """A network as a function from its inputs, in order, to its first output."""
    try:
        import onnxruntime
    except ImportError:
        raise ImagoError("this needs onnxruntime, which has no version for this computer") from None
    options = onnxruntime.SessionOptions()
    options.log_severity_level = 3
    session = onnxruntime.InferenceSession(str(file), options, providers=["CPUExecutionProvider"])
    names = [x.name for x in session.get_inputs()]
    return lambda *inputs: session.run(None, dict(zip(names, inputs, strict=True)))[0]


@cache
def net(name: str) -> Callable[..., np.ndarray]:
    return load(_fetch(NETS[name]))
