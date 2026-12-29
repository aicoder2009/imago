# Operations

What `imago edit` accepts. Printed by the program; `imago ops NAME` shows the same.

Every operation is an object with an `op` field and the parameters below, and `edit` takes a list of them.

## Develop

### develop

```text
develop: Develop a photo as in Lightroom. Works on RAW, JPEG, PNG and other pictures; RAW files hold more highlight and shadow detail to recover. Only the settings you give change, and nothing is baked in.
  layer: string - default: the bottom photo
  settings: object
    exposure: number -5..5 (default 0) - stops
    contrast: number -100..100 (default 0)
    highlights: number -100..100 (default 0) - negative recovers bright areas
    shadows: number -100..100 (default 0) - positive opens dark areas
    whites: number -100..100 (default 0)
    blacks: number -100..100 (default 0) - negative deepens black
    temperature: number -100..100 (default 0) - offset from the white balance as shot; positive is warmer
    tint: number -100..100 (default 0) - positive is more magenta, negative more green
    vibrance: number -100..100 (default 0)
    saturation: number -100..100 (default 0)
    texture: number -100..100 (default 0) - fine detail
    clarity: number -100..100 (default 0) - midtone contrast
    dehaze: number -100..100 (default 0)
    sharpening: number -150..150 (default 0)
    noise_reduction: number -100..100 (default 0) - smooths grain
    color_noise: number 0..100 (default 0) - removes colored speckles
    vignette: number -100..100 (default 0) - negative darkens the corners
    black_white: boolean (default false)
    curve: list of [integer 0..255, integer 0..255] - tone curve as [input, output] pairs, 0-255
    color_mix: object of {red | orange | yellow | green | aqua | blue | purple | magenta: object} - shift one color range
      hue: number -100..100 (default 0) - toward the neighboring color; 100 is 30 degrees
      saturation: number -100..100 (default 0)
      luminance: number -100..100 (default 0)
    grading: object - tint shadows, midtones or highlights
      shadows: object
        hue: number 0..360 (required)
        saturation: number 0..100 (required)
      midtones: object
        hue: number 0..360 (required)
        saturation: number 0..100 (required)
      highlights: object
        hue: number 0..360 (required)
        saturation: number 0..100 (required)
    lut: object - a finished color look, applied after everything else; null removes it
      file: string - path of a .cube file or Hald PNG; omit to keep the current LUT
      amount: number 0..100 (default 100) - strength of the look
      name: string - defaults to the file name
  auto: boolean (default false) - first set exposure, highlights, shadows, whites and blacks automatically
  kelvin: number 2000..15000 - RAW only: set white balance; higher is warmer
  neutral_point: [number, number] - canvas point that should be gray; sets white balance
  reset: boolean (default false) - start again from the default settings
  preset: string - path of a Lightroom .xmp preset or sidecar; settings given here win over it
```

### clear

```text
clear: Make a photo clear: take out motion blur, soft focus and grain with a neural network on this computer. Takes several minutes. Works on the RAW data, so all develop settings still apply. Very long smears stay.
  layer: string - default: the bottom photo
  amount: number 0..100 (default 100) - 0 removes it; changing only this is quick
  size: integer >= 512 - long side in px it works at, normally the whole photo; around 2000 is several times faster and undoes longer smears, but leaves the photo soft at full size
```

### lens

```text
lens: Undo what the lens did: bent lines, and dark corners and colored edges where the lens database has measured them. Finds the profile from the camera facts in the photo.
  layer: string - default: the bottom photo
  profile: boolean (default true) - use the measured profile of this camera and lens
  vignetting: boolean (default true)
  distortion: number -100..100 (default 0) - bend by hand; positive cures bulging lines
  remove: boolean (default false) - take all lens corrections off again
```

### develop_local

```text
develop_local: Develop only the selected part of a photo, on top of its overall settings. Pass id to change the settings of an existing local adjustment instead. It stays attached to the photo when the photo moves.
  layer: string - default: the bottom photo
  settings: object (required)
    exposure: number -5..5 (default 0) - stops
    contrast: number -100..100 (default 0)
    highlights: number -100..100 (default 0) - negative recovers bright areas
    shadows: number -100..100 (default 0) - positive opens dark areas
    whites: number -100..100 (default 0)
    blacks: number -100..100 (default 0) - negative deepens black
    temperature: number -100..100 (default 0) - offset from the white balance as shot; positive is warmer
    tint: number -100..100 (default 0) - positive is more magenta, negative more green
    vibrance: number -100..100 (default 0)
    saturation: number -100..100 (default 0)
    texture: number -100..100 (default 0) - fine detail
    clarity: number -100..100 (default 0) - midtone contrast
    dehaze: number -100..100 (default 0)
    sharpening: number -150..150 (default 0)
    noise_reduction: number -100..100 (default 0) - smooths grain
  name: string (default "local")
  id: string
```

### remove_local

```text
remove_local: Remove one local adjustment from a photo, or all of them.
  layer: string - default: the bottom photo
  id: string - omit to remove all
```

## Select

### select_subject

```text
select_subject: Select the main subject, found by a neural network, with soft edges around hair and fur. Invert the selection with modify_selection to work on the background.
  mode: "replace" | "add" | "subtract" | "intersect" (default "replace") - how to combine with the current selection
  feather: number 0..500 (default 0) - soften the edge by this many px
  layer: string - look at this layer alone instead of the visible result
```

### select_object

```text
select_object: Select the object inside a box, following its outline. Draw the box a little larger than the object. If the result is wrong, repeat with include points on missed parts and exclude points on extras.
  mode: "replace" | "add" | "subtract" | "intersect" (default "replace") - how to combine with the current selection
  feather: number 0..500 (default 0) - soften the edge by this many px
  x: number (required)
  y: number (required)
  width: number 0..20000 (required)
  height: number 0..20000 (required)
  include: list of [number, number]
  exclude: list of [number, number]
  fill_holes: boolean (default false) - keep gaps enclosed by the object, such as reflections
  layer: string - look at this layer alone instead of the visible result
```

### select_brush

```text
select_brush: Select by painting over an area, such as a wire or a face.
  mode: "replace" | "add" | "subtract" | "intersect" (default "replace") - how to combine with the current selection
  feather: number 0..500 (default 0) - soften the edge by this many px
  strokes: list of list of [number, number] (required)
  size: number 1..4000 (default 40)
  hardness: number 0..100 (default 80)
```

### select_tones

```text
select_tones: Select by brightness, such as only the highlights or only the shadows.
  mode: "replace" | "add" | "subtract" | "intersect" (default "replace") - how to combine with the current selection
  feather: number 0..500 (default 0) - soften the edge by this many px
  low: integer 0..255 (default 0)
  high: integer 0..255 (default 255)
  softness: number 0..128 (default 20) - how gradually the selection fades outside the range
```

### select_color

```text
select_color: Select by color, like a magic wand. Give a point to pick up its color, or a color. With contiguous (needs a point) only the connected area is selected.
  mode: "replace" | "add" | "subtract" | "intersect" (default "replace") - how to combine with the current selection
  feather: number 0..500 (default 0) - soften the edge by this many px
  point: [number, number]
  color: string
  tolerance: integer 0..255 (default 30) - largest difference allowed in any channel
  contiguous: boolean (default true)
  layer: string - look at this layer alone instead of the visible result
```

### select_gradient

```text
select_gradient: Select with a straight fade: full at `start` and beyond it, nothing from `end` on. Good for skies.
  mode: "replace" | "add" | "subtract" | "intersect" (default "replace") - how to combine with the current selection
  feather: number 0..500 (default 0) - soften the edge by this many px
  start: [number, number] (required)
  end: [number, number] (required)
```

### select_shape

```text
select_shape: Select a rect or ellipse (x, y, width, height) or a polygon (points).
  mode: "replace" | "add" | "subtract" | "intersect" (default "replace") - how to combine with the current selection
  feather: number 0..500 (default 0) - soften the edge by this many px
  shape: "rect" | "ellipse" | "polygon" (default "rect")
  x: number (default 0)
  y: number (default 0)
  width: number 0..20000
  height: number 0..20000
  points: list of [number, number]
```

### select_layer

```text
select_layer: Select the visible shape of a layer.
  mode: "replace" | "add" | "subtract" | "intersect" (default "replace") - how to combine with the current selection
  feather: number 0..500 (default 0) - soften the edge by this many px
  layer: string (required) - layer id or unique name
```

### modify_selection

```text
modify_selection: Change the current selection. Steps run in this order: grow, feather, invert.
  grow: integer -500..500 (default 0) - px; negative shrinks
  feather: number 0..500 (default 0)
  invert: boolean (default false)
```

### deselect

```text
deselect: Clear the selection, so later ops apply everywhere.
```

## Canvas

### crop

```text
crop: Crop the canvas, to a box or to proportions such as 4:5. Layers keep their pixels outside the crop.
  x: integer
  y: integer
  width: integer 1..20000
  height: integer 1..20000
  aspect: string - width:height; takes the largest such box, so leave x, y, width and height out
  focus: [number, number] - with aspect: keep this point near the middle; default is the selection, or the center
```

### straighten

```text
straighten: Rotate the image a little and crop away the empty corners, keeping its proportions. Without degrees, it levels the picture by the straight lines in it.
  degrees: number -45..45 - clockwise; omit to find it
```

### upright

```text
upright: Make leaning buildings and trees stand up straight, as when the camera was tilted up, then crop away the empty edges. Goes by the upright lines in the picture, so check the result.
  amount: number 0..100 (default 100) - how far to go; 70 to 90 often looks more natural
```

### rotate_canvas

```text
rotate_canvas: Turn or mirror the whole image.
  degrees: 0 | 90 | 180 | 270 (default 0) - clockwise
  flip: "horizontal" | "vertical"
```

### resize_image

```text
resize_image: Scale the canvas and everything on it. One side alone keeps proportions.
  width: integer 1..20000
  height: integer 1..20000
```

### resize_canvas

```text
resize_canvas: Change the canvas size without scaling what is on it. New space is transparent.
  width: integer 1..20000 (required)
  height: integer 1..20000 (required)
  anchor: "top_left" | "top" | "top_right" | "left" | "center" | "right" | "bottom_left" | "bottom" | "bottom_right" (default "center")
```

## Retouch

### remove

```text
remove: Take away what is selected and make up what was behind it, on a new layer. For people, signs, wires and other things in the way. Select a little more than the object, including its shadow.
  name: string
```

### heal

```text
heal: Fill the selection from its surroundings, on a new layer. For small spots, dust and wires.
  name: string
```

### clone

```text
clone: Cover the selection with pixels copied from elsewhere, on a new layer. Best for removing objects: pick an offset where the surroundings look like what should be behind the object.
  dx: integer (required) - copy from this far to the right (negative: left)
  dy: integer (required) - copy from this far below (negative: above)
  match_surroundings: boolean (default true) - shift the copied colors to blend in at the edges
  name: string
```

## Create

### add_image

```text
add_image: Place an image or camera RAW file as a layer.
  name: string - give one to refer to the layer later in the same batch
  above: string - insert right above this layer; default is the top
  opacity: number 0..100 (default 100)
  blend: "normal" | "multiply" | "screen" | "overlay" | "soft_light" | "hard_light" | "darken" | "lighten" | "color_dodge" | "color_burn" | "difference" | "add" | "color" | "luminosity" | "linear_burn" | "linear_light" | "vivid_light" | "pin_light" | "hard_mix" | "exclusion" | "subtract" | "divide" | "hue" | "saturation" (default "normal")
  clip: boolean (default false) - show only inside the shape of the layer below
  path: string (required)
  x: number (default 0)
  y: number (default 0)
  width: number 0..20000 - give one side to keep proportions
  height: number 0..20000
  fit: "contain" | "cover" | "stretch" (default "contain") - how to use the box when both width and height are given; cover crops with a mask
```

### add_text

```text
add_text: Add a text layer. x,y is where the anchor point goes.
  text: string (required)
  size: number 0..5000 (default 48) - font size in px
  color: string (default "#000000")
  font: string - 'Family Style' such as 'Inter Bold', or a font file path
  align: "left" | "center" | "right" (default "left")
  max_width: number > 0 - wrap lines at this width in px
  line_height: number 0..10 (default 1.25)
  anchor: "top_left" | "top" | "top_right" | "left" | "center" | "right" | "bottom_left" | "bottom" | "bottom_right" (default "top_left") - which point of the text sits at x,y; vertically it spans cap height to last baseline
  name: string - give one to refer to the layer later in the same batch
  above: string - insert right above this layer; default is the top
  opacity: number 0..100 (default 100)
  blend: "normal" | "multiply" | "screen" | "overlay" | "soft_light" | "hard_light" | "darken" | "lighten" | "color_dodge" | "color_burn" | "difference" | "add" | "color" | "luminosity" | "linear_burn" | "linear_light" | "vivid_light" | "pin_light" | "hard_mix" | "exclusion" | "subtract" | "divide" | "hue" | "saturation" (default "normal")
  clip: boolean (default false) - show only inside the shape of the layer below
  x: number (required)
  y: number (required)
```

### add_shape

```text
add_shape: Add a vector shape: rect or ellipse from x,y,width,height; polygon or line from points.
  name: string - give one to refer to the layer later in the same batch
  above: string - insert right above this layer; default is the top
  opacity: number 0..100 (default 100)
  blend: "normal" | "multiply" | "screen" | "overlay" | "soft_light" | "hard_light" | "darken" | "lighten" | "color_dodge" | "color_burn" | "difference" | "add" | "color" | "luminosity" | "linear_burn" | "linear_light" | "vivid_light" | "pin_light" | "hard_mix" | "exclusion" | "subtract" | "divide" | "hue" | "saturation" (default "normal")
  clip: boolean (default false) - show only inside the shape of the layer below
  shape: "rect" | "ellipse" | "polygon" | "line" (required)
  x: number (default 0)
  y: number (default 0)
  width: number 0..20000
  height: number 0..20000
  points: list of [number, number] - canvas coordinates
  fill: string
  stroke: string
  stroke_width: number 0..2000 (default 4) - drawn inside the edge of rect and ellipse
  radius: number >= 0 (default 0) - corner radius, rect only
  arrow: boolean (default false) - line only: arrowhead at the last point
```

### add_fill

```text
add_fill: Add a solid color or gradient. Limited to the active selection if there is one.
  name: string - give one to refer to the layer later in the same batch
  above: string - insert right above this layer; default is the top
  opacity: number 0..100 (default 100)
  blend: "normal" | "multiply" | "screen" | "overlay" | "soft_light" | "hard_light" | "darken" | "lighten" | "color_dodge" | "color_burn" | "difference" | "add" | "color" | "luminosity" | "linear_burn" | "linear_light" | "vivid_light" | "pin_light" | "hard_mix" | "exclusion" | "subtract" | "divide" | "hue" | "saturation" (default "normal")
  clip: boolean (default false) - show only inside the shape of the layer below
  color: string
  gradient: object
    type: "linear" | "radial" (default "linear")
    angle: number (default 90) - linear only: 0 runs left to right, 90 top to bottom
    stops: list of object (required)
      at: number 0..1 (required)
      color: string (required)
  use_selection: boolean (default true)
```

### add_adjustment

```text
add_adjustment: Add a layer that recolors everything beneath it (or, with clip, only the layer below). Limited to the active selection if there is one.
  name: string - give one to refer to the layer later in the same batch
  above: string - insert right above this layer; default is the top
  opacity: number 0..100 (default 100)
  blend: "normal" | "multiply" | "screen" | "overlay" | "soft_light" | "hard_light" | "darken" | "lighten" | "color_dodge" | "color_burn" | "difference" | "add" | "color" | "luminosity" | "linear_burn" | "linear_light" | "vivid_light" | "pin_light" | "hard_mix" | "exclusion" | "subtract" | "divide" | "hue" | "saturation" (default "normal")
  clip: boolean (default false) - show only inside the shape of the layer below
  adjustment: object, one of: (required)
    type "brightness_contrast"
      brightness: number -100..100 (default 0)
      contrast: number -100..100 (default 0)
    type "levels"
      black: integer 0..255 (default 0)
      white: integer 0..255 (default 255)
      gamma: number 0.1..10 (default 1.0) - above 1 brightens midtones
    type "curves"
      points: list of [integer 0..255, integer 0..255] (required) - [input, output] pairs, 0-255
      channel: "rgb" | "red" | "green" | "blue" (default "rgb")
    type "exposure"
      stops: number -10..10 (required)
    type "hue_saturation"
      hue: number -180..180 (default 0) - degrees
      saturation: number -100..100 (default 0)
      lightness: number -100..100 (default 0)
    type "vibrance"
      amount: number -100..100 (required)
    type "white_balance"
      temperature: number -100..100 (default 0) - positive is warmer
      tint: number -100..100 (default 0) - positive is more magenta, negative more green
    type "black_white"
      tint: string - optional tone, e.g. #c8a070 for sepia
    type "invert"
    type "threshold"
      level: integer 0..255 (default 128)
    type "posterize"
      levels: integer 2..64 (default 4)
    type "color_balance" - Push shadows, midtones and highlights between cyan and red, magenta and green, yellow and blue.
      shadows: [number, number, number] (default [0, 0, 0]) - [cyan-red, magenta-green, yellow-blue], -100..100
      midtones: [number, number, number] (default [0, 0, 0]) - the same
      highlights: [number, number, number] (default [0, 0, 0]) - the same
    type "channel_mixer" - Make each output color from a mix of the input colors, in percent.
      red: [number, number, number] (default [100, 0, 0]) - percent of input [red, green, blue]
      green: [number, number, number] (default [0, 100, 0])
      blue: [number, number, number] (default [0, 0, 100])
      monochrome: boolean (default false) - use the red row for all three: black and white with chosen weights
    type "gradient_map" - Replace each brightness with a color, for duotones.
      colors: list of string (required) - from darkest to lightest
    type "photo_filter" - A tinted piece of glass in front of the lens.
      color: string (default "#ec8a00")
      density: number 0..100 (default 25)
  use_selection: boolean (default true)
```

### paint

```text
paint: Paint brush strokes on a new layer.
  name: string - give one to refer to the layer later in the same batch
  above: string - insert right above this layer; default is the top
  opacity: number 0..100 (default 100)
  blend: "normal" | "multiply" | "screen" | "overlay" | "soft_light" | "hard_light" | "darken" | "lighten" | "color_dodge" | "color_burn" | "difference" | "add" | "color" | "luminosity" | "linear_burn" | "linear_light" | "vivid_light" | "pin_light" | "hard_mix" | "exclusion" | "subtract" | "divide" | "hue" | "saturation" (default "normal")
  clip: boolean (default false) - show only inside the shape of the layer below
  strokes: list of list of [number, number] (required)
  color: string (required)
  size: number 1..4000 (default 20)
  hardness: number 0..100 (default 80)
```

## Arrange

### set_layer

```text
set_layer: Change layer properties. Only the fields you give change.
  layer: string (required) - layer id or unique name
  name: string
  visible: boolean
  opacity: number 0..100
  blend: "normal" | "multiply" | "screen" | "overlay" | "soft_light" | "hard_light" | "darken" | "lighten" | "color_dodge" | "color_burn" | "difference" | "add" | "color" | "luminosity" | "linear_burn" | "linear_light" | "vivid_light" | "pin_light" | "hard_mix" | "exclusion" | "subtract" | "divide" | "hue" | "saturation"
  clip: boolean
```

### update_content

```text
update_content: Edit what a text, shape, fill or adjustment layer contains, using the field names of the op that created it, e.g. {"text": "New", "size": 60} or {"adjustment": {"type": "exposure", "stops": 1}}.
  layer: string (required) - layer id or unique name
  changes: object (required)
```

### transform

```text
transform: Move, scale, rotate, flip or align a layer; its mask follows. Lossless: the original pixels stay. Applied in this order: flip, size, rotate, then position.
  layer: string (required) - layer id or unique name
  flip: "horizontal" | "vertical"
  scale: number 0..1000 - multiplier around the center
  width: number 0..20000 - new bounding box width; one side alone keeps proportions
  height: number 0..20000
  rotate: number - degrees clockwise, added to the current rotation
  x: number - new left edge of the bounding box
  y: number - new top edge of the bounding box
  dx: number (default 0)
  dy: number (default 0)
  align: "top_left" | "top" | "top_right" | "left" | "center" | "right" | "bottom_left" | "bottom" | "bottom_right" - align the bounding box to the canvas
  margin: number (default 0) - distance from the canvas edge when aligning
  corners: [[number, number], [number, number], [number, number], [number, number]] - perspective: put the content's corners on these canvas points, clockwise from top left; use alone
```

### reorder

```text
reorder: Move a layer in the stack. Give exactly one destination.
  layer: string (required) - layer id or unique name
  to: "top" | "bottom"
  above: string
  below: string
```

### duplicate

```text
duplicate: Copy a layer; the copy goes right above it.
  layer: string (required) - layer id or unique name
  name: string
```

### delete

```text
delete: Delete layers.
  layers: list of string (required)
```

### merge

```text
merge: Merge layers into one raster layer, at the place of the highest one.
  layers: list of string (required)
  name: string
```

## Style

### set_effects

```text
set_effects: Give a layer a drop shadow or outline. Pass null to remove one; omit it to leave it alone.
  layer: string (required) - layer id or unique name
  shadow: object
    color: string (default "#00000080")
    dx: number (default 0)
    dy: number (default 8)
    blur: number 0..1000 (default 12)
  outline: object
    color: string (required)
    width: number 0..500 (required)
```

### add_filter

```text
add_filter: Blur, sharpen, pixelate or add noise to one layer. Limited to the active selection if there is one, and removable later. To filter everything visible, merge a copy or filter each layer.
  layer: string (required) - layer id or unique name
  filter: object, one of: (required)
    type "gaussian_blur"
      radius: number 0..1000 (required)
    type "sharpen"
      amount: number 0..500 (default 80) - percent
      radius: number 0..250 (default 1.5)
    type "pixelate"
      size: number 2..2000 (required) - block size in px
    type "noise"
      amount: number 0..100 (default 10)
      monochrome: boolean (default true)
      seed: integer >= 0 (default 0)
    type "motion_blur"
      length: number 1..1000 (required) - px
      angle: number (default 0) - degrees clockwise from level
    type "median" - Removes specks and smooths, keeping edges.
      radius: integer 1..25 (default 2)
    type "high_pass" - Keeps only fine detail, on gray. On a copy with blend overlay it sharpens.
      radius: number 0..250 (default 3)
  use_selection: boolean (default true)
```

### remove_filter

```text
remove_filter: Remove one filter from a layer, or all of them.
  layer: string (required) - layer id or unique name
  filter_id: string - omit to remove all
```

## Mask

### mask

```text
mask: Show only the selected part of a layer (keep) or hide it (hide). Combines with an existing mask.
  layer: string (required) - layer id or unique name
  mode: "keep" | "hide" (default "keep")
  replace: boolean (default false) - discard the existing mask instead of combining
```

### mask_brush

```text
mask_brush: Hide or reveal parts of a layer with brush strokes. This is the eraser.
  layer: string (required) - layer id or unique name
  mode: "hide" | "reveal" (default "hide")
  strokes: list of list of [number, number] (required)
  size: number 1..4000 (default 40)
  hardness: number 0..100 (default 80)
```

### remove_mask

```text
remove_mask: Remove a layer's mask, showing all of it again.
  layer: string (required) - layer id or unique name
```
