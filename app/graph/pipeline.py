"""
审图编排：preprocess → ocr → extract → rule_match → vision_reason → human_review

硬性约束（来自 TRAE_TASKS.md 第 7 段）：
- vision_reason 只做**现象 + 位置 + 依据条款候选**，不得给定论
- human_review 用 interrupt 暂停，等待人工确认
- State 必须含 retry_count，可中断恢复
- 所有节点记 trace_id + 耗时

本文件用**纯标准库实现**，零外部编排框架依赖，方便沙箱环境跑通。
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from agentkit.common.db import _resolve_path  # noqa: F401  备用
from agentkit.risk_platform import Violation

# =============================================================
# 1. State
# =============================================================


@dataclass
class NodeTrace:
    """单个节点执行记录（trace_id + 耗时 + 产出摘要）。"""

    node: str
    status: str = "ok"  # ok / skipped / error / interrupted
    elapsed_ms: int = 0
    note: str = ""


@dataclass
class ReviewState:
    """编排全局 State。**必须有 retry_count**。"""

    trace_id: str
    image_path: str = ""
    preprocessed: Any = None  # PreprocessResult (缺依赖时 None)
    ocr_result: Any = None  # OCRResult
    elements: Any = None  # DrawingElements
    rule_results: list[Any] = field(default_factory=list)  # list[RuleResult]
    phenomena: list[dict[str, Any]] = field(default_factory=list)  # vision_reason 产出
    need_human: bool = False
    human_decision: str | None = None  # "pass" / "manual_fix" / "re_run" / None
    retry_count: int = 0
    node_traces: list[NodeTrace] = field(default_factory=list)

    def model_dump(self) -> dict:
        return asdict(self)


# =============================================================
# 2. interrupt — 模拟人工确认点
#    生产环境换成 FastAPI websocket / asyncio event
# =============================================================


def interrupt(question: str, state: ReviewState) -> str:
    """暂停等待人工输入。返回人工决策字符串。

    生产环境：WebSocket push 到前端 → 人工在浏览器点 pass/manual_fix/re_run
    本地：命令行 input()，单元测试可 monkeypatch。
    """
    print(f"\n[HUMAN_REVIEW] trace={state.trace_id} retry={state.retry_count}")
    print(f"  QUESTION: {question}")
    print("  可选回答: pass / manual_fix / re_run")
    try:
        ans = input("  > ").strip().lower() or "pass"
    except (EOFError, KeyboardInterrupt):
        ans = "pass"
    state.human_decision = ans
    return ans


# =============================================================
# 3. 六个节点实现
# =============================================================


def node_preprocess(state: ReviewState) -> None:
    """预处理节点。"""
    t0 = time.perf_counter()
    if state.image_path.lower().endswith(".svg"):
        state.node_traces.append(NodeTrace("preprocess", "skipped", 0, "SVG 原生文字"))
        return
    try:
        from app.multimodal import preprocess

        result = preprocess.run_pipeline(state.image_path)
        state.preprocessed = result
    except Exception as e:
        state.node_traces.append(
            NodeTrace("preprocess", "error", int((time.perf_counter() - t0) * 1000), str(e))
        )
        return
    state.node_traces.append(
        NodeTrace(
            "preprocess",
            "ok",
            int((time.perf_counter() - t0) * 1000),
            ",".join(result.steps_applied),
        )
    )


def node_ocr(state: ReviewState) -> None:
    """OCR 识别节点。"""
    t0 = time.perf_counter()
    try:
        from app.multimodal import ocr

        if state.image_path.lower().endswith(".svg"):
            from pathlib import Path

            from agentkit.data_platform.svg import read_svg
            from agentkit.risk_platform import MAX_BYTES

            with Path(state.image_path).open("rb") as stream:
                state.ocr_result = read_svg(stream.read(MAX_BYTES + 1), state.image_path)
        else:
            img = getattr(state.preprocessed, "image", None)
            state.ocr_result = ocr.recognize(
                state.image_path if img is None else img, source_path=state.image_path
            )
    except Violation:
        raise
    except Exception as e:
        state.node_traces.append(
            NodeTrace("ocr", "error", int((time.perf_counter() - t0) * 1000), str(e))
        )
        return
    state.node_traces.append(
        NodeTrace(
            "ocr",
            "ok",
            int((time.perf_counter() - t0) * 1000),
            f"{state.ocr_result.source_kind}: {len(state.ocr_result.lines)} lines",
        )
    )


def node_extract(state: ReviewState) -> None:
    """结构化抽取。"""
    t0 = time.perf_counter()
    try:
        from app.multimodal.extract import extract

        state.elements = extract(state.ocr_result)
    except Exception as e:
        state.node_traces.append(
            NodeTrace("extract", "error", int((time.perf_counter() - t0) * 1000), str(e))
        )
        return
    state.node_traces.append(
        NodeTrace(
            "extract",
            "ok",
            int((time.perf_counter() - t0) * 1000),
            f"drawing_no={getattr(state.elements.title_block, 'drawing_no', None)}, dims={len(state.elements.dimensions)}",
        )
    )


def node_rule_match(state: ReviewState) -> None:
    """规则匹配。"""
    t0 = time.perf_counter()
    try:
        from app.rules.engine import evaluate

        state.rule_results = evaluate(state.elements)
    except Exception as e:
        state.node_traces.append(
            NodeTrace("rule_match", "error", int((time.perf_counter() - t0) * 1000), str(e))
        )
        return
    fails = [r for r in state.rule_results if r.status == "fail"]
    state.node_traces.append(
        NodeTrace(
            "rule_match",
            "ok",
            int((time.perf_counter() - t0) * 1000),
            f"{len(state.rule_results)} rules, {len(fails)} fails",
        )
    )


def node_vision_reason(state: ReviewState) -> None:
    """
    现象描述节点（**不得给定论**）。

    硬性约束：vision_reason 只输出
        - phenomenon（现象）
        - location（位置）
        - candidate_clauses（依据条款候选列表）
    结论由 human_review 节点给。
    """
    t0 = time.perf_counter()
    phenomena: list[dict[str, Any]] = []

    for rr in state.rule_results:
        if rr.status == "fail":
            phenomena.append(
                {
                    "phenomenon": rr.message,
                    "location": rr.evidence,
                    "candidate_clauses": [f"{rr.standard} {rr.clause}"],
                }
            )
        elif rr.status == "not_applicable":
            phenomena.append(
                {
                    "phenomenon": f"无法判定：{rr.message}",
                    "location": rr.evidence,
                    "candidate_clauses": [],
                }
            )

    state.phenomena = phenomena

    # 如果有 fail 规则 → need_human=True，触发 human_review
    has_fail = any(r.status == "fail" for r in state.rule_results)
    has_na = any(r.status == "not_applicable" for r in state.rule_results)
    state.need_human = (
        has_fail
        or has_na
        or bool(
            state.ocr_result
            and state.ocr_result.source_kind in {"windows_ocr", "rapidocr", "pdf_text"}
        )
    )

    state.node_traces.append(
        NodeTrace(
            "vision_reason",
            "ok",
            int((time.perf_counter() - t0) * 1000),
            f"{len(phenomena)} phenomena, need_human={state.need_human}",
        )
    )


def node_human_review(
    state: ReviewState, *, interrupt_fn: Callable[[str, ReviewState], str] = interrupt
) -> None:
    """人工复核节点。need_human=False 时自动通过。

    接受 interrupt_fn 注入，方便测试 mock 不阻塞。
    """
    t0 = time.perf_counter()
    if not state.need_human:
        state.human_decision = "auto_pass"
        state.node_traces.append(
            NodeTrace(
                "human_review",
                "ok",
                int((time.perf_counter() - t0) * 1000),
                "auto_pass（无 fail 规则）",
            )
        )
        return

    # 需要人工 → interrupt 暂停
    question = "系统发现以下现象，请给出处理方式：\n" + "\n".join(
        f"  - [{p['phenomenon']}] → 候选条款 {p['candidate_clauses']}" for p in state.phenomena
    )
    try:
        decision = interrupt_fn(question, state)
    except Exception as e:
        decision = f"error:{e}"

    state.human_decision = decision
    state.node_traces.append(
        NodeTrace(
            "human_review", "ok", int((time.perf_counter() - t0) * 1000), f"decision={decision}"
        )
    )


# =============================================================
# 4. 编排主入口
# =============================================================


def run_pipeline(
    image_path: str,
    *,
    trace_id: str | None = None,
    resume_state: ReviewState | None = None,
    interrupt_fn: Callable[[str, ReviewState], str] | None = None,
) -> ReviewState:
    """完整编排。支持 resume（从中断点恢复）。"""
    state = resume_state or ReviewState(
        trace_id=trace_id or uuid.uuid4().hex[:12], image_path=image_path
    )

    steps: list[Callable[[ReviewState], None]] = [
        node_preprocess,
        node_ocr,
        node_extract,
        node_rule_match,
        node_vision_reason,
    ]

    if state.ocr_result is not None and resume_state is not None:
        # 外部已解码的图纸页沿用后四个节点。
        steps = steps[2:]
    # 1-5 顺序跑
    for step in steps:
        step(state)

    # 6. human_review（支持注入 interrupt_fn）
    node_human_review(state, interrupt_fn=interrupt_fn or interrupt)

    return state


__all__ = [
    "ReviewState",
    "NodeTrace",
    "interrupt",
    "run_pipeline",
    "node_preprocess",
    "node_ocr",
    "node_extract",
    "node_rule_match",
    "node_vision_reason",
    "node_human_review",
]
