"""读取 SVG 显式文字及本仓库合成图的标注关系。永不渲染外部资源。"""

from __future__ import annotations

import re
from xml.etree import ElementTree as ET

from agentkit.risk_platform import MAX_BYTES, Violation, check_text
from app.multimodal.models import OCRResult, TextLine


def read_svg(content: bytes, source: str) -> OCRResult:
    if len(content) > MAX_BYTES:
        raise Violation("FILE_SIZE", status=413)
    try:
        text = content.decode("utf-8-sig")
        if "\0" in text or re.search(
            r"<!DOCTYPE|<!ENTITY|<\?xml-stylesheet|@import|url\s*\(", text, re.I
        ):
            raise Violation("ACTIVE_SVG")
        if len(text) > 2_000_000 or text.count("<") > 100000:
            raise Violation("SVG_LIMIT", status=413)
        root = ET.fromstring(text)
    except (UnicodeError, ET.ParseError) as exc:
        raise Violation("INVALID_SVG", "无法解析 SVG") from exc
    if root.tag not in ("svg", "{http://www.w3.org/2000/svg}svg"):
        raise Violation("INVALID_SVG")
    lines = []
    previous = None
    for index, el in enumerate(root.iter()):
        kind = el.tag.split("}")[-1].lower()
        if (
            index > 50000
            or kind
            not in {
                "svg",
                "g",
                "text",
                "tspan",
                "style",
                "rect",
                "circle",
                "line",
                "path",
                "ellipse",
                "polygon",
                "polyline",
                "title",
                "desc",
                "defs",
                "clippath",
            }
            or any(k.lower().split("}")[-1].startswith(("on", "href")) for k in el.attrib)
        ):
            raise Violation("ACTIVE_SVG", "仅支持静态 SVG 图元")
        if kind == "text":
            value = "".join(el.itertext()).strip()
            if len(value) > 2048 or len(lines) >= 5000:
                raise Violation("TEXT_LIMIT")
            if value:
                role = "text"
                if (
                    previous is not None
                    and previous.tag.split("}")[-1] == "line"
                    and previous.get("class") == "dim"
                ):
                    role = "dimension"
                elif (
                    previous is not None
                    and previous.tag.split("}")[-1] == "circle"
                    and previous.get("cx") == el.get("x")
                    and previous.get("cy") == el.get("y")
                ):
                    role = "part"
                lines.append(TextLine(text=value, bbox=[], confidence=1, role=role))
        previous = el
    check_text("\n".join(line.text for line in lines))
    return OCRResult(lines=lines, source_path=source, source_kind="svg_text")
