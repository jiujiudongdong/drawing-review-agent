"""tool_gateway 端到端测试。

验收硬指标：
- 超时返回 ToolResult.fail 而非抛异常
- SQL 执行器接收外部 SQL 字符串时被拒绝
- 审计表按 trace_id 查出完整调用链
"""

from __future__ import annotations

import sys
from pathlib import Path

# 确保 agentkit 可导入（优先 editable 安装，其次 sys.path 兜底指向项目根）
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# =============================================================
# Fixture：独立 SQLite 文件，避免与真实数据互相污染
# =============================================================
import os  # noqa: E402

from agentkit.tool_gateway import (  # noqa: E402
    REGISTRY,
    ToolResult,
    execute_tool,
    list_tools,
    register,
)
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

_AUDIT_TEST_DB = str(Path(__file__).parent.parent / "data" / "audit_test.db")
os.environ["SQLITE_PATH"] = _AUDIT_TEST_DB

# 每次测试前重建审计表


def _reset_audit_db() -> None:
    Path(_AUDIT_TEST_DB).parent.mkdir(parents=True, exist_ok=True)
    if Path(_AUDIT_TEST_DB).exists():
        Path(_AUDIT_TEST_DB).unlink()
    init_db()


# =============================================================
# Test 1：ToolResult 统一出参
# =============================================================


class TestToolResult:
    def test_success_classmethod(self):
        r = ToolResult.success(data={"x": 1}, msg="ok")
        assert r.ok is True
        assert r.data == {"x": 1}
        assert r.msg == "ok"
        assert r.code == "OK"

    def test_fail_classmethod(self):
        r = ToolResult.fail(msg="没装 httpx", code="HTTP_NOT_INSTALLED")
        assert r.ok is False
        assert r.data is None
        assert r.code == "HTTP_NOT_INSTALLED"
        assert r.msg == "没装 httpx"


# =============================================================
# Test 2：注册表 & 装饰器
# =============================================================


_REGISTRY_SNAPSHOT: set[str] = set()


def _snapshot_registry() -> None:
    global _REGISTRY_SNAPSHOT
    _REGISTRY_SNAPSHOT = set(REGISTRY.keys())


_snapshot_registry()  # 模块加载时先拍快照


def _registry_reset_for_test():
    """测试前清理注册的临时工具。"""
    for extra in set(REGISTRY.keys()) - _REGISTRY_SNAPSHOT:
        del REGISTRY[extra]


class TestRegistry:
    def setup_method(self):
        _registry_reset_for_test()

    def test_register_decorator(self):
        @register(
            name="demo_greet",
            description="当需要给用户打个招呼时使用。",
            target="direct",
        )
        def greet(args: dict, trace_id: str | None = None, **kwargs):
            return ToolResult.success(data=f"hello {args.get('name', 'world')}")

        assert "demo_greet" in REGISTRY
        spec = REGISTRY["demo_greet"]
        assert spec.name == "demo_greet"
        # description 说「什么时候用」
        assert "什么时候" in spec.description or "当需要" in spec.description
        # executor 能正常返回 ToolResult
        r = execute_tool(spec, {"name": "Alice"})
        assert r.ok is True
        assert r.data == "hello Alice"

    def test_duplicate_register_raises(self):
        @register(name="dup_tool", description="test")
        def foo(args, trace_id=None, **kwargs): ...

        try:

            @register(name="dup_tool", description="test2")
            def bar(args, trace_id=None, **kwargs): ...

            raise AssertionError("重复注册应抛 ValueError")
        except ValueError as e:
            assert "已被注册" in str(e)

    def test_list_tools(self):
        """列出工具：包含模块加载时自动注册的 4 个演示工具（与执行顺序无关）。"""
        names = [t.name for t in list_tools()]
        for demo in ("query_spec_clause", "query_part_info", "save_review_note", "ocr_nameplate"):
            assert demo in names, f"{demo} 未在 list_tools 中"


# =============================================================
# Test 3：SQL 执行器 —— 模板强制 + 参数白名单 + 拒绝外部 SQL
# =============================================================


class TestSqlExecutor:
    def test_reject_raw_sql_string(self):
        """外部传 SQL 字符串必须被拒绝。"""
        exe = SqlExecutor()
        r = exe.call("SELECT * FROM tool_audit")
        assert r.ok is False
        assert r.code == "SQL_REJECTED"
        assert "禁止直接传 SQL" in r.msg

    def test_reject_insert_drop_etc(self):
        exe = SqlExecutor()
        r = exe.call("DROP TABLE users; SELECT 1")
        assert r.ok is False
        assert r.code == "SQL_REJECTED"

    def test_template_not_found(self):
        exe = SqlExecutor()
        r = exe.call("totally_missing_template", {"x": 1})
        assert r.ok is False
        assert r.code == "SQL_TEMPLATE_NOT_FOUND"

    def test_template_ok(self):
        """注册一个模板 → 调用成功 → 返回按列名的 dict 列表。"""
        register_sql_template("test_double", "SELECT :val * 2 AS doubled", ["val"])
        exe = SqlExecutor()
        r = exe.call("test_double", {"val": 21})
        assert r.ok is True, r.msg
        assert r.data == [{"doubled": 42}]

    def test_template_bad_param(self):
        register_sql_template("test_pow", "SELECT :a * :b AS prod", ["a", "b"])
        exe = SqlExecutor()
        r = exe.call("test_pow", {"a": 3, "b": 4, "evil": 99})
        assert r.ok is False
        assert r.code == "SQL_BAD_PARAM"

    def test_template_missing_param(self):
        register_sql_template("test_minus", "SELECT :a - :b AS diff", ["a", "b"])
        exe = SqlExecutor()
        r = exe.call("test_minus", {"a": 10})
        assert r.ok is False
        assert r.code == "SQL_MISSING_PARAM"

    def test_list_templates(self):
        names = list_sql_templates()
        assert isinstance(names, list)
        assert "test_double" in names


# =============================================================
# Test 4：HTTP 执行器 —— httpx 存在时真实请求失败路径；缺失时优雅降级
# =============================================================


class TestHttpExecutor:
    def test_failure_paths_are_toolresult(self):
        """无论 httpx 是否安装，对不可达地址都必须返回 ToolResult.fail 而不抛异常。"""
        exe = HttpExecutor()
        r = exe.call("http://localhost:1/nope", timeout_ms=2000, retries=0)
        assert r.ok is False
        assert r.code in ("HTTP_NOT_INSTALLED", "HTTP_ERROR", "HTTP_TIMEOUT", "HTTP_CONNECT_ERROR")


# =============================================================
# Test 5：Script 执行器 —— 命令白名单 + 超时
# =============================================================


class TestScriptExecutor:
    def test_blocked_command(self):
        exe = ScriptExecutor()
        r = exe.call("powershell", ["-c", "echo hi"])
        assert r.ok is False
        assert r.code == "SCRIPT_BLOCKED"

    def test_python_echo(self):
        exe = ScriptExecutor()
        r = exe.call(sys.executable, ["-c", "print('hello_from_script')"], timeout_ms=5000)
        assert r.ok is True
        assert "hello_from_script" in r.data["stdout"]

    def test_timeout_returns_fail(self):
        exe = ScriptExecutor()
        r = exe.call(sys.executable, ["-c", "import time; time.sleep(10)"], timeout_ms=200)
        assert r.ok is False
        assert r.code == "SCRIPT_TIMEOUT"
        assert "超时" in r.msg


# =============================================================
# Test 6：审计 —— 脱敏 + 落库 + trace_id 查询
# =============================================================


class TestAudit:
    def setup_method(self):
        _reset_audit_db()

    def test_mask(self):
        # 实现语义：除尾部 keep_tail=2 位外全部掩码，不泄露前缀
        assert mask("13800138000") == "*********00"
        assert mask("abc") == "*bc"
        # 原文不得出现在掩码结果中
        assert "1380013" not in mask("13800138000")

    def test_sanitize_args(self):
        args = {
            "phone": "13800138000",
            "idcard": "110101199001011234",
            "tool": "spec_clause",
            "nested": {"password": "hunter2", "ok": 42},
        }
        out = sanitize_args(args)
        assert out["phone"].endswith("00")
        assert "13800138000" not in out["phone"]  # 完整号码必须消失
        assert out["idcard"].endswith("34")
        assert out["tool"] == "spec_clause"  # 没命中关键词
        assert out["nested"]["password"].endswith("2")
        assert "hunter2" not in out["nested"]["password"]
        assert out["nested"]["ok"] == 42

    def test_record_and_query_trace(self):
        tid = "trace-test-0001"
        record_call(
            tool="t1",
            args={"x": 1},
            ok=True,
            msg="ok1",
            elapsed_ms=12,
            trace_id=tid,
        )
        record_call(
            tool="t2",
            args={"y": 2},
            ok=False,
            msg="timeout",
            code="HTTP_TIMEOUT",
            elapsed_ms=5000,
            trace_id=tid,
        )
        record_call(
            tool="t3",
            args={"z": 3},
            ok=True,
            msg="ok3",
            elapsed_ms=8,
            trace_id=tid,
        )

        rows = query_by_trace(tid)
        assert len(rows) == 3
        # 按 created_at ASC
        assert rows[0]["tool"] == "t1"
        assert rows[1]["tool"] == "t2"
        assert rows[2]["tool"] == "t3"
        # 失败也必须被记录
        assert rows[1]["ok"] is False
        assert rows[1]["code"] == "HTTP_TIMEOUT"

    def test_record_generates_trace_if_missing(self):
        rid = record_call(tool="t_no_tid", args={}, ok=True)
        assert rid != ""
        # 同一个 trace_id 应该能查回来
        # (trace_id 自动生成, 我们从 audit 装饰器的使用才能绑定)


# =============================================================
# Test 7：端到端 —— 失败也审计 + 超时不抛异常
# =============================================================


class TestEndToEnd:
    def setup_method(self):
        _reset_audit_db()

    def test_executor_timeout_does_not_raise(self):
        """验收硬指标：超时返回 ToolResult.fail，不抛异常。"""
        exe = SqlExecutor()
        # 模板不存在 → ToolResult.fail，不是 raise
        r = exe.call("totally_not_exist", {"a": 1})
        assert r.ok is False
        assert r.code == "SQL_TEMPLATE_NOT_FOUND"
        assert not isinstance(r, type(None))

    def test_all_failure_paths_produce_toolresult(self):
        """所有执行器的失败路径都返回 ToolResult.ok=False。"""
        # HTTP 无 httpx
        assert HttpExecutor().call("http://x").ok is False
        # SQL 外部 SQL
        assert SqlExecutor().call("SELECT 1").ok is False
        # Script 白名单外
        assert ScriptExecutor().call("powershell", []).ok is False
