"""
运行结果数据类。

———————————————————————————————————————————————
来源：dispatch-agent/agentkit/common/result.py（原名 platform）
复用方式：直接复制（见项目根 README.md）
———————————————————————————————————————————————
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class RetrievalResult:
    """单条检索文档。"""

    content: str
    score: float
    doc_id: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class RunResult:
    """一次完整的审图调用结果。"""

    answer: Optional[str] = None
    docs: list[RetrievalResult] = field(default_factory=list)
    prompt_id: Optional[str] = None
    trace_id: Optional[str] = None
    elapsed_ms: int = 0
    token_usage: dict[str, int] = field(default_factory=dict)

    # —— 兼容：允许直接把 RunResult 当字符串用 ——
    def __str__(self) -> str:
        return self.answer or ""

    def __bool__(self) -> bool:
        return bool(self.answer)

    @property
    def text(self) -> str:
        """旧调用方可能使用 .text 字段，这里做一次别名。"""
        return self.answer or ""
