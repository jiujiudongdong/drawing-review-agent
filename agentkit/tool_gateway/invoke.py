"""HTTP and local MCP share checks, circuit feedback and the risk ledger."""

import json

from agentkit.common.platform import Ledger
from agentkit.risk_platform import Violation, audit, check_text, redact
from agentkit.tool_gateway import REGISTRY, execute_tool, run_guards
from agentkit.tool_gateway.guard import record_result_for_circuit


def invoke(name: str, args: dict | None, trace: str) -> dict:
    ledger = Ledger()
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
        record_result_for_circuit(
            name, result.ok or result.code in {"NOT_FOUND", "INVALID_ARGS", "MISSING_PARAM"}
        )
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
        raise
    except Exception:
        audit(ledger, trace, "tool", "error", "TOOL_ERROR")
        return {"ok": False, "code": "TOOL_ERROR", "msg": "工具调用失败", "trace_id": trace}
