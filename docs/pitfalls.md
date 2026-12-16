# 本项目踩坑十条

> 全部来自真实运行轨迹（非通用"如何写 Python"式内容）。
> 格式：**现象 → 根因 → 改法**。

---

## P-01 · sqlite3.Row 没有 description 属性（SQLite3 版本差异）

**现象**：`rows[0].description` 抛 `AttributeError: 'sqlite3.Row' object has no attribute 'description'`。
**根因**：sqlite3.Row 只表示一行数据，描述信息挂在 `Cursor.description` 上。
**改法**：统一改成 `cur.description`，每次 fetchall 前先 `cur.execute(...)` 拿到游标。

## P-02 · guard.py 正则 VERBOSE 模式 compile 失败

**现象**：`re.error: missing ), unterminated subpattern at position 67`。
**根因**：VERBOSE 模式里带注释的分组嵌套 + 引号数量不匹配。
**改法**：改单行非 VERBOSE 模式，不用嵌套注释，把 pattern 拆成 `|` 拼接。

## P-03 · 演示工具 ok=False 但 executor 没问题

**现象**：`execute_tool` 调用 `query_spec_clause` 返回 `ok=False`，但 executor 代码本身能直接调用返回成功。
**根因**：`@register(target="sql")` 把工具路由到了 SqlExecutor 分支（要模板名 + 参数 dict），而演示工具的 executor 是普通 Python 函数（direct target）。
**改法**：演示工具全部 `target="direct"`，只有真正走 SQL 模板的执行器才标 target="sql"。

## P-04 · engine 把路径级缺失和值级缺失混在同一短路

**现象**：`title_block.date=None`（路径可达，值缺失）被判 `not_applicable`（应判 `fail`）。
**根因**：`if err or value is None` 把"父级 None → 路径取不到"和"字段本身 None"两类情况都短路成 not_applicable。
**改法**：拆两段：`if err → not_applicable`；`value=None 继续往下`交给 `non_empty / min_length_1` 语义自己判。

## P-05 · node_human_review 没把 decision 写回 state

**现象**：人工复核 mock 传入 `"manual_fix"`，但 `state.human_decision` 仍是 None。
**根因**：decision 只写进了 NodeTrace.note，漏了 `state.human_decision = decision`。
**改法**：在 NodeTrace 之前加一行赋值。

## P-06 · PowerShell heredoc 在 git commit 里解析失败

**现象**：commit message 里的 heredoc 被 PowerShell 当成重定向，导致整条命令崩。
**根因**：PowerShell 的 heredoc (`<<'EOF'`) 只在 bash/zsh 生效，pwsh 里语法不同。
**改法**：Windows 环境多行 commit message 用 `git commit -m "line1" -m "line2" -m "line3"` 多段形式，不用 heredoc。

## P-07 · FastAPI 在沙箱 import 失败 → 整个 agentkit 崩

**现象**：`python -c "from agentkit.tool_gateway.api import app"` 抛 ImportError，整个模块树 import 失败。
**根因**：`from fastapi import FastAPI` 是顶层无条件 import，Pydantic 也没有守卫。
**改法**：`try: import fastapi except ImportError: _HAS_FASTAPI=False`，fastapi / pydantic / httpx / paddleocr / cv2 全部这样处理，缺依赖时只降级 app=None 或 mock 返回。

## P-08 · pytest 被 pyproject addopts 绑死 + 本机缺插件

**现象**：`pytest --cov` 失败，报"找不到 xxx 插件"，项目级 addopts 里写了 `-p pytest-xxx`。
**根因**：pyproject.toml 的 `[tool.pytest.ini_options] addopts` 是全局生效的，本机没装插件就崩。
**改法**：用 `pytest -o addopts=""` 或改 `pytest.ini` 让 addopts 可覆盖；对本项目直接用 pytest.ini 里显式列出的可选项。

## P-09 · audit 表列名写死导致列序错位（经验教训复用）

**现象**：（本项目未来踩坑预警）如果 `INSERT INTO t (a, b)` 但 `SELECT *` 用硬编码下标取列，schema 改列序就读错位。
**根因**：SQLite 返回 Row 按 schema 顺序；如果用 `rows[0].col1` 可以，但用下标就容易混。
**改法**：写入时显式指定列名，读取时 `cols=[d[0] for d in cur.description]; dict(zip(cols, row))`，**禁止硬编码下标**。

## P-10 · .gitignore 模式不匹配（data/*.db 写了但没生效）

**现象**：测试生成的 `data/audit_smoke.db` 进了 git。
**根因**：初始 .gitignore 只写 `data/*.sqlite / data/*.sqlite3`，测试写的是 `.db` 后缀。
**改法**：补 `data/*.db`；同时约定所有 SQLite 库都走 `agentkit.common.db.get_db` 的 `SQLITE_PATH` 环境变量，统一后缀。
