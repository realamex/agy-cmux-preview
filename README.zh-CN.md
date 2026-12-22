# agy-cmux-preview

[English](README.md)

在 `cmux` 的 Markdown 面板中预览 Antigravity CLI（`agy`）会话内容，每个会话仅占用单个原地热更新标签页：

- **Mermaid 汇总**：按会话出现顺序将回复中的 Mermaid 图表汇总至 `mermaid/diagrams.md`。按住 Cmd 点击图表下方的「查看图 N」，在同一个右侧面板中查看对应图表。
- **图片时间线**：按时间顺序收录表面对话层图片（用户上传的图片，以及助手最终回复中展示或链接的本地图片）至 `images/gallery.md`。首次生成画廊时自动在右侧静默打开面板并保持终端焦点，后续新增原地热更新。

## 安装与启用

需要 macOS、`agy` 1.6.2 或更新版本、`cmux`（建议 0.65.2 或更新版本），以及可从 `PATH` 调用的 `python3`（3.9 或更新版本，纯标准库零依赖）。

将 `"openMarkdownInCmuxViewer": true` 合并到 `~/.config/cmux/cmux.json` 的 `app` 对象中，然后运行 `cmux reload-config`。如果此前手工配置过同名 Hook 或全局规则，请先移除旧条目以避免重复触发。

```sh
agy plugin install https://github.com/realamex/agy-cmux-preview
```

在 `agy` 中输入 `/plugin`，选择标为 `needs review` 的插件，审阅 Hook 命令后批准启用。`agy` 1.6.2 起，通过 CLI 安装的含 Hook 插件默认处于待审核状态；交互界面安装时也可能直接弹出审核步骤。可用 `agy plugin list` 查看插件状态。

## 排障

- **找不到预览**：检查插件是否已启用，以及会话产物目录下的 `mermaid/diagrams.md` 或 `images/gallery.md`。目录可写时，错误分别记录到 `mermaid/.extract_mermaid.log` 和 `images/.sync_images.log`。
- **链接打开到 `cmux` 外**：检查 `~/.config/cmux/cmux.json` 中的 `app.openMarkdownInCmuxViewer` 配置，并再次执行 `cmux reload-config`。
- **格式与过滤边界**：SVG 不支持在 `cmux` Markdown 面板中直接渲染，会以路径文本提示，可用 `cmux open` 查看；远程图片链接与后台工具输出（如 `read_file` 读图、PDF/视频帧）不会进入画廊。
- **目录约定**：Hook 使用 `agy` 默认本地会话产物布局 `~/.gemini/antigravity-cli/brain/<conversation-id>`。

## 详细文档

更多设计与契约说明见 [`docs/`](docs/) 目录：[Mermaid 汇总](docs/mermaid-preview.md) · [图片时间线](docs/image-preview.md)。
