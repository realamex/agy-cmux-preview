---
name: image-preview
description: Use when explaining or troubleshooting agy conversation image galleries in the cmux Markdown viewer.
---

# 在 cmux 中预览图片

用户上传的图片，以及助手在最终回复中展示或链接的本地图片，会按时间顺序列入会话的 `images/gallery.md`。画廊首次生成时，插件尝试在右侧打开面板并保留终端焦点。按住 Cmd 点击回复中的画廊链接可重新打开或复用面板。链接格式由插件的 `rules/AGENTS.md` 定义。

预览缺失时，先用 `agy plugin list` 查看插件状态。在 `agy` 中输入 `/plugin`，选择标为 `needs review` 的插件，审阅 Hook 命令后批准启用。

`PreInvocation` 和 `Stop` Hook 在日志可写时将错误记录到 `images/.sync_images.log`。如果画廊在 cmux 外打开，请在 `~/.config/cmux/cmux.json` 中启用 `app.openMarkdownInCmuxViewer`，再执行 `cmux reload-config`。
