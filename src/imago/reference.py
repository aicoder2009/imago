"""A short text reference for ops, made from their schema so that it cannot drift from the code."""

from __future__ import annotations

import json
from difflib import get_close_matches
from functools import cache

from .errors import ImagoError
from .ops import OPS

GROUPS = {
    "Develop": ("develop", "clear", "lens", "develop_local", "remove_local"),
    "Select": (
        "select_subject", "select_object", "select_brush", "select_tones", "select_color", "select_gradient",
        "select_shape", "select_layer", "modify_selection", "deselect",
    ),
    "Canvas": ("crop", "straighten", "upright", "rotate_canvas", "resize_image", "resize_canvas"),
    "Retouch": ("remove", "heal", "clone"),
    "Create": ("add_image", "add_text", "add_shape", "add_fill", "add_adjustment", "paint"),
    "Arrange": ("set_layer", "update_content", "transform", "reorder", "duplicate", "delete", "merge"),
    "Style": ("set_effects", "add_filter", "remove_filter"),
    "Mask": ("mask", "mask_brush", "remove_mask"),
}  # fmt: skip


@cache
def _schema() -> tuple[dict, dict]:
    schema = OPS.json_schema()
    return schema["$defs"], schema["items"]["discriminator"]["mapping"]


def overview() -> str:
    defs, mapping = _schema()
    lines = ["Ops by group. `imago ops NAME...` lists the parameters."]
    for group, names in GROUPS.items():
        lines += ["", group]
        for name in names:
            about = _line(defs[mapping[name].rsplit("/", 1)[1]].get("description", ""))
            first = about.split(". ")[0].split(": ")[0].rstrip(".")
            lines.append(f"  {name:<17} {first}")
    return "\n".join(lines)


def details(names: list[str]) -> str:
    defs, mapping = _schema()
    out = []
    for name in names:
        if name not in mapping:
            close = get_close_matches(name, mapping, 1)
            raise ImagoError(f"no op '{name}'" + (f"; did you mean '{close[0]}'?" if close else "; see `imago ops`"))
        op = defs[mapping[name].rsplit("/", 1)[1]]
        out.append("\n".join([f"{name}: {_line(op.get('description', ''))}", *_fields(op, 1)]))
    return "\n\n".join(out)


def _line(text: str) -> str:
    return " ".join(text.split())


def _fields(model: dict, depth: int) -> list[str]:
    lines = []
    needed = model.get("required", [])
    for name, spec in model.get("properties", {}).items():
        if name == "op":
            continue
        kind, nested = _kind(spec)
        notes = ["required"] if name in needed else []
        default = spec.get("default")
        if name not in needed and default not in (None, [], {}):
            notes.append(f"default {json.dumps(default)}")
        text = "  " * depth + f"{name}: {kind}" + (f" ({', '.join(notes)})" if notes else "")
        about = _line(spec.get("description", ""))
        lines.append(text + (f" - {about}" if about else ""))
        for title, inner in nested:
            if title:
                lines.append("  " * (depth + 1) + title)
            lines += _fields(inner, depth + (2 if title else 1))
    return lines


def _kind(spec: dict) -> tuple[str, list[tuple[str, dict]]]:
    """How to write a value, and the object types inside it."""
    if "$ref" in spec:
        target = _schema()[0][spec["$ref"].rsplit("/", 1)[1]]
        if "properties" in target:
            return "object", [("", target)]
        return _kind(target)
    if "const" in spec:
        return json.dumps(spec["const"]), []
    if "enum" in spec:
        return " | ".join(json.dumps(v) for v in spec["enum"]), []
    choices = [s for s in spec.get("anyOf", spec.get("oneOf", [])) if s.get("type") != "null"]
    if len(choices) == 1:
        return _kind(choices[0])
    if "oneOf" in spec:
        defs = _schema()[0]
        return "object, one of:", [
            (_variant(d), _plain(d)) for d in (defs[c["$ref"].rsplit("/", 1)[1]] for c in choices)
        ]
    if choices:
        parts = [_kind(c) for c in choices]
        return " or ".join(p[0] for p in parts), [n for p in parts for n in p[1]]
    kind = spec.get("type", "any")
    if kind == "array":
        inner, nested = _kind(spec.get("items", {}))
        size = spec.get("minItems") if spec.get("minItems") == spec.get("maxItems") else None
        return (f"[{', '.join([inner] * size)}]" if size and size <= 4 else f"list of {inner}"), nested
    if kind == "object" and isinstance(spec.get("additionalProperties"), dict):
        inner, nested = _kind(spec["additionalProperties"])
        keys = " | ".join(spec.get("propertyNames", {}).get("enum", [])) or "name"
        return f"object of {{{keys}: {inner}}}", nested
    if kind in ("number", "integer"):
        low, high = (
            spec.get(k, spec.get(x)) for k, x in (("minimum", "exclusiveMinimum"), ("maximum", "exclusiveMaximum"))
        )
        if low is not None and high is not None:
            return f"{kind} {low:g}..{high:g}", []
        if low is not None:
            return f"{kind} {'>' if 'exclusiveMinimum' in spec else '>='} {low:g}", []
    return kind, []


def _variant(model: dict) -> str:
    name = json.dumps(model["properties"]["type"].get("const"))
    about = _line(model.get("description", ""))
    return f"type {name}" + (f" - {about}" if about else "")


def _plain(model: dict) -> dict:
    return {**model, "properties": {k: v for k, v in model["properties"].items() if k != "type"}}
