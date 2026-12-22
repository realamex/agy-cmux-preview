---
name: mermaid-preview
description: Use when explaining or troubleshooting Mermaid previews from agy replies in the cmux Markdown viewer.
---

# 在 cmux 中预览 Mermaid

按住 Cmd 点击图表下的链接，在会话的 `mermaid/diagrams.md` 中按编号找图。链接格式由插件的 `rules/AGENTS.md` 定义。回复含 Mermaid 时，`Stop` Hook 会更新汇总，即使回复漏写了链接。

预览缺失时，先用 `agy plugin list` 查看插件状态。在 `agy` 中输入 `/plugin`，选择标为 `needs review` 的插件，审阅 Hook 命令后批准启用。

在会话产物目录中查看 `mermaid/.extract_mermaid.log`。如果汇总在 cmux 外打开，请在 `~/.config/cmux/cmux.json` 中启用 `app.openMarkdownInCmuxViewer`，再执行 `cmux reload-config`。
