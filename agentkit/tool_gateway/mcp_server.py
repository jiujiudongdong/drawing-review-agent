"""
MCP (Model Context Protocol) server — 把工具网关暴露给 MCP 客户端。

本文件是骨架：
- 官方 `mcp` Python SDK 未作为强依赖（沙箱 pip 受限）
- 依赖注入：鉴权 / 限流 / 审计都挂在回调里
- 函数签名完整 + docstring 齐全；有时间就填，时间不够留 TODO 实现

MCP 协议参考：https://modelcontextprotocol.io/
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .guard import record_result_for_circuit, run_guards
from .registry import REGISTRY, ToolSpec

# =============================================================
# 可选的 mcp SDK
# =============================================================

try:
    from mcp.server.fastmcp import FastMCP  # type: ignore

    _HAS_MCP = True
except ImportError:
    _HAS_MCP = False


# =============================================================
# 鉴权 / 限流 / 审计 钩子
# =============================================================


# 注：这些钩子是"每个 MCP 服务器实例"的，支持按 tenant 粒度差异化
class McpContext:
    def __init__(self, tenant: str = "default", role: str = "default", trace_id: str | None = None):
        self.tenant = tenant
        self.role = role
        self.trace_id = trace_id


def _build_mcp_tool_handlers() -> dict[str, Callable[[Any], Any]]:
    """为每个已注册工具生成一个 MCP 风格的 handler。

    handler 内部跑风控四关 → 调用 executor → 回写熔断 → 返回结果。
    MCP 客户端通过 CallToolRequest 进来，我们把 request.params.arguments 当 args。
    """
    handlers: dict[str, Callable[[Any], Any]] = {}

    for name, spec in REGISTRY.items():
        # TODO: 实现 FastMCP 的 @mcp.tool 注册；当前返回一个 callable stub
        # 注意：默认参数绑定 name/spec，避免闭包循环变量晚期绑定（B023）
        async def _handler(request: Any, _name: str = name, _spec: ToolSpec = spec) -> Any:
            args = (
                getattr(request, "params", {}).get("arguments", {})
                if hasattr(request, "params")
                else (request or {})
            )

            blocked = run_guards(tool_name=_name, args=args)
            if blocked is not None:
                raise PermissionError(blocked.msg)  # MCP 层自行转为 error

            result = _spec.executor(args)
            record_result_for_circuit(_name, result.ok)
            return result

        handlers[name] = _handler

    return handlers


def build_mcp_server() -> Any:
    """构造一个 FastMCP 实例。SDK 未装时返回 None 并打印 warning。"""
    if not _HAS_MCP:
        return None

    mcp = FastMCP("drawing-review-tool-gateway")

    # TODO: 真正写死 @mcp.tool() 装饰，把 spec.description / 参数 schema 填进去
    # TODO: tools/list handler → to_openai_tools() 返回
    # TODO: tools/call handler → 过风控 → executor → 审计 → 返回
    return mcp


__all__ = ["McpContext", "build_mcp_server"]
