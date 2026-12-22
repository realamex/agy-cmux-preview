# Mermaid 汇总

`Stop` Hook 从标准输入读取会话信息，仅在 `terminationReason` 为 `NO_TOOL_CALL` 时处理。它用 `lastUserInput` 定位本轮用户消息，再从 `transcript.jsonl` 和 `transcript_full.jsonl` 中选择本轮完整的最终回复。日志仍在写入时会短暂重试；本轮没有完整 Mermaid 围栏时不更新预览。

图块按回复记录的 `step_index` 和块内顺序排列，写入 `<会话产物目录>/mermaid/diagrams.md`，标题从 `## 图 1` 开始。文件内的 `agy-diagram-origins` 注释保存来源索引，因此日志压缩后仍可保留已提取的早期图表。更新在目录锁下合并，内容变化时原子替换。

回复中的「查看图 N」链接用绝对 `file:///` URL，指向同一份 `diagrams.md`，不带 `localhost`、查询参数或片段。在 cmux 中按住 Cmd 点击链接，按标题序号查看对应图表。
