# 贡献指南

感谢关注本项目。当前项目定位为个人技术作品展示与工程实践，欢迎 issue 与 PR。

## 参与方式

1. **Issue**：报告 bug、提出功能建议、讨论架构（中文 / English 均可）。
2. **PR**：先开 issue 说明意图，再提交 PR，避免方向性返工。
3. 提交 PR 前请确保：
   - `pytest -q` 全绿；
   - `ruff check .` 与 `ruff format --check .` 无问题；
   - 新功能附测试；涉及公开国标条文需注明标准号与条款号。

## 代码规范

- Python 3.11+，类型注解使用 `X | Y` 语法；
- 统一 ruff 配置（见 pyproject.toml），不另起风格；
- 模块 docstring 说明职责与依赖降级策略；
- 禁止硬编码绝对路径、真实密钥与业务敏感信息。

## 合规红线

- 不得提交任何真实工程图纸、企业名称、私有标准号；
- 合成数据统一由 `scripts/gen_synthetic_drawings.py` 生成；
- 编号类信息只以 OCR 结果为准，禁止视觉模型推断数字（见 docs/adr/002）。

## 分支与版本

- 主分支：`main`；
- 版本号遵循 `pyproject.toml` 中的 `version`，发版时同步更新 CHANGELOG.md。
