# 历史版本说明

以下内容记录 0.1.0 时期的设计与演示，功能状态和数字仅供历史参考。当前版本请查看仓库首页与 docs/platform.md。

# Drawing Review Agent | AI 智能审图助手

[数据中台 · 评测中台 · 安全风控中台](../docs/platform.md) · [本地运行记录](http://127.0.0.1:8011/platform)（启动服务后访问）


> AI-powered engineering drawing review agent with multimodal understanding, rule-based validation and human-in-the-loop orchestration.

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](../LICENSE)
[![CI](https://github.com/jiujiudongdong/drawing-review-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/jiujiudongdong/drawing-review-agent/actions/workflows/ci.yml)
[![Ruff](https://img.shields.io/badge/code%20style-ruff-000000.svg)](https://github.com/astral-sh/ruff)

## 从图纸开始

在本机启动后，打开 [审图工作台](http://127.0.0.1:8011/)。把 PDF、PNG 或 JPEG 拖进预览区，工作台自动审查第一页。点击下一页处理后续图纸。单文件最大 10 MiB。

```powershell
.\.venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8011 --no-proxy-headers --no-access-log
```

- **定位问题**　先看「待核对」。有相关图面文字时可定位、放大查看，不能定位时提示人工核对。原生 PDF 按页读取文字层，扫描页和图片走本机 OCR。接口另支持静态 SVG。
- **记录意见**　7 项自动检查涉及图号、比例、日期、尺寸候选和明细表。另有 3 项人工检查，分别核对孔槽数量、跨视图尺寸链、圆角关系。这些项目口径与标准条文分列。系统不会自动给出整图合格结论。
- **导出**　逐项选择复核结果，记录写入评测中台。点击「导出审查记录」下载已处理页面的 JSON，含证据位置、候选依据、复核结果及追踪编号。关闭页面或切换文件前先导出。
- **运行条件**　首次安装使用 Python 3.11+ 和 pip 安装当前项目。Windows 需相应的 OCR 语言包，其他系统可安装可选依赖 `.[ocr]`。勾选「本机视觉增强」才调用本机 Ollama 观察版面和清晰度。基础审查无需大模型。

## 历史静态演示

**① 静态 Demo 主界面** —— 上传图纸 → 图纸预览 → 规则检查结果 → 六节点执行轨迹（`demo/index.html?demo=1`）

<img src="../docs/images/demo-overview.png" width="820" alt="drawing-review-agent 静态 Demo 主界面">

**② 合成工程图预览** —— `data/synthetic/synthetic_drawing_001.svg`，含图框、标题栏、明细表、尺寸标注与元件编号，由脚本程序生成，不含任何真实企业图纸信息。

<img src="../docs/images/drawing-preview.png" width="560" alt="程序生成的合成工程图预览">

**③ 审图结果** —— 每条规则输出「现象 + 依据条款 + 严重度 + 证据」，只报现象，不下"合格 / 不合格"总判定。

<img src="../docs/images/review-result.png" width="820" alt="审图结果：规则 / 标准条款 / 状态 / 严重度 / 现象 / 证据">

**④ Agent 六节点执行轨迹** —— `preprocess → ocr → extract → rule_match → vision_reason → human_review`，每节点记录状态与备注。

<img src="../docs/images/agent-trace.png" width="820" alt="Agent 六节点执行轨迹">

> **历史截图** 来自旧版静态 Demo 的模拟 OCR 输出，仅展示界面布局。当前接口直接读取 SVG 文字，位图缺少 OCR 时拒绝写入模拟结果。最新运行情况请查看中台页面。

<details>
<summary>展开历史模拟记录（旧版本）</summary>

```
DIM-001 [warning] pass   字段 'dimensions' 存在 1 条，符合要求。        依据: GB/T 4458.4-2003 3.2.1  证据: 期望 ≥1，实际 1
PL-001  [info]    fail   字段 'parts_list' 为空，不符合要求。          依据: GB/T 4458.4-2003 6.2    证据: 期望 ≥1，实际 0
TB-001  [error]   fail   字段 'title_block.drawing_no' 值未填写。      依据: GB/T 4458.4-2003 5.1    证据: 期望非空，实际 None
TB-002  [warning] fail   字段 'title_block.scale' 值未填写。           依据: GB/T 4458.4-2003 5.1    证据: 期望非空，实际 None
TB-003  [warning] pass   字段 'title_block.date' 值填写。              依据: GB/T 4458.4-2003 5.1    证据: 期望非空，实际 '2026-12-14'
TB-004  [warning] fail   字段 'title_block.scale' 格式不符合 '^\d+[:：]\d+$'。  依据: GB/T 4458.4-2003 5.1
TB-005  [warning] pass   字段 'title_block.date' 格式符合 '^\d{4}-\d{1,2}-\d{1,2}$'。
```

节点轨迹：`preprocess: skipped_no_opencv` → `ocr: 4 lines` → `extract: drawing_no=None, dims=1` → `rule_match: 7 rules, 4 fails` → `vision_reason: 4 phenomena, need_human=True` → `human_review: decision=auto_pass`
</details>

> 输出为「现象 + 条款 + 等级」，**没有**"合格 / 不合格"总判定（设计见 [docs/adr/004-no-pass-fail-overall.md](../docs/adr/004-no-pass-fail-overall.md)）。

---

## 目录

- [效果展示](#效果展示)
- [项目背景](#项目背景)
- [核心功能](#核心功能)
- [系统架构](#系统架构)
- [Agent 工作流程](#agent-工作流程)
- [技术栈](#技术栈)
- [核心技术设计](#核心技术设计)
- [项目目录结构](#项目目录结构)
- [快速开始](#快速开始)
- [API 使用](#api-使用)
- [测试与评测](#测试与评测)
- [技术难点与解决方案](#技术难点与解决方案)
- [项目当前状态](#项目当前状态)
- [已知限制](#已知限制)
- [Roadmap](#roadmap)
- [数据来源与隐私声明](#数据来源与隐私声明)
- [License](#license)

---

## 项目背景

工程图纸审查是制造业的"合规闸门"：尺寸标注是否齐全、标题栏是否规范、明细表是否缺失——任何一处疏漏都可能造成返工或安全事故。传统人工审图存在三个痛点：

| 痛点 | 表现 |
|------|------|
| **重复劳动** | 大量时间花在"看图找要素"的机械核对上 |
| **标准分散** | 制图规范条文多、条款细，人工逐条对照效率低 |
| **责任风险** | 漏审的代价极高，但全自动判定又缺少可信依据 |

本项目探索的是 **"AI 提现象、规则给依据、人工做结论"** 的协同模式：机器负责看得全、找得准、查得快；人负责最终的裁量与签字。这也是当下企业级 AI Agent 落地的务实路线。

---

## 核心功能

| 功能 | 技术实现 | 状态 |
|------|----------|------|
| 图像预处理 | OpenCV：CLAHE 增强、Canny+Hough 倾斜矫正、四点透视矫正、长边缩放 | ✅ 已实现（依赖可选） |
| OCR 文本识别 | PDF 文字层 / Windows OCR / 可选 RapidOCR，异常提示复核 | ✅ 已实现 |
| 图纸要素抽取 | 标题栏 / 尺寸标注 / 元件编号 / 明细表结构化抽取，抽不到即 `None`，绝不脑补 | ✅ 已实现 |
| 声明式规则引擎 | 7 条公开国标规则（YAML 声明），统一评估器输出 pass / fail / not_applicable | ✅ 已实现 |
| 人工协同编排 | 纯 Python 六节点管线（preprocess → ocr → extract → rule_match → vision_reason → human_review），支持 interrupt 暂停与恢复 | ✅ 已实现 |
| 工具网关 | 工具注册表 + 四关风控（注入拦截 / 权限 / 限流 / 熔断）+ 三类执行器（HTTP / SQL / Script）+ 全量审计落库 | ✅ 已实现 |
| 结果追踪 | 每个节点记录 trace_id + 耗时；审计表按 trace_id 可还原完整调用链 | ✅ 已实现 |
| 合成数据生成 | 纯标准库生成带图框 / 标题栏 / 尺寸标注 / 元件编号 / 明细表的工程图 SVG（25 张） | ✅ 已实现 |
| 评测指标 | EDR / RHP / FPR / FNR 四项审图专属指标定义 + 系统侧提取率实测 | 🧪 指标已定义，ground truth 标注集待补 |
| FastAPI 服务 | 4 个接口：审图 / 工具调用 / 工具列表 / 评测 | ✅ 已实现 |
| 静态 Demo | 单页 HTML（内嵌 CSS/JS，零 CDN）：上传预览 / 规则结果表 / 节点轨迹；数据取自离线管线真实输出，支持 `?demo=1&focus=result` 分区截图 | ✅ 已实现 |

> ✅ 已实现：代码可用且有测试覆盖；🧪 实验性：骨架可用但依赖未完整验证。

---

## 系统架构

```mermaid
graph TB
    subgraph API["api/ — FastAPI"]
        R1["POST /review"]
        R2["POST /tools/{name}"]
        R3["GET /tools"]
        R4["POST /eval/run"]
    end

    subgraph Graph["app/graph — 编排管线"]
        N1[preprocess] --> N2[ocr] --> N3[extract] --> N4[rule_match]
        N4 --> N5[vision_reason] --> N6[human_review]
    end

    subgraph MM["app/multimodal — 多模态层"]
        M1[preprocess.py<br/>deskew/enhance/rectify/resize]
        M2[pages.py + agentkit/media.py<br/>原生文字或本地 OCR]
        M3[extract.py<br/>DrawingElements 抽取]
    end

    subgraph Rules["app/rules — 规则层"]
        RL[loader.py<br/>spec_rules.yaml]
        RE[engine.py<br/>evaluate → RuleResult]
    end

    subgraph GW["agentkit/tool_gateway — 工具网关"]
        G1[registry.py<br/>@register 装饰器]
        G2[guard.py<br/>注入/权限/限流/熔断]
        G3[executors.py<br/>HTTP/SQL/Script]
        G4[audit.py<br/>SQLite 审计落库]
    end

    subgraph Plat["agentkit — 平台层"]
        P1[common<br/>RunConfig/TraceLogger/get_db]
        P2[data_platform<br/>schema/parse/ingest/query]
        P3[eval_platform<br/>EvalRun + 指标定义]
    end

    R1 --> Graph
    R2 --> GW
    R3 --> GW
    R4 --> P3
    Graph --> MM
    Graph --> Rules
    Graph --> P2
    GW --> Plat
```

**设计原则**：

1. **分层解耦**——业务层（app/）不直接依赖平台层实现，通过稳定接口交互；
2. **按需加载**　安装项目基础依赖后可使用工作台。旧版离线管线可选装 OpenCV 和 PaddleOCR；
3. **失败可追溯**——所有工具调用（成功或失败）落审计库，支持 trace_id 全链路还原。

---

## Agent 工作流程

```mermaid
sequenceDiagram
    participant U as 用户/调用方
    participant P as Pipeline(app/graph)
    participant MM as 多模态层
    participant R as 规则引擎
    participant H as 人工复核
    participant DB as 数据中台/审计

    U->>P: 提交图纸(image_path)
    P->>MM: node_preprocess（CV 预处理，缺依赖跳过）
    P->>MM: node_ocr（识别文本，低置信度置空）
    P->>MM: node_extract（要素抽取，抽不到为 None）
    P->>R: node_rule_match（逐条规则评估）
    P->>P: node_vision_reason（只产出 现象+位置+候选条款）
    alt 存在 fail / not_applicable
        P->>H: interrupt 暂停（need_human=True）
        H-->>P: pass / manual_fix / re_run
    else 全部 pass
        P->>P: human_decision = auto_pass
    end
    P->>DB: 结构化结果入库 + 审计落库
    P-->>U: 现象 + 条款 + 复核等级 + trace_id
```

每个节点执行都记录 `NodeTrace(node, status, elapsed_ms, note)`，`ReviewState` 包含 `retry_count` 与 `human_decision`，支持从中断点恢复。

---

## 技术栈

| 技术 | 用途 | 选型理由 |
|------|------|----------|
| Python 3.11+ | 主语言 | 类型注解成熟（`X \| Y`），dataclass 生态完善 |
| FastAPI + Uvicorn | API 服务 | 原生异步、自动 OpenAPI 文档、类型驱动 |
| Pydantic v2 | 数据模型 | 可选依赖；缺失时降级为标准库 dataclass（API 一致） |
| OpenCV | 图像预处理 | 传统 CV 可解释、轻量、CPU 可跑（见 ADR-005） |
| PDFium / Windows OCR | 图纸预览与文字识别 | 非 Windows 可安装 RapidOCR。工作台拒绝模拟 OCR 结果 |
| SQLite | 数据中台 / 审计存储 | 零运维、单文件、事务完整 |
| PyYAML | 规则声明 | 规则即数据，业务方可读（见 ADR-003） |
| pytest + ruff | 测试与静态检查 | 社区标准工具链 |

> 编排层为**纯标准库实现**（无 LangGraph / LangChain 依赖）。节点-状态-中断的模型参考了 LangGraph 的设计理念，后续如需复杂图结构（分支/循环/子图）可平滑迁移（见 Roadmap）。

---

## 核心技术设计

### 1. 编号只信 OCR，不信视觉模型（ADR-002）

图号、尺寸、元件编号优先取自 PDF 文字层或本机 OCR。Windows OCR 不返回置信度，文字识别结果一律保留人工复核要求。视觉增强只提供版面观察，不能补数字。

### 2. 路径级缺失 vs 值级缺失（规则引擎语义边界）

规则评估区分两种"缺失"：

- **路径级缺失**（如整块标题栏没抽到）→ `not_applicable`，规则不适用；
- **值级缺失**（标题栏在，但图号字段为空）→ `fail`，这是真问题。

这条边界避免了"抽不到就默认放行"的危险行为（详见 [docs/pitfalls.md](../docs/pitfalls.md) P-04）。

### 3. 四关风控的工具网关

模型调用工具前必须过四关，任何一关失败短路返回：

```python
run_guards(tool_name, args, role, tenant)
# ① 注入拦截（SQL 片段 / XSS / 路径穿越正则）
# ② 权限过滤（admin 工具对普通角色拒绝）
# ③ 滑动窗口限流（默认 60 次/分钟/工具）
# ④ 错误率熔断（30% 错误率自动熔断 60s）
```

SQL 执行器还强制**模板化**：外部永远只能传模板名 + 参数，直接传 SQL 字符串一律拒绝。

### 4. 声明式规则引擎（ADR-003）

规则是 YAML 数据而非代码：

```yaml
- rule_id: TB-001
  standard: GB/T 4458.4-2003
  clause: 5.1
  type: must_exist
  target_field: title_block.drawing_no
  severity: error
```

新增一条规则只需加一段 YAML，引擎自动完成字段定位、类型判定与溯源输出。

### 5. 传统 CV 预处理（ADR-005）

倾斜矫正用霍夫直线取中位角度、透视矫正用轮廓四点近似——每一步可解释、可调参、CPU 毫秒级完成，不为此付出百 MB 级模型成本。

---

## 项目目录结构

```
drawing-review-agent/
├── agentkit/                      # 平台层（复制自共享平台层，见 ADR-001）
│   ├── common/                    #   RunConfig / RunResult / TraceLogger / get_db
│   ├── tool_gateway/              #   工具网关：registry / guard / executors / audit / api / mcp
│   ├── data_platform/             #   数据中台：schema 定义 + parser + ingest + query
│   ├── eval_platform/             #   SVG 覆盖率、门禁及历史
│   └── risk_platform/             #   上传校验、脱敏与风控记录
├── app/                           # 业务层
│   ├── multimodal/                #   preprocess / ocr / extract / models
│   ├── rules/                     #   loader + engine + data/spec_rules.yaml
│   ├── prompts/                   #   提示词模板（预留）
│   └── graph/pipeline.py          #   六节点编排管线
├── api/main.py                    # FastAPI 四接口
├── demo/index.html                # 静态 Demo（内嵌 CSS/JS，零 CDN）
├── docs/                          # metrics / pitfalls / ADR 决策记录
│   └── images/                    #   README 展示截图（Demo 与合成图纸实拍）
├── scripts/gen_synthetic_drawings.py   # 合成图纸生成器（纯标准库）
├── data/synthetic/                # 25 张合成图纸 SVG
├── tests/                         # pytest 单测 + 独立冒烟套件
├── .github/workflows/             # CI：lint / test / secret-scan / multimodal(手动)
├── pyproject.toml                 # 依赖与工具配置（单一事实来源）
└── .env.example                   # 环境变量模板（仅示例值）
```

---

## 快速开始

### 环境要求

- Python 3.11+
- 可选：本地 Ollama（版面观察），PaddleOCR（旧离线管线）

### 1. 克隆与安装

```powershell
# Windows PowerShell
git clone https://github.com/jiujiudongdong/drawing-review-agent.git
cd drawing-review-agent
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

```bash
# Linux / macOS
git clone https://github.com/jiujiudongdong/drawing-review-agent.git
cd drawing-review-agent
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### 2. 环境变量（可选）

```powershell
Copy-Item .env.example .env   # 默认值即可运行基础链路，无需真实密钥
```

### 3. 运行测试

```powershell
pytest -q
python tests\_smoke_tool_gateway.py      # 工具网关冒烟（37 项检查）
python tests\_smoke_tool_gateway_b.py    # 风控/API 冒烟（34 项检查）
python tests\_smoke_multimodal_a.py      # 多模态 A（17 项检查）
python tests\_smoke_multimodal_b.py      # 规则引擎（22 项检查）
python tests\_smoke_segment7.py          # 编排/平台（28 项检查）
```

### 4. 启动 API

```powershell
uvicorn api.main:app --reload --port 8011
# 或使用命令行入口（需安装成功）
drawing-review-api
```

交互式文档：http://127.0.0.1:8011/docs

### 5. 打开静态 Demo

```powershell
start demo\index.html
```

打开后在浏览器地址栏追加查询参数即可进入演示 / 分区视图（本页顶部截图即 `?demo=1`）：

| 参数 | 作用 |
|------|------|
| `?demo=1` | 自动载入合成图纸、渲染审图结果与节点轨迹（用于演示 / 截图） |
| `&focus=result` | 只显示审图结果卡片 |
| `&focus=audit` | 只显示 Agent 节点轨迹卡片 |
| `&focus=upload` | 只显示上传与预览卡片 |

### 6. 生成合成图纸

```powershell
python scripts/gen_synthetic_drawings.py -n 25
```

### 环境变量说明

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | 模型服务地址（本地 Ollama，生产可换 vLLM） |
| `MODEL_NAME` | `qwen2.5:7b-instruct` | 文本 / 生成模型 |
| `VISION_MODEL` | `qwen3-vl:2b` | 可选本机视觉模型，需支持图片输入和结构化输出 |
| `OCR_ENGINE` | `paddleocr` | 只用于旧离线管线，工作台独立选择引擎 |
| `IMAGE_MAX_SIDE` | `1280` | 预处理图片长边上限（像素） |
| `OCR_CONF_THRESHOLD` | `0.6` | OCR 置信度阈值，低于即置空标记人工复核 |
| `SQLITE_PATH` | `data/app.db` | SQLite 数据文件（自动 gitignore） |
| `QDRANT_PATH` | `data/qdrant` | 向量库目录（预留） |
| `TRACE_ID` | 空 | 可选固定 trace_id，留空自动生成 |

---

## API 使用

### ① 审图：`POST /review`

上传图纸，返回现象 + 条款 + 复核等级：

```bash
curl -X POST http://127.0.0.1:8011/review \
  -F "file=@data/synthetic/synthetic_drawing_001.svg"
```

响应结构（以下示例表示缺少图号时的分支）：

```json
{
  "ok": true,
  "trace_id": "9f3c2a1b4d5e",
  "data": {
    "phenomena": [
      {
        "phenomenon": "字段 'title_block.drawing_no' 值未填写。",
        "location": "期望非空，实际 None",
        "candidate_clauses": ["GB/T 4458.4-2003 5.1"]
      }
    ],
    "rule_results": [
      {"rule_id": "TB-001", "standard": "GB/T 4458.4-2003", "clause": "5.1",
       "status": "fail", "severity": "error", "message": "...", "evidence": "..."}
    ],
    "human_decision": "pending_review",
    "record_id": "1"
  }
}
```

### ② 调用工具：`POST /tools/{name}`

```bash
curl -X POST http://127.0.0.1:8011/tools/query_spec_clause \
  -H "Content-Type: application/json" \
  -d '{"standard": "GB/T 4458.4-2003", "clause": "3.3.2"}'
```

### ③ 工具列表：`GET /tools`

返回 OpenAI function-call 兼容 schema（不暴露内部实现字段）。

### ④ 评测：`POST /eval/run`

对 `data/synthetic/` 实际跑管线并返回系统侧提取统计；需要人工标注的四项指标（EDR/RHP/FPR/FNR）返回 `null` 而非虚构数值。

所有接口统一错误结构 `{ok, msg, code}`，异常转人话，无 500 透穿。

---

## 测试与评测

### 历史基线（浏览器工作台改造前，Windows + Python 3.12，2026-12-17）

| 项目 | 结果 |
|------|------|
| pytest 单元测试 | **22 passed, 0 failed**（真实运行） |
| 冒烟套件 5 组 | **全部通过**（37 + 34 + 17 + 22 + 28 项检查，共 138 项） |
| `compileall` 全量编译 | 通过 |
| ruff check / format（43 个 Python 文件） | **0 问题，格式全部通过**（本地 ruff 二进制受机器文件过滤驱动干扰，改用 stdin 通道逐文件校验） |
| `pip install -e ".[dev]"` | 成功，`pip check` 无冲突 |

### 评测指标（定义见 docs/metrics.md）

| 指标 | 含义 | 状态 |
|------|------|------|
| EDR 要素检出率 | 图号 / 尺寸 / 明细表各自检出比例 | 定义完成；待人工标注集 |
| RHP 规则命中准确率 | 规则判定与人工结论一致率 | 定义完成；待人工标注集 |
| FPR 误报率 | 人工 pass 但系统 fail 的占比 | 定义完成；待人工标注集 |
| FNR 漏报率 | 人工 fail 但系统放行的占比（最危险） | 定义完成；待人工标注集 |

> 未提供人工标注 ground truth 前，四项指标不输出数值（返回 null），**不虚构评测结果**。

---

## 技术难点与解决方案

| 难点 | 方案 | 证据 |
|------|------|------|
| SQLite Row 无 description 属性，读取列名易错 | 统一 `cur.description` + 按列名 zip 成 dict | docs/pitfalls.md P-01 |
| YAML 把条款号 `5.1` 解析成 float，与 fallback 路径语义不一致 | loader 强制 `str()` 归一化 | docs/pitfalls.md |
| 路径级缺失与值级缺失混判导致"抽不到就放行" | 引擎区分两种缺失语义 | docs/adr/003、pitfalls P-04 |
| 视觉模型数字幻觉风险 | 编号只信 OCR，低置信度置空 + 人工复核 | docs/adr/002 |
| 全自动判定缺乏责任兜底 | 只输出现象 + 条款 + 等级，人工做结论 | docs/adr/004 |
| 依赖缺失导致整个模块不可导入 | 全部可选依赖 try/except 守卫 + mock 降级 | 各模块 `_HAS_*` 标志 |
| 闭包循环变量晚期绑定 | 默认参数绑定避免 B023 | mcp_server.py |

---

## 项目当前状态

- **已实现**：完整六节点管线、规则引擎（7 条公开国标规则）、工具网关（含四关风控）、审计链路、数据中台、评测中台、安全风控中台及 FastAPI 接口、合成数据生成器、CI。
- **实验性**：MCP server 骨架（`tools/list` 与 `tools/call` 尚未实现）、评测指标（缺人工标注集）、vision_reason 接真实视觉模型（未接入 Ollama 实测）。
- **尚未验证**：PaddleOCR 真实识别效果、OpenCV 预处理真实效果（这两个旧管线组件不参与当前工作台 OCR）。
- **后续计划**：见 Roadmap。

---

## 已知限制

1. 文字与图像混合的 PDF 页优先取文字层，扫描区域可能漏读。密集小字、旋转标注、无单位尺寸与复杂明细表须对照原件。
2. 版面观察接口已接入本机 Ollama，尚未实测真实模型效果。规则结果独立于视觉模型。
3. 评测四项指标缺人工标注 ground truth，暂不输出数值。
4. 规则库仅有 7 条项目规则，标准编号与条款均为待核实的候选依据。
5. 限流与熔断状态为进程内内存实现，多实例部署需换 Redis 等共享存储。
6. 旧版 demo/index.html 为静态页面，与当前服务首页分开：展示的是离线管线真实输出的快照，上传本地文件只会预览、不会真实送审。

---

## Roadmap

- [ ] 使用本机 Ollama 模型实测版面观察效果
- [ ] 安装并验证 PaddleOCR / OpenCV 真实效果
- [ ] 构建带人工标注的合成数据集，产出首批真实评测指标
- [ ] 编排层迁移到 LangGraph（支持分支 / 循环 / 子图 / checkpoint 持久化）
- [ ] MCP server 完整实现（tools/list、tools/call 协议）
- [ ] 限流 / 熔断状态外置（Redis），支持多实例
- [x] 新工作台对接 /review 与 /review/feedback

---

## 数据来源与隐私声明

- `data/synthetic/` 下 25 张图纸**全部为程序生成**（`scripts/gen_synthetic_drawings.py`，纯标准库），不含任何真实企业图纸、客户资料或私有图号体系。
- 引用的标准号仅限**公开国家标准**（GB/T 4458.4-2003、GB/T 16675.2-2012、GB/T 4458.6-2003）。
- 仓库不包含任何真实密钥、内网地址或生产配置；`.env` 仅提交示例模板。
- 若发现任何敏感信息，请通过 [SECURITY.md](../SECURITY.md) 渠道反馈。

---

## License

[MIT](../LICENSE)
