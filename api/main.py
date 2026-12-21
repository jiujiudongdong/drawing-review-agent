"""
API 层 — 审图、工具、评测与中台查询。

FastAPI 可选（沙箱环境没装也能 import，只是 app=None）。
所有接口遵循：统一错误结构 → 异常转人话 → 禁止 500 透穿。
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Annotated, Any, Literal

from agentkit.common.platform import Ledger
from agentkit.risk_platform import Violation, audit, check_text, read_upload, redact, validate_id

# 可选依赖
try:
    from fastapi import FastAPI, HTTPException, UploadFile  # type: ignore
    from pydantic import BaseModel  # type: ignore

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
    from fastapi.responses import HTMLResponse

    from api.platform import mount_platform
    from app.multimodal.pages import MANUAL_CHECKS, findings, manual_checks, prepare

    mount_platform(app, Ledger)

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def home():
        return Path(__file__).with_name("index.html").read_text(encoding="utf-8")

    class Disposition(BaseModel):
        trace_id: str
        rule_id: str
        decision: Literal["confirmed", "false_positive", "not_applicable", "pending", "verified"]

    @app.post("/review/feedback")
    def feedback(body: Disposition):
        from app.rules.loader import get_rule_by_id

        try:
            validate_id(body.trace_id)
        except Violation as exc:
            raise HTTPException(status_code=422, detail=exc.message) from exc
        ledger = Ledger()
        if (body.rule_id not in MANUAL_CHECKS and not get_rule_by_id(body.rule_id)) or not any(
            row["operation"] == "review_drawing"
            for row in ledger.overview(1, body.trace_id)["data"]["recent"]
        ):
            raise HTTPException(status_code=404, detail="没有对应的审图记录或规则")
        ledger.record("eval", body.trace_id, "feedback", body.decision, rule_id=body.rule_id)
        return _ok(body.model_dump())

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
        trace = uuid.uuid4().hex
        ledger = Ledger()
        try:
            if resume_trace_id is not None:
                validate_id(resume_trace_id)
                trace = resume_trace_id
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
            record_id, quality = save_review(ledger, state, content, page)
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
                        "rule_results": findings(state),
                        "manual_checks": manual_checks(),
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

    @app.post("/tools/{name}")
    async def call_tool(name: str, args: dict | None = None) -> dict[str, Any]:
        import json

        from agentkit.tool_gateway import REGISTRY, execute_tool, run_guards

        ledger = Ledger()
        trace = uuid.uuid4().hex
        args = args or {}
        try:
            spec = REGISTRY.get(name)
            if spec is None or not spec.enabled:
                raise Violation("UNKNOWN_TOOL", "工具未注册或未启用", 404)
            payload = json.dumps(args, ensure_ascii=False)
            if len(payload) > 32768:
                raise Violation("ARGS_LIMIT", status=413)
            check_text(payload)
            if redact(args) != args:
                raise Violation("SENSITIVE", status=422)
            blocked = run_guards(tool_name=name, args=args)
            if blocked is not None:
                status = {"PERMISSION_DENIED": 403, "RATE_LIMITED": 429, "CIRCUIT_OPENED": 503}.get(
                    blocked.code, 400
                )
                raise Violation(blocked.code, status=status)
            result = execute_tool(spec, args, trace_id=trace)
            audit(
                ledger,
                trace,
                "tool",
                "allowed" if result.ok else "error",
                "OK" if result.ok else "TOOL_ERROR",
            )
            return redact(
                {
                    "ok": result.ok,
                    "data": result.data if result.ok else None,
                    "msg": result.msg if result.ok else "工具执行失败",
                    "code": result.code,
                    "trace_id": trace,
                }
            )
        except Violation as exc:
            audit(ledger, trace, "tool", "blocked", exc.code)
            raise HTTPException(
                status_code=exc.status, detail={"code": exc.code, "trace_id": trace}
            ) from exc
        except Exception:
            audit(ledger, trace, "tool", "error", "TOOL_ERROR")
            return _err(msg="工具调用失败", code="TOOL_ERROR", trace_id=trace)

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

        trace = uuid.uuid4().hex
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
