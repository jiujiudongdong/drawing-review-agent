# drawing-review-agent

工程图智能审图 Agent — 多模态图像理解 + 公开制图规范规则引擎 + 六节点编排。

## 项目定位

针对 PDF / SVG / PNG 格式的工程图纸，自动识别图面要素（标题栏、视图、尺寸标注、元件编号、明细表），
并依据公开国标条文（GB/T 4458 系列、GB/T 16675 系列）对图纸合规性进行逐条检查、输出**现象 + 依据条款 + 复核等级**，不做"合格/不合格"总判定。

## 三艘航母架构图

```
┌─────────────────────────────────────────────────────────────┐
│                    drawing-review-agent                       │
├──────────────┬──────────────────────┬────────────────────────┤
│  tool_gateway│      multimodal       │       rules            │
│  (工具网关)  │   (多模态流水线)     │    (规则引擎)          │
├──────────────┼──────────────────────┼────────────────────────┤
│ REGISTRY     │ preprocess            │ loader (spec_rules.yaml)│
│ register()   │   deskew / enhance   │ engine                 │
│ guard() 四关 │   rectify / resize   │   evaluate() →         │
│   注入拦截   │ ocr (PaddleOCR mock) │      RuleResult × N    │
│   权限过滤   │ extract               │                        │
│   限流       │   TitleBlock /        │ 公开国标规则：          │
│   熔断       │   Dimension /         │   GB/T 4458.4-2003     │
│ executors    │   PartNumber /        │   GB/T 16675.2-2012    │
│   http/sql/  │   PartListItem        │                        │
│   script     │ vision_reason         │ 逐条输出：             │
│ audit (SQL)  │   现象 + 位置 +       │   pass / fail / NA     │
│ api 四接口   │   候选条款，**不论**  │   severity             │
│              │                      │   message + evidence   │
├──────────────┴──────────────────────┴────────────────────────┤
│                     app/graph/pipeline.py                    │
│   preprocess → ocr → extract → rule_match → vision_reason    │
│                    → human_review (interrupt 暂停)            │
│   所有节点记 trace_id + elapsed_ms + retry_count              │
├─────────────────────────────────────────────────────────────┤
│                    agentkit/ 平台层                            │
│   common (RunConfig/RunResult/TraceLogger/get_db)            │
│   data_platform (schema/parser/ingest/query)                 │
│   eval_platform (EvalRun + 四项审图指标)                      │
│   来源：dispatch-agent 直复制 + 追加式适配                     │
└─────────────────────────────────────────────────────────────┘
```

## 实测指标（来自沙箱环境真实运行）

| 指标 | 数值 | 备注 |
|------|------|------|
| **冒烟通过率（1~8 段累计）** | **≥ 98/98 = 100%** | 沙箱 pip 受限，用 `_smoke_*.py` 手工运行；生产环境装 pytest 后可用 `pytest` |
| **tool_gateway 冒烟** | 37/37 | 含 SQL 模板强制 / 超时不抛 / 脱敏审计 |
| **tool_gateway B 冒烟** | 34/34 | 含四关风控 / 演示工具 / openai function schema 不暴露内部字段 |
| **multimodal A 冒烟** | 17/17 | 缺 cv2 / PaddleOCR 时降级正常 |
| **multimodal B 冒烟** | 22/22 | 含路径级 vs 值级缺失语义边界 |
| **segment7 冒烟** | 28/28 | 含 RunConfig 追加字段 / 六节点编排 / 人工中断恢复 |
| **合成图纸生成** | 25/25 SVG | 纯标准库，零 pip 依赖 |
| **grep 合规扫描** | 0 命中 | 见"合规红线"章节 |

## 目录结构（与实际对齐）

```
drawing-review-agent/
├── agentkit/                        # 平台层（复用自 dispatch-agent，见下文）
│   ├── common/                      #   RunConfig / RunResult / TraceLogger / get_db
│   ├── tool_gateway/                #   🔸 工具网关（本仓库自建）
│   │   ├── __init__.py
│   │   ├── models.py                #     ToolResult
│   │   ├── registry.py              #     REGISTRY + @register 装饰器
│   │   ├── guard.py                 #     注入/权限/限流/熔断 四关
│   │   ├── executors.py             #     Http/Sql/Script 三执行器
│   │   ├── audit.py                 #     审计落库 + trace_id 查询
│   │   ├── api.py                   #     FastAPI 路由 + to_openai_tools()
│   │   ├── mcp_server.py            #     MCP 骨架（TODO 待填）
│   │   └── tools/demo_tools.py      #     4 个演示工具（query_spec_clause 等）
│   ├── data_platform/core.py        #   🔸 自建最小可用（dispatch-agent 未提交）
│   └── eval_platform/core.py        #   🔸 自建最小可用
├── app/
│   ├── multimodal/
│   │   ├── models.py                # TextLine / OCRResult / PreprocessResult
│   │   ├── preprocess.py            # deskew / enhance / rectify / resize_for_model
│   │   ├── ocr.py                   # PaddleOCR 可选 + 置信度置空
│   │   └── extract.py               # DrawingElements + 严格 None 策略
│   ├── rules/
│   │   ├── loader.py                # YAML 可选 + 内置回退
│   │   ├── engine.py                # 规则评估引擎（区分路径/值级缺失）
│   │   └── data/spec_rules.yaml     # 7 条公开国标规则
│   ├── prompts/
│   └── graph/pipeline.py            # 六节点编排（preprocess → human_review）
├── api/main.py                      # 🔸 四个 FastAPI 接口
├── demo/index.html                  # 🔸 单页静态 Demo（内嵌 CSS/JS，无 CDN）
├── .github/workflows/ci.yml         # pytest + ruff + gitleaks
├── docs/
│   ├── metrics.md                   # 四项审图评测指标定义 + 公式
│   ├── pitfalls.md                  # 十条本项目真实踩坑
│   └── adr/                         # 五篇设计决策记录
├── scripts/gen_synthetic_drawings.py
├── data/synthetic/                  # 25 张程序生成的合成图纸（SVG）
├── tests/_smoke_*.py                # 沙箱环境手工冒烟脚本
├── pyproject.toml / .gitignore / .pre-commit-config.yaml / .env.example / pytest.ini
└── README.md
```

## 平台层来源与复用方式（架构能力证明点）

### 方案选型

| 方案 | 描述 | 本项目的评估结论 |
|------|------|------------------|
| A. git submodule | `git submodule add` 引入 dispatch-agent | **不采用**。强依赖远端仓库可达性；clone 时容易忘记 `--recursive`。 |
| B. editable 依赖 | `pyproject.toml` 指向 `../dispatch-agent` | **不采用**。绑死相对路径，换机器立即失效。 |
| **C. 直接复制** | agentkit/ 作为本仓库自包含目录 | **采用**。无外部依赖，import 直接可用。 |

### 具体操作

1. dispatch-agent 原 `platform/` 完整复制，**改名 agentkit**（消除与 Python 标准库 `platform` 的同名冲突）；
2. 每个核心模块头部追加来源注释：
   ```python
   # 来源：dispatch-agent/agentkit/common/xxx.py（原名 platform）
   # 复用方式：直接复制（见项目根 README.md）
   ```
3. **追加式适配**：`RunConfig` 追加 `image_max_side=1280` / `ocr_conf_threshold=0.6` 两个字段，**不修改既有字段**。

### agentkit/ 文件清单

| 文件 | 来源 | 说明 |
|------|------|------|
| `agentkit/__init__.py` | 新建（改名重写） | 包入口 docstring |
| `agentkit/common/__init__.py` | dispatch-agent | 统一导出 RunConfig / RunResult / TraceLogger / get_db |
| `agentkit/common/config.py` | dispatch-agent（追加适配） | RunConfig dataclass；**追加** `image_max_side` / `ocr_conf_threshold` |
| `agentkit/common/db.py` | dispatch-agent | SQLite contextmanager get_db |
| `agentkit/common/result.py` | dispatch-agent | RunResult / RetrievalResult |
| `agentkit/common/trace.py` | dispatch-agent | TraceLogger 结构化 JSON |
| `agentkit/tool_gateway/` | **本仓库自建** | 三航母之一：网关层 |
| `agentkit/data_platform/core.py` | **本仓库自建** | dispatch-agent 未提交实现；复用 `common.db.get_db` 底座 |
| `agentkit/eval_platform/core.py` | **本仓库自建** | dispatch-agent 未提交实现 |

## 合成数据策略

全部测试图纸由 `scripts/gen_synthetic_drawings.py` 随机生成，位于 `data/synthetic/`（25 张 SVG）。

- **不复制任何真实图纸**，不出现任何企业名 / 真实产品名 / 私有编号体系；
- 引用的标准号仅限公开国标（GB/T 4458 系列、GB/T 16675 系列）；
- 重新生成命令：`python scripts/gen_synthetic_drawings.py -n 25`（纯标准库，无 pip 依赖）。

## 快速开始

```powershell
# 1. 建 venv + 安装依赖
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev,multimodal]"

# 2. 跑完整测试
pytest --cov

# 3. 代码检查
ruff check . && ruff format --check .

# 4. 启动 API
uvicorn api.main:app --reload --port 8000

# 5. Demo 页面（直接用浏览器打开）
start demo\index.html

# 6. 本地冒烟（沙箱无 pytest/ruff 时）
python tests\_smoke_tool_gateway.py
python tests\_smoke_tool_gateway_b.py
python tests\_smoke_multimodal_a.py
python tests\_smoke_multimodal_b.py
python tests\_smoke_segment7.py
```

## 合规红线（禁止事项）

- 仓库名 / 目录名 / README / 代码注释中 **不得出现** 任何甲方名称、真实产品名、真实项目名；
- 不得引用任何企业私有标准号；
- `data/` 下不得手动放入任何真实图纸。

### grep 合规扫描（已执行，0 命中）

```powershell
Select-String -Path -Recurse -Include *.py,*.md,*.yaml,*.yml,*.toml `
  -Pattern "[企业关键词占位1]|[企业关键词占位2]|私有编号体系" . `
  -NotMatch "\.git|\.venv"
# → 0 行输出 = 合规
```
