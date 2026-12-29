# Layers and text

Everything you add is a layer. Give layers a `name`, so later operations can refer to them. `imago inspect a.imago` lists the stack from top to bottom.

![A photo of a coffee cup, and the poster made from it](https://raw.githubusercontent.com/aicoder2009/imago/main/docs/coffee.jpg)

## Build the poster above

It is one batch of ten operations, included in the repository.

```sh
git clone https://github.com/aicoder2009/imago && cd imago
imago create poster.imago --image examples/coffee.png
imago edit poster.imago examples/coffee-poster.json
imago export poster.imago poster.png
```

## Cut out a subject

```sh
imago edit a.imago '[{"op": "select_subject"}, {"op": "mask", "layer": "L1"}, {"op": "deselect"}]'
imago export a.imago cutout.png
```

PNG and WebP keep transparency. A JPEG gets a `--background`, white by default. If a thin rim of the old background shows, use `modify_selection` with `"grow": -2, "feather": 1` before the mask.

## Compose

- Choose the final size first. Common ones are 1080x1350 for a feed post, 1080x1920 for a story and 1280x720 for a video thumbnail.
- Place text with `anchor`, and layers with `align` and `margin`, instead of working out offsets.
- `imago fonts` lists the fonts you have.
- `imago measure a.imago --text title` reports how well text stands out from what is behind it. Aim for 4.5 or more.
- Read the warnings after each edit. They catch text off the canvas, missing letters and edits that changed nothing.
- `add_adjustment` recolors every layer beneath it. Add `"clip": true` to affect only the layer below.

## Photoshop files

- `imago export a.imago design.psd` writes layers, names, order, opacity, blending, clipping and masks. Text and shapes become pixels, and adjustment layers are merged with what lies under them.
- `imago create a.imago --image design.psd` opens the layers with their masks and blending. Adjustment layers and layer effects are left out and reported.
