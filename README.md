# Imago

Lightroom and Photoshop for AI agents. Imago develops RAW, JPEG and PNG photos and composes layered images, operated through tools instead of a mouse. It runs locally, needs no API key, and works with any client that speaks [MCP](https://modelcontextprotocol.io).

![An aurora as the camera's own JPEG shows it, and developed from the RAW file by an agent](docs/aurora.jpg)

Left: the JPEG the camera made. Right: the same RAW file, developed with [examples/aurora.json](examples/aurora.json).

![A photo of a coffee cup, and the poster an agent made from it](docs/coffee.jpg)

The poster is one batch of ten edits: [examples/coffee-poster.json](examples/coffee-poster.json).

## Why an agent needs its own editor

- **It can see its work.** Every edit returns a preview. `view` zooms in, overlays a coordinate grid, shows the selection, or compares two points in history.
- **It gets facts as well as pictures.** Each edit reports which area changed and warns about text that runs off the canvas, missing glyphs, or edits that had no visible effect. `measure` returns exact colors, clipping and text contrast.
- **It can change its mind.** Imported pixels are never modified. Everything is a layer, mask or filter, and every step can be undone, even in a later session.
- **Mistakes are cheap.** A batch applies completely or not at all, a misspelled parameter is an error, and error messages say what to do next.

## Install

You need [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer.

```sh
git clone https://github.com/aicoder2009/imago
cd imago
uv sync
```

Claude Code:

```sh
claude mcp add imago -- uv run --project /path/to/imago imago --root ~/Pictures serve
```

Other MCP clients:

```json
{
  "mcpServers": {
    "imago": {
      "command": "uv",
      "args": ["run", "--project", "/path/to/imago", "imago", "--root", "/path/to/pictures", "serve"]
    }
  }
}
```

`--root` is the folder Imago may read and write. Repeat it to allow more than one. Without it, Imago uses the folder it was started in.

## Developing photos

The `develop` operation works like Lightroom's Develop panel, on RAW files and on JPEG, PNG, WebP and TIFF:

- **Light:** exposure, contrast, highlights, shadows, whites, blacks, tone curve, or `auto` for a starting point
- **White balance:** temperature and tint, Kelvin for RAW files, or a point in the photo that should be gray
- **Color:** vibrance, saturation, eight color ranges, color grading, black and white
- **Detail:** texture, clarity, dehaze, sharpening, noise reduction, vignette
- **Part of a photo:** select a subject, a sky, a color or a brightness range, then use `develop_local`

RAW files are read at the sensor's full depth in linear light, so highlights that look white in the camera's JPEG can often be brought back. The settings are stored next to the untouched RAW data and can be changed at any time.

For a whole shoot, `browse` shows a contact sheet of a folder. Finish one photo, then `batch` gives the same look to the others:

```sh
uv run imago batch 'shoot/*.CR3' --look-from best.imago --output finished
```

## Tools

| Tool | What it does |
| --- | --- |
| `browse` | See the photos in a folder, with camera, lens and exposure |
| `create` | Start a project from a photo or an empty canvas |
| `inspect` | List layers, their settings and bounds, and the selection |
| `view` | See the canvas, a zoomed region, single layers, the selection, or then versus now |
| `measure` | Read colors, brightness, clipping and text contrast |
| `edit` | Apply a batch of operations as one undo step |
| `history` | Undo, redo, jump to a step, or name a checkpoint |
| `batch` | Give up to 40 photos the same edits and export them |
| `export` | Write PNG, JPEG, WebP or TIFF, and 16-bit PNG or TIFF for a developed photo |

`edit` accepts these operations:

| Group | Operations |
| --- | --- |
| Develop | `develop` `develop_local` `remove_local` |
| Create | `add_image` `add_text` `add_shape` `add_fill` `add_adjustment` `paint` |
| Retouch | `heal` `clone` |
| Arrange | `set_layer` `update_content` `transform` `reorder` `duplicate` `delete` `merge` |
| Style | `set_effects` `add_filter` `remove_filter` |
| Mask | `mask` `mask_brush` `remove_mask` |
| Select | `select_shape` `select_color` `select_tones` `select_gradient` `select_object` `select_layer` `modify_selection` `deselect` |
| Canvas | `crop` `resize_canvas` `resize_image` `rotate_canvas` `straighten` |

`imago schema` prints every parameter.

## Command line

The same edits work from a shell:

```sh
uv run imago create poster.imago --image examples/coffee.png
uv run imago edit poster.imago examples/coffee-poster.json
uv run imago export poster.imago poster.png
```

## Good to know

- **Redaction:** a project folder keeps the original pixels, or the whole RAW file, under any blur or pixelation. Share the exported file, not the project.
- **Cutting out objects:** `select_object` uses GrabCut, a classic algorithm rather than a neural network. It does well on objects that stand out from their background and struggles with hair and with low contrast.
- **Removing objects:** `clone` and `heal` reuse pixels that are already in the picture. Imago does not generate new content.
- **RAW support:** Imago reads RAW files with [LibRaw](https://www.libraw.org/supported-cameras), which covers most cameras. It has been tested with Canon CR2, Nikon NEF and DNG files. Colors come close to the camera's JPEG but will not match Adobe's profiles, and there are no lens corrections yet.
- **Precision:** developing runs in floating point. Layers, masks and filters are composited at 8 bits per channel, and output is sRGB. JPEG and PNG files are read at 8 bits.
- **Limits:** up to 65 megapixels. It does not read PSD or HEIC files, or Lightroom's XMP settings. Exports do not carry over camera metadata.
- **HTTP:** `imago serve --http` listens on this computer only and has no authentication.

## Development

```sh
uv run pytest
uv run ruff check .
```

A project is a folder. `states/` holds one immutable JSON file per step, `assets/` holds pixels named by their hash, and `project.json` points at the current step. The code follows the same split: `model.py` describes a document, `ops.py` edits the description, and `render.py` turns it into pixels. `raw.py` reads camera files and `develop.py` holds the develop pipeline.

The aurora was photographed from the International Space Station by NASA (ISS030-E-122639, public domain). The RAW file comes from the [rawpy](https://github.com/letmaik/rawpy) test suite. The coffee photo is from [scikit-image](https://github.com/scikit-image/scikit-image), by Rachel Michetti, released under CC0.
