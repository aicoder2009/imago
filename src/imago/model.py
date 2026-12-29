"""The document: plain data that describes an image. Nothing here touches pixels."""

from __future__ import annotations

from typing import Annotated, Literal

from PIL import ImageColor
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

IDENTITY = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
MAX_PIXELS = 65_000_000
MAX_SIDE = 20_000


def _drop_titles(schema: dict) -> None:
    """Agents read these schemas, and generated titles only repeat the field names."""
    schema.pop("title", None)
    for prop in schema.get("properties", {}).values():
        prop.pop("title", None)


class Strict(BaseModel):
    """Unknown fields are errors, so a misspelled parameter never passes silently."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, json_schema_extra=_drop_titles)


def _check_color(value: str) -> str:
    try:
        ImageColor.getcolor(value, "RGBA")
    except ValueError:
        raise ValueError(f"'{value}' is not a color; use #rrggbb, #rrggbbaa or a CSS name") from None
    return value


Color = Annotated[str, AfterValidator(_check_color)]
Point = Annotated[list[float], Field(min_length=2, max_length=2)]
Percent = Annotated[float, Field(ge=-100, le=100)]
Byte = Annotated[int, Field(ge=0, le=255)]
Side = Annotated[int, Field(ge=1, le=MAX_SIDE)]
Asset = Annotated[str, Field(pattern=r"^[0-9a-f]{64}\.png$")]
Source = Annotated[str, Field(pattern=r"^[0-9a-f]{64}\.(png|raw)$")]
Blend = Literal[
    "normal", "multiply", "screen", "overlay", "soft_light", "hard_light", "darken", "lighten",
    "color_dodge", "color_burn", "difference", "add", "color", "luminosity",
    "linear_burn", "linear_light", "vivid_light", "pin_light", "hard_mix", "exclusion", "subtract", "divide",
    "hue", "saturation",
]  # fmt: skip
Anchor = Literal[
    "top_left", "top", "top_right", "left", "center", "right", "bottom_left", "bottom", "bottom_right"
]  # fmt: skip


def rgba(color: str) -> tuple[int, int, int, int]:
    return ImageColor.getcolor(color, "RGBA")


# --- Adjustments: change the colors of everything beneath them -------------------------------


class BrightnessContrast(Strict):
    type: Literal["brightness_contrast"]
    brightness: Percent = 0
    contrast: Percent = 0


class Levels(Strict):
    type: Literal["levels"]
    black: Byte = 0
    white: Byte = 255
    gamma: float = Field(1.0, ge=0.1, le=10, description="above 1 brightens midtones")

    @model_validator(mode="after")
    def _ordered(self):
        if self.black >= self.white:
            raise ValueError("levels: black must be lower than white")
        return self


class Curves(Strict):
    type: Literal["curves"]
    points: list[Annotated[list[Byte], Field(min_length=2, max_length=2)]] = Field(
        min_length=2, description="[input, output] pairs, 0-255"
    )
    channel: Literal["rgb", "red", "green", "blue"] = "rgb"

    @model_validator(mode="after")
    def _distinct(self):
        if len({p[0] for p in self.points}) != len(self.points):
            raise ValueError("curves: each input value may appear once")
        return self


class Exposure(Strict):
    type: Literal["exposure"]
    stops: float = Field(ge=-10, le=10)


class HueSaturation(Strict):
    type: Literal["hue_saturation"]
    hue: float = Field(0, ge=-180, le=180, description="degrees")
    saturation: Percent = 0
    lightness: Percent = 0


class Vibrance(Strict):
    type: Literal["vibrance"]
    amount: Percent


class WhiteBalance(Strict):
    type: Literal["white_balance"]
    temperature: Percent = Field(0, description="positive is warmer")
    tint: Percent = Field(0, description="positive is more magenta, negative more green")


class BlackWhite(Strict):
    type: Literal["black_white"]
    tint: Color | None = Field(None, description="optional tone, e.g. #c8a070 for sepia")


class Invert(Strict):
    type: Literal["invert"]


class Threshold(Strict):
    type: Literal["threshold"]
    level: Byte = 128


class Posterize(Strict):
    type: Literal["posterize"]
    levels: int = Field(4, ge=2, le=64)


Triple = Annotated[list[float], Field(min_length=3, max_length=3)]


class ColorBalance(Strict):
    """Push shadows, midtones and highlights between cyan and red, magenta and green, yellow and blue."""

    type: Literal["color_balance"]
    shadows: Triple = Field([0, 0, 0], description="[cyan-red, magenta-green, yellow-blue], -100..100")
    midtones: Triple = Field([0, 0, 0], description="the same")
    highlights: Triple = Field([0, 0, 0], description="the same")

    @model_validator(mode="after")
    def _bounded(self):
        if any(abs(v) > 100 for row in (self.shadows, self.midtones, self.highlights) for v in row):
            raise ValueError("color_balance: values are -100..100")
        return self


class ChannelMixer(Strict):
    """Make each output color from a mix of the input colors, in percent."""

    type: Literal["channel_mixer"]
    red: Triple = Field([100, 0, 0], description="percent of input [red, green, blue]")
    green: Triple = [0, 100, 0]
    blue: Triple = [0, 0, 100]
    monochrome: bool = Field(False, description="use the red row for all three: black and white with chosen weights")


class GradientMap(Strict):
    """Replace each brightness with a color, for duotones."""

    type: Literal["gradient_map"]
    colors: list[Color] = Field(min_length=2, description="from darkest to lightest")


class PhotoFilter(Strict):
    """A tinted piece of glass in front of the lens."""

    type: Literal["photo_filter"]
    color: Color = "#ec8a00"
    density: float = Field(25, ge=0, le=100)


Adjustment = Annotated[
    BrightnessContrast | Levels | Curves | Exposure | HueSaturation | Vibrance | WhiteBalance
    | BlackWhite | Invert | Threshold | Posterize | ColorBalance | ChannelMixer | GradientMap | PhotoFilter,
    Field(discriminator="type"),
]  # fmt: skip


# --- Filters: change the pixels of one layer -------------------------------------------------


class GaussianBlur(Strict):
    type: Literal["gaussian_blur"]
    radius: float = Field(gt=0, le=1000)


class Sharpen(Strict):
    type: Literal["sharpen"]
    amount: float = Field(80, ge=0, le=500, description="percent")
    radius: float = Field(1.5, gt=0, le=250)


class Pixelate(Strict):
    type: Literal["pixelate"]
    size: float = Field(ge=2, le=2000, description="block size in px")


class Noise(Strict):
    type: Literal["noise"]
    amount: float = Field(10, gt=0, le=100)
    monochrome: bool = True
    seed: int = Field(0, ge=0)


class MotionBlur(Strict):
    type: Literal["motion_blur"]
    length: float = Field(gt=1, le=1000, description="px")
    angle: float = Field(0, description="degrees clockwise from level")


class Median(Strict):
    """Removes specks and smooths, keeping edges."""

    type: Literal["median"]
    radius: int = Field(2, ge=1, le=25)


class HighPass(Strict):
    """Keeps only fine detail, on gray. On a copy with blend overlay it sharpens."""

    type: Literal["high_pass"]
    radius: float = Field(3, gt=0, le=250)


Filter = Annotated[
    GaussianBlur | Sharpen | Pixelate | Noise | MotionBlur | Median | HighPass, Field(discriminator="type")
]


# --- Developing: what Lightroom does to a photo ------------------------------------------------


class LocalSettings(Strict):
    """Settings that work on a whole photo or, as an offset, on part of it."""

    exposure: float = Field(0, ge=-5, le=5, description="stops")
    contrast: Percent = 0
    highlights: Percent = Field(0, description="negative recovers bright areas")
    shadows: Percent = Field(0, description="positive opens dark areas")
    whites: Percent = 0
    blacks: Percent = Field(0, description="negative deepens black")
    temperature: Percent = Field(0, description="offset from the white balance as shot; positive is warmer")
    tint: Percent = Field(0, description="positive is more magenta, negative more green")
    vibrance: Percent = 0
    saturation: Percent = 0
    texture: Percent = Field(0, description="fine detail")
    clarity: Percent = Field(0, description="midtone contrast")
    dehaze: Percent = 0
    sharpening: float = Field(0, ge=-150, le=150)
    noise_reduction: Percent = Field(0, description="smooths grain")


HueName = Literal["red", "orange", "yellow", "green", "aqua", "blue", "purple", "magenta"]


class ColorShift(Strict):
    hue: Percent = Field(0, description="toward the neighboring color; 100 is 30 degrees")
    saturation: Percent = 0
    luminance: Percent = 0


class Tone(Strict):
    hue: float = Field(ge=0, le=360)
    saturation: float = Field(ge=0, le=100)


class Grading(Strict):
    shadows: Tone | None = None
    midtones: Tone | None = None
    highlights: Tone | None = None


class Lut(Strict):
    file: str | None = Field(None, description="path of a .cube file or Hald PNG; omit to keep the current LUT")
    amount: float = Field(100, ge=0, le=100, description="strength of the look")
    name: str | None = Field(None, description="defaults to the file name")


class Develop(LocalSettings):
    color_noise: float = Field(0, ge=0, le=100, description="removes colored speckles")
    vignette: Percent = Field(0, description="negative darkens the corners")
    black_white: bool = False
    curve: list[Annotated[list[Byte], Field(min_length=2, max_length=2)]] | None = Field(
        None, min_length=2, description="tone curve as [input, output] pairs, 0-255"
    )
    color_mix: dict[HueName, ColorShift] = Field({}, description="shift one color range")
    grading: Grading | None = Field(None, description="tint shadows, midtones or highlights")
    lut: Lut | None = Field(None, description="a finished color look, applied after everything else; null removes it")

    @model_validator(mode="after")
    def _distinct(self):
        if self.curve and len({p[0] for p in self.curve}) != len(self.curve):
            raise ValueError("curve: each input value may appear once")
        return self


class LocalAdjustment(Strict):
    id: str
    name: str
    mask: Asset
    settings: LocalSettings


class Shot(Strict):
    """What a RAW file says about itself, and how to start rendering it."""

    camera: str = ""
    lens: str = ""
    iso: int | None = None
    shutter: str | None = None
    aperture: float | None = None
    focal_length: float | None = None
    taken: str | None = None
    kelvin: int | None = None
    baseline: float = Field(0, description="stops that match the brightness of the camera's own JPEG")
    color: float = Field(1, description="color strength that matches the camera's own JPEG")


class LensFix(Strict):
    """What the lens op corrects, before any develop setting."""

    profile: bool = Field(True, description="use the measured profile of this camera and lens")
    vignetting: bool = Field(True, description="with a profile, also lighten the corners, if it measured them")
    distortion: float = Field(0, ge=-100, le=100, description="bend by hand; positive cures bulging lines")
    camera: str = ""
    lens: str = ""
    focal_length: float = 0
    aperture: float = 0


class Clearing(Strict):
    """The stored result of the clear op."""

    change: str = Field(pattern=r"^[0-9a-f]{64}\.npz$")
    size: int
    amount: float


# --- Layer content ---------------------------------------------------------------------------


class Raster(Strict):
    kind: Literal["raster"] = "raster"
    asset: Source
    width: int
    height: int
    raw: Shot | None = None
    exif: str | None = Field(None, description="camera facts that exports carry over, as base64")
    clear: Clearing | None = None
    lens: LensFix | None = None
    develop: Develop = Develop()
    local: list[LocalAdjustment] = []

    @property
    def untouched(self) -> bool:
        return (
            self.raw is None
            and self.clear is None
            and self.lens is None
            and not self.local
            and self.develop == Develop()
        )


class TextFields(Strict):
    text: str = Field(min_length=1, max_length=20_000)
    size: float = Field(48, gt=0, le=5000, description="font size in px")
    color: Color = "#000000"
    font: str | None = Field(None, description="'Family Style' such as 'Inter Bold', or a font file path")
    align: Literal["left", "center", "right"] = "left"
    max_width: float | None = Field(None, gt=0, description="wrap lines at this width in px")
    line_height: float = Field(1.25, gt=0, le=10)
    anchor: Anchor = Field(
        "top_left", description="which point of the text sits at x,y; vertically it spans cap height to last baseline"
    )


class Text(TextFields):
    kind: Literal["text"] = "text"


class Shape(Strict):
    kind: Literal["shape"] = "shape"
    shape: Literal["rect", "ellipse", "polygon", "line"]
    width: float = Field(0, ge=0, le=MAX_SIDE)
    height: float = Field(0, ge=0, le=MAX_SIDE)
    points: list[Point] = []
    fill: Color | None = None
    stroke: Color | None = None
    stroke_width: float = Field(0, ge=0, le=2000)
    radius: float = Field(0, ge=0, description="corner radius, rect only")
    arrow: bool = False


class GradientStop(Strict):
    at: float = Field(ge=0, le=1)
    color: Color


class Gradient(Strict):
    type: Literal["linear", "radial"] = "linear"
    angle: float = Field(90, description="linear only: 0 runs left to right, 90 top to bottom")
    stops: list[GradientStop] = Field(min_length=2)


class Fill(Strict):
    kind: Literal["fill"] = "fill"
    color: Color | None = None
    gradient: Gradient | None = None

    @model_validator(mode="after")
    def _one(self):
        if (self.color is None) == (self.gradient is None):
            raise ValueError("fill: give either color or gradient")
        return self


class AdjustmentContent(Strict):
    kind: Literal["adjustment"] = "adjustment"
    adjustment: Adjustment


Content = Annotated[Raster | Text | Shape | Fill | AdjustmentContent, Field(discriminator="kind")]


class Shadow(Strict):
    color: Color = "#00000080"
    dx: float = 0
    dy: float = 8
    blur: float = Field(12, ge=0, le=1000)


class Outline(Strict):
    color: Color
    width: float = Field(gt=0, le=500)


class LayerFilter(Strict):
    id: str
    filter: Filter
    mask: Asset | None = None


class Layer(Strict):
    id: str
    name: str
    content: Content
    visible: bool = True
    opacity: float = Field(100, ge=0, le=100)
    blend: Blend = "normal"
    clip: bool = False
    matrix: list[float] = Field(default_factory=lambda: list(IDENTITY), min_length=9, max_length=9)
    mask: Asset | None = None
    filters: list[LayerFilter] = []
    shadow: Shadow | None = None
    outline: Outline | None = None


class State(Strict):
    """One immutable step in a project's history. Layers run bottom to top."""

    width: Side
    height: Side
    layers: list[Layer] = []
    selection: Asset | None = None
    next_id: int = 1

    @model_validator(mode="after")
    def _bounded(self):
        if self.width * self.height > MAX_PIXELS:
            raise ValueError(f"canvas {self.width}x{self.height} is over the {MAX_PIXELS // 1_000_000} megapixel limit")
        return self
