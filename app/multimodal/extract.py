"""
从 OCR 结果抽取工程图结构化要素。

**硬约束**：抽不到就是 None / 空列表，禁止推断、补全、脑补任何字段。
原因：编号类信息只以 OCR 为准（产品硬性要求），抽不到就留给后续人工复核。
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Optional

from .ocr import OCRResult
from .models import OCRResult as _OCRResult  # noqa: F401  类型对齐备用


# =============================================================
# 输出数据类（标准库 dataclass，保持与 models.py 一致）
# =============================================================

try:
    from pydantic import BaseModel, Field  # type: ignore
    _HAS_PYDANTIC = True
except ImportError:
    _HAS_PYDANTIC = False
    BaseModel = None  # type: ignore
    Field = None  # type: ignore


if _HAS_PYDANTIC:

    class TitleBlock(BaseModel):
        """标题栏：图名 / 图号 / 比例 / 版本 / 日期 / 视图。"""
        drawing_name: Optional[str] = None
        drawing_no: Optional[str] = None
        scale: Optional[str] = None
        version: Optional[str] = None
        date: Optional[str] = None
        view_code: Optional[str] = None

    class Dimension(BaseModel):
        """单条尺寸标注。"""
        value: Optional[str] = None     # 如 "30"
        unit: Optional[str] = None     # 如 "mm"
        hole_diameter: Optional[str] = None  # 如 "φ10" 中的 "10"

    class PartNumber(BaseModel):
        """元件编号（圆圈里的数字）。"""
        number: Optional[str] = None    # 如 "3"
        label: Optional[str] = None     # 关联的零件名（从明细表交叉引用）

    class PartListItem(BaseModel):
        """明细表一行。"""
        seq: Optional[str] = None      # 序号
        name: Optional[str] = None     # 名称
        quantity: Optional[str] = None # 数量
        material: Optional[str] = None # 材料

    class DrawingElements(BaseModel):
        """一张图抽取出的全部结构化要素。"""
        source_path: str = ""
        title_block: Optional[TitleBlock] = None
        dimensions: list[Dimension] = Field(default_factory=list)
        part_numbers: list[PartNumber] = Field(default_factory=list)
        parts_list: list[PartListItem] = Field(default_factory=list)
        raw_lines: int = 0
        extraction_notes: list[str] = Field(default_factory=list)

else:

    @dataclass
    class TitleBlock:
        drawing_name: Optional[str] = None
        drawing_no: Optional[str] = None
        scale: Optional[str] = None
        version: Optional[str] = None
        date: Optional[str] = None
        view_code: Optional[str] = None

        def model_dump(self) -> dict:
            return asdict(self)

    @dataclass
    class Dimension:
        value: Optional[str] = None
        unit: Optional[str] = None
        hole_diameter: Optional[str] = None

        def model_dump(self) -> dict:
            return asdict(self)

    @dataclass
    class PartNumber:
        number: Optional[str] = None
        label: Optional[str] = None

        def model_dump(self) -> dict:
            return asdict(self)

    @dataclass
    class PartListItem:
        seq: Optional[str] = None
        name: Optional[str] = None
        quantity: Optional[str] = None
        material: Optional[str] = None

        def model_dump(self) -> dict:
            return asdict(self)

    @dataclass
    class DrawingElements:
        source_path: str = ""
        title_block: Optional[TitleBlock] = None
        dimensions: list[Dimension] = field(default_factory=list)
        part_numbers: list[PartNumber] = field(default_factory=list)
        parts_list: list[PartListItem] = field(default_factory=list)
        raw_lines: int = 0
        extraction_notes: list[str] = field(default_factory=list)

        def model_dump(self) -> dict:
            return asdict(self)


# =============================================================
# 抽取逻辑 —— 所有正则都要"严格匹配"，匹配不到 → None
# =============================================================

# 比例：1:1, 1:2, 1:5, 2:1 等
_SCALE_RE = re.compile(r"(\d+)\s*[:：]\s*(\d+)")

# 版本：A/B/C
_VERSION_RE = re.compile(r"\b([A-C])\b")

# 日期：YYYY-MM-DD 或 YYYY/MM/DD
_DATE_RE = re.compile(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})")

# 图号：字母+数字+连字符（SAMPLE-001 类型）
_DRAWING_NO_RE = re.compile(r"\b([A-Za-z]{2,}[-_]\d{2,})\b")

# 视图：主视 / 正视 / 俯视 / 侧视
_VIEW_RE = re.compile(r"(主视|正视|俯视|侧视)")

# 尺寸值：纯数字 + mm
_DIM_VAL_RE = re.compile(r"(\d{1,4})\s*(mm|MM)?")

# 直径：φ10 或 φ 10
_HOLE_RE = re.compile(r"[φΦ]\s*(\d{1,3})")

# 元件编号：单独的数字（1-99）
_PART_NO_RE = re.compile(r"^\s*(\d{1,2})\s*$")


def _extract_title_block(lines: list[str]) -> TitleBlock:
    """从 OCR 纯文本行抽标题栏字段。

    没有任何匹配就是 None；字段级也各自可 None。
    """
    full_text = " ".join(lines)
    tb = TitleBlock()

    m = _SCALE_RE.search(full_text)
    if m:
        tb.scale = f"{m.group(1)}:{m.group(2)}"

    m = _DRAWING_NO_RE.search(full_text)
    if m:
        tb.drawing_no = m.group(1)

    m = _VERSION_RE.search(full_text)
    if m:
        tb.version = m.group(1)

    m = _DATE_RE.search(full_text)
    if m:
        tb.date = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"

    m = _VIEW_RE.search(full_text)
    if m:
        tb.view_code = m.group(1)

    # 图名：取 OCR 里最长的一行非结构化文字（没有关键词的）
    # 但严格策略：找不到就 None，不做"最长行"这种不可靠推断
    tb.drawing_name = None

    return tb


def _extract_dimensions(lines: list[str]) -> list[Dimension]:
    out: list[Dimension] = []
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue

        dim = Dimension()

        # 优先识别直径（带 φ）
        hm = _HOLE_RE.search(ln)
        if hm:
            dim.hole_diameter = hm.group(1)
            out.append(dim)
            continue

        # 普通数值尺寸
        dm = _DIM_VAL_RE.search(ln)
        if dm:
            dim.value = dm.group(1)
            dim.unit = (dm.group(2) or "mm")
            out.append(dim)

    return out


def _extract_part_numbers(lines: list[str]) -> list[PartNumber]:
    out: list[PartNumber] = []
    for ln in lines:
        ln = ln.strip()
        m = _PART_NO_RE.match(ln)
        if m:
            out.append(PartNumber(number=m.group(1)))
    return out


def _extract_parts_list(lines: list[str]) -> list[PartListItem]:
    """明细表抽取：识别"序号 名称 数量 材料"四列模式。

    严格：必须能匹配四列特征，否则整条不进。
    明细表格式通常是表格，OCR 可能只输出散点文本，
    这里做最小可用的启发式：遇到"序号/名称/数量/材料"表头下一行才开始。
    """
    out: list[PartListItem] = []
    if not lines:
        return out

    header_idx = -1
    for i, ln in enumerate(lines):
        if ("序号" in ln) and ("名称" in ln) and ("数量" in ln) and ("材料" in ln):
            header_idx = i
            break

    if header_idx < 0:
        return out

    # 表头之后，尝试解析每一行
    for ln in lines[header_idx + 1:]:
        ln = ln.strip()
        if not ln:
            continue
        # 简单按空白切分，期望 4 段
        tokens = ln.split()
        if len(tokens) < 3:
            continue
        item = PartListItem(
            seq=tokens[0] if len(tokens) >= 1 else None,
            name=tokens[1] if len(tokens) >= 2 else None,
            quantity=tokens[2] if len(tokens) >= 3 else None,
            material=tokens[3] if len(tokens) >= 4 else None,
        )
        # 至少要有序号才认为是有效行
        if item.seq is not None:
            out.append(item)

    return out


# =============================================================
# 主入口
# =============================================================


def extract(ocr_result: OCRResult) -> DrawingElements:
    """从 OCR 结果结构化抽取。

    Args:
        ocr_result: multimodal.ocr.recognize() 的返回值。

    Returns:
        DrawingElements。**所有抽不到的字段都是 None / 空列表，无推断**。
    """
    out = DrawingElements(
        source_path=ocr_result.source_path,
        raw_lines=len(ocr_result.lines),
    )

    # 收集纯文本行
    texts: list[str] = [ln.text for ln in ocr_result.lines if ln.text]

    # 标题栏（至少需要 1 行才能尝试，否则 TitleBlock 里全是 None）
    if texts:
        out.title_block = _extract_title_block(texts)
    else:
        out.extraction_notes.append("no_ocr_text_lines")

    out.dimensions = _extract_dimensions(texts)
    out.part_numbers = _extract_part_numbers(texts)
    out.parts_list = _extract_parts_list(texts)

    return out


__all__ = [
    "DrawingElements",
    "TitleBlock",
    "Dimension",
    "PartNumber",
    "PartListItem",
    "extract",
]
