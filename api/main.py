"""
API 层 — 四个接口。

FastAPI 可选（沙箱环境没装也能 import，只是 app=None）。
所有接口遵循：统一错误结构 → 异常转人话 → 禁止 500 透穿。
"""

from __future__ import annotations

import uuid
from typing import Any, Optional

# 可选依赖
try:
    from fastapi import FastAPI, HTTPException, UploadFile, File  # type: ignore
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
        version="0.1.0",
    )

    # ------- 1. POST /review -------
    @app.post("/review")
    async def review(
        file: UploadFile = File(...),
        resume_trace_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """上传图纸，返回审图结果 + trace_id。

        流程：preprocess → ocr → extract → rule_match → vision_reason → human_review（mock）
        人工复核节点在 API 层被 mock 为"auto_pass"，生产环境换成 interrupt 服务。
        """
        import time
        start = time.perf_counter()
        trace_id = resume_trace_id or uuid.uuid4().hex[:12]

        try:
            # 保存到临时路径（demo 规模不大）
            tmp_path = f"data/tmp_{trace_id}.svg"
            content = await file.read()
            with open(tmp_path, "wb") as f:
                f.write(content)

            from app.graph.pipeline import run_pipeline
            state = run_pipeline(
                image_path=tmp_path,
                trace_id=trace_id,
                interrupt_fn=lambda q, s: "auto_pass",
            )

            # 入库（data_platform）
            from agentkit.data_platform.core import init_schema, parse, ingest
            init_schema()
            parsed = parse(state.elements, state.ocr_result)
            record_id = ingest(parsed, trace_id=trace_id)

            # 审计（tool_gateway）
            from agentkit.tool_gateway.audit import init_db as audit_init, record_call
            audit_init()
            record_call(
                tool="review",
                args={"image_path": tmp_path},
                ok=True,
                msg=f"审核完成: {len(state.rule_results)} 规则, {len(state.phenomena)} 现象",
                trace_id=trace_id,
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )

            return _ok(
                data={
                    "phenomena": state.phenomena,
                    "rule_results": [
                        {
                            "rule_id": r.rule_id,
                            "standard": r.standard,
                            "clause": r.clause,
                            "status": r.status,
                            "severity": r.severity,
                            "message": r.message,
                            "evidence": r.evidence,
                        }
                        for r in state.rule_results
                    ],
                    "node_traces": [nt.__dict__ for nt in state.node_traces],
                    "human_decision": state.human_decision,
                    "record_id": record_id,
                },
                trace_id=trace_id,
            )

        except Exception as e:
            return _err(msg=f"审图失败：{e}", code="REVIEW_ERROR", trace_id=trace_id)

    # ------- 2. POST /tools/{name} -------
    from agentkit.tool_gateway.api import app as _tool_app  # type: ignore
    # 直接转发 —— 复用 tool_gateway/api.py 已有的 /tools/{name} 端点逻辑
    @app.post("/tools/{name}")
    async def call_tool(name: str, args: dict = {}) -> dict[str, Any]:
        try:
            from agentkit.tool_gateway import REGISTRY, run_guards, execute_tool
            spec = REGISTRY.get(name)
            if spec is None or not spec.enabled:
                raise HTTPException(status_code=404, detail=f"工具 '{name}' 未注册或未启用")

            blocked = run_guards(tool_name=name, args=args)
            if blocked is not None:
                code_map = {
                    "INJECTION_BLOCKED": 400,
                    "PERMISSION_DENIED": 403,
                    "RATE_LIMITED": 429,
                    "CIRCUIT_OPENED": 503,
                }
                raise HTTPException(status_code=code_map.get(blocked.code, 400), detail=blocked.msg)

            result = execute_tool(spec, args)
            return {
                "ok": result.ok,
                "data": result.data,
                "msg": result.msg,
                "code": result.code,
                "trace_id": result.trace_id,
            }
        except HTTPException:
            raise
        except Exception as e:
            return _err(msg=f"工具调用失败：{e}", code="TOOL_ERROR")

    # ------- 3. GET /tools -------
    @app.get("/tools")
    async def list_tools() -> dict[str, Any]:
        try:
            from agentkit.tool_gateway.api import to_openai_tools
            return _ok(data=to_openai_tools())
        except Exception as e:
            return _err(msg=str(e), code="LIST_TOOLS_ERROR")

    # ------- 4. POST /eval/run -------
    @app.post("/eval/run")
    async def eval_run(body: dict[str, Any] = {}) -> dict[str, Any]:
        """跑评测，返回四项审图指标（当前为骨架，需 dataset_ground_truth）。"""
        try:
            dataset = body.get("dataset_name", "synthetic_smoke")
            # 骨架：默认返回 0 值占位，等真实 ground truth 后填
            metrics = {
                "EDR": {"drawing_no": 0.0, "dimensions": 0.0, "parts_list": 0.0},
                "RHP": 0.0,
                "FPR": 0.0,
                "FNR": 0.0,
            }
            return _ok(
                data={
                    "run_id": uuid.uuid4().hex[:12],
                    "dataset": dataset,
                    "metrics": metrics,
                    "note": "骨架实现：四项指标基于 ground truth 人工标注计算；demo 数据集未提供标注，暂返回 0。",
                },
            )
        except Exception as e:
            return _err(msg=str(e), code="EVAL_ERROR")

else:
    # FastAPI 未装 → app=None，调 get_app() 懒加载
    app = None  # type: ignore

    def get_app():
        raise ImportError(
            "FastAPI 未安装，请先 pip install fastapi 再运行 API server"
        )


__all__ = ["app", "_ok", "_err"]
