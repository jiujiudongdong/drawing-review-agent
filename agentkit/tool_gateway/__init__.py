"""
agentkit.tool_gateway — 三航母之一：工具网关。

与业务层完全解耦，提供工具注册、执行、审计、风控等基础设施。
"""

from .models import ToolResult
from .registry import REGISTRY, ToolSpec, register
from .executors import (
    ExecutorTarget,
    HttpExecutor,
    ScriptExecutor,
    SqlExecutor,
    execute_tool,
)

__all__ = [
    "ToolResult",
    "ToolSpec",
    "REGISTRY",
    "register",
    "ExecutorTarget",
    "HttpExecutor",
    "SqlExecutor",
    "ScriptExecutor",
    "execute_tool",
]
