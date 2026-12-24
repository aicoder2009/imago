# Imago

Photoshop for AI agents. Imago is a layered image editor that an agent operates through tools instead of a mouse. It runs locally, needs no API key, and works with any client that speaks [MCP](https://modelcontextprotocol.io).

![A photo of a coffee cup, and the poster an agent made from it](docs/coffee.jpg)

The poster on the right is one batch of ten edits: [examples/coffee-poster.json](examples/coffee-poster.json).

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

## Tools

| Tool | What it does |
| --- | --- |
| `create` | Start a project from a picture or an empty canvas |
| `inspect` | List layers, their settings and bounds, and the selection |
| `view` | See the canvas, a zoomed region, single layers, the selection, or then versus now |
| `measure` | Read colors, brightness, clipping and text contrast |
| `edit` | Apply a batch of operations as one undo step |
| `history` | Undo, redo, jump to a step, or name a checkpoint |
| `export` | Write PNG, JPEG, WebP or TIFF |

`edit` accepts these operations:

| Group | Operations |
| --- | --- |
| Create | `add_image` `add_text` `add_shape` `add_fill` `add_adjustment` `paint` |
| Retouch | `heal` `clone` |
| Arrange | `set_layer` `update_content` `transform` `reorder` `duplicate` `delete` `merge` |
| Style | `set_effects` `add_filter` `remove_filter` |
| Mask | `mask` `mask_brush` `remove_mask` |
| Select | `select_shape` `select_color` `select_object` `select_layer` `modify_selection` `deselect` |
| Canvas | `crop` `resize_canvas` `resize_image` `rotate_canvas` |

`imago schema` prints every parameter.

## Command line

The same edits work from a shell:

```sh
uv run imago create poster.imago --image examples/coffee.png
uv run imago edit poster.imago examples/coffee-poster.json
uv run imago export poster.imago poster.png
```

## Good to know

- **Redaction:** a project folder keeps the original pixels under any blur or pixelation. Share the exported file, not the project.
- **Cutting out objects:** `select_object` uses GrabCut, a classic algorithm rather than a neural network. It does well on objects that stand out from their background and struggles with hair and with low contrast.
- **Removing objects:** `clone` and `heal` reuse pixels that are already in the picture. Imago does not generate new content.
- **Limits:** 8 bits per channel, sRGB, up to 50 megapixels. It does not read PSD, HEIC or camera RAW files.
- **HTTP:** `imago serve --http` listens on this computer only and has no authentication.

## Development

```sh
uv run pytest
uv run ruff check .
```

A project is a folder. `states/` holds one immutable JSON file per step, `assets/` holds pixels named by their hash, and `project.json` points at the current step. The code follows the same split: `model.py` describes a document, `ops.py` edits the description, and `render.py` turns it into pixels.

The example photo is from [scikit-image](https://github.com/scikit-image/scikit-image), by Rachel Michetti, released under CC0.
