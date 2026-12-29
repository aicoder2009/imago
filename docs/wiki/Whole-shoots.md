# Whole shoots

## Look

```sh
imago browse photos --sheet sheet.jpg
```

Lists the photos with camera, lens and exposure, and makes a contact sheet.

## Sort

```sh
imago cull 'photos/*.CR2' --sheet cull.jpg
```

Marks each photo `keep` or `check` for softness, bad exposure and near repeats. It changes nothing and deletes nothing. Smooth subjects such as fog and snow can look soft to it, so zoom in before you drop a photo.

## Edit them all

Finish one typical photo, then give its look to the others:

```sh
imago batch 'photos/IMG_45*.CR2' --look-from best.imago --output photos/Edited --sheet done.jpg
```

`--look-from` copies the develop settings and the LUT, not crops, local adjustments or `clear`. For mixed light, let each photo find its own exposure:

```sh
imago batch 'photos/*.CR2' --ops '[{"op": "develop", "auto": true, "settings": {"vibrance": 12}}]' --output photos/Edited
```

Point the pattern at the RAW files so that a RAW and JPEG pair is not edited twice. `--skip-existing` continues a batch that was interrupted.

## Merge several shots

```sh
imago merge hdr 'photos/IMG_10[123].CR2' --output hdr.tif
imago merge panorama 'photos/IMG_20*.JPG' --output pano.tif
imago merge focus 'photos/IMG_30*.CR2' --output stack.tif
```

Panorama frames should overlap by about a third. Open the result with `imago create` to keep editing.

## Approve the results

```sh
imago review photos/Edited --originals photos
```

Opens a page on your computer with each edit beside its original and Approve and Redo buttons. `imago review photos/Edited --results` prints the verdicts, so an agent can redo what you sent back.
