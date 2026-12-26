"""
从 OCR 结果抽取工程图结构化要素。

**硬约束**：抽不到就是 None / 空列表，禁止推断、补全、脑补任何字段。
原因：编号类信息只以 OCR 为准（产品硬性要求），抽不到就留给后续人工复核。
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from unicodedata import normalize

from .models import OCRResult as _OCRResult  # noqa: F401  类型对齐备用
from .ocr import OCRResult
from .tolerances import parse_callouts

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

        drawing_name: str | None = None
        drawing_no: str | None = None
        scale: str | None = None
        version: str | None = None
        date: str | None = None
        view_code: str | None = None

    class Dimension(BaseModel):
        """单条尺寸标注。"""

        value: str | None = None  # 如 "30"
        unit: str | None = None  # 如 "mm"
        tolerance: dict | None = None
        hole_diameter: str | None = None  # 如 "φ10" 中的 "10"

    class PartNumber(BaseModel):
        """元件编号（圆圈里的数字）。"""

        number: str | None = None  # 如 "3"
        label: str | None = None  # 关联的零件名（从明细表交叉引用）

    class PartListItem(BaseModel):
        """明细表一行。"""

        seq: str | None = None  # 序号
        name: str | None = None  # 名称
        quantity: str | None = None  # 数量
        material: str | None = None  # 材料

    class DrawingElements(BaseModel):
        """一张图抽取出的全部结构化要素。"""

        source_path: str = ""
        title_block: TitleBlock | None = None
        dimensions: list[Dimension] = Field(default_factory=list)
        part_numbers: list[PartNumber] = Field(default_factory=list)
        parts_list: list[PartListItem] = Field(default_factory=list)
        raw_lines: int = 0
        extraction_notes: list[str] = Field(default_factory=list)

else:

    @dataclass
    class TitleBlock:
        drawing_name: str | None = None
        drawing_no: str | None = None
        scale: str | None = None
        version: str | None = None
        date: str | None = None
        view_code: str | None = None

        def model_dump(self) -> dict:
            return asdict(self)

    @dataclass
    class Dimension:
        value: str | None = None
        unit: str | None = None
        tolerance: dict | None = None
        hole_diameter: str | None = None

        def model_dump(self) -> dict:
            return asdict(self)

    @dataclass
    class PartNumber:
        number: str | None = None
        label: str | None = None

        def model_dump(self) -> dict:
            return asdict(self)

    @dataclass
    class PartListItem:
        seq: str | None = None
        name: str | None = None
        quantity: str | None = None
        material: str | None = None

        def model_dump(self) -> dict:
            return asdict(self)

    @dataclass
    class DrawingElements:
        source_path: str = ""
        title_block: TitleBlock | None = None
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
_SCALE_RE = re.compile(r"(?<![\d:：])(\d{1,6})\s*[:：]\s*(\d{1,6})(?![\d:：])")

# 版本：A/B/C
_VERSION_RE = re.compile(r"\b([A-C])\b")

# 日期：YYYY-MM-DD 或 YYYY/MM/DD
_DATE_RE = re.compile(r"(?<!\d)(\d{4})\s*[-/]\s*(\d{1,2})\s*[-/]\s*(\d{1,2})(?!\d)")

# 保留完整图号。边界禁止截取较长标识的前缀，纯数字只接受显式图号标签。
_DRAWING_NO_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])([A-Za-z]{1,12}[-_.]\d[A-Za-z0-9]*(?:[-_.][A-Za-z0-9]+)*)(?![A-Za-z0-9_.-])"
)
_LABELED_DRAWING_NO_RE = re.compile(
    r"图\s*号\s*[:：]?\s*([A-Za-z0-9][A-Za-z0-9_.-]{1,63})(?![A-Za-z0-9_.-])"
)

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

    labeled = _LABELED_DRAWING_NO_RE.search(full_text)
    matches = {m.group(1) for m in _DRAWING_NO_RE.finditer(full_text)}
    if labeled:
        tb.drawing_no = labeled.group(1)
    elif len(matches) == 1:
        tb.drawing_no = matches.pop()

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
            dim.unit = dm.group(2) or "mm"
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


def _parts_from_cells(texts: list[str]) -> list[PartListItem]:
    """按连续表头和四列完整行提取，遇到缺项即终止。"""
    parts = []
    for i in range(len(texts) - 3):
        if texts[i : i + 4] == ["序号", "名称", "数量", "材料"]:
            for j in range(i + 4, len(texts) - 3, 4):
                seq, name, qty, material = texts[j : j + 4]
                if not seq.isdigit() or not qty.isdigit():
                    break
                parts.append(PartListItem(seq=seq, name=name, quantity=qty, material=material))
            break
    return parts


def _table_rows(lines) -> list[PartListItem]:
    """按四列表头的列中心及相邻行间距约束单元格，保留材料名称中的空格。"""
    cells = [line for line in lines if line.text and len(line.bbox) == 4]

    def center(cell):
        return tuple((a + b) / 2 for a, b in zip(cell.bbox[0], cell.bbox[2], strict=True))

    for i in range(len(cells) - 3):
        header = cells[i : i + 4]
        if [c.text for c in header] != ["序号", "名称", "数量", "材料"]:
            continue
        xs, ys = zip(*(center(c) for c in header), strict=True)
        spacing = min(xs[j + 1] - xs[j] for j in range(3))
        h = max(c.bbox[2][1] - c.bbox[0][1] for c in header)
        if h <= 0 or spacing <= h or max(ys) - min(ys) > h * 0.45:
            continue
        parts = []
        j = i + 4
        last_y = sum(ys) / 4
        while j + 4 <= len(cells):
            row = cells[j : j + 4]
            coords = [center(c) for c in row]
            y = coords[0][1]
            if not h * 0.55 < y - last_y < h * 3:
                break
            if any(
                abs(x - xs[k]) > spacing * 0.48 or abs(b - y) > h * 0.45
                for k, (x, b) in enumerate(coords)
            ):
                break
            seq, name, qty, material = [c.text for c in row]
            if not seq.isdigit() or not qty.isdigit():
                break
            j += 4
            if j < len(cells):
                x2, y2 = center(cells[j])
                if coords[-1][0] < x2 < xs[-1] + spacing * 0.48 and abs(y2 - y) < h * 0.45:
                    material += " " + cells[j].text
                    j += 1
            parts.append(PartListItem(seq=seq, name=name, quantity=qty, material=material))
            last_y = y
        return parts
    return []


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
    for ln in lines[header_idx + 1 :]:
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

    if ocr_result.source_kind == "svg_text":
        # 合成图显式尺寸线、圆圈序号及四列表头，避免将图号/日期计入尺寸。
        out.dimensions = _extract_dimensions(
            [ln.text for ln in ocr_result.lines if ln.role == "dimension"]
        )
        out.part_numbers = _extract_part_numbers(
            [ln.text for ln in ocr_result.lines if ln.role == "part"]
        )
        out.parts_list = _parts_from_cells(texts)
        return out

    if ocr_result.source_kind in {"windows_ocr", "rapidocr", "pdf_text"}:
        # 只接收图面明确标注或有尺寸线证据的数字，禁止以图号、日期等填充。
        for line in ocr_result.lines:
            if line.role == "dimension":
                out.dimensions.append(Dimension(value=line.text))
        for ln in texts:
            ln = normalize("NFKC", ln)
            for (start, end), spec in parse_callouts(ln):
                out.dimensions.append(
                    Dimension(
                        hole_diameter=spec["nominal"] if spec["diameter"] else None,
                        value=None if spec["diameter"] else spec["nominal"],
                        unit=spec["unit"],
                        tolerance=spec,
                    )
                )
                ln = ln[:start] + " " * (end - start) + ln[end:]
            for m in re.finditer(
                r"([Ø⌀φΦ])\s*(\d+(?:\.\d+)?)|(?<![\w:./-])(\d+(?:\.\d+)?)\s*m\s*m(?![a-z])",
                ln,
                re.I,
            ):
                out.dimensions.append(
                    Dimension(hole_diameter=m[2]) if m[1] else Dimension(value=m[3], unit="mm")
                )
        out.parts_list = _table_rows(ocr_result.lines) or _extract_parts_list(texts)
        return out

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
