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
from .guard import run_guards, check_injection, check_permission
from .api import to_openai_tools

# 导入即触发 @register 装饰器，让演示工具自动进 REGISTRY
from . import tools  # noqa: F401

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
    # 风控
    "run_guards",
    "check_injection",
    "check_permission",
    # API / schema
    "to_openai_tools",
]
