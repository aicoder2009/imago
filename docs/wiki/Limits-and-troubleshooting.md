# Limits and troubleshooting

## Limits

- **Size:** photos up to 65 megapixels.
- **Color:** output is sRGB. Developing runs in floating point; layers, masks and filters use 8 bits per channel.
- **RAW:** files are read with [LibRaw](https://www.libraw.org/supported-cameras), which covers most cameras. Tested with Canon CR2, Nikon NEF and DNG. Colors come close to the camera's JPEG but do not match Adobe's profiles.
- **Lenses:** many profiles correct only distortion, not dark corners or colored edges.
- **Presets:** grain, calibration and local masks in `.xmp` presets are not supported.
- **RAW files are read only.** Edits cannot be written back into one. The project keeps the RAW next to its settings.

## Problems

**`imago: command not found`**
Run `uv tool update-shell`, then open a new terminal.

**The agent does not use Imago**
Run `imago install-skill` and start a new session. If it still does not, name it: "Use Imago to edit these photos."

**`clear`, `remove` or `select_subject` does not run**
They need a one-time download, so check your connection. Like `export --enhance`, they do not run on Macs with an Intel processor.

**`clear` takes very long**
Ten minutes for an 18 megapixel photo on four cores is normal. Use `"size": 2048` for a draft.

**`straighten` refuses, or makes it worse**
It needs clear lines, such as buildings or a flat horizon. Give `degrees` yourself, or undo with `imago history a.imago undo`.

**A project folder is large**
It holds the photo's full-size pixels. Delete the project once you have exported and no longer want to change the edit.

**An edit went wrong**
`imago history a.imago` lists the steps, and `imago history a.imago go_to 3` returns to one.

Something else? [Open an issue](https://github.com/aicoder2009/imago/issues) with the command you ran and what it printed. Do not attach photos you would not want to be public.
