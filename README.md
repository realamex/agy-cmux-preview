# agy-cmux-preview

[简体中文](README.zh-CN.md)

Preview Mermaid diagrams and conversation images from Antigravity CLI (`agy`) inside the `cmux` Markdown viewer—with a single live-reloading tab per session.

- **Mermaid summary:** Collects Mermaid code blocks chronologically per session into `mermaid/diagrams.md`. Cmd-click any `查看图 N` link beneath a diagram to open or reuse the same `cmux` Markdown tab.
- **Image timeline:** Collects surface-level conversation images—user uploads and local images shown or linked in final assistant replies—chronologically into `images/gallery.md`. Automatically opens a right-hand `cmux` Markdown panel on the first image without stealing terminal focus, then live-reloads in place.

## Installation & Activation

Requires macOS, `agy` 1.6.2 or newer, `cmux` (0.65.2+ recommended), and `python3` (3.9 or newer, standard library only) available on `PATH`.

Merge `"openMarkdownInCmuxViewer": true` into the `app` object in `~/.config/cmux/cmux.json`, then run `cmux reload-config`. If you previously configured manual hooks or global rules for these previews, remove those older entries first to avoid duplicate triggers.

```sh
agy plugin install https://github.com/realamex/agy-cmux-preview
```

In `agy`, run `/plugin`, select the plugin marked `needs review`, review the hook commands, and approve/enable it. Starting in `agy` 1.6.2, plugins containing hooks installed via the CLI start in a `needs review` state until approved (interactive installs may prompt immediately). Run `agy plugin list` to inspect plugin status.

## Troubleshooting

- **Missing preview:** Verify the plugin is enabled via `agy plugin list` and check `mermaid/diagrams.md` or `images/gallery.md` under the session artifact directory. When writable, hook errors are logged to `mermaid/.extract_mermaid.log` and `images/.sync_images.log`.
- **Links open outside `cmux`:** Verify `app.openMarkdownInCmuxViewer` is `true` in `~/.config/cmux/cmux.json` and run `cmux reload-config`.
- **Unsupported formats & filtering:** SVG files are not rendered by the `cmux` Markdown viewer and appear as path hints you can inspect with `cmux open`. Remote URLs and background tool media (such as `read_file` images or PDF/video frames) are intentionally excluded from the gallery.
- **Artifact layout:** Hooks expect `agy`'s default local session directory layout (`~/.gemini/antigravity-cli/brain/<conversation-id>`).

## Documentation

Sorry—due to limited time and energy, I do not maintain multi-language translations for the other docs. All detailed documentation in [`docs/`](docs/) ([Mermaid preview](docs/mermaid-preview.md) · [Image timeline](docs/image-preview.md)) is written in Chinese; please use an AI tool to translate it as needed.
