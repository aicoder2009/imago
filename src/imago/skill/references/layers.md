# Layers, text and cutouts

Everything you add is a layer. Give layers a `name` when you create them, so that later ops can refer to them. `imago inspect PROJECT` lists the stack from top to bottom.

## Cut out a subject

```sh
imago edit p.imago '[{"op": "select_object", "x": 70, "y": 10, "width": 418, "height": 386}]'
imago view p.imago --selection
imago edit p.imago '[{"op": "mask", "layer": "L1"}, {"op": "deselect"}]'
imago export p.imago cutout.png
```

- Look at the selection before you mask. Repeat `select_object` with `include` points on missed parts and `exclude` points on extras.
- For people, animals, products and other clear subjects, `{"op": "select_subject"}` needs no box and follows hair and fur far better.
- Plain backgrounds are easier the other way round: `select_color` on the background, then `mask` with `"mode": "hide"`.
- `modify_selection` with `"grow": -2, "feather": 1` removes a thin rim of the old background.
- `select_object` follows edges and contrast. Hair, glass and subjects that blend into the background come out rough. Say so if it matters.
- PNG and WebP keep transparency. A JPEG gets `--background`, white by default.

## Compose

```sh
imago create poster.imago --image cup.png
imago edit poster.imago - <<'JSON'
[
  {"op": "resize_canvas", "width": 1080, "height": 1080},
  {"op": "add_fill", "name": "bg", "gradient": {"stops": [{"at": 0, "color": "#ffe6c4"}, {"at": 1, "color": "#d9803f"}]}},
  {"op": "reorder", "layer": "bg", "to": "bottom"},
  {"op": "transform", "layer": "L1", "width": 780, "align": "bottom", "margin": 60},
  {"op": "set_effects", "layer": "L1", "shadow": {"dy": 24, "blur": 50}},
  {"op": "add_text", "name": "title", "text": "Slow mornings", "x": 540, "y": 80, "anchor": "top", "size": 125, "color": "#5a1f0c"}
]
JSON
```

- Choose the final size first. Common ones: 1080x1350 for a feed post, 1080x1920 for a story, 1280x720 for a video thumbnail.
- Place things with `anchor` for text and `align` with `margin` for layers instead of computing offsets.
- `imago fonts` lists what is installed. Use one or two families, and make the title at least twice the size of the rest.
- `imago measure p.imago --text title` reports contrast against what is behind the text. Aim for 4.5 or more. Over a busy photo, put a soft dark or light gradient between the photo and the text.
- Read the warnings in the edit report. They catch text off the canvas, missing glyphs and edits that changed nothing.
- An active selection limits `add_fill`, `add_adjustment` and `add_filter`. Use `deselect` when you are done with it.
- `add_adjustment` recolors every layer beneath it. Add `"clip": true` to affect only the layer below.

## Hide something for good

`add_filter` with pixelate or blur hides details in the export only. The project still holds the original pixels, so share the exported file and never the project folder. For real secrets, cover them with an opaque shape and export a PNG, JPEG or WebP, since a PSD keeps the covered layer.

## Blending, looks and Photoshop files

- Blend modes include all of Photoshop's common ones; `imago ops add_fill` lists them.
- `add_adjustment` also has `color_balance`, `channel_mixer`, `gradient_map` for duotones and `photo_filter`. `add_filter` also has `motion_blur`, `median` and `high_pass`.
- `imago export p.imago design.psd` writes layers, names, order, opacity, blending, clipping and masks. Text and shapes become pixels, and adjustment layers are merged with what lies under them.
