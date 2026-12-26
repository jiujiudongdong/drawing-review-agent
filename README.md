# AI 审图 Agent

主要功能是上传 PDF 工程图、扫描件或图片，提取图号、尺寸候选和明细等信息，定位证据，提示待复核事项，由人确认后保存和导出记录。当前版本 **v0.2.0-alpha.1**。

**第一次拿到项目：[功能说明与演示顺序](docs/first-look.md)。** 从一份两页示例图纸开始，说明每项功能、预期结果、扫描件 OCR 和历史任务怎么体验。首页点击 **试用示例图纸** 即可开始，无需大模型。复核后点击 **下载复核报告**，用浏览器打开即可阅读、打印或另存为 PDF。

本项目提供辅助审查与人工复核，不自动给出整图合格结论。所有示例均为合成资料。

**想直接看系统发现问题？** 在首页点击 **试查公差冲突**，对照特征 A 的两处不同偏差，再复核特征 B 的上下偏差顺序。[图纸](examples/tolerances.pdf) · [操作说明和识别范围](docs/first-look.md) · [定位效果](docs/images/tolerance-demo.png)

[中台记录](http://127.0.0.1:8011/platform)把图纸解析及字段覆盖、规则评测及人工反馈、风险审计放在同一个应用中。审图工具网关限制可调用的工具并记录调用。当前采用本机存储，跨团队授权和集中审计需要额外部署。

![审图工作台](docs/images/workbench.png)

## 跨页尺寸复核

在首页点击 **试查跨页偏差**，翻到第二页。系统会对比已审页面中图号、特征编号和尺寸类型相同的毫米标注。点击「定位第 1 页」或「定位第 2 页」核对图面，记录意见后下载报告。多页任务也支持比对已处理页面。[两页样例](examples/cross-page.pdf) · [比对范围与限制](docs/first-look.md)

## 可恢复的多页任务

[任务队列与进程恢复演示](docs/durable-jobs.md)支持幂等提交、逐页处理、取消、断点续跑、历史任务分页恢复和下载。打开工作台的「多页任务」进入，原件和进度保存在本机数据库中。

## 复核恢复与 MCP

在工作台打开同一份文件并翻到原页，服务会核对文件内容、页码、处理选项和本页证据。如果全部一致，会恢复上次保存的复核选择。点击「定位下一项待复核」，工具网关会先返回异常项，再返回人工检查项和待确认的提取结果。复核进度保存在本机 SQLite 数据库中。

[复核流程、冲突处理与只读 MCP 客户端配置](docs/review-workflow.md)

## 复核演示

[图面证据复核技能](skills/drawing-evidence-review/SKILL.md) · [合成工程图](examples/drawing.pdf) · [样例验收](docs/sample-review.md)

从第二页的图号、明细和直径标注开始，逐项核对提取值与图面证据。自动检查保留待复核状态，由审查人确认跨视图几何关系。

## OCR 与本地视觉

[模型准备和真实图片验收](docs/media-setup.md)。图片与扫描 PDF 可用 RapidOCR 直接识别，视觉增强使用本机 Qwen3-VL 2B。

## 容器启动

[部署与持久化说明](docs/container.md)。在仓库运行 docker compose up --build -d，可启动基础工作台。基础镜像包含 RapidOCR，增加 --profile models 可自动准备本地模型。

## 本地运行

推荐 Python 3.12。在本仓库根目录执行，两个项目使用独立虚拟环境。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -c requirements/constraints-py312.txt -e ".[dev]"
.\.venv\Scripts\python.exe -m scripts.start
```

打开 [工作台](http://127.0.0.1:8011/)、[中台记录](http://127.0.0.1:8011/platform) 或 [API 文档](http://127.0.0.1:8011/docs)，按 Ctrl+C 停止。基础审查无需 .env 或大模型。

Linux/macOS 使用 `python3 -m venv .venv`，然后运行 `.venv/bin/python -m pip install -c requirements/constraints-py312.txt -e ".[dev]"` 和 `.venv/bin/python -m scripts.start`。扫描页和位图另需安装可选依赖 `.[ocr]`，默认基础安装只保证原生 PDF 和静态 SVG 路径。可选 OCR 依赖与效果需按平台另行验证。

## 三分钟试用

1. 上传 [两页合成工程图](examples/drawing.pdf)。第二页含图号 SAMPLE-002、四行明细与直径标注。
2. 点击“定位原文”，对照预览核对字段。选择人工复核结果，翻页后下载审查 JSON，导出只包含已处理页。
3. 配置 RapidOCR 后，再试 [扫描测试件](examples/scanned.pdf)。无 OCR 时仍可审查原生 PDF。
4. 在“中台记录”按追踪编号查看提取摘要、复核意见与风险事件。如需保留本次已查看页面的完整报告，请下载 JSON。

## 当前能力

| 模块 | 范围 |
|---|---|
| 图纸处理 | PDF 分页、原生文字与坐标、扫描页和图片 OCR；接口支持静态 SVG |
| 自动检查 | 7 条项目规则，检查图号、比例、日期、尺寸候选及明细表 |
| 人工复核 | 孔槽数量、跨视图尺寸链、内外圆角关系，明确为项目口径 |
| 证据与报告 | 图面定位、缩放、复核反馈、已处理页 JSON 导出 |
| 数据模块 | 文件摘要、结构化字段、来源、缺项与字段覆盖率 |
| 评测模块 | 合成 SVG 批量提取、异常样本、阈值门禁、人工反馈记录 |
| 风控模块 | 文件类型及体积检查、敏感文字、注入模式检查、工具网关与审计 |

图号保留完整标识，多个未标明主次的候选留空。纯数字图号需要明确“图号”标签。启发式尺寸线识别只覆盖部分水平尺寸，原图未标单位时保留空值。

## 可选视觉模型

复制 `.env.example` 为 `.env` 后配置本机 Ollama 与 `VISION_MODEL`。仅勾选“本机视觉增强”时发送当前图片，返回受约束的版面类型、清晰度和区域枚举。真实视觉模型效果尚未验证，豆包等云模型尚未接入。旧管线的 PaddleOCR 配置不影响工作台默认引擎。

## 验证

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
```

环境、测试和诊断见 [验证记录](docs/validation.md)。测试替身不计作真实模型效果。

## 已知限制

- 辅助审查不能给出整图合格结论。候选标准及条款须另行核实。
- 文字和扫描图混排、密集小字、旋转标注、复杂公差、粗糙度与多视图几何仍需人工复核。
- 字段覆盖表示有输出，不能当作准确率。缺少足够的人工标注图纸集。
- 只读 MCP 支持本机 stdio。生产级鉴权、跨用户审批流和真实图纸模型评测仍待完善。
- 运行库保存识别文字与结构化字段。示例均为合成数据，原图不写入事件账本。部署与数据说明见 [中台文档](docs/platform.md)。

[变更记录](CHANGELOG.md) · [安全说明](SECURITY.md) · [历史设计](docs/legacy-readme.md) · [MIT 许可证](LICENSE)

历史文档记录 0.1.0 的静态演示与实验指标，当前能力以本页和验证记录为准。
