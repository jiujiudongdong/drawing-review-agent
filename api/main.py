"""
API 层 — 审图、工具、评测与中台查询。

FastAPI 可选（沙箱环境没装也能 import，只是 app=None）。
所有接口遵循：统一错误结构 → 异常转人话 → 禁止 500 透穿。
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Literal

from agentkit.common.platform import Ledger
from agentkit.data_platform.reviews import attach, decide, review_key, stale_pages
from agentkit.risk_platform import (
    Violation,
    audit,
    check_text,
    new_trace_id,
    read_upload,
    redact,
    validate_id,
)

# 可选依赖
try:
    from fastapi import FastAPI, HTTPException, UploadFile  # type: ignore
    from pydantic import BaseModel, Field  # type: ignore

    _HAS_FASTAPI = True
except ImportError:
    _HAS_FASTAPI = False
    FastAPI = None  # type: ignore
    HTTPException = None  # type: ignore
    BaseModel = None  # type: ignore


# =============================================================
# 统一错误结构
# =============================================================


def _err(ok: bool = False, msg: str = "", code: str = "", **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"ok": ok, "msg": msg, "code": code}
    body.update(extra)
    return body


# =============================================================
# 统一成功结构
# =============================================================


def _ok(data: Any, msg: str = "ok", **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"ok": True, "msg": msg, "data": data}
    body.update(extra)
    return body


# =============================================================
# FastAPI 应用（可选）
# =============================================================

if _HAS_FASTAPI:
    app = FastAPI(
        title="drawing-review-agent",
        description="审图 API — 上传图纸 → 现象+条款+复核等级",
        version="0.2.0-alpha.1",
    )

    from fastapi import Form
    from fastapi.concurrency import run_in_threadpool
    from fastapi.responses import FileResponse, HTMLResponse

    from agentkit.data_platform.cross_page import compare, remember_page
    from api.platform import mount_platform
    from app.multimodal.pages import findings, manual_checks, prepare
    from app.multimodal.tolerances import tolerance_checks

    mount_platform(app, Ledger)

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def home():
        return Path(__file__).with_name("index.html").read_text(encoding="utf-8")

    @app.get("/review/example", include_in_schema=False)
    def example(kind: Literal["drawing", "tolerances", "cross-page"] = "drawing"):
        sample = Path(__file__).resolve().parents[1] / "examples" / f"{kind}.pdf"
        if not sample.is_file():
            raise HTTPException(status_code=404, detail="未安装示例图纸")
        return FileResponse(sample, filename=sample.name)

    @app.post("/review/compare")
    def compare_review_pages(
        traces: Annotated[
            list[Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]],
            Field(min_length=2, max_length=20),
        ],
    ):
        trace = new_trace_id()
        ledger = Ledger()
        try:
            data = compare(traces, trace)
        except Violation as exc:
            audit(ledger, trace, "compare_pages", "blocked", exc.code)
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc
        ledger.record(
            "data",
            trace,
            "compare_pages",
            "review" if data["checks"] else "checked",
            pages=data["pages"],
            comparable=data["comparable"],
            conflicts=len(data["checks"]),
        )
        return _ok(data=data, trace_id=trace)

    class ReviewVersion(BaseModel):
        trace_id: str = Field(pattern=r"^[0-9a-f]{32}$")
        revisions: dict[str, Annotated[int, Field(ge=0, strict=True)]] = Field(
            min_length=1, max_length=640
        )

    @app.post("/review/check-export")
    def check_export(pages: Annotated[list[ReviewVersion], Field(min_length=1, max_length=1000)]):
        """Check freshness only. This does not certify the contents of a report."""
        changed = stale_pages(pages)
        if changed:
            raise HTTPException(status_code=409, detail={"stale_indices": changed})
        return _ok({"checked": len(pages)})

    class Disposition(BaseModel):
        trace_id: str
        rule_id: str
        revision: int = Field(default=0, ge=0)
        decision: Literal["confirmed", "false_positive", "not_applicable", "pending", "verified"]

    @app.post("/review/feedback")
    def feedback(body: Disposition):
        try:
            validate_id(body.trace_id)
            revision, source = decide(body.trace_id, body.rule_id, body.decision, body.revision)
        except Violation as exc:
            raise HTTPException(
                status_code=exc.status if exc.code in {"STALE_DECISION", "UNKNOWN_REVIEW"} else 422,
                detail=exc.message,
            ) from exc
        return _ok({**body.model_dump(), "revision": revision, "decision_trace_id": source})

    @app.post("/review")
    async def review(
        file: UploadFile,
        resume_trace_id: str | None = None,
        page: Annotated[int, Form(ge=1)] = 1,
        use_vision: Annotated[bool, Form()] = False,
        focus: Annotated[str, Form(max_length=1000)] = "",
    ) -> dict[str, Any]:
        """按页上传 PDF、静态 SVG 或位图。低质量、异常规则不得自动确认。"""
        import time

        from agentkit.data_platform.quality import save_review
        from agentkit.tool_gateway.audit import init_db, record_call
        from app.graph.pipeline import NodeTrace, ReviewState, run_pipeline

        start = time.perf_counter()
        trace = new_trace_id()
        ledger = Ledger()
        try:
            if resume_trace_id is not None:
                validate_id(resume_trace_id)
            check_text(focus)
            suffix, content = await read_upload(file, {".svg", ".pdf", ".png", ".jpeg", ".jpg"})
            view = {"page": 1, "pages": 1, "layout": None, "vision_model": None}
            if suffix == ".svg":
                from agentkit.data_platform.svg import read_svg

                if page != 1 or use_vision:
                    raise Violation("SVG_OPTION", "静态 SVG 只支持单页文字分析，请关闭视觉增强")
                ocr = read_svg(content, "drawing.svg")
            else:
                ocr, view = await run_in_threadpool(
                    prepare, content, suffix, page, focus, use_vision
                )
            initial = ReviewState(trace_id=trace, ocr_result=ocr, image_path=ocr.source_path)
            initial.node_traces = [
                NodeTrace("preprocess", "ok", 0, f"page={page}"),
                NodeTrace("ocr", "ok", int((time.perf_counter() - start) * 1000), ocr.source_kind),
            ]
            state = run_pipeline(
                ocr.source_path, resume_state=initial, interrupt_fn=lambda *_: "pending_review"
            )
            rules = findings(state)
            checks = tolerance_checks(ocr.lines) + manual_checks()
            key = review_key(
                content,
                page,
                [suffix, focus, use_vision, view.get("vision_model"), view.get("layout")],
                [*rules, *checks],
                resume_trace_id,
            )
            record_id, quality = save_review(ledger, state, content, page)
            restored = attach(key, [*rules, *checks], trace)
            if view["pages"] > 1:
                remember_page(
                    trace,
                    content,
                    page,
                    state.elements.title_block.drawing_no if state.elements.title_block else None,
                    checks,
                )
            manual = quality["needs_review"]
            decision = "pending_review" if manual else state.human_decision
            if manual:
                state.node_traces[-1].note = "decision=pending_review"
            audit(
                ledger,
                trace,
                "review_drawing",
                "review" if manual else "allowed",
                "MANUAL_REVIEW" if manual else "OK",
            )
            init_db()
            record_call(
                tool="review",
                args={"record_id": record_id},
                ok=True,
                msg=decision,
                trace_id=trace,
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )
            return _ok(
                data=redact(
                    {
                        "phenomena": state.phenomena,
                        "rule_results": rules,
                        "restored": restored,
                        "manual_checks": checks,
                        "title_block": state.elements.title_block.model_dump()
                        if state.elements.title_block
                        else {},
                        "dimensions": [item.model_dump() for item in state.elements.dimensions],
                        "parts_list": [item.model_dump() for item in state.elements.parts_list],
                        "document": {k: v for k, v in view.items() if k != "preview"},
                        "node_traces": [nt.__dict__ for nt in state.node_traces],
                        "human_decision": decision,
                        "record_id": record_id,
                        "quality": quality,
                    }
                )
                | {"preview": view.get("preview")},
                trace_id=trace,
            )
        except Violation as exc:
            audit(ledger, trace, "review_drawing", "blocked", exc.code)
            return _err(msg=exc.message, code=exc.code, trace_id=trace)
        except Exception:
            audit(ledger, trace, "review_drawing", "error", "REVIEW_ERROR")
            return _err(msg="审图失败，请检查文件及运行环境", code="REVIEW_ERROR", trace_id=trace)

    from api.jobs import mount_jobs

    mount_jobs(app, review)

    @app.post("/tools/{name}")
    async def call_tool(name: str, args: dict | None = None) -> dict[str, Any]:
        from agentkit.tool_gateway.invoke import invoke

        trace = new_trace_id()
        try:
            return await run_in_threadpool(invoke, name, args, trace)
        except Violation as exc:
            raise HTTPException(
                status_code=exc.status, detail={"code": exc.code, "trace_id": trace}
            ) from exc

    # ------- 3. GET /tools -------
    @app.get("/tools")
    async def list_tools() -> dict[str, Any]:
        try:
            from agentkit.tool_gateway.api import to_openai_tools

            return _ok(data=to_openai_tools())
        except Exception:
            return _err(msg="查询工具列表失败", code="LIST_TOOLS_ERROR")

    class EvalRequest(BaseModel):
        limit: int = 10
        thresholds: dict[str, float] = {}

    @app.post("/eval/run")
    def eval_run(body: EvalRequest | None = None) -> dict[str, Any]:
        from agentkit.eval_platform.runner import evaluate

        trace = new_trace_id()
        ledger = Ledger()
        req = body or EvalRequest()
        try:
            data = evaluate(ledger, trace, req.limit, req.thresholds)
            audit(ledger, trace, "evaluate", "allowed", "OK")
            return _ok(data=data, trace_id=trace)
        except Violation as exc:
            audit(ledger, trace, "evaluate", "blocked", exc.code)
            return _err(msg=exc.message, code=exc.code, trace_id=trace)
        except Exception:
            audit(ledger, trace, "evaluate", "error", "EVAL_ERROR")
            return _err(msg="评测执行失败", code="EVAL_ERROR", trace_id=trace)

else:
    # FastAPI 未装 → app=None，调 get_app() 懒加载
    app = None  # type: ignore

    def get_app():
        raise ImportError("FastAPI 未安装，请先 pip install fastapi 再运行 API server")


def main() -> None:
    """命令行入口（drawing-review-api）：启动 Uvicorn 服务。"""
    if app is None:
        raise ImportError(
            "FastAPI 未安装，无法启动 API 服务。请先执行 pip install -e '.[dev]' 或安装 fastapi。"
        )
    import uvicorn

    uvicorn.run("api.main:app", host="127.0.0.1", port=8011)


__all__ = ["app", "main", "_ok", "_err"]
