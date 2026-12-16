"""
公开国标条文解析与加载。

依赖策略：
- PyYAML 存在 → 加载 spec_rules.yaml
- PyYAML 不存在 → 用内置 JSON 回退，保持同一套规则内容

规则字段（统一）：
    rule_id       唯一 ID，如 TB-001
    standard      公开国标号，如 GB/T 4458.4-2003
    clause        条款号，如 5.1
    type          must_exist / must_match / must_not_exist / compare
    target_field  被判定字段，如 title_block.drawing_no / dimensions
    expected      期望值（字符串或数值）
    severity      error / warning / info
    description   人读的说明
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

# =============================================================
# YAML 依赖（可选）
# =============================================================

try:
    import yaml  # type: ignore

    _HAS_YAML = True
except ImportError:
    _HAS_YAML = False
    yaml = None  # type: ignore


# =============================================================
# 规则数据类
# =============================================================


@dataclass
class Rule:
    rule_id: str
    standard: str
    clause: str
    type: str  # must_exist / must_match / must_not_exist / compare
    target_field: str
    expected: Any = None  # str / int / float / pattern 字符串
    severity: str = "warning"
    description: str = ""

    def model_dump(self) -> dict:
        return asdict(self)


# =============================================================
# 内置规则（YAML 解析失败时的回退，保证纯标准库也能跑）
# =============================================================

_FALLBACK_RULES: list[dict[str, Any]] = [
    {
        "rule_id": "TB-001",
        "standard": "GB/T 4458.4-2003",
        "clause": "5.1",
        "type": "must_exist",
        "target_field": "title_block.drawing_no",
        "expected": "non_empty",
        "severity": "error",
        "description": "标题栏必须有图号，便于图纸管理与追溯。",
    },
    {
        "rule_id": "TB-002",
        "standard": "GB/T 4458.4-2003",
        "clause": "5.1",
        "type": "must_exist",
        "target_field": "title_block.scale",
        "expected": "non_empty",
        "severity": "warning",
        "description": "标题栏应标注明比例，方便缩放换算。",
    },
    {
        "rule_id": "TB-003",
        "standard": "GB/T 4458.4-2003",
        "clause": "5.1",
        "type": "must_exist",
        "target_field": "title_block.date",
        "expected": "non_empty",
        "severity": "warning",
        "description": "标题栏应注明日期，便于版本追溯。",
    },
    {
        "rule_id": "TB-004",
        "standard": "GB/T 4458.4-2003",
        "clause": "5.1",
        "type": "must_match",
        "target_field": "title_block.scale",
        "expected_pattern": r"^\d+[:：]\d+$",
        "severity": "warning",
        "description": "比例应为 '整数:整数' 格式，如 '1:2'、'5:1'。",
    },
    {
        "rule_id": "TB-005",
        "standard": "GB/T 4458.4-2003",
        "clause": "5.1",
        "type": "must_match",
        "target_field": "title_block.date",
        "expected_pattern": r"^\d{4}-\d{1,2}-\d{1,2}$",
        "severity": "warning",
        "description": "日期应为 YYYY-MM-DD 格式。",
    },
    {
        "rule_id": "DIM-001",
        "standard": "GB/T 4458.4-2003",
        "clause": "3.2.1",
        "type": "must_exist",
        "target_field": "dimensions",
        "expected": "min_length_1",
        "severity": "warning",
        "description": "工程图通常应至少包含一条尺寸标注（线性或直径），完全无标注时请人工复核。",
    },
    {
        "rule_id": "PL-001",
        "standard": "GB/T 4458.4-2003",
        "clause": "6.2",
        "type": "must_exist",
        "target_field": "parts_list",
        "expected": "min_length_1",
        "severity": "info",
        "description": "装配类图纸应附有明细表；零件图可能无，按图纸类型判适用性。",
    },
]


# =============================================================
# 加载器
# =============================================================


def _rules_file() -> Path:
    return Path(__file__).parent / "data" / "spec_rules.yaml"


def load_rules() -> list[Rule]:
    """加载全部规则。优先 YAML，无 PyYAML 时走内置回退。"""
    data: list[dict[str, Any]]
    path = _rules_file()

    if path.exists() and _HAS_YAML:
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
            data = raw.get("rules", [])
        except Exception:
            data = _FALLBACK_RULES
    else:
        data = _FALLBACK_RULES

    out: list[Rule] = []
    for d in data:
        # expected_pattern / expected 归一化
        expected = d.get("expected")
        if expected is None:
            expected = d.get("expected_pattern")
        out.append(
            Rule(
                rule_id=str(d["rule_id"]),
                standard=str(d["standard"]),
                # 注意：YAML 会把 "5.1" 解析为 float，条款号必须是字符串，
                # 否则与 fallback 路径（纯字符串）语义不一致
                clause=str(d["clause"]),
                type=str(d["type"]),
                target_field=str(d["target_field"]),
                expected=str(expected) if expected is not None else None,
                severity=str(d.get("severity", "warning")),
                description=str(d.get("description", "")),
            )
        )
    return out


def get_rule_by_id(rule_id: str) -> Rule | None:
    for r in load_rules():
        if r.rule_id == rule_id:
            return r
    return None


__all__ = ["Rule", "load_rules", "get_rule_by_id"]
