"""
工具网关数据模型。

核心出参：ToolResult —— 所有工具必须返回这个，异常也转成 ToolResult(ok=False, msg=人话)。
入参：每个工具独立的 Pydantic BaseModel，声明字段类型与校验规则。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class ToolResult:
    """工具统一出参。

    永远返回，禁止抛异常给调用方。
    ok=False 时 msg 必须是能给终端用户看的人话，不要暴露内部 stack trace。
    """

    ok: bool
    data: Any = None
    msg: str = ""
    code: str = ""  # 工具自定义状态码，如 "TIMEOUT" / "SQL_REJECTED" / "INJECTION_BLOCKED"
    elapsed_ms: int = 0
    trace_id: Optional[str] = None

    @classmethod
    def success(cls, data: Any = None, msg: str = "", elapsed_ms: int = 0, trace_id: Optional[str] = None) -> "ToolResult":
        return cls(ok=True, data=data, msg=msg, code="OK", elapsed_ms=elapsed_ms, trace_id=trace_id)

    @classmethod
    def fail(cls, msg: str, code: str = "", elapsed_ms: int = 0, trace_id: Optional[str] = None) -> "ToolResult":
        return cls(ok=False, msg=msg, code=code, elapsed_ms=elapsed_ms, trace_id=trace_id)
