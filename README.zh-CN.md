# Inknote

Inknote 在本机分析已授权的非签名手写样本，拟合个人笔迹，并生成带可见标记的 A4 笔记。人可以直接使用 Windows CLI，agent 可以通过 stdio MCP 或随仓库提供的 Skill 调用。

## 先跑公开样本

准备 Windows x64、CPython 3.10（含 `py` 启动器）和 `uv`。在源码目录打开 PowerShell。

```powershell
& .\setup.ps1 -Mcp
& .\inknote.cmd --json doctor
& .\inknote.cmd --json public-check --backend pengpt --out 'runs/public-pen'
& .\inknote.cmd --json render --profile 'runs/public-pen/profile.json' --text-file '.\examples\notes-with-math.txt' --math-style matched --seed 27 --out 'runs/demo'
```

安装阶段从上游取固定版本和哈希的模型文件。随后公开样本在本地拟合、出图。只使用现有 PenGPT profile 时可加 `-RenderOnly`。复用已有模型缓存时用 `-SkipModels -ModelCache <目录>`。可选的 Eruku 通过 `-Eruku` 安装。

## 分析与拟合自己的样本

1. 用 `audit` 生成脱离题干的候选裁片。用 `shortlist` 打开上下文联系表，确认是手写，填写单词的逐字转录并标记 `approved`。整份作业留出供真迹对比。失误的裁片可用 `annotate` 手工划框。
2. 用 `measure` 读取已核对的小框，得到笔画宽度、字高字宽、字距、词距和行距。支持按题块分组。 [坐标格式和测量方法](skills/inknote/references/handwriting-geometry.md)
3. 用 `fit` 和公开样本证明准备本地 profile，再调用 `render` 生成新文本。输出有 PNG、PDF 和矢量后端的 SVG。用 `worksheet` 把生成练习放进原页空白。
4. 用 `evaluate` 测 OCR 内容错误，再把相同内容与留出真迹按同一分辨率对照，分别看字形、词距与行距。 [CLI 完整流程](skills/inknote/references/workflow.md)

数学交给本地公式排版。使用 `--math-style matched` 时支持的符号走手写轮廓，传统排版回退有标记。个人扫描、审阅和 profile 保存在本机。

## 给 agent 使用

使用 [Inknote Skill](skills/inknote/SKILL.md)，或按 [MCP 配置示例](README.md#use-it-from-an-agent) 注册本地 `inknote-mcp.exe`。调用 `inknote_doctor` 检查运行环境，再按任务使用 `inknote_measure`、`inknote_fit`、`inknote_render` 等工具。回执提供可读的本机结果路径。

源码采用 AGPL-3.0-only。随附字体和上游下载资产保留各自条款。 [许可证](LICENSE) · [第三方许可](THIRD_PARTY.md)
