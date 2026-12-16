"""
工具注册表。

核心数据类 ToolSpec 描述一个工具的元信息与执行入口；
register 装饰器把函数注册到全局 REGISTRY 字典；
description 必须写「什么时候用」而不是「实现什么」——供 LLM function schema 使用。
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Any, Callable, Optional


@dataclass
class ToolSpec:
    """一个可被工具网关调度的工具。

    Attributes:
        name: 唯一标识，如 "query_spec_clause"。
        description: 什么时候用（LLM 读的），禁止写实现细节。
        executor: 执行入口函数，必须接收 args (dict)、trace_id (str|None)、**kwargs。
        target: 执行器类型，如 "sql" / "http" / "script" / "direct"。
        permission: 需要的角色 / 权限，空串代表公开。
        timeout_ms: 执行超时，毫秒。
        retries: 失败指数退避重试次数。
        args_model: 可选的 Pydantic BaseModel，用于入参校验。
        enabled: 是否启用（可运行时关闭）。
    """

    name: str
    description: str
    executor: Callable[..., Any]
    target: str = "direct"
    permission: str = ""
    timeout_ms: int = 10_000
    retries: int = 0
    args_model: Optional[Any] = None
    enabled: bool = True


# 全局注册表：name → ToolSpec
REGISTRY: dict[str, ToolSpec] = {}


def register(
    *,
    name: Optional[str] = None,
    description: str,
    target: str = "direct",
    permission: str = "",
    timeout_ms: int = 10_000,
    retries: int = 0,
    args_model: Optional[Any] = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """装饰器：把函数注册为工具。

    用法：
        @register(
            name="query_spec_clause",
            description="当需要查询公开制图规范某一条款时使用。",
            target="sql",
            permission="",
        )
        def query_spec_clause(args: dict, trace_id: str | None = None, **kwargs) -> ToolResult:
            ...
    """

    def _decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        tool_name = name or func.__name__
        if tool_name in REGISTRY:
            raise ValueError(f"工具名 '{tool_name}' 已被注册，不能重复")

        REGISTRY[tool_name] = ToolSpec(
            name=tool_name,
            description=description,
            executor=func,
            target=target,
            permission=permission,
            timeout_ms=timeout_ms,
            retries=retries,
            args_model=args_model,
        )
        return func

    return _decorator


def list_tools() -> list[ToolSpec]:
    """返回已注册工具列表（按 name 排序）。"""
    return [t for t in sorted(REGISTRY.values(), key=lambda x: x.name) if t.enabled]


def get_tool(name: str) -> Optional[ToolSpec]:
    return REGISTRY.get(name)
