"""
工具网关 HTTP API。

依赖 fastapi；未装时 FastAPI 相关函数 gracefully degrade（返回一个 stub app 或 raise ImportError 带中文说明）。

路由：
- POST /tools/{name}  调用某个工具（过四关风控 + 执行 + 审计）
- GET  /tools          列出可用工具（function schema）
- GET  /tools/{name}/schema  单个工具的 function schema（OpenAI 兼容）
"""

from __future__ import annotations

from typing import Any, Optional

from .guard import run_guards, record_result_for_circuit
from .models import ToolResult
from .registry import REGISTRY, ToolSpec, list_tools

# FastAPI 可选
try:
    from fastapi import FastAPI, HTTPException  # type: ignore
    from pydantic import BaseModel  # type: ignore
    _HAS_FASTAPI = True
except ImportError:
    _HAS_FASTAPI = False


# =============================================================
# function schema 生成（与 FastAPI/Pydantic 无关，可独立使用）
# =============================================================


def to_openai_tools() -> list[dict[str, Any]]:
    """把 REGISTRY 里的已启用工具转换成 OpenAI function_call 兼容的 JSON schema 列表。

    只给 name / description / parameters（参考 Pydantic BaseModel.schema()），
    绝对不暴露 executor / target / permission 等内部实现字段。
    """
    out: list[dict[str, Any]] = []
    for spec in list_tools():
        schema: dict[str, Any] = {
            "type": "function",
            "function": {
                "name": spec.name,
                "description": spec.description,
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        }

        # 可选：用 spec.args_model（Pydantic BaseModel）生成 schema
        if spec.args_model is not None and hasattr(spec.args_model, "model_json_schema"):
            try:
                s = spec.args_model.model_json_schema()
                props = s.get("properties", {})
                required = s.get("required", [])
                schema["function"]["parameters"] = {
                    "type": "object",
                    "properties": props,
                    "required": required,
                }
            except Exception:
                pass

        out.append(schema)
    return out


def tool_schema_for_openai(tool_name: str) -> Optional[dict[str, Any]]:
    """单个工具的 OpenAI function schema。"""
    tools = to_openai_tools()
    for t in tools:
        if t["function"]["name"] == tool_name:
            return t
    return None


# =============================================================
# FastAPI 应用（可选）
# =============================================================

if _HAS_FASTAPI:

    class _ToolCallRequest(BaseModel):  # noqa: D401
        args: dict[str, Any] = {}
        tenant: str = "default"
        role: str = "default"
        trace_id: Optional[str] = None

    app = FastAPI(title="drawing-review-agent / tool-gateway")

    @app.get("/tools")
    def _list_tools_endpoint() -> dict[str, Any]:
        return {"tools": to_openai_tools(), "count": len(to_openai_tools())}

    @app.get("/tools/{name}/schema")
    def _tool_schema_endpoint(name: str) -> dict[str, Any]:
        schema = tool_schema_for_openai(name)
        if schema is None:
            raise HTTPException(status_code=404, detail=f"工具 '{name}' 未注册或未启用")
        return schema

    @app.post("/tools/{name}")
    def _call_tool_endpoint(name: str, req: _ToolCallRequest) -> dict[str, Any]:
        """调用工具入口。风控失败 → 4xx；executor 内部异常 → 仍走 ToolResult.fail（不抛 500）。"""
        spec = REGISTRY.get(name)
        if spec is None or not spec.enabled:
            raise HTTPException(status_code=404, detail=f"工具 '{name}' 未注册或未启用")

        # 风控四关
        blocked = run_guards(tool_name=name, args=req.args, role=req.role, tenant=req.tenant)
        if blocked is not None:
            # 注入 → 400；权限 → 403；限流 → 429；熔断 → 503
            code_map = {
                "INJECTION_BLOCKED": 400,
                "PERMISSION_DENIED": 403,
                "RATE_LIMITED": 429,
                "CIRCUIT_OPENED": 503,
            }
            http_code = code_map.get(blocked.code, 400)
            raise HTTPException(status_code=http_code, detail=blocked.msg)

        # 执行（所有异常 → ToolResult.fail）
        try:
            result = spec.executor(req.args, trace_id=req.trace_id)
            if not isinstance(result, ToolResult):
                result = ToolResult.success(data=result)
        except Exception as e:
            result = ToolResult.fail(msg=f"工具执行异常：{e}", code="EXECUTOR_ERROR")

        # 回写熔断状态
        record_result_for_circuit(name, result.ok)

        return {
            "ok": result.ok,
            "data": result.data,
            "msg": result.msg,
            "code": result.code,
            "elapsed_ms": result.elapsed_ms,
            "trace_id": result.trace_id,
        }

else:
    # FastAPI 未装时给出一个 stub app，方便测试
    app = None  # type: ignore

    def get_app():
        """运行时懒加载 FastAPI。"""
        raise ImportError(
            "FastAPI 未安装，请先 pip install fastapi 再运行 API server"
        )
