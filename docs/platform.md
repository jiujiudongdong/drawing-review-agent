# AI 审图中台

在项目根目录运行下列 PowerShell 命令，打开 [审图运行记录](http://127.0.0.1:8011/platform)。

```powershell
.\.venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8011 --no-proxy-headers
```

在另一个终端进入同一目录，依次执行审图和批量评测。

```powershell
curl.exe -F "file=@data/synthetic/synthetic_drawing_001.svg" http://127.0.0.1:8011/review
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8011/eval/run -ContentType 'application/json' -Body '{"limit":25}'
```

| 中台 | 当前处理 |
|---|---|
| 数据 | 解析 PDF 原生文字、静态 SVG 文字或扫描页及 PNG/JPEG 的 OCR 输出，保存内容指纹、字段、来源及缺项。质量分是图号、尺寸、明细表三类中有输出的比例乘 100。 |
| 评测 | 按追踪号登记人工复核反馈。批量评测处理合成 SVG。图号、尺寸、明细表覆盖率默认门槛分别为 90%、90%、80%。异常样本计入分母并导致门禁失败。 |
| 安全风控 | 检查类型、主动内容和敏感文字，工具调用保留原有权限、限流、熔断及注入检查。缺项、规则失败、不可判定或低置信度会要求复核。 |

SVG 直接提取 XML 文字，尺寸线、圆圈序号和明细表识别针对仓库样图布局。未解析任意 CAD 几何、图层可见性和复杂变换。Windows 位图使用系统 OCR，其他系统安装可选 OCR 依赖。审图接口沿用 `ok` 与 `code` 返回格式，调用方要检查 `ok`。

评测可传 `{"limit":10,"thresholds":{"drawing_no":1.0}}`，limit 范围 1~100。字段覆盖率只说明有输出，不能推断审图准确率或图纸是否合格。缺少人工标注时 EDR、RHP、FPR、FNR 均为 null。

## 审图工作台

浏览器打开 [首页](http://127.0.0.1:8011/)，或向 POST /review 发送 multipart 表单，包含 file、从 1 开始的 page 和可选 use_vision。每次处理一页，JPEG 预览和文字坐标基于同一画布，长边最多 2400 像素。可用 POST /review/feedback 提交 trace_id、rule_id 和 decision。刷新页面后可查中台事件，当前不恢复图纸或导出会话。

自动规则只检查可提取字段及部分格式。合并数量、从内圆角推算外圆角等项目口径单列为人工项。尺寸候选包括带 mm、直径符号的文字，以及 PDF 中紧邻水平尺寸线中心、两端均有短竖线的数值。未标单位时保留空值。复杂图层、斜线、箭头和光栅图中的无单位尺寸仍可能漏检。预览、导出文件、SQLite 中的原始文字及结构化字段都可能包含业务信息，仅使用获准的脱敏材料。原图与预览不写入事件账本。

## 查看运行记录

服务启动后打开 `/platform`。页面展示数据、评测、风控三类记录。点击追踪编号可联查同一请求。首次使用时记录为空，不会自动回填旧业务数据。

- `GET /platform/overview?limit=10` 返回每类的总数、各状态数量及最近记录，limit 范围为 1~100。传 `trace_id` 筛选单次请求。请使用不含业务信息的随机编号。
- 账本使用本仓库 `SQLITE_PATH` 指定的 SQLite 库，默认 `data/app.db` 的 `platform_events` 表。两个项目须使用不同数据库。仅写入摘要和原因码，不在账本保存图纸、原文、问答或密钥。业务索引、结构化结果和报告另行保存。
- 默认只允许通过回环地址查询账本。配置环境变量 `PLATFORM_READ_KEY` 后，查询时须提供 `X-Platform-Key`，也可在页面输入。该密钥只保护查询接口。请在本机启动，勿直接暴露到公网。
- 单文件内容上限为 10 MiB。风控匹配部分手机、身份证号、邮箱、凭据及中英文提示注入模式，可能误拦或漏拦。仅用于已授权的合成或脱敏数据，不能替代正式鉴权、人工核验和隐私审查。
- `pending_review` 表示需要人工处理。同一页的人工选择可在 SQLite 中恢复。已处理全部检查项不代表整图合格，未接入外部工单和审批。

## 代码位置

数据与质量处理在 `agentkit/data_platform/`，指标与门禁在 `agentkit/eval_platform/`，风险策略在 `agentkit/risk_platform/`。三个模块在 `api/main.py` 的业务接口中串联，通过 `agentkit/common/platform.py` 写入事件。页面和只读接口位于 `api/platform.html`、`api/platform.py`。
