"""第 4 段 冒烟：guard + demo_tools + api schema。"""

import sys

sys.path.insert(0, ".")

from agentkit.tool_gateway import REGISTRY, execute_tool
from agentkit.tool_gateway.api import to_openai_tools
from agentkit.tool_gateway.guard import reset_circuits, reset_rate_limit, run_guards

# 重置状态
reset_rate_limit()
reset_circuits()

_P = 0
_F = 0
_FS: list[str] = []


def _t(name: str, cond: bool, detail: str = ""):
    global _P, _F
    if cond:
        _P += 1
        print(f"  OK  {name}")
    else:
        _F += 1
        _FS.append(name)
        print(f"  FAIL {name} — {detail}")


print("\n=== 1. 已注册工具 ===")
names = sorted(REGISTRY.keys())
print(names)
expected = {
    "query_spec_clause",
    "query_part_info",
    "save_review_note",
    "ocr_nameplate",
    "review_queue",
}
_t("演示工具与复核队列均已注册", set(names) == expected, f"got {names}")

print("\n=== 2. query_spec_clause 成功 ===")
r = execute_tool(REGISTRY["query_spec_clause"], {"standard": "GB/T 4458.4-2003", "clause": "3.3.2"})
_t("ok=True", r.ok)
_t("返回正确 title", r.data and r.data.get("title") == "直径标注", f"got {r.data}")

print("\n=== 3. query_part_info 按 part_no 查到 ===")
r = execute_tool(REGISTRY["query_part_info"], {"part_no": "P-002"})
_t("ok=True", r.ok)
_t("name=法兰盘", r.data and r.data.get("name") == "法兰盘")

print("\n=== 4. save_review_note：user 角色被 permission 拦截 ===")
blocked = run_guards(tool_name="save_review_note", args={}, role="user", tenant="t1")
_t("返回 ToolResult", blocked is not None)
_t("code=PERMISSION_DENIED", blocked.code == "PERMISSION_DENIED")

print("\n=== 5. save_review_note：admin 正常调用 ===")
blocked2 = run_guards(tool_name="save_review_note", args={}, role="admin", tenant="t1")
_t("通过风控", blocked2 is None)
r = execute_tool(
    REGISTRY["save_review_note"], {"drawing_no": "D001", "clause": "3.2", "note": "OK"}
)
_t("ok=True", r.ok)

print("\n=== 6. 注入拦截 ===")
blocked3 = run_guards(
    tool_name="query_spec_clause", args={"clause": "1; DROP TABLE t"}, role="admin", tenant="t1"
)
_t("返回 ToolResult", blocked3 is not None)
_t("code=INJECTION_BLOCKED", blocked3.code == "INJECTION_BLOCKED")

print("\n=== 7. ocr_nameplate ===")
r = execute_tool(REGISTRY["ocr_nameplate"], {"image_path": "demo.svg"})
_t("ok=True", r.ok)
_t("返回 mock OCR lines", r.data and "ocr" in r.data and "lines" in r.data["ocr"])

print("\n=== 8. to_openai_tools() ===")
ts = to_openai_tools()
_t("导出注册工具的完整 schema", {t["function"]["name"] for t in ts} == expected, f"got {len(ts)}")
# 不暴露 target / executor / permission
for t in ts:
    fn = t["function"]
    for bad in ("executor", "target", "permission", "timeout_ms", "retries"):
        _t(f"{fn['name']} 未暴露 {bad}", bad not in fn, f"found in {fn}")

print("\n" + "=" * 60)
print(f"  PASSED: {_P}  /  FAILED: {_F}")
if _FS:
    print(f"  FAILURES: {_FS}")
print("=" * 60)
sys.exit(0 if _F == 0 else 1)
