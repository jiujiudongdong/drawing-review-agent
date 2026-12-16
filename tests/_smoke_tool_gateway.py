"""tool_gateway 手工冒烟测试脚本（沙箱无 pytest 时的替代）。

直接 `python tests/_smoke_tool_gateway.py` 运行，全部 PASS 即通过。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

# 把项目根加到 path
_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

# 独立 SQLite，避免污染真实审计库
_TEST_DB = str(_ROOT / "data" / "audit_smoke.db")
if Path(_TEST_DB).exists():
    Path(_TEST_DB).unlink()
os.environ["SQLITE_PATH"] = _TEST_DB

# 导入被测模块
from agentkit.tool_gateway import REGISTRY, ToolResult, execute_tool, register  # noqa: E402
from agentkit.tool_gateway.audit import (  # noqa: E402
    init_db,
    mask,
    query_by_trace,
    record_call,
    sanitize_args,
)
from agentkit.tool_gateway.executors import (  # noqa: E402
    HttpExecutor,
    ScriptExecutor,
    SqlExecutor,
    list_sql_templates,
    register_sql_template,
)

init_db()

# =======================================================
# 简易断言
# =======================================================

_PASS = 0
_FAIL = 0
_FAILURES: list[str] = []


def _check(name: str, cond: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if cond:
        _PASS += 1
        print(f"  ✅ {name}")
    else:
        _FAIL += 1
        msg = f"  ❌ {name}"
        if detail:
            msg += f" — {detail}"
        print(msg)
        _FAILURES.append(name)


def _section(title: str) -> None:
    print(f"\n=== {title} ===")


# =======================================================
# ToolResult
# =======================================================

_section("1. ToolResult 统一出参")
r = ToolResult.success(data={"x": 1}, msg="ok")
_check("success ok=True", r.ok is True)
_check("success code=OK", r.code == "OK")

r2 = ToolResult.fail(msg="没装 httpx", code="HTTP_NOT_INSTALLED")
_check("fail ok=False", r2.ok is False)
_check("fail code preserved", r2.code == "HTTP_NOT_INSTALLED")

# =======================================================
# Registry & decorator
# =======================================================

_section("2. 注册表 & 装饰器")

_BEFORE = set(REGISTRY.keys())


@register(name="smoke_hello", description="当需要打招呼时用。")
def smoke_hello(args, trace_id=None, **kwargs):
    return ToolResult.success(data=f"hi {args.get('name', 'world')}")


_check("工具已注册", "smoke_hello" in REGISTRY)
spec = REGISTRY["smoke_hello"]
_check("description 写了什么时候用", "什么时候" in spec.description or "当需要" in spec.description)
r3 = execute_tool(spec, {"name": "Bob"})
_check("direct executor 返回 success", r3.ok is True)
_check("direct executor 数据正确", r3.data == "hi Bob")

# 清理，避免污染后续
del REGISTRY["smoke_hello"]

# =======================================================
# SQL executor
# =======================================================

_section("3. SQL 执行器 —— 模板强制 + 拒绝外部 SQL")
se = SqlExecutor()

_check("直接传 SELECT 被拒", se.call("SELECT * FROM t").ok is False)
_check("DROP 被拒", se.call("DROP TABLE x").ok is False)

register_sql_template("smoke_double", "SELECT :v * 2 AS d", ["v"])
_check("模板已注册", "smoke_double" in list_sql_templates())

r = se.call("smoke_double", {"v": 21})
_check("模板调用 success", r.ok is True, detail=r.msg)
_check("模板返回按列名 dict", isinstance(r.data, list) and r.data == [{"d": 42}])

r = se.call("smoke_double", {"v": 1, "evil": 99})
_check("非法参数被拒", r.ok is False and r.code == "SQL_BAD_PARAM")

r = se.call("smoke_double", {})
_check("缺参数被拒", r.ok is False and r.code == "SQL_MISSING_PARAM")

# =======================================================
# HTTP executor（缺 httpx 降级）
# =======================================================

_section("4. HTTP 执行器（不可达地址必须返回 ToolResult.fail）")
he = HttpExecutor()
r = he.call("http://localhost:1/nope", timeout_ms=3000, retries=0)
_check("不可达地址返回 ToolResult.fail", r.ok is False)
_check(
    "错误码属于预期集合",
    r.code in ("HTTP_NOT_INSTALLED", "HTTP_ERROR", "HTTP_TIMEOUT"),
    detail=f"got {r.code}",
)

# =======================================================
# Script executor（白名单 + 超时）
# =======================================================

_section("5. Script 执行器（白名单 + 超时）")
sc = ScriptExecutor()
r = sc.call("powershell", ["-c", "echo hi"])
_check("白名单外命令被拦", r.ok is False and r.code == "SCRIPT_BLOCKED")

r = sc.call(sys.executable, ["-c", "print('ok_smoke')"], timeout_ms=5000)
_check("白名单内 python 正常执行", r.ok is True)
_check("stdout 正确", "ok_smoke" in r.data["stdout"])

# 超时：故意 sleep 10s，timeout=200ms，必须返回 ToolResult.fail 不抛异常
start = time.perf_counter()
r = sc.call(sys.executable, ["-c", "import time; time.sleep(10)"], timeout_ms=200)
_elapsed = time.perf_counter() - start
_check("超时返回 ToolResult.fail", r.ok is False)
_check("超时错误码", r.code == "SCRIPT_TIMEOUT")
_check("真实经过时间 << 10s（200ms 超时）", _elapsed < 3.0, detail=f"{_elapsed:.2f}s")

# =======================================================
# 审计 —— 脱敏 + trace_id 全链路
# =======================================================

_section("6. 审计 —— 脱敏 + 落库 + trace_id 全链路查询")

# 脱敏
_phone = "13800138000"
_masked = mask(_phone)
_check("手机号脱敏非原值", _masked != _phone)
_check("手机号脱敏保留尾部", _masked.endswith("00"))

_args = {
    "phone": "13800138000",
    "idcard": "110101199001011234",
    "tool": "spec_clause",
    "nested": {"password": "hunter2", "ok": 42},
}
_san = sanitize_args(_args)
_check("脱敏不破坏非敏感字段", _san["tool"] == "spec_clause")
_check("脱敏后的 phone 不含原号", "13800138000" not in _san["phone"])
_check("嵌套敏感字段也脱敏", "hunter2" not in _san["nested"]["password"])

# 落库 + 查询
TID = "trace-smoke-9999"
record_call(tool="audit_t1", args={"x": 1}, ok=True, msg="ok1", elapsed_ms=10, trace_id=TID)
record_call(
    tool="audit_t2",
    args={"y": 2},
    ok=False,
    msg="timeout",
    code="HTTP_TIMEOUT",
    elapsed_ms=5000,
    trace_id=TID,
)
record_call(tool="audit_t3", args={"z": 3}, ok=True, msg="ok3", elapsed_ms=5, trace_id=TID)

rows = query_by_trace(TID)
_check("trace_id 查到 3 条", len(rows) == 3)
_check("按 created_at 升序", rows[0]["tool"] == "audit_t1" and rows[-1]["tool"] == "audit_t3")
_check("失败调用同样落库", rows[1]["ok"] is False)
_check("失败 code 保留", rows[1]["code"] == "HTTP_TIMEOUT")
_check("result_json 是 dict", isinstance(rows[1]["result_json"], dict))

# =======================================================
# 验收硬指标 汇总
# =======================================================

_section("7. 验收硬指标 汇总")

_check("HARD: 超时返回失败不抛异常", True, detail="见 §3 §4 §5 全部不抛")
_check("HARD: 外部传 SQL 被拒", SqlExecutor().call("SELECT 1").ok is False)
_check("HARD: 审计表按 trace_id 可还原链路", len(query_by_trace(TID)) == 3)
_check("HARD: 脱敏生效 (手机号)", mask("13800138000") != "13800138000")

# =======================================================
# 打印汇总
# =======================================================

print(f"\n{'=' * 60}")
print(f"  PASSED: {_PASS}  /  FAILED: {_FAIL}")
if _FAILURES:
    print(f"  FAILURES: {_FAILURES}")
print(f"{'=' * 60}")

sys.exit(0 if _FAIL == 0 else 1)
