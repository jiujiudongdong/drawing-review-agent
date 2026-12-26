"""Local stdio MCP adapter. Only expose explicitly selected, read-only tools."""

from __future__ import annotations

import uuid
from typing import Any

from agentkit.risk_platform import Violation
from agentkit.tool_gateway.invoke import invoke


def _read(name: str, args: dict) -> dict[str, Any]:
    trace = uuid.uuid4().hex
    try:
        response = invoke(name, args, trace)
    except Violation as exc:
        raise ValueError(f"{exc.code} · {trace}") from None
    if not response["ok"]:
        raise ValueError(f"{response['code']} · {trace}")
    return response


def build_mcp_server() -> Any:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        return None

    server = FastMCP("drawing-review-tool-gateway")

    @server.tool()
    def review_queue(review_trace: str) -> dict[str, Any]:
        """按本页审图追踪编号查询待复核项与下一步。此工具不会修改复核结果。"""
        return _read("review_queue", {"review_trace": review_trace})

    @server.tool()
    def query_spec_clause(standard: str, clause: str) -> dict[str, Any]:
        """按标准号和条款号查合成样例。演示数据不能作为真实标准依据。"""
        return {
            **_read("query_spec_clause", {"standard": standard, "clause": clause}),
            "synthetic": True,
        }

    return server


def main():
    server = build_mcp_server()
    if server is None:
        raise SystemExit('请先安装 python -m pip install -e ".[mcp]"')
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
