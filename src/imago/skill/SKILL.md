---
name: imago
description: Edit photos and images from the shell with the imago command. Develops camera RAW files (CR2, CR3, NEF, ARW, DNG and more), JPEG, HEIC, PNG, WebP and TIFF as Lightroom does, applies Lightroom presets and LUTs, opens layered PSD files, clears up blur, grain and haze, edits whole folders in one style, and composes layers, cutouts and text as Photoshop does. Use it whenever someone wants photos edited, fixed, color graded, cropped, sharpened, retouched, matched or exported, wants people or objects removed, wants the best shots picked, brackets or panoramas merged, or wants a poster, thumbnail, cutout or Photoshop file made from an image.
---

# Imago

You do the editing: look at the photo, decide what it needs, change it, look again. Imago gives you the controls and a picture after every edit. Judge with your eyes first and confirm with numbers.

## Rules

- **Never replace an original.** Imago only reads source photos. Put finished files in a new folder next to them, such as `Edited/`, unless told otherwise.
- **Edit the RAW file when there is one.** Cameras often save `IMG_1.CR2` and `IMG_1.JPG` side by side. The RAW holds highlights, shadows and color that the JPEG has thrown away. Use the JPEG only when it is all there is.
- **Open every preview.** The JSON output names a `preview` or `picture` file. Read that image before you decide anything. An edit you have not looked at is not finished.
- **Keep it believable** unless a strong look was asked for. Most photos need two to five settings, not fifteen.

## The loop

```sh
imago browse photos --sheet /tmp/sheet.jpg            # what is there; open the sheet
imago create work/a.imago --image photos/IMG_1.CR2    # start a project; open the preview
imago edit work/a.imago '[{"op": "develop", "auto": true}]'
imago measure work/a.imago
imago edit work/a.imago '[{"op": "develop", "settings": {"exposure": 0.3, "highlights": -40, "temperature": 6}}]'
imago view work/a.imago --compare-to 1                # then on the left, now on the right
imago export work/a.imago photos/Edited/IMG_1.jpg
```

- `create` makes a project folder. Keep projects in a scratch or `work` folder, not among someone's photos.
- `edit` takes a JSON list of ops as text, a file, or `-` for standard input. A batch applies fully or not at all.
- Settings are absolute, not added up: `"exposure": 0.5` sets it to 0.5. Settings you leave out stay as they are.
- `imago history work/a.imago undo` steps back. `checkpoint NAME` marks a version to compare with or return to.
- `imago ops` lists every op. `imago ops develop crop` prints exact parameters. Look there instead of guessing.
- Coordinates are canvas pixels from the top left, not pixels of a preview. `view --grid` overlays them, and `view --region X Y W H` zooms in.

## Read the photo first

Answer these before touching a setting:

1. **What is it about?** The subject and the mood decide everything else. Dusk should stay dark, snow bright, fog soft.
2. **Is the subject bright enough,** and does the eye go there first?
3. **Highlights:** is there detail worth saving in the sky, snow, skin or white cloth?
4. **Shadows:** is something important hidden? If not, let them be dark.
5. **Color:** do things known to be neutral (snow, clouds, asphalt, paper, gray stone) look neutral? Is skin healthy?
6. **Clarity:** haze, grain, missed focus or motion blur? Zoom in on the subject with `--region`.
7. **Frame:** is the horizon level? Is there clutter at the edges?

`auto` sets exposure, highlights, shadows, whites and blacks from the brightness of the photo. It is a starting point that knows nothing about the subject. Correct it wherever your answers differ.

## Then edit in this order

Each step changes how the next one looks. Set light first, color second, detail last.

| You see | Change | Typical | Too much looks like |
| --- | --- | --- | --- |
| Whole photo dark or bright | `exposure` | ±0.2 to 1 | Gray night, dirty snow |
| Bright sky or snow without detail | `highlights` down | -30 to -80 | Flat gray clouds |
| Subject lost in the dark | `shadows` up | 15 to 50 | Hazy, noisy, "HDR" |
| Flat and gray | `blacks` down, `whites` up, `contrast` | -10 to -40, 5 to 25, 5 to 25 | Solid black patches |
| Everything too blue or too yellow | `temperature` | ±3 to 20 | Orange snow, gray skin |
| Green or pink cast | `tint` | ±2 to 8 | The opposite cast |
| Dull color | `vibrance`, before `saturation` | 10 to 30, 0 to 10 | Neon grass, electric sky |
| One color is wrong | `color_mix` for that color | ±10 to 40 | Blotchy edges |
| Distant scene looks washed out | `dehaze` | 10 to 35 | Dark, purple sky |
| Soft midtones in land or stone | `clarity`, `texture` | 5 to 25 | Halos, harsh skin |
| Eye drifts to the corners | `vignette` | -8 to -20 | A visible dark ring |

- **White balance:** `neutral_point` takes a spot that should be gray and is neither black nor clipped, for example `{"op": "develop", "neutral_point": [2400, 1800]}`. On RAW files `kelvin` also works; higher is warmer. Do not neutralize light that is the point of the photo, such as sunset, candles or blue hour. Snow in open shade is a little blue in life; take out most of the cast, not all of it.
- **Move one slider at a time:** first `temperature` alone until snow, cloud or stone looks neutral, then look, and touch `tint` only if a green or pink cast is left. Raising both at once easily turns a photo pink. Judge it on the whole frame and on a neutral spot with `measure --point`.
- **Snow, beaches and white rooms** should be bright. If snow looks gray, raise `exposure` or `whites`.
- **Skin:** keep `clarity` and `texture` at 0 or slightly below, and use `vibrance` rather than `saturation`.
- **High ISO** (`browse` and `create` report it): lift shadows less, since that is where the noise is.

## Fix the lens and the frame

Do this after tone and color, and before selections and removals.

```sh
imago edit work/a.imago '[{"op": "lens"}, {"op": "straighten"}, {"op": "crop", "aspect": "4:5"}]'
```

- `lens` straightens what the lens bent, using a measured profile of the camera and lens. Some profiles also lighten dark corners and remove colored edges; many kit lenses only have the bending. Without a profile it says so, and `distortion` bends by hand. JPEGs straight from a camera may already be corrected, so compare.
- `straighten` without `degrees` levels by the lines in the photo. It refuses when the lines do not agree. It works well on buildings and flat horizons; slanted trees and hills can still fool it, so check and undo if it is worse.
- `upright` makes leaning buildings stand straight. Use it on architecture, often at `amount` 70 to 90, not on landscapes.
- `crop` with `aspect` takes the largest box of those proportions around the `focus` point or the selection. Keep the camera's proportions unless asked.

### Check with numbers

`imago measure` reports what a preview can hide. For an ordinary daylight photo:

- `blown_highlights_percent` near 0, apart from the sun, lamps and glints
- `crushed_shadows_percent` under about 1
- brightness `p99` around 235 to 252, `p1` around 3 to 25, median around 90 to 150

Night, fog, snow and silhouettes break these ranges for good reasons. `measure --point X Y` gives the color of a spot: a neutral gray has nearly equal red, green and blue.

## Make a photo clear

Find out why it is unclear, since each cause has its own cure. Zoom in to tell them apart.

| Cause | How it looks | Cure |
| --- | --- | --- |
| Haze, fog, dirty window | Gray veil, weak contrast far away | `dehaze` 15 to 40, then `blacks` down |
| Grain | Speckles in smooth areas | `noise_reduction` 20 to 60, `color_noise` 30 to 70 |
| Slightly soft | Edges a little wide everywhere | `sharpening` 50 to 90, `texture` 10 to 25 |
| Camera shake, motion, missed focus, heavy grain | Doubled or smeared edges | the `clear` op |

```sh
imago edit work/a.imago '[{"op": "clear"}]'
```

- `clear` finds the blur with a neural network on this computer. If the whole camera shook, it then measures the path and reverses it, which brings back real detail. It uses the RAW data, so every develop setting still works afterwards. It works at full size and takes about ten minutes for an 18 megapixel photo on four cores, so run it in the background and wait for it. The first use downloads a 92 MB model.
- `"size": 2048` gives a quick draft and copes better with long smears, but the photo then stays soft when someone zooms in. Leave `size` out for the final version. Changing only `amount` afterwards is quick.
- Judge the result at actual size, since a preview of the whole photo hides blur: `imago view work/a.imago --region X Y 1000 1000` on the subject, before and after. If texture looks painted or faces look different, lower `amount` to 40 to 70 or remove it with 0. Never leave a changed face in a photo.
- It cannot rescue everything. A smear many times longer than the detail stays a smear. Say so, and suggest a sharper frame from the same series if there is one.
- After `clear`, set `noise_reduction` to 0 to 10 and keep `sharpening` under 50.

## Remove things

Select what should go, a little more than the object and including its shadow or reflection, then `remove`.

```sh
imago edit work/a.imago '[{"op": "select_object", "x": 900, "y": 1400, "width": 300, "height": 700}, {"op": "modify_selection", "grow": 12}]'
imago view work/a.imago --selection
imago edit work/a.imago '[{"op": "remove"}, {"op": "deselect"}]'
```

- `select_brush` paints over wires and other thin things. `select_subject` finds the main subject by itself.
- `remove` makes up what was behind, on a new layer. It does well with sky, ground, water, walls and foliage, and badly with faces, writing and patterns that must line up. Zoom in afterwards. Say what you removed.
- Do not remove or add things that change what a photo claims happened, such as people from a news or evidence photo.

## Lightroom presets and Photoshop files

- `{"op": "develop", "preset": "look.xmp"}` applies a Lightroom preset or sidecar. Settings you give in the same op win over it. Read the warnings: they name what the preset uses that Imago lacks.
- `imago create work/a.imago --image design.psd` opens the layers, with their masks and blending. Adjustment layers and layer effects are left out and reported, so compare with `imago view` against the flat file before saying it matches.

## LUTs

A LUT is a finished color look in a file: `.cube`, or a Hald PNG. Correct the photo first, then apply the look. A LUT on a photo with the wrong exposure or white balance only makes that worse.

```sh
imago luts work/a.imago 'luts/*.cube'     # one sheet with the photo under each LUT; open it and choose
imago edit work/a.imago '[{"op": "develop", "settings": {"lut": {"file": "luts/film.cube", "amount": 60}}}]'
```

- `amount` 40 to 80 is usually enough. `{"lut": {"amount": 50}}` changes only the strength and `{"lut": null}` removes it.
- The LUT comes last, after all other develop settings. If it crushes shadows or skin turns orange, adjust exposure, blacks or temperature under it.
- LUTs made to convert log video (names with Log, LogC, S-Log, V-Log, to Rec709) are not for photos. Imago warns when a LUT looks like one.

## Change only part of a photo

Select, check the selection, adjust, deselect.

```sh
imago edit work/a.imago '[{"op": "select_gradient", "start": [0, 600], "end": [0, 1500]}]'
imago view work/a.imago --selection
imago edit work/a.imago '[{"op": "develop_local", "name": "sky", "settings": {"exposure": -0.4, "dehaze": 15}}, {"op": "deselect"}]'
```

- `develop_local` settings add to those of the whole photo. Keep them small, around half of what you would use globally.
- Skies: `select_gradient`, full at `start` and gone at `end`, or `select_color` on the sky. Subjects: `select_object` with a box slightly larger than the subject. Bright or dark areas: `select_tones`.
- Feather by 20 to 100 px for light. A visible edge around the adjustment means it is too strong or too hard.
- To work on the background only: `select_subject`, then `modify_selection` with `"invert": true`.
- Dust and tiny spots: `heal`. To copy a chosen area over something: `clone`.

## Sort a shoot first

```sh
imago cull 'photos/*.CR2' --sheet /tmp/cull.jpg
```

It marks each photo `keep` or `check` for softness, bad exposure and near repeats, and changes nothing. It is a first pass, not a verdict: open the sheets, and zoom in before dropping anything it calls soft, since smooth subjects such as fabric, snow and fog can look soft to it. Never delete photos; edit the keepers and tell the person which you skipped and why.

## Merge several shots

```sh
imago merge hdr 'photos/IMG_10[123].CR2' --output work/hdr.tif      # one scene at different exposures
imago merge panorama 'photos/IMG_20*.JPG' --output work/pano.tif    # overlapping by about a third
imago merge focus 'photos/IMG_30*.CR2' --output work/stack.tif      # focus moved between frames
```

Then open the result with `create` and edit it. The merge starts from each RAW file's default rendering.

HDR and panoramas are trimmed to clean edges. Where something moved between HDR frames, it comes from the frame of middle exposure alone, so check that spot.

## A whole folder

1. Look at the contact sheet and group photos that share the same light.
2. Finish one typical photo of each group properly.
3. Give its look to the others, and let `auto` fit the exposure of each one:

```sh
imago batch 'photos/IMG_45*.CR2' --look-from work/a.imago --output photos/Edited --sheet /tmp/done.jpg
imago batch 'photos/*.CR2' --ops '[{"op": "develop", "auto": true, "settings": {"vibrance": 12}}]' --output photos/Edited --sheet /tmp/done.jpg
```

- `--look-from` copies the develop settings and the LUT, not crops, local adjustments or `clear`. Copied exposure suits photos taken in the same light. For mixed light use `auto` through `--ops`.
- Open every sheet. Redo the photos that stand out one at a time, with `--overwrite` on the export.
- Batches take several seconds a photo. Run long ones in the background. `--skip-existing` continues one that was interrupted.
- Point the pattern at the RAW files, so that a RAW and JPEG pair is not edited twice.

## Before you say it is done

1. Compare with the start: `imago view work/a.imago --compare-to 1`. It should be clearly better and still the same scene.
2. Zoom into the subject once, looking for halos, noise and odd color.
3. Export. JPEG at quality 92 suits most uses. For someone who works in Photoshop, export a `.psd`, which keeps layers, masks and blending. For more editing elsewhere, export a `.tif` with `--bits 16`. For the web, add `--width 2048`. To deliver larger than the photo, such as 8K, clear it first, then export with `--width 7680 --enhance`, which keeps edges crisp. It cannot add detail the camera missed.
4. Say what you changed and why in a sentence or two, and where the files are.

Exports keep the date, camera and exposure facts, and leave out the location. There is no way to write edits back into a RAW file, and no need: the project keeps the RAW untouched next to its settings.

## Let the person check the edits

```sh
imago review photos/Edited --originals photos          # run in the background, give them the address
imago review photos/Edited --results                   # their verdicts and notes
```

The page shows each edit beside its original, matched by file name, with Approve and Redo buttons. Verdicts are saved in `imago-review.json` in the edited folder. Redo the ones listed under `redo` as their notes ask, export over them, and ask for another look.

## Layers, text and cutouts

For posters, thumbnails, product cutouts, collages and anything with text, read [references/layers.md](references/layers.md).
