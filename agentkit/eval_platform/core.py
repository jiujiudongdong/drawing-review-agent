"""评测运行数据结构。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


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
