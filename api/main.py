"""
API 层 — 四个接口。

FastAPI 可选（沙箱环境没装也能 import，只是 app=None）。
所有接口遵循：统一错误结构 → 异常转人话 → 禁止 500 透穿。
"""

from __future__ import annotations

import uuid
from typing import Any

# 可选依赖
try:
    from fastapi import FastAPI, File, HTTPException, UploadFile  # type: ignore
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
        file: UploadFile = File(...),  # noqa: B008  # FastAPI 依赖注入标准写法
        resume_trace_id: str | None = None,
    ) -> dict[str, Any]:
        """上传图纸，返回审图结果 + trace_id。

        流程：preprocess → ocr → extract → rule_match → vision_reason → human_review（mock）
        人工复核节点在 API 层被 mock 为"auto_pass"，生产环境换成 interrupt 服务。
        """
        import time
        start = time.perf_counter()
        trace_id = resume_trace_id or uuid.uuid4().hex[:12]

        try:
            # 保存到临时目录（gitignore 已忽略 data/tmp_*）
            from pathlib import Path

            tmp_dir = Path("data") / "uploads"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            tmp_path = tmp_dir / f"tmp_{trace_id}.svg"
            content = await file.read()
            tmp_path.write_bytes(content)

            from app.graph.pipeline import run_pipeline
            state = run_pipeline(
                image_path=str(tmp_path),
                trace_id=trace_id,
                interrupt_fn=lambda q, s: "auto_pass",
            )

            # 入库（data_platform）
            from agentkit.data_platform.core import ingest, init_schema, parse
            init_schema()
            parsed = parse(state.elements, state.ocr_result)
            record_id = ingest(parsed, trace_id=trace_id)

            # 审计（tool_gateway）
            from agentkit.tool_gateway.audit import init_db as audit_init
            from agentkit.tool_gateway.audit import record_call
            audit_init()
            record_call(
                tool="review",
                args={"image_path": str(tmp_path)},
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
    # 转发到工具网关（复用 tool_gateway 的 REGISTRY / guard / executor）
    @app.post("/tools/{name}")
    async def call_tool(name: str, args: dict | None = None) -> dict[str, Any]:
        args = args or {}
        try:
            from agentkit.tool_gateway import REGISTRY, execute_tool, run_guards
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
    async def eval_run(body: dict[str, Any] | None = None) -> dict[str, Any]:
        body = body or {}
        """跑评测。

        当前实现为「无人工标注」模式：
        - 对 data/synthetic/ 下的合成图纸实际跑一遍审图管线，统计系统侧提取率（真实测量）；
        - 需要人工 ground truth 的四项指标（EDR/RHP/FPR/FNR）返回 null，不虚构数值。
        """
        try:
            import uuid as _uuid
            from pathlib import Path

            from app.graph.pipeline import run_pipeline

            limit = int(body.get("limit", 10))
            synthetic_dir = Path("data") / "synthetic"
            files = sorted(synthetic_dir.glob("*.svg"))[:limit]

            stats = {
                "total": len(files),
                "with_drawing_no": 0,
                "with_dimensions": 0,
                "with_parts_list": 0,
                "rule_fail_total": 0,
                "rule_pass_total": 0,
                "rule_na_total": 0,
            }
            for f in files:
                state = run_pipeline(
                    image_path=str(f),
                    interrupt_fn=lambda q, s: "auto_pass",
                )
                tb = state.elements.title_block if state.elements else None
                if tb and tb.drawing_no:
                    stats["with_drawing_no"] += 1
                if state.elements and len(state.elements.dimensions) >= 1:
                    stats["with_dimensions"] += 1
                if state.elements and len(state.elements.parts_list) >= 1:
                    stats["with_parts_list"] += 1
                for r in state.rule_results:
                    stats[f"rule_{r.status}_total"] += 1

            return _ok(
                data={
                    "run_id": _uuid.uuid4().hex[:12],
                    "dataset": "data/synthetic (synthetic drawings, no human ground truth)",
                    "system_extraction_stats": stats,
                    "metrics_requiring_ground_truth": {
                        "EDR": None,
                        "RHP": None,
                        "FPR": None,
                        "FNR": None,
                        "note": "四项审图指标需要人工标注 ground truth，当前未提供标注集，故返回 null（定义见 docs/metrics.md）",
                    },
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


def main() -> None:
    """命令行入口（drawing-review-api）：启动 Uvicorn 服务。"""
    if app is None:
        raise ImportError(
            "FastAPI 未安装，无法启动 API 服务。请先执行 pip install -e '.[dev]' 或安装 fastapi。"
        )
    import uvicorn

    uvicorn.run("api.main:app", host="0.0.0.0", port=8000)


__all__ = ["app", "main", "_ok", "_err"]
