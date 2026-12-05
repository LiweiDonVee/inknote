# Inknote

Inknote 在本机测量和拟合已授权的非签名笔迹，导出带标记的 A4 笔记和练习页。用 Windows CLI 直接操作，或使用本地 stdio MCP。

## 先跑公开样本

准备 Windows x64、CPython 3.10（含 `py` 启动器）和 `uv`。按 [Windows 快速开始](README.md#try-it-on-windows) 运行，打开 `runs/demo/preview.pdf` 和页图。[验证示例](VALIDATION.md)

## 用自己的笔迹

用 `audit` 和 `shortlist` 生成联系表。对照上下文确认裁片里的完整手写词，逐字填进 CSV 的 `transcription`，再将 `status` 标为 `approved`。核对裁片里没有题干或批改。扫描件、审阅和档案保存在本机。

按 [拟合命令](README.md#fit-your-own-writing) 运行。输入用 UTF-8，每条公式单独写成一行 `$$...$$`。从 [本地 MCP 配置](README.md#local-agent-interface) 的工具列表查参数，或在 CLI 上运行 `inknote.cmd <命令> --help`。

源码采用 AGPL-3.0-only。随附字体和下载资产保留各自条款。 [许可证](LICENSE) · [第三方许可](THIRD_PARTY.md)
