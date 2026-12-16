"""

运行结果数据类。



———————————————————————————————————————————————

来源：共享平台层 agentkit/common/result.py（原名 platform）

复用方式：直接复制（见项目根 README.md）

———————————————————————————————————————————————

"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RetrievalResult:
    """单条检索文档。"""

    content: str

    score: float

    doc_id: str | None = None

    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class RunResult:
    """一次完整的审图调用结果。"""

    answer: str | None = None

    docs: list[RetrievalResult] = field(default_factory=list)

    prompt_id: str | None = None

    trace_id: str | None = None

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
