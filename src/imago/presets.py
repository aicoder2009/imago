"""Read Lightroom develop presets and sidecar files (.xmp) into Imago's develop settings."""

from __future__ import annotations

import re
from pathlib import Path
from xml.etree import ElementTree

from .errors import ImagoError

CRS = "{http://ns.adobe.com/camera-raw-settings/1.0/}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
LIMIT = 2_000_000

# Lightroom name: (Imago name, lowest, highest)
SLIDERS = {
    "Exposure2012": ("exposure", -5, 5),
    "Contrast2012": ("contrast", -100, 100),
    "Highlights2012": ("highlights", -100, 100),
    "Shadows2012": ("shadows", -100, 100),
    "Whites2012": ("whites", -100, 100),
    "Blacks2012": ("blacks", -100, 100),
    "Texture": ("texture", -100, 100),
    "Clarity2012": ("clarity", -100, 100),
    "Dehaze": ("dehaze", -100, 100),
    "Vibrance": ("vibrance", -100, 100),
    "Saturation": ("saturation", -100, 100),
    "Sharpness": ("sharpening", 0, 150),
    "LuminanceSmoothing": ("noise_reduction", 0, 100),
    "ColorNoiseReduction": ("color_noise", 0, 100),
    "PostCropVignetteAmount": ("vignette", -100, 100),
}
HUES = ["Red", "Orange", "Yellow", "Green", "Aqua", "Blue", "Purple", "Magenta"]
# Settings with no equal here, reported when a preset uses them.
MISSING = {
    "GrainAmount": "grain",
    "ParametricShadows": "parametric curve",
    "ParametricDarks": "parametric curve",
    "ParametricLights": "parametric curve",
    "ParametricHighlights": "parametric curve",
    "RedHue": "calibration",
    "RedSaturation": "calibration",
    "GreenHue": "calibration",
    "GreenSaturation": "calibration",
    "BlueHue": "calibration",
    "BlueSaturation": "calibration",
    "ShadowTint": "calibration",
    "PerspectiveVertical": "perspective (use the upright op)",
    "PerspectiveHorizontal": "perspective (use the upright op)",
    "ColorGradeGlobalSat": "global color grade",
    "ColorGradeShadowLum": "color grade luminance",
    "ColorGradeMidtoneLum": "color grade luminance",
    "ColorGradeHighlightLum": "color grade luminance",
}


def load(path: Path) -> dict:
    """{"settings", "kelvin", "offset", "skipped"}. Only what the file sets is returned.

    `kelvin` is the white balance a preset asks of RAW files, `offset` the temperature and tint shift it asks
    of everything else.
    """
    try:
        data = path.read_bytes()
    except OSError as e:
        raise ImagoError(f"cannot read preset '{path.name}': {e.strerror or e}") from None
    # A preset never declares a document type, and declaring one is how XML is made to expand without end.
    if len(data) > LIMIT or b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ImagoError(f"'{path.name}' is not a Lightroom preset")
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError:
        raise ImagoError(f"'{path.name}' is not a Lightroom .xmp preset") from None
    values, lists = {}, {}
    for node in root.iter(f"{RDF}Description"):
        values |= {k.removeprefix(CRS): v for k, v in node.attrib.items() if k.startswith(CRS)}
        for child in node:
            if not child.tag.startswith(CRS):
                continue
            name = child.tag.removeprefix(CRS)
            if items := child.findall(f"{RDF}Seq/{RDF}li"):
                lists[name] = [x.text or "" for x in items]
            elif child.text and child.text.strip():
                values[name] = child.text.strip()
    if not values and not lists:
        raise ImagoError(f"'{path.name}' holds no Lightroom develop settings")

    def number(name: str) -> float | None:
        try:
            return float(values[name])
        except (KeyError, ValueError):
            return None

    settings: dict = {}
    for theirs, (ours, low, high) in SLIDERS.items():
        if (v := number(theirs)) is not None:
            settings[ours] = min(max(v, low), high)
    if values.get("ConvertToGrayscale", "").lower() == "true":
        settings["black_white"] = True
    mix = {}
    for hue in HUES:
        shift = {}
        for theirs, ours in (("Hue", "hue"), ("Saturation", "saturation"), ("Luminance", "luminance")):
            if v := number(f"{theirs}Adjustment{hue}"):
                shift[ours] = min(max(v, -100), 100)
        if shift:
            mix[hue.lower()] = shift
    if mix:
        settings["color_mix"] = mix
    grading = {}
    for area, hue, saturation in (
        ("shadows", "SplitToningShadowHue", "SplitToningShadowSaturation"),
        ("midtones", "ColorGradeMidtoneHue", "ColorGradeMidtoneSat"),
        ("highlights", "SplitToningHighlightHue", "SplitToningHighlightSaturation"),
    ):
        if v := number(saturation):
            grading[area] = {"hue": (number(hue) or 0) % 360, "saturation": min(max(v, 0), 100)}
    if grading:
        settings["grading"] = grading
    skipped = {label for name, label in MISSING.items() if number(name)}
    if curve := _points(lists.get("ToneCurvePV2012", [])):
        settings["curve"] = curve
    for channel in ("Red", "Green", "Blue"):
        if _points(lists.get(f"ToneCurvePV2012{channel}", [])):
            skipped.add("per channel tone curves")
    if any(name.endswith("BasedCorrections") for name in lists):
        skipped.add("masks and local corrections")
    offset = {}
    for theirs, ours in (("IncrementalTemperature", "temperature"), ("IncrementalTint", "tint")):
        if (v := number(theirs)) is not None:
            offset[ours] = min(max(v, -100), 100)
    kelvin = number("Temperature")
    if kelvin is not None:
        kelvin = min(max(kelvin, 2000), 15000)
    return {"settings": settings, "kelvin": kelvin, "offset": offset, "skipped": sorted(skipped)}


def _points(items: list[str]) -> list[list[int]] | None:
    """A tone curve's points, or None when there is none or it is a straight line."""
    points: dict[int, int] = {}
    for item in items:
        if found := re.fullmatch(r"\s*(\d+)\s*,\s*(\d+)\s*", item):
            points[min(int(found[1]), 255)] = min(int(found[2]), 255)
    if len(points) < 2 or all(a == b for a, b in points.items()):
        return None
    return [[a, b] for a, b in sorted(points.items())]
