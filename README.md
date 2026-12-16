# drawing-review-agent

工程图智能审图 Agent — 多模态图像理解 + 公开制图规范规则引擎 + LangGraph 编排。

## 项目定位

针对 PDF / PNG 格式的工程图纸，自动识别图面要素（标题栏、视图、尺寸标注、元件编号、明细表），
并依据公开国标条文（GB/T 4458 系列、GB/T 16675 系列）对图纸合规性进行逐条检查、输出结构化审图报告。

## 目录结构

```
drawing-review-agent/
├── agentkit/                   # 平台层（复用自 dispatch-agent，见下文）
│   ├── common/                 #   运行时原语：RunConfig / RunResult / TraceLogger / get_db
│   ├── data_platform/          #   数据中台（待实现）
│   └── eval_platform/          #   评测中台（待实现）
├── app/                        # 业务层
│   ├── multimodal/             #   图像预处理、OCR、图文融合
│   ├── rules/                  #   规则条款匹配引擎（公开制图规范）
│   └── prompts/                #   提示词模板与版本
├── api/                        # FastAPI 对外接口（待实现）
├── scripts/
│   └── gen_synthetic_drawings.py   # 合成测试图纸生成器
├── data/
│   └── synthetic/              #   20~30 张程序生成的合成图纸（SVG）
├── tests/                      # pytest 测试套件（待实现）
├── docs/                       # 设计文档（待实现）
├── pyproject.toml              # 构建 + ruff + setuptools 配置
├── .gitignore                  #
├── .pre-commit-config.yaml     # ruff + gitleaks
├── .env.example                # 运行时环境变量模板
└── pytest.ini                  #
```

## 平台层来源与复用方式（架构能力证明点）

### 方案选型

| 方案 | 描述 | 本项目的评估结论 |
|------|------|------------------|
| A. git submodule | `git submodule add` 引入 dispatch-agent | **不采用**。submodule 强依赖远端仓库可达性；团队 clone 时容易忘记 `--recursive`。 |
| B. editable 依赖 | `pyproject.toml` 指向 `../dispatch-agent` | **不采用**。绑死相对路径，换机器 / 换目录结构立即失效；Windows 跨盘符路径更脆弱。 |
| **C. 直接复制** | agentkit/ 作为本仓库自包含目录保留，代码头部附来源注释 | **采用**。agentkit 核心源文件仅 4 个（约 15KB），复制成本可忽略；项目自包含、无外部路径或网络依赖。 |

### 具体操作

1. 将 dispatch-agent 的原 `platform/` 目录完整复制到本仓库根目录，**复制时包名改为 agentkit**（消除与 Python 标准库 `platform` 的同名冲突）；
2. 每个核心模块头部追加来源注释：
   ```python
   # 来源：dispatch-agent/agentkit/common/xxx.py（原名 platform）
   # 复用方式：直接复制（见项目根 README.md）
   ```
3. 不做任何功能性改写；新增的多模态配置项在不破坏既有接口的前提下 **追加** 到 `RunConfig`（`vision_model`、`ocr_engine`）。

### agentkit/ 文件清单

| 文件 | 来源 | 说明 |
|------|------|------|
| `agentkit/__init__.py` | 新建（改名时重写） | 包入口 docstring |
| `agentkit/common/__init__.py` | dispatch-agent（原名 platform） | 统一导出 RunConfig / RunResult / TraceLogger 等 |
| `agentkit/common/config.py` | dispatch-agent | RunConfig 运行时配置 dataclass |
| `agentkit/common/db.py` | dispatch-agent | SQLite contextmanager get_db |
| `agentkit/common/result.py` | dispatch-agent | RunResult / RetrievalResult 数据类 |
| `agentkit/common/trace.py` | dispatch-agent | TraceLogger 结构化 JSON 日志 |
| `agentkit/data_platform/__init__.py` | dispatch-agent | 数据中台（待实现） |
| `agentkit/eval_platform/__init__.py` | dispatch-agent | 评测中台（待实现） |

### 架构收益

- **可移植**：任意机器 clone 即可运行，无需依赖同宿主机上的兄弟仓库；
- **无标准库冲突**：改名 agentkit 彻底消除与 Python `import platform` 的冲突；
- **可升级**：复制本身有"快照"价值——本仓库始终有一份 **当时可用的 agentkit 代码**，避免上游 breaking change 直接波及；
- **可追溯**：每个文件的来源注释 + README 选型表，构成架构决策记录（ADR）。

## 合成数据策略

全部测试图纸由 `scripts/gen_synthetic_drawings.py` 随机生成，位于 `data/synthetic/`。
内容合规保障、目录结构和重新生成方法见 [data/README.md](data/README.md)。

核心原则：
- **不复制任何真实图纸**，不出现任何企业名 / 真实产品名 / 真实图号体系；
- 引用的标准号仅限公开国标（GB/T 4458 系列、GB/T 16675 系列）；
- 程序可复现（固定随机种子）。

## 快速开始

```powershell
# 1. 建 venv + 安装
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"

# 2. 生成合成图纸（可选，仓库已提交 25 张）
python scripts/gen_synthetic_drawings.py -n 25

# 3. 跑测试（骨架阶段 0 个测试属正常）
pytest

# 4. 代码检查
ruff check . && ruff format --check .
```

## 合规红线（禁止事项）

- 仓库名 / 目录名 / README / 代码注释中 **不得出现** 任何甲方名称、真实产品名、真实项目名；
- 不得引用任何企业私有标准号；
- `data/` 下不得手动放入任何真实图纸。
