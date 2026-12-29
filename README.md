# Imago

Lightroom and Photoshop for AI agents: a command line program, and a skill that teaches an agent how to edit photos with it. It develops RAW, JPEG and PNG files, applies LUTs, clears up blurry photos, removes things, sorts shoots and composes layered images. It runs on your computer and needs no API key.

![An aurora as the camera's own JPEG shows it, and developed from the RAW file by an agent](docs/aurora.jpg)

Left: the JPEG the camera made. Right: the same RAW file, developed with [examples/aurora.json](examples/aurora.json).

![A photo of a coffee cup, and the poster an agent made from it](docs/coffee.jpg)

The poster is one batch of ten edits: [examples/coffee-poster.json](examples/coffee-poster.json).

## Why an agent needs its own editor

- **It can see its work.** Every edit leaves a preview picture to open. `view` zooms in, overlays a coordinate grid, shows the selection, or compares two points in history.
- **It gets facts as well as pictures.** Each edit reports which area changed and warns about text that runs off the canvas, missing glyphs, or edits that had no visible effect. `measure` returns exact colors, clipping and text contrast.
- **It can change its mind.** Imported pixels are never modified. Everything is a layer, mask or filter, and every step can be undone, even in a later session.
- **Mistakes are cheap.** A batch applies completely or not at all, a misspelled parameter is an error, and error messages say what to do next.

## Install

You need [uv](https://docs.astral.sh/uv/getting-started/installation/). Then run:

```sh
uv tool install https://useimago.vercel.app/imago_editor-0.1.1-py3-none-any.whl && imago install-skill
```

The first part installs the `imago` command. The second copies the skill to `~/.claude/skills` for Claude Code and to `~/.agents/skills`, which Codex, Cursor, Gemini CLI and others read. Use `imago install-skill --project` to install it for the current folder only.

Start a new session with your agent and ask in plain words:

> Edit the RAW photos in ~/Pictures/Trip. Make the sky less washed out and keep it natural.

To update later, run the current command from [the install page](https://useimago.vercel.app/install) again.

## Developing photos

The `develop` operation works like Lightroom's Develop panel, on RAW files and on JPEG, HEIC, PNG, WebP and TIFF:

- **Light:** exposure, contrast, highlights, shadows, whites, blacks, tone curve, or `auto` for a starting point
- **White balance:** temperature and tint, Kelvin for RAW files, or a point in the photo that should be gray
- **Color:** vibrance, saturation, eight color ranges, color grading, black and white
- **Detail:** texture, clarity, dehaze, sharpening, noise reduction, vignette
- **LUTs:** `.cube` files and Hald PNGs, at any strength, with `imago luts` to compare several on one sheet
- **Clear:** the `clear` op removes motion blur, soft focus and grain with a neural network that runs on your computer, and reverses camera shake exactly where it can measure it
- **Enlarge:** `imago export --width 7680 --enhance` goes beyond the size of the photo and keeps edges crisp
- **Lens and frame:** lens profiles, automatic straightening, upright buildings, crops by proportion
- **Part of a photo:** select a subject, a sky, a color or a brightness range, then use `develop_local`

RAW files are read at the sensor's full depth in linear light, so highlights that look white in the camera's JPEG can often be brought back. The settings are stored next to the untouched RAW data and can be changed at any time.

For a whole shoot, `browse` shows a contact sheet of a folder. Finish one photo, then `batch` gives the same look to the others:

```sh
imago batch 'shoot/*.CR3' --look-from best.imago --output finished
```

## Commands

| Command | What it does |
| --- | --- |
| `browse` | List the photos in a folder, with camera, lens and exposure, and make a contact sheet |
| `create` | Start a project from a photo or an empty canvas |
| `edit` | Apply a batch of operations as one undo step |
| `view` | Look at the canvas, a zoomed region, single layers, the selection, or then versus now |
| `measure` | Read colors, brightness, clipping and text contrast |
| `luts` | See a photo under several LUTs at once |
| `inspect` | List layers, their settings and bounds, and the selection |
| `history` | Undo, redo, jump to a step, or name a checkpoint |
| `cull` | Mark the soft, badly exposed and repeated photos in a shoot |
| `merge` | Make one picture from several: HDR, panorama or focus stack |
| `batch` | Give many photos the same edits and export them |
| `export` | Write PNG, JPEG, WebP, TIFF or a layered PSD, and 16-bit PNG or TIFF for a developed photo |
| `review` | A page on your computer to approve edits or ask for a redo, beside the originals |
| `ops` | List the edit operations, or explain the ones you name |

```sh
imago create poster.imago --image examples/coffee.png
imago edit poster.imago examples/coffee-poster.json
imago export poster.imago poster.png
```

`edit` accepts these operations:

| Group | Operations |
| --- | --- |
| Develop | `develop` `clear` `lens` `develop_local` `remove_local` |
| Create | `add_image` `add_text` `add_shape` `add_fill` `add_adjustment` `paint` |
| Retouch | `remove` `heal` `clone` |
| Arrange | `set_layer` `update_content` `transform` `reorder` `duplicate` `delete` `merge` |
| Style | `set_effects` `add_filter` `remove_filter` |
| Mask | `mask` `mask_brush` `remove_mask` |
| Select | `select_subject` `select_brush` `select_shape` `select_color` `select_tones` `select_gradient` `select_object` `select_layer` `modify_selection` `deselect` |
| Canvas | `crop` `resize_canvas` `resize_image` `rotate_canvas` `straighten` `upright` |

`imago ops develop` prints the parameters of an operation.

## Good to know

- **Redaction:** a project folder keeps the original pixels, or the whole RAW file, under any blur or pixelation. Share an exported PNG, JPEG or WebP, not the project and not a PSD, which keeps its layers.
- **Selecting:** `select_subject` uses a neural network and handles hair and fur well. `select_object` takes a box and uses GrabCut, which does well on objects that stand out from their background.
- **Removing:** `remove` makes up what was behind with a neural network. It does well on sky, ground, walls and foliage, and badly on faces and writing.
- **Models:** `clear`, `remove` and `select_subject` run on your computer. Each downloads its model the first time: 92, 93 and 224 MB. Like `export --enhance`, they do not run on Macs with an Intel processor.
- **Clear:** an 18 megapixel photo takes about ten minutes on four cores. It recovers moderate blur; a long smear stays a smear.
- **RAW support:** Imago reads RAW files with [LibRaw](https://www.libraw.org/supported-cameras), which covers most cameras. It has been tested with Canon CR2, Nikon NEF and DNG files. Colors come close to the camera's JPEG but will not match Adobe's profiles. Lens profiles vary: many cover only bent lines, not dark corners or colored edges.
- **Precision:** developing runs in floating point. Layers, masks and filters are composited at 8 bits per channel, and output is sRGB. JPEG and PNG files are read at 8 bits.
- **Limits:** up to 65 megapixels. A PSD opens with its layers, masks and blending, but adjustment layers and layer effects are left out and reported. Lightroom `.xmp` presets apply with `{"op": "develop", "preset": "look.xmp"}`; grain, calibration and local masks are not supported. PSD export turns text and shapes into pixels. Exports keep the camera, date and exposure, and leave out the location.
- **MCP:** for agents without a shell, install `"imago-editor[mcp] @ https://useimago.vercel.app/imago_editor-0.1.1-py3-none-any.whl"` and run `imago --root ~/Pictures serve`. It offers the same edits as tools and stays inside the `--root` folders. `serve --http` listens on this computer only and has no authentication.

## Development

```sh
git clone https://github.com/aicoder2009/imago && cd imago
uv sync
uv run pytest
uv run ruff check .
```

A project is a folder. `states/` holds one immutable JSON file per step, `assets/` holds pixels named by their hash, and `project.json` points at the current step. The code follows the same split: `model.py` describes a document, `ops.py` edits the description, and `render.py` turns it into pixels. `raw.py` reads camera files and `develop.py` holds the develop pipeline. The skill is in `src/imago/skill`.

The website is in `site/`. It is plain HTML, CSS and JavaScript with no build step: run `python3 -m http.server -d site` to see it, and serve that folder from any static host. Pushing to `main` deploys it to [useimago.vercel.app](https://useimago.vercel.app).

The public install package is the wheel in `site/`. To release a change, raise the version in `pyproject.toml` and `src/imago/__init__.py`, run `uv build --wheel -o dist`, replace the wheel in `site/`, and update its file name here, in `docs/wiki/` and in `site/install.html`.

The [wiki](https://github.com/aicoder2009/imago/wiki) has guides and the full reference. Its pages live in `docs/wiki/`, and a push to `main` copies them to the wiki, so edit them there.

## License

The code is released under the [MIT license](LICENSE). The landscape photos on the website, in `site/img/`, belong to their photographer and are not covered by it.

The aurora was photographed from the International Space Station by NASA (ISS030-E-122639, public domain). The RAW file comes from the [rawpy](https://github.com/letmaik/rawpy) test suite. The coffee photo is from [scikit-image](https://github.com/scikit-image/scikit-image), by Rachel Michetti, released under CC0. The `clear` operation uses [NAFNet](https://github.com/megvii-research/NAFNet) in the ONNX version from [OpenCV Zoo](https://github.com/opencv/opencv_zoo/tree/main/models/deblurring_nafnet), under the MIT license. Enlarging uses realesr-general-x4v3 from [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN), under the BSD 3-Clause license. Removing uses [LaMa](https://github.com/advimman/lama) from OpenCV Zoo (Apache 2.0), and subject selection uses [BiRefNet](https://github.com/ZhengPeng7/BiRefNet) from [rembg](https://github.com/danielgatis/rembg) (MIT). Lens profiles come from the [Lensfun](https://lensfun.github.io/) database (CC BY-SA 3.0).
