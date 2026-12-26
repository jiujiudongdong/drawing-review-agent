"""逐页解码。预览和文字框共用同一坐标系，原件不入库。"""

from __future__ import annotations

import base64
import io
import math
import re
from threading import Lock

import pypdfium2 as pdf

from agentkit import media
from agentkit.risk_platform import Violation
from app.multimodal.models import OCRResult, TextLine

_pdf_lock = Lock()


def join_fragments(lines: list[media.Line]) -> list[media.Line]:
    """有些 CAD 导出器会将文字拆为单字矩形。仅合并同基线、紧邻且顺序一致的片段。"""
    out = []
    for line in lines:
        if out and len(line.text) <= 2:
            prev = out[-1]
            (x, y), (right, bottom) = prev.box[0], prev.box[2]
            (a, b), (c, d) = line.box[0], line.box[2]
            height = max(bottom - y, d - b)
            gap = a - right
            same_row = abs((y + bottom) - (b + d)) <= height
            spacing = 0.65 if line.text in (":", "：") or prev.text.endswith((":", "：")) else 0.44
            if (
                height > 0
                and same_row
                and -height * 0.1 <= gap <= height * spacing
                and c > right
                and len(prev.text) + len(line.text) <= 256
            ):
                top, end = min(y, b), max(bottom, d)
                prev.text += line.text
                prev.box = [[x, top], [c, top], [c, end], [x, end]]
                continue
        out.append(line.model_copy())
    return out


def join_dimension_units(lines: list[media.Line]) -> list[media.Line]:
    """Join a split numeric value and mm only when their image boxes align."""
    out = []
    for line in lines:
        if (
            out
            and re.fullmatch(r"m\s*m", line.text, re.I)
            and re.fullmatch(r"\d+(?:\.\d+)?", out[-1].text)
        ):
            prev = out[-1]
            px = [p[0] for p in prev.box]
            py = [p[1] for p in prev.box]
            ux = [p[0] for p in line.box]
            uy = [p[1] for p in line.box]
            height = max(max(py) - min(py), max(uy) - min(uy))
            gap = min(ux) - max(px)
            if (
                height > 0
                and abs(sum((min(py), max(py))) - sum((min(uy), max(uy)))) <= height * 0.7
                and -height * 0.4 <= gap <= height * 0.8
                and max(ux) > max(px)
            ):
                left, top, right, bottom = min(px + ux), min(py + uy), max(px + ux), max(py + uy)
                confidence = [c for c in [prev.confidence, line.confidence] if c is not None]
                out[-1] = media.Line(
                    text=prev.text + " mm",
                    box=[[left, top], [right, top], [right, bottom], [left, bottom]],
                    confidence=min(confidence) if confidence else None,
                )
                continue
        out.append(line)
    return out


def _dimension_indices(lines, segments):
    """Apply the same two-ended tick and centering checks in either orientation."""
    horizontal = _axis_dimensions(lines, segments)
    transposed = [line.model_copy(update={"box": [[y, x] for x, y in line.box]}) for line in lines]
    return horizontal | _axis_dimensions(transposed, [(b, a, d, c) for a, b, c, d in segments])


def _axis_dimensions(lines, segments):
    """水平线居中标数、两端有短竖线才作为候选。无单位时不补单位。"""
    horizontal = []
    ticks = []
    for x0, y0, x1, y1 in segments:
        width, height = x1 - x0, y1 - y0
        if width >= 24 and height <= min(7, width * 0.08):
            horizontal.append((x0, (y0 + y1) / 2, x1))
        elif height >= 6 and width <= min(7, height * 0.2):
            ticks.append(((x0 + x1) / 2, (y0 + y1) / 2, height))
    if not horizontal or not ticks:
        return set()
    hits = set()
    for i, line in enumerate(lines):
        if not re.fullmatch(r"\d{1,5}(?:\.\d{1,4})?", line.text):
            continue
        (left, top), (right, bottom) = line.box[0], line.box[2]
        h = bottom - top
        cx = (left + right) / 2
        if h < 4:
            continue
        for start, y, end in horizontal:
            if (
                end - start < max(right - left + 2 * h, 3 * h)
                or abs((start + end) / 2 - cx) > 0.55 * h
                or not (0 <= top - y <= 1.2 * h or 0 <= y - bottom <= 1.2 * h)
            ):
                continue
            if all(
                any(
                    abs(u - x) <= max(3, 0.2 * h)
                    and abs(v - y) <= 0.22 * h
                    and 0.65 * h <= size <= 2.6 * h
                    for u, v, size in ticks
                )
                for x in (start, end)
            ):
                hits.add(i)
                break
    return hits


def _pdf_dimensions(page, pos, image, lines):
    # 跳过复杂页面，保留文字提取。只使用已渲染的水平、垂直路径。
    if not lines:
        return set()
    segments = []
    for i, path in enumerate(page.get_objects(filter=[pdf.raw.FPDF_PAGEOBJ_PATH], max_depth=1)):
        if i >= 4096:
            return set()
        if path.level or pdf.raw.FPDFPath_CountSegments(path) != 2:
            continue
        left, bottom, right, top = path.get_bounds()
        x0, y0 = pos.to_bitmap(left, top)
        x1, y1 = pos.to_bitmap(right, bottom)
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        if not (0 <= x0 <= x1 < image.width and 0 <= y0 <= y1 < image.height):
            continue
        if min(x1 - x0, y1 - y0) > 7:
            continue
        # 核对线条中央附近存在可见墨迹，跳过白色路径。
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        if any(
            min(image.getpixel((x, y))) < 210
            for x in range(max(x0, cx - 2), min(x1, cx + 2) + 1)
            for y in range(max(y0, cy - 2), min(y1, cy + 2) + 1)
        ):
            segments.append((x0, y0, x1, y1))
    return _dimension_indices(lines, segments)


def _pdf_page(content: bytes, number: int):
    if not content.startswith(b"%PDF-"):
        raise Violation("INVALID_PDF", "文件内容与 PDF 不符")
    try:
        # PDFium 同一进程内不可由多个线程同时使用。
        with _pdf_lock, pdf.PdfDocument(content) as document:
            count = len(document)
            if number < 1 or number > count:
                raise Violation("PAGE_RANGE", "页码超出范围")
            page = document[number - 1]
            width, height = page.get_size()
            if min(width, height) <= 0 or not math.isfinite(width + height):
                raise Violation("PAGE_SIZE", "页面尺寸异常")
            bitmap = page.render(scale=min(4, 2399.99 / max(width, height)))
            image = bitmap.to_pil().convert("RGB").copy()
            pos = bitmap.get_posconv(page)
            text = page.get_textpage()
            if text.count_chars() > 60000:
                raise Violation("PAGE_LIMIT", "当前页文字过多，请裁切后重试", 413)
            lines = []
            for i in range(text.count_rects()):
                if i >= 1600:
                    raise Violation("PAGE_LIMIT", "当前页文本区域过多", 413)
                left, bottom, right, top = text.get_rect(i)
                value = text.get_text_bounded(left, bottom, right, top).strip()
                if not value:
                    continue
                x0, y0 = pos.to_bitmap(left, top)
                x1, y1 = pos.to_bitmap(right, bottom)
                x0, x1 = sorted((x0, x1))
                y0, y1 = sorted((y0, y1))
                if x0 >= image.width or y0 >= image.height or x1 < 0 or y1 < 0:
                    continue
                if len(value) > 2048:
                    raise Violation("TEXT_LIMIT", "文字区域过长", 413)
                lines.append(
                    media.Line(
                        text=value, box=[[x0, y0], [x1, y0], [x1, y1], [x0, y1]], confidence=1
                    )
                )
            lines = join_fragments(lines)
            return image, lines, count, _pdf_dimensions(page, pos, image, lines)
    except (pdf.PdfiumError, ValueError, IndexError, OverflowError, OSError) as exc:
        raise Violation("INVALID_PDF", "无法读取该 PDF，请检查文件是否损坏或加密") from exc


def prepare(content: bytes, suffix: str, page: int, focus: str, vision: bool):
    if not media.slot.acquire(blocking=False):
        raise Violation("MEDIA_BUSY", "上一张图纸正在处理，请稍后重试", 429)
    try:
        if suffix == ".pdf":
            image, lines, count, dimension_indices = _pdf_page(content, page)
        else:
            if page != 1:
                raise Violation("PAGE_RANGE", "图片只支持第 1 页")
            image = media.decode(content, suffix)
            lines, count, dimension_indices = [], 1, set()
        source = "pdf_text"
        if not lines:
            source, lines = media.recognize(image)
            lines = join_dimension_units(lines)
        media.check_lines(lines)
        layout = media.describe(image, focus or "工程图的区域和清晰度") if vision else None
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=90)
        preview = base64.b64encode(output.getvalue()).decode("ascii")
        result = OCRResult(
            lines=[
                TextLine(
                    text=item.text,
                    bbox=item.box,
                    confidence=item.confidence,
                    role="dimension" if i in dimension_indices else "text",
                    needs_manual=source != "pdf_text" or i in dimension_indices,
                )
                for i, item in enumerate(lines)
            ],
            source_kind=source,
            image_size=image.size,
            source_path=f"page-{page}",
        )
        return result, {
            "page": page,
            "pages": count,
            "width": image.width,
            "height": image.height,
            "preview": preview,
            "layout": layout.model_dump() if layout else None,
            "vision_model": media.model_name() if layout else None,
        }
    finally:
        media.slot.release()


LABELS = {
    "TB-001": ("图号", "核对标题栏原图和物料对应的图号。", r"图\s*号|[A-Za-z]{2,}[-_]\d{2,}"),
    "TB-002": ("比例", "核对标题栏和局部视图的比例标注。", r"比\s*例|\d+\s*[:：]\s*\d+"),
    "TB-003": (
        "日期",
        "核对标题栏日期与当前版本。",
        r"日\s*期|\d{4}\s*[-/]\s*\d{1,2}\s*[-/]\s*\d{1,2}",
    ),
    "DIM-001": (
        "尺寸标注",
        "逐视图核对尺寸线、端点、单位和基准。仅检查是否提取到尺寸候选。",
        r"[Ø⌀φΦ]\s*\d|\d\s*m\s*m|尺\s*寸",
    ),
    "PL-001": (
        "明细表",
        "装配图核对序号、名称、数量及材料。零件图请先判断适用性。",
        r"明\s*细|序\s*号|材\s*料",
    ),
}
LABELS["TB-004"] = ("比例格式", LABELS["TB-002"][1], LABELS["TB-002"][2])
LABELS["TB-005"] = ("日期格式", LABELS["TB-003"][1], LABELS["TB-003"][2])


def findings(state):
    items = []
    for rule in state.rule_results:
        label, action, pattern = LABELS.get(rule.rule_id, (rule.rule_id, "请人工复查。", r"(?!)"))
        refs = [
            {"text": line.text, "box": line.bbox}
            for line in state.ocr_result.lines
            if re.search(pattern, line.text, re.I)
            or (rule.rule_id == "DIM-001" and line.role == "dimension")
        ][:8]
        # 优先将文字证据定位到值，标题仍可作为查找缺项时的参考位置。
        refs.sort(
            key=lambda ref: (
                re.fullmatch(r"图号|比例|日期", ref["text"].replace(" ", "")) is not None
            )
        )
        items.append(
            {**rule.model_dump(), "label": label, "suggestion": action, "references": refs}
        )
    return items


# 仅为项目复核口径。保持独立，避免将人工待办计为规则失败或标准条款。
MANUAL_CHECKS = {
    "PROJECT-01": (
        "孔与槽的覆盖",
        "按实际数量逐一核对孔与槽。合并标注应覆盖同规格特征的数量，不能仅凭对称省略。",
    ),
    "PROJECT-02": (
        "跨视图与尺寸链",
        "同一实体的同一特征点允许跨视图覆盖。核对定形、定位和最大外形尺寸，只采用图面标注或明确几何关系的四则运算。",
    ),
    "PROJECT-03": (
        "圆角关系",
        "核对内外圆角及壁厚。项目允许由内圆角推外圆角，反方向仍需明确依据。",
    ),
}


def manual_checks():
    return [
        {"rule_id": key, "label": title, "suggestion": hint, "source": "项目人工复核口径"}
        for key, (title, hint) in MANUAL_CHECKS.items()
    ]
