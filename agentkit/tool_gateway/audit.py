"""
工具调用审计。

每次工具调用（成功或失败）都落库，支持按 trace_id 查全链路。
复用 agentkit.common.db.get_db。

SQL 列名显式指定，读端统一 row→dict（按列名），避免列序错位。
"""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Callable
from typing import Any

# =============================================================
# 敏感字段脱敏
# =============================================================

_SENSITIVE_KEYWORDS = re.compile(
    r"(phone|mobile|tel|idcard|身份证|passport|password|secret|token|key|private|credential)",
    re.IGNORECASE,
)


def mask(value: str, keep_tail: int = 2) -> str:
    if not value:
        return ""
    if len(value) <= keep_tail:
        return "*" * len(value)
    return "*" * (len(value) - keep_tail) + value[-keep_tail:]


def sanitize_args(args: Any) -> Any:
    """递归脱敏：发现敏感 key 的 value 用 mask 处理。"""
    if isinstance(args, dict):
        return {
            k: (mask(str(v)) if _SENSITIVE_KEYWORDS.search(k) else sanitize_args(v))
            for k, v in args.items()
        }
    if isinstance(args, list):
        return [sanitize_args(v) for v in args]
    if isinstance(args, tuple):
        return tuple(sanitize_args(v) for v in args)
    if isinstance(args, int | float | bool | None | str):
        return args
    try:
        return str(args)
    except Exception:
        return "<unserializable>"


# =============================================================
# 建表 & 初始化
# =============================================================

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tool_audit (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id    TEXT NOT NULL,
    tool        TEXT NOT NULL,
    tenant      TEXT NOT NULL DEFAULT 'default',
    role        TEXT NOT NULL DEFAULT 'default',
    args_json   TEXT NOT NULL,          -- 已脱敏
    result_json TEXT NOT NULL,          -- ToolResult 序列化（摘要）
    ok          INTEGER NOT NULL,
    code        TEXT NOT NULL DEFAULT '',
    msg         TEXT NOT NULL DEFAULT '',
    elapsed_ms  INTEGER NOT NULL DEFAULT 0,
    created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tool_audit_trace ON tool_audit(trace_id);
CREATE INDEX IF NOT EXISTS idx_tool_audit_tool  ON tool_audit(tool);
CREATE INDEX IF NOT EXISTS idx_tool_audit_ok   ON tool_audit(ok);
"""


def init_db() -> None:
    """创建审计表（幂等）。在 get_db 里走同一个 SQLite。"""
    from agentkit.common.db import get_db

    with get_db() as conn:
        conn.executescript(_SCHEMA)


# =============================================================
# 记录一条调用（成功或失败都调这个）
# =============================================================


def record_call(
    *,
    tool: str,
    args: Any,
    ok: bool,
    msg: str = "",
    code: str = "",
    elapsed_ms: int = 0,
    trace_id: str | None = None,
    tenant: str = "default",
    role: str = "default",
    data_summary: Any = None,
) -> str:
    """落库一条审计记录。返回新生成的 id（str）。

    失败调用同样记录——用 ok=False、code、msg 区分。
    """
    from agentkit.common.db import get_db

    trace_id = trace_id or uuid.uuid4().hex
    created_at = int(time.time())

    sanitized_args = sanitize_args(args)
    args_json = json.dumps(sanitized_args, ensure_ascii=False)

    # 结果摘要：成功时只写 ok + msg，data 只写类型/数量，不写完整数据防肥大
    if ok and data_summary is not None:
        data_part = _summarize(data_summary)
    else:
        data_part = None
    result_json = json.dumps(
        {"ok": ok, "code": code, "msg": msg, "data": data_part},
        ensure_ascii=False,
    )

    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO tool_audit
                (trace_id, tool, tenant, role, args_json, result_json,
                 ok, code, msg, elapsed_ms, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trace_id,
                tool,
                tenant,
                role,
                args_json,
                result_json,
                1 if ok else 0,
                code,
                msg,
                elapsed_ms,
                created_at,
            ),
        )
        return str(cur.lastrowid) or ""


def _summarize(data: Any) -> Any:
    """把 data 压成简短摘要（不写完整结果，防止审计表爆大）。"""
    if isinstance(data, list):
        return f"list[{len(data)}]"
    if isinstance(data, dict):
        return {k: type(v).__name__ for k, v in data.items()}
    if data is None:
        return None
    return type(data).__name__


# =============================================================
# 查询接口
# =============================================================


def query_by_trace(trace_id: str) -> list[dict[str, Any]]:
    """按 trace_id 取全链路，按 created_at 升序。"""
    from agentkit.common.db import get_db

    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, trace_id, tool, tenant, role,
                   args_json, result_json, ok, code, msg, elapsed_ms, created_at
            FROM tool_audit
            WHERE trace_id = ?
            ORDER BY created_at ASC
            """,
            (trace_id,),
        )
        rows = cur.fetchall()
        cols = [d[0] for d in cur.description] if cur.description else []

    out: list[dict[str, Any]] = []
    for row in rows:
        r = dict(zip(cols, row, strict=False))
        r["args_json"] = json.loads(r["args_json"])
        r["result_json"] = json.loads(r["result_json"])
        r["ok"] = bool(r["ok"])
        out.append(r)
    return out


def query_failures(limit: int = 100) -> list[dict[str, Any]]:
    """取最近 N 条失败调用。"""
    from agentkit.common.db import get_db

    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, trace_id, tool, tenant, role,
                   args_json, result_json, ok, code, msg, elapsed_ms, created_at
            FROM tool_audit
            WHERE ok = 0
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = cur.fetchall()
        cols = [d[0] for d in cur.description] if cur.description else []
    out: list[dict[str, Any]] = []
    for row in rows:
        r = dict(zip(cols, row, strict=False))
        r["args_json"] = json.loads(r["args_json"])
        r["result_json"] = json.loads(r["result_json"])
        r["ok"] = bool(r["ok"])
        out.append(r)
    return out


# =============================================================
# 装饰器：自动记录一次 ToolResult
# =============================================================


def audit(
    tool_name: str, tenant: str = "default"
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """装饰器：包住 executor 自动落库审计。

    用法：
        @audit("query_spec_clause")
        def query_spec_clause(args, trace_id=None):
            return ToolResult.success(data=...)
    """

    def _decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        def _wrapper(args: dict, trace_id: str | None = None, **kwargs: Any) -> Any:
            start = time.perf_counter()
            exec_error: Exception | None = None
            try:
                result = func(args, trace_id=trace_id, **kwargs)
            except Exception as e:
                exec_error = e
                result = None

            elapsed = int((time.perf_counter() - start) * 1000)

            if result is None:
                record_call(
                    tool=tool_name,
                    args=args,
                    ok=False,
                    msg=f"executor threw: {exec_error}",
                    code="EXECUTOR_THREW",
                    elapsed_ms=elapsed,
                    trace_id=trace_id,
                    tenant=tenant,
                )
                from .models import ToolResult

                return ToolResult.fail(
                    msg=f"工具执行异常：{exec_error}",
                    code="EXECUTOR_THREW",
                    elapsed_ms=elapsed,
                    trace_id=trace_id,
                )

            # result 应为 ToolResult
            try:
                result.elapsed_ms = result.elapsed_ms or elapsed
                result.trace_id = result.trace_id or trace_id
                record_call(
                    tool=tool_name,
                    args=args,
                    ok=result.ok,
                    msg=result.msg,
                    code=result.code,
                    elapsed_ms=result.elapsed_ms,
                    trace_id=result.trace_id,
                    tenant=kwargs.get("tenant", tenant),
                    role=kwargs.get("role", "default"),
                    data_summary=result.data,
                )
            except Exception as ae:
                # 审计本身不能让主调用失败
                import sys

                print(f"[audit] 记录失败（不影响主流程）: {ae}", file=sys.stderr)

            return result

        return _wrapper

    return _decorator
