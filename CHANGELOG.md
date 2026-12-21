# Changelog

本文件记录仓库自创建以来的主要变更（按时间倒序）。

## [0.2.0-alpha.1] - 2026-12-21

- 新增 PDF/扫描页/图片工作台、定位与复核导出。
- 新增数据摘要、批量覆盖率评测、人工反馈和风控记录。
- 修复图号截断，支持多段分隔符，歧义图号留空。
- 增加两页合成 PDF、扫描件、独立启动与验证脚本。
- 整理能力边界、验证记录和独立安装说明。真实模型效果未验证。

## [Unreleased]

### Added

- `docs/images/`：4 张展示截图——Demo 主界面、合成工程图预览、审图结果、Agent 六节点轨迹（静态 Demo 页面 + 离线管线真实输出）。

### Changed

- README：效果展示前置到首页顶部（截图 + 可折叠真实输出文本），目录补全，Demo 参数说明与验证结果对齐本次真实运行。
- 静态 Demo：新增 `?demo=1` 演示模式与 `&focus=result|audit|upload` 分区视图；上传后展示本地文件真实预览；结果表与节点轨迹改为离线管线对该合成图纸的真实输出（原先为手写 mock）。
- 合成图纸生成器：修复标题栏与明细表的列定位错误（文字互相重叠、日期列过窄、明细表数值挤在左边缘），并重新生成 25 张 SVG。

## [0.1.0] - 2026-12-16

### Added

- 项目骨架：平台层（agentkit/，复制自共享平台层并改名规避标准库冲突）+ 多模态层 + 规则层 + 六节点编排管线。
- 工具网关：注册表 / 四关风控（注入、权限、限流、熔断）/ HTTP・SQL・Script 三执行器 / 审计落库与 trace_id 查询 / OpenAI function schema 导出 / MCP 骨架。
- 多模态层：OpenCV 预处理四函数（deskew / enhance / rectify / resize）、PaddleOCR 可选 + mock 降级、低置信度置空、DrawingElements 结构化抽取（严格 None 策略）。
- 规则引擎：声明式规则加载（YAML 可选 + 内置回退）、七条公开国标规则、路径级/值级缺失语义区分。
- 编排：preprocess → ocr → extract → rule_match → vision_reason → human_review，interrupt 人工复核 + retry_count。
- 数据中台 / 评测中台最小可用实现；docs/metrics.md 定义 EDR / RHP / FPR / FNR 四项审图指标。
- FastAPI 四接口（/review、/tools/{name}、/tools、/eval/run）；静态 Demo（mock 数据）。
- 合成图纸生成器（纯标准库，25 张 SVG）；CI 工作流（lint / test / secret-scan / multimodal 手动）。
- 文档：ADR × 5、pitfalls × 10、README 展示级首页。

### Changed

- 依赖精简：移除未使用的 langgraph / langchain / qdrant / openai / docx / pillow / matplotlib；补充 python-multipart、httpx、PyYAML。
- 修复 pytest 可发现性（list_tools 导出）、规则加载 YAML 类型强制（条款号 float 化）、审计装饰器异常变量、HTTP 执行器重试变量等缺陷。

### Notes

- 本版本为开发态发布：多模态真实链路（PaddleOCR / OpenCV / Ollama 视觉模型）尚未在本机验证，评测四项指标待人工标注集。
