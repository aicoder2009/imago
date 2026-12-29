# Selections and removal

Select, look at the selection, change it, deselect. An active selection also limits fills, adjustments and filters.

## Ways to select

| Operation | Good for |
| --- | --- |
| `select_subject` | People, animals and products, with soft edges around hair and fur |
| `select_object` | Something you can draw a box around |
| `select_brush` | Wires and other thin things |
| `select_gradient` | Skies and foregrounds |
| `select_color` | Plain backgrounds, a blue sky |
| `select_tones` | Only the highlights, or only the shadows |
| `select_shape` | Rectangles, ellipses and polygons |
| `select_layer` | The visible shape of a layer |

`modify_selection` grows, feathers or inverts the current selection. Check it with `imago view a.imago --selection`.

## Edit part of a photo

```json
[
  {"op": "select_gradient", "start": [0, 600], "end": [0, 1500]},
  {"op": "develop_local", "name": "sky", "settings": {"exposure": -0.4, "dehaze": 15}},
  {"op": "deselect"}
]
```

`develop_local` adds to the settings of the whole photo, so use about half of what you would use globally. A visible edge means the adjustment is too strong or the selection too hard.

## Remove something

Select a little more than the object, including its shadow or reflection.

```json
[
  {"op": "select_object", "x": 900, "y": 1400, "width": 300, "height": 700},
  {"op": "modify_selection", "grow": 12},
  {"op": "remove"},
  {"op": "deselect"}
]
```

`remove` makes up what was behind and puts it on a new layer. It does well on sky, ground, water, walls and foliage, and badly on faces, writing and patterns that must line up. For dust and tiny spots use `heal`. To copy a chosen area over something use `clone`.

## Hiding private details

Blur and pixelate only hide things in the exported file. The project folder still holds the original pixels, so never share the project. For real secrets, cover them with an opaque shape and share a PNG, JPEG or WebP. A PSD keeps its layers, so anyone who opens it can hide the shape and see what is under it.
