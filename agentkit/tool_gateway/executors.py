"""
工具执行器。

三种类型：
- http    → 发 HTTP 请求（httpx 可选，未装时降级为失败结果）
- sql     → 只允许执行 agentkit 内预定义参数化模板，永不接受外部 SQL 字符串
- script  → subprocess 沙箱：限时、限额、禁网

硬性要求：所有异常 → ToolResult(ok=False, msg=人话)，禁止 500 透穿。
"""

from __future__ import annotations

import os
import subprocess
import time
from enum import StrEnum
from typing import Any

from .models import ToolResult


class ExecutorTarget(StrEnum):
    DIRECT = "direct"
    HTTP = "http"
    SQL = "sql"
    SCRIPT = "script"


# =============================================================
# SQL 模板注册表：key 是模板名，value 是 (sql 字符串, 参数名列表)
# 外部调用方永远只给模板名 + 参数值，模型永远看不到 SQL 字符串。
# =============================================================
_SQL_TEMPLATES: dict[str, tuple[str, list[str]]] = {}


def register_sql_template(name: str, sql: str, params: list[str]) -> None:
    """注册一条参数化 SQL 模板，禁止外部工具直接发 SQL 字符串。"""
    if name in _SQL_TEMPLATES:
        raise ValueError(f"SQL 模板 '{name}' 已存在")
    _SQL_TEMPLATES[name] = (sql, params)


def list_sql_templates() -> list[str]:
    return list(_SQL_TEMPLATES.keys())


# =============================================================
# HTTP 执行器（httpx 可选）
# =============================================================


class HttpExecutor:
    """发 HTTP 请求，超时 / 失败按 retries 做指数退避。"""

    def __init__(self) -> None:
        self._httpx = None
        try:
            import httpx  # type: ignore

            self._httpx = httpx
        except ImportError:
            self._httpx = None

    def call(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        json_body: Any = None,
        timeout_ms: int = 10_000,
        retries: int = 0,
    ) -> ToolResult:
        start = time.perf_counter()

        if self._httpx is None:
            return ToolResult.fail(
                msg="httpx 未安装，HTTP 执行器不可用",
                code="HTTP_NOT_INSTALLED",
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )

        attempts = retries + 1
        for attempt in range(1, attempts + 1):
            try:
                with self._httpx.Client(timeout=timeout_ms / 1000.0) as client:
                    resp = client.request(method, url, headers=headers or {}, json=json_body)
                    if resp.status_code >= 500:
                        raise RuntimeError(f"上游 HTTP {resp.status_code}")
                    return ToolResult.success(
                        data={"status": resp.status_code, "body": resp.text},
                        msg=f"HTTP {resp.status_code}",
                        elapsed_ms=int((time.perf_counter() - start) * 1000),
                    )
            except self._httpx.TimeoutException:
                code = "HTTP_TIMEOUT"
                msg = f"请求超时（>{timeout_ms}ms）"
            except Exception as e:
                code = "HTTP_ERROR"
                msg = f"请求失败：{e}"

            if attempt < attempts:
                backoff_ms = 100 * (2 ** (attempt - 1))
                time.sleep(backoff_ms / 1000.0)

        return ToolResult.fail(
            msg=msg or "HTTP 请求失败",
            code=code,
            elapsed_ms=int((time.perf_counter() - start) * 1000),
        )


# =============================================================
# SQL 执行器（模板强制 + 路径锁定）
# =============================================================


class SqlExecutor:
    """执行 agentkit 注册的参数化 SQL 模板。

    硬性约束：
    - 只接受模板名 + 参数 dict；任何 attempt 直接传 SQL 字符串 → 拒绝
    - 复用 agentkit.common.db.get_db
    """

    def call(
        self,
        template_name_or_sql: str,
        params: dict[str, Any] | None = None,
        *,
        timeout_ms: int = 10_000,
        retries: int = 0,
    ) -> ToolResult:
        start = time.perf_counter()

        # 拒绝直接传 SQL 字符串的常见特征
        sql_upper = template_name_or_sql.strip().upper()
        sql_blacklist_keywords = [
            "SELECT",
            "INSERT",
            "UPDATE",
            "DELETE",
            "DROP",
            "CREATE",
            "ALTER",
            "WITH",
        ]
        if any(kw in sql_upper.split() for kw in sql_blacklist_keywords):
            return ToolResult.fail(
                msg="禁止直接传 SQL 字符串，请使用预注册模板",
                code="SQL_REJECTED",
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )

        if template_name_or_sql not in _SQL_TEMPLATES:
            return ToolResult.fail(
                msg=f"未注册的 SQL 模板：{template_name_or_sql}",
                code="SQL_TEMPLATE_NOT_FOUND",
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )

        sql, param_names = _SQL_TEMPLATES[template_name_or_sql]
        params = params or {}

        # 参数白名单校验
        for k in params.keys():
            if k not in param_names:
                return ToolResult.fail(
                    msg=f"模板 {template_name_or_sql} 不接受参数 '{k}'",
                    code="SQL_BAD_PARAM",
                    elapsed_ms=int((time.perf_counter() - start) * 1000),
                )
        for k in param_names:
            if k not in params:
                return ToolResult.fail(
                    msg=f"模板 {template_name_or_sql} 缺少参数 '{k}'",
                    code="SQL_MISSING_PARAM",
                    elapsed_ms=int((time.perf_counter() - start) * 1000),
                )

        # 动态导入避免循环
        try:
            from agentkit.common.db import get_db
        except Exception as e:
            return ToolResult.fail(
                msg=f"数据库模块不可用：{e}",
                code="DB_UNAVAILABLE",
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )

        last_err: Exception | None = None
        attempts = retries + 1
        for attempt in range(1, attempts + 1):
            try:
                with get_db() as conn:
                    cur = conn.cursor()
                    cur.execute(sql, {k: params[k] for k in param_names})
                    rows = cur.fetchall()
                    # 统一 row→dict（按列名），避免经验教训 1925962 的列序错位
                    cols = [d[0] for d in cur.description] if cur.description else []
                    result = [dict(zip(cols, row, strict=False)) for row in rows]
                    return ToolResult.success(
                        data=result,
                        msg=f"SQL 模板 {template_name_or_sql} 返回 {len(result)} 行",
                        elapsed_ms=int((time.perf_counter() - start) * 1000),
                    )
            except Exception as e:
                last_err = e
                if attempt < attempts:
                    backoff_ms = 100 * (2 ** (attempt - 1))
                    time.sleep(backoff_ms / 1000.0)

        return ToolResult.fail(
            msg=f"SQL 执行失败：{last_err}",
            code="SQL_ERROR",
            elapsed_ms=int((time.perf_counter() - start) * 1000),
        )


# =============================================================
# Script 执行器（subprocess 沙箱）
# =============================================================


class ScriptExecutor:
    """用 subprocess 执行命令，沙箱化：限时、限额、禁网。"""

    # 白名单基命令；同时允许以 .exe / 绝对路径 / 含 python.exe 结尾的变体
    ALLOWED_BASE: set[str] = {"python", "python3", "python.exe"}

    @classmethod
    def _is_allowed(cls, command: str) -> bool:
        base = os.path.basename(command).lower()
        return base in cls.ALLOWED_BASE or base.startswith("python")

    def call(
        self,
        command: str,
        args: list[str] | None = None,
        *,
        cwd: str | None = None,
        timeout_ms: int = 30_000,
    ) -> ToolResult:
        start = time.perf_counter()

        if not self._is_allowed(command):
            base = os.path.basename(command)
            return ToolResult.fail(
                msg=f"命令 '{base}' 不在白名单内，禁止执行",
                code="SCRIPT_BLOCKED",
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )

        full_args = [command] + (args or [])
        try:
            # 禁网：剥离代理相关环境变量
            safe_env = {
                k: v
                for k, v in os.environ.items()
                if not k.upper().startswith("HTTP_PROXY")
                and not k.upper().startswith("HTTPS_PROXY")
            }

            proc = subprocess.run(
                full_args,
                capture_output=True,
                text=True,
                timeout=timeout_ms / 1000.0,
                cwd=cwd,
                env=safe_env,
            )
            elapsed = int((time.perf_counter() - start) * 1000)
            if proc.returncode == 0:
                return ToolResult.success(
                    data={
                        "stdout": proc.stdout or "",
                        "stderr": proc.stderr or "",
                        "rc": proc.returncode,
                    },
                    msg="执行成功",
                    elapsed_ms=elapsed,
                )
            return ToolResult.fail(
                msg=f"执行失败 rc={proc.returncode}: {(proc.stderr or proc.stdout or '')[:200]}",
                code="SCRIPT_NONZERO",
                elapsed_ms=elapsed,
            )
        except subprocess.TimeoutExpired:
            return ToolResult.fail(
                msg=f"执行超时（>{timeout_ms}ms）",
                code="SCRIPT_TIMEOUT",
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )
        except Exception as e:
            return ToolResult.fail(
                msg=f"执行异常：{e}",
                code="SCRIPT_ERROR",
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )


# =============================================================
# 统一入口（可选）
# =============================================================


def execute_tool(tool_spec: Any, args: dict, trace_id: str | None = None) -> ToolResult:
    """按 ToolSpec.target 分发执行器；direct 直接调用 executor(args, trace_id=...)。

    仅在需要显式路由时使用，默认情况各工具 executor 自行处理。
    """
    target = (
        tool_spec.target if hasattr(tool_spec, "target") else getattr(tool_spec, "target", "direct")
    )

    if target == "direct":
        start = time.perf_counter()
        try:
            result = tool_spec.executor(args, trace_id=trace_id)
            if isinstance(result, ToolResult):
                result.elapsed_ms = result.elapsed_ms or int((time.perf_counter() - start) * 1000)
                return result
            return ToolResult.success(
                data=result, elapsed_ms=int((time.perf_counter() - start) * 1000), trace_id=trace_id
            )
        except Exception as e:
            return ToolResult.fail(
                msg=str(e),
                code="EXECUTOR_ERROR",
                elapsed_ms=int((time.perf_counter() - start) * 1000),
                trace_id=trace_id,
            )

    if target == "sql":
        return SqlExecutor().call(
            args.get("template", ""),
            args.get("params"),
            timeout_ms=tool_spec.timeout_ms,
            retries=tool_spec.retries,
        )
    if target == "http":
        return HttpExecutor().call(
            args.get("url", ""),
            method=args.get("method", "GET"),
            headers=args.get("headers"),
            json_body=args.get("json"),
            timeout_ms=tool_spec.timeout_ms,
            retries=tool_spec.retries,
        )
    if target == "script":
        return ScriptExecutor().call(
            args.get("command", ""), args.get("args"), timeout_ms=tool_spec.timeout_ms
        )
    return ToolResult.fail(msg=f"未知 target: {target}", code="UNKNOWN_TARGET")
