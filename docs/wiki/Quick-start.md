# Quick start

## With an agent

Start a new session and ask in plain words:

> Edit the RAW photos in ~/Pictures/Trip. Make the sky less washed out and keep it natural.

The agent looks at each photo, edits it in small steps, opens a preview after every step, and exports to a new folder. Your originals are only read, never changed.

## By hand

The same commands work for you.

```sh
imago browse photos --sheet sheet.jpg                 # see what is there
imago create a.imago --image photos/IMG_1.CR2         # start a project
imago edit a.imago '[{"op": "develop", "auto": true}]'
imago edit a.imago '[{"op": "develop", "settings": {"highlights": -40, "temperature": 6}}]'
imago view a.imago --compare-to 1                     # then and now, side by side
imago export a.imago IMG_1-edited.jpg
```

## Four ideas to know

- **A project is a folder.** It keeps the photo's untouched pixels, or the whole RAW file, next to a list of edits. It is not a backup, so keep your original files. Every step can be undone, even weeks later, with `imago history a.imago undo`.
- **Edits are JSON.** `edit` takes a list of operations as text, as a file, or from standard input. A list applies completely or not at all, and counts as one undo step.
- **Settings are absolute.** `"exposure": 0.5` sets exposure to 0.5; it does not add 0.5. Settings you leave out stay as they are.
- **Coordinates are canvas pixels** from the top left, not pixels of a preview. `imago view a.imago --grid` draws them over the picture.

Next: [[Developing photos|Developing-photos]].
