# Developing photos

The `develop` operation works like Lightroom's Develop panel, on RAW files and on JPEG, HEIC, PNG, WebP and TIFF. RAW files hold more highlight and shadow detail, so use them when you have them.

```sh
imago edit a.imago '[{"op": "develop", "settings": {"exposure": 0.3, "highlights": -40, "vibrance": 15}}]'
```

`"auto": true` sets exposure, highlights, shadows, whites and blacks from the brightness of the photo. It is a starting point that knows nothing about the subject.

## What to change

Set light first, color second and detail last. Most photos need two to five settings.

| You see | Change | Typical amount |
| --- | --- | --- |
| Whole photo dark or bright | `exposure` | 0.2 to 1, either way |
| Bright sky or snow without detail | `highlights` | -30 to -80 |
| Subject lost in the dark | `shadows` | 15 to 50 |
| Flat and gray | `blacks`, `whites`, `contrast` | -10 to -40, 5 to 25, 5 to 25 |
| Too blue or too yellow | `temperature` | 3 to 20, either way |
| Green or pink cast | `tint` | 2 to 8, either way |
| Dull color | `vibrance`, before `saturation` | 10 to 30, 0 to 10 |
| One color is wrong | `color_mix` for that color | 10 to 40, either way |
| Distant scene looks washed out | `dehaze` | 10 to 35 |

For white balance, `neutral_point` takes a spot that should be gray. On RAW files `kelvin` works too, and higher is warmer.

## Check with numbers

`imago measure a.imago` reports blown highlights, crushed shadows and the spread of brightness. `--point X Y` gives the color of one spot; a neutral gray has nearly equal red, green and blue.

## Blurry, grainy or hazy photos

| Cause | Cure |
| --- | --- |
| Haze or fog | `dehaze` 15 to 40, then lower `blacks` |
| Grain | `noise_reduction` 20 to 60, `color_noise` 30 to 70 |
| Slightly soft | `sharpening` 50 to 90, `texture` 10 to 25 |
| Camera shake, motion, missed focus | the `clear` operation |

`{"op": "clear"}` takes about ten minutes for an 18 megapixel photo on four cores. Add `"size": 2048` for a quick draft. Judge it at actual size with `imago view a.imago --region X Y 1000 1000`. If faces or textures look changed, lower `amount`, or set it to 0 to take the effect away. A long smear stays a smear.

## Lens and frame

```json
[{"op": "lens"}, {"op": "straighten"}, {"op": "crop", "aspect": "4:5"}]
```

- `lens` corrects distortion from a measured profile of the camera and lens. Some profiles also fix dark corners and colored edges.
- `straighten` without `degrees` levels the photo by its own lines, and refuses when they do not agree.
- `upright` makes leaning buildings stand straight.
- `crop` with `aspect` takes the largest box of those proportions around `focus`, the selection or the center.

## Presets and LUTs

A Lightroom `.xmp` preset applies with `{"op": "develop", "preset": "look.xmp"}`. Imago warns about anything in the preset it does not support.

LUTs are `.cube` files or Hald PNGs. Compare several on one sheet, then apply one:

```sh
imago luts a.imago 'luts/*.cube'
imago edit a.imago '[{"op": "develop", "settings": {"lut": {"file": "luts/film.cube", "amount": 60}}}]'
```

Correct the photo first. A LUT on a photo with the wrong exposure or white balance makes that worse. LUTs for converting log video are not meant for photos.

## Export

```sh
imago export a.imago photo.jpg
imago export a.imago photo.tif --bits 16
imago export a.imago photo-8k.jpg --width 7680 --enhance
```

`--enhance` keeps edges crisp when enlarging. It cannot add detail the camera missed. Exports keep the camera, date and exposure, and leave out the location. A 16-bit export holds only the picture.
