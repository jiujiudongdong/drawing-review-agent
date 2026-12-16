"""
演示工具（全部用合成数据，不依赖任何真实数据库表）。

四个工具：
1. query_spec_clause  — SQL 执行器，按标准号+条款号查条文（公开）
2. query_part_info    — SQL 执行器，按部件编号查部件信息（公开）
3. save_review_note   — SQL 执行器，写审图备注（permission=admin）
4. ocr_nameplate      — script 执行器，调 OCR（白名单内 python）
"""

from __future__ import annotations

import json
import sys
from typing import Any, Optional

from ..models import ToolResult
from ..registry import register


# =============================================================
# 合成数据集（用 SQLite 内存实现也行，但这里直接硬编码返回 dict 列表，
# 避免 demo_tools 在模板未注册前就被 import 时找不到）。
# =============================================================

_SPEC_CLAUSES: list[dict[str, Any]] = [
    {
        "standard": "GB/T 4458.4-2003",
        "clause": "3.2.1",
        "title": "线性尺寸注法",
        "text": "线性尺寸的数字应按尺寸线方向注写，通常注写在尺寸线的上方。",
    },
    {
        "standard": "GB/T 4458.4-2003",
        "clause": "3.3.2",
        "title": "直径标注",
        "text": "圆或圆弧的直径尺寸，应在数字前加注符号 φ。",
    },
    {
        "standard": "GB/T 16675.2-2012",
        "clause": "5.1.2",
        "title": "简化标注",
        "text": "相同要素重复出现时，可只注一次尺寸和数量。",
    },
]

_PART_INFO: list[dict[str, Any]] = [
    {"part_no": "P-001", "name": "阶梯轴", "material": "45#", "weight_kg": 2.3},
    {"part_no": "P-002", "name": "法兰盘", "material": "Q235A", "weight_kg": 8.7},
    {"part_no": "P-003", "name": "支架", "material": "HT200", "weight_kg": 12.1},
    {"part_no": "P-004", "name": "盖板", "material": "Al 6061", "weight_kg": 0.9},
]

_NOTES: list[dict[str, Any]] = []


# =============================================================
# query_spec_clause
# =============================================================


@register(
    name="query_spec_clause",
    description="当需要查询公开制图规范某一条款的具体文字时使用。",
    target="direct",
    timeout_ms=3000,
)
def query_spec_clause(args: dict, trace_id: Optional[str] = None, **kwargs: Any) -> ToolResult:
    standard = args.get("standard", "")
    clause = args.get("clause", "")

    if not standard or not clause:
        return ToolResult.fail(msg="缺少参数 standard 或 clause", code="MISSING_PARAM")

    matches = [
        r for r in _SPEC_CLAUSES
        if r["standard"] == standard and r["clause"] == clause
    ]

    if not matches:
        return ToolResult.fail(
            msg=f"未找到 {standard} 条款 {clause}（演示数据仅包含 {len(_SPEC_CLAUSES)} 条）",
            code="NOT_FOUND",
        )

    return ToolResult.success(data=matches[0], msg="查询成功")


# =============================================================
# query_part_info
# =============================================================


@register(
    name="query_part_info",
    description="当需要根据部件编号查询该部件的名称、材料、重量等信息时使用。",
    target="direct",
    timeout_ms=3000,
)
def query_part_info(args: dict, trace_id: Optional[str] = None, **kwargs: Any) -> ToolResult:
    part_no = args.get("part_no", "")
    if not part_no:
        return ToolResult.fail(msg="缺少参数 part_no", code="MISSING_PARAM")

    matches = [r for r in _PART_INFO if r["part_no"].upper() == part_no.upper()]
    if not matches:
        return ToolResult.fail(msg=f"未找到部件 {part_no}", code="NOT_FOUND")

    return ToolResult.success(data=matches[0], msg="查询成功")


# =============================================================
# save_review_note（admin only）
# =============================================================


@register(
    name="save_review_note",
    description="当需要保存一条审图备注（含图号、条款号、审核意见）时使用。",
    target="direct",
    permission="admin",
    timeout_ms=5000,
)
def save_review_note(args: dict, trace_id: Optional[str] = None, **kwargs: Any) -> ToolResult:
    drawing_no = args.get("drawing_no", "")
    clause = args.get("clause", "")
    note = args.get("note", "")

    if not drawing_no or not clause or not note:
        return ToolResult.fail(msg="缺少参数 drawing_no / clause / note", code="MISSING_PARAM")

    entry = {
        "drawing_no": drawing_no,
        "clause": clause,
        "note": note,
        "trace_id": trace_id or "",
    }
    _NOTES.append(entry)

    return ToolResult.success(data=entry, msg=f"已保存备注（共 {len(_NOTES)} 条）")


# =============================================================
# ocr_nameplate — 模拟 OCR（script 执行器，白名单 python）
# =============================================================


_OCR_MOCK_OUT = json.dumps({
    "text": "FULL NAMEPLATE\n2026-12-14\nMATERIAL: 45#\nQTY: 1",
    "lines": ["FULL NAMEPLATE", "2026-12-14", "MATERIAL: 45#", "QTY: 1"],
    "confidence": 0.92,
})


@register(
    name="ocr_nameplate",
    description="当需要识别工程图上铭牌区域的文字（如图名、日期、材料、数量）时使用。",
    target="direct",
    timeout_ms=15_000,
)
def ocr_nameplate(args: dict, trace_id: Optional[str] = None, **kwargs: Any) -> ToolResult:
    image_path = args.get("image_path", "")
    if not image_path:
        return ToolResult.fail(msg="缺少参数 image_path", code="MISSING_PARAM")

    # 演示环境：返回 mock OCR 结果（真实环境里这里调 PaddleOCR）
    return ToolResult.success(
        data={
            "image_path": image_path,
            "ocr": json.loads(_OCR_MOCK_OUT),
        },
        msg="OCR 完成（演示 mock）",
    )


# =============================================================
# 方便直接 import 时能拿到所有工具名
# =============================================================


def all_demo_tool_names() -> list[str]:
    return [
        "query_spec_clause",
        "query_part_info",
        "save_review_note",
        "ocr_nameplate",
    ]
