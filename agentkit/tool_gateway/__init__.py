"""
agentkit.tool_gateway — 工具网关，配合安全风控中台处理工具请求。

与业务层完全解耦，提供工具注册、执行、审计、风控等基础设施。
"""

# 导入即触发 @register 装饰器，让演示工具自动进 REGISTRY
from . import tools  # noqa: F401
from .api import to_openai_tools
from .executors import (
    ExecutorTarget,
    HttpExecutor,
    ScriptExecutor,
    SqlExecutor,
    execute_tool,
)
from .guard import check_injection, check_permission, run_guards
from .models import ToolResult
from .registry import REGISTRY, ToolSpec, list_tools, register

__all__ = [
    "ToolResult",
    "ToolSpec",
    "REGISTRY",
    "register",
    "list_tools",
    "ExecutorTarget",
    "HttpExecutor",
    "SqlExecutor",
    "ScriptExecutor",
    "execute_tool",
    # 风控
    "run_guards",
    "check_injection",
    "check_permission",
    # API / schema
    "to_openai_tools",
]
