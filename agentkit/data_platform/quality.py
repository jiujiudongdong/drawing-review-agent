"""审图提取质量与入库血缘。质量分仅表示字段覆盖，不能用作图纸合格判定。"""

from agentkit.common.platform import Ledger
from agentkit.data_platform.core import ingest, parse
from agentkit.risk_platform import Violation, check_text, fingerprint


def coverage(elements) -> dict[str, bool]:
    return {
        "drawing_no": bool(elements and elements.title_block and elements.title_block.drawing_no),
        "dimensions": bool(elements and elements.dimensions),
        "parts_list": bool(elements and elements.parts_list),
    }


def save_review(ledger: Ledger, state, content: bytes, page: int = 1) -> tuple[str, dict]:
    if (
        not state.elements
        or not state.ocr_result
        or any(t.status == "error" for t in state.node_traces)
    ):
        raise Violation("EXTRACTION_FAILED", "未完成图纸解析，请人工复核", 422)
    if state.ocr_result.source_kind == "mock":
        raise Violation("OCR_UNAVAILABLE", "请安装并配置 OCR，或上传带文字的 SVG", 422)
    parsed = parse(state.elements, state.ocr_result)
    check_text("\n".join(parsed["raw_ocr_lines"]))
    parsed["source_path"] = "sha256:" + fingerprint(content)
    fields = coverage(state.elements)
    missing = [k for k, ok in fields.items() if not ok]
    manual = bool(
        state.need_human
        or missing
        or any(d.tolerance for d in state.elements.dimensions or [])
        or not state.rule_results
        or any(line.needs_manual for line in state.ocr_result.lines)
    )
    info = {
        "page": page,
        "quality": round(100 * sum(fields.values()) / len(fields)),
        "missing": missing,
        "source": state.ocr_result.source_kind,
        "needs_review": manual,
    }
    record_id = ingest(parsed, state.trace_id)
    ledger.record(
        "data",
        state.trace_id,
        "review_drawing",
        "review" if manual else "accepted",
        record_id=record_id,
        sha256=fingerprint(content),
        size=len(content),
        **info,
    )
    return record_id, info
