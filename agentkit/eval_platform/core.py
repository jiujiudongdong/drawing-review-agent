"""
agentkit.eval_platform — 评测中台。

**来源说明**：dispatch-agent/agentkit/eval_platform/ 仅含空 __init__.py（未提交实现），
本仓库自建最小可用骨架。审图专属四项指标定义见 docs/metrics.md。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class EvalRun:
    """一次评测运行的汇总。"""
    run_id: str
    dataset_name: str
    total: int
    pass_count: int = 0
    fail_count: int = 0
    not_applicable_count: int = 0
    metrics: dict[str, float] = field(default_factory=dict)

    def model_dump(self) -> dict:
        return asdict(self)


__all__ = ["EvalRun"]
