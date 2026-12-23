# Share a mod in the workshop

A mod is an idle picture or animation, plus optional pictures for while keys are held. It cannot contain code.

1. Put your files in a public GitHub repository, with a license that lets others use them. Only share art you made or are allowed to share.
2. Fork this project and add an entry to [`o3c/workshop.json`](../o3c/workshop.json):

```json
{
 "id": "my-mod",
 "name": "My mod",
 "author": "you",
 "license": "CC0-1.0",
 "homepage": "https://github.com/you/my-mod",
 "about": "One short sentence.",
 "fit": "fill",
 "background": "#000000",
 "states": {
  "idle": [{"url": "https://raw.githubusercontent.com/you/my-mod/COMMIT/idle.gif", "sha256": "…"}],
  "left": [{"url": "https://raw.githubusercontent.com/you/my-mod/COMMIT/left.png", "sha256": "…"}]
 }
}
```

3. Open a pull request. GitHub downloads and checks every file by itself.

- **States:** `idle` is required. `left`, `middle` and `right` are for the three keys, `active` is for any key without its own picture. Without `middle` or `active`, the middle key and the knob take turns between left and right.
- **Files:** PNG, GIF, WebP or JPEG, up to 8 MB and 2048 pixels a side. The screen is 160x80. Several files in one state are stacked, the first at the bottom.
- **url:** use the full commit hash, not a branch name, so the file can never change. Get `sha256` with `sha256sum file`.
- **fit:** `fill` covers the screen, `fit` shows the whole picture.

New mods appear in everyone's app as soon as the pull request is merged. No app update is needed.
