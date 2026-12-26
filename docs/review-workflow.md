# 复核恢复与下一项建议

## 三分钟验证

1. 打开 [本地工作台](http://127.0.0.1:8011/)，选择 [合成图纸](../examples/drawing.pdf) 并翻至第二页。
2. 点击「定位下一项待复核」。命中异常时优先显示该项，存在可靠坐标时同时缩放定位。界面调用 `POST /tools/review_queue`，传入本页审图接口返回的 `review_trace`。工具只建议下一步，复核选择由用户提交。
3. 为一项选择「已核对无误」，等待保存提示。刷新或重启后重新选择相同文件并打开第二页，确认进度恢复。恢复时重新提取证据，首次打开依然从第一页开始。导出的 JSON 只包含本次打开并处理过的页。
4. 可以在两个窗口同时打开同一页测试并发。第二个窗口尝试用旧版本改写同一条记录时收到 HTTP 409，重新审查当前页后可看到新值。重复提交相同选择不会产生额外的评测事件。

## 报告与导出版本

逐页工作台提供可独立打开的 HTML 报告和结构化 JSON。二者都只包含本次处理过的页，按页码排序。报告列出处理页数、未复核项、确认问题、证据和意见。下载后的文件是当时的快照，后续修改不会同步。

导出前浏览器用 POST /review/check-export 提交每页审查编号和各规则修订号，服务端在同一数据库读事务中核对。任一页的版本或规则集合与数据库不一致时，返回 409 和过期页在请求中的下标，浏览器提示对应页码并中止下载。检查只保证核对时的修订一致性，不签署报告，也不判断整图合格。

安装 browser 可选依赖与 Chromium 后，运行 python -m scripts.check_report_browser。使用 Edge 时追加 --channel msedge。脚本会启动临时服务和独立数据库，验证部分导出、跨窗口修改、刷新恢复、两种下载及打印。

## 存储与边界

本机工作台采用单用户模型。使用同一个 SQLite 数据库的访问者共享复核状态，请勿暴露到公网。检查点表只保存摘要、追踪号、规则编号、优先级、选择和修订号。提取模块仍会按原逻辑存储解析字段和 OCR 文字。图片、证据或处理配置变化时会创建独立的检查点。更换文件名不会使内容相同的文件丢失复核进度。

每次 `POST /review` 创建独立追踪号。可选查询参数 `resume_trace_id` 用于要求快照一致，若不一致会返回 `ok=false` 和 `STALE_REVIEW`。提交 `POST /review/feedback` 时传入 `trace_id`、`rule_id`、`decision` 和最新的 `revision`，首次为 0。修订和评测事件在一个事务内写入。全部检查项已复核也不会自动给出整图合格结论。

## 只读 MCP

在项目根目录安装 `python -m pip install -e ".[dev,mcp]"`。客户端通过 stdio 启动以下命令，工作目录设置为仓库根目录，使用该环境的 Python。若工作台已配置 `SQLITE_PATH`，客户端必须指定相同的数据库路径。

```json
{
  "mcpServers": {
    "drawing-review": {
      "command": "python",
      "args": ["-m", "agentkit.tool_gateway.mcp_server"]
    }
  }
}
```

- `review_queue` 接收 `review_trace`，返回 total、reviewed、confirmed、pending、next 和 reason。编号在已导出 JSON 的 reviewed_pages 中可查。
- `query_spec_clause` 接收 standard 和 clause。来源限于仓库演示样本，结果标记 synthetic，不能作为真实标准。
- HTTP 主应用和 MCP 共用参数与风险检查、限流、熔断反馈和风险事件审计。内存限流和熔断按进程生效。MCP 不提供写入、脚本或任意网络调用。

运行 `python -m pytest -q tests/test_review_resume.py`。安装 MCP 依赖后，测试会启动真实 stdio 进程，通过 SDK 完成握手、工具发现、正常与错误调用，并与 HTTP 的队列结果核对。
