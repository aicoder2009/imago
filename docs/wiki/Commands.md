# Commands

Printed by the program. `imago COMMAND --help` shows the same.

## browse

```text
usage: imago browse [-h] [--sheet SHEET] [--offset OFFSET] [--limit LIMIT] [folder]

positional arguments:
  folder

options:
  -h, --help       show this help message and exit
  --sheet SHEET    also save a contact sheet of the listed photos here
  --offset OFFSET
  --limit LIMIT
```

## create

```text
usage: imago create [-h] [--image IMAGE] [--width WIDTH] [--height HEIGHT]
                    [--background BACKGROUND] [--no-preview]
                    project

positional arguments:
  project               folder to create, such as sunset.imago

options:
  -h, --help            show this help message and exit
  --image IMAGE         the photo to open; it is copied, never changed
  --width WIDTH         canvas width when there is no image
  --height HEIGHT       canvas height when there is no image
  --background BACKGROUND
                        color of an empty canvas; default is transparent
  --no-preview          do not write preview.jpg
```

## edit

```text
usage: imago edit [-h] [--dry-run] [--no-preview] project ops

positional arguments:
  project
  ops           the JSON itself, a JSON file, or - for standard input

options:
  -h, --help    show this help message and exit
  --dry-run     report and preview without saving
  --no-preview  do not write preview.jpg
```

## view

```text
usage: imago view [-h] [--region X Y W H] [--max-size MAX_SIZE] [--grid] [--selection]
                  [--layers LAYER [LAYER ...]] [--compare-to STEP] [--difference]
                  project [output]

positional arguments:
  project
  output                default is view.jpg inside the project

options:
  -h, --help            show this help message and exit
  --region X Y W H      zoom in, in canvas pixels
  --max-size MAX_SIZE
  --grid                overlay canvas coordinates
  --selection           show what is selected
  --layers LAYER [LAYER ...]
                        show only these layers
  --compare-to STEP     step number or checkpoint to show next to now
  --difference          with --compare-to, highlight what changed
```

## measure

```text
usage: imago measure [-h] [--point X Y] [--region X Y W H] [--text LAYER [LAYER ...]] project

positional arguments:
  project

options:
  -h, --help            show this help message and exit
  --point X Y           repeatable
  --region X Y W H
  --text LAYER [LAYER ...]
                        text layers to check for contrast
```

## luts

```text
usage: imago luts [-h] project luts [luts ...]

positional arguments:
  project
  luts        .cube files or Hald PNGs, or quoted patterns such as 'luts/*.cube'

options:
  -h, --help  show this help message and exit
```

## inspect

```text
usage: imago inspect [-h] project

positional arguments:
  project

options:
  -h, --help  show this help message and exit
```

## history

```text
usage: imago history [-h] project [{list,undo,redo,go_to,checkpoint}] [to]

positional arguments:
  project
  {list,undo,redo,go_to,checkpoint}
  to                    step number or checkpoint name

options:
  -h, --help            show this help message and exit
```

## export

```text
usage: imago export [-h] [--quality QUALITY] [--width WIDTH] [--height HEIGHT] [--overwrite]
                    [--bits {8,16}] [--enhance] [--layers LAYER [LAYER ...]]
                    [--background BACKGROUND]
                    project output

positional arguments:
  project
  output                a .jpg, .png, .webp, .tif or .psd file

options:
  -h, --help            show this help message and exit
  --quality QUALITY     1 to 100, for JPEG and WebP
  --width WIDTH         one side alone keeps the proportions
  --height HEIGHT
  --overwrite           replace an existing file
  --bits {8,16}         16 is for PNG and TIFF
  --enhance             when enlarging, keep edges crisp with a neural network
  --layers LAYER [LAYER ...]
                        export only these layers
  --background BACKGROUND
                        color behind transparency in a JPEG
```

## batch

```text
usage: imago batch [-h] --output OUTPUT [--look-from PROJECT] [--ops OPS]
                   [--format {jpg,png,webp,tif}] [--sheet SHEET] [--skip-existing]
                   [--quality QUALITY] [--width WIDTH] [--height HEIGHT] [--overwrite]
                   images [images ...]

positional arguments:
  images                files, or quoted patterns such as 'shoot/*.CR2'

options:
  -h, --help            show this help message and exit
  --output OUTPUT       folder for the results
  --look-from PROJECT   copy the develop settings of this project's photo
  --ops OPS             ops for every photo: the JSON itself, a JSON file, or -
  --format {jpg,png,webp,tif}
  --sheet SHEET         also save contact sheets of the results here, 24 photos on each
  --skip-existing       continue a batch that was interrupted
  --quality QUALITY     1 to 100, for JPEG and WebP
  --width WIDTH         one side alone keeps the proportions
  --height HEIGHT
  --overwrite           replace an existing file
```

## cull

```text
usage: imago cull [-h] [--sheet SHEET] images [images ...]

positional arguments:
  images         files, or quoted patterns such as 'shoot/*.CR2'

options:
  -h, --help     show this help message and exit
  --sheet SHEET  also save contact sheets here, labeled keep or check
```

## merge

```text
usage: imago merge [-h] --output OUTPUT [--overwrite] {hdr,panorama,focus} images [images ...]

positional arguments:
  {hdr,panorama,focus}
  images                files or quoted patterns, in any order

options:
  -h, --help            show this help message and exit
  --output OUTPUT       such as merged.tif; open it with create to edit on
  --overwrite
```

## review

```text
usage: imago review [-h] [--originals ORIGINALS] [--port PORT] [--no-open] [--results] edited

positional arguments:
  edited                folder of finished photos

options:
  -h, --help            show this help message and exit
  --originals ORIGINALS
                        folder of the photos they came from, to show before and after
  --port PORT
  --no-open             do not open a browser
  --results             print the verdicts so far and stop
```

## ops

```text
usage: imago ops [-h] [names ...]

positional arguments:
  names

options:
  -h, --help  show this help message and exit
```

## fonts

```text
usage: imago fonts [-h]

options:
  -h, --help  show this help message and exit
```

## schema

```text
usage: imago schema [-h]

options:
  -h, --help  show this help message and exit
```

## install-skill

```text
usage: imago install-skill [-h] [--project] [--dir DIR]

options:
  -h, --help  show this help message and exit
  --project   install into the current folder, not your home folder
  --dir DIR   a skills folder to use instead; repeatable
```

## serve

```text
usage: imago serve [-h] [--http] [--port PORT]

options:
  -h, --help   show this help message and exit
  --http       serve over HTTP instead of stdio
  --port PORT
```
